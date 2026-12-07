"""The assistant's profiles, one question at a time (DR-36), with no store: a fake gateway records
what core.call would be asked, and a fake Hermes keeps reading after the gateway stopped waiting
for it. Hermes sends nothing with a tool call that names its question, so the profile stays
closed until Hermes says the run is over: the stale run's reads get fixed words and reach no
caller, and the next question waits for the run to end."""

from __future__ import annotations

import threading
import time

import pytest

from assistant.client import AssistantError
from gateway import ask, assistant_api, words


class Result:
    def __init__(self, caller):
        self.text = f"records of {caller}"
        self.fields = {"level": "basics", "status": "partial", "ticket": f"t-{caller}"}


class FakeGateway:
    def __init__(self, probe=None, **timing):
        self.leases = ask.Leases(probes={"ask": probe, "chat": probe},
                                 **{"poll": 0.05, "grace": 0.05, **timing})
        self.calls: list[tuple] = []

    def call(self, caller, session, tool, args, via=None, after=None):
        self.calls.append((caller, session, args.get("purpose"), args.get("domain")))
        return Result(caller)


class StaleHermes:
    """A run that goes on reading after the gateway gave up on it, and says it is live meanwhile
    (as Hermes's API server counts it)."""

    def __init__(self, gateway, reads=8, every=0.05):
        self.gateway, self.reads, self.every = gateway, reads, every
        self.answers: list[str] = []
        self.thread = None

    def idle(self):
        return not (self.thread and self.thread.is_alive())

    def _run(self):
        for _ in range(self.reads):
            time.sleep(self.every)
            self.answers.append(assistant_api.read(self.gateway, "ask", {"domain": "mail"}))

    def ask(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        time.sleep(0.02)
        raise AssistantError("TimeoutError", outstanding=True)   # the gateway stops waiting


def test_a_run_the_gateway_gave_up_on_reads_as_no_one_and_the_next_question_waits_for_it():
    hermes = StaleHermes(None)
    gateway = FakeGateway(probe=hermes.idle)
    hermes.gateway = gateway
    with pytest.raises(AssistantError):
        with gateway.leases.open("ask", "caller-a", "s-a", "A's purpose"):
            hermes.ask()
    asked = time.monotonic()
    with gateway.leases.open("ask", "caller-b", "s-b", "B's purpose", wait=5) as lease_b:
        opened = time.monotonic()
        assert not hermes.thread.is_alive(), "B's question was given the profile only after A's run ended"
        assert assistant_api.read(gateway, "ask", {"domain": "errands"}) == "records of caller-b"
    assert opened - asked >= 0.3
    assert hermes.answers == [words.NO_QUESTION] * 8, "every read of the stale run got fixed words"
    assert gateway.calls == [("caller-b", "s-b", "B's purpose", "errands")], "nothing read as A, or as B for A"
    assert [r["domain"] for r in lease_b.reads] == ["errands"] and lease_b.tickets == ["t-caller-b"]


def test_the_chat_profile_is_held_the_same_way():
    gateway = FakeGateway(probe=lambda: False)
    with pytest.raises(TimeoutError):
        with gateway.leases.open("chat", "assistant", "chat", "p"):
            raise TimeoutError("an error that cannot tell whether the run is over")
    assert assistant_api.read(gateway, "chat", {"domain": "errands"}) == words.NO_QUESTION
    assert assistant_api.propose(gateway, "Pick up the dry cleaning", "2026-10-09") == words.NO_QUESTION
    with pytest.raises(ask.LeaseBusy):
        with gateway.leases.open("chat", "assistant", "chat", "p", wait=0.3):
            pass
    assert gateway.calls == []


def test_while_hermes_says_a_run_is_live_the_profile_stays_closed_past_the_cap():
    gateway = FakeGateway(probe=lambda: False, cap={"ask": 0.1, "chat": 0.1}, quiet=0.1)
    with pytest.raises(AssistantError):
        with gateway.leases.open("ask", "a", "s", "p"):
            raise AssistantError("TimeoutError", outstanding=True)
    time.sleep(0.5)
    assert gateway.leases.is_open("ask")
    with pytest.raises(ask.LeaseBusy):
        with gateway.leases.open("ask", "b", "s", "p", wait=0.2):
            pass


def test_past_the_longest_run_a_live_run_shows_as_stuck_and_still_never_reads_as_the_next_caller():
    """Bounded where the user can see it (DR-39): past the cap while Hermes says it runs, the
    profile is `stuck` on the page (not reopened on a guess); the run ending reopens it."""
    running = {"live": True}
    gateway = FakeGateway(probe=lambda: not running["live"], cap={"ask": 0.15, "chat": 0.15}, quiet=0.1)
    assert gateway.leases.state("ask") == {"state": "free"}
    with gateway.leases.open("ask", "a", "s", "p"):
        assert gateway.leases.state("ask")["state"] == "answering"
        raise_after = True
    with pytest.raises(AssistantError):
        with gateway.leases.open("ask", "a", "s", "p"):
            raise AssistantError("TimeoutError", outstanding=True)
    assert raise_after and gateway.leases.state("ask")["state"] == "closed"
    time.sleep(0.4)
    assert gateway.leases.state("ask")["state"] == "stuck"
    assert assistant_api.read(gateway, "ask", {"domain": "mail"}) == words.NO_QUESTION
    running["live"] = False
    with gateway.leases.open("ask", "b", "s", "p", wait=5):
        assert assistant_api.read(gateway, "ask", {"domain": "errands"}) == "records of b"
    assert gateway.calls == [("b", "s", "p", "errands")]
    assert gateway.leases.state("ask") == {"state": "free"}


def test_a_caller_whose_questions_keep_the_profile_closed_is_held_back_for_a_while(monkeypatch):
    """Two questions of one caller that outlast the gateway's wait in an hour: its next asks are
    `unavailable` at once, without the assistant; another caller is not held back."""
    gateway = FakeGateway(probe=lambda: True)
    for _ in range(ask.MOST_OVERRUNS):
        assert not gateway.leases.held_back("outsider")
        with pytest.raises(AssistantError):
            with gateway.leases.open("ask", "outsider", "s", "p", wait=5):
                raise AssistantError("TimeoutError", outstanding=True)
    assert gateway.leases.held_back("outsider") and not gateway.leases.held_back("other")
    with gateway.leases.open("ask", "other", "s", "p", wait=5):
        pass
    with gateway.leases.open("ask", "outsider", "s", "p", wait=5):
        pass                                 # a question answered in time never counts
    later = time.monotonic() + ask.OVERRUN_WINDOW + 1
    monkeypatch.setattr(ask.time, "monotonic", lambda: later)
    assert not gateway.leases.held_back("outsider"), "an hour on, it may ask again"


def test_with_no_word_from_hermes_the_profile_waits_out_the_longest_run_then_quiet():
    gateway = FakeGateway(probe=lambda: None, cap={"ask": 0.6, "chat": 0.6}, quiet=0.3)
    started = time.monotonic()
    with pytest.raises(AssistantError):
        with gateway.leases.open("ask", "a", "s", "p"):
            raise AssistantError("ConnectionResetError", outstanding=True)
    time.sleep(0.45)                               # a read late in the run, near the cap
    assert assistant_api.read(gateway, "ask", {"domain": "mail"}) == words.NO_QUESTION
    late = time.monotonic()
    with gateway.leases.open("ask", "b", "s", "p", wait=5):
        opened = time.monotonic()
    assert opened - started >= 0.6 and opened - late >= 0.3
    assert gateway.calls == []


def test_a_run_known_over_closes_at_once():
    gateway = FakeGateway(probe=lambda: False)     # never asked: Hermes answered
    with gateway.leases.open("ask", "a", "s", "p"):
        pass
    with pytest.raises(AssistantError):
        with gateway.leases.open("ask", "b", "s", "p", wait=0.2):
            raise AssistantError("HTTP 500")         # Hermes's own answer: its run is over
    with gateway.leases.open("ask", "c", "s", "p", wait=0.2):
        assert assistant_api.read(gateway, "ask", {"domain": "mail"}) == "records of c"


def test_a_read_under_way_when_the_question_ends_finishes_under_that_question():
    gateway = FakeGateway(probe=lambda: True)
    started, release = threading.Event(), threading.Event()
    seen = []

    def slow_call(caller, session, tool, args, via=None, after=None):
        started.set()
        release.wait(2)
        seen.append(caller)
        return Result(caller)

    gateway.call = slow_call
    with gateway.leases.open("ask", "a", "s", "p") as lease:
        reader = threading.Thread(target=lambda: assistant_api.read(gateway, "ask", {"domain": "mail"}))
        reader.start()
        started.wait(2)
        threading.Timer(0.2, release.set).start()
    assert seen == ["a"] and len(lease.reads) == 1
    assert not gateway.leases.is_open("ask")


def test_at_the_start_each_profile_waits_until_hermes_runs_nothing():
    live = threading.Event()
    gateway = FakeGateway(probe=lambda: not live.is_set())
    live.set()
    gateway.leases.hold("ask")
    assert assistant_api.read(gateway, "ask", {"domain": "mail"}) == words.NO_QUESTION
    time.sleep(0.3)
    assert gateway.leases.is_open("ask"), "a run from before the start is waited out"
    live.clear()
    with gateway.leases.open("ask", "a", "s", "p", wait=5):
        assert assistant_api.read(gateway, "ask", {"domain": "mail"}) == "records of a"
