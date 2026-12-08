"""Deep mode of `@stateless`: is the type a field holds free of changing state?

`unsafe_types` reads a declared type as written (`tuple[Clock, ...]`,
`ImmutableArray<string>`, `Vector{Float64}`, `int | None`) and returns the
names in it that are not proven safe. A name is safe when it is

1. a built-in immutable value type of the language (`SAFE_TYPES`);
2. a safe generic wrapper whose type arguments are all safe (`SAFE_GENERICS`);
3. an enum of the project;
4. a project type that is proven stateless (`deep_ok`: tagged or targeted in
   strict mode, or with deep=True);
5. a name the tag or rule trusts (`allow`).

Anything else is unsafe: a mutable collection, an untagged project class, a
third-party type, and an empty type (`?`), which cannot be proven.
"""

from __future__ import annotations

import ast

SAFE_TYPES: dict[str, frozenset[str]] = {
    "python": frozenset(
        {"int", "float", "complex", "bool", "str", "bytes", "None", "NoneType",
         "Decimal", "Fraction", "date", "time", "datetime", "timedelta", "timezone",
         "UUID", "Path", "PurePath", "PurePosixPath", "PureWindowsPath", "range",
         "Literal"}
    ),
    "csharp": frozenset(
        {"bool", "byte", "sbyte", "short", "ushort", "int", "uint", "long", "ulong",
         "nint", "nuint", "char", "float", "double", "decimal", "string", "String",
         "Boolean", "Byte", "Int16", "Int32", "Int64", "UInt16", "UInt32", "UInt64",
         "Single", "Double", "Decimal", "Char", "DateTime", "DateTimeOffset",
         "DateOnly", "TimeOnly", "TimeSpan", "Guid"}
    ),
    "typescript": frozenset(
        {"number", "string", "boolean", "bigint", "symbol", "null", "undefined"}
    ),
    "julia": frozenset(
        {"Int", "Int8", "Int16", "Int32", "Int64", "Int128", "UInt", "UInt8", "UInt16",
         "UInt32", "UInt64", "UInt128", "Float16", "Float32", "Float64", "Bool", "Char",
         "String", "Symbol", "Nothing", "Missing", "BigInt", "BigFloat", "Rational",
         "Complex"}
    ),
    "odin": frozenset(
        {"int", "uint", "uintptr", "i8", "i16", "i32", "i64", "i128", "u8", "u16",
         "u32", "u64", "u128", "f16", "f32", "f64", "bool", "b8", "b16", "b32", "b64",
         "rune", "string", "cstring", "typeid", "complex32", "complex64", "complex128",
         "quaternion64", "quaternion128", "quaternion256"}
    ),
    "lua": frozenset({"number", "string", "boolean", "nil"}),
}

SAFE_GENERICS: dict[str, frozenset[str]] = {
    "python": frozenset(
        {"tuple", "Tuple", "frozenset", "FrozenSet", "Optional", "Union", "Final",
         "ClassVar", "Annotated"}
    ),
    "csharp": frozenset(
        {"ImmutableArray", "ImmutableList", "ImmutableDictionary", "ImmutableHashSet",
         "ImmutableSortedSet", "ImmutableSortedDictionary", "ImmutableQueue",
         "ImmutableStack", "Nullable"}
    ),
    "typescript": frozenset({"ReadonlyArray"}),
    "julia": frozenset({"Tuple", "NTuple", "Union", "Some"}),
    "odin": frozenset(),
    "lua": frozenset(),
}

# Python wrappers whose bare form (`x: Final = 3`) says nothing about the type.
BARE_WRAPPERS = frozenset({"Final", "ClassVar"})


def short(name: str) -> str:
    return name.strip().rsplit(".", 1)[-1].strip()


def _split_top(text: str, sep: str) -> list[str]:
    """Split on `sep` outside brackets."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in text:
        if ch in "[<{(":
            depth += 1
        elif ch in "]>})":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def split_type(text: str) -> tuple[str, list[str]]:
    """`tuple[Clock, ...]` -> ("tuple", ["Clock", "..."])."""
    text = text.strip()
    for open_, close in (("[", "]"), ("<", ">"), ("{", "}")):
        idx = text.find(open_)
        if idx > 0 and text.endswith(close):
            return text[:idx].strip(), _split_top(text[idx + 1 : -1], ",")
    return text, []


def unsafe_types(
    type_text: str,
    lang: str,
    *,
    trusted: frozenset[str] = frozenset(),
    deep_ok: frozenset[str] = frozenset(),
    enums: frozenset[str] = frozenset(),
) -> list[str]:
    """The names in `type_text` that are not proven free of changing state,
    or `["?"]` when there is no type to read."""
    text = type_text.strip()
    if not text:
        return ["?"]
    safe = SAFE_TYPES.get(lang, frozenset()) | trusted | deep_ok | enums
    generics = SAFE_GENERICS.get(lang, frozenset())
    out: list[str] = []

    def visit(t: str) -> None:
        t = t.strip()
        if not t or t in ("...", "*"):
            return
        if t[0] in "\"'`" or t.lstrip("-").replace(".", "", 1).isdigit():
            return  # a literal type (`"a" | "b"`, `Literal[3]` arguments)
        alternatives = _split_top(t, "|")
        if len(alternatives) > 1:
            for alt in alternatives:
                visit(alt)
            return
        if lang == "csharp" and t.endswith("?"):
            visit(t[:-1])
            return
        if lang == "typescript" and t.startswith("readonly ") and t.endswith("[]"):
            visit(t[len("readonly ") : -2])
            return
        if lang == "odin" and t.startswith("[") and "]" in t:
            size = t[1 : t.index("]")]
            if size.strip().isdigit():  # a fixed array is a value
                visit(t[t.index("]") + 1 :])
                return
            out.append(t)
            return
        if t.endswith("[]") or t.startswith(("^", "[")):
            out.append(t)  # arrays, slices and pointers can be changed in place
            return
        head, args = split_type(t)
        name = short(head)
        if name in safe and not args:
            return
        if name in safe and name == "Literal":
            return
        if name in generics or (name in safe and args):
            for arg in args:
                visit(arg)
            return
        out.append(name)

    visit(text)
    seen: set[str] = set()
    return [n for n in out if not (n in seen or seen.add(n))]


def literal_type(default: str | None, lang: str) -> str:
    """The type of a literal default value, for a constant declared without one
    (`LIMIT = 10` -> "int", `ITEMS = []` -> "list"). "" when it is not a literal."""
    if not default:
        return ""
    text = default.strip()
    if lang == "lua":
        if text.startswith(("'", '"', "[[")):
            return "string"
        if text in ("true", "false"):
            return "boolean"
        if text == "nil":
            return "nil"
        text = text.replace("0x", "")
        return "number" if text.replace(".", "", 1).replace("-", "", 1).isdigit() else ""
    if lang == "typescript":
        if text.startswith(("'", '"', "`")):
            return "string"
        if text in ("true", "false"):
            return "boolean"
        if text.startswith("["):
            return "Array"
        if text.startswith("{"):
            return "Object"
        return "number" if text.replace(".", "", 1).replace("-", "", 1).isdigit() else ""
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        if text.startswith("frozenset("):
            return "frozenset"
        return ""
    return _python_type(value)


def _python_type(value: object) -> str:
    if value is None:
        return "None"
    if isinstance(value, tuple):
        inner = sorted({_python_type(v) for v in value})
        return f"tuple[{', '.join(inner)}, ...]" if inner else "tuple"
    return type(value).__name__
