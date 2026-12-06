"""Architecture findings (spec 21.3, 21.4): drift between the derived view,
the declared layer and the pinned baseline.

| Category | Raised when | Element | Detail |
|---|---|---|---|
| `undeclared` | a derived relation matches no declared one | the source container | `from->to:via` |
| `undeclared-kind` | a declared relation is derived with a kind it does not list | the source | `from->to:via:K` |
| `stale` | a declared relation is never derived (nor observed) | the source | `from->to:via` |
| `ownership` | a container writes data another container owns | the writer | `store/via` |
| `hazard` | a relation's evidence shows a listed hazard | the source | `kind:from->to:via` |
| `new-container`, `removed-container` | against the baseline | the container | its id |
| `new-relation`, `removed-relation` | against the baseline | the source | `from->to:via` |

Details never carry line numbers, so keys survive unrelated edits.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from code_constraints.effects.architecture.declared import Declared
from code_constraints.effects.architecture.derive import ArchitectureModel, Relation

CATEGORIES = ("undeclared", "undeclared-kind", "stale", "ownership", "hazard", "new-container",
              "removed-container", "new-relation", "removed-relation", "unpredicted")


@dataclass(frozen=True)
class Finding:
    category: str
    element: str
    detail: str
    message: str


def edge(r: Relation | dict[str, Any]) -> str:
    if isinstance(r, Relation):
        source, target, via = r.source, r.target, r.via
    else:
        source, target, via = r["from"], r["to"], r.get("via", "")
    return f"{source}->{target}" + (f":{via}" if via else "")


def _where(r: Relation) -> str:
    ev = sorted(r.evidence, key=lambda e: (e["esd"], e.get("line", 0)))
    if not ev:
        return ""
    e = ev[0]
    more = f" (+{len(ev) - 1} more)" if len(ev) > 1 else ""
    return f" Evidence: {e['esd']} at {e['file']}:{e['line']}{more}."


def compare(model: ArchitectureModel, declared: Declared, baseline: dict[str, Any] | None = None,
            *, hazards: list[str] | tuple[str, ...] = ()) -> list[Finding]:
    out: list[Finding] = []
    rels = sorted(model.relations.values(), key=lambda r: r.key)
    if declared.exists:
        for r in rels:
            if (r.derived or r.observed) and not r.declared:
                out.append(Finding(
                    "undeclared", r.source, f"undeclared:{edge(r)}",
                    f"{r.source} → {r.target}{_via_text(r)} ({_kinds(r)}) is in the code but "
                    f"not in architecture.yaml.{_where(r)} Declare it with an owner's approval, "
                    f"or remove it."))
            elif (r.derived or r.observed) and r.declared:
                allowed = _declared_kinds(declared, r)
                extra = sorted(r.kinds - allowed) if allowed else []
                for k in extra:
                    out.append(Finding(
                        "undeclared-kind", r.source, f"undeclared-kind:{edge(r)}:{k}",
                        f"{r.source} → {r.target}{_via_text(r)} is declared for "
                        f"{', '.join(sorted(allowed))}, but the code also does {k}.{_where(r)}"))
            if r.declared and not r.derived and not r.observed:
                out.append(Finding(
                    "stale", r.source, f"stale:{edge(r)}",
                    f"{r.source} → {r.target}{_via_text(r)} is declared in architecture.yaml, "
                    f"but no code derives it: the documentation has drifted, or the code that "
                    f"used it was removed."))
        for r in rels:
            if not (r.derived or r.observed) or "W" not in r.kinds and "E" not in r.kinds:
                continue
            owner = declared.ownership.get(f"{r.target}/{r.via}") if r.via else None
            owner = owner or declared.ownership.get(r.target)
            if owner and owner != r.source:
                data = f"{r.target}/{r.via}" if r.via else r.target
                out.append(Finding(
                    "ownership", r.source, f"ownership:{data}",
                    f"{r.source} writes {data}, which only {owner} may write "
                    f"(architecture.yaml ownership).{_where(r)}"))
    for r in rels:
        if r.observed and not r.derived:
            out.append(Finding(
                "unpredicted", r.source, f"unpredicted:{edge(r)}",
                f"{r.source} → {r.target}{_via_text(r)} ({_kinds(r)}) ran in the traces, "
                f"but static analysis does not derive it.{_where(r)} Add a rule to "
                f".cdec/effects.yaml, or make the URL or table a literal."))
    if hazards:
        for r in rels:
            for h in sorted(set(r.hazards)):
                kind, _, fn = h.partition("@")
                if kind in hazards:
                    c = model.containers.get(r.source)
                    hint = f"cdec esd {fn}"
                    if c is not None and c.path:
                        hint += f" {c.path} --lang {c.language}"
                    out.append(Finding(
                        "hazard", r.source, f"hazard:{kind}:{edge(r)}",
                        f"{kind} on {r.source} → {r.target}{_via_text(r)}, rolled up from {fn}. "
                        f"`{hint}` shows the steps."))
    if baseline is not None:
        out.extend(_against_baseline(model, baseline))
    return out


def _against_baseline(model: ArchitectureModel, baseline: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    before = {c["id"]: c for c in baseline.get("containers") or []}
    now = model.containers
    for cid in sorted(set(now) - set(before)):
        if now[cid].kind == "external" and not any(r.target == cid and r.derived
                                                   for r in model.relations.values()):
            continue
        out.append(Finding("new-container", cid, f"new-container:{cid}",
                           f"New {now[cid].kind} '{cid}' since the architecture baseline."))
    for cid in sorted(set(before) - set(now)):
        out.append(Finding("removed-container", cid, f"removed-container:{cid}",
                           f"The {before[cid].get('kind', 'container')} '{cid}' of the "
                           f"architecture baseline is gone."))
    pinned = {(r["from"], r["to"], r.get("via", "")) for r in baseline.get("relations") or []
              if r.get("derived")}
    derived = {k: r for k, r in model.relations.items() if r.derived}
    for k in sorted(set(derived) - pinned):
        r = derived[k]
        out.append(Finding("new-relation", r.source, f"new-relation:{edge(r)}",
                           f"New relation {r.source} → {r.target}{_via_text(r)} ({_kinds(r)}) "
                           f"since the architecture baseline.{_where(r)}"))
    for k in sorted(pinned - set(derived)):
        e = edge({"from": k[0], "to": k[1], "via": k[2]})
        out.append(Finding("removed-relation", k[0], f"removed-relation:{e}",
                           f"The relation {k[0]} → {k[1]}{' via ' + k[2] if k[2] else ''} of "
                           f"the architecture baseline is no longer derived."))
    return out


def _declared_kinds(declared: Declared, r: Relation) -> set[str]:
    kinds: set[str] = set()
    for d in declared.relations:
        if d.matches(r.source, r.target, r.via):
            if not d.kinds:
                return set()  # any kind
            kinds.update(d.kinds)
    return kinds


def _via_text(r: Relation) -> str:
    return f" via {r.via}" if r.via else ""


def _kinds(r: Relation) -> str:
    return ",".join(k for k in ("R", "W", "E", "calls") if k in r.kinds) or r.style


def load_baseline(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def write_baseline(model: ArchitectureModel, path: Path) -> None:
    """The pinned view: containers and derived relations, without evidence
    lines (a refactor must not rewrite the baseline)."""
    doc = model.to_json()
    for r in doc["relations"]:
        r["evidence"] = sorted({e["esd"] for e in r["evidence"]})
    doc["relations"] = [r for r in doc["relations"] if r["derived"]]
    doc.pop("unresolved", None)
    doc.pop("skipped", None)
    for c in doc["containers"]:
        c["sources"] = sorted({s["file"] for s in c["sources"]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")


__all__ = ["CATEGORIES", "Finding", "compare", "edge", "load_baseline", "write_baseline"]
