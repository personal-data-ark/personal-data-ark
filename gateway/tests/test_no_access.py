"""The level none (DR-391, PDA-62): a domain at none gives the caller nothing. A read of it is refused
`no-access` in fixed words before any record is read, however it is asked and whatever beyond says: no count,
no record, no ticket, no card. `ask` where every domain is at none is refused alike; the assistant reading for a
caller is told, in fixed words, that reading again gives the same."""

from __future__ import annotations

import re

import pytest

from gateway import assistant_api, rules, words
from gateway.tests.conftest import ALL, details

NONE = ("none", "ask")


def _cards(connect, name: str) -> int:
    with connect() as conn:
        return conn.execute("select count(*) from gateway.cards where caller_id = %s", (name,)).fetchone()[0]


def test_a_domain_at_none_is_refused_however_asked_and_gives_nothing(gateway, caller, connect, made):
    name = caller(mail=NONE, calendar=("none", "never"), errands=NONE)
    asked = [{"domain": "mail"}, {"domain": "mail", "level": "full"}, {"domain": "mail", "period": ALL},
             {"domain": "mail", "person": "Person A"}, {"domain": "mail", "level": "everything"},
             {"domain": "calendar", "level": "basics"}, {"domain": "errands"}, {"domain": " Errands "}]
    results = [details(gateway, name, **a) for a in asked]
    for result in results:
        assert (result.status, result.fields["reason"]) == ("refused", "no-access")
        assert "ticket" not in result.fields and "level" not in result.fields
        assert result.text.startswith(words.REFUSED["no-access"])
        body = result.text.split(words.FOOTER_LINE)[0]
        assert not re.search(r"\d", body), "not even a count"
        assert not any(p.name in result.text for p in made.people)
    assert len({r.text.split(words.FOOTER_LINE)[0] for r in results}) == 1, "the same words, whichever domain"
    assert _cards(connect, name) == 0, "no card, beyond ask or not"
    with connect() as conn:
        logged = conn.execute("select status, reason, rule, level, ticket_id, domain from gateway.log "
                              "where caller_id = %s order by log_id", (name,)).fetchall()
    assert len(logged) == len(asked)
    assert all(row[:2] == ("refused", "no-access") and row[3] is None and row[4] is None for row in logged)
    assert logged[0][2] == "mail: none" and logged[-1][2:] == ("errands: none", None, None, "errands")


def test_none_in_one_domain_leaves_the_others_as_they_are(gateway, caller):
    name = caller(mail=NONE, calendar=("basics", "ask"), errands=("summary", "never"))
    assert details(gateway, name, domain="mail").fields["reason"] == "no-access"
    assert details(gateway, name, domain="calendar", period=ALL).fields["level"] == "basics"
    chores = details(gateway, name, domain="errands", level="full")
    assert (chores.fields["level"], chores.fields["reason"]) == ("summary", "beyond-never")


def test_an_unknown_domain_is_still_unknown_for_a_caller_at_none(gateway, caller):
    name = caller(mail=NONE, calendar=NONE, errands=NONE)
    assert details(gateway, name, domain="post").fields["reason"] == "unknown-domain"
    assert gateway.call(name, "s", "get_details", {"domain": "mail"}).fields["reason"] == "no-purpose"


def test_a_new_caller_with_no_levels_given_gets_nothing(gateway, connect):
    """PDA-11: the default is none in every domain."""
    with connect() as conn:
        with conn.transaction():
            rules.add_caller(conn, "t-new-at-none", kind="outside")
    for domain in ("mail", "calendar", "errands"):
        assert details(gateway, "t-new-at-none", domain=domain).fields["reason"] == "no-access"


def test_ask_where_every_domain_is_at_none_is_refused_before_any_model(gateway, caller):
    name = caller(mail=NONE, calendar=NONE, errands=NONE)
    result = gateway.call(name, "s", "ask", {"question": "Who wrote to me this week?", "purpose": "planning"})
    assert (result.status, result.fields["reason"]) == ("refused", "no-access")
    assert result.text.startswith(words.REFUSED["no-access"])
    other = caller(mail=NONE, calendar=NONE)          # errands at summary: ask goes on (unavailable: no assistant)
    assert gateway.call(other, "s", "ask", {"question": "What is due?", "purpose": "planning"}).status == "unavailable"


def test_the_assistant_reading_a_domain_at_none_is_told_so_in_fixed_words(gateway, caller):
    name = caller(mail=NONE)
    with gateway.leases.open("ask", name, "s-none", "planning the week") as lease:
        text = assistant_api.read(gateway, "ask", {"domain": "mail", "period": ALL})
        other = assistant_api.read(gateway, "ask", {"domain": "errands"})
    assert text.startswith(words.NO_ACCESS_READ.format(domain="mail"))
    assert words.REFUSED["no-access"] in text
    assert lease.reads[0] == {"domain": "mail", "level": None, "status": "refused"}
    assert lease.reads[1]["level"] == "summary" and not other.startswith("Note from the gateway: the user's rules")


def _ticket(gateway, caller):
    name = caller(mail=("basics", "ask"))
    held = details(gateway, name, domain="mail", level="full", period=ALL)
    assert held.fields["reason"] == "beyond-ask"
    return name, held.fields["ticket"]


def test_a_ticket_released_before_its_domain_went_to_none_is_never_collected(gateway, caller, connect):
    """Released first, then Email set to None: get_answer is refused no-access, and the detail stays unsent."""
    from gateway import cards

    name, ticket = _ticket(gateway, caller)
    with connect() as conn:
        card = conn.execute("select card_id from gateway.cards where ticket_id = %s", (ticket,)).fetchone()[0]
        cards.answer(conn, card, True, gateway.config.clock(), gateway.config.log)
    with connect() as conn:
        closed = []
        rules.change(conn, name, levels={"mail": {"level": "none"}}, closed=closed)
        assert closed == [], "a released ticket is not waiting: the gate refuses it instead"
    refused = gateway.call(name, "s-default", "get_answer", {"ticket": ticket})
    assert (refused.status, refused.fields["reason"]) == ("refused", "no-access")
    assert "released at" not in refused.text
    with connect() as conn:
        assert conn.execute("select state from gateway.tickets where ticket_id = %s", (ticket,)).fetchone() == (
            "released",)


def test_a_card_answered_after_its_domain_went_to_none_sends_nothing(gateway, caller, connect):
    """Email set to None while the card waits: the ticket and card are declined with the change, so Send once is
    refused (answered), and get_answer is refused no-access; raised again, the ticket stays declined."""
    from gateway import cards

    name, ticket = _ticket(gateway, caller)
    with connect() as conn:
        card = conn.execute("select card_id from gateway.cards where ticket_id = %s", (ticket,)).fetchone()[0]
        closed = []
        rules.change(conn, name, levels={"mail": {"level": "none"}}, closed=closed)
        assert closed == [{"ticket": ticket, "card": card, "domain": "mail"}]
    with connect() as conn:
        with pytest.raises(cards.CardError):
            cards.answer(conn, card, True, gateway.config.clock(), gateway.config.log)
        assert conn.execute("select state, detail from gateway.tickets where ticket_id = %s",
                            (ticket,)).fetchone() == ("declined", None)
    assert gateway.call(name, "s-default", "get_answer", {"ticket": ticket}).fields["reason"] == "no-access"
    with connect() as conn:
        rules.change(conn, name, levels={"mail": {"level": "basics"}})
    assert gateway.call(name, "s-default", "get_answer", {"ticket": ticket}).status == "declined"
