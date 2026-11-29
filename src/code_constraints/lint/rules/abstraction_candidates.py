"""Rule: functions, methods and classes that are candidates for one shared abstraction.

This is the adapter for the abstraction engine (`code_constraints.abstraction`). Like
`tag-conformance`, it re-parses the source, so it needs `ctx.source` and
`ctx.language`. The engine stays an independent package with its own result rows; the
rule imports it lazily and turns each pair into a `Violation`.

A key names the pair, not the entry: `check` / `abstraction-candidates` / the two
qualified names in sorted order. Renaming the entry, or a change of the verdict or the
score, keeps an exception valid. An exception says "these two stay apart".
"""

from __future__ import annotations

from collections.abc import Iterable

from code_constraints.core.model import SourceLocation
from code_constraints.lint.rules import register
from code_constraints.lint.rules.base import Rule, RuleContext, RuleSkipped, Violation

TYPE_NAME = "abstraction-candidates"


@register(TYPE_NAME)
class AbstractionCandidates(Rule):
    """Options:
      threshold:   float, the minimum verdict score from 0 to 1 (default 0.8).
      min_tokens:  int, ignore units with fewer AST tokens: stubs, accessors (default 40).
      units:       optional list of function | method | class (default: all).
      verdicts:    optional list of equivalent | guard-extension | parameterizable |
                   effect-mismatch | different | structural (default: all).
    A pair is ignored when `ignore` matches either qualified name.
    """

    def check(self, ctx: RuleContext) -> Iterable[Violation]:
        if ctx.source is None or not ctx.language:
            raise RuleSkipped("no source tree resolved")
        from code_constraints import abstraction

        if ctx.language not in abstraction.languages():
            raise RuleSkipped(f"{ctx.language} has no abstraction profile")
        units = {str(k) for k in self.options.get("units") or []}
        verdicts = {str(v) for v in self.options.get("verdicts") or []}
        rows = abstraction.find_candidates(
            ctx.source,
            ctx.language,
            float(self.options.get("threshold", abstraction.DEFAULT_THRESHOLD)),
            int(self.options.get("min_tokens", abstraction.DEFAULT_MIN_TOKENS)),
        )
        for row in rows:
            a, b = row["a"], row["b"]
            if (units and a["kind"] not in units) or (verdicts and row["verdict"] not in verdicts):
                continue
            if self.is_ignored(a["qualname"]) or self.is_ignored(b["qualname"]):
                continue
            first, second = sorted((a, b), key=lambda side: side["qualname"])
            detail = "; ".join(row["notes"])
            default = (
                f"'{a['qualname']}' and '{b['qualname']}' ({b['path']}:{b['line']}) are "
                f"{row['verdict']} ({row['score']:.3f}, {row['reason']}). "
                + (f"{detail}. " if detail else "") + row["hint"]
            )
            yield Violation(
                rule_id=self.rule_id,
                severity=self.severity,
                qualified_name=first["qualname"],
                message=self.message_for(
                    a=a["qualname"], b=b["qualname"], verdict=row["verdict"], score=f"{row['score']:.3f}",
                    reason=row["reason"], notes=detail, hint=row["hint"],
                ) or default,
                location=SourceLocation(file=first["path"], start_line=first["line"], end_line=first["line"]),
                signature=second["qualname"],
                key_rule=TYPE_NAME,
            )
