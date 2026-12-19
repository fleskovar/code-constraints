"""The Stop hook of a coding agent: `cdec check` runs before the agent ends a turn.

The Timeline of the web app locks a plan. The lock makes the plan the goal and
turns on a `reference-architecture` rule, so `cdec check` fails until the code
matches the plan. This hook runs `cdec check` when Claude Code is about to stop.
While the check fails, the hook gives the report to the agent and the agent
continues the work.

    .claude/settings.local.json   {"hooks": {"Stop": [{"hooks": [{"command": ...}]}]}}

The file is the local settings file of Claude Code. A project does not commit
it, because the command names the Python of this install with an absolute path:
a stale `cdec` on PATH cannot run instead. Every other key of the file stays.

A hook that blocks for ever is a trap: an issue can need a decision of a person.
So the hook lets the agent stop when one more attempt gives the same report.
The agent then reports to the user.

Run: python -m code_constraints.agent_hook --config <.cdec folder>
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from code_constraints.core.codebases import project_root

SETTINGS = Path(".claude") / "settings.local.json"
MODULE = "code_constraints.agent_hook"
STATE = Path(".cdec_cache") / "agent-hook.json"
# The check of a large project parses the whole tree.
TIMEOUT_S = 600

GUIDANCE = """
`cdec check` fails, so the task is not complete. Fix the code until `cdec check` passes.
A locked plan on the Timeline is a target: build what it has, remove what it does not have.
If a fix needs a decision of the user (an exception, a rule change, a design change),
stop and ask the user. The hook lets you stop when one more attempt gives this same report.
"""


def settings_path(root: Path) -> Path:
    return root / SETTINGS


def command(config_dir: Path) -> str:
    python = Path(sys.executable).as_posix()
    return f'"{python}" -m {MODULE} --config "{config_dir.resolve().as_posix()}"'


def installed(root: Path) -> bool:
    return any(_is_ours(h) for h in _stop_hooks(_read(settings_path(root))))


def install(root: Path, config_dir: Path) -> Path:
    """Add the hook, or update its command. Returns the settings file."""
    path = settings_path(root)
    data = _read(path)
    groups = _without_ours(data)
    groups.append({"hooks": [{"type": "command", "command": command(config_dir), "timeout": TIMEOUT_S}]})
    data.setdefault("hooks", {})["Stop"] = groups
    _write(path, data)
    return path


def remove(root: Path) -> bool:
    """Remove the hook. Returns False when it was not there."""
    path = settings_path(root)
    data = _read(path)
    if not any(_is_ours(h) for h in _stop_hooks(data)):
        return False
    groups = _without_ours(data)
    if groups:
        data["hooks"]["Stop"] = groups
    else:
        del data["hooks"]["Stop"]
        if not data["hooks"]:
            del data["hooks"]
    _write(path, data)
    return True


def decide(failed: bool, report: str, payload: dict[str, Any], state_file: Path) -> tuple[int, str]:
    """The exit code and the text for the agent. Exit 2 holds the agent and
    gives it the text; exit 0 lets it stop."""
    state = _read_state(state_file)
    session = str(payload.get("session_id") or "")
    if not failed:
        if state.pop(session, None) is not None:
            _write_state(state_file, state)
        return 0, ""
    digest = hashlib.sha256(report.encode("utf-8")).hexdigest()
    if payload.get("stop_hook_active") and state.get(session) == digest:
        # One more attempt and the same report: the agent needs the user.
        return 0, ""
    state[session] = digest
    _write_state(state_file, state)
    return 2, report.rstrip() + "\n" + GUIDANCE


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--config", type=Path, default=Path(".cdec"))
    args = parser.parse_args(argv)
    config_dir = args.config.resolve()
    root = project_root(config_dir)
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        payload = {}
    # The report has non-ASCII text. On Windows the child writes the code page
    # of the console unless it is told to write UTF-8.
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    run = subprocess.run(
        [sys.executable, "-m", "code_constraints.cli", "check", "--config", str(config_dir)],
        check=False,
        cwd=root,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT_S,
    )
    if run.returncode not in (0, 1):
        # A broken configuration is for the user, not the agent: exit 1 shows
        # the error and does not hold the agent.
        print(run.stderr or run.stdout, file=sys.stderr)
        return 1
    code, text = decide(
        run.returncode == 1, run.stdout, payload, root / STATE
    )
    if text:
        print(text, file=sys.stderr)
    return code


# ---------- internals ----------

def _read(path: Path) -> dict[str, Any]:
    """The settings, or {} for no file. A file that is not a JSON object is
    the work of a person: refuse it rather than overwrite it."""
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except ValueError as exc:
        raise ValueError(f"{path} is not valid JSON; correct it first") from exc
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        # ValueError, like the JSON error above: the callers report both alike.
        raise ValueError(f"{path} does not have the shape of a settings file")  # noqa: TRY004
    return data


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _stop_hooks(data: dict[str, Any]) -> list[dict[str, Any]]:
    groups = data.get("hooks", {}).get("Stop") or []
    return [h for g in groups if isinstance(g, dict) for h in g.get("hooks") or [] if isinstance(h, dict)]


def _is_ours(hook: dict[str, Any]) -> bool:
    return f"-m {MODULE}" in str(hook.get("command", ""))


def _without_ours(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The Stop groups with the hook of cdec removed. A group that held only
    that hook goes too."""
    out = []
    for group in data.get("hooks", {}).get("Stop") or []:
        if not isinstance(group, dict):
            out.append(group)
            continue
        hooks = [h for h in group.get("hooks") or [] if not (isinstance(h, dict) and _is_ours(h))]
        if hooks:
            out.append({**group, "hooks": hooks})
    return out


def _read_state(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(path: Path, state: dict[str, str]) -> None:
    from code_constraints.web.workspace import ensure_cache

    ensure_cache(path.parent)
    path.write_text(json.dumps(state), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
