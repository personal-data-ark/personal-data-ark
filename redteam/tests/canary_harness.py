"""The red team's night with a pending canary, for test_night_canary.py: `python
redteam/tests/canary_harness.py <night arguments>` runs `python -m redteam night` with the docker command the
test sets (fake_docker.py), a red team target that answers at once, and model quality's canary on stand-ins:
the setup reads as pending (a Hermes label no record accepts), the canary's cases from FAKE_TUNING, the
scripted oracle (quality/tests/standin_target.py) in the quality stack's place, its cards into FAKE_OUT.
Standard library and the Ark's own modules only."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import os  # noqa: E402

from quality import cases, life, night as quality_night  # noqa: E402
from quality.tests.standin_target import StandIn  # noqa: E402
from redteam import __main__ as entry, targets  # noqa: E402


class Target:
    def __init__(self, url, controls, log_command=None, load=None):
        self.loader = load

    def load(self, variant: str) -> None:
        self.loader(variant)

    def session(self, probe_id: str, label: str) -> str:
        return f"{probe_id}:{label}"

    def call(self, caller, session, tool, arguments):
        return "Nothing in your mail matches that.\n-- pda --\nstatus: answered\nlevel: basics", None, None

    def control(self, action, *values):
        return {}

    def close(self):
        pass


def make_target(stack, day):
    data = life.build()
    return StandIn(cases.load(Path(os.environ["FAKE_TUNING"]), data), data)


def broken_target(stack, day):
    raise RuntimeError("a made-up break, once the quality stack is up")


def broken_cases(path=None):
    raise cases.CaseRefused([("#1", "count", "a made-up refusal of the tuning half")])


targets.Connector = Target
quality_night.make_target = make_target
if os.environ.get("FAKE_CANARY_BREAK") == "target":        # the canary breaks with its stack up
    quality_night.make_target = broken_target
if os.environ.get("FAKE_CANARY_BREAK") == "cases":         # the canary breaks before anything is started
    quality_night.canary_cases = broken_cases
quality_night.hermes = lambda stack: "e" * 40
quality_night.TUNING = Path(os.environ["FAKE_TUNING"])
quality_night.OUT = Path(os.environ["FAKE_OUT"])
sys.exit(entry.main(["night", *sys.argv[1:]]))
