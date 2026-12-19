"""TypeScript binding of the execution spine diagram (spec 11).

The spec's reference extractor uses the TypeScript compiler API. Here the same
walk runs over tree-sitter, and call classification comes from the effects
walker: a recording subclass keeps, for every call and construction node, the
resolution and effects the walker computed, so the diagram shows exactly what
the rules see.

Promises (spec 11, 11.3):

- `await x` suspends; the event loop resumes it when `x` settles.
- A call that returns a promise and is neither awaited nor returned is an
  `async_call` with a pending window: `void this.bus.publish(e)`, or
  `const p = this.load()` resolved later by `await p`. A pending window that is
  never resolved is an unobserved future, unless a `.catch(...)` handles it.
- `Promise.all`/`allSettled`/`race`/`any` (rules with `join: true`) resolve the
  pending windows opened in their arguments.
- `.then`/`.catch`/`.finally` chains are followed to the call they start from;
  the callbacks are deferred code.
- `yield` suspends until the consumer calls `next(v)`; `for await` suspends at
  the top of every iteration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tree_sitter import Node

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
from code_constraints.typescript.effects import (
    DEFERRED,
    UNWRAP,
    Res,
    TsIndex,
    Walker,
    _pattern_names,
    index_sources,
    iter_functions,
)

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.model import FunctionFacts

_EVENTS = ("call_expression", "new_expression", "await_expression", "yield_expression")
_LOOPS = ("for_statement", "for_in_statement", "while_statement", "do_statement")
_CHAIN = ("then", "catch", "finally")
_AWAIT_RESUMER = "event loop"
_AWAIT_CONDITION = "settles (microtask)"

Key = tuple[int, int, str]


def _key(n: Node) -> Key:
    """tree-sitter hands out a fresh Python object per access: key by span."""
    return (n.start_byte, n.end_byte, n.type)


def _unwrap(n: Node | None) -> Node | None:
    while n is not None and n.type in UNWRAP and n.named_children:
        n = n.named_children[0]
    return n


class _Recorder(Walker):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._stack: list[Key] = []
        self.own: dict[Key, list[DirectEffect]] = {}
        self.res: dict[Key, Res] = {}
        self.sites: dict[Key, CallSite] = {}
        self.recv: dict[Key, Any] = {}
        self.recv_types: dict[Key, str] = {}
        self.local_types: dict[str, str] = {}

    def _push(self, n: Node) -> None:
        self._stack.append(_key(n))

    def stmt(self, n: Node) -> None:
        self._push(n)
        try:
            super().stmt(n)
        finally:
            self._stack.pop()

    def call(self, n: Node) -> Any:
        fn = n.child_by_field_name("function")
        if fn is not None and fn.type == "member_expression":
            t = self.type_of(fn.child_by_field_name("object"))
            if t.qn or t.text:
                self.recv_types[_key(n)] = t.qn or t.text
        self._push(n)
        before = len(self.facts.calls)
        try:
            ref = super().call(n)
        finally:
            self._stack.pop()
        self._site(n, before)
        return ref

    def construct(self, n: Node) -> Any:
        self._push(n)
        before = len(self.facts.calls)
        try:
            ref = super().construct(n)
        finally:
            self._stack.pop()
        self._site(n, before)
        return ref

    def _site(self, n: Node, before: int) -> None:
        line = n.start_point[0] + 1
        for cs in reversed(self.facts.calls[before:]):
            if cs.line == line:
                self.sites[_key(n)] = cs
                break

    def resolve(self, n: Node) -> Res:
        res = super().resolve(n)
        self.res.setdefault(_key(n), res)
        return res

    def apply_rule(self, rule: Any, n: Node, recv: Any, args_node: Any, args: Any,
                   text: str) -> None:
        self.recv[_key(n)] = recv
        super().apply_rule(rule, n, recv, args_node, args, text)

    def _attribute(self, before: int) -> None:
        if self._stack:
            self.own.setdefault(self._stack[-1], []).extend(self.facts.direct[before:])

    def direct(self, kind: str, ref: Any, node: Node, text: str = "") -> None:
        n = len(self.facts.direct)
        super().direct(kind, ref, node, text)
        self._attribute(n)

    def direct_lib(self, kind: str, lane: str, target: str, node: Node, text: str) -> None:
        n = len(self.facts.direct)
        super().direct_lib(kind, lane, target, node, text)
        self._attribute(n)

    def unknown(self, recv: Any, node: Node, text: str) -> None:
        n = len(self.facts.direct)
        super().unknown(recv, node, text)
        self._attribute(n)

    def run(self) -> Any:
        out = super().run()
        for name, local in self.locals.items():
            t = local.type.qn or local.type.text or (local.ref.type if not local.ref.path
                                                     else "")
            if t:
                self.local_types[name] = t
        return out


# The index spans the whole project (imports resolve across modules). A hazard
# rule asks for many spines of one model: index once per model.
_INDEXES: list[tuple[BehaviourModel, TsIndex]] = []


def _index_for(model: BehaviourModel) -> TsIndex:
    for m, idx in _INDEXES:
        if m is model:
            return idx
    idx = index_sources(model.source or SourceTree.of("."), model.env)
    _INDEXES.append((model, idx))
    del _INDEXES[:-4]
    return idx


def extract(model: BehaviourModel, facts: FunctionFacts) -> EsdBuilder:
    idx = _index_for(model)
    for mod, fn, member, owner, name in iter_functions(idx):
        if mod.rel != facts.file or owner != facts.owner or name != facts.name:
            continue
        holder = member if member is not None else fn
        if holder.start_point[0] + 1 != facts.line:
            continue
        rec = _Recorder(mod, idx, model.env, model.library, fn, owner, name, member)
        rec.run()
        return _Spine(model, facts, rec, fn).run()
    raise EsdError(f"cannot find '{facts.qn}' at {facts.file}:{facts.line}")


class _Spine:
    def __init__(self, model: BehaviourModel, facts: FunctionFacts, rec: _Recorder,
                 node: Node) -> None:
        self.model, self.facts, self.rec, self.node = model, facts, rec, node
        self.src = rec.src
        self.b = EsdBuilder(facts.file)
        self.kinds = resource_kinds(model)
        #: pending window id -> the call node that opened it (for joins)
        self.win_node: dict[str, Key] = {}

    def t(self, n: Node | None) -> str:
        return self.rec.t(n)

    def line(self, n: Node) -> int:
        return n.start_point[0] + 1

    def label(self, n: Node) -> str:
        return " ".join(self.t(n).split("\n")[0].split()).rstrip(";")[:60]

    # ---- entry ------------------------------------------------------------

    def run(self) -> EsdBuilder:
        params = ", ".join(n for n, _t in self.facts.params)
        self.b.new("entry", f"{self.facts.name}({params})", self.facts.line)
        body = self.node.child_by_field_name("body")
        if body is not None and body.type == "statement_block":
            self.block(body)
        elif body is not None:  # `() => expr`
            self.exprs(body)
            step = self.b.new("return", self.label(body), self.line(body))
            step.uses = self._names(body)
        return self.b

    def block(self, n: Node | None) -> tuple[str, str] | None:
        start = self.b.span_start()
        if n is not None:
            if n.type == "statement_block":
                for c in n.named_children:
                    self.stmt(c)
            else:
                self.stmt(n)
        return self.b.span_end(start)

    # ---- statements -------------------------------------------------------

    def stmt(self, n: Node) -> None:
        b = self.b
        ty = n.type
        if ty in DEFERRED or ty in ("comment", "empty_statement", "type_alias_declaration",
                                    "interface_declaration", "enum_declaration",
                                    "break_statement", "continue_statement"):
            return
        if ty == "statement_block":
            for c in n.named_children:
                self.stmt(c)
            return
        if ty in _LOOPS:
            self.loop(n)
            return
        if ty == "if_statement":
            cond = n.child_by_field_name("condition")
            self.exprs(cond)
            then = self.block(n.child_by_field_name("consequence"))
            alt = n.child_by_field_name("alternative")
            if alt is not None and alt.type == "else_clause":
                alt = next(iter(alt.named_children), None)
            other = self.block(alt) if alt is not None else None
            b.branch(self.t(_unwrap(cond)), [("then", then), ("else", other)])
            return
        if ty == "switch_statement":
            value = n.child_by_field_name("value")
            self.exprs(value)
            arms = []
            body = n.child_by_field_name("body")
            for case in (body.named_children if body is not None else []):
                if case.type not in ("switch_case", "switch_default"):
                    continue
                test = case.child_by_field_name("value")
                label = f"case {self.t(test)}" if test is not None else "default"
                start = b.span_start()
                for c in case.named_children:
                    if test is not None and _key(c) == _key(test):
                        continue
                    self.stmt(c)
                arms.append((label, b.span_end(start)))
            b.branch(self.t(_unwrap(value)), arms)
            return
        if ty == "try_statement":
            self.block(n.child_by_field_name("body"))
            for part in ("handler", "finalizer"):
                clause = n.child_by_field_name(part)
                if clause is not None:
                    self.block(clause.child_by_field_name("body"))
            return
        if ty == "throw_statement":
            for c in n.named_children:
                self.exprs(c)
            b.new("raise", self.label(n), self.line(n))
            return
        if ty == "return_statement":
            for c in n.named_children:
                self.exprs(c)
            step = b.new("return", self.label(n), self.line(n))
            step.uses = sorted({u for c in n.named_children for u in self._names(c)})
            return
        if ty in ("lexical_declaration", "variable_declaration"):
            first_new = len(b.steps)
            made = False
            names: list[str] = []
            for d in n.named_children:
                if d.type != "variable_declarator":
                    continue
                name = d.child_by_field_name("name")
                value = d.child_by_field_name("value")
                bind = None
                if name is not None and name.type == "identifier":
                    bind = self.t(name)
                    names.append(bind)
                elif name is not None:
                    names.extend(local for local, _p in _pattern_names(name, self.src))
                if value is not None:
                    made = self.exprs(value, bind=bind) or made
            made = self.statement_effects(n, first_new) or made
            step = b.steps[-1] if made else b.pure(self.label(n), self.line(n))
            for name_ in names:
                self._define(step, name_)
            self._uses(n, first_new)
            return
        if ty == "expression_statement":
            first_new = len(b.steps)
            made = False
            outs: list[str] = []
            for c in n.named_children:
                bind = None
                if c.type == "assignment_expression":
                    left = c.child_by_field_name("left")
                    if left is not None and left.type == "identifier" and \
                            self.t(left) in self.rec.locals:
                        bind = self.t(left)
                        outs.append(bind)
                made = self.exprs(c, bind=bind) or made
            made = self.statement_effects(n, first_new) or made
            if not made:
                b.pure(self.label(n), self.line(n))
            for name_ in outs:
                self._define(b.steps[-1], name_)
            self._uses(n, first_new)
            return
        # anything else (labelled statements, ...): walk expressions, recurse into statements
        first_new = len(b.steps)
        made = False
        for c in n.named_children:
            if c.type.endswith("statement") or c.type in ("statement_block",
                                                          "lexical_declaration"):
                self.stmt(c)
                made = True
            elif c.type not in DEFERRED:
                made = self.exprs(c) or made
        if not made and not self.statement_effects(n, first_new):
            b.pure(self.label(n), self.line(n))

    def loop(self, n: Node) -> None:
        b = self.b
        ty = n.type
        over_node = n.child_by_field_name("right") or n.child_by_field_name("condition")
        is_await = ty == "for_in_statement" and any(c.type == "await" for c in n.children)
        if ty == "for_statement":
            init = n.child_by_field_name("initializer")
            if init is not None:
                if init.type in ("lexical_declaration", "variable_declaration"):
                    self.stmt(init)
                else:
                    self.exprs(init)
        elif over_node is not None and ty != "do_statement":
            self.exprs(over_node)
        start = b.span_start()
        if is_await:
            step = b.new("await", f"for await (… of {self.label(over_node)})"
                         if over_node is not None else "for await", self.line(n))
            left = n.child_by_field_name("left")
            for local, _p in _pattern_names(left, self.src) if left is not None else []:
                self._define(step, local)
            b.suspend(step, _AWAIT_RESUMER, "next item settles")
        if ty == "for_statement" and over_node is not None:
            self.exprs(over_node)
        body = n.child_by_field_name("body")
        if body is not None:
            self.stmt(body)
        if ty == "for_statement":
            self.exprs(n.child_by_field_name("increment"))
        if ty == "do_statement" and over_node is not None:
            self.exprs(over_node)
        sp = b.span_end(start)
        extra: dict[str, Any] = {"suspendsEachIteration": True} if is_await else {}
        b.region("loop", sp, over=self.t(_unwrap(over_node)) if over_node is not None else "∞",
                 depth=sum(1 for r in b.regions if r["kind"] == "loop"), **extra)

    def _names(self, n: Node) -> list[str]:
        params = {p for p, _t in self.facts.params}
        return sorted({self.t(i) for i in _walk(n) if i.type == "identifier"
                       and self.t(i) in self.rec.locals and self.t(i) not in params})

    def _uses(self, n: Node, first_new: int) -> None:
        """Locals a statement reads, on the steps it produced (held values)."""
        if len(self.b.steps) <= first_new:
            return
        defined = {d["name"] for s in self.b.steps[first_new:] for d in s.defines}
        names = [x for x in self._names(n) if x not in defined]
        for s in self.b.steps[first_new:]:
            if s.kind not in ("entry", "return"):
                s.uses = sorted({*s.uses, *names})

    def statement_effects(self, n: Node, first_new: int) -> bool:
        own = self.rec.own.get(_key(n), [])
        if not own:
            return False
        b = self.b
        reuse = len(b.steps) > first_new and b.open_window is None and \
            b.steps[-1].kind in ("plain", "call", "internal")
        step = b.steps[-1] if reuse else b.new("plain", self.label(n), self.line(n))
        for d in own:
            self._direct(step, d)
        return True

    # ---- expressions ------------------------------------------------------

    def exprs(self, n: Node | None, bind: str | None = None) -> bool:
        if n is None:
            return False
        events = [e for e in _eval_order(n) if self._is_event(e)]
        if not events:
            return False
        outer = events[-1]
        awaited: set[Key] = set()
        for e in events:
            if e.type == "await_expression" and e.named_children:
                root = _chain_root(_unwrap(e.named_children[-1]), self.src)
                if root is not None:
                    awaited.add(_key(root))
        made = False
        for ev in events:
            bnd = bind if _key(ev) == _key(outer) else None
            if ev.type in ("call_expression", "new_expression") and _key(ev) in awaited:
                continue  # folded into its await
            if ev.type == "await_expression":
                made = True
                self.await_(ev, bnd)
            elif ev.type == "yield_expression":
                made = True
                delegate = any(c.type == "*" for c in ev.children)
                step = self.b.new("yield", self.label(ev), self.line(ev))
                if delegate:
                    self.b.suspend(step, "delegate", "delegated generator completes")
                else:
                    resumer = "for await consumer" \
                        if self.facts.flavor == "async_generator" else "consumer"
                    self.b.suspend(step, resumer, "next(v)")
            elif self.call(ev, bnd) is not None:
                made = True
        return made

    def await_(self, ev: Node, bind: str | None) -> None:
        b = self.b
        inner = _unwrap(ev.named_children[-1]) if ev.named_children else None
        root = _chain_root(inner, self.src)
        step: Step | None = None
        if root is not None and root.type in ("call_expression", "new_expression"):
            step = self.call(root, bind, kind="await")
        elif root is not None and root.type == "identifier" and self.t(root) in b.futures:
            step = b.new("await", f"await {self.t(root)}", self.line(ev))
            b.resolve(step, self.t(root))
        if step is None:
            step = b.new("await", self.label(ev), self.line(ev))
        b.suspend(step, _AWAIT_RESUMER, _AWAIT_CONDITION)

    def _is_event(self, n: Node) -> bool:
        if n.type in ("await_expression", "yield_expression"):
            return True
        if n.type not in _EVENTS:
            return False
        return self._classify(n) != "pure"

    def _classify(self, n: Node) -> str:
        if n.type == "new_expression":
            cs = self.rec.sites.get(_key(n))
            if cs is not None and callee_effects(self.model, cs):
                return "construct"
            if self.rec.own.get(_key(n)):
                return "mutates"  # a library constructor with effects
            return "pure"
        res = self.rec.res.get(_key(n))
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
        if res.targets:
            return "owned"
        if res.pure:
            return "pure"
        return "unknown"

    def call(self, n: Node, bind: str | None, kind: str | None = None) -> Step | None:
        b = self.b
        cls = self._classify(n)
        if cls == "pure":
            return None
        res = self.rec.res.get(_key(n))
        own = self.rec.own.get(_key(n), [])
        method = self._method_name(n)
        label = f"{method}()"
        rule = res.matched if res is not None else None
        pending = False
        handled = False
        if kind is None and res is not None and res.promise:
            observer, handled = _observer(n, self.src)
            pending = observer == ""
        step_kind = kind or ("async_call" if pending else None)

        if cls == "construct":
            cs = self.rec.sites[_key(n)]
            short = (cs.constructs or method).rsplit(".", 1)[-1]
            step = b.new(step_kind or "call", f"new {short}()", self.line(n))
            for key in callee_effects(self.model, cs):
                self._frame(step, key.kind, key.lane, key.target, key.owner, cs.resolution)
            return step
        if cls == "mutates":
            step = b.new(step_kind or "plain", self.label(n), self.line(n))
            for d in own:
                self._direct(step, d)
        elif cls == "unknown":
            step = b.new(step_kind or "internal", label, self.line(n))
            if own:
                for d in own:
                    self._direct(step, d)
            else:
                b.effect(step, "?", None)
        elif cls == "owned":
            assert res is not None
            site = self.rec.sites.get(_key(n))
            step = b.new(step_kind or "call", label, self.line(n))
            step.callee = {"symbol": res.targets[0], "owned": True,
                           "expandable": res.targets[0] in self.model.summaries}
            lane = self._call_lane(n, site)
            if lane is not None:
                step.messages.append(b.msg("call", b.lane(lane), method))
            if site is not None:
                for key in callee_effects(self.model, site):
                    self._frame(step, key.kind, key.lane, key.target, key.owner,
                                site.resolution)
            for d in own:
                self._direct(step, d)
        else:  # rule
            structural = rule is not None and not rule.effects and not rule.flag("creates") \
                and not rule.flag("sql")
            if step_kind is None:
                step_kind = str(rule.spec["step"]) if rule is not None and \
                    rule.spec.get("step") else ("internal" if structural else "call")
            step = b.new(step_kind, label, self.line(n))
            for d in own:
                self._direct(step, d)
            if rule is not None and rule.flag("creates") and bind:
                lane_id = b.lane(LaneRef(bind, "object", "", bind, rule.lane))
                b.lanes[lane_id]["createdAt"] = step.id
                step.messages.append(b.msg("create", lane_id, "new"))
            if rule is not None and rule.spec.get("resume") and step_kind == "await":
                step.resumeCondition = str(rule.spec["resume"])
        if rule is not None and rule.flag("join"):
            self._join(step, n)
        if pending:
            b.pending(step, self._pending_lane(n, res, step), bind)
            window = b.windows[-1]
            self.win_node[window["id"]] = _key(n)
            if handled:
                window["observedBy"] = "catch"
        return step

    def _join(self, step: Step, n: Node) -> None:
        """`Promise.all([...])`: resolve what the arguments started."""
        args = n.child_by_field_name("arguments")
        if args is None:
            return
        lo, hi = args.start_byte, args.end_byte
        windows = [w for w in self.b.windows
                   if w.get("kind") == "pending" and w["id"] in self.win_node
                   and lo <= self.win_node[w["id"]][0] and self.win_node[w["id"]][1] <= hi]
        for ident in _walk(args):
            name = self.t(ident) if ident.type == "identifier" else ""
            if name in self.b.futures:
                windows.append(self.b.futures[name])
        self.b.join(step, windows)

    def _pending_lane(self, n: Node, res: Res | None, step: Step) -> str:
        lane = self._call_lane(n, self.rec.sites.get(_key(n)))
        if lane is not None:
            return self.b.lane(lane)
        if res is not None and res.matched is not None and res.matched.lane:
            lane_name = res.matched.lane
            return self.b.lane(LaneRef(lane_name, self.kinds.get(lane_name, "resource"), "",
                                       lane_name))
        for m in step.messages:
            if m.get("lane"):
                return str(m["lane"])
        return self.b.lane(LaneRef("?", "object", "", "?"))

    # ---- lanes ------------------------------------------------------------

    def _method_name(self, n: Node) -> str:
        if n.type == "new_expression":
            ctor = n.child_by_field_name("constructor")
            return self.t(ctor).rsplit(".", 1)[-1] if ctor is not None else "new"
        func = _unwrap(n.child_by_field_name("function"))
        if func is None:
            return "?"
        if func.type == "member_expression":
            return self.t(func.child_by_field_name("property"))
        return self.t(func).split("<", 1)[0].rsplit(".", 1)[-1]

    def _call_lane(self, n: Node, cs: CallSite | None) -> LaneRef | None:
        recv = cs.receiver if cs is not None else self.rec.recv.get(_key(n))
        if recv is not None and getattr(recv, "is_trackable", False):
            return receiver_lane(recv.root, recv.path, self.rec.recv_types.get(_key(n), ""))
        func = _unwrap(n.child_by_field_name("function"))
        if func is not None and func.type == "member_expression":
            obj = _unwrap(func.child_by_field_name("object"))
            if obj is not None and obj.type == "identifier" and self.t(obj) in self.rec.locals:
                name = self.t(obj)
                return LaneRef(name, "object", "", name, self.rec.local_types.get(name, ""))
        return None

    def _direct(self, step: Step, d: DirectEffect) -> None:
        self._frame(step, d.kind, d.lane, d.target, d.owner, d.resolution)

    def _frame(self, step: Step, kind: str, lane: str, path: str, owner: str,
               resolution: int) -> None:
        ref = lane_of_frame(lane, path, owner, kind, self.kinds)
        if ref is not None and ref.id == "self":
            self.b.state_lane("this", self.facts.owner)
        if kind == "?" and ref is not None and ref.id == "?":
            ref = None
        self.b.effect(step, kind, ref, resolution=resolution)

    def _define(self, step: Step, name: str) -> None:
        t = self.rec.local_types.get(name, "")
        entry = {"name": name, "type": typeref(t, t if "." in t else "")}
        if entry not in step.defines:
            step.defines.append(entry)


def _chain_root(n: Node | None, src: bytes) -> Node | None:
    """`this.publish(e).then(f).catch(g)` -> `this.publish(e)`."""
    while n is not None and n.type == "call_expression":
        func = _unwrap(n.child_by_field_name("function"))
        if func is None or func.type != "member_expression":
            break
        prop = func.child_by_field_name("property")
        name = src[prop.start_byte:prop.end_byte].decode() if prop is not None else ""
        if name not in _CHAIN:
            break
        n = _unwrap(func.child_by_field_name("object"))
    return n


def _observer(n: Node, src: bytes) -> tuple[str, bool]:
    """Who observes the promise `n` returns: "await", "return" or "" (nobody),
    and whether a `.catch` (or a two-argument `.then`) handles its rejection."""
    cur = n
    handled = False
    while True:
        parent = cur.parent
        while parent is not None and parent.type in UNWRAP:
            cur, parent = parent, parent.parent
        if parent is None:
            return "", handled
        if parent.type == "member_expression" and \
                _key(parent.child_by_field_name("object") or parent) == _key(cur):
            prop = parent.child_by_field_name("property")
            name = src[prop.start_byte:prop.end_byte].decode() if prop is not None else ""
            grand = parent.parent
            if name in _CHAIN and grand is not None and grand.type == "call_expression":
                args = grand.child_by_field_name("arguments")
                if name == "catch" or (name == "then" and args is not None and
                                       args.named_child_count >= 2):
                    handled = True
                cur = grand
                continue
            return "", handled
        if parent.type == "await_expression":
            return "await", handled
        if parent.type == "return_statement":
            return "return", handled
        if parent.type == "arrow_function" and \
                _key(parent.child_by_field_name("body") or parent) == _key(cur):
            return "return", handled
        return "", handled


def _eval_order(n: Node):  # type: ignore[no-untyped-def]
    for c in n.named_children:
        if c.type not in DEFERRED:
            yield from _eval_order(c)
    if n.type in _EVENTS:
        yield n


def _walk(n: Node):  # type: ignore[no-untyped-def]
    stack = [n]
    while stack:
        cur = stack.pop()
        if cur.type in DEFERRED:
            continue
        yield cur
        stack.extend(cur.named_children)
