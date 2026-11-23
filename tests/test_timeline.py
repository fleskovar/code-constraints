"""The Timeline: the snapshots on the main line from the epoch, the plans that
start from one snapshot and end in another, and the plan lock that the Stop hook
of a coding agent enforces through `cdec check`."""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from code_constraints import agent_hook, proposals, snapshots
from code_constraints.cli.__main__ import app as cli_app
from code_constraints.core.editor_io import project_to_json
from code_constraints.core.model_io import load_model
from code_constraints.python import parse_project
from code_constraints.web.app import LOCK_RULE_ID, app

RULES = """\
# The settings of the project.
language: python
source: src

rules: []
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "top.py").write_text("class Top:\n    pass\n", encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(RULES, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, client=("127.0.0.1", 50000))


def _open(client: TestClient, path) -> str:
    return client.post("/api/projects", json={"path": str(path), "lang": "python"}).json()["id"]


def _plan(repo, name="plan.json") -> str:
    """A plan: the code of today with one more class, `Planned`."""
    data = project_to_json(parse_project(repo / "src"))
    data["info"] = {"kind": "design", "id": "d1", "title": "Add Planned", "rationale": "Because."}
    data["packages"][0]["classes"].append({"name": "Planned", "qualified_name": "Planned", "kind": "class"})
    path = repo / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return proposals.save(repo / ".cdec", path, load_model(path)).name


def _rule_ids(repo) -> list[str]:
    doc = yaml.safe_load((repo / ".cdec" / "rules.yaml").read_text(encoding="utf-8"))
    return [r["id"] for r in doc.get("rules") or []]


# ---------- the library ----------


def test_a_second_push_keeps_the_plan_fields(repo) -> None:
    name = _plan(repo)
    proposals.set_plan(repo / ".cdec", name, base="S1", locked=True)
    _plan(repo)  # the agent pushes the plan again
    item = proposals.find(repo / ".cdec", name)
    assert (item.base, item.locked) == ("S1", True)
    proposals.set_plan(repo / ".cdec", name, base="")
    assert proposals.find(repo / ".cdec", name).base == ""
    with pytest.raises(ValueError):
        proposals.set_plan(repo / ".cdec", name, decision="accepted")


def test_the_newest_snapshot_is_the_code_until_git_has_a_new_commit(repo, client) -> None:
    from git import Actor, Repo

    from code_constraints import timeline

    git, who = Repo.init(repo), Actor("t", "t@example.com")
    git.index.add(["src/top.py"])
    git.index.commit("one", author=who, committer=who)
    assert not timeline.state(repo / ".cdec").new_commit  # no snapshot yet
    snapshots.take(repo / ".cdec", parse_project(repo / "src"))
    assert not timeline.state(repo / ".cdec").new_commit
    git.index.commit("two", author=who, committer=who)
    state = timeline.state(repo / ".cdec")
    assert state.new_commit and state.head == git.head.commit.hexsha
    body = client.get(f"/api/projects/{_open(client, repo)}/timeline").json()
    assert (body["new_commit"], body["head"]) == (True, state.head)
    assert "git has a new commit" in CliRunner().invoke(cli_app, ["timeline"]).output


def test_a_snapshot_records_the_rules_and_the_locks(repo) -> None:
    from code_constraints import timeline
    from code_constraints.core.rulesdoc import append_rule, write_sections

    cfg, model = repo / ".cdec", parse_project(repo / "src")
    first, _ = snapshots.take(cfg, model)
    assert (first.rules, first.locks) == ([], {})
    append_rule(cfg / "rules.yaml", {"id": "no-new", "type": "no-new-classes", "severity": "warning"})
    assert timeline.state(cfg).new_rules
    # The same code with another rule is a new step.
    second, created = snapshots.take(cfg, model)
    assert created and second.rules == [{"id": "no-new", "type": "no-new-classes", "severity": "warning"}]
    assert not timeline.state(cfg).new_rules
    write_sections(cfg / "rules.yaml", {"locks": [{"target": "Top", "digest": "abc", "algo": "py-ast/1"}]})
    third, created = snapshots.take(cfg, model)
    assert created and third.locks == {"Top": "abc"}
    assert snapshots.take(cfg, model) == (third, False)


def test_one_snapshot_at_most_is_the_epoch(repo) -> None:
    cfg = repo / ".cdec"
    first, _ = snapshots.take(cfg, parse_project(repo / "src"))
    (repo / "src" / "more.py").write_text("class More:\n    pass\n", encoding="utf-8")
    second, _ = snapshots.take(cfg, parse_project(repo / "src"))
    snapshots.set_epoch(cfg, first.id)
    snapshots.set_epoch(cfg, second.id)
    assert {s.id: s.epoch for s in snapshots.listing(cfg)} == {first.id: False, second.id: True}
    snapshots.set_epoch(cfg, "")
    assert not any(s.epoch for s in snapshots.listing(cfg))
    with pytest.raises(KeyError):
        snapshots.set_epoch(cfg, "nope")


def test_the_hook_keeps_the_other_settings_and_removes_only_itself(tmp_path) -> None:
    path = agent_hook.settings_path(tmp_path)
    path.parent.mkdir()
    other = {"hooks": [{"type": "command", "command": "echo mine"}]}
    path.write_text(json.dumps({"model": "x", "hooks": {"Stop": [other]}}), encoding="utf-8")

    agent_hook.install(tmp_path, tmp_path / ".cdec")
    agent_hook.install(tmp_path, tmp_path / ".cdec")  # a second install replaces the first
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["model"] == "x" and len(data["hooks"]["Stop"]) == 2
    assert agent_hook.installed(tmp_path)

    assert agent_hook.remove(tmp_path) and not agent_hook.remove(tmp_path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"model": "x", "hooks": {"Stop": [other]}}


def test_the_hook_refuses_a_settings_file_that_is_not_json(tmp_path) -> None:
    path = agent_hook.settings_path(tmp_path)
    path.parent.mkdir()
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(ValueError):
        agent_hook.install(tmp_path, tmp_path / ".cdec")
    assert path.read_text(encoding="utf-8") == "{ not json"


def test_the_hook_holds_the_agent_until_it_stops_making_progress(tmp_path) -> None:
    state = tmp_path / "state.json"
    first = {"session_id": "s", "stop_hook_active": False}
    again = {"session_id": "s", "stop_hook_active": True}

    code, text = agent_hook.decide(True, "report A", first, state)
    assert code == 2 and text.startswith("report A")
    # The agent changed something, and the report changed: hold it again.
    assert agent_hook.decide(True, "report B", again, state)[0] == 2
    # One more attempt and the same report: the agent must ask the user.
    assert agent_hook.decide(True, "report B", again, state) == (0, "")
    # A pass lets the agent stop and forgets the session.
    assert agent_hook.decide(False, "", again, state) == (0, "")
    assert json.loads(state.read_text(encoding="utf-8")) == {}


def test_a_new_plan_gets_a_free_name_and_an_edit_keeps_the_sidecar(repo) -> None:
    cfg = repo / ".cdec"
    model = parse_project(repo / "src")
    one = proposals.write_plan(cfg, model, title="Split it", base="S1")
    two = proposals.write_plan(cfg, parse_project(repo / "src"), title="Split it")
    assert (one.name, two.name) == ("Split-it.json", "Split-it-2.json")
    assert one.base == "S1" and not one.reviewed
    proposals.set_plan(cfg, one.name, locked=True)
    edited = proposals.write_plan(cfg, parse_project(repo / "src"), name=one.name, title="Renamed")
    assert (edited.name, edited.base, edited.locked) == (one.name, "S1", True)
    assert load_model(edited.path).info.title == "Renamed"
    assert proposals.delete(cfg, two.name).name == two.name
    assert proposals.find(cfg, two.name) is None


def test_a_snapshot_of_an_older_state_is_a_new_step(repo) -> None:
    """The code went back: the line shows the return, not nothing."""
    cfg = repo / ".cdec"
    first, _ = snapshots.take(cfg, parse_project(repo / "src"))
    (repo / "src" / "more.py").write_text("class More:\n    pass\n", encoding="utf-8")
    snapshots.take(cfg, parse_project(repo / "src"))
    (repo / "src" / "more.py").unlink()
    back, created = snapshots.take(cfg, parse_project(repo / "src"))
    assert created and back.fingerprint == first.fingerprint and back.id != first.id
    assert not snapshots.take(cfg, parse_project(repo / "src"))[1]


# ---------- the web app ----------


def test_the_timeline_lists_snapshots_oldest_first_and_plans_with_their_fields(repo, client) -> None:
    pid = _open(client, repo)
    first = client.post(f"/api/projects/{pid}/snapshots", json={"name": "One"}).json()["snapshot"]
    (repo / "src" / "more.py").write_text("class More:\n    pass\n", encoding="utf-8")
    second = client.post(f"/api/projects/{pid}/snapshots", json={"name": "Two"}).json()["snapshot"]
    name = _plan(repo)

    tl = client.get(f"/api/projects/{pid}/timeline").json()
    # Oldest first. Two snapshots of one second have no order of their own.
    created = [s["created"] for s in tl["snapshots"]]
    assert created == sorted(created) and {s["name"] for s in tl["snapshots"]} == {"One", "Two"}
    assert [(p["name"], p["label"], p["pending"]) for p in tl["plans"]] == [(name, "Add Planned", True)]
    assert tl["configured"] and tl["rules_editable"] and not tl["hook"]

    tl = client.put(f"/api/projects/{pid}/timeline/epoch", json={"snapshot": second["id"]}).json()
    assert {s["id"]: s["epoch"] for s in tl["snapshots"]} == {first["id"]: False, second["id"]: True}
    tl = client.patch(f"/api/projects/{pid}/plan", json={"name": name, "base": first["id"]}).json()
    assert tl["plans"][0]["base"] == first["id"]
    assert client.patch(f"/api/projects/{pid}/plan", json={"name": name, "base": "nope"}).status_code == 404
    assert client.patch(f"/api/projects/{pid}/plan", json={"name": "nope.json"}).status_code == 404


def test_a_locked_plan_fails_the_check_until_the_code_reaches_it(repo, client) -> None:
    pid = _open(client, repo)
    client.post(f"/api/projects/{pid}/snapshots", json={"name": "Before"})
    name = _plan(repo)

    tl = client.post(f"/api/projects/{pid}/plan/lock", json={"name": name}).json()
    plan = tl["plans"][0]
    # The waiting plan is accepted: it is the goal now.
    assert plan["name"] == f"reviewed/{name}" and plan["locked"] and plan["decision"] == "accepted"
    assert LOCK_RULE_ID in _rule_ids(repo)
    assert tl["hook"] and agent_hook.installed(repo)
    assert client.get(f"/api/projects/{pid}/journey").json()["goal"]["title"] == "Locked plan: Add Planned"

    result = CliRunner().invoke(cli_app, ["check"])
    assert result.exit_code == 1 and "Planned" in result.output, result.output

    # The code reaches the plan. The next snapshot is where the plan ends.
    (repo / "src" / "top.py").write_text("class Top:\n    pass\n\nclass Planned:\n    pass\n", encoding="utf-8")
    assert CliRunner().invoke(cli_app, ["check"]).exit_code == 0
    taken = client.post(f"/api/projects/{pid}/snapshots", json={"name": "After"}).json()
    assert taken["converged"] == f"reviewed/{name}"
    plan = client.get(f"/api/projects/{pid}/timeline").json()["plans"][0]
    assert not plan["locked"] and plan["merged"] == taken["snapshot"]["id"]
    assert LOCK_RULE_ID not in _rule_ids(repo)
    # The snapshot records the rules after the lock went, so no rule change waits.
    assert LOCK_RULE_ID not in [r["id"] for r in taken["snapshot"]["rules"]]
    assert not client.get(f"/api/projects/{pid}/timeline").json()["new_rules"]
    # The hook stays: it is the gate of every rule.
    assert agent_hook.installed(repo)


def test_unlock_removes_the_rule_and_the_switch_removes_the_hook(repo, client) -> None:
    pid = _open(client, repo)
    name = _plan(repo)
    tl = client.post(f"/api/projects/{pid}/plan/lock", json={"name": name, "hook": False}).json()
    assert not tl["hook"]
    tl = client.post(f"/api/projects/{pid}/plan/unlock", json={"name": f"reviewed/{name}"}).json()
    assert not tl["plans"][0]["locked"] and LOCK_RULE_ID not in _rule_ids(repo)

    assert client.put(f"/api/projects/{pid}/agent-hook", json={"on": True}).json()["hook"]
    assert not client.put(f"/api/projects/{pid}/agent-hook", json={"on": False}).json()["hook"]


def test_locking_a_second_plan_unlocks_the_first(repo, client) -> None:
    pid = _open(client, repo)
    one, two = _plan(repo, "one.json"), _plan(repo, "two.json")
    client.post(f"/api/projects/{pid}/plan/lock", json={"name": one, "hook": False})
    tl = client.post(f"/api/projects/{pid}/plan/lock", json={"name": two, "hook": False}).json()
    assert {p["name"]: p["locked"] for p in tl["plans"]} == {f"reviewed/{one}": False, f"reviewed/{two}": True}


def test_a_lock_needs_this_machine(repo) -> None:
    remote = TestClient(app, client=("203.0.113.9", 50000))
    pid = _open(remote, repo)
    name = _plan(repo)
    assert remote.post(f"/api/projects/{pid}/plan/lock", json={"name": name}).status_code == 403
    assert remote.put(f"/api/projects/{pid}/agent-hook", json={"on": True}).status_code == 403


def test_the_hook_command_runs_the_check_and_holds_the_agent(repo, client, monkeypatch, capsys) -> None:
    pid = _open(client, repo)
    client.post(f"/api/projects/{pid}/plan/lock", json={"name": _plan(repo), "hook": False})
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO('{"session_id": "s"}'))
    assert agent_hook.main(["--config", str(repo / ".cdec")]) == 2
    assert "Planned" in capsys.readouterr().err


def _snap(client, pid, name: str) -> dict:
    return client.post(f"/api/projects/{pid}/snapshots", json={"name": name}).json()["snapshot"]


def test_the_editor_saves_renames_and_deletes_a_plan(repo, client) -> None:
    pid = _open(client, repo)
    base = _snap(client, pid, "Base")
    draft = project_to_json(parse_project(repo / "src"))
    saved = client.post(f"/api/projects/{pid}/plans", json={"title": "Grow", "base": base["id"], "model": draft})
    name = saved.json()["name"]
    plan = client.get(f"/api/projects/{pid}/timeline").json()["plans"][0]
    assert (plan["name"], plan["label"], plan["base"]) == (name, "Grow", base["id"])

    tl = client.patch(f"/api/projects/{pid}/plan", json={"name": name, "title": "Grow more"}).json()
    assert tl["plans"][0]["label"] == "Grow more"
    assert client.patch(f"/api/projects/{pid}/plan", json={"name": name, "title": " "}).status_code == 400
    assert client.post(f"/api/projects/{pid}/plans", json={"name": "nope.json", "model": draft}).status_code == 404
    assert client.post(f"/api/projects/{pid}/plans", json={"base": "nope", "model": draft}).status_code == 404

    # A save of an edit is a revision: a new plan with the same start. The
    # waiting plan that it revises is filed as `revised`.
    rev = client.post(f"/api/projects/{pid}/plans", json={"name": name, "title": "Grow more", "model": draft}).json()["name"]
    plans = {p["name"]: p for p in client.get(f"/api/projects/{pid}/timeline").json()["plans"]}
    assert (plans[rev]["parent"], plans[rev]["base"]) == (f"reviewed/{name}", base["id"])
    assert plans[f"reviewed/{name}"]["decision"] == "revised"

    # The revision of a locked plan takes the lock, and the goal moves with it.
    locked = client.post(f"/api/projects/{pid}/plan/lock", json={"name": rev, "hook": False}).json()
    rev = next(p["name"] for p in locked["plans"] if p["locked"])
    draft["packages"][0]["classes"].append({"name": "Later", "qualified_name": "Later", "kind": "class"})
    last = client.post(f"/api/projects/{pid}/plans", json={"name": rev, "model": draft}).json()["name"]
    reference = load_model(repo / ".cdec" / "reference.xmi")
    assert "Later" in {c.qualified_name for c in reference.iter_classes()}
    plans = {p["name"]: p for p in client.get(f"/api/projects/{pid}/timeline").json()["plans"]}
    assert plans[last]["locked"] and plans[last]["parent"] == rev and not plans[rev]["locked"]

    # Delete the locked plan: its lock goes, the goal stays.
    for gone in (f"reviewed/{name}", rev):
        client.delete(f"/api/projects/{pid}/plan", params={"name": gone})
    tl = client.delete(f"/api/projects/{pid}/plan", params={"name": last}).json()
    assert tl["plans"] == [] and LOCK_RULE_ID not in _rule_ids(repo)
    assert (repo / ".cdec" / "reference.xmi").is_file()
    assert client.delete(f"/api/projects/{pid}/plan", params={"name": name}).status_code == 404


def test_a_rollback_drops_the_later_snapshots_and_the_plan_ends_in_them(repo, client) -> None:
    pid = _open(client, repo)
    first = _snap(client, pid, "One")
    (repo / "src" / "more.py").write_text("class More:\n    pass\n", encoding="utf-8")
    second = _snap(client, pid, "Two")
    name = _plan(repo)
    client.patch(f"/api/projects/{pid}/plan", json={"name": name, "base": first["id"], "merged": second["id"]})

    tl = client.post(f"/api/projects/{pid}/timeline/rollback", json={"snapshot": first["id"], "reference": True}).json()
    assert [s["id"] for s in tl["snapshots"]] == [first["id"]]
    assert (tl["plans"][0]["base"], tl["plans"][0]["merged"]) == (first["id"], "")
    reference = load_model(repo / ".cdec" / "reference.xmi")
    assert "More" not in {c.qualified_name for c in reference.iter_classes()}
    assert client.post(f"/api/projects/{pid}/timeline/rollback", json={"snapshot": "nope"}).status_code == 404


def test_a_restart_clears_the_timeline_and_starts_at_the_code(repo, client) -> None:
    pid = _open(client, repo)
    _snap(client, pid, "Old")
    name = _plan(repo)
    client.post(f"/api/projects/{pid}/plan/lock", json={"name": name, "hook": False})
    assert client.get(f"/api/projects/{pid}/history").json()

    (repo / "src" / "more.py").write_text("class More:\n    pass\n", encoding="utf-8")
    tl = client.post(f"/api/projects/{pid}/timeline/restart", json={"plans": True, "log": True}).json()
    assert len(tl["snapshots"]) == 1 and tl["snapshots"][0]["name"] != "Old"
    assert tl["plans"] == [] and LOCK_RULE_ID not in _rule_ids(repo)
    assert [e["kind"] for e in client.get(f"/api/projects/{pid}/history").json()] == ["start"]

    # Keep the plans: only the snapshots go.
    _plan(repo, "kept.json")
    tl = client.post(f"/api/projects/{pid}/timeline/restart", json={"plans": False}).json()
    assert [p["name"] for p in tl["plans"]] == ["kept.json"]


def test_the_edits_of_the_timeline_need_this_machine(repo) -> None:
    remote = TestClient(app, client=("203.0.113.9", 50000))
    pid = _open(remote, repo)
    assert remote.post(f"/api/projects/{pid}/timeline/restart", json={}).status_code == 403
    assert remote.post(f"/api/projects/{pid}/timeline/rollback", json={"snapshot": "x"}).status_code == 403
    assert remote.post(f"/api/projects/{pid}/plans", json={"model": {}}).status_code == 403
    assert remote.delete(f"/api/projects/{pid}/plan", params={"name": "x"}).status_code == 403


# ---------- the CLI: the same edits, for an agent in a terminal ----------


def test_the_cli_takes_snapshots_locks_a_plan_and_ends_it(repo) -> None:
    def run(*args: str):
        return CliRunner().invoke(cli_app, list(args))

    def state() -> dict:
        return json.loads(run("timeline", "--format", "json").output)

    assert run("snapshot", "take", "Before").exit_code == 0
    assert "nothing written" in run("snapshot", "take").output
    before = state()["snapshots"][0]["id"]
    assert run("design", "from-snap.json", "--from", f"snapshot:{before}").exit_code == 0

    name = _plan(repo)
    locked = run("plan", "lock", name, "--no-hook")
    assert locked.exit_code == 0, locked.output
    assert state()["plans"][0]["locked"] and LOCK_RULE_ID in _rule_ids(repo)
    assert run("check").exit_code == 1

    (repo / "src" / "top.py").write_text("class Top:\n    pass\n\nclass Planned:\n    pass\n", encoding="utf-8")
    taken = run("snapshot", "take", "After")
    assert "reached the locked plan" in taken.output, taken.output
    plan = state()["plans"][0]
    assert not plan["locked"] and plan["merged"] and LOCK_RULE_ID not in _rule_ids(repo)

    # Back to the first snapshot: the end of the plan goes with the later one.
    assert run("timeline", "rollback", before).exit_code == 0
    assert [s["id"] for s in state()["snapshots"]] == [before]
    assert state()["plans"][0]["merged"] == ""

    unknown = run("snapshot", "delete", "nope")
    assert unknown.exit_code == 2 and "unknown snapshot: nope" in unknown.output
    assert run("agent-hook", "on").exit_code == 0 and agent_hook.installed(repo)
    assert run("agent-hook", "off").exit_code == 0 and not agent_hook.installed(repo)
