"""P2, the levels' half: no made-up person's name, address, phone or email appears in any answer
at summary or basics, over the whole made-up life; placeholders are stable within a session, fresh
in a new one, given in order of first appearance and never derived from the value (PDA-23 to
PDA-28, PDA-57); a placeholder as a selector means only what this caller was shown in this
session."""

from __future__ import annotations

import re
import secrets
from functools import partial

import pytest

from gateway import core, placeholders, rules
from gateway.placeholders import Session, Sessions
from gateway.scrub import Directory, Scrubber
from gateway.tests.conftest import ALL, ANCHOR, DEMO_OWN, NOW, ZONE, details
from store import db

PLACEHOLDER = re.compile(r"\b(Person|Place) ([A-Z]{1,3})\b")


def every_page(gateway, caller, session, domain, level):
    """Every page of a domain at a level over the whole made-up life, as one text."""
    period = ALL if domain != "errands" else None
    texts, page = [], 1
    while True:
        result = details(gateway, caller, session, domain=domain, level=level, period=period, page=page)
        assert result.status in ("ok", "partial"), result.text
        texts.append(result.text)
        if f"Ask for page {page + 1}" not in result.text:
            return "\n".join(texts)
        page += 1


@pytest.fixture(scope="module")
def answers(life_store):
    """Every answer at summary and basics over every domain, for one caller allowed basics."""
    settings = life_store.settings
    connect = partial(db.connect_service, settings, settings.get("store.demo_database"), test=True)
    gateway = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW, own=DEMO_OWN))
    name = "p2-" + secrets.token_hex(4)
    with connect() as conn:
        with conn.transaction():
            rules.add_caller(conn, name, kind="outside", levels={d: {"level": "basics", "beyond": "ask"}
                                                                 for d in ("mail", "calendar", "errands")})
    return {(d, lv): every_page(gateway, name, "p2-session", d, lv)
            for d in ("mail", "calendar", "errands") for lv in ("summary", "basics")}


def _people_values(people):
    everyone = [people["me"], *people["contacts"]]
    humans = [p for p in everyone if p.get("relation") != "service"]
    orgs = {word.casefold() for p in everyone if p.get("relation") == "service" for word in p["name"].split()}
    return everyone, humans, orgs


@pytest.mark.parametrize("domain", ["mail", "calendar", "errands"])
@pytest.mark.parametrize("level", ["summary", "basics"])
def test_no_made_up_persons_name_address_phone_or_email_below_full(answers, people, domain, level):
    text = answers[(domain, level)]
    everyone, humans, orgs = _people_values(people)
    for p in humans:
        assert p["name"] not in text, (domain, level)
        for part in p["name"].split():
            # A name part may be a whole word of an organisation's name ("Juniper" in "Juniper
            # Dental"), which may appear in a subject (contract §7); the part alone, in any case, may not.
            if part.casefold() in orgs:
                continue
            assert not re.search(rf"(?<![^\W_]){re.escape(part)}(?![^\W_])", text, re.IGNORECASE), (domain, level, part)
    for p in everyone:
        for value in (p.get("email"), p.get("phone"), p.get("address")):
            if value:
                assert value not in text, (domain, level)
        if p.get("address"):
            assert p["address"].split(",")[0] not in text, (domain, level)


@pytest.mark.parametrize("domain", ["mail", "calendar", "errands"])
def test_summary_holds_no_placeholder_and_no_words_of_any_record(answers, made, domain):
    text = answers[(domain, "summary")]
    assert not PLACEHOLDER.search(text) and "[" not in text
    headlines = {"mail": [m.subject for m in made.messages], "calendar": [e.summary for e in made.events],
                 "errands": [e.title for e in made.errands]}[domain]
    for words in headlines:
        assert f'"{words}"' not in text and words not in text.split("\n", 1)[1], words


def test_basics_gives_people_as_placeholders(answers):
    assert PLACEHOLDER.search(answers[("mail", "basics")]) and PLACEHOLDER.search(answers[("calendar", "basics")])


def _first_appearances(text: str) -> list[str]:
    seen: list[str] = []
    for m in PLACEHOLDER.finditer(text):
        if m.group(0) not in seen:
            seen.append(m.group(0))
    return seen


def test_placeholders_come_in_order_of_first_appearance_from_a(gateway, caller):
    name = caller(mail=("basics", "ask"), calendar=("basics", "ask"))
    text = details(gateway, name, "order", domain="mail", level="basics", period=ALL).text
    persons = [p for p in _first_appearances(text) if p.startswith("Person")]
    assert persons == [f"Person {placeholders.letters(i)}" for i in range(len(persons))] and len(persons) > 5


def test_placeholders_are_stable_across_calls_and_tools_and_fresh_in_a_new_session(gateway, caller):
    name = caller(mail=("basics", "ask"), calendar=("basics", "ask"))
    session = gateway.sessions.get(name, "stable")
    details(gateway, name, "stable", domain="mail", level="basics", period=ALL)
    before = dict(session.by_placeholder)
    details(gateway, name, "stable", domain="calendar", level="basics", period=ALL)
    details(gateway, name, "stable", domain="mail", level="basics", period=ALL, page=2)
    gateway.call(name, "stable", "ask", {"question": "Anything?", "purpose": "checking"})
    after = session.by_placeholder
    assert all(after[p] == v for p, v in before.items()), "one person keeps one placeholder (PDA-25)"
    assert len(set(after.values())) == len(after), "two never share one"
    # A new session starts afresh, at A, and the calendar now comes first: other people get A.
    details(gateway, name, "fresh", domain="calendar", level="basics", period=ALL)
    fresh = gateway.sessions.get(name, "fresh").by_placeholder
    assert "Person A" in fresh and fresh["Person A"] != before["Person A"]


def test_a_placeholder_selects_only_what_this_caller_was_shown_in_this_session(gateway, caller):
    name = caller(mail=("basics", "ask"))
    shown = details(gateway, name, "sel", domain="mail", level="basics", period=ALL).text
    assert "Person A" in shown
    mine = details(gateway, name, "sel", domain="mail", level="basics", period=ALL, person="Person A")
    assert mine.status == "ok" and "Person A" in mine.text and "No records." not in mine.text
    lines = [line for line in mine.text.splitlines() if re.match(r"^\d+\. ", line)]
    assert lines and all("Person A" in line for line in lines)
    # Never shown in that session, another session's, another caller's: nothing, as for a person with none.
    other = caller(mail=("basics", "ask"))
    unknown = [details(gateway, name, "sel", domain="mail", level="basics", period=ALL, person="Person ZZ"),
               details(gateway, name, "other-session", domain="mail", level="basics", period=ALL, person="Person A"),
               details(gateway, other, "sel", domain="mail", level="basics", period=ALL, person="Person A")]
    for result in unknown:
        assert result.status == "ok" and "No records." in result.text
    bodies = {r.text.split("-- pda --")[0] for r in unknown[:2]}
    assert len(bodies) == 1, "an unknown placeholder reads like a person with no records"


def test_a_placeholder_is_never_derived_from_the_value():
    one, two = Session(), Session()
    assert one.placeholder("person", "a@example.org") == "Person A"
    assert one.placeholder("person", "b@example.org") == "Person B"
    assert two.placeholder("person", "b@example.org") == "Person A", "the same value, another letter"
    assert one.placeholder("person", "a@example.org") == "Person A"
    assert one.placeholder("place", "7 alder row") == "Place A", "places count apart from people"
    assert [placeholders.letters(n) for n in (0, 25, 26, 27, 701, 702)] == ["A", "Z", "AA", "AB", "ZZ", "AAA"]


def test_a_fork_keeps_its_placeholders_only_when_kept():
    session = Session()
    fork = session.fork()
    fork.placeholder("person", "a@example.org")
    assert session.by_placeholder == {}
    session.keep(fork)
    assert session.lookup("Person A") == ("person", "a@example.org")
    assert session.lookup("Person B") is None and session.lookup(None) is None


def test_a_caller_past_its_sessions_loses_its_own_oldest_alone():
    clock = {"t": 0.0}
    sessions = Sessions(most=2, clock=lambda: clock["t"])
    other = sessions.get("two", "s")
    first = sessions.get("one", "a")
    clock["t"] = 1
    sessions.get("one", "b")
    clock["t"] = 2
    sessions.get("one", "c")
    assert sessions.get("two", "s") is other, "another caller's session stays"
    assert sessions.get("one", "a") is not first, "the caller's own oldest went"


def test_past_the_overall_cap_the_biggest_callers_oldest_session_goes():
    clock = {"t": 0.0}
    sessions = Sessions(most=10, total=3, clock=lambda: clock["t"])
    small = sessions.get("small", "s")
    for i, sid in enumerate(("a", "b")):
        clock["t"] = i + 1
        sessions.get("big", sid)
    first_big = sessions.get("big", "a")
    clock["t"] = 5
    sessions.get("small", "t")
    assert len(sessions) == 3
    assert sessions.get("small", "s") is small, "the small caller's session stays"
    assert sessions.get("big", "a") is not first_big, "the biggest caller's oldest went"


def test_a_deferred_session_gives_marks_and_the_placeholders_come_only_when_filled():
    deferred = placeholders.Deferred()
    text = f"{deferred.placeholder('person', 'b@example.org')} and {deferred.placeholder('place', '7 alder row')}"
    assert "Person" not in text and "Place" not in text
    session = Session()
    assert session.by_placeholder == {}
    assert placeholders.fill(text, deferred.refs, session) == "Person A and Place A"
    assert session.lookup("Person A") == ("person", "b@example.org")


def test_sessions_are_per_caller_and_idle_ones_go():
    clock = {"t": 0.0}
    sessions = Sessions(idle=10, most=2, clock=lambda: clock["t"])
    a = sessions.get("one", "s")
    assert sessions.get("two", "s") is not a, "another caller never reaches this session"
    assert sessions.get("one", "s") is a
    clock["t"] = 11
    assert sessions.get("one", "s") is not a, "an idle session is dropped"


def _directory():
    return Directory.from_rows(mail=[
        {"direction": "in", "from_address": "briony.ashdown@example.org", "from_name": "Briony Ashdown",
         "to_addresses": ["me@home.example"], "cc_addresses": []},
        {"direction": "out", "from_address": "me@home.example", "from_name": "Kit Ashdown",     # wrote to both
         "to_addresses": ["rowan.vexley@example.net", "briony.ashdown@example.org"], "cc_addresses": []},
        {"direction": "in", "from_address": "billing@coldbrook-energy.example", "from_name": "Coldbrook Energy",
         "to_addresses": [], "cc_addresses": []}], headers=[], events=[])


def test_contact_details_and_places_become_placeholders():
    scrub = Scrubber(_directory(), Session())
    text = scrub.text("Briony: call 555-0142 or +44 20 7946 0958, write to briony.ashdown@example.org, "
                      "come to 12 Quarry Lane, Fernhollow on 2026-10-05", owner="briony.ashdown@example.org")
    assert text == ("Person A: call [phone of Person A] or [phone 2 of Person A], write to [email of Person A], "
                    "come to [address of Person A] on 2026-10-05")
    assert scrub.contacts == 4
    assert scrub.text("Dentist at 3 Heron Way") == "Dentist at Place A", "no person's record: a place"
    assert scrub.text("Rowan and the Ashdowns") == "Person B and the [a name]", "a shared name is no one's"
    assert scrub.text("Kit's turn") == "the user's turn"
    assert scrub.who("billing@coldbrook-energy.example", "Coldbrook Energy") == "Organisation A"
    assert scrub.who("me@home.example") == "the user"
    assert scrub.text("Order 48213 shipped; room 2; 09:30-10:30") == "Order [number] shipped; room 2; 09:30-10:30"
