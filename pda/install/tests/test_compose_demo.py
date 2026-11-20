"""INS-20: the demo publishes nothing but on loopback (docs/designs/install.md, section 10). `docker compose config`
of every line `start` can make (each answer combination of section 5.5 that Part 2 builds; the demo page's
override is Part 3.1's and Funnel's start Part 6.1's): every published port's host_ip is 127.0.0.1, and no line
holds both connector overrides. `config` renders the files and starts nothing; it is asked under the tests'
project name, never `pda`. Like the repository's other compose-config tests it needs the docker command (no
engine), so with the stand-in that always fails it fails as they do."""

from __future__ import annotations

import itertools
import json
import subprocess
from pathlib import Path

import pytest

from pda.install import start
from store import testing

REPO = Path(__file__).resolve().parents[3]
LINES = [{"machine.assistant": a, "tour.mock_ai": m} for a, m in itertools.product(("model", "standin", "none"),
                                                                                    (True, False))]


@pytest.mark.parametrize("chosen", LINES, ids=lambda c: f"{c['machine.assistant']}-mock{int(c['tour.mock_ai'])}")
def test_every_line_start_makes_publishes_on_loopback_alone(chosen):
    ln = start.line(chosen)
    assert len([f for f in ln.files if f in start.CONNECTOR_OVERRIDES]) <= 1
    command = ["docker", *ln.compose("pda-test"), "--profile", "demo", "config", "--format", "json"]
    found = subprocess.run(command, capture_output=True, text=True, timeout=120, cwd=REPO, env=testing.TestStore().env,
                           stdin=subprocess.DEVNULL)
    assert found.returncode == 0, found.stderr
    services = json.loads(found.stdout)["services"]
    published = [(name, p) for name, s in services.items() for p in (s.get("ports") or []) if p.get("published")]
    assert all(p.get("host_ip") == "127.0.0.1" for _, p in published), published
    assert bool(published) == chosen["tour.mock_ai"]           # the dev connector, for the mock AI, alone
