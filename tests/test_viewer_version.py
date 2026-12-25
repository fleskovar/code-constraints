"""An update does not stop a viewer that runs. The command and the page must say it."""

from __future__ import annotations

import webbrowser

import pytest
import typer
from fastapi.testclient import TestClient

from code_constraints.cli import __main__ as cli
from code_constraints.web import build, client
from code_constraints.web.app import app


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What happened: a page that opened, or a server that started."""
    import uvicorn

    log: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: log.append(url))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: log.append("server"))
    return log


def _viewer(monkeypatch: pytest.MonkeyPatch, state: dict[str, object] | None) -> None:
    monkeypatch.setattr(client, "server_alive", lambda url: state is not None)
    monkeypatch.setattr(client, "viewer_state", lambda url: state)


def test_the_server_says_when_the_code_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert TestClient(app).get("/api/viewer").json()["outdated"] is False
    monkeypatch.setattr(build, "_loaded", (0, 0))
    assert TestClient(app).get("/api/viewer").json()["outdated"] is True


def test_a_viewer_with_no_answer_is_an_old_one(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> dict[str, object]:
        raise RuntimeError("404 Not Found: Not Found")

    monkeypatch.setattr(client, "http_json", refuse)
    assert client.viewer_state("http://x") == {"pid": None, "outdated": True}


def test_an_old_viewer_stops_the_command(monkeypatch, ran, capsys) -> None:
    _viewer(monkeypatch, {"pid": 4711, "outdated": True})
    with pytest.raises(typer.Exit):
        cli._run_server("127.0.0.1", 8765, open_url="http://127.0.0.1:8765/")
    assert ran == [] and "4711" in capsys.readouterr().err


def test_a_viewer_of_today_opens_the_page(monkeypatch, ran) -> None:
    _viewer(monkeypatch, {"pid": 1, "outdated": False})
    cli._run_server("127.0.0.1", 8765, open_url="http://127.0.0.1:8765/")
    assert ran == ["http://127.0.0.1:8765/"]
    # A comparison that only this process holds cannot open in the other one.
    with pytest.raises(typer.Exit):
        cli._run_server("127.0.0.1", 8765, open_url="http://127.0.0.1:8765/?xmi=a", own_state=True)


def test_no_viewer_starts_one(monkeypatch, ran) -> None:
    _viewer(monkeypatch, None)
    cli._run_server("127.0.0.1", 8765)
    assert ran == ["server"]
