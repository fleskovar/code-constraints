"""Execution spine diagrams: the IR (spec section 7) and its builder.

An ESD is one JSON document per focal function. This module holds the parts
that do not depend on the language:

* `EsdBuilder`: steps, lanes, messages, regions and windows, assembled in
  program order. It is a port of the reference extractor's bookkeeping (spec
  9.1).
* lane mapping: how an effect in the function's frame (`self`, `param:x`,
  `global:m.n`, a resource name) becomes a lane of the diagram;
* the effect signature (spec 4.3), from the same summaries the rules read;
* `validate`, the invariants of spec 7.1.

The language bindings (`python/esd.py`, `csharp/esd.py`) walk the focal body
in evaluation order and call the builder. They do not classify calls
themselves: a recording subclass of the effects walker captures, for every
call node, the resolution and the effects the walker already computed. So a
diagram cannot disagree with the rules that point at it.

Layout and SVG live in `esd_render.py`.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from code_constraints.effects.model import EffectKey

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.model import FunctionFacts

ESD_VERSION = "0.1"

#: Effect kind -> message kind (spec 3.3). N has no lane; `?` is a badge only.
MSG_FOR = {"R": "read", "W": "write", "M": "mutate", "E": "emit"}

#: The pseudo-lane of `N` effects. It is not drawn, and the validator accepts it.
AMBIENT = "ambient"
UNKNOWN_LANE = "?"


class EsdError(ValueError):
    """The focal function cannot be diagrammed (not found, no walker)."""


def typeref(text: str, symbol: str = "", *, inferred: bool = False) -> dict[str, Any]:
    """A `TypeRef` (spec 7). An undetermined type is `?` / unknown — never
    omitted (invariant 9)."""
    text = (text or "").strip()
    if not text:
        return {"display": "?", "kind": "unknown"}
    display = text
    if symbol and "." in symbol and text == symbol:
        display = symbol.rsplit(".", 1)[-1]
    out: dict[str, Any] = {"display": display}
    if symbol:
        out["symbol"] = symbol
    if text.endswith("?") or text.startswith("Optional[") or "| None" in text:
        out["nullable"] = True
    if inferred:
        out["inferred"] = True
    return out


# ------------------------------------------------------------------ lanes


@dataclass(frozen=True)
class LaneRef:
    """Where an effect or a message lands on the diagram."""

    id: str
    kind: str  # object | state | resource | queue | resumer | ghost
    target: str = ""
    label: str = ""
    type: str = ""
    symbol: str = ""


def lane_of_frame(lane: str, path: str, owner: str, kind: str,
                  resource_kind: dict[str, str] | None = None) -> LaneRef | None:
    """The diagram lane of an effect in the focal function's frame.

    All owner state — fields of `self`, static fields, module globals — is the
    one state lane `self` (spec 2), with the field path as target. Parameters
    are object lanes named after the parameter. Anything else is a resource
    named by the library rule, or a queue when the effect is an emit."""
    if lane == AMBIENT:
        return None
    if lane == "self":
        return LaneRef("self", "state", path)
    if lane.startswith("static:"):
        cls = lane[len("static:"):].rsplit(".", 1)[-1]
        return LaneRef("self", "state", f"{cls}.{path}" if path else cls)
    if lane.startswith("global:"):
        name = lane[len("global:"):].rsplit(".", 1)[-1]
        return LaneRef("self", "state", f"{name}.{path}" if path else name)
    if lane.startswith("param:"):
        name = lane[len("param:"):]
        return LaneRef(name, "object", path, name, owner)
    if lane in ("obj", "fresh", UNKNOWN_LANE, ""):
        if owner:
            short = owner.rsplit(".", 1)[-1]
            return LaneRef(short, "object", path, short, owner)
        return LaneRef(UNKNOWN_LANE, "object", path, "?")
    rk = (resource_kind or {}).get(lane) or ("queue" if kind == "E" else "resource")
    return LaneRef(lane, rk, path, lane)


def receiver_lane(root: str, path: str, type_text: str) -> LaneRef | None:
    """The lane a call message goes to: the receiver's root symbol (spec 8,
    stage 6). `self.repo.save()` goes to lane `repo`; a call on `self` itself
    is a call into the owner and has no message."""
    if root == "self":
        if not path:
            return None
        head = path.split(".", 1)[0].split("[", 1)[0]
        return LaneRef(head, "object", "", head, type_text)
    if root.startswith("param:"):
        name = root[len("param:"):]
        return LaneRef(name, "object", "", name, type_text)
    if root.startswith("static:"):
        cls = root[len("static:"):]
        short = cls.rsplit(".", 1)[-1]
        return LaneRef(short, "object", "", short, cls)
    if root.startswith("global:"):
        name = root[len("global:"):].rsplit(".", 1)[-1]
        return LaneRef(name, "object", "", name, type_text)
    if root.startswith("local:"):
        name = root[len("local:"):]
        return LaneRef(name, "object", "", name, type_text)
    return None


# ------------------------------------------------------------------ builder


@dataclass
class Step:
    id: str
    kind: str
    label: str
    loc: dict[str, Any]
    effects: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    callee: dict[str, Any] | None = None
    resumeCondition: str | None = None
    defines: list[dict[str, Any]] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    reads: list[dict[str, str]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id, "kind": self.kind, "label": self.label, "loc": self.loc,
            "effects": self.effects, "messages": self.messages,
        }
        if self.callee is not None:
            out["callee"] = self.callee
        if self.resumeCondition:
            out["resumeCondition"] = self.resumeCondition
        if self.defines:
            out["defines"] = self.defines
        if self.uses:
            out["uses"] = self.uses
        if self.reads:
            out["reads"] = self.reads
        return out


class EsdBuilder:
    """Steps, lanes, regions and windows of one focal function, in program order."""

    def __init__(self, file: str) -> None:
        self.file = file
        self.steps: list[Step] = []
        self.lanes: dict[str, dict[str, Any]] = {}
        self.regions: list[dict[str, Any]] = []
        self.windows: list[dict[str, Any]] = []
        self.hazards: list[dict[str, Any]] = []
        self.open_window: dict[str, Any] | None = None
        self.merge_ok = False
        #: local name -> pending window it holds (an un-awaited future)
        self.futures: dict[str, dict[str, Any]] = {}
        #: local name -> (step id, type) of the construction that bound it
        self.created: dict[str, tuple[str, str]] = {}

    # ---- steps ----------------------------------------------------------

    def new(self, kind: str, label: str, line: int) -> Step:
        step = Step(f"s{len(self.steps)}", kind, label, {"file": self.file, "line": line})
        if self.open_window is not None:  # the first step after a suspension
            self.open_window["to"] = step.id
            step.messages.append(self.msg("resume", self.open_window["resumer"], "resume"))
            self.open_window = None
        self.steps.append(step)
        self.merge_ok = False
        return step

    def pure(self, label: str, line: int) -> Step:
        """Consecutive pure statements merge into one `plain` step (spec 8, stage 4)."""
        if self.merge_ok and self.steps and self.steps[-1].kind == "plain" and \
                not self.steps[-1].effects and not self.steps[-1].messages:
            last = self.steps[-1]
            last.label = last.label.removesuffix(" …") + " …"
            return last
        step = self.new("plain", label[:60], line)
        self.merge_ok = True
        return step

    def msg(self, kind: str, lane: str, label: str = "", **extra: Any) -> dict[str, Any]:
        out = {"kind": kind, "lane": lane, "label": label, "provenance": "static"}
        out.update({k: v for k, v in extra.items() if v is not None})
        return out

    # ---- lanes ----------------------------------------------------------

    def lane(self, ref: LaneRef) -> str:
        lane = self.lanes.get(ref.id)
        if lane is None:
            lane = {"id": ref.id, "label": ref.label or ref.id, "kind": ref.kind,
                    "provenance": "static"}
            if ref.type or ref.kind in ("object", "state"):
                lane["type"] = typeref(ref.type, ref.symbol or (ref.type if "." in ref.type else ""))
            self.lanes[ref.id] = lane
        elif lane["kind"] == "object" and ref.kind in ("resource", "queue"):
            lane["kind"] = ref.kind
        return ref.id

    def state_lane(self, label: str, owner: str) -> None:
        if "self" not in self.lanes:
            self.lanes["self"] = {"id": "self", "label": label, "kind": "state",
                                  "type": typeref(owner, owner), "provenance": "static"}

    # ---- effects and messages -------------------------------------------

    def effect(self, step: Step, kind: str, ref: LaneRef | None, *, resolution: int = 0,
               message: bool = True) -> None:
        lane_id = self.lane(ref) if ref is not None else (AMBIENT if kind == "N" else UNKNOWN_LANE)
        if ref is None and kind == "?":
            self.lane(LaneRef(UNKNOWN_LANE, "object", "", "?"))
        target = ref.target if ref is not None else ""
        eff = {"kind": kind, "lane": lane_id, "provenance": "static", "resolution": resolution}
        if target:
            eff["target"] = target
        if eff not in step.effects:
            step.effects.append(eff)
        mkind = MSG_FOR.get(kind)
        if message and mkind and ref is not None:
            label = target or ""
            m = self.msg(mkind, lane_id, label)
            if m not in step.messages:
                step.messages.append(m)

    # ---- regions and windows ---------------------------------------------

    def span_start(self) -> int:
        self.merge_ok = False
        return len(self.steps)

    def span_end(self, start: int) -> tuple[str, str] | None:
        self.merge_ok = False  # never merge across a region edge
        if len(self.steps) > start:
            return self.steps[start].id, self.steps[-1].id
        return None

    def region(self, kind: str, sp: tuple[str, str] | None, **extra: Any) -> None:
        if sp:
            self.regions.append({"kind": kind, "id": f"r{len(self.regions)}",
                                 "first": sp[0], "last": sp[1], **extra})

    def branch(self, test: str, arms: list[tuple[str, tuple[str, str] | None]]) -> None:
        real = [{"label": label, "first": sp[0], "last": sp[1]} for label, sp in arms if sp]
        if real:
            self.regions.append({"kind": "branch", "id": f"r{len(self.regions)}",
                                 "test": test, "arms": real})

    def suspend(self, step: Step, resumer: str, condition: str) -> None:
        self.lane(LaneRef(resumer, "resumer", "", resumer))
        step.resumeCondition = condition
        step.messages.append(self.msg("emit", resumer, "suspend"))
        self.open_window = {"kind": "suspension", "id": f"w{len(self.windows)}",
                            "from": step.id, "to": None, "resumer": resumer}
        self.windows.append(self.open_window)

    def pending(self, step: Step, lane_id: str, bind: str | None, future_type: str = "") -> None:
        window: dict[str, Any] = {"kind": "pending", "id": f"w{len(self.windows)}", "lane": lane_id,
                  "from": step.id, "to": None}
        if future_type:
            window["futureType"] = typeref(future_type)
        self.windows.append(window)
        for m in step.messages:
            if m["kind"] == "call" and m["lane"] == lane_id:
                m["future"] = window["id"]
                break
        else:
            step.messages.append(self.msg("call", lane_id, "", future=window["id"]))
        if bind:
            self.futures[bind] = window

    def resolve(self, step: Step, name: str) -> bool:
        window = self.futures.pop(name, None)
        if window is None:
            return False
        window["to"] = step.id
        step.messages.append(self.msg("resolve", window["lane"], name, future=window["id"]))
        return True

    def join(self, step: Step, windows: list[dict[str, Any]]) -> None:
        """A join (`Promise.all`, `asyncio.gather`) resolves the pending windows
        its arguments opened, bound or not (spec 11)."""
        for window in windows:
            if window.get("to") is not None:
                continue
            window["to"] = step.id
            for name, w in list(self.futures.items()):
                if w is window:
                    del self.futures[name]
            step.messages.append(self.msg("resolve", window["lane"], "join",
                                          future=window["id"]))

    def next_window_id(self) -> str:
        used = {int(w["id"][1:]) for w in self.windows if str(w.get("id", "")).startswith("w")
                and str(w["id"])[1:].isdigit()}
        return f"w{max(used, default=-1) + 1}"

    # ---- output -----------------------------------------------------------

    def finish(self) -> None:
        """Close what the body left open: a suspension at the very end resumes
        nowhere (the function returned), and an un-awaited future stays pending
        (`to` undefined — spec 7, an unobserved future)."""
        if self.open_window is not None and self.open_window.get("to") is None:
            self.windows.remove(self.open_window)
            for step in self.steps:
                if step.id == self.open_window["from"]:
                    step.messages = [m for m in step.messages
                                     if not (m["kind"] == "emit" and m["label"] == "suspend")]
            self.open_window = None
        for w in self.windows:
            if w.get("to") is None:
                w.pop("to", None)


# ------------------------------------------------------------------ the document


def build_esd(model: BehaviourModel, qn: str) -> dict[str, Any]:
    """The ESD of the function `qn` (spec 7), for Python, C# and TypeScript."""
    if qn not in model.summaries:
        raise EsdError(_not_found(model, qn))
    facts = model.summaries[qn].facts
    if model.source is None:
        raise EsdError("the behaviour model has no source root")
    if model.language == "python":
        from code_constraints.python.esd import extract
    elif model.language == "csharp":
        from code_constraints.csharp.esd import extract
    elif model.language == "typescript":
        from code_constraints.typescript.esd import extract
    else:  # pragma: no cover - build_behaviour refuses other languages
        raise EsdError(f"no ESD binding for {model.language}")
    from code_constraints.effects.owner import annotate

    b = extract(model, facts)
    b.finish()
    annotate(model, facts, b)
    lanes = _ordered_lanes(b)
    doc: dict[str, Any] = {
        "version": ESD_VERSION,
        "focal": _focal(model, facts),
        "lanes": lanes,
        "steps": [s.to_json() for s in b.steps],
        "regions": b.regions,
        "windows": b.windows,
        "hazards": b.hazards,
        "effectSignature": effect_signature(model, qn, b),
        "phases": [],
    }
    from code_constraints.effects.hazards import analyse

    doc["hazards"] = [*doc["hazards"], *analyse(model, doc)]
    return doc


def effect_signature(model: BehaviourModel, qn: str, b: EsdBuilder | None = None
                     ) -> dict[str, list[dict[str, Any]]]:
    """laneId -> aggregated effects (spec 4.3), from the transitive summary."""
    facts = model.summaries[qn].facts
    kinds = _resource_kinds(model)
    out: dict[str, list[dict[str, Any]]] = {}
    created = {typ: name for name, (_sid, typ) in (b.created.items() if b is not None else [])}
    for key, _lane, ev in model.effects_of(qn):
        frame_lane = key.lane
        if frame_lane == "obj" and key.owner in created:
            frame_lane = f"param:{created[key.owner]}"
        ref = lane_of_frame(frame_lane, key.target, key.owner, key.kind, kinds)
        lane_id = ref.id if ref is not None else AMBIENT
        if b is not None and ref is not None and ref.id not in b.lanes:
            b.lane(ref)
        if lane_id == "self" and b is not None:
            b.state_lane(_state_label(facts), facts.owner)
        eff = {"kind": key.kind, "lane": lane_id, "provenance": "static",
               "resolution": ev.resolution}
        if ref is not None and ref.target:
            eff["target"] = ref.target
        bucket = out.setdefault(lane_id, [])
        if eff not in bucket:
            bucket.append(eff)
    for bucket in out.values():
        bucket.sort(key=lambda e: (e["kind"], e.get("target", "")))
    return dict(sorted(out.items()))


def signature_line(sig: dict[str, list[dict[str, Any]]]) -> str:
    """`db: W · self: M (items, total) · ambient: N` — the diagram footer."""
    if not sig:
        return "(pure)"
    parts = []
    for lane, effs in sig.items():
        kinds = "".join(sorted({e["kind"] for e in effs}, key="RWMEN?".index))
        targets = sorted({e["target"] for e in effs if e.get("target")})
        parts.append(f"{lane}: {kinds}" + (f" ({', '.join(targets)})" if targets else ""))
    return " · ".join(parts)


def callee_effects(model: BehaviourModel, cs: Any, depth: int = 3) -> list[EffectKey]:
    """A collapsed call step's effects: the union of its callees' transitive
    effects, remapped into the caller's frame (spec 4.2, invariant 7)."""
    from code_constraints.effects.summary import remap

    out: list[EffectKey] = []
    targets = list(cs.targets)
    for t in targets:
        s = model.summaries.get(t)
        if s is None:
            continue
        for key in s.effects:
            mapped = remap(key, cs, s.facts, depth)
            if mapped is not None and mapped not in out:
                out.append(mapped)
    return out


def _resource_kinds(model: BehaviourModel) -> dict[str, str]:
    """Lane name -> its declared kind, from the library rules (`lane_kind`)."""
    out: dict[str, str] = {}
    for rule in model.library.rules:
        if rule.lane and rule.spec.get("lane_kind"):
            out.setdefault(rule.lane, str(rule.spec["lane_kind"]))
    return out


def resource_kinds(model: BehaviourModel) -> dict[str, str]:
    kinds = model.__dict__.get("_esd_kinds")
    if kinds is None:
        kinds = _resource_kinds(model)
        model.__dict__["_esd_kinds"] = kinds
    return kinds


def _state_label(facts: FunctionFacts) -> str:
    if not facts.owner:
        return "module"
    return "this" if facts.language in ("csharp", "typescript") else "self"


def _ordered_lanes(b: EsdBuilder) -> list[dict[str, Any]]:
    """Spec 15.1: state lane first, then collaborators by the row of first use
    (ties: object, resource, queue), then resumers, then ghosts."""
    first_use: dict[str, int] = {}
    for i, step in enumerate(b.steps):
        for m in step.messages:
            first_use.setdefault(m["lane"], i)
        for e in step.effects:
            first_use.setdefault(e["lane"], i)
    order = {"state": 0, "object": 1, "resource": 2, "queue": 3, "resumer": 4, "ghost": 5}
    tie = {"object": 0, "resource": 1, "queue": 2}

    def key(lane: dict[str, Any]) -> tuple[int, int, int, str]:
        kind = lane["kind"]
        band = 0 if kind == "state" else (2 if kind == "resumer" else 3 if kind == "ghost" else 1)
        return (band, first_use.get(lane["id"], 10**6), tie.get(kind, order.get(kind, 9)),
                lane["id"])

    return sorted(b.lanes.values(), key=key)


def _focal(model: BehaviourModel, facts: FunctionFacts) -> dict[str, Any]:
    from code_constraints.effects.contexts import load_contexts

    params = [{"name": n, "type": typeref(t)} for n, t in facts.params]
    sig_params = ", ".join(f"{n}: {t}" if t else n for n, t in facts.params)
    ret = facts.returns_type or ""
    signature = f"{facts.name}({sig_params})" + (f": {ret}" if ret else "")
    multiplicity = _multiplicity(model, facts, load_contexts)
    out: dict[str, Any] = {
        "name": facts.qn,
        "signature": signature,
        "loc": {"file": facts.file, "line": facts.line},
        "multiplicity": multiplicity,
        "params": params,
        "returns": typeref(ret),
        "flavor": facts.flavor or "sync",
    }
    if facts.owner:
        out["owner"] = typeref(facts.owner, facts.owner)
    return out


def _multiplicity(model: BehaviourModel, facts: FunctionFacts, load_contexts: Any) -> str:
    args = facts.tag_args.get("multiplicity") or []
    value = args[0] if args else (facts.tags.get("multiplicity") or {}).get("value", "")
    if not value:
        value = model.library.multiplicity_of(facts.qn) or (
            model.library.multiplicity_of(facts.owner) if facts.owner else ""
        )
    if not value:
        try:
            cmap = load_contexts(model.config_dir, model.env.project)
            value = cmap.multiplicity(facts.qn, facts.owner)
        except Exception:  # noqa: BLE001 - a broken rules file must not break a diagram
            value = "?"
    value = str(value).strip().strip('"').lstrip("×x")
    return value if value in ("1", "N") else "?"


def _not_found(model: BehaviourModel, qn: str) -> str:
    tail = qn.rsplit(".", 1)[-1]
    near = [q for q in model.functions() if q.rsplit(".", 1)[-1] == tail][:5]
    hint = f" Did you mean: {', '.join(near)}?" if near else ""
    return f"no function '{qn}' in the behaviour model.{hint}"


# ------------------------------------------------------------------ invariants


def validate(doc: dict[str, Any]) -> list[str]:
    """Spec 7.1. Returns the broken invariants; an empty list is a conforming IR."""
    problems: list[str] = []
    steps = doc.get("steps") or []
    ids = [s["id"] for s in steps]
    pos = {sid: i for i, sid in enumerate(ids)}
    lanes = {lane["id"] for lane in doc.get("lanes") or []}
    # 1. unique ids, program order
    if len(set(ids)) != len(ids):
        problems.append("1: step ids are not unique")
    for r in doc.get("regions") or []:
        spans = [(a["first"], a["last"]) for a in r["arms"]] if r["kind"] == "branch" else [
            (r["first"], r["last"])]
        for first, last in spans:
            if first not in pos or last not in pos:
                problems.append(f"2: region {r['id']} references a missing step")
            elif pos[first] > pos[last]:
                problems.append(f"1: region {r['id']} ends before it starts")
    # 2. references
    def lane_ok(lane: str) -> bool:
        return lane in lanes or lane in (AMBIENT,)

    for s in steps:
        for m in s.get("messages") or []:
            if not lane_ok(m["lane"]):
                problems.append(f"2: {s['id']} has a message to unknown lane {m['lane']!r}")
        for e in s.get("effects") or []:
            if not lane_ok(e["lane"]):
                problems.append(f"2: {s['id']} has an effect on unknown lane {e['lane']!r}")
    windows = {w["id"]: w for w in doc.get("windows") or []}
    for w in windows.values():
        for k in ("from", "to"):
            if w.get(k) is not None and w[k] not in pos:
                problems.append(f"2: window {w['id']} references missing step {w[k]!r}")
        if "lane" in w and not lane_ok(w["lane"]):
            problems.append(f"2: window {w['id']} is on unknown lane {w['lane']!r}")
        if "resumer" in w and not lane_ok(w["resumer"]):
            problems.append(f"2: window {w['id']} has unknown resumer {w['resumer']!r}")
    for h in doc.get("hazards") or []:
        for k in ("from", "to"):
            if h.get(k) and h[k] not in pos:
                problems.append(f"2: hazard {h['id']} references missing step {h[k]!r}")
        if h.get("window") and h["window"] not in windows:
            problems.append(f"2: hazard {h['id']} references missing window {h['window']!r}")
    # 3. regions nest (guards excepted)
    spans3 = [(r["id"], pos.get(r["first"], -1), pos.get(r["last"], -1))
              for r in doc.get("regions") or [] if r["kind"] not in ("branch", "guard")]
    for i, (a, a1, a2) in enumerate(spans3):
        for b_id, b1, b2 in spans3[i + 1:]:
            if a1 < b1 <= a2 < b2 or b1 < a1 <= b2 < a2:
                problems.append(f"3: regions {a} and {b_id} overlap without nesting")
    # 4. futures
    by_step = {s["id"]: s for s in steps}
    for s in steps:
        for m in s.get("messages") or []:
            fut = m.get("future")
            if m["kind"] == "call" and fut:
                w = windows.get(fut)
                if w is None or w["kind"] != "pending":
                    problems.append(f"4: {s['id']} future {fut} has no pending window")
                elif w.get("to"):
                    t = by_step.get(w["to"])
                    if t is None or not any(mm["kind"] == "resolve" and mm.get("future") == fut
                                            for mm in t.get("messages") or []):
                        problems.append(f"4: window {fut} does not end at its resolve")
    # 5. suspensions
    for s in steps:
        if s["kind"] == "yield" and s["id"] != ids[-1] and not any(
                w["kind"] == "suspension" and w["from"] == s["id"] for w in windows.values()):
            problems.append(f"5: yield {s['id']} starts no suspension window")
    # 6. created lanes have no messages above their creation
    for lane in doc.get("lanes") or []:
        created = lane.get("createdAt")
        if created and created in pos:
            for s in steps[: pos[created]]:
                if any(m["lane"] == lane["id"] for m in s.get("messages") or []):
                    problems.append(f"6: lane {lane['id']} has a message above its creation")
    # 8. phases contiguous, not overlapping
    last_end = -1
    for ph in doc.get("phases") or []:
        a, b2 = pos.get(ph["first"], -1), pos.get(ph["last"], -1)
        if a <= last_end:
            problems.append(f"8: phase {ph['id']} overlaps the previous one")
        last_end = b2
    # 9. types present
    focal = doc.get("focal") or {}
    for p in focal.get("params") or []:
        if not isinstance(p.get("type"), dict):
            problems.append(f"9: parameter {p.get('name')} has no TypeRef")
    for s in steps:
        for d in s.get("defines") or []:
            if not isinstance(d.get("type"), dict):
                problems.append(f"9: {s['id']} defines {d.get('name')} without a TypeRef")
    return problems


def iter_effect_keys(doc: dict[str, Any]) -> Iterable[tuple[str, str]]:
    for lane, effs in (doc.get("effectSignature") or {}).items():
        for e in effs:
            yield lane, e["kind"]
