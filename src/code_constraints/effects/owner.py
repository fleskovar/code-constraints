"""Owner state and escapes on an execution spine (spec 18).

A post-pass over the `EsdBuilder` of one focal function, shared by the
language bindings. It adds three things the effect summaries already know but
the spine walk does not draw:

* **state reads** (`Step.reads`): the walker records every read of a field of
  the owner with its line; each is attached to the step on that line (or the
  first step after it, when the read sits in a statement that drew no step);
* **writes through an escaped handle** (spec 18.3): when a call hands `self`
  (or a field of it) to owned code, the callee's effects on that parameter are
  the collaborator's writes to the owner. They are drawn as messages on the
  state lane with `via` set to the collaborator's lane and a `handle`
  (`argument` or `retained`), and a retention window opens on the holder's lane
  when the callee keeps the handle;
* **field tracks** (spec 18.1, 18.2): one per field of the owner the function
  touches, with its role (`input`, `output`, `inout`, `scratch`) and a footer
  that lists the field's writes in program order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from code_constraints.effects.esd import MSG_FOR, EsdBuilder, LaneRef, Step, typeref
from code_constraints.effects.model import cut_path, join_path
from code_constraints.effects.summary import argument_for

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.model import CallSite, FunctionFacts


def annotate(model: BehaviourModel, facts: FunctionFacts, b: EsdBuilder) -> None:
    attach_reads(facts, b)
    escaped_handles(model, facts, b)
    relocate_elements(model, facts, b)
    field_tracks(model, facts, b)


# ------------------------------------------------------------------ reads


def attach_reads(facts: FunctionFacts, b: EsdBuilder) -> None:
    body = [s for s in b.steps if s.kind != "entry"]
    if not body:
        return
    for r in facts.reads:
        if not r.target:
            continue
        step = next((s for s in body if s.loc.get("line") == r.line), None)
        if step is None:
            step = next((s for s in body if s.loc.get("line", 0) > r.line), body[-1])
        entry = {"lane": "self", "target": r.target}
        if entry not in step.reads:
            step.reads.append(entry)
        if "self" not in b.lanes:
            b.state_lane("self" if facts.owner else "module", facts.owner)


# ------------------------------------------------------------------ escapes


def _step_for(b: EsdBuilder, cs: CallSite) -> Step | None:
    on_line = [s for s in b.steps if s.loc.get("line") == cs.line and s.kind != "entry"]
    for s in on_line:
        if s.callee and s.callee.get("symbol") in cs.targets:
            return s
    return on_line[0] if on_line else None


def collaborator_lane(target: str, owner: str) -> LaneRef:
    """The lane of the code that acts through a handle: its owning class."""
    if owner:
        short = owner.rsplit(".", 1)[-1]
        return LaneRef(short, "object", "", short, owner, owner)
    short = target.rsplit(".", 1)[-1]
    return LaneRef(short, "object", "", short)


def escaped_handles(model: BehaviourModel, facts: FunctionFacts, b: EsdBuilder) -> None:
    for cs in facts.calls:
        if not cs.targets:
            continue
        handed: list[tuple[str, Any]] = []  # (callee param, caller ref) per target below
        step: Step | None = None
        for target in cs.targets:
            callee = model.summaries.get(target)
            if callee is None:
                continue
            for p in callee.facts.param_names:
                ref = argument_for(cs, callee.facts, p)
                if ref is None or ref.root != "self":
                    continue
                if step is None:
                    step = _step_for(b, cs)
                    if step is None:
                        break
                handed.append((p, ref))
                _through_handle(model, facts, b, step, target, p, ref.path)
        if step is not None and handed:
            path = handed[0][1].path
            escape = "retained" if any(
                w.get("kind") == "retention" and w["from"] == step.id for w in b.windows
            ) else "argument"
            handle = {"root": "self", "escape": escape}
            if path:
                handle["path"] = path
            for m in step.messages:
                if m["kind"] == "call":
                    m["handle"] = handle
                    break


def _through_handle(model: BehaviourModel, facts: FunctionFacts, b: EsdBuilder, step: Step,
                    target: str, param: str, base_path: str) -> None:
    callee = model.summaries[target]
    retained = callee.retained.get(param)
    mine = [kv for kv in callee.effects.items()
            if kv[0].lane == f"param:{param}" and kv[0].kind in MSG_FOR]
    if not mine and retained is None:
        return  # e.g. the empty base method of a CHA dispatch
    collab = collaborator_lane(target, callee.facts.owner)
    lane_id = b.lane(collab)
    b.state_lane("self" if facts.owner else "module", facts.owner)
    escape = "retained" if retained is not None else "argument"
    handle: dict[str, Any] = {"root": "self", "escape": escape}
    if base_path:
        handle["path"] = base_path
    for key, ev in sorted(mine, key=lambda kv: (kv[0].kind, kv[0].target)):
        mkind = MSG_FOR[key.kind]
        path = cut_path(join_path(base_path, key.target))
        # The aggregated form of the same effect, without its author, goes.
        step.messages = [m for m in step.messages
                         if not (m["lane"] == "self" and m["kind"] == mkind
                                 and m.get("label", "") == path and not m.get("via"))]
        msg = b.msg(mkind, "self", path, via=lane_id, handle=dict(handle),
                    evidence=ev.chain(), function=target)
        if msg not in step.messages:
            step.messages.append(msg)
    if retained is not None and not any(
        w.get("kind") == "retention" and w.get("lane") == lane_id and w["from"] == step.id
        for w in b.windows
    ):
        b.windows.append({
            "kind": "retention", "id": b.next_window_id(), "lane": lane_id,
            "from": step.id, "root": "self" + (f".{base_path}" if base_path else ""),
            "holder": retained.holder or "?", "function": target,
            "evidence": retained.text,
        })


# ------------------------------------------------------------------ elements


def relocate_elements(model: BehaviourModel, facts: FunctionFacts, b: EsdBuilder) -> None:
    """`self.systems[].last_planner` changes an object the owner holds, not the
    owner: it moves to the lane of that field (`systems`), target `[].last_planner`."""
    if "self" not in b.lanes:
        return
    for step in b.steps:
        for item in (*step.messages, *step.effects):
            label_key = "label" if "label" in item else "target"
            target = str(item.get(label_key) or "")
            if item["lane"] != "self" or "[]." not in target or item.get("via"):
                continue
            head, rest = target.split("[", 1)
            if "." in head:
                continue
            info = model.env.attribute_type(facts.owner, head) if facts.owner else None
            lane_id = b.lane(LaneRef(head, "object", "", head,
                                     info.text if info is not None else "",
                                     info.qn if info is not None else ""))
            item["lane"] = lane_id
            item[label_key] = "[" + rest


# ------------------------------------------------------------------ field tracks


def _field(target: str) -> str:
    return target.split("[", 1)[0].split(".", 1)[0]


def _in_branch(b: EsdBuilder, step_id: str) -> bool:
    order = {s.id: i for i, s in enumerate(b.steps)}
    i = order.get(step_id, -1)
    for r in b.regions:
        if r["kind"] != "branch":
            continue
        for arm in r.get("arms") or []:
            if order.get(arm["first"], 10**6) <= i <= order.get(arm["last"], -1):
                return True
    return False


def _write_text(step: Step, msg: dict[str, Any]) -> str:
    if msg.get("via"):
        return f"{msg['kind'][0].upper()} via {msg['via']}"
    label = step.label.rstrip(";").strip()
    if step.kind == "plain":
        for op in (" += ", " -= ", " = "):
            if op in label and "==" not in label:
                lhs, rhs = label.split(op, 1)
                return f"← {lhs.split('.')[-1]} {op.strip()[0]} {rhs}" if op != " = " \
                    else f"← {rhs}"
        if label.endswith(")"):
            return label.rsplit(".", 1)[-1]
    return label


def field_tracks(model: BehaviourModel, facts: FunctionFacts, b: EsdBuilder) -> None:
    lane = b.lanes.get("self")
    if lane is None or not facts.owner:
        return
    events: dict[str, list[tuple[str, Step, dict[str, Any] | None]]] = {}
    for step in b.steps:
        for r in step.reads:
            if r["lane"] == "self":
                events.setdefault(_field(r["target"]), []).append(("R", step, None))
        for m in step.messages:
            if m["lane"] == "self" and m["kind"] in ("write", "mutate") and m.get("label"):
                events.setdefault(_field(m["label"]), []).append(("W", step, m))
    tracks = []
    for name, evs in events.items():
        if not name:
            continue
        kinds = [k for k, _s, _m in evs]
        if "W" not in kinds:
            role = "input"
        elif kinds[0] == "R":
            role = "inout"
        else:
            first_r = kinds.index("R") if "R" in kinds else -1
            role = "scratch" if first_r > 0 and "W" in kinds[first_r:] else "output"
        writes: list[str] = []
        for k, at, msg in evs:
            if k != "W" or msg is None:
                continue
            text = _write_text(at, msg)
            if _in_branch(b, at.id):
                text += " ?"
            if not writes or writes[-1] != text:
                writes.append(text)
        info = model.env.attribute_type(facts.owner, name)
        track: dict[str, Any] = {"path": name, "type": typeref(info.text or info.qn, info.qn),
                                 "role": role}
        if writes:
            track["footer"] = " → ".join(writes)
        tracks.append(track)
    if tracks:
        lane["fields"] = tracks


__all__ = ["annotate", "attach_reads", "collaborator_lane", "escaped_handles", "field_tracks"]
