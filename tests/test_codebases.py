"""Several codebases in one project (`.cdec/project.yaml`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from code_constraints import backend
from code_constraints.cli.__main__ import app
from code_constraints.core import codebases
from code_constraints.lint.config import find_config_dir, load_project_config

TAGGED = (
    "from cdec_rules import immutable, locked\n\n\n"
    "@immutable\nclass Order:\n"
    "    def rename(self, name):\n        self.name = name\n\n"
    "    @locked\n    def title(self):\n        return 'x'\n"
)
PY_RULES = (
    "rules:\n"
    "  - id: tags\n    type: tag-conformance\n"
    "  - id: locks\n    type: implementation-locks\n"
)


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def run(*args: str, code: int = 0, input: str | None = None) -> str:
    out = CliRunner().invoke(app, list(args), input=input)
    assert out.exit_code == code, f"{args}: {out.exit_code}\n{out.output}\n{out.exception!r}"
    return out.output


def set_rules(config_dir: Path, rules: str) -> None:
    path = config_dir / "rules.yaml"
    text = path.read_text(encoding="utf-8")
    assert "rules: []\n" in text
    path.write_text(text.replace("rules: []\n", rules), encoding="utf-8")


def keys_of(report: dict) -> set[str]:
    return {v["key"] for v in report["violations"]}


@pytest.fixture
def code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A Python backend in two folders and a Svelte frontend."""
    monkeypatch.delenv("CDEC_BACKEND", raising=False)
    root = tmp_path / "shop"
    write(root, {
        "server/src/orders/model.py": TAGGED,
        "server/src/cdec_rules.py": "def immutable(c): return c\ndef locked(c): return c\n",
        "server/jobs/nightly/run.py": "class Nightly: ...\n",
        "server/misc/old.py": "class Old: ...\n",
        "client/src/Button.svelte": "<script lang=\"ts\">\n  export let label: string;\n</script>\n",
        "client/src/store.ts": "export class Store { items: string[] = []; }\n",
    })
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def project(code: Path) -> Path:
    run("init", "--name", "backend", "--lang", "python",
        "--source", "server/src", "--source", "server/jobs")
    run("codebase", "add", "frontend", "--lang", "typescript", "--source", "client/src")
    set_rules(code / ".cdec" / "backend", PY_RULES)
    set_rules(code / ".cdec" / "frontend", "rules:\n  - id: one\n    type: max-class-fanout\n    limit: 9\n")
    return code


def test_init_makes_one_folder_for_each_codebase(project: Path):
    cdec = project / ".cdec"
    assert [c.name for c in codebases.listing(cdec)] == ["backend", "frontend"]
    cfg = load_project_config(cdec / "backend")
    assert [f.relative_to(project).as_posix() for f in cfg.source.folders] == ["server/src", "server/jobs"]
    assert cfg.reference_path == cdec / "backend" / "reference.xmi"
    assert (cdec / "frontend" / "reference.xmi").is_file()
    assert "orders" in (cdec / "backend" / "reference.xmi").read_text(encoding="utf-8")
    assert not (cdec / "rules.yaml").exists()
    listed = run("codebase", "list")
    assert "backend  python  server/src, server/jobs" in listed
    assert "frontend  typescript  client/src" in listed


def test_check_runs_every_codebase_and_gives_the_worst_exit_code(project: Path):
    text = run("check", code=1)
    assert text.index("== backend ==") < text.index("== frontend ==")
    report = json.loads(run("check", "--format", "json", code=1))["codebases"]
    assert keys_of(report["backend"]) and not keys_of(report["frontend"])
    run("check", "--codebase", "frontend")
    run("--codebase", "frontend", "check")
    run("check", "--codebase=backend", code=1)
    # A configuration fault in one does not hide the report of the other one.
    (project / ".cdec/backend/rules.yaml").write_text("language: cobol\nsource: .\n", encoding="utf-8")
    assert "== frontend ==" in run("check", code=2)


def test_an_option_for_one_codebase_needs_its_name(project: Path):
    assert "--codebase" in run("check", "--source", "client/src", code=2)
    run("check", "--source", "client/src", "--codebase", "frontend")


def test_a_command_for_one_codebase_lists_the_names(project: Path):
    out = run("exceptions", "list", code=2)
    assert "backend" in out and "frontend" in out
    run("exceptions", "list", "--codebase", "frontend")
    assert "no codebase" in run("history", "--codebase", "nope", code=2)


def test_exceptions_and_locks_go_to_the_codebase(project: Path):
    key = next(iter(k for k in keys_of(
        json.loads(run("check", "--codebase", "backend", "--format", "json", code=1))
    ) if k.startswith("F-")))
    run("exceptions", "allow", key, "--reason", "old code", "--codebase", "backend")
    run("check", "-A", "locks")
    text = (project / ".cdec/backend/rules.yaml").read_text(encoding="utf-8")
    assert key in text and "orders.Order.title" in text
    assert "exceptions:" not in "".join(
        line for line in (project / ".cdec/frontend/rules.yaml").read_text(encoding="utf-8")
        .splitlines(keepends=True) if not line.startswith("#")
    )
    run("check")


def test_the_second_codebase_moves_a_flat_project(code: Path):
    """The layout with no project.yaml keeps its exceptions, locks and history."""
    from code_constraints.cli.scaffold import init_cdec_config

    cdec = code / ".cdec"
    init_cdec_config(cdec, "python", Path("server/src"), force=False)
    set_rules(cdec, PY_RULES)
    traces = "rules:\n  - id: t\n    type: trace-agreement\n    traces: [%s/traces]\n"
    write(cdec, {"drafts/x.yaml": "a: .cdec/y\n", "effects.yaml": "", "views/v.json": "{}"})
    run("check", "-A", "rules,locks")
    run("check")
    write(cdec, {"rules/slow.yaml": traces % ".cdec"})
    before = (cdec / "rules.yaml").read_text(encoding="utf-8")
    history = sorted(p.name for p in (cdec / "history").iterdir())

    add = ("codebase", "add", "frontend", "--lang", "typescript", "--source", "client/src")
    run(*add, code=1, input="n\n")
    assert (cdec / "rules.yaml").read_text(encoding="utf-8") == before

    run(*add, "--first", "backend", input="y\n")
    moved = cdec / "backend"
    assert (moved / "rules/slow.yaml").read_text(encoding="utf-8") == traces % ".cdec/backend"
    (moved / "rules/slow.yaml").unlink()  # a project has one layout of its rules
    assert (moved / "effects.yaml").is_file() and (moved / "views/v.json").is_file()
    assert sorted(p.name for p in cdec.iterdir()) == ["backend", "frontend", "project.yaml"]
    assert [c.name for c in codebases.listing(cdec)] == ["backend", "frontend"]
    after = (cdec / "backend" / "rules.yaml").read_text(encoding="utf-8")
    assert "\nreference: .cdec/backend/reference.xmi\n" in after
    assert after.replace(".cdec/backend/", ".cdec/") == before
    assert sorted(p.name for p in (cdec / "backend" / "history").iterdir()) == history
    run("check")


def test_init_keeps_a_flat_project(code: Path):
    from code_constraints.cli.scaffold import init_cdec_config

    init_cdec_config(code / ".cdec", "python", Path("server/src"), force=False)
    run("init", "--lang", "python", "--source", "server/src", code=1)
    run("init", "--lang", "python", "--source", "server/src", "--source", "server/jobs", "--force")
    assert not (code / ".cdec" / "project.yaml").exists()
    assert len(load_project_config(code / ".cdec").source.folders) == 2


def test_a_fault_leaves_the_project_as_it_was(project: Path, monkeypatch: pytest.MonkeyPatch):
    from code_constraints.cli import scaffold

    def fail(*a, **k):
        raise scaffold.ScaffoldError("the parse failed")

    before = (project / ".cdec/project.yaml").read_bytes()
    monkeypatch.setattr(scaffold, "_parse_project", fail)
    run("codebase", "add", "third", "--lang", "python", "--source", "server/misc", code=1)
    assert (project / ".cdec/project.yaml").read_bytes() == before
    assert not (project / ".cdec/third").exists()


@pytest.mark.parametrize("name", ["history", "Rules", "a/b", "..", "", "a b"])
def test_a_name_must_not_be_a_folder_of_cdec_or_a_path(project: Path, name: str):
    run("codebase", "add", name, "--lang", "python", "--source", "server/misc", code=1)


def test_a_listed_codebase_with_no_folder_is_a_fault(project: Path):
    write(project, {".cdec/project.yaml": "codebases: [backend, gone]\n"})
    assert "gone" in run("check", code=2)


def test_the_project_yaml_of_another_tool_changes_nothing(tmp_path: Path):
    write(tmp_path, {"project.yaml": "name: helm\n", ".cdec/rules.yaml": "language: python\nsource: src\n"})
    (tmp_path / "src").mkdir()
    assert codebases.project_root(tmp_path / ".cdec") == tmp_path


def test_a_folder_finds_its_codebase(project: Path):
    cdec = project / ".cdec"
    assert find_config_dir(project / "client/src") == cdec / "frontend"
    assert find_config_dir(project / "server/jobs/nightly") == cdec / "backend"
    assert find_config_dir(project / "server/misc") == cdec  # no codebase has it


def test_one_agent_hook_checks_every_codebase(project: Path):
    assert "agent hook: on" in run("agent-hook", "on")
    command = (project / ".claude/settings.local.json").read_text(encoding="utf-8")
    assert f'--config \\"{(project / ".cdec").as_posix()}\\"' in command
    # A plan lock of one codebase installs the same hook.
    from code_constraints import timeline

    timeline.set_hook(project / ".cdec" / "frontend", True)
    assert (project / ".claude/settings.local.json").read_text(encoding="utf-8") == command


def test_the_backend_of_one_codebase(project: Path):
    if "odin" not in backend.available():
        pytest.skip("no Odin binary for this platform")
    python = run("check", "--codebase", "frontend", "--format", "json")
    run("set", "--backend", "odin", "--codebase", "frontend")
    assert backend.configured(project / "client/src") == "odin"
    assert backend.configured(project / "server/src") == "python"
    assert backend.forwarded_argv(["check"]) is None
    assert backend.forwarded_argv(["check", "--codebase", "backend"]) is None
    argv = backend.forwarded_argv(["check", "--codebase", "frontend", "--format", "json"])
    assert argv == ["check", "--format", "json", "--config", str(Path(".cdec") / "frontend")]
    done = backend._run(argv)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == json.loads(python)


def test_mcp_uses_the_same_codebases_and_keys(project: Path):
    pytest.importorskip("mcp")
    from code_constraints.mcp.server import build_server

    server = build_server(project)

    def call(tool: str, **args):
        async def go():
            from mcp import Client

            async with Client(server) as client:
                return await client.call_tool(tool, args)

        return asyncio.run(go())

    cli = json.loads(run("check", "--format", "json", code=1))["codebases"]
    mcp = call("cdec_check").structured_content
    assert mcp["ok"] is False and list(mcp["codebases"]) == ["backend", "frontend"]
    assert keys_of(mcp["codebases"]["backend"]) == keys_of(cli["backend"])
    assert call("cdec_check", config_dir="frontend").structured_content["ok"] is True
    status = call("cdec_status").structured_content
    assert [c["name"] for c in status["codebases"]] == ["backend", "frontend"]
    refused = call("cdec_issues")
    assert refused.is_error and "backend, frontend" in refused.content[0].text


def test_ui_parse_opens_the_named_codebase(tmp_path, monkeypatch):
    write(tmp_path, {"a.py": "class A: ...\n"})
    opened: list[str | None] = []
    monkeypatch.setattr(
        "code_constraints.cli.__main__._run_server",
        lambda host, port, open_url=None: opened.append(open_url),
    )
    run("ui", "parse", str(tmp_path), "--lang", "python", "--codebase", "backend")
    run("ui", "parse", str(tmp_path), "--lang", "python")
    assert [("&codebase=backend" in (url or "")) for url in opened] == [True, False]
