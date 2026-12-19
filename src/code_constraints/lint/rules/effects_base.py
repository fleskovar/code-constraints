"""Shared plumbing of the effects-engine rule types (`E-` keys).

Every behavioural rule reads one `BehaviourModel`, built once per `cdec check`
and kept in `RuleContext.memo`. Selectors follow the existing glob semantics
(`match_any_glob`) over function and class qualified names, plus
`context:<name>` for an execution context (spec 20.4).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from code_constraints.core.codebases import project_root
from code_constraints.core.model import SourceLocation
from code_constraints.lint.rules.base import (
    Rule,
    RuleContext,
    RuleSkipped,
    Violation,
    match_any_glob,
)

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.contexts import ContextMap
    from code_constraints.effects.model import Evidence, FunctionFacts


def behaviour(ctx: RuleContext) -> BehaviourModel:
    """The behaviour model of this run, built on first use."""
    from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour

    if ctx.source is None or not ctx.language:
        raise RuleSkipped("no source tree resolved")
    if ctx.language not in EFFECT_LANGUAGES:
        raise RuleSkipped(
            f"{ctx.language} has no effects walker yet; behavioural rules support "
            f"{', '.join(EFFECT_LANGUAGES)}"
        )
    model = ctx.memo.get("behaviour")
    if model is None:
        model = build_behaviour(ctx.source, ctx.language, None, ctx.config_dir)
        ctx.memo["behaviour"] = model
    return model


def contexts(ctx: RuleContext) -> ContextMap:
    from code_constraints.effects.contexts import load_contexts

    cmap = ctx.memo.get("contexts")
    if cmap is None:
        cmap = load_contexts(ctx.config_dir, behaviour(ctx).env.project)
        ctx.memo["contexts"] = cmap
    return cmap


def esd_for(ctx: RuleContext, qn: str) -> dict[str, Any] | None:
    """The ESD of one function, shared by every rule of the run. None when the
    function cannot be diagrammed (a body the binding cannot find)."""
    from code_constraints.effects.components import esd_cached
    from code_constraints.effects.esd import EsdError

    try:
        return esd_cached(behaviour(ctx), qn)
    except (EsdError, OSError, SyntaxError):
        return None


def traces_for(ctx: RuleContext, patterns: list[str]) -> Any:
    """The traces named by a rule's `traces:` (paths, globs or folders,
    relative to the project root), laid over the behaviour model. Shared by
    every rule of the run that names the same files. With no patterns, the
    `traces/` folder of the config folder."""
    from code_constraints.effects.traces import TraceFileError, trace_index

    base = project_root(ctx.config_dir) if ctx.config_dir else Path(".")
    if not patterns:
        patterns = [str((ctx.config_dir or Path(".cdec")) / "traces")]
    key = "traces:" + "|".join(patterns)
    idx = ctx.memo.get(key)
    if idx is None:
        try:
            idx = trace_index(behaviour(ctx), patterns, base)
        except (TraceFileError, OSError) as exc:
            raise RuleSkipped(str(exc)) from exc
        ctx.memo[key] = idx
    return idx


def enriched_esd(ctx: RuleContext, qn: str, patterns: list[str]) -> dict[str, Any] | None:
    """The ESD of `qn` with the traces laid over it (spec 14): observed
    provenance, `?` filled, hazards the traces demonstrate promoted."""
    idx = traces_for(ctx, patterns)
    if qn not in idx.by_fn:
        return esd_for(ctx, qn)
    key = f"enriched:{'|'.join(patterns)}:{qn}"
    if key not in ctx.memo:
        try:
            ctx.memo[key] = idx.enrich(qn)[0]
        except (OSError, SyntaxError):
            ctx.memo[key] = None
    doc: dict[str, Any] | None = ctx.memo[key]
    return doc


def component_graph(ctx: RuleContext) -> Any:
    from code_constraints.effects.components import component_graph as build

    return build(behaviour(ctx), contexts(ctx), "all")


def str_list(value: Any, name: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        raise ValueError(f"'{name}' must be a list")  # noqa: TRY004
    return [str(v) for v in value]


class EffectsRule(Rule):
    """Base of the rule types that read the behaviour model."""

    #: The key engine of every violation (`E-`).
    engine = "effects"

    def selected(self, ctx: RuleContext, selectors: list[str], f: FunctionFacts) -> bool:
        """`in:` selection: function or owning class globs, or `context:<name>`."""
        if not selectors:
            return True
        names = [f.qn, f.owner] if f.owner else [f.qn]
        for sel in selectors:
            if sel.startswith("context:"):
                if contexts(ctx).of(f.qn, f.owner) == sel[len("context:"):]:
                    return True
            elif any(match_any_glob(n, [sel]) for n in names):
                return True
        return False

    def violation(
        self,
        qualified_name: str,
        detail: str,
        message: str,
        *,
        file: str = "",
        line: int = 0,
        waivable: bool = True,
        **fmt: Any,
    ) -> Violation:
        return Violation(
            rule_id=self.rule_id,
            severity=self.severity,
            qualified_name=qualified_name,
            message=self.message_for(qualified_name=qualified_name, detail=detail, **fmt)
            or message,
            location=SourceLocation(file, line, line) if file else None,
            signature=detail,
            key_engine="effects",
            key_rule=self.type_name,
            waivable=waivable,
        )


def evidence_site(ev: Evidence, f: FunctionFacts) -> tuple[str, int]:
    """Where to point a finding about `f`: the direct site, or the call in `f`
    through which the effect arrives."""
    import re

    if not ev.via and ev.loc is not None:
        return ev.loc.file, ev.loc.line
    if ev.via:
        m = re.search(r"\(line (\d+)\)", ev.via[0])
        if m:
            return f.file, int(m.group(1))
    return f.file, f.line
