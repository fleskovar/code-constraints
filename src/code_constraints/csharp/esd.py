"""C# binding of the execution spine diagram (spec 10).

The spec's reference walker uses Roslyn's `IOperation` tree. Here the same
walk runs over tree-sitter, and call classification comes from the effects
walker: a recording subclass keeps, for every call and construction node, the
resolution and effects the walker computed. The spine walk reads them, so the
diagram shows exactly what the rules see.

Unity coroutines (an `IEnumerator` on a `MonoBehaviour`) are resumed by the
Unity runner, and their windows carry `abandon: not guaranteed` — a destroyed
object never resumes (spec 10.3).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tree_sitter import Node

from code_constraints.core.associations import base_name
from code_constraints.csharp.conformance import _iter_classes
from code_constraints.csharp.effects import (
    _DEFERRED,
    _PARSER,
    _field_types,
    _File,
    _literals,
    _Res,
    _usings,
    _Walker,
)
from code_constraints.csharp.rules_extract import using_has_shim
from code_constraints.effects.effects_file import render_target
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

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel
    from code_constraints.effects.model import FunctionFacts

_EVENTS = ("invocation_expression", "await_expression", "object_creation_expression",
           "implicit_object_creation_expression")
_LOOPS = ("for_statement", "foreach_statement", "while_statement", "do_statement")


def _key(n: Node) -> tuple[int, int, str]:
    """tree-sitter hands out a fresh Python object per access: key by span."""
    return (n.start_byte, n.end_byte, n.type)


class _Recorder(_Walker):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._stack: list[tuple[int, int, str]] = []
        self.own: dict[tuple[int, int, str], list[DirectEffect]] = {}
        self.res: dict[tuple[int, int, str], _Res] = {}
        self.sites: dict[tuple[int, int, str], CallSite] = {}
        self.recv: dict[tuple[int, int, str], Any] = {}
        self.recv_types: dict[tuple[int, int, str], str] = {}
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
        if fn is not None and fn.type == "member_access_expression":
            t = self.type_of(fn.child_by_field_name("expression"))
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

    def resolve(self, n: Node) -> _Res:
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
            t = local.type.qn or local.type.text or local.ref.type
            if t:
                self.local_types[name] = t
        return out


def extract(model: BehaviourModel, facts: FunctionFacts) -> EsdBuilder:
    root = model.source.root if model.source else Path(".")
    path = root / facts.file
    try:
        source = path.read_bytes()
    except OSError as exc:
        raise EsdError(f"cannot read {path}: {exc}") from exc
    tree = _PARSER.parse(source)
    f = _File(facts.file, source, _usings(tree.root_node, source),
              using_has_shim(tree.root_node, source))
    for cls_node, cls_qn, _short in _iter_classes(tree.root_node, source):
        if cls_qn != facts.owner:
            continue
        body = cls_node.child_by_field_name("body")
        if body is None:
            continue
        fields = _field_types(body, source)
        for member in body.named_children:
            if member.type not in ("method_declaration", "constructor_declaration"):
                continue
            if member.start_point[0] + 1 != facts.line:
                continue
            rec = _Recorder(f, model.env, model.library, member, cls_qn, fields)
            rec.run()
            return _Spine(model, facts, rec, member).run()
    raise EsdError(f"cannot find '{facts.qn}' at {facts.file}:{facts.line}")


class _Spine:
    def __init__(self, model: BehaviourModel, facts: FunctionFacts, rec: _Recorder,
                 node: Node) -> None:
        self.model, self.facts, self.rec, self.node = model, facts, rec, node
        self.src = rec.src
        self.b = EsdBuilder(facts.file)
        self.kinds = resource_kinds(model)
        self.unity = _derives_from(model, facts.owner, "MonoBehaviour")

    def t(self, n: Node | None) -> str:
        return self.rec.t(n)

    def line(self, n: Node) -> int:
        return n.start_point[0] + 1

    # ---- entry ------------------------------------------------------------

    def run(self) -> EsdBuilder:
        params = ", ".join(n for n, _t in self.facts.params)
        self.b.new("entry", f"{self.facts.name}({params})", self.facts.line)
        body = self.node.child_by_field_name("body")
        if body is not None and body.type == "block":
            self.block(body)
        else:
            for c in self.node.children:
                if c.type == "arrow_expression_clause":
                    for e in c.named_children:
                        self.exprs(e)
                    self.b.new("return", self.t(c)[:60], self.line(c))
        return self.b

    def block(self, n: Node | None) -> tuple[str, str] | None:
        start = self.b.span_start()
        if n is not None:
            if n.type == "block":
                for c in n.named_children:
                    self.stmt(c)
            else:
                self.stmt(n)
        return self.b.span_end(start)

    # ---- statements -------------------------------------------------------

    def stmt(self, n: Node) -> None:
        b = self.b
        ty = n.type
        if ty in _DEFERRED or ty in ("comment", "empty_statement"):
            return
        if ty == "block":
            for c in n.named_children:
                self.stmt(c)
            return
        if ty in _LOOPS:
            over_node = n.child_by_field_name("right") or n.child_by_field_name("condition")
            if over_node is not None:
                self.exprs(over_node)
            body = n.child_by_field_name("body")
            if body is None:
                body = next((c for c in n.named_children if c.type.endswith("statement")
                             or c.type == "block"), None)
            sp = self.block(body)
            extra = {"unordered": True} if ty == "foreach_statement" and over_node is not None \
                and self._unordered(over_node) else {}
            b.region("loop", sp, over=self.t(over_node) if over_node is not None else "",
                     depth=sum(1 for r in b.regions if r["kind"] == "loop"), **extra)
            return
        if ty == "if_statement":
            cond = n.child_by_field_name("condition")
            first_new = len(b.steps)
            self.exprs(cond)
            if cond is not None and len(b.steps) > first_new:
                for name in self._out_args(cond):
                    self._define(b.steps[-1], name)
            then = self.block(n.child_by_field_name("consequence"))
            alt = n.child_by_field_name("alternative")
            if alt is not None and alt.type == "else_clause":
                alt = next(iter(alt.named_children), None)
            other = self.block(alt) if alt is not None else None
            b.branch(self.t(cond), [("then", then), ("else", other)])
            return
        if ty == "switch_statement":
            value = n.child_by_field_name("value")
            self.exprs(value)
            arms = []
            body = n.child_by_field_name("body")
            for section in (body.named_children if body is not None else []):
                if section.type != "switch_section":
                    continue
                label = " ".join(self.t(c) for c in section.named_children
                                 if c.type in ("case_switch_label", "default_switch_label",
                                               "case_pattern_switch_label"))
                start = b.span_start()
                for c in section.named_children:
                    if c.type.endswith("statement") or c.type == "block":
                        self.stmt(c)
                arms.append((label or "case", b.span_end(start)))
            b.branch(self.t(value), arms)
            return
        if ty in ("using_statement", "lock_statement"):
            lane = "?"
            for c in n.named_children:
                if c.type in ("block",) or c.type.endswith("_statement"):
                    continue
                self.exprs(c)
                lane = self._guard_lane(c) or lane
            body = n.child_by_field_name("body") or next(
                (c for c in n.named_children if c.type == "block"), None)
            guard = "lock" if ty == "lock_statement" else "using"
            guard_extra: dict[str, str] = {}
            for c in n.named_children:
                rule = self._guard_rule(c)
                if rule is not None:
                    guard = str(rule.spec["guard"])
                    if rule.spec.get("strength"):
                        guard_extra["strength"] = str(rule.spec["strength"])
            if lane != "?" and lane not in b.lanes:
                b.lane(LaneRef(lane, self.kinds.get(lane, "resource"), "", lane))
            b.region("guard", self.block(body), guard=guard, lane=lane, **guard_extra)
            return
        if ty == "try_statement":
            for c in n.named_children:
                if c.type == "block":
                    self.block(c)
                elif c.type in ("catch_clause", "finally_clause"):
                    for cc in c.named_children:
                        if cc.type == "block":
                            self.block(cc)
            return
        if ty == "throw_statement":
            for c in n.named_children:
                self.exprs(c)
            b.new("raise", self.t(n)[:60].rstrip(";"), self.line(n))
            return
        if ty == "return_statement":
            for c in n.named_children:
                self.exprs(c)
            step = b.new("return", self.t(n)[:60].rstrip(";"), self.line(n))
            step.uses = sorted({self.t(i) for c in n.named_children for i in _walk(c)
                                if i.type == "identifier" and self.t(i) in self.rec.locals})
            return
        if ty == "yield_statement":
            self.yield_stmt(n)
            return
        if ty == "local_declaration_statement":
            decl = next((c for c in n.named_children if c.type == "variable_declaration"), None)
            first_new = len(b.steps)
            made = False
            names: list[str] = []
            for d in (decl.named_children if decl is not None else []):
                if d.type != "variable_declarator":
                    continue
                name = self.t(d.child_by_field_name("name"))
                names.append(name)
                value = next((c for c in d.named_children
                              if c != d.child_by_field_name("name")), None)
                if value is not None and value.type == "equals_value_clause":
                    value = next(iter(value.named_children), None)
                if value is not None:
                    made = self.exprs(value, bind=name) or made
            made = self.statement_effects(n, first_new) or made
            if not made:
                step = b.pure(self.t(n).split("\n")[0], self.line(n))
            else:
                step = b.steps[-1]
            for name in names:
                self._define(step, name)
                if b.created.get(name, ("x", ""))[0] == "":
                    b.created[name] = (step.id, b.created[name][1])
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
                made = self.exprs(c, bind=bind) or made
                outs.extend(self._out_args(c))
            made = self.statement_effects(n, first_new) or made
            if not made:
                b.pure(self.t(n).split("\n")[0], self.line(n))
            for name in outs:
                self._define(b.steps[-1], name)
            self._uses(n, first_new)
            return
        # anything else: walk the expressions, recurse into statements
        first_new = len(b.steps)
        made = False
        for c in n.named_children:
            if c.type.endswith("statement") or c.type == "block":
                self.stmt(c)
                made = True
            else:
                made = self.exprs(c) or made
        if not made and not self.statement_effects(n, first_new):
            b.pure(self.t(n).split("\n")[0], self.line(n))

    def yield_stmt(self, n: Node) -> None:
        b = self.b
        text = " ".join(self.t(n).split()).rstrip(";")
        if text.startswith("yield break"):
            b.new("return", "yield break", self.line(n))
            return
        value = next(iter(n.named_children), None)
        if value is not None:
            self.exprs(value)
        label = self.t(value).removeprefix("new ") if value is not None else "yield"
        step = b.new("yield", label[:60], self.line(n))
        resumer = "unity runner" if self.unity else "consumer"
        condition = self._resume_condition(value) or ("next frame" if self.unity
                                                       else "MoveNext()")
        b.suspend(step, resumer, condition)
        if self.unity and b.open_window is not None:
            b.open_window["abandon"] = {"guaranteed": False}

    def _resume_condition(self, value: Node | None) -> str:
        if value is None or value.type != "object_creation_expression":
            return ""
        tn = value.child_by_field_name("type")
        type_text = self.t(tn)
        rule = self.model.library.match(*self.rec._type_candidates(type_text))
        if rule is None or not rule.spec.get("resume"):
            return ""
        lits = _literals(value.child_by_field_name("arguments"), self.src)
        return render_target(str(rule.spec["resume"]), lits)

    def _uses(self, n: Node, first_new: int) -> None:
        """Locals a statement reads, on the steps it produced (held values)."""
        if len(self.b.steps) <= first_new:
            return
        params = {p for p, _t in self.facts.params}
        defined = {d["name"] for s in self.b.steps[first_new:] for d in s.defines}
        names = sorted({self.t(i) for i in _walk(n) if i.type == "identifier"
                        and self.t(i) in self.rec.locals and self.t(i) not in defined
                        and self.t(i) not in params})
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
        step = b.steps[-1] if reuse else b.new("plain", self.t(n).split("\n")[0][:60],
                                                self.line(n))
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
        awaited = {_key(e.named_children[-1]) for e in events
                   if e.type == "await_expression" and e.named_children}
        made = False
        for ev in events:
            bnd = bind if _key(ev) == _key(outer) else None
            if ev.type != "await_expression" and _key(ev) in awaited:
                continue
            if ev.type == "await_expression":
                made = True
                inner = ev.named_children[-1] if ev.named_children else None
                if inner is not None and inner.type in _EVENTS:
                    step = self.call(inner, bnd, kind="await")
                    if step is None:
                        step = self.b.new("await", self.t(ev)[:60], self.line(ev))
                    self.b.suspend(step, "sync context", f"{step.label} completes")
                elif inner is not None and inner.type == "identifier" and \
                        self.t(inner) in self.b.futures:
                    step = self.b.new("await", f"await {self.t(inner)}", self.line(ev))
                    self.b.resolve(step, self.t(inner))
                    self.b.suspend(step, "sync context", f"{self.t(inner)} completes")
                else:
                    step = self.b.new("await", self.t(ev)[:60], self.line(ev))
                    self.b.suspend(step, "sync context", "awaitable completes")
            elif self.call(ev, bnd) is not None:
                made = True
        return made

    def _is_event(self, n: Node) -> bool:
        if n.type == "await_expression":
            return True
        if n.type not in _EVENTS:
            return False
        return self._classify(n) != "pure"

    def _classify(self, n: Node) -> str:
        res = self.rec.res.get(_key(n))
        if n.type in ("object_creation_expression", "implicit_object_creation_expression"):
            cs = self.rec.sites.get(_key(n))
            if cs is not None and callee_effects(self.model, cs):
                return "construct"
            return "pure"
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
        res = self.rec.res.get(_key(n))
        own = self.rec.own.get(_key(n), [])
        method = self._method_name(n)
        label = f"{method}()"
        if cls == "pure":
            return None
        if cls == "construct":
            cs = self.rec.sites[_key(n)]
            short = (cs.constructs or method).rsplit(".", 1)[-1]
            step = b.new(kind or "call", f"new {short}()", self.line(n))
            for key in callee_effects(self.model, cs):
                self._frame(step, key.kind, key.lane, key.target, key.owner, cs.resolution)
            return step
        if cls == "mutates":
            step = b.new(kind or "plain", self.t(n)[:60], self.line(n))
            for d in own:
                self._direct(step, d)
            return step
        if cls == "unknown":
            step = b.new(kind or "internal", label, self.line(n))
            if own:
                for d in own:
                    self._direct(step, d)
            else:
                b.effect(step, "?", None)
            return step
        if cls == "owned":
            assert res is not None
            site = self.rec.sites.get(_key(n))
            step = b.new(kind or "call", label, self.line(n))
            step.callee = {"symbol": res.targets[0], "owned": True,
                           "expandable": res.targets[0] in self.model.summaries}
            lane = self._call_lane(n, site)
            if lane is not None:
                step.messages.append(b.msg("call", b.lane(lane), method))
            if site is not None:
                for key in callee_effects(self.model, site):
                    self._frame(step, key.kind, key.lane, key.target, key.owner, site.resolution)
            for d in own:
                self._direct(step, d)
            return step
        # rule
        rule = res.matched if res is not None else None
        structural = rule is not None and not rule.effects and not rule.flag("creates")
        step_kind = kind or (str(rule.spec["step"]) if rule is not None and rule.spec.get("step")
                             else ("internal" if structural else "call"))
        if rule is not None and rule.flag("async") and kind is None:
            step_kind = "async_call"
        step = b.new(step_kind, label, self.line(n))
        for d in own:
            self._direct(step, d)
        if rule is not None and rule.flag("async") and kind is None:
            lane_id = b.lane(LaneRef(rule.lane or "thread pool",
                                     str(rule.spec.get("lane_kind") or "resumer"), "",
                                     rule.lane or "thread pool"))
            b.pending(step, lane_id, bind)
        if rule is not None and rule.flag("creates") and bind:
            lane_id = b.lane(LaneRef(bind, "object", "", bind, rule.lane))
            b.lanes[lane_id]["createdAt"] = step.id
            step.messages.append(b.msg("create", lane_id, "new"))
        return step

    # ---- lanes ------------------------------------------------------------

    def _method_name(self, n: Node) -> str:
        if n.type in ("object_creation_expression", "implicit_object_creation_expression"):
            tn = n.child_by_field_name("type")
            return self.t(tn) if tn is not None else "new"
        func = n.child_by_field_name("function")
        if func is None:
            return "?"
        if func.type == "member_access_expression":
            name = func.child_by_field_name("name")
            return self.t(name).split("<", 1)[0]
        if func.type == "conditional_access_expression":
            binding = next((c for c in func.named_children
                            if c.type == "member_binding_expression"), None)
            if binding is not None:
                return self.t(binding.child_by_field_name("name"))
        return self.t(func).split("<", 1)[0].rsplit(".", 1)[-1]

    def _call_lane(self, n: Node, cs: CallSite | None) -> LaneRef | None:
        recv = cs.receiver if cs is not None else self.rec.recv.get(_key(n))
        if recv is not None and getattr(recv, "is_trackable", False):
            return receiver_lane(recv.root, recv.path, self.rec.recv_types.get(_key(n), ""))
        func = n.child_by_field_name("function")
        if func is not None and func.type == "member_access_expression":
            obj = func.child_by_field_name("expression")
            if obj is not None and obj.type == "identifier" and self.t(obj) in self.rec.locals:
                name = self.t(obj)
                return LaneRef(name, "object", "", name, self.rec.local_types.get(name, ""))
        return None

    def _guard_rule(self, n: Node) -> Any:
        for ev in _eval_order(n):
            if ev.type != "invocation_expression":
                continue
            res = self.rec.res.get(_key(ev))
            rule = res.matched if res is not None else None
            if rule is not None and rule.spec.get("guard"):
                return rule
        return None

    def _unordered(self, n: Node) -> bool:
        info = self.rec.type_of(n)
        text = f"{info.text} {info.qn}"
        return bool(re.search(r"\b(HashSet|ISet|Dictionary|IDictionary|"
                              r"ConcurrentDictionary|ConcurrentBag|IReadOnlySet|"
                              r"IReadOnlyDictionary)\b", text))

    def _guard_lane(self, n: Node) -> str:
        for ev in _eval_order(n):
            if ev.type != "invocation_expression":
                continue
            res = self.rec.res.get(_key(ev))
            rule = res.matched if res is not None else None
            if rule is not None and rule.spec.get("guard") and rule.lane:
                return rule.lane
            lane = self._call_lane(ev, self.rec.sites.get(_key(ev)))
            if lane is not None:
                return self.b.lane(lane)
        if n.type == "identifier" or n.type == "member_access_expression":
            return self.t(n).removeprefix("this.")
        return ""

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

    def _out_args(self, n: Node) -> list[str]:
        out = []
        for d in _walk(n):
            if d.type == "declaration_expression":
                name = d.child_by_field_name("name")
                if name is not None:
                    out.append(self.t(name))
            elif d.type == "argument" and d.children and self.t(d.children[0]) in ("out", "ref"):
                value = d.named_children[-1] if d.named_children else None
                if value is not None and value.type == "identifier":
                    out.append(self.t(value))  # `out e`: redefines an existing local
        return out

    def _define(self, step: Step, name: str) -> None:
        t = self.rec.local_types.get(name, "")
        entry = {"name": name, "type": typeref(t, t if "." in t else "")}
        if entry not in step.defines:
            step.defines.append(entry)


def _eval_order(n: Node):  # type: ignore[no-untyped-def]
    for c in n.named_children:
        if c.type not in _DEFERRED:
            yield from _eval_order(c)
    if n.type in _EVENTS:
        yield n


def _walk(n: Node):  # type: ignore[no-untyped-def]
    stack = [n]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(cur.named_children)


def _derives_from(model: BehaviourModel, cls_qn: str, base: str) -> bool:
    seen: set[str] = set()
    todo = [cls_qn]
    while todo:
        q = todo.pop()
        if q in seen:
            continue
        seen.add(q)
        c = model.env.classes.get(q)
        if c is None:
            continue
        for b in c.bases:
            if base_name(b).rsplit(".", 1)[-1] == base:
                return True
        todo.extend(model.env.parents.get(q, []))
    return False
