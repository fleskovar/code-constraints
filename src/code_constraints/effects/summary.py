"""Transitive effects: a fixed point over the call graph of owned code (spec 13.1).

The lattice is the powerset of (kind, frame lane, target cut to depth k, owner
type), which is finite, so iteration terminates on recursive code. Strongly
connected components are processed callees first — Tarjan's algorithm emits
them in exactly that order — so most components converge in one pass.

Remapping is what makes a summary reusable: a callee's `self` effects become
effects on the caller's receiver, and its parameter effects become effects on
the caller's arguments. A callee that mutates `self.items`, called as
`self.cart.add(x)`, gives the caller `M self cart.items`.
"""

from __future__ import annotations

from code_constraints.effects.model import (
    DEFAULT_DEPTH,
    CallSite,
    EffectKey,
    EffectSummary,
    EscapeFact,
    Evidence,
    FunctionFacts,
    Ref,
    cut_path,
    join_path,
)


def infer_summaries(
    facts: dict[str, FunctionFacts], *, depth: int = DEFAULT_DEPTH
) -> dict[str, EffectSummary]:
    summaries = {qn: EffectSummary(qn=qn, facts=f) for qn, f in facts.items()}

    for qn, s in summaries.items():
        f = s.facts
        for d in f.direct:
            key = EffectKey(d.kind, d.lane, cut_path(d.target, depth), d.owner)
            if key not in s.effects:
                s.effects[key] = Evidence(qn, d.loc, d.text or d.kind, (), d.resolution)
        for p in sorted(f.retains):
            esc = next(
                (e for e in f.escapes if e.kind == "retained" and e.what.endswith(p)), None
            )
            s.retained[p] = esc or EscapeFact("retained", p, "", f.line)

    graph = {qn: _callees(f, summaries) for qn, f in facts.items()}
    for scc in _tarjan(graph):
        changed = True
        while changed:
            changed = False
            for qn in scc:
                if _propagate(summaries[qn], summaries, depth):
                    changed = True
    return summaries


def _callees(f: FunctionFacts, summaries: dict[str, EffectSummary]) -> list[str]:
    out: list[str] = []
    for cs in f.calls:
        for t in cs.targets:
            if t in summaries and t not in out:
                out.append(t)
    return out


def _propagate(
    s: EffectSummary, summaries: dict[str, EffectSummary], depth: int
) -> bool:
    changed = False
    f = s.facts
    for cs in f.calls:
        label = _short(cs, f)
        for target in cs.targets:
            callee = summaries.get(target)
            if callee is None:
                continue
            for key, ev in list(callee.effects.items()):
                new = remap(key, cs, callee.facts, depth)
                if new is None or new in s.effects:
                    continue
                s.effects[new] = Evidence(
                    ev.function,
                    ev.loc,
                    ev.text,
                    (f"{label} (line {cs.line})", *ev.via),
                    min(ev.resolution, cs.resolution),
                )
                changed = True
            for param, esc in list(callee.retained.items()):
                ref = cs.receiver if param == "self" else argument_for(cs, callee.facts, param)
                if ref is None:
                    continue
                mine = _frame_name(ref)
                if mine and mine not in s.retained:
                    s.retained[mine] = EscapeFact(
                        "retained",
                        mine,
                        holder=esc.holder or target,
                        line=cs.line,
                        text=f"{cs.text} -> {esc.text or target}",
                    )
                    changed = True
    return changed


def remap(key: EffectKey, cs: CallSite, callee: FunctionFacts, depth: int) -> EffectKey | None:
    """Express a callee's effect in the caller's frame (spec 13.1)."""
    if key.lane == "self":
        base: Ref | None = cs.receiver
        if cs.constructs:
            # A constructor's effects on `self` land on the new object, which
            # the caller just created: local computation.
            return None
    elif key.lane.startswith("param:"):
        base = argument_for(cs, callee, key.lane[len("param:"):])
    else:
        return key
    if base is None or not base.is_trackable:
        return None
    owner = base.type if base.type else (key.owner if not base.path else "")
    return EffectKey(key.kind, base.root, cut_path(join_path(base.path, key.target), depth), owner)


def argument_for(cs: CallSite, callee: FunctionFacts, param: str) -> Ref | None:
    names = callee.param_names
    if param in cs.kwargs:
        return cs.kwargs[param]
    if param in names:
        idx = names.index(param)
        if idx < len(cs.args):
            return cs.args[idx]
    return None


def _frame_name(ref: Ref) -> str:
    """The retention name of a caller ref: `self`, or a parameter name."""
    if ref.root == "self" and not ref.path:
        return "self"
    if ref.root.startswith("param:") and not ref.path:
        return ref.root[len("param:"):]
    if ref.root == "self":
        return f"self.{ref.path}"
    return ""


def _short(cs: CallSite, f: FunctionFacts) -> str:
    target = cs.targets[0] if cs.targets else cs.text
    parts = target.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else target


def _tarjan(graph: dict[str, list[str]]) -> list[list[str]]:
    """Strongly connected components, callees first. Iterative: a deep call
    chain must not hit Python's recursion limit."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for start in sorted(graph):
        if start in index:
            continue
        work: list[tuple[str, int]] = [(start, 0)]
        while work:
            node, i = work.pop()
            if i == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            recurse = False
            succ = graph.get(node, [])
            while i < len(succ):
                nxt = succ[i]
                i += 1
                if nxt not in graph:
                    continue
                if nxt not in index:
                    work.append((node, i))
                    work.append((nxt, 0))
                    recurse = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if recurse:
                continue
            if low[node] == index[node]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                out.append(sorted(comp))
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return out


def transitive_callees(qn: str, summaries: dict[str, EffectSummary]) -> set[str]:
    seen: set[str] = set()
    stack = [qn]
    while stack:
        cur = stack.pop()
        s = summaries.get(cur)
        if s is None:
            continue
        for cs in s.facts.calls:
            for t in cs.targets:
                if t not in seen:
                    seen.add(t)
                    stack.append(t)
    return seen


__all__ = ["argument_for", "infer_summaries", "remap", "transitive_callees"]
