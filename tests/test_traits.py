"""Traits in `.cdec/rules.yaml`: the overlay onto the model, conflicts with the
tags in the code, and what the checks and views make of them.

Spec: docs/superpowers/specs/2026-12-09-rules-yaml-traits-design.md
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from code_constraints.core.model import RuleAnnotation
from code_constraints.core.rules import by_id


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


# ---------------------------------------------------------------- Task 1


def _project_with(rule: RuleAnnotation):
    from code_constraints.core.model import Class, Package, Project

    cls = Class(name="A", qualified_name="app.A", rules=[rule])
    return Project(source_language="python", packages=[Package(name="app", qualified_name="app", classes=[cls])])


def test_origins_do_not_take_part_in_equality() -> None:
    assert RuleAnnotation("sealed") == RuleAnnotation("sealed", origins=("rules.yaml#traits[0]",))


def test_xmi_round_trips_origins(tmp_path: Path) -> None:
    from code_constraints.core.xmi_reader import read_project
    from code_constraints.core.xmi_writer import write_project

    rule = RuleAnnotation("stateless", kwargs={"mode": '"init"'}, origins=("code", "rules.yaml#traits[2]"))
    write_project(_project_with(rule), tmp_path / "m.xmi")
    back = next(read_project(tmp_path / "m.xmi").iter_classes()).rules[0]
    assert back == rule and back.origins == ("code", "rules.yaml#traits[2]")


def test_xmi_without_origins_reads_as_code(tmp_path: Path) -> None:  # Review Focus 2
    from code_constraints.core.xmi_reader import read_project
    from code_constraints.core.xmi_writer import write_project

    write_project(_project_with(RuleAnnotation("sealed")), tmp_path / "m.xmi")
    text = (tmp_path / "m.xmi").read_text(encoding="utf-8")
    assert "origins" not in text  # an untouched code tag writes what older cdec wrote
    assert next(read_project(tmp_path / "m.xmi").iter_classes()).rules[0].origins == ()


def test_stateless_defaults_in_catalog() -> None:
    assert dict(by_id("stateless").defaults) == {"mode": "strict", "deep": False, "allow": []}


def test_trait_conflict_key_has_t_prefix() -> None:
    from code_constraints.core.keys import KEY_RE
    from code_constraints.lint.rules.base import Violation

    v = Violation(
        rule_id="trait-conflict", severity="error", qualified_name="a.B", message="m",
        signature="sealed", key_engine="traits", waivable=False,
    )
    assert v.key().startswith("T-") and KEY_RE.search(v.key())
