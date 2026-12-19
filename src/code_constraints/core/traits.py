"""Traits: the tags of the catalog, declared in `.cdec/rules.yaml` instead of
(or as well as) in the code.

A project gives a class or a method a trait in two ways: a tag in the code,
through the shim of its language, and an entry of the `traits:` section of
`rules.yaml`:

    traits:
      - classes: ["app.services.*"]
        stateless: {mode: init, deep: true}
        sealed: true
      - methods: ["app.game.Loop.tick"]
        spine: {name: "Game loop"}

Two rules imply traits too: `stateless-classes` (`stateless`) and
`implementation-locks` with `targets` (`locked`).

Right after a parse, `apply_traits` adds every trait to the model as a
`RuleAnnotation` whose `origins` say where it was declared. From there every
consumer (the checks, the diagrams, the web app, the snapshots) treats it as a
tag. Where the code and `rules.yaml` declare one tag with different options,
the element carries both, and `conflicts` reports it: `cdec` never chooses.

Spec: docs/superpowers/specs/2026-12-09-rules-yaml-traits-design.md
"""

from __future__ import annotations

import ast
import copy
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml

from code_constraints.core.model import Class, DiffStatus, Project, RuleAnnotation
from code_constraints.core.rules import RULE_CATALOG, RuleSpec
from code_constraints.core.sources import Source, SourceTree

if TYPE_CHECKING:
    from code_constraints.lint.rules.base import Violation

RULES_FILENAME = "rules.yaml"
CODE = "code"

Selector = Literal["classes", "methods"]
#: A tag of an entry: (tag id, positional values, keyword values), all as
#: Python values from the YAML.
TagValue = tuple[str, tuple[Any, ...], tuple[tuple[str, Any], ...]]

_TARGET_OF: dict[Selector, str] = {"classes": "class", "methods": "operation"}
_ENTRY_KEYS = frozenset({"classes", "methods", "ignore"})


class TraitsError(ValueError):
    """The `traits:` section is not valid. The run stops, as for a bad rule."""


@dataclass(frozen=True)
class TraitEntry:
    origin: str
    selector: Selector
    globs: tuple[str, ...]
    ignore: tuple[str, ...]
    tags: tuple[TagValue, ...]
    line: int = 0  # the entry's line in rules.yaml (1-based); 0 for a rule


# ---------------------------------------------------------------- loading


def load_traits(config_dir: Path | None) -> list[TraitEntry]:
    """Every trait a project declares outside the code: the `traits:` entries
    of `rules.yaml`, then the traits that its rules imply."""
    if config_dir is None:
        return []
    path = Path(config_dir) / RULES_FILENAME
    if not path.is_file():
        return []
    entries = _traits_section(path)
    entries.extend(_rule_traits(Path(config_dir)))
    return entries


def _traits_section(path: Path) -> list[TraitEntry]:
    text = path.read_text(encoding="utf-8")
    try:
        node = yaml.compose(text)
    except yaml.YAMLError as exc:
        raise TraitsError(f"{path}: not valid YAML ({exc})") from exc
    if not isinstance(node, yaml.MappingNode):
        return []
    section = next((v for k, v in node.value if k.value == "traits"), None)
    if section is None:
        return []
    raw = yaml.safe_load(yaml.serialize(section))
    if raw is None:
        return []
    if not isinstance(section, yaml.SequenceNode) or not isinstance(raw, list):
        raise TraitsError(f"{path}: 'traits' must be a list of entries")
    out: list[TraitEntry] = []
    for index, (item, item_node) in enumerate(zip(raw, section.value)):
        where = f"{path.name}: traits[{index}]"
        out.append(
            _entry(item, where, f"rules.yaml#traits[{index}]", item_node.start_mark.line + 1)
        )
    return out


def _entry(item: Any, where: str, origin: str, line: int) -> TraitEntry:
    if not isinstance(item, dict):
        raise TraitsError(f"{where}: an entry must be a mapping")
    selectors = [k for k in ("classes", "methods") if k in item]
    if len(selectors) != 1:
        raise TraitsError(f"{where}: give exactly one of 'classes' or 'methods'")
    selector: Selector = selectors[0]  # type: ignore[assignment]
    globs = _globs(item[selector], where, selector)
    ignore = _globs(item.get("ignore", []), where, "ignore")
    tags: list[TagValue] = []
    for key, value in item.items():
        if key in _ENTRY_KEYS:
            continue
        tags.append(_tag(str(key), value, selector, where))
    if not tags:
        raise TraitsError(f"{where}: the entry gives no trait")
    return TraitEntry(origin, selector, globs, ignore, tuple(tags), line)


def _globs(value: Any, where: str, key: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TraitsError(f"{where}: '{key}' must be a list of qualified-name globs")
    return tuple(value)


def _tag(key: str, value: Any, selector: Selector, where: str) -> TagValue:
    spec = RULE_CATALOG.get(key)
    if spec is None:
        known = ", ".join(sorted(RULE_CATALOG))
        raise TraitsError(f"{where}: unknown trait '{key}'; the traits are {known}")
    target = _TARGET_OF[selector]
    if target not in spec.targets:
        what = "a method" if target == "operation" else "a class"
        raise TraitsError(f"{where}: '{key}' cannot be given to {what}")
    if value is True:
        return (key, (), ())
    if value is False or value is None:
        raise TraitsError(f"{where}: '{key}' must be true, a value or a mapping of options")
    if isinstance(value, dict):
        return (key, (), _kwargs(spec, value, where))
    if isinstance(value, (str, int, float)):
        return (key, (value,), ())
    raise TraitsError(f"{where}: '{key}' must be true, a value or a mapping of options")


def _kwargs(spec: RuleSpec, value: dict[Any, Any], where: str) -> tuple[tuple[str, Any], ...]:
    params = {p.lower() for p in spec.params}
    out: list[tuple[str, Any]] = []
    for name, v in value.items():
        lowered = str(name).lower()
        if lowered not in params:
            known = ", ".join(spec.params) or "none"
            raise TraitsError(
                f"{where}: unknown option '{name}' of '{spec.id}'; its options are {known}"
            )
        out.append((lowered, v))
    return tuple(out)


def _rule_traits(config_dir: Path) -> list[TraitEntry]:
    """The traits that `stateless-classes` and `implementation-locks.targets`
    imply, so their classes show the trait and conflicts with it are found."""
    from code_constraints.lint.config import ConfigError, _rule_entries, available_rule_files

    try:
        files = available_rule_files(config_dir)
    except ConfigError as exc:
        raise TraitsError(str(exc)) from exc
    out: list[TraitEntry] = []
    for path in files:
        try:
            rules = _rule_entries(config_dir, path)
        except ConfigError as exc:
            raise TraitsError(str(exc)) from exc
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            origin = f"rule:{rule.get('id', '')}"
            ignore = tuple(_as_list(rule.get("ignore")))
            if rule.get("type") == "stateless-classes" and rule.get("classes"):
                kwargs = tuple((k, rule[k]) for k in ("mode", "deep", "allow") if k in rule)
                out.append(
                    TraitEntry(origin, "classes", tuple(_as_list(rule["classes"])), ignore,
                               (("stateless", (), kwargs),))
                )
            elif rule.get("type") == "implementation-locks" and rule.get("targets"):
                targets = tuple(_as_list(rule["targets"]))
                for selector in ("classes", "methods"):
                    out.append(
                        TraitEntry(origin, selector, targets, ignore, (("locked", (), ()),))  # type: ignore[arg-type]
                    )
    return out


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def render(value: Any) -> str:
    """A YAML value as the source text a tag's option holds: strings quoted,
    booleans `true`/`false`, lists as JSON lists."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return json.dumps(list(value))
    return json.dumps(str(value))


# ---------------------------------------------------------------- the overlay


def overlay_source(
    project: Project, source: Source, language: str, config_dir: Path | None = None
) -> Project:
    """Add the traits of `config_dir`'s `rules.yaml` to `project`; without one,
    of the `.cdec/` folder that governs `source`."""
    from code_constraints.lint.config import find_config_dir

    tree = SourceTree.of(source)
    cfg = config_dir or tree.config_dir or find_config_dir(tree.root)
    return apply_traits(project, load_traits(cfg), language)


def apply_traits(project: Project, entries: list[TraitEntry], language: str) -> Project:
    """Give every element an entry selects the entry's traits. A trait that the
    element already has with the same options is not repeated: the existing
    annotation records the new origin. One with other options is added beside
    it, and the element is in conflict. Returns `project`, changed in place."""
    from code_constraints.lint.rules.base import match_any_glob

    project.trait_entries = list(entries)
    for entry in entries:
        for cls in project.iter_classes():
            if cls.status == DiffStatus.REMOVED:
                continue
            if entry.selector == "classes":
                if _selected(cls.qualified_name, entry, match_any_glob):
                    for tag in entry.tags:
                        _give(cls.rules, tag, entry.origin, language)
                continue
            for op in cls.operations:
                if _selected(f"{cls.qualified_name}.{op.name}", entry, match_any_glob):
                    for tag in entry.tags:
                        _give(op.rules, tag, entry.origin, language)
    return project


def _selected(qn: str, entry: TraitEntry, match: Any) -> bool:
    return match(qn, list(entry.globs)) and not (entry.ignore and match(qn, list(entry.ignore)))


def annotation(tag: TagValue, origin: str, language: str) -> RuleAnnotation:
    """A trait as the model holds a tag: its options as source text."""
    name, args, kwargs = tag
    return RuleAnnotation(
        name=name,
        args=[render(a) for a in args],
        kwargs={_key(k, language): render(v) for k, v in kwargs},
        origins=(origin,),
    )


def _key(name: str, language: str) -> str:
    # C# spells options as properties (`Mode`, `Allow`); the others as written.
    return name[:1].upper() + name[1:] if language == "csharp" else name


def _give(rules: list[RuleAnnotation], tag: TagValue, origin: str, language: str) -> None:
    new = annotation(tag, origin, language)
    for i, existing in enumerate(rules):
        if existing.name == new.name and same_options(new.name, existing, new):
            if origin not in existing.origins:
                before = existing.origins or (CODE,)
                rules[i] = replace(existing, origins=(*before, origin))
            return
    rules.append(new)


# ---------------------------------------------------------------- comparing


#: Pairs of different tags that contradict each other on one element. Empty in
#: this version; a pair added here is reported as a conflict like any other.
CONTRADICTIONS: frozenset[frozenset[str]] = frozenset()

_BOOLS = {"true": True, "false": False}


def same_options(tag: str, a: RuleAnnotation, b: RuleAnnotation) -> bool:
    """Whether two declarations of `tag` ask for the same thing: values parsed
    as literals in any language's spelling, names case-insensitive, lists as
    sets, and an option left out equal to its default."""
    spec = RULE_CATALOG.get(tag)
    return _normal(a, spec) == _normal(b, spec)


def _normal(rule: RuleAnnotation, spec: RuleSpec | None) -> dict[str, Any]:
    params = [p.lower() for p in spec.params] if spec else []
    out: dict[str, Any] = {k.lower(): _norm_value(v) for k, v in (spec.defaults.items() if spec else ())}
    for i, text in enumerate(rule.args):
        out[params[i] if i < len(params) else f"#{i}"] = _norm_text(text)
    for key, text in rule.kwargs.items():
        out[key.lower()] = _norm_text(text)
    return out


def _norm_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set, frozenset)):
        return frozenset(_norm_value(v) for v in value)
    return value


def _norm_text(text: str) -> Any:
    raw = text.strip()
    if raw.lower() in _BOOLS:
        return _BOOLS[raw.lower()]
    if raw.startswith("new") and "{" in raw:  # C#: new[] { "A", "B" }
        raw = "[" + raw[raw.find("{") + 1 : raw.rfind("}")] + "]"
    elif raw.startswith("{") and raw.endswith("}"):  # Lua: { "A", "B" }
        raw = "[" + raw[1:-1] + "]"
    try:
        value = ast.literal_eval(raw)
    except (ValueError, SyntaxError):
        return raw
    return _norm_value(value)


# ---------------------------------------------------------------- conflicts


@dataclass(frozen=True)
class Declaration:
    origin: str  # "code", "rules.yaml#traits[i]" or "rule:<id>"
    text: str
    file: str
    line: int


@dataclass(frozen=True)
class Conflict:
    qualified_name: str  # a class, or `<class>.<method>`
    tag: str
    declarations: tuple[Declaration, ...]


def is_code(rule: RuleAnnotation) -> bool:
    """Whether the code declares this tag."""
    return not rule.origins or CODE in rule.origins


def conflicts(project: Project, entries: list[TraitEntry] | None = None) -> list[Conflict]:
    """Every element that declares one tag more than once with different
    options, or two tags that contradict each other."""
    lines = {e.origin: e.line for e in entries or []}
    language = project.source_language
    out: list[Conflict] = []
    for cls in project.iter_classes():
        if cls.status == DiffStatus.REMOVED:
            continue
        loc = cls.location
        file, line = (loc.file, loc.start_line) if loc else ("", 0)
        elements = [(cls.qualified_name, cls.rules)] + [
            (f"{cls.qualified_name}.{op.name}", op.rules)
            for op in cls.operations
            if op.status != DiffStatus.REMOVED
        ]
        for qn, rules in elements:
            out.extend(_element_conflicts(qn, rules, language, file, line, lines))
    return out


def _element_conflicts(
    qn: str,
    rules: list[RuleAnnotation],
    language: str,
    file: str,
    line: int,
    lines: dict[str, int],
) -> list[Conflict]:
    out: list[Conflict] = []
    by_name: dict[str, list[RuleAnnotation]] = {}
    for rule in rules:
        by_name.setdefault(rule.name, []).append(rule)
    for name, group in by_name.items():
        if len(group) < 2 or all(same_options(name, group[0], r) for r in group[1:]):
            continue
        out.append(Conflict(qn, name, _declarations(group, language, file, line, lines)))
    for pair in CONTRADICTIONS:
        if pair <= set(by_name):
            group = [r for n in sorted(pair) for r in by_name[n]]
            out.append(Conflict(qn, " + ".join(sorted(pair)), _declarations(group, language, file, line, lines)))
    return out


def _declarations(
    group: list[RuleAnnotation], language: str, file: str, line: int, lines: dict[str, int]
) -> tuple[Declaration, ...]:
    out: list[Declaration] = []
    for rule in group:
        for origin in rule.origins or (CODE,):
            if origin == CODE:
                out.append(Declaration(CODE, code_text(rule, language), file, line))
            elif origin.startswith("rule:"):
                out.append(Declaration(origin, yaml_text(rule), ".cdec/rules.yaml", 0))
            else:
                out.append(Declaration(origin, yaml_text(rule), f".cdec/{RULES_FILENAME}", lines.get(origin, 0)))
    return tuple(out)


def code_text(rule: RuleAnnotation, language: str) -> str:
    """The tag as the code of `language` writes it."""
    spec = RULE_CATALOG.get(rule.name)
    parts = [*rule.args, *(f"{k} = {v}" if language == "csharp" else f"{k}={v}" for k, v in rule.kwargs.items())]
    inner = f"({', '.join(parts)})" if parts else ""
    if language == "csharp":
        return f"[{spec.csharp_name if spec else rule.name}{inner}]"
    if language in ("lua", "odin"):
        return f"@cdec {spec.annotation_name if spec else rule.name}{inner}"
    name = (spec.julia_name if language == "julia" else spec.python_name) if spec else rule.name
    return f"@{name}{inner}"


def yaml_text(rule: RuleAnnotation) -> str:
    """The trait as an entry of `traits:` writes it."""
    if rule.args and not rule.kwargs:
        return f"{rule.name}: {', '.join(_plain(a) for a in rule.args)}"
    if not rule.kwargs:
        return f"{rule.name}: true"
    body = ", ".join(f"{k[:1].lower() + k[1:]}: {_plain(v)}" for k, v in rule.kwargs.items())
    return f"{rule.name}: {{{body}}}"


def _plain(text: str) -> str:
    value = _norm_text(text)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, frozenset):
        return "[" + ", ".join(sorted(str(v) for v in value)) + "]"
    return str(value)


# ---------------------------------------------------------------- views


def views(project: Project) -> list[Project]:
    """The projects to check. With no conflict, `[project]`. Otherwise two
    copies, so that both sides of every conflict are checked: in the first the
    code's declaration stands, in the second the other one."""
    if not conflicts(project):
        return [project]
    return [_view(project, keep_code=True), _view(project, keep_code=False)]


def _view(project: Project, *, keep_code: bool) -> Project:
    view = copy.deepcopy(project)
    for cls in view.iter_classes():
        for holder in [cls, *cls.operations]:
            holder.rules = _resolved(holder.rules, keep_code)
    return view


def _resolved(rules: list[RuleAnnotation], keep_code: bool) -> list[RuleAnnotation]:
    by_name: dict[str, list[RuleAnnotation]] = {}
    for rule in rules:
        by_name.setdefault(rule.name, []).append(rule)
    out: list[RuleAnnotation] = []
    for rule in rules:
        group = by_name[rule.name]
        if len(group) > 1 and not all(same_options(rule.name, group[0], r) for r in group[1:]):
            code_only = not rule.origins or rule.origins == (CODE,)
            if keep_code and not is_code(rule):
                continue
            if not keep_code and code_only:
                continue
        out.append(rule)
    return out


# ---------------------------------------------------------------- reporting

CONFLICT_RULE = "trait-conflict"
CHOICES = (
    "Change the tag in the code",
    "change the entry in .cdec/rules.yaml",
    "or delete one of them",
)


def describe(decl: Declaration) -> str:
    """Where one declaration is, and what it says."""
    if decl.origin == CODE:
        return f"in code ({decl.file}:{decl.line}) {decl.text}"
    if decl.origin.startswith("rule:"):
        return f"in rule '{decl.origin.removeprefix('rule:')}' {decl.text}"
    index = decl.origin.removeprefix("rules.yaml#")
    return f"in {decl.file}:{decl.line} ({index}) {decl.text}"


def conflict_message(conflict: Conflict) -> str:
    parts = [describe(d) for d in conflict.declarations]
    listed = ", ".join(parts[:-1]) + f" and {parts[-1]}" if len(parts) > 1 else parts[0]
    return (
        f"'{conflict.qualified_name}' declares trait '{conflict.tag}' {len(parts)} times "
        f"with different options: {listed}. cdec will not choose. "
        f"{', '.join(CHOICES)}."
    )


def conflict_violations(project: Project, config_dir: Path | None) -> list[Violation]:
    """One error per conflict. It cannot be accepted as an exception: the
    diagrams would show two truths."""
    from code_constraints.core.model import SourceLocation
    from code_constraints.lint.rules.base import Severity, Violation

    out: list[Violation] = []
    for conflict in conflicts(project, load_traits(config_dir) if config_dir else None):
        code = next((d for d in conflict.declarations if d.origin == CODE), conflict.declarations[0])
        out.append(
            Violation(
                rule_id=CONFLICT_RULE,
                severity=Severity.ERROR,
                qualified_name=conflict.qualified_name,
                message=conflict_message(conflict),
                location=SourceLocation(code.file, code.line, code.line) if code.file else None,
                signature=conflict.tag,
                key_engine="traits",
                waivable=False,
            )
        )
    return out


# ---------------------------------------------------------------- for the checks


def yaml_rules(rules: list[RuleAnnotation]) -> dict[str, RuleAnnotation]:
    """The tags of a model element that the code does not declare, by tag id.
    A check that reads tags from the source merges these over its own: the
    trait from `rules.yaml` is checked as if the tag were written there."""
    return {r.name: r for r in rules if not is_code(r)}


def member_rules(cls: Class | None, name: str) -> dict[str, RuleAnnotation]:
    """`yaml_rules` of the method `name` of a model class."""
    if cls is None:
        return {}
    op = next((o for o in cls.operations if o.name == name), None)
    return yaml_rules(op.rules) if op is not None else {}


class TraitIndex:
    """The `methods` traits of a project, for the free functions that the
    model does not carry. Loaded once per check."""

    def __init__(self, entries: list[TraitEntry], language: str) -> None:
        self._entries = [e for e in entries if e.selector == "methods"]
        self._language = language

    @classmethod
    def of(cls, project: Project) -> TraitIndex:
        """The index of the traits that were applied to `project`."""
        return cls(list(project.trait_entries), project.source_language)

    def for_function(self, qn: str) -> list[RuleAnnotation]:
        from code_constraints.lint.rules.base import match_any_glob

        out: list[RuleAnnotation] = []
        for entry in self._entries:
            if _selected(qn, entry, match_any_glob):
                for tag in entry.tags:
                    _give(out, tag, entry.origin, self._language)
        return out


def function_lookup(project: Project):  # -> Callable[[str, str], dict[str, RuleAnnotation]]
    """For the checks that resolve a function's owner themselves: given the
    owner's qualified name and the function's name, the traits from
    rules.yaml that the function has. A method of a model class takes them
    from the model (so the conflict views hold); a free function, which the
    model does not carry, from the index."""
    index = TraitIndex.of(project)
    classes = {c.qualified_name: c for c in project.iter_classes()}

    def lookup(owner_qn: str, name: str) -> dict[str, RuleAnnotation]:
        cls = classes.get(owner_qn)
        if cls is not None and any(o.name == name for o in cls.operations):
            return member_rules(cls, name)
        return {r.name: r for r in index.for_function(f"{owner_qn}.{name}")}

    return lookup


def spine_title(rule: RuleAnnotation, taken: set[str], *fallbacks: str) -> str | None:
    """The name of the sequence of a spine that `rules.yaml` declares: its
    `name`, or the first fallback that is free. One entry can select several
    functions, and each gets its own diagram. None when every name is taken."""
    text = next((v for k, v in rule.kwargs.items() if k.lower() == "name"), "") or (
        rule.args[0] if rule.args else ""
    )
    names = (_plain(text).strip() if text else "", *fallbacks)
    return next((n for n in names if n and n not in taken), None)


def overlay_function_tags(facts: dict[str, Any], project: Project) -> dict[str, Any]:
    """The effects engine's function facts with the traits from rules.yaml
    merged into their tags. Returns new facts for the functions that change;
    the facts passed in (which may be cached) are never modified."""
    if not project.trait_entries:
        return facts
    lookup = function_lookup(project)
    index = TraitIndex.of(project)
    out = dict(facts)
    for qn, f in facts.items():
        extra = lookup(f.owner, f.name) if f.owner else {r.name: r for r in index.for_function(qn)}
        if not extra:
            continue
        tags = dict(f.tags)
        tag_args = dict(f.tag_args)
        for name, rule in extra.items():
            tags[name] = dict(rule.kwargs)
            if rule.args:
                tag_args[name] = list(rule.args)
        out[qn] = replace(f, tags=tags, tag_args=tag_args)
    return out


def locked_targets(project: Project) -> list[str]:
    """The classes and methods that rules.yaml locks and the code does not tag
    `@locked`: the lock rule freezes them by exact name."""
    out: list[str] = []
    for cls in project.iter_classes():
        if cls.status == DiffStatus.REMOVED:
            continue
        if any(_yaml_lock(r) for r in cls.rules):
            out.append(cls.qualified_name)
        out.extend(
            f"{cls.qualified_name}.{op.name}"
            for op in cls.operations
            if any(_yaml_lock(r) for r in op.rules)
        )
    return sorted(set(out))


def _yaml_lock(rule: RuleAnnotation) -> bool:
    """A `locked` that a `traits:` entry gives (not the code, and not only a
    lock rule's `targets`, which the rule already matches by glob)."""
    return (
        rule.name == "locked"
        and not is_code(rule)
        and not all(o.startswith("rule:") for o in rule.origins)
    )


def declares_function_traits(project: Project, tags: frozenset[str] | set[str]) -> bool:
    """Whether rules.yaml gives any of `tags` to a method or function."""
    return any(
        e.selector == "methods" and any(t[0] in tags for t in e.tags) for e in project.trait_entries
    )


# ---------------------------------------------------------------- the views

#: The choices a conflict offers, as the views list them. cdec takes none.
CHOICE_LABELS = tuple(c.removeprefix("or ")[0].upper() + c.removeprefix("or ")[1:] for c in CHOICES)


def trait_source(rule: RuleAnnotation) -> Literal["code", "yaml", "both"]:
    """Where a trait is declared: in the code, in rules.yaml (a `traits:`
    entry or a rule), or in both."""
    if not is_code(rule):
        return "yaml"
    return "both" if any(o != CODE for o in rule.origins) else "code"


def trait_payload(rule: RuleAnnotation, conflict: bool = False) -> dict[str, Any]:
    """One trait as the views draw it."""
    return {
        "name": rule.name,
        "args": list(rule.args),
        "kwargs": dict(rule.kwargs),
        "origins": list(rule.origins) or [CODE],
        "source": trait_source(rule),
        "conflict": conflict,
    }


def conflict_payload(conflict: Conflict) -> dict[str, Any]:
    """A conflict as the views show it: what disagrees, and the choices."""
    return {
        "element": conflict.qualified_name,
        "tag": conflict.tag,
        "declarations": [
            {"origin": d.origin, "text": d.text, "file": d.file, "line": d.line}
            for d in conflict.declarations
        ],
        "choices": list(CHOICE_LABELS),
    }


def trait_lookup(project: Project):  # -> Callable[[str], list[dict[str, Any]]]
    """`traits_for`, with the work shared: for a page that asks for many
    elements of one project."""
    conflicted = {(c.qualified_name, c.tag) for c in conflicts(project, project.trait_entries)}
    classes = {c.qualified_name: c for c in project.iter_classes()}
    index = TraitIndex.of(project)

    def lookup(qn: str) -> list[dict[str, Any]]:
        cls = classes.get(qn)
        if cls is not None:
            rules = cls.rules
        else:
            owner = classes.get(qn.rpartition(".")[0])
            name = qn.rpartition(".")[2]
            op = next((o for o in owner.operations if o.name == name), None) if owner else None
            rules = op.rules if op is not None else index.for_function(qn)
        return [trait_payload(r, (qn, r.name) in conflicted) for r in rules]

    return lookup


def traits_for(project: Project, qn: str) -> list[dict[str, Any]]:
    """The traits of a class, method or free function, as the views draw them.
    A free function's tags in the code are not in the model: the behaviour
    views add them from the effects facts."""
    return trait_lookup(project)(qn)
