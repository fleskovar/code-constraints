"""Resolve a typed attribute or a base to a project class.

Shared by every graph builder in `graph_model.py` so the class and package
canvases apply the same wrapper-stripping and lookup rules, and by `cdec check`
(`lint/engine.py`), so a rule sees the lines that the diagram draws.
`cdec-odin/src/core/diff.odin` is the twin.
"""

from __future__ import annotations

import re

from code_constraints.core.model import Project

# Common .NET / Python collection wrappers whose inner type is the real
# association target. Order does not matter — these are matched by exact head.
COLLECTION_WRAPPERS = (
    "List", "IList", "IReadOnlyList", "ICollection", "IReadOnlyCollection",
    "IEnumerable", "HashSet", "ISet", "Queue", "Stack",
    "ObservableCollection", "ConcurrentBag", "ConcurrentQueue",
    "list", "set", "tuple", "frozenset", "Iterable", "Sequence", "Collection",
    "Set", "FrozenSet", "Tuple", "Array", "ReadonlyArray",
)

_DICTIONARY_HEADS = (
    "Dictionary", "IDictionary", "IReadOnlyDictionary", "dict", "Map", "Mapping", "Dict",
)

# Single-arg unwrap heads (Python typing). `Optional[T]` collapses to T.
_OPTIONAL_HEADS = ("Optional",)

# The members of a union that only say "may be absent": `Order | None` is Order.
_NONE_TYPES = ("None", "null", "undefined")


def build_class_index(project: Project) -> dict[str, str]:
    """Map both qualified and (when unambiguous) short class names → qualified name.

    Cached on the Project instance so repeated callers share the work.
    """
    cached: dict[str, str] | None = getattr(project, "_assoc_index", None)
    if cached is not None:
        return cached

    index: dict[str, str] = {}
    short_counts: dict[str, int] = {}
    for cls in project.iter_classes():
        index[cls.qualified_name] = cls.qualified_name
        short_counts[cls.name] = short_counts.get(cls.name, 0) + 1
    for cls in project.iter_classes():
        if short_counts[cls.name] == 1:
            index.setdefault(cls.name, cls.qualified_name)

    object.__setattr__(project, "_assoc_index", index)
    return index


def base_name(base: str) -> str:
    """The class of a base as the code writes it, without the generic
    arguments: `IState<Npc, Context>` is `IState`, `Generic[T]` is `Generic`."""
    return re.split(r"[<\[]", base, maxsplit=1)[0].strip()


def resolve_base(base: str, project: Project) -> str | None:
    """The project class of a base: by its qualified name, else by a short
    name that only one class has. None for a base outside the project."""
    plain = base_name(base)
    index = build_class_index(project)
    return index.get(plain) or index.get(plain.split(".")[-1])


def resolve_association(raw_type: str, project: Project) -> tuple[str | None, str]:
    """Return (target qualified name, multiplicity) for an attribute type, or
    (None, "") if it doesn't reference a project class.

    Multiplicity is "*" for arrays / collections / dictionaries and "" otherwise.

    The wrappers nest, so each one recurses on its inner type:
    `Optional[list['Order']]` and `List<Order?>` both reach `Order`. A Python
    forward reference keeps its quotes in the parsed type (`'Order'`), and a
    quoted type is the type without the quotes.
    """
    candidate = _unquote(raw_type or "")
    if not candidate:
        return None, ""

    # PEP 604 / TypeScript unions. A union of two project classes names no
    # single target, so it resolves to nothing, as before.
    members = _split_generic_args(candidate, separator="|")
    if len(members) > 1:
        present = [m for m in members if _unquote(m) not in _NONE_TYPES]
        return resolve_association(present[0], project) if len(present) == 1 else (None, "")

    if candidate.endswith("?"):
        return resolve_association(candidate[:-1], project)

    if candidate.endswith(("[]", "[,]")):
        target, _ = resolve_association(candidate.rsplit("[", 1)[0], project)
        return target, "*" if target else ""

    # `List<T>` and the Python subscript generics `list[T]`, `dict[K, V]`.
    for opening, closing in (("<", ">"), ("[", "]")):
        if opening in candidate and candidate.endswith(closing):
            head, _, rest = candidate.partition(opening)
            name = head.strip().split(".")[-1]
            args = _split_generic_args(rest[:-1])
            if not args:
                return None, ""
            if name in COLLECTION_WRAPPERS or name in _DICTIONARY_HEADS:
                inner = args[0] if name in COLLECTION_WRAPPERS else args[-1]
                target, _ = resolve_association(inner, project)
                return target, "*" if target else ""
            if name in _OPTIONAL_HEADS or name == "Union":
                return resolve_association(" | ".join(args), project)
            candidate = head.strip()
            break

    index = build_class_index(project)
    target = index.get(candidate.split(".")[-1]) or index.get(candidate)
    if target is None:
        return None, ""
    return target, ""


def _unquote(text: str) -> str:
    """`'Order'` and `"Order"` are `Order`: a Python forward reference."""
    text = text.strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1].strip()
    return text


def _split_generic_args(inner: str, separator: str = ",") -> list[str]:
    """Split a generic-arg list (or a union with `|`), respecting nested <> and []."""
    out: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in inner:
        if ch in ("<", "["):
            depth += 1
            current.append(ch)
        elif ch in (">", "]"):
            depth -= 1
            current.append(ch)
        elif ch == separator and depth == 0:
            out.append("".join(current))
            current = []
        else:
            current.append(ch)
    if current:
        out.append("".join(current))
    return out
