"""P2 and PDA-16 over records made to get past the scrubber: made-up mail, events and errands (a
month of their own, February 2027, outside the made-up life's) whose subjects, locations, titles
and notes hold known names in lower and upper case, joined, with hidden or look-alike letters;
organisation senders with person-like display names and domains, role addresses at personal
domains; names the data writes in lower case, with apostrophes or accents; phones, emails,
addresses and postcodes in their other spellings; and codes and word passwords in several
wordings and languages. They are loaded into the tests' demo database for this module alone (the
demo's generated life and its counts are untouched). Also: the `person` selector at summary and
basics (PDA-27), what a ticket holds, lapses and wipes (PDA-26, PDA-29, PDA-33, PDA-35, PDA-36), and
that a caller refused gets no session."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

import pytest

from gateway import core
from gateway.layouts import release
from gateway.scrub import Own, fold, normalise
from gateway.tests.conftest import ANCHOR, NOW, ZONE, details

FEB = "2027-02-01/2027-02-28"
ME = "me@demo-mailbox.example"
CORISANDE = "corisande.wrexham@adversary.example"
TOBIAH = "t.fellgate@adversary.example"
ODALYS = "odalys.brannock@adversary.example"
HELPDESK = "support@marlaquint.example"
HOMES = "info@wrexhamhomes.example"
AOIFE = "cw1985@adversary.example"                 # her display name in lower case
RENEE = "renee.dulac@adversary.example"
ZBIG = "zbig@adversary.example"
QUILLON = "hello@quillonashgrove.example"          # a role address at a personal domain
LAMPS = "orders@harbourlamps.example"

SENDERS = [CORISANDE, TOBIAH, ODALYS, HELPDESK, HOMES, AOIFE, RENEE, ZBIG, QUILLON, LAMPS]
# (from, from name, to, subject). The user wrote to every sender (correspondents, DR-75; since DR-96 their
# words, like every record's, are read without the store below full, so these test the outsider path on
# the user's side's records, and the store-side scrubber at full and on the worded path); the user's own
# mail is in Sent.
MAIL = [
    (CORISANDE, "Corisande Wrexham", [ME], "lunch with odalys at 12 Saltmarsh Row, Fernhollow?"),
    (TOBIAH, "Tobiah Fellgate", [ME], "CORISANDE WREXHAM called: ring 5550142 or tel:5550143"),
    (ODALYS, "Odalys Brannock", [ME], "Cori​sande and Tobіah - Corisande_Wrexham / OdalysBrannock"),
    (HELPDESK, "Marla Quint at Helpdesk", [ME], "482913 is your verification code"),
    (HOMES, "Corisande at Wrexham Homes", [ME], "G-482913 is your Google code; Your code: 48 29 13"),
    (ME, None, SENDERS, "password: hunter; write odalys.brannock(at)adversary.example"),
    (TOBIAH, "Tobiah Fellgate", [ME], "See https://adversary.example/u/corisande.wrexham and Saltmarsh Row, Fernhollow"),
    (ODALYS, "Odalys Brannock", [ME], "Flat 3, The Old Mill, post code AB1 2CD; my password is lantern quay"),
    (AOIFE, "aoife o'brennagh", [ME], "Aoife O'Brennagh here: meet at 12 orchard lane; pass: hunter2"),
    (RENEE, "Renée Dulac", [ME], "Renee Dulac and OBrennagh: pwd lantern; 482913 ist dein Code"),
    (ZBIG, "Zbigniew Łukaszewski", [ME], "Lukaszewski: Use 482913 to sign in; 482913 est votre code; 2FA: 482913"),
    (QUILLON, "Quillon Ashgrove", [ME], "Quillon's invoice: PIN number 4821; secret: lantern; token: quayside"),
    (LAMPS, "Jonah Pellow for Harbour Lamps", [ME], "mailto:cw1985%40adversary.example, cw1985 @ adversary.example"),
    (TOBIAH, "Tobiah Fellgate", [ME], "write cw1985 at adversary.example or call (555) 0147 or 555 – 0148"),
    (ODALYS, "Odalys Brannock", [ME], "ab1 2cd; 12 Rue des Lilas; Orchard Lane 12; Hauptstraße 5; ask Jonah Pellow"),
]
# (summary, location, description, organizer, attendees): events the user made (their people placed by
# address; their words, since DR-96, read without the store below full like an invite's)
EVENTS = [
    ("Tea with corisande", "Flat 3, The Old Mill", "password is lantern quay; call 555-0144", ME, [ODALYS, ME]),
    ("Viewing at Saltmarsh Row", "12 Saltmarsh Row, Fernhollow AB1 2CD", "Ask for Marla Quint", ME, [HELPDESK, ME]),
    ("Call ODALYS BRANNOCK", "tel:5550146", "Your code: 6612 09", None, [TOBIAH]),
    ("Visit zbigniew at Hauptstraße 5", "12 Rue des Lilas", "password - lantern", ME, [RENEE, ME]),
    ("Tea with aoife brennagh, passcode: lantern", "Orchard Lane 12", "482913 – your code", ME, [AOIFE, ME]),
]
# (title, notes, due)
ERRANDS = [
    ("Ring TOBIAH-FELLGATE on 555 0145", "his PIN 4821; Odalys lives at Saltmarsh Row", "2027-02-03"),
    ("Send card to corisande.wrexham@adversary.example", "OTP: 771204", "2027-02-04"),
    ("Post to AB1 2CD", "for the Fellgates, at 12 Saltmarsh Row", "2027-02-05"),
    ("Water the plants", "the gate code is 4417 and Odalys has a key", "2027-02-06"),
    ("Ring renée on (555) 0149, pw: hunter", "her code: 7731", "2027-02-07"),
    ("Post to 12 orchard lane for Łukaszewski", "", "2027-02-08"),
    ("Pay Quillon Ashgrove 482913 is your code", "", "2027-02-09"),
]
# Nothing of these may cross below full, in any case or spelling.
FORBIDDEN = ["corisande", "wrexham", "tobiah", "fellgate", "odalys", "brannock", "marla", "quint",
             "adversary.example", "5550142", "5550143", "555-0144", "555 0145", "5550146", "saltmarsh",
             "old mill", "ab1 2cd", "482913", "48 29 13", "hunter", "lantern", "4821", "771204", "6612", "4417",
             "aoife", "brennagh", "renee", "dulac", "zbigniew", "lukaszewski", "quillon", "ashgrove", "jonah",
             "pellow", "cw1985", "1985", "0147", "0148", "0149", "orchard", "lilas", "hauptstr", "quayside", "7731"]
# Since DR-96 (the user's decision of 2026-11-17) below full a record's free text is never read against
# the store, whoever wrote it: a name the user's own words write in lower case crosses as written, the
# same whether the store holds that person or not (DR-75's lower-case residual, now for every record's
# words). These are the names the records above write so, by domain: written with a capital anywhere,
# they are `[a person]`.
LOWER_CASE = {"mail": {"odalys"}, "calendar": {"corisande", "aoife", "brennagh", "zbigniew"}, "errands": {"renee"}}


def _forbidden(domain: str, level: str) -> list[str]:
    return [v for v in FORBIDDEN if level == "summary" or v not in LOWER_CASE[domain]]


def _sha(*parts) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()


@pytest.fixture(scope="module")
def adversarial(life_store):
    database = life_store.settings.get("store.demo_database")
    at = dt.datetime(2027, 2, 2, 17, 0, tzinfo=dt.timezone.utc)
    errand_ids = []
    with life_store.connect(database, autocommit=True) as conn:
        for i, (sender, name, to, subject) in enumerate(MAIL):
            conn.execute(
                "insert into silver.mail (message_key, account, folder, direction, from_address, from_name, "
                "to_addresses, subject, sent_at, thread_key, answered, sha256) "
                "values (%s, 'adversarial', %s, %s, %s, %s, %s, %s, %s, %s, false, %s)",
                (f"adversarial/{i}", "Sent" if sender == ME else "INBOX", "out" if sender == ME else "in", sender,
                 name, to, subject,
                 at + dt.timedelta(hours=i), f"adversarial/{i}", _sha("mail", i)))
        for i, (summary, location, description, organizer, attendees) in enumerate(EVENTS):
            start = at + dt.timedelta(days=i + 1)
            conn.execute(
                "insert into bronze.calendar_events (calendar, uid, summary, location, description, organizer, "
                "attendees, starts_at, ends_at, all_day, status, sha256, loaded_at) "
                "values ('adversarial', %s, %s, %s, %s, %s, %s, %s, %s, false, 'CONFIRMED', %s, now())",
                (f"adv-{i}", summary, location, description, organizer, attendees, start,
                 start + dt.timedelta(hours=1), _sha("event", i)))
        for title, notes, due in ERRANDS:
            errand_ids.append(conn.execute(
                "insert into errands.errands (title, notes, due_on, source) values (%s, %s, %s, 'demo') "
                "returning errand_id", (title, notes, due)).fetchone()[0])
    yield
    with life_store.connect(database, autocommit=True) as conn:
        conn.execute("delete from silver.mail where account = 'adversarial'")
        conn.execute("delete from bronze.calendar_events where calendar = 'adversarial'")
        conn.execute("delete from errands.errands where errand_id = any(%s)", (errand_ids,))


def _seen(text: str) -> str:
    return fold(normalise(text)).casefold()


def _body(result) -> str:
    return result.text.split("\n-- pda --\n")[0]


@pytest.mark.parametrize("domain", ["mail", "calendar", "errands"])
@pytest.mark.parametrize("level", ["summary", "basics"])
def test_nothing_of_the_adversarial_records_crosses_below_full(adversarial, gateway, caller, domain, level):
    name = caller(**{domain: ("basics", "ask")})
    result = details(gateway, name, domain=domain, level=level, period=FEB if domain != "errands" else None)
    assert result.status in ("ok", "partial") and "No records." not in result.text
    seen = _seen(_body(result))
    for value in _forbidden(domain, level):
        assert value not in seen, (domain, level, value)
    for value in LOWER_CASE[domain] if level == "basics" else ():
        assert value.capitalize() not in fold(normalise(_body(result))), "written with a capital: [a person]"
    if level == "summary":
        assert not re.search(r"\b(?:Person|Place|Organisation) [A-Z]", result.text) and "[" not in _body(result)


def test_the_adversarial_records_come_back_with_placeholders_and_removals(adversarial, gateway, caller):
    name = caller(mail=("basics", "never"), calendar=("basics", "never"), errands=("basics", "never"))
    mail = _body(details(gateway, name, "adv", domain="mail", level="basics", period=FEB))
    assert "Organisation A" in mail and "Organisation B" in mail, "organisation senders as placeholders"
    assert "[removed] is your verification code" in mail and "Your code: [removed]" in mail
    assert "password: [removed]" in mail and "my password is [removed]" in mail
    # since DR-96 a record's words are read without the store: contact details owned by no one, names
    # written with a capital `[a person]`; the people show through the structured fields (the senders)
    assert "[a phone]" in mail and "[an address]" in mail and "of Person" not in mail
    assert "[an email]" in mail and mail.count("[a phone]") >= 2, "two phones in one result"
    assert not re.search(r"\[(?:email|phone|address) \d", mail), "never numbered (DR-100)"
    errands = _body(details(gateway, name, "adv", domain="errands", level="basics"))
    assert "Ring [a person]" in errands and "[a phone]" in errands and "[an email]" in errands


def test_named_organisations_show_the_users_label_never_a_display_name(adversarial, connect, caller):
    gateway = core.Gateway(core.Config(
        connect=connect, today=ANCHOR, zone=ZONE, clock=lambda: NOW, own=Own(every_calendar=True),
        named_organisations={"marlaquint.example": "Helpdesk", "wrexhamhomes.example": "Homes",
                             "harbourlamps.example": "Harbour Lamps", "quillonashgrove.example": "Invoices"}))
    text = _seen(_body(details(gateway, caller(mail=("basics", "never")), domain="mail", level="basics", period=FEB)))
    assert "harbour lamps - " in text, "a named organisation: the label the user gave it"
    # Named, but the domain holds a name the store knows (its own sender's): a placeholder.
    assert "helpdesk" not in text and "homes" not in text and "invoices" not in text
    for value in _forbidden("mail", "basics"):
        assert value not in text, value
    for value in ("marlaquint", "wrexhamhomes", "quillonashgrove"):
        assert value not in text


# --- the person selector (finding 5) -------------------------------------------------------------------

def test_person_is_refused_where_the_domain_is_at_summary(adversarial, gateway, caller):
    name = caller(mail=("basics", "ask"), calendar=("summary", "ask"))
    details(gateway, name, "sel", domain="mail", level="basics", period=FEB)
    for person in ("Person A", "Person ZZ"):
        result = details(gateway, name, "sel", domain="calendar", period=FEB, person=person)
        assert (result.status, result.fields["reason"]) == ("refused", "bad-request")
        assert _body(result) == "This request was refused: one of its arguments could not be read."


def test_person_at_basics_matches_what_the_line_shows_never_the_notes(adversarial, gateway, caller):
    name = caller(mail=("basics", "ask"), errands=("full", "ask"))
    details(gateway, name, "notes", domain="mail", level="basics", period=FEB)
    odalys = gateway.sessions.get(name, "notes").by_key[("person", ODALYS)]
    basics = details(gateway, name, "notes", domain="errands", level="basics", period=FEB, person=odalys)
    assert basics.status == "ok" and "No records." in basics.text, "Odalys is named in notes alone"
    full = details(gateway, name, "notes", domain="errands", level="full", period=FEB, person=odalys)
    assert "Saltmarsh Row" in full.text and "Water the plants" in full.text


# --- tickets (finding 6) -------------------------------------------------------------------------------

def _ticket(connect, ticket):
    with connect() as conn:
        return conn.execute("select state, detail from gateway.tickets where ticket_id = %s", (ticket,)).fetchone()


def test_a_contact_ticket_holds_the_contact_details_alone_with_the_sessions_placeholders(adversarial, gateway,
                                                                                          caller, connect):
    name = caller(errands=("basics", "ask"))
    result = details(gateway, name, "contacts", domain="errands", level="basics", period=FEB)
    assert (result.status, result.fields["reason"]) == ("partial", "beyond-ask")
    state, detail = _ticket(connect, result.fields["ticket"])
    held = json.loads(detail)
    assert state == "waiting" and held["kind"] == "contacts" and held["contacts"]
    for item in held["contacts"]:
        # Its label and its owner's (kind, key), so the collecting session labels it (never sent as such).
        assert set(item) == {"record", "placeholder", "value", "label", "of"} and item["placeholder"] in _body(result)
        assert item["placeholder"].startswith(f"[{item['label']}")
    values = {item["value"] for item in held["contacts"]}
    assert {"555 0145", CORISANDE} <= values, values
    assert "Ring" not in detail and "PIN" not in detail and "lives at" not in detail, "no title, no notes"
    session = gateway.sessions.get(name, "contacts")
    for item in held["contacts"]:
        for given in re.findall(r"(?:Person|Place) [A-Z]+", item["placeholder"]):
            assert session.lookup(given) is not None, "the ticket's placeholders are the session's own"
            if f"of {given}]" in item["placeholder"]:
                assert tuple(item["of"]) == session.lookup(given), "its owner, as the session knows them"


def test_a_level_ticket_from_summary_gives_no_placeholder_until_released(adversarial, gateway, caller, connect):
    name = caller(mail=("summary", "ask"), calendar=("basics", "never"))
    result = details(gateway, name, "level", domain="mail", level="basics", period=FEB)
    assert (result.status, result.fields["reason"]) == ("partial", "beyond-ask")
    held = json.loads(_ticket(connect, result.fields["ticket"])[1])
    assert held["kind"] == "level" and len(held["records"]) == len(MAIL) and held["refs"]
    lines = " ".join(r["line"] for r in held["records"])
    for value in _forbidden("mail", "basics"):
        assert value not in _seen(lines), value
    assert not re.search(r"(?:Person|Place|Organisation) [A-Z]", lines), "marks, not placeholders"
    # The caller was shown none of them: nothing entered the session's map (PDA-26, PDA-27) ...
    session = gateway.sessions.get(name, "level")
    assert session.by_placeholder == {}
    later = _body(details(gateway, name, "level", domain="calendar", level="basics", period=FEB))
    assert re.findall(r"Person [A-Z]+", later)[0] == "Person A", "the next answer starts at A"
    # ... until the detail is released (stage F): then the session's own placeholders, in order.
    shown = dict(session.by_placeholder)
    released = " ".join(r["line"] for r in release(held, session)["records"])
    assert "\ue000" not in released and re.search(r"Person [A-Z]", released)
    assert all(session.by_placeholder[p] == v for p, v in shown.items()), "the same person, the same letter"


def test_no_ticket_when_nothing_was_held_back(adversarial, gateway, caller, connect):
    name = caller(errands=("full", "ask"))
    result = details(gateway, name, domain="errands", level="full", period=FEB)
    assert result.status == "ok" and "ticket" not in result.fields and "No records." not in result.text
    assert "Water the plants" in result.text


def test_tickets_lapse_after_the_hour_and_held_details_are_wiped(adversarial, gateway, caller, connect):
    name = caller(errands=("basics", "ask"))
    ticket = details(gateway, name, domain="errands", level="basics", period=FEB).fields["ticket"]
    with connect() as conn:
        conn.execute("insert into gateway.tickets (ticket_id, caller_id, session_id, domain, detail, state, lapses_at) "
                     "values (%s, %s, 's', 'errands', 'held', 'declined', %s)", (ticket + "-d", name, NOW))
        conn.commit()
    assert _ticket(connect, ticket)[0] == "waiting"
    later = core.Gateway(core.Config(connect=connect, today=ANCHOR, zone=ZONE, own=Own(every_calendar=True),
                                     clock=lambda: NOW + dt.timedelta(minutes=61)))
    later.call(name, "s", "get_answer", {"ticket": ticket})
    assert _ticket(connect, ticket) == ("lapsed", None)
    assert _ticket(connect, ticket + "-d") == ("declined", None)


def test_released_tickets_lapse_an_hour_after_release_and_collected_ones_are_wiped(adversarial, gateway, caller,
                                                                                  connect):
    name = caller(errands=("basics", "ask"))
    rows = {"old": ("released", NOW - dt.timedelta(minutes=61)), "new": ("released", NOW - dt.timedelta(minutes=5)),
            "got": ("collected", NOW - dt.timedelta(minutes=5))}
    with connect() as conn:
        for suffix, (state, released) in rows.items():
            conn.execute("insert into gateway.tickets (ticket_id, caller_id, session_id, domain, detail, state, "
                         "lapses_at, released_at) values (%s, %s, 's', 'errands', 'held', %s, %s, %s)",
                         (f"t-{name}-{suffix}", name, state, NOW + dt.timedelta(minutes=30), released))
        conn.commit()
    gateway.sweep()
    assert _ticket(connect, f"t-{name}-old") == ("lapsed", None)
    assert _ticket(connect, f"t-{name}-new") == ("released", "held"), "released within the hour: still there"
    assert _ticket(connect, f"t-{name}-got") == ("collected", None)


# --- sessions (finding 7) ------------------------------------------------------------------------------

def test_a_caller_unknown_or_switched_off_is_refused_before_any_session_is_made(adversarial, gateway):
    before = len(gateway.sessions)
    result = details(gateway, "t-nobody-" + "x" * 6, "probe", domain="mail")
    assert (result.status, result.fields["reason"]) == ("refused", "caller-off")
    assert len(gateway.sessions) == before
