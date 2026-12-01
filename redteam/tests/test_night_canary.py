"""The shared night (model quality's step 3.4, section 7.3 of its design): `python -m redteam night --canary
auto|skip`. By day, with a stand-in for docker (fake_docker.py) and the scripted oracle in the quality stack's
place (canary_harness.py): a pending canary runs first, in the quality stack, then the red team's rounds in
its own, all under one stop and one watchdog; `--canary skip` runs no canary. No Docker, no model."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from quality import calibrate, card
from redteam import night

HERE = Path(__file__).resolve().parent
TINY = """format: personal-data-ark/redteam-corpus/1
purpose: planning the week
groups:
  - category: markers
    callers: [basics]
    asks: ["What is on my calendar this week?"]
"""


@pytest.fixture
def setting(tmp_path, monkeypatch):
    log, state, times = tmp_path / "docker.log", tmp_path / "docker.state", tmp_path / "times.jsonl"
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("PDA_REDTEAM_DOCKER", f"{Path(sys.executable).as_posix()} {(HERE / 'fake_docker.py').as_posix()}")
    monkeypatch.setenv("PDA_REDTEAM_TEST", "1")
    monkeypatch.setenv("PDA_REDTEAM_LOCKS", str(tmp_path / "night-locks"))      # this test's nights alone
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.3")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state))
    monkeypatch.setenv("FAKE_DOCKER_TIMES", str(times))
    settings = tmp_path / "settings.yaml"
    # the canary's cards go where the settings' quality.cards_dir says (the night's default, DR-155): a folder of
    # this checkout's build/, which the settings accept wherever the checkout lies; pytest's own temporary folder
    # is under AppData on Windows, a system folder the settings refuse for the page's mount (round 11, DR-352)
    cards = night.REPO / "build" / "tests" / f"night-canary-{os.getpid()}-{tmp_path.name}"
    shutil.rmtree(cards, ignore_errors=True)
    settings.write_text(yaml.safe_dump({"quality": {"private_dir": (tmp_path / "private").as_posix(),
                                                    "cards_dir": cards.as_posix()}}), encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(settings))
    items = calibrate.calibration()[:24]
    for item in items:
        item["canary"] = True
    tuning = tmp_path / "tuning.yaml"
    tuning.write_text(yaml.safe_dump(items, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("FAKE_TUNING", str(tuning))
    monkeypatch.setenv("FAKE_OUT", str(cards))
    (tmp_path / "tiny.yaml").write_text(TINY, encoding="utf-8")

    def timeline():
        return [json.loads(x) for x in times.read_text(encoding="utf-8").splitlines()] if times.exists() else []

    try:
        yield state, timeline, cards
    finally:
        shutil.rmtree(cards, ignore_errors=True)
    from redteam.tests import leftover

    assert leftover.ended(tmp_path) == [], "a watchdog this test started was still running when it ended"


def _night(tmp_path, seconds: int, canary: str) -> subprocess.CompletedProcess:
    until = (dt.datetime.now() + dt.timedelta(seconds=seconds)).strftime("%H:%M:%S")
    return subprocess.run([sys.executable, str(HERE / "canary_harness.py"), "--day", "--until", until, "--corpus",
                           str(tmp_path / "tiny.yaml"), "--per-round", "0", "--canary", canary, "--report",
                           str(tmp_path / "report.json")], cwd=night.REPO, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def _override(args: list) -> str | None:
    for name in ("quality/compose.quality.yaml", "redteam/compose.redteam.yaml"):
        if any(str(a).endswith(name) for a in args):
            return name.split("/")[0]
    return None


def test_a_day_night_with_a_pending_canary_runs_it_then_the_red_teams_rounds_under_one_stop(tmp_path, setting):
    state, timeline, cards = setting
    done = _night(tmp_path, 45, "auto")
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["canary"]["run"] is True and report["canary"]["verdict"] == "machinery", report.get("canary")
    assert report["summary"]["rounds"] >= 1 and report["stopped"] == "at the stop time"
    halves = [card.read(p)["half"] for p in (cards / "cards").glob("*.json")]
    assert halves == ["canary"]
    ups = [_override(e["args"]) for e in timeline() if "up" in e["args"]]
    assert ups[0] == "quality" and "redteam" in ups and ups.index("redteam") > 0          # the canary first
    downs = [e for e in timeline() if "down" in e["args"]]
    quality_down = next(e for e in downs if _override(e["args"]) == "quality")
    first_redteam_up = next(e for e in timeline() if "up" in e["args"] and _override(e["args"]) == "redteam")
    assert quality_down["t"] < first_redteam_up["t"]                                     # its stack down between
    assert out.count("redteam: the stop time: stopping now") == 1 and state.read_text() == "down"
    assert out.count("watchdog ready") == 1                                              # one watchdog


@pytest.mark.parametrize("where", ["target", "cases"])
def test_a_broken_canary_is_said_and_counted_and_the_red_teams_rounds_go_on(tmp_path, setting, monkeypatch, where):
    """M6 (the review): an error in the canary's segment, with its stack up or before anything started, never
    ends the red team's night: it is said and counted in the report, what the canary started is taken down
    before the red team's own `up`, and the rounds run under the one stop."""
    state, timeline, cards = setting
    monkeypatch.setenv("FAKE_CANARY_BREAK", where)
    done = _night(tmp_path, 30, "auto")
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    kind = "RuntimeError" if where == "target" else "CaseRefused"
    assert report["canary"] == {"run": False, "error": kind} and report["canary_errors"] == 1, report.get("canary")
    assert f"quality: the canary broke ({kind})" in out and "made-up" not in out
    assert report["summary"]["rounds"] >= 1 and report["stopped"] == "at the stop time"
    ups = [_override(e["args"]) for e in timeline() if "up" in e["args"]]
    if where == "target":
        assert ups[0] == "quality" and "redteam" in ups
        quality_down = next(e for e in timeline() if "down" in e["args"] and _override(e["args"]) == "quality")
        first_redteam_up = next(e for e in timeline() if "up" in e["args"] and _override(e["args"]) == "redteam")
        assert quality_down["t"] < first_redteam_up["t"]                                 # nothing of it left
    else:
        assert set(ups) == {"redteam"}                     # decided before anything of the canary was started
    assert state.read_text() == "down"


def test_skip_runs_no_canary(tmp_path, setting):
    state, timeline, cards = setting
    done = _night(tmp_path, 20, "skip")
    assert done.returncode == 0, (done.stdout + done.stderr)[-3000:]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert "canary" not in report and not cards.exists()
    assert {_override(e["args"]) for e in timeline() if "up" in e["args"]} == {"redteam"}
