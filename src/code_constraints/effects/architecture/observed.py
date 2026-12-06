"""Traces over the architecture view (spec 14, 21.2): observed relations.

A span from service `orders` (resource attribute `service.name`) that
writes a table, publishes to a topic or calls a host is a relation that ran.
It lands on a store, broker or container the same way a static effect does.
Then:

* a derived relation it confirms gets `observed: true`;
* one static analysis could not place (a URL built at run time) is filled:
  the unresolved item at the span's code location goes, and the relation is
  added as observed but not derived;
* a relation of a traced container that no trace shows gets `observed:
  false`, a coverage note.

`compare` reports observed relations that no code derives as `unpredicted`:
the static model misses something that runs.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from code_constraints.effects.architecture.discover import Container, slug
from code_constraints.effects.traces.observe import observe

if TYPE_CHECKING:
    from code_constraints.effects.architecture.declared import Declared
    from code_constraints.effects.architecture.derive import ArchitectureModel
    from code_constraints.effects.traces.otlp import Span


def _container_of(model: ArchitectureModel, service: str) -> Container | None:
    if not service:
        return None
    cs = model.containers
    for key in (service, slug(service)):
        if key in cs and cs[key].kind != "external":
            return cs[key]
    low = service.lower()
    for c in cs.values():
        if c.kind != "external" and low in (c.label.lower(), c.id.lower()):
            return c
    return None


def _store_of(model: ArchitectureModel, c: Container, category: str, lanes: tuple[str, ...]
              ) -> Container | None:
    declared = [x for x in model.containers.values() if set(x.lanes) & set(lanes)]
    if len(declared) == 1:
        return declared[0]
    cands = [x for x in model.containers.values() if x.category == category]
    if len(cands) > 1:
        cands = [x for x in cands if x.hosts & c.refs]
    return cands[0] if len(cands) == 1 else None


def _same_file(span_file: str, item_file: str, c: Container) -> bool:
    if not span_file or not item_file:
        return False
    rel = item_file[len(c.path) + 1:] if c.path and item_file.startswith(c.path + "/") \
        else item_file
    return any(span_file == f or span_file.endswith("/" + f) for f in (item_file, rel))


def apply_traces(model: ArchitectureModel, declared: Declared, spans: Iterable[Span]) -> int:
    """Lay spans over the view. Returns how many spans landed on a relation."""
    from code_constraints.effects.architecture.derive import _http, _style_of
    from code_constraints.effects.traces.observe import LANE_CATEGORIES

    landed = 0
    traced: set[str] = set()
    for span in spans:
        obs = observe(span)
        if obs is None:
            continue
        c = _container_of(model, span.service)
        if c is None:
            continue
        traced.add(c.id)
        if obs.category == "http":
            landing = _http(model, c, f"http://{obs.target}" if obs.target else "")
            if isinstance(landing, str):
                continue
            target, via, style = landing
        else:
            lanes = tuple(lane for lane, cats in LANE_CATEGORIES.items()
                          if obs.category in cats) + (obs.system,)
            store = _store_of(model, c, obs.category, lanes)
            if store is None:
                continue
            target, via, style = store.id, obs.target, _style_of(store)
        if target == c.id:
            continue
        r = model.relations.get((c.id, target, via))
        if r is None:
            r = model.relation(c.id, target, via, style)
            r.declared = any(d.matches(c.id, target, via) for d in declared.relations)
        r.observed = True
        r.kinds.add("calls" if style == "sync" else obs.kind)
        span_file = span.file
        ev: dict[str, Any] = {"container": c.id, "esd": span.function or span.name,
                              "step": "", "file": span_file, "line": span.line,
                              "lane": obs.category, "provenance": "observed"}
        before = len(model.unresolved)
        model.unresolved = [u for u in model.unresolved
                            if not (u["container"] == c.id and u.get("line") == span.line
                                    and _same_file(span_file, u.get("file", ""), c))]
        if len(model.unresolved) < before:
            ev["fills"] = "unresolved"
        if not any(e.get("provenance") == "observed" and e["esd"] == ev["esd"]
                   and e.get("line") == ev["line"] for e in r.evidence):
            r.evidence.append(ev)
        landed += 1
    for r in model.relations.values():
        if r.source in traced and r.observed is None and r.derived:
            r.observed = False
    return landed


__all__ = ["apply_traces"]
