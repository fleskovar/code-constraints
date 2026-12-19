"""`.cdec/architecture.yaml` — the declared layer (spec 21.3).

Only the decisions are written down; everything else is derived:

```yaml
root: .                     # the repository, relative to the folder holding .cdec/
systems:
  shop: {label: Order platform, owner: team-platform}
containers:                 # optional: name, group or describe a container
  orders: {system: shop, owner: team-orders, label: Orders}
  legacy: {path: services/legacy, language: python, kind: service}   # declare one
stores:                     # which lanes land on which store or broker
  postgres: {lanes: [db]}
  kafka: {lanes: [kafka]}
externals:                  # external systems: SDK lanes and outbound hosts
  stripe: {label: Stripe, lanes: [stripe], hosts: [api.stripe.com]}
relations:                  # the allowed relations; every other one is undeclared
  - {from: orders, to: postgres, via: orders, kinds: [W], why: "ADR-12"}
  - {from: payments, to: stripe}                   # no via: any route
ownership:                  # data ownership: who may write a table or topic
  postgres/orders: orders
```
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from code_constraints.core.codebases import project_root

ARCHITECTURE_FILE = "architecture.yaml"
BASELINE_FILE = "architecture.json"
RELATION_KINDS = ("R", "W", "E", "calls")


class ArchitectureFileError(ValueError):
    pass


@dataclass
class DeclaredRelation:
    source: str
    target: str
    via: str | None = None  # None: any
    kinds: list[str] = field(default_factory=list)
    why: str = ""

    def matches(self, source: str, target: str, via: str) -> bool:
        return self.source == source and self.target == target and \
            (self.via is None or self.via in ("*", via))

    def to_yaml(self) -> dict[str, Any]:
        out: dict[str, Any] = {"from": self.source, "to": self.target}
        if self.via is not None:
            out["via"] = self.via
        if self.kinds:
            out["kinds"] = list(self.kinds)
        if self.why:
            out["why"] = self.why
        return out


@dataclass
class Declared:
    path: Path | None = None
    root: str = ""
    systems: dict[str, dict[str, Any]] = field(default_factory=dict)
    containers: dict[str, dict[str, Any]] = field(default_factory=dict)
    stores: dict[str, dict[str, Any]] = field(default_factory=dict)
    externals: dict[str, dict[str, Any]] = field(default_factory=dict)
    relations: list[DeclaredRelation] = field(default_factory=list)
    #: "store/via" (or "store") -> owning container
    ownership: dict[str, str] = field(default_factory=dict)

    @property
    def exists(self) -> bool:
        return self.path is not None


def load_declared(config_dir: Path | None) -> Declared:
    if config_dir is None:
        return Declared()
    path = Path(config_dir) / ARCHITECTURE_FILE
    if not path.is_file():
        return Declared()
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ArchitectureFileError(f"{ARCHITECTURE_FILE}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ArchitectureFileError(f"{ARCHITECTURE_FILE} must be a mapping")
    unknown = set(raw) - {"root", "systems", "containers", "stores", "externals", "relations",
                          "ownership"}
    if unknown:
        raise ArchitectureFileError(
            f"{ARCHITECTURE_FILE}: unknown section(s) {', '.join(sorted(unknown))}")
    out = Declared(path=path, root=str(raw.get("root") or ""))
    for section in ("systems", "containers", "stores", "externals"):
        value = raw.get(section) or {}
        if not isinstance(value, dict):
            raise ArchitectureFileError(f"{ARCHITECTURE_FILE}: '{section}' must be a mapping")
        setattr(out, section, {str(k): dict(v or {}) for k, v in value.items()})
    for i, item in enumerate(raw.get("relations") or []):
        if not isinstance(item, dict) or not item.get("from") or not item.get("to"):
            raise ArchitectureFileError(
                f"{ARCHITECTURE_FILE}: relation {i + 1} needs 'from' and 'to'")
        kinds = [str(k) for k in item.get("kinds") or []]
        bad = [k for k in kinds if k not in RELATION_KINDS]
        if bad:
            raise ArchitectureFileError(
                f"{ARCHITECTURE_FILE}: relation {i + 1}: unknown kind(s) {', '.join(bad)}; "
                f"use {', '.join(RELATION_KINDS)}")
        via = item.get("via")
        out.relations.append(DeclaredRelation(str(item["from"]), str(item["to"]),
                                              None if via is None else str(via), kinds,
                                              str(item.get("why") or "")))
    ownership = raw.get("ownership") or {}
    if not isinstance(ownership, dict):
        raise ArchitectureFileError(f"{ARCHITECTURE_FILE}: 'ownership' must be a mapping")
    out.ownership = {str(k): str(v) for k, v in ownership.items()}
    return out


def resolve_root(declared: Declared, config_dir: Path | None, fallback: Path | None) -> Path:
    """`root:` is relative to the folder that holds the config folder (the
    project root); without one, the project root; without a config folder, the
    fallback (a source tree)."""
    if config_dir is not None:
        base = project_root(Path(config_dir).resolve())
        if declared.root:
            p = Path(declared.root)
            return p if p.is_absolute() else (base / p).resolve()
        return base
    return Path(fallback or ".").resolve()


def render_declared(doc: dict[str, Any], root: str = "") -> str:
    """A first declared layer from a derived model (`cdec architecture --derive`):
    every derived relation is declared, so the next change shows as a diff."""
    systems = {s["id"]: {"label": s["label"]} for s in doc["systems"] if not s.get("external")}
    externals = {c["id"]: {"label": c["label"]} for c in doc["containers"]
                 if c["kind"] == "external"}
    relations = []
    for r in doc["relations"]:
        if not r.get("derived"):
            continue
        item: dict[str, Any] = {"from": r["from"], "to": r["to"]}
        if r.get("via"):
            item["via"] = r["via"]
        if r["kinds"]:
            item["kinds"] = r["kinds"]
        relations.append(item)
    body: dict[str, Any] = {}
    if root:
        body["root"] = root
    body["systems"] = systems
    if externals:
        body["externals"] = externals
    body["relations"] = relations
    body["ownership"] = {}
    header = (
        "# The declared layer of the solution architecture (spec 21.3), derived by\n"
        "# `cdec architecture --derive`. Every relation below was found in the code:\n"
        "# review it, delete what should not exist, and add `ownership:` for the data\n"
        "# only one container may write (\"postgres/orders: orders\").\n"
    )
    return header + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=100,
                                   default_flow_style=None)


__all__ = ["ARCHITECTURE_FILE", "BASELINE_FILE", "ArchitectureFileError", "Declared",
           "DeclaredRelation", "load_declared", "render_declared", "resolve_root"]
