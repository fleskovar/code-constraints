"""The analysis backend switch: `cdec set --backend`, `backend:` in rules.yaml,
the forwarding of `cdec`, the engine entry points and the web app.

The tests that run the Odin binary skip when it is not available on this
platform (the package ships it for windows-amd64).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from code_constraints import backend
from code_constraints.cli.__main__ import app as cli_app
from code_constraints.cli.scaffold import init_cdec_config
from code_constraints.core.editor_io import project_to_json
from code_constraints.web.app import app as web_app

FIXTURE = (Path(__file__).parent / "fixtures" / "csharp_demo").resolve()
HAS_ODIN = "odin" in backend.available()
needs_odin = pytest.mark.skipif(not HAS_ODIN, reason="no Odin binary for this platform")


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(backend.ENV, raising=False)
    root = tmp_path / "proj"
    shutil.copytree(FIXTURE, root, ignore=shutil.ignore_patterns(".cdec"))
    init_cdec_config(root / ".cdec", "csharp", Path("."), force=False, parse_from=root)
    monkeypatch.chdir(root)
    return root


def test_the_default_is_python_and_the_env_overrides_the_file(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert backend.configured(project) == "python"
    rules = project / ".cdec" / "rules.yaml"
    rules.write_text(rules.read_text(encoding="utf-8") + "\nbackend: odin\n", encoding="utf-8")
    assert backend.configured(project / "Animals") == "odin"  # found from a sub-folder
    monkeypatch.setenv(backend.ENV, "python")
    assert backend.configured(project) == "python"


def test_set_refuses_an_unknown_backend(project: Path) -> None:
    result = CliRunner().invoke(cli_app, ["set", "--backend", "rust"])
    assert result.exit_code == 2
    assert "backend" not in (project / ".cdec" / "rules.yaml").read_text(encoding="utf-8").split("rules:")[0]


@needs_odin
def test_set_writes_the_setting_and_keeps_every_other_byte(project: Path) -> None:
    rules = project / ".cdec" / "rules.yaml"
    before = rules.read_text(encoding="utf-8")
    result = CliRunner().invoke(cli_app, ["set", "--backend", "odin"])
    assert result.exit_code == 0, result.output
    after = rules.read_text(encoding="utf-8")
    assert "backend: odin\n" in after
    assert after.replace("backend: odin\n", "") == before
    assert backend.configured(project) == "odin"


@needs_odin
def test_cdec_forwards_only_what_the_binary_does_end_to_end(project: Path) -> None:
    backend.set_backend(project / ".cdec" / "rules.yaml", "odin")
    assert backend.forwarded_command(["check"])
    assert backend.forwarded_command(["exceptions", "list"])
    assert backend.forwarded_command(["check", "-A", "rules"])
    # The history records `-A reference`; `init` and `reference set` too.
    assert not backend.forwarded_command(["check", "-A", "rules,reference"])
    assert not backend.forwarded_command(["check", "--automatic-exceptions=all"])
    assert not backend.forwarded_command(["init"])
    assert not backend.forwarded_command(["reference", "set", "m.json"])
    assert not backend.forwarded_command([])


def test_a_python_project_forwards_nothing(project: Path) -> None:
    assert not backend.forwarded_command(["check"])


@needs_odin
def test_the_engines_give_the_same_answers_with_either_backend(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from code_constraints.abstraction import find_candidates
    from code_constraints.enforce import enforce
    from code_constraints.lint.pipeline import parse_source
    from code_constraints.lock import collect_targets

    def run() -> tuple[object, list[str], list[tuple[str, str]], object]:
        model = project_to_json(parse_source(project, "csharp"))
        model["root_path"] = ""
        keys = sorted(f.key() for f in enforce(project, "csharp"))
        locks = sorted((t.target, t.digest) for t in collect_targets(project, "csharp"))
        return model, keys, locks, find_candidates(project, "csharp", 0.8, 0)

    monkeypatch.setenv(backend.ENV, "python")
    python = run()
    monkeypatch.setenv(backend.ENV, "odin")
    assert backend.uses_odin(project)
    assert run() == python  # C# digests (cs-ts/1) are the same in both ports


@needs_odin
def test_the_web_app_sets_and_shows_the_backend(project: Path) -> None:
    client = TestClient(web_app, client=("127.0.0.1", 50000))
    pid = client.post("/api/projects", json={"path": str(project), "lang": "csharp"}).json()["id"]
    status = client.get(f"/api/projects/{pid}/journey").json()
    assert status["backend"] == "python" and "odin" in status["backends"]
    r = client.put(f"/api/projects/{pid}/backend", json={"backend": "odin"})
    assert r.status_code == 200, r.text
    assert r.json()["backend"] == "odin"
    assert backend.configured(project) == "odin"
    assert client.put(f"/api/projects/{pid}/backend", json={"backend": "x"}).status_code == 400


def test_python_and_odin_use_the_same_grammar_versions() -> None:
    """A newer grammar gives other syntax trees: the C# parser found no class with
    tree-sitter-c-sharp 0.25, and no error. The lock digests hash the trees."""
    import re
    import tomllib

    root = Path(__file__).resolve().parents[1]
    specs = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
    python = dict(re.fullmatch(r"(tree-sitter-[a-z-]+)(.*)", s).groups() for s in specs if s.startswith("tree-sitter-"))
    script = (root / "cdec-odin" / "build_tree_sitter.bat").read_text(encoding="utf-8")
    odin = {name: f"~={tag}" for name, tag in re.findall(r"/(tree-sitter-[a-z-]+) v([0-9.]+)", script)}
    assert len(odin) == 6
    assert python == odin
