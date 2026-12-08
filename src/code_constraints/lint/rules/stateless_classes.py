"""Rule: the classes matched by a glob hold no state.

The `rules.yaml` side of `@stateless`. The requirement lives in the reviewed
`.cdec/` folder instead of on the class, so nobody can delete it from the code
by accident, and one entry can cover a whole package:

    - id: services-are-stateless
      type: stateless-classes
      classes: ["app.services.*"]
      mode: init            # strict | constants | init (default strict)
      deep: true            # default false
      allow: ["Clock"]      # types deep mode trusts

It runs the same checker as the tag (`code_constraints.enforce.stateless`), so
the two report the same things for the same class and mode. Its violations are
keyed under this entry (`V-`), the tag's under the conformance engine (`F-`):
when both cover a class, each reports on its own.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from code_constraints.core.model import DiffStatus, SourceLocation
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import (
    Rule,
    RuleContext,
    RuleSkipped,
    Violation,
    match_any_glob,
)

_OPTIONS = ("classes", "mode", "deep", "allow", "analysis")


@register("stateless-classes")
class StatelessClasses(Rule):
    """The classes whose qualified names match `classes` hold no state.

    Options:
      classes:  globs on the qualified class name. Required.
      mode:     strict (no attributes) | constants (constants only) |
                init (set at construction, never changed). Default strict.
      deep:     also require every held field's type to be stateless.
      allow:    type names deep mode trusts without proof.
      analysis: heuristic | effects (default heuristic). `effects` takes the
                writes from effect summaries (Python, C#, TypeScript), as
                `tag-conformance` does, so the rule and the tag agree; in a
                language with no effects walker it falls back to heuristic.

    Snapshot rule: checks every matching class. With `scope: diff` it checks
    only the classes that are new against the baseline.
    """

    default_scope = "snapshot"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        from code_constraints.enforce.stateless import spec_from_options

        unknown = sorted(set(self.options) - set(_OPTIONS))
        if unknown:
            raise ValueError(f"unknown option {unknown[0]!r}; the options are {', '.join(_OPTIONS)}")
        classes = self.options.get("classes")
        if isinstance(classes, str):
            classes = [classes]
        if not classes or not isinstance(classes, list):
            raise ValueError("'classes' must list at least one glob of qualified class names")
        self.classes = [str(c) for c in classes]
        self.spec = spec_from_options(self.options)
        from code_constraints.enforce.engine import ANALYSES

        self.analysis = str(self.options.get("analysis", "heuristic"))
        if self.analysis not in ANALYSES:
            raise ValueError(f"'analysis' must be one of {', '.join(ANALYSES)}; got {self.analysis!r}")

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        from code_constraints.lint.rules.tag_conformance import TAGGED_LANGUAGES

        if ctx.source is None or not ctx.language:
            raise RuleSkipped("no source tree resolved")
        if ctx.language not in TAGGED_LANGUAGES:
            raise RuleSkipped(
                f"{ctx.language} has no body analysis for stateless classes; supported: "
                f"{', '.join(TAGGED_LANGUAGES)}"
            )
        from code_constraints.enforce import stateless

        targets = {}
        for cls in ctx.project.iter_classes():
            qn = cls.qualified_name
            if cls.status == DiffStatus.REMOVED or self.is_ignored(qn):
                continue
            if not match_any_glob(qn, self.classes):
                continue
            if self.scope == "diff" and cls.status != DiffStatus.ADDED:
                continue
            targets[qn] = self.spec
        if not targets:
            return
        model = None
        if self.analysis == "effects":
            from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour

            if ctx.language in EFFECT_LANGUAGES:
                model = build_behaviour(ctx.source, ctx.language, None, ctx.config_dir)
        findings = stateless.check(
            ctx.source,
            ctx.language,
            ctx.project,
            targets,
            analysis="effects" if model is not None else "heuristic",
            model=model,
        )
        for finding in findings:
            location = (
                SourceLocation(file=finding.file, start_line=finding.line, end_line=finding.line)
                if finding.file
                else None
            )
            yield Violation(
                rule_id=self.rule_id,
                severity=self.severity,
                qualified_name=finding.qualified_name,
                message=self.message_for(
                    qualified_name=finding.qualified_name,
                    detail=finding.detail,
                    message=finding.message,
                )
                or finding.message.replace(
                    self.spec.label(),
                    f"stateless ({self.spec.label().removeprefix('@stateless(').rstrip(')')}) "
                    f"under rule '{self.rule_id}'",
                ),
                location=location,
                signature=finding.detail,
            )
