"""The watchdogs a test's nights started, still running when the test ends (round 11): every test that starts
a watchdog ends it, or waits until it has exited, before it finishes. A watchdog left behind went on looking at
the tests' project and once took down the next test file's store as its own. Standard library and pda only."""

from __future__ import annotations

import json
import time
from pathlib import Path

from pda import nightstack, procs


def running(root: Path) -> list[int]:
    """The process ids of the watchdogs whose lock files lie under `root` (in a report's folder), while those
    very processes run (their id and start time both match)."""
    found = []
    for lock in Path(root).rglob(nightstack.WATCHDOG_LOCK):
        try:
            data = json.loads(lock.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if nightstack.alive(data):
            found.append(data["pid"])
    return found


def ended(root: Path, seconds: float = 90) -> list[int]:
    """Waits up to `seconds` for the watchdogs under `root` to end; the ids of those still running, which are
    then ended here so that no test leaves one behind."""
    deadline = time.monotonic() + seconds
    left = running(root)
    while left and time.monotonic() < deadline:
        time.sleep(0.3)
        left = running(root)
    for pid in left:
        try:
            procs.Process(pid).kill()
        except (OSError, AttributeError):
            pass
    return left
