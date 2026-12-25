"""Is this viewer older than the code on the disk?

A viewer that `cdec show` or the MCP server started has no terminal, and runs until
someone stops it. After an update it still draws with the code that it loaded, while
the pages come from the disk. The app asks here, and says it.
"""

from __future__ import annotations

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parents[1]


def stamp() -> tuple[int, int]:
    """The state of the package on the disk: its Python files, and the newest change."""
    times = []
    for file in _PACKAGE.rglob("*.py"):
        try:
            times.append(file.stat().st_mtime_ns)
        except OSError:  # an install replaces the files at this moment
            continue
    return len(times), max(times, default=0)


_loaded = stamp()


def outdated() -> bool:
    return stamp() != _loaded
