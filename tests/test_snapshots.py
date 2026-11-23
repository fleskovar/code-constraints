"""The snapshot collection: one snapshot per fingerprint, renamed and deleted
through the web app, and shown like every other model."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from code_constraints import snapshots
from code_constraints.python import parse_project
from code_constraints.web.app import app


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "shop.py").write_text("class Order:\n    total: int = 0\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_fingerprint_ignores_locations_and_provenance(repo):
    before = snapshots.fingerprint(parse_project(repo))
    (repo / "shop.py").write_text("\n\nclass Order:\n    total: int = 0\n", encoding="utf-8")
    assert snapshots.fingerprint(parse_project(repo)) == before
    (repo / "shop.py").write_text("class Order:\n    total: float = 0\n", encoding="utf-8")
    assert snapshots.fingerprint(parse_project(repo)) != before


def test_collection_through_the_web_app(repo):
    client = TestClient(app, client=("127.0.0.1", 50000))
    pid = client.post("/api/projects", json={"path": str(repo), "lang": "python"}).json()["id"]
    base = f"/api/projects/{pid}/snapshots"

    first = client.post(base, json={"name": "Before"}).json()
    assert first["created"] and first["snapshot"]["name"] == "Before"
    # The same code: no second snapshot.
    again = client.post(base, json={}).json()
    assert not again["created"] and again["snapshot"]["id"] == first["snapshot"]["id"]

    (repo / "shop.py").write_text("class Order:\n    pass\n\nclass Cart:\n    pass\n", encoding="utf-8")
    second = client.post(base, json={}).json()["snapshot"]
    assert second["classes"] == 2
    assert [s["id"] for s in client.get(base).json()] == [second["id"], first["snapshot"]["id"]]

    # A snapshot is a model reference.
    refs = {m["ref"] for m in client.get(f"/api/projects/{pid}/models").json()}
    assert f"snapshot:{second['id']}" in refs
    shown = client.post(
        f"/api/projects/{pid}/models/show",
        json={"show": f"snapshot:{second['id']}", "against": f"snapshot:{first['snapshot']['id']}"},
    )
    assert shown.status_code == 200

    assert client.patch(f"{base}/{second['id']}", json={"name": "After"}).json()["name"] == "After"
    assert client.patch(f"{base}/{second['id']}", json={"name": " "}).status_code == 400
    assert client.delete(f"{base}/{second['id']}").status_code == 204
    assert client.delete(f"{base}/{second['id']}").status_code == 404
    assert client.patch(f"{base}/rules", json={"name": "x"}).status_code == 404
    assert [s["name"] for s in client.get(base).json()] == ["Before"]
    assert not (repo / ".cdec" / "snapshots" / f"{second['id']}.xmi").exists()
