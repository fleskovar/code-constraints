"""Rule: static and observed behaviour must agree (spec 14.4).

`trace-agreement` lays OpenTelemetry traces over the behaviour model and
reports where they disagree:

* `unpredicted` — a span shows an effect a resolved step does not have
  statically: a rule in `.cdec/effects.yaml` is missing or wrong;
* `unmatched` — a span in analysed code that no step accounts for: the code
  changed since the trace was recorded, or a step was merged;
* `filled` — a `?` step that the traces resolve: a rule would make it static;
* `unobserved` — an effect on a resource or queue that an observed function
  has statically but that no trace shows: a coverage note.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import RuleContext, Violation
from code_constraints.lint.rules.effects_base import (
    EffectsRule,
    behaviour,
    str_list,
    traces_for,
)

DEFAULT_CHECKS = ("unpredicted", "unmatched")


@register("trace-agreement")
class TraceAgreement(EffectsRule):
    """Options:
      traces:  OpenTelemetry trace files in OTLP/JSON: paths, globs or folders,
               relative to the project root (default: the `traces/` folder of
               `.cdec/`).
      checks:  categories to report: unpredicted, unmatched, filled,
               unobserved (default: unpredicted, unmatched).
      in:      function/class globs or `context:<name>` (default: every function).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        from code_constraints.effects.traces import CATEGORIES

        self.traces = str_list(self.options.get("traces"), "traces")
        self.checks = str_list(self.options.get("checks"), "checks") or list(DEFAULT_CHECKS)
        bad = [c for c in self.checks if c not in CATEGORIES]
        if bad:
            raise ValueError(f"unknown check(s) {', '.join(bad)}; use {', '.join(CATEGORIES)}")
        self.selectors = str_list(self.options.get("in"), "in")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        model = behaviour(ctx)
        idx = traces_for(ctx, self.traces)
        key = "trace-report:" + "|".join(self.traces)
        if key not in ctx.memo:
            ctx.memo[key] = idx.report()
        _docs, found = ctx.memo[key]
        for d in found:
            if d.category not in self.checks or self.is_ignored(d.element):
                continue
            facts = model.facts(d.element)
            if facts is not None and not self.selected(ctx, self.selectors, facts):
                continue
            yield self.violation(
                d.element, d.detail, f"{d.category} ({d.severity}): {d.message}",
                file=d.file, line=d.line, category=d.category,
            )
