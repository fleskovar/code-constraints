"""Body-level conformance analysis for Python (`cdec enforce`, Engine B).

Re-parses Python source with `ast` and inspects method bodies for violations of
architectural-rule tags. Reuses the shared recognizer in `rules_extract` so the
set of "what is a rule" stays identical to the UML parser.

Detection is heuristic — there is no type resolution at parse time:
  * `no-instantiation` flags a call whose callee matches a project class or is
    Capitalised (PEP8), unless the type is listed in `allow`.
  * `factory` flags construction of a `creates`-listed type outside its
    designated factory class.
  * `immutable` flags assignment to `self.<field>` outside `__init__`.
The `allow` kwarg is the documented escape hatch for false positives.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from code_constraints.core.model import Class, Project, RuleAnnotation
from code_constraints.core.sources import SourceTree
from code_constraints.enforce.model import Finding
from code_constraints.python.rules_extract import ImportMap, build_import_map, extract_rules

if TYPE_CHECKING:
    from code_constraints.core.traits import TraitIndex
    from code_constraints.enforce.stateless import StatelessSpec

CTOR_RULE = "no-instantiation"
FACTORY_RULE = "factory"
IMMUTABLE_RULE = "immutable"


def analyze(root: Path | SourceTree, project: Project) -> list[Finding]:
    from code_constraints.core.traits import TraitIndex

    qn_by_name = {cls.name: cls.qualified_name for cls in project.iter_classes()}
    project_classes = set(qn_by_name)
    factory_index = _factory_index(project)
    # Traits from rules.yaml: the model's classes carry them; free functions
    # are not in the model, so they come from the index.
    classes = {cls.qualified_name: cls for cls in project.iter_classes()}
    index = TraitIndex.of(project)

    findings: list[Finding] = []
    for py_file, rel, module in SourceTree.of(root).files(".py"):
        try:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, SyntaxError):
            continue
        im = build_import_map(tree)
        _analyze_module(
            tree, rel.as_posix(), _module_qn(module.as_posix()), im, qn_by_name, project_classes, factory_index, findings,
            classes=classes, index=index,
        )
    return findings


def _analyze_module(
    tree: ast.Module,
    file: str,
    module: str,
    im: ImportMap,
    qn_by_name: dict[str, str],
    project_classes: set[str],
    factory_index: dict[str, set[str]],
    out: list[Finding],
    *,
    classes: dict[str, Class] | None = None,
    index: TraitIndex | None = None,
) -> None:
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            _analyze_class(
                node, file, im, qn_by_name, project_classes, factory_index, out,
                classes=classes or {},
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            frules = _rule_map(node.decorator_list, im)
            if index is not None:
                fqn = f"{module}.{node.name}" if module else node.name
                frules.update({r.name: r for r in index.for_function(fqn)})
            _analyze_function(
                node,
                file=file,
                owner_qn=node.name,
                owner_class_name=None,
                noinst_allow=_allow_set(frules.get(CTOR_RULE)) if CTOR_RULE in frules else None,
                immutable=False,
                project_classes=project_classes,
                factory_index=factory_index,
                out=out,
            )


def _analyze_class(
    cls: ast.ClassDef,
    file: str,
    im: ImportMap,
    qn_by_name: dict[str, str],
    project_classes: set[str],
    factory_index: dict[str, set[str]],
    out: list[Finding],
    *,
    classes: dict[str, Class] | None = None,
) -> None:
    from code_constraints.core.traits import member_rules, yaml_rules

    crules = _rule_map(cls.decorator_list, im)
    class_qn = qn_by_name.get(cls.name, cls.name)
    model_cls = (classes or {}).get(class_qn)
    if model_cls is not None:
        crules.update(yaml_rules(model_cls.rules))
    class_noinst = _allow_set(crules[CTOR_RULE]) if CTOR_RULE in crules else None
    is_immutable = IMMUTABLE_RULE in crules

    for member in cls.body:
        if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        frules = _rule_map(member.decorator_list, im)
        frules.update(member_rules(model_cls, member.name))
        noinst_allow: set[str] | None
        if CTOR_RULE in frules:
            noinst_allow = _allow_set(frules[CTOR_RULE])
        else:
            noinst_allow = class_noinst
        _analyze_function(
            member,
            file=file,
            owner_qn=class_qn,
            owner_class_name=cls.name,
            noinst_allow=noinst_allow,
            immutable=is_immutable,
            project_classes=project_classes,
            factory_index=factory_index,
            out=out,
        )


def _analyze_function(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    file: str,
    owner_qn: str,
    owner_class_name: str | None,
    noinst_allow: set[str] | None,
    immutable: bool,
    project_classes: set[str],
    factory_index: dict[str, set[str]],
    out: list[Finding],
) -> None:
    for callee, line in _constructions(func):
        is_construction = callee in project_classes or (callee[:1].isupper())
        if noinst_allow is not None and is_construction and callee not in noinst_allow:
            out.append(
                Finding(
                    rule=CTOR_RULE,
                    qualified_name=owner_qn,
                    message=(
                        f"'{owner_qn}.{func.name}' is tagged @no_instantiation but "
                        f"constructs '{callee}'."
                    ),
                    detail=f"{func.name}->{callee}",
                    file=file,
                    line=line,
                )
            )
        designated = factory_index.get(callee)
        if designated is not None and owner_class_name not in designated:
            allowed = ", ".join(sorted(designated)) or "(none)"
            out.append(
                Finding(
                    rule=FACTORY_RULE,
                    qualified_name=owner_qn,
                    message=(
                        f"'{owner_qn}.{func.name}' constructs '{callee}' outside its "
                        f"designated factory ({allowed})."
                    ),
                    detail=f"{func.name}->{callee}",
                    file=file,
                    line=line,
                )
            )

    if immutable and func.name != "__init__":
        for field_name, line in _self_assignments(func):
            out.append(
                Finding(
                    rule=IMMUTABLE_RULE,
                    qualified_name=owner_qn,
                    message=(
                        f"'{owner_qn}' is @immutable but '{func.name}' reassigns field "
                        f"'self.{field_name}' outside __init__."
                    ),
                    detail=f"{func.name}.{field_name}",
                    file=file,
                    line=line,
                )
            )


def _factory_index(project: Project) -> dict[str, set[str]]:
    """Created-type name -> set of class names designated to construct it."""
    idx: dict[str, set[str]] = {}
    for cls in project.iter_classes():
        rule_sources = list(cls.rules) + [r for op in cls.operations for r in op.rules]
        for rule in rule_sources:
            if rule.name != FACTORY_RULE:
                continue
            for created in _str_list(rule.kwargs.get("creates", "")):
                idx.setdefault(created, set()).add(cls.name)
    return idx


def _module_qn(file: str) -> str:
    """The dotted module of a file, as the effects engine names it:
    `app/svc.py` -> `app.svc`, `app/__init__.py` -> `app`."""
    parts = file.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _rule_map(decorator_list: list[ast.expr], im: ImportMap) -> dict[str, RuleAnnotation]:
    return {r.name: r for r in extract_rules(decorator_list, im)}


def _allow_set(rule: RuleAnnotation | None) -> set[str]:
    if rule is None:
        return set()
    return _str_list(rule.kwargs.get("allow", ""))


def _str_list(source_text: str) -> set[str]:
    """Parse a Python list/tuple literal of strings into a set, e.g.
    "['list', 'dict']" -> {"list", "dict"}. Tolerant: returns {} on anything
    it can't interpret."""
    if not source_text:
        return set()
    try:
        value = ast.literal_eval(source_text)
    except (ValueError, SyntaxError):
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(v) for v in value}
    return {str(value)}


def _constructions(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for stmt in func.body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                name = _callee_name(node.func)
                if name:
                    out.append((name, getattr(node, "lineno", 0)))
    return out


def _callee_name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _self_assignments(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for stmt in func.body:
        for node in ast.walk(stmt):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for target in targets:
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                ):
                    out.append((target.attr, getattr(node, "lineno", 0)))
    return out


# ---------------------------------------------------------------- @stateless

#: The methods that run while the object is built. A write to the receiver
#: there is initialisation; anywhere else it is a change of state.
CONSTRUCTION = frozenset({"__init__", "__new__", "__post_init__"})

#: Decorators that keep a cache between calls: state, in every mode.
_CACHE_DECORATORS = frozenset(
    {"functools.cached_property", "functools.cache", "functools.lru_cache"}
)
_DATACLASS = frozenset({"dataclasses.dataclass"})


def _class_nodes(root: Path | SourceTree, project: Project) -> dict[str, tuple[ast.ClassDef, str, dict[str, str]]]:
    """Every top-level class of the project: qn -> (node, file, import origins)."""
    by_place = {
        (c.location.file, c.name): c.qualified_name
        for c in project.iter_classes()
        if c.location is not None
    }
    out: dict[str, tuple[ast.ClassDef, str, dict[str, str]]] = {}
    for py_file, rel, module in SourceTree.of(root).files(".py"):
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            continue
        origins = _import_origins(tree)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                qn = by_place.get((rel.as_posix(), node.name))
                if qn is not None:
                    out[qn] = (node, rel.as_posix(), origins)
    return out


def _import_origins(tree: ast.Module) -> dict[str, str]:
    """Local name -> the dotted name it was imported as (`ft` -> `functools`,
    `cache` -> `functools.cache`)."""
    origins: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    origins[alias.asname] = alias.name
                else:
                    top = alias.name.split(".", 1)[0]
                    origins[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                origins[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return origins


def _dotted(expr: ast.expr, origins: dict[str, str]) -> str:
    """The imported dotted name an expression refers to, or "" when it is not an import."""
    if isinstance(expr, ast.Call):
        expr = expr.func
    parts: list[str] = []
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if not isinstance(expr, ast.Name) or expr.id not in origins:
        return ""
    return ".".join([origins[expr.id], *reversed(parts)])


def member_kinds(root: Path | SourceTree, project: Project) -> dict[tuple[str, str], str]:
    """What the model cannot tell about a Python member, keyed by (class qn, name):
    `instance` for an annotation in the class body that declares a field of each
    instance, which the model shows as static: any annotation without a value
    (`limit: int`, PEP 526), and every annotation of a dataclass. `ClassVar`
    annotations stay class-level."""
    kinds: dict[tuple[str, str], str] = {}
    for qn, (node, _, origins) in _class_nodes(root, project).items():
        is_dataclass = any(_dotted(d, origins) in _DATACLASS for d in node.decorator_list)
        for stmt in node.body:
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and "ClassVar" not in ast.unparse(stmt.annotation)
                and (is_dataclass or stmt.value is None)
            ):
                kinds[(qn, stmt.target.id)] = "instance"
    return kinds


def stateless_body(root: Path | SourceTree, project: Project, targets: dict[str, StatelessSpec]) -> list[Finding]:
    """The state a `@stateless` class's methods create or change: writes to the
    receiver outside construction, in-place changes of its fields, writes to
    class-level values anywhere, and cache decorators. The methods of project
    base classes count too, prefixed with the base's name."""
    from code_constraints.enforce.stateless import MUTATING_METHODS, project_bases

    nodes = _class_nodes(root, project)
    by_short: dict[str, list] = {}
    for c in project.iter_classes():
        by_short.setdefault(c.name, []).append(c)
    by_qn = {c.qualified_name: c for c in project.iter_classes()}

    out: list[Finding] = []
    for qn, spec in targets.items():
        cls = by_qn.get(qn)
        if cls is None or qn not in nodes:
            continue
        seen_methods: set[str] = set()
        for owner in [cls, *project_bases(cls, by_short)]:
            if owner.qualified_name not in nodes:
                continue
            node, file, origins = nodes[owner.qualified_name]
            prefix = "" if owner is cls else f"{owner.name}."
            for member in node.body:
                if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if member.name in seen_methods:
                    continue  # overridden by a nearer class
                seen_methods.add(member.name)
                for detail, line, what in _method_state(
                    member, owner.name, origins, MUTATING_METHODS["python"]
                ):
                    out.append(
                        Finding(
                            rule="stateless",
                            qualified_name=qn,
                            message=f"'{qn}' is {spec.label()} but '{prefix}{member.name}' {what}.",
                            file=file,
                            line=line,
                            detail=detail if detail.startswith("cache:") else prefix + detail,
                        )
                    )
    return out


def _method_state(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    class_name: str,
    origins: dict[str, str],
    mutating: frozenset[str],
) -> list[tuple[str, int, str]]:
    """(detail, line, what it does) for each way one method holds state."""
    out: list[tuple[str, int, str]] = []
    for dec in func.decorator_list:
        if _dotted(dec, origins) in _CACHE_DECORATORS:
            out.append((f"cache:{func.name}", dec.lineno, "keeps a cache between calls"))

    params = func.args.posonlyargs + func.args.args
    first = params[0].arg if params else ""
    is_classmethod = any(
        isinstance(d, ast.Name) and d.id == "classmethod" for d in func.decorator_list
    )
    is_static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in func.decorator_list)
    receiver = "" if is_static or is_classmethod else first
    class_refs = {class_name} | ({first} if is_classmethod else set())
    constructing = func.name in CONSTRUCTION

    def root_field(expr: ast.expr) -> tuple[str, str] | None:
        """(root name, first field) of `root.field[...].x`, or None."""
        chain = expr
        field_name = ""
        while isinstance(chain, (ast.Attribute, ast.Subscript)):
            if isinstance(chain, ast.Attribute):
                field_name = chain.attr
            chain = chain.value
        if isinstance(chain, ast.Name) and field_name:
            return chain.id, field_name
        return None

    def classify(target: ast.expr, line: int, verb: str) -> None:
        found = root_field(target)
        if found is None:
            return
        name, fld = found
        if name in class_refs:
            out.append((f"{func.name}.{fld}", line, f"{verb} class-level '{fld}'"))
        elif name == receiver and receiver and not constructing:
            out.append((f"{func.name}.{fld}", line, f"{verb} field 'self.{fld}' after construction"))

    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                for leaf in _targets(t):
                    classify(leaf, node.lineno, "writes")
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
            classify(node.target, node.lineno, "writes")
        elif isinstance(node, ast.Delete):
            for t in node.targets:
                classify(t, node.lineno, "deletes from")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in mutating
            and isinstance(node.func.value, (ast.Attribute, ast.Subscript))
        ):
            classify(node.func.value, node.lineno, f"changes ({node.func.attr})")
    return _dedupe_state(out)


def _targets(target: ast.expr) -> list[ast.expr]:
    if isinstance(target, (ast.Tuple, ast.List)):
        return [leaf for elt in target.elts for leaf in _targets(elt)]
    if isinstance(target, ast.Starred):
        return _targets(target.value)
    return [target]


def _dedupe_state(rows: list[tuple[str, int, str]]) -> list[tuple[str, int, str]]:
    seen: set[str] = set()
    out = []
    for row in rows:
        if row[0] not in seen:
            seen.add(row[0])
            out.append(row)
    return out


def field_types(root: Path | SourceTree, project: Project, qns: Iterable[str]) -> dict[str, dict[str, str]]:
    """qn -> the declared type of each instance field of that class, where the
    model has none: the annotation of the constructor parameter assigned to it
    directly (`self.repo = repo` with `repo: Repo`). The tree is read once for
    all the classes."""
    nodes = _class_nodes(root, project)
    return {qn: _init_field_types(nodes[qn][0]) for qn in qns if qn in nodes}


def _init_field_types(node: ast.ClassDef) -> dict[str, str]:
    out: dict[str, str] = {}
    for member in node.body:
        if not isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) or member.name not in CONSTRUCTION:
            continue
        params = member.args.posonlyargs + member.args.args + member.args.kwonlyargs
        if not params:
            continue
        receiver = params[0].arg
        annotations = {p.arg: ast.unparse(p.annotation) for p in params[1:] if p.annotation is not None}
        for stmt in ast.walk(member):
            if isinstance(stmt, ast.AnnAssign) and _is_receiver_attr(stmt.target, receiver):
                out.setdefault(stmt.target.attr, ast.unparse(stmt.annotation))  # type: ignore[union-attr]
            elif isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Name):
                for target in stmt.targets:
                    if _is_receiver_attr(target, receiver) and stmt.value.id in annotations:
                        out.setdefault(target.attr, annotations[stmt.value.id])  # type: ignore[union-attr]
    return out


def _is_receiver_attr(target: ast.expr, receiver: str) -> bool:
    return (
        isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == receiver
    )
