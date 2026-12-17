"""A mock AI step finished while the tour was paused (DR-394). More than RESUME_AFTER after a step was given, a plain
`tour` gives it again; it stamped the step anew as it did, so the gate (DR-325) took verdicts that had passed in the
pause for an earlier attempt's, and held the step back. Its fixtures are test_tour.py's."""

from __future__ import annotations

import datetime

import pytest

from pda.install import tour_run
from pda.install.tests.test_tour import _kept, _tour_json, agent, at_sign_in, codes_of, running  # noqa: F401


@pytest.fixture
def paused(at_sign_in, monkeypatch):  # noqa: F811
    """The sign-in step given, and the user back later than RESUME_AFTER."""
    later = datetime.datetime.now(datetime.timezone.utc) + tour_run.RESUME_AFTER + datetime.timedelta(minutes=1)
    monkeypatch.setattr(tour_run, "_now", lambda: later)
    return at_sign_in


def test_a_step_whose_verdicts_passed_in_the_pause_is_done(paused, capsys):
    _kept(paused, "sign-in")
    env = agent(capsys, "tour")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels", env["findings"]
    assert "sign-in" in env["data"]["done"] and env["data"]["resumed"] is False


def test_a_step_not_finished_in_the_pause_is_given_again_and_then_passes(paused, capsys):
    back = agent(capsys, "tour")
    assert back["data"]["step"]["id"] == "sign-in" and back["data"]["resumed"] is True
    assert "sign-in" not in back["data"]["done"] and "tour.step-unfinished" not in codes_of(back)


def test_a_step_that_failed_in_the_pause_is_given_again(paused, capsys):
    _kept(paused, "sign-in", found=[("narrate.lapsed", {"step": "sign-in"})], exit_code=1)
    back = agent(capsys, "tour")
    assert back["data"]["step"]["id"] == "sign-in" and "sign-in" not in back["data"]["done"]


def test_a_pass_kept_before_the_step_was_given_still_does_not_count_after_a_pause(paused, capsys, monkeypatch):
    from demo import narrate

    given = datetime.datetime.fromisoformat(_tour_json(paused)["given"]).timestamp()
    monkeypatch.setattr(narrate, "verdicts_of",
                        lambda clone, step: narrate.Verdict(step, "passed", at=int(given) - 600))
    back = agent(capsys, "tour")
    assert back["data"]["step"]["id"] == "sign-in" and "sign-in" not in back["data"]["done"]


def test_a_step_finished_after_the_user_said_done_for_now_is_done(at_sign_in, capsys):  # noqa: F811
    agent(capsys, "tour", "--end")
    _kept(at_sign_in, "sign-in")
    env = agent(capsys, "tour")
    assert env["data"]["step"]["id"] == "levels" and "sign-in" in env["data"]["done"]


def _a_little_later(monkeypatch, minutes: int) -> None:
    later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
    monkeypatch.setattr(tour_run, "_now", lambda: later)


def test_skipping_another_step_keeps_this_steps_pass(at_sign_in, capsys, monkeypatch):  # noqa: F811
    _kept(at_sign_in, "sign-in")
    _a_little_later(monkeypatch, 5)
    assert agent(capsys, "tour", "--skip", "switch")["data"]["step"]["id"] == "sign-in"
    env = agent(capsys, "tour")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels" and "sign-in" in env["data"]["done"]


def test_repeating_another_step_keeps_this_steps_pass(at_sign_in, capsys, monkeypatch):  # noqa: F811
    _kept(at_sign_in, "sign-in")
    _a_little_later(monkeypatch, 5)
    agent(capsys, "tour", "--repeat", "welcome")
    assert agent(capsys, "tour")["data"]["step"]["id"] == "sign-in", "back where the tour stood"
    env = agent(capsys, "tour")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels" and "sign-in" in env["data"]["done"]
