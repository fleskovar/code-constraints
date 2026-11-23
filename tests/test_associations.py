"""`resolve_association`: each written form of a type reaches its project class.

A form that does not resolve hides a dependency from every rule and every
diagram edge, so a missed form looks like a clean architecture.
"""

from __future__ import annotations

import pytest

from code_constraints.core.associations import resolve_association
from code_constraints.core.model import Class, Package, Project
from code_constraints.lint.engine import run_checks
from code_constraints.lint.rules import get_rule_class
from code_constraints.lint.rules.base import Severity
from code_constraints.python import parse_project as parse_python


def _project() -> Project:
    classes = [Class(name=n, qualified_name=f"a.{n}") for n in ("Order", "Invoice")]
    return Project(
        source_language="python",
        packages=[Package(name="a", qualified_name="a", classes=classes)],
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Order", ("a.Order", "")),
        ("a.Order", ("a.Order", "")),
        # Python forward references keep their quotes in the parsed type.
        ("'Order'", ("a.Order", "")),
        ('"Order"', ("a.Order", "")),
        ("'a.Order'", ("a.Order", "")),
        ("'list[Order]'", ("a.Order", "*")),
        ("list['Order']", ("a.Order", "*")),
        ("Optional['Order']", ("a.Order", "")),
        # Unions that only add "absent".
        ("Order | None", ("a.Order", "")),
        ("None | Order", ("a.Order", "")),
        ("Order | undefined", ("a.Order", "")),
        ("Union[Order, None]", ("a.Order", "")),
        ("typing.Optional[Order]", ("a.Order", "")),
        # Nested wrappers.
        ("Optional[list[Order]]", ("a.Order", "*")),
        ("list[Order | None]", ("a.Order", "*")),
        ("List<Order?>", ("a.Order", "*")),
        ("Dict[str, Order]", ("a.Order", "*")),
        ("Array<Order>", ("a.Order", "*")),
        # The forms that resolved before.
        ("List<Order>", ("a.Order", "*")),
        ("Order[]", ("a.Order", "*")),
        ("Order?", ("a.Order", "")),
        ("dict[str, Order]", ("a.Order", "*")),
        # No single project class.
        ("Order | Invoice", (None, "")),
        ("str", (None, "")),
        ("list[str]", (None, "")),
        ("list[]", (None, "")),
        ("", (None, "")),
    ],
)
def test_each_form_of_a_type_resolves(raw, expected):
    assert resolve_association(raw, _project()) == expected


def test_a_quoted_annotation_is_a_dependency_for_the_rules(tmp_path):
    """The case that hid a layer violation: a forward reference in quotes."""
    (tmp_path / "domain").mkdir()
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "sql.py").write_text("class SqlRepo:\n    pass\n", encoding="utf-8")
    (tmp_path / "domain" / "order.py").write_text(
        "class Order:\n"
        "    def save(self, repo: 'SqlRepo') -> None: ...\n"
        "    def load(self, repo: SqlRepo | None) -> None: ...\n",
        encoding="utf-8",
    )
    rule_cls = get_rule_class("forbidden-package-references")
    assert rule_cls is not None
    rule = rule_cls(
        rule_id="domain-is-pure",
        severity=Severity("error"),
        scope="snapshot",
        message="",
        ignore=[],
        options={"from": ["domain"], "to": ["infra"]},
    )

    report = run_checks(parse_python(tmp_path), [rule], has_diff=False)

    assert [v.qualified_name for v in report.violations] == ["domain"]
