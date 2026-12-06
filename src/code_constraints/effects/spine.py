"""Watched spines: the `@spine` tag, the shape of a spine, and what changed.

`@spine` marks a function to watch, such as a main loop or a request handler.
This module answers three questions about such functions, and about any
diagram that a person saved to compare later:

* **Which functions are watched, and how?** `tagged(model)` and
  `options(facts)` read the tag: a title, the lanes the function may touch
  (`allow`), the hazards it must not show (`forbid`), and whether its shape is
  frozen (`locked`).
* **What is the shape of a spine?** `shape(doc)` keeps what a reviewer cares
  about and drops what moves for no reason: each step's kind, label and
  effects, the lanes, the hazards and the effect signature. No ids, no line
  numbers: a blank line above a function does not change its shape.
  `shape_text` writes it one step per line, so a lock ledger entry is a diff a
  person can read; `shape_digest` hashes it.
* **What changed between two versions?** `diff(kind, old, new)` compares two
  documents of the same diagram: two spines step by step (aligned on kind and
  label, so an inserted step does not shift the rest), two component views
  edge by edge, two architecture views relation by relation. The result marks
  what was added, removed or changed, for the viewer to colour and for the CLI
  to print.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from code_constraints.effects.model import FunctionFacts

SPINE = "spine"
KINDS = ("spine", "components", "architecture")


# ------------------------------------------------------------------ the tag


@dataclass
class SpineTag:
    name: str = ""
    allow: list[str] = field(default_factory=list)
    forbid: list[str] = field(default_factory=list)
    locked: bool = False


def _str_list(text: str) -> list[str]:
    """`["a", "b"]` (Python, TypeScript), `new[] { "a", "b" }` (C#), `"a"`."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        found = re.findall(r"\"([^\"]*)\"|'([^']*)'", text)
        return [a or b for a, b in found] if found else [text]
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    return [str(value)]


def _bool(text: str) -> bool:
    return (text or "").strip().lower() in ("true", "1", "yes")


def options(facts: FunctionFacts) -> SpineTag | None:
    """The `@spine` options of a function, or None when it has no such tag."""
    if SPINE not in facts.tags:
        return None
    kw = {k.lower(): v for k, v in facts.tags[SPINE].items()}
    args = facts.tag_args.get(SPINE, []) if facts.tag_args else []
    name = kw.get("name", "") or (args[0] if args else "")
    return SpineTag(
        name=name.strip().strip("'\""),
        allow=_str_list(kw.get("allow", "")),
        forbid=_str_list(kw.get("forbid", "")),
        locked=_bool(kw.get("locked", "")),
    )


def tagged(model: Any) -> dict[str, SpineTag]:
    """Every function tagged `@spine`, by qualified name."""
    out: dict[str, SpineTag] = {}
    for qn in model.functions():
        tag = options(model.summaries[qn].facts)
        if tag is not None:
            out[qn] = tag
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ shape


def _effect_text(e: dict[str, Any]) -> str:
    target = e.get("target")
    return f"{e.get('kind', '?')} {e.get('lane', '?')}" + (f"({target})" if target else "")


def _static(effects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Traces add observed effects; a shape is what the code says.
    return [e for e in effects if e.get("provenance") != "observed"]


def _steps(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": s.get("id", ""),
            "kind": s.get("kind", ""),
            "label": s.get("label", ""),
            "effects": sorted({_effect_text(e) for e in _static(s.get("effects") or [])}),
        }
        for s in doc.get("steps") or []
    ]


def _hazard_text(h: dict[str, Any]) -> str:
    return ":".join(str(x) for x in (h.get("kind", ""), h.get("lane", ""), h.get("anomaly", "")) if x)


def _signature(doc: dict[str, Any]) -> list[str]:
    sig = doc.get("effectSignature") or {}
    return sorted({f"{e.get('kind', '?')} {lane}" for lane, es in sig.items() for e in _static(es)})


def shape(doc: dict[str, Any]) -> dict[str, Any]:
    """What a spine does, without ids or line numbers."""
    return {
        "steps": [{k: s[k] for k in ("kind", "label", "effects")} for s in _steps(doc)],
        "lanes": sorted(str(lane.get("id", "")) for lane in doc.get("lanes") or []),
        "hazards": sorted(_hazard_text(h) for h in doc.get("hazards") or []
                          if h.get("evidence") != "observed"),
        "signature": _signature(doc),
    }


def shape_digest(sh: dict[str, Any]) -> str:
    canon = json.dumps(sh, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def shape_text(sh: dict[str, Any]) -> str:
    """One step per line, then the hazards: the readable form of a shape."""
    lines = []
    for s in sh["steps"]:
        eff = "  " + " · ".join(s["effects"]) if s["effects"] else ""
        lines.append(f"{s['kind']}: {s['label']}{eff}")
    if sh["hazards"]:
        lines.append("hazards: " + ", ".join(sh["hazards"]))
    return "\n".join(lines)


def parse_shape_text(text: str) -> list[dict[str, Any]]:
    """The steps of a `shape_text`, enough to diff a ledger entry against now."""
    steps = []
    for line in (text or "").splitlines():
        if line.startswith("hazards: ") or ": " not in line:
            continue
        kind, _, rest = line.partition(": ")
        label, _, eff = rest.partition("  ")
        steps.append({"id": "", "kind": kind, "label": label,
                      "effects": [e for e in eff.split(" · ") if e]})
    return steps


# ------------------------------------------------------------------ diffs


def _align(old: list[tuple[str, str]], new: list[tuple[str, str]]) -> list[tuple[int | None, int | None]]:
    """Longest common subsequence on (kind, label): pairs of indices, with
    None for a step only one side has. Deterministic."""
    n, m = len(old), len(new)
    lcs = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            lcs[i][j] = (lcs[i + 1][j + 1] + 1 if old[i] == new[j]
                         else max(lcs[i + 1][j], lcs[i][j + 1]))
    out: list[tuple[int | None, int | None]] = []
    i = j = 0
    while i < n and j < m:
        if old[i] == new[j]:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif lcs[i + 1][j] >= lcs[i][j + 1]:
            out.append((i, None))
            i += 1
        else:
            out.append((None, j))
            j += 1
    out.extend((k, None) for k in range(i, n))
    out.extend((None, k) for k in range(j, m))
    return out


def _sets(old: list[str], new: list[str]) -> dict[str, list[str]]:
    a, b = set(old), set(new)
    return {"added": sorted(b - a), "removed": sorted(a - b)}


def diff_steps(old_steps: list[dict[str, Any]], new_steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pairs = _align([(s["kind"], s["label"]) for s in old_steps],
                   [(s["kind"], s["label"]) for s in new_steps])
    out: list[dict[str, Any]] = []
    for i, j in pairs:
        o = old_steps[i] if i is not None else None
        n = new_steps[j] if j is not None else None
        if o is None:
            out.append({"status": "added", "new": n})
        elif n is None:
            out.append({"status": "removed", "old": o})
        else:
            eff = _sets(o["effects"], n["effects"])
            status = "changed" if eff["added"] or eff["removed"] else "same"
            out.append({"status": status, "old": o, "new": n,
                        "effectsAdded": eff["added"], "effectsRemoved": eff["removed"]})
    return out


def _spine_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    steps = diff_steps(_steps(old), _steps(new))
    so, sn = shape(old), shape(new)
    return {
        "steps": steps,
        "lanes": _sets(so["lanes"], sn["lanes"]),
        "hazards": _sets(so["hazards"], sn["hazards"]),
        "signature": _sets(so["signature"], sn["signature"]),
    }


def _components_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    def edges(doc: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
        return {(e["from"], e["to"]): e for e in doc.get("edges") or []}

    eo, en = edges(old), edges(new)
    out_edges = []
    for key in sorted({*eo, *en}):
        o, n = eo.get(key), en.get(key)
        if o is None:
            out_edges.append({"status": "added", "from": key[0], "to": key[1], "kinds": n["kinds"]})  # type: ignore[index]
        elif n is None:
            out_edges.append({"status": "removed", "from": key[0], "to": key[1], "kinds": o["kinds"]})
        else:
            k = _sets(o.get("kinds") or [], n.get("kinds") or [])
            ov = (o.get("overlay") or "", n.get("overlay") or "")
            status = "changed" if k["added"] or k["removed"] or ov[0] != ov[1] else "same"
            out_edges.append({"status": status, "from": key[0], "to": key[1], "kinds": n["kinds"],
                              "kindsAdded": k["added"], "kindsRemoved": k["removed"],
                              "overlay": list(ov) if ov[0] != ov[1] else None})
    return {
        "components": _sets([c["id"] for c in old.get("components") or []],
                            [c["id"] for c in new.get("components") or []]),
        "edges": out_edges,
    }


def _architecture_diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    def rels(doc: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
        return {(r["from"], r["to"], r.get("via") or ""): r for r in doc.get("relations") or []
                if r.get("derived") or r.get("declared")}

    ro, rn = rels(old), rels(new)
    out = []
    for key in sorted({*ro, *rn}):
        o, n = ro.get(key), rn.get(key)
        row: dict[str, Any] = {"from": key[0], "to": key[1], "via": key[2]}
        if o is None:
            row.update(status="added", kinds=n["kinds"])  # type: ignore[index]
        elif n is None:
            row.update(status="removed", kinds=o["kinds"])
        else:
            k = _sets(o.get("kinds") or [], n.get("kinds") or [])
            row.update(status="changed" if k["added"] or k["removed"] else "same",
                       kinds=n["kinds"], kindsAdded=k["added"], kindsRemoved=k["removed"])
        out.append(row)
    return {
        "containers": _sets([c["id"] for c in old.get("containers") or []],
                            [c["id"] for c in new.get("containers") or []]),
        "relations": out,
    }


def diff(kind: str, old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    """What changed from `old` to `new`, two documents of the same diagram.
    A side that is None did not exist: the whole diagram is added or removed."""
    if kind not in KINDS:
        raise ValueError(f"unknown diagram kind {kind!r}; expected one of {', '.join(KINDS)}")
    empty: dict[str, Any] = {}
    body = {"spine": _spine_diff, "components": _components_diff,
            "architecture": _architecture_diff}[kind](old or empty, new or empty)
    body["kind"] = kind
    body["existed"] = {"old": old is not None, "new": new is not None}
    body["summary"] = summary(body)
    body["same"] = body["summary"] == "no change"
    return body


def summary(d: dict[str, Any]) -> str:
    """`2 steps added, 1 changed, 1 hazard added`, or `no change`."""
    if not d["existed"]["old"] and d["existed"]["new"]:
        return "new: not in the older version"
    if d["existed"]["old"] and not d["existed"]["new"]:
        return "gone: only in the older version"
    parts: list[str] = []

    def count(items: list[dict[str, Any]], noun: str) -> None:
        by: dict[str, int] = {}
        for it in items:
            by[it["status"]] = by.get(it["status"], 0) + 1
        bits = [f"{by[s]} {s}" for s in ("added", "removed", "changed") if by.get(s)]
        if bits:
            parts.append(f"{noun}: " + ", ".join(bits))

    def sets(s: dict[str, list[str]], noun: str) -> None:
        bits = [f"{len(s[k])} {k}" for k in ("added", "removed") if s[k]]
        if bits:
            parts.append(f"{noun}: " + ", ".join(bits))

    if d["kind"] == "spine":
        count(d["steps"], "steps")
        sets(d["lanes"], "lanes")
        sets(d["hazards"], "hazards")
    elif d["kind"] == "components":
        sets(d["components"], "components")
        count(d["edges"], "edges")
    else:
        sets(d["containers"], "containers")
        count(d["relations"], "relations")
    return "; ".join(parts) or "no change"


def diff_text(d: dict[str, Any], *, title: str = "") -> str:
    """The diff for a terminal: `+` added, `-` removed, `~` changed."""
    lines = [f"{title}: {d['summary']}" if title else d["summary"]]
    if d["kind"] == "spine":
        for s in d["steps"]:
            if s["status"] == "same":
                continue
            step = s.get("new") or s.get("old")
            mark = {"added": "+", "removed": "-", "changed": "~"}[s["status"]]
            text = f"  {mark} {step['kind']}: {step['label']}"
            if s["status"] == "changed":
                text += "  " + " ".join([*(f"+{e}" for e in s["effectsAdded"]),
                                         *(f"-{e}" for e in s["effectsRemoved"])])
            elif step["effects"]:
                text += "  " + " · ".join(step["effects"])
            lines.append(text)
        for noun in ("lanes", "hazards", "signature"):
            for k, mark in (("added", "+"), ("removed", "-")):
                lines.extend(f"  {mark} {noun[:-1] if noun != 'signature' else 'effect'}: {x}"
                             for x in d[noun][k])
    elif d["kind"] == "components":
        for k, mark in (("added", "+"), ("removed", "-")):
            lines.extend(f"  {mark} component: {x}" for x in d["components"][k])
        for e in d["edges"]:
            if e["status"] != "same":
                mark = {"added": "+", "removed": "-", "changed": "~"}[e["status"]]
                lines.append(f"  {mark} {e['from']} -> {e['to']}  {','.join(e['kinds'])}")
    else:
        for k, mark in (("added", "+"), ("removed", "-")):
            lines.extend(f"  {mark} container: {x}" for x in d["containers"][k])
        for r in d["relations"]:
            if r["status"] != "same":
                mark = {"added": "+", "removed": "-", "changed": "~"}[r["status"]]
                via = f" ({r['via']})" if r["via"] else ""
                lines.append(f"  {mark} {r['from']} -> {r['to']}{via}  {','.join(r['kinds'])}")
    return "\n".join(lines)


__all__ = ["KINDS", "SPINE", "SpineTag", "diff", "diff_steps", "diff_text", "options",
           "parse_shape_text", "shape", "shape_digest", "shape_text", "summary", "tagged"]
