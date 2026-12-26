"""The component view as a UML component diagram (SVG, deterministic).

The drawing reads from left to right: a component is right of the components that
use it (`effects/layered.py`). Everything goes **out on the right** and comes **in
on the left**. A box has one port for each kind of relation, with its name in the
box. The symbols are the ones of UML where UML has one:

| Relation | Out, on the right | In, on the left |
|---|---|---|
| call | a socket: a required interface | a ball: a provided interface, with the operations |
| create | a dashed line | an open arrow, «create» |
| read | an empty port | an empty port |
| write | a full port | a full port |
| emit | a flag: a signal that is sent | a flag: a signal that is received |
| hold | a diamond: an aggregation | |
| resume | a dashed line | an open arrow |
| use | a dashed line: a dependency | an open arrow |
| inherit | a line: a generalization | a triangle |

A box can also be a whole package (`components.focused`): it says how many parts it has.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from itertools import pairwise
from typing import Any

from code_constraints.effects.layered import Box, Link, layered


@dataclass(frozen=True)
class Role:
    id: str
    kinds: tuple[str, ...]  # the kinds of an edge (`EDGE_KINDS`) that it draws
    out: str
    into: str
    title: str


ROLES = (
    Role("call", ("calls",), "calls", "", "calls an operation"),
    Role("create", ("new",), "creates", "«create»", "creates an object"),
    Role("read", ("R",), "reads", "read", "reads"),
    Role("write", ("W", "M"), "writes", "written", "writes or changes"),
    Role("emit", ("E",), "emits", "receives", "emits an event"),
    Role("hold", ("holds",), "holds", "held", "keeps a reference"),
    Role("resume", ("resumes",), "resumes", "resumed", "resumes"),
    Role("use", ("uses",), "uses", "used", "uses it in a method"),
    Role("inherit", ("inherits",), "inherits", "base", "inherits from"),
)
#: The relation that an overlay is about, and its words on the line.
_OVERLAY = {"unguarded_write": ("write", "unguarded write"), "held_read": ("read", "held read"),
            "retained_access": ("hold", "kept reference")}
_DASH = {"create": 8, "resume": 8, "use": 8, "hold": 5}  # the length of one dash and its gap, as in the style
_STEREOTYPE = {"owner": "class", "object": "class", "service": "module", "interface": "interface",
               "package": "package"}

_HEAD, _ROW, _CHAR, _PAD = 36, 18, 6.7, 11
_ICON = 22
_MARGIN = 16

_STYLE = """
.cv { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.cv .bg { fill: #ffffff; }
.cv .ctx rect { fill: #f6f8fa; fill-opacity: .55; stroke: #8c959f; stroke-dasharray: 6 4; }
.cv .ctx text { fill: #57606a; font-weight: 600; }
.cv .comp rect { fill: #ffffff; stroke: #57606a; }
.cv .comp.state rect { fill: #f1fbfa; stroke: #00897b; }
.cv .comp.resource rect { fill: #fff6f2; stroke: #d84315; }
.cv .comp.queue rect { fill: #fffaf0; stroke: #ef6c00; }
.cv .name { font-size: 12px; font-weight: 700; fill: #1f2328; }
.cv .sub { font-size: 10px; fill: #57606a; }
.cv .rule { stroke: #d0d7de; }
.cv .icon { fill: none; stroke: #57606a; }
.cv .port-label { font-size: 10.5px; fill: #424a53; }
.cv .call { --c: #1f5fbf; } .cv .create { --c: #6e7781; } .cv .read { --c: #1a7f4b; }
.cv .write { --c: #c2410c; } .cv .emit { --c: #7c3aed; } .cv .hold { --c: #00798c; }
.cv .resume { --c: #a16207; } .cv .use { --c: #6e7781; } .cv .inherit { --c: #1f2328; }
.cv .comp.package rect { fill: #f6f8fa; stroke-width: 1.6; }
.cv .port { fill: #ffffff; stroke: var(--c); stroke-width: 1.4; }
.cv .port.full { fill: var(--c); }
.cv .port.line { fill: none; }
.cv .edge { stroke: var(--c); stroke-width: 1.3; fill: none; marker-end: url(#cv-arrow); }
.cv .edge.call { marker-end: none; }
.cv .edge.inherit { marker-end: url(#cv-base); }
.cv .edge.create, .cv .edge.resume, .cv .edge.use { stroke-dasharray: 5 3; marker-end: url(#cv-open); }
.cv .edge.hold { stroke-dasharray: 2 3; }
.cv .edge.unguarded_write { --c: #c62828; stroke-width: 2.4; }
.cv .edge.held_read { --c: #e09b00; stroke-width: 2.4; }
.cv .edge.retained_access { stroke-width: 2; }
.cv .hit { stroke: transparent; stroke-width: 9; fill: none; }
.cv .lbl { font-size: 10px; font-weight: 700; fill: #c62828; paint-order: stroke; stroke: #ffffff; stroke-width: 3px; }
.cv .lbl.held_read { fill: #a16207; } .cv .lbl.retained_access { fill: #00798c; }
.cv .legend text { font-size: 10px; fill: #57606a; }
"""

_DEFS = ('<defs><marker id="cv-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" '
         'markerHeight="7" markerUnits="userSpaceOnUse" orient="auto">'
         '<path d="M0,0 L8,4 L0,8 z" fill="context-stroke"/></marker>'
         '<marker id="cv-open" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" '
         'markerHeight="8" markerUnits="userSpaceOnUse" orient="auto">'
         '<path d="M0.5,0.5 L7,4 L0.5,7.5" fill="none" stroke="context-stroke" stroke-width="1.3"/>'
         '</marker><marker id="cv-base" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" '
         'markerHeight="11" markerUnits="userSpaceOnUse" orient="auto">'
         '<path d="M0.7,0.7 L9,5 L0.7,9.3 z" fill="#ffffff" stroke="context-stroke"/></marker></defs>')


def _attr(value: str) -> str:
    return escape(value, quote=True)


def _short(text: str, limit: int, *, tail: bool = False) -> str:
    if len(text) <= limit:
        return text
    return "…" + text[1 - limit:] if tail else text[:limit - 1] + "…"


def _operations(edges: list[dict[str, Any]]) -> list[str]:
    """The operations of a component that the others call, by their names."""
    names = {str(ev.get("text", "")).partition("(")[0].rsplit(".", 1)[-1].strip()
             for e in edges for ev in e.get("evidence") or [] if ev.get("kind") == "calls"}
    return sorted(f"{n}()" for n in names if n)


def _provided(operations: list[str]) -> str:
    """`load(), save() +3`: what fits in the box."""
    shown: list[str] = []
    for op in operations:
        if shown and len(", ".join([*shown, op])) > 26:
            break
        shown.append(_short(op, 26))
    rest = len(operations) - len(shown)
    return (", ".join(shown) + (f" +{rest}" if rest else "")) or "operations"


@dataclass
class _Port:
    role: Role
    label: str
    title: str
    dy: int = 0


def _name(c: dict[str, Any]) -> tuple[str, str]:
    """The name of a component, and the line below it: its kind and its home."""
    cid, kind = str(c["id"]), str(c["kind"])
    dotted = kind in _STEREOTYPE or kind == "state"
    home, _, last = cid.rpartition(".") if dotted else ("", "", cid)
    if kind == "state":
        home = home.rsplit(".", 1)[-1]
    word = _STEREOTYPE.get(kind, kind)
    if kind == "package" and c.get("parts"):
        home = f"{c['parts']} part{'' if c['parts'] == 1 else 's'}"
    return _short(last, 30, tail=True), f"«{word}»" + (f" {_short(home, 24, tail=True)}" if home else "")


def _symbol(role: str, side: str, x: int, y: int) -> str:
    """A port on the border of a box, and what UML puts on it."""
    square = f"M{x - 4},{y - 4} h8 v8 h-8 z"
    if role == "call" and side == "in":
        return (f'<path class="port call" d="{square}"/>'
                f'<path class="port call" d="M{x - 4},{y} h-5 M{x - 19},{y} a5,5 0 1 0 10,0 a5,5 0 1 0 -10,0 z"/>')
    if role == "call":
        return (f'<path class="port call" d="{square}"/>'
                f'<path class="port call line" d="M{x + 4},{y} h6 M{x + 16},{y - 6} a6,6 0 0 0 0,12"/>')
    if role == "hold" and side == "out":
        return f'<path class="port hold" d="M{x},{y} l7,-4.5 l7,4.5 l-7,4.5 z"/>'
    if role == "emit":
        return f'<path class="port emit full" d="M{x - 5},{y - 5} h7 l4,5 l-4,5 h-7 z"/>'
    full = " full" if role == "write" else ""
    return f'<path class="port {role}{full}" d="{square}"/>'


def _reach(role: str, side: str) -> int:
    """How far the symbol goes out of the box: where its line starts or ends."""
    if side == "in":
        return 19 if role == "call" else 5
    return {"call": 10, "hold": 14, "emit": 6}.get(role, 4)


def _path(points: list[tuple[int, int]]) -> tuple[str, float]:
    """A line with round corners, and its length."""
    clean: list[tuple[int, int]] = []
    for p in points:
        if clean and p == clean[-1]:
            continue
        if len(clean) > 1 and (clean[-2][0] == clean[-1][0] == p[0] or clean[-2][1] == clean[-1][1] == p[1]):
            clean.pop()
        clean.append(p)
    out = [f"M{clean[0][0]},{clean[0][1]}"]
    length = float(sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in pairwise(clean)))
    for a, b, c in zip(clean, clean[1:], clean[2:], strict=False):
        r = min(6.0, (abs(a[0] - b[0]) + abs(a[1] - b[1])) / 2, (abs(c[0] - b[0]) + abs(c[1] - b[1])) / 2)

        def towards(p: tuple[int, int], b: tuple[int, int] = b, r: float = r) -> str:
            dx, dy = (p[0] > b[0]) - (p[0] < b[0]), (p[1] > b[1]) - (p[1] < b[1])
            return f"{b[0] + dx * r:g},{b[1] + dy * r:g}"

        length -= 0.3768 * r  # the curve against the two sides of the corner
        out.append(f"L{towards(a)} Q{b[0]},{b[1]} {towards(c)}")
    out.append(f"L{clean[-1][0]},{clean[-1][1]}")
    return " ".join(out), length


def render_svg(doc: dict[str, Any]) -> str:
    comps: dict[str, dict[str, Any]] = {c["id"]: c for c in doc["components"]}
    edges = [e for e in doc["edges"]
             if e["from"] in comps and e["to"] in comps and e["from"] != e["to"]]
    # One line for each kind of relation between two components.
    lines = [(e, r) for e in edges for r in ROLES if set(r.kinds) & set(e["kinds"])]

    ports: dict[str, dict[str, list[_Port]]] = {}
    boxes: list[Box] = []
    contexts = sorted({str(c.get("context") or "") for c in comps.values()}, key=lambda k: (not k, k))
    for cid, c in comps.items():
        sides: dict[str, list[_Port]] = {"in": [], "out": []}
        for role in ROLES:
            into = [e for e, r in lines if r is role and e["to"] == cid]
            out = [e for e, r in lines if r is role and e["from"] == cid]
            changes = {k for e in into + out for k in e["kinds"] if k in ("W", "M")} == {"M"}
            if into:
                names = _operations(into) if role.id == "call" else []
                label = _provided(names) if role.id == "call" else ("changed" if role.id == "write" and changes else role.into)
                who = ", ".join(sorted({e["from"] for e in into}))
                sides["in"].append(_Port(role, label, (", ".join(names) + "\n" if names else "") + f"from {who}"))
            if out:
                label = "changes" if role.id == "write" and changes else role.out
                sides["out"].append(_Port(role, label, "to " + ", ".join(sorted({e["to"] for e in out}))))
        rows = max(len(sides["in"]), len(sides["out"]), 1)
        for side in sides.values():
            for n, p in enumerate(side):
                p.dy = _HEAD + 4 + n * _ROW + _ROW // 2
        ports[cid] = sides
        name, sub = _name(c)
        need = [len(name) * 7.4 + _ICON, len(sub) * 6.1 + _ICON]
        for n in range(rows):
            words = [len(side[n].label) for side in sides.values() if n < len(side)]
            need.append(sum(words) * _CHAR + (18 if len(words) > 1 else 0))
        boxes.append(Box(cid, max(130, round(max(need)) + 2 * _PAD), _HEAD + 8 + rows * _ROW,
                         str(c.get("context") or ""),
                         {p.role.id: p.dy for p in sides["in"]}, {p.role.id: p.dy for p in sides["out"]}))

    framed = contexts != [""]
    plan = layered(boxes, [Link(e["from"], r.id, e["to"], r.id) for e, r in lines], contexts or [""],
                   band_top=30 if framed else 0, band_gap=22 if framed else 0)
    ox = _MARGIN + (22 if framed else 6)
    oy = _MARGIN
    roles = [r for r in ROLES if any(x is r for _, x in lines)]
    legend, legend_w = _legend(roles, ox, oy + plan.height + 34)
    width = max(ox + plan.width + ox, ox + legend_w + ox, 300)
    height = oy + plan.height + (50 if legend else 0) + _MARGIN

    out_ = [(f'<svg xmlns="http://www.w3.org/2000/svg" class="cv" width="{width}" '
             f'height="{height}" viewBox="0 0 {width} {height}" data-scope="{_attr(doc["scope"])}">'),
            f"<style>{_STYLE}</style>", _DEFS,
            f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>']
    if framed:
        for ctx, (y, h) in plan.bands.items():
            out_.append(f'<g class="ctx"><rect x="{_MARGIN}" y="{oy + y}" width="{width - 2 * _MARGIN}" '
                        f'height="{h}" rx="6"/><text x="{_MARGIN + 10}" y="{oy + y + 18}">'
                        f'{escape(ctx or "(no context)")}</text></g>')

    # The findings are drawn last, so that they are on top of a shared trunk.
    drawn = []
    for (e, r), route, meets in zip(lines, plan.routes, plan.meets, strict=True):
        overlay = str(e.get("overlay") or "")
        if overlay and _OVERLAY.get(overlay, ("", ""))[0] != r.id:
            overlay = ""
        points = [(x + ox, y + oy) for x, y in route]
        points[0] = (points[0][0] + _reach(r.id, "out"), points[0][1])
        points[-1] = (points[-1][0] - _reach(r.id, "in"), points[-1][1])
        drawn.append((bool(overlay), e, r, overlay, points, meets))
    for _, e, r, overlay, points, meets in sorted(drawn, key=lambda d: d[0]):
        ref = f'data-from="{_attr(e["from"])}" data-to="{_attr(e["to"])}"'
        d, length = _path(points)
        # Lines that end in one trunk: their dashes are on top of each other there.
        dash = _DASH.get(r.id, 0)
        phase = f' stroke-dashoffset="{-length % dash:.2f}"' if dash and meets else ""
        title = f'<title>{escape(e["from"])} {r.out} {escape(e["to"])}</title>'
        out_.append(f'<path class="edge {r.id}{" " + overlay if overlay else ""}" {ref} d="{d}"{phase}/>'
                    f'<path class="hit" {ref} d="{d}">{title}</path>')
    for cid, c in comps.items():
        at = plan.boxes[cid]
        x, y = at.x + ox, at.y + oy
        name, sub = _name(c)
        out_.append(f'<g class="comp {_attr(c["kind"])}" data-component="{_attr(cid)}"><title>{escape(cid)}</title>'
                    f'<rect x="{x}" y="{y}" width="{at.width}" height="{at.height}" rx="3"/>'
                    f'<text class="name" x="{x + _PAD}" y="{y + 16}">{escape(name)}</text>'
                    f'<text class="sub" x="{x + _PAD}" y="{y + 29}">{escape(sub)}</text>'
                    f'<path class="rule" d="M{x},{y + _HEAD} h{at.width}"/>{_icon(str(c["kind"]), x + at.width - 22, y + 7)}')
        for where, edge_x in (("in", x), ("out", x + at.width)):
            for port in ports[cid][where]:
                tx = edge_x + _PAD if where == "in" else edge_x - _PAD
                anchor = "" if where == "in" else ' text-anchor="end"'
                out_.append(f'<g><title>{escape(port.title)}</title>{_symbol(port.role.id, where, edge_x, y + port.dy)}'
                            f'<text class="port-label"{anchor} x="{tx}" y="{y + port.dy + 4}">{escape(port.label)}</text></g>')
        out_.append("</g>")
    for _, e, _r, overlay, points, _ in drawn:
        if overlay:
            text = f"⚠ {_OVERLAY[overlay][1]}"
            x, y = _free_place(points, round(len(text) * 6.4),
                               [(p.x + ox, p.y + oy, p.width, p.height) for p in plan.boxes.values()])
            out_.append(f'<text class="lbl {overlay}" data-from="{_attr(e["from"])}" '
                        f'data-to="{_attr(e["to"])}" x="{x}" y="{y}">{text}</text>')
    out_.append(legend)
    out_.append("</svg>")
    return "\n".join(out_) + "\n"


def _free_place(points: list[tuple[int, int]], width: int,
                boxes: list[tuple[int, int, int, int]]) -> tuple[int, int]:
    """Where a text of a line goes: on it, and not over a box."""
    places: list[tuple[int, int]] = []
    for (ax, ay), (bx, by) in pairwise(points):
        if ay == by and abs(ax - bx) >= width:
            places.append(((ax + bx - width) // 2, ay - 5))
    for (ax, ay), (bx, by) in pairwise(points):
        if ax == bx:
            places += [(ax + 5, (ay + by) // 2), (ax - width - 5, (ay + by) // 2)]
            places += [(ax + 5, y) for y in range(min(ay, by) + 14, max(ay, by) - 4, 16)]
    places.append((points[0][0] + 4, points[0][1] - 5))

    def free(x: int, y: int) -> bool:
        return x > 0 and all(x + width < bx or bx + bw < x or y + 3 < by or by + bh < y - 9
                             for bx, by, bw, bh in boxes)

    return next((p for p in places if free(*p)), places[-1])


def _icon(kind: str, x: int, y: int) -> str:
    """The component symbol of UML for code, and a cylinder for a store."""
    if kind in _STEREOTYPE:
        return f'<path class="icon" d="M{x + 3},{y} h10 v12 h-10 z M{x},{y + 2.5} h6 v2.5 h-6 z M{x},{y + 7} h6 v2.5 h-6 z"/>'
    if kind in ("resource", "state"):
        return (f'<path class="icon" d="M{x + 2},{y + 2} a5.5,2 0 0 0 11,0 a5.5,2 0 0 0 -11,0 v8 '
                f'a5.5,2 0 0 0 11,0 v-8"/>')
    return f'<path class="icon" d="M{x},{y + 2} h13 v8 h-13 z M{x + 4},{y + 2} v8 M{x + 8.5},{y + 2} v8"/>'


def _legend(roles: list[Role], x: int, y: int) -> tuple[str, int]:
    if not roles:
        return "", 0
    out = ['<g class="legend">']
    at = x
    for r in roles:
        a, b = at + 6, at + 76
        out.append(f'<g>{_symbol(r.id, "out", a, y)}{_symbol(r.id, "in", b, y)}'
                   f'<path class="edge {r.id}" d="M{a + _reach(r.id, "out")},{y} H{b - _reach(r.id, "in")}"/>'
                   f'<text x="{b + 9}" y="{y + 3}">{escape(r.title)}</text></g>')
        at = b + 9 + round(len(r.title) * 6.1) + 18
    return "".join([*out, "</g>"]), at - x


__all__ = ["ROLES", "Role", "render_svg"]
