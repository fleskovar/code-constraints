"""When does a viewer that an agent started end?

`cdec show` and the MCP server start a viewer with no terminal, so nobody can stop it
with Ctrl+C. It ends when the user sends the answers of a review: the answers are on the
disk (`web/review.py`), and the next `cdec show` starts a new viewer, with the code that
is installed then. A viewer that a person started (`cdec ui`) runs until they stop it.

One viewer serves each project that opens on its port, so the end of one review waits
while a page or an agent uses another project.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

# The agent that waits asks each second. With no agent, nobody comes: the answers wait
# on the disk.
AFTER_SEND = 10.0
# The tab asks every two seconds, and then it shows that the agent has the answers.
AFTER_READ = 3.0
# A browser slows the timers of a hidden tab down to one a minute.
IN_USE = 75.0

_stop: Callable[[], None] | None = None
_lock = threading.Lock()
# project id -> when its review is over, and when something used it last.
_ends: dict[str, float] = {}
_used: dict[str, float] = {}


def closes_after_send() -> bool:
    return _stop is not None


def used(project_id: str) -> None:
    """A page shows this project, or an agent pushes to it."""
    _used[project_id] = time.monotonic()


def go_on(project_id: str) -> None:
    """A new push: the discussion is not over."""
    used(project_id)
    with _lock:
        _ends.pop(project_id, None)


def finish(project_id: str, after: float = 0.0) -> None:
    """The review of this project is over, `after` seconds from now."""
    with _lock:
        _ends[project_id] = time.monotonic() + after


def over() -> bool:
    now = time.monotonic()
    with _lock:
        if not any(end <= now for end in _ends.values()):
            return False
        return not any(
            now - seen < IN_USE and _ends.get(project, now + 1) > now
            for project, seen in list(_used.items())
        )


def stop_when_over(stop: Callable[[], None]) -> None:
    """Call `stop` once, when the reviews are over."""
    global _stop
    _stop = stop

    def watch() -> None:
        while not over():
            time.sleep(0.25)
        stop()

    threading.Thread(target=watch, name="cdec-lifetime", daemon=True).start()
