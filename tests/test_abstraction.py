"""The abstraction engine (`code_constraints.abstraction`) and its rule.

The first tests come from the project that the engine was ported from. They fix the
method: normalization, blocking, guards, side effects and constants. The fixture
matrix then checks that each language profile finds the same three cases. The last
tests run the `abstraction-candidates` rule through `cdec check` and the review loop.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from code_constraints import backend
from code_constraints.abstraction import find_candidates
from code_constraints.abstraction.compare import (
    candidate_pairs,
    compare_behavior,
    find_matches,
    similarity,
)
from code_constraints.abstraction.frontend import Frontend, Unit, script_only
from code_constraints.cli.__main__ import app

FIXTURES = Path(__file__).parent / "fixtures" / "abstraction"


@pytest.fixture(autouse=True)
def python_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CDEC_BACKEND", "python")


def units(source: str, lang: str = "python", path: str = "m.py") -> dict[str, Unit]:
    """The units of one source text, by qualified name without the module."""
    return {u.qualname.split(".", 1)[1]: u for u in Frontend(lang).index(source.encode(), path)}


def verdict(source: str, a: str, b: str):
    found = units(source)
    return compare_behavior(found[a], found[b])


# ---------- the method ----------

def test_renamed_locals_constants_and_docstring_give_score_1() -> None:
    found = units('''
def a(xs: list[int]) -> int:
    """Doc."""
    total = 0
    for x in xs:
        total += x * 2
    return total

def b(values: list[int]) -> int:
    acc = 10
    for v in values:
        acc += v * 3
    return acc
''')
    assert similarity(found["a"].tokens, found["b"].tokens) == 1.0


def test_blocking_by_return_type_and_generic_project_types() -> None:
    found = units("""
class User: ...
class Order: ...
def get_user(i: int) -> User: return lookup(i)
def get_order(i: int) -> Order: return lookup(i)
def count(i: int) -> int: return lookup(i)
""")
    pairs = {(a.qualname, b.qualname, reason) for a, b, reason in candidate_pairs(found.values())}
    assert ("m.get_user", "m.get_order", "generic-signature") in pairs
    assert not any("count" in a + b for a, b, _ in pairs)


def test_untyped_and_sub_signature_reasons() -> None:
    found = units("""
def f(x): return [i * 2 for i in x if i]
def g(y): return [j * 2 for j in y if j]
def h(xs: list[float]) -> float: return sum(xs)
def k(xs: list[float], flag: bool) -> float: return sum(xs)
""")
    reasons = {m.reason for m in find_matches(found.values(), threshold=0.5, min_tokens=0)}
    assert reasons == {"untyped", "sub-signature"}


def test_added_guard_is_a_guard_extension() -> None:
    source = """
def f(x):
    return x + 1

def g(x):
    if x is not None:
        return x + 1
    return None

def h(x):
    if x is None:
        raise ValueError("x")
    return x + 1
"""
    for other in ("g", "h"):
        result = verdict(source, "f", other)
        assert (result.kind, result.score) == ("guard-extension", 1.0)
        assert result.notes[0].startswith("b only: if x is None:")


def test_side_effects_block_a_plain_merge() -> None:
    source = """
def f(items):
    total = 0
    for item in items:
        if item.active:
            total += item.price
    return total

def g(items):
    total = 0
    for item in items:
        if item.active:
            total += item.price
            item.billed = True
    return total

def local_writes(items):
    seen = []
    for item in items:
        seen.append(item)
    return seen

def param_writes(items):
    seen = items
    for item in items:
        seen.append(item)
    return seen
"""
    assert verdict(source, "f", "g").kind == "effect-mismatch"
    # A write into a list that the function creates is not a side effect.
    assert verdict(source, "local_writes", "param_writes").kind == "effect-mismatch"
    assert verdict(source, "local_writes", "local_writes").kind == "equivalent"


def test_inverted_branches_are_equivalent_and_changed_constants_are_parameters() -> None:
    source = """
def a(x):
    if x > 0:
        return x * 2
    else:
        return 0

def b(x):
    if x <= 0:
        return 0
    return x * 2

def c(x):
    if x > 0:
        return x / 2
    return 0
"""
    assert verdict(source, "a", "b").kind == "equivalent"
    assert verdict(source, "a", "c").kind == "parameterizable"


def test_csharp_effects_and_signature_key() -> None:
    fe = Frontend("csharp")
    source = b"""
class C {
    private int count;
    int M(List<int> xs, ref int seen, out int last) {
        var local = new List<int>();
        local.Add(1);
        count = 2;
        seen++;
        last = 3;
        using var file = Open();
        Log(xs);
        return local.Count;
    }
}
"""
    unit = next(u for u in fe.index(source, "x.cs") if u.qualname == "x.C.M")
    assert (unit.returns, unit.params) == ("int", ("List<int>", "out int", "ref int"))
    effects = [o.text for o in fe.outputs(unit) if o.kind == "effect"]
    assert effects == ["count = 2;", "seen++;", "last = 3;", "using var file = Open();", "Log(xs);"]


def test_svelte_keeps_the_lines_of_the_script() -> None:
    data = b"<p>x</p>\n<script lang=\"ts\">\nlet a = 1;\n</script>\n<scripts>no</scripts>"
    out = script_only(data)
    assert len(out) == len(data) and out.count(b"\n") == data.count(b"\n")
    assert b"let a = 1;" in out and b"<p>" not in out and b"no" not in out


# ---------- every language finds the same cases ----------

EXPECTED = {
    "python": {
        ("reports.load_users", "reports.load_orders"): "parameterizable",
        ("repositories.UserRepository.get", "repositories.OrderRepository.get"): "parameterizable",
        ("legacy.fetch_text", "legacy.fetch_json"): "parameterizable",
        ("repositories.UserRepository", "repositories.OrderRepository"): "structural",
        ("guards.total_price", "guards.checked_total_price"): "guard-extension",
        ("guards.average_rating", "guards.strict_average_rating"): "guard-extension",
        ("effects.order_total", "effects.audited_order_total"): "effect-mismatch",
    },
    "csharp": {
        ("Examples.Repositories.UserRepository", "Examples.Repositories.OrderRepository"): "structural",
        ("Examples.Repositories.UserRepository.Get", "Examples.Repositories.OrderRepository.Get"): "parameterizable",
        ("Examples.Pricing.Pricing.TotalPrice", "Examples.Pricing.Pricing.CheckedTotalPrice"): "guard-extension",
        ("Examples.Pricing.Pricing.OrderTotal", "Examples.Pricing.Pricing.AuditedOrderTotal"): "effect-mismatch",
        ("Examples.Pricing.Pricing.OrderTotal", "Examples.Pricing.Pricing.MemberOrderTotal"): "parameterizable",
    },
    "typescript": {
        ("pricing.totalPrice", "pricing.checkedTotalPrice"): "guard-extension",
        ("pricing.orderTotal", "pricing.auditedOrderTotal"): "effect-mismatch",
        ("pricing.activeUsers", "pricing.paidOrders"): "parameterizable",
    },
    "svelte": {("Cart.totalPrice", "Cart.checkedTotalPrice"): "guard-extension"},
    "odin": {
        ("pricing.total_price", "pricing.checked_total_price"): "guard-extension",
        ("pricing.order_total", "pricing.audited_order_total"): "effect-mismatch",
        ("pricing.count_active", "pricing.count_paid"): "parameterizable",
    },
    "lua": {
        ("pricing.M.total_price", "pricing.M.checked_total_price"): "guard-extension",
        ("pricing.M.order_total", "pricing.M.audited_order_total"): "effect-mismatch",
        ("pricing.M.active_names", "pricing.M.paid_names"): "parameterizable",
    },
    "julia": {
        ("Pricing.total_price", "Pricing.checked_total_price"): "guard-extension",
        ("Pricing.order_total", "Pricing.audited_order_total"): "effect-mismatch",
        ("Pricing.count_active", "Pricing.count_paid"): "parameterizable",
    },
}


@pytest.mark.parametrize("lang", sorted(EXPECTED))
def test_each_language_finds_the_cases(lang: str) -> None:
    rows = find_candidates(FIXTURES / lang, lang, min_tokens=0)
    found = {(r["a"]["qualname"], r["b"]["qualname"]): r["verdict"] for r in rows}
    for (a, b), kind in EXPECTED[lang].items():
        assert found.get((a, b)) == kind or found.get((b, a)) == kind, (a, b, found)
    # Blocking never compares a function that returns another type.
    assert not any("count_rows" in a + b for a, b in found)


# ---------- the rule, the command and the review loop ----------

RULES = """\
language: python
source: src

rules:
  - id: duplicated-logic
    type: abstraction-candidates
    severity: error
    min_tokens: 0
    verdicts: [guard-extension]
"""


@pytest.fixture()
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copytree(FIXTURES / "python", tmp_path / "src")
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _check() -> tuple[int, dict]:  # type: ignore[type-arg]
    result = CliRunner().invoke(app, ["check", "--format", "json"])
    return result.exit_code, json.loads(result.output)


def test_rule_reports_each_pair_with_a_stable_key(project: Path) -> None:
    code, report = _check()
    assert code == 1
    issues = report["violations"]
    assert {i["qualified_name"] for i in issues} == {"guards.checked_total_price", "guards.average_rating"}
    assert all(i["key"].startswith("V-") and i["rule_id"] == "duplicated-logic" for i in issues)
    # A rename of the entry keeps the keys: they name the pair, not the entry.
    (project / ".cdec" / "rules.yaml").write_text(RULES.replace("duplicated-logic", "renamed"), encoding="utf-8")
    assert {i["key"] for i in _check()[1]["violations"]} == {i["key"] for i in issues}


def test_an_exception_accepts_one_pair(project: Path) -> None:
    issue = next(i for i in _check()[1]["violations"] if i["qualified_name"] == "guards.average_rating")
    allowed = CliRunner().invoke(app, ["exceptions", "allow", issue["key"], "--reason", "two policies"])
    assert allowed.exit_code == 0, allowed.output
    code, report = _check()
    assert code == 1 and [i["qualified_name"] for i in report["violations"]] == ["guards.checked_total_price"]
    assert CliRunner().invoke(app, ["check", "-A", "rules"]).exit_code == 0
    assert _check()[0] == 0


@pytest.mark.skipif("odin" not in backend.available(), reason="no Odin binary for this platform")
def test_the_odin_check_reports_the_same_pairs(project: Path) -> None:
    python = _check()[1]["violations"]
    done = subprocess.run([str(backend.binary()), "check", "--format", "json"], capture_output=True, check=False)
    odin = json.loads(done.stdout.decode("utf-8"))["violations"]
    assert done.returncode == 1
    assert [(i["key"], i["message"]) for i in odin] == [(i["key"], i["message"]) for i in python]


def test_command_filters_and_prints_json(project: Path) -> None:
    result = CliRunner().invoke(app, ["abstractions", "--format", "json", "--verdict", "structural"])
    assert result.exit_code == 0, result.output
    rows = json.loads(result.stdout)
    assert [(r["a"]["qualname"], r["verdict"]) for r in rows] == [("repositories.UserRepository", "structural")]
    bad = CliRunner().invoke(app, ["abstractions", "--verdict", "nope"])
    assert bad.exit_code == 2
