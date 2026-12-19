"""Python binding of the execution spine diagram (spec 9).

The spine is the reference extractor of spec 9.1, with one change: calls are
not classified by name here. A recording subclass of the effects walker runs
over the focal function first and keeps, for every call node, the resolution
and the effects the walker computed. The spine walk then reads them, so a
diagram shows exactly what the rules see.
"""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING, Any

from code_constraints.core.sources import SourceTree
from code_constraints.effects.esd import (
    EsdBuilder,
    EsdError,
    LaneRef,
    Step,
    callee_effects,
    lane_of_frame,
    receiver_lane,
    resource_kinds,
    typeref,
)
from code_constraints.effects.model import CallSite, DirectEffect
from code_constraints.python.effects import (
    _call_text,
    _FunctionWalker,
    _Resolution,
    index_sources,
)
from code_constraints.python.rules_extract import build_import_map

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.model import FunctionFacts

_DEFERRED = (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class _Recorder(_FunctionWalker):
    """The effects walker, remembering which node produced what."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._stack: list[ast.AST] = []
        self.own: dict[int, list[DirectEffect]] = {}
        self.res: dict[int, _Resolution] = {}
        self.sites: dict[int, CallSite] = {}
        self.recv: dict[int, Any] = {}
        self.recv_types: dict[int, str] = {}
        self.local_types: dict[str, str] = {}

    def stmt(self, s: ast.stmt) -> None:
        self._stack.append(s)
        try:
            super().stmt(s)
        finally:
            self._stack.pop()

    def call(self, node: ast.Call) -> Any:
        if isinstance(node.func, ast.Attribute):
            t = self.type_of_expr(node.func.value)
            if t.qn or t.text:
                self.recv_types[id(node)] = t.qn or t.text
        self._stack.append(node)
        before = len(self.facts.calls)
        try:
            ref = super().call(node)
        finally:
            self._stack.pop()
        res = self.res.get(id(node))
        for cs in reversed(self.facts.calls[before:]):
            if cs.line == node.lineno and (
                res is not None and (cs.targets == res.targets or cs.constructs == res.constructs)
            ):
                self.sites[id(node)] = cs
                break
        return ref

    def _resolve(self, node: ast.Call, dry: bool = False) -> _Resolution:
        res = super()._resolve(node, dry)
        if not dry:
            self.res[id(node)] = res
        return res

    def apply_rule(self, rule: Any, node: ast.Call, recv: Any, args: Any, text: str) -> None:
        self.recv[id(node)] = recv
        super().apply_rule(rule, node, recv, args, text)

    def _attribute(self, before: int) -> None:
        if self._stack:
            self.own.setdefault(id(self._stack[-1]), []).extend(self.facts.direct[before:])

    def direct(self, kind: str, ref: Any, node: ast.AST, text: str = "") -> None:
        n = len(self.facts.direct)
        super().direct(kind, ref, node, text)
        self._attribute(n)

    def direct_lib(self, kind: str, lane: str, target: str, node: ast.AST, text: str = "") -> None:
        n = len(self.facts.direct)
        super().direct_lib(kind, lane, target, node, text)
        self._attribute(n)

    def unknown(self, recv: Any, node: ast.Call, text: str) -> None:
        n = len(self.facts.direct)
        super().unknown(recv, node, text)
        self._attribute(n)

    def run(self) -> Any:
        out = super().run()
        for name, local in self.locals.items():
            t = local.type.qn or local.type.text or local.ref.type
            if t:
                self.local_types[name] = t
        return out


def _find(tree: ast.Module, facts: FunctionFacts) -> tuple[ast.FunctionDef | ast.AsyncFunctionDef, str]:
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                        m.name == facts.name and m.lineno == facts.line:
                    return m, facts.owner
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                node.name == facts.name and node.lineno == facts.line:
            return node, ""
    raise EsdError(f"cannot find '{facts.qn}' at {facts.file}:{facts.line}")


def extract(model: BehaviourModel, facts: FunctionFacts) -> EsdBuilder:
    root = model.source or SourceTree.of(".")
    idx = index_sources(root, model.env)
    mod = next((m for m in idx.modules if m.rel == facts.file), None)
    if mod is None:
        raise EsdError(f"cannot find {facts.file} under {root}")
    fn, owner = _find(mod.tree, facts)
    rec = _Recorder(mod, idx, model.env, model.library, fn, owner, build_import_map(mod.tree))
    rec.run()
    return _Spine(model, facts, rec).run(fn)


class _Spine:
    def __init__(self, model: BehaviourModel, facts: FunctionFacts, rec: _Recorder) -> None:
        self.model, self.facts, self.rec = model, facts, rec
        self.b = EsdBuilder(facts.file)
        self.kinds = resource_kinds(model)
        self.state_label = "self" if facts.owner else "module"

    # ---- entry ------------------------------------------------------------

    def run(self, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> EsdBuilder:
        params = ", ".join(n for n, _t in self.facts.params)
        self.b.new("entry", f"{fn.name}({params})", fn.lineno)
        body = fn.body
        # A docstring is not a step: it does nothing when the function runs.
        if (len(body) > 1 and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            body = body[1:]
        self.body(body)
        return self.b

    def body(self, stmts: list[ast.stmt]) -> tuple[str, str] | None:
        start = self.b.span_start()
        for s in stmts:
            self.stmt(s)
        return self.b.span_end(start)

    # ---- statements -------------------------------------------------------

    def stmt(self, s: ast.stmt) -> None:
        b = self.b
        if isinstance(s, (*_DEFERRED, ast.Global, ast.Nonlocal, ast.Pass)):
            return
        if isinstance(s, (ast.For, ast.AsyncFor)):
            self.exprs(s.iter)
            sp = self.body(s.body)
            extra = {"unordered": True} if self._unordered(s.iter) else {}
            b.region("loop", sp, over=ast.unparse(s.iter), depth=self._depth(), **extra)
            if s.orelse:
                self.body(s.orelse)
            return
        if isinstance(s, ast.While):
            self.exprs(s.test)
            b.region("loop", self.body(s.body), over=ast.unparse(s.test), depth=self._depth())
            return
        if isinstance(s, ast.If):
            self.exprs(s.test)
            b.branch(ast.unparse(s.test), [("then", self.body(s.body)),
                                           ("else", self.body(s.orelse))])
            return
        if isinstance(s, ast.Match):
            self.exprs(s.subject)
            b.branch(ast.unparse(s.subject),
                     [(ast.unparse(c.pattern), self.body(c.body)) for c in s.cases])
            return
        if isinstance(s, (ast.With, ast.AsyncWith)):
            guard_lane = "?"
            guard_kind, strength = "using", ""
            for item in s.items:
                self.exprs(item.context_expr)
                ctx = item.context_expr
                call = ctx if isinstance(ctx, ast.Call) else None
                res = self.rec.res.get(id(call)) if call is not None else None
                rule = res.matched if res is not None else None
                if rule is not None and rule.spec.get("guard"):
                    guard_lane = rule.lane or self._receiver_lane_id(call) or "?"
                    guard_kind = str(rule.spec["guard"])
                    strength = str(rule.spec.get("strength") or "")
                elif call is not None:
                    guard_lane = self._receiver_lane_id(call) or "?"
            if guard_lane != "?" and guard_lane not in b.lanes:
                b.lane(LaneRef(guard_lane, self.kinds.get(guard_lane, "resource"), "", guard_lane))
            guard_extra: dict[str, Any] = {"strength": strength} if strength else {}
            b.region("guard", self.body(s.body), guard=guard_kind, lane=guard_lane,
                     **guard_extra)
            return
        if isinstance(s, ast.Try) or (hasattr(ast, "TryStar") and isinstance(s, ast.TryStar)):
            for part in (s.body, *(h.body for h in s.handlers), s.orelse, s.finalbody):
                self.body(part)
            return
        if isinstance(s, ast.Raise):
            if s.exc is not None:
                self.exprs(s.exc)
            b.new("raise", ast.unparse(s)[:60], s.lineno)
            return
        if isinstance(s, ast.Return):
            if s.value is not None:
                self.exprs(s.value)
            step = b.new("return", ast.unparse(s)[:60], s.lineno)
            if s.value is not None:
                step.uses = _names(s.value)
            return
        if isinstance(s, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            targets = s.targets if isinstance(s, ast.Assign) else [s.target]
            bind = targets[0].id if isinstance(targets[0], ast.Name) else None
            first_new = len(b.steps)
            had = self.exprs(s.value, bind) if s.value is not None else False
            mutated = self.statement_effects(s, first_new)
            self._uses(s.value, first_new)
            if not had and not mutated:
                step = b.pure(ast.unparse(s).splitlines()[0], s.lineno)
                self._uses(s.value, None, step)
                if bind:
                    self._define(step, bind)
                    if b.created.get(bind, ("x", ""))[0] == "":
                        b.created[bind] = (step.id, b.created[bind][1])
            elif bind and len(b.steps) > first_new:
                self._define(b.steps[-1], bind)
            return
        if isinstance(s, ast.Delete):
            first_new = len(b.steps)
            if not self.statement_effects(s, first_new):
                b.pure(ast.unparse(s), s.lineno)
            return
        # Expr and the rest
        first_new = len(b.steps)
        had = False
        for value in ast.iter_child_nodes(s):
            if isinstance(value, ast.expr):
                had = self.exprs(value) or had
                self._uses(value, first_new)
        if not had and not self.statement_effects(s, first_new):
            b.pure(ast.unparse(s).splitlines()[0] if hasattr(ast, "unparse") else "", s.lineno)

    def statement_effects(self, s: ast.stmt, first_new: int) -> bool:
        """Effects the walker attributed to the statement itself (assignments to
        fields, globals and subscripts), as opposed to its calls."""
        own = self.rec.own.get(id(s), [])
        if not own:
            return False
        b = self.b
        reuse = len(b.steps) > first_new and b.open_window is None and \
            b.steps[-1].kind in ("plain", "call", "internal")
        step = b.steps[-1] if reuse else b.new("plain", ast.unparse(s).splitlines()[0][:60],
                                                s.lineno)
        for d in own:
            self._direct(step, d)
        return True

    # ---- expressions ------------------------------------------------------

    def exprs(self, node: ast.AST | None, bind: str | None = None) -> bool:
        if node is None:
            return False
        events = [e for e in _eval_order(node) if self._is_event(e)]
        if not events:
            return False
        outer = events[-1]
        awaited = {id(e.value) for e in events if isinstance(e, ast.Await)}
        wrapped = {
            id(arg)
            for e in events if isinstance(e, ast.Call) and self._is_async_wrapper(e)
            for arg in e.args if isinstance(arg, ast.Call)
        }
        made = False
        for ev in events:
            bnd = bind if ev is outer else None
            if isinstance(ev, ast.Call) and (id(ev) in awaited or id(ev) in wrapped):
                continue  # folded into its await or async wrapper
            if isinstance(ev, ast.Await):
                made = True
                if isinstance(ev.value, ast.Call):
                    called = self.call(ev.value, bnd, kind="await")
                    if called is None:
                        called = self.b.new("await", ast.unparse(ev)[:60], ev.lineno)
                    self.b.suspend(called, "event loop", f"{called.label} completes")
                elif isinstance(ev.value, ast.Name) and ev.value.id in self.b.futures:
                    step = self.b.new("await", f"await {ev.value.id}", ev.lineno)
                    self.b.resolve(step, ev.value.id)
                    self.b.suspend(step, "event loop", f"{ev.value.id} completes")
                    if bnd:
                        self._define(step, bnd)
                else:
                    step = self.b.new("await", ast.unparse(ev)[:60], ev.lineno)
                    self.b.suspend(step, "event loop", "awaitable completes")
            elif isinstance(ev, (ast.Yield, ast.YieldFrom)):
                made = True
                step = self.b.new("yield", ast.unparse(ev)[:60], ev.lineno)
                resumer = "async for consumer" if self.facts.flavor == "async_generator" \
                    else "consumer"
                self.b.suspend(step, resumer, "next() / send()")
            elif isinstance(ev, ast.Call):
                payload = next((a for a in ev.args
                                if isinstance(a, ast.Call) and id(a) in wrapped), None)
                if self.call(ev, bnd, payload=payload) is not None:
                    made = True
        return made

    def _is_event(self, node: ast.AST) -> bool:
        if isinstance(node, (ast.Await, ast.Yield, ast.YieldFrom)):
            return True
        if not isinstance(node, ast.Call):
            return False
        return self._classify(node) != "pure"

    def _is_async_wrapper(self, node: ast.Call) -> bool:
        res = self.rec.res.get(id(node))
        return bool(res is not None and res.matched is not None and res.matched.flag("async"))

    def _classify(self, node: ast.Call) -> str:
        res = self.rec.res.get(id(node))
        if res is None:
            return "pure"
        rule = res.matched
        if rule is not None and (rule.flag("async") or rule.spec.get("step") or
                                 rule.spec.get("guard") or rule.flag("join")):
            return "rule"
        if res.ignore:
            return "pure"
        if res.rule is not None:
            return "rule"
        if res.mutates_receiver:
            return "mutates"
        if res.constructs:
            return "construct"
        if res.targets:
            return "owned"
        if res.pure or res.external_ctor:
            return "pure"
        return "unknown"

    # ---- calls ------------------------------------------------------------

    def call(self, node: ast.Call, bind: str | None, kind: str | None = None,
             payload: ast.Call | None = None) -> Step | None:
        b = self.b
        cls = self._classify(node)
        res = self.rec.res.get(id(node))
        text = _call_text(node)
        method = text.rsplit(".", 1)[-1].removesuffix("()")
        label = f"{method}()"
        own = self.rec.own.get(id(node), [])

        if payload is not None:  # create_task(self.gateway.charge(x))
            return self._async_call(node, payload, bind, label)

        if cls == "pure":
            if kind == "await":
                return b.new("await", label, node.lineno)
            return None

        if cls == "mutates":
            step = b.new(kind or "plain", f"{text}", node.lineno)
            for d in own:
                self._direct(step, d)
            return step

        if cls == "unknown":
            step = b.new(kind or "internal", label, node.lineno)
            if own:
                for d in own:
                    self._direct(step, d)
            else:
                b.effect(step, "?", None)
            return step

        if cls == "construct":
            assert res is not None
            cs = self.rec.sites.get(id(node))
            effs = callee_effects(self.model, cs) if cs is not None else []
            if not effs and kind != "await":
                # Building a value is local computation: no step of its own. The
                # local becomes a lane only if something is later called on it.
                if bind:
                    b.created[bind] = ("", res.constructs)
                return None
            short = res.constructs.rsplit(".", 1)[-1]
            step = b.new(kind or "call", f"{short}()", node.lineno)
            assert cs is not None
            for key in effs:
                self._frame_effect(step, key.kind, key.lane, key.target, key.owner, cs.resolution)
            if any(self.model.summaries.get(t) for t in cs.targets):
                step.callee = {"symbol": cs.targets[0], "owned": True, "expandable": True}
            if bind:
                b.created[bind] = (step.id, res.constructs)
            return step

        if cls == "owned":
            assert res is not None
            cs = self.rec.sites.get(id(node))
            step = b.new(kind or "call", label, node.lineno)
            target = res.targets[0]
            step.callee = {"symbol": target, "owned": True,
                           "expandable": target in self.model.summaries}
            lane = self._call_lane(node, cs)
            if lane is not None:
                step.messages.append(b.msg("call", b.lane(lane), method))
            if cs is not None:
                for key in callee_effects(self.model, cs):
                    self._frame_effect(step, key.kind, key.lane, key.target, key.owner,
                                       cs.resolution)
            for d in own:  # open-world dispatch adds `?`
                self._direct(step, d)
            return step

        # cls == "rule"
        rule = res.matched if res is not None else None
        structural = rule is not None and not rule.effects and not rule.flag("creates")
        step_kind = kind or (str(rule.spec.get("step")) if rule is not None and
                             rule.spec.get("step") else ("internal" if structural else "call"))
        if step_kind not in ("call", "internal", "await", "async_call", "plain"):
            step_kind = "call"
        step = b.new(step_kind, label, node.lineno)
        if own:
            for d in own:
                self._direct(step, d)
        elif rule is not None and not rule.effects and not structural:
            lane = self._call_lane(node, None)
            if lane is not None:
                step.messages.append(b.msg("call", b.lane(lane), method))
        if rule is not None and rule.flag("creates") and bind:
            lane_id = b.lane(LaneRef(bind, "object", "", bind, rule.lane))
            b.lanes[lane_id]["createdAt"] = step.id
            step.messages.append(b.msg("create", lane_id, "new"))
            b.created[bind] = (step.id, rule.lane)
        if rule is not None and rule.spec.get("resume") and step_kind == "await":
            step.resumeCondition = str(rule.spec["resume"])
        return step

    def _async_call(self, node: ast.Call, payload: ast.Call, bind: str | None,
                    label: str) -> Step:
        b = self.b
        inner = self.rec.res.get(id(payload))
        inner_text = _call_text(payload)
        inner_method = inner_text.rsplit(".", 1)[-1].removesuffix("()")
        outer_method = label.removesuffix("()")
        step = b.new("async_call", f"{outer_method}({inner_method})", node.lineno)
        lane = self._call_lane(payload, self.rec.sites.get(id(payload)))
        if lane is None and inner is not None and inner.matched is not None and inner.matched.lane:
            lane = LaneRef(inner.matched.lane, self.kinds.get(inner.matched.lane, "resource"),
                           "", inner.matched.lane)
        lane_id = b.lane(lane) if lane is not None else b.lane(LaneRef("?", "object", "", "?"))
        step.messages.append(b.msg("call", lane_id, inner_method))
        for d in (*self.rec.own.get(id(node), []), *self.rec.own.get(id(payload), [])):
            self._direct(step, d)
        cs = self.rec.sites.get(id(payload))
        if cs is not None:
            for key in callee_effects(self.model, cs):
                self._frame_effect(step, key.kind, key.lane, key.target, key.owner, cs.resolution)
        b.pending(step, lane_id, bind)
        return step

    # ---- lanes ------------------------------------------------------------

    def _call_lane(self, node: ast.Call, cs: CallSite | None) -> LaneRef | None:
        func = node.func
        if not isinstance(func, ast.Attribute):
            return None
        base = func.value
        if isinstance(base, ast.Name) and base.id in self.b.created:
            step_id, typ = self.b.created[base.id]
            lane_id = self.b.lane(LaneRef(base.id, "object", "", base.id, typ))
            lane = self.b.lanes[lane_id]
            if "createdAt" not in lane:
                lane["createdAt"] = step_id
                creator = next(s for s in self.b.steps if s.id == step_id)
                creator.messages.append(self.b.msg("create", lane_id, "new"))
            return LaneRef(base.id, "object", "", base.id, typ)
        recv = cs.receiver if cs is not None else self.rec.recv.get(id(node))
        if recv is not None and getattr(recv, "is_trackable", False):
            return receiver_lane(recv.root, recv.path, self.rec.recv_types.get(id(node), ""))
        if isinstance(base, ast.Name):
            if base.id == "self":
                return None
            typ = self.rec.local_types.get(base.id, "")
            return LaneRef(base.id, "object", "", base.id, typ)
        return None

    def _receiver_lane_id(self, call: ast.Call | None) -> str:
        if call is None:
            return ""
        lane = self._call_lane(call, self.rec.sites.get(id(call)))
        return self.b.lane(lane) if lane is not None else ""

    def _direct(self, step: Step, d: DirectEffect) -> None:
        self._frame_effect(step, d.kind, d.lane, d.target, d.owner, d.resolution)

    def _frame_effect(self, step: Step, kind: str, lane: str, path: str, owner: str,
                      resolution: int) -> None:
        if lane == "obj" and owner:
            # An object the function built and bound: its own lane.
            for name, (_sid, typ) in self.b.created.items():
                if typ == owner:
                    lane = f"param:{name}"
                    break
        ref = lane_of_frame(lane, path, owner, kind, self.kinds)
        if ref is not None and ref.id == "self":
            self.b.state_lane(self.state_label, self.facts.owner)
        if kind == "?" and ref is not None and ref.id == "?":
            ref = None
        self.b.effect(step, kind, ref, resolution=resolution)

    # ---- locals -----------------------------------------------------------

    def _uses(self, node: ast.AST | None, first_new: int | None,
              step: Step | None = None) -> None:
        """Locals a statement reads, on the steps it produced (held values,
        exposures): names defined by an earlier step."""
        if node is None:
            return
        steps = [step] if step is not None else self.b.steps[first_new or 0:]
        if not steps or first_new is not None and len(self.b.steps) <= first_new:
            return
        idx = self.b.steps.index(steps[0])
        defined = {d["name"] for s in self.b.steps[:idx] for d in s.defines}
        names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and n.id in defined}
        for s in steps:
            if s.kind != "entry" and names:
                s.uses = sorted({*s.uses, *names})

    def _unordered(self, node: ast.expr) -> bool:
        info = self.rec.type_of_expr(node)
        text = f"{info.text} {info.qn}"
        return bool(re.match(r"\s*(typing\.|collections\.abc\.)?"
                             r"(frozenset|set|Set|AbstractSet|MutableSet|FrozenSet)\b", text))

    def _define(self, step: Step, name: str) -> None:
        t = self.rec.local_types.get(name, "")
        entry = {"name": name, "type": typeref(t, t if "." in t else "", inferred=True)}
        if entry not in step.defines:
            step.defines.append(entry)

    def _depth(self) -> int:
        return sum(1 for r in self.b.regions if r["kind"] == "loop")


def _eval_order(node: ast.AST):  # type: ignore[no-untyped-def]
    """Calls, awaits and yields in evaluation order: children before parents,
    receiver before arguments. Deferred code is skipped (spec 8.2)."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, _DEFERRED):
            yield from _eval_order(child)
    if isinstance(node, (ast.Call, ast.Await, ast.Yield, ast.YieldFrom)):
        yield node


def _names(node: ast.AST) -> list[str]:
    return sorted({n.id for n in ast.walk(node) if isinstance(n, ast.Name)})
