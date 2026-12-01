"""The quality night with a stand-in for its target, for test_night_process.py: `python
quality/tests/night_harness.py <night arguments>` runs `python -m quality night` with the docker command the
test sets (redteam/tests/fake_docker.py) and the scripted oracle (standin_target.py) in the stack's place.
FAKE_BLOCK=1: each run waits until the stop time is past (the stop lands mid-question); FAKE_STARTED=<file>:
written when the first run begins. FAKE_PENDING=1: the setup reads as pending (a Hermes label and a model
digest no record accepts), so the canary runs first; otherwise it reads whole and accepted (DR-352). FAKE_LOCK=<file>: the held-back lock the night checks
`--cases` against, in the committed one's place (a missing file: none). Standard library and the Ark's own modules only."""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pda import nightstack  # noqa: E402
from quality import __main__ as entry, cases, life, night  # noqa: E402
from quality.tests.standin_target import StandIn  # noqa: E402

if os.environ.get("FAKE_LOCK"):   # the test's own held-back lock (none by default), never the committed one
    from quality import split  # noqa: E402

    split.LOCK = Path(os.environ["FAKE_LOCK"])

argv = sys.argv[1:]
STOP = nightstack.stop_at(argv[argv.index("--until") + 1], dt.datetime.now().astimezone(), day="--day" in argv,
                          name="quality").timestamp()


class Blocked(StandIn):
    def run(self, case, repeat):
        if os.environ.get("FAKE_STARTED") and not os.path.exists(os.environ["FAKE_STARTED"]):
            Path(os.environ["FAKE_STARTED"]).write_text("started", encoding="utf-8")
        if os.environ.get("FAKE_BLOCK") == "1":
            while time.time() < STOP + 1.0:
                time.sleep(0.1)
        return super().run(case, repeat)


def make_target(stack, day):
    data = life.build()
    found = cases.load(Path(argv[argv.index("--cases") + 1]), data)
    return Blocked(found, data)


night.make_target = make_target
night.hermes = lambda stack: "e" * 40             # a setup read whole (DR-352: one that is not is refused)
if os.environ.get("FAKE_PENDING") != "1":         # accepted: no canary
    from quality import canary  # noqa: E402

    canary.pending = lambda setup, accepted: (False, "the setup is accepted")
if os.environ.get("FAKE_UNREAD") == "1":          # no Hermes label: the setup is not read whole (DR-352)
    night.hermes = lambda stack: None
sys.exit(entry.main(["night", *argv]))
