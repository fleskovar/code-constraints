"""Effect facts for TypeScript, resolution tiers 0 and 1 (spec 8.4, 11).

The spec's reference extractor uses the TypeScript compiler API. cdec installs
with Python alone, so this walker runs over tree-sitter with cdec's class model
as the type environment, like the C# walker: `this.db.query(...)` matches the
rule `Pool.query` because the class model says `db: Pool`. What the compiler
would add — types of unannotated locals, overload resolution, the promise types
of library calls — is tier 2 and nothing here requires it.

Names follow the class model: a method is `pkg.Class.method` and a constructor
`pkg.Class.constructor`, where `pkg` is the directory path (`shop/handlers/
wallet.ts` holds `shop.handlers.WalletService`). Module functions — `function
f()` and `const f = () => ...` at the top level — are `pkg.module.f`, with the
file name as the module, as in Python. A class field initialised with an arrow
function (`onClick = () => {...}`) is a method.

Deferred code — arrow functions and function expressions inside a body, nested
functions and classes — is not part of the enclosing function's effects (spec
8.2). An arrow function that uses `this` is a closure capturing the owner.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from code_constraints.core.model import Project
from code_constraints.core.sources import SourceFile, SourceTree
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
from code_constraints.typescript.rules_extract import imports_for, member_rules

WALKER_VERSION = "ts-effects/1"

_PARSER_TS = Parser(Language(tree_sitter_typescript.language_typescript()))
_PARSER_TSX = Parser(Language(tree_sitter_typescript.language_tsx()))
SUFFIXES = (".ts", ".tsx", ".mts", ".cts")
_SKIP_DIR_NAMES = {
    "node_modules", ".git", "dist", "build", "out", ".next", ".svelte-kit",
    ".turbo", ".cache", "coverage",
}

MUTATING = frozenset({
    "push", "pop", "shift", "unshift", "splice", "sort", "reverse", "fill", "copyWithin",
    "set", "delete", "clear", "add",
})
#: Methods that return an element of their receiver.
ACCESSORS = frozenset({"get", "at", "find", "findLast"})
PURE_METHODS = frozenset({
    "map", "filter", "reduce", "reduceRight", "slice", "concat", "includes", "indexOf",
    "lastIndexOf", "find", "findIndex", "findLast", "findLastIndex", "some", "every", "join",
    "keys", "values", "entries", "get", "has", "forEach", "toString", "toFixed",
    "toPrecision", "valueOf", "trim", "trimStart", "trimEnd", "split", "replace",
    "replaceAll", "startsWith", "endsWith", "toLowerCase", "toUpperCase", "at", "flat",
    "flatMap", "padStart", "padEnd", "charAt", "charCodeAt", "substring", "substr", "match",
    "matchAll", "search", "localeCompare", "normalize", "repeat", "toISOString", "getTime",
    "toJSON", "toSorted", "toReversed", "toSpliced", "with", "hasOwnProperty", "test",
    "exec", "bind", "call", "apply",
})
_BUILTIN_TYPES = frozenset({
    "string", "number", "boolean", "bigint", "symbol", "any", "unknown", "object", "never",
    "void", "undefined", "null", "Array", "ReadonlyArray", "Map", "ReadonlyMap", "Set",
    "ReadonlySet", "WeakMap", "WeakSet", "Record", "Partial", "Readonly", "Date", "RegExp",
    "Error", "String", "Number", "Boolean",
})
#: Global objects whose members are library calls, never project values.
_GLOBALS = frozenset({
    "Math", "JSON", "Object", "Array", "Promise", "console", "Date", "Number", "String",
    "Boolean", "Reflect", "Symbol", "process", "globalThis", "window", "document",
    "Atomics", "Intl", "BigInt", "crypto",
})
_PURE_GLOBALS = frozenset({"Math", "JSON", "Object", "Array", "Number", "String", "Boolean",
                           "Symbol", "Intl", "BigInt"})
FUNCTION_NODES = frozenset({"arrow_function", "function_expression", "function",
                            "generator_function"})
DEFERRED = FUNCTION_NODES | {"function_declaration", "generator_function_declaration",
                             "class_declaration", "class", "abstract_class_declaration"}
_LITERALS = frozenset({"string", "template_string", "number", "true", "false", "null",
                       "undefined", "regex"})
UNWRAP = frozenset({"parenthesized_expression", "non_null_expression", "as_expression",
                    "satisfies_expression", "type_assertion"})
_CLASS_NODES = ("class_declaration", "abstract_class_declaration")
_PROMISE_RE = re.compile(r"^\s*(Promise|PromiseLike)\s*<")


def text_of(node: Node | None, source: bytes) -> str:
    if node is None:
        return ""
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def type_text(node: Node | None, source: bytes) -> str:
    """`: Foo<Bar>` (a type_annotation) -> `Foo<Bar>`."""
    return text_of(node, source).strip().removeprefix(":").strip()


def is_promise_text(text: str) -> bool:
    return bool(_PROMISE_RE.match(text or ""))


# ---------------------------------------------------------------- the index


@dataclass
class _Import:
    module: str  # project module qn, or "" for a library
    spec: str  # the module specifier as written (`pg`, `./util`)
    name: str  # the imported name, `*` for a namespace, `default`


@dataclass
class Module:
    rel: str
    pkg: str  # the class package: the directory path ("" at the root)
    qn: str  # the module: package + file stem
    source: bytes
    root: Node
    imports: dict[str, _Import] = field(default_factory=dict)
    raw_imports: list[tuple[str, str, str]] = field(default_factory=list)  # local, spec, name
    functions: dict[str, Node] = field(default_factory=dict)  # name -> function node
    globals: dict[str, str] = field(default_factory=dict)  # top-level variable -> type text
    #: (class node, class qn), namespaces included
    classes: list[tuple[Node, str]] = field(default_factory=list)
    default_export: str = ""

    def function_qn(self, name: str) -> str:
        return f"{self.qn}.{name}" if self.qn else name


@dataclass
class TsIndex:
    modules: list[Module] = field(default_factory=list)
    by_qn: dict[str, Module] = field(default_factory=dict)
    by_rel: dict[str, Module] = field(default_factory=dict)
    functions: set[str] = field(default_factory=set)
    #: functions and methods declared `async` (an un-awaited call is a future)
    async_fns: set[str] = field(default_factory=set)


def iter_sources(root: Path | SourceTree) -> Iterator[SourceFile]:
    tree = SourceTree.of(root)
    for suffix in SUFFIXES:
        for f in tree.files(suffix):
            if f.path.name.endswith(".d.ts"):
                continue
            if any(part in _SKIP_DIR_NAMES for part in f.module.parts):
                continue
            yield f


def parse_file(path: Path) -> tuple[bytes, Node]:
    source = path.read_bytes()
    parser = _PARSER_TSX if path.suffix == ".tsx" else _PARSER_TS
    return source, parser.parse(source).root_node


def index_sources(root: Path | SourceTree, env: TypeEnv) -> TsIndex:
    idx = TsIndex()
    for path, rel, module in iter_sources(root):
        try:
            source, tree = parse_file(path)
        except OSError:
            continue
        pkg = ".".join(module.parts[:-1])
        stem = rel.name
        for suffix in SUFFIXES:
            stem = stem.removesuffix(suffix)
        stem = stem.replace(".", "_")
        qn = pkg if stem == "index" else (f"{pkg}.{stem}" if pkg else stem)
        mod = Module(rel.as_posix(), pkg, qn, source, tree)
        _top_level(tree, mod, pkg, env, idx)
        idx.modules.append(mod)
        idx.by_rel[mod.rel] = mod
        idx.by_qn.setdefault(qn, mod)
    for mod in idx.modules:
        for local, spec, name in mod.raw_imports:
            target = _resolve_spec(idx, mod.rel, spec)
            mod.imports[local] = _Import(target.qn if target is not None else "", spec, name)
    return idx


def _top_level(node: Node, mod: Module, pkg: str, env: TypeEnv, idx: TsIndex) -> None:
    src = mod.source
    for child in node.named_children:
        ty = child.type
        if ty == "export_statement":
            is_default = any(c.type == "default" for c in child.children)
            before = set(mod.functions)
            _top_level(child, mod, pkg, env, idx)
            if is_default:
                new = [n for n in mod.functions if n not in before]
                if new:
                    mod.default_export = new[0]
        elif ty == "expression_statement" and child.named_child_count == 1:
            _top_level(child, mod, pkg, env, idx)
        elif ty == "internal_module":
            name = next((c for c in child.named_children
                         if c.type in ("identifier", "nested_identifier")), None)
            body = next((c for c in child.named_children if c.type == "statement_block"), None)
            ns = text_of(name, src) or "anon"
            if body is not None:
                _top_level(body, mod, f"{pkg}.{ns}" if pkg else ns, env, idx)
        elif ty in _CLASS_NODES:
            name = child.child_by_field_name("name")
            if name is None:
                continue
            cls_qn = f"{pkg}.{text_of(name, src)}" if pkg else text_of(name, src)
            mod.classes.append((child, cls_qn))
            _class_hints(child, cls_qn, src, env, idx)
        elif ty in ("function_declaration", "generator_function_declaration"):
            name = child.child_by_field_name("name")
            if name is not None:
                _add_function(mod, text_of(name, src), child, env, idx)
        elif ty in ("lexical_declaration", "variable_declaration"):
            for d in child.named_children:
                if d.type != "variable_declarator":
                    continue
                name = d.child_by_field_name("name")
                value = d.child_by_field_name("value")
                if name is None or name.type != "identifier":
                    continue
                if value is not None and value.type in FUNCTION_NODES:
                    _add_function(mod, text_of(name, src), value, env, idx)
                else:
                    declared = type_text(d.child_by_field_name("type"), src)
                    if not declared and value is not None and value.type == "new_expression":
                        declared = _new_type(value, src)
                    mod.globals[text_of(name, src)] = declared
        elif ty == "import_statement":
            _imports(child, mod)


def _add_function(mod: Module, name: str, fn: Node, env: TypeEnv, idx: TsIndex) -> None:
    mod.functions[name] = fn
    fqn = mod.function_qn(name)
    idx.functions.add(fqn)
    env.functions[fqn] = type_text(fn.child_by_field_name("return_type"), mod.source)
    if returns_promise_node(fn):
        idx.async_fns.add(fqn)


def _class_hints(cls: Node, cls_qn: str, src: bytes, env: TypeEnv, idx: TsIndex) -> None:
    """Async methods, and field types the class model cannot see: `this.repo =
    repo` in the constructor where `repo: Repo`, and `items = new Map<...>()`."""
    body = cls.child_by_field_name("body")
    if body is None:
        return
    hints: dict[str, str] = {}
    for m in body.named_children:
        name = text_of(m.child_by_field_name("name"), src)
        if m.type == "method_definition":
            if returns_promise_node(m):
                idx.async_fns.add(f"{cls_qn}.{name}")
            if name == "constructor":
                hints.update(_ctor_hints(m, src))
        elif m.type == "public_field_definition":
            value = m.child_by_field_name("value")
            if value is not None and value.type in FUNCTION_NODES:
                env.functions[f"{cls_qn}.{name}"] = type_text(
                    value.child_by_field_name("return_type"), src)
                if returns_promise_node(value):
                    idx.async_fns.add(f"{cls_qn}.{name}")
            if not type_text(m.child_by_field_name("type"), src) and value is not None and \
                    value.type == "new_expression":
                hints[name] = _new_type(value, src)
    if hints:
        env.field_hints.setdefault(cls_qn, {}).update(hints)


def _ctor_hints(ctor: Node, src: bytes) -> dict[str, str]:
    params: dict[str, str] = {}
    for p in _param_nodes(ctor):
        pat = p.child_by_field_name("pattern")
        if pat is not None and pat.type == "identifier":
            params[text_of(pat, src)] = type_text(p.child_by_field_name("type"), src)
    out: dict[str, str] = {}
    for n in _walk(ctor.child_by_field_name("body")):
        if n.type != "assignment_expression":
            continue
        left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
        if left is None or right is None or left.type != "member_expression":
            continue
        obj = left.child_by_field_name("object")
        if obj is None or obj.type != "this" or right.type != "identifier":
            continue
        t = params.get(text_of(right, src), "")
        if t:
            out.setdefault(text_of(left.child_by_field_name("property"), src), t)
    return out


def _new_type(value: Node, src: bytes) -> str:
    ctor = value.child_by_field_name("constructor")
    args = value.child_by_field_name("type_arguments")
    return text_of(ctor, src) + text_of(args, src)


def _imports(node: Node, mod: Module) -> None:
    src = mod.source
    spec_node = node.child_by_field_name("source")
    spec = text_of(spec_node, src).strip("'\"`")
    clause = next((c for c in node.named_children if c.type == "import_clause"), None)
    if clause is None:
        return
    for c in clause.named_children:
        if c.type == "identifier":
            mod.raw_imports.append((text_of(c, src), spec, "default"))
        elif c.type == "namespace_import":
            ident = next((x for x in c.named_children if x.type == "identifier"), None)
            if ident is not None:
                mod.raw_imports.append((text_of(ident, src), spec, "*"))
        elif c.type == "named_imports":
            for s in c.named_children:
                if s.type != "import_specifier":
                    continue
                name = text_of(s.child_by_field_name("name"), src)
                alias = s.child_by_field_name("alias")
                mod.raw_imports.append((text_of(alias, src) if alias is not None else name,
                                        spec, name))


def _resolve_spec(idx: TsIndex, importer: str, spec: str) -> Module | None:
    """A relative module specifier to the project module it names."""
    if not spec.startswith("."):
        return None
    base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), spec))
    # `./util.js` names `./util.ts` (ESM import specifiers carry the output extension).
    for js in (".jsx", ".mjs", ".cjs", ".js"):
        if base.endswith(js):
            base = base.removesuffix(js)
            break
    candidates = [base] if base.endswith(SUFFIXES) else []
    candidates += [base + s for s in SUFFIXES] + [f"{base}/index{s}" for s in SUFFIXES]
    for c in candidates:
        if c in idx.by_rel:
            return idx.by_rel[c]
    return None


# ---------------------------------------------------------------- collection


def collect_facts(
    root: Path | SourceTree, project: Project, env: TypeEnv, lib: EffectsConfig
) -> tuple[dict[str, FunctionFacts], list[Unresolved]]:
    idx = index_sources(root, env)
    facts: dict[str, FunctionFacts] = {}
    unresolved: list[Unresolved] = []
    for mod, fn, member, owner, name in iter_functions(idx):
        w = Walker(mod, idx, env, lib, fn, owner, name, member)
        ff = w.run()
        facts.setdefault(ff.qn, ff)
        unresolved.extend(w.unresolved)
    return facts, unresolved


def iter_functions(idx: TsIndex) -> Iterator[tuple[Module, Node, Node | None, str, str]]:
    """(module, function node, class member node, owner class qn, name)."""
    for mod in idx.modules:
        src = mod.source
        for cls_node, cls_qn in mod.classes:
            body = cls_node.child_by_field_name("body")
            for member in (body.named_children if body is not None else []):
                name = text_of(member.child_by_field_name("name"), src)
                if member.type == "method_definition":
                    if member.child_by_field_name("body") is not None:
                        yield mod, member, member, cls_qn, name
                elif member.type == "public_field_definition":
                    value = member.child_by_field_name("value")
                    if value is not None and value.type in FUNCTION_NODES:
                        yield mod, value, member, cls_qn, name
        for name, fn in mod.functions.items():
            yield mod, fn, None, "", name


def class_fields(cls_node: Node, src: bytes) -> dict[str, str]:
    """Field name -> declared type text, constructor parameter properties included."""
    out: dict[str, str] = {}
    body = cls_node.child_by_field_name("body")
    for m in (body.named_children if body is not None else []):
        if m.type == "public_field_definition":
            out[text_of(m.child_by_field_name("name"), src)] = type_text(
                m.child_by_field_name("type"), src)
        elif m.type == "method_definition" and \
                text_of(m.child_by_field_name("name"), src) == "constructor":
            for p in _param_nodes(m):
                if _is_param_property(p):
                    pat = p.child_by_field_name("pattern")
                    out[text_of(pat, src)] = type_text(p.child_by_field_name("type"), src)
    return out


def _param_nodes(fn: Node) -> list[Node]:
    params = fn.child_by_field_name("parameters")
    if params is None:
        single = fn.child_by_field_name("parameter")  # `x => ...`
        return [single] if single is not None else []
    return [p for p in params.named_children
            if p.type in ("required_parameter", "optional_parameter", "rest_parameter",
                          "identifier")]


def _is_param_property(p: Node) -> bool:
    return any(c.type in ("accessibility_modifier", "readonly") for c in p.children)


def is_async(fn: Node) -> bool:
    return any(c.type == "async" for c in fn.children)


def is_generator(fn: Node) -> bool:
    return fn.type in ("generator_function", "generator_function_declaration") or         any(c.type == "*" for c in fn.children)


def returns_promise_node(fn: Node) -> bool:
    """`async` and not a generator: an `async function*` returns an AsyncGenerator."""
    return is_async(fn) and not is_generator(fn)


def _class_of(node: Node) -> Node | None:
    cur = node.parent
    while cur is not None and cur.type not in _CLASS_NODES:
        cur = cur.parent
    return cur


# ---------------------------------------------------------------- the walker


@dataclass
class Local:
    ref: Ref
    type: TypeInfo = UNKNOWN


@dataclass
class Res:
    targets: list[str] = field(default_factory=list)
    receiver: Ref | None = None
    constructs: str = ""
    rule: LibraryRule | None = None
    pure: bool = False
    ignore: bool = False
    mutates_receiver: bool = False
    open_world: bool = False
    resolution: int = 0
    #: the call returns a promise: un-awaited, it is a future (spec 11)
    promise: bool = False
    #: the library rule that classified the call, structural ones included
    matched: LibraryRule | None = None


class Walker:
    def __init__(
        self, mod: Module, idx: TsIndex, env: TypeEnv, lib: EffectsConfig, node: Node,
        owner: str, name: str, member: Node | None = None,
    ) -> None:
        self.mod, self.idx, self.env, self.lib, self.node = mod, idx, env, lib, node
        self.owner, self.name = owner, name
        self.src = mod.source
        cls_node = _class_of(node) if owner else None
        self.fields = class_fields(cls_node, self.src) if cls_node is not None else {}
        self.qn = f"{owner}.{name}" if owner else mod.function_qn(name)
        holder = member if member is not None else node
        self.is_static = any(c.type == "static" for c in holder.children)
        self.unresolved: list[Unresolved] = []
        # `const run = () => ...` carries its tags on the declaration.
        tag_node = holder
        if (tag_node.parent is not None and tag_node.parent.type == "variable_declarator"
                and tag_node.parent.parent is not None):
            tag_node = tag_node.parent.parent
        rules = member_rules(tag_node, self.src, imports_for(tag_node, self.src))
        self.facts = FunctionFacts(
            qn=self.qn, name=name, owner=owner, file=mod.rel,
            line=holder.start_point[0] + 1, language="typescript",
            returns_type=type_text(node.child_by_field_name("return_type"), self.src),
            is_static=self.is_static,
            is_constructor=bool(owner) and name == "constructor",
            flavor=self._flavor(),
            tags={r.name: dict(r.kwargs) for r in rules},
            tag_args={r.name: list(r.args) for r in rules},
        )
        self.locals: dict[str, Local] = {}
        self._param_properties: list[tuple[str, Node]] = []
        for i, p in enumerate(_param_nodes(node)):
            self._param(i, p)

    def _flavor(self) -> str:
        if is_generator(self.node):
            return "async_generator" if is_async(self.node) else "generator"
        return "async" if is_async(self.node) else "sync"

    def _param(self, i: int, p: Node) -> None:
        pat = p if p.type == "identifier" else (
            p.child_by_field_name("pattern") or next(iter(p.named_children), None))
        ptype = type_text(p.child_by_field_name("type"), self.src)
        if pat is not None and pat.type == "rest_pattern":
            pat = next(iter(pat.named_children), pat)
        if pat is None:
            return
        info = self.env.type_info(ptype, near=self.owner or self.mod.pkg) if ptype else UNKNOWN
        if pat.type == "identifier":
            pname = self.t(pat)
            self.facts.params.append((pname, ptype))
            self.locals[pname] = Local(Ref(f"param:{pname}", "", info.qn or ptype,
                                           1 if ptype else 0), info)
            if self.facts.is_constructor and _is_param_property(p):
                self._param_properties.append((pname, p))
            return
        # A destructured parameter: one positional parameter, its parts are paths.
        pname = f"arg{i}"
        self.facts.params.append((pname, ptype))
        base = Ref(f"param:{pname}", "", info.qn or ptype, 1 if ptype else 0)
        for local, prop in _pattern_names(pat, self.src):
            self.locals[local] = Local(base.child(prop) if prop else NONE_REF)

    # ------------------------------------------------------------ helpers

    def t(self, node: Node | None) -> str:
        return text_of(node, self.src)

    def line(self, node: Node) -> int:
        return node.start_point[0] + 1

    def loc(self, node: Node) -> Loc:
        return Loc(self.mod.rel, self.line(node))

    def short(self, node: Node) -> str:
        text = " ".join(self.t(node).split())
        return text if len(text) <= 80 else text[:77] + "..."

    @property
    def near(self) -> str:
        return self.owner or self.mod.pkg

    # ------------------------------------------------------------ driving

    def run(self) -> FunctionFacts:
        for pname, p in self._param_properties:
            # `constructor(private repo: Repo)` is `this.repo = repo`.
            self.direct("M", Ref("self", pname, self.owner), p, f"this.{pname} = {pname}")
            self.retain_if_escaping(self.locals[pname].ref, f"self.{pname}", p)
        body = self.node.child_by_field_name("body")
        if body is None:
            return self.facts
        if body.type == "statement_block":
            self.stmt(body)
        else:  # `() => expr`
            ref = self.expr(body)
            self.facts.returns.append(ref)
        return self.facts

    # ------------------------------------------------------------ statements

    def stmt(self, n: Node) -> None:
        ty = n.type
        if ty in DEFERRED:
            self.deferred(n)
            return
        if ty in ("lexical_declaration", "variable_declaration"):
            for d in n.named_children:
                if d.type == "variable_declarator":
                    self.declare(d)
            return
        if ty == "for_in_statement":
            right = n.child_by_field_name("right")
            it = self.expr(right)
            info = self.type_of(right)
            elem = TypeInfo(qn=info.element) if info.element else UNKNOWN
            left = n.child_by_field_name("left")
            ref = Ref(it.root, _index(it.path), it.type, it.resolution) if it.is_trackable \
                else (Ref("obj", "", elem.qn) if elem.qn else NONE_REF)
            if left is not None:
                if left.type == "identifier":
                    self.locals[self.t(left)] = Local(ref, elem)
                else:
                    for local, _prop in _pattern_names(left, self.src):
                        self.locals[local] = Local(NONE_REF)
            body = n.child_by_field_name("body")
            if body is not None:
                self.stmt(body)
            return
        if ty == "return_statement":
            for c in n.named_children:
                ref = self.expr(c)
                self.facts.returns.append(ref)
                if ref.root == "self" and ref.path and                         self.env.is_value_type(self.type_at(ref).text, near=self.near):
                    continue  # a copy
                self.escape_if_owner(ref, "returned", "caller", n)
            return
        if ty == "expression_statement":
            for c in n.named_children:
                self.expr(c)
            return
        if ty == "catch_clause":
            param = n.child_by_field_name("parameter")
            if param is not None and param.type == "identifier":
                self.locals[self.t(param)] = Local(NONE_REF)
        for c in n.named_children:
            if _is_statement(c):
                self.stmt(c)
            elif c.type in DEFERRED:
                self.deferred(c)
            else:
                self.expr(c)

    def declare(self, d: Node) -> None:
        name = d.child_by_field_name("name")
        value = d.child_by_field_name("value")
        declared = type_text(d.child_by_field_name("type"), self.src)
        ref = self.expr(value) if value is not None else NONE_REF
        if name is None:
            return
        if name.type != "identifier":
            for local, prop in _pattern_names(name, self.src):
                part = ref.child(prop) if ref.is_trackable and prop else NONE_REF
                self.locals[local] = Local(part)
            return
        info = self.env.type_info(declared, near=self.near) if declared else self.type_of(value)
        if not ref.is_trackable and not ref.is_fresh:
            ref = Ref("obj", "", info.qn or info.text) if info.known else NONE_REF
        if self.env.is_value_type(info.qn or info.text or declared, near=self.near):
            ref = NONE_REF  # a copy: changing it changes nobody else's state
        if ref.is_fresh and not ref.type and info.known:
            ref = Ref("fresh", "", info.qn or info.text)
        self.locals[self.t(name)] = Local(ref, info)

    def deferred(self, n: Node) -> None:
        """A closure that uses `this` captures the owner (an arrow function;
        a `function` expression has its own `this`)."""
        if n.type != "arrow_function" or self.is_static or not self.owner:
            return
        if any(c.type == "this" for c in _walk(n)):
            self.facts.escapes.append(
                EscapeFact("captured", "self", "closure", self.line(n), self.short(n)))

    # ------------------------------------------------------------ expressions

    def expr(self, n: Node | None, store: bool = False) -> Ref:
        if n is None:
            return NONE_REF
        ty = n.type
        if ty in DEFERRED:
            self.deferred(n)
            return NONE_REF
        if ty == "call_expression":
            return self.call(n)
        if ty == "new_expression":
            return self.construct(n)
        if ty in UNWRAP:
            inner = next(iter(n.named_children), None)
            return self.expr(inner, store)
        if ty in ("await_expression", "yield_expression", "spread_element"):
            ref = NONE_REF
            for c in n.named_children:
                ref = self.expr(c)
            return ref
        if ty == "assignment_expression":
            return self.assign(n)
        if ty == "augmented_assignment_expression":
            self.expr(n.child_by_field_name("right"))
            left = n.child_by_field_name("left")
            if left is not None:
                self.store(left, n)
            return NONE_REF
        if ty == "update_expression":
            arg = n.child_by_field_name("argument")
            if arg is not None:
                self.store(arg, n)
            return NONE_REF
        if ty == "unary_expression":
            op = self.t(n.child_by_field_name("operator"))
            arg = n.child_by_field_name("argument")
            if op == "delete" and arg is not None:
                self.store(arg, n)
                return NONE_REF
            self.expr(arg)
            return NONE_REF
        if ty in ("member_expression", "subscript_expression", "identifier", "this",
                  "shorthand_property_identifier"):
            obj = n.child_by_field_name("object")
            computed = NONE_REF
            if obj is not None and obj.type not in ("identifier", "this", "super"):
                computed = self.expr(obj)
            index = n.child_by_field_name("index")
            if index is not None:
                self.expr(index)
            ref = self.ref_of(n)
            if not ref.is_trackable and (computed.is_trackable or computed.is_fresh) and                     _unwrap_node(obj).type == "call_expression":
                # `this.index.get(k)!.items`: a path below what the lookup returned
                ref = computed if ty == "subscript_expression" or computed.is_fresh else                     computed.child(self.t(n.child_by_field_name("property")))
            if not store and ref.root == "self" and ref.path:
                self.facts.reads.append(StateRead("self", ref.path, self.owner, self.line(n)))
            if not store and ty == "member_expression" and not ref.is_trackable:
                self.static_property(n)
            return ref
        if ty in ("object", "array"):
            for c in n.named_children:
                self.expr(c)
            return FRESH_REF
        if ty == "pair":
            self.expr(n.child_by_field_name("value"))
            return NONE_REF
        if ty in _LITERALS and ty != "template_string":
            return NONE_REF
        for c in n.named_children:
            if c.type in DEFERRED:
                self.deferred(c)
            else:
                self.expr(c)
        return NONE_REF

    def ref_of(self, n: Node) -> Ref:
        ty = n.type
        if ty == "this":
            if not self.owner:
                return NONE_REF
            if self.is_static:
                return Ref(f"static:{self.owner}", "", self.owner)
            return Ref("self", "", self.owner)
        if ty in ("identifier", "shorthand_property_identifier"):
            name = self.t(n)
            if name in self.locals:
                return self.locals[name].ref
            if name in self.mod.globals:
                return Ref(f"global:{self.mod.function_qn(name)}", "", self.mod.globals[name])
            cls_qn = self.class_named(name)
            if cls_qn:
                return Ref(f"static:{cls_qn}", "", cls_qn)
            return NONE_REF
        if ty == "member_expression":
            obj = n.child_by_field_name("object")
            name = self.t(n.child_by_field_name("property"))
            base = self.ref_of(obj) if obj is not None else NONE_REF
            return base.child(name) if base.is_trackable or base.is_fresh else NONE_REF
        if ty == "subscript_expression":
            obj = n.child_by_field_name("object")
            base = self.ref_of(obj) if obj is not None else NONE_REF
            return Ref(base.root, _index(base.path), base.type, base.resolution) \
                if base.is_trackable or base.is_fresh else NONE_REF
        if ty in UNWRAP and n.named_children:
            return self.ref_of(n.named_children[0])
        return NONE_REF

    def class_named(self, name: str) -> str:
        """A class name as written here: imported from a project module, or a
        project class the class model resolves."""
        imp = self.mod.imports.get(name)
        if imp is not None and imp.module and imp.name not in ("*", "default"):
            target = self.idx.by_qn.get(imp.module)
            pkg = target.pkg if target is not None else ""
            qn = f"{pkg}.{imp.name}" if pkg else imp.name
            if qn in self.env.classes:
                return qn
        if name[:1].isupper() and name not in self.locals:
            return self.env.resolve_class_name(name, near=self.near)
        return ""

    def type_of(self, n: Node | None) -> TypeInfo:
        if n is None:
            return UNKNOWN
        ty = n.type
        if ty in ("as_expression", "satisfies_expression") and len(n.named_children) > 1:
            return self.env.type_info(self.t(n.named_children[1]), near=self.near)
        if ty in UNWRAP and n.named_children:
            return self.type_of(n.named_children[0])
        if ty == "await_expression" and n.named_children:
            return unwrap_promise(self.env, self.type_of(n.named_children[-1]), self.near)
        if ty == "new_expression":
            return self.env.type_info(_new_type(n, self.src), near=self.near)
        if ty == "array":
            return TypeInfo(text="unknown[]")
        if ty in ("string", "template_string"):
            return TypeInfo(text="string")
        if ty == "number":
            return TypeInfo(text="number")
        if ty == "identifier" and self.t(n) in self.locals:
            local = self.locals[self.t(n)]
            if local.type.known:
                return local.type
        if ty in ("identifier", "member_expression", "subscript_expression", "this"):
            return self.type_at(self.ref_of(n))
        if ty == "call_expression":
            res = self.resolve(n)
            for target in res.targets:
                info = self.env.return_type(target)
                if info.known:
                    return info
            rule = res.matched
            if rule is not None and rule.spec.get("returns"):
                return self.env.type_info(str(rule.spec["returns"]), near=self.near)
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
                self.env.type_info(ref.type, near=self.near))
        else:
            return UNKNOWN
        for raw in ref.path.split(".") if ref.path else []:
            seg = raw.split("[", 1)[0]
            if seg in ("length", "size") and not (
                    cur.qn and self.env.has_attribute(cur.qn, seg)):
                cur = TypeInfo(text="number")
                continue
            if seg:
                if not cur.qn:
                    cur = self._library_member_type(cur, seg)
                    if not cur.known:
                        return UNKNOWN
                    continue
                info = self.env.attribute_type(cur.qn, seg)
                if not info.known and cur.qn == self.owner and self.fields.get(seg):
                    info = self.env.type_info(self.fields[seg], near=self.owner)
                cur = info
            if raw.endswith("]"):
                cur = TypeInfo(qn=cur.element) if cur.element else UNKNOWN
        return cur

    def _library_member_type(self, cur: TypeInfo, member: str) -> TypeInfo:
        if not cur.text:
            return UNKNOWN
        rule = self.lib.match(*(f"{c}.{member}" for c in type_candidates(cur.text)))
        if rule is None or not rule.spec.get("returns"):
            return UNKNOWN
        return self.env.type_info(str(rule.spec["returns"]), near=self.near)

    # ------------------------------------------------------------ assignment

    def assign(self, n: Node) -> Ref:
        left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
        value = self.expr(right)
        if left is None:
            return value
        if left.type == "identifier":
            name = self.t(left)
            if name in self.locals:
                info = self.type_of(right)
                self.locals[name] = Local(
                    value if value.is_trackable or value.is_fresh else (
                        Ref("obj", "", info.qn or info.text) if info.known else NONE_REF), info)
            elif name in self.mod.globals:
                self.direct("M", Ref(f"global:{self.mod.function_qn(name)}"), n)
            return value
        if left.type in ("object_pattern", "array_pattern"):
            return value
        target = self.store(left, n)
        if target is not None:
            self.retain_if_escaping(value, describe(target), n)
        return value

    def store(self, target_node: Node, at: Node) -> Ref | None:
        """A write to `target_node`: `M` on the location, unless it is a local."""
        inner = target_node
        while inner.type in UNWRAP and inner.named_children:
            inner = inner.named_children[0]
        if inner.type == "identifier":
            name = self.t(inner)
            if name not in self.locals and name in self.mod.globals:
                ref = Ref(f"global:{self.mod.function_qn(name)}")
                self.direct("M", ref, at)
                return ref
            return None
        self.expr(inner, store=True)
        ref = self.ref_of(inner)
        if not ref.is_trackable:
            return None
        if ref.root.startswith("param:") and not ref.path:
            return None
        self.direct("M", ref, at)
        return ref

    # ------------------------------------------------------------ calls

    def construct(self, n: Node) -> Ref:
        args = self.arguments(n.child_by_field_name("arguments"))
        ctor = n.child_by_field_name("constructor")
        name = self.t(ctor)
        if not name:
            return FRESH_REF
        short = name.rsplit(".", 1)[-1]
        rule = self.lib.match(name, short)
        if rule is not None and rule.flag("ignore"):
            return FRESH_REF
        cls_qn = self.class_named(short) if ctor is not None and ctor.type == "identifier" \
            else self.env.resolve_class_name(name, near=self.near)
        if cls_qn:
            self.facts.constructions.append(Construction(short, cls_qn, self.line(n), True))
            targets = [f"{cls_qn}.constructor"] if self.env.defines(cls_qn, "constructor") \
                else []
            self.facts.calls.append(CallSite(
                line=self.line(n), text=f"new {name}()", targets=targets, receiver=FRESH_REF,
                args=args, constructs=cls_qn, resolution=1,
            ))
            for a in args:
                self.escape_if_owner(a, "argument", f"new {name}", n)
            return Ref("fresh", "", cls_qn)
        self.facts.constructions.append(Construction(short, "", self.line(n), False))
        if rule is not None and rule.effects:
            self.apply_rule(rule, n, NONE_REF, n.child_by_field_name("arguments"), args,
                            f"new {name}()")
        return Ref("fresh", "", _new_type(n, self.src))

    def arguments(self, args_node: Node | None) -> list[Ref]:
        if args_node is None:
            return []
        out = []
        for a in args_node.named_children:
            if a.type in DEFERRED:
                self.deferred(a)
                out.append(NONE_REF)
            else:
                out.append(self.expr(a))
        return out

    def call(self, n: Node) -> Ref:
        func = n.child_by_field_name("function")
        args_node = n.child_by_field_name("arguments")
        res = self.resolve(n)
        recv = NONE_REF
        if func is not None and func.type == "member_expression":
            obj = func.child_by_field_name("object")
            if obj is not None:
                recv = self.expr(obj) if obj.type not in ("this", "super") else (
                    self.ref_of(obj) if obj.type == "this" else Ref("self", "", self.owner))
        elif func is not None and func.type not in ("identifier", "super"):
            self.expr(func)
        args = self.arguments(args_node)
        text = f"{self.short(func) if func is not None else '?'}()"

        if res.ignore or res.pure:
            if func is not None and func.type == "member_expression" and                     self.t(func.child_by_field_name("property")) in ACCESSORS:
                # `this.index.get(k)` is an element of `this.index`: mutating it
                # mutates what the map holds.
                if recv.is_trackable:
                    return Ref(recv.root, _index(recv.path), recv.type, recv.resolution)
                if recv.is_fresh:
                    return FRESH_REF
            return NONE_REF
        if res.rule is not None:
            self.apply_rule(res.rule, n, recv, args_node, args, text)
            return Ref("obj", "", res.rule.lane) if res.rule.flag("creates") else NONE_REF
        if res.mutates_receiver:
            if recv.is_trackable:
                self.direct("M", recv, n, text)
                for a in args:
                    self.retain_if_escaping(a, describe(recv), n)
            return NONE_REF
        if res.targets:
            receiver = res.receiver or recv
            self.facts.calls.append(CallSite(
                line=self.line(n), text=text, targets=list(res.targets), receiver=receiver,
                args=args, open_world=res.open_world, resolution=res.resolution))
            if res.open_world:
                self.unknown(receiver, n, text)
            for a in args:
                self.escape_if_owner(a, "argument", res.targets[0], n)
            info = UNKNOWN
            for t in res.targets:
                info = unwrap_promise(self.env, self.env.return_type(t), self.near)
                if info.known:
                    break
            return Ref("obj", "", info.qn or info.text, res.resolution)
        self.unknown(recv, n, text)
        for a in args:
            self.escape_if_owner(a, "argument", text, n)
        return Ref("obj") if recv.is_trackable else NONE_REF

    def resolve(self, n: Node) -> Res:
        func = n.child_by_field_name("function")
        if func is None:
            return Res()
        if func.type == "identifier":
            return self._resolve_simple(self.t(func))
        if func.type == "member_expression":
            obj = func.child_by_field_name("object")
            name = self.t(func.child_by_field_name("property"))
            return self._resolve_member(obj, name)
        if func.type == "super":  # `super(...)` in a constructor
            targets = [f"{p}.constructor" for p in self.env.parents.get(self.owner, [])
                       if self.env.defines(p, "constructor")]
            return Res(targets=targets[:1], receiver=Ref("self", "", self.owner),
                       resolution=1) if targets else Res(pure=True)
        return Res()

    def _resolve_simple(self, name: str) -> Res:
        if name in self.locals:
            return Res()  # calling a function value
        if name in self.mod.functions:
            fqn = self.mod.function_qn(name)
            return self._owned([fqn], None, 0)
        imp = self.mod.imports.get(name)
        candidates = [name]
        if imp is not None:
            if imp.module:
                target = self.idx.by_qn.get(imp.module)
                fn = imp.name if imp.name != "default" else (
                    target.default_export if target is not None else "")
                if target is not None and fn in target.functions:
                    return self._owned([target.function_qn(fn)], None, 1)
            if imp.name not in ("*", "default"):
                candidates.append(f"{imp.spec}.{imp.name}")
            candidates.append(imp.spec if imp.name in ("*", "default") else "")
        rule = self.lib.match(*candidates)
        if rule is not None:
            return rule_res(rule)
        if name in ("Number", "String", "Boolean", "BigInt", "Symbol", "parseInt",
                    "parseFloat", "isNaN", "isFinite", "encodeURIComponent",
                    "decodeURIComponent", "structuredClone"):
            return Res(pure=True)
        return Res()

    def _owned(self, targets: list[str], recv: Ref | None, resolution: int,
               open_world: bool = False) -> Res:
        return Res(targets=targets, receiver=recv, open_world=open_world,
                   resolution=resolution, promise=self.returns_promise(targets))

    def returns_promise(self, targets: list[str]) -> bool:
        return any(t in self.idx.async_fns or is_promise_text(self.env.return_type(t).text)
                   for t in targets)

    def _resolve_member(self, obj: Node | None, name: str) -> Res:
        if obj is None:
            return Res()
        while obj.type in UNWRAP and obj.named_children and obj.type != "as_expression":
            obj = obj.named_children[0]
        if obj.type == "super":
            targets: list[str] = []
            for parent in self.env.parents.get(self.owner, []):
                t, _ = self.env.dispatch(parent, name)
                targets.extend(t)
            return self._owned(targets[:1], Ref("self", "", self.owner), 1)
        if obj.type == "this":
            if not self.owner:
                return Res()
            recv = Ref(f"static:{self.owner}", "", self.owner) if self.is_static \
                else Ref("self", "", self.owner)
            targets, open_world = self.env.dispatch(self.owner, name)
            return self._owned(targets, recv, 0, open_world)
        obj_text = self.t(obj)
        if obj.type == "identifier" and obj_text not in self.locals and \
                obj_text not in self.mod.globals:
            res = self._resolve_static(obj_text, name)
            if res is not None:
                return res
        if name in ("then", "catch", "finally"):
            return Res(pure=True)  # the callbacks are deferred code (spec 11.3)
        recv = self.ref_of(obj)
        info = self.type_at(recv) if (recv.is_trackable or recv.root.startswith("static:")) \
            else self.type_of(obj)
        if not info.known and obj.type == "identifier" and obj_text in self.locals:
            info = self.locals[obj_text].type
        candidates: list[str] = []
        if info.qn:
            candidates.append(f"{info.qn}.{name}")
        if info.text:
            candidates.extend(f"{c}.{name}" for c in type_candidates(info.text))
        candidates.append(f"{obj_text}.{name}")
        rule = self.lib.match(*candidates)
        if rule is not None:
            r = rule_res(rule)
            r.resolution = 1 if info.known else 0
            r.promise = bool(info.qn) and self.returns_promise([f"{info.qn}.{name}"])
            return r
        if info.qn:
            targets, open_world = self.env.dispatch(info.qn, name)
            if not targets and name in PURE_METHODS:
                return Res(pure=True)
            if targets or open_world:
                res = self._owned(targets, recv, 1, open_world)
                if not targets:
                    res.promise = self.returns_promise([f"{info.qn}.{name}"])
                return res
        base = optional_base(info.text)
        head = strip_generic(base)
        if info.element or head in _BUILTIN_TYPES or base.endswith("]"):
            return Res(mutates_receiver=True) if name in MUTATING else Res(pure=True)
        if not info.known:
            if name in MUTATING and (recv.is_trackable or recv.is_fresh or
                                     _is_accessor_call(obj, self.src)):
                return Res(mutates_receiver=True)  # nothing to record when it is fresh
            inner = _unwrap_node(obj)
            if name in MUTATING and inner.type == "call_expression" and self.resolve(inner).pure:
                return Res(pure=True)  # `s.split(".").pop()`: a value the call just made
            if name in PURE_METHODS:
                return Res(pure=True)
        return Res()

    def _resolve_static(self, obj_text: str, name: str) -> Res | None:
        """`util.helper()`, `Factory.create()`, `Math.random()`, `axios.get()`:
        a call on a module, a class or a global, not on a value."""
        imp = self.mod.imports.get(obj_text)
        if imp is not None and imp.name == "*":
            target = self.idx.by_qn.get(imp.module) if imp.module else None
            if target is not None and name in target.functions:
                return self._owned([target.function_qn(name)], None, 1)
            rule = self.lib.match(f"{imp.spec}.{name}", f"{obj_text}.{name}")
            return rule_res(rule) if rule is not None else Res()
        cls_qn = self.class_named(obj_text)
        rule = self.lib.match(f"{obj_text}.{name}",
                              *([f"{imp.spec}.{name}"] if imp is not None else []),
                              *([f"{cls_qn}.{name}"] if cls_qn else []))
        if rule is not None:
            return rule_res(rule)
        if cls_qn:
            targets, _ = self.env.dispatch(cls_qn, name)
            return self._owned(targets, Ref(f"static:{cls_qn}", "", cls_qn), 1) \
                if targets else Res()
        if obj_text in _GLOBALS:
            return Res(pure=obj_text in _PURE_GLOBALS or name in PURE_METHODS)
        if imp is not None:
            return Res()  # a library value imported by name, with no rule
        return None

    def static_property(self, n: Node) -> None:
        """A read of a global member a library rule describes, such as
        `process.env` or `performance.now` used as a value."""
        parent = n.parent
        if parent is not None and parent.type == "call_expression" and \
                parent.child_by_field_name("function") == n:
            return
        obj = n.child_by_field_name("object")
        if obj is None or obj.type != "identifier" or self.t(obj) in self.locals:
            return
        head, member = self.t(obj), self.t(n.child_by_field_name("property"))
        rule = self.lib.match(f"{head}.{member}")
        if rule is None or not rule.effects:
            return
        for kind in rule.effects:
            if kind == "N":
                self.direct_lib("N", "ambient", "", n, f"{head}.{member}")
            elif kind != "M":
                self.direct_lib(kind, rule.lane or head, "", n, f"{head}.{member}")

    # ------------------------------------------------------------ rules

    def apply_rule(self, rule: LibraryRule, n: Node, recv: Ref, args_node: Node | None,
                   args: list[Ref], text: str) -> None:
        literals = literals_of(args_node, self.src)
        target = render_target(str(rule.spec.get("target") or ""), literals)
        lane = render_target(rule.lane, literals) if rule.lane else \
            text.split("(", 1)[0].split(".")[0]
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
        owner = ref.type
        if ref.root.startswith("static:") and not owner:
            owner = ref.root[len("static:"):]
        self.facts.direct.append(DirectEffect(kind, ref.root, ref.path, owner, ref.resolution,
                                              self.loc(node), text or self.short(node)))

    def direct_lib(self, kind: str, lane: str, target: str, node: Node, text: str) -> None:
        self.facts.direct.append(DirectEffect(kind, lane, target, "", 0, self.loc(node), text))

    def unknown(self, recv: Ref, node: Node, text: str) -> None:
        lane = recv.root if recv.is_trackable else "?"
        self.facts.direct.append(DirectEffect(
            "?", lane, recv.path if recv.is_trackable else "", recv.type, 0, self.loc(node),
            text))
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
            if self.env.is_value_type(dict(self.facts.params).get(name, ""), near=self.near):
                return  # a copy is not a handle
            self.facts.retains.add(name)
            self.facts.escapes.append(EscapeFact("retained", f"param:{name}", holder,
                                                 self.line(node), self.short(node)))
        elif value.root == "self" and not holder.startswith("self"):
            self.facts.retains.add("self")
            self.facts.escapes.append(EscapeFact(
                "retained", "self" if not value.path else f"self.{value.path}", holder,
                self.line(node), self.short(node)))


# ---------------------------------------------------------------- helpers


def rule_res(rule: LibraryRule) -> Res:
    res = _rule_res(rule)
    res.matched = rule
    res.promise = rule.flag("async") or rule.flag("join") or         is_promise_text(str(rule.spec.get("returns") or ""))
    return res


def _rule_res(rule: LibraryRule) -> Res:
    if rule.flag("ignore"):
        return Res(ignore=True)
    if rule.flag("pure") and not rule.effects:
        return Res(pure=True)
    if rule.flag("mutates_receiver") and not rule.effects:
        return Res(mutates_receiver=True)
    if not rule.effects and not rule.flag("sql") and not rule.flag("creates"):
        return Res(pure=True)
    return Res(rule=rule)


def unwrap_promise(env: TypeEnv, info: TypeInfo, near: str) -> TypeInfo:
    text = info.text.strip()
    for wrapper in ("Promise<", "PromiseLike<"):
        if text.startswith(wrapper) and text.endswith(">"):
            return env.type_info(text[len(wrapper):-1], near=near)
    return info


def optional_base(text: str) -> str:
    """`string[] | undefined` -> `string[]`; `readonly Item[]` -> `Item[]`."""
    parts = [p.strip() for p in text.split("|")]
    kept = [p for p in parts if p not in ("undefined", "null")]
    base = kept[0] if len(kept) == 1 else text.strip()
    return base.removeprefix("readonly ").strip()


def strip_generic(text: str) -> str:
    return text.strip().split("<", 1)[0].removesuffix("[]").strip()


def type_candidates(text: str) -> list[str]:
    base = text.strip()
    head = strip_generic(base)
    out = [base, head, head.rsplit(".", 1)[-1]]
    if "<" in base:
        out.append(head + "<*>")
    return list(dict.fromkeys(x for x in out if x))


def literals_of(args_node: Node | None, src: bytes) -> list[str]:
    out: list[str] = []
    for a in (args_node.named_children if args_node is not None else []):
        if a.type == "string":
            out.append("".join(text_of(c, src) for c in a.named_children
                               if c.type == "string_fragment"))
        elif a.type == "template_string" and not any(
                c.type == "template_substitution" for c in a.named_children):
            out.append(text_of(a, src).strip("`"))
        elif a.type == "number":
            out.append(text_of(a, src))
        else:
            out.append("")
    return out


def _pattern_names(pat: Node, src: bytes) -> list[tuple[str, str]]:
    """Locals bound by a destructuring pattern, with the property each reads
    (`{ rows }` -> rows from `rows`; `[a, b]` -> elements, no property)."""
    out: list[tuple[str, str]] = []
    if pat.type == "object_pattern":
        for c in pat.named_children:
            if c.type == "shorthand_property_identifier_pattern":
                out.append((text_of(c, src), text_of(c, src)))
            elif c.type == "pair_pattern":
                key = text_of(c.child_by_field_name("key"), src)
                value = c.child_by_field_name("value")
                if value is not None and value.type == "identifier":
                    out.append((text_of(value, src), key))
                elif value is not None:
                    out.extend((n, "") for n, _p in _pattern_names(value, src))
            elif c.type == "object_assignment_pattern":
                left = c.child_by_field_name("left")
                if left is not None:
                    out.append((text_of(left, src), text_of(left, src)))
            elif c.type == "rest_pattern":
                out.extend((n, "") for n, _p in _pattern_names(c, src))
    elif pat.type in ("array_pattern", "rest_pattern", "assignment_pattern"):
        for c in pat.named_children:
            if c.type == "identifier":
                out.append((text_of(c, src), ""))
            elif c.type.endswith("pattern"):
                out.extend((n, "") for n, _p in _pattern_names(c, src))
    elif pat.type == "identifier":
        out.append((text_of(pat, src), ""))
    return out


def _unwrap_node(n: Node | None) -> Node:
    while n is not None and n.type in UNWRAP and n.named_children:
        n = n.named_children[0]
    assert n is not None
    return n


def _is_accessor_call(obj: Node | None, src: bytes) -> bool:
    """`m.get(k)!`, `m.get(k)!.items`: the receiver of a call is (part of) an
    element looked up in a collection."""
    while obj is not None and (obj.type in UNWRAP and obj.named_children or
                               obj.type in ("member_expression", "subscript_expression")):
        obj = obj.named_children[0] if obj.type in UNWRAP else obj.child_by_field_name("object")
    if obj is None or obj.type != "call_expression":
        return False
    func = obj.child_by_field_name("function")
    return func is not None and func.type == "member_expression" and         text_of(func.child_by_field_name("property"), src) in ACCESSORS


def _is_statement(n: Node) -> bool:
    return n.type.endswith("_statement") or n.type in (
        "statement_block", "else_clause", "switch_body", "switch_case", "switch_default",
        "catch_clause", "finally_clause", "lexical_declaration", "variable_declaration")


def _walk(n: Node | None) -> Iterator[Node]:
    if n is None:
        return
    stack = [n]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(cur.children)


def _index(path: str) -> str:
    if not path:
        return "[]"
    return path if path.endswith("]") else f"{path}[]"


def describe(ref: Ref) -> str:
    return ref.root if not ref.path else f"{ref.root}.{ref.path}"


__all__ = ["MUTATING", "PURE_METHODS", "WALKER_VERSION", "collect_facts", "index_sources"]
