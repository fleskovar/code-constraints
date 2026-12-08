"""Tag conformance through effect summaries (proposal 4.5).

The conformance engine (`F-` keys) delegates four tags here when a project opts
in with `tag-conformance` `analysis: effects`:

* `@immutable` — no `M` on the class's fields outside construction, from anyone:
  the owner's methods (`self.items.append(x)`) and other classes
  (`receipt.total = 0`) alike;
* `@no_side_effects` — no R, W, E or N, and no M outside locals, directly or
  through any callee;
* `@factory` and `@no_instantiation` — against constructions resolved by type
  (`cls()`, aliases, module-qualified constructors), not by capitalisation.

Three new tags are always checked where a walker exists, because nothing older
depends on them: `@pure` (no effects at all, and no unknown calls either),
`@effects(reads=, writes=, emits=)`, compared with the inferred signature so the
declaration cannot drift, and `@spine(allow=, forbid=)`: the lanes a watched
function may touch and the hazards its spine must not show. (`@spine(locked=)`
is rule `spine-lock`: its ledger lives in rules.yaml.)

Findings equivalent to the heuristic's keep its detail format (`func.field`,
`func->Type`), so a granted exception keeps its key across the switch.
"""

from __future__ import annotations

import ast
import re
from typing import Any

from code_constraints.core.model import Class, Project
from code_constraints.effects import BehaviourModel
from code_constraints.effects.model import FunctionFacts
from code_constraints.enforce.model import Finding
from code_constraints.lint.rules.base import match_any_glob

IMMUTABLE = "immutable"
NO_SIDE_EFFECTS = "no-side-effects"
FACTORY = "factory"
NO_INSTANTIATION = "no-instantiation"
PURE = "pure"
EFFECTS = "effects"
OWNS = "owns"
INVARIANT = "invariant"
SPINE = "spine"

#: The tags whose heuristic check this module replaces under `analysis: effects`.
DELEGATED = frozenset({IMMUTABLE, NO_SIDE_EFFECTS, FACTORY, NO_INSTANTIATION})
#: The tags only this module checks.
EFFECT_TAGS = frozenset({PURE, EFFECTS, OWNS, INVARIANT, SPINE})


def tag_findings(
    model: BehaviourModel, project: Project, *, delegated: bool = True
) -> list[Finding]:
    out: list[Finding] = []
    classes = {c.qualified_name: c for c in project.iter_classes()}
    if delegated:
        out.extend(_immutable(model, classes))
        out.extend(_side_effects(model, NO_SIDE_EFFECTS))
        out.extend(_constructions(model, project, classes))
    out.extend(_side_effects(model, PURE))
    out.extend(_declared_effects(model))
    out.extend(_owns(model, classes))
    out.extend(_invariants(model, classes))
    out.extend(_spines(model))
    return out


def has_effect_tags(project: Project) -> bool:
    return any(
        r.name in EFFECT_TAGS
        for c in project.iter_classes()
        for r in [*c.rules, *(r for op in c.operations for r in op.rules)]
    )


# ---------------------------------------------------------------- immutable


def field_mutations(
    model: BehaviourModel,
    owners: set[str],
    *,
    static_in_constructor: bool = False,
    nested: bool = False,
) -> list[tuple[str, str, FunctionFacts, Any, bool, bool]]:
    """Every direct `M` effect on a field of a class in `owners`, outside the
    constructors of that class and its subclasses:
    `(owner class, field, writer facts, evidence, own, static)`. `own` is True
    when the writer is a method of the class (or a subclass); `static` when the
    field is class-level. With `static_in_constructor`, a constructor's write to
    a class-level field is kept: initialising an instance does not set it.
    With `nested`, a write below a field (`p.items.length = 0`,
    `p.box.value = 1`) counts as a change of the field it starts at."""
    out: list[tuple[str, str, FunctionFacts, Any, bool, bool]] = []
    if not owners:
        return out
    for qn in model.functions():
        s = model.summaries[qn]
        f = s.facts
        for key, ev in s.effects.items():
            if key.kind != "M" or ev.via:
                continue  # direct only: a caller is not the writer
            lane = model.canonical(key)
            owner_cls, _, fld = lane.rpartition(".")
            if nested and key.owner in owners and key.target and (
                key.lane in ("self", "obj") or key.lane.startswith(("param:", "static:"))
            ):
                # Attribute the write to the field it starts at, before the
                # lane is resolved through that field's type.
                owner_cls, fld = key.owner, key.target.split(".", 1)[0]
            if owner_cls not in owners:
                continue
            static = key.lane.startswith("static:")
            if (
                f.is_constructor
                and f.owner
                and model.env.is_subclass(f.owner, owner_cls)
                and not (static and static_in_constructor)
            ):
                continue
            own = bool(f.owner) and model.env.is_subclass(f.owner, owner_cls)
            out.append((owner_cls, fld, f, ev, own, static))
    return out


def _immutable(model: BehaviourModel, classes: dict[str, Class]) -> list[Finding]:
    tagged = {qn for qn, c in classes.items() if any(r.name == IMMUTABLE for r in c.rules)}
    out: list[Finding] = []
    for owner_cls, fld, f, ev, own, _static in field_mutations(model, tagged):
        line = ev.loc.line if ev.loc else f.line
        file = ev.loc.file if ev.loc else f.file
        if own:
            detail = f"{f.name}.{fld}"
            message = (
                f"'{owner_cls}' is @immutable but '{f.name}' changes field "
                f"'self.{fld}' outside construction ({ev.text})."
            )
        else:
            detail = f"{f.qn}.{fld}"
            message = (
                f"'{owner_cls}' is @immutable but '{f.qn}' changes its field "
                f"'{fld}' ({ev.text})."
            )
        out.append(Finding(IMMUTABLE, owner_cls, message, file, line, detail))
    return _dedupe(out)


# ---------------------------------------------------------------- side effects


def _side_effects(model: BehaviourModel, tag: str) -> list[Finding]:
    out: list[Finding] = []
    for qn in model.functions():
        f = model.summaries[qn].facts
        if tag not in f.tags:
            continue
        allow = _str_list(f.tags[tag].get("allow", "") or f.tags[tag].get("Allow", ""))
        grouped: dict[tuple[str, str], tuple[str, int, str]] = {}
        for key, lane, ev in model.effects_of(qn):
            if key.kind == "?" and tag != PURE:
                continue
            if allow and match_any_glob(lane, allow):
                continue
            line = ev.loc.line if ev.loc and not ev.via else _entry_line(ev, f)
            grouped.setdefault((key.kind, lane), (ev.chain(), line, ev.loc.file if ev.loc and not ev.via else f.file))
        for (kind, lane), (chain, line, file) in sorted(grouped.items()):
            what = "an unresolved call" if kind == "?" else f"effect {kind} on '{lane}'"
            label = "@pure" if tag == PURE else "@no_side_effects"
            out.append(
                Finding(
                    tag,
                    f.owner or f.qn,
                    f"'{f.qn}' is tagged {label} but has {what}: {chain}. "
                    f"Diagram: cdec esd {f.qn}",
                    file,
                    line,
                    f"{f.name}:{kind}:{lane}",
                )
            )
    return out


def _entry_line(ev: object, f: FunctionFacts) -> int:
    via = getattr(ev, "via", ())
    if via:
        m = re.search(r"\(line (\d+)\)", via[0])
        if m:
            return int(m.group(1))
    return f.line


# ---------------------------------------------------------------- @effects


def _declared_effects(model: BehaviourModel) -> list[Finding]:
    out: list[Finding] = []
    for qn in model.functions():
        f = model.summaries[qn].facts
        if EFFECTS not in f.tags:
            continue
        kw = {k.lower(): v for k, v in f.tags[EFFECTS].items()}
        declared = {
            "R": _lanes(kw.get("reads", "")),
            "W": _lanes(kw.get("writes", "")),
            "E": _lanes(kw.get("emits", "")),
        }
        declared["M"] = declared["W"]
        nondet = kw.get("nondeterministic", "").strip().lower() in ("true", "1")
        inferred: dict[str, set[str]] = {}
        evidence: dict[tuple[str, str], str] = {}
        for key, lane, ev in model.effects_of(qn):
            if key.kind == "?":
                continue
            inferred.setdefault(key.kind, set()).add(lane)
            evidence.setdefault((key.kind, lane), ev.chain())
        for kind, lanes in sorted(inferred.items()):
            for lane in sorted(lanes):
                if kind == "N" and nondet:
                    continue
                if kind != "N" and declared.get(kind) and match_any_glob(lane, declared[kind]):
                    continue
                out.append(
                    Finding(
                        EFFECTS, f.owner or f.qn,
                        f"'{f.qn}' declares @effects but also has {kind} on '{lane}', "
                        f"which the tag does not list: {evidence[(kind, lane)]}.",
                        f.file, f.line, f"{f.name}:undeclared:{kind}:{lane}",
                    )
                )
        for kind, globs in (("R", declared["R"]), ("W", declared["W"]), ("E", declared["E"])):
            kinds = ("W", "M") if kind == "W" else (kind,)
            have = set().union(*(inferred.get(k, set()) for k in kinds))
            for glob in globs:
                if not any(match_any_glob(lane, [glob]) for lane in have):
                    out.append(
                        Finding(
                            EFFECTS, f.owner or f.qn,
                            f"'{f.qn}' declares @effects {kind} on '{glob}', but no such "
                            f"effect is inferred: the declaration is stale.",
                            f.file, f.line, f"{f.name}:stale:{kind}:{glob}",
                        )
                    )
    return out


def _lanes(text: str) -> list[str]:
    """Declared lanes, with targets dropped: `orders[*]` is lane `orders`."""
    return [re.sub(r"\[.*\]$", "", x).strip() for x in _str_list(text) if x.strip()]


# ---------------------------------------------------------------- @spine


def _spines(model: BehaviourModel) -> list[Finding]:
    """`@spine(allow=[...])`: every effect of the function, directly or through
    any callee, is on an allowed lane. `@spine(forbid=[...])`: its spine shows
    none of these hazards. Unresolved calls are not reported here, as for
    `@no_side_effects`: the spine draws them as `?`."""
    from code_constraints.effects.components import esd_cached
    from code_constraints.effects.spine import tagged

    out: list[Finding] = []
    for qn, tag in tagged(model).items():
        f = model.summaries[qn].facts
        title = f"@spine \"{tag.name}\"" if tag.name else "@spine"
        if tag.allow:
            grouped: dict[tuple[str, str], tuple[str, int, str]] = {}
            for key, lane, ev in model.effects_of(qn):
                if key.kind == "?" or match_any_glob(lane, tag.allow):
                    continue
                line = ev.loc.line if ev.loc and not ev.via else _entry_line(ev, f)
                file = ev.loc.file if ev.loc and not ev.via else f.file
                grouped.setdefault((key.kind, lane), (ev.chain(), line, file))
            for (kind, lane), (chain, line, file) in sorted(grouped.items()):
                out.append(Finding(
                    SPINE, f.owner or f.qn,
                    f"'{f.qn}' is tagged {title} with allow={sorted(tag.allow)}, but has "
                    f"effect {kind} on '{lane}': {chain}. Diagram: cdec esd {f.qn}",
                    file, line, f"{f.name}:outside:{kind}:{lane}",
                ))
        if tag.forbid:
            doc = esd_cached(model, qn)
            for h in doc.get("hazards") or []:
                kind = str(h.get("kind", ""))
                if kind not in tag.forbid and str(h.get("anomaly", "")) not in tag.forbid:
                    continue
                step = next((s for s in doc.get("steps") or [] if s.get("id") == h.get("from")), None)
                line = int((step or {}).get("loc", {}).get("line") or f.line)
                out.append(Finding(
                    SPINE, f.owner or f.qn,
                    f"'{f.qn}' is tagged {title} with forbid={sorted(tag.forbid)}, but its "
                    f"spine shows {kind} on '{h.get('lane', '')}': {h.get('message', '')} "
                    f"Diagram: cdec esd {f.qn}",
                    f.file, line, f"{f.name}:hazard:{kind}:{h.get('lane', '')}",
                ))
    return _dedupe(out)


# ---------------------------------------------------------------- constructions


def _constructions(
    model: BehaviourModel, project: Project, classes: dict[str, Class]
) -> list[Finding]:
    factory_index: dict[str, set[str]] = {}
    for c in project.iter_classes():
        for rule in [*c.rules, *(r for op in c.operations for r in op.rules)]:
            if rule.name != FACTORY:
                continue
            created = rule.kwargs.get("creates", "") or rule.kwargs.get("Creates", "")
            for t in _str_list(created):
                factory_index.setdefault(t.rsplit(".", 1)[-1], set()).add(c.name)

    out: list[Finding] = []
    for qn in model.functions():
        f = model.summaries[qn].facts
        if not f.constructions:
            continue
        owner_cls = classes.get(f.owner)
        allow: set[str] | None = None
        if NO_INSTANTIATION in f.tags:
            allow = _str_list(f.tags[NO_INSTANTIATION].get("allow", "")
                              or f.tags[NO_INSTANTIATION].get("Allow", ""))
        elif owner_cls is not None:
            tag = next((r for r in owner_cls.rules if r.name == NO_INSTANTIATION), None)
            if tag is not None:
                allow = _str_list(tag.kwargs.get("allow", "") or tag.kwargs.get("Allow", ""))
        element = f.owner or f.name
        owner_short = owner_cls.name if owner_cls is not None else None
        for con in f.constructions:
            if allow is not None and con.type_name not in allow and con.type_qn not in allow:
                out.append(
                    Finding(
                        NO_INSTANTIATION, element,
                        f"'{element}.{f.name}' is tagged @no_instantiation but constructs "
                        f"'{con.type_qn or con.type_name}'.",
                        f.file, con.line, f"{f.name}->{con.type_name}",
                    )
                )
            designated = factory_index.get(con.type_name)
            if designated is not None and owner_short not in designated:
                allowed = ", ".join(sorted(designated)) or "(none)"
                out.append(
                    Finding(
                        FACTORY, element,
                        f"'{element}.{f.name}' constructs '{con.type_qn or con.type_name}' outside "
                        f"its designated factory ({allowed}).",
                        f.file, con.line, f"{f.name}->{con.type_name}",
                    )
                )
    return out


# ---------------------------------------------------------------- owns, invariant


def _tag_texts(cls: Class, tag: str) -> list[str]:
    out = []
    for r in cls.rules:
        if r.name == tag:
            out += [v.strip().strip("'\"") for v in [*r.args, *r.kwargs.values()] if v.strip()]
    return out


def _owns(model: BehaviourModel, classes: dict[str, Class]) -> list[Finding]:
    """`@owns("lane")`: only the class (and its subclasses) writes the lane. A
    bare field name means the class's own field; anything else is a canonical
    lane glob (`db`, `Game.SceneManager._entities`)."""
    owned: list[tuple[str, str]] = []
    for qn, cls in classes.items():
        fields = {a.name for a in cls.attributes}
        for text in _tag_texts(cls, OWNS):
            bare = "." not in text and "*" not in text and text in fields
            owned.append((qn, f"{qn}.{text}" if bare else text))
    if not owned:
        return []
    out: list[Finding] = []
    for fqn in model.functions():
        s = model.summaries[fqn]
        f = s.facts
        for key, ev in s.effects.items():
            if key.kind not in ("W", "M", "E") or ev.via:
                continue
            lane = model.canonical(key)
            for owner, glob in owned:
                if not match_any_glob(lane, [glob]):
                    continue
                if f.owner and model.env.is_subclass(f.owner, owner):
                    continue
                out.append(Finding(
                    OWNS, owner,
                    f"'{owner}' owns '{glob}', but '{fqn}' writes '{lane}' ({ev.text}).",
                    ev.loc.file if ev.loc else f.file, ev.loc.line if ev.loc else f.line,
                    f"{fqn}->{lane}",
                ))
    return _dedupe(out)


def _invariants(model: BehaviourModel, classes: dict[str, Class]) -> list[Finding]:
    """`@invariant("count == len(commands)")`: a method that changes one of the
    named fields changes the others too (directly or through a callee)."""
    from code_constraints.effects.hazards import invariant_groups

    out: list[Finding] = []
    for qn in classes:
        groups = invariant_groups(model, qn)
        if not groups:
            continue
        for fqn in model.functions():
            f = model.summaries[fqn].facts
            if f.is_constructor or not f.owner or not model.env.is_subclass(f.owner, qn):
                continue
            changed = {
                model.canonical(key).rpartition(".")[2]
                for key, _lane, _ev in model.effects_of(fqn)
                if key.kind in ("W", "M") and key.lane == "self"
            }
            for text, names in groups:
                hit = changed & names
                if hit and hit != names:
                    missing = sorted(names - hit)
                    out.append(Finding(
                        INVARIANT, qn,
                        f"'{fqn}' changes {', '.join(sorted(hit))} but not "
                        f"{', '.join(missing)}, which `{text}` ties together.",
                        f.file, f.line, f"{f.name}:{text}",
                    ))
    return _dedupe(out)


# ---------------------------------------------------------------- helpers


def _str_list(text: str) -> set[str]:
    """A Python list/str literal, or the quoted strings of a C# array literal."""
    if not text:
        return set()
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        found = re.findall(r'"([^"]*)"', text)
        return set(found) if found else {text.strip()}
    if isinstance(value, (list, tuple, set)):
        return {str(v) for v in value}
    return {str(value)}


def _dedupe(findings: list[Finding]) -> list[Finding]:
    seen: set[tuple[str, str, str]] = set()
    out: list[Finding] = []
    for f in sorted(findings, key=lambda x: (x.rule, x.qualified_name, x.detail, x.line)):
        k = (f.rule, f.qualified_name, f.detail)
        if k in seen:
            continue
        seen.add(k)
        out.append(f)
    return out
