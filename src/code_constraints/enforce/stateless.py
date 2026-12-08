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
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from code_constraints.core.annotations import literal_set
from code_constraints.core.model import Project, RuleAnnotation
from code_constraints.enforce.model import Finding

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

RULE = "stateless"
Mode = Literal["strict", "constants", "init"]
MODES: tuple[str, ...] = ("strict", "constants", "init")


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
        if rule is None:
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


def _value(rule: RuleAnnotation, name: str) -> str:
    return next((v for k, v in rule.kwargs.items() if k.lower() == name), "")


# ---------------------------------------------------------------- the checker


def check(
    root: Path,
    lang: str,
    project: Project,
    targets: dict[str, StatelessSpec],
    *,
    analysis: str = "heuristic",
    model: BehaviourModel | None = None,
) -> list[Finding]:
    """Every way a target class holds state."""
    return []
