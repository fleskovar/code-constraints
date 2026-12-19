"""Several codebases in the web app: the start page, the setup, the switch."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from code_constraints.web import app as web


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(web, "CACHE_ROOT", tmp_path / "cache")
    return TestClient(web.app, client=("127.0.0.1", 50000))


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "shop"
    for name, text in {
        "src/code/orders.py": "class Order: ...\n",
        "Editor/src/panel.py": "class Panel: ...\n",
        "Editor/misc/tool.py": "class Tool: ...\n",
        "web/store.ts": "export class Store { items: string[] = []; }\n",
        "web/tools/run.py": "class Run: ...\n",
    }.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    (root / "empty").mkdir()
    monkeypatch.chdir(root)
    return root


def add(client: TestClient, code: int = 200, **body) -> dict:
    r = client.post("/api/codebases", json=body)
    assert r.status_code == code, r.text
    return r.json()


def classes(client: TestClient, pid: str) -> set[str]:
    xmi = client.post(f"/api/projects/{pid}/parse").json()["id"]
    return {n["name"] for n in client.get(f"/api/xmi/{xmi}/model?diagram=class").json()["nodes"]}


def test_the_start_page_in_each_state(client: TestClient, root: Path) -> None:
    none = client.get("/api/start").json()
    assert none["configured"] is False and none["codebases"] == [] and Path(none["root"]) == root

    backend = add(client, name="backend", lang="python", sources=["src/code", "Editor/src"])
    assert Path(backend["path"]) == root and backend["codebase"] == "backend"
    assert classes(client, backend["id"]) == {"Order", "Panel"}  # no `misc`
    one = client.get("/api/start").json()
    assert [c["folders"] for c in one["codebases"]] == [["src/code", "Editor/src"]]

    frontend = add(client, name="frontend", lang="typescript", sources=["web"])
    assert frontend["id"] != backend["id"]
    assert classes(client, frontend["id"]) == {"Store"}
    two = client.get("/api/start", params={"path": str(root / "web")}).json()
    assert [(c["name"], c["lang"]) for c in two["codebases"]] == [
        ("backend", "python"), ("frontend", "typescript")
    ]
    # Opening one by what the start page says gives the project of the setup.
    row = two["codebases"][1]
    again = client.post("/api/projects", json={
        "path": row["path"], "lang": row["lang"], "codebase": row["name"]}).json()
    assert again["id"] == frontend["id"]
    # A path with no name: the language picks the codebase.
    again = client.post("/api/projects", json={"path": str(root), "lang": "python"}).json()
    assert again["id"] == backend["id"]
    unknown = {"path": str(root), "lang": "python", "codebase": "nope"}
    assert client.post("/api/projects", json=unknown).status_code == 404

    (root / ".cdec/project.yaml").write_text("codebases: [gone]\n", encoding="utf-8")
    fault = client.get("/api/start").json()
    assert fault["configured"] is True and "gone" in fault["error"]


def test_each_codebase_has_its_own_rules_and_command(client: TestClient, root: Path) -> None:
    backend = add(client, name="backend", lang="python", sources=["src/code"])["id"]
    frontend = add(client, name="frontend", lang="typescript", sources=["web"])["id"]
    rule = {"id": "fanout", "type": "max-class-fanout", "limit": 5}
    assert client.post(f"/api/projects/{backend}/rules", json={"entry": rule}).status_code == 200
    assert client.get(f"/api/projects/{backend}/journey").json()["rules"] == 1
    assert client.get(f"/api/projects/{frontend}/journey").json()["rules"] == 0
    run = client.post(f"/api/projects/{backend}/check", json={}).json()
    assert run["command"] == "cdec check --codebase backend"


def test_a_flat_project_gets_a_second_codebase(client: TestClient, root: Path) -> None:
    from code_constraints.cli.scaffold import init_cdec_config

    init_cdec_config(root / ".cdec", "python", Path("src/code"), force=False)
    flat = client.get("/api/start").json()["codebases"]
    assert [(c["name"], Path(c["path"])) for c in flat] == [("", root / "src" / "code")]
    body = {"name": "frontend", "lang": "typescript", "sources": ["web"]}
    add(client, 409, **body)  # its files move only when the request names it
    assert (root / ".cdec/rules.yaml").is_file()
    add(client, **body, first="backend")
    names = [c["name"] for c in client.get("/api/start").json()["codebases"]]
    assert names == ["backend", "frontend"]


def test_only_this_machine_adds_a_codebase(client: TestClient, root: Path) -> None:
    remote = TestClient(web.app, client=("10.0.0.9", 1))
    body = {"name": "x", "lang": "python", "sources": ["src/code"]}
    assert remote.post("/api/codebases", json=body).status_code == 403
    assert remote.get("/api/start").status_code == 403
    add(client, 409, name="../x", lang="python", sources=["src/code"])
    add(client, 400, name="x", lang="python", sources=["nope"])
    add(client, 400, name="x", lang="python", sources=[" "])
    assert not (root / ".cdec").exists()
