"""The body part of the `@stateless` check for the tree-sitter languages that
model a method as a function with a receiver: Julia, Lua and Odin.

Each language module lists the functions each type owns (`OwnedFunction`) and
describes its grammar (`Grammar`); this module finds, in those bodies, the
writes and in-place changes that give a tagged type state. The rules are the
ones of the Python and C# checks:

* outside construction, a write to an expression that starts at the receiver
  (`p.rate = …`, `p.items[k] = …`, `p.n += 1`) is a change of state;
* so is a call that changes a collection in place with such an expression as
  its first argument (`push!(p.items, x)`, `table.insert(self.lines, s)`,
  `append(&l.lines, s)`);
* a write through the type's own name (`Svc.LIMIT = …`, Lua) is a change of a
  class-level value, in every function.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from code_constraints.core.model import Project
from code_constraints.enforce.model import Finding

if TYPE_CHECKING:
    from tree_sitter import Node

    from code_constraints.enforce.stateless import StatelessSpec


@dataclass(frozen=True)
class Grammar:
    #: Node types that write their target(s): the first named child, or every
    #: named child of a `variable_list` child (Lua).
    assignments: frozenset[str]
    #: `obj.field` node types: the object is the first named child, the field
    #: the last identifier child.
    fields: frozenset[str]
    #: Node types to look through to the object: `obj[k]`, `&obj`.
    wrappers: frozenset[str]
    #: The call node type.
    call: str
    #: (callee text) -> True when the call changes its first argument in place.
    mutating: Callable[[str], bool]
    #: (call node) -> its arguments.
    arguments: Callable[["Node"], list["Node"]]


@dataclass
class OwnedFunction:
    owner_qn: str
    name: str
    receiver: str  # "" when the function has none
    body: list["Node"]
    source: bytes
    file: str
    constructing: bool
    line: int = 0
    extra: dict[str, str] = field(default_factory=dict)


def _text(node: "Node | None", source: bytes) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def rooted_field(node: "Node | None", grammar: Grammar, source: bytes) -> tuple[str, str] | None:
    """(root name, first field) of an expression such as `p.items[k]` or `&l.lines`."""
    fld = ""
    while node is not None and (node.type in grammar.fields or node.type in grammar.wrappers):
        if node.type in grammar.fields:
            idents = [c for c in node.named_children if c.type == "identifier"]
            if len(idents) >= 2 or (idents and node.named_children[0] is not idents[-1]):
                fld = _text(idents[-1], source)
        node = node.named_children[0] if node.named_children else None
    if node is None or node.type != "identifier" or not fld:
        return None
    return _text(node, source), fld


def _write_targets(node: "Node") -> list["Node"]:
    lists = [c for c in node.named_children if c.type == "variable_list"]
    if lists:
        return list(lists[0].named_children)
    return node.named_children[:1]


def function_state(
    fn: OwnedFunction, grammar: Grammar, class_names: set[str]
) -> list[tuple[str, int, str]]:
    """(field, line, what) for each way one function changes state."""
    out: list[tuple[str, int, str]] = []
    seen: set[str] = set()

    def add(target: "Node | None", line: int, verb: str) -> None:
        found = rooted_field(target, grammar, fn.source)
        if found is None:
            return
        root, fld = found
        if root in class_names:
            what = f"{verb} class-level '{fld}'"
        elif fn.receiver and root == fn.receiver and not fn.constructing:
            what = f"{verb} field '{fld}' after construction"
        else:
            return
        if fld not in seen:
            seen.add(fld)
            out.append((fld, line, what))

    stack = list(fn.body)
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        line = node.start_point[0] + 1
        if node.type in grammar.assignments:
            for target in _write_targets(node):
                add(target, line, "writes")
        elif node.type == grammar.call:
            callee = node.named_children[0] if node.named_children else None
            name = _text(callee, fn.source)
            if callee is not None and grammar.mutating(name):
                args = grammar.arguments(node)
                if args:
                    add(args[0], line, f"changes ({name})")
    return sorted(out, key=lambda r: r[1])


def body_findings(
    functions: list[OwnedFunction],
    grammar: Grammar,
    project: Project,
    targets: dict[str, "StatelessSpec"],
) -> list[Finding]:
    """The body findings of every target type, its own functions and those of
    its project base types (prefixed with the base's name)."""
    from code_constraints.enforce.stateless import project_bases

    by_qn = {c.qualified_name: c for c in project.iter_classes()}
    by_short: dict[str, list] = {}
    for c in by_qn.values():
        by_short.setdefault(c.name, []).append(c)
    by_owner: dict[str, list[OwnedFunction]] = {}
    for fn in functions:
        by_owner.setdefault(fn.owner_qn, []).append(fn)

    out: list[Finding] = []
    for qn, spec in targets.items():
        cls = by_qn.get(qn)
        if cls is None:
            continue
        owners = [cls, *project_bases(cls, by_short)]
        class_names = {o.name for o in owners}
        seen: set[str] = set()
        for owner in owners:
            prefix = "" if owner is cls else f"{owner.name}."
            for fn in by_owner.get(owner.qualified_name, []):
                if fn.name in seen:
                    continue
                seen.add(fn.name)
                for fld, line, what in function_state(fn, grammar, class_names):
                    out.append(
                        Finding(
                            rule="stateless",
                            qualified_name=qn,
                            message=f"'{qn}' is {spec.label()} but '{prefix}{fn.name}' {what}.",
                            file=fn.file,
                            line=line,
                            detail=f"{prefix}{fn.name}.{fld}",
                        )
                    )
    return out
