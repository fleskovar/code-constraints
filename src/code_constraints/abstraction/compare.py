"""Block the units into candidate pairs, prefilter them with the token score (stage 1),
and compare the behavior of each remaining function pair (stage 2).

This part sees only the token strings that the front end gives, so it is the same for
each language. A unit is compared only with units of the same language.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import cache

from code_constraints.abstraction.frontend import Output, Unit

# Stage 1 keeps the pairs whose bag-of-tokens bound (difflib's quick_ratio) is this value
# or more. It is lower than the report threshold, because a guard clause or an extra
# effect lowers the token score of a pair that stage 2 finds similar.
PREFILTER = 0.6
# A pair whose token counts differ by more than this factor cannot reach PREFILTER,
# because the bound is at most 2 * small / (small + large).
SIZE_RATIO = PREFILTER / (2 - PREFILTER)
# Two classes are compared when this share of their member names is the same (Jaccard).
MEMBER_OVERLAP = 0.5
# Two outputs of the same kind pair up when their keys are at least this similar. Effects
# need a stricter match, because a wrong pair of effects hides an effect that blocks a merge.
OUTPUT_MATCH = 0.5
EFFECT_MATCH = 0.7

VERDICTS = ("equivalent", "guard-extension", "parameterizable", "effect-mismatch", "different", "structural")
KINDS = ("function", "method", "class")


@dataclass(frozen=True)
class Verdict:
    """The stage-2 result for a pair. `score` is the share of the output tokens in paired
    outputs, without the unpaired guards. `notes` has one line for each difference."""

    kind: str
    score: float
    notes: tuple[str, ...]


@dataclass(frozen=True)
class Match:
    """One reported pair: the stage-1 token score, the blocking reason and the verdict."""

    a: Unit
    b: Unit
    token_score: float
    reason: str
    verdict: Verdict

    @property
    def score(self) -> float:
        return self.verdict.score


def _type_eraser(units: list[Unit]) -> Callable[[str], str]:
    """Replace each class of `units` with "T" in a type text, so that `get(id) -> User`
    and `get(id) -> Order` share a key."""
    names = {u.qualname.rsplit(".", 1)[-1] for u in units if u.kind == "class"}
    if not names:
        return lambda text: text
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b")
    return lambda text: pattern.sub("T", text)


@cache
def _signature(a: tuple[str, ...], b: tuple[str, ...]) -> str | None:
    if Counter(a) == Counter(b):
        return "same"
    small, large = sorted((Counter(a), Counter(b)), key=lambda c: c.total())
    return "sub" if small <= large else None


def _relation(a: Unit, b: Unit, erase: Callable[[str], str]) -> str | None:
    """Why `a` and `b` are worth a comparison, or None."""
    if a.path == b.path and (a.qualname.startswith(b.qualname + ".") or b.qualname.startswith(a.qualname + ".")):
        return None  # One unit is nested in the other.
    if a.kind == "class":
        names_a, names_b = set(a.params), set(b.params)
        union = names_a | names_b
        return "shared-members" if union and len(names_a & names_b) / len(union) >= MEMBER_OVERLAP else None
    if a.returns == "?" and set(a.params + b.params) <= {"?"}:
        return "untyped"
    if a.returns == b.returns and (kind := _signature(a.params, b.params)):
        return f"{kind}-signature"
    if erase(a.returns) == erase(b.returns) and _signature(tuple(map(erase, a.params)), tuple(map(erase, b.params))):
        return "generic-signature"
    return None


def candidate_pairs(units: Iterable[Unit], min_tokens: int = 0) -> Iterator[tuple[Unit, Unit, str]]:
    """The pairs that share a return type (or are both classes), have a compatible
    signature and a similar size, with the reason of the pairing."""
    units = list(units)
    erase = cache(_type_eraser(units))
    buckets: defaultdict[str, list[Unit]] = defaultdict(list)
    for unit in units:
        if len(unit.tokens) >= min_tokens:
            buckets[erase(unit.returns)].append(unit)
    for bucket in buckets.values():
        # ponytail: inside one bucket the scan is O(n * window). A large untyped bucket
        # makes the window wide. Upgrade path: MinHash/LSH over token shingles.
        bucket.sort(key=lambda u: len(u.tokens))
        for i, a in enumerate(bucket):
            for b in bucket[i + 1:]:
                if len(a.tokens) < SIZE_RATIO * len(b.tokens):
                    break
                if reason := _relation(a, b, erase):
                    yield a, b, reason


def similarity(a: tuple[str, ...], b: tuple[str, ...], floor: float = 0.0) -> float:
    """The similarity of two token streams (0..1). 0.0 early when a cheap upper bound
    shows that the score is below `floor`."""
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < floor or matcher.quick_ratio() < floor:
        return 0.0
    return matcher.ratio()


def _flip(condition: str) -> str:
    return condition[4:] if condition.startswith("not ") else "not " + condition


def _keys(found: tuple[Output, ...]) -> list[tuple[str, ...]]:
    """The comparison key of each output: its slice and its path conditions. A condition
    that only says "the guard did not fire" is left out, so that an added guard does not
    change the key of the other outputs."""
    guarded = {_flip(c) for o in found if o.guard for c in o.conditions}
    return [o.tokens + tuple(t for c in o.conditions if c not in guarded for t in ("when", *c.split())) for o in found]


def _output_similarity(x: tuple[str, ...], y: tuple[str, ...], floor: float) -> float:
    ratio = similarity(x, y, floor)
    return ratio if ratio >= floor else 0.0


def compare_behavior(a: Unit, b: Unit) -> Verdict:
    """Pair the outputs of two functions and classify the differences."""
    out_a, out_b = a.frontend.outputs(a), b.frontend.outputs(b)
    keys_a, keys_b = _keys(out_a), _keys(out_b)
    ranked = sorted(
        (
            (_output_similarity(keys_a[i], keys_b[j], EFFECT_MATCH if x.kind == "effect" else OUTPUT_MATCH), i, j)
            for i, x in enumerate(out_a)
            for j, y in enumerate(out_b)
            if x.kind == y.kind
        ),
        reverse=True,
    )
    pairs: list[tuple[float, int, int]] = []
    for sim, i, j in ranked:
        if sim > 0 and all(i != p[1] and j != p[2] for p in pairs):
            pairs.append((sim, i, j))
    pairs.sort(key=lambda p: p[1])
    extra_a = [i for i in range(len(out_a)) if all(i != p[1] for p in pairs)]
    extra_b = [j for j in range(len(out_b)) if all(j != p[2] for p in pairs)]
    others = [o for o in [out_a[i] for i in extra_a] + [out_b[j] for j in extra_b] if not o.guard]

    notes = [f"{side} only: {found[k].text} (line {found[k].lineno})"
             for side, found, extra in (("a", out_a, extra_a), ("b", out_b, extra_b)) for k in extra]
    notes += [f"{out_a[i].kind} differs: line {out_a[i].lineno} vs line {out_b[j].lineno} (similarity {sim:.2f})"
              for sim, i, j in pairs if sim < 1.0]
    effect_order = [j for _, i, j in pairs if out_a[i].kind == "effect"]
    if effect_order != sorted(effect_order):
        notes.append("the side effects run in a different order")

    if effect_order != sorted(effect_order) or any(o.kind == "effect" for o in others):
        kind = "effect-mismatch"
    elif others:
        kind = "different"
    elif any(sim < 1.0 for sim, _, _ in pairs):
        kind = "parameterizable"
    elif extra_a or extra_b:
        kind = "guard-extension"
    else:
        kind = "equivalent"
    if kind == "equivalent":
        # Normalization hides constant values. Different values are parameters to extract.
        lit_a, lit_b = a.frontend.literal_values(a), b.frontend.literal_values(b)
        only_a, only_b = lit_a - lit_b, lit_b - lit_a
        if only_a or only_b:
            kind = "parameterizable"
            notes.append(f"constant values differ: {', '.join(sorted(only_a))} vs {', '.join(sorted(only_b))}")

    # Unpaired guards do not count: the kind reports them.
    total = sum(len(k) for k in keys_a + keys_b)
    total -= sum(len(keys_a[i]) for i in extra_a if out_a[i].guard)
    total -= sum(len(keys_b[j]) for j in extra_b if out_b[j].guard)
    paired = sum(sim * (len(keys_a[i]) + len(keys_b[j])) for sim, i, j in pairs)
    return Verdict(kind, round(paired / total, 3) if total else 1.0, tuple(notes))


def find_matches(units: Iterable[Unit], threshold: float = 0.8, min_tokens: int = 40) -> list[Match]:
    """The pairs with a verdict score of `threshold` or more, best first. Units with fewer
    than `min_tokens` tokens (stubs, one-line accessors) are ignored."""
    floor = min(PREFILTER, threshold)
    units = list(units)
    bags = {id(u): Counter(u.tokens) for u in units if len(u.tokens) >= min_tokens}
    matches = []
    for a, b, reason in candidate_pairs(units, min_tokens):
        common = (bags[id(a)] & bags[id(b)]).total()
        if 2 * common / (len(a.tokens) + len(b.tokens)) < floor:
            continue
        verdict = (Verdict("structural", round(similarity(a.tokens, b.tokens, floor), 3), ())
                   if a.kind == "class" else compare_behavior(a, b))
        # The full token score is slow, so it is computed only for a pair that stage 2
        # reports. It is a safety net for the code that stage 2 does not see.
        if verdict.score >= threshold and (token := similarity(a.tokens, b.tokens, floor)) >= floor:
            matches.append(Match(a, b, round(token, 3), reason, verdict))
    return sorted(matches, key=lambda m: (-m.score, -m.token_score))
