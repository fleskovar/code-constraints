"""Traces: OpenTelemetry spans laid over the behaviour model (spec 14).

Static extraction says what can happen; a trace says what did. Enrichment
never adds steps: it marks what the traces confirm as observed, fills `?`
with what was observed under it, promotes hazards the traces demonstrate,
and reports where the two disagree.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from code_constraints.effects.traces.enrich import (
    CATEGORIES,
    SEVERITY,
    Disagreement,
    Hit,
    TraceIndex,
    call_name,
)
from code_constraints.effects.traces.observe import Observation, observe
from code_constraints.effects.traces.otlp import Span, TraceFileError, expand, load_spans

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel


def trace_index(model: BehaviourModel, patterns: list[str], base: Path) -> TraceIndex:
    """Load the trace files named by `patterns` (paths, globs or folders,
    relative to `base`) and lay them over `model`."""
    files = expand(patterns, base)
    if not files:
        raise TraceFileError(f"no trace files match {', '.join(patterns)} (under {base})")
    return TraceIndex(model, load_spans(files))


__all__ = ["CATEGORIES", "SEVERITY", "Disagreement", "Hit", "Observation", "Span",
           "TraceFileError", "TraceIndex", "call_name", "expand", "load_spans", "observe",
           "trace_index"]
