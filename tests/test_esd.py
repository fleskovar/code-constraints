"""Execution spine diagrams and the effect-signature lock.

The two fixtures under `tests/fixtures/esd/` are the worked examples of the
ESD specification: section 9.2 (a Python async handler with a pending task, a
loop, a transaction guard and four suspensions) and section 10.3 (a Unity
coroutine with an early `yield break`, a timed suspension and a use of a
local across it). The goldens below pin the parts of the IR a reader of the
diagram relies on: the step sequence, the lanes, the regions and the windows.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app
from code_constraints.effects import build_behaviour
from code_constraints.effects.esd import EsdError, build_esd, validate
from code_constraints.effects.esd_render import render_svg, render_text

FIXTURES = Path(__file__).parent / "fixtures" / "esd"


def _esd(lang: str, qn: str) -> dict:
    root = FIXTURES / lang
    model = build_behaviour(root / "src", lang, None, root / ".cdec", use_cache=False)
    return build_esd(model, qn)


def _steps(doc: dict) -> list[tuple[str, str]]:
    return [(s["kind"], s["label"]) for s in doc["steps"]]


def _msgs(step: dict) -> list[tuple[str, str]]:
    return [(m["kind"], m["lane"]) for m in step["messages"]]


# ------------------------------------------------------------------ 9.2 python


@pytest.fixture(scope="module")
def handler() -> dict:
    return _esd("python", "shop.OrderHandler.handle")


def test_python_handler_step_sequence(handler) -> None:
    assert _steps(handler) == [
        ("entry", "handle(cmd)"),
        ("call", "create()"),
        ("call", "price()"),
        ("async_call", "create_task(charge)"),
        ("await", "reserve()"),
        ("await", "await charge"),
        ("internal", "transaction()"),
        ("await", "save()"),
        ("await", "publish()"),
        ("plain", "self.processed += 1"),
        ("return", "return receipt"),
    ]
    assert handler["focal"]["flavor"] == "async"
    assert handler["focal"]["signature"] == "handle(cmd: PlaceOrder): Receipt"


def test_python_handler_lanes_are_typed_by_their_field(handler) -> None:
    lanes = {lane["id"]: lane for lane in handler["lanes"]}
    assert handler["lanes"][0]["id"] == "self"
    assert lanes["self"]["kind"] == "state"
    assert lanes["factory"]["type"]["symbol"] == "shop.Factory"
    assert lanes["pricing"]["type"]["symbol"] == "shop.Pricing"
    assert lanes["order"]["createdAt"] == "s1"
    assert lanes["db"]["kind"] == "resource"
    assert lanes["bus"]["kind"] == "queue"
    assert lanes["event loop"]["kind"] == "resumer"


def test_python_handler_messages_regions_and_windows(handler) -> None:
    steps = {s["id"]: s for s in handler["steps"]}
    assert ("create", "order") in _msgs(steps["s1"])
    assert ("mutate", "order") in _msgs(steps["s2"])
    assert ("emit", "bus") in _msgs(steps["s8"])
    assert ("mutate", "self") in _msgs(steps["s9"])
    assert steps["s10"]["uses"] == ["receipt"]

    regions = {r["id"]: r for r in handler["regions"]}
    assert regions["r0"] == {"kind": "loop", "id": "r0", "first": "s2", "last": "s2",
                             "over": "order.lines", "depth": 0}
    assert (regions["r1"]["kind"], regions["r1"]["lane"]) == ("guard", "db")

    windows = handler["windows"]
    assert windows[0] == {"kind": "pending", "id": "w0", "lane": "gateway",
                          "from": "s3", "to": "s5"}
    suspensions = [(w["from"], w["to"]) for w in windows if w["kind"] == "suspension"]
    assert suspensions == [("s4", "s5"), ("s5", "s6"), ("s7", "s8"), ("s8", "s9")]
    assert set(handler["effectSignature"]) == {"bus", "db", "event loop", "gateway",
                                               "inventory", "order", "self"}


# ------------------------------------------------------------------ 10.3 c#


@pytest.fixture(scope="module")
def coroutine() -> dict:
    return _esd("csharp", "Game.EntityViewer.HitFlash")


def test_csharp_coroutine_spine(coroutine) -> None:
    assert _steps(coroutine) == [
        ("entry", "HitFlash()"),
        ("call", "TryGetEntity()"),
        ("return", "yield break"),
        ("call", "SetFloat()"),
        ("yield", "WaitForSeconds(0.1f)"),
        ("call", "SetFloat()"),
    ]
    steps = {s["id"]: s for s in coroutine["steps"]}
    assert _msgs(steps["s1"]) == [("read", "entities")]
    assert steps["s1"]["defines"][0]["name"] == "e"
    assert steps["s4"]["resumeCondition"] == "≥ 0.1f s scaled"
    assert steps["s5"]["uses"] == ["e"]
    assert coroutine["regions"][0]["kind"] == "branch"
    assert coroutine["windows"] == [{
        "kind": "suspension", "id": "w0", "from": "s4", "to": "s5",
        "resumer": "unity runner", "abandon": {"guaranteed": False},
    }]


# ------------------------------------------------------------------ invariants


@pytest.mark.parametrize("doc_name", ["handler", "coroutine"])
def test_documents_satisfy_the_spec_invariants(doc_name, request) -> None:
    assert validate(request.getfixturevalue(doc_name)) == []


def test_svg_is_byte_identical_across_builds() -> None:
    a = render_svg(_esd("python", "shop.OrderHandler.handle"))
    b = render_svg(_esd("python", "shop.OrderHandler.handle"))
    assert a == b
    assert a.startswith("<svg") and 'data-step="s9"' in a


def test_text_rendering_names_the_windows(handler) -> None:
    text = render_text(handler)
    assert "≈≈ suspended (event loop: charge completes) ≈≈" in text
    assert text.splitlines()[0].startswith("handle(cmd: PlaceOrder): Receipt")


def test_unknown_function_suggests_a_near_name() -> None:
    root = FIXTURES / "python"
    model = build_behaviour(root / "src", "python", None, root / ".cdec", use_cache=False)
    with pytest.raises(EsdError, match="Did you mean: shop.OrderHandler.handle"):
        build_esd(model, "shop.handler.OrderHandler.handle")


def test_cli_esd_writes_json_and_svg(tmp_path) -> None:
    root = FIXTURES / "python"
    base = ["esd", "shop.OrderHandler.handle", str(root / "src"), "--lang", "python",
            "--config", str(root / ".cdec")]
    out = tmp_path / "d.json"
    result = CliRunner().invoke(app, [*base, "-o", str(out)])
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["version"] == "0.1"
    svg = tmp_path / "d.svg"
    assert CliRunner().invoke(app, [*base, "-o", str(svg)]).exit_code == 0
    assert svg.read_text(encoding="utf-8").startswith("<svg")


def test_cli_effects_of_lists_evidence() -> None:
    root = FIXTURES / "python"
    result = CliRunner().invoke(app, [
        "effects", "of", "shop.OrderHandler.handle", str(root / "src"), "--lang", "python",
        "--config", str(root / ".cdec"), "--format", "json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert {"kind": "E", "lane": "bus"}.items() <= next(
        r for r in payload["effects"] if r["lane"] == "bus").items()


# ------------------------------------------------------------------ effect-signature-lock

RULES = """\
language: python
source: src
rules:
  - id: checkout-behaviour
    type: effect-signature-lock
    targets: ["shop.Checkout.place"]
"""

EFFECTS = """\
python:
  shop.Db.save: {effects: [W], lane: db}
  shop.Bus.publish: {effects: [E], lane: bus}
"""

CHECKOUT = """\
class Db:
    def save(self, row): ...


class Bus:
    def publish(self, event): ...


class Checkout:
    def __init__(self, db: Db, bus: Bus) -> None:
        self.db = db
        self.bus = bus

    def place(self, order):
        total = sum(line for line in order)
        self.db.save(total)
        return total
"""


def _run(args: list[str], cwd: Path):
    here = os.getcwd()
    try:
        os.chdir(cwd)
        return CliRunner().invoke(app, args)
    finally:
        os.chdir(here)


@pytest.fixture()
def lock_project(tmp_path: Path) -> Path:
    (tmp_path / "src" / "shop").mkdir(parents=True)
    (tmp_path / "src" / "shop" / "checkout.py").write_text(CHECKOUT, encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    (tmp_path / ".cdec" / "effects.yaml").write_text(EFFECTS, encoding="utf-8")
    return tmp_path


def _edit(project: Path, old: str, new: str) -> None:
    path = project / "src" / "shop" / "checkout.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _ledger(project: Path) -> dict[str, dict]:
    doc = yaml.safe_load((project / ".cdec" / "rules.yaml").read_text(encoding="utf-8"))
    return {e["target"]: e for e in doc.get("effect_locks") or []}


def test_effect_lock_records_then_tolerates_a_refactor(lock_project) -> None:
    first = _run(["check"], lock_project)
    assert first.exit_code == 1 and "none is recorded yet" in first.output

    rec = _run(["check", "--automatic-exceptions", "effects"], lock_project)
    assert rec.exit_code == 0, rec.output
    assert "+ locked   shop.Checkout.place" in rec.output
    assert _ledger(lock_project)["shop.Checkout.place"]["signature"] == "db: W"

    # Extracting a helper and renaming a local keeps the behaviour.
    _edit(lock_project, "        total = sum(line for line in order)\n",
          "        total = self._sum(order)\n")
    _edit(lock_project, "        return total\n",
          "        return total\n\n    def _sum(self, order):\n        return sum(order)\n")
    ok = _run(["check"], lock_project)
    assert ok.exit_code == 0, ok.output


def test_effect_lock_fails_on_a_new_emit_and_force_rebases(lock_project) -> None:
    _run(["check", "--automatic-exceptions", "effects"], lock_project)
    _edit(lock_project, "        self.db.save(total)\n",
          "        self.db.save(total)\n        self.bus.publish(total)\n")

    bad = _run(["check"], lock_project)
    assert bad.exit_code == 1
    assert "+ E bus" in bad.output
    assert "--force" in bad.output

    # Without --force a re-record leaves the changed signature alone.
    soft = _run(["check", "--automatic-exceptions", "effects"], lock_project)
    assert "! CHANGED  shop.Checkout.place" in soft.output
    assert _ledger(lock_project)["shop.Checkout.place"]["signature"] == "db: W"

    forced = _run(["check", "--automatic-exceptions", "effects", "--target",
                   "shop.Checkout.place", "--force"], lock_project)
    assert forced.exit_code == 0, forced.output
    assert _ledger(lock_project)["shop.Checkout.place"]["signature"] == "bus: E · db: W"
    assert _run(["check"], lock_project).exit_code == 0


def test_effect_lock_violations_are_not_waivable(lock_project) -> None:
    _run(["check", "--automatic-exceptions", "effects"], lock_project)
    _edit(lock_project, "        self.db.save(total)\n",
          "        self.db.save(total)\n        self.bus.publish(total)\n")
    _run(["check", "--automatic-exceptions", "rules"], lock_project)
    doc = yaml.safe_load((lock_project / ".cdec" / "rules.yaml").read_text(encoding="utf-8"))
    assert not doc.get("exceptions")
    assert _run(["check"], lock_project).exit_code == 1


def test_signature_text_round_trips() -> None:
    from code_constraints.lint.rules.effect_signature_lock import (
        diff_signatures,
        parse_signature,
        signature_text,
    )

    sig = {"db": ["R", "W"], "kafka.orders": ["E"]}
    assert parse_signature(signature_text(sig)) == sig
    assert parse_signature("(pure)") == {}
    assert diff_signatures({"db": ["W"]}, sig) == ["+ R db", "+ E kafka.orders"]


def test_effect_lock_requires_targets() -> None:
    from code_constraints.lint.config import ConfigError, build_rule

    with pytest.raises((ValueError, ConfigError), match="targets"):
        build_rule({"id": "x", "type": "effect-signature-lock"})



@pytest.mark.parametrize("entry", [
    ["-m", "code_constraints.cli"],
    ["-c", "from code_constraints.cli.entry import main; main()"],
])
def test_help_prints_on_a_windows_code_page(entry: list[str]) -> None:
    """A pipe on Windows has the ANSI code page, which cannot encode the marks."""
    done = subprocess.run([sys.executable, *entry, "esd", "--help"], capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "cp1252"}, check=False)
    assert done.returncode == 0, done.stderr.decode("cp1252")
    assert b"--against" in done.stdout
