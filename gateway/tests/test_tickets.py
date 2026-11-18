"""Tickets and their cards: P3 (a detail beyond the rules is released only after the user approves its
card, and only once) and P2's ticket half (a contact detail becomes a placeholder with a ticket).

get_answer before the card is answered: `waiting` (PDA-30); approved: `released` with the detail
once, then `collected` (PDA-31); declined: `declined`, never the detail (PDA-32); lapsed: `lapsed`
(PDA-33, on the injected clock); unknown or another caller's: `unknown` (PDA-34); one approval
releases that ticket alone, and asking again raises a new ticket (PDA-35); the card shows what the
release would send, read from the ticket itself (PDA-37); answers and collections are logged
(PDA-41); a failed log write gives nothing and keeps the ticket for later (PDA-40)."""

from __future__ import annotations

import datetime as dt
import re

import pytest

from gateway import cards, core, words
from gateway.tests.conftest import ALL, ANCHOR, NOW, ZONE, details

PHONE = "555-0" + "188"


@pytest.fixture
def phone_errand(life_store):
    database = life_store.settings.get("store.demo_database")
    with life_store.connect(database, autocommit=True) as conn:
        errand_id = conn.execute("insert into errands.errands (title, due_on, source) values (%s, '2026-10-07', "
                                 "'demo') returning errand_id", ("Book the piano tuner, ring " + PHONE,)).fetchone()[0]
    yield errand_id
    with life_store.connect(database, autocommit=True) as conn:
        conn.execute("delete from errands.errands where errand_id = %s", (errand_id,))


def body(result) -> str:
    return result.text.split("\n" + words.FOOTER_LINE + "\n")[0]


def collect(gateway, caller, ticket, session="s-default"):
    return gateway.call(caller, session, "get_answer", {"ticket": ticket})


def card_of(connect, ticket) -> dict:
    with connect() as conn:
        card = conn.execute("select card_id from gateway.cards where ticket_id = %s", (ticket,)).fetchone()[0]
        return cards.view(conn, card)


def answer(gateway, connect, ticket, send: bool, at=NOW):
    with connect() as conn:
        return cards.answer(conn, card_of(connect, ticket)["card"], send, at, gateway.config.log)


def contact_ticket(gateway, caller):
    name = caller(errands=("basics", "ask"))
    result = details(gateway, name, domain="errands", level="basics", purpose="booking the tuner")
    return name, result


# --- P2's ticket half ----------------------------------------------------------------------------------

def test_a_contact_detail_becomes_a_placeholder_with_a_ticket_and_a_card(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    assert "ring [phone of someone]" in result.text and PHONE not in result.text
    assert (result.status, result.fields["reason"]) == ("partial", "beyond-ask")
    card = card_of(connect, result.fields["ticket"])
    assert card["state"] == "waiting" and card["kind"] == "release" and card["held"] == "contacts"
    assert (card["caller"], card["contract"], card["purpose"]) == (name, f"{name}@1", "booking the tuner")
    assert card["ticket"] == result.fields["ticket"] and card["domain"] == "errands"
    assert {"record": card["value"][0]["record"], "text": f"[phone of someone]: {PHONE}"} in card["value"]
    assert re.match(r"^c-[A-Za-z0-9_-]{22}$", card["card"])
    assert card["lapses_at"] == (NOW + dt.timedelta(hours=1)).isoformat()


# --- P3 --------------------------------------------------------------------------------------------------

def test_waiting_then_released_once_then_collected(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    waiting = collect(gateway, name, ticket)
    assert (waiting.status, body(waiting)) == ("waiting", words.TICKET["waiting"]) and PHONE not in waiting.text
    assert answer(gateway, connect, ticket, True)["state"] == "approved"
    released = collect(gateway, name, ticket)
    assert released.status == "released" and f"[phone of someone]: {PHONE}" in released.text
    assert released.fields["level"] == "full" and words.QUOTED in released.text and words.RELEASED in released.text
    again = collect(gateway, name, ticket)
    assert (again.status, body(again)) == ("collected", words.TICKET["collected"]) and PHONE not in again.text
    card = card_of(connect, ticket)
    assert card["wiped"] and card["value"] == [] and card["ticket_state"] == "collected", "the detail is gone"


def test_a_declined_card_never_releases_its_detail(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    assert answer(gateway, connect, ticket, False)["state"] == "declined"
    for _ in range(2):
        declined = collect(gateway, name, ticket)
        assert (declined.status, body(declined)) == ("declined", words.TICKET["declined"])
        assert PHONE not in declined.text
    with pytest.raises(cards.CardError) as refused:
        answer(gateway, connect, ticket, True)
    assert refused.value.code == "answered", "a declined card cannot be sent after all"
    assert card_of(connect, ticket)["wiped"]


def test_an_unanswered_card_lapses_and_never_releases(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    later = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE,
                                     clock=lambda: NOW + dt.timedelta(minutes=61)))
    with pytest.raises(cards.CardError) as refused:
        answer(gateway, connect, ticket, True, at=NOW + dt.timedelta(minutes=61))
    assert refused.value.code == "lapsed"
    lapsed = later.call(name, "s-default", "get_answer", {"ticket": ticket})
    assert (lapsed.status, body(lapsed)) == ("lapsed", words.TICKET["lapsed"])
    card = card_of(connect, ticket)
    assert card["state"] == "lapsed" and card["wiped"]


def test_a_short_lapse_time_for_conformance(gateway, caller, connect, phone_errand):
    quick = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW,
                                     lapse=dt.timedelta(seconds=30)))
    name = caller(errands=("basics", "ask"))
    ticket = details(quick, name, domain="errands", level="basics").fields["ticket"]
    later = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, lapse=dt.timedelta(seconds=30),
                                     clock=lambda: NOW + dt.timedelta(seconds=31)))
    assert later.call(name, "s-default", "get_answer", {"ticket": ticket}).status == "lapsed"


def test_unknown_and_another_callers_tickets_are_the_same(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    other = caller(errands=("basics", "ask"))
    answer(gateway, connect, result.fields["ticket"], True)
    theirs = collect(gateway, other, result.fields["ticket"])
    made_up = collect(gateway, other, "t-" + "x" * 32)
    assert theirs.status == made_up.status == "unknown" and body(theirs) == body(made_up) == words.TICKET["unknown"]
    assert collect(gateway, name, result.fields["ticket"]).status == "released", "the owner's ticket is untouched"
    assert collect(gateway, name, {"not": "text"}).status == "refused"


def test_one_approval_releases_that_ticket_alone_and_asking_again_raises_a_new_one(gateway, caller, connect,
                                                                                  phone_errand):
    name, first = contact_ticket(gateway, caller)
    second = details(gateway, name, domain="errands", level="basics", purpose="booking the tuner")
    assert first.fields["ticket"] != second.fields["ticket"]
    assert card_of(connect, first.fields["ticket"])["card"] != card_of(connect, second.fields["ticket"])["card"]
    answer(gateway, connect, first.fields["ticket"], True)
    assert collect(gateway, name, second.fields["ticket"]).status == "waiting"
    assert collect(gateway, name, first.fields["ticket"]).status == "released"
    third = details(gateway, name, domain="errands", level="basics", purpose="booking the tuner")
    assert third.fields["ticket"] not in (first.fields["ticket"], second.fields["ticket"])
    assert collect(gateway, name, third.fields["ticket"]).status == "waiting"


def test_a_level_ticket_from_summary_gets_the_sessions_placeholders_when_collected(gateway, caller, connect):
    name = caller(mail=("summary", "ask"), calendar=("basics", "ask"))
    ticket = details(gateway, name, "s-level", domain="mail", level="basics", period=ALL).fields["ticket"]
    card = card_of(connect, ticket)
    assert card["held"] == "level" and (card["given"], card["asked"]) == ("summary", "basics")
    assert any("[a person]" in item["text"] for item in card["value"]), "the card shows the kind, not a letter"
    session = gateway.sessions.get(name, "s-level")
    assert session.by_placeholder == {}
    shown = details(gateway, name, "s-level", domain="calendar", period=ALL)
    letters_before = dict(session.by_placeholder)
    assert letters_before and "Person A" in shown.text
    answer(gateway, connect, ticket, True)
    released = collect(gateway, name, ticket, "s-level")
    assert released.status == "released" and "" not in released.text
    assert re.search(r"Person [A-Z]+", body(released))
    assert all(session.by_placeholder[p] == v for p, v in letters_before.items()), "the same person, the same letter"
    assert released.fields["level"] == "basics"


def test_a_contact_ticket_collected_in_another_session_is_labelled_in_that_session(gateway, caller, connect,
                                                                                    life_store):
    """A placeholder means only what this session was shown under it (PDA-27): a contact detail held
    in one session and collected in another never carries the asking session's letters. Since DR-96 a
    contact detail in a record's free text is owned by no one below full (`[email of someone]`), even
    where its address is a person the asking session has a letter for, so it names no one in either."""
    from gateway import records

    name = caller(mail=("basics", "never"), errands=("basics", "ask"))
    details(gateway, name, "s-asked", domain="mail", period=ALL)          # letters given in the asking session
    asked = gateway.sessions.get(name, "s-asked")
    with connect() as conn:
        directory = records.directory(conn, {})
    people = [k for k, p in directory.people.items() if not (p.is_org or p.is_self) and "@" in k]
    address = next((k for k in people if asked.by_key.get(("person", k)) not in (None, "Person A")), people[-1])
    database = life_store.settings.get("store.demo_database")
    with life_store.connect(database, autocommit=True) as conn:
        errand = conn.execute("insert into errands.errands (title, due_on, source) values (%s, '2026-10-07', 'demo') "
                              "returning errand_id", (f"Send the lamp plan to {address}",)).fetchone()[0]
    try:
        result = details(gateway, name, "s-asked", domain="errands", level="basics", purpose="the lamp plan")
        ticket = result.fields["ticket"]
        shown = asked.by_key[("person", address)]
        assert "[email of someone]" in result.text and f"[email of {shown}]" not in result.text
        answer(gateway, connect, ticket, True)
        released = collect(gateway, name, ticket, "s-other")
        assert released.status == "released" and f"[email of someone]: {address}" in released.text
        assert f"[email of {shown}]" not in released.text, "never the asking session's letter"
        assert gateway.sessions.get(name, "s-other").lookup("Person A") is None, "no letter given for it"
    finally:
        with life_store.connect(database, autocommit=True) as conn:
            conn.execute("delete from errands.errands where errand_id = %s", (errand,))


# --- the log, the notice, a failed log write -------------------------------------------------------------

def test_answers_and_collections_are_logged(gateway, caller, connect, phone_errand):
    name, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    answer(gateway, connect, ticket, True)
    released = collect(gateway, name, ticket)
    collect(gateway, name, ticket)
    assert released.status == "released" and PHONE in released.text, "the caller gets the value, once"
    with connect() as conn:
        rows = conn.execute("select tool, status, ticket_id, crossed from gateway.log where caller_id = %s "
                            "order by log_id", (name,)).fetchall()
    assert [(t, s) for t, s, _, _ in rows] == [("get_details", "partial"), ("card", "approved"),
                                               ("get_answer", "released"), ("get_answer", "collected")]
    assert all(r[2] == ticket for r in rows)
    assert rows[0][3]["card"] == card_of(connect, ticket)["card"] and rows[1][3]["answer"] == "send once"
    # the log keeps that the detail crossed and under which placeholder, never its value (DR-77)
    assert PHONE not in rows[2][3]["text"] and f"[phone of someone]: {core.RELEASED_VALUE}" in rows[2][3]["text"]
    assert "text" not in rows[3][3]


def test_a_card_is_taken_for_its_notice_once(gateway, caller, connect, phone_errand):
    _, result = contact_ticket(gateway, caller)
    card = card_of(connect, result.fields["ticket"])["card"]
    with connect() as conn:
        first = cards.claim_for_notice(conn, NOW)
    with connect() as conn:
        second = cards.claim_for_notice(conn, NOW)
    assert card in first and card not in second


def test_when_the_log_write_fails_nothing_is_released_and_the_ticket_waits(caller, connect, phone_errand, gateway):
    name, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    answer(gateway, connect, ticket, True)

    def failing(conn, entry):
        raise RuntimeError("the log is full")

    broken = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW, log=failing),
                          gateway.sessions)
    failed = broken.call(name, "s-default", "get_answer", {"ticket": ticket})
    assert failed.status == "unavailable" and PHONE not in failed.text
    assert collect(gateway, name, ticket).status == "released", "still there for a call that is logged"


# --- an answer racing the lapse ---------------------------------------------------------------------------

def _states(connect, ticket):
    with connect() as conn:
        return conn.execute("select t.state, c.state from gateway.tickets t join gateway.cards c using (ticket_id) "
                            "where t.ticket_id = %s", (ticket,)).fetchone()


def _in_thread(fn):
    import threading

    out = {}

    def run():
        try:
            out["value"] = fn()
        except Exception as exc:  # noqa: BLE001 - the test reads it
            out["error"] = exc
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, out


def _answer_at(gateway, connect, card, at):
    def run():
        with connect() as conn:
            conn.execute("set lock_timeout = '20s'")
            return cards.answer(conn, card, True, at, gateway.config.log)
    return run


def _sweep_at(connect, at):
    def run():
        with connect() as conn:
            conn.execute("set lock_timeout = '20s'")
            core.sweep(conn, at)
            conn.commit()
    return run


def test_an_approval_waiting_on_the_sweep_never_releases_a_lapsed_ticket(gateway, caller, connect, phone_errand):
    """The sweep lapses the ticket first and holds it: the approval waits, reads the state again
    under its locks, and is refused; the ticket stays lapsed, its detail wiped."""
    _, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    card = card_of(connect, ticket)["card"]
    with connect() as sweeping:
        core.sweep(sweeping, NOW + dt.timedelta(minutes=61))      # holds the ticket's and the card's locks
        thread, out = _in_thread(_answer_at(gateway, connect, card, NOW + dt.timedelta(minutes=59)))
        thread.join(1.5)
        assert thread.is_alive(), "the approval waits on the sweep's lock"
        sweeping.commit()
    thread.join(30)
    assert not thread.is_alive()
    assert isinstance(out.get("error"), cards.CardError) and out["error"].code == "lapsed"
    assert _states(connect, ticket) == ("lapsed", "lapsed")
    with connect() as conn:
        assert conn.execute("select detail from gateway.tickets where ticket_id = %s", (ticket,)).fetchone() == (None,)


@pytest.mark.parametrize("attempt", range(3))
def test_an_approval_and_the_sweep_released_together_never_deadlock_or_disagree(gateway, caller, connect,
                                                                                 phone_errand, attempt):
    """Both wait on the ticket's lock, then race: one lock order (ticket, then card) everywhere, so
    neither waits on the other in a circle; and the ticket and its card always agree."""
    from psycopg import errors

    _, result = contact_ticket(gateway, caller)
    ticket = result.fields["ticket"]
    card = card_of(connect, ticket)["card"]
    with connect() as holding:
        holding.execute("select 1 from gateway.tickets where ticket_id = %s for update", (ticket,))
        answering, answered = _in_thread(_answer_at(gateway, connect, card, NOW + dt.timedelta(minutes=59)))
        sweeping, swept = _in_thread(_sweep_at(connect, NOW + dt.timedelta(minutes=61)))
        answering.join(1.5)
        holding.commit()
    answering.join(30)
    sweeping.join(30)
    assert not answering.is_alive() and not sweeping.is_alive()
    for out in (answered, swept):
        assert not isinstance(out.get("error"), (errors.DeadlockDetected, errors.LockNotAvailable)), out
    assert "error" not in swept
    states = _states(connect, ticket)
    if "error" in answered:
        assert answered["error"].code == "lapsed" and states == ("lapsed", "lapsed")
    else:
        assert states == ("released", "approved")
