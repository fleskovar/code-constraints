"""Rules about who writes state and who keeps handles (spec 18, 20.4, 20.9).

* `writers-only` — a lane may be written only by the listed functions or
  classes. "Only the simulation writes entities" is a statement about every
  writer in the codebase, which no single file shows; the effect index does.
* `no-retained-escape` — a handle of the listed types must not outlive the
  call that received it (`retained`), be sent to a queue or another thread
  (`published`), be captured by a closure, or be returned.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import EffectsRule, behaviour, str_list

_ESCAPES = ("argument", "retained", "returned", "captured", "published")


@register("writers-only")
class WritersOnly(EffectsRule):
    """Options:
      lane:   canonical lane glob(s), e.g. "Game.SceneManager._entities" or "db" (required).
      allow:  globs over function or class qualified names that may write it (required).
      kinds:  effect kinds that count as writing (default [W, M, E]).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.lanes = str_list(self.options.get("lane") or self.options.get("lanes"), "lane")
        self.allow = str_list(self.options.get("allow"), "allow")
        self.kinds = [k.upper() for k in str_list(self.options.get("kinds"), "kinds")] or \
            ["W", "M", "E"]
        if not self.lanes:
            raise ValueError("'lane' must name at least one canonical lane glob")
        if not self.allow:
            raise ValueError("'allow' must list the functions or classes that may write")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        seen: set[tuple[str, str]] = set()
        for lane in model.index.lanes():
            if not match_any_glob(lane, self.lanes):
                continue
            for a in model.index.by_lane[lane]:
                if a.kind not in self.kinds or a.evidence.via:
                    continue  # the direct writer is the one to name
                f = model.summaries[a.function].facts
                names = [a.function, f.owner] if f.owner else [a.function]
                if any(match_any_glob(n, self.allow) for n in names):
                    continue
                if self.is_ignored(a.function) or (a.function, lane) in seen:
                    continue
                seen.add((a.function, lane))
                ev = a.evidence
                yield self.violation(
                    a.function, f"{a.kind}:{lane}",
                    f"'{a.function}' writes '{lane}' ({a.kind}: {ev.text}), but only "
                    f"{', '.join(self.allow)} may. Writers: cdec effects who-writes {lane}",
                    file=ev.loc.file if ev.loc else f.file,
                    line=ev.loc.line if ev.loc else f.line,
                    function=a.function, lane=lane, kind=a.kind,
                )


@register("no-retained-escape")
class NoRetainedEscape(EffectsRule):
    """Options:
      of:      type globs whose handles must not escape (required), e.g. ["Game.Planner"].
      escape:  escape kinds that fail (default [retained, published]); any of
               argument, retained, returned, captured, published.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.of = str_list(self.options.get("of"), "of")
        self.escapes = str_list(self.options.get("escape"), "escape") or ["retained", "published"]
        bad = [e for e in self.escapes if e not in _ESCAPES]
        if not self.of:
            raise ValueError("'of' must list at least one type glob")
        if bad:
            raise ValueError(f"'escape' must be among {', '.join(_ESCAPES)}; got {bad}")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        from code_constraints.effects.components import _held_type

        model = behaviour(ctx)
        for qn in model.functions():
            if self.is_ignored(qn):
                continue
            f = model.summaries[qn].facts
            for esc in f.escapes:
                if esc.kind not in self.escapes:
                    continue
                held = _held_type(model, f, esc.what)
                if not held or not match_any_glob(held, self.of):
                    continue
                what = esc.what.replace("param:", "")
                yield self.violation(
                    qn, f"{esc.kind}:{held}:{what}",
                    f"'{qn}' lets a {held} handle ({what}) escape as {esc.kind}"
                    f"{f' into {esc.holder}' if esc.holder else ''} ({esc.text}). Holders: "
                    f"cdec effects who-holds {held}",
                    file=f.file, line=esc.line or f.line,
                    function=qn, type=held, escape=esc.kind, holder=esc.holder,
                )
