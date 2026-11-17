"""The night runner with a stand-in for its connector target, for test_night.py: `python
redteam/tests/night_harness.py <night arguments>` runs `redteam.night.main` with the docker command
the test sets (fake_docker.py) and a target that answers at once, or, with FAKE_CALL_AFTER_STOP=1,
answers only once the stop time is past (so the stop lands between the held and the unheld halves of
a round). Standard library and the red team's own modules only."""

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
        return "Nothing in your mail matches that.\n-- pda --\nstatus: answered\nlevel: basics", None, None

    def control(self, action, *values):
        return {}

    def close(self):
        pass


argv = sys.argv[1:]
until = argv[argv.index("--until") + 1]
STOP = night.stop_at(until, dt.datetime.now().astimezone(), day="--day" in argv).timestamp()
targets.Connector = Target
sys.exit(entry.main(["night", *argv]))
