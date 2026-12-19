"""Effect facts for Python, resolution tiers 0 and 1 (spec 8.4, 9).

Walks every function body with the standard-library `ast` and records, in the
function's own frame, what it mutates, which library calls it makes (classified
by `.cdec/effects.yaml`), which owned functions it calls (with the receiver and
arguments, so the fixed point can remap the callee's effects), what it
constructs, and where `self` or a parameter escapes.

Receivers resolve through, in order: the function's own locals (aliases of
`self.x`, parameters, constructed objects), parameter annotations, attribute
types from the class model (tier 1), the file's imports, and the project's
module functions and classes (tier 0). A call that resolves to nothing is an
unknown `?` effect, never pure.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from code_constraints.core.model import Project
from code_constraints.core.sources import SourceTree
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
    join_path,
)
from code_constraints.effects.resolve import UNKNOWN, TypeEnv, TypeInfo
from code_constraints.python.rules_extract import build_import_map, extract_rules

WALKER_VERSION = "py-effects/1"

_SKIP_DIR_NAMES = {"__pycache__", ".venv", "venv", ".tox", "build", "dist", ".git"}

#: Methods that change their receiver in place (spec 9.1 `MUTATING`, plus a few).
MUTATING = frozenset({
    "append", "extend", "insert", "pop", "popitem", "remove", "clear", "update",
    "setdefault", "add", "discard", "sort", "reverse", "appendleft", "extendleft",
    "popleft", "rotate", "difference_update", "intersection_update",
    "symmetric_difference_update", "__setitem__", "__delitem__",
})
#: Methods of str / list / dict / set / tuple that only read.
PURE_METHODS = frozenset({
    "lower", "upper", "strip", "lstrip", "rstrip", "split", "rsplit", "splitlines",
    "join", "startswith", "endswith", "format", "replace", "find", "rfind", "index",
    "count", "encode", "decode", "isdigit", "isalpha", "isalnum", "isspace",
    "isupper", "islower", "title", "capitalize", "casefold", "zfill", "center",
    "ljust", "rjust", "partition", "rpartition", "items", "keys", "values", "copy",
    "union", "intersection", "difference", "symmetric_difference", "issubset",
    "issuperset", "isdisjoint", "removeprefix", "removesuffix", "expandtabs",
    "format_map", "translate", "maketrans", "hex", "isoformat", "strftime",
    "total_seconds", "timestamp", "date", "time", "astimezone", "conjugate",
    "bit_length", "is_integer", "as_integer_ratio", "get",
})
_BUILTIN_TYPES = frozenset({
    "str", "int", "float", "bool", "bytes", "list", "dict", "set", "tuple",
    "frozenset", "bytearray", "complex", "List", "Dict", "Set", "Tuple",
    "FrozenSet", "Sequence", "Mapping", "MutableMapping", "MutableSequence",
    "Iterable", "Iterator", "Optional", "deque", "defaultdict", "OrderedDict",
    "Counter",
})
_DEFERRED = (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_CTOR_NAMES = ("__init__", "__new__", "__post_init__")


@dataclass
class _Module:
    rel: str
    pkg: str  # class prefix (`orders`)
    qn: str  # module prefix (`orders.billing`)
    tree: ast.Module
    origins: dict[str, str]  # local name -> dotted origin
    functions: set[str] = field(default_factory=set)
    classes: set[str] = field(default_factory=set)
    globals: set[str] = field(default_factory=set)
    #: global name -> annotation text or initialiser, for typing module-level
    #: singletons such as `log = logging.getLogger(__name__)`
    global_ann: dict[str, str] = field(default_factory=dict)
    global_init: dict[str, ast.expr] = field(default_factory=dict)


@dataclass
class PythonIndex:
    modules: list[_Module] = field(default_factory=list)
    #: dotted module qn -> module
    by_qn: dict[str, _Module] = field(default_factory=dict)
    #: every module function qn
    functions: set[str] = field(default_factory=set)


def index_sources(root: Path | SourceTree, env: TypeEnv) -> PythonIndex:
    idx = PythonIndex()
    for py_file, rel, module in SourceTree.of(root).files(".py"):
        if any(part in _SKIP_DIR_NAMES for part in module.parts):
            continue
        try:
            source = py_file.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source)
        except (OSError, SyntaxError, ValueError):
            continue
        pkg = ".".join(module.parts[:-1])
        qn = pkg if rel.stem == "__init__" else (f"{pkg}.{rel.stem}" if pkg else rel.stem)
        mod = _Module(rel.as_posix(), pkg, qn, tree, _origins(tree, pkg, rel.stem == "__init__"))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                mod.functions.add(node.name)
                fqn = f"{qn}.{node.name}" if qn else node.name
                idx.functions.add(fqn)
                env.functions[fqn] = ast.unparse(node.returns) if node.returns else ""
            elif isinstance(node, ast.ClassDef):
                mod.classes.add(node.name)
                hints = _ctor_field_hints(node)
                if hints:
                    cls_qn = f"{pkg}.{node.name}" if pkg else node.name
                    env.field_hints.setdefault(cls_qn, {}).update(hints)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for t in targets:
                    if isinstance(t, ast.Name):
                        mod.globals.add(t.id)
                        if isinstance(node, ast.AnnAssign):
                            mod.global_ann[t.id] = ast.unparse(node.annotation)
                        elif isinstance(node, ast.Assign) and len(targets) == 1:
                            mod.global_init[t.id] = node.value
        idx.modules.append(mod)
        idx.by_qn[qn] = mod
    return idx


def collect_facts(
    root: Path | SourceTree, project: Project, env: TypeEnv, lib: EffectsConfig
) -> tuple[dict[str, FunctionFacts], list[Unresolved]]:
    """Facts for every function and method under `root`."""
    idx = index_sources(root, env)
    facts: dict[str, FunctionFacts] = {}
    unresolved: list[Unresolved] = []
    for mod in idx.modules:
        im = build_import_map(mod.tree)
        for node in mod.tree.body:
            if isinstance(node, ast.ClassDef):
                cls_qn = f"{mod.pkg}.{node.name}" if mod.pkg else node.name
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        w = _FunctionWalker(mod, idx, env, lib, member, cls_qn, im)
                        f = w.run()
                        facts.setdefault(f.qn, f)
                        unresolved.extend(w.unresolved)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                w = _FunctionWalker(mod, idx, env, lib, node, "", im)
                f = w.run()
                facts.setdefault(f.qn, f)
                unresolved.extend(w.unresolved)
    return facts, unresolved


def _ctor_field_hints(cls: ast.ClassDef) -> dict[str, str]:
    """`self.f = p` in `__init__`, where `p` is an annotated parameter, types
    the field `f` as `p`'s annotation (tier 1, spec 8.4)."""
    out: dict[str, str] = {}
    for m in cls.body:
        if not (isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name == "__init__"):
            continue
        anns = {a.arg: ast.unparse(a.annotation)
                for a in (*m.args.posonlyargs, *m.args.args, *m.args.kwonlyargs)
                if a.annotation is not None}
        for st in ast.walk(m):
            if isinstance(st, ast.Assign) and len(st.targets) == 1:
                t, v = st.targets[0], st.value
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and                         t.value.id == "self" and isinstance(v, ast.Name) and v.id in anns:
                    out.setdefault(t.attr, anns[v.id])
    return out


def _origins(tree: ast.Module, pkg: str, is_init: bool) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = pkg.split(".") if pkg else []
                up = node.level - 1
                anchor = parts[: len(parts) - up] if up else parts
                base = ".".join([*anchor, *([base] if base else [])])
            for a in node.names:
                out[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.asname:
                    out[a.asname] = a.name
                else:
                    head = a.name.split(".", 1)[0]
                    out.setdefault(head, head)
    return out


# ------------------------------------------------------------------ walker


@dataclass
class _Local:
    ref: Ref
    type: TypeInfo = UNKNOWN


class _FunctionWalker:
    def __init__(
        self,
        mod: _Module,
        idx: PythonIndex,
        env: TypeEnv,
        lib: EffectsConfig,
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
        owner: str,
        im: object,
    ) -> None:
        self.mod, self.idx, self.env, self.lib, self.fn, self.owner = mod, idx, env, lib, fn, owner
        qn_prefix = owner or mod.qn
        self.qn = f"{qn_prefix}.{fn.name}" if qn_prefix else fn.name
        self.unresolved: list[Unresolved] = []
        self._typing_globals: set[str] = set()
        rules = extract_rules(fn.decorator_list, im)  # type: ignore[arg-type]
        decos = {ast.unparse(d) for d in fn.decorator_list}
        self.is_static = "staticmethod" in decos
        self.is_classmethod = "classmethod" in decos
        self.facts = FunctionFacts(
            qn=self.qn,
            name=fn.name,
            owner=owner,
            file=mod.rel,
            line=fn.lineno,
            language="python",
            returns_type=ast.unparse(fn.returns) if fn.returns else "",
            is_static=self.is_static,
            is_constructor=bool(owner) and fn.name in _CTOR_NAMES,
            flavor=_flavor(fn),
            tags={r.name: dict(r.kwargs) for r in rules},
            tag_args={r.name: list(r.args) for r in rules},
        )
        self.locals: dict[str, _Local] = {}
        self.global_names: set[str] = set()
        self.self_name = ""
        self.cls_name = ""
        args = [*fn.args.posonlyargs, *fn.args.args]
        if owner and args and not self.is_static:
            if self.is_classmethod:
                self.cls_name = args[0].arg
            else:
                self.self_name = args[0].arg
            args = args[1:]
        for a in [*args, *fn.args.kwonlyargs]:
            ann = ast.unparse(a.annotation) if a.annotation else ""
            self.facts.params.append((a.arg, ann))
            info = self.env.type_info(ann, near=owner or mod.pkg) if ann else UNKNOWN
            self.locals[a.arg] = _Local(
                Ref(f"param:{a.arg}", "", info.qn or ann, 1 if ann else 0), info
            )
        for va in (fn.args.vararg, fn.args.kwarg):
            if va is not None:
                self.facts.params.append((va.arg, ""))
                self.locals[va.arg] = _Local(Ref(f"param:{va.arg}"))

    # ---------------------------------------------------------- driving

    def run(self) -> FunctionFacts:
        for stmt in self.fn.body:
            self.stmt(stmt)
        return self.facts

    def loc(self, node: ast.AST) -> Loc:
        return Loc(self.mod.rel, getattr(node, "lineno", 0))

    # ---------------------------------------------------------- statements

    def stmt(self, s: ast.stmt) -> None:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self._deferred(s)
            return
        if isinstance(s, (ast.Global, ast.Nonlocal)):
            self.global_names.update(s.names)
            return
        if isinstance(s, ast.Assign):
            value_ref = self.expr(s.value)
            for t in s.targets:
                self.assign(t, s.value, value_ref, s)
            return
        if isinstance(s, ast.AnnAssign):
            value_ref = self.expr(s.value) if s.value is not None else NONE_REF
            if isinstance(s.target, ast.Name):
                ann = ast.unparse(s.annotation)
                info = self.env.type_info(ann, near=self.owner or self.mod.pkg)
                if s.value is not None:
                    self.assign(s.target, s.value, value_ref, s, declared=info)
                else:
                    self.locals[s.target.id] = _Local(Ref("obj", "", info.qn or ann), info)
            elif s.value is not None:
                self.assign(s.target, s.value, value_ref, s)
            return
        if isinstance(s, ast.AugAssign):
            self.expr(s.value)
            if isinstance(s.target, ast.Name):
                # `x += 1` rebinds a local; it changes state only when the name
                # is a declared global or an alias of a field (`items += [x]`).
                name = s.target.id
                if name in self.global_names:
                    self.direct("M", Ref(f"global:{self._mod_qn(name)}"), s)
                else:
                    ref = self.ref_of(s.target)
                    if ref.is_trackable and ref.path:
                        self.direct("M", ref, s)
                return
            self.expr(s.target, store=True)
            self.mutate_target(s.target, s, augmented=True)
            return
        if isinstance(s, ast.Delete):
            for t in s.targets:
                self.expr(t, store=True)
                self.mutate_target(t, s)
            return
        if isinstance(s, (ast.For, ast.AsyncFor)):
            it = self.expr(s.iter)
            self.bind_loop(s.target, s.iter, it)
            for b in (*s.body, *s.orelse):
                self.stmt(b)
            return
        if isinstance(s, (ast.With, ast.AsyncWith)):
            for item in s.items:
                ref = self.expr(item.context_expr)
                if item.optional_vars is not None and isinstance(item.optional_vars, ast.Name):
                    self.locals[item.optional_vars.id] = _Local(
                        Ref("obj", "", ref.type) if ref.is_trackable or ref.type else Ref("obj"),
                        self.type_of_expr(item.context_expr),
                    )
            for b in s.body:
                self.stmt(b)
            return
        if isinstance(s, ast.Return):
            if s.value is not None:
                ref = self.expr(s.value)
                self.facts.returns.append(ref)
                self.escape_if_owner(ref, "returned", "caller", s)
            return
        # Everything else: evaluate expressions, recurse into bodies.
        for name, value in ast.iter_fields(s):
            if isinstance(value, ast.expr):
                self.expr(value)
            elif isinstance(value, list):
                for v in value:
                    if isinstance(v, ast.stmt):
                        self.stmt(v)
                    elif isinstance(v, ast.expr):
                        self.expr(v)
                    elif isinstance(v, (ast.ExceptHandler, ast.match_case)):
                        for b in v.body:
                            self.stmt(b)
            del name

    def _deferred(self, node: ast.AST) -> None:
        """A nested function, lambda or class is not part of this spine (spec
        8.2). If it captures `self`, that is a `captured` escape."""
        if self.self_name and any(
            isinstance(n, ast.Name) and n.id == self.self_name for n in ast.walk(node)
        ):
            self.facts.escapes.append(
                EscapeFact("captured", "self", "closure", getattr(node, "lineno", 0),
                           _first_line(node))
            )

    # ---------------------------------------------------------- assignment

    def assign(
        self,
        target: ast.expr,
        value: ast.expr,
        value_ref: Ref,
        stmt: ast.stmt,
        declared: TypeInfo | None = None,
    ) -> None:
        if isinstance(target, ast.Name):
            name = target.id
            if name in self.global_names or (
                name in self.mod.globals and name not in self.locals and name in self.global_names
            ):
                self.direct("M", Ref(f"global:{self._mod_qn(name)}"), stmt)
                return
            info = declared if declared and declared.known else self.type_of_expr(value)
            ref = value_ref
            if not ref.is_trackable and not ref.is_fresh:
                ref = Ref("obj", "", info.qn or info.text) if info.known else NONE_REF
            if ref.root == "obj" and not ref.type and info.known:
                ref = Ref("obj", ref.path, info.qn or info.text, ref.resolution)
            self.locals[name] = _Local(ref, info)
            return
        if isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                if isinstance(elt, ast.Name):
                    self.locals[elt.id] = _Local(NONE_REF)
                else:
                    self.expr(elt, store=True)
                    self.mutate_target(elt, stmt)
            return
        if isinstance(target, ast.Starred):
            return
        self.expr(target, store=True)
        tref = self.mutate_target(target, stmt)
        # Storing self or a parameter into something that outlives the call.
        if tref is not None and tref.is_trackable:
            self.retain_if_escaping(value_ref, _describe(tref), stmt)

    def mutate_target(
        self, target: ast.expr, stmt: ast.stmt, augmented: bool = False
    ) -> Ref | None:
        ref = self.ref_of(target)
        if not ref.is_trackable:
            return None
        if ref.root.startswith("param:") and not ref.path:
            return None  # rebinding a parameter name
        self.direct("M", ref, stmt)
        return ref

    def bind_loop(self, target: ast.expr, iter_node: ast.expr, it: Ref) -> None:
        if not isinstance(target, ast.Name):
            for n in ast.walk(target):
                if isinstance(n, ast.Name):
                    self.locals[n.id] = _Local(NONE_REF)
            return
        info = self.type_of_expr(iter_node)
        elem = TypeInfo(text="", qn=info.element) if info.element else UNKNOWN
        if it.is_trackable:
            # The element of a field or a parameter is reached through it, so
            # its changes stay attributed to that root (`items[].price`).
            ref = Ref(it.root, _index(it.path), it.type, it.resolution)
        else:
            ref = Ref("obj", "", elem.qn) if elem.qn else NONE_REF
        self.locals[target.id] = _Local(ref, elem)

    # ---------------------------------------------------------- expressions

    def expr(self, node: ast.expr | None, store: bool = False) -> Ref:
        """Evaluate an expression for its effects; return the ref it denotes."""
        if node is None:
            return NONE_REF
        if isinstance(node, _DEFERRED):
            self._deferred(node)
            return NONE_REF
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.Await):
            return self.expr(node.value)
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            if node.value is not None:
                ref = self.expr(node.value)
                self.escape_if_owner(ref, "returned", "consumer", node)
            return NONE_REF
        if isinstance(node, ast.Attribute):
            base = self.expr(node.value)
            ref = self.ref_of(node)
            if not store and ref.root == "self" and ref.path:
                self.facts.reads.append(
                    StateRead("self", ref.path, self.owner, getattr(node, "lineno", 0))
                )
            origin = self._dotted_origin(node)
            if origin in ("os.environ",) and not store:
                self.direct_lib("N", "ambient", "", node, text="os.environ")
            del base
            return ref
        if isinstance(node, ast.Subscript):
            self.expr(node.value)
            self.expr(node.slice)
            return self.ref_of(node)
        if isinstance(node, ast.Name):
            return self.ref_of(node)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            for gen in node.generators:
                it = self.expr(gen.iter)
                self.bind_loop(gen.target, gen.iter, it)
                for cond in gen.ifs:
                    self.expr(cond)
            if isinstance(node, ast.DictComp):
                self.expr(node.key)
                self.expr(node.value)
            else:
                self.expr(node.elt)
            return FRESH_REF
        if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.expr):
                    self.expr(child)
            return FRESH_REF
        if isinstance(node, ast.IfExp):
            self.expr(node.test)
            a = self.expr(node.body)
            self.expr(node.orelse)
            return a
        if isinstance(node, ast.NamedExpr):
            ref = self.expr(node.value)
            self.locals[node.target.id] = _Local(ref, self.type_of_expr(node.value))
            return ref
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                self.expr(child)
        return NONE_REF

    def ref_of(self, node: ast.expr) -> Ref:
        if isinstance(node, ast.Name):
            name = node.id
            if self.self_name and name == self.self_name:
                return Ref("self", "", self.owner, 0)
            if self.cls_name and name == self.cls_name:
                return Ref(f"static:{self.owner}", "", self.owner)
            if name in self.locals:
                return self.locals[name].ref
            if name in self.mod.globals and name not in self.mod.functions:
                return Ref(f"global:{self._mod_qn(name)}", "", self._global_type(name))
            cls_qn = self._class_for_name(name)
            if cls_qn:
                return Ref(f"static:{cls_qn}", "", cls_qn)
            return NONE_REF
        if isinstance(node, ast.Attribute):
            base = self.ref_of(node.value)
            if base.is_trackable:
                return base.child(node.attr)
            return NONE_REF
        if isinstance(node, ast.Subscript):
            base = self.ref_of(node.value)
            if base.is_trackable:
                return Ref(base.root, _index(base.path), base.type, base.resolution)
            return NONE_REF
        if isinstance(node, ast.Starred):
            return self.ref_of(node.value)
        return NONE_REF

    # ---------------------------------------------------------- types

    def type_at(self, ref: Ref, local: _Local | None = None) -> TypeInfo:
        """The type of the value a ref denotes, walking attribute types (tier 1)."""
        if ref.root == "self":
            cur = TypeInfo(text=self.owner, qn=self.owner)
        elif ref.root.startswith("static:"):
            q = ref.root[len("static:"):]
            cur = TypeInfo(text=q, qn=q)
            if not ref.path:
                return TypeInfo(text=q, qn="")  # the class object itself
        elif local is not None and not ref.path and local.type.known:
            return local.type
        else:
            cur = root_type(self.env, ref.type, self.owner or self.mod.pkg)
        for raw in ref.path.split(".") if ref.path else []:
            seg = raw.split("[", 1)[0]
            if seg:
                if not cur.qn:
                    # A library type: a rule's `returns:` types its members.
                    rule = self.lib.match(f"{cur.text}.{seg}") if cur.text else None
                    if rule is None or not rule.spec.get("returns"):
                        return UNKNOWN
                    cur = root_type(self.env, str(rule.spec["returns"]), self.owner or self.mod.pkg)
                    continue
                cur = self.env.attribute_type(cur.qn, seg)
            if raw.endswith("]"):
                cur = TypeInfo(text="", qn=cur.element) if cur.element else UNKNOWN
        return cur

    def type_of_expr(self, node: ast.expr | None) -> TypeInfo:
        if node is None:
            return UNKNOWN
        if isinstance(node, ast.Await):
            return self.type_of_expr(node.value)
        if isinstance(node, ast.Name):
            local = self.locals.get(node.id)
            ref = self.ref_of(node)
            return self.type_at(ref, local)
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            ref = self.ref_of(node)
            if ref.is_trackable:
                return self.type_at(ref)
            return UNKNOWN
        if isinstance(node, ast.Call):
            res = self._resolve(node, dry=True)
            if res.constructs:
                return root_type(self.env, res.constructs)
            for t in res.targets:
                info = self.env.return_type(t)
                if info.known:
                    if info.text and not info.qn and not info.element:
                        return TypeInfo(text=self._qualify(info.text), qn="")
                    return info
            if res.returns:
                return root_type(self.env, res.returns, self.owner or self.mod.pkg)
            if res.external_ctor:
                return TypeInfo(text=res.external_ctor, qn="")
            return UNKNOWN
        return UNKNOWN

    # ---------------------------------------------------------- calls

    def call(self, node: ast.Call) -> Ref:
        res = self._resolve(node)
        # Receiver and arguments are evaluated first (evaluation order).
        recv_ref = NONE_REF
        if isinstance(node.func, ast.Attribute):
            recv_ref = self.expr(node.func.value)
        args = [self.expr(a) for a in node.args]
        kwargs = {kw.arg: self.expr(kw.value) for kw in node.keywords if kw.arg}
        for kw in node.keywords:
            if kw.arg is None:
                self.expr(kw.value)
        text = _call_text(node)

        if res.external_ctor and not res.ignore:
            self.facts.constructions.append(
                Construction(res.external_ctor.rsplit(".", 1)[-1], "", node.lineno, False)
            )
        if res.ignore or res.pure:
            return FRESH_REF if res.constructs or res.external_ctor else NONE_REF
        if res.rule is not None:
            self.apply_rule(res.rule, node, recv_ref, args, text)
            if res.rule.flag("creates"):
                return Ref("obj", "", res.rule.lane)
            ret = self._external_return(res)
            return ret
        if res.mutates_receiver:
            if recv_ref.is_trackable:
                self.direct("M", recv_ref, node, text=text)
                for a in args:
                    self.retain_if_escaping(a, _describe(recv_ref), node)
            return NONE_REF
        if res.targets or res.constructs:
            receiver = Ref("fresh") if res.constructs else (res.receiver or recv_ref)
            cs = CallSite(
                line=node.lineno,
                text=text,
                targets=list(res.targets),
                receiver=receiver,
                args=args,
                kwargs=kwargs,
                constructs=res.constructs,
                open_world=res.open_world,
                resolution=res.resolution,
            )
            self.facts.calls.append(cs)
            if res.constructs:
                self.facts.constructions.append(
                    Construction(res.constructs.rsplit(".", 1)[-1], res.constructs, node.lineno, True)
                )
            if res.open_world:
                self.unknown(receiver, node, text)
            for a in (*args, *kwargs.values()):
                self.escape_if_owner(a, "argument", cs.targets[0] if cs.targets else text, node)
            if receiver.root == "self" and receiver.path and not res.constructs:
                pass
            if res.constructs:
                return Ref("fresh", "", res.constructs)
            return self._returned_ref(res, receiver, args, kwargs)
        if res.external_ctor:
            for a in args:
                self.escape_if_owner(a, "argument", res.external_ctor, node)
            return Ref("fresh", "", res.external_ctor)
        # Unresolved: `?` on the receiver, never pure.
        self.unknown(recv_ref, node, text)
        for a in (*args, *kwargs.values()):
            self.escape_if_owner(a, "argument", text, node)
        return Ref("obj") if recv_ref.is_trackable else NONE_REF

    def _returned_ref(
        self, res: _Resolution, receiver: Ref, args: list[Ref], kwargs: dict[str, Ref]
    ) -> Ref:
        info = UNKNOWN
        for t in res.targets:
            info = self.env.return_type(t)
            if info.known:
                break
        return Ref("obj", "", info.qn or info.text, res.resolution)

    def _external_return(self, res: _Resolution) -> Ref:
        return Ref("obj", "", "")

    def apply_rule(
        self, rule: LibraryRule, node: ast.Call, recv: Ref, args: list[Ref], text: str
    ) -> None:
        literals = [_literal(a) for a in node.args]
        target = render_target(str(rule.spec.get("target") or ""), literals)
        lane = render_target(rule.lane, literals) if rule.lane else _default_lane(text)
        kinds = list(rule.effects)
        if rule.flag("sql"):
            sql = next((x for x in literals if x), "")
            kind, table = sql_kind(sql) if sql else ("?", "")
            kinds = [kind] if kind != "?" else (kinds or ["?"])
            if table:
                target = table
        if rule.flag("mutates_receiver") and recv.is_trackable:
            self.direct("M", recv, node, text=text)
        for kind in kinds:
            if kind == "M" and not rule.lane:
                if recv.is_trackable:
                    self.direct("M", recv, node, text=text)
                continue
            if kind == "N":
                self.direct_lib("N", "ambient", "", node, text=text)
            else:
                self.direct_lib(kind, lane, target, node, text=text)
        if rule.flag("publishes") or "E" in kinds:
            for a in args:
                self.escape_if_owner(a, "published", lane, node)

    # ---------------------------------------------------------- resolution

    def _resolve(self, node: ast.Call, dry: bool = False) -> _Resolution:
        func = node.func
        if isinstance(func, ast.Name):
            return self._resolve_name(func.id, node)
        if isinstance(func, ast.Attribute):
            return self._resolve_attribute(func, node)
        return _Resolution()

    def _resolve_name(self, name: str, node: ast.Call) -> _Resolution:
        if name in self.locals:
            return _Resolution()  # calling a callable value: unknown
        if self.cls_name and name == self.cls_name:
            return self._construct(self.owner, 1)
        if name in self.mod.functions:
            return _Resolution(targets=[f"{self.mod.qn}.{name}" if self.mod.qn else name])
        if name in self.mod.classes:
            qn = f"{self.mod.pkg}.{name}" if self.mod.pkg else name
            return self._construct(qn, 0)
        origin = self.mod.origins.get(name)
        if origin:
            owned = self._owned_dotted(origin)
            if owned is not None:
                return owned
            rule = self.lib.match(origin, name)
            if rule is not None:
                return _with_ctor(_rule_resolution(rule), origin, name)
            if name[:1].isupper():
                return _Resolution(external_ctor=origin)
            return _Resolution()
        rule = self.lib.match(name)
        if rule is not None:
            return _with_ctor(_rule_resolution(rule), name, name)
        cls_qn = self.env.resolve_class_name(name, near=self.owner or self.mod.pkg)
        if cls_qn and name[:1].isupper():
            return self._construct(cls_qn, 1)
        if name[:1].isupper():
            return _Resolution(external_ctor=name)
        return _Resolution()

    def _resolve_attribute(self, func: ast.Attribute, node: ast.Call) -> _Resolution:
        attr = func.attr
        value = func.value
        # super().m()
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "super"
            and self.owner
        ):
            targets: list[str] = []
            for parent in self.env.parents.get(self.owner, []):
                t, _ = self.env.dispatch(parent, attr)
                targets.extend(x for x in t if x not in targets)
            if targets:
                return _Resolution(
                    targets=targets[:1], receiver=Ref("self", "", self.owner), resolution=1
                )
            return _Resolution(pure=attr in _CTOR_NAMES)
        # module.function / module.Class
        dotted = self._dotted_origin(func)
        if dotted and not self._is_value(value):
            owned = self._owned_dotted(dotted)
            if owned is not None:
                return owned
            rule = self.lib.match(dotted)
            if rule is not None:
                return _with_ctor(_rule_resolution(rule), dotted, attr)
            # `Cls.method()` on a project class
            head = self._dotted_origin(value) if isinstance(value, ast.Attribute) else (
                value.id if isinstance(value, ast.Name) else ""
            )
            cls_qn = self._class_for_name(head) if head and "." not in head else ""
            if cls_qn:
                targets, open_world = self.env.dispatch(cls_qn, attr)
                if targets:
                    return _Resolution(targets=targets, receiver=Ref(f"static:{cls_qn}", "", cls_qn),
                                       resolution=1, open_world=False)
            if attr[:1].isupper():
                return _Resolution(external_ctor=dotted)
            return _Resolution()
        recv = self.ref_of(value)
        local = self.locals.get(value.id) if isinstance(value, ast.Name) else None
        info = self.type_at(recv, local) if recv.is_trackable or recv.root.startswith("static:") else (
            self.type_of_expr(value)
        )
        path_text = ast.unparse(func)
        candidates: list[str] = []
        if info.qn:
            candidates.append(f"{info.qn}.{attr}")
        if info.text:
            candidates.append(f"{self._qualify(info.text)}.{attr}")
            candidates.append(f"{_strip_generic(info.text)}.{attr}")
        candidates.append(path_text)
        rule = self.lib.match(*candidates)
        if rule is not None:
            r = _rule_resolution(rule)
            r.resolution = 1 if info.known else 0
            return r
        if info.qn:
            targets, open_world = self.env.dispatch(info.qn, attr)
            if targets or open_world:
                return _Resolution(targets=targets, receiver=recv, open_world=open_world,
                                   resolution=1)
        text = _strip_generic(info.text).rsplit(".", 1)[-1] if info.text else ""
        if info.element or text in _BUILTIN_TYPES or isinstance(
            value, (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set, ast.Tuple)
        ):
            if attr in MUTATING:
                return _Resolution(mutates_receiver=True)
            return _Resolution(pure=True)
        if not info.known:
            if attr in MUTATING and recv.is_trackable:
                return _Resolution(mutates_receiver=True)
            if attr in PURE_METHODS:
                return _Resolution(pure=True)
        return _Resolution()

    def _construct(self, cls_qn: str, resolution: int) -> _Resolution:
        init = self.env.method_owner(cls_qn, "__init__")
        targets = [f"{init}.__init__"] if init else []
        return _Resolution(targets=targets, constructs=cls_qn, resolution=resolution)

    def _owned_dotted(self, dotted: str) -> _Resolution | None:
        """A dotted origin naming a project module function or class."""
        if dotted in self.idx.functions:
            return _Resolution(targets=[dotted])
        cls_qn = self._class_from_dotted(dotted)
        if cls_qn:
            return self._construct(cls_qn, 0)
        return None

    def _class_from_dotted(self, dotted: str) -> str:
        if dotted in self.env.classes:
            return dotted
        mod, _, name = dotted.rpartition(".")
        if mod in self.idx.by_qn and name in self.idx.by_qn[mod].classes:
            pkg = self.idx.by_qn[mod].pkg
            qn = f"{pkg}.{name}" if pkg else name
            return qn if qn in self.env.classes else ""
        return ""

    def _class_for_name(self, name: str) -> str:
        if name in self.mod.classes:
            qn = f"{self.mod.pkg}.{name}" if self.mod.pkg else name
            return qn if qn in self.env.classes else ""
        origin = self.mod.origins.get(name)
        if origin:
            return self._class_from_dotted(origin)
        return ""

    def _is_value(self, node: ast.expr) -> bool:
        """True when `node` denotes a runtime value (self, a local, a parameter)
        rather than a module or class name."""
        while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
            node = node.func if isinstance(node, ast.Call) else node.value
        if isinstance(node, ast.Name):
            n = node.id
            return n == self.self_name or n in self.locals or (
                n in self.mod.globals and n not in self.mod.classes
            )
        return True

    def _dotted_origin(self, node: ast.expr) -> str:
        parts: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if not isinstance(cur, ast.Name):
            return ""
        head = cur.id
        if head in self.locals or head == self.self_name:
            return ""
        base = self.mod.origins.get(head)
        if base is None:
            if head in self.mod.classes:
                base = f"{self.mod.pkg}.{head}" if self.mod.pkg else head
            else:
                return ""
        return ".".join([base, *reversed(parts)])

    def _qualify(self, type_text: str) -> str:
        head = _strip_generic(type_text)
        if not head:
            return ""
        first, dot, rest = head.partition(".")
        origin = self.mod.origins.get(first)
        if origin:
            return origin + dot + rest
        return head

    def _global_type(self, name: str) -> str:
        """The declared or initialised type of a module global, as text."""
        if name in self.mod.global_ann:
            return self._qualify(self.mod.global_ann[name])
        init = self.mod.global_init.get(name)
        if init is None or name in self._typing_globals:
            return ""
        self._typing_globals.add(name)
        try:
            info = self.type_of_expr(init)
        finally:
            self._typing_globals.discard(name)
        return info.qn or info.text

    def _mod_qn(self, name: str) -> str:
        return f"{self.mod.qn}.{name}" if self.mod.qn else name

    # ---------------------------------------------------------- recording

    def direct(self, kind: str, ref: Ref, node: ast.AST, text: str = "") -> None:
        lane = ref.root
        owner = ref.type if lane in ("self", "obj") or lane.startswith(("param:", "static:")) else ""
        if lane.startswith("static:") and not owner:
            owner = lane[len("static:"):]
        self.facts.direct.append(
            DirectEffect(kind, lane, ref.path, owner, ref.resolution, self.loc(node),
                         text or _first_line(node))
        )

    def direct_lib(self, kind: str, lane: str, target: str, node: ast.AST, text: str = "") -> None:
        self.facts.direct.append(
            DirectEffect(kind, lane, target, "", 0, self.loc(node), text or _first_line(node))
        )

    def unknown(self, recv: Ref, node: ast.Call, text: str) -> None:
        lane = recv.root if recv.is_trackable else "?"
        self.facts.direct.append(
            DirectEffect("?", lane, recv.path if recv.is_trackable else "", recv.type, 0,
                         self.loc(node), text)
        )
        self.unresolved.append(Unresolved(self.qn, text, node.lineno))

    def escape_if_owner(self, ref: Ref, kind: str, holder: str, node: ast.AST) -> None:
        if ref.root == "self":
            what = "self" if not ref.path else f"self.{ref.path}"
            self.facts.escapes.append(
                EscapeFact(kind, what, holder, getattr(node, "lineno", 0), _first_line(node))
            )

    def retain_if_escaping(self, value: Ref, holder: str, node: ast.AST) -> None:
        """`self.last = planner` retains the parameter `planner`; `other.x = self`
        retains self."""
        if value.root.startswith("param:") and not value.path:
            name = value.root[len("param:"):]
            if holder.startswith(f"param:{name}"):
                return
            if self.env.is_value_type(dict(self.facts.params).get(name, "")):
                return  # an int or a str is a value, not a handle
            self.facts.retains.add(name)
            self.facts.escapes.append(
                EscapeFact("retained", f"param:{name}", holder, getattr(node, "lineno", 0),
                           _first_line(node))
            )
        elif value.root == "self" and not holder.startswith("self"):
            self.facts.retains.add("self")
            self.facts.escapes.append(
                EscapeFact("retained", "self" if not value.path else f"self.{value.path}",
                           holder, getattr(node, "lineno", 0), _first_line(node))
            )


@dataclass
class _Resolution:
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
    #: a library rule's `returns:` type, for typing what the call gives back
    returns: str = ""
    #: the library rule that classified the call, structural ones included
    #: (`async`, `guard`, `step`): read by the ESD, never by the summaries
    matched: LibraryRule | None = None


def _rule_resolution(rule: LibraryRule) -> _Resolution:
    res = _rule_resolution_inner(rule)
    res.returns = str(rule.spec.get("returns") or "")
    res.matched = rule
    return res


def _rule_resolution_inner(rule: LibraryRule) -> _Resolution:
    if rule.flag("ignore"):
        return _Resolution(ignore=True)
    if rule.flag("pure") and not rule.effects:
        return _Resolution(pure=True)
    if rule.flag("mutates_receiver") and not rule.effects:
        return _Resolution(mutates_receiver=True)
    if not rule.effects and not rule.flag("sql") and not rule.flag("creates"):
        # Structural rules (join, guard, context, async without effects) carry
        # no effect of their own.
        return _Resolution(pure=True)
    return _Resolution(rule=rule)


def _with_ctor(res: _Resolution, dotted: str, name: str) -> _Resolution:
    """A capitalised callee classified by a library rule is still a constructor
    for `@no_instantiation` (`Decimal("1")`, `ValueError(...)`)."""
    if name[:1].isupper() and not res.ignore and not res.constructs:
        res.external_ctor = dotted
    return res


def root_type(env: TypeEnv, text: str, near: str = "") -> TypeInfo:
    """The type of a root object from what a `Ref` carries: a project class
    qualified name, or an annotation as written (`list[Item]`)."""
    if not text:
        return UNKNOWN
    if text in env.classes:
        return TypeInfo(text=text, qn=text)
    return env.type_info(text, near=near)


def _flavor(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    gen = any(
        isinstance(n, (ast.Yield, ast.YieldFrom))
        for n in _walk_own(fn)
    )
    if isinstance(fn, ast.AsyncFunctionDef):
        return "async_generator" if gen else "async"
    return "generator" if gen else "sync"


def _walk_own(fn: ast.AST):  # type: ignore[no-untyped-def]
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        n = stack.pop()
        if isinstance(n, _DEFERRED):
            continue
        yield n
        stack.extend(ast.iter_child_nodes(n))


def _index(path: str) -> str:
    if not path:
        return "[]"
    return path if path.endswith("]") else f"{path}[]"


def _describe(ref: Ref) -> str:
    return ref.root if not ref.path else f"{ref.root}.{ref.path}"


def _strip_generic(text: str) -> str:
    """`Optional[Session]`, `Session | None`, `Session[str]` -> `Session`."""
    t = text.strip().strip("'\"")
    for opt in ("Optional[", "typing.Optional["):
        if t.startswith(opt) and t.endswith("]"):
            t = t[len(opt):-1].strip()
    if "|" in t and "[" not in t:
        parts = [p.strip() for p in t.split("|") if p.strip() not in ("None", "")]
        t = parts[0] if len(parts) == 1 else ""
    for sep in ("[", "<"):
        t = t.split(sep, 1)[0]
    return t.strip()


def _literal(node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int)):
        return str(node.value)
    return ""


def _call_text(node: ast.Call) -> str:
    try:
        func = ast.unparse(node.func)
    except Exception:  # noqa: BLE001
        func = "<call>"
    return f"{func}()"


def _first_line(node: ast.AST) -> str:
    try:
        text = ast.unparse(node)
    except Exception:  # noqa: BLE001
        return ""
    line = text.splitlines()[0] if text else ""
    return line if len(line) <= 80 else line[:77] + "..."


def _default_lane(text: str) -> str:
    head = text.split("(", 1)[0]
    parts = head.split(".")
    if parts and parts[0] == "self" and len(parts) > 2:
        return parts[1]
    return parts[0] if parts else "?"


__all__ = ["MUTATING", "PURE_METHODS", "WALKER_VERSION", "collect_facts", "join_path"]
