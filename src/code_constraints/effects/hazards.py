"""Hazards on an execution spine (spec 6, 13.2–13.4, 18.3–18.5).

The analyses run on a finished ESD document plus the behaviour model, so they
are written once for every language binding. Each returns hazards in the IR
shape of spec 7 (`id`, `kind`, `severity`, `from`/`to`/`window`/`lane`,
`message`, `fix`, `evidence`), and the exposure analysis also adds `exposure`
windows.

| Hazard | Raised when |
| --- | --- |
| `held_value` | a local defined from a read of a lane is used after a suspension, and something else can write that lane during it (13.2) |
| `exposure` | a write to a shared lane depends on an earlier read of it, with no guard strong enough in between (13.3) |
| `dual_write` | two writes or emits on different resources or queues with no guard covering both (13.3) |
| `unobserved_future` | a pending window that is never awaited (13.4) |
| `held_resource` | a guard region contains the start of a suspension (13.4) |
| `effect_outside_tx` | a write to a lane that has a transaction elsewhere in the function, outside it (13.4) |
| `unguaranteed_abandon` | a suspension that may never resume while a guard spans it (13.4) |
| `order_dependent_effects` | effects inside a loop over an unordered collection (18.5) |
| `retained_escape` | a collaborator keeps `self` after the call returns (18.3) |
| `overwritten_effect` | the spine overwrites a field a collaborator wrote through `self`, with no read between (18.6) |
| `wide_handle` | `self` is handed out whole, but the code receiving it changes only a few fields (18.8) |
| `reentrant_partial_state` | the owner hands out `self` between writes to fields an `@invariant` ties together (18.4) |

What the analysis does not do: it orders steps linearly (loops and branches
are not unrolled), a redefinition of the held local between the resume and the
use counts as revalidation, and `atomic`/`cas` library flags are not yet read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from code_constraints.effects.model import EffectKey

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

HAZARD_KINDS: tuple[str, ...] = (
    "held_value", "exposure", "dual_write", "unobserved_future", "held_resource",
    "effect_outside_tx", "unguaranteed_abandon", "order_dependent_effects",
    "retained_escape", "overwritten_effect", "wide_handle", "reentrant_partial_state",
)

#: Guard kinds and resource guarantees that prevent a lost update (spec 6.4).
_PREVENTS_LOST_UPDATE = ("lock", "mutex", "semaphore", "serializable", "repeatable read",
                         "single-writer", "snapshot")

_WRITES = ("write", "mutate")


class _Doc:
    """Indexes over one ESD document."""

    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc = doc
        self.steps: list[dict[str, Any]] = doc.get("steps") or []
        self.pos = {s["id"]: i for i, s in enumerate(self.steps)}
        self.lanes = {lane["id"]: lane for lane in doc.get("lanes") or []}
        self.regions: list[dict[str, Any]] = doc.get("regions") or []
        self.windows: list[dict[str, Any]] = doc.setdefault("windows", [])
        self.focal = doc.get("focal") or {}

    def span(self, r: dict[str, Any]) -> tuple[int, int]:
        return self.pos.get(r["first"], -1), self.pos.get(r["last"], -2)

    def guards(self) -> list[dict[str, Any]]:
        return [r for r in self.regions if r["kind"] == "guard"]

    def covering(self, i: int, j: int, lane: str | None = None) -> list[dict[str, Any]]:
        out = []
        for g in self.guards():
            a, b = self.span(g)
            if a <= i and j <= b and (lane is None or g.get("lane") in (lane, "?")):
                out.append(g)
        return out

    def defines(self, s: dict[str, Any]) -> set[str]:
        return {d["name"] for d in s.get("defines") or []}

    def uses(self, s: dict[str, Any]) -> set[str]:
        return set(s.get("uses") or [])

    def reads(self, s: dict[str, Any]) -> list[tuple[str, str]]:
        """(lane, target) of each read at the step: read messages, and state reads."""
        out = [(m["lane"], m.get("label", "")) for m in s.get("messages") or []
               if m["kind"] == "read"]
        out += [(r["lane"], r["target"]) for r in s.get("reads") or []]
        return out

    def writes(self, s: dict[str, Any]) -> list[dict[str, Any]]:
        return [m for m in s.get("messages") or [] if m["kind"] in _WRITES]

    def lane_kind(self, lane: str) -> str:
        return str((self.lanes.get(lane) or {}).get("kind", ""))


class _Ids:
    def __init__(self, doc: dict[str, Any]) -> None:
        self.n = len(doc.get("hazards") or [])
        used = [int(w["id"][1:]) for w in doc.get("windows") or []
                if str(w.get("id", ""))[1:].isdigit()]
        self.w = max(used, default=-1) + 1

    def hazard(self) -> str:
        hid = f"h{self.n}"
        self.n += 1
        return hid

    def window(self) -> str:
        wid = f"w{self.w}"
        self.w += 1
        return wid


def _hz(ids: _Ids, kind: str, severity: str, message: str, **extra: Any) -> dict[str, Any]:
    out = {"id": ids.hazard(), "kind": kind, "severity": severity, "message": message,
           "evidence": "static"}
    out.update({k: v for k, v in extra.items() if v not in (None, "")})
    return out


# ------------------------------------------------------------------ entry point


def analyse(model: BehaviourModel, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Every hazard of one ESD. Adds exposure windows to `doc` as a side effect."""
    d = _Doc(doc)
    ids = _Ids(doc)
    found: list[dict[str, Any]] = []
    found += _retained_escapes(model, d, ids)
    found += _overwritten(d, ids)
    found += _wide_handles(model, d, ids)
    found += _reentrant_partial_state(model, d, ids)
    found += _order_dependent(d, ids)
    found += _held_values(model, d, ids)
    found += _exposures(model, d, ids)
    found += _dual_writes(d, ids)
    found += _unobserved_futures(d, ids)
    found += _held_resources(d, ids)
    found += _effect_outside_tx(d, ids)
    found += _unguaranteed_abandon(d, ids)
    return found


# ------------------------------------------------------------------ writers


def canonical_of(model: BehaviourModel, d: _Doc, lane: str, target: str) -> str:
    """The canonical lane (spec 13.1) of a diagram lane plus a target."""
    kind = d.lane_kind(lane)
    if kind == "state":
        owner = str(d.focal.get("name", "")).rsplit(".", 1)[0] if d.focal.get("owner") else ""
        owner = (d.focal.get("owner") or {}).get("symbol", owner)
        return model.canonical(EffectKey("R", "self", target, owner))
    if kind == "object":
        typ = ((d.lanes.get(lane) or {}).get("type") or {}).get("symbol", "")
        if typ:
            return model.canonical(EffectKey("R", "obj", target, typ))
    return lane


def other_writers(model: BehaviourModel, focal: str, canonical: str) -> list[str]:
    """Functions other than the focal one (and its callees) that write the
    lane, from the effect index and the `resources:` table of effects.yaml."""
    from code_constraints.effects.summary import transitive_callees

    mine = {focal, *transitive_callees(focal, model.summaries)}
    out: list[str] = []
    for a in model.index.by_lane.get(canonical, []):
        if a.kind not in ("W", "M", "E") or a.function in mine or a.function in out:
            continue
        s = model.summaries.get(a.function)
        if s is not None and s.facts.is_constructor:
            continue  # runs before the object is shared: never concurrent
        out.append(a.function)
    spec = model.library.resources.get(canonical) or {}
    for w in spec.get("writers") or []:
        if str(w) not in mine and str(w) not in out:
            out.append(str(w))
    return out


def _shared(model: BehaviourModel, canonical: str) -> bool:
    return bool((model.library.resources.get(canonical) or {}).get("shared"))


# ------------------------------------------------------------------ section 18


def _retained_escapes(model: BehaviourModel, d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    owner = (d.focal.get("owner") or {}).get("display", "the owner")
    for w in d.windows:
        if w.get("kind") != "retention":
            continue
        step = d.steps[d.pos[w["from"]]]
        fields = sorted({m.get("label", "") for m in step.get("messages") or []
                         if m.get("via") == w["lane"] and m["kind"] in _WRITES})
        method = str(w.get("function", "")).rsplit(".", 1)[-1]
        what = f"; it is now a writer of {owner}.{', '.join(fields)} everywhere" if fields else ""
        out.append(_hz(
            ids, "retained_escape", "warning",
            f"{w['lane']} keeps `{w.get('root', 'self')}` after `{method}` returns "
            f"({w.get('evidence') or w.get('holder')}){what}.",
            window=w["id"], **{"from": w["from"]}, lane=w["lane"],
            fix="Keep the values the collaborator needs, not the owner; or pass a "
                "read-only view.",
        ))
    return out


def _overwritten(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    for i, s in enumerate(d.steps):
        for m in s.get("messages") or []:
            if not (m["lane"] == "self" and m["kind"] in _WRITES and m.get("via")):
                continue
            field = m.get("label", "")
            for j in range(i + 1, len(d.steps)):
                t = d.steps[j]
                if any(lane == "self" and tg.split("[")[0] == field for lane, tg in d.reads(t)):
                    break
                if any(mm["lane"] == "self" and mm.get("label") == field
                       and mm["kind"] in _WRITES and not mm.get("via")
                       for mm in t.get("messages") or []):
                    out.append(_hz(
                        ids, "overwritten_effect", "warning",
                        f"{m['via']}'s write of `{field}` at {s['id']} is overwritten by "
                        f"`{t['label']}` at {t['id']} with no read between.",
                        **{"from": s["id"], "to": t["id"]}, lane="self", target=field,
                        fix="Remove one of the writes: the two components disagree about "
                            f"who owns `{field}`.",
                    ))
                    break
    return out


def _owner_fields(model: BehaviourModel, owner: str) -> list[str]:
    names: list[str] = []
    for qn in model.env.mro(owner) if owner in model.env.classes else []:
        for a in model.env.classes[qn].attributes:
            if a.name not in names and not getattr(a, "is_static", False):
                names.append(a.name)
    return names


def _wide_handles(model: BehaviourModel, d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    owner = (d.focal.get("owner") or {}).get("symbol", "")
    fields = _owner_fields(model, owner)
    if len(fields) < 2:
        return out
    for s in d.steps:
        handles = [m for m in s.get("messages") or []
                   if m.get("handle") and not m["handle"].get("path") and m["kind"] == "call"]
        if not handles:
            continue
        via = [m for m in s.get("messages") or [] if m.get("via")]
        touched = sorted({m.get("label", "").split("[")[0].split(".")[0] for m in via} - {""})
        if not touched or len(touched) >= len(fields):
            continue
        who = sorted({m["via"] for m in via})
        out.append(_hz(
            ids, "wide_handle", "info",
            f"{', '.join(who)} receive the whole {owner.rsplit('.', 1)[-1]} but only change "
            f"{', '.join(touched)} (of {', '.join(fields)}).",
            **{"from": s["id"]}, lane="self",
            fix="Pass a narrower interface (one method per change it needs), so the handle "
                "shrinks from `self` to the fields it changes.",
        ))
    return out


def invariant_groups(model: BehaviourModel, owner: str) -> list[tuple[str, set[str]]]:
    """`@invariant("count == len(commands)")` on the owner -> the fields it names."""
    cls = model.env.classes.get(owner)
    if cls is None:
        return []
    fields = set(_owner_fields(model, owner))
    out = []
    for r in cls.rules:
        if r.name != "invariant":
            continue
        for raw in [*r.args, *r.kwargs.values()]:
            text = raw.strip().strip("'\"")
            names = {w for w in re.findall(r"[A-Za-z_]\w*", text) if w in fields}
            if len(names) >= 2:
                out.append((text, names))
    return out


def _reentrant_partial_state(model: BehaviourModel, d: _Doc, ids: _Ids
                             ) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    owner = (d.focal.get("owner") or {}).get("symbol", "")
    groups = invariant_groups(model, owner)
    if not groups:
        return out

    def spine_writes(s: dict[str, Any]) -> set[str]:
        return {m.get("label", "").split("[")[0].split(".")[0]
                for m in s.get("messages") or []
                if m["lane"] == "self" and m["kind"] in _WRITES and not m.get("via")}

    for i, s in enumerate(d.steps):
        if not any(m.get("handle") and m["kind"] == "call" for m in s.get("messages") or []):
            continue
        before = set().union(*(spine_writes(t) for t in d.steps[:i])) if i else set()
        after = set().union(*(spine_writes(t) for t in d.steps[i + 1:]))
        for text, names in groups:
            if before & names and after & names:
                out.append(_hz(
                    ids, "reentrant_partial_state", "warning",
                    f"`self` is handed out at {s['id']} between writes to "
                    f"{', '.join(sorted(before & names))} and "
                    f"{', '.join(sorted(after & names))}, which `{text}` ties together: "
                    f"the collaborator sees a half-updated owner.",
                    **{"from": s["id"]}, lane="self",
                    fix="Finish the related writes before handing out `self`, or hand out "
                        "a narrower interface.",
                ))
    return out


def _order_dependent(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    for r in d.regions:
        if r["kind"] != "loop" or not r.get("unordered"):
            continue
        a, b = d.span(r)
        effects = [s for s in d.steps[a:b + 1]
                   if any(e["kind"] in ("W", "M", "E") for e in s.get("effects") or [])]
        if effects:
            out.append(_hz(
                ids, "order_dependent_effects", "warning",
                f"The loop over `{r.get('over', '')}` iterates an unordered collection and "
                f"has effects ({', '.join(s['id'] for s in effects)}): their order is "
                f"unspecified.",
                **{"from": r["first"], "to": r["last"]},
                fix="Iterate a sorted view, or an ordered collection.",
            ))
    return out


# ------------------------------------------------------------------ section 13.2


def _held_values(model: BehaviourModel, d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    focal = str(d.focal.get("name", ""))
    mult = str(d.focal.get("multiplicity", "?"))
    for w in d.windows:
        if w.get("kind") != "suspension" or not w.get("to"):
            continue
        wf, wt = d.pos[w["from"]], d.pos[w["to"]]
        # the last definition of each local before the suspension; what the
        # suspending step itself defines (`row = await q()`) arrives at resume
        last_def: dict[str, int] = {}
        for i in range(wf):
            for v in d.defines(d.steps[i]):
                last_def[v] = i
        for var, di in sorted(last_def.items()):
            sources = d.reads(d.steps[di])
            if not sources:
                continue
            for ui in range(wt, len(d.steps)):
                u = d.steps[ui]
                if any(var in d.defines(d.steps[k]) for k in range(di + 1, ui)):
                    break  # redefined before the use: revalidated
                if var not in d.uses(u):
                    continue
                for lane, target in sources:
                    canon = canonical_of(model, d, lane, target)
                    writers = other_writers(model, focal, canon)
                    self_writes = mult == "N" and any(
                        lane == m["lane"] for s in d.steps for m in d.writes(s))
                    if not writers and not self_writes:
                        continue
                    who = ", ".join(writers) if writers else f"{focal} ×N"
                    out.append(_hz(
                        ids, "held_value", "error" if writers else "warning",
                        f"`{var}` is read from {canon} at {d.steps[di]['id']} and used at "
                        f"{u['id']} after the suspension {w['id']}, while {who} can write "
                        f"{canon}.",
                        window=w["id"], **{"from": d.steps[di]["id"], "to": u["id"]},
                        lane=lane, writers=writers,
                        fix=f"Read {canon} again after the suspension (a revalidation), or "
                            f"copy what you need before it.",
                    ))
                break
    return out


# ------------------------------------------------------------------ section 13.3


def _dependents(d: _Doc, start: int, end: int, seeds: set[str]) -> set[str]:
    """Locals whose values flow from `seeds` between steps start..end."""
    live = set(seeds)
    for k in range(start + 1, end):
        s = d.steps[k]
        if d.uses(s) & live:
            live |= d.defines(s)
    return live


def _base(target: str) -> str:
    return target.split("[", 1)[0].split(".", 1)[0]


def _exposures(model: BehaviourModel, d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    focal = str(d.focal.get("name", ""))
    mult = str(d.focal.get("multiplicity", "?"))
    new_windows = []
    for wi, w in enumerate(d.steps):
        for wm in d.writes(w):
            lane = wm["lane"]
            if d.lane_kind(lane) not in ("resource", "state", "object") or wm.get("via"):
                continue
            target = wm.get("label", "")
            canon = canonical_of(model, d, lane, target)
            res_canon = lane if d.lane_kind(lane) == "resource" else canon
            spec = model.library.resources.get(res_canon) or {}
            writers = other_writers(model, focal, canon)
            if lane != canon:
                writers += [x for x in other_writers(model, focal, lane) if x not in writers]
            if not (writers or mult == "N"):
                continue
            guarantee = str(spec.get("guarantee", "none")).lower()
            if any(guarantee.startswith(p) for p in _PREVENTS_LOST_UPDATE):
                continue
            chosen: int | None = None
            for vi in range(wi - 1, -1, -1):
                v = d.steps[vi]
                hits = [t for ln, t in d.reads(v) if ln == lane
                        and (not t or not target or _base(t) == _base(target))]
                if not hits:
                    continue
                if d.uses(w) & _dependents(d, vi, wi, d.defines(v)):
                    chosen = vi
                    break
            if chosen is None:
                continue
            guards = d.covering(chosen, wi, lane)
            if any(str(g.get("guard", "")).lower() in _PREVENTS_LOST_UPDATE
                   or str(g.get("strength", "")).lower() in _PREVENTS_LOST_UPDATE
                   for g in guards):
                continue
            wid = ids.window()
            v = d.steps[chosen]
            window = {"kind": "exposure", "id": wid, "lane": lane, "from": v["id"],
                      "to": w["id"], "anomaly": "lost_update"}
            if guards:
                window["guardedBy"] = guards[0]["id"]
            new_windows.append(window)
            who = ", ".join(writers) if writers else f"{focal} ×N"
            out.append(_hz(
                ids, "exposure", "error",
                f"Lost update on {res_canon}{f' ({target})' if target else ''}: "
                f"`{w['label']}` at {w['id']} writes a value computed from "
                f"`{v['label']}` at {v['id']}, with no guard between, while {who} can "
                f"write it (guarantee: {guarantee}).",
                window=wid, **{"from": v["id"], "to": w["id"]}, lane=lane, anomaly="lost_update",
                writers=writers,
                fix="Make the update atomic (one statement, compare-and-swap on a version, "
                    "a lock), or give the lane a single writer.",
            ))
    d.windows.extend(new_windows)
    return out


def _dual_writes(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    seen: set[tuple[str, str]] = set()
    prev: tuple[int, str] | None = None
    for i, s in enumerate(d.steps):
        for m in s.get("messages") or []:
            if m["kind"] not in ("write", "emit") or d.lane_kind(m["lane"]) not in (
                    "resource", "queue"):
                continue
            lane = m["lane"]
            if (prev is not None and prev[1] != lane and (prev[1], lane) not in seen
                    and not d.covering(prev[0], i)):
                seen.add((prev[1], lane))
                a = d.steps[prev[0]]
                out.append(_hz(
                    ids, "dual_write", "warning",
                    f"{a['id']} writes {prev[1]} and {s['id']} writes {lane} with no "
                    f"shared atomic scope: a failure between them leaves one without "
                    f"the other.",
                    **{"from": a["id"], "to": s["id"]}, lane=lane,
                    fix="Use a transactional outbox, or make the consumer idempotent.",
                ))
            prev = (i, lane)
    return out


# ------------------------------------------------------------------ section 13.4


def _unobserved_futures(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    return [
        _hz(ids, "unobserved_future", "warning",
            f"The future started at {w['from']} on {w.get('lane', '?')} is never awaited: "
            f"its failure is lost.",
            window=w["id"], **{"from": w["from"]}, lane=w.get("lane"),
            fix="Await it, or attach a handler that logs its failure.")
        for w in d.windows if w.get("kind") == "pending" and not w.get("to")
        and not w.get("observedBy")  # `.catch(...)` handles its failure
    ]


def _held_resources(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    for w in d.windows:
        if w.get("kind") != "suspension":
            continue
        i = d.pos[w["from"]]
        for g in d.covering(i, i):
            out.append(_hz(
                ids, "held_resource", "warning",
                f"The {g.get('guard', 'guard')} on {g.get('lane', '?')} is held across the "
                f"suspension at {w['from']}.",
                window=w["id"], **{"from": w["from"]}, lane=g.get("lane"),
                fix="Do the awaited work before taking the guard, or keep the guard short.",
            ))
    return out


def _effect_outside_tx(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    tx_lanes = {g.get("lane") for g in d.guards() if g.get("guard") == "transaction"}
    for i, s in enumerate(d.steps):
        for m in d.writes(s):
            if m["lane"] in tx_lanes and not any(
                    g.get("guard") == "transaction" for g in d.covering(i, i, m["lane"])):
                out.append(_hz(
                    ids, "effect_outside_tx", "error",
                    f"{s['id']} writes {m['lane']} outside the transaction the function "
                    f"opens on it.",
                    **{"from": s["id"]}, lane=m["lane"],
                    fix="Move the write inside the transaction.",
                ))
    return out


def _unguaranteed_abandon(d: _Doc, ids: _Ids) -> list[dict[str, Any]]:
    out = []
    for w in d.windows:
        if w.get("kind") != "suspension" or (w.get("abandon") or {}).get("guaranteed", True):
            continue
        if not w.get("to"):
            continue
        guards = d.covering(d.pos[w["from"]], d.pos[w["to"]])
        if guards:
            out.append(_hz(
                ids, "unguaranteed_abandon", "warning",
                f"The suspension {w['id']} may never resume while the "
                f"{guards[0].get('guard', 'guard')} on {guards[0].get('lane', '?')} is held.",
                window=w["id"], **{"from": w["from"]},
                fix="Release the guard before suspending, or use try/finally.",
            ))
    return out


def summarise(hazards: Iterable[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for h in hazards:
        counts[h["kind"]] = counts.get(h["kind"], 0) + 1
    return ", ".join(f"{k} ×{n}" for k, n in sorted(counts.items())) or "none"


__all__ = ["HAZARD_KINDS", "analyse", "canonical_of", "invariant_groups", "other_writers",
           "summarise"]
