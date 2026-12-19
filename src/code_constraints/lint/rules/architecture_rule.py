"""Rule: the solution architecture must match its decisions (spec 21.3, 21.4).

The architecture view is derived from the repository — entry points, compose,
Kubernetes, Helm and Terraform files, and each container's effects. This rule
compares it with the declared layer (`.cdec/architecture.yaml`) and the pinned
baseline (`.cdec/architecture.json`), and reports architecture findings with
R- keys, like the reference gate:

- `undeclared`: a relation in the code that no declared relation allows;
- `undeclared-kind`: a declared relation used with a kind it does not list;
- `stale`: a declared relation no code derives;
- `ownership`: a write to data another container owns;
- `hazard`: a hazard listed in `hazards:` on a relation's evidence;
- `unpredicted`: with `traces:`, a relation that ran but no code derives;
- `new-container`, `removed-container`, `new-relation`, `removed-relation`:
  changes against the baseline. `cdec check --automatic-exceptions reference`
  re-pins it, so approving an architectural change is part of its pull request.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from code_constraints.core.codebases import project_root
from code_constraints.core.sources import SourceTree
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import Rule, RuleContext, RuleSkipped, Violation


@register("architecture")
class ArchitectureRule(Rule):
    """Options:
      checks:   which categories to report. Default: every category the
                declared layer and the baseline make possible.
      hazards:  hazard kinds rolled up onto relations to report, e.g.
                [dual_write, exposure]. Default: none (`forbidden-hazards`
                reports them per function).
      baseline: path of the pinned view, relative to the project root.
                Default: `.cdec/architecture.json`.
      traces:   OpenTelemetry trace files (paths, globs or folders, relative
                to the project root). Relations that ran are marked
                observed, unresolved URLs are filled, and a relation that
                ran but is not derived is reported as `unpredicted`.
    """

    supports_auto_accept = True

    def reference_path(self, ctx: RuleContext) -> Path:
        configured = self.options.get("baseline")
        if configured:
            base = project_root(ctx.config_dir) if ctx.config_dir else Path(".")
            path = Path(str(configured))
            return path if path.is_absolute() else base / path
        from code_constraints.effects.architecture import baseline_path

        return baseline_path(ctx.config_dir)

    def _derived(self, ctx: RuleContext) -> Any:
        from code_constraints.effects.architecture import (
            ArchitectureFileError,
            derive_architecture,
        )

        patterns = [str(x) for x in self.options.get("traces") or []]
        key = "architecture:" + "|".join(patterns)
        cached = ctx.memo.get(key)
        if cached is None:
            spans = None
            if patterns:
                from code_constraints.effects.traces import TraceFileError, expand, load_spans

                base = project_root(ctx.config_dir) if ctx.config_dir else Path(".")
                try:
                    files = expand(patterns, base)
                    if not files:
                        raise TraceFileError(f"no trace files match {', '.join(patterns)}")
                    spans = load_spans(files)
                except (TraceFileError, OSError) as exc:
                    raise RuleSkipped(str(exc)) from exc
            try:
                root = SourceTree.of(ctx.source).root if ctx.source else None
                cached = derive_architecture(ctx.config_dir, root, spans=spans)
            except ArchitectureFileError as exc:
                raise RuleSkipped(str(exc)) from exc
            ctx.memo[key] = cached
        return cached

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        from code_constraints.effects.architecture import CATEGORIES, compare, load_baseline

        model, declared = self._derived(ctx)
        baseline = load_baseline(self.reference_path(ctx))
        hazards = [str(h) for h in self.options.get("hazards") or []]
        if not declared.exists and baseline is None and not hazards and                 not self.options.get("traces"):
            raise RuleSkipped(
                "nothing to compare with: write .cdec/architecture.yaml "
                "(`cdec architecture --derive`) or pin a baseline "
                "(`cdec check --automatic-exceptions reference`)")
        checks = {str(c) for c in self.options.get("checks") or []}
        unknown = checks - set(CATEGORIES) - {"hazard"}
        if unknown:
            raise RuleSkipped(f"unknown check(s) {', '.join(sorted(unknown))}; "
                              f"use {', '.join(CATEGORIES)}")
        for f in compare(model, declared, baseline, hazards=hazards):
            if checks and f.category not in checks:
                continue
            if self.is_ignored(f.element):
                continue
            yield Violation(
                rule_id=self.rule_id,
                severity=self.severity,
                qualified_name=f.element,
                message=self.message_for(qualified_name=f.element, category=f.category,
                                         detail=f.detail, message=f.message) or f.message,
                signature=f.detail,
                key_engine="reference",
                key_rule=f.category,
            )

    def accept_current_state(
        self, ctx: RuleContext, *, force: bool = False, only: Sequence[str] = ()
    ) -> list[str]:
        """Pin the derived view as the new baseline."""
        from code_constraints.effects.architecture import write_baseline

        model, _declared = self._derived(ctx)
        path = self.reference_path(ctx)
        write_baseline(model, path)
        n = sum(1 for r in model.relations.values() if r.derived)
        return [f"  wrote {path} ({len(model.containers)} container(s), {n} relation(s))"]
