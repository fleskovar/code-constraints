"""The solution architecture view (spec 21): containers, stores, topics and
external systems, derived from code, configuration and deployment files.

    derive_architecture(config_dir, fallback_root) -> (model, declared)

- `discover.py` finds containers: entry points, compose, Kubernetes, Helm,
  Terraform.
- `derive.py` builds one behaviour model per container and turns resource
  effects into relations, with hazards rolled up from the evidence functions.
- `declared.py` reads `.cdec/architecture.yaml`, the declared layer.
- `compare.py` reports drift: undeclared and stale relations, ownership
  breaches, hazards, and changes against the pinned `.cdec/architecture.json`.
- `observed.py` lays OpenTelemetry traces over it: observed relations.
- `render.py` draws the view as text, JSON or SVG.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from code_constraints.effects.architecture.compare import (
    CATEGORIES,
    Finding,
    compare,
    load_baseline,
    write_baseline,
)
from code_constraints.effects.architecture.declared import (
    ARCHITECTURE_FILE,
    BASELINE_FILE,
    ArchitectureFileError,
    Declared,
    load_declared,
    render_declared,
    resolve_root,
)
from code_constraints.effects.architecture.derive import (
    ArchitectureModel,
    Relation,
    build_architecture,
)

if TYPE_CHECKING:
    from code_constraints.effects.traces.otlp import Span


def derive_architecture(
    config_dir: Path | None, fallback_root: Path | None = None, root: Path | None = None,
    spans: Iterable[Span] | None = None,
) -> tuple[ArchitectureModel, Declared]:
    """The derived view of the repository, with the declared layer applied,
    and the traces laid over it when `spans` are given."""
    cfg = Path(config_dir) if config_dir is not None and Path(config_dir).is_dir() else None
    declared = load_declared(cfg)
    where = Path(root) if root is not None else resolve_root(declared, cfg, fallback_root)
    model = build_architecture(where, declared, cfg)
    if spans is not None:
        from code_constraints.effects.architecture.observed import apply_traces

        apply_traces(model, declared, spans)
    return model, declared


def baseline_path(config_dir: Path | None) -> Path:
    return Path(config_dir or ".cdec") / BASELINE_FILE


__all__ = [
    "ARCHITECTURE_FILE", "BASELINE_FILE", "CATEGORIES", "ArchitectureFileError",
    "ArchitectureModel", "Declared", "Finding", "Relation", "baseline_path", "compare",
    "derive_architecture", "load_baseline", "load_declared", "render_declared",
    "write_baseline",
]
