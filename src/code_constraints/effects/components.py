"""The component view (spec 19): who reads, writes, calls, creates and holds whom.

The graph is an aggregation of the effect summaries, never drawn by hand:

* a **component** is a canonical lane (`Game.SceneManager._entities`, `db`) or
  the owning type of a function (`Game.SceneManager`); module functions belong
  to their module;
* an **edge** goes from the component that acts (the function's owner) to the
  one it touches, labelled with the kinds of the direct effects behind it
  (`R`, `W`, `M`, `E`), plus `calls`, `new` and `holds`. A write a collaborator
  makes through an escaped handle (`planner.commands.append`) is the
  collaborator's edge, because the effect is direct in its body;
* every edge lists its evidence: the function and line of each effect.

Execution contexts come from `contexts:` in `rules.yaml` and `@context` tags
(`effects/contexts.py`). An edge is `crossContext` when its source and target
run in different contexts. Three overlays turn edges into findings:

* `unguarded_write` — a W or M edge that crosses contexts into a lane whose
  `resources:` guarantee is `none` or undeclared;
* `held_read` — an R edge whose value the reading function holds across a
  suspension while something else writes the lane (a `held_value` hazard);
* `retained_access` — a `holds` edge: a reference kept beyond the call.

Scopes (spec 19.4): `neighbourhood:<function>[:depth]`, `subsystem:<namespace>`,
`context:<name>`, `lane:<glob>`, or `all`.

A scope selects lines. `focused` selects boxes: it keeps the ones that a reader
needs, and folds what is inside a box into it, so a package can be one box next to
the classes that a text is about.

A model that has no code (a plan, a snapshot) has no effects. `structure_graph`
draws its components from the classes: who holds, uses and inherits from whom.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from code_constraints.effects.component_svg import render_svg
from code_constraints.lint.rules.base import match_any_glob

if TYPE_CHECKING:
    from code_constraints.core.model import Project
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.contexts import ContextMap

COMPONENTS_VERSION = "0.1"
EDGE_KINDS = ("calls", "R", "W", "M", "E", "new", "holds", "resumes")
#: What the lines of `structure_graph` add. No rule selects them: `EDGE_KINDS` is for rules.
STRUCTURE_KINDS = ("uses", "inherits")
_KIND_ORDER = (*EDGE_KINDS, *STRUCTURE_KINDS)
OVERLAYS = ("unguarded_write", "held_read", "retained_access")
_SAFE_GUARANTEES = ("single-writer", "serializable", "lock", "mutex", "snapshot",
                    "optimistic")


class ScopeError(ValueError):
    pass


@dataclass
class Edge:
    source: str
    target: str
    kinds: set[str] = field(default_factory=set)
    cross_context: bool = False
    overlay: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)

    def add(self, kind: str, function: str, file: str, line: int, text: str) -> None:
        self.kinds.add(kind)
        ev = {"function": function, "file": file, "line": line, "kind": kind, "text": text}
        if ev not in self.evidence:
            self.evidence.append(ev)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "from": self.source, "to": self.target,
            "kinds": [k for k in _KIND_ORDER if k in self.kinds],
            "crossContext": self.cross_context,
            "evidence": sorted(self.evidence, key=lambda e: (e["function"], e["line"], e["kind"])),
        }
        if self.overlay:
            out["overlay"] = self.overlay
        return out


@dataclass
class Graph:
    scope: str
    components: dict[str, dict[str, Any]] = field(default_factory=dict)
    edges: dict[tuple[str, str], Edge] = field(default_factory=dict)
    contexts: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Also show the components with no line (`structure_graph`).
    alone: bool = False

    def edge(self, source: str, target: str) -> Edge:
        e = self.edges.get((source, target))
        if e is None:
            e = self.edges[(source, target)] = Edge(source, target)
        return e

    def to_json(self) -> dict[str, Any]:
        used = {c for e in self.edges.values() for c in (e.source, e.target)}
        if self.alone and self.scope == "all":
            used |= set(self.components)
        comps = [self.components[c] for c in sorted(used) if c in self.components]
        ctx_ids = sorted({c["context"] for c in comps if c.get("context")})
        return {
            "version": COMPONENTS_VERSION,
            "scope": self.scope,
            "contexts": [self.contexts[c] for c in ctx_ids if c in self.contexts],
            "components": comps,
            "edges": [self.edges[k].to_json() for k in sorted(self.edges)],
        }


# ------------------------------------------------------------------ building


def _actor(model: BehaviourModel, qn: str) -> str:
    f = model.summaries[qn].facts
    return f.owner or qn.rsplit(".", 1)[0]


def _lane_owner(model: BehaviourModel, lane: str) -> str:
    """`Game.SceneManager._entities` -> `Game.SceneManager` (when that is a class)."""
    head = lane.rpartition(".")[0]
    while head:
        if head in model.env.classes:
            return head
        head = head.rpartition(".")[0]
    return ""


def _subsystem(qn: str) -> str:
    return qn.rpartition(".")[0]


def component_graph(model: BehaviourModel, contexts: ContextMap, scope: str = "all",
                    *, hazards: bool = True) -> Graph:
    full = _full_graph(model, contexts, hazards=hazards)
    return _scoped(model, full, scope)


def _full_graph(model: BehaviourModel, contexts: ContextMap, *, hazards: bool) -> Graph:
    cache_key = ("components", hazards)
    cached = model.__dict__.get("_component_cache", {}).get(cache_key)
    if cached is not None:
        return cached  # type: ignore[no-any-return]
    g = Graph("all")
    kinds = _lane_kinds(model)

    def ctx_of_class(cls: str) -> str:
        return contexts.of(cls, cls) if cls else ""

    def component(cid: str, kind: str, *, type_qn: str = "", context: str = "") -> None:
        if cid in g.components:
            return
        comp: dict[str, Any] = {"id": cid, "label": cid.rsplit(".", 1)[-1] if kind in (
            "owner", "object", "service") else cid, "kind": kind}
        if type_qn:
            comp["type"] = {"display": type_qn.rsplit(".", 1)[-1], "symbol": type_qn}
        if context:
            comp["context"] = context
        sub = _subsystem(type_qn or cid) if kind in ("owner", "object", "service") else ""
        if kind == "state":
            sub = _subsystem(_lane_owner(model, cid))
        if sub:
            comp["subsystem"] = sub
        g.components[cid] = comp

    def lane_component(lane: str) -> str:
        owner = _lane_owner(model, lane)
        if owner:
            component(lane, "state", context=ctx_of_class(owner))
            component(owner, "owner", type_qn=owner, context=ctx_of_class(owner))
        else:
            component(lane, kinds.get(lane, "resource"))
        return lane

    for qn in model.functions():
        s = model.summaries[qn]
        f = s.facts
        actor = _actor(model, qn)
        actor_ctx = contexts.of(qn, f.owner)
        component(actor, "owner" if f.owner else "service", type_qn=actor,
                  context=ctx_of_class(actor) or actor_ctx)
        for key, ev in s.effects.items():
            if ev.via or key.kind not in ("R", "W", "M", "E"):
                continue
            if f.is_constructor and key.lane == "self":
                continue  # initialisation, not interaction
            lane = model.canonical(key)
            if not lane or lane.startswith("?") or lane == "ambient":
                continue
            target = lane_component(lane)
            e = g.edge(actor, target)
            e.add(key.kind, qn, ev.loc.file if ev.loc else f.file,
                  ev.loc.line if ev.loc else f.line, ev.text)
            tctx = g.components[target].get("context", "")
            if actor_ctx and tctx and actor_ctx != tctx:
                e.cross_context = True
        for cs in f.calls:
            for t in cs.targets:
                callee = model.summaries.get(t)
                if callee is None:
                    continue
                target_actor = _actor(model, t)
                if target_actor == actor:
                    continue
                kind = "new" if cs.constructs else "calls"
                component(target_actor, "owner" if callee.facts.owner else "service",
                          type_qn=target_actor, context=ctx_of_class(target_actor))
                e = g.edge(actor, target_actor)
                e.add(kind, qn, f.file, cs.line, cs.text)
        for c in f.constructions:
            if c.type_qn and c.type_qn in model.env.classes and c.type_qn != actor:
                component(c.type_qn, "object", type_qn=c.type_qn,
                          context=ctx_of_class(c.type_qn))
                g.edge(actor, c.type_qn).add("new", qn, f.file, c.line, f"new {c.type_name}")
        for esc in f.escapes:
            if esc.kind != "retained" or f.is_constructor:
                continue  # a constructor storing its collaborators is composition
            held = _held_type(model, f, esc.what)
            if not held or held == actor:
                continue
            component(held, "owner", type_qn=held, context=ctx_of_class(held))
            e = g.edge(actor, held)
            e.add("holds", qn, f.file, esc.line, esc.text or esc.holder)
            e.overlay = "retained_access"
    for cid, comp in list(g.components.items()):
        ctx = comp.get("context")
        if ctx and ctx not in g.contexts:
            cdef = contexts.contexts.get(ctx)
            g.contexts[ctx] = {"id": ctx, "label": ctx,
                               "multiplicity": cdef.multiplicity if cdef else "?"}
        del cid
    _overlays(model, g, hazards=hazards)
    model.__dict__.setdefault("_component_cache", {})[cache_key] = g
    return g


def _held_type(model: BehaviourModel, f: Any, what: str) -> str:
    if what == "self" or what.startswith("self."):
        if what == "self":
            return str(f.owner)
        info = model.env.attribute_type(f.owner, what.split(".", 1)[1].split(".")[0])
        return info.qn
    if what.startswith("param:"):
        name = what[len("param:"):]
        types = dict(f.params)
        info = model.env.type_info(types.get(name, ""), near=f.owner)
        return info.qn
    return ""


def _lane_kinds(model: BehaviourModel) -> dict[str, str]:
    out: dict[str, str] = {}
    for rule in model.library.rules:
        if rule.lane:
            kind = str(rule.spec.get("lane_kind") or ("queue" if "E" in rule.effects and
                                                     "W" not in rule.effects else "resource"))
            out.setdefault(rule.lane, kind)
    return out


def _overlays(model: BehaviourModel, g: Graph, *, hazards: bool) -> None:
    held: set[tuple[str, str]] = set()
    if hazards:
        held = _held_reads(model)
    for e in g.edges.values():
        if e.overlay:
            continue
        spec = model.library.resources.get(e.target) or {}
        guarantee = str(spec.get("guarantee", "none")).lower()
        if e.cross_context and e.kinds & {"W", "M"} and not any(
                guarantee.startswith(p) for p in _SAFE_GUARANTEES):
            e.overlay = "unguarded_write"
        elif "R" in e.kinds and any((ev["function"], e.target) in held for ev in e.evidence):
            e.overlay = "held_read"


def _held_reads(model: BehaviourModel) -> set[tuple[str, str]]:
    """(function, canonical lane) pairs with a held_value hazard. Only
    functions that can suspend are diagrammed."""
    from code_constraints.effects.esd import EsdError, build_esd
    from code_constraints.effects.hazards import _Doc, canonical_of

    out: set[tuple[str, str]] = set()
    for qn in model.functions():
        f = model.summaries[qn].facts
        if f.flavor == "sync":
            continue
        if not any(k.kind == "R" for k in model.summaries[qn].effects):
            continue
        try:
            doc = esd_cached(model, qn, build_esd)
        except (EsdError, OSError, SyntaxError):
            continue
        d = _Doc(doc)
        for h in doc.get("hazards") or []:
            if h["kind"] == "held_value" and h.get("lane"):
                step = doc["steps"][d.pos[h["from"]]] if h.get("from") in d.pos else None
                target = ""
                if step is not None:
                    target = next((t for ln, t in d.reads(step) if ln == h["lane"]), "")
                out.add((qn, canonical_of(model, d, h["lane"], target)))
    return out


def esd_cached(model: BehaviourModel, qn: str, build: Any = None) -> dict[str, Any]:
    """One ESD per function per model: rules and the component view share them."""
    cache = model.__dict__.setdefault("_esd_cache", {})
    doc = cache.get(qn)
    if doc is None:
        if build is None:
            from code_constraints.effects.esd import build_esd as build
        doc = cache[qn] = build(model, qn)
    return doc  # type: ignore[no-any-return]


# ------------------------------------------------------------------ a model with no code


def structure_graph(project: Project, scope: str = "all") -> Graph:
    """The component view of a model, from its classes: a plan, or the code of a
    language with no effects. The lines are the ones of the class diagram: a field
    `holds`, a method `uses`, a class `inherits`."""
    from code_constraints.core.graph_model import build_class_graph

    graph = build_class_graph(project)
    g = Graph("all", alone=True)
    # A base class of a framework is not a component of this project.
    names = {n["id"]: str(n["qualifiedName"]) for n in graph["nodes"] if not n.get("external")}
    for n in graph["nodes"]:
        if n["id"] not in names:
            continue
        qn = names[n["id"]]
        g.components[qn] = {
            "id": qn, "label": n["name"], "kind": "interface" if n["kind"] == "interface" else "owner",
            "type": {"display": n["name"], "symbol": qn},
            **({"subsystem": _subsystem(qn)} if _subsystem(qn) else {}),
        }
    for e in graph["edges"]:
        source, target = names.get(e["source"]), names.get(e["target"])
        if source is None or target is None or source == target:
            continue
        kind = "inherits" if e["kind"] == "inheritance" else "holds" if e.get("holds", True) else "uses"
        edge = g.edge(source, target)
        edge.kinds.add(kind)
        for m in e.get("members") or []:
            edge.add(kind, source, "", 0, str(m["signature"]))
    return _scoped(None, g, scope)


# ------------------------------------------------------------------ the boxes that a reader needs


def boxes_of(doc: dict[str, Any], names: list[str]) -> tuple[list[str], list[str]]:
    """The boxes that `names` mean in a view, and the names that mean nothing in it. A box
    is a component, or a namespace that holds some. The end of a name is enough when one
    box has it: `Cart` for `shop.orders.Cart`."""
    places: set[str] = set()
    for c in doc["components"]:
        at = str(c["id"])
        while at:
            places.add(at)
            at = at.rpartition(".")[0]
    found: list[str] = []
    missing: list[str] = []
    for name in names:
        fits = [name] if name in places else sorted(p for p in places if p.endswith(f".{name}"))
        if len(fits) == 1:
            found.append(fits[0])
        else:
            missing.append(name)
    return list(dict.fromkeys(found)), missing


def focused(doc: dict[str, Any], boxes: list[str]) -> dict[str, Any]:
    """The view with these boxes only (`boxes_of`). What is inside a box is folded into it:
    a field into its class, a class into its package. The closest box wins, so a class can
    stand next to the rest of its package. A line goes to the box that its end is in."""
    wanted = set(boxes)
    inside: dict[str, list[dict[str, Any]]] = {}
    home: dict[str, str] = {}
    for c in doc["components"]:
        at = str(c["id"])
        while at and at not in wanted:
            at = at.rpartition(".")[0]
        if at:
            home[str(c["id"])] = at
            inside.setdefault(at, []).append(c)

    comps = [_box(box, parts) for box, parts in sorted(inside.items())]
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for e in doc["edges"]:
        ends = home.get(e["from"]), home.get(e["to"])
        if ends[0] is None or ends[1] is None or ends[0] == ends[1]:
            continue
        line = merged.setdefault((ends[0], ends[1]), {
            "from": ends[0], "to": ends[1], "kinds": [], "crossContext": False, "evidence": []})
        line["kinds"] = [k for k in _KIND_ORDER if k in {*line["kinds"], *e["kinds"]}]
        line["crossContext"] = line["crossContext"] or bool(e.get("crossContext"))
        line["evidence"] = [*line["evidence"], *(e.get("evidence") or [])]
        overlays = {line.get("overlay"), e.get("overlay")}
        worst = next((o for o in OVERLAYS if o in overlays), "")
        if worst:
            line["overlay"] = worst
    used = {c.get("context") for c in comps}
    return {
        **doc, "components": comps, "edges": [merged[k] for k in sorted(merged)],
        "contexts": [c for c in doc.get("contexts") or [] if c["id"] in used],
    }


def _box(box: str, parts: list[dict[str, Any]]) -> dict[str, Any]:
    own = next((c for c in parts if c["id"] == box), None)
    # The functions of a package have its name: with classes in it, the box is the package.
    if own is not None and not (own["kind"] == "service" and any(c["kind"] != "state" for c in parts if c is not own)):
        return own
    # Only the fields of a class have a line: the box is still the class.
    fields = all(c["kind"] == "state" and str(c["id"]).rpartition(".")[0] == box for c in parts)
    out: dict[str, Any] = {"id": box, "label": box.rpartition(".")[2], "kind": "owner" if fields else "package"}
    if not fields:
        out["parts"] = sum(1 for c in parts if c["kind"] != "state")
    if _subsystem(box):
        out["subsystem"] = _subsystem(box)
    contexts = {str(c.get("context") or "") for c in parts}
    if len(contexts) == 1 and contexts != {""}:
        out["context"] = contexts.pop()
    return out


# ------------------------------------------------------------------ scopes


def _scoped(model: BehaviourModel | None, full: Graph, scope: str) -> Graph:
    g = Graph(scope, full.components, {}, full.contexts, full.alone)
    kind, _, arg = scope.partition(":")
    if kind == "all":
        g.edges = dict(full.edges)
        return g
    if not arg:
        raise ScopeError(f"scope '{scope}' needs an argument, e.g. {kind}:Game")
    if kind == "subsystem":
        def inside(c: str) -> bool:
            comp = full.components.get(c, {})
            return c == arg or c.startswith(arg + ".") or str(comp.get("subsystem", "")) \
                .startswith(arg)
        g.edges = {k: e for k, e in full.edges.items() if inside(e.source) or inside(e.target)}
    elif kind == "context":
        g.edges = {k: e for k, e in full.edges.items()
                   if full.components.get(e.source, {}).get("context") == arg
                   or full.components.get(e.target, {}).get("context") == arg}
    elif kind == "lane":
        g.edges = {k: e for k, e in full.edges.items()
                   if match_any_glob(e.target, [arg]) or match_any_glob(e.source, [arg])}
    elif kind == "neighbourhood":
        if model is None:
            raise ScopeError("a model has no function to start from: use component:, subsystem: or all")
        focal, _, depth_s = arg.partition(":")
        if focal not in model.summaries:
            from code_constraints.effects.esd import _not_found

            raise ScopeError(_not_found(model, focal))
        depth = int(depth_s) if depth_s.isdigit() else 1
        owner = _actor(model, focal)
        nodes = {owner} | {model.canonical(k) for k in model.summaries[focal].effects}
        nodes |= {_actor(model, t) for cs in model.summaries[focal].facts.calls
                  for t in cs.targets if t in model.summaries}
        picked: dict[tuple[str, str], Edge] = {}
        for _ in range(depth):
            for k, e in full.edges.items():
                if e.target in nodes or e.source == owner:
                    picked[k] = e
            nodes |= {e.source for e in picked.values()}
        g.edges = picked
    elif kind == "component":
        # `component:A,B[:depth]`: the components (a class and its fields),
        # every edge that touches them, and at depth > 1 their neighbours' too.
        ids_s, _, depth_s = arg.rpartition(":") if arg.rpartition(":")[2].isdigit() else (arg, "", "1")
        ids = [x.strip() for x in ids_s.split(",") if x.strip()]
        nodes = {c for c in full.components if any(c == i or c.startswith(i + ".") for i in ids)}
        if not nodes:
            raise ScopeError(f"no component '{ids_s}' in the component view")
        picked = {}
        for _ in range(int(depth_s) if depth_s.isdigit() else 1):
            picked.update({k: e for k, e in full.edges.items()
                           if e.source in nodes or e.target in nodes})
            nodes |= {e.source for e in picked.values()} | {e.target for e in picked.values()}
        g.edges = picked
    else:
        raise ScopeError(f"unknown scope kind '{kind}': use neighbourhood:, component:, "
                         f"subsystem:, context:, lane: or all")
    return g


def select(graph: Graph, selectors: list[str], component: str) -> bool:
    """Component selectors: globs over component ids, `context:<name>`,
    `subsystem:<namespace>`."""
    comp = graph.components.get(component, {})
    for sel in selectors:
        if sel.startswith("context:"):
            if comp.get("context") == sel[len("context:"):]:
                return True
        elif sel.startswith("subsystem:"):
            ns = sel[len("subsystem:"):]
            if component.startswith(ns + ".") or str(comp.get("subsystem", "")).startswith(ns):
                return True
        elif match_any_glob(component, [sel]):
            return True
    return False


# ------------------------------------------------------------------ rendering


def render_text(doc: dict[str, Any]) -> str:
    lines = [(f"components ({doc['scope']}): {len(doc['components'])} components, "
              f"{len(doc['edges'])} edges")]
    ctx = {c["id"]: c.get("context", "") for c in doc["components"]}
    for e in doc["edges"]:
        a, b = ctx.get(e["from"], ""), ctx.get(e["to"], "")
        where = f"  [{a or '?'} → {b or '?'}]" if e["crossContext"] else (f"  [{a}]" if a else "")
        overlay = f"  !{e['overlay']}" if e.get("overlay") else ""
        sites = ", ".join(sorted({f"{ev['function'].rsplit('.', 1)[-1]}:{ev['line']}"
                                  for ev in e["evidence"]}))
        lines.append(f"  {e['from']} → {e['to']}  {','.join(e['kinds'])}{where}{overlay}"
                     f"  ({sites})")
    return "\n".join(lines) + "\n"


def render_json(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


__all__ = ["EDGE_KINDS", "OVERLAYS", "STRUCTURE_KINDS", "Edge", "Graph", "ScopeError", "boxes_of",
           "component_graph", "esd_cached", "focused", "render_json", "render_svg", "render_text",
           "select", "structure_graph"]
