"""A model says what it is: a snapshot of the code, or a design, and where a
design starts from (`core/provenance.py`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Repo
from typer.testing import CliRunner

from code_constraints import journal
from code_constraints.cli.__main__ import app as cli
from code_constraints.core import provenance as pv
from code_constraints.core.editor_io import project_from_json, project_to_json
from code_constraints.core.model import ModelInfo, Project
from code_constraints.core.model_io import load_model, save_model
from code_constraints.web.app import app as web

FIXTURE = Path(__file__).parent / "fixtures" / "python_demo"


def _repo(tmp_path: Path) -> Path:
    """A git repository with one commit of a small Python package in `src/`."""
    repo = Repo.init(tmp_path, initial_branch="main")
    with repo.config_writer() as cfg:
        cfg.set_value("user", "name", "Test").set_value("user", "email", "test@example.invalid")
    src = tmp_path / "src" / "shop"
    src.mkdir(parents=True)
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "orders.py").write_text("class Order:\n    pass\n", encoding="utf-8")
    repo.index.add(["src/shop/__init__.py", "src/shop/orders.py"])
    repo.index.commit("start")
    return tmp_path


# ---------- the rules of a design ----------

def test_a_snapshot_becomes_a_design_that_starts_from_it() -> None:
    snap = ModelInfo(kind="snapshot", id="s1", commit="abc", notes={"x": "y"}, rationale="r")
    design = pv.as_design(snap, title="Split", rationale="why")
    assert (design.kind, design.title, design.rationale) == ("design", "Split", "why")
    assert design.id not in ("", "s1")
    # The starting point is a shallow copy: no reasons, no chain.
    assert design.based_on == ModelInfo(kind="snapshot", id="s1", commit="abc")


def test_a_design_stays_the_same_design() -> None:
    first = pv.as_design(None, base=ModelInfo(id="code"), title="A", rationale="because")
    again = pv.as_design(first, base=ModelInfo(id="other"))
    assert (again.id, again.title, again.rationale) == (first.id, "A", "because")
    assert again.based_on is not None and again.based_on.id == "code"
    # A given title replaces its own: `--title` is an explicit choice.
    assert pv.as_design(first, title="B").title == "B"


def test_a_revised_design_keeps_the_reasons_of_the_plan_it_revises() -> None:
    plan = pv.start_design(None, title="A")
    plan.notes["shop.Order"] = "splits the total"
    revised = pv.start_design(plan)
    assert revised.based_on is not None and revised.based_on.id == plan.id
    assert revised.notes == {"shop.Order": "splits the total"}
    assert "based on the design \"A\"" in pv.summary(revised)


# ---------- the two codecs ----------

def _sample() -> Project:
    info = pv.start_design(ModelInfo(id="s1", commit="c" * 40, branch="main", dirty=True))
    info.rationale = "line one\nline two"
    info.notes = {"shop.Order": "why <this> & that"}
    return Project(source_language="python", info=info)


@pytest.mark.parametrize("suffix", [".xmi", ".json"])
def test_the_info_round_trips(tmp_path: Path, suffix: str) -> None:
    model = _sample()
    save_model(model, tmp_path / f"m{suffix}")
    assert load_model(tmp_path / f"m{suffix}").info == model.info


def test_an_older_model_has_no_info_and_a_wrong_block_is_dropped(tmp_path: Path) -> None:
    save_model(Project(source_language="python"), tmp_path / "old.xmi")
    assert load_model(tmp_path / "old.xmi").info is None
    data = project_to_json(Project(source_language="python"))
    data["info"] = {"kind": "plan", "dirty": "yes", "notes": ["x"], "based_on": 3}
    info = project_from_json(data).info
    assert info == ModelInfo(kind="snapshot")


# ---------- the git state of a snapshot ----------

def test_a_snapshot_records_commit_branch_folder_and_changes(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    head = Repo(root).head.commit.hexsha
    clean = pv.snapshot_info(root / "src")
    assert (clean.commit, clean.branch, clean.source, clean.dirty) == (head, "main", "src", False)
    # A new file is in the parse and not in the commit.
    (root / "src" / "shop" / "billing.py").write_text("class Invoice: ...\n", encoding="utf-8")
    assert pv.snapshot_info(root / "src").dirty is True
    assert "uncommitted changes" in pv.summary(pv.snapshot_info(root / "src"))
    assert pv.snapshot_info(tmp_path.parent).commit == ""  # not in a repository


# ---------- the front ends ----------

def test_parse_design_reference_info_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _repo(tmp_path)
    monkeypatch.chdir(root)
    run = CliRunner()
    assert run.invoke(cli, ["init", "--source", "src", "--lang", "python"]).exit_code == 0

    assert run.invoke(cli, ["parse", "src", "--lang", "python", "--out", "now.json"]).exit_code == 0
    snap = load_model(root / "now.json").info
    assert snap is not None and snap.kind == "snapshot" and snap.source == "src"

    res = run.invoke(cli, ["design", "plan.json", "--from", "now.json", "--title", "Billing",
                           "-m", "orders must not price"])
    assert res.exit_code == 0, res.output
    plan_json = json.loads((root / "plan.json").read_text(encoding="utf-8"))
    assert plan_json["info"]["based_on"]["id"] == snap.id
    # An agent adds a class and writes why, then locks the plan.
    plan_json["packages"][0]["classes"].append(
        {"name": "Invoice", "qualified_name": "shop.Invoice"}
    )
    plan_json["info"]["notes"] = {"shop.Invoice": "billing leaves orders"}
    (root / "plan.json").write_text(json.dumps(plan_json), encoding="utf-8")
    assert run.invoke(cli, ["reference", "set", "plan.json"]).exit_code == 0

    ref = load_model(root / ".cdec" / "main" / "reference.xmi").info
    assert ref is not None and ref.id == plan_json["info"]["id"] and ref.kind == "design"
    assert ref.notes == {"shop.Invoice": "billing leaves orders"}
    goal = journal.entries(root / ".cdec" / "main")[-1]
    assert (goal.kind, goal.title, goal.note) == ("goal", "Billing", "orders must not price")

    out = run.invoke(cli, ["info", "reference", "--format", "json"])
    assert out.exit_code == 0, out.output
    shown = json.loads(out.output)
    assert shown["distance"] == {"to_build": 1, "unplanned": 0, "to_change": 0}
    assert shown["info"]["based_on"]["commit"] == Repo(root).head.commit.hexsha

    # A checkpoint is a snapshot, so the history alternates the two kinds.
    assert run.invoke(cli, ["history", "add", "After"]).exit_code == 0
    last = journal.entries(root / ".cdec" / "main")[-1]
    checkpoint = journal.load_model(root / ".cdec" / "main", last.id).info
    assert checkpoint is not None and checkpoint.kind == "snapshot"


def test_the_viewer_edits_a_design_and_shows_what_a_model_is() -> None:
    client = TestClient(web)
    pid = client.post("/api/projects", json={"path": str(FIXTURE), "lang": "python"}).json()["id"]
    xmi = client.post(f"/api/projects/{pid}/parse").json()["id"]
    listing = client.get(f"/api/xmi/{xmi}/diagrams").json()
    assert listing["info"]["kind"] == "snapshot" and listing["summary"].startswith("Snapshot")

    source = client.get(f"/api/xmi/{xmi}/source").content
    draft = client.post(
        "/api/edit/from-xmi?design=true", files={"file": ("m.xmi", source)}
    ).json()
    assert draft["info"]["kind"] == "design"
    assert draft["info"]["based_on"]["id"] == listing["info"]["id"]

    # A proposal is a design, and the class node carries the note.
    qname = draft["packages"][0]["classes"][0]["qualified_name"]
    draft["info"]["notes"] = {qname: "the reason"}
    pushed = client.post(f"/api/projects/{pid}/proposal?against=none", json=draft).json()
    graph = client.get(f"/api/xmi/{pushed['id']}/model").json()
    notes = {n["qualifiedName"]: n.get("note") for n in graph["nodes"]}
    assert notes[qname] == "the reason"
    assert client.get(f"/api/xmi/{pushed['id']}/diagrams").json()["info"]["id"] == draft["info"]["id"]
