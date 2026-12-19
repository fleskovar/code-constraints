"""Effect facts for C#, resolution tiers 0 and 1 (spec 8.4, 10).

A tree-sitter walk with cdec's class model as the type environment: field,
property and parameter types come from the model, so `_repo.Save(order)`
resolves to `OrderRepo.Save` because the model says `_repo: IOrderRepo` and the
project has one implementation. A Roslyn backend (tier 2) would replace the
guesses below with symbols; nothing here requires it.

Function qualified names follow the class model: `Ns.Class.Method`, and a
constructor is the operation named after its class (`Ns.Till.Till`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_c_sharp
from tree_sitter import Language, Node, Parser

from code_constraints.core.model import Project
from code_constraints.core.sources import SourceTree
from code_constraints.csharp.conformance import _iter_classes, _text, _type_name, is_member_init
from code_constraints.csharp.rules_extract import extract_rules, using_has_shim
from code_constraints.effects.effects_file import (
    EffectsConfig,
    LibraryRule,
    render_target,
    sql_kind,
)
from code_constraints.effects.model import (
    FRESH_REF,
    NONE_REF,
    CallSite,
    Construction,
    DirectEffect,
    EscapeFact,
    FunctionFacts,
    Loc,
    Ref,
    StateRead,
    Unresolved,
)
from code_constraints.effects.resolve import UNKNOWN, TypeEnv, TypeInfo

WALKER_VERSION = "cs-effects/1"

_LANG = Language(tree_sitter_c_sharp.language())
_PARSER = Parser(_LANG)
_SKIP_DIR_NAMES = {"bin", "obj", ".git", "packages", "TestResults"}

MUTATING = frozenset({
    "Add", "AddRange", "Insert", "InsertRange", "Remove", "RemoveAt", "RemoveAll",
    "RemoveRange", "Clear", "Push", "Pop", "Enqueue", "Dequeue", "TryAdd",
    "TryRemove", "TryDequeue", "TryPop", "Sort", "Reverse", "AddFirst", "AddLast",
    "RemoveFirst", "RemoveLast", "UnionWith", "IntersectWith", "ExceptWith",
    "SymmetricExceptWith", "AddOrUpdate", "GetOrAdd", "TrimExcess", "EnsureCapacity",
    "Append", "AppendLine", "Fill",
})
PURE_METHODS = frozenset({
    "ToString", "Equals", "GetHashCode", "CompareTo", "Contains", "ContainsKey",
    "ContainsValue", "TryGetValue", "IndexOf", "LastIndexOf", "Select", "SelectMany",
    "Where", "Any", "All", "Count", "LongCount", "First", "FirstOrDefault", "Last",
    "LastOrDefault", "Single", "SingleOrDefault", "OrderBy", "OrderByDescending",
    "ThenBy", "ThenByDescending", "GroupBy", "ToList", "ToArray", "ToDictionary",
    "ToHashSet", "ToLookup", "Sum", "Min", "Max", "Average", "Aggregate", "Skip",
    "Take", "SkipWhile", "TakeWhile", "Distinct", "Concat", "Zip", "Cast", "OfType",
    "AsEnumerable", "AsReadOnly", "Substring", "Trim", "TrimStart", "TrimEnd",
    "ToUpper", "ToLower", "ToUpperInvariant", "ToLowerInvariant", "StartsWith",
    "EndsWith", "Split", "Replace", "PadLeft", "PadRight", "GetValueOrDefault",
    "GetType", "HasFlag", "Exists", "Find", "FindAll", "FindIndex", "TrueForAll",
    "SequenceEqual", "Reverse", "Except", "Intersect", "Union", "DefaultIfEmpty",
    "ElementAt", "ElementAtOrDefault", "Deconstruct", "CopyTo", "IsSubsetOf",
    "IsSupersetOf", "Overlaps",
})
_BUILTIN_TYPES = frozenset({
    "string", "String", "int", "long", "short", "byte", "bool", "double", "float",
    "decimal", "char", "object", "uint", "ulong", "ushort", "sbyte", "List", "Dictionary",
    "HashSet", "Queue", "Stack", "IList", "ICollection", "IEnumerable",
    "IReadOnlyList", "IReadOnlyCollection", "IDictionary", "IReadOnlyDictionary",
    "ISet", "Span", "ReadOnlySpan", "StringBuilder", "ConcurrentDictionary",
    "ConcurrentQueue", "ConcurrentBag", "LinkedList", "SortedList", "SortedDictionary",
    "SortedSet", "Array", "Guid", "DateTime", "TimeSpan", "Vector2", "Vector3",
})
_DEFERRED = {"lambda_expression", "anonymous_method_expression", "local_function_statement"}
_LITERALS = {
    "string_literal", "verbatim_string_literal", "raw_string_literal",
    "interpolated_string_expression", "integer_literal", "real_literal",
    "boolean_literal", "null_literal", "character_literal",
}


@dataclass
class _File:
    rel: str
    source: bytes
    usings: list[str]
    shim: bool


def collect_facts(
    root: Path | SourceTree, project: Project, env: TypeEnv, lib: EffectsConfig
) -> tuple[dict[str, FunctionFacts], list[Unresolved]]:
    facts: dict[str, FunctionFacts] = {}
    unresolved: list[Unresolved] = []
    for cs_file, rel, module in SourceTree.of(root).files(".cs"):
        if any(part in _SKIP_DIR_NAMES for part in module.parts):
            continue
        try:
            source = cs_file.read_bytes()
        except OSError:
            continue
        tree = _PARSER.parse(source)
        f = _File(rel.as_posix(), source, _usings(tree.root_node, source),
                  using_has_shim(tree.root_node, source))
        for cls_node, cls_qn, _short in _iter_classes(tree.root_node, source):
            body = cls_node.child_by_field_name("body")
            if body is None:
                continue
            fields = _field_types(body, source)
            for member in body.named_children:
                if member.type not in ("method_declaration", "constructor_declaration"):
                    continue
                w = _Walker(f, env, lib, member, cls_qn, fields)
                ff = w.run()
                facts.setdefault(ff.qn, ff)
                unresolved.extend(w.unresolved)
    return facts, unresolved


def _usings(root: Node, source: bytes) -> list[str]:
    out: list[str] = []
    stack = [root]
    while stack:
        n = stack.pop()
        if n.type == "using_directive":
            for c in n.named_children:
                if c.type in ("qualified_name", "identifier"):
                    out.append(_text(c, source))
        elif n.type in ("namespace_declaration", "file_scoped_namespace_declaration"):
            name = n.child_by_field_name("name")
            if name is not None:
                ns = _text(name, source)
                parts = ns.split(".")
                out.extend(".".join(parts[: i + 1]) for i in range(len(parts)))
            stack.extend(n.children)
        elif n.type in ("compilation_unit", "declaration_list"):
            stack.extend(n.children)
    return out


def _field_types(body: Node, source: bytes) -> dict[str, str]:
    out: dict[str, str] = {}
    for member in body.named_children:
        if member.type == "field_declaration":
            decl = next((c for c in member.named_children if c.type == "variable_declaration"), None)
            if decl is None:
                continue
            t = decl.child_by_field_name("type")
            for d in decl.named_children:
                if d.type == "variable_declarator":
                    nn = d.child_by_field_name("name")
                    if nn is not None:
                        out[_text(nn, source)] = _text(t, source) if t else ""
        elif member.type in ("property_declaration", "event_field_declaration"):
            nn = member.child_by_field_name("name")
            t = member.child_by_field_name("type")
            if nn is not None:
                out[_text(nn, source)] = _text(t, source) if t else ""
    return out


@dataclass
class _Local:
    ref: Ref
    type: TypeInfo = UNKNOWN


@dataclass
class _Res:
    targets: list[str] = field(default_factory=list)
    receiver: Ref | None = None
    constructs: str = ""
    external_ctor: str = ""
    rule: LibraryRule | None = None
    pure: bool = False
    ignore: bool = False
    mutates_receiver: bool = False
    open_world: bool = False
    resolution: int = 0
    #: the library rule that classified the call, structural ones included
    #: (`async`, `guard`, `step`): read by the ESD, never by the summaries
    matched: LibraryRule | None = None


class _Walker:
    def __init__(
        self, f: _File, env: TypeEnv, lib: EffectsConfig, node: Node, owner: str,
        fields: dict[str, str],
    ) -> None:
        self.f, self.env, self.lib, self.node, self.owner = f, env, lib, node, owner
        self.fields = fields
        self.src = f.source
        name_node = node.child_by_field_name("name")
        self.name = self.t(name_node) if name_node is not None else owner.rsplit(".", 1)[-1]
        self.qn = f"{owner}.{self.name}"
        mods = {self.t(c) for c in node.children if c.type == "modifier"}
        self.is_static = "static" in mods
        rules = extract_rules(node, self.src, f.shim)
        returns = node.child_by_field_name("returns") or node.child_by_field_name("type")
        self.unresolved: list[Unresolved] = []
        self.facts = FunctionFacts(
            qn=self.qn, name=self.name, owner=owner, file=f.rel,
            line=node.start_point[0] + 1, language="csharp",
            returns_type=self.t(returns) if returns is not None else "",
            is_static=self.is_static,
            is_constructor=node.type == "constructor_declaration",
            flavor=self._flavor(mods, returns),
            tags={r.name: dict(r.kwargs) for r in rules},
            tag_args={r.name: list(r.args) for r in rules},
        )
        self.locals: dict[str, _Local] = {}
        params = node.child_by_field_name("parameters")
        if params is not None:
            for p in params.named_children:
                if p.type != "parameter":
                    continue
                pn, pt = p.child_by_field_name("name"), p.child_by_field_name("type")
                pname, ptype = self.t(pn), self.t(pt) if pt is not None else ""
                self.facts.params.append((pname, ptype))
                info = env.type_info(ptype, near=owner)
                self.locals[pname] = _Local(Ref(f"param:{pname}", "", info.qn or ptype, 1), info)

    # ------------------------------------------------------------ helpers

    def t(self, node: Node | None) -> str:
        if node is None:
            return ""
        return self.src[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

    def line(self, node: Node) -> int:
        return node.start_point[0] + 1

    def loc(self, node: Node) -> Loc:
        return Loc(self.f.rel, self.line(node))

    def short(self, node: Node) -> str:
        text = " ".join(self.t(node).split())
        return text if len(text) <= 80 else text[:77] + "..."

    def _flavor(self, mods: set[str], returns: Node | None) -> str:
        has_yield = any(n.type == "yield_statement" for n in self._own_nodes(self.node))
        if has_yield:
            return "async_generator" if "async" in mods else "generator"
        return "async" if "async" in mods else "sync"

    def _own_nodes(self, root: Node):  # type: ignore[no-untyped-def]
        stack = list(root.children)
        while stack:
            n = stack.pop()
            if n.type in _DEFERRED:
                continue
            yield n
            stack.extend(n.children)

    # ------------------------------------------------------------ driving

    def run(self) -> FunctionFacts:
        body = self.node.child_by_field_name("body")
        for child in self.node.children:
            if child.type == "arrow_expression_clause":
                for c in child.named_children:
                    ref = self.expr(c)
                    self.facts.returns.append(ref)
        if body is not None and body.type != "arrow_expression_clause":
            self.stmt(body)
        # A constructor initializer `: base(x)` runs before the body.
        return self.facts

    # ------------------------------------------------------------ statements

    def stmt(self, n: Node) -> None:
        ty = n.type
        if ty in _DEFERRED:
            self.deferred(n)
            return
        if ty == "local_declaration_statement":
            decl = next((c for c in n.named_children if c.type == "variable_declaration"), None)
            if decl is not None:
                self.declare(decl)
            return
        if ty == "foreach_statement":
            right = n.child_by_field_name("right")
            it = self.expr(right) if right is not None else NONE_REF
            left = n.child_by_field_name("left")
            tnode = n.child_by_field_name("type")
            info = self.type_of(right) if right is not None else UNKNOWN
            declared = self.t(tnode) if tnode is not None else ""
            elem = (
                self.env.type_info(declared, near=self.owner)
                if declared and declared != "var"
                else (TypeInfo(qn=info.element) if info.element else UNKNOWN)
            )
            if left is not None and left.type == "identifier":
                ref = (
                    Ref(it.root, _index(it.path), it.type, it.resolution)
                    if it.is_trackable
                    else (Ref("obj", "", elem.qn) if elem.qn else NONE_REF)
                )
                self.locals[self.t(left)] = _Local(ref, elem)
            body = n.child_by_field_name("body")
            if body is not None:
                self.stmt(body)
            return
        if ty == "return_statement":
            for c in n.named_children:
                ref = self.expr(c)
                self.facts.returns.append(ref)
                self.escape_if_owner(ref, "returned", "caller", n)
            return
        if ty == "yield_statement":
            for c in n.named_children:
                ref = self.expr(c)
                self.escape_if_owner(ref, "returned", "consumer", n)
            return
        if ty == "expression_statement":
            for c in n.named_children:
                self.expr(c)
            return
        for c in n.named_children:
            if c.type.endswith("_statement") or c.type in ("block", "switch_section",
                                                           "catch_clause", "finally_clause",
                                                           "switch_body", "else_clause"):
                self.stmt(c)
            elif c.type == "variable_declaration":
                self.declare(c)
            elif c.type in _DEFERRED:
                self.deferred(c)
            else:
                self.expr(c)

    def declare(self, decl: Node) -> None:
        tnode = decl.child_by_field_name("type")
        declared = self.t(tnode) if tnode is not None else ""
        for d in decl.named_children:
            if d.type != "variable_declarator":
                continue
            name = self.t(d.child_by_field_name("name"))
            value = next(
                (c for c in d.named_children if c != d.child_by_field_name("name")
                 and c.type not in ("bracketed_argument_list",)), None
            )
            if value is not None and value.type == "equals_value_clause":
                value = value.named_children[0] if value.named_children else None
            ref = self.expr(value) if value is not None else NONE_REF
            info = (
                self.env.type_info(declared, near=self.owner)
                if declared and declared != "var"
                else self.type_of(value)
            )
            if not ref.is_trackable and not ref.is_fresh:
                ref = Ref("obj", "", info.qn or info.text) if info.known else NONE_REF
            if self.env.is_value_type(info.qn or info.text or declared, near=self.owner):
                ref = NONE_REF  # a copy: changing it changes nobody else's state
            if ref.is_fresh and not ref.type and info.known:
                ref = Ref("fresh", "", info.qn or info.text)
            self.locals[name] = _Local(ref, info)

    def deferred(self, n: Node) -> None:
        captures = any(
            c.type == "this" or (c.type == "identifier" and self.t(c) in self.fields
                                 and self.t(c) not in self.locals)
            for c in _walk(n)
        )
        if captures and not self.is_static:
            self.facts.escapes.append(
                EscapeFact("captured", "self", "closure", self.line(n), self.short(n))
            )

    # ------------------------------------------------------------ expressions

    def expr(self, n: Node | None, store: bool = False) -> Ref:
        if n is None:
            return NONE_REF
        ty = n.type
        if ty in _DEFERRED:
            self.deferred(n)
            return NONE_REF
        if ty == "invocation_expression":
            return self.call(n)
        if ty in ("object_creation_expression", "implicit_object_creation_expression"):
            return self.construct(n)
        if ty == "array_creation_expression":
            for c in n.named_children:
                self.expr(c)
            name = _type_name(n.child_by_field_name("type"), self.src)
            if name:
                self.facts.constructions.append(Construction(name, "", self.line(n), False))
            return FRESH_REF
        if ty in ("await_expression", "parenthesized_expression", "checked_expression",
                  "ref_expression"):
            ref = NONE_REF
            for c in n.named_children:
                ref = self.expr(c)
            return ref
        if ty == "cast_expression":
            return self.expr(n.child_by_field_name("value"))
        if ty == "assignment_expression":
            return self.assign(n)
        if ty in ("postfix_unary_expression", "prefix_unary_expression"):
            op = next((self.t(c) for c in n.children if not c.is_named), "")
            operand = n.named_children[0] if n.named_children else None
            if op in ("++", "--") and operand is not None:
                self.expr(operand, store=True)
                self.mutate(operand, n)
                return NONE_REF
            return self.expr(operand)
        if ty in ("member_access_expression", "element_access_expression",
                  "conditional_access_expression", "identifier", "this"):
            for c in n.named_children:
                if c.type in ("bracketed_argument_list", "argument_list"):
                    for a in c.named_children:
                        self.expr(a)
                elif c.type in ("member_access_expression", "element_access_expression",
                                "invocation_expression", "conditional_access_expression",
                                "parenthesized_expression", "object_creation_expression",
                                "await_expression"):
                    self.expr(c)
            ref = self.ref_of(n)
            if not store and ref.root == "self" and ref.path:
                self.facts.reads.append(StateRead("self", ref.path, self.owner, self.line(n)))
            if not store and ty == "member_access_expression" and not ref.is_trackable:
                self.static_property(n)
            return ref
        if ty in ("initializer_expression", "collection_expression",
                  "anonymous_object_creation_expression", "tuple_expression"):
            for c in n.named_children:
                self.expr(c)
            return FRESH_REF
        if ty == "declaration_expression":
            nn = n.child_by_field_name("name")
            if nn is not None:
                tn = n.child_by_field_name("type")
                info = self.env.type_info(self.t(tn), near=self.owner) if tn is not None else UNKNOWN
                self.locals[self.t(nn)] = _Local(
                    Ref("obj", "", info.qn or info.text) if info.known else NONE_REF, info
                )
            return NONE_REF
        if ty == "argument":
            kids = n.named_children
            if not kids:
                return self.ref_of(n)  # `this` as an argument
            return self.expr(kids[-1])
        if ty in _LITERALS:
            return NONE_REF
        for c in n.named_children:
            if c.type in _DEFERRED:
                self.deferred(c)
            else:
                self.expr(c)
        return NONE_REF

    def ref_of(self, n: Node) -> Ref:
        ty = n.type
        if ty == "this":
            return Ref("self", "", self.owner) if not self.is_static else NONE_REF
        if ty == "argument" and not n.named_children:
            if self.t(n).strip() == "this":
                return Ref("self", "", self.owner)
            return NONE_REF
        if ty == "identifier":
            name = self.t(n)
            if name in self.locals:
                return self.locals[name].ref
            if name in self.fields or self.env.has_attribute(self.owner, name):
                if self.is_static or self._is_static_field(name):
                    return Ref(f"static:{self.owner}", name, self.owner)
                return Ref("self", name, self.owner)
            cls_qn = self.env.resolve_class_name(name, near=self.owner)
            if cls_qn and name[:1].isupper():
                return Ref(f"static:{cls_qn}", "", cls_qn)
            return NONE_REF
        if ty == "member_access_expression":
            obj = n.child_by_field_name("expression")
            name = self.t(n.child_by_field_name("name"))
            if obj is None or obj.type == "this" or self.t(obj) == "this" or obj.type == "base":
                base = Ref("self", "", self.owner)
            else:
                base = self.ref_of(obj)
            return base.child(name) if base.is_trackable else NONE_REF
        if ty == "element_access_expression":
            obj = n.child_by_field_name("expression")
            base = self.ref_of(obj) if obj is not None else NONE_REF
            return Ref(base.root, _index(base.path), base.type, base.resolution) if (
                base.is_trackable) else NONE_REF
        if ty == "parenthesized_expression" and n.named_children:
            return self.ref_of(n.named_children[0])
        if ty == "conditional_access_expression":
            cond = n.child_by_field_name("condition")
            base = self.ref_of(cond) if cond is not None else NONE_REF
            binding = next((c for c in n.named_children if c.type == "member_binding_expression"), None)
            if binding is not None and base.is_trackable:
                return base.child(self.t(binding.child_by_field_name("name")))
            return NONE_REF
        return NONE_REF

    def _is_static_field(self, name: str) -> bool:
        c = self.env.classes.get(self.owner)
        return bool(c and any(a.name == name and a.is_static for a in c.attributes))

    def type_of(self, n: Node | None) -> TypeInfo:
        if n is None:
            return UNKNOWN
        ty = n.type
        if ty in ("await_expression", "parenthesized_expression") and n.named_children:
            return self.type_of(n.named_children[-1])
        if ty == "object_creation_expression":
            tn = n.child_by_field_name("type")
            text = self.t(tn) if tn is not None else ""
            return self.env.type_info(text, near=self.owner) if text else UNKNOWN
        if ty == "identifier" and self.t(n) in self.locals:
            local = self.locals[self.t(n)]
            if local.type.known:
                return local.type
        if ty in ("identifier", "member_access_expression", "element_access_expression", "this"):
            return self.type_at(self.ref_of(n))
        if ty == "invocation_expression":
            res = self.resolve(n)
            for target in res.targets:
                info = self.env.return_type(target)
                if info.known:
                    return _unwrap_task(self.env, info, self.owner)
        return UNKNOWN

    def type_at(self, ref: Ref) -> TypeInfo:
        if ref.root == "self":
            cur = TypeInfo(text=self.owner, qn=self.owner)
        elif ref.root.startswith("static:"):
            q = ref.root[len("static:"):]
            cur = TypeInfo(text=q, qn=q)
            if not ref.path:
                return TypeInfo(text=q, qn="")
        elif ref.type:
            cur = TypeInfo(text=ref.type, qn=ref.type) if ref.type in self.env.classes else (
                self.env.type_info(ref.type, near=self.owner)
            )
        else:
            return UNKNOWN
        for raw in ref.path.split(".") if ref.path else []:
            seg = raw.split("[", 1)[0]
            if seg:
                if not cur.qn:
                    cur = self._library_member_type(cur, seg)
                    if not cur.known:
                        return UNKNOWN
                    continue
                info = self.env.attribute_type(cur.qn, seg)
                if not info.known and cur.qn == self.owner and seg in self.fields:
                    info = self.env.type_info(self.fields[seg], near=self.owner)
                cur = info
            if raw.endswith("]"):
                cur = TypeInfo(qn=cur.element) if cur.element else UNKNOWN
        return cur

    # ------------------------------------------------------------ assignment

    def assign(self, n: Node) -> Ref:
        left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
        op = next((self.t(c) for c in n.children if not c.is_named), "=")
        value = self.expr(right)
        if left is None:
            return value
        if is_member_init(n):
            if left.type == "element_binding_expression":
                self.expr(left)  # `[key] = value` reads the key
            return value
        if left.type == "identifier" and self.t(left) in self.locals:
            if op == "=":
                info = self.type_of(right)
                self.locals[self.t(left)] = _Local(value if value.is_trackable or value.is_fresh
                                                   else (Ref("obj", "", info.qn or info.text)
                                                         if info.known else NONE_REF), info)
            return value
        if left.type in ("tuple_expression", "declaration_expression"):
            self.expr(left)
            return value
        self.expr(left, store=True)
        target = self.mutate(left, n)
        if target is not None and op == "=":
            self.retain_if_escaping(value, _describe(target), n)
        return value

    def mutate(self, target_node: Node, at: Node) -> Ref | None:
        ref = self.ref_of(target_node)
        if not ref.is_trackable:
            return None
        if ref.root.startswith("param:") and not ref.path:
            return None
        self.direct("M", ref, at)
        return ref

    # ------------------------------------------------------------ calls

    def construct(self, n: Node) -> Ref:
        tn = n.child_by_field_name("type")
        args_node = n.child_by_field_name("arguments")
        args = self.arguments(args_node)
        for c in n.named_children:
            if c.type == "initializer_expression":
                self.expr(c)
        if tn is not None:
            type_text, short = self.t(tn), _type_name(tn, self.src)
        else:
            # Target-typed `new(...)`: the type is the one the context expects.
            type_text = self._target_type(n)
            short = _strip_generic(type_text).rsplit(".", 1)[-1]
        if not type_text:
            return FRESH_REF
        rule = self.lib.match(*self._type_candidates(type_text))
        if rule is not None and rule.flag("ignore"):
            return FRESH_REF
        cls_qn = self.env.resolve_class_name(type_text, near=self.owner)
        if cls_qn:
            self.facts.constructions.append(Construction(short, cls_qn, self.line(n), True))
            ctor = f"{cls_qn}.{cls_qn.rsplit('.', 1)[-1]}"
            targets = [ctor] if self.env.defines(cls_qn, cls_qn.rsplit(".", 1)[-1]) else []
            self.facts.calls.append(CallSite(
                line=self.line(n), text=f"new {type_text}()", targets=targets,
                receiver=FRESH_REF, args=args, constructs=cls_qn, resolution=1,
            ))
            for a in args:
                self.escape_if_owner(a, "argument", f"new {type_text}", n)
            return Ref("fresh", "", cls_qn)
        self.facts.constructions.append(Construction(short, "", self.line(n), False))
        if rule is not None and rule.effects:
            self.apply_rule(rule, n, NONE_REF, args_node, args, f"new {type_text}()")
        return Ref("fresh", "", type_text)

    def _target_type(self, n: Node) -> str:
        """The type a target-typed `new(...)` builds: the declared type of the
        variable, field or property it initialises, the type of the place it is
        assigned to, or the enclosing method's return type."""
        p = n.parent
        while p is not None and p.type in ("equals_value_clause", "parenthesized_expression"):
            p = p.parent
        if p is None:
            return ""
        if p.type == "variable_declarator" and p.parent is not None:
            tn = p.parent.child_by_field_name("type")
            text = self.t(tn) if tn is not None else ""
            return "" if text == "var" else text
        if p.type == "property_declaration":
            tn = p.child_by_field_name("type")
            return self.t(tn) if tn is not None else ""
        if p.type == "assignment_expression":
            return self.type_of(p.child_by_field_name("left")).text
        if p.type in ("return_statement", "arrow_expression_clause"):
            text = (self.facts.returns_type or "").strip()
            for wrapper in ("Task<", "ValueTask<"):
                if text.startswith(wrapper) and text.endswith(">"):
                    text = text[len(wrapper):-1]
            return text
        return ""

    def arguments(self, args_node: Node | None) -> list[Ref]:
        if args_node is None:
            return []
        return [self.expr(a) for a in args_node.named_children if a.type == "argument"]

    def call(self, n: Node) -> Ref:
        func = n.child_by_field_name("function")
        args_node = n.child_by_field_name("arguments")
        res = self.resolve(n)
        recv = NONE_REF
        if func is not None and func.type in ("member_access_expression",
                                              "conditional_access_expression"):
            obj = func.child_by_field_name("expression") or func.child_by_field_name("condition")
            if obj is not None:
                recv = self.expr(obj) if obj.type != "this" else Ref("self", "", self.owner)
        args = self.arguments(args_node)
        text = f"{self.short(func) if func is not None else '?'}()"

        if res.ignore or res.pure:
            return NONE_REF
        if res.rule is not None:
            self.apply_rule(res.rule, n, recv, args_node, args, text)
            return Ref("obj", "", res.rule.lane) if res.rule.flag("creates") else NONE_REF
        if res.mutates_receiver:
            if recv.is_trackable:
                self.direct("M", recv, n, text)
                for a in args:
                    self.retain_if_escaping(a, _describe(recv), n)
            return NONE_REF
        if res.targets:
            receiver = res.receiver or recv
            cs = CallSite(line=self.line(n), text=text, targets=list(res.targets),
                          receiver=receiver, args=args, open_world=res.open_world,
                          resolution=res.resolution)
            self.facts.calls.append(cs)
            if res.open_world:
                self.unknown(receiver, n, text)
            for a in args:
                self.escape_if_owner(a, "argument", res.targets[0], n)
            info = UNKNOWN
            for t in res.targets:
                info = _unwrap_task(self.env, self.env.return_type(t), self.owner)
                if info.known:
                    break
            return Ref("obj", "", info.qn or info.text, res.resolution)
        self.unknown(recv, n, text)
        for a in args:
            self.escape_if_owner(a, "argument", text, n)
        return Ref("obj") if recv.is_trackable else NONE_REF

    def resolve(self, n: Node) -> _Res:
        func = n.child_by_field_name("function")
        if func is None:
            return _Res()
        if func.type == "generic_name":
            ident = next((c for c in func.named_children if c.type == "identifier"), None)
            return self._resolve_simple(self.t(ident)) if ident is not None else _Res()
        if func.type == "identifier":
            return self._resolve_simple(self.t(func))
        if func.type == "member_access_expression":
            obj = func.child_by_field_name("expression")
            name_node = func.child_by_field_name("name")
            name = self.t(name_node)
            if name_node is not None and name_node.type == "generic_name":
                ident = next((c for c in name_node.named_children if c.type == "identifier"), None)
                name = self.t(ident) if ident is not None else name
            return self._resolve_member(obj, name, func)
        if func.type == "conditional_access_expression":
            cond = func.child_by_field_name("condition")
            binding = next((c for c in func.named_children
                            if c.type == "member_binding_expression"), None)
            name = self.t(binding.child_by_field_name("name")) if binding is not None else ""
            return self._resolve_member(cond, name, func)
        return _Res()

    def _resolve_simple(self, name: str) -> _Res:
        if name in self.locals:
            return _Res()  # invoking a delegate value
        if name == "nameof":
            return _Res(pure=True)
        owner = self.env.method_owner(self.owner, name)
        if owner:
            targets, open_world = self.env.dispatch(self.owner, name)
            recv = NONE_REF if self.is_static else Ref("self", "", self.owner)
            return _Res(targets=targets or [f"{owner}.{name}"], receiver=recv,
                        open_world=open_world and not targets, resolution=0)
        rule = self.lib.match(name)
        if rule is not None:
            return _rule_res(rule)
        return _Res()

    def _resolve_member(self, obj: Node | None, name: str, func: Node) -> _Res:
        if obj is None:
            return _Res()
        if obj.type == "base":
            targets: list[str] = []
            for parent in self.env.parents.get(self.owner, []):
                t, _ = self.env.dispatch(parent, name)
                targets.extend(t)
            return _Res(targets=targets[:1], receiver=Ref("self", "", self.owner), resolution=1)
        if obj.type == "this" or self.t(obj) == "this":
            targets, open_world = self.env.dispatch(self.owner, name)
            return _Res(targets=targets, receiver=Ref("self", "", self.owner),
                        open_world=open_world, resolution=0)
        obj_text = self.t(obj)
        static_member = self._static_member(obj)
        # A type name: a static call (`File.WriteAllText`, `Factory.Create`).
        if static_member is None and (
            obj.type in ("identifier", "qualified_name", "predefined_type") or (
                obj.type == "member_access_expression" and self._is_type_path(obj))
        ) and not self._is_value(obj):
            cls_qn = self.env.resolve_class_name(obj_text, near=self.owner)
            rule = self.lib.match(*(f"{c}.{name}" for c in self._type_candidates(obj_text)),
                                  f"{obj_text}.{name}")
            if rule is not None:
                return _rule_res(rule)
            if cls_qn:
                targets, _ = self.env.dispatch(cls_qn, name)
                if targets:
                    return _Res(targets=targets, receiver=Ref(f"static:{cls_qn}", "", cls_qn),
                                resolution=1)
                return _Res()
            if obj_text in _BUILTIN_TYPES or obj_text[:1].islower():
                return _Res(pure=name in PURE_METHODS or obj_text in ("string", "String",
                                                                     "Math", "int"))
            return _Res()
        if static_member is not None:
            recv = static_member
            info = self.type_at(recv)
        else:
            recv = self.ref_of(obj)
            info = self.type_at(recv) if (recv.is_trackable or recv.root.startswith("static:"))                 else self.type_of(obj)
        if not info.known and obj.type == "identifier" and self.t(obj) in self.locals:
            info = self.locals[self.t(obj)].type
        candidates: list[str] = []
        if info.qn:
            candidates.append(f"{info.qn}.{name}")
        if info.text:
            candidates.extend(f"{c}.{name}" for c in self._type_candidates(info.text))
        candidates.append(f"{obj_text}.{name}")
        rule = self.lib.match(*candidates)
        if rule is not None:
            r = _rule_res(rule)
            r.resolution = 1 if info.known else 0
            return r
        if info.qn:
            targets, open_world = self.env.dispatch(info.qn, name)
            if not targets and name in PURE_METHODS:
                return _Res(pure=True)  # inherited from object: Equals, ToString, ...
            if targets or open_world:
                return _Res(targets=targets, receiver=recv, open_world=open_world, resolution=1)
        head = _strip_generic(info.text)
        if info.element or head in _BUILTIN_TYPES or info.text.endswith("]"):
            if name in MUTATING:
                return _Res(mutates_receiver=True)
            return _Res(pure=True)
        if not info.known:
            if name in MUTATING and recv.is_trackable:
                return _Res(mutates_receiver=True)
            if name in PURE_METHODS:
                return _Res(pure=True)
        return _Res()

    def _static_member(self, obj: Node) -> Ref | None:
        """`SceneManager.Instance`: a static field or property of a project
        class, read as a value (a singleton), not a type path."""
        if obj.type != "member_access_expression":
            return None
        head = obj.child_by_field_name("expression")
        name = obj.child_by_field_name("name")
        if head is None or name is None or self._is_value(head):
            return None
        cls_qn = self.env.resolve_class_name(self.t(head), near=self.owner)
        member = self.t(name)
        if not cls_qn or not self.env.has_attribute(cls_qn, member):
            return None
        return Ref(f"static:{cls_qn}", member, cls_qn, 1)

    def _is_type_path(self, node: Node) -> bool:
        text = self.t(node)
        return all(p[:1].isupper() or p[:1].islower() for p in text.split(".")) and not (
            self._is_value(node)
        )

    def _is_value(self, node: Node) -> bool:
        cur = node
        while cur.type == "member_access_expression":
            nxt = cur.child_by_field_name("expression")
            if nxt is None:
                break
            cur = nxt
        if cur.type in ("this", "base"):
            return True
        if cur.type != "identifier":
            return True
        name = self.t(cur)
        return name in self.locals or name in self.fields or self.env.has_attribute(
            self.owner, name
        )

    def static_property(self, n: Node) -> None:
        """A read of a static member that a library rule describes, such as
        `DateTime.UtcNow` (N) or `Environment.GetEnvironmentVariable` used as a
        method group. Calls are handled in `call`; this covers property reads."""
        parent = n.parent
        if parent is not None and parent.type == "invocation_expression" and                 parent.child_by_field_name("function") == n:
            return
        obj = n.child_by_field_name("expression")
        name = n.child_by_field_name("name")
        if obj is None or name is None or obj.type not in ("identifier", "member_access_expression",
                                                            "qualified_name"):
            return
        head = self.t(obj)
        if head in self.locals or head in self.fields:
            return
        member = self.t(name)
        rule = self.lib.match(*(f"{c}.{member}" for c in self._type_candidates(head)))
        if rule is None or not rule.effects:
            return
        text = f"{head}.{member}"
        for kind in rule.effects:
            if kind == "N":
                self.direct_lib("N", "ambient", "", n, text=text)
            elif kind != "M":
                self.direct_lib(kind, rule.lane or head, "", n, text=text)

    def _library_member_type(self, cur: TypeInfo, member: str) -> TypeInfo:
        """The type of `x.member` when `x` is a library type: a rule's
        `returns:` (`Renderer.material` -> `Material`)."""
        if not cur.text:
            return UNKNOWN
        rule = self.lib.match(*(f"{c}.{member}" for c in self._type_candidates(cur.text)))
        if rule is None or not rule.spec.get("returns"):
            return UNKNOWN
        return self.env.type_info(str(rule.spec["returns"]), near=self.owner)

    def _type_candidates(self, type_text: str) -> list[str]:
        base = type_text.strip()
        head = _strip_generic(base)
        out = [base, head]
        if "<" in base:
            out.append(head + "<*>")
        for ns in self.f.usings:
            out.append(f"{ns}.{head}")
            if "<" in base:
                out.append(f"{ns}.{head}<*>")
        return list(dict.fromkeys(x for x in out if x))

    # ------------------------------------------------------------ rules

    def apply_rule(
        self, rule: LibraryRule, n: Node, recv: Ref, args_node: Node | None, args: list[Ref],
        text: str,
    ) -> None:
        literals = _literals(args_node, self.src)
        target = render_target(str(rule.spec.get("target") or ""), literals)
        lane = render_target(rule.lane, literals) if rule.lane else text.split("(", 1)[0].split(".")[0]
        kinds = list(rule.effects)
        if rule.flag("sql"):
            sql = next((x for x in literals if x), "")
            kind, table = sql_kind(sql) if sql else ("?", "")
            kinds = [kind] if kind != "?" else (kinds or ["?"])
            if table:
                target = table
        if rule.flag("mutates_receiver") and recv.is_trackable:
            self.direct("M", recv, n, text)
        for kind in kinds:
            if kind == "M" and not rule.lane:
                if recv.is_trackable:
                    self.direct("M", recv, n, text)
                continue
            if kind == "N":
                self.direct_lib("N", "ambient", "", n, text)
            else:
                self.direct_lib(kind, lane, target, n, text)
        if rule.flag("publishes") or "E" in kinds:
            for a in args:
                self.escape_if_owner(a, "published", lane, n)

    # ------------------------------------------------------------ recording

    def direct(self, kind: str, ref: Ref, node: Node, text: str = "") -> None:
        lane = ref.root
        owner = ref.type
        if lane.startswith("static:") and not owner:
            owner = lane[len("static:"):]
        self.facts.direct.append(
            DirectEffect(kind, lane, ref.path, owner, ref.resolution, self.loc(node),
                         text or self.short(node))
        )

    def direct_lib(self, kind: str, lane: str, target: str, node: Node, text: str) -> None:
        self.facts.direct.append(DirectEffect(kind, lane, target, "", 0, self.loc(node), text))

    def unknown(self, recv: Ref, node: Node, text: str) -> None:
        lane = recv.root if recv.is_trackable else "?"
        self.facts.direct.append(
            DirectEffect("?", lane, recv.path if recv.is_trackable else "", recv.type, 0,
                         self.loc(node), text)
        )
        self.unresolved.append(Unresolved(self.qn, text, self.line(node)))

    def escape_if_owner(self, ref: Ref, kind: str, holder: str, node: Node) -> None:
        if ref.root == "self":
            what = "self" if not ref.path else f"self.{ref.path}"
            self.facts.escapes.append(EscapeFact(kind, what, holder, self.line(node),
                                                 self.short(node)))

    def retain_if_escaping(self, value: Ref, holder: str, node: Node) -> None:
        if value.root.startswith("param:") and not value.path:
            name = value.root[len("param:"):]
            if holder.startswith(f"param:{name}"):
                return
            if self.env.is_value_type(dict(self.facts.params).get(name, ""), near=self.owner):
                return  # a copy is not a handle
            self.facts.retains.add(name)
            self.facts.escapes.append(EscapeFact("retained", f"param:{name}", holder,
                                                 self.line(node), self.short(node)))
        elif value.root == "self" and not holder.startswith("self"):
            self.facts.retains.add("self")
            self.facts.escapes.append(EscapeFact(
                "retained", "self" if not value.path else f"self.{value.path}", holder,
                self.line(node), self.short(node)))


def _rule_res(rule: LibraryRule) -> _Res:
    res = _rule_res_inner(rule)
    res.matched = rule
    return res


def _rule_res_inner(rule: LibraryRule) -> _Res:
    if rule.flag("ignore"):
        return _Res(ignore=True)
    if rule.flag("pure") and not rule.effects:
        return _Res(pure=True)
    if rule.flag("mutates_receiver") and not rule.effects:
        return _Res(mutates_receiver=True)
    if not rule.effects and not rule.flag("sql") and not rule.flag("creates"):
        return _Res(pure=True)
    return _Res(rule=rule)


def _unwrap_task(env: TypeEnv, info: TypeInfo, near: str) -> TypeInfo:
    text = info.text.strip()
    for wrapper in ("Task<", "ValueTask<", "IAsyncEnumerable<"):
        if text.startswith(wrapper) and text.endswith(">"):
            return env.type_info(text[len(wrapper):-1], near=near)
    return info


def _strip_generic(text: str) -> str:
    t = text.strip().rstrip("?")
    t = t.split("<", 1)[0]
    t = t.removesuffix("[]")
    return t.rsplit(".", 1)[-1] if t.startswith("System.") else t


def _literals(args_node: Node | None, src: bytes) -> list[str]:
    out: list[str] = []
    if args_node is None:
        return out
    for a in args_node.named_children:
        if a.type != "argument":
            continue
        kids = a.named_children
        lit = kids[-1] if kids else None
        if lit is not None and lit.type in ("string_literal", "verbatim_string_literal",
                                            "raw_string_literal"):
            content = "".join(
                src[c.start_byte:c.end_byte].decode("utf-8", errors="replace")
                for c in lit.named_children if c.type.endswith("content")
            )
            out.append(content)
        elif lit is not None and lit.type in ("integer_literal", "real_literal"):
            out.append(src[lit.start_byte:lit.end_byte].decode())
        else:
            out.append("")
    return out


def _walk(n: Node):  # type: ignore[no-untyped-def]
    stack = [n]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(cur.children)


def _index(path: str) -> str:
    if not path:
        return "[]"
    return path if path.endswith("]") else f"{path}[]"


def _describe(ref: Ref) -> str:
    return ref.root if not ref.path else f"{ref.root}.{ref.path}"


__all__ = ["MUTATING", "PURE_METHODS", "WALKER_VERSION", "collect_facts"]
