"""The Behaviour page's endpoints: function index, spine, components and
architecture, served from the same models the CLI draws."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from code_constraints.web.app import app

CASES = Path(__file__).parent / "cases"
WALLET = CASES / "effects" / "trace-agreement" / "python" / "wallet-traced" / "inputs"
PLATFORM = CASES / "architecture" / "architecture" / "polyglot" / "order-platform" / "inputs"
DEBIT = "shop.handlers.wallet.WalletService.debit"


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CDEC_BEHAVIOUR_CACHE", "0")


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _register(client: TestClient, path: Path, lang: str = "python") -> str:
    r = client.post("/api/projects", json={"path": str(path), "lang": lang})
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


@pytest.fixture
def wallet(tmp_path: Path) -> Path:
    """The traced wallet case laid out as a repository: src/ and .cdec/."""
    root = tmp_path / "wallet"
    shutil.copytree(WALLET / "src", root / "src")
    cfg = root / ".cdec"
    cfg.mkdir()
    (cfg / "rules.yaml").write_text("language: python\nsource: src\nrules: []\n", encoding="utf-8")
    shutil.copy(WALLET / "effects.yaml", cfg / "effects.yaml")
    shutil.copytree(WALLET / "traces", cfg / "traces")
    return root


@pytest.fixture
def platform(tmp_path: Path) -> Path:
    """The order platform laid out as a repository with .cdec/architecture.yaml."""
    root = tmp_path / "platform"
    shutil.copytree(PLATFORM / "src", root)
    cfg = root / ".cdec"
    cfg.mkdir()
    for name in ("effects.yaml", "rules.yaml"):
        shutil.copy(PLATFORM / name, cfg / name)
    text = (PLATFORM / "architecture.yaml").read_text(encoding="utf-8")
    (cfg / "architecture.yaml").write_text(
        "\n".join("root: ." if line.startswith("root:") else line for line in text.splitlines()),
        encoding="utf-8")
    return root


def test_index_lists_functions_with_their_effects(client: TestClient, wallet: Path) -> None:
    pid = _register(client, wallet)
    r = client.get(f"/api/projects/{pid}/behaviour")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["language"] == "python"
    assert body["traces"] is True
    fns = {f["qn"]: f for f in body["functions"]}
    debit = next(f for qn, f in fns.items() if qn.endswith("WalletService.debit"))
    assert debit["writes"] and debit["owner"].endswith("WalletService")
    assert "db" in debit["effects"]


def test_spine_is_the_cli_drawing_and_traces_fill_it(client: TestClient, wallet: Path) -> None:
    pid = _register(client, wallet)
    fns = client.get(f"/api/projects/{pid}/behaviour").json()["functions"]
    debit = next(f["qn"] for f in fns if f["qn"].endswith("WalletService.debit"))

    plain = client.get(f"/api/projects/{pid}/behaviour/esd", params={"fn": debit})
    assert plain.status_code == 200, plain.text
    view = plain.json()
    assert view["svg"].startswith("<svg") and "data-step=" in view["svg"]
    assert view["observed"] == 0
    hazards = {h["kind"] for h in view["doc"]["hazards"]}
    assert "exposure" in hazards

    traced = client.get(f"/api/projects/{pid}/behaviour/esd",
                        params={"fn": debit, "traces": "true"}).json()
    assert traced["observed"] > 0
    record = next(s for s in traced["doc"]["steps"] if s["label"].startswith("record"))
    assert any(e.get("provenance") == "observed" for e in record["effects"])


def test_spine_of_an_unknown_function_is_404(client: TestClient, wallet: Path) -> None:
    pid = _register(client, wallet)
    r = client.get(f"/api/projects/{pid}/behaviour/esd", params={"fn": "no.such.fn"})
    assert r.status_code == 404


def test_components_scope_and_bad_scope(client: TestClient, wallet: Path) -> None:
    pid = _register(client, wallet)
    r = client.get(f"/api/projects/{pid}/behaviour/components", params={"scope": "all"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["doc"]["edges"] and 'class="cv"' in body["svg"]
    # Every edge is drawn, and can be picked by its ends.
    for e in body["doc"]["edges"]:
        assert f'data-from="{e["from"]}"' in body["svg"]

    bad = client.get(f"/api/projects/{pid}/behaviour/components", params={"scope": "nonsense:x"})
    assert bad.status_code == 400


def test_architecture_reports_the_case_findings(client: TestClient, platform: Path) -> None:
    pid = _register(client, platform)
    r = client.get(f"/api/projects/{pid}/architecture")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["declared"] is True and body["traces"] is False
    ids = {c["id"] for c in body["doc"]["containers"]}
    assert {"orders", "payments", "notifications", "kafka", "postgres"} <= ids
    cats = {f["category"] for f in body["findings"]}
    assert {"undeclared", "ownership", "stale"} <= cats
    assert "data-container=" in body["svg"]


def test_architecture_focus_selects_the_container_of_a_file(client: TestClient, platform: Path) -> None:
    """A class of the class diagram opens the architecture with the container
    that holds its file selected."""
    pid = _register(client, platform)
    some = next(p for p in (platform / "payments").rglob("*") if p.is_file())
    body = client.get(f"/api/projects/{pid}/architecture", params={"focus": str(some)}).json()
    assert body["focus"] == "payments"
    rel = some.relative_to(platform).as_posix()
    assert client.get(f"/api/projects/{pid}/architecture", params={"focus": rel}).json()["focus"] == "payments"
    assert client.get(f"/api/projects/{pid}/architecture").json()["focus"] == ""


def test_unsupported_language_is_409_but_architecture_works(
    client: TestClient, tmp_path: Path
) -> None:
    (tmp_path / "main.lua").write_text("local x = 1\n", encoding="utf-8")
    pid = _register(client, tmp_path, "lua")
    assert client.get(f"/api/projects/{pid}/behaviour").status_code == 409
    r = client.get(f"/api/projects/{pid}/architecture")
    assert r.status_code == 200, r.text
    assert r.json()["declared"] is False
