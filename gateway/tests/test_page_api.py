"""The page listener: only a peer it trusts with this start's token gets an answer; cards are listed,
answered once (Send once / Not this time), and taken for their notice once; a caller's levels and
switch change through it, in force on the caller's next call (PDA-19) and logged; the log reads
newest first. S2's gateway half (docs/scenarios.md): Email from basics to summary, the next get_details uses it, and
the log shows both answers with their rules."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from gateway import page_api
from gateway.tests.conftest import details
from gateway.tests.test_tickets import PHONE, contact_ticket, phone_errand  # noqa: F401 - the fixture

TOKEN = "made-up-page-token-for-tests"


@pytest.fixture
def listener(gateway):
    server = page_api.PageListener(("127.0.0.1", 0), gateway, TOKEN, trusted_peers=("127.0.0.1",))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def call(server, method, path, body=None, token=TOKEN):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    out = (resp.status, json.loads(resp.read() or b"null"))
    conn.close()
    return out


def test_no_token_a_wrong_token_and_an_untrusted_peer_are_refused(gateway, listener):
    assert call(listener, "GET", "/v1/health", token=None) == (401, {"error": "no-token"})
    assert call(listener, "GET", "/v1/page/cards", token="not-it")[0] == 401
    assert call(listener, "GET", "/v1/health") == (200, {"ok": True, "mode": "own"})
    elsewhere = page_api.PageListener(("127.0.0.1", 0), gateway, TOKEN, trusted_peers=("10.0.0.9",))
    threading.Thread(target=elsewhere.serve_forever, daemon=True).start()
    try:
        assert call(elsewhere, "GET", "/v1/health") == (403, {"error": "not-the-page"})
    finally:
        elsewhere.shutdown()
        elsewhere.server_close()


def test_cards_are_listed_answered_once_and_taken_for_notice_once(gateway, caller, connect, listener,
                                                                  phone_errand):  # noqa: F811
    name, result = contact_ticket(gateway, caller)
    status, listed = call(listener, "GET", "/v1/page/cards?state=waiting")
    card = next(c for c in listed["cards"] if c["ticket"] == result.fields["ticket"])
    assert status == 200 and card["caller"] == name and f"[phone]: {PHONE}" in card["value"][0]["text"]
    assert call(listener, "GET", f"/v1/page/cards/{card['card']}")[1]["card"] == card["card"]
    claimed = call(listener, "POST", "/v1/page/cards/claim", {})[1]["cards"]
    assert card["card"] in claimed and card["card"] not in call(listener, "POST", "/v1/page/cards/claim", {})[1]["cards"]
    path = f"/v1/page/cards/{card['card']}/answer"
    assert call(listener, "POST", path, {"answer": "always"}) == (400, {"error": "bad-request"})
    status, answered = call(listener, "POST", path, {"answer": "send-once"})
    assert status == 200 and answered["state"] == "approved"
    assert call(listener, "POST", path, {"answer": "not-this-time"}) == (409, {"error": "answered"})
    assert call(listener, "GET", "/v1/page/cards/c-" + "z" * 22) == (404, {"error": "not-found"})
    assert gateway.call(name, "s-default", "get_answer", {"ticket": result.fields["ticket"]}).status == "released"


def test_s2_a_level_change_is_used_by_the_next_call_and_both_answers_are_in_the_log(gateway, caller, listener):
    name = caller(mail=("basics", "ask"))
    before = details(gateway, name, domain="mail", period="week", purpose="catching up")
    assert before.fields["level"] == "basics"
    entry = next(c for c in call(listener, "GET", "/v1/page/domains")[1]["callers"] if c["caller"] == name)
    assert entry["levels"]["mail"] == {"level": "basics", "beyond": "ask"} and entry["contract"] == f"{name}@1"
    status, changed = call(listener, "PATCH", f"/v1/page/callers/{name}", {"levels": {"mail": {"level": "summary"}}})
    assert status == 200 and changed["contract"] == f"{name}@2" and changed["levels"]["mail"]["level"] == "summary"
    after = details(gateway, name, domain="mail", period="week", purpose="catching up")
    assert after.fields["level"] == "summary" and after.fields["contract"] == f"{name}@2"
    entries = [e for e in call(listener, "GET", "/v1/page/log?most=200")[1]["entries"] if e["caller_id"] == name]
    assert [(e["tool"], e["rule"], e["level"]) for e in entries] == [
        ("get_details", "mail: summary, beyond ask", "summary"),
        ("levels", "mail: summary, beyond ask; calendar: summary, beyond ask; errands: summary, beyond ask", None),
        ("get_details", "mail: basics, beyond ask", "basics")], "newest first, each with the rule it used"
    assert entries[0]["log_id"] > entries[2]["log_id"] and "text" in entries[0]["crossed"]
    older = call(listener, "GET", f"/v1/page/log?before={entries[1]['log_id']}&most=1")[1]["entries"]
    assert [e["log_id"] for e in older] == [entries[2]["log_id"]]


def test_a_caller_switched_off_on_the_page_is_refused_next_and_bad_changes_are_refused(gateway, caller, listener):
    name = caller()
    assert call(listener, "PATCH", f"/v1/page/callers/{name}", {"on": False})[1]["on"] is False
    assert details(gateway, name, domain="errands").fields["reason"] == "caller-off"
    assert call(listener, "PATCH", f"/v1/page/callers/{name}", {"on": True})[1]["on"] is True
    assert details(gateway, name, domain="errands").status == "ok"
    for bad in ({"levels": {"mail": {"level": "everything"}}}, {"levels": {"post": {"level": "full"}}},
                {"on": "yes"}, {}, {"levels": {"mail": {"level": "full"}}, "kind": "local"}):
        assert call(listener, "PATCH", f"/v1/page/callers/{name}", bad)[0] == 400, bad
    assert call(listener, "PATCH", "/v1/page/callers/nobody-here", {"on": False})[0] == 404
    assert call(listener, "GET", "/v1/page/domains")[1]["connector"] == {"set_up": False, "switch": None}


def test_the_bind_address_of_a_name_is_what_it_resolves_to():
    assert page_api.bind_address("127.0.0.1") == "127.0.0.1"
    assert page_api.bind_address("gateway-for-page", resolver=lambda name: "172.30.0.2") == "172.30.0.2"
