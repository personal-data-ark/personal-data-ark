"""The connector's side of the gateway (stage H, DR-42 to DR-44), over the tests' store: the
connector listener refuses a request without the shared secret or from another peer; a consent
card is raised inside the enrolment window alone; a call through the connector is answered as the
caller the connector names, outside callers alone, and refused `connector-off` while the switch is
off or a spike closed it; the page turns the switch, opens the window, reopens and signs out, each
logged. The listener serves the connector's own caller alone; the window holds one consent card
(raising it closes the window, answering it too); a call of a sign-in begun before the user's
sign-out is refused; refusal reports are bounded in the log. And S5 end to end: a signed-in caller
through the real connector, the switch off (refused in fixed words), on again (answered), both in
the log; an ask under way when the switch goes off is refused once the model answers, and
get_answer is refused while off. Made-up values only."""

from __future__ import annotations

import datetime as dt
import http.client
import json
import re
import threading
from urllib.parse import parse_qs, urlparse

import pytest

from gateway import connector_api, outside, page_api, words
from gateway.tests.conftest import ANCHOR, NOW, ZONE, details

SECRET = "made-up-connector-secret-for-tests-0123456789"
PAGE_TOKEN = "made-up-page-token-for-tests"


@pytest.fixture(autouse=True)
def switch_on_after(connect):
    yield
    with connect() as conn:
        conn.execute("update gateway.connector set is_on = true, closed_at = null, refused = 0, "
                     "signed_out_at = null where one")
        conn.commit()


def _serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def door(gateway):
    gateway.connector_set_up = True
    # The settings' connector.caller: each test enrols the caller(s) it made (door.callers.add).
    server = _serve(connector_api.ConnectorListener(("127.0.0.1", 0), gateway, SECRET, trusted_peers=("127.0.0.1",),
                                                    callers=()))
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def page(gateway):
    server = _serve(page_api.PageListener(("127.0.0.1", 0), gateway, PAGE_TOKEN, trusted_peers=("127.0.0.1",)))
    yield server
    server.shutdown()
    server.server_close()


def send(server, method, path, body=None, token=SECRET):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=30)
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
    conn.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=headers)
    resp = conn.getresponse()
    out = resp.status, json.loads(resp.read() or b"null")
    conn.close()
    return out


def last_entries(connect, most=6):
    with connect() as conn:
        return conn.execute("select tool, status, caller_id, crossed from gateway.log order by log_id desc limit %s",
                            (most,)).fetchall()


def test_without_the_secret_or_from_another_peer_nothing_is_reached(gateway, door):
    assert send(door, "POST", "/v1/connector/state", {}, token=None) == (401, {"error": "no-secret"})
    assert send(door, "POST", "/v1/connector/call", {"caller": "x", "session": "s-12345678", "tool": "ask"},
                token="not-the-secret")[0] == 401
    elsewhere = _serve(connector_api.ConnectorListener(("127.0.0.1", 0), gateway, SECRET,
                                                       trusted_peers=("10.0.0.9",)))
    try:
        assert send(elsewhere, "POST", "/v1/connector/state", {}) == (403, {"error": "not-the-connector"})
    finally:
        elsewhere.shutdown()
        elsewhere.server_close()
    status, state = send(door, "POST", "/v1/connector/state", {})
    assert status == 200 and state["on"] is True and state["window"] == 0


def test_a_consent_card_is_raised_inside_the_window_alone(gateway, door, caller, connect):
    name, local = caller(), caller(kind="local")
    door.callers.update({name, local})
    ask = {"caller": name, "client": "https://claude.ai/oauth/mcp-oauth-client-metadata",
           "redirect": "https://claude.ai/api/mcp/auth_callback", "code": "K7Q2MX"}
    assert send(door, "POST", "/v1/connector/consent", ask) == (409, {"error": "window-shut"})
    ask["pairing"] = gateway.window.open()
    assert send(door, "POST", "/v1/connector/consent", dict(ask, caller=local)) == (403, {"error": "not-outside"})
    status, found = send(door, "POST", "/v1/connector/consent", ask)
    assert status == 200
    assert send(door, "POST", "/v1/connector/consent-state", {"card": found["card"]}) == (200, {"state": "waiting"})
    with connect() as conn:
        card = page_api.cards.view(conn, found["card"])
    assert (card["kind"], card["caller"], card["code"], card["client"]) == ("consent", name, "K7Q2MX", ask["client"])
    assert card["pairing"] == ask["pairing"]


def test_the_window_raises_a_card_only_for_its_pairing_code(gateway, door, page, caller):
    """Stage I's step 0 (DR-42): an outside poller without the code the user's page shows raises
    nothing, and the window stays open for the user's own sign-in."""
    name = caller()
    door.callers.add(name)
    ask = {"caller": name, "client": "https://claude.ai/oauth/mcp-oauth-client-metadata",
           "redirect": "https://claude.ai/api/mcp/auth_callback", "code": "K7Q2MX"}
    opened = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]
    pairing = opened["pairing"]
    assert re.fullmatch(r"[0-9]{8}", pairing) and send(page, "GET", "/v1/page/connector",
                                                       token=PAGE_TOKEN)[1]["pairing"] == pairing
    wrong = str((int(pairing) + 1) % 100_000_000).zfill(8)
    for given in ({}, {"pairing": ""}, {"pairing": wrong}, {"pairing": "12345a"}):
        assert send(door, "POST", "/v1/connector/consent", {**ask, **given}) == (403, {"error": "wrong-pairing"})
    assert send(door, "POST", "/v1/connector/consent", dict(ask, pairing=["x"]))[0] == 400
    assert gateway.window.left() > 0 and gateway.window.pairing() == pairing
    spaced = f"{pairing[:4]} {pairing[4:]}"
    assert send(door, "POST", "/v1/connector/consent", dict(ask, pairing=spaced))[0] == 200
    assert gateway.window.left() == 0 and gateway.window.pairing() is None
    assert send(page, "GET", "/v1/page/connector", token=PAGE_TOKEN)[1]["pairing"] is None
    # Reopened: a fresh code, and the earlier one no longer counts.
    again = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]["pairing"]
    if again != pairing:
        assert send(door, "POST", "/v1/connector/consent", dict(ask, pairing=pairing)) == (403, {"error": "wrong-pairing"})
    gateway.window.close()


def test_wrong_pairing_codes_from_anyone_close_the_window_and_the_page_says_why(gateway, door, page, caller,
                                                                               connect):
    """Part I's review: wrong codes were not counted by the window, so a few addresses could try
    about 1,200 codes in one opening. Now the window takes PAIRING_WRONG_MAX wrong codes in all,
    then closes (logged); the page says why, and the user's next opening has a new code."""
    name = caller()
    door.callers.add(name)
    ask = {"caller": name, "client": "https://claude.ai/oauth/mcp-oauth-client-metadata",
           "redirect": "https://claude.ai/api/mcp/auth_callback", "code": "K7Q2MX"}
    pairing = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]["pairing"]
    assert send(page, "GET", "/v1/page/connector", token=PAGE_TOKEN)[1]["window_ended"] is None
    wrong = [str((int(pairing) + k) % 100_000_000).zfill(8) for k in range(1, outside.PAIRING_WRONG_MAX + 1)]
    for given in wrong:
        refused = send(door, "POST", "/v1/connector/consent", dict(ask, pairing=given))
        assert refused == (403, {"error": "wrong-pairing"})
    # Closed: the right code no longer raises anything, and the page says it closed on wrong codes.
    assert send(door, "POST", "/v1/connector/consent", dict(ask, pairing=pairing)) == (409, {"error": "window-shut"})
    shown = send(page, "GET", "/v1/page/connector", token=PAGE_TOKEN)[1]
    assert (shown["window"], shown["pairing"], shown["window_ended"]) == (0, None, "wrong-codes")
    with connect() as conn:
        closed = conn.execute("select crossed from gateway.log where tool = 'connector' and status = 'window-closed' "
                              "order by log_id desc limit 1").fetchone()
    assert closed is not None and closed[0] == {"wrong_codes": outside.PAIRING_WRONG_MAX}
    # The user opens it again: a new code, a fresh count, the note gone.
    again = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]
    assert again["window_ended"] is None and again["pairing"]
    assert send(door, "POST", "/v1/connector/consent", dict(ask, pairing=again["pairing"]))[0] == 200
    gateway.window.close()


def test_a_call_through_the_connector_is_the_named_outside_callers_and_the_switch_refuses_it(
        gateway, door, caller, connect):
    name, local_name = caller(errands=("summary", "ask")), caller(kind="local")
    door.callers.update({name, local_name})
    body = {"caller": name, "session": "s-connector-1", "tool": "get_details",
            "arguments": {"domain": "errands", "purpose": "planning the week"}}
    status, served = send(door, "POST", "/v1/connector/call", body)
    assert status == 200 and served["fields"]["status"] == "ok" and served["fields"]["contract"].startswith(name)
    local = send(door, "POST", "/v1/connector/call", dict(body, caller=local_name))[1]
    assert local["fields"]["reason"] == "caller-off", "a local caller is never served through the connector"
    with connect() as conn:
        outside.switch(conn, False, gateway.config.clock(), gateway.config.log)
        conn.commit()
    refused = send(door, "POST", "/v1/connector/call", body)[1]
    assert refused["text"].startswith(words.REFUSED["connector-off"])
    assert words.parse_footer(refused["text"])["reason"] == "connector-off"
    assert details(gateway, name, domain="errands").fields["status"] == "ok", "the switch is the connector's alone"
    with connect() as conn:
        outside.switch(conn, True, gateway.config.clock(), gateway.config.log)
        conn.commit()
    assert send(door, "POST", "/v1/connector/call", body)[1]["fields"]["status"] == "ok"


def test_a_spike_closes_raises_a_card_and_the_users_reopen_ends_it(gateway, door, page, connect):
    status, found = send(door, "POST", "/v1/connector/spike", {"refused": 50})
    assert status == 200 and found["card"]
    assert send(door, "POST", "/v1/connector/spike", {"refused": 60}) == (200, {"card": None}), "one card"
    assert send(door, "POST", "/v1/connector/state", {})[1]["closed"] is True
    gateway.window.close()
    assert send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN) == (409, {"error": "closed"})
    status, answered = send(page, "POST", f"/v1/page/cards/{found['card']}/answer", {"answer": "send-once"},
                            token=PAGE_TOKEN)
    assert status == 200 and answered["kind"] == "spike" and answered["state"] == "approved"
    assert send(door, "POST", "/v1/connector/state", {})[1]["closed"] is False
    assert [r[1] for r in last_entries(connect, 3)] == ["reopened", "approved", "closed"]


def test_the_page_turns_the_switch_opens_the_window_and_signs_out_each_logged(gateway, door, page, connect):
    status, shown = send(page, "GET", "/v1/page/connector", token=PAGE_TOKEN)
    assert status == 200 and shown["set_up"] is True and shown["switch"] is True and shown["window"] == 0
    assert send(page, "PATCH", "/v1/page/connector", {"on": "no"}, token=PAGE_TOKEN)[0] == 400
    assert send(page, "PATCH", "/v1/page/connector", {"on": False}, token=PAGE_TOKEN)[1]["switch"] is False
    assert send(page, "PATCH", "/v1/page/connector", {"on": True}, token=PAGE_TOKEN)[1]["switch"] is True
    opened = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]
    assert 0 < opened["window"] <= outside.WINDOW_S
    assert send(door, "POST", "/v1/connector/state", {})[1]["window"] > 0
    assert send(page, "PATCH", "/v1/page/connector", {"window": "close"}, token=PAGE_TOKEN)[1]["window"] == 0
    signed = send(page, "PATCH", "/v1/page/connector", {"sign_out": True}, token=PAGE_TOKEN)[1]
    assert signed["signed_out_at"] and send(door, "POST", "/v1/connector/state", {})[1]["signed_out_at"]
    assert [(r[0], r[1]) for r in last_entries(connect, 5)] == [
        ("connector", "signed-out"), ("connector", "window-close"), ("connector", "window-open"),
        ("connector", "on"), ("connector", "off")]
    domains = send(page, "GET", "/v1/page/domains", token=PAGE_TOKEN)[1]
    assert domains["connector"]["set_up"] is True and domains["connector"]["switch"] is True


def test_a_refused_sign_in_is_logged_with_its_address(door, connect):
    assert send(door, "POST", "/v1/connector/refused", {"why": "mcp-401", "address": "198.51.100.4"}) == (200, {})
    tool, status, who, crossed = last_entries(connect, 1)[0]
    assert (tool, status, who) == ("connector", "refused", None)
    assert crossed == {"sign_in": "mcp-401", "address": "198.51.100.4"}
    send(door, "POST", "/v1/connector/refused", {"why": "mcp-401", "address": "<script>x</script>"})
    assert last_entries(connect, 1)[0][3]["address"] == "?", "an address alone, else ?"
    assert send(door, "POST", "/v1/connector/refused", {"why": "<b>forged</b>", "address": None})[0] == 400


def test_refusal_reports_are_bounded_in_the_log(gateway, door, connect):
    """A flood of refusals writes REFUSED_PER_MINUTE entries a minute; the rest are counted, and the
    count is written as one entry once the minute is over."""
    minute = dt.datetime(2026, 10, 5, 10, 0, 5, tzinfo=dt.timezone.utc)
    clock = {"now": minute}
    real = gateway.config.clock
    gateway.config.clock = lambda: clock["now"]
    try:
        with connect() as conn:
            before = conn.execute("select count(*) from gateway.log").fetchone()[0]
        for i in range(connector_api.REFUSED_PER_MINUTE + 30):
            assert send(door, "POST", "/v1/connector/refused", {"why": "token-401", "address": "198.51.100.7"})[0] == 200
        with connect() as conn:
            assert conn.execute("select count(*) from gateway.log").fetchone()[0] - before == \
                connector_api.REFUSED_PER_MINUTE
        clock["now"] = minute + dt.timedelta(minutes=1)
        send(door, "POST", "/v1/connector/refused", {"why": "token-401", "address": "198.51.100.7"})
        entries = last_entries(connect, 2)
        assert entries[1][3]["sign_in"] == "more" and entries[1][3]["count"] == 30
        assert entries[0][3] == {"sign_in": "token-401", "address": "198.51.100.7"}
    finally:
        gateway.config.clock = real


def test_a_finished_minutes_refusal_count_is_written_without_another_report(gateway, door, connect):
    """Stage I's step 0 (d): the count is written by the next state poll (or the timer), not only
    when a later refusal arrives; and once."""
    minute = dt.datetime(2026, 10, 5, 11, 0, 5, tzinfo=dt.timezone.utc)
    clock = {"now": minute}
    real = gateway.config.clock
    gateway.config.clock = lambda: clock["now"]
    try:
        for _ in range(connector_api.REFUSED_PER_MINUTE + 7):
            send(door, "POST", "/v1/connector/refused", {"why": "token-401", "address": "198.51.100.8"})
        assert send(door, "POST", "/v1/connector/state", {})[0] == 200
        assert last_entries(connect, 1)[0][3].get("sign_in") != "more", "the minute is not over yet"
        clock["now"] = minute + dt.timedelta(minutes=1)
        assert send(door, "POST", "/v1/connector/state", {})[0] == 200
        assert last_entries(connect, 1)[0][3] == {"sign_in": "more", "count": 7, "minute": "2026-10-05T11:00:00+00:00"}
        door.flush_refused(clock["now"])            # the timer's tick: nothing more to write
        send(door, "POST", "/v1/connector/refused", {"why": "token-401", "address": "198.51.100.8"})
        assert last_entries(connect, 2)[1][3]["count"] == 7 and last_entries(connect, 1)[0][3]["sign_in"] == "token-401"
    finally:
        gateway.config.clock = real


def test_the_listener_serves_the_connectors_own_caller_alone(gateway, door, caller):
    """A connector taken over cannot act as another outside caller: the listener serves the
    caller(s) the settings enrol for the connector, and refuses any other, for calls and cards."""
    mine, other = caller(errands=("summary", "ask")), caller(errands=("summary", "ask"))
    door.callers.add(mine)
    body = {"caller": other, "session": "s-connector-9", "tool": "get_details",
            "arguments": {"domain": "errands", "purpose": "planning"}}
    assert send(door, "POST", "/v1/connector/call", body) == (403, {"error": "not-the-connectors-caller"})
    assert send(door, "POST", "/v1/connector/call", dict(body, caller=mine))[1]["fields"]["status"] == "ok"
    gateway.window.open()
    consent = {"caller": other, "client": "https://claude.ai/oauth/mcp-oauth-client-metadata",
               "redirect": "https://claude.ai/api/mcp/auth_callback", "code": "K7Q2MX"}
    assert send(door, "POST", "/v1/connector/consent", consent) == (403, {"error": "not-the-connectors-caller"})
    assert gateway.window.left() > 0, "a refused caller does not take the window"
    gateway.window.close()


def test_the_window_holds_one_consent_card_and_answering_it_closes_the_window(gateway, door, page, caller):
    name = caller()
    door.callers.add(name)
    consent = {"caller": name, "client": "https://claude.ai/oauth/mcp-oauth-client-metadata",
               "redirect": "https://claude.ai/api/mcp/auth_callback", "code": "K7Q2MX"}
    consent["pairing"] = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]["pairing"]
    status, first = send(door, "POST", "/v1/connector/consent", consent)
    assert status == 200 and send(door, "POST", "/v1/connector/state", {})[1]["window"] == 0
    assert send(door, "POST", "/v1/connector/consent", dict(consent, code="ZZZZ99")) == (409, {"error": "window-shut"})
    # The user opens the window again while the card waits; answering the card closes it.
    send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)
    answered = send(page, "POST", f"/v1/page/cards/{first['card']}/answer", {"answer": "not-this-time"},
                    token=PAGE_TOKEN)[1]
    assert answered["state"] == "declined" and send(door, "POST", "/v1/connector/state", {})[1]["window"] == 0


def test_a_call_of_a_sign_in_begun_before_the_sign_out_is_refused(gateway, door, page, caller, connect):
    """The connector sends when the sign-in started (its code's issue); should the connector's own
    store miss the user's sign-out, the gateway refuses the call itself, and logs it."""
    name = caller(errands=("summary", "ask"))
    door.callers.add(name)
    body = {"caller": name, "session": "s-connector-2", "tool": "get_details",
            "arguments": {"domain": "errands", "purpose": "planning"}, "started": NOW.timestamp() - 60}
    assert send(door, "POST", "/v1/connector/call", body)[1]["fields"]["status"] == "ok"
    send(page, "PATCH", "/v1/page/connector", {"sign_out": True}, token=PAGE_TOKEN)
    assert send(door, "POST", "/v1/connector/call", body) == (403, {"error": "signed-out"})
    assert send(door, "POST", "/v1/connector/call", dict(body, started=None)) == (403, {"error": "signed-out"})
    tool, status, who, crossed = last_entries(connect, 1)[0]
    assert (tool, status, who, crossed) == ("connector", "refused", name, {"sign_in": "signed-out"})
    later = dict(body, started=NOW.timestamp() + 1)   # the tests' gateway clock
    assert send(door, "POST", "/v1/connector/call", later)[1]["fields"]["status"] == "ok", "a new sign-in is served"


# --- S5 end to end: the real connector before this gateway ------------------------------------------

def test_s5_the_kill_switch_through_the_connector(gateway, door, page, caller, connect, tmp_path):
    from connector.link import GatewayLink
    from connector.tests.conftest import CALLBACK, CLIENT, Running, authorize, pkce
    from connector.tests.test_oauth import call

    name = caller(errands=("summary", "ask"))
    door.callers.add(name)
    secret_file = tmp_path / "secret"
    secret_file.write_text(SECRET, encoding="ascii")
    link = GatewayLink(f"http://127.0.0.1:{door.server_address[1]}", secret_file)
    with Running(tmp_path, link=link, caller=name) as r:
        # The user opens the window on the page, the sign-in raises its card, the user allows it.
        pairing = send(page, "PATCH", "/v1/page/connector", {"window": "open"}, token=PAGE_TOKEN)[1]["pairing"]
        verifier, challenge = pkce()
        wait = authorize(r, challenge=challenge, pairing=pairing).headers["location"]
        shown = r.http.get(wait).text
        cards = send(page, "GET", "/v1/page/cards?state=waiting", token=PAGE_TOKEN)[1]["cards"]
        card = next(c for c in cards if c["kind"] == "consent" and c["code"] in shown)
        assert card["caller"] == name and card["redirect"] == CALLBACK and card["pairing"] == pairing
        send(page, "POST", f"/v1/page/cards/{card['card']}/answer", {"answer": "send-once"}, token=PAGE_TOKEN)
        code = parse_qs(urlparse(r.http.get(wait).headers["location"]).query)["code"][0]
        token = r.http.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
                                            "client_id": CLIENT, "code_verifier": verifier}).json()["access_token"]
        arguments = {"domain": "errands", "purpose": "planning the week"}
        served = call(r, token, "get_details", arguments)
        assert words.parse_footer(served)["status"] == "ok"
        # S5: off on the page: the next call is refused in fixed words; on again: answered.
        send(page, "PATCH", "/v1/page/connector", {"on": False}, token=PAGE_TOKEN)
        refused = call(r, token, "get_details", arguments)
        assert refused.startswith(words.REFUSED["connector-off"])
        assert words.parse_footer(refused)["reason"] == "connector-off" and "errand" not in refused.lower()
        asked = call(r, token, "ask", {"question": "what is due?", "purpose": "p"})
        assert asked.split("\n-- pda --")[0] == refused.split("\n-- pda --")[0], "the same words for every tool"
        send(page, "PATCH", "/v1/page/connector", {"on": True}, token=PAGE_TOKEN)
        assert words.parse_footer(call(r, token, "get_details", arguments))["status"] == "ok"
    entries = send(page, "GET", "/v1/page/log?most=20", token=PAGE_TOKEN)[1]["entries"]
    switches = [e["status"] for e in entries if e["tool"] == "connector" and e["status"] in ("on", "off")]
    assert switches[:2] == ["on", "off"], "both switches are in the log"
    through = [e for e in entries if e["caller_id"] == name and e["tool"] == "get_details"]
    assert [e["reason"] for e in through][:3] == [None, "connector-off", None]


# --- the switch and a question under way, and a ticket collected while off -----------------------

class SwitchedOffWhileAnswering:
    """The assistant in the test's process: the user turns the connector off while it answers."""

    def __init__(self, gateway_of):
        self.gateway_of, self.asked = gateway_of, 0

    def idle(self):
        return True

    def ask(self, question, purpose, today):
        self.asked += 1
        gateway = self.gateway_of()
        with gateway.config.connect() as conn:
            outside.switch(conn, False, gateway.config.clock(), gateway.config.log)
            conn.commit()
        return "Two errands are open, one due today."


def test_an_ask_under_way_when_the_switch_goes_off_is_refused_once_the_model_answers(connect, caller):
    from gateway import core

    holder = {}
    model = SwitchedOffWhileAnswering(lambda: holder["gateway"])
    gateway = holder["gateway"] = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE,
                                                           clock=lambda: NOW, assistant=model))
    gateway.leases.poll = gateway.leases.grace = 0.05
    name = caller(errands=("summary", "ask"))
    result = gateway.call(name, "s-connector-ask", "ask", {"question": "What is due?", "purpose": "planning"},
                          door="connector")
    assert model.asked == 1, "the model was asked while the switch was on"
    assert result.fields["status"] == "refused" and result.fields["reason"] == "connector-off"
    assert result.text.startswith(words.REFUSED["connector-off"]) and "errand" not in result.text.lower()


def test_get_answer_is_refused_while_the_switch_is_off(gateway, caller, connect):
    name = caller(errands=("summary", "ask"))
    with connect() as conn:
        outside.switch(conn, False, gateway.config.clock(), gateway.config.log)
        conn.commit()
    result = gateway.call(name, "s-connector-3", "get_answer", {"ticket": "t-made-up-ticket"}, door="connector")
    assert result.fields["reason"] == "connector-off" and result.text.startswith(words.REFUSED["connector-off"])
