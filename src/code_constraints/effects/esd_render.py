"""ESD layout and SVG (spec 15).

Layout is a pure function from the IR to coordinates: no randomness, no
force simulation, so the same IR always gives byte-identical SVG and diagrams
can be snapshot-tested and diffed. The spine fixes the vertical order, so the
layout is one-dimensional: rows, then columns, then bars and gutter marks.

The web canvas draws the same laid-out graph (`layout()` is what the API
serves), so the CLI's SVG and the browser agree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from typing import Any

from code_constraints.effects.esd import signature_line


@dataclass(frozen=True)
class Theme:
    header_height: int = 74
    step_height: int = 38
    msg_pitch: int = 16
    step_gap: int = 10
    window_gap: int = 18
    lane_pitch: int = 110
    spine_width: int = 230
    gutter_base: int = 40
    gutter_track: int = 12
    footer_height: int = 46
    font: str = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"


#: Colour roles (spec 3): purple entry/exit, grey neutral, teal state, coral
#: effects, amber async, red hazards, green revalidation. CSS variables let a
#: host theme them.
_STYLE = """
.esd { font-family: %(font)s; font-size: 11px; fill: var(--esd-fg, #1f2328); }
.esd .bg { fill: var(--esd-bg, #ffffff); }
.esd .step rect { fill: var(--esd-step, #f6f8fa); stroke: var(--esd-line, #8c959f); }
.esd .step.entry rect, .esd .step.return rect { fill: var(--esd-entry, #ede7f6); stroke: #7e57c2; }
.esd .step.raise rect { fill: #ffebee; stroke: #c62828; }
.esd .step.internal rect { fill: var(--esd-internal, #eceff1); rx: 14; }
.esd .step.await rect, .esd .step.async_call rect, .esd .step.yield rect { fill: #fff8e1; stroke: #f9a825; }
.esd .sub { fill: var(--esd-dim, #57606a); font-size: 10px; }
.esd .badge { font-weight: 700; fill: #d84315; font-size: 10px; }
.esd .badge.unknown { fill: #6a1b9a; }
.esd .lane-head rect { fill: var(--esd-step, #f6f8fa); stroke: var(--esd-line, #8c959f); }
.esd .lane-head.state rect { fill: #e0f2f1; stroke: #00897b; }
.esd .lane-head.resource rect { fill: #fbe9e7; stroke: #d84315; }
.esd .lane-head.queue rect { fill: #fff3e0; stroke: #ef6c00; }
.esd .lane-head.resumer rect { fill: #fff8e1; stroke: #f9a825; }
.esd .lifeline { stroke: var(--esd-line, #8c959f); stroke-dasharray: 4 4; }
.esd .state-col { fill: #e0f2f1; opacity: 0.35; }
.esd .msg { stroke: var(--esd-fg, #1f2328); fill: none; marker-end: url(#esd-arrow); }
.esd .msg.read, .esd .msg.return, .esd .msg.resolve, .esd .msg.resume, .esd .msg.create { stroke-dasharray: 5 3; }
.esd .msg.write, .esd .msg.mutate { stroke: #d84315; }
.esd .msg.emit { stroke: #ef6c00; }
.esd .msg.observed { stroke-width: 2.4; }
.esd .step.observed rect { stroke-width: 2; }
.esd .obs { fill: #2e7d32; font-size: 10px; font-weight: 700; }
.esd .msg.resolve, .esd .msg.resume { stroke: #f9a825; }
.esd .msg-label { font-size: 9.5px; fill: var(--esd-dim, #57606a); }
.esd .window { fill: #f9a825; opacity: 0.12; }
.esd .pending { fill: #f9a825; opacity: 0.8; }
.esd .loop { stroke: #57606a; fill: none; marker-end: url(#esd-arrow); }
.esd .guard { stroke: #00897b; fill: none; stroke-width: 2; }
.esd .branch { fill: none; stroke: #8c959f; stroke-dasharray: 2 3; }
.esd .footer { font-size: 10.5px; }
"""


@dataclass
class Row:
    top: int
    height: int

    def msg_y(self, i: int, pitch: int) -> int:
        return self.top + pitch * (i + 1)


@dataclass
class Layout:
    width: int
    height: int
    gutter: int
    spine_x: int
    rows: dict[str, Row] = field(default_factory=dict)
    lane_x: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {
            "width": self.width, "height": self.height, "gutter": self.gutter,
            "spineX": self.spine_x,
            "rows": {k: {"top": r.top, "height": r.height} for k, r in self.rows.items()},
            "laneX": dict(self.lane_x),
        }


def layout(doc: dict[str, Any], theme: Theme | None = None) -> Layout:
    """Rows (spec 15.2), then columns (15.1)."""
    th = theme or Theme()
    loops = [r for r in doc.get("regions") or [] if r["kind"] == "loop"]
    guards = [r for r in doc.get("regions") or [] if r["kind"] == "guard"]
    held = [h for h in doc.get("hazards") or [] if h.get("kind") == "held_value"]
    depth = max((r.get("depth", 0) for r in loops), default=-1) + 1
    gutter = th.gutter_base + th.gutter_track * (depth + len(held) + len(guards))
    spine_x = gutter
    lanes = doc.get("lanes") or []
    lane_x: dict[str, int] = {}
    x = spine_x + th.spine_width + th.lane_pitch // 2
    for lane in lanes:
        lane_x[lane["id"]] = x
        x += th.lane_pitch
    width = max(x - th.lane_pitch // 2 + 20, spine_x + th.spine_width + 40)

    opens = {w["to"] for w in doc.get("windows") or [] if w["kind"] == "suspension" and w.get("to")}
    rows: dict[str, Row] = {}
    y = th.header_height
    for step in doc.get("steps") or []:
        if step["id"] in opens:
            y += th.window_gap
        msgs = len(step.get("messages") or [])
        height = max(th.step_height, th.msg_pitch * (msgs + 1))
        rows[step["id"]] = Row(y, height)
        y += height + th.step_gap
    height = y + th.footer_height
    return Layout(width, height, gutter, spine_x, rows, lane_x)


def render_svg(doc: dict[str, Any], theme: Theme | None = None) -> str:
    """The diagram as a standalone SVG string. Deterministic."""
    th = theme or Theme()
    lay = layout(doc, th)
    out: list[str] = []
    w, h = lay.width, lay.height
    focal = doc.get("focal") or {}
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" class="esd" width="{w}" height="{h}" '
        f'viewBox="0 0 {w} {h}" data-focal="{_a(focal.get("name", ""))}">'
    )
    out.append(f"<style>{_STYLE % {'font': th.font}}</style>")
    out.append(
        '<defs><marker id="esd-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" '
        'fill="context-stroke"/></marker></defs>'
    )
    out.append(f'<rect class="bg" x="0" y="0" width="{w}" height="{h}"/>')
    steps = doc.get("steps") or []
    lanes = doc.get("lanes") or []
    first_top = th.header_height
    last_bottom = max((r.top + r.height for r in lay.rows.values()), default=first_top)

    # suspension bands across the whole width
    for win in doc.get("windows") or []:
        if win["kind"] != "suspension" or not win.get("to"):
            continue
        a, b = lay.rows[win["from"]], lay.rows[win["to"]]
        y1, y2 = a.top + a.height, b.top
        out.append(f'<rect class="window" data-window="{_a(win["id"])}" x="0" y="{y1}" '
                   f'width="{w}" height="{max(y2 - y1, 2)}"/>')

    # lane headers and lifelines
    for lane in lanes:
        x = lay.lane_x[lane["id"]]
        if lane["kind"] == "state":
            out.append(f'<rect class="state-col" x="{x - th.lane_pitch // 2 + 4}" '
                       f'y="{th.header_height - 6}" width="{th.lane_pitch - 8}" '
                       f'height="{last_bottom - th.header_height + 12}"/>')
        top = th.header_height - 58
        created = lane.get("createdAt")
        if created and created in lay.rows:
            top = lay.rows[created].top
        bw = th.lane_pitch - 12
        typ = (lane.get("type") or {}).get("display", "")
        out.append(f'<g class="lane-head {_a(lane["kind"])}" data-lane="{_a(lane["id"])}">')
        out.append(f'<rect x="{x - bw // 2}" y="{top}" width="{bw}" height="40" rx="3"/>')
        out.append(f'<text x="{x}" y="{top + 16}" text-anchor="middle">'
                   f'{_t(_fit(lane.get("label") or lane["id"], 15))}</text>')
        if typ and typ != "?":
            out.append(f'<text class="sub" x="{x}" y="{top + 30}" text-anchor="middle">'
                       f'{_t(_fit(typ, 16))}</text>')
        out.append("</g>")
        out.append(f'<line class="lifeline" x1="{x}" y1="{top + 40}" x2="{x}" '
                   f'y2="{last_bottom + 6}"/>')

    # pending bars
    for i, win in enumerate(doc.get("windows") or []):
        if win["kind"] != "pending" or win.get("lane") not in lay.lane_x:
            continue
        x = lay.lane_x[win["lane"]] + 4 + 6 * (i % 3)
        y1 = lay.rows[win["from"]].top + 8
        y2 = lay.rows[win["to"]].top + 8 if win.get("to") else last_bottom
        out.append(f'<rect class="pending" data-window="{_a(win["id"])}" x="{x}" y="{y1}" '
                   f'width="5" height="{max(y2 - y1, 4)}"/>')

    # regions: loops and guards in the gutter, branch arms as dotted frames
    for reg in doc.get("regions") or []:
        if reg["kind"] == "loop":
            a, b = lay.rows[reg["first"]], lay.rows[reg["last"]]
            gx = lay.spine_x - th.gutter_track * (reg.get("depth", 0) + 1)
            y1, y2 = a.top + 6, b.top + b.height - 6
            out.append(f'<path class="loop" data-region="{_a(reg["id"])}" '
                       f'd="M{lay.spine_x - 2},{y2} H{gx} V{y1} H{lay.spine_x - 4}"/>')
            out.append(f'<text class="sub" x="2" y="{y1 + 10}">'
                       f'{_t(_fit("↻ " + str(reg.get("over", "")), 12))}</text>')
        elif reg["kind"] == "guard":
            a, b = lay.rows[reg["first"]], lay.rows[reg["last"]]
            gx = 8
            out.append(f'<path class="guard" data-region="{_a(reg["id"])}" '
                       f'd="M{gx + 6},{a.top} H{gx} V{b.top + b.height} H{gx + 6}"/>')
            out.append(f'<text class="sub" x="{gx + 2}" y="{a.top - 2}">'
                       f'{_t(_fit(reg.get("guard", "") + " " + str(reg.get("lane", "")), 14))}'
                       f'</text>')
        elif reg["kind"] == "branch":
            for arm in reg.get("arms") or []:
                a, b = lay.rows[arm["first"]], lay.rows[arm["last"]]
                out.append(f'<rect class="branch" data-region="{_a(reg["id"])}" '
                           f'x="{lay.spine_x - 4}" y="{a.top - 3}" width="{th.spine_width + 8}" '
                           f'height="{b.top + b.height - a.top + 6}"/>')
                out.append(f'<text class="sub" x="{lay.spine_x + th.spine_width - 2}" '
                           f'y="{a.top + 9}" text-anchor="end">'
                           f'{_t(_fit(arm["label"], 10))}</text>')

    # steps and their messages
    for step in steps:
        row = lay.rows[step["id"]]
        loc = step.get("loc") or {}
        observed = " observed" if step.get("observed") else ""
        out.append(f'<g class="step {_a(step["kind"])}{observed}" data-step="{_a(step["id"])}" '
                   f'data-loc="{_a(str(loc.get("file", "")))}:{_a(str(loc.get("line", 0)))}">')
        out.append(f'<rect x="{lay.spine_x}" y="{row.top}" width="{th.spine_width}" '
                   f'height="{row.height}" rx="3"/>')
        out.append(f'<text x="{lay.spine_x + 6}" y="{row.top + 14}">'
                   f'{_t(_fit(step["label"], 30))}</text>')
        second = _second_line(step)
        if second:
            out.append(f'<text class="sub" x="{lay.spine_x + 6}" y="{row.top + 28}">'
                       f'{_t(_fit(second, 24))}</text>')
        badges = _badges(step)
        if badges:
            cls = "badge unknown" if badges == "?" else "badge"
            out.append(f'<text class="{cls}" x="{lay.spine_x + th.spine_width - 5}" '
                       f'y="{row.top + 28}" text-anchor="end">{_t(badges)}</text>')
        if observed:
            out.append(f'<text class="obs" x="{lay.spine_x + th.spine_width - 5}" '
                       f'y="{row.top + 14}" text-anchor="end">'
                       f'◉×{step["observed"].get("count", 1)}</text>')
        out.append("</g>")
        for i, m in enumerate(step.get("messages") or []):
            lx = lay.lane_x.get(m["lane"])
            if lx is None:
                continue
            y = row.msg_y(i, th.msg_pitch)
            x0 = lay.spine_x + th.spine_width
            towards_step = m["kind"] in ("read", "return", "resolve", "resume")
            x1, x2 = (lx, x0 + 2) if towards_step else (x0, lx - 3)
            mobs = " observed" if m.get("provenance") == "observed" else ""
            out.append(f'<line class="msg {_a(m["kind"])}{mobs}" data-step="{_a(step["id"])}" '
                       f'data-lane="{_a(m["lane"])}" x1="{x1}" y1="{y}" x2="{x2}" y2="{y}"/>')
            label = m.get("label") or ""
            if label:
                out.append(f'<text class="msg-label" x="{x0 + 6}" y="{y - 3}">'
                           f'{_t(_fit(label, 20))}</text>')

    # footer: the effect signature
    sig = signature_line(doc.get("effectSignature") or {})
    mult = focal.get("multiplicity", "?")
    out.append(f'<text class="footer" x="{8}" y="{h - 26}">'
               f'{_t(_fit(focal.get("signature", ""), 110))}  ×{_t(mult)}</text>')
    out.append(f'<text class="footer" x="{8}" y="{h - 10}">'
               f'effects — {_t(_fit(sig, 150))}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def render_text(doc: dict[str, Any]) -> str:
    """A terminal rendering: one line per step, lanes listed above."""
    focal = doc.get("focal") or {}
    loc = focal.get("loc", {})
    lines = [(f"{focal.get('signature', '')}  ×{focal.get('multiplicity', '?')}  "
              f"({loc.get('file', '')}:{loc.get('line', '')})")]
    lanes = doc.get("lanes") or []
    if lanes:
        lines.append("lanes: " + ", ".join(
            f"{lane['label']} [{lane['kind']}]" for lane in lanes))
    in_region: dict[str, list[str]] = {}
    for reg in doc.get("regions") or []:
        spans = reg["arms"] if reg["kind"] == "branch" else [reg]
        for sp in spans:
            tag = {"loop": f"loop {reg.get('over', '')}", "guard": f"guard {reg.get('lane', '')}",
                   "branch": f"{sp.get('label', '')} of `{reg.get('test', '')}`"}.get(
                reg["kind"], reg["kind"])
            in_region.setdefault(sp["first"], []).append(f"┌ {tag}")
            in_region.setdefault(sp["last"] + "/end", []).append("└")
    win_from = {w["from"]: w for w in doc.get("windows") or [] if w["kind"] == "suspension"}
    for step in doc.get("steps") or []:
        for tag in in_region.get(step["id"], []):
            lines.append(f"      {tag}")
        badges = _badges(step)
        msgs = "; ".join(f"{m['kind']} {_arrow(m['kind'])} {m['lane']}"
                         + (f" ({m['label']})" if m.get("label") and m["kind"] not in
                            ("resume",) else "")
                         + (f" via {m['via']}" if m.get("via") else "")
                         + (f" ◆{m['handle'].get('escape', '')}"
                            if m.get("handle") and m["kind"] == "call" else "")
                         + (" ◉" if m.get("provenance") == "observed" else "")
                         for m in step.get("messages") or [])
        second = _second_line(step)
        line = f"  {step['id']:>4} {step['kind']:<10} {step['label']}"
        if second:
            line += f"  {second}"
        if badges:
            line += f"  [{badges}]"
        if msgs:
            line += f"  — {msgs}"
        if step.get("observed"):
            callee = step.get("callee") or {}
            line += f"  ◉×{step['observed'].get('count', 1)}" + (
                f" ({callee['symbol']})" if callee.get("provenance") == "observed" else "")
        lines.append(line)
        if step["id"] in win_from:
            w = win_from[step["id"]]
            lines.append(f"      ≈≈ suspended ({w['resumer']}"
                         + (f": {step.get('resumeCondition')}" if step.get("resumeCondition")
                            else "") + ") ≈≈")
        for tag in in_region.get(step["id"] + "/end", []):
            lines.append(f"      {tag}")
    lines.append("effects: " + signature_line(doc.get("effectSignature") or {}))
    for lane in lanes:
        for track in lane.get("fields") or []:
            lines.append(f"state {track['path']} [{track.get('role', '?')}]"
                         + (f": {track['footer']}" if track.get("footer") else ""))
    for win in doc.get("windows") or []:
        if win["kind"] == "retention":
            lines.append(f"retained: {win['lane']} holds {win.get('root', 'self')} from "
                         f"{win['from']} ({win.get('holder', '?')})")
        elif win["kind"] == "exposure":
            lines.append(f"exposure {win['id']} on {win['lane']}: {win['from']} → {win['to']} "
                         f"({win.get('anomaly', '')})")
    for hz in doc.get("hazards") or []:
        ev = ", observed" if hz.get("evidence") == "observed" else ""
        lines.append(f"hazard [{hz['severity']}{ev}] {hz['kind']}: {hz['message']}")
    obs = doc.get("observed")
    if obs:
        lines.append(f"traces: {obs.get('invocations', 0)} invocation(s), "
                     f"{obs.get('spans', 0)} span(s); ◉ = observed")
        for d in doc.get("disagreements") or []:
            lines.append(f"  [{d['category']}] {d['message']}")
    return "\n".join(lines) + "\n"


def _arrow(kind: str) -> str:
    return "←" if kind in ("read", "return", "resolve", "resume") else "→"


def _badges(step: dict[str, Any]) -> str:
    kinds = {e["kind"] for e in step.get("effects") or []}
    return "".join(k for k in ("R", "W", "M", "E", "N", "?") if k in kinds)


def _second_line(step: dict[str, Any]) -> str:
    defs = step.get("defines") or []
    if defs:
        return "→ " + ", ".join(f"{d['name']}: {d['type'].get('display', '?')}" for d in defs)
    return ""


def _fit(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _t(text: str) -> str:
    return escape(text, quote=False)


def _a(text: str) -> str:
    return escape(text, quote=True)


__all__ = ["Layout", "Theme", "layout", "render_svg", "render_text"]
