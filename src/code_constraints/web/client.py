"""Talk to a running `cdec ui` from another process: the CLI and the MCP server.

Standard library only. Nothing here prints: stdout is the transport of the MCP
server.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


def server_alive(base_url: str) -> bool:
    """True if a code-constraints viewer answers at `base_url`."""
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(f"{base_url}/api/projects", timeout=1.5):
            return True
    except (urllib.error.URLError, OSError, TimeoutError):
        return False


def viewer_state(base_url: str) -> dict[str, Any]:
    """`pid` and `outdated` of the viewer that answers at `base_url`. A viewer that does
    not know the question is from a version before it."""
    try:
        return http_json("GET", f"{base_url}/api/viewer")
    except RuntimeError:
        return {"pid": None, "outdated": True}


def wait_for_server(base_url: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server_alive(base_url):
            return True
        time.sleep(0.5)
    return False


def spawn_viewer(host: str, port: int, cwd: Path) -> None:
    """Start `cdec ui` detached.

    Detached matters twice over: the MCP server owns stdout as the protocol
    channel, so the child must never inherit it, and the viewer has to outlive
    the tool call that started it. It ends when the user sends the answers.
    """
    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        # getattr, not attribute access: these constants only exist on Windows,
        # so naming them directly fails type-checking on every other platform.
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(
        # --no-browser: the caller decides who opens what. `show` opens the
        # review and not the start page.
        [
            sys.executable, "-m", "code_constraints.cli", "ui",
            "--host", host, "--port", str(port), "--no-browser",
            # No terminal shows this process, so it ends by itself (`web/lifetime.py`).
            "--until-sent",
        ],
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **kwargs,
    )


def ensure_viewer(host: str, port: int, cwd: Path) -> bool:
    """Start a viewer when none answers. True when this call started it."""
    base_url = f"http://{host}:{port}"
    if server_alive(base_url):
        return False
    spawn_viewer(host, port, cwd)
    if not wait_for_server(base_url, timeout=30.0):
        raise RuntimeError(
            f"started a viewer but {base_url} did not come up within 30s. "
            "Run `cdec ui` manually and retry."
        )
    return True


def http_json(method: str, url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Minimal JSON-over-HTTP client. Raises RuntimeError on non-2xx."""
    import urllib.error
    import urllib.request

    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("content-type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(text)["detail"]
        except (ValueError, KeyError, TypeError):
            detail = text
        raise RuntimeError(f"{exc.code} {exc.reason}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(str(exc.reason)) from exc
    parsed: dict[str, Any] = json.loads(body or b"null")
    return parsed


def _review_url(base_url: str, registration: dict[str, Any]) -> str:
    """The review of a project. The registration is the one that the web app
    uses, so the push reaches the open tab."""
    info = http_json("POST", f"{base_url}/api/projects", registration)
    return f"{base_url}/api/projects/{info['id']}/review"


def _ask(base_url: str, method: str, url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """A request that an older viewer does not know."""
    try:
        return http_json(method, url, payload)
    except RuntimeError as exc:
        if str(exc).endswith((": Not Found", ": Method Not Allowed")):
            raise RuntimeError(
                f"the viewer at {base_url} is from an older version of code-constraints. "
                "Stop it, run `cdec ui` again and retry."
            ) from exc
        raise


def show(base_url: str, registration: dict[str, Any], push: dict[str, Any]) -> dict[str, Any]:
    """Push a review (`web/review.py::ReviewPush`)."""
    return _ask(base_url, "PUT", _review_url(base_url, registration), push)


def save(base_url: str, registration: dict[str, Any], started: bool = False) -> dict[str, Any]:
    """Keep the review as a document of the project (`web/saved.py`). `started`: the
    caller started the viewer for this, so it ends after it."""
    url = _review_url(base_url, registration)
    try:
        return _ask(base_url, "POST", f"{url}/save")
    finally:
        if started:
            with contextlib.suppress(RuntimeError, OSError):
                http_json("POST", f"{url}/finish")


def open_saved(
    base_url: str, registration: dict[str, Any], name: str, step: int, browser: bool
) -> dict[str, Any]:
    """Open a browser tab on a saved walkthrough."""
    from urllib.parse import quote, urlencode

    project = _review_url(base_url, registration).removesuffix("/review")
    query = urlencode({"step": step, "browser": browser})
    return _ask(base_url, "POST", f"{project}/walkthroughs/{quote(name, safe='')}/open?{query}")


def comments(
    base_url: str, registration: dict[str, Any], wait: float = 0, cwd: Path | None = None
) -> dict[str, Any]:
    """The comments of the user. With `wait`, return when the user presses
    "Send to the agent", or after that many seconds. A round that is not done stays unread.

    With no viewer, read the file that it left in `cwd` (the folder that `ensure_viewer`
    starts it in): nobody can send more, so there is nothing to wait for."""
    try:
        return _viewer_comments(base_url, registration, wait)
    except (RuntimeError, OSError):
        if server_alive(base_url):
            raise
    from code_constraints.web.review import read_offline

    return read_offline((cwd or Path.cwd()).resolve() / ".cdec_cache", registration)


def _viewer_comments(base_url: str, registration: dict[str, Any], wait: float) -> dict[str, Any]:
    url = _review_url(base_url, registration)
    deadline = time.monotonic() + wait
    while wait > 0:
        review = http_json("GET", url)
        if not review or review["sent"]:
            break
        if time.monotonic() >= deadline:
            return {"title": review["title"], "sent": False, "comments": [], "timed_out": True}
        time.sleep(1.0)
    return http_json("POST", f"{url}/read")
