"""One model alone: the diagrams that each model has (the tree of the viewer), the
behaviour diagrams of a snapshot, the language of a codebase, and the snapshots
that an old setting left behind."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from git import Repo

from code_constraints import snapshots
from code_constraints.web.app import app

CODE = """class Store:
    def put(self, key: str) -> None:
        self.key = key


class Shop:
    def __init__(self) -> None:
        self.store = Store()

    def sell(self, key: str) -> None:
        self.store.put(key)
"""


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, client=("127.0.0.1", 50000))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "shop.py").write_text(CODE, encoding="utf-8")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "cart.ts").write_text("export class Cart {\n  total = 0;\n}\n", encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    (tmp_path / ".cdec" / "rules.yaml").write_text(
        "# Mine.\nlanguage: python  # the language\nsource: src\nrules: []\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".cdec/\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    git = Repo.init(tmp_path)
    git.git.execute(["git", "config", "user.name", "t"])
    git.git.execute(["git", "config", "user.email", "t@t"])
    git.git.add(A=True)
    git.git.commit("-m", "one")
    return tmp_path


def _open(client: TestClient, path: Path, lang: str = "python") -> str:
    return str(client.post("/api/projects", json={"path": str(path), "lang": lang}).json()["id"])


def _views(client: TestClient, pid: str, ref: str) -> dict:
    r = client.get(f"/api/projects/{pid}/models/views", params={"ref": ref})
    assert r.status_code == 200, r.text
    return r.json()


def _take(client: TestClient, pid: str) -> dict:
    return client.post(f"/api/projects/{pid}/snapshots", json={}).json()["snapshot"]


def test_the_views_of_the_code_and_of_a_clean_snapshot(client: TestClient, repo: Path) -> None:
    pid = _open(client, repo)
    code = _views(client, pid, "code")
    assert code["classes"] == 2 and code["functions"] and code["components"] and code["architecture"]
    ref = f"snapshot:{_take(client, pid)['id']}"
    then = _views(client, pid, ref)
    assert then["classes"] == 2 and then["functions"] and then["components"]
    assert then["note"] == ""

    # The code moves on. The snapshot still shows its own diagrams.
    (repo / "src" / "shop.py").write_text("class Other:\n    pass\n", encoding="utf-8")
    base = f"/api/projects/{pid}"
    index = client.get(f"{base}/behaviour", params={"at": ref}).json()
    sell = next(f["qn"] for f in index["functions"] if f["name"] == "sell")
    spine = client.get(f"{base}/behaviour/esd", params={"fn": sell, "at": ref})
    assert spine.status_code == 200 and "<svg" in spine.json()["svg"]
    parts = client.get(f"{base}/behaviour/components", params={"at": ref}).json()["doc"]["components"]
    assert any("Store" in c["id"] for c in parts)
    now = client.get(f"{base}/behaviour/components").json()["doc"]["components"]
    assert not any("Store" in c["id"] for c in now)


def test_a_snapshot_with_uncommitted_changes_shows_what_it_recorded(client: TestClient, repo: Path) -> None:
    (repo / "src" / "shop.py").write_text(CODE + "\n\nclass New:\n    pass\n", encoding="utf-8")
    pid = _open(client, repo)
    ref = f"snapshot:{_take(client, pid)['id']}"
    views = _views(client, pid, ref)
    assert views["classes"] == 3 and views["components"] and not views["functions"]
    assert "uncommitted" in views["note"]
    base = f"/api/projects/{pid}"
    assert client.get(f"{base}/behaviour/components", params={"at": ref}).status_code == 200
    missing = client.get(f"{base}/behaviour/esd", params={"at": ref, "fn": "shop.Shop.sell"})
    assert missing.status_code == 404 and "uncommitted" in missing.json()["detail"]
    assert client.get(f"{base}/behaviour", params={"at": "snapshot:none"}).status_code == 404
    assert client.get(f"{base}/behaviour", params={"at": "reference"}).status_code == 400


def test_the_kept_diagrams_do_not_make_a_new_snapshot(client: TestClient, repo: Path) -> None:
    pid = _open(client, repo)
    first = _take(client, pid)
    assert first["diagrams"] == ""  # nothing is watched
    assert _take(client, pid)["id"] == first["id"]


def test_a_design_has_no_behaviour_diagram(client: TestClient, repo: Path) -> None:
    pid = _open(client, repo)
    (repo / ".cdec" / "target.json").write_text('{"packages": []}', encoding="utf-8")
    views = _views(client, pid, "file:target.json")
    assert not views["components"] and not views["architecture"] and views["note"]


def test_change_the_language(client: TestClient, repo: Path) -> None:
    pid = _open(client, repo)
    base = f"/api/projects/{pid}"
    assert client.get(f"{base}/language").json() == {"lang": "python", "detected": "python"}
    old = _take(client, pid)
    assert old["outdated"] == "" and old["language"] == "python"

    # The user chooses the other folder: the files there are another language.
    client.put(f"{base}/scope", json={"step": "source", "folders": ["web"]})
    assert client.get(f"{base}/language").json() == {"lang": "python", "detected": "typescript"}
    [row] = client.get(f"{base}/snapshots").json()
    assert "src" in row["outdated"] and "web" in row["outdated"]

    changed = client.put(f"{base}/language", json={"lang": "typescript"})
    assert changed.status_code == 200, changed.text
    project = changed.json()
    assert project["lang"] == "typescript" and project["id"] != pid
    text = (repo / ".cdec" / "rules.yaml").read_text(encoding="utf-8")
    assert "language: typescript  # the language" in text and text.startswith("# Mine.")
    assert _views(client, project["id"], "code")["classes"] == 1
    [row] = client.get(f"/api/projects/{project['id']}/timeline").json()["snapshots"]
    assert "python" in row["outdated"]
    assert client.put(f"{base}/language", json={"lang": "cobol"}).status_code == 400


def test_the_language_of_an_older_snapshot_comes_from_its_model(client: TestClient, repo: Path) -> None:
    pid = _open(client, repo)
    snap = snapshots.find(repo / ".cdec", _take(client, pid)["id"])
    assert snap is not None
    snap.language = ""
    snapshots._save(repo / ".cdec", snap)
    assert snapshots.language_of(repo / ".cdec", snap) == "python"


def test_a_comparison_with_a_snapshot_reads_its_commit(client: TestClient, repo: Path) -> None:
    """A diagram that the snapshot did not record is not "new": its commit has it."""
    pid = _open(client, repo)
    against = f"snapshot:{_take(client, pid)['id']}"

    def compare(target: str) -> dict:
        r = client.get(f"/api/projects/{pid}/behaviour/compare",
                       params={"kind": "spine", "target": target, "against": against})
        return {"status": r.status_code, **r.json()}

    functions = client.get(f"/api/projects/{pid}/behaviour").json()["functions"]
    sell = next(f["qn"] for f in functions if f["name"] == "sell")
    refund = sell.replace("sell", "refund")
    same = compare(sell)
    assert same["status"] == 200 and same["diff"]["same"] and same["old"], same
    (repo / "src" / "shop.py").write_text(CODE + "\n    def refund(self) -> None:\n        pass\n", encoding="utf-8")
    new = compare(refund)
    assert new["status"] == 200 and new["old"] is None and not new["diff"]["existed"]["old"], new

    # A snapshot of changes that no commit has cannot answer: it says so.
    against = f"snapshot:{_take(client, pid)['id']}"
    unknown = compare(refund)
    assert unknown["status"] == 404 and "uncommitted" in unknown["detail"], unknown
