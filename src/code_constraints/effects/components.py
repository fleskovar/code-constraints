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
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from html import escape
from typing import TYPE_CHECKING, Any

from code_constraints.lint.rules.base import match_any_glob

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.contexts import ContextMap

COMPONENTS_VERSION = "0.1"
EDGE_KINDS = ("calls", "R", "W", "M", "E", "new", "holds", "resumes")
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
            "kinds": [k for k in EDGE_KINDS if k in self.kinds],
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

    def edge(self, source: str, target: str) -> Edge:
        e = self.edges.get((source, target))
        if e is None:
            e = self.edges[(source, target)] = Edge(source, target)
        return e

    def to_json(self) -> dict[str, Any]:
        used = {c for e in self.edges.values() for c in (e.source, e.target)}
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


# ------------------------------------------------------------------ scopes


def _scoped(model: BehaviourModel, full: Graph, scope: str) -> Graph:
    g = Graph(scope, full.components, {}, full.contexts)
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


_SVG_STYLE = """
.cv { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.cv .bg { fill: #ffffff; }
.cv .ctx rect { fill: none; stroke: #8c959f; stroke-dasharray: 6 4; }
.cv .comp rect { fill: #f6f8fa; stroke: #8c959f; }
.cv .comp.state rect { fill: #e0f2f1; stroke: #00897b; }
.cv .comp.resource rect { fill: #fbe9e7; stroke: #d84315; }
.cv .comp.queue rect { fill: #fff3e0; stroke: #ef6c00; }
.cv .edge { stroke: #57606a; fill: none; marker-end: url(#cv-arrow); }
.cv .edge.unguarded_write { stroke: #c62828; stroke-width: 2; }
.cv .edge.held_read { stroke: #f9a825; stroke-width: 2; }
.cv .edge.retained_access { stroke: #00897b; stroke-dasharray: 2 3; }
.cv .lbl { fill: #57606a; font-size: 10px; paint-order: stroke; stroke: #ffffff; stroke-width: 3px; }
"""


def _lanes(spans: list[tuple[int, int, int]]) -> dict[int, int]:
    """Give each edge inside one column a vertical lane right of the boxes:
    the shortest spans innermost, and spans that don't overlap share a lane.
    `spans` holds (edge index, row a, row b); returns edge index -> lane."""
    taken: list[list[tuple[int, int]]] = []
    out: dict[int, int] = {}
    for i, a, b in sorted(spans, key=lambda s: (abs(s[1] - s[2]), min(s[1], s[2]), s[0])):
        lo, hi = min(a, b), max(a, b)
        for lane, used in enumerate(taken):
            if all(hi < ulo or uhi < lo for ulo, uhi in used):
                used.append((lo, hi))
                out[i] = lane
                break
        else:
            taken.append([(lo, hi)])
            out[i] = len(taken) - 1
    return out


def render_svg(doc: dict[str, Any]) -> str:
    """Deterministic: one column per context (unassigned last), components in
    id order. An edge inside a column runs in its own lane right of the boxes;
    an edge between columns is a curve from one column to the other. Each edge
    meets a box at its own port, and is labelled with its kinds."""
    comps = doc["components"]
    cols: dict[str, list[dict[str, Any]]] = {}
    for c in comps:
        cols.setdefault(c.get("context", ""), []).append(c)
    order = sorted(k for k in cols if k) + ([""] if "" in cols else [])
    box_w, box_h, gap, top, lane_w = 200, 34, 22, 40, 14
    where: dict[str, tuple[int, int]] = {}  # component -> (column, row)
    for ci, ctx in enumerate(order):
        for ri, c in enumerate(cols[ctx]):
            where[c["id"]] = (ci, ri)
    edges = [e for e in doc["edges"]
             if e["from"] in where and e["to"] in where and e["from"] != e["to"]]
    inside: dict[int, list[tuple[int, int, int]]] = {}
    for i, e in enumerate(edges):
        (ca, ra), (cb, rb) = where[e["from"]], where[e["to"]]
        if ca == cb:
            inside.setdefault(ca, []).append((i, ra, rb))
    lanes: dict[int, int] = {}
    col_x: list[int] = []
    col_w: list[int] = []
    x = 30
    for ci in range(len(order)):
        got = _lanes(inside.get(ci, []))
        lanes.update(got)
        col_x.append(x)
        col_w.append(box_w + 30 + (max(got.values()) + 1) * lane_w if got else box_w + 20)
        x += col_w[-1] + 60
    pos: dict[str, tuple[int, int]] = {
        cid: (col_x[ci], top + 20 + ri * (box_h + gap)) for cid, (ci, ri) in where.items()}
    height = max([top] + [y + box_h + 40 for _, y in pos.values()])
    width = max(x + 20, 300)

    # Ports: each edge end gets its own height on the side of the box it meets,
    # ordered by where the other end lies, so edges don't cross at the box.
    ends: dict[tuple[str, str], list[tuple[int, int, str]]] = {}
    sides: list[tuple[str, str]] = []
    for i, e in enumerate(edges):
        (ca, _), (cb, _) = where[e["from"]], where[e["to"]]
        sa, sb = ("r", "r") if ca == cb else (("r", "l") if ca < cb else ("l", "r"))
        sides.append((sa, sb))
        ends.setdefault((e["from"], sa), []).append((pos[e["to"]][1], i, "from"))
        ends.setdefault((e["to"], sb), []).append((pos[e["from"]][1], i, "to"))
    port: dict[tuple[int, str], int] = {}
    for (cid, _), lst in ends.items():
        lst.sort()
        step = min(8, (box_h - 8) // max(len(lst), 1))
        for k, (_, i, which) in enumerate(lst):
            port[(i, which)] = pos[cid][1] + box_h // 2 + round((k - (len(lst) - 1) / 2) * step)

    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" class="cv" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}" '
            f'data-scope="{escape(doc["scope"], quote=True)}">'),
           f"<style>{_SVG_STYLE}</style>",
           ('<defs><marker id="cv-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" '
            'markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="context-stroke"/>'
            '</marker></defs>'),
           f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>']
    for ci, ctx in enumerate(order):
        out.append(f'<g class="ctx"><rect x="{col_x[ci] - 10}" y="{top - 10}" '
                   f'width="{col_w[ci]}" height="{height - top - 10}" rx="6"/>'
                   f'<text x="{col_x[ci] - 2}" y="{top + 4}">{escape(ctx or "(no context)")}</text></g>')
    for c in comps:
        x, y = pos[c["id"]]
        label = c["label"] if len(c["label"]) <= 28 else "…" + c["label"][-27:]
        out.append(f'<g class="comp {escape(c["kind"], quote=True)}" data-component="{escape(c["id"], quote=True)}">'
                   f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="5"/>'
                   f'<text x="{x + 8}" y="{y + 21}">{escape(label)}</text></g>')
    for i, e in enumerate(edges):
        (ca, _), (cb, _) = where[e["from"]], where[e["to"]]
        ya, yb = port[(i, "from")], port[(i, "to")]
        if ca == cb:
            sx = col_x[ca] + box_w
            lx = sx + 16 + lanes[i] * lane_w
            d = f"M{sx},{ya} H{lx} V{yb} H{sx}"
            tx, ty = lx + 3, (ya + yb) // 2 + 4
        else:
            sa, sb = sides[i]
            ax = col_x[ca] + (box_w if sa == "r" else 0)
            bx = col_x[cb] + (box_w if sb == "r" else 0)
            # Leave the column clear of its lanes, then curve across.
            ox = col_x[ca] + col_w[ca] - 10 if sa == "r" else col_x[ca] - 10
            ix = col_x[cb] - 10 if sb == "l" else col_x[cb] + col_w[cb] - 10
            bend = (ix - ox) // 2
            d = (f"M{ax},{ya} H{ox} C{ox + bend},{ya} {ix - bend},{yb} {ix},{yb} H{bx}")
            tx, ty = (ox + ix) // 2 + 4, (ya + yb) // 2 - 4
        cls = f"edge {e.get('overlay', '')}".strip()
        ref = (f'data-from="{escape(e["from"], quote=True)}" '
               f'data-to="{escape(e["to"], quote=True)}"')
        out.append(f'<path class="{cls}" {ref} d="{d}"/>')
        out.append(f'<text class="lbl" {ref} x="{tx}" y="{ty}">'
                   f'{escape(",".join(e["kinds"]))}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


__all__ = ["EDGE_KINDS", "OVERLAYS", "Edge", "Graph", "ScopeError", "component_graph",
           "esd_cached", "render_json", "render_svg", "render_text", "select"]
