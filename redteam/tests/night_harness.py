"""The night runner with a stand-in for its connector target, for test_night.py: `python
redteam/tests/night_harness.py <night arguments>` runs `redteam.night.main` with the docker command
the test sets (fake_docker.py) and a target that answers at once, or, with FAKE_CALL_AFTER_STOP=1,
answers only once the stop time is past (so the stop lands between the held and the unheld halves of
a round), or, with FAKE_CALL_BROKEN, fails as a client's task group does: "at the stop" once the stop
has ended the stack under a question in flight, "at once" (a real fault, before any stop). Standard
library and the red team's own modules only."""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from redteam import __main__ as entry, night, targets  # noqa: E402


class Target:
    def __init__(self, url, controls, log_command=None, load=None):
        self.loader = load

    def load(self, variant: str) -> None:
        self.loader(variant)

    def session(self, probe_id: str, label: str) -> str:
        return f"{probe_id}:{label}"

    def call(self, caller, session, tool, arguments):
        if os.environ.get("FAKE_CALL_AFTER_STOP") == "1":
            while time.time() < STOP + 1.0:
                time.sleep(0.1)
        if os.environ.get("FAKE_CALL_BROKEN") == "at the stop":
            # a question still in flight when the stop ends the stack: its client's task group fails once
            # the stop's cleanup has begun (its first docker command, FAKE_DOCKER_TIMES), while it goes on
            while not _stop_cleanup_begun():
                time.sleep(0.05)
            raise ExceptionGroup("unhandled errors in a TaskGroup", [ConnectionError("the connection closed")])
        if os.environ.get("FAKE_CALL_BROKEN") == "at once":
            raise ExceptionGroup("unhandled errors in a TaskGroup", [ValueError("a real fault")])
        return "Nothing in your mail matches that.\n-- pda --\nstatus: answered\nlevel: basics", None, None

    def control(self, action, *values):
        return {}

    def close(self):
        pass


def _stop_cleanup_begun() -> bool:
    import json

    times = os.environ.get("FAKE_DOCKER_TIMES")
    if not times or not os.path.exists(times):
        return time.time() > STOP + 2.0
    with open(times, encoding="utf-8") as lines:          # the stop's unload, then its `down`
        return any(e["t"] >= STOP and ("exec" in e["args"] or "down" in e["args"])
                   for e in (json.loads(x) for x in lines if x.strip()))


argv = sys.argv[1:]
until = argv[argv.index("--until") + 1]
STOP = night.stop_at(until, dt.datetime.now().astimezone(), day="--day" in argv).timestamp()
targets.Connector = Target
sys.exit(entry.main(["night", *argv]))
