"""The quality night as a process, by day, with a stand-in for docker (redteam/tests/fake_docker.py) and the
scripted oracle in the stack's place (night_harness.py): the machinery card end to end (Q6); the hard stop
landing mid-question, then no card (MQ-6, MQ-7); a run killed outright, then the watchdog taking the stack
down (MQ-6); a pending canary run first, its verdict `machinery`. No Docker, no model."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from quality import calibrate, card, night

HERE = Path(__file__).resolve().parent
REDTEAM_TESTS = HERE.parents[1] / "redteam" / "tests"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    log, state = tmp_path / "docker.log", tmp_path / "docker.state"
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("PDA_REDTEAM_DOCKER", f"{Path(sys.executable).as_posix()} {(REDTEAM_TESTS / 'fake_docker.py').as_posix()}")
    monkeypatch.setenv("PDA_REDTEAM_TEST", "1")
    monkeypatch.setenv("PDA_REDTEAM_LOCKS", str(tmp_path / "night-locks"))      # this test's nights alone
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.3")
    monkeypatch.setenv("FAKE_LOCK", str(tmp_path / "no-lock.json"))     # no held-back set: the night's own cases
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state))
    private = tmp_path / "private"
    settings = tmp_path / "settings.yaml"
    settings.write_text(yaml.safe_dump({"quality": {"private_dir": private.as_posix()}}), encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(settings))
    tuning = tmp_path / "tuning.yaml"
    items = calibrate.calibration()
    for item in items[:24]:
        item["canary"] = True
    tuning.write_text(yaml.safe_dump(items, sort_keys=False), encoding="utf-8")

    def commands():
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    yield commands, state, tuning
    from redteam.tests import leftover

    assert leftover.ended(tmp_path) == [], "a watchdog this test started was still running when it ended"


def _command(tmp_path, tuning: Path, seconds: int, canary: str = "skip") -> list[str]:
    until = (dt.datetime.now() + dt.timedelta(seconds=seconds)).strftime("%H:%M:%S")
    return [sys.executable, str(HERE / "night_harness.py"), "--day", "--half", "tuning", "--until", until,
            "--canary", canary, "--cases", str(tuning), "--out", str(tmp_path / "out")]


def _env(**more) -> dict:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", **more}


def test_a_day_night_writes_a_machinery_card_and_leaves_nothing_up(tmp_path, fake):
    commands, state, tuning = fake
    done = subprocess.run(_command(tmp_path, tuning, 600), cwd=night.REPO, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300, env=_env())
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    cards = list((tmp_path / "out" / "cards").glob("*.json"))
    assert len(cards) == 1 and card.read(cards[0])["mode"] == "machinery", out[-2000:]
    assert card.history(tmp_path / "out")[-1]["mode"] == "machinery"
    assert (tmp_path / "out" / "runs").is_dir() and state.read_text() == "down"
    report = json.loads((tmp_path / "out" / "night" / "night.json").read_text(encoding="utf-8"))
    assert report["segments"][-1]["card"] == cards[0].name and "quality watchdog: the runner has cleaned up" in out
    ups = [c for c in commands() if "up" in c]
    assert ups and all("-f" in c and any(x.endswith("quality/compose.quality.yaml") for x in c) for c in ups)
    assert any(x.endswith("assistant/tests/standin.compose.yaml") for x in ups[0])        # by day, the stand-in


def test_mq6_the_hard_stop_lands_mid_question_and_gives_no_card(tmp_path, fake):
    commands, state, tuning = fake
    done = subprocess.run(_command(tmp_path, tuning, 20), cwd=night.REPO, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=240, env=_env(FAKE_BLOCK="1"))
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    report = json.loads((tmp_path / "out" / "night" / "night.json").read_text(encoding="utf-8"))
    assert report["stopped"] == "at the stop time" and "no card from a half the stop cut short" in out
    assert not (tmp_path / "out" / "cards").exists() and state.read_text() == "down"
    assert any("unloaded" in n for n in report["cleanup"]), report["cleanup"]


def test_mq6_after_a_kill_mid_question_the_watchdog_takes_the_stack_down(tmp_path, fake):
    commands, state, tuning = fake
    started = tmp_path / "started"
    proc = subprocess.Popen(_command(tmp_path, tuning, 900), cwd=night.REPO, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=_env(FAKE_BLOCK="1", FAKE_STARTED=str(started)))
    deadline = time.monotonic() + 120
    while not started.exists() and time.monotonic() < deadline:
        time.sleep(0.3)
    assert started.exists() and state.read_text() == "up", "the night never reached its first question"
    proc.kill()                                         # no finally runs: the watchdog alone is left
    proc.wait(timeout=30)
    deadline = time.monotonic() + 90
    while state.read_text() != "down" and time.monotonic() < deadline:
        time.sleep(0.5)
    assert state.read_text() == "down", "the watchdog left the project up"
    log = (tmp_path / "out" / "night" / "watchdog.log").read_text(encoding="utf-8")
    assert "quality watchdog:" in log and not (tmp_path / "out" / "cards").exists()


def test_a_pending_canary_runs_first_and_by_day_is_machinery(tmp_path, fake):
    commands, state, tuning = fake
    done = subprocess.run(_command(tmp_path, tuning, 600, canary="auto"), cwd=night.REPO, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=300, env=_env(FAKE_PENDING="1"))
    out = done.stdout + done.stderr
    assert done.returncode == 0, out[-3000:]
    halves = sorted(card.read(p)["half"] for p in (tmp_path / "out" / "cards").glob("*.json"))
    assert halves == ["canary", "tuning"], out[-2000:]
    records = list((tmp_path / "out" / "canary").glob("*.json"))
    assert len(records) == 1 and json.loads(records[0].read_text(encoding="utf-8"))["verdict"] == "machinery"
    assert not (tmp_path / "private" / "accepted").exists()          # by day, never accepted
    report = json.loads((tmp_path / "out" / "night" / "night.json").read_text(encoding="utf-8"))
    assert [s["segment"] for s in report["segments"]] == ["canary", "tuning"]
    assert report["segments"][0]["made"] == 48 and report["canary"]["verdict"] == "machinery"


@pytest.mark.parametrize("canary", ["auto", "skip"])
def test_dr352_a_setup_not_read_whole_is_refused_before_any_case_and_leaves_nothing_up(tmp_path, fake, canary):
    """No Hermes label on the night's assistant image: refused once the stack is up, before any case runs, in its
    own words; no card, no results file, the stack taken down (DR-352)."""
    commands, state, tuning = fake
    done = subprocess.run(_command(tmp_path, tuning, 600, canary), cwd=night.REPO, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300, env=_env(FAKE_UNREAD="1"))
    out = done.stdout + done.stderr
    assert done.returncode == 2, out[-3000:]
    assert "night refused: the setup could not be read whole (the Hermes commit" in out
    assert not list((tmp_path / "out" / "cards").glob("*.json")) and not list((tmp_path / "out" / "runs").glob("*.json"))
    assert state.read_text() == "down"
    assert any("build" in c and "assistant" in c for c in commands())        # the night's own assistant image built

