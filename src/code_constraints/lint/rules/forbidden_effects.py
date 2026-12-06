"""Rule: selected functions must not have the listed effects (spec 20.4, 20.9).

`forbidden-effects` is the behavioural counterpart of the dependency rules: a
layer rule can forbid "the domain mentions the database package"; this one
forbids "the domain *does* I/O", whether the call names a database type or goes
through an injected service. Effects count directly and transitively — a domain
function that calls a helper that writes is a domain function that writes.

Unknown calls (`?`) are reported only with `unknown: true`: an unresolved call
is never treated as pure, but it is not a violation by default either, so a gap
in the library rules shows up as coverage debt rather than as noise.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import EffectsRule, behaviour, evidence_site, str_list

_KINDS = ("R", "W", "M", "E", "N")


@register("forbidden-effects")
class ForbiddenEffects(EffectsRule):
    """Options:
      in:              globs over function or class qualified names, or
                       `context:<name>` (default: every function).
      effects:         list of R, W, M, E, N — the kinds that must not occur.
      allow:           globs over canonical lanes that stay allowed
                       (e.g. ["log"] to let a pure layer log).
      allow_self:      bool — allow M on the owner's own fields (default false).
      transitive:      bool — count effects of callees (default true).
      min_resolution:  0 | 1 | 2 — ignore weaker evidence (default 0).
      unknown:         bool — also fail on unresolved calls (default false).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.selectors = str_list(self.options.get("in"), "in")
        self.kinds = [k.upper() for k in str_list(self.options.get("effects"), "effects")]
        bad = [k for k in self.kinds if k not in _KINDS]
        if not self.kinds or bad:
            raise ValueError("'effects' must be a non-empty list of R, W, M, E, N")
        self.allow = str_list(self.options.get("allow"), "allow")
        self.allow_self = bool(self.options.get("allow_self", False))
        self.transitive = bool(self.options.get("transitive", True))
        self.min_resolution = int(self.options.get("min_resolution", 0))
        self.unknown = bool(self.options.get("unknown", False))

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        for qn in model.functions():
            f = model.summaries[qn].facts
            if self.is_ignored(qn) or not self.selected(ctx, self.selectors, f):
                continue
            seen: set[tuple[str, str]] = set()
            for key, lane, ev in model.effects_of(
                qn, transitive=self.transitive, min_resolution=self.min_resolution
            ):
                kind = key.kind
                if kind == "?":
                    if not self.unknown:
                        continue
                elif kind not in self.kinds:
                    continue
                if self.allow and match_any_glob(lane, self.allow):
                    continue
                if self.allow_self and kind == "M" and key.lane == "self":
                    continue
                if (kind, lane) in seen:
                    continue
                seen.add((kind, lane))
                file, line = evidence_site(ev, f)
                what = "an unresolved call" if kind == "?" else f"{kind} on '{lane}'"
                yield self.violation(
                    qn,
                    f"{kind}:{lane}",
                    f"'{qn}' has {what}: {ev.chain()}. Diagram: cdec esd {qn}",
                    file=file,
                    line=line,
                    function=qn,
                    kind=kind,
                    lane=lane,
                    evidence=ev.chain(),
                )
