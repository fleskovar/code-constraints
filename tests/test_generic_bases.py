"""A base with generic arguments is the class without them, in `cdec check` as
on the class diagram: `ChaseHandler : StateBase<Npc>` derives from `StateBase`.

Before, the reference graph, `sealed` and `subclass-naming` compared the text
`StateBase<Npc>` with the class names and found nothing, so a rule passed on a
class that it must fail. Both backends run the same project.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from code_constraints import backend
from code_constraints.cli.__main__ import app as cli_app

RULES = """\
language: csharp
source: src
rules:
  - id: handlers-do-not-use-the-state-base
    type: forbidden-references
    severity: error
    from: ["Game.*Handler"]
    to: ["Game.StateBase"]
  - id: states-are-named-state
    type: subclass-naming
    severity: error
    base: "StateBase"
    name_pattern: ".*State"
  - id: tags
    type: tag-conformance
    severity: error
"""

CODE = """\
using CodeConstraints.Rules;
namespace Game {
    public class Npc { }
    [Sealed] public abstract class StateBase<T> { }
    public class ChaseHandler : StateBase<Npc> { }
}
"""


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(backend.ENV, raising=False)
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Game.cs").write_text(CODE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _failed(report: dict) -> set[tuple[str, str]]:
    return {(v["rule_id"], v["qualified_name"]) for v in report["violations"]}


EXPECTED = {
    ("handlers-do-not-use-the-state-base", "Game.ChaseHandler"),
    ("states-are-named-state", "Game.ChaseHandler"),
    ("tags", "Game.ChaseHandler"),  # sealed
}


def test_python_sees_the_generic_base(project: Path) -> None:
    result = CliRunner().invoke(cli_app, ["check", "--config", ".cdec", "--format", "json"])
    assert result.exit_code == 1, result.output
    assert _failed(json.loads(result.stdout)) == EXPECTED


@pytest.mark.skipif("odin" not in backend.available(), reason="no Odin binary for this platform")
def test_odin_sees_the_generic_base(project: Path) -> None:
    done = backend._run(["check", "--config", ".cdec", "--format", "json"])
    assert done.returncode == 1, done.stderr.decode("utf-8", "replace")
    assert _failed(json.loads(done.stdout.decode("utf-8"))) == EXPECTED


def test_python_subscript_base_is_the_class(tmp_path: Path) -> None:
    from code_constraints.core.associations import resolve_base
    from code_constraints.python import parse_project

    (tmp_path / "game").mkdir()
    (tmp_path / "game" / "states.py").write_text(
        "from typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "class StateBase(Generic[T]): ...\nclass Chase(StateBase[int]): ...\n",
        encoding="utf-8",
    )
    project = parse_project(tmp_path)
    chase = next(c for c in project.iter_classes() if c.name == "Chase")
    assert [resolve_base(b, project) for b in chase.bases] == ["game.StateBase"]
