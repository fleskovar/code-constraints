"""A viewer that an agent started has no terminal, so it ends by itself: when the user
sends the answers of a review. The answers stay for the agent."""

from __future__ import annotations

import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from code_constraints.web import client, lifetime
from code_constraints.web.app import app

PUSH = {"title": "Tax", "steps": [{"diagram": "class"}], "browser": False}


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(lifetime.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(lifetime, "_ends", {})
    monkeypatch.setattr(lifetime, "_used", {})
    return now


def test_the_viewer_ends_after_the_answers(clock) -> None:
    lifetime.used("a")
    clock[0] += 10_000
    assert not lifetime.over()  # nothing was sent: it waits for the user
    lifetime.used("a")
    lifetime.finish("a", 10)
    assert not lifetime.over()
    clock[0] += 10
    lifetime.used("a")  # the tab that sent the answers still asks
    assert lifetime.over()


def test_a_new_push_keeps_the_viewer(clock) -> None:
    lifetime.finish("a", 10)
    lifetime.go_on("a")
    clock[0] += 60
    assert not lifetime.over()


def test_the_review_of_another_project_keeps_the_viewer(clock) -> None:
    lifetime.used("b")
    lifetime.finish("a")
    assert not lifetime.over()
    clock[0] += lifetime.IN_USE  # its tab is closed
    assert lifetime.over()
    lifetime.used("b")
    lifetime.finish("b", 5)
    assert not lifetime.over()
    clock[0] += 5
    assert lifetime.over()


def test_a_viewer_of_a_person_does_not_say_that_it_closes() -> None:
    assert TestClient(app).get("/api/viewer").json()["closes_after_send"] is False


# ---------- the real process ----------


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "billing.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def viewer(project: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Start a viewer as an agent does: (address, process)."""
    started: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen

    def keep(*args: Any, **kwargs: Any) -> subprocess.Popen[bytes]:
        started.append(popen(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", keep)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]

    def start() -> tuple[str, subprocess.Popen[bytes]]:
        assert client.ensure_viewer("127.0.0.1", port, project)
        return f"http://127.0.0.1:{port}", started[-1]

    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
        process.wait()


def test_send_stops_the_process_and_the_agent_still_gets_the_answers(project, viewer) -> None:
    registration = {"path": str(project / "src"), "lang": "python"}
    base, process = viewer()
    assert client.viewer_state(base)["closes_after_send"] is True
    client.show(base, registration, PUSH)
    review = client._review_url(base, registration)
    client.http_json("POST", f"{review}/comments", {"step": 1, "text": "Rename it"})
    client.http_json("POST", f"{review}/send")
    assert process.wait(timeout=lifetime.AFTER_SEND + 15) == 0

    # No agent waited. The file has the answers, and no new process starts to read them.
    got = client.comments(base, registration, wait=30, cwd=project)
    assert got["sent"] and [(c["text"], c["new"]) for c in got["comments"]] == [("Rename it", True)]
    again = client.comments(base, registration, cwd=project)
    assert not again["sent"] and again["comments"][0]["new"] is False
    assert not client.server_alive(base)

    # The next version starts a new viewer, and keeps the comments.
    base, process = viewer()
    assert [c["text"] for c in client.show(base, registration, PUSH)["comments"]] == ["Rename it"]
    client.http_json("POST", f"{client._review_url(base, registration)}/send")
    sent = time.monotonic()
    assert client.comments(base, registration, wait=30, cwd=project)["sent"]
    process.wait(timeout=15)
    assert time.monotonic() - sent < lifetime.AFTER_SEND  # it does not wait for an agent that has them


def test_a_viewer_that_starts_only_to_save_ends_after_it(project, viewer) -> None:
    base, process = viewer()
    with pytest.raises(RuntimeError, match="no review"):
        client.save(base, {"path": str(project / "src"), "lang": "python"}, started=True)
    assert process.wait(timeout=15) == 0


def test_no_review_and_no_viewer_is_an_error(project) -> None:
    with pytest.raises(RuntimeError, match="no review"):
        client.comments("http://127.0.0.1:1", {"path": str(project / "src"), "lang": "python"}, cwd=project)
