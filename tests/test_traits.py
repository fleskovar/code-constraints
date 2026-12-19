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
from code_constraints.lint.rules.base import Severity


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


# ---------------------------------------------------------------- Task 3


def parsed(root: Path, lang: str = "python"):
    from code_constraints.lint.pipeline import parse_source

    return parse_source(root, lang)


def klass(project, name: str):
    return next(c for c in project.iter_classes() if c.name == name)


PY_A = """\
from cdec_rules import stateless, sealed

class A:
    def run(self) -> None: ...
"""


def test_overlay_adds_trait_with_origin(tmp_path: Path) -> None:
    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["app.*"]\n    immutable: true\n'})
    (rule,) = klass(parsed(tmp_path), "A").rules
    assert rule.name == "immutable" and rule.origins == ("rules.yaml#traits[0]",)


def test_overlay_method_selector(tmp_path: Path) -> None:
    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - methods: ["app.A.run"]\n    pure: true\n'})
    a = klass(parsed(tmp_path), "A")
    assert a.rules == [] and [r.name for r in a.operations[0].rules] == ["pure"]


def test_overlay_renders_options_as_source_text(tmp_path: Path) -> None:
    write(
        tmp_path,
        {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    stateless: {mode: init, allow: [Clock]}\n    layer: domain\n'},
    )
    rules = {r.name: r for r in klass(parsed(tmp_path), "A").rules}
    assert rules["stateless"].kwargs == {"mode": '"init"', "allow": '["Clock"]'}
    assert rules["layer"].args == ['"domain"']


def test_agreeing_duplicate_is_one_annotation(tmp_path: Path) -> None:
    from code_constraints.core.traits import conflicts

    write(
        tmp_path,
        {"app/a.py": PY_A.replace("class A:", "@sealed\nclass A:"),
         ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    sealed: true\n'},
    )
    project = parsed(tmp_path)
    (rule,) = klass(project, "A").rules
    assert rule.origins == ("code", "rules.yaml#traits[0]")
    assert conflicts(project) == []


def test_same_options_in_other_spelling_do_not_conflict(tmp_path: Path) -> None:  # Review Focus 1
    from code_constraints.core.traits import conflicts

    write(
        tmp_path / "cs",
        {
            "Svc.cs": """\
                using CodeConstraints.Rules;
                namespace App {
                    [Stateless(Mode = "init", Deep = true, Allow = new[] { "B", "A" })]
                    public class Svc { }
                }
                """,
            ".cdec/rules.yaml": 'traits:\n  - classes: ["*Svc"]\n    stateless: {mode: init, deep: true, allow: [A, B]}\n',
        },
    )
    write(
        tmp_path / "py",
        {"app/a.py": PY_A.replace("class A:", "@stateless\nclass A:"),
         ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    stateless: {mode: strict}\n'},
    )
    for root, lang in ((tmp_path / "cs", "csharp"), (tmp_path / "py", "python")):
        project = parsed(root, lang)
        assert conflicts(project) == [], lang
        assert len([r for c in project.iter_classes() for r in c.rules]) == 1, lang


CONFLICTING = {
    "app/a.py": PY_A.replace("class A:", '@stateless(mode="strict")\nclass A:'),
    ".cdec/rules.yaml": 'language: python\ntraits:\n  - classes: ["app.A"]\n    stateless: {mode: init}\n',
}


def test_code_and_yaml_conflict(tmp_path: Path) -> None:
    from code_constraints.core.traits import conflicts, load_traits

    write(tmp_path, CONFLICTING)
    project = parsed(tmp_path)
    (conflict,) = conflicts(project, load_traits(tmp_path / ".cdec"))
    assert (conflict.qualified_name, conflict.tag) == ("app.A", "stateless")
    code, yaml_side = conflict.declarations
    assert (code.origin, code.file, code.line) == ("code", "app/a.py", 4)
    assert code.text == "@stateless(mode='strict')"
    assert (yaml_side.origin, yaml_side.file, yaml_side.line) == ("rules.yaml#traits[0]", ".cdec/rules.yaml", 3)
    assert yaml_side.text == "stateless: {mode: init}"


def test_yaml_and_yaml_conflict(tmp_path: Path) -> None:
    from code_constraints.core.traits import conflicts

    write(
        tmp_path,
        {"app/a.py": PY_A,
         ".cdec/rules.yaml": 'traits:\n  - classes: ["app.*"]\n    layer: a\n  - classes: ["app.A"]\n    layer: b\n'},
    )
    (conflict,) = conflicts(parsed(tmp_path))
    assert [d.origin for d in conflict.declarations] == ["rules.yaml#traits[0]", "rules.yaml#traits[1]"]


def test_views_split_a_conflict(tmp_path: Path) -> None:
    from code_constraints.core.traits import views

    write(tmp_path, CONFLICTING)
    project = parsed(tmp_path)
    code_view, yaml_view = views(project)
    assert [r.origins for r in klass(code_view, "A").rules] == [()]
    assert [r.origins for r in klass(yaml_view, "A").rules] == [("rules.yaml#traits[0]",)]
    assert len(klass(project, "A").rules) == 2
    assert views(parsed(write(tmp_path / "plain", {"app/a.py": PY_A}))) != []


def test_views_without_conflict_is_the_project(tmp_path: Path) -> None:
    from code_constraints.core.traits import views

    project = parsed(write(tmp_path, {"app/a.py": PY_A}))
    assert views(project) == [project] and views(project)[0] is project


def test_glob_matching_nothing_is_silent(tmp_path: Path) -> None:
    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["nothing.*"]\n    sealed: true\n'})
    assert klass(parsed(tmp_path), "A").rules == []


def test_invalid_traits_stop_parse_source(tmp_path: Path) -> None:
    from code_constraints.lint.pipeline import PipelineError

    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["a.*"]\n    imutable: true\n'})
    with pytest.raises(PipelineError, match=r"traits\[0\]"):
        parsed(tmp_path)


def test_enforce_parse_applies_traits(tmp_path: Path) -> None:
    from code_constraints.enforce.engine import _parse

    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    sealed: true\n'})
    assert [r.name for r in klass(_parse(tmp_path, "python"), "A").rules] == ["sealed"]


def test_frozen_rules_quiet_when_trait_moves_to_yaml(tmp_path: Path) -> None:  # Review Focus 2
    from code_constraints.core.diff import diff_projects
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.engine import run_checks

    old = parsed(write(tmp_path / "old", {"app/a.py": PY_A.replace("class A:", "@immutable\nclass A:").replace("stateless, sealed", "immutable")}))
    new = parsed(write(tmp_path / "new", {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    immutable: true\n'}))
    rule = build_rule({"id": "frozen", "type": "frozen-rules"})
    report = run_checks(diff_projects(old, new), [rule], has_diff=True, baseline_project=old)
    assert report.violations == []
    removed = run_checks(
        diff_projects(old, parsed(write(tmp_path / "gone", {"app/a.py": PY_A}))), [rule],
        has_diff=True, baseline_project=old,
    )
    assert removed.violations  # the check itself still works


# ---------------------------------------------------------------- Task 4

CHOICES = "Change the tag in the code, change the entry in .cdec/rules.yaml, or delete one of them."


def run_all(root: Path, rules: list[dict] | None = None, baseline=None):
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.engine import SourceContext, run_checks

    return run_checks(
        parsed(root),
        [build_rule(r) for r in rules or []],
        has_diff=False,
        baseline=baseline,
        source_context=SourceContext(source=root, language="python", config_dir=root / ".cdec"),
    )


def test_conflict_is_a_t_violation(tmp_path: Path) -> None:
    write(tmp_path, CONFLICTING)
    report = run_all(tmp_path)
    (v,) = report.violations
    assert v.key().startswith("T-") and v.rule_id == "trait-conflict" and not v.waivable
    assert v.signature == "stateless" and v.qualified_name == "app.A"
    assert "in code (app/a.py:4) @stateless(mode='strict')" in v.message
    assert "in .cdec/rules.yaml:3 (traits[0]) stateless: {mode: init}" in v.message
    assert CHOICES in v.message
    assert report.has_failures(Severity.ERROR)


def test_conflict_cannot_be_waived(tmp_path: Path) -> None:
    from code_constraints.lint.baseline import Baseline
    from code_constraints.waivers.store import Waiver, WaiverStore

    write(tmp_path, CONFLICTING)
    v = run_all(tmp_path).violations[0]
    key = v.key()
    store = WaiverStore()
    store.add(Waiver("traits", v.rule_id, v.qualified_name, v.signature or "", reason="accepted"))
    assert store.has(key)  # what an exception in rules.yaml would record
    report = run_all(tmp_path, baseline=Baseline(store=store))
    assert [v.key() for v in report.violations] == [key] and report.has_failures(Severity.ERROR)


def test_no_conflict_no_violation(tmp_path: Path) -> None:
    write(tmp_path, {"app/a.py": PY_A, ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    sealed: true\n'})
    assert run_all(tmp_path).violations == []


def test_cli_check_reports_conflict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from typer.testing import CliRunner

    from code_constraints.cli.__main__ import app

    write(tmp_path, {
        "src/app/a.py": CONFLICTING["app/a.py"],
        ".cdec/rules.yaml": "language: python\nsource: src\nrules: []\ntraits:\n  - classes: [\"app.A\"]\n    stateless: {mode: init}\n",
    })
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["check", "--format", "json"])
    assert result.exit_code == 1, result.output
    (issue,) = json.loads(result.output)["violations"]
    assert issue["key"].startswith("T-") and issue["rule_id"] == "trait-conflict"


# ---------------------------------------------------------------- Task 5

PY_IMPORT = "from cdec_rules import factory, immutable, no_instantiation, stateless\n\n"

#: (language, trait) -> (files with {TAG} where the tag goes, the tag in code, the traits entry)
SAME = {
    ("python", "immutable"): (
        {"app/a.py": PY_IMPORT + "{TAG}class A:\n    def __init__(self) -> None:\n        self.x = 1\n\n    def set(self) -> None:\n        self.x = 2\n"},
        "@immutable\n", '  - classes: ["app.A"]\n    immutable: true\n'),
    ("python", "no-instantiation"): (
        {"app/a.py": PY_IMPORT + "class B:\n    pass\n\n{TAG}class A:\n    def run(self) -> B:\n        return B()\n"},
        "@no_instantiation\n", '  - classes: ["app.A"]\n    no-instantiation: true\n'),
    ("python", "factory"): (
        {"app/a.py": PY_IMPORT + "class B:\n    pass\n\n{TAG}class F:\n    def make(self) -> B:\n        return B()\n\nclass A:\n    def run(self) -> B:\n        return B()\n"},
        '@factory(creates=["B"])\n', '  - classes: ["app.F"]\n    factory: {creates: [B]}\n'),
    ("python", "stateless"): (
        {"app/a.py": PY_IMPORT + "{TAG}class A:\n    def __init__(self) -> None:\n        self.x = 1\n"},
        "@stateless\n", '  - classes: ["app.A"]\n    stateless: true\n'),
    ("csharp", "immutable"): (
        {"A.cs": "using CodeConstraints.Rules;\nnamespace App {\n    {TAG}public class A {\n        private int x;\n        public A() { x = 1; }\n        public void Set() { x = 2; }\n    }\n}\n"},
        "[Immutable] ", '  - classes: ["App.A"]\n    immutable: true\n'),
    ("csharp", "no-instantiation"): (
        {"A.cs": "using CodeConstraints.Rules;\nnamespace App {\n    public class B { }\n    {TAG}public class A {\n        public B Run() { return new B(); }\n    }\n}\n"},
        "[NoInstantiation] ", '  - classes: ["App.A"]\n    no-instantiation: true\n'),
    ("csharp", "factory"): (
        {"A.cs": "using CodeConstraints.Rules;\nnamespace App {\n    public class B { }\n    {TAG}public class F {\n        public B Make() { return new B(); }\n    }\n    public class A {\n        public B Run() { return new B(); }\n    }\n}\n"},
        '[Factory(Creates = new[] { "B" })] ', '  - classes: ["App.F"]\n    factory: {creates: [B]}\n'),
    ("csharp", "stateless"): (
        {"A.cs": "using CodeConstraints.Rules;\nnamespace App {\n    {TAG}public class A {\n        private int x;\n    }\n}\n"},
        "[Stateless] ", '  - classes: ["App.A"]\n    stateless: true\n'),
}


def enforce_rows(root: Path, lang: str) -> list[tuple[str, str, str]]:
    from code_constraints.enforce.engine import enforce

    return sorted((f.rule, f.detail, f.key()) for f in enforce(root, lang))


def same_pair(tmp_path: Path, lang: str, trait: str) -> tuple[list, list]:
    files, tag, entry = SAME[(lang, trait)]
    code = write(tmp_path / "code", {k: v.replace("{TAG}", tag) for k, v in files.items()})
    yaml_root = write(
        tmp_path / "yaml",
        {**{k: v.replace("{TAG}", "") for k, v in files.items()}, ".cdec/rules.yaml": "traits:\n" + entry},
    )
    return enforce_rows(code, lang), enforce_rows(yaml_root, lang)


@pytest.mark.parametrize("lang, trait", [k for k in SAME if k[0] in ("python", "csharp")])
def test_yaml_trait_gives_same_findings_as_code_tag(tmp_path: Path, lang: str, trait: str) -> None:
    from_code, from_yaml = same_pair(tmp_path, lang, trait)
    assert from_code, "the case must produce a finding"
    assert from_yaml == from_code


def test_both_sides_of_a_conflict_are_checked(tmp_path: Path) -> None:  # Review Focus 4
    write(
        tmp_path,
        {
            "app/a.py": PY_IMPORT + '@stateless(mode="init")\nclass A:\n    def __init__(self) -> None:\n        self.x = 1\n',
            ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    stateless: {mode: strict}\n',
        },
    )
    rows = enforce_rows(tmp_path, "python")
    assert [(r, d) for r, d, _ in rows] == [("stateless", "attr:x")]  # the strict side, once


def test_yaml_trait_on_free_function(tmp_path: Path) -> None:
    write(
        tmp_path,
        {
            "app/b.py": "class B:\n    pass\n",
            "app/svc.py": "from app.b import B\n\ndef build() -> B:\n    return B()\n",
            ".cdec/rules.yaml": 'traits:\n  - methods: ["app.svc.build"]\n    no-instantiation: true\n',
        },
    )
    assert [(r, d) for r, d, _ in enforce_rows(tmp_path, "python")] == [("no-instantiation", "build->B")]


# ---------------------------------------------------------------- Task 6

JL = "module Orders\n\nusing CdecRules\n\n"
LUA_MODELS = 'local Receipt = {}\nReceipt.__index = Receipt\n\nfunction Receipt.new(total)\n  local self = setmetatable({}, Receipt)\n  self.total = total\n  return self\nend\n\nreturn { Receipt = Receipt }\n'

SAME.update({
    ("julia", "immutable"): (
        {"orders/receipt.jl": JL + "{TAG}mutable struct Receipt\n    total::Float64\nend\n\nfunction apply_discount(r::Receipt, pct::Float64)\n    r.total = r.total * (1 - pct)\nend\n\nend\n"},
        "@immutable ", '  - classes: ["*Receipt"]\n    immutable: true\n'),
    ("julia", "no-instantiation-method"): (
        {"orders/service.jl": JL + "struct Receipt\n    total::Float64\nend\n\nstruct CheckoutService\n    seq::Int\nend\n\n{TAG}function quick_receipt(c::CheckoutService, total::Float64)::Receipt\n    return Receipt(total)\nend\n\nend\n"},
        "@no_instantiation ", '  - methods: ["*CheckoutService.quick_receipt"]\n    no-instantiation: true\n'),
    ("lua", "immutable"): (
        {"orders/receipt.lua": "{TAG}local Receipt = {}\nReceipt.__index = Receipt\n\nfunction Receipt.new(total)\n  local self = setmetatable({}, Receipt)\n  self.total = total\n  return self\nend\n\nfunction Receipt:apply_discount(pct)\n  self.total = self.total * (1 - pct)\nend\n\nreturn Receipt\n"},
        "---@cdec immutable\n", '  - classes: ["*Receipt"]\n    immutable: true\n'),
    ("lua", "no-instantiation-method"): (
        {"orders/models.lua": LUA_MODELS,
         "orders/service.lua": 'local models = require("orders.models")\nlocal Receipt = models.Receipt\n\nlocal CheckoutService = {}\nCheckoutService.__index = CheckoutService\n\n{TAG}function CheckoutService:quick_receipt(total)\n  return Receipt.new(total)\nend\n\nreturn CheckoutService\n'},
        "---@cdec no_instantiation\n", '  - methods: ["*CheckoutService.quick_receipt"]\n    no-instantiation: true\n'),
    ("odin", "immutable"): (
        {"orders/receipt.odin": "package orders\n\n{TAG}Receipt :: struct {\n\ttotal: f64,\n}\n\napply_discount :: proc(r: ^Receipt, pct: f64) {\n\tr.total = r.total * (1 - pct)\n}\n"},
        "//@cdec immutable\n", '  - classes: ["*Receipt"]\n    immutable: true\n'),
    ("odin", "no-instantiation-method"): (
        {"orders/service.odin": "package orders\n\nReceipt :: struct {\n\ttotal: f64,\n}\n\nCheckoutService :: struct {\n\tseq: int,\n}\n\n{TAG}quick_receipt :: proc(c: ^CheckoutService, total: f64) -> Receipt {\n\treturn Receipt{total}\n}\n"},
        "//@cdec no_instantiation\n", '  - methods: ["*CheckoutService.quick_receipt"]\n    no-instantiation: true\n'),
    ("odin", "no-instantiation-free"): (
        {"orders/service.odin": "package orders\n\nReceipt :: struct {\n\ttotal: f64,\n}\n\n{TAG}build :: proc(total: f64) -> Receipt {\n\treturn Receipt{total}\n}\n"},
        "//@cdec no_instantiation\n", '  - methods: ["*.build"]\n    no-instantiation: true\n'),
})


@pytest.mark.parametrize("lang, trait", [k for k in SAME if k[0] in ("julia", "lua", "odin")])
def test_yaml_trait_gives_same_findings_in_tree_sitter_languages(tmp_path: Path, lang: str, trait: str) -> None:
    from_code, from_yaml = same_pair(tmp_path, lang, trait)
    assert from_code, "the case must produce a finding"
    assert from_yaml == from_code


# ---------------------------------------------------------------- Task 7

SAME.update({
    ("python", "pure"): (
        {"app/counter.py": "from cdec_rules import pure\n\nclass Counter:\n    def __init__(self) -> None:\n        self.n = 0\n\n    {TAG}def bump(self) -> int:\n        self.n += 1\n        return self.n\n"},
        "@pure\n    ", '  - methods: ["app.Counter.bump"]\n    pure: true\n'),
    ("typescript", "pure"): (
        {"counter.ts": 'import { pure } from "./cdec-rules";\n\nexport class Counter {\n  private n = 0;\n  {TAG}bump(): number { this.n++; return this.n; }\n}\n'},
        "@pure\n  ", '  - methods: ["*Counter.bump"]\n    pure: true\n'),
})


@pytest.mark.parametrize("lang", ["python", "typescript"])
def test_yaml_pure_matches_code_pure(tmp_path: Path, lang: str) -> None:
    from_code, from_yaml = same_pair(tmp_path, lang, "pure")
    assert from_code and from_yaml == from_code


def test_yaml_spine_is_a_spine(tmp_path: Path) -> None:
    from code_constraints.effects import build_behaviour
    from code_constraints.effects.spine import tagged

    write(
        tmp_path,
        {
            "app/game.py": "class Game:\n    def tick(self) -> None:\n        pass\n",
            "boot.ts": "export function main(): void {}\n",
            ".cdec/rules.yaml": 'traits:\n  - methods: ["app.Game.tick"]\n    spine: {name: Loop, locked: true}\n',
        },
    )
    tag = tagged(build_behaviour(tmp_path, "python", None, None, use_cache=False))["app.Game.tick"]
    assert tag.name == "Loop" and tag.locked
    ts = write(tmp_path / "ts", {"boot.ts": "export function main(): void {}\n",
                                 ".cdec/rules.yaml": 'traits:\n  - methods: ["*main"]\n    spine: true\n'})
    assert [qn.split(".")[-1] for qn in tagged(build_behaviour(ts, "typescript", None, None, use_cache=False))] == ["main"]


def test_overlay_function_tags_returns_copies(tmp_path: Path) -> None:
    from code_constraints.core.traits import overlay_function_tags
    from code_constraints.effects.model import FunctionFacts

    write(tmp_path, {"app/game.py": "class Game:\n    def tick(self) -> None:\n        pass\n",
                     ".cdec/rules.yaml": 'traits:\n  - methods: ["app.Game.tick"]\n    pure: true\n'})
    project = parsed(tmp_path)
    facts = {"app.Game.tick": FunctionFacts("app.Game.tick", "tick", "app.Game", "app/game.py", 1, "python")}
    out = overlay_function_tags(facts, project)
    assert out["app.Game.tick"].tags == {"pure": {}} and facts["app.Game.tick"].tags == {}


# ---------------------------------------------------------------- Task 8

STATEFUL = """\
class A:
    def __init__(self) -> None:
        self.count = 0
"""


def test_rule_implied_stateless_is_not_checked_twice(tmp_path: Path) -> None:  # Review Focus 5
    write(tmp_path, {"app/a.py": STATEFUL, ".cdec/rules.yaml": "language: python\n"})
    rules = [
        {"id": "svc", "type": "stateless-classes", "classes": ["app.*"]},
        {"id": "tags", "type": "tag-conformance"},
    ]
    write(tmp_path, {".cdec/rules.yaml": "language: python\nrules:\n  - id: svc\n    type: stateless-classes\n    classes: ['app.*']\n"})
    (rule,) = klass(parsed(tmp_path), "A").rules
    assert rule.name == "stateless" and rule.origins == ("rule:svc",)
    keys = [v.key() for v in run_all(tmp_path, rules).violations]
    assert keys and all(k.startswith("V-") for k in keys)
    assert len(keys) == len(set(keys))


def _lock_ctx(root: Path):
    from code_constraints.lint.rules.base import RuleContext

    return RuleContext(parsed(root), False, source=root, language="python", config_dir=root / ".cdec")


LOCK_RULE = {"id": "locks", "type": "implementation-locks"}


def test_yaml_locked_is_frozen(tmp_path: Path) -> None:
    from code_constraints.lint.config import build_rule

    body = "class A:\n    def run(self) -> int:\n        return 1\n"
    write(tmp_path, {
        "app/a.py": body,
        ".cdec/rules.yaml": 'language: python\ntraits:\n  - methods: ["app.A.run"]\n    locked: true\n',
    })
    assert build_rule(LOCK_RULE).accept_current_state(_lock_ctx(tmp_path)), "nothing was baselined"
    assert run_all(tmp_path, [LOCK_RULE]).violations == []
    write(tmp_path, {"app/a.py": body.replace("return 1", "return 2")})
    (v,) = run_all(tmp_path, [LOCK_RULE]).violations
    assert v.key().startswith("L-") and v.qualified_name == "app.A.run"


def test_rule_targets_locked_shows_as_trait(tmp_path: Path) -> None:
    write(tmp_path, {
        "app/a.py": PY_A,
        ".cdec/rules.yaml": "language: python\nrules:\n  - id: locks\n    type: implementation-locks\n    targets: ['app.A']\n",
    })
    (rule,) = klass(parsed(tmp_path), "A").rules
    assert rule.name == "locked" and rule.origins == ("rule:locks",)


def test_locked_targets_are_the_non_code_locks(tmp_path: Path) -> None:
    from code_constraints.core.traits import locked_targets

    write(tmp_path, {
        "app/a.py": "from cdec_rules import locked\n\nclass A:\n    def run(self) -> None: ...\n\n@locked\nclass B: ...\n",
        ".cdec/rules.yaml": 'traits:\n  - methods: ["app.A.run"]\n    locked: true\n',
    })
    assert locked_targets(parsed(tmp_path)) == ["app.A.run"]


def test_lock_page_lists_yaml_locked(tmp_path: Path) -> None:
    import shutil

    from fastapi.testclient import TestClient

    from code_constraints.web.app import app

    root = tmp_path / "demo"
    shutil.copytree(Path(__file__).parent.parent / "examples" / "python_demo", root,
                    ignore=shutil.ignore_patterns("__pycache__"))
    rules = root / ".cdec" / "rules.yaml"
    rules.write_text(
        rules.read_text(encoding="utf-8") + '\ntraits:\n  - methods: ["orders.CheckoutService.summarize"]\n    locked: true\n',
        encoding="utf-8",
    )
    client = TestClient(app, client=("127.0.0.1", 50000))
    r = client.post("/api/projects", json={"path": str(root), "lang": "python"})
    pid = r.json()["id"]
    states = {t["target"]: t["state"] for t in client.get(f"/api/projects/{pid}/locks").json()["targets"]}
    assert states.get("orders.CheckoutService.summarize") == "missing"  # as a new @locked tag
    assert client.post(f"/api/projects/{pid}/locks", json={}).status_code == 200
    states = {t["target"]: t["state"] for t in client.get(f"/api/projects/{pid}/locks").json()["targets"]}
    assert states.get("orders.CheckoutService.summarize") == "ok"


def test_baselining_with_unparsed_project_records_yaml_locks(tmp_path: Path) -> None:
    from code_constraints.core.model import Project
    from code_constraints.lint.config import build_rule
    from code_constraints.lint.rules.base import RuleContext

    write(tmp_path, {
        "app/a.py": "class A:\n    def run(self) -> int:\n        return 1\n",
        ".cdec/rules.yaml": 'language: python\ntraits:\n  - methods: ["app.A.run"]\n    locked: true\n',
    })
    ctx = RuleContext(Project(source_language="python"), False, source=tmp_path, language="python",
                      config_dir=tmp_path / ".cdec")  # what `cdec check --automatic-exceptions locks` passes
    from code_constraints.lock import load_locks

    build_rule(LOCK_RULE).accept_current_state(ctx)
    assert list(load_locks(tmp_path / ".cdec")) == ["app.A.run"]


# ---------------------------------------------------------------- Task 9

CHOICE_LABELS = ["Change the tag in the code", "Change the entry in .cdec/rules.yaml", "Delete one of them"]


def _node(graph: dict, name: str) -> dict:
    return next(n for n in graph["nodes"] if n.get("name") == name)


def test_class_graph_rule_has_origin_and_conflict(tmp_path: Path) -> None:
    from code_constraints.core.graph_model import build_class_graph

    write(tmp_path, {
        "app/a.py": "from cdec_rules import sealed\n\n@sealed\nclass A:\n    def run(self) -> None: ...\n\nclass B: ...\n",
        ".cdec/rules.yaml": 'traits:\n  - classes: ["app.A"]\n    sealed: true\n  - classes: ["app.B"]\n    immutable: true\n'
                           '  - methods: ["app.A.run"]\n    pure: true\n',
    })
    graph = build_class_graph(parsed(tmp_path))
    (sealed,) = _node(graph, "A")["rules"]
    assert sealed == {"name": "sealed", "args": [], "kwargs": {}, "origins": ["code", "rules.yaml#traits[0]"],
                      "source": "both", "conflict": False}
    (immutable,) = _node(graph, "B")["rules"]
    assert (immutable["source"], immutable["origins"]) == ("yaml", ["rules.yaml#traits[1]"])
    (pure,) = _node(graph, "A")["operations"][0]["rules"]
    assert (pure["name"], pure["source"]) == ("pure", "yaml")
    assert _node(graph, "A")["conflicts"] == []

    write(tmp_path, CONFLICTING)
    rules = _node(build_class_graph(parsed(tmp_path)), "A")["rules"]
    assert [(r["name"], r["source"], r["conflict"]) for r in rules] == [
        ("stateless", "code", True), ("stateless", "yaml", True)
    ]


def test_class_graph_lists_conflicts_with_choices(tmp_path: Path) -> None:
    from code_constraints.core.graph_model import build_class_graph

    write(tmp_path, CONFLICTING)
    (conflict,) = _node(build_class_graph(parsed(tmp_path)), "A")["conflicts"]
    assert conflict == {
        "element": "app.A",
        "tag": "stateless",
        "declarations": [
            {"origin": "code", "text": "@stateless(mode='strict')", "file": "app/a.py", "line": 4},
            {"origin": "rules.yaml#traits[0]", "text": "stateless: {mode: init}", "file": ".cdec/rules.yaml", "line": 3},
        ],
        "choices": CHOICE_LABELS,
    }


def test_sequence_lifeline_carries_traits() -> None:
    from code_constraints.core.graph_model import build_sequence_graph
    from code_constraints.core.model import Class, Lifeline, Package, Project, Sequence

    a = Class(name="A", qualified_name="app.A",
              rules=[RuleAnnotation("immutable", origins=("rules.yaml#traits[0]",))])
    seq = Sequence(name="s", lifelines=[Lifeline("a", represents="A"), Lifeline("x", represents="Other")])
    project = Project(source_language="python", sequences=[seq],
                      packages=[Package(name="app", qualified_name="app", classes=[a])])
    a_line, x_line = build_sequence_graph(project, "s")["lifelines"]
    assert [(t["name"], t["source"]) for t in a_line["traits"]] == [("immutable", "yaml")]
    assert x_line["traits"] == []


def test_behaviour_payloads_carry_traits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from code_constraints.web.app import app

    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")
    write(tmp_path, {
        "app/a.py": """\
            class Store:
                def __init__(self) -> None:
                    self.items: list[int] = []

            class A:
                def __init__(self, store: Store) -> None:
                    self.store = store

                def run(self) -> None:
                    self.store.items.append(1)
            """,
        ".cdec/rules.yaml": 'language: python\nrules: []\ntraits:\n  - classes: ["app.A"]\n    sealed: true\n'
                            '  - methods: ["app.A.run"]\n    locked: true\n',
    })
    client = TestClient(app)
    pid = client.post("/api/projects", json={"path": str(tmp_path), "lang": "python"}).json()["id"]

    index = client.get(f"/api/projects/{pid}/behaviour").json()
    run = next(f for f in index["functions"] if f["qn"] == "app.A.run")
    assert [(t["name"], t["source"]) for t in run["traits"]] == [("locked", "yaml")]

    comps = client.get(f"/api/projects/{pid}/behaviour/components").json()["doc"]["components"]
    owner = next(c for c in comps if (c.get("type") or {}).get("symbol") == "app.A")
    assert [(t["name"], t["source"]) for t in owner["traits"]] == [("sealed", "yaml")]


def test_architecture_evidence_carries_traits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    from fastapi.testclient import TestClient

    from code_constraints.web.app import app

    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")
    cases = Path(__file__).parent / "cases" / "architecture" / "architecture" / "polyglot" / "order-platform" / "inputs"
    root = tmp_path / "platform"
    shutil.copytree(cases / "src", root)
    cfg = root / ".cdec"
    cfg.mkdir()
    shutil.copy(cases / "effects.yaml", cfg / "effects.yaml")
    (cfg / "rules.yaml").write_text(
        (cases / "rules.yaml").read_text(encoding="utf-8")
        + 'traits:\n  - methods: ["app.OrderService.place"]\n    locked: true\n',
        encoding="utf-8",
    )
    text = (cases / "architecture.yaml").read_text(encoding="utf-8")
    (cfg / "architecture.yaml").write_text(
        "\n".join("root: ." if line.startswith("root:") else line for line in text.splitlines()), encoding="utf-8"
    )
    client = TestClient(app)
    pid = client.post("/api/projects", json={"path": str(root), "lang": "python"}).json()["id"]
    evidence = [e for r in client.get(f"/api/projects/{pid}/architecture").json()["doc"]["relations"]
                for e in r["evidence"]]
    place = [e for e in evidence if e["esd"] == "app.OrderService.place"]
    assert place and all([(t["name"], t["source"]) for t in e["traits"]] == [("locked", "yaml")] for e in place)
    assert all(e["traits"] == [] for e in evidence if e["esd"] != "app.OrderService.place")


def test_editor_json_keeps_origins() -> None:
    from code_constraints.core.editor_io import project_from_json, project_to_json

    project = _project_with(RuleAnnotation("immutable", origins=("rules.yaml#traits[0]",)))
    (rule,) = next(project_from_json(project_to_json(project)).iter_classes()).rules
    assert rule.origins == ("rules.yaml#traits[0]",)


def test_class_diagram_from_xmi_names_the_yaml_line(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from code_constraints.web.app import app

    write(tmp_path, CONFLICTING)
    client = TestClient(app, client=("127.0.0.1", 50000))
    pid = client.post("/api/projects", json={"path": str(tmp_path), "lang": "python"}).json()["id"]
    xmi = client.post(f"/api/projects/{pid}/parse", json={}).json()["id"]
    graph = client.get(f"/api/xmi/{xmi}/model", params={"diagram": "class"}).json()
    (conflict,) = _node(graph, "A")["conflicts"]
    assert [(d["file"], d["line"]) for d in conflict["declarations"]] == [("app/a.py", 4), (".cdec/rules.yaml", 3)]


# ---------------------------------------------------------------- Task 11


def test_refusing_a_conflict_says_what_to_do() -> None:
    from code_constraints.waivers.model import Issue, NotWaivable

    issue = Issue(engine="traits", rule="trait-conflict", qualified_name="app.A", detail="stateless",
                  waivable=False)
    with pytest.raises(NotWaivable) as err:
        issue.to_waiver()
    text = str(err.value)
    assert "trait conflict" in text and "cdec will not choose" in text and CHOICES in text


def test_automatic_exceptions_names_trait_conflicts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from code_constraints.cli.__main__ import app

    write(tmp_path, {**CONFLICTING, ".cdec/rules.yaml": CONFLICTING[".cdec/rules.yaml"] + "source: .\nrules: []\n"})
    monkeypatch.chdir(tmp_path)
    out = CliRunner().invoke(app, ["check", "--automatic-exceptions", "rules"]).output
    assert "1 trait conflict(s) were NOT grandfathered" in out, out
    assert "lock violation" not in out, out


def test_mcp_accept_names_trait_conflicts(tmp_path: Path) -> None:
    import anyio

    from code_constraints.mcp.server import build_server

    write(tmp_path, {**CONFLICTING, ".cdec/rules.yaml": CONFLICTING[".cdec/rules.yaml"] + "source: .\nrules: []\n"})

    async def go():
        return await build_server(tmp_path).call_tool("cdec_accept", {"what": ["rules"]})

    out = anyio.run(go).structured_content
    assert [c["key"][:2] for c in out["not_grandfathered"]] == ["T-"]
    assert "cdec will not choose" in out["hint"] and "Lock violations" not in out["hint"], out["hint"]


def test_scaffold_traits_example_loads_when_uncommented(tmp_path: Path) -> None:
    import yaml

    from code_constraints.cli.scaffold import _RULES_TEMPLATE
    from code_constraints.core.traits import load_traits

    text = _RULES_TEMPLATE.format(lang="python", source="src")
    yaml.safe_load(text)
    block = text.split("# traits:")[1]
    write(tmp_path, {".cdec/rules.yaml": "traits:" + "\n".join(
        line[1:] if line.startswith("#") else line for line in block.splitlines())})
    assert [e.selector for e in load_traits(tmp_path / ".cdec")] == ["classes", "methods"]


# ---------------------------------------------------------------- final review


def test_behaviour_page_sees_an_edited_traits_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    from fastapi.testclient import TestClient

    from code_constraints.web.app import app

    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")
    rules = 'language: python\nrules: []\ntraits:\n  - methods: ["app.A.run"]\n    {trait}: true\n'
    write(tmp_path, {"app/a.py": "class A:\n    def run(self) -> int:\n        return 1\n",
                     ".cdec/rules.yaml": rules.format(trait="pure")})
    client = TestClient(app)
    pid = client.post("/api/projects", json={"path": str(tmp_path), "lang": "python"}).json()["id"]

    def run_traits() -> list[str]:
        fns = client.get(f"/api/projects/{pid}/behaviour").json()["functions"]
        return [t["name"] for f in fns if f["qn"] == "app.A.run" for t in f["traits"]]

    assert run_traits() == ["pure"]
    path = tmp_path / ".cdec" / "rules.yaml"
    path.write_text(rules.format(trait="locked"), encoding="utf-8")
    later = path.stat().st_mtime + 5
    os.utime(path, (later, later))
    assert run_traits() == ["locked"]


# ---------------------------------------------------------------- spines as UML sequences

SPINE_SOURCES = {
    "python": {"app/game.py": """\
        class World:
            def step(self) -> None: ...

        class Game:
            def __init__(self, world: World) -> None:
                self.world = world

            def tick(self) -> None:
                self.world.step()

            def draw(self) -> None:
                self.world.step()

        def boot() -> None:
            Game(World()).tick()
        """},
    "csharp": {"Game.cs": """\
        namespace app;
        public class World { public void step() { } }
        public class Game {
            private World _world;
            public void tick() { _world.step(); }
            public void draw() { _world.step(); }
        }
        """},
}


@pytest.mark.parametrize("lang", ["python", "csharp"])
def test_yaml_spines_get_a_uml_sequence(tmp_path: Path, lang: str) -> None:
    write(tmp_path, SPINE_SOURCES[lang] | {".cdec/rules.yaml": """\
        traits:
          - methods: ["app.Game.tick"]
            spine: {name: "Loop \N{EM DASH} one tick"}
        """})
    (seq,) = parsed(tmp_path, lang).sequences
    assert seq.name == "Loop \N{EM DASH} one tick"
    assert seq.lifelines[0].name == "Game"
    assert [m.label for m in seq.messages if not m.is_return] == ["step()"]


@pytest.mark.parametrize("lang", ["python", "csharp"])
def test_each_function_of_one_spine_entry_gets_its_sequence(tmp_path: Path, lang: str) -> None:
    write(tmp_path, SPINE_SOURCES[lang] | {".cdec/rules.yaml": """\
        traits:
          - methods: ["app.Game.tick", "app.Game.draw"]
            spine: {name: Loop}
        """})
    assert [s.name for s in parsed(tmp_path, lang).sequences] == ["Loop", "Game.draw"]


def test_yaml_spine_on_a_free_function(tmp_path: Path) -> None:
    write(tmp_path, SPINE_SOURCES["python"] | {
        ".cdec/rules.yaml": 'traits:\n  - methods: ["app.game.boot"]\n    spine: true\n'})
    assert [s.name for s in parsed(tmp_path).sequences] == ["boot"]


def test_spine_in_code_and_yaml_is_drawn_once(tmp_path: Path) -> None:
    write(tmp_path, {
        "app/game.py": """\
            from cdec_rules import spine

            class Game:
                @spine(name="Code")
                def tick(self) -> None:
                    self.step()
            """,
        ".cdec/rules.yaml": 'traits:\n  - methods: ["app.Game.tick"]\n    spine: {name: Yaml}\n',
    })
    assert [s.name for s in parsed(tmp_path).sequences] == ["Code"]
