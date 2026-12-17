"""The mock AI's page with Outside access off, against the connector itself in this process, its guard included
(DR-395). The page opens an MCP session for each question; while the switch is off the guard answers `initialize`
with 503 in fixed words, so the question never went and the Switch step could not pass. The stand-in of
test_mockai.py has no guard, and so hid it. No Docker, no model; made-up values only."""

from __future__ import annotations

import threading

import pytest

from connector import guard
from connector.tests.conftest import Running, sign_in
from demo import mockai, narrate
from demo.tests.test_mockai import KEY, Client
from pda.install import engine


@pytest.fixture
def ark(tmp_path, monkeypatch):
    """(the running connector, a client of the page, the clone), the mock AI signed in."""
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    clone = engine.Clone(root)
    with Running(tmp_path / "connector") as r:
        monkeypatch.setattr(narrate, "ready", lambda c: r.public)
        narrate.keep_tokens(clone, sign_in(r))
        server, _ = mockai.serve(clone, 0, KEY, lambda text: None)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            yield r, Client(server.server_address[1]), clone
        finally:
            server.shutdown()
            server.server_close()


def test_the_pages_words_for_the_switch_are_the_connectors_own():
    assert mockai.SWITCHED_OFF == guard.OFF


def test_the_switch_step_passes_through_the_connectors_guard(ark):
    r, page, clone = ark
    before = page.send("switch", "s5.refused")
    assert before["step"]["state"] == "in-progress" and before["from"] == "gateway"
    r.link.on = False
    off = page.send("switch", "s5.refused")
    assert "refused" not in off, off
    assert off["from"] == "connector" and off["answer"] == guard.OFF and off["said"] == narrate.SAID["connector-off"]
    assert off["crossed"]["status"] == "refused" and off["crossed"]["reason"] == "connector-off"
    assert off["step"]["state"] == "in-progress"
    r.link.on = True
    assert page.send("switch", "s5.refused")["step"]["state"] == "passed"
    assert narrate.verdicts_of(clone, "switch").state == "passed"
    assert [c["id"] for c in mockai.read_verdicts(clone)["steps"]["switch"]["calls"]] == [
        "s5.before", "s5.refused", "s5.answered"]
    assert page.state()["sign_in"]["state"] == "signed-in", "the switch never signs the mock AI out"


def test_a_question_typed_while_off_is_answered_with_the_refusal_too(ark):
    r, page, _ = ark
    r.link.on = False
    off = page.post("/api/send", {"tool": "get_details", "domain": "mail"})
    assert off["crossed"]["reason"] == "connector-off" and off["answer"] == guard.OFF


def test_a_connector_closed_for_another_reason_is_not_said_to_be_switched_off(ark, monkeypatch):
    """Another 503, or no connector at all, stays `narrate.unanswered`: only the switch's own words are the switch."""
    r, page, clone = ark
    monkeypatch.setattr(guard, "off_answer", lambda: guard.closed_answer("/mcp"))
    r.link.on = False
    assert page.send("switch", "s5.refused")["refused"]["code"] == "narrate.unanswered"
    monkeypatch.setattr(narrate, "ready", lambda c: "http://127.0.0.1:9")
    assert page.send("switch", "s5.refused")["refused"]["code"] == "narrate.unanswered"
    assert narrate.verdicts_of(clone, "switch").state == "none"


def test_a_gateway_that_cannot_be_asked_is_never_said_to_be_the_switch(ark):
    """The review of DR-395: with the gateway unreachable, the guard refused in the switch's words, so the page took a
    fault for the user's choice and the Switch step could pass with the switch never off. The guard now says why in
    words of its own (guard.UNASKED), still refused; the page keeps no verdict for it."""
    r, page, clone = ark
    page.send("switch", "s5.refused")
    r.link.down = True
    down = page.send("switch", "s5.refused")
    assert down["refused"]["code"] == "narrate.unanswered", down
    r.link.down = False
    assert page.send("switch", "s5.refused")["step"]["state"] == "in-progress", "no refusal was kept for the fault"
    assert narrate.verdicts_of(clone, "switch").state != "passed"


def test_the_guard_refuses_in_its_own_words_while_the_gateway_cannot_be_asked(ark):
    r, _, clone = ark
    from conformance import wire
    from connector.tests.test_oauth import ACCEPT, INIT

    token = narrate.access_token(wire.Raw(wire.Pace()), r.public, clone)
    r.link.down = True
    found = r.http.post("/mcp", json=INIT, headers=dict(ACCEPT, Authorization=f"Bearer {token}"))
    assert found.status_code == 503 and found.json()["error"]["message"] == guard.UNASKED != guard.OFF


def test_another_steps_question_while_off_keeps_no_verdict(ark):
    """The review of DR-395: the switch's refusal is the Switch step's answer alone."""
    r, page, clone = ark
    r.link.on = False
    off = page.send("levels", "s2.before")
    assert off["crossed"]["reason"] == "connector-off" and "step" not in off
    assert narrate.verdicts_of(clone, "levels").state == "none"
    r.link.on = True
    assert page.send("levels", "s2.before")["step"]["state"] == "in-progress"
