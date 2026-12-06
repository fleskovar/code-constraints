"""Dynamic enrichment (spec 14): spans matched to steps, observed vs possible.

`TraceIndex` attributes every span to the steps it shows, at every level of
the call chain:

1. a span with `code.filepath`/`code.lineno` in an analysed file lands on the
   step at that line of the function containing it (several steps on a line:
   the one whose effects the span is compatible with first);
2. a span under a function span (`code.function` + `code.namespace`) of an
   analysed function lands on that function's step that made the call: the
   callee's name for a function span in between, the code location, or the
   order of compatible steps for an unlocated resource span;
3. function spans not in the model (a plugin, a framework) are passed
   through, and give the observed callee of the step above them.

`enrich(qn)` returns a copy of the function's ESD in which:

* observed steps carry `observed: {count}`, and static effects and messages
  the traces confirm change provenance from `static` to `observed`;
* a `?` step's unknown effect is replaced by the effects observed under it,
  and its callee by the observed one (enrichment never adds steps);
* a hazard the traces demonstrate gets `evidence: observed` and a raised
  severity: a write by another actor inside an exposure or held-value window,
  or, for a dual write, the first write landing and the second failing.

`report()` lists the disagreements (spec 14.4): `unpredicted` (observed, not
in the static effects of a resolved step: an error), `unmatched` (a span in
analysed code that no step accounts for), `filled` (a `?` the traces
resolve: add a rule) and `unobserved` (predicted on a resource or queue of
an observed function, never seen: a coverage note).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from code_constraints.effects.traces.observe import (
    Observation,
    compatible,
    lane_for,
    lane_matches,
    observe,
    target_matches,
)
from code_constraints.effects.traces.otlp import Span

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

_BROKERS = ("kafka", "amqp", "nats", "sqs", "sns", "pubsub", "servicebus")
_WINDOWED = ("exposure", "held_value")
_MSG_FOR = {"R": "read", "W": "write", "M": "mutate", "E": "emit"}
SEVERITY = {"unpredicted": "error", "unmatched": "error", "filled": "note",
            "unobserved": "note"}
CATEGORIES = tuple(SEVERITY)


@dataclass
class Hit:
    """One span, attributed to one step of one function invocation."""

    qn: str
    step: str | None  # None: no step of the function accounts for it
    inv: tuple[str, str]  # (trace id, function span id or "")
    span: Span
    obs: Observation | None
    callee: str = ""  # the function span between the step and the effect


@dataclass
class Disagreement:
    category: str
    element: str  # the function, or the file for spans no function accounts for
    detail: str
    message: str
    file: str = ""
    line: int = 0

    @property
    def severity(self) -> str:
        return SEVERITY[self.category]

    def to_json(self) -> dict[str, Any]:
        return {"category": self.category, "severity": self.severity, "element": self.element,
                "detail": self.detail, "message": self.message, "file": self.file,
                "line": self.line}


def call_name(step: dict[str, Any]) -> str:
    """`execute()` -> `execute`; `create_task(publish)` -> `create_task`."""
    label = str(step.get("label", ""))
    head = label.split("(", 1)[0].strip()
    return head if head and " " not in head else str(step.get("kind", "step"))


def _describe(kind: str, lane: str, target: str) -> str:
    what = {"R": "reads", "W": "writes", "M": "mutates", "E": "emits on"}.get(kind, kind)
    return f"{what} {lane}" + (f" ({target})" if target else "")


class TraceIndex:
    def __init__(self, model: BehaviourModel, spans: Iterable[Span]) -> None:
        self.model = model
        self.spans: dict[tuple[str, str], Span] = {}
        for s in spans:
            self.spans.setdefault(s.key, s)
        self.children: dict[tuple[str, str], list[Span]] = {}
        for s in self.spans.values():
            if s.parent:
                self.children.setdefault((s.trace, s.parent), []).append(s)
        for kids in self.children.values():
            kids.sort(key=lambda k: (k.start, k.id))
        self._files: dict[str, list[tuple[int, str]]] = {}
        for qn, summary in model.summaries.items():
            f = summary.facts
            self._files.setdefault(f.file.replace("\\", "/"), []).append((f.line, qn))
        for fns in self._files.values():
            fns.sort()
        self._docs: dict[str, dict[str, Any] | None] = {}
        self._fn_cache: dict[tuple[str, str], str | None] = {}
        self.observations: list[Observation] = []
        self.hits: list[Hit] = []
        self.foreign: list[Span] = []  # spans with an effect and nothing analysed above them
        self.unanchored: list[Span] = []  # in an analysed file, in no function
        for span in sorted(self.spans.values(), key=lambda s: (s.trace, s.start, s.id)):
            obs = observe(span)
            if obs is not None:
                self.observations.append(obs)
            found = self._attribute(span, obs)
            self.hits.extend(found)
            if obs is not None and not found:
                if self.resolve_file(span.file) is not None:
                    self.unanchored.append(span)
                elif not self._touches_model(span):
                    self.foreign.append(span)
        self.by_fn: dict[str, list[Hit]] = {}
        for h in self.hits:
            self.by_fn.setdefault(h.qn, []).append(h)

    # ---------------------------------------------------------- structure

    def ancestors(self, span: Span) -> Iterator[Span]:
        seen = {span.key}
        cur = span
        while cur.parent:
            nxt = self.spans.get((cur.trace, cur.parent))
            if nxt is None or nxt.key in seen:
                return
            seen.add(nxt.key)
            yield nxt
            cur = nxt

    def within(self, span: Span, inv: tuple[str, str]) -> bool:
        trace, fid = inv
        if span.trace != trace:
            return False
        if not fid:
            return True
        return span.id == fid or any(a.id == fid for a in self.ancestors(span))

    def resolve_file(self, path: str) -> str | None:
        if not path:
            return None
        path = path.replace("\\", "/")
        if path in self._files:
            return path
        best = None
        for f in self._files:
            if path.endswith("/" + f) and (best is None or len(f) > len(best)):
                best = f
        return best

    def function_at(self, file: str, line: int) -> str | None:
        hit = None
        for start, qn in self._files.get(file, []):
            if start <= line:
                hit = qn
        return hit

    def located(self, span: Span) -> tuple[str, str, int] | None:
        """(function, file, line) of a span's code location in analysed code."""
        if not span.line:
            return None
        file = self.resolve_file(span.file)
        if file is None:
            return None
        qn = self.function_at(file, span.line)
        return (qn, file, span.line) if qn else None

    def model_function(self, span: Span) -> str | None:
        if not span.is_function:
            return None
        key = (span.function, f"{span.file}:{span.line}")
        if key in self._fn_cache:
            return self._fn_cache[key]
        fn = span.function
        found: str | None = fn if fn in self.model.summaries else None
        if found is None and span.line:
            file = self.resolve_file(span.file)
            if file is not None:
                for start, qn in self._files.get(file, []):
                    if start == span.line:
                        found = qn
        if found is None and fn:
            parts = fn.split(".")
            tail = ".".join(parts[-2:]) if len(parts) > 1 else parts[-1]
            cands = [q for q in self.model.summaries if q == tail or q.endswith("." + tail)]
            if len(cands) == 1:
                found = cands[0]
        self._fn_cache[key] = found
        return found

    def _touches_model(self, span: Span) -> bool:
        if self.located(span):
            return True
        return any(self.model_function(a) or self.located(a) for a in self.ancestors(span))

    # ---------------------------------------------------------- the ESD

    def doc(self, qn: str) -> dict[str, Any] | None:
        if qn not in self._docs:
            from code_constraints.effects.components import esd_cached
            from code_constraints.effects.esd import EsdError

            try:
                self._docs[qn] = esd_cached(self.model, qn)
            except EsdError:
                self._docs[qn] = None
        return self._docs[qn]

    def _step_at_line(self, qn: str, line: int, obs: Observation | None) -> str | None:
        doc = self.doc(qn)
        if doc is None:
            return None
        steps = [s for s in doc["steps"] if s["kind"] != "entry"]
        on = [s for s in steps if s["loc"].get("line") == line]
        fallback = False
        if not on:  # a call written over several lines reports one of them
            before = [s for s in steps if s["loc"].get("line", 0) < line]
            on = before[-1:]
            fallback = True

        def rank(s: dict[str, Any]) -> int:
            effs = s.get("effects") or []
            if obs is not None and any(compatible(self.model, e, obs) for e in effs):
                return 0
            if any(e["kind"] == "?" for e in effs):
                return 1
            return 2 if effs else 3

        on.sort(key=rank)
        if not on or (fallback and rank(on[0]) > 1):
            return None
        return str(on[0]["id"])

    def _step_by_order(self, qn: str, inv: Span, span: Span, obs: Observation | None
                       ) -> str | None:
        doc = self.doc(qn)
        if doc is None or obs is None:
            return None
        cands = [s for s in doc["steps"]
                 if any(compatible(self.model, e, obs) for e in s.get("effects") or [])]
        if not cands:
            return None
        sib = [c for c in self.children.get(inv.key, [])
               if (o := observe(c)) is not None and o.kind == obs.kind
               and o.category == obs.category]
        k = next((i for i, c in enumerate(sib) if c.key == span.key), 0)
        return str(cands[min(k, len(cands) - 1)]["id"])

    def _step_of_callee(self, qn: str, inv: Span, below: Span) -> tuple[str | None, str]:
        doc = self.doc(qn)
        callee = self.model_function(below) or below.function
        if doc is None:
            return None, callee
        name = callee.rsplit(".", 1)[-1]
        steps = [s for s in doc["steps"] if (s.get("callee") or {}).get("symbol") == callee]
        if not steps:
            pat = re.compile(rf"(^|[\s.(]){re.escape(name)}[()]")
            steps = [s for s in doc["steps"] if s["kind"] != "entry" and pat.search(s["label"])]
        if not steps:
            return None, callee
        sib = [c for c in self.children.get(inv.key, [])
               if c.is_function and c.function.rsplit(".", 1)[-1] == name]
        k = next((i for i, c in enumerate(sib) if c.key == below.key), 0)
        return str(steps[min(k, len(steps) - 1)]["id"]), callee

    def _step_under(self, qn: str, inv: Span, below: Span, span: Span,
                    obs: Observation | None) -> tuple[str | None, str]:
        if below.is_function:
            return self._step_of_callee(qn, inv, below)
        loc = self.located(below)
        if loc and loc[0] == qn:
            return self._step_at_line(qn, loc[2], obs), ""
        return self._step_by_order(qn, inv, span, obs), ""

    def _attribute(self, span: Span, obs: Observation | None) -> list[Hit]:
        hits: list[Hit] = []
        pending: tuple[str, int] | None = None  # (function, line): located, invocation unseen
        own = self.model_function(span)
        if own is not None:  # a function span: an invocation of its own
            doc = self.doc(own)
            entry = doc["steps"][0]["id"] if doc and doc["steps"] else None
            hits.append(Hit(own, entry, (span.trace, span.id), span, obs))
        elif not span.is_function and span.kind not in ("server", "consumer"):
            loc = self.located(span)
            if loc:
                pending = (loc[0], loc[2])
        below = span
        for anc in self.ancestors(span):
            fq = self.model_function(anc)
            if fq is not None:
                inv = (anc.trace, anc.id)
                if pending is not None and pending[0] == fq:
                    hits.append(Hit(fq, self._step_at_line(fq, pending[1], obs), inv, span, obs))
                    pending = None
                else:
                    if pending is not None:
                        hits.append(Hit(pending[0], self._step_at_line(pending[0], pending[1],
                                                                       obs),
                                        (span.trace, ""), span, obs))
                        pending = None
                    step, callee = self._step_under(fq, anc, below, span, obs)
                    hits.append(Hit(fq, step, inv, span, obs, callee))
            elif pending is None and not hits and not anc.is_function and \
                    anc.kind not in ("server", "consumer"):
                loc = self.located(anc)
                if loc:
                    pending = (loc[0], loc[2])
            below = anc
        if pending is not None:
            hits.append(Hit(pending[0], self._step_at_line(pending[0], pending[1], obs),
                            (span.trace, ""), span, obs))
        return hits

    # ---------------------------------------------------------- enrichment

    def observed_functions(self) -> list[str]:
        return sorted(self.by_fn)

    def enrich(self, qn: str) -> tuple[dict[str, Any] | None, list[Disagreement]]:
        base = self.doc(qn)
        if base is None:
            return None, []
        doc = copy.deepcopy(base)
        hits = self.by_fn.get(qn, [])
        found: list[Disagreement] = []
        file = str(doc["focal"]["loc"].get("file", ""))
        steps = {s["id"]: s for s in doc["steps"]}
        lane_ids = [lane["id"] for lane in doc["lanes"]]
        per_step: dict[str, list[Hit]] = {}
        for h in hits:
            if h.step is None or h.step not in steps:
                what = h.obs.text if h.obs else f"call {h.span.function or h.span.name}"
                detail = (f"unmatched:{h.obs.kind}:{h.obs.system}"
                          + (f":{h.obs.target}" if h.obs.target else "") if h.obs
                          else f"unmatched:call:{(h.span.function or h.span.name).rsplit('.', 1)[-1]}")
                found.append(Disagreement(
                    "unmatched", qn, detail,
                    f"A span in {qn} ({what}, trace {h.span.trace[:8]}) matches no step: "
                    f"the code changed since the trace, or the extractor merged a step.",
                    file, h.span.line))
                continue
            per_step.setdefault(h.step, []).append(h)
        for sid, hs in per_step.items():
            s = steps[sid]
            s["observed"] = {"count": len({h.inv for h in hs})}
            unknown = [e for e in s.get("effects") or [] if e["kind"] == "?"]
            callees = sorted({h.callee for h in hs if h.callee})
            if callees:
                current = s.get("callee") or {}
                if current.get("symbol") in callees:
                    current["provenance"] = "observed"
                elif unknown or not current:
                    s["callee"] = {"symbol": callees[0], "provenance": "observed"}
            seen: set[tuple[str, str, str, str]] = set()
            filled = False
            for h in hs:
                o = h.obs
                if o is None or (o.kind, o.category, o.system, o.target) in seen:
                    continue
                seen.add((o.kind, o.category, o.system, o.target))
                match = [e for e in s.get("effects") or []
                         if e["kind"] != "?" and compatible(self.model, e, o)]
                if match:
                    for e in match:
                        e["provenance"] = "observed"
                        for m in s.get("messages") or []:
                            if m["lane"] == e["lane"] and m["kind"] in _MSG_FOR.values():
                                m["provenance"] = "observed"
                    continue
                lane = lane_for(self.model, o, lane_ids)
                if lane not in lane_ids:
                    doc["lanes"].append({"id": lane, "label": lane,
                                         "kind": "queue" if o.category in _BROKERS
                                         else "resource", "provenance": "observed"})
                    lane_ids.append(lane)
                eff: dict[str, Any] = {"kind": o.kind, "lane": lane, "provenance": "observed"}
                if o.target:
                    eff["target"] = o.target
                msg = {"kind": _MSG_FOR[o.kind], "lane": lane, "label": o.target,
                       "provenance": "observed"}
                name = call_name(s)
                tail = f":{o.target}" if o.target else ""
                if unknown:
                    filled = True
                    s.setdefault("effects", []).append(eff)
                    s.setdefault("messages", []).append(msg)
                    via = f" in {h.callee}" if h.callee else ""
                    found.append(Disagreement(
                        "filled", qn, f"filled:{name}:{o.kind}:{lane}{tail}",
                        f"`{s['label']}` at {sid} is `?` statically; traces show it "
                        f"{_describe(o.kind, lane, o.target)}{via}. A rule in "
                        f".cdec/effects.yaml makes this static.", file,
                        int(s['loc'].get('line', 0))))
                else:
                    eff["predicted"] = False
                    s.setdefault("effects", []).append(eff)
                    s.setdefault("messages", []).append(msg)
                    found.append(Disagreement(
                        "unpredicted", qn, f"unpredicted:{name}:{o.kind}:{lane}{tail}",
                        f"`{s['label']}` at {sid} {_describe(o.kind, lane, o.target)} in "
                        f"trace {o.span.trace[:8]}, which its static effects do not "
                        f"include: a rule in .cdec/effects.yaml is missing or wrong.",
                        file, int(s['loc'].get('line', 0))))
            if unknown and (filled or callees and callees[0] in self.model.summaries):
                s["effects"] = [e for e in s["effects"] if e["kind"] != "?"]
                if not filled and callees[0] in self.model.summaries:
                    self._callee_effects(s, callees[0], lane_ids)
        if hits:
            found += self._unobserved(qn, doc, file)
            self._promote(doc, hits)
            doc["observed"] = {"invocations": len({h.inv for h in hits}),
                               "spans": len({h.span.key for h in hits})}
            doc["disagreements"] = [d.to_json() for d in found]
        return doc, found

    def _callee_effects(self, s: dict[str, Any], callee: str, lanes: list[str]) -> None:
        """An observed callee the model knows: its effects on shared lanes."""
        for lane, kinds in self.model.signature(callee).items():
            if lane not in lanes and lane not in self.model.library.resources:
                continue
            for k in kinds:
                eff = {"kind": k, "lane": lane, "provenance": "observed"}
                if eff not in s["effects"]:
                    s["effects"].append(eff)

    def _unobserved(self, qn: str, doc: dict[str, Any], file: str) -> list[Disagreement]:
        kinds = {lane["id"]: lane["kind"] for lane in doc["lanes"]}
        out = []
        seen: set[str] = set()
        for s in doc["steps"]:
            for e in s.get("effects") or []:
                if e.get("provenance") != "static" or e["kind"] not in ("R", "W", "M", "E") or \
                        kinds.get(e["lane"]) not in ("resource", "queue"):
                    continue
                tail = f":{e['target']}" if e.get("target") else ""
                detail = f"unobserved:{call_name(s)}:{e['kind']}:{e['lane']}{tail}"
                if detail in seen:
                    continue
                seen.add(detail)
                out.append(Disagreement(
                    "unobserved", qn, detail,
                    f"`{s['label']}` at {s['id']} {_describe(e['kind'], e['lane'], e.get('target', ''))} "
                    f"statically, and no trace of {qn} shows it: a path the traced runs "
                    f"did not take, or a rule that is wrong.", file,
                    int(s['loc'].get('line', 0))))
        return out

    def report(self) -> tuple[dict[str, dict[str, Any]], list[Disagreement]]:
        """Every observed function's enriched ESD, and all the disagreements."""
        docs: dict[str, dict[str, Any]] = {}
        out: list[Disagreement] = []
        for qn in self.observed_functions():
            doc, found = self.enrich(qn)
            if doc is not None:
                docs[qn] = doc
            out += found
        for span in self.unanchored:
            o = observe(span)
            assert o is not None
            file = self.resolve_file(span.file) or span.file
            out.append(Disagreement(
                "unmatched", file,
                f"unmatched:{o.kind}:{o.system}" + (f":{o.target}" if o.target else ""),
                f"A span in {file} ({o.text}, trace {span.trace[:8]}) is in no analysed "
                f"function: the code changed since the trace.", file, span.line))
        out.sort(key=lambda d: (d.element, d.category, d.detail))
        return docs, out

    # ---------------------------------------------------------- hazards

    def _promote(self, doc: dict[str, Any], hits: list[Hit]) -> None:
        order = {s["id"]: i for i, s in enumerate(doc["steps"])}
        by_inv: dict[tuple[str, str], dict[str, list[Hit]]] = {}
        for h in hits:
            if h.step is not None:
                by_inv.setdefault(h.inv, {}).setdefault(h.step, []).append(h)
        for hz in doc.get("hazards") or []:
            if hz.get("evidence") == "observed":
                continue
            proof = None
            for inv, steps in sorted(by_inv.items()):
                if hz["kind"] in _WINDOWED:
                    proof = self._interference(doc, hz, inv, steps, order)
                elif hz["kind"] == "dual_write":
                    proof = self._torn(hz, inv, steps)
                if proof:
                    break
            if proof:
                hz["evidence"] = "observed"
                if hz.get("severity") == "warning":
                    hz["severity"] = "error"
                hz["observed"] = proof["record"]
                hz["message"] = f"{hz['message']} Observed: {proof['text']}"

    def _interference(self, doc: dict[str, Any], hz: dict[str, Any], inv: tuple[str, str],
                      steps: dict[str, list[Hit]], order: dict[str, int]
                      ) -> dict[str, Any] | None:
        a, b, lane = hz.get("from"), hz.get("to"), str(hz.get("lane", ""))
        if a not in steps or b not in order:
            return None
        t0 = max(h.span.end for h in steps[a])
        later = [h.span.start for sid, hs in steps.items() if order.get(sid, -1) >= order[b]
                 for h in hs]
        if later:
            t1 = min(later)
        elif inv[1] and (fs := self.spans.get(inv)) is not None:
            t1 = fs.end
        else:
            return None
        if t1 <= t0:
            return None
        target = ""
        for s in doc["steps"]:
            if s["id"] in (a, b):
                for e in s.get("effects") or []:
                    if e["lane"] == lane and e.get("target"):
                        target = e["target"]
        for o in self.observations:
            if o.kind == "R" or self.within(o.span, inv):
                continue
            if not lane_matches(self.model, lane, o) or not target_matches(target, o.target):
                continue
            if o.span.start < t1 and o.span.end > t0:
                who = self._who(o.span)
                actor = (f"another run of {who}" if who and who == doc["focal"].get("name")
                         else who or o.span.service or "another actor")
                ms = (t1 - t0) / 1e6
                return {"record": {"trace": inv[0], "window_ms": round(ms, 3),
                                   "by": {"trace": o.span.trace, "service": o.span.service,
                                          "function": who}},
                        "text": f"in trace {inv[0][:8]}, {actor} "
                                f"{_describe(o.kind, lane, o.target)} (trace "
                                f"{o.span.trace[:8]}) inside the {ms:g} ms window "
                                f"{a} → {b}."}
        return None

    def _torn(self, hz: dict[str, Any], inv: tuple[str, str], steps: dict[str, list[Hit]]
              ) -> dict[str, Any] | None:
        a, b = hz.get("from"), hz.get("to")
        if a not in steps or any(h.span.error for h in steps[a]):
            return None
        if b in steps:
            failed = any(h.span.error for h in steps[b])
        else:
            fs = self.spans.get(inv) if inv[1] else None
            failed = bool(fs and fs.error)
        if not failed:
            return None
        return {"record": {"trace": inv[0]},
                "text": f"in trace {inv[0][:8]}, {a} landed and {b} failed."}

    def _who(self, span: Span) -> str:
        for h in self.hits:
            if h.span.key == span.key:
                return h.qn
        return ""


__all__ = ["CATEGORIES", "Disagreement", "Hit", "TraceIndex", "call_name"]
