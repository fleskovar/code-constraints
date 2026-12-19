"""A project with `.cdec/` at the root and the code in a sub-folder: every step
reads its own folder, and a proposal waits in `.cdec/proposals/` for a review."""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from code_constraints import proposals
from code_constraints.cli.__main__ import app as cli_app
from code_constraints.core.editor_io import project_to_json
from code_constraints.core.rulesdoc import set_setting
from code_constraints.lint.config import ConfigError, load_project_config
from code_constraints.python import parse_project
from code_constraints.web.app import app

RULES = """\
# The settings of the project.
language: python
source: src    # the code

rules: []
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """`.cdec/` at the root. `src/` and `src/app/` hold one class each, and
    `tools/` holds a class that no step reads."""
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "tools").mkdir()
    (tmp_path / "src" / "top.py").write_text("class Top:\n    pass\n", encoding="utf-8")
    (tmp_path / "src" / "app" / "core.py").write_text("class Core:\n    pass\n", encoding="utf-8")
    (tmp_path / "tools" / "tool.py").write_text("class Tool:\n    pass\n", encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, client=("127.0.0.1", 50000))


def _open(client: TestClient, path) -> str:
    return client.post("/api/projects", json={"path": str(path), "lang": "python"}).json()["id"]


def _classes(client: TestClient, xmi_id: str) -> set[str]:
    graph = client.get(f"/api/xmi/{xmi_id}/model?diagram=class").json()
    return {n["name"] for n in graph["nodes"]}


def _parsed(client: TestClient, pid: str) -> set[str]:
    return _classes(client, client.post(f"/api/projects/{pid}/parse").json()["id"])


def _target(repo, name="target.json", title="Split the core"):
    """The code of `src/` with one more class, as a model file."""
    data = project_to_json(parse_project(repo / "src"))
    data["info"] = {"kind": "design", "id": "d1", "title": title, "rationale": "Because."}
    data["packages"][0]["classes"].append(
        {"name": "Planned", "qualified_name": "Planned", "kind": "class"}
    )
    path = repo / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


# ---------- the folder of each step ----------


def test_a_step_reads_its_own_folder_and_the_others_read_source(repo) -> None:
    set_setting(repo / ".cdec" / "rules.yaml", "scopes", {"snapshots": "src/app"})
    cfg = load_project_config(repo / ".cdec")
    assert cfg.source_for("snapshots").root == repo / "src" / "app"
    assert cfg.source_for("check").root == repo / "src"


def test_an_unknown_step_is_an_error_and_not_a_silent_default(repo) -> None:
    set_setting(repo / ".cdec" / "rules.yaml", "scopes", {"snapshot": "src/app"})
    with pytest.raises(ConfigError, match="unknown step"):
        load_project_config(repo / ".cdec")


def test_a_setting_write_keeps_the_comments_of_the_file(repo) -> None:
    rules = repo / ".cdec" / "rules.yaml"
    set_setting(rules, "source", "src/app")
    set_setting(rules, "scopes", {"check": "src"})
    text = rules.read_text(encoding="utf-8")
    assert "# The settings of the project." in text
    assert "source: src/app    # the code" in text
    assert yaml.safe_load(text)["scopes"] == {"check": "src"}
    set_setting(rules, "scopes", None)
    assert "scopes" not in rules.read_text(encoding="utf-8")


def test_the_project_root_shows_the_source_folder_and_not_the_whole_repo(repo, client) -> None:
    assert _parsed(client, _open(client, repo)) == {"Top", "Core"}


def test_the_page_sets_the_folder_of_the_diagrams(repo, client) -> None:
    pid = _open(client, repo)
    status = client.put(
        f"/api/projects/{pid}/scope", json={"step": "diagrams", "folders": ["src/app"]}
    ).json()
    assert status["diagrams_folders"] == ["src/app"]
    assert {r["step"]: r["own"] for r in status["scopes"]}["diagrams"] is True
    assert _parsed(client, pid) == {"Core"}
    # No folder gives the step back to `source`.
    client.put(f"/api/projects/{pid}/scope", json={"step": "diagrams", "folders": []})
    assert _parsed(client, pid) == {"Top", "Core"}


def test_the_code_can_be_in_several_folders_and_outside_the_project(
    repo, client, tmp_path_factory
) -> None:
    other = tmp_path_factory.mktemp("other")
    (other / "shared.py").write_text("class Shared: ...\n", encoding="utf-8")
    pid = _open(client, repo)
    r = client.put(
        f"/api/projects/{pid}/scope", json={"step": "source", "folders": ["src/app", str(other)]}
    )
    assert r.status_code == 200, r.text
    folders = r.json()["scopes"][0]["folders"]
    assert folders[0] == "src/app" and folders[1].startswith("..")
    assert yaml.safe_load((repo / ".cdec/rules.yaml").read_text(encoding="utf-8"))["source"] == folders
    assert _parsed(client, pid) == {"Core", "Shared"}
    gone = client.put(f"/api/projects/{pid}/scope", json={"step": "source", "folders": ["nope"]})
    assert gone.status_code == 400


def test_a_folder_opened_inside_the_tree_stays_the_choice_of_the_user(repo, client) -> None:
    set_setting(repo / ".cdec" / "rules.yaml", "scopes", {"diagrams": "src"})
    assert _parsed(client, _open(client, repo / "src" / "app")) == {"Core"}


def test_the_snapshot_reads_the_folder_of_the_snapshots(repo) -> None:
    set_setting(repo / ".cdec" / "rules.yaml", "scopes", {"snapshots": "src/app"})
    result = CliRunner().invoke(cli_app, ["check", "-A", "reference"])
    assert result.exit_code == 0, result.output
    from code_constraints.core.xmi_reader import read_project

    names = {c.name for c in read_project(repo / ".cdec" / "reference.xmi").iter_classes()}
    assert names == {"Core"}


def test_setup_records_the_chosen_source_folder(tmp_path, client, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "a.py").write_text("class A:\n    pass\n", encoding="utf-8")
    (tmp_path / "other.py").write_text("class Other:\n    pass\n", encoding="utf-8")
    pid = client.post("/api/codebases", json={"lang": "python", "sources": ["lib"]}).json()["id"]
    status = client.get(f"/api/projects/{pid}/journey").json()
    assert status["scopes"][0] == {"step": "source", "folders": ["lib"], "own": True}
    assert _parsed(client, pid) == {"A"}


# ---------- a proposal waits for a review ----------


def test_propose_with_no_viewer_returns_and_leaves_the_proposal(repo, client) -> None:
    model = _target(repo)
    result = CliRunner().invoke(
        cli_app, ["propose", str(model), "--no-browser", "--port", "8799", "--focus", "Planned"]
    )
    assert result.exit_code == 0, result.output
    assert (repo / ".cdec" / "proposals" / "target.json").is_file()

    # The viewer starts later, and the project shows what waits.
    pid = _open(client, repo)
    assert [p["ref"] for p in client.get(f"/api/projects/{pid}/proposals").json()] == [
        "proposal:target.json"
    ]
    choice = next(
        m for m in client.get(f"/api/projects/{pid}/models").json() if m["kind"] == "proposal"
    )
    assert choice["label"] == "Split the core"
    assert choice["pending"] and choice["against"] == "code" and choice["focus"] == ["Planned"]


def test_a_proposal_is_compared_with_the_code_of_its_own_folder(repo, client) -> None:
    set_setting(
        repo / ".cdec" / "rules.yaml", "scopes", {"diagrams": "src/app", "proposals": "src"}
    )
    model = _target(repo)
    proposals.save(repo / ".cdec", model, parse_project(repo / "src"))
    # The saved model has the classes of `src`, so only a parse of `src` matches.
    pid = _open(client, repo)
    xmi = client.post(
        f"/api/projects/{pid}/models/show",
        json={"show": "proposal:target.json", "against": "code"},
    ).json()["id"]
    statuses = {
        n["name"]: n["status"]
        for n in client.get(f"/api/xmi/{xmi}/model?diagram=class").json()["nodes"]
    }
    assert statuses["Core"] == "unchanged"


def test_a_file_that_an_agent_writes_into_the_folder_waits_too(repo, client) -> None:
    folder = repo / ".cdec" / "proposals"
    folder.mkdir()
    _target(repo, "by-hand.json").replace(folder / "by-hand.json")
    pid = _open(client, repo)
    assert client.get(f"/api/projects/{pid}/proposals").json()[0]["ref"] == "proposal:by-hand.json"


def test_accepting_a_proposal_makes_it_the_goal_and_ends_the_wait(repo, client) -> None:
    CliRunner().invoke(cli_app, ["check", "-A", "reference"])
    model = _target(repo)
    proposals.save(repo / ".cdec", model, parse_project(repo / "src"))
    pid = _open(client, repo)
    r = client.post(
        f"/api/projects/{pid}/proposals/target.json/review",
        json={"decision": "accepted", "title": "Split it", "note": "Agreed."},
    )
    assert r.status_code == 204, r.text
    assert client.get(f"/api/projects/{pid}/proposals").json() == []
    assert (repo / ".cdec" / "proposals" / "reviewed" / "target.json").is_file()
    status = client.get(f"/api/projects/{pid}/journey").json()
    assert status["goal"]["title"] == "Split it"
    reviewed = next(
        m
        for m in client.get(f"/api/projects/{pid}/models").json()
        if m["ref"] == "proposal:reviewed/target.json"
    )
    assert reviewed["decision"] == "accepted" and not reviewed["pending"]


def test_dismissing_keeps_the_file_and_leaves_the_reference_alone(repo, client) -> None:
    proposals.save(repo / ".cdec", _target(repo), parse_project(repo / "src"))
    pid = _open(client, repo)
    client.post(f"/api/projects/{pid}/proposals/target.json/review", json={"decision": "dismissed"})
    assert not (repo / ".cdec" / "reference.xmi").exists()
    assert proposals.find(repo / ".cdec", "reviewed/target.json").decision == "dismissed"


def test_reference_set_on_the_command_line_ends_the_wait(repo) -> None:
    model = _target(repo)
    proposals.save(repo / ".cdec", model, parse_project(repo / "src"))
    result = CliRunner().invoke(cli_app, ["reference", "set", str(model)])
    assert result.exit_code == 0, result.output
    assert proposals.listing(repo / ".cdec") == []


def test_a_request_cannot_name_a_path_as_a_model(repo, client) -> None:
    (repo / "secret.json").write_text('{"packages": []}', encoding="utf-8")
    pid = _open(client, repo)
    for ref in ("proposal:../../secret.json", "file:../secret.json"):
        r = client.post(f"/api/projects/{pid}/models/show", json={"show": ref})
        assert r.status_code == 404, ref


def test_a_repository_with_no_commit_does_not_break_the_project_page(repo, client) -> None:
    from git import Repo

    Repo.init(repo)
    pid = _open(client, repo)
    assert client.get(f"/api/projects/{pid}/models").status_code == 200
    info = client.get(f"/api/projects/{pid}/git-info").json()
    assert info["is_git"] is True and info["head_sha"] is None


def test_other_model_files_in_the_config_folder_are_listed(repo, client) -> None:
    (repo / ".cdec" / "views").mkdir()
    (repo / ".cdec" / "views" / "v.json").write_text('{"packages": []}', encoding="utf-8")
    (repo / ".cdec" / "notes.json").write_text('{"title": "not a model"}', encoding="utf-8")
    _target(repo, "kept.json").replace(repo / ".cdec" / "kept.json")
    pid = _open(client, repo)
    files = [m["ref"] for m in client.get(f"/api/projects/{pid}/models").json() if m["kind"] == "file"]
    assert files == ["file:kept.json"]
    shown = client.post(f"/api/projects/{pid}/models/show", json={"show": "file:kept.json"}).json()
    assert "Planned" in _classes(client, shown["id"])


# ---------- the direction of a comparison ----------


def _roles(client: TestClient, pid: str) -> dict[str, str]:
    return {m["ref"]: m["role"] for m in client.get(f"/api/projects/{pid}/models").json()}


def test_a_snapshot_reference_is_the_old_side_and_a_goal_is_the_new_side(repo, client) -> None:
    runner = CliRunner()
    assert runner.invoke(cli_app, ["check", "-A", "reference"]).exit_code == 0
    pid = _open(client, repo)
    assert _roles(client, pid)["reference"] == "snapshot"
    model = _target(repo)
    assert runner.invoke(cli_app, ["reference", "set", str(model)]).exit_code == 0
    assert _roles(client, pid)["reference"] == "target"


@pytest.mark.parametrize("goal, expected", [(False, "added"), (True, "removed")])
def test_reference_show_colours_follow_the_time(repo, monkeypatch, goal, expected) -> None:
    """`New` is in the code and not in a snapshot: it was added. A goal that
    does not have it is ahead of the code: the goal removes it."""
    from code_constraints.cli import __main__ as cli
    from code_constraints.core.xmi_reader import read_project
    from code_constraints.web.app import _xmi_path

    runner = CliRunner()
    if goal:
        assert runner.invoke(cli_app, ["reference", "set", str(_target(repo))]).exit_code == 0
    else:
        assert runner.invoke(cli_app, ["check", "-A", "reference"]).exit_code == 0
    (repo / "src" / "new.py").write_text("class New:\n    pass\n", encoding="utf-8")
    opened: list[str] = []
    monkeypatch.setattr(cli, "_run_server", lambda *a, **k: opened.append(k["open_url"]))
    assert runner.invoke(cli_app, ["reference", "show"]).exit_code == 0
    xmi = opened[0].split("xmi=")[1].split("&")[0]
    status = {c.name: c.status.value for c in read_project(_xmi_path(xmi)).iter_classes()}
    assert status["New"] == expected


def test_the_change_list_of_a_proposal_marks_its_new_class_as_added(repo, client) -> None:
    from code_constraints.core.model_io import load_model

    model = _target(repo)
    proposals.save(repo / ".cdec", model, load_model(model))
    pid = _open(client, repo)
    xmi = client.post(
        f"/api/projects/{pid}/models/show",
        json={"show": "proposal:target.json", "against": "code"},
    ).json()["id"]
    changes = {c["classQname"]: c["kind"] for c in client.get(f"/api/xmi/{xmi}/changes").json()}
    assert changes == {"Planned": "added"}
