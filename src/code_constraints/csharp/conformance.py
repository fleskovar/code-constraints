"""Body-level conformance analysis for C# (`cdec enforce`, Engine B).

Re-parses C# source with tree-sitter and inspects method/constructor bodies for
violations of architectural-rule tags. Reuses the shared recognizer in
`rules_extract` so the set of "what is a rule" stays identical to the UML parser.

Unlike the Python analyzer, construction detection is precise: it keys off the
`object_creation_expression` / `array_creation_expression` node kinds rather than
guessing from the callee name. Field reassignment (`immutable`) is matched on
`this.<field>` member access and bare assignment to a known field outside the
constructor.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import tree_sitter_c_sharp
from tree_sitter import Language, Node, Parser

from code_constraints.core.model import Class, Project, RuleAnnotation
from code_constraints.core.sources import SourceTree
from code_constraints.csharp.rules_extract import extract_rules, using_has_shim
from code_constraints.enforce.model import Finding

if TYPE_CHECKING:
    from code_constraints.enforce.stateless import StatelessSpec

_LANG = Language(tree_sitter_c_sharp.language())
_PARSER = Parser(_LANG)

CTOR_RULE = "no-instantiation"
FACTORY_RULE = "factory"
IMMUTABLE_RULE = "immutable"

_CLASS_LIKE = {
    "class_declaration",
    "interface_declaration",
    "struct_declaration",
    "record_declaration",
    "record_struct_declaration",
}
_SKIP_DIR_NAMES = {"bin", "obj", ".git", "packages", "TestResults"}


def analyze(root: Path | SourceTree, project: Project) -> list[Finding]:
    project_classes = {cls.name for cls in project.iter_classes()}
    factory_index = _factory_index(project)
    classes = {cls.qualified_name: cls for cls in project.iter_classes()}

    findings: list[Finding] = []
    for cs_file, rel, _ in SourceTree.of(root).files(".cs"):
        if any(part in _SKIP_DIR_NAMES for part in cs_file.parts):
            continue
        try:
            source = cs_file.read_bytes()
        except OSError:
            continue
        tree = _PARSER.parse(source)
        shim = using_has_shim(tree.root_node, source)
        for cls_node, qn, short_name in _iter_classes(tree.root_node, source):
            _analyze_class(
                cls_node, qn, short_name, rel.as_posix(), source, shim,
                project_classes, factory_index, findings, model_cls=classes.get(qn),
            )
    return findings


def _analyze_class(
    cls_node: Node,
    class_qn: str,
    class_name: str,
    file: str,
    source: bytes,
    shim: bool,
    project_classes: set[str],
    factory_index: dict[str, set[str]],
    out: list[Finding],
    *,
    model_cls: Class | None = None,
) -> None:
    from code_constraints.core.traits import member_rules, yaml_rules

    crules = _rule_map(cls_node, source, shim)
    if model_cls is not None:
        crules.update(yaml_rules(model_cls.rules))
    class_noinst = _allow_set(crules[CTOR_RULE]) if CTOR_RULE in crules else None
    is_immutable = IMMUTABLE_RULE in crules
    field_names = _field_names(cls_node, source)

    body = cls_node.child_by_field_name("body")
    if body is None:
        return
    for member in body.named_children:
        if member.type not in ("method_declaration", "constructor_declaration"):
            continue
        is_ctor = member.type == "constructor_declaration"
        mrules = _rule_map(member, source, shim)
        mrules.update(member_rules(model_cls, _member_name(member, source)))
        noinst_allow: set[str] | None
        if CTOR_RULE in mrules:
            noinst_allow = _allow_set(mrules[CTOR_RULE])
        else:
            noinst_allow = class_noinst
        name = _member_name(member, source)
        body_nodes = _body_nodes(member)

        for callee, line in _constructions(body_nodes, source):
            is_construction = callee in project_classes or callee[:1].isupper()
            if noinst_allow is not None and is_construction and callee not in noinst_allow:
                out.append(
                    Finding(
                        rule=CTOR_RULE,
                        qualified_name=class_qn,
                        message=(
                            f"'{class_qn}.{name}' is tagged [NoInstantiation] but "
                            f"constructs '{callee}'."
                        ),
                        detail=f"{name}->{callee}",
                        file=file,
                        line=line,
                    )
                )
            designated = factory_index.get(callee)
            if designated is not None and class_name not in designated:
                allowed = ", ".join(sorted(designated)) or "(none)"
                out.append(
                    Finding(
                        rule=FACTORY_RULE,
                        qualified_name=class_qn,
                        message=(
                            f"'{class_qn}.{name}' constructs '{callee}' outside its "
                            f"designated factory ({allowed})."
                        ),
                        detail=f"{name}->{callee}",
                        file=file,
                        line=line,
                    )
                )

        if is_immutable and not is_ctor:
            for field_name, line in _field_assignments(body_nodes, field_names, source):
                out.append(
                    Finding(
                        rule=IMMUTABLE_RULE,
                        qualified_name=class_qn,
                        message=(
                            f"'{class_qn}' is [Immutable] but '{name}' reassigns field "
                            f"'{field_name}' outside the constructor."
                        ),
                        detail=f"{name}.{field_name}",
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
            for created in _str_list(_get_kwarg(rule.kwargs, "creates")):
                idx.setdefault(created, set()).add(cls.name)
    return idx


def _iter_classes(root: Node, source: bytes) -> list[tuple[Node, str, str]]:
    results: list[tuple[Node, str, str]] = []
    file_scoped: str | None = None
    for child in root.named_children:
        if child.type == "namespace_declaration":
            _collect_ns(child, "", source, results)
        elif child.type == "file_scoped_namespace_declaration":
            name_node = child.child_by_field_name("name")
            file_scoped = _text(name_node, source) if name_node else "anon"
        elif child.type in _CLASS_LIKE:
            _collect_class(child, file_scoped or "", source, results)
    return results


def _collect_ns(
    node: Node, parent_qn: str, source: bytes, results: list[tuple[Node, str, str]]
) -> None:
    name_node = node.child_by_field_name("name")
    name = _text(name_node, source) if name_node else "anon"
    qn = name if not parent_qn else f"{parent_qn}.{name}"
    body = node.child_by_field_name("body")
    if body is None:
        return
    for child in body.named_children:
        if child.type == "namespace_declaration":
            _collect_ns(child, qn, source, results)
        elif child.type in _CLASS_LIKE:
            _collect_class(child, qn, source, results)


def _collect_class(
    node: Node, package_qn: str, source: bytes, results: list[tuple[Node, str, str]]
) -> None:
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return
    name = _text(name_node, source)
    qn = f"{package_qn}.{name}" if package_qn else name
    results.append((node, qn, name))


def _rule_map(node: Node, source: bytes, shim: bool) -> dict[str, RuleAnnotation]:
    return {r.name: r for r in extract_rules(node, source, shim)}


def _allow_set(rule: RuleAnnotation | None) -> set[str]:
    if rule is None:
        return set()
    return _str_list(_get_kwarg(rule.kwargs, "allow"))


def _get_kwarg(kwargs: dict[str, str], name: str) -> str:
    """Case-insensitive kwarg lookup (C# uses PascalCase `Allow`/`Creates`)."""
    for k, v in kwargs.items():
        if k.lower() == name.lower():
            return v
    return ""


def _str_list(source_text: str) -> set[str]:
    """Pull quoted strings out of a C# array literal, e.g.
    'new[] { "List" }' -> {"List"}. Tolerant: returns {} on no match."""
    if not source_text:
        return set()
    return set(re.findall(r'"([^"]*)"', source_text))


def _member_name(node: Node, source: bytes) -> str:
    name_node = node.child_by_field_name("name")
    return _text(name_node, source) if name_node else "<ctor>"


def _body_nodes(method: Node) -> list[Node]:
    """The block and/or arrow-expression body of a method, excluding its
    attribute_list (so a `new[] { ... }` inside `[NoInstantiation(...)]` is
    never mistaken for a construction)."""
    out: list[Node] = []
    seen: set[int] = set()
    # For arrow-bodied methods the "body" field IS the arrow_expression_clause,
    # so guard against collecting it twice.
    block = method.child_by_field_name("body")
    if block is not None:
        out.append(block)
        seen.add(block.id)
    for c in method.children:
        if c.type == "arrow_expression_clause" and c.id not in seen:
            out.append(c)
    return out


def _constructions(body_nodes: list[Node], source: bytes) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    stack = list(body_nodes)
    while stack:
        n = stack.pop()
        if n.type in ("object_creation_expression", "array_creation_expression"):
            name = _type_name(n.child_by_field_name("type"), source)
            if name:
                out.append((name, n.start_point[0] + 1))
        stack.extend(n.children)
    return out


def _type_name(type_node: Node | None, source: bytes) -> str:
    if type_node is None:
        return ""
    text = _text(type_node, source)
    text = text.split("<", 1)[0]
    return text.rsplit(".", 1)[-1].strip()


_CREATIONS = ("object_creation_expression", "implicit_object_creation_expression")


def is_member_init(n: Node) -> bool:
    """`A = x` in `new T { A = x }`, also nested: `A` is a member of the new
    object, whatever the class that holds the code declares with that name. In an
    array initializer, `{ a = x }` is a real assignment."""
    holder = n.parent
    if holder is None or holder.type != "initializer_expression" or holder.parent is None:
        return False
    return holder.parent.type in (*_CREATIONS, "assignment_expression")


def _field_assignments(
    body_nodes: list[Node], field_names: set[str], source: bytes
) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    stack = list(body_nodes)
    while stack:
        n = stack.pop()
        if n.type == "assignment_expression" and not is_member_init(n):
            field = _assign_target_field(n.child_by_field_name("left"), field_names, source)
            if field:
                out.append((field, n.start_point[0] + 1))
        stack.extend(n.children)
    return out


def _assign_target_field(
    left: Node | None, field_names: set[str], source: bytes
) -> str | None:
    if left is None:
        return None
    if left.type == "member_access_expression":
        obj = left.child_by_field_name("expression")
        name = left.child_by_field_name("name")
        if obj is not None and obj.type == "this" and name is not None:
            return _text(name, source)
    if left.type == "identifier":
        text = _text(left, source)
        if text in field_names:
            return text
    return None


def _field_names(cls_node: Node, source: bytes) -> set[str]:
    names: set[str] = set()
    body = cls_node.child_by_field_name("body")
    if body is None:
        return names
    for member in body.named_children:
        if member.type == "field_declaration":
            decl = next(
                (c for c in member.named_children if c.type == "variable_declaration"),
                None,
            )
            if decl is None:
                continue
            for d in decl.named_children:
                if d.type == "variable_declarator":
                    nn = d.child_by_field_name("name")
                    if nn is not None:
                        names.add(_text(nn, source))
        elif member.type == "property_declaration":
            nn = member.child_by_field_name("name")
            if nn is not None:
                names.add(_text(nn, source))
    return names


def _text(node: Node | None, source: bytes) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


# ---------------------------------------------------------------- @stateless


def member_kinds(root: Path | SourceTree) -> dict[tuple[str, str], str]:
    """What the model cannot tell about a C# member, keyed by (class qn, name):

    * `const`    — a `const` field, static and unchangeable (the model shows it
      readonly but not static, since `static` is implicit);
    * `constant` — a static property with a getter only (`{ get; }`);
    * `computed` — a property with no backing field (`=> expr`, or accessors
      that all have bodies): it holds nothing.
    """
    kinds: dict[tuple[str, str], str] = {}
    for cs_file, rel, _ in SourceTree.of(root).files(".cs"):
        if any(part in _SKIP_DIR_NAMES for part in cs_file.parts):
            continue
        try:
            source = cs_file.read_bytes()
        except OSError:
            continue
        tree = _PARSER.parse(source)
        for cls_node, qn, _ in _iter_classes(tree.root_node, source):
            body = cls_node.child_by_field_name("body")
            if body is None:
                continue
            for member in body.named_children:
                kind_names = _member_kind(member, source)
                for name, kind in kind_names:
                    kinds[(qn, name)] = kind
    return kinds


def _modifier_words(node: Node, source: bytes) -> set[str]:
    return {_text(c, source) for c in node.children if c.type == "modifier"}


def _member_kind(member: Node, source: bytes) -> list[tuple[str, str]]:
    if member.type == "field_declaration":
        if "const" not in _modifier_words(member, source):
            return []
        decl = next((c for c in member.named_children if c.type == "variable_declaration"), None)
        if decl is None:
            return []
        return [
            (_text(d.child_by_field_name("name"), source), "const")
            for d in decl.named_children
            if d.type == "variable_declarator" and d.child_by_field_name("name") is not None
        ]
    if member.type != "property_declaration":
        return []
    name = _member_name(member, source)
    accessors = _accessors(member)
    if not accessors:
        # `int X => expr;`: an arrow expression and no accessor list.
        if any(c.type == "arrow_expression_clause" for c in member.named_children):
            return [(name, "computed")]
        return []
    if all(_accessor_has_body(a) for a in accessors):
        return [(name, "computed")]
    words = {_accessor_word(a, source) for a in accessors}
    if "static" in _modifier_words(member, source) and words == {"get"}:
        return [(name, "constant")]
    return []


def _accessors(prop: Node) -> list[Node]:
    acc = prop.child_by_field_name("accessors") or next(
        (c for c in prop.named_children if c.type == "accessor_list"), None
    )
    if acc is None:
        return []
    return [c for c in acc.named_children if c.type == "accessor_declaration"]


def _accessor_has_body(accessor: Node) -> bool:
    return any(c.type in ("block", "arrow_expression_clause") for c in accessor.named_children)


def _accessor_word(accessor: Node, source: bytes) -> str:
    for c in accessor.children:
        word = _text(c, source)
        if word in ("get", "set", "init"):
            return word
    return ""


def _class_nodes(root: Path | SourceTree) -> dict[str, tuple[Node, bytes, str]]:
    """Every class-like declaration: qn -> (node, file bytes, relative file)."""
    out: dict[str, tuple[Node, bytes, str]] = {}
    for cs_file, rel, _ in SourceTree.of(root).files(".cs"):
        if any(part in _SKIP_DIR_NAMES for part in cs_file.parts):
            continue
        try:
            source = cs_file.read_bytes()
        except OSError:
            continue
        tree = _PARSER.parse(source)
        for cls_node, qn, _ in _iter_classes(tree.root_node, source):
            out[qn] = (cls_node, source, rel.as_posix())
    return out


def stateless_body(root: Path | SourceTree, project: Project, targets: dict[str, "StatelessSpec"]) -> list[Finding]:
    """The state a `[Stateless]` class's members create or change, outside its
    constructors: an assignment, `++`/`--`, or an in-place call (`_xs.Add(x)`)
    on one of its fields, a write to a static field through the class name, and
    (init mode) a `Lazy<T>` field, which is a cache. Methods and property
    accessors of project base classes count too, prefixed with the base's name."""
    from code_constraints.enforce.stateless import MUTATING_METHODS, project_bases

    nodes = _class_nodes(root)
    by_qn = {c.qualified_name: c for c in project.iter_classes()}
    by_short: dict[str, list] = {}
    for c in by_qn.values():
        by_short.setdefault(c.name, []).append(c)
    mutating = MUTATING_METHODS["csharp"]

    out: list[Finding] = []
    for qn, spec in targets.items():
        cls = by_qn.get(qn)
        if cls is None or qn not in nodes:
            continue
        owners = [cls, *project_bases(cls, by_short)]
        fields = {a.name for o in owners for a in o.attributes}
        class_names = {o.name for o in owners}
        if spec.mode == "init":
            for attr in cls.attributes:
                if not attr.is_static and attr.type.replace(" ", "").startswith(("Lazy<", "System.Lazy<")):
                    node, _, file = nodes[qn]
                    out.append(
                        Finding(
                            rule="stateless",
                            qualified_name=qn,
                            message=(
                                f"'{qn}' is {spec.label()} but field '{attr.name}' is a "
                                f"Lazy<T>: a cache filled after construction."
                            ),
                            file=file,
                            line=node.start_point[0] + 1,
                            detail=f"cache:{attr.name}",
                        )
                    )
        seen: set[str] = set()
        for owner in owners:
            if owner.qualified_name not in nodes:
                continue
            node, source, file = nodes[owner.qualified_name]
            prefix = "" if owner is cls else f"{owner.name}."
            for name, body_nodes in _stateful_members(node, source):
                if name in seen:
                    continue  # overridden by a nearer class
                seen.add(name)
                for fld, line, what in _member_writes(body_nodes, fields, class_names, mutating, source):
                    out.append(
                        Finding(
                            rule="stateless",
                            qualified_name=qn,
                            message=f"'{qn}' is {spec.label()} but '{prefix}{name}' {what} '{fld}'.",
                            file=file,
                            line=line,
                            detail=f"{prefix}{name}.{fld}",
                        )
                    )
    return out


def _stateful_members(cls_node: Node, source: bytes) -> list[tuple[str, list[Node]]]:
    """(name, body nodes) of each member that runs after construction: the
    methods, operators and property/indexer accessors (`Value.set`)."""
    body = cls_node.child_by_field_name("body")
    if body is None:
        return []
    out: list[tuple[str, list[Node]]] = []
    for member in body.named_children:
        if member.type in ("method_declaration", "operator_declaration"):
            out.append((_member_name(member, source), _body_nodes(member)))
        elif member.type in ("property_declaration", "indexer_declaration"):
            prop = _member_name(member, source) if member.type == "property_declaration" else "this[]"
            arrow = [c for c in member.named_children if c.type == "arrow_expression_clause"]
            if arrow:
                out.append((f"{prop}.get", arrow))
            for acc in _accessors(member):
                bodies = [c for c in acc.named_children if c.type in ("block", "arrow_expression_clause")]
                if bodies:
                    out.append((f"{prop}.{_accessor_word(acc, source) or 'get'}", bodies))
    return out


def _member_writes(
    body_nodes: list[Node],
    fields: set[str],
    class_names: set[str],
    mutating: frozenset[str],
    source: bytes,
) -> list[tuple[str, int, str]]:
    out: list[tuple[str, int, str]] = []
    seen: set[str] = set()

    def add(target: Node | None, line: int, what: str) -> None:
        fld = _rooted_field(target, fields, class_names, source)
        if fld and fld not in seen:
            seen.add(fld)
            out.append((fld, line, what))

    stack = list(body_nodes)
    while stack:
        n = stack.pop()
        line = n.start_point[0] + 1
        if n.type == "assignment_expression" and not is_member_init(n):
            add(n.child_by_field_name("left"), line, "writes")
        elif n.type in ("prefix_unary_expression", "postfix_unary_expression"):
            text = _text(n, source)
            if "++" in text or "--" in text:
                operand = next(iter(n.named_children), None)
                add(operand, line, "increments or decrements")
        elif n.type == "invocation_expression":
            fn = n.child_by_field_name("function")
            if fn is not None and fn.type == "member_access_expression":
                method = fn.child_by_field_name("name")
                if method is not None and _text(method, source) in mutating:
                    add(fn.child_by_field_name("expression"), line, f"changes ({_text(method, source)})")
        stack.extend(n.children)
    return sorted(out, key=lambda r: r[1])


def _rooted_field(
    node: Node | None, fields: set[str], class_names: set[str], source: bytes
) -> str | None:
    """The field of the receiver (or the static field of the class) that an
    expression such as `_xs`, `this._xs[k]`, `_b.V` or `Registry.Hits` starts at."""
    chain: list[Node] = []
    while node is not None and node.type in ("member_access_expression", "element_access_expression"):
        chain.append(node)
        node = node.child_by_field_name("expression")
    if node is None:
        return None
    first_name = None
    if chain and chain[-1].type == "member_access_expression":
        name_node = chain[-1].child_by_field_name("name")
        first_name = _text(name_node, source) if name_node is not None else None
    if node.type == "this":
        return first_name if first_name in fields else None
    if node.type == "identifier":
        text = _text(node, source)
        if text in class_names:
            return first_name if first_name in fields else None
        if text in fields:
            return text
    return None
