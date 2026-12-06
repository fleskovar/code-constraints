"""Rules over the component graph (spec 19, 20.4, 20.9).

* `forbidden-interactions` — no edge from `from` to `to` with a listed kind:
  "the view never writes simulation state", whether it does so directly or
  through a handle it was given.
* `max-writers` — a lane has at most `max` distinct writer components.
* `context-boundaries` — no edge carries a listed overlay
  (`unguarded_write`, `held_read`, `retained_access`).

Selectors on components are globs over component ids (a class, or a canonical
lane such as `Game.SceneManager._entities`), `context:<name>` and
`subsystem:<namespace>`.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.effects.components import EDGE_KINDS, OVERLAYS, select
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import (
    EffectsRule,
    behaviour,
    component_graph,
    str_list,
)


def _site(edge: Any) -> tuple[str, int, str]:
    ev = min(edge.evidence, key=lambda e: (e["function"], e["line"]))
    return ev["file"], ev["line"], ev["function"]


@register("forbidden-interactions")
class ForbiddenInteractions(EffectsRule):
    """Options:
      from:   component selectors for the acting side (required).
      to:     component selectors for the side acted on (required).
      kinds:  edge kinds that fail: calls, R, W, M, E, new, holds (default: all).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.sources = str_list(self.options.get("from"), "from")
        self.targets = str_list(self.options.get("to"), "to")
        self.kinds = str_list(self.options.get("kinds"), "kinds") or list(EDGE_KINDS)
        bad = [k for k in self.kinds if k not in EDGE_KINDS]
        if not self.sources or not self.targets:
            raise ValueError("'from' and 'to' must each list at least one selector")
        if bad:
            raise ValueError(f"'kinds' must be among {', '.join(EDGE_KINDS)}; got {bad}")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        g = component_graph(ctx)
        found: dict[tuple[str, str], tuple[set[str], list[tuple[str, int, str]]]] = {}
        for (src, dst), e in g.edges.items():
            hit = e.kinds & set(self.kinds)
            if hit and select(g, self.sources, src) and select(g, self.targets, dst):
                kinds, sites = found.setdefault((src, dst), (set(), []))
                kinds |= hit
                sites.append(_site(e))
        for (src, dst), kinds, site in self._through_calls(ctx, g):
            had, sites = found.setdefault((src, dst), (set(), []))
            had |= kinds
            sites.append(site)
        for (src, dst), (kinds, sites) in sorted(found.items()):
            if self.is_ignored(src):
                continue
            hit = sorted(kinds, key=EDGE_KINDS.index)
            file, line, fn = min(sites, key=lambda x: (x[2], x[1]))
            a = g.components.get(src, {}).get("context", "")
            b = g.components.get(dst, {}).get("context", "")
            where = f", context {a} → {b}" if a and b and a != b else ""
            yield self.violation(
                src, f"{src}->{dst}:{','.join(hit)}",
                f"'{src}' {'/'.join(hit)} '{dst}'{where}: {fn} line {line}. "
                f"Diagram: cdec esd {fn}",
                file=file, line=line, source=src, target=dst, kinds=",".join(hit),
                function=fn,
            )

    def _through_calls(self, ctx: RuleContext, g: Any) -> Iterable[
            tuple[tuple[str, str], set[str], tuple[str, int, str]]]:
        """Effects on another component's state reached through a call: the UI
        asking `cart.add(...)` writes the cart as surely as `cart.total = 0`.
        The graph keeps only direct edges (the callee is the writer); the rule
        follows the chain, as spec 19.3 aggregates every ESD message."""
        import re

        from code_constraints.effects.components import _actor, _lane_owner

        wanted = {k for k in self.kinds if k in ("R", "W", "M", "E")}
        if not wanted:
            return
        model = behaviour(ctx)
        for qn in model.functions():
            f = model.summaries[qn].facts
            actor = _actor(model, qn)
            if not select(g, self.sources, actor):
                continue
            for key, lane, ev in model.effects_of(qn):
                if not ev.via or key.kind not in wanted or not lane or lane.startswith("?"):
                    continue
                if _lane_owner(model, lane) == actor or lane.startswith(actor + "."):
                    continue  # its own state, through its own helpers
                if not select(g, self.targets, lane):
                    continue
                m = re.search(r"line (\d+)", ev.via[0])
                yield (actor, lane), {key.kind}, (f.file, int(m.group(1)) if m else f.line, qn)
@register("max-writers")
class MaxWriters(EffectsRule):
    """Options:
      lane:  canonical lane glob(s) (default: every lane).
      max:   the most distinct writer components a lane may have (required).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.lanes = str_list(self.options.get("lane") or self.options.get("lanes"), "lane")
        if "max" not in self.options:
            raise ValueError("'max' is required")
        self.max = int(self.options["max"])

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        g = component_graph(ctx)
        writers: dict[str, dict[str, Any]] = {}
        for (src, dst), e in g.edges.items():
            if e.kinds & {"W", "M", "E"} and (not self.lanes or match_any_glob(dst, self.lanes)):
                writers.setdefault(dst, {})[src] = e
        for lane, by in sorted(writers.items()):
            if len(by) <= self.max or self.is_ignored(lane):
                continue
            file, line, _fn = _site(by[min(by)])
            yield self.violation(
                lane, f"writers:{len(by)}",
                f"'{lane}' has {len(by)} writer components ({', '.join(sorted(by))}); "
                f"at most {self.max} allowed. Writers: cdec effects who-writes {lane}",
                file=file, line=line, lane=lane, count=len(by), writers=", ".join(sorted(by)),
            )


@register("context-boundaries")
class ContextBoundaries(EffectsRule):
    """Options:
      forbid_overlays:  overlays that fail: unguarded_write, held_read,
                        retained_access (default [unguarded_write]).
      contexts:         only edges into or out of these contexts (default: all).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.overlays = str_list(self.options.get("forbid_overlays"), "forbid_overlays") or \
            ["unguarded_write"]
        bad = [o for o in self.overlays if o not in OVERLAYS]
        if bad:
            raise ValueError(f"'forbid_overlays' must be among {', '.join(OVERLAYS)}; got {bad}")
        self.contexts = str_list(self.options.get("contexts"), "contexts")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        g = component_graph(ctx)
        for (src, dst), e in sorted(g.edges.items()):
            if e.overlay not in self.overlays or self.is_ignored(src):
                continue
            a = g.components.get(src, {}).get("context", "")
            b = g.components.get(dst, {}).get("context", "")
            if self.contexts and a not in self.contexts and b not in self.contexts:
                continue
            file, line, fn = _site(e)
            kinds = ",".join(k for k in EDGE_KINDS if k in e.kinds)
            yield self.violation(
                src, f"{e.overlay}:{src}->{dst}",
                f"{e.overlay}: '{src}' → '{dst}' ({kinds})"
                + (f", context {a or '?'} → {b or '?'}" if a != b else "")
                + f": {fn} line {line}. Diagram: cdec esd {fn}",
                file=file, line=line, source=src, target=dst, overlay=e.overlay, function=fn,
            )
