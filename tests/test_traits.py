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


# ---------------------------------------------------------------- Task 2


def cdec(root: Path, rules_yaml: str, extra: dict[str, str] | None = None) -> Path:
    write(root, {".cdec/rules.yaml": rules_yaml, **(extra or {})})
    return root / ".cdec"


def test_load_reads_entries_with_origin_and_line(tmp_path: Path) -> None:
    from code_constraints.core.traits import load_traits

    cfg = cdec(
        tmp_path,
        """\
        language: python
        traits:
          - classes: ["app.services.*"]
            sealed: true
          - methods: ["app.A.run"]
            pure: true
        """,
    )
    entries = load_traits(cfg)
    assert [(e.origin, e.selector, e.globs, e.line) for e in entries] == [
        ("rules.yaml#traits[0]", "classes", ("app.services.*",), 3),
        ("rules.yaml#traits[1]", "methods", ("app.A.run",), 5),
    ]
    assert [t[0] for e in entries for t in e.tags] == ["sealed", "pure"]


def test_true_scalar_and_mapping_values(tmp_path: Path) -> None:
    from code_constraints.core.traits import load_traits

    cfg = cdec(
        tmp_path,
        """\
        traits:
          - classes: ["a.*"]
            sealed: true
            layer: domain
            stateless: {Mode: init, deep: true}
            ignore: ["a.Legacy"]
        """,
    )
    (entry,) = load_traits(cfg)
    assert entry.tags == (
        ("sealed", (), ()),
        ("layer", ("domain",), ()),
        ("stateless", (), (("mode", "init"), ("deep", True))),
    )
    assert entry.ignore == ("a.Legacy",)


@pytest.mark.parametrize(
    "body, needle",
    [
        ('  - classes: ["a.*"]\n    imutable: true\n', "unknown trait 'imutable'"),
        ('  - methods: ["a.A.f"]\n    sealed: true\n', "'sealed' cannot be given to a method"),
        ('  - classes: ["a.*"]\n    stateless: {depth: true}\n', "unknown option 'depth'"),
        ("  - sealed: true\n", "exactly one of 'classes' or 'methods'"),
        ('  - classes: ["a.*"]\n    methods: ["a.A.f"]\n    sealed: true\n', "exactly one of 'classes' or 'methods'"),
        ('  - classes: ["a.*"]\n    sealed: false\n', "'sealed' must be true"),
    ],
)
def test_invalid_entries_raise(tmp_path: Path, body: str, needle: str) -> None:
    from code_constraints.core.traits import TraitsError, load_traits

    write(tmp_path, {".cdec/rules.yaml": "traits:\n" + body})
    with pytest.raises(TraitsError) as err:
        load_traits(tmp_path / ".cdec")
    assert "traits[0]" in str(err.value) and needle in str(err.value)


def test_traits_must_be_a_list(tmp_path: Path) -> None:
    from code_constraints.core.traits import TraitsError, load_traits

    cfg = cdec(tmp_path, "traits:\n  sealed: true\n")
    with pytest.raises(TraitsError, match="'traits' must be a list"):
        load_traits(cfg)


def test_traits_read_with_folder_layout(tmp_path: Path) -> None:  # Review Focus 3
    from code_constraints.core.traits import load_traits

    cfg = cdec(
        tmp_path,
        'language: python\ntraits:\n  - classes: ["a.*"]\n    sealed: true\n',
        {".cdec/rules/a.yaml": 'rules:\n  - id: svc\n    type: stateless-classes\n    classes: ["a.svc.*"]\n    mode: init\n'},
    )
    assert [(e.origin, e.tags) for e in load_traits(cfg)] == [
        ("rules.yaml#traits[0]", (("sealed", (), ()),)),
        ("rule:svc", (("stateless", (), (("mode", "init"),)),)),
    ]


def test_rule_implied_entries(tmp_path: Path) -> None:
    from code_constraints.core.traits import load_traits

    cfg = cdec(
        tmp_path,
        """\
        rules:
          - id: svc
            type: stateless-classes
            classes: ["a.svc.*"]
            ignore: ["a.svc.Old"]
            deep: true
          - id: locks
            type: implementation-locks
            targets: ["a.pricing.*"]
          - id: other
            type: no-new-classes
        """,
    )
    got = [(e.origin, e.selector, e.globs, e.ignore, e.tags) for e in load_traits(cfg)]
    assert got == [
        ("rule:svc", "classes", ("a.svc.*",), ("a.svc.Old",), (("stateless", (), (("deep", True),)),)),
        ("rule:locks", "classes", ("a.pricing.*",), (), (("locked", (), ()),)),
        ("rule:locks", "methods", ("a.pricing.*",), (), (("locked", (), ()),)),
    ]


def test_missing_config_gives_no_traits(tmp_path: Path) -> None:
    from code_constraints.core.traits import load_traits

    assert load_traits(None) == []
    assert load_traits(tmp_path / ".cdec") == []


def test_render_gives_source_text() -> None:
    from code_constraints.core.traits import render

    assert [render(v) for v in ("init", True, False, 3, ["A", "B"])] == [
        '"init"', "true", "false", "3", '["A", "B"]'
    ]
