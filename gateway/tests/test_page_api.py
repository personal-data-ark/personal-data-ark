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
    assert status == 200 and card["caller"] == name and f"[a phone]: {PHONE}" in card["value"][0]["text"]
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
    shown = call(listener, "GET", "/v1/page/domains")[1]["connector"]
    assert shown["set_up"] is False and shown["switch"] is True, "not served by this gateway; the switch as it stands"


def test_the_bind_address_of_a_name_is_what_it_resolves_to():
    assert page_api.bind_address("127.0.0.1") == "127.0.0.1"
    assert page_api.bind_address("gateway-for-page", resolver=lambda name: "172.30.0.2") == "172.30.0.2"


def test_the_mode_the_page_listener_reports_is_the_database_the_gateway_serves(life_store, gateway):
    """DR-33 rests on the health answer's mode: it is read from the served database's own mark
    (`served_mode`, what `serve` hands the listener), for each mode as `configure` picks it."""
    import argparse

    from gateway import __main__ as entry
    from store import db

    settings = life_store.settings
    for mode, key in (("demo", "store.demo_database"), ("own", "store.database")):
        args = argparse.Namespace(mode=mode, database=None, demo_database=None, today=None, anchor=None,
                                  timezone=None)
        chosen, database, user_database, _, _ = entry.configure(args, settings)
        assert database == settings.get(key)
        with db.connect_service(settings, database, test=True) as conn:
            entry.check_target(conn, mode=chosen, database=database, user_database=user_database)
            reported = entry.served_mode(conn)
        assert reported == mode
        server = page_api.PageListener(("127.0.0.1", 0), gateway, TOKEN, trusted_peers=("127.0.0.1",), mode=reported)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            assert call(server, "GET", "/v1/health") == (200, {"ok": True, "mode": mode})
        finally:
            server.shutdown()
            server.server_close()
    with db.connect_service(settings, settings.get("store.database"), test=True) as conn:
        with pytest.raises(entry.TargetRefused):
            entry.check_target(conn, mode="demo", database=settings.get("store.database"),
                               user_database=settings.get("store.database"))


def test_chats_have_slots_of_their_own_and_the_other_pages_are_answered_meanwhile(gateway, connect, listener):
    from gateway import rules

    with connect() as conn:
        rules.seed_assistant(conn)
    release, started = threading.Event(), threading.Semaphore(0)

    class Slow:
        def idle(self):
            return True

        def chat(self, turns, today):
            started.release()
            release.wait(20)
            return "Done."

    class Taken:
        """The listener's chat slots, saying each one taken (DR-304): the test waits for both chats to hold theirs.
        Waiting for the first chat alone let the busy check below take the second slot, when the second chat's
        request had not reached its slot yet, and wait for the profile past the call's timeout (the flake)."""

        def __init__(self, slots):
            self.slots, self.taken = slots, threading.Semaphore(0)

        def acquire(self, blocking=True, timeout=None):
            got = self.slots.acquire(blocking) if timeout is None else self.slots.acquire(blocking, timeout)
            if got:
                self.taken.release()
            return got

        def release(self):
            self.slots.release()

    gateway.config.chat, gateway.config.ask_wait = Slow(), 20
    listener.chats = Taken(listener.chats)
    body = {"messages": [{"role": "user", "text": "hello"}]}
    chats = [threading.Thread(target=call, args=(listener, "POST", "/v1/page/chat", body)) for _ in range(2)]
    for chat in chats:
        chat.start()
    assert started.acquire(timeout=10)             # one chat answering, the other waiting for the profile
    assert listener.chats.taken.acquire(timeout=10) and listener.chats.taken.acquire(timeout=10)   # both in a slot
    try:
        assert call(listener, "POST", "/v1/page/chat", body) == (409, {"error": "busy"})
        held = [http.client.HTTPConnection("127.0.0.1", listener.server_address[1], timeout=10)
                for _ in range(page_api.MAX_CONNECTIONS - 1)]
        for conn in held:
            conn.connect()
        assert call(listener, "GET", "/v1/page/domains")[0] == 200   # the eighth at once, beside two chats
        for conn in held:
            conn.close()
    finally:
        release.set()
        for chat in chats:
            chat.join(30)


def test_lowering_a_domain_to_none_declines_its_waiting_cards_and_logs_it(gateway, caller, connect, listener):
    """DR-391: Email at basics, beyond ask; asked at full: a ticket and a card wait. Email set to None on the page:
    in the same transaction the ticket and its card are declined, the held detail dropped, and each is logged;
    Approvals no longer offers it, and the caller's get_answer is refused no-access."""
    from gateway import cards

    name = caller(mail=("basics", "ask"))
    held = details(gateway, name, domain="mail", level="full", period="week", purpose="catching up")
    ticket = held.fields["ticket"]
    with connect() as conn:
        card = conn.execute("select card_id from gateway.cards where ticket_id = %s", (ticket,)).fetchone()[0]
    status, _ = call(listener, "PATCH", f"/v1/page/callers/{name}", {"levels": {"mail": {"level": "none"}}})
    assert status == 200
    with connect() as conn:
        assert conn.execute("select state, detail from gateway.tickets where ticket_id = %s",
                            (ticket,)).fetchone() == ("declined", None)
        assert cards.view(conn, card)["state"] == "declined"
        with pytest.raises(cards.CardError):
            cards.answer(conn, card, True, gateway.config.clock(), gateway.config.log)
    waiting = call(listener, "GET", "/v1/page/cards?state=waiting")[1]
    assert card not in json.dumps(waiting)
    entries = [e for e in call(listener, "GET", "/v1/page/log?most=200")[1]["entries"] if e["caller_id"] == name]
    assert (entries[0]["tool"], entries[0]["status"], entries[0]["rule"], entries[0]["ticket_id"]) == (
        "card", "declined", "mail: none", ticket)
    assert entries[1]["tool"] == "levels"
    refused = gateway.call(name, "s-default", "get_answer", {"ticket": ticket})
    assert (refused.status, refused.fields["reason"]) == ("refused", "no-access")
