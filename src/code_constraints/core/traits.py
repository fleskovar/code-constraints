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

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

from code_constraints.core.rules import RULE_CATALOG, RuleSpec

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
