"""Receiver and type resolution over cdec's own class model (spec 8.4, tier 1).

Tier 0 resolves by name: `self.method()`, import maps, a capitalised callee.
Tier 1 uses the `Project` the parsers already build as the type environment:
`self.repo.save(order)` resolves to `OrderRepo.save` because the class model
says `repo: OrderRepo`. Tier 2 (a compiler) is an optional backend and is not
required by anything here.

Everything in this module is language-neutral: the walkers ask it questions in
terms of class qualified names, attribute names and method names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from code_constraints.core.associations import resolve_association
from code_constraints.core.model import Class, Project

_ABSTRACT_KINDS = ("interface", "abstract")


@dataclass(frozen=True)
class TypeInfo:
    """What a type annotation says, in project terms.

    `qn` is the project class the value *is*; `element` the project class of
    its elements when it is a collection; `text` the annotation as written.
    """

    text: str = ""
    qn: str = ""
    element: str = ""

    @property
    def known(self) -> bool:
        return bool(self.qn or self.text)


UNKNOWN = TypeInfo()

#: A field initialiser that is a function: `() => ...`, `async (x) => ...`,
#: `x => ...`, `<T>(x: T) => ...`, `function () {...}`.
_FUNCTION_VALUE = re.compile(
    r"^\s*(?:async\s+)?(?:function\b|<[^>]*>\s*\(|\([^)]*\)\s*(?::[^=]+)?=>|[\w$]+\s*=>)")


_VALUE_TYPES = frozenset({
    "int", "long", "short", "byte", "sbyte", "uint", "ulong", "ushort", "float", "double",
    "decimal", "bool", "char", "string", "String", "Int32", "Int64", "Single", "Double",
    "Boolean", "str", "bytes", "complex", "Decimal", "number", "boolean", "bigint",
})


@dataclass
class TypeEnv:
    project: Project
    classes: dict[str, Class] = field(default_factory=dict)
    by_short: dict[str, list[str]] = field(default_factory=dict)
    parents: dict[str, list[str]] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    #: Module-level functions, `pkg.module.func` -> return type text. Filled by
    #: the walkers, which see module functions the class model does not hold.
    functions: dict[str, str] = field(default_factory=dict)
    #: class qn -> field -> type text, for fields the class model has no type
    #: for: `self.repo = repo` where `repo: Repo` is a constructor parameter.
    #: Filled by the walkers.
    field_hints: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def build(cls, project: Project) -> TypeEnv:
        env = cls(project=project)
        for c in project.iter_classes():
            env.classes[c.qualified_name] = c
            env.by_short.setdefault(c.name, []).append(c.qualified_name)
        for qn, c in env.classes.items():
            for base in c.bases:
                parent = env.resolve_class_name(base, near=qn)
                if parent and parent != qn:
                    env.parents.setdefault(qn, []).append(parent)
                    env.children.setdefault(parent, []).append(qn)
        return env

    # ------------------------------------------------------------ classes

    def resolve_class_name(self, name: str, near: str = "") -> str:
        """A class name as written (`Receipt`, `orders.Receipt`, `Repo<T>`) to a
        project class qualified name, or "". Same package first, then a
        project-wide unique short name (never a guess between two)."""
        text = name.strip().strip("'\"")
        if not text:
            return ""
        text = text.split("<", 1)[0].split("[", 1)[0].strip()
        if text in self.classes:
            return text
        short = text.rsplit(".", 1)[-1]
        candidates = self.by_short.get(short, [])
        if not candidates:
            return ""
        if len(candidates) == 1:
            return candidates[0]
        pkg = near.rsplit(".", 1)[0] if near else ""
        same = [c for c in candidates if c.rsplit(".", 1)[0] == pkg]
        if len(same) == 1:
            return same[0]
        suffix = [c for c in candidates if c.endswith("." + text)]
        return suffix[0] if len(suffix) == 1 else ""

    def type_info(self, text: str, near: str = "") -> TypeInfo:
        """Interpret an annotation: `Repo`, `Optional[Repo]`, `list[Item]`, `Item[]`."""
        if not text:
            return UNKNOWN
        qn, mult = resolve_association(text, self.project)
        if qn and mult == "*":
            return TypeInfo(text=text, qn="", element=qn)
        if qn:
            return TypeInfo(text=text, qn=qn)
        direct = self.resolve_class_name(text, near)
        if direct and "[" not in text and "<" not in text:
            return TypeInfo(text=text, qn=direct)
        return TypeInfo(text=text)

    def is_abstract(self, qn: str) -> bool:
        c = self.classes.get(qn)
        return bool(c and c.kind in _ABSTRACT_KINDS)

    def mro(self, qn: str) -> list[str]:
        """The class and its project ancestors, nearest first (depth-first, de-duplicated)."""
        out: list[str] = []
        stack = [qn]
        while stack:
            cur = stack.pop(0)
            if cur in out or cur not in self.classes:
                continue
            out.append(cur)
            stack.extend(self.parents.get(cur, []))
        return out

    def descendants(self, qn: str) -> list[str]:
        out: list[str] = []
        stack = list(self.children.get(qn, []))
        while stack:
            cur = stack.pop(0)
            if cur in out:
                continue
            out.append(cur)
            stack.extend(self.children.get(cur, []))
        return out

    def is_value_type(self, text: str, near: str = "") -> bool:
        """A type whose values are copied, never shared: primitives, strings
        (immutable), C# structs and enums. Mutating or keeping one is never an
        effect on someone else's state."""
        head = text.strip().rstrip("?").split("<", 1)[0].strip()
        if head in _VALUE_TYPES:
            return True
        qn = self.resolve_class_name(head, near=near)
        return bool(qn) and self.classes[qn].kind in ("struct", "enum")

    def is_subclass(self, qn: str, ancestor: str) -> bool:
        return ancestor in self.mro(qn)

    # ------------------------------------------------------------ members

    def attribute_type(self, class_qn: str, attr: str) -> TypeInfo:
        for qn in self.mro(class_qn):
            for a in self.classes[qn].attributes:
                if a.name == attr and a.type:
                    return self.type_info(a.type, near=qn)
            hint = self.field_hints.get(qn, {}).get(attr)
            if hint:
                return self.type_info(hint, near=qn)
        return UNKNOWN

    def has_attribute(self, class_qn: str, attr: str) -> bool:
        return any(
            a.name == attr for qn in self.mro(class_qn) for a in self.classes[qn].attributes
        )

    def defines(self, class_qn: str, method: str) -> bool:
        c = self.classes.get(class_qn)
        if c is None:
            return False
        if any(op.name == method for op in c.operations):
            return True
        # A TypeScript field holding a function (`onClick = () => {...}`) is a method.
        return any(a.name == method and _FUNCTION_VALUE.match(a.default or "")
                   for a in c.attributes)

    def method_owner(self, class_qn: str, method: str) -> str:
        """The class in `class_qn`'s MRO that defines `method`, or ""."""
        for qn in self.mro(class_qn):
            if self.defines(qn, method):
                return qn
        return ""

    def is_abstract_method(self, class_qn: str, method: str) -> bool:
        c = self.classes.get(class_qn)
        if c is None:
            return False
        return any(op.name == method and op.is_abstract for op in c.operations) or (
            c.kind == "interface"
        )

    def dispatch(self, class_qn: str, method: str) -> tuple[list[str], bool]:
        """Every owned function a call `x.method()` with `x: class_qn` may reach
        (class-hierarchy analysis, spec 13.1), and whether the call is open to
        implementations outside the project.

        Returns function qualified names (`Class.method`)."""
        targets: list[str] = []
        owner = self.method_owner(class_qn, method)
        if owner and not self.is_abstract_method(owner, method):
            targets.append(f"{owner}.{method}")
        for sub in self.descendants(class_qn):
            if self.defines(sub, method) and not self.is_abstract_method(sub, method):
                fq = f"{sub}.{method}"
                if fq not in targets:
                    targets.append(fq)
        open_world = not targets or (
            self.is_abstract(class_qn) and not self.descendants(class_qn)
        )
        return targets, open_world

    def return_type(self, function_qn: str) -> TypeInfo:
        if function_qn in self.functions:
            near = function_qn.rsplit(".", 1)[0]
            return self.type_info(self.functions[function_qn], near=near)
        cls_qn, _, name = function_qn.rpartition(".")
        c = self.classes.get(cls_qn)
        if c is None:
            return UNKNOWN
        for op in c.operations:
            if op.name == name:
                return self.type_info(op.return_type, near=cls_qn)
        return UNKNOWN

    def operation_params(self, function_qn: str) -> list[str]:
        cls_qn, _, name = function_qn.rpartition(".")
        c = self.classes.get(cls_qn)
        if c is None:
            return []
        for op in c.operations:
            if op.name == name:
                return [p.name for p in op.parameters]
        return []

    def path_types(self, root_type: str, path: str) -> list[tuple[str, str]]:
        """Walk an attribute path from a project class: `Order`, `cart.items` ->
        [(Order, cart), (Cart, items)]. Stops where a type is unknown."""
        out: list[tuple[str, str]] = []
        cur = root_type
        for raw in path.split(".") if path else []:
            seg = raw.split("[", 1)[0]
            if not seg or not cur or cur not in self.classes:
                break
            out.append((cur, seg))
            info = self.attribute_type(cur, seg)
            # `items[]` steps into an element; `cart` stays on the value itself.
            cur = (info.element or info.qn) if raw.endswith("]") else info.qn
        return out
