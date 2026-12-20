"""The solution architecture view as text, JSON or SVG (deterministic)."""

from __future__ import annotations

import json
from html import escape
from typing import Any

_COLUMNS = (("service", "app", "job"), ("topic",), ("store",), ("external",))
_COLUMN_TITLES = ("containers", "topics and queues", "data stores", "external systems")


def status(r: dict[str, Any]) -> str:
    if (r["derived"] or r.get("observed")) and not r["declared"]:
        return "undeclared"
    if r["declared"] and not r["derived"] and not r.get("observed"):
        return "stale"
    return ""


def render_text(doc: dict[str, Any], findings: list[Any] | None = None) -> str:
    lines = []
    systems = {s["id"]: s for s in doc["systems"]}
    lines.append("containers:")
    for c in doc["containers"]:
        system = systems.get(c["system"], {}).get("label", c["system"])
        mult = f"×{c['multiplicity']}" if c.get("multiplicity") else ""
        code = f"{c['path']}/ ({c['language']})" if c.get("path") else ""
        lines.append(f"  {c['id']:<16} {c['kind']:<8} {c.get('technology', ''):<20} "
                     f"{mult:<3} {code:<28} [{system}]".rstrip())
    lines.append("")
    lines.append("relations:")
    traced = any(r.get("observed") is not None for r in doc["relations"])
    header = (f"  {'relation':<40} {'style':<6} {'kinds':<8} {'declared':<9} {'derived':<8} "
              + (f"{'observed':<9} " if traced else "") + "finding")
    lines.append(header)
    for r in doc["relations"]:
        rel = f"{r['from']} → {r['to']}" + (f" ({r['via']})" if r.get("via") else "")
        found = [status(r)] if status(r) else []
        found += r.get("hazards", [])
        lines.append(f"  {rel:<40} {r['style']:<6} {','.join(r['kinds']):<8} "
                     f"{'yes' if r['declared'] else 'no':<9} {'yes' if r['derived'] else 'no':<8} "
                     + (f"{_obs(r):<9} " if traced else "")
                     + f"{'; '.join(found)}".rstrip())
    if doc.get("unresolved"):
        lines.append("")
        lines.append("unresolved (static analysis could not place these; traces can):")
        for u in doc["unresolved"]:
            lines.append(f"  {u['container']}: {u['esd']} {u['kind']} {u['lane']} "
                         f"({u['file']}:{u['line']}): {u['reason']}")
    if doc.get("skipped"):
        lines.append("")
        lines.append("not analysed:")
        for cid, why in doc["skipped"].items():
            lines.append(f"  {cid}: {why}")
    if findings:
        lines.append("")
        lines.append("findings:")
        for f in findings:
            lines.append(f"  [{f.category}] {f.message}")
    return "\n".join(lines) + "\n"


def _obs(r: dict[str, Any]) -> str:
    return {True: "yes", False: "no"}.get(r.get("observed"), "-")  # type: ignore[arg-type]


def render_json(doc: dict[str, Any], findings: list[Any] | None = None) -> str:
    out = dict(doc)
    if findings is not None:
        out["findings"] = [{"category": f.category, "element": f.element, "detail": f.detail,
                            "message": f.message} for f in findings]
    return json.dumps(out, indent=2, sort_keys=True) + "\n"


_SVG_STYLE = (
    ".bg{fill:#fff}.col rect{fill:#f6f7f9;stroke:#d9dde3}.col text{font:600 12px sans-serif;"
    "fill:#555}.box rect{fill:#fff;stroke:#3b5b8c;stroke-width:1.4}"
    ".box.store rect{stroke:#3a7d44}.box.topic rect{stroke:#8a5a00}"
    ".box.external rect{stroke:#777;stroke-dasharray:5 3}"
    ".box text{font:12px sans-serif;fill:#222}.box .tech{font-size:10px;fill:#666}"
    ".rel{stroke:#3b5b8c;stroke-width:1.3;fill:none;marker-end:url(#av-arrow)}"
    ".rel.async{stroke:#8a5a00;stroke-dasharray:6 3}.rel.data{stroke:#3a7d44}"
    ".rel.undeclared{stroke:#c0392b;stroke-width:2}.rel.stale{stroke:#999;stroke-dasharray:2 4}"
    ".rel.observed{stroke-width:2.6}"
    ".lbl{font:10px sans-serif;fill:#333}.lbl.undeclared{fill:#c0392b}.lbl.stale{fill:#999}"
)


def render_svg(doc: dict[str, Any]) -> str:
    """Four columns — containers, topics, stores, externals — boxes in id
    order, straight relations labelled `via kinds`. Undeclared relations are
    red, stale ones dotted grey."""
    col_w, box_w, box_h, gap, top = 250, 190, 42, 26, 50
    cols: list[list[dict[str, Any]]] = [[] for _ in _COLUMNS]
    for c in doc["containers"]:
        for i, kinds in enumerate(_COLUMNS):
            if c["kind"] in kinds:
                cols[i].append(c)
    used = [i for i, col in enumerate(cols) if col]
    pos: dict[str, tuple[int, int]] = {}
    height = top + 40
    for ci, i in enumerate(used):
        for ri, c in enumerate(cols[i]):
            x, y = 30 + ci * col_w, top + 20 + ri * (box_h + gap)
            pos[c["id"]] = (x, y)
            height = max(height, y + box_h + 30)
    width = 30 + max(len(used), 1) * col_w
    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" class="av" width="{width}" '
            f'height="{height}" viewBox="0 0 {width} {height}">'),
           f"<style>{_SVG_STYLE}</style>",
           ('<defs><marker id="av-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" '
            'markerHeight="7" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="context-stroke"/>'
            '</marker></defs>'),
           f'<rect class="bg" x="0" y="0" width="{width}" height="{height}"/>']
    for ci, i in enumerate(used):
        x = 20 + ci * col_w
        out.append(f'<g class="col"><rect x="{x}" y="{top - 20}" width="{col_w - 20}" '
                   f'height="{height - top + 10}" rx="6"/><text x="{x + 8}" y="{top - 4}">'
                   f'{_COLUMN_TITLES[i]}</text></g>')
    for c in doc["containers"]:
        if c["id"] not in pos:
            continue
        x, y = pos[c["id"]]
        mult = f" ×{c['multiplicity']}" if c.get("multiplicity") == "N" else ""
        tech = c.get("technology", "")
        out.append(f'<g class="box {escape(c["kind"], quote=True)}" data-container="{escape(c["id"], quote=True)}">'
                   f'<rect x="{x}" y="{y}" width="{box_w}" height="{box_h}" rx="5"/>'
                   f'<text x="{x + 8}" y="{y + 17}">{escape(c["label"][:26] + mult)}</text>'
                   f'<text class="tech" x="{x + 8}" y="{y + 33}">{escape(tech[:30])}</text></g>')
    pairs: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in doc["relations"]:
        pairs.setdefault((r["from"], r["to"]), []).append(r)
    for r in doc["relations"]:
        if r["from"] not in pos or r["to"] not in pos or r["from"] == r["to"]:
            continue
        (x1, y1), (x2, y2) = pos[r["from"]], pos[r["to"]]
        ax = x1 + box_w if x2 > x1 else x1
        bx = x2 if x2 > x1 else x2 + box_w
        if x1 == x2:
            ax, bx = x1 + box_w, x2 + box_w
        siblings = pairs[(r["from"], r["to"])]
        # parallel relations (one per table or topic) fan out, never overlap
        shift = (siblings.index(r) * 2 - (len(siblings) - 1)) * 6
        ay, by = y1 + box_h // 2 + shift, y2 + box_h // 2 + shift
        cls = " ".join(x for x in ("rel", r["style"], status(r),
                                   "observed" if r.get("observed") else "") if x)
        out.append(f'<line class="{cls}" data-from="{escape(r["from"], quote=True)}" '
                   f'data-to="{escape(r["to"], quote=True)}" x1="{ax}" y1="{ay}" '
                   f'x2="{bx}" y2="{by}"/>')
        label = " ".join(x for x in (r.get("via", ""), ",".join(r["kinds"])) if x)
        lcls = " ".join(x for x in ("lbl", status(r)) if x)
        out.append(f'<text class="{lcls}" x="{(ax + bx) // 2 - 20}" '
                   f'y="{(ay + by) // 2 - 4 + shift * 2}">'
                   f'{escape(label)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


__all__ = ["render_json", "render_svg", "render_text", "status"]
