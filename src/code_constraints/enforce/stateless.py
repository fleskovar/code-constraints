"""`@stateless` and the `stateless-classes` rule: a class that holds no state.

One checker serves both. The tag path (`enforce.engine`, `F-` keys through
`tag-conformance`) builds its targets from the tags on the classes; the rule
(`lint.rules.stateless_classes`, `V-` keys) builds them from globs in
`rules.yaml`. Either way a target is a qualified class name and a
`StatelessSpec`:

* `strict`    — the class declares no attributes, its own or inherited from a
  project base class;
* `constants` — constants only: no instance state and no class-level value that
  can change;
* `init`      — fields are set during construction and never changed after.

`deep=True` (constants and init) also requires the type of every held field to
be free of changing state; `allow` names the types it trusts without proof.

Spec: docs/superpowers/specs/2026-12-08-stateless-rule-design.md
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from code_constraints.core.annotations import literal_set
from code_constraints.core.model import Attribute, Class, Project, RuleAnnotation
from code_constraints.core.sources import Source
from code_constraints.enforce.model import Finding

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

RULE = "stateless"
Mode = Literal["strict", "constants", "init"]
MODES: tuple[str, ...] = ("strict", "constants", "init")

#: Method names that change a collection in place, per language. A call to one
#: on a field of the receiver, outside construction, changes the object's state.
MUTATING_METHODS: dict[str, frozenset[str]] = {
    "python": frozenset(
        {"append", "extend", "insert", "pop", "remove", "clear", "update", "add",
         "discard", "setdefault", "popitem", "sort", "reverse"}
    ),
    "csharp": frozenset(
        {"Add", "AddRange", "Insert", "InsertRange", "Remove", "RemoveAt", "RemoveAll",
         "RemoveRange", "Clear", "Push", "Pop", "Enqueue", "Dequeue", "TryAdd",
         "TryRemove", "TryDequeue", "TryPop", "AddOrUpdate", "GetOrAdd", "Sort",
         "Reverse", "UnionWith", "ExceptWith", "IntersectWith"}
    ),
}


@dataclass(frozen=True)
class StatelessSpec:
    mode: Mode = "strict"
    deep: bool = False
    allow: frozenset[str] = frozenset()

    def label(self) -> str:
        """How the requirement reads in a message: `@stateless(mode="init", deep=True)`."""
        parts = [f'mode="{self.mode}"']
        if self.deep and self.mode != "strict":
            parts.append("deep=True")
        return f"@stateless({', '.join(parts)})"


DEFAULT = StatelessSpec()

# ---------------------------------------------------------------- options


# The boolean spellings of the six languages, mapped to Python before
# `ast.literal_eval` reads the value.
_BOOLS = {"true": True, "false": False, "True": True, "False": False}


def _literal(text: str) -> Any:
    text = text.strip()
    if text in _BOOLS:
        return _BOOLS[text]
    try:
        return ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return _INVALID


_INVALID = object()


def parse_spec(rule: RuleAnnotation) -> tuple[StatelessSpec, list[str]]:
    """The spec a tag asks for, and the names of its options that are not valid.

    An invalid option falls back to its default, so the class is still checked;
    the caller reports the bad option as a finding of its own. Option names are
    matched case-insensitively (C# writes `Mode`, `Deep`, `Allow`).
    """
    kwargs = {name.lower(): value for name, value in rule.kwargs.items()}
    bad: list[str] = []

    mode: str = DEFAULT.mode
    if "mode" in kwargs:
        value = _literal(kwargs["mode"])
        if isinstance(value, str) and value in MODES:
            mode = value
        else:
            bad.append("mode")

    deep = DEFAULT.deep
    if "deep" in kwargs:
        value = _literal(kwargs["deep"])
        if isinstance(value, bool):
            deep = value
        else:
            bad.append("deep")

    allow: frozenset[str] = frozenset()
    if "allow" in kwargs:
        raw = kwargs["allow"].strip()
        # C#: `new[] { "Clock" }` -> the braces hold the names.
        if raw.startswith("new"):
            raw = raw[raw.find("{") :] if "{" in raw else ""
        allow = frozenset(literal_set(raw))
        if raw and not allow:
            bad.append("allow")

    return StatelessSpec(mode, deep, allow), bad  # type: ignore[arg-type]


def spec_from_options(options: Mapping[str, Any]) -> StatelessSpec:
    """The spec of a `stateless-classes` entry, from already-typed YAML values.
    Raises `ValueError` on a value that is not valid."""
    mode = options.get("mode", DEFAULT.mode)
    if mode not in MODES:
        raise ValueError(f"'mode' must be one of {', '.join(MODES)}; got {mode!r}")
    deep = options.get("deep", DEFAULT.deep)
    if not isinstance(deep, bool):
        raise ValueError(f"'deep' must be true or false; got {deep!r}")
    allow = options.get("allow", [])
    if not isinstance(allow, list) or not all(isinstance(a, str) for a in allow):
        raise ValueError(f"'allow' must be a list of type names; got {allow!r}")
    return StatelessSpec(mode, deep, frozenset(allow))


def tagged_targets(project: Project) -> tuple[dict[str, StatelessSpec], list[Finding]]:
    """The classes tagged `@stateless`, and one finding per invalid option."""
    targets: dict[str, StatelessSpec] = {}
    findings: list[Finding] = []
    for cls in project.iter_classes():
        rule = next((r for r in cls.rules if r.name == RULE), None)
        if rule is None or _rule_only(rule):
            continue
        spec, bad = parse_spec(rule)
        targets[cls.qualified_name] = spec
        loc = cls.location
        for name in bad:
            findings.append(
                Finding(
                    rule=RULE,
                    qualified_name=cls.qualified_name,
                    message=(
                        f"'{cls.qualified_name}' has an invalid @stateless option "
                        f"'{name}' ({rule.kwargs.get(name) or _value(rule, name)}); "
                        f"the default is used until it is fixed."
                    ),
                    file=loc.file if loc else "",
                    line=loc.start_line if loc else 0,
                    detail=f"option:{name}",
                )
            )
    return targets, findings


def _rule_only(rule: RuleAnnotation) -> bool:
    """A trait that only a `stateless-classes` rule gives: that rule checks it,
    under its own key, so the tag check leaves it alone."""
    return bool(rule.origins) and all(o.startswith("rule:") for o in rule.origins)


def _value(rule: RuleAnnotation, name: str) -> str:
    return next((v for k, v in rule.kwargs.items() if k.lower() == name), "")


# ---------------------------------------------------------------- the checker


def check(
    root: Source,
    lang: str,
    project: Project,
    targets: dict[str, StatelessSpec],
    *,
    analysis: str = "heuristic",
    model: BehaviourModel | None = None,
) -> list[Finding]:
    """Every way a target class holds state."""
    if not targets:
        return []
    kinds = _member_kinds(root, lang, project)
    findings = _structural(project, targets, lang, kinds)
    body = _body(root, lang, project, targets)
    if analysis == "effects" and model is not None:
        # The effects analysis sees writes from other classes and through any
        # alias; it replaces the heuristic's writes. Caches are not effects.
        body = [f for f in body if f.detail.startswith("cache:")] + _effects_body(
            model, project, targets
        )
    findings.extend(body)
    findings.extend(_deep(root, lang, project, targets, kinds))
    return findings


def _effects_body(
    model: BehaviourModel, project: Project, targets: dict[str, StatelessSpec]
) -> list[Finding]:
    """Writes and in-place changes of a target's fields (its own and its project
    bases'), outside construction, from any function. The details match the
    heuristic's (`<method>.<field>`, `<Base>.<method>.<field>`) for the class's
    own methods, so a granted exception keeps its key across the switch; a write
    from another class is `<writer qn>.<field>`."""
    from code_constraints.effects.conformance import field_mutations

    by_qn = {c.qualified_name: c for c in project.iter_classes()}
    by_short: dict[str, list[Class]] = {}
    for c in by_qn.values():
        by_short.setdefault(c.name, []).append(c)
    owners_of: dict[str, set[str]] = {}
    for qn in targets:
        cls = by_qn.get(qn)
        if cls is not None:
            owners_of[qn] = {qn} | {b.qualified_name for b in project_bases(cls, by_short)}
    every_owner = set().union(*owners_of.values()) if owners_of else set()

    out: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    for owner_cls, fld, f, ev, _own, static in field_mutations(
        model, every_owner, static_in_constructor=True, nested=True
    ):
        for qn, owners in owners_of.items():
            if owner_cls not in owners:
                continue
            spec = targets[qn]
            if f.owner in owners:
                prefix = "" if f.owner == qn else f"{f.owner.rsplit('.', 1)[-1]}."
                detail = f"{prefix}{f.name}.{fld}"
                who = f"'{prefix}{f.name}'"
            else:
                detail = f"{f.qn}.{fld}"
                who = f"'{f.qn}'"
            if (qn, detail) in seen:
                continue
            seen.add((qn, detail))
            what = "class-level" if static else "field"
            out.append(
                Finding(
                    rule=RULE,
                    qualified_name=qn,
                    message=f"'{qn}' is {spec.label()} but {who} changes {what} '{fld}' ({ev.text}).",
                    file=ev.loc.file if ev.loc else f.file,
                    line=ev.loc.line if ev.loc else f.line,
                    detail=detail,
                )
            )
    return out


# ---------------------------------------------------------------- deep mode


def _proven(project: Project, targets: dict[str, StatelessSpec], lang: str) -> frozenset[str]:
    """Short names of the project types deep mode accepts on the strength of
    their own check: stateless in strict mode or with deep=True, by tag or by
    rule target. In C# a `readonly struct`, and in Julia a non-mutable struct,
    is accepted when its own fields are all safe."""
    from code_constraints.enforce.stateless_types import unsafe_types

    specs = dict(tagged_targets(project)[0])
    specs.update(targets)
    ok = {
        qn.rsplit(".", 1)[-1]
        for qn, spec in specs.items()
        if spec.mode == "strict" or spec.deep
    }
    values = [
        c
        for c in project.iter_classes()
        if (lang == "csharp" and c.kind == "struct" and "readonly" in c.modifiers)
        or (lang == "julia" and c.attributes and all(a.is_readonly for a in c.attributes))
    ]
    enums = _enums(project)
    changed = True
    while changed:  # a value type is safe when its fields are: grow to a fixpoint
        changed = False
        for c in values:
            if c.name in ok:
                continue
            if all(
                not unsafe_types(a.type, lang, deep_ok=frozenset(ok), enums=enums)
                for a in c.attributes
                if not a.is_static
            ):
                ok.add(c.name)
                changed = True
    return frozenset(ok)


def _enums(project: Project) -> frozenset[str]:
    return frozenset(c.name for c in project.iter_classes() if c.kind == "enum")


def _field_types(
    root: Source, lang: str, project: Project, qns: list[str]
) -> dict[str, dict[str, str]]:
    """qn -> field -> a type the model does not carry, for every class at once."""
    if lang == "python":
        from code_constraints.python.conformance import field_types

        return field_types(root, project, qns)
    return {}


def _deep(
    root: Source,
    lang: str,
    project: Project,
    targets: dict[str, StatelessSpec],
    kinds: dict[tuple[str, str], str],
) -> list[Finding]:
    """Deep mode: every field the mode allows must hold a type that is proven
    free of changing state. Instance fields in init mode, constants in both
    constants and init mode."""
    from code_constraints.enforce.stateless_types import (
        BARE_WRAPPERS,
        literal_type,
        short,
        split_type,
        unsafe_types,
    )

    deep_targets = {qn: s for qn, s in targets.items() if s.deep and s.mode != "strict"}
    if not deep_targets:
        return []
    proven = _proven(project, targets, lang)
    enums = _enums(project)
    by_qn = {c.qualified_name: c for c in project.iter_classes()}
    by_short: dict[str, list[Class]] = {}
    for c in by_qn.values():
        by_short.setdefault(c.name, []).append(c)

    all_declared = _field_types(root, lang, project, list(deep_targets))
    out: list[Finding] = []
    for qn, spec in deep_targets.items():
        cls = by_qn.get(qn)
        if cls is None:
            continue
        loc = cls.location
        declared = all_declared.get(qn, {})
        for owner, attr in _attributes_with_bases(cls, by_short):
            if _is_housekeeping(attr.name, lang):
                continue
            kind = kinds.get((owner.qualified_name, attr.name))
            if kind == "computed":
                continue
            if kind in ("const", "constant"):
                attr = replace(attr, is_static=True, is_readonly=True)
            elif kind == "instance":
                attr = replace(attr, is_static=False)
            if _forbidden(attr, spec, lang) is not None:
                continue  # already reported as an attribute the mode forbids
            type_text = attr.type or (declared.get(attr.name, "") if owner is cls else "")
            if attr.is_static and (not type_text or short(split_type(type_text)[0]) in BARE_WRAPPERS and not split_type(type_text)[1]):
                type_text = literal_type(attr.default, lang) or type_text
            unsafe = unsafe_types(
                type_text, lang, trusted=spec.allow, deep_ok=proven - {cls.name}, enums=enums
            )
            for name in unsafe:
                held = "a value of unknown type" if name == "?" else f"'{name}'"
                out.append(
                    Finding(
                        rule=RULE,
                        qualified_name=qn,
                        message=(
                            f"'{qn}' is {spec.label()} but field '{attr.name}' holds "
                            f"{held}, which is not proven stateless. Tag it @stateless "
                            f"(strict, or with deep=True), declare its type, or list it "
                            f"in allow."
                        ),
                        file=loc.file if loc else "",
                        line=loc.start_line if loc else 0,
                        detail=f"deep:{attr.name}->{name}",
                    )
                )
    return out


def _body(
    root: Source, lang: str, project: Project, targets: dict[str, StatelessSpec]
) -> list[Finding]:
    """The per-language part: what the methods do to the receiver."""
    if lang == "python":
        from code_constraints.python.conformance import stateless_body

        return stateless_body(root, project, targets)
    if lang == "csharp":
        from code_constraints.csharp.conformance import stateless_body as cs_body

        return cs_body(root, project, targets)
    if lang in ("julia", "lua", "odin"):
        import importlib

        module = importlib.import_module(f"code_constraints.{lang}.conformance")
        return module.stateless_body(root, project, targets)
    return []


def _member_kinds(root: Source, lang: str, project: Project) -> dict[tuple[str, str], str]:
    """Per-language facts about members that the model does not carry."""
    if lang == "csharp":
        from code_constraints.csharp.conformance import member_kinds

        return member_kinds(root)
    if lang == "python":
        from code_constraints.python.conformance import member_kinds as py_kinds

        return py_kinds(root, project)
    return {}


# ---------------------------------------------------------------- structural part


def _is_housekeeping(name: str, lang: str) -> bool:
    """Names the language needs for the class to work, which hold no state:
    Python dunders (`__slots__`, `__match_args__`), Lua metamethods (`__index`)."""
    if lang == "lua":
        return name.startswith("__")
    return name.startswith("__") and name.endswith("__")


def _upper(name: str) -> bool:
    letters = name.lstrip("_")
    return bool(letters) and letters == letters.upper() and any(c.isalpha() for c in letters)


def is_constant(attr: Attribute, lang: str) -> bool:
    """A class-level value that cannot change.

    Python: an UPPER_CASE name or a `Final` annotation. C#: `const` or
    `static readonly`. TypeScript: `static readonly`. Lua: an UPPER_CASE field.
    Julia and Odin have no type-scoped constants, so nothing is one there."""
    if not attr.is_static:
        return False
    if lang == "python":
        return _upper(attr.name) or "Final" in attr.type
    if lang in ("csharp", "typescript"):
        return attr.is_readonly
    if lang == "lua":
        return _upper(attr.name)
    return False


def _forbidden(attr: Attribute, spec: StatelessSpec, lang: str) -> str | None:
    """Why `attr` is state under `spec`, or None when the mode allows it."""
    if spec.mode == "strict":
        return "static attribute" if attr.is_static else "instance attribute"
    if attr.is_static:
        return None if is_constant(attr, lang) else "class-level attribute that is not a constant"
    if spec.mode == "constants":
        return "instance attribute"
    # init: an instance field set at construction is the point of the mode. In
    # TypeScript the compiler enforces "never reassigned" when it is `readonly`,
    # and the heuristic analysis has no body walker, so `readonly` is required.
    if lang == "typescript" and not attr.is_readonly:
        return "instance field that is not readonly"
    return None


def _structural(
    project: Project,
    targets: dict[str, StatelessSpec],
    lang: str,
    kinds: dict[tuple[str, str], str] | None = None,
) -> list[Finding]:
    kinds = kinds or {}
    by_qn = {c.qualified_name: c for c in project.iter_classes()}
    by_short: dict[str, list[Class]] = {}
    for c in by_qn.values():
        by_short.setdefault(c.name, []).append(c)

    out: list[Finding] = []
    for qn, spec in targets.items():
        cls = by_qn.get(qn)
        if cls is None:
            continue
        loc = cls.location
        for owner, attr in _attributes_with_bases(cls, by_short):
            if _is_housekeeping(attr.name, lang):
                continue
            kind = kinds.get((owner.qualified_name, attr.name))
            if kind == "computed":
                continue  # a property with no backing field holds nothing
            if kind in ("const", "constant"):
                attr = replace(attr, is_static=True, is_readonly=True)
            elif kind == "instance":
                attr = replace(attr, is_static=False)
            why = _forbidden(attr, spec, lang)
            if why is None:
                continue
            inherited = owner is not cls
            detail = f"attr:{owner.name}.{attr.name}" if inherited else f"attr:{attr.name}"
            where = f" (inherited from '{owner.qualified_name}')" if inherited else ""
            out.append(
                Finding(
                    rule=RULE,
                    qualified_name=qn,
                    message=(
                        f"'{qn}' is {spec.label()} but declares {why} "
                        f"'{attr.name}'{where}."
                    ),
                    file=loc.file if loc else "",
                    line=loc.start_line if loc else 0,
                    detail=detail,
                )
            )
    return out


def project_bases(cls: Class, by_short: dict[str, list[Class]]) -> list[Class]:
    """The project classes `cls` derives from, nearest first, each once. Bases
    are matched by short name (the parsers keep bases as written), as the
    `sealed` check does; a cycle in a broken hierarchy ends the walk."""
    seen = {cls.qualified_name}
    out: list[Class] = []
    queue = [cls]
    while queue:
        current = queue.pop(0)
        for base in current.bases:
            short = base.split("[", 1)[0].split("<", 1)[0].rsplit(".", 1)[-1].strip()
            for candidate in by_short.get(short, []):
                if candidate.qualified_name in seen:
                    continue
                seen.add(candidate.qualified_name)
                out.append(candidate)
                queue.append(candidate)
    return out


def _attributes_with_bases(
    cls: Class, by_short: dict[str, list[Class]]
) -> list[tuple[Class, Attribute]]:
    own = [(cls, a) for a in cls.attributes]
    names = {a.name for a in cls.attributes}
    inherited: list[tuple[Class, Attribute]] = []
    for base in project_bases(cls, by_short):
        for attr in base.attributes:
            if attr.name in names:
                continue  # redeclared by a nearer class: reported there
            names.add(attr.name)
            inherited.append((base, attr))
    return own + inherited
