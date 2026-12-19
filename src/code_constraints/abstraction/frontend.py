"""The front end of the abstraction engine: index, normalize, and find the outputs.

One front end serves every language. It reads a tree-sitter tree, and the profile of
the language (`profiles.json`) maps node types to the roles of the method: a function,
a class, a return, an `if`, a side effect. The engine knows no node type, so the Odin
port (`cdec-odin/src/abstraction`) interprets the same file and gives the same result.

The method is in docs/ABSTRACTION_CANDIDATES.md. In short, for each function, method
and class it makes a `Unit` with a signature key and a normalized token stream (stage 1),
and on request the outputs of a function: each return, raise, yield and side effect,
with its path conditions and its backward slice (stage 2).
"""

from __future__ import annotations

import itertools
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any

from tree_sitter import Language, Node, Parser

from code_constraints.core.sources import SourceFile, SourceTree

Key = tuple[int, int, str]
Spec = dict[str, Any]
Sel = str | list[str]


def key(node: Node) -> Key:
    """The identity of a node. A tree-sitter node is a new object on each access."""
    return node.start_byte, node.end_byte, node.type


@cache
def _document() -> dict[str, Any]:
    text = resources.files("code_constraints.abstraction").joinpath("profiles.json").read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


def languages() -> list[str]:
    return [name for name in _document() if not name.startswith("_") and name != "common"]


@cache
def profile(lang: str) -> Spec:
    """The profile of a language, with `extends` and the common tables merged in."""
    doc = _document()
    if lang not in languages():
        raise ValueError(f"no abstraction profile for {lang!r}; supported: {', '.join(languages())}")
    own = dict(doc[lang])
    base = dict(doc[own.pop("extends")]) if "extends" in own else {}
    return {**doc["common"], **base, **own}


@cache
def _grammar(name: str) -> Language:
    import tree_sitter_c_sharp
    import tree_sitter_julia
    import tree_sitter_lua
    import tree_sitter_odin
    import tree_sitter_python
    import tree_sitter_typescript

    grammars = {
        "python": tree_sitter_python.language,
        "csharp": tree_sitter_c_sharp.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "svelte": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
        "odin": tree_sitter_odin.language,
        "lua": tree_sitter_lua.language,
        "julia": tree_sitter_julia.language,
    }
    return Language(grammars[name]())


def script_only(data: bytes) -> bytes:
    """The `<script>` bodies of a Svelte file. Every other byte becomes a space, and the
    newlines stay, so that a node keeps the line and the byte offset of the file."""
    out = bytearray(b if b in (10, 13) else 32 for b in data)
    lower = data.lower()
    at = 0
    while (start := lower.find(b"<script", at)) >= 0:
        after = start + len(b"<script")
        if after < len(lower) and (chr(lower[after]).isalnum() or lower[after] in b"_-"):
            at = after
            continue
        body = lower.find(b">", after)
        if body < 0:
            break
        end = lower.find(b"</script", body + 1)
        if end < 0:
            break
        out[body + 1:end] = data[body + 1:end]
        at = end + len(b"</script")
    return bytes(out)


# ---------- the files of a source tree ----------

def _sort_key(rel: str) -> tuple[str, ...]:
    # `PurePath.__lt__`: part by part, without case on Windows.
    parts = rel.split("/")
    return tuple(p.lower() for p in parts) if sys.platform == "win32" else tuple(parts)


def source_files(tree: SourceTree, spec: Spec) -> list[SourceFile]:
    """The files of the language in the folders of `tree`, sorted by location. The
    skip rules are the rules of the parsers."""
    found: dict[Path, SourceFile] = {}
    # The longest path comes last, so the innermost folder wins.
    for folder in sorted(tree.folders, key=lambda f: len(f.parts)):
        for path in _folder_files(folder, spec):
            found[path] = SourceFile(path, path.relative_to(tree.root), path.relative_to(folder))
    return sorted(found.values(), key=lambda f: _sort_key(f.rel.as_posix()))


def _folder_files(root: Path, spec: Spec) -> list[Path]:
    skip_dirs = set(spec.get("skip_dirs", ()))
    if any(part in skip_dirs for part in root.parts):
        return []
    suffixes = tuple(spec["grammar"])
    skip_names = set(spec.get("skip_names", ()))
    skip_suffixes = tuple(spec.get("skip_suffixes", ()))
    found: list[Path] = []
    stack = [root]
    while stack:
        folder = stack.pop()
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir() and not entry.is_symlink():
                if entry.name not in skip_dirs:
                    stack.append(entry)
                continue
            name = entry.name.lower() if sys.platform == "win32" else entry.name
            if entry.name in skip_names or not name.endswith(suffixes) or name.endswith(skip_suffixes):
                continue
            found.append(entry)
    return found


def grammar_of(spec: Spec, rel: str) -> str:
    name = rel.lower() if sys.platform == "win32" else rel
    grammars: dict[str, str] = spec["grammar"]
    return next(g for suffix, g in grammars.items() if name.endswith(suffix))


# ---------- the model ----------

@dataclass(frozen=True)
class Output:
    """One observable output of a function: a return, a raise, a yield or a side effect.

    `conditions` are the normalized path conditions. `tokens` are the normalized backward
    slice plus the output. `guard` is true for a raise or a trivial return under a
    condition, with no computation before it. `text` is the source form for the report.
    """

    kind: str
    conditions: tuple[str, ...]
    tokens: tuple[str, ...]
    guard: bool
    text: str
    lineno: int


@dataclass(eq=False)
class Unit:
    """One function, method or class. `returns` and `params` are the signature key: the
    type texts ("?" when absent), or "class" and the member names of a class."""

    qualname: str
    path: str
    lineno: int
    kind: str
    returns: str
    params: tuple[str, ...]
    tokens: tuple[str, ...]
    node: Node = field(repr=False)
    spec: Spec = field(repr=False)
    frontend: Frontend = field(repr=False)
    ctx: Context = field(repr=False)


@dataclass
class Context:
    """The facts about one unit subtree that the normalizer needs."""

    declaring: set[Key] = field(default_factory=set)  # identifiers that bind a local
    defnames: set[Key] = field(default_factory=set)  # names of functions and classes
    members: set[Key] = field(default_factory=set)  # member names (`.x`), kept as they are
    skipped: set[Key] = field(default_factory=set)  # docstrings


@dataclass(frozen=True)
class Cond:
    """A path condition. `kind` is test, foreach, case or catch. `parts` are the nodes
    that the condition reads: the test, or the header of the loop, case or catch."""

    kind: str
    node: Node
    parts: tuple[Node, ...]
    polarity: bool
    labels: tuple[Node, ...] = ()

    def ident(self) -> tuple[str, Key, bool]:
        return self.kind, key(self.node), self.polarity

    def flipped(self) -> Cond:
        return Cond(self.kind, self.node, self.parts, not self.polarity, self.labels)


@dataclass(frozen=True)
class Atom:
    """What a definition renders: an optional leading token and some nodes."""

    prefix: str | None
    parts: tuple[Node, ...]
    ident: Key


@dataclass(frozen=True, eq=False)
class Def:
    """A statement that binds or changes a local name."""

    order: int
    atom: Atom
    conditions: tuple[Cond, ...]
    uses: frozenset[str]


Site = tuple[str, Node | None, tuple[Cond, ...], Node | None, str]  # kind, value, conds, stmt, text


def backward_slice(
    defs: dict[str, list[Def]],
    names: Callable[[Iterable[Node]], set[str]],
    value: Node | None,
    conds: tuple[Cond, ...],
    site: Key | None,
) -> list[Def]:
    """The definitions that `value` and `conds` depend on, in source order."""
    # ponytail: flow-insensitive. Each definition of a name counts, also one that a later
    # definition overwrites. Upgrade path: reaching definitions on a CFG.
    todo = names([value] if value is not None else []).union(*(names(c.parts) for c in conds))
    done: set[str] = set()
    found: dict[int, Def] = {}
    while todo:
        name = todo.pop()
        done.add(name)
        for item in defs.get(name, ()):
            if item.order not in found and item.atom.ident != site:
                found[item.order] = item
                todo |= (item.uses | set().union(*(names(c.parts) for c in item.conditions))) - done
    return [found[order] for order in sorted(found)]


# ---------- the front end ----------

class Frontend:
    """The interpreter of one profile."""

    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.p = spec = profile(lang)
        self.functions: dict[str, Spec] = spec.get("functions", {})
        self.classes: dict[str, Spec] = spec.get("classes", {})
        self.namespaces: dict[str, Spec] = spec.get("namespaces", {})
        self.roles: dict[str, list[Spec]] = {}
        for table in ("expressions", "statements"):
            for node_type, entry in spec.get(table, {}).items():
                self.roles[node_type] = entry if isinstance(entry, list) else [entry]
        self.identifiers = set(spec.get("identifiers", ()))
        self.literals = set(spec.get("literals", ()))
        self.skip = set(spec.get("skip", ()))
        self.not_statements = set(spec.get("not_statements", ())) | self.skip
        self.punctuation = set(spec["punctuation"])
        self.roots: dict[str, Sel] = spec.get("roots", {})
        self.calls = set(spec.get("calls", ()))
        self.nested = set(spec.get("nested", ()))
        self.erase: dict[str, list[Sel]] = spec.get("erase", {})
        self.member_names: dict[str, Sel] = spec.get("member_names", {})
        self.binders: dict[str, Sel] = spec.get("binders", {})
        self.prebind = set(spec.get("prebind", ()))
        self.params_table: dict[str, Spec] = spec.get("params", {})
        self.parens = set(spec.get("parens", ()))
        self._parsers: dict[str, Parser] = {}

    # ---- selectors ----
    def select(self, node: Node | None, sel: Sel | None) -> list[Node]:
        if node is None or not sel:
            return []
        current = [node]
        for step in [sel] if isinstance(sel, str) else sel:
            if step.startswith("[") and step.endswith("]"):
                i = int(step[1:-1])
                current = [current[i]] if -len(current) <= i < len(current) else []
            elif step.startswith("?"):
                types = set(step[1:].split(","))
                current = [n for n in current if n.type in types]
            else:
                current = [m for n in current for m in self._step(n, step)]
        return current

    def _step(self, node: Node, step: str) -> list[Node]:
        if "|" in step:
            for alternative in step.split("|"):
                if found := self._step(node, alternative):
                    return found
            return []
        if step == ".":
            return [node]
        if step == "*":
            return list(node.named_children)
        if step.startswith("#"):
            named = node.named_children
            i = int(step[1:])
            return [named[i]] if -len(named) <= i < len(named) else []
        if step.startswith("@"):
            types = set(step[1:].split(","))
            return [c for c in node.children if c.type in types]
        if step[0] in "<>":
            stops = set(step[1:].split())
            children = node.children
            at = next((i for i, c in enumerate(children) if c.type in stops), None)
            if at is None:
                return []
            part = children[:at] if step[0] == "<" else children[at + 1:]
            return [c for c in part if c.is_named]
        if step.startswith("~"):
            fields = set(step[1:].split(",")) if len(step) > 1 else set()
            return [
                c for i, c in enumerate(node.children)
                if c.is_named and node.field_name_for_child(i) not in fields and c.type not in self.not_statements
            ]
        if step.startswith("**"):
            wanted = step[2:]
            stack = list(reversed(node.children))
            while stack:
                current = stack.pop()
                if current.type == wanted:
                    return [current]
                stack.extend(reversed(current.children))
            return []
        return [c for c in node.children_by_field_name(step) if c.is_named]

    def first(self, node: Node | None, sel: Sel | None) -> Node | None:
        found = self.select(node, sel)
        return found[0] if found else None

    def role(self, node: Node | None) -> Spec | None:
        """The first role of the node whose `when` selector selects a node."""
        if node is None:
            return None
        for spec in self.roles.get(node.type, ()):
            if "when" not in spec or self.select(node, spec["when"]):
                return spec
        return None

    def function_spec(self, node: Node) -> Spec | None:
        spec = self.functions.get(node.type)
        if spec is None or ("when" in spec and not self.select(node, spec["when"])):
            return None
        return spec

    # ---- small helpers ----
    @staticmethod
    def text(node: Node | None) -> str:
        return node.text.decode("utf-8", "replace") if node is not None and node.text is not None else ""

    def one_line(self, nodes: Iterable[Node]) -> str:
        return " ".join(" ".join(self.text(n).split()) for n in nodes)

    def operator(self, node: Node) -> str:
        for name in ("operator", "operators"):
            child = node.child_by_field_name(name)
            if child is not None:
                return " ".join(self.text(child).split())
        for child in node.children:
            if child.type == "operator":
                return self.text(child)
        for child in node.children:
            if not child.is_named and child.type not in self.punctuation:
                return child.type
        return ""

    def root(self, node: Node | None) -> str | None:
        """The name at the root of `a.b[c].d()`, or None (also for `this`)."""
        while node is not None and (node.type in self.roots or node.type in self.parens):
            inner = self.first(node, self.roots.get(node.type, "#0"))
            if inner is None:
                break
            node = inner
        return self.text(node) if node is not None and node.type in self.identifiers else None

    def callee(self, node: Node) -> str | None:
        inner = self.first(node, self.roots.get(node.type, "#0"))
        return self.text(inner) if inner is not None and inner.type in self.identifiers else None

    def targets(self, nodes: Iterable[Node]) -> list[Node]:
        """The identifiers that an assignment target, a pattern or a loop header binds."""
        out: list[Node] = []
        unwrap: dict[str, Sel] = self.p.get("target_unwrap", {})
        for node in nodes:
            t = node.type
            if t in self.identifiers:
                out.append(node)
            elif t in unwrap:
                out += self.targets(self.select(node, unwrap[t]))
            elif t in self.roots or t in self.literals or t in self.skip:
                continue
            else:
                erased = self._erased(node)
                out += self.targets(c for c in node.named_children if key(c) not in erased)
        return out

    def names_of(self, nodes: Iterable[Node]) -> list[str]:
        return [self.text(n) for n in self.targets(nodes)]

    def _erased(self, node: Node) -> set[Key]:
        sels = self.erase.get(node.type)
        return {key(n) for sel in sels for n in self.select(node, sel)} if sels else set()

    def own_nodes(self, fn: Node, spec: Spec) -> Iterator[Node]:
        """Each node of the parameters and the body of `fn`, without the bodies of nested
        functions, lambdas and classes."""
        stack = self.select(fn, spec.get("params")) + self.select(fn, spec.get("body"))
        while stack:
            node = stack.pop()
            yield node
            if node.type not in self.nested:
                stack.extend(node.children)

    # ---- parameters and signatures ----
    def params(self, fn: Node, spec: Spec) -> list[tuple[list[Node], Node | None, Spec, list[str]]]:
        """Each parameter: its name identifiers, its type node, its spec, its modifiers."""
        out = []
        for holder in self.select(fn, spec.get("params")):
            for child in holder.named_children:
                pspec = self.params_table.get(child.type)
                if pspec is None:
                    continue
                names = self.targets(self.select(child, pspec["name"]))
                modifiers = [self.text(m) for m in self.select(child, pspec.get("modifiers"))]
                out.append((names, self.first(child, pspec.get("type")), pspec, modifiers))
        return out

    def type_text(self, node: Node | None) -> str:
        # ponytail: textual. `List<int>` vs `IList<int>` and `Optional[int]` vs `int | None`
        # are different keys. Upgrade path: resolve the types with the imports.
        if node is None:
            return "?"
        text = "".join(self.text(node).split()).lstrip(":")
        if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'":
            text = text[1:-1]
        for prefix in self.p.get("type_drop", ()):
            text = text.replace(prefix, "")
        return text or "?"

    def name_node(self, node: Node, spec: Spec) -> Node | None:
        name = self.first(node, spec.get("name"))
        if name is None:
            parent = node.parent
            by_parent: dict[str, Sel] = self.p.get("name_from_parent", {})
            if parent is not None and parent.type in by_parent:
                name = self.first(parent, by_parent[parent.type])
        return name

    def name_text(self, node: Node | None) -> str:
        return "".join(self.text(node).split()).replace(":", ".")

    # ---- indexing ----
    def parse(self, data: bytes, grammar: str) -> Node:
        if grammar == "svelte":
            data = script_only(data)
        parser = self._parsers.get(grammar)
        if parser is None:
            parser = self._parsers[grammar] = Parser(_grammar(grammar))
        return parser.parse(data).root_node

    def index(self, data: bytes, rel: str, module_path: str = "") -> list[Unit]:
        root = self.parse(data, grammar_of(self.p, rel))
        module = (module_path or rel).rsplit(".", 1)[0].replace("/", ".")
        if module.endswith("__init__"):
            module = module[: -len("__init__")].rstrip(".")
        prefix = module + "." if self.p.get("module_prefix") and module else ""
        return list(self._walk(root, prefix, False, False, rel))

    def _walk(self, node: Node, prefix: str, in_class: bool, in_ns: bool, rel: str) -> Iterator[Unit]:
        for child in node.named_children:
            fspec = self.function_spec(child)
            cspec = None if fspec else self.classes.get(child.type)
            nspec = None if fspec or cspec else self.namespaces.get(child.type)
            if fspec is not None:
                name_node = self.name_node(child, fspec)
                if name_node is None:
                    yield from self._walk(child, prefix, in_class, in_ns, rel)
                    continue
                name = self.name_text(name_node)
                method = in_class or name_node.type in self.p.get("method_names", ())
                if not child.has_error:
                    yield self._function_unit(child, fspec, prefix + name, rel, "method" if method else "function", in_class)
                yield from self._walk(child, f"{prefix}{name}.<locals>.", False, in_ns, rel)
            elif cspec is not None:
                name = self.name_text(self.first(child, cspec["name"]))
                if not child.has_error:
                    yield self._class_unit(child, cspec, prefix + name, rel)
                yield from self._walk(child, f"{prefix}{name}.", True, in_ns, rel)
            elif nspec is not None:
                name = self.name_text(self.first(child, nspec["name"]))
                inner = (prefix if in_ns else "") + name + "."
                if nspec.get("file"):
                    prefix, in_ns = inner, True  # The namespace holds the declarations that follow it.
                else:
                    yield from self._walk(child, inner, False, True, rel)
            else:
                yield from self._walk(child, prefix, in_class, in_ns, rel)

    def _function_unit(self, node: Node, spec: Spec, qualname: str, rel: str, kind: str, in_class: bool) -> Unit:
        key_types = []
        self_names = set(self.p.get("self_names", ()))
        key_modifiers = set(self.p.get("key_modifiers", ()))
        for i, (names, type_node, pspec, modifiers) in enumerate(self.params(node, spec)):
            if i == 0 and in_class and names and self.text(names[0]) in self_names:
                continue
            if pspec.get("key", True) is False:
                continue
            kept = [m for m in modifiers if m in key_modifiers]
            key_types += [" ".join([*kept, self.type_text(type_node)])] * max(len(names), 1)
        returns = "void" if spec.get("void") else self.type_text(self.first(node, spec.get("returns")))
        ctx = self.context(node)
        return Unit(qualname, rel, node.start_point[0] + 1, kind, returns, tuple(sorted(key_types)),
                    tuple(Normalizer(self, ctx).tokens(node)), node, spec, self, ctx)

    def _class_unit(self, node: Node, spec: Spec, qualname: str, rel: str) -> Unit:
        members: dict[str, Sel] = self.p.get("members", {})
        names = [
            self.name_text(n)
            for body in self.select(node, spec.get("body"))
            for child in body.named_children if child.type in members
            for n in self.select(child, members[child.type])
        ]
        ctx = self.context(node)
        return Unit(qualname, rel, node.start_point[0] + 1, "class", "class", tuple(sorted(names)),
                    tuple(Normalizer(self, ctx).tokens(node)), node, spec, self, ctx)

    def context(self, top: Node) -> Context:
        """The declaring identifiers, definition names, member names and docstrings of a subtree."""
        ctx = Context()
        stack = [top]
        while stack:
            node = stack.pop()
            stack.extend(node.children)
            t = node.type
            fspec = self.function_spec(node)
            if fspec is not None or t in self.classes:
                spec = fspec if fspec is not None else self.classes[t]
                name = self.first(node, spec.get("name"))
                if name is not None:
                    ctx.defnames.add(key(name))
                if self.p.get("docstrings"):
                    for body in self.select(node, spec.get("body")):
                        stmts = [c for c in body.named_children if c.type not in self.skip]
                        if stmts and stmts[0].type == "expression_statement" and \
                                [c.type for c in stmts[0].named_children] == ["string"]:
                            ctx.skipped.add(key(stmts[0]))
                if fspec is not None:
                    for names, *_ in self.params(node, fspec):
                        ctx.declaring.update(key(n) for n in names)
            if t in self.member_names:
                ctx.members.update(key(n) for n in self.select(node, self.member_names[t]))
            if t in self.binders:
                ctx.declaring.update(key(n) for n in self.targets(self.select(node, self.binders[t])))
            for n in self._bound(node):
                ctx.declaring.add(key(n))
        return ctx

    def _bound(self, node: Node) -> list[Node]:
        """The identifiers that a statement binds as locals: declarations, plain
        assignments where an assignment declares, loop headers, catch and `as` names."""
        role = self.role(node)
        out: list[Node] = []
        if role is not None:
            r = role["role"]
            if r == "declare":
                for d in self.select(node, role["declarators"]):
                    out += self.targets(self.select(d, role["name"]))
            elif r == "assign" and not role.get("augmented"):
                op = self.operator(node) if role.get("op") else "="
                if op == ":=" or (self.p.get("assign_declares") and op == "="):
                    out += self.targets(self.select(node, role["left"]))
            elif r == "assign" and self.p.get("assign_declares"):
                out += [n for n in self.select(node, role["left"]) if n.type in self.identifiers]
            elif r == "foreach":
                out += self.targets(self.select(node, role["left"]))
            elif r == "loop":
                out += self.targets(self.select(node, role.get("binds")))
        catch = self.p.get("catches", {}).get(node.type)
        if catch is not None:
            out += self.targets(self.select(node, catch.get("name")))
        alias = self.p.get("as", {}).get(node.type)
        if alias is not None:
            out += self.targets(self.select(node, alias["alias"]))
        return out

    # ---- stage 2 ----
    def outputs(self, unit: Unit) -> tuple[Output, ...]:
        cached: tuple[Output, ...] | None = getattr(unit, "_outputs", None)
        if cached is None:
            cached = _outputs(self, unit)
            object.__setattr__(unit, "_outputs", cached)
        return cached

    def literal_values(self, unit: Unit) -> Counter[str]:
        """The constant values of a function, without its docstring."""
        return Counter(
            self.text(n)[:40] for n in self.own_nodes(unit.node, unit.spec)
            if n.type in self.literals and not _inside(n, unit.ctx.skipped)
        )


def _inside(node: Node, keys: set[Key]) -> bool:
    current: Node | None = node
    while current is not None:
        if key(current) in keys:
            return True
        current = current.parent
    return False


class Normalizer:
    """Turn a subtree into a token stream, so that bodies that differ only in local
    names, constant values, comments, docstrings and annotations give the same stream.

    A token is a node type, an identifier, an operator or a keyword. Locals become v0,
    v1, ... in the order of first binding. Names that the unit does not bind (globals,
    builtins, members, types) keep their identity. The aliases persist across calls.
    """

    def __init__(self, fe: Frontend, ctx: Context) -> None:
        self.fe = fe
        self.ctx = ctx
        self.aliases: dict[str, str] = {}

    def alias(self, name: str) -> str:
        return self.aliases.setdefault(name, f"v{len(self.aliases)}")

    def tokens(self, node: Node) -> list[str]:
        out: list[str] = []
        self._visit(node, out)
        return out

    def _visit(self, node: Node, out: list[str]) -> None:
        fe, t = self.fe, node.type
        k = key(node)
        if t in fe.skip or k in self.ctx.skipped:
            return
        if k in self.ctx.defnames:
            out.append("_")
            return
        if t in fe.prebind:
            # The element comes before the `for` clause: bind the targets first.
            stack = [node]
            while stack:
                current = stack.pop()
                if current.type in fe.identifiers and key(current) in self.ctx.declaring:
                    self.alias(fe.text(current))
                stack.extend(reversed(current.children))
        if t in fe.identifiers:
            name = fe.text(node)
            if k in self.ctx.members:
                out.append(name)
            elif k in self.ctx.declaring or name in self.aliases:
                out.append(self.alias(name))
            else:
                out.append(name)
            return
        if t in fe.literals:
            out.append(t)
            return
        if not node.is_named:
            if t not in fe.punctuation:
                out.append(t)
            return
        out.append(t)
        erased = fe._erased(node)
        for child in node.children:
            if key(child) not in erased:
                self._visit(child, out)
        if node.child_count == 0:
            out.append(fe.text(node))


class Collector:
    """Walk one function body. Record the definitions of locals and the output sites.

    An output is a return, a raise, a yield or a side effect: a write to something that
    the function did not create (a parameter, a field, a global), a call statement on
    such a receiver, or the acquisition of a `with` / `using` resource.
    """

    def __init__(self, fe: Frontend, unit: Unit) -> None:
        self.fe = fe
        self.ctx = unit.ctx
        self.fresh, self.declared, self.shared = _scope(fe, unit)
        self.defs: defaultdict[str, list[Def]] = defaultdict(list)
        self.sites: list[Site] = []
        self.counter = itertools.count()
        self.tail_return = False
        fn, spec = unit.node, unit.spec
        body = fe.select(fn, spec.get("body"))
        void = unit.returns == "void"
        expr_bodies: dict[str, Sel] = fe.p.get("expr_bodies", {})
        value: Node | None = None
        if len(body) == 1 and body[0].type in expr_bodies:
            value = fe.first(body[0], expr_bodies[body[0].type])
        elif len(body) == 1 and spec.get("expression_body") and (fe.role(body[0]) or {}).get("role") != "block":
            value = body[0]
        if value is not None:
            # An expression body returns its value, unless the function is void.
            if void:
                self.expression(value, value, (), False)
            else:
                self.sites.append(("return", value, (), value, ""))
            ends = not void
            end: tuple[Cond, ...] = ()
        else:
            statements = self.statements_of(body)
            end = self.walk(statements, (), bool(fe.p.get("implicit_return")))
            ends = self.terminates(statements) or self.tail_return
        if not ends:
            self.sites.append(("return", None, end, None, ""))

    # ---- statement lists ----
    def statements(self, block: Node) -> list[Node]:
        spec = self.fe.role(block) or {}
        return [n for n in self.fe.select(block, spec.get("body", "*")) if n.type not in self.fe.not_statements]

    def statements_of(self, nodes: list[Node]) -> list[Node]:
        if len(nodes) == 1 and (self.fe.role(nodes[0]) or {}).get("role") == "block":
            return self.statements(nodes[0])
        return [n for n in nodes if n.type not in self.fe.not_statements]

    def terminates(self, body: list[Node]) -> bool:
        """True when each path through `body` ends in a return or a raise."""
        if not body:
            return False
        last = body[-1]
        role = self.fe.role(last) or {}
        r = role.get("role")
        if r == "block":
            return self.terminates(self.statements(last))
        if r == "if":
            chain, other = self.if_chain(last, role)
            return other is not None and all(self.terminates(b) for _, b in chain) and self.terminates(other)
        if r == "expr":
            inner = self.fe.first(last, "#0")
            return inner is not None and self.is_raise_call(inner)
        return r in ("return", "raise") or self.is_raise_call(last)

    def is_raise_call(self, node: Node) -> bool:
        return node.type in self.fe.calls and self.fe.callee(node) in self.fe.p.get("raise_calls", ())

    def if_chain(self, stmt: Node, role: Spec) -> tuple[list[tuple[Node | None, list[Node]]], list[Node] | None]:
        fe = self.fe
        chain = [(fe.first(stmt, role["condition"]), self.statements_of(fe.select(stmt, role["body"])))]
        other: list[Node] | None = None
        elifs: dict[str, Spec] = fe.p.get("elifs", {})
        elses: dict[str, Sel] = fe.p.get("elses", {})
        for alt in fe.select(stmt, role.get("alternatives")):
            if alt.type in elifs:
                e = elifs[alt.type]
                chain.append((fe.first(alt, e["condition"]), self.statements_of(fe.select(alt, e["body"]))))
            elif alt.type in elses:
                other = self.statements_of(fe.select(alt, elses[alt.type]))
            else:
                other = self.statements_of([alt])
        return chain, other

    # ---- definitions and outputs ----
    def define(self, names: Iterable[str], atom: Atom, conds: tuple[Cond, ...]) -> None:
        item = Def(next(self.counter), atom, conds, frozenset(self.names(atom.parts)))
        for name in names:
            self.defs[name].append(item)

    def names(self, nodes: Iterable[Node]) -> set[str]:
        """The names that the nodes read, without member names."""
        found: set[str] = set()
        stack = list(nodes)
        while stack:
            node = stack.pop()
            if node.type in self.fe.identifiers:
                if key(node) not in self.ctx.members:
                    found.add(self.fe.text(node))
                continue
            stack.extend(node.children)
        return found

    def effect(self, value: Node, stmt: Node, conds: tuple[Cond, ...], text: str = "") -> None:
        self.sites.append(("effect", value, conds, stmt, text))

    def mutate(self, root: str | None, stmt: Node, conds: tuple[Cond, ...]) -> None:
        """A store into a member or an item, or a call statement, on `root`."""
        if root is not None and root in self.fresh:
            self.define([root], Atom(None, (stmt,), key(stmt)), conds)
        else:
            self.effect(stmt, stmt, conds)

    def write(self, target: Node, stmt: Node, conds: tuple[Cond, ...]) -> None:
        fe, t = self.fe, target.type
        unwrap: dict[str, Sel] = fe.p.get("target_unwrap", {})
        if t in fe.identifiers:
            name = fe.text(target)
            if name not in self.shared and (fe.p.get("assign_declares") or name in self.declared):
                self.define([name], Atom(None, (stmt,), key(stmt)), conds)
            else:
                self.effect(stmt, stmt, conds)  # A field, a property, a global.
        elif t in unwrap:
            for inner in fe.select(target, unwrap[t]):
                self.write(inner, stmt, conds)
        elif t in fe.roots or t in fe.parens:
            self.mutate(fe.root(target), stmt, conds)
        elif t not in fe.literals:
            for child in target.named_children:
                if child.type not in fe.skip:
                    self.write(child, stmt, conds)

    def expression(self, expr: Node, stmt: Node, conds: tuple[Cond, ...], last: bool) -> None:
        """An expression in the place of a statement."""
        fe = self.fe
        role = fe.role(expr)
        r = role.get("role") if role else None
        if r == "yield":
            self.sites.append(("yield", fe.first(expr, role.get("value")), conds, stmt, ""))  # type: ignore[union-attr]
        elif r == "assign" and role is not None:
            if not fe.select(expr, role["right"]):
                return  # An annotation without a value.
            for target in fe.select(expr, role["left"]):
                self.write(target, stmt, conds)
        elif r == "update" and role is not None and (not role.get("ops") or fe.operator(expr) in role["ops"]):
            for target in fe.select(expr, role["target"]):
                self.write(target, stmt, conds)
        elif r == "call":
            if self.is_raise_call(expr):
                self.sites.append(("raise", expr, conds, stmt, ""))
                return
            if last:
                self.sites.append(("return", expr, conds, stmt, ""))
                self.tail_return = True
            self.mutate(fe.root(expr), stmt, conds)
        elif last and r is None:
            self.sites.append(("return", expr, conds, stmt, ""))
            self.tail_return = True

    def declare(self, node: Node, role: Spec, stmt: Node, conds: tuple[Cond, ...], resource: bool,
                text: str = "") -> None:
        fe = self.fe
        resource = resource or bool(fe.select(node, role.get("resource")))
        for d in fe.select(node, role["declarators"]):
            value = fe.first(d, role.get("value"))
            if resource and value is not None and value.type in fe.calls and fe.root(value) not in self.fresh:
                self.effect(d, stmt, conds, text)  # Acquiring a resource runs code: a file, a connection.
            self.define(fe.names_of(fe.select(d, role["name"])), Atom(None, (d,), key(d)), conds)

    # ---- the walk ----
    def walk(self, body: list[Node], conds: tuple[Cond, ...], tail: bool = False) -> tuple[Cond, ...]:
        """Walk `body` under `conds`. Return the conditions at the end of the body."""
        fe = self.fe
        for index, stmt in enumerate(body):
            last = tail and index == len(body) - 1
            if fe.function_spec(stmt) is not None or stmt.type in fe.classes:
                spec = fe.function_spec(stmt) or fe.classes[stmt.type]
                name = fe.first(stmt, spec.get("name"))
                if name is not None:
                    self.define([fe.name_text(name)], Atom(None, (stmt,), key(stmt)), conds)
                continue
            role = fe.role(stmt)
            r = role.get("role") if role else None
            if role is None or r is None:
                # A statement without a role: walk the blocks that it holds.
                for child in stmt.named_children:
                    if (fe.role(child) or {}).get("role") == "block":
                        conds = self.walk(self.statements(child), conds)
                if last and fe.p.get("implicit_return") and stmt.type not in fe.not_statements:
                    self.expression(stmt, stmt, conds, True)
            elif r == "block":
                conds = self.walk(self.statements(stmt), conds, last)
            elif r == "return":
                self.sites.append(("return", fe.first(stmt, role.get("value")), conds, stmt, ""))
            elif r == "raise":
                self.sites.append(("raise", fe.first(stmt, role.get("value")), conds, stmt, ""))
            elif r == "if":
                chain, other = self.if_chain(stmt, role)
                conds = self.walk_if(chain, other or [], conds)
            elif r == "foreach":
                left = fe.select(stmt, role["left"])
                parts = tuple(left + fe.select(stmt, role["right"]))
                self.define(fe.names_of(left), Atom(stmt.type, parts, key(stmt)), conds)
                self.walk(self.statements_of(fe.select(stmt, role["body"])), (*conds, Cond("foreach", stmt, parts, True)))
                self.walk(self.statements_of(fe.select(stmt, role.get("orelse"))), conds)
            elif r == "loop":
                for init in fe.select(stmt, role.get("init")):
                    self.walk([init], conds)
                binds = fe.select(stmt, role.get("binds"))
                if binds:
                    self.define(fe.names_of(binds), Atom(None, tuple(binds), key(binds[0])), conds)
                test = fe.first(stmt, role.get("condition"))
                looping = (*conds, Cond("test", test, (test,), True)) if test is not None else conds
                self.walk(self.statements_of(fe.select(stmt, role["body"])), looping)
                for update in fe.select(stmt, role.get("update")):
                    self.expression(update, update, looping, False)
                self.walk(self.statements_of(fe.select(stmt, role.get("orelse"))), conds)
            elif r == "switch":
                subject = fe.select(stmt, role.get("subject"))
                cases: dict[str, Spec] = fe.p.get("cases", {})
                for case in fe.select(stmt, role["cases"]):
                    if case.type not in cases:
                        continue
                    stmts = self.statements_of(fe.select(case, cases[case.type]["body"]))
                    inside = {key(n) for n in stmts}
                    labels = tuple(c for c in case.named_children if key(c) not in inside and c.type not in fe.skip)
                    self.walk(stmts, (*conds, Cond("case", case, tuple(subject) + labels, True, labels)))
            elif r == "try":
                self.walk(self.statements_of(fe.select(stmt, role["body"])), conds)
                catches: dict[str, Spec] = fe.p.get("catches", {})
                for part in fe.select(stmt, role.get("catches")):
                    c = catches.get(part.type)
                    if c is None:
                        continue
                    header = tuple(fe.select(part, c.get("header")))
                    names = fe.names_of(fe.select(part, c.get("name")))
                    if names:
                        self.define(names, Atom(part.type, header, key(part)), conds)
                    known = {key(n) for n in header}
                    stmts = [n for n in self.statements_of(fe.select(part, c["body"])) if key(n) not in known]
                    self.walk(stmts, (*conds, Cond("catch", part, header, True)))
                for part in fe.select(stmt, role.get("finally")):
                    self.walk(self.statements_of([part]), conds)
            elif r == "with":
                self.with_items(stmt, role, conds)
                self.walk(self.statements_of(fe.select(stmt, role["body"])), conds)
            elif r == "declare":
                self.declare(stmt, role, stmt, conds, False)
            elif r == "define":
                self.define(fe.names_of(fe.select(stmt, role["names"])), Atom(None, (stmt,), key(stmt)), conds)
            elif r == "expr":
                inner = next((c for c in stmt.named_children if c.type not in fe.skip), None)
                if inner is not None:
                    self.expression(inner, stmt, conds, last)
            elif r in ("assign", "update", "call", "yield"):
                self.expression(stmt, stmt, conds, last)
        return conds

    def walk_if(self, chain: list[tuple[Node | None, list[Node]]], other: list[Node],
                conds: tuple[Cond, ...]) -> tuple[Cond, ...]:
        (test, then), rest = chain[0], chain[1:]
        if test is None:
            self.walk(then, conds)
            return conds
        yes = Cond("test", test, (test,), True)
        self.walk(then, (*conds, yes))
        if rest:
            self.walk_if(rest, other, (*conds, yes.flipped()))
            other_ends = all(self.terminates(b) for _, b in rest) and self.terminates(other)
        else:
            self.walk(other, (*conds, yes.flipped()))
            other_ends = self.terminates(other)
        then_ends = self.terminates(then)
        # After an early exit, the rest of the block runs only on the other branch.
        if then_ends and not other_ends:
            conds = (*conds, yes.flipped())
        elif other_ends and not then_ends:
            conds = (*conds, yes)
        return conds

    def with_items(self, stmt: Node, role: Spec, conds: tuple[Cond, ...]) -> None:
        fe = self.fe
        aliases: dict[str, Spec] = fe.p.get("as", {})
        for item in fe.select(stmt, role["items"]):
            inner = fe.role(item)
            if inner is not None and inner.get("role") == "declare":
                self.declare(item, inner, stmt, conds, True, "with " + fe.one_line([item]))
                continue
            value = fe.first(item, role["value"]) if role.get("value") else item
            alias: list[Node] = []
            if value is not None and value.type in aliases:
                alias = fe.select(value, aliases[value.type]["alias"])
                value = fe.first(value, aliases[value.type]["value"])
            # Entering a context manager runs its code: a connection, a file, a lock.
            if value is not None and value.type in fe.calls and fe.root(value) not in self.fresh:
                self.effect(item, stmt, conds, "with " + fe.one_line([item]))
            if alias:
                self.define(fe.names_of(alias), Atom(None, (item,), key(item)), conds)

    def slice(self, value: Node | None, conds: tuple[Cond, ...]) -> list[Def]:
        return backward_slice(self.defs, self.names, value, conds, key(value) if value is not None else None)


def _scope(fe: Frontend, unit: Unit) -> tuple[set[str], set[str], set[str]]:
    """The fresh locals, the declared locals and the shared (global) names of a function.

    A local is a parameter or a name that the body binds. A `ref` / `out` parameter is
    not a local. A fresh local is bound only to new objects (literals, containers, `new`).
    A write into a fresh local is not a side effect: it goes into the slices instead.
    """
    # ponytail: no alias analysis. `y = make(); y.x = 1` is a local write, also when `make`
    # returns a shared object. Upgrade path: points-to analysis.
    fn = unit.node
    declared: set[str] = set()
    shared: set[str] = set()
    values: defaultdict[str, list[Node | None]] = defaultdict(list)  # None: not a new object
    shared_modifiers = set(fe.p.get("shared_modifiers", ()))
    for param_names, _, _, modifiers in fe.params(fn, unit.spec):
        if not shared_modifiers.intersection(modifiers):
            for n in param_names:
                declared.add(fe.text(n))
                values[fe.text(n)].append(None)
    catches: dict[str, Spec] = fe.p.get("catches", {})
    aliases: dict[str, Spec] = fe.p.get("as", {})
    for node in fe.own_nodes(fn, unit.spec):
        role = fe.role(node)
        r = role.get("role") if role else None
        stale: list[str] = []
        if r == "declare" and role is not None:
            parent = node.parent
            resource = bool(fe.select(node, role.get("resource"))) or (
                parent is not None and (fe.role(parent) or {}).get("role") == "with")
            for d in fe.select(node, role["declarators"]):
                name_nodes = fe.select(d, role["name"])
                names = fe.names_of(name_nodes)
                value = fe.first(d, role.get("value"))
                single = len(name_nodes) == 1 and name_nodes[0].type in fe.identifiers
                for name in names:
                    declared.add(name)
                    if value is not None:
                        values[name].append(value if single and not resource else None)
        elif r == "assign" and role is not None and not role.get("augmented"):
            op = fe.operator(node) if role.get("op") else "="
            if op not in ("=", ":="):
                continue
            lefts, rights = fe.select(node, role["left"]), fe.select(node, role["right"])
            declares = op == ":=" or bool(fe.p.get("assign_declares"))
            for target in lefts:
                if target.type in fe.identifiers:
                    name = fe.text(target)
                    if declares:
                        declared.add(name)
                    values[name].append(rights[0] if len(lefts) == 1 and len(rights) == 1 else None)
                elif target.type not in fe.roots:
                    for name in fe.names_of([target]):
                        if declares:
                            declared.add(name)
                        values[name].append(None)
        elif r == "foreach" and role is not None:
            stale = fe.names_of(fe.select(node, role["left"]))
        elif r == "loop" and role is not None:
            stale = fe.names_of(fe.select(node, role.get("binds")))
        elif r == "shared" and role is not None:
            shared.update(fe.text(n) for n in fe.select(node, role["names"]) if n.type in fe.identifiers)
        if node.type in catches:
            stale += fe.names_of(fe.select(node, catches[node.type].get("name")))
        if node.type in aliases:
            stale += fe.names_of(fe.select(node, aliases[node.type]["alias"]))
        if node.type in fe.binders:
            stale += fe.names_of(fe.select(node, fe.binders[node.type]))
        for name in stale:
            declared.add(name)
            values[name].append(None)
    fresh = {n for n, vs in values.items() if vs and all(v is not None and _is_fresh(fe, v) for v in vs)}
    return fresh - shared, declared - shared, shared


def _is_fresh(fe: Frontend, value: Node) -> bool:
    if value.type in fe.p.get("fresh", ()):
        return True
    return value.type in fe.calls and fe.callee(value) in fe.p.get("fresh_calls", ())


def _trivial(fe: Frontend, node: Node) -> bool:
    """A literal, a name, or an empty container."""
    if node.type in fe.p.get("empty", ()):
        return not node.named_children
    return node.type in fe.literals or node.type in fe.identifiers


# ---------- conditions ----------

def _canonical(fe: Frontend, test: Node, polarity: bool) -> tuple[Node, bool, str | None]:
    """Remove `not` and parentheses. Store `!=`, `>=`, `<=`, `is not` as a negated `==`,
    `<`, `>`, `is`. Return the test, the polarity and the operator of a binary test."""
    nots: dict[str, Spec] = fe.p.get("not", {})
    while True:
        if test.type in fe.parens and test.named_children:
            test = test.named_children[0]
        elif test.type in nots and ("op" not in nots[test.type] or fe.operator(test) == nots[test.type]["op"]) \
                and (inner := fe.first(test, nots[test.type]["arg"])) is not None:
            test, polarity = inner, not polarity
        else:
            break
    binary: dict[str, Spec] = fe.p.get("binary", {})
    operator = fe.operator(test) if test.type in binary else None
    if operator in fe.p["negated_ops"]:
        return test, not polarity, fe.p["negated_ops"][operator]
    return test, polarity, operator


def condition_tokens(fe: Frontend, norm: Normalizer, cond: Cond) -> tuple[bool, list[str]]:
    if cond.kind != "test":
        return cond.polarity, [cond.node.type, *(t for part in cond.parts for t in norm.tokens(part))]
    test, polarity, operator = _canonical(fe, cond.node, cond.polarity)
    spec = fe.p.get("binary", {}).get(test.type)
    if spec is not None and operator:
        left, right = fe.first(test, spec["left"]), fe.first(test, spec["right"])
        if left is not None and right is not None:
            return polarity, [test.type, *norm.tokens(left), operator, *norm.tokens(right)]
    return polarity, norm.tokens(test)


def condition_text(fe: Frontend, cond: Cond) -> str:
    if cond.kind == "foreach":
        role = fe.role(cond.node) or {}
        return f"for {fe.one_line(fe.select(cond.node, role.get('left')))} in {fe.one_line(fe.select(cond.node, role.get('right')))}"
    if cond.kind == "case":
        return f"case {', '.join(fe.one_line([n]) for n in cond.labels)}" if cond.labels else "default"
    if cond.kind == "catch":
        return f"catch {fe.one_line(cond.parts) or '(any)'}"
    test, polarity, operator = _canonical(fe, cond.node, cond.polarity)
    spec = fe.p.get("binary", {}).get(test.type)
    inverse: dict[str, str] = fe.p["inverse_ops"]
    if spec is not None and operator in inverse:
        left, right = fe.first(test, spec["left"]), fe.first(test, spec["right"])
        if left is not None and right is not None:
            op = operator if polarity else inverse[operator]
            return f"if {fe.one_line([left])} {op} {fe.one_line([right])}"
    return f"if {fe.one_line([test])}" if polarity else f"if not ({fe.one_line([test])})"


def _outputs(fe: Frontend, unit: Unit) -> tuple[Output, ...]:
    """The outputs of one function, each with its path conditions and slice."""
    collector = Collector(fe, unit)
    params = fe.select(unit.node, unit.spec.get("params"))
    result = []
    for kind, value, conds, stmt, text in collector.sites:
        norm = Normalizer(fe, unit.ctx)
        for p in params:
            norm.tokens(p)  # The parameters become v0, v1, ... in order.
        defs = collector.slice(value, conds)
        own = {c.ident() for c in conds}
        tokens: list[str] = []
        for item in defs:
            for c in item.conditions:
                if c.ident() not in own:  # The output's own path is in `conditions`.
                    polarity, rendered = condition_tokens(fe, norm, c)
                    tokens += ["if" if polarity else "unless", *rendered]
            if item.atom.prefix:
                tokens.append(item.atom.prefix)
            for part in item.atom.parts:
                tokens += norm.tokens(part)
        tokens += [kind, *(norm.tokens(value) if value is not None else ["void"])]
        conditions = tuple(
            ("" if p else "not ") + " ".join(r) for p, r in (condition_tokens(fe, norm, c) for c in conds)
        )
        where = ", ".join(condition_text(fe, c) for c in conds)
        body = text or (fe.one_line([stmt]) if stmt is not None else "return (implicit)")
        result.append(Output(
            kind=kind,
            conditions=conditions,
            tokens=tuple(tokens),
            guard=bool(conds) and not defs and kind in ("return", "raise")
            and (kind == "raise" or value is None or _trivial(fe, value)),
            text=f"{where}: {body}" if where else body,
            lineno=(stmt.start_point[0] if stmt is not None else unit.node.end_point[0]) + 1,
        ))
    return tuple(result)
