"""The `cdec` console script.

With `backend: odin` in the project's rules.yaml, a command that the Odin
binary implements end to end runs there (`backend.forwarded_argv`). Every
other command, and every command of a Python project, runs the Typer app. The
check is first, before the app and its dependencies are imported.
"""

from __future__ import annotations

import io
import sys


def forward(argv: list[str]) -> int | None:
    """The exit code of a forwarded command, or None to run the Python CLI."""
    from code_constraints import backend

    try:
        forwarded = backend.forwarded_argv(argv)
        return None if forwarded is None else backend.run_forwarded(forwarded)
    except backend.BackendError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


def main() -> None:
    # Windows gives a pipe or a file the ANSI code page, which has no `◉` or `→`:
    # escape such a character, as Python does on stderr, and do not crash.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    code = forward(sys.argv[1:])
    if code is not None:
        sys.exit(code)
    from code_constraints.cli.__main__ import app

    app()
