"""Recognise constraint tags on TypeScript classes, methods and functions.

Two carriers, both gated so that an unrelated decorator or comment never
counts as a tag:

* a **decorator** whose name was imported from the shim module (a module
  specifier whose last segment is `cdec-rules` or `cdec_rules`, with or without
  an extension), on a class or a method:

      import { spine, pure } from "./cdec-rules";
      import * as cdec from "../cdec-rules";

      class Game {
        @spine({ name: "Game loop", allow: ["world.*"], locked: true })
        tick(dt: number) { ... }
        @cdec.pure
        score() { ... }
      }

* an **annotation comment** directly above the declaration, as in Lua and
  Odin. A free function cannot carry a decorator in TypeScript, so this is the
  way to tag one:

      //@cdec spine(name = "Request loop", forbid = ["exposure"])
      export async function serve() { ... }

An object-literal argument becomes keyword arguments; positional arguments
stay positional. Values are kept as source text, as the Python and C#
extractors keep them, so `allow: ["a", "b"]` reads like `allow=["a", "b"]`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tree_sitter import Node

from code_constraints.core.annotations import rules_from_comments
from code_constraints.core.model import RuleAnnotation
from code_constraints.core.rules import by_python_name

_SHIM_STEMS = frozenset({"cdec-rules", "cdec_rules"})
_EXT_RE = re.compile(r"\.(?:[cm]?[jt]s|tsx|jsx)$")


@dataclass
class ShimImports:
    # local name -> exported shim name, for `import { x as y } from "./cdec-rules"`
    named: dict[str, str] = field(default_factory=dict)
    # namespace aliases, for `import * as cdec from "./cdec-rules"`
    namespaces: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.named or self.namespaces)


def _text(node: Node | None, source: bytes) -> str:
    if node is None:
        return ""
    return source[node.start_byte : node.end_byte].decode("utf-8", "replace")


def _is_shim(specifier: str) -> bool:
    last = specifier.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return _EXT_RE.sub("", last) in _SHIM_STEMS or specifier == "code-constraints/rules"


def shim_imports(root: Node, source: bytes) -> ShimImports:
    """The names a file imports from the shim module."""
    out = ShimImports()
    for stmt in root.children:
        if stmt.type != "import_statement":
            continue
        spec = next((c for c in stmt.children if c.type == "string"), None)
        if spec is None or not _is_shim(_text(spec, source).strip("'\"`")):
            continue
        clause = next((c for c in stmt.children if c.type == "import_clause"), None)
        if clause is None:
            continue
        for part in clause.children:
            if part.type == "namespace_import":
                ident = next((c for c in part.children if c.type == "identifier"), None)
                if ident is not None:
                    out.namespaces.add(_text(ident, source))
            elif part.type == "named_imports":
                for item in part.children:
                    if item.type != "import_specifier":
                        continue
                    idents = [c for c in item.children if c.type == "identifier"]
                    if idents:
                        out.named[_text(idents[-1], source)] = _text(idents[0], source)
    return out


_IMPORTS_CACHE: dict[tuple[int, int], ShimImports] = {}


def imports_for(node: Node, source: bytes) -> ShimImports:
    """The shim imports of the file that holds `node` (cached per parse)."""
    root = node
    while root.parent is not None:
        root = root.parent
    key = (id(source), root.end_byte)
    hit = _IMPORTS_CACHE.get(key)
    if hit is None:
        if len(_IMPORTS_CACHE) > 256:
            _IMPORTS_CACHE.clear()
        hit = _IMPORTS_CACHE[key] = shim_imports(root, source)
    return hit


def _decorator_rule(dec: Node, source: bytes, imports: ShimImports) -> RuleAnnotation | None:
    expr = next((c for c in dec.children if c.type != "@"), None)
    if expr is None:
        return None
    call_args: Node | None = None
    if expr.type == "call_expression":
        call_args = expr.child_by_field_name("arguments")
        expr = expr.child_by_field_name("function") or expr
    if expr.type == "identifier":
        exported = imports.named.get(_text(expr, source))
    elif expr.type == "member_expression":
        obj = expr.child_by_field_name("object")
        prop = expr.child_by_field_name("property")
        exported = _text(prop, source) if _text(obj, source) in imports.namespaces else None
    else:
        exported = None
    spec = by_python_name(exported) if exported else None
    if spec is None:
        return None
    args: list[str] = []
    kwargs: dict[str, str] = {}
    for a in call_args.named_children if call_args is not None else []:
        if a.type == "object":
            for pair in a.named_children:
                if pair.type == "pair":
                    key = _text(pair.child_by_field_name("key"), source).strip("'\"")
                    kwargs[key] = _text(pair.child_by_field_name("value"), source)
                elif pair.type == "shorthand_property_identifier":
                    kwargs[_text(pair, source)] = _text(pair, source)
        elif a.type != "comment":
            args.append(_text(a, source))
    return RuleAnnotation(name=spec.id, args=args, kwargs=kwargs)


def _comment_rules(node: Node, source: bytes) -> list[RuleAnnotation]:
    """`@cdec` comments on the lines directly above `node` (or above the
    `export` statement that holds it)."""
    while node.parent is not None and node.parent.type in ("export_statement",):
        node = node.parent
    texts: list[str] = []
    expected = node.start_point[0] - 1
    current = node.prev_sibling
    while current is not None and current.type in ("comment", "decorator"):
        if current.type == "decorator":
            current = current.prev_sibling
            continue
        if current.end_point[0] != expected:
            break
        text = _text(current, source)
        texts.append(text.removesuffix("*/"))
        expected = current.start_point[0] - 1
        current = current.prev_sibling
    texts.reverse()
    return rules_from_comments(texts)


def member_rules(member: Node, source: bytes, imports: ShimImports) -> list[RuleAnnotation]:
    """The tags of a class member, a class, or a function declaration."""
    decorators: list[Node] = [c for c in member.children if c.type == "decorator"]
    # A method's decorators are the siblings right before it in the class body.
    prev = member.prev_sibling
    while prev is not None and prev.type in ("decorator", "comment"):
        if prev.type == "decorator":
            decorators.insert(0, prev)
        prev = prev.prev_sibling
    if member.parent is not None and member.parent.type == "export_statement":
        decorators = [c for c in member.parent.children if c.type == "decorator"] + decorators
    out: list[RuleAnnotation] = []
    if imports:
        for dec in decorators:
            rule = _decorator_rule(dec, source, imports)
            if rule is not None:
                out.append(rule)
    seen = {r.name for r in out}
    out.extend(r for r in _comment_rules(member, source) if r.name not in seen)
    return out


__all__ = ["ShimImports", "imports_for", "member_rules", "shim_imports"]
