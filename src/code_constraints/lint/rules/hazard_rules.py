"""Rules over execution spines (spec 13, 20.4, 20.9).

Each of these builds the ESD of the functions it selects (shared across the
rules of one run) and reads its hazards, regions or steps:

* `forbidden-hazards` — a listed hazard is reported in a selected function;
* `require-guard` — every write to a lane sits inside a guard of that lane
  (a lock, a transaction), optionally of a given kind and strength;
* `max-spine-steps` — a selected function's spine has at most `max` steps.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.effects.hazards import HAZARD_KINDS
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, Violation, match_any_glob
from code_constraints.lint.rules.effects_base import (
    EffectsRule,
    behaviour,
    enriched_esd,
    esd_for,
    str_list,
)


@register("forbidden-hazards")
class ForbiddenHazards(EffectsRule):
    """Options:
      in:       function/class globs or `context:<name>` (default: every function).
      hazards:  hazard kinds that fail (required): held_value, exposure,
                dual_write, unobserved_future, held_resource, effect_outside_tx,
                unguaranteed_abandon, order_dependent_effects, retained_escape,
                overwritten_effect, wide_handle, reentrant_partial_state.
      traces:   OpenTelemetry trace files (paths, globs or folders, relative to
                the project root) laid over the spines: a hazard they
                demonstrate is reported as observed, with its severity raised.
      evidence: `any` (default) or `observed`: report only the hazards the
                traces demonstrate.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.selectors = str_list(self.options.get("in"), "in")
        self.hazards = str_list(self.options.get("hazards"), "hazards")
        bad = [h for h in self.hazards if h not in HAZARD_KINDS]
        if not self.hazards or bad:
            raise ValueError(f"'hazards' must be a non-empty list among "
                             f"{', '.join(HAZARD_KINDS)}; got {bad or 'nothing'}")
        self.traces = str_list(self.options.get("traces"), "traces")
        self.evidence = str(self.options.get("evidence") or "any")
        if self.evidence not in ("any", "observed"):
            raise ValueError("'evidence' must be 'any' or 'observed'")
        if self.evidence == "observed" and not self.traces:
            raise ValueError("'evidence: observed' needs 'traces'")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        for qn in model.functions():
            f = model.summaries[qn].facts
            if self.is_ignored(qn) or not self.selected(ctx, self.selectors, f):
                continue
            doc = enriched_esd(ctx, qn, self.traces) if self.traces else esd_for(ctx, qn)
            if doc is None:
                continue
            steps = {s["id"]: s for s in doc["steps"]}
            for h in doc.get("hazards") or []:
                if h["kind"] not in self.hazards:
                    continue
                observed = h.get("evidence") == "observed"
                if self.evidence == "observed" and not observed:
                    continue
                at = steps.get(h.get("from") or "") or steps.get(h.get("to") or "")
                line = (at or {}).get("loc", {}).get("line", f.line)
                lane = h.get("lane") or ""
                detail = f"{h['kind']}:{lane}:{h.get('target') or h.get('anomaly') or ''}"
                yield self.violation(
                    qn, detail.rstrip(":"),
                    f"{h['kind']} ({h['severity']}{', observed' if observed else ''}) "
                    f"in '{qn}': {h['message']}"
                    + (f" Fix: {h['fix']}" if h.get("fix") else "")
                    + f" Diagram: cdec esd {qn}",
                    file=f.file, line=line, function=qn, hazard=h["kind"],
                    hazard_severity=h["severity"], lane=lane,
                    evidence=h.get("evidence", "static"),
                )


@register("require-guard")
class RequireGuard(EffectsRule):
    """Options:
      lane:      diagram lane glob(s) whose writes need a guard (required), e.g. "db".
      guard:     guard kind: lock, transaction, semaphore, using (default: any).
      strength:  required strength text, e.g. SERIALIZABLE (default: any).
      in:        function/class globs or `context:<name>` (default: every function).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.lanes = str_list(self.options.get("lane") or self.options.get("lanes"), "lane")
        self.guard = str(self.options.get("guard") or "")
        self.strength = str(self.options.get("strength") or "")
        self.selectors = str_list(self.options.get("in"), "in")
        if not self.lanes:
            raise ValueError("'lane' must name at least one lane glob")

    def _covered(self, doc: dict[str, Any], i: int, lane: str) -> bool:
        pos = {s["id"]: k for k, s in enumerate(doc["steps"])}
        for r in doc.get("regions") or []:
            if r["kind"] != "guard" or r.get("lane") not in (lane, "?"):
                continue
            if not pos.get(r["first"], 10**6) <= i <= pos.get(r["last"], -1):
                continue
            if self.guard and r.get("guard") != self.guard:
                continue
            if self.strength and str(r.get("strength", "")).upper() != self.strength.upper():
                continue
            return True
        return False

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        for qn in model.functions():
            f = model.summaries[qn].facts
            if self.is_ignored(qn) or not self.selected(ctx, self.selectors, f):
                continue
            if not any(e.kind in ("W", "M") for e in model.summaries[qn].effects):
                continue
            doc = esd_for(ctx, qn)
            if doc is None:
                continue
            for i, s in enumerate(doc["steps"]):
                for m in s.get("messages") or []:
                    if m["kind"] not in ("write", "mutate") or m.get("via"):
                        continue
                    if not match_any_glob(m["lane"], self.lanes) or self._covered(doc, i, m["lane"]):
                        continue
                    need = " ".join(x for x in (self.guard or "guard", self.strength) if x)
                    yield self.violation(
                        qn, f"{m['lane']}:{s['label']}",
                        f"'{qn}' writes {m['lane']} at {s['id']} (`{s['label']}`) outside a "
                        f"{need} on {m['lane']}. Diagram: cdec esd {qn}",
                        file=f.file, line=s.get("loc", {}).get("line", f.line),
                        function=qn, lane=m["lane"], step=s["id"],
                    )
                    break


@register("max-spine-steps")
class MaxSpineSteps(EffectsRule):
    """Options:
      in:   function/class globs or `context:<name>` (default: every function).
      max:  the most steps a spine may have, entry included (required).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.selectors = str_list(self.options.get("in"), "in")
        if "max" not in self.options:
            raise ValueError("'max' is required")
        self.max = int(self.options["max"])

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        for qn in model.functions():
            f = model.summaries[qn].facts
            if self.is_ignored(qn) or not self.selected(ctx, self.selectors, f):
                continue
            doc = esd_for(ctx, qn)
            if doc is None or len(doc["steps"]) <= self.max:
                continue
            yield self.violation(
                qn, "steps",
                f"'{qn}' has {len(doc['steps'])} spine steps; at most {self.max}. "
                f"Diagram: cdec esd {qn}",
                file=f.file, line=f.line, function=qn, steps=len(doc["steps"]),
            )
