"""Relations between containers, from each container's effects (spec 21.2).

Each container with code gets its own behaviour model, in its own language,
and every direct effect on a resource lane becomes evidence of a relation:

| Lane | Relation | `via` |
|---|---|---|
| `db`, `cache`, a declared store lane | `data` to the store | the table (`target`) |
| `kafka`, `topic:<name>`, a declared broker lane | `async` to the broker (E produces, R consumes) | the topic |
| `http` | `sync` to the container whose host the URL names, or to the external host | the path |
| an SDK lane (`stripe`), a declared external lane | `sync` to the external system | |

A lane lands on a store or broker by, in order: a declared `stores:` entry; the
one host of the right kind the container's configuration names; the one store
or broker of the right kind in the system. An effect that lands nowhere —
an HTTP call to a URL built at run time, two databases and no hint — is listed
as unresolved, never guessed. Traces fill those (phase 7).

A container of multiplicity `N` runs every function `×N` in the hazard
analyses (spec 21.2): the rolled-up hazards see the replicas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

from code_constraints.effects.architecture.declared import Declared
from code_constraints.effects.architecture.discover import Container, discover, slug
from code_constraints.effects.model import is_state_lane

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

ARCHITECTURE_VERSION = "0.1"

#: lane -> store/broker categories it can land on
LANE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "db": ("sql", "document"),
    "cache": ("cache",),
    "kafka": ("kafka",),
    "amqp": ("amqp",),
    "rabbitmq": ("amqp",),
    "nats": ("nats",),
    "sqs": ("sqs",),
    "sns": ("sns",),
    "pubsub": ("pubsub",),
    "servicebus": ("servicebus",),
    "search": ("search",),
    "blob": ("blob",),
    "s3": ("blob",),
}
#: lanes of SDK clients the starter packs produce -> (label, hosts)
SDK_EXTERNALS: dict[str, tuple[str, tuple[str, ...]]] = {
    "stripe": ("Stripe", ("api.stripe.com",)),
}
_BROKER_CATEGORIES = ("kafka", "amqp", "nats", "sqs", "sns", "pubsub", "servicebus")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1")


@dataclass
class Relation:
    source: str
    target: str
    via: str
    style: str  # sync | async | data
    kinds: set[str] = field(default_factory=set)
    declared: bool = False
    derived: bool = False
    observed: bool | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    hazards: list[str] = field(default_factory=list)
    #: raw lane of the evidence (hazards roll up per lane)
    lanes: set[str] = field(default_factory=set)

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source, self.target, self.via)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"from": self.source, "to": self.target, "style": self.style,
                               "kinds": [k for k in ("R", "W", "E", "calls") if k in self.kinds]}
        if self.via:
            out["via"] = self.via
        out["declared"] = self.declared
        out["derived"] = self.derived
        if self.observed is not None:
            out["observed"] = self.observed
        out["evidence"] = sorted(self.evidence, key=lambda e: (e["container"], e["esd"],
                                                                e.get("line", 0)))
        if self.hazards:
            out["hazards"] = sorted(set(self.hazards))
        return out


@dataclass
class ArchitectureModel:
    root: Path
    systems: dict[str, dict[str, Any]] = field(default_factory=dict)
    containers: dict[str, Container] = field(default_factory=dict)
    relations: dict[tuple[str, str, str], Relation] = field(default_factory=dict)
    unresolved: list[dict[str, Any]] = field(default_factory=list)
    #: container id -> its behaviour model (containers with an effects walker)
    models: dict[str, BehaviourModel] = field(default_factory=dict, repr=False)
    #: container id -> why it has no behaviour model
    skipped: dict[str, str] = field(default_factory=dict)
    #: SDK lanes (`stripe`) -> the external system, added once a call uses it
    sdk: dict[str, Container] = field(default_factory=dict, repr=False)

    def relation(self, source: str, target: str, via: str, style: str) -> Relation:
        r = self.relations.get((source, target, via))
        if r is None:
            r = self.relations[(source, target, via)] = Relation(source, target, via, style)
        return r

    def to_json(self) -> dict[str, Any]:
        return {
            "version": ARCHITECTURE_VERSION,
            "systems": [self.systems[s] for s in sorted(self.systems)],
            "containers": [self.containers[c].to_json() for c in sorted(self.containers)],
            "relations": [self.relations[k].to_json() for k in sorted(self.relations)],
            "unresolved": sorted(self.unresolved, key=lambda u: (u["container"], u["esd"],
                                                                 u.get("line", 0))),
            "skipped": dict(sorted(self.skipped.items())),
        }


def build_architecture(root: Path, declared: Declared, config_dir: Path | None) -> ArchitectureModel:
    """Discover, apply the declared layer, derive relations, roll up hazards."""
    model = ArchitectureModel(root=Path(root).resolve())
    model.containers = discover(model.root)
    _apply_declared(model, declared)
    _behaviour(model, config_dir)
    for cid in sorted(model.models):
        _relations_of(model, cid)
    _roll_up(model)
    _mark_declared(model, declared)
    return model


# ------------------------------------------------------------------ declared layer


def _apply_declared(model: ArchitectureModel, declared: Declared) -> None:
    cs = model.containers
    for cid, spec in declared.containers.items():
        c = cs.get(cid)
        if c is None:
            path = str(spec.get("path") or "")
            c = cs[cid] = Container(cid, cid, str(spec.get("kind") or "service"), path=path,
                                    language=str(spec.get("language") or ""))
            c.hosts.add(cid)
            c.source(f"{declared.path.name if declared.path else 'architecture.yaml'}")
        for attr in ("label", "kind", "technology", "multiplicity", "system", "owner", "path",
                     "language"):
            if spec.get(attr):
                setattr(c, attr, str(spec[attr]))
        c.hosts.update(str(h) for h in spec.get("hosts") or [])
    for cid, spec in declared.stores.items():
        c = cs.get(cid)
        if c is None:
            c = cs[cid] = Container(cid, cid, str(spec.get("kind") or "store"))
            c.hosts.add(cid)
        c.lanes.extend(str(x) for x in spec.get("lanes") or [])
        if spec.get("label"):
            c.label = str(spec["label"])
        if spec.get("technology"):
            c.technology = str(spec["technology"])
    for lane, (label, hosts) in SDK_EXTERNALS.items():
        if lane not in declared.externals:
            declared_lane = any(lane in (s.get("lanes") or []) for s in declared.externals.values())
            if not declared_lane:
                ext = Container(lane, label, "external", hosts=set(hosts), lanes=[lane])
                ext.system = lane
                model.sdk[lane] = ext
    for cid, spec in declared.externals.items():
        c = cs.get(cid) or Container(cid, str(spec.get("label") or cid), "external")
        c.kind = "external"
        c.label = str(spec.get("label") or c.label)
        c.lanes.extend(str(x) for x in spec.get("lanes") or [])
        c.hosts.update(str(h) for h in spec.get("hosts") or [])
        c.system = cid
        cs[cid] = c
    default_system = next(iter(sorted(declared.systems)), "") or slug(model.root.name)
    for sid, spec in declared.systems.items():
        model.systems[sid] = {"id": sid, "label": str(spec.get("label") or sid),
                              "external": False, **({"owner": str(spec["owner"])}
                                                    if spec.get("owner") else {})}
    if default_system not in model.systems:
        model.systems[default_system] = {"id": default_system, "label": default_system,
                                         "external": False}
    for c in cs.values():
        if c.kind == "external":
            model.systems.setdefault(c.id, {"id": c.id, "label": c.label, "external": True})
        elif not c.system:
            c.system = default_system


def _mark_declared(model: ArchitectureModel, declared: Declared) -> None:
    for d in declared.relations:
        hits = [r for r in model.relations.values() if r.derived and
                d.matches(r.source, r.target, r.via)]
        for r in hits:
            r.declared = True
        if not hits:
            via = d.via if d.via not in (None, "*") else ""
            target = model.containers.get(d.target)
            style = _style_of(target) if target is not None else "sync"
            r = model.relation(d.source, d.target, via or "", style)
            r.declared = True
            r.kinds.update(d.kinds or ([] if style != "sync" else ["calls"]))


def _style_of(c: Container) -> str:
    return {"store": "data", "topic": "async"}.get(c.kind, "sync")


# ------------------------------------------------------------------ behaviour


def _behaviour(model: ArchitectureModel, config_dir: Path | None) -> None:
    from code_constraints.effects import EFFECT_LANGUAGES, build_behaviour

    for cid in sorted(model.containers):
        c = model.containers[cid]
        if c.kind in ("store", "topic", "external"):
            continue
        if not c.language:
            model.skipped[cid] = "no source code found"
            continue
        if c.language not in EFFECT_LANGUAGES:
            model.skipped[cid] = f"{c.language} has no effects walker"
            continue
        folder = model.root / c.path if c.path else model.root
        if not folder.is_dir():
            model.skipped[cid] = f"{c.path} does not exist"
            continue
        try:
            bm = build_behaviour(folder, c.language, None, config_dir)
        except (OSError, ValueError, SyntaxError) as exc:
            model.skipped[cid] = f"cannot analyse: {exc}"
            continue
        if c.multiplicity == "N":
            # replicas: every function may run concurrently with itself
            bm.library.multiplicity.setdefault("*", "N")
        model.models[cid] = bm


def _relations_of(model: ArchitectureModel, cid: str) -> None:
    bm = model.models[cid]
    c = model.containers[cid]
    for qn in sorted(bm.summaries):
        facts = bm.summaries[qn].facts
        for d in facts.direct:
            if d.kind not in ("R", "W", "E") or is_state_lane(d.lane) or d.lane in ("ambient",
                                                                                    "?"):
                continue
            file = f"{c.path}/{d.loc.file}" if c.path and d.loc else (d.loc.file if d.loc else "")
            ev = {"container": cid, "esd": qn, "step": "", "file": file,
                  "line": d.loc.line if d.loc else 0, "lane": d.lane, "provenance": "static"}
            landing = _land(model, c, d.lane, d.target)
            if landing is None:
                continue
            if isinstance(landing, str):  # unresolved, with the reason
                model.unresolved.append({**ev, "kind": d.kind, "target": d.target,
                                         "reason": landing})
                continue
            target, via, style = landing
            if target == cid:
                continue  # a service calling itself
            r = model.relation(cid, target, via, style)
            r.derived = True
            r.kinds.add("calls" if style == "sync" else d.kind)
            r.lanes.add(d.lane)
            if ev not in r.evidence:
                r.evidence.append(ev)


def _land(model: ArchitectureModel, c: Container, lane: str,
          target: str) -> tuple[str, str, str] | str | None:
    """Where an effect on `lane` lands: (container, via, style), a reason it
    cannot be placed, or None for a lane that stays inside the container."""
    cs = model.containers
    declared = [x for x in cs.values() if lane in x.lanes]
    if declared:
        hit = declared[0]
        return hit.id, _via(lane, target, hit), _style_of(hit)
    sdk = model.sdk.get(lane)
    if sdk is not None:
        cs.setdefault(sdk.id, sdk)
        model.systems.setdefault(sdk.id, {"id": sdk.id, "label": sdk.label, "external": True})
        return sdk.id, "", "sync"
    if lane == "http":
        return _http(model, c, target)
    if lane.startswith("topic:"):
        categories: tuple[str, ...] = _BROKER_CATEGORIES
        via = lane[len("topic:"):]
    elif lane in LANE_CATEGORIES:
        categories, via = LANE_CATEGORIES[lane], ""
    else:
        return None
    candidates = [x for x in cs.values() if x.category in categories]
    if not candidates:
        return f"no {'/'.join(categories)} store or broker found for lane '{lane}'"
    if len(candidates) > 1:
        named = [x for x in candidates if x.hosts & c.refs]
        if len(named) != 1:
            return (f"lane '{lane}' could land on {', '.join(sorted(x.id for x in candidates))}; "
                    f"declare it under `stores:`")
        candidates = named
    hit = candidates[0]
    return hit.id, via or _via(lane, target, hit), _style_of(hit)


def _via(lane: str, target: str, hit: Container) -> str:
    if lane.startswith("topic:"):
        return lane[len("topic:"):]
    target = (target or "").strip()
    if target in ("*", "?"):
        return ""
    return re.split(r"[\[\s(]", target, maxsplit=1)[0]


def _http(model: ArchitectureModel, c: Container, target: str) -> tuple[str, str, str] | str:
    url = (target or "").strip()
    if not url or url == "*" or "*" in url.split("/")[2:3]:
        return "the URL is built at run time"
    parsed = urlparse(url if "://" in url else f"http://{url}")
    host = (parsed.hostname or "").lower()
    if not host or host in _LOCAL_HOSTS:
        return f"the URL names no service host ({url})"
    path = parsed.path or "/"
    for x in model.containers.values():
        if host in {h.lower() for h in x.hosts} and x.kind != "external":
            return x.id, path, "sync"
    for x in list(model.containers.values()) + list(model.sdk.values()):
        if x.kind == "external" and host in {h.lower() for h in x.hosts}:
            model.containers.setdefault(x.id, x)
            model.systems.setdefault(x.id, {"id": x.id, "label": x.label, "external": True})
            return x.id, path, "sync"
    if "." not in host:
        return f"no container answers to host '{host}'"
    ext = model.containers.setdefault(host, Container(host, host, "external", hosts={host},
                                                      system=host))
    model.systems.setdefault(ext.id, {"id": ext.id, "label": ext.label, "external": True})
    return ext.id, path, "sync"


# ------------------------------------------------------------------ hazards and steps


def _roll_up(model: ArchitectureModel) -> None:
    """Each evidence gets its ESD step; each relation the hazards its evidence
    functions show on its lane (spec 21.2, "edge detail")."""
    from code_constraints.effects.components import esd_cached
    from code_constraints.effects.esd import EsdError

    for r in model.relations.values():
        for ev in r.evidence:
            bm = model.models.get(ev["container"])
            if bm is None:
                continue
            try:
                doc = esd_cached(bm, ev["esd"])
            except (EsdError, OSError, SyntaxError, ValueError):
                continue
            step = next((s for s in doc["steps"]
                         if s["loc"].get("line") == ev["line"] and s["kind"] != "entry"), None)
            if step is not None:
                ev["step"] = step["id"]
            for h in doc.get("hazards") or []:
                if h.get("lane") != ev["lane"] or h["severity"] not in ("error", "warning"):
                    continue
                steps = {h.get(k) for k in ("to", "from", "step")} - {None}
                if steps and ev["step"] and ev["step"] not in steps:
                    continue  # the hazard is about another step on the same lane
                r.hazards.append(f"{h['kind']}@{ev['esd']}")


__all__ = ["ARCHITECTURE_VERSION", "ArchitectureModel", "Relation", "build_architecture"]
