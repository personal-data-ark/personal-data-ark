"""DR-75: below full, the words an outsider wrote (a subject from an address the user never wrote to,
an invite the user did not make, a display name) are placed without asking the store, so a planted
record reads the same whether the store holds the person it names or not, on the details path and
on the worded path; the store's own side is read as before. Made-up data only, no store."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from gateway import records
from gateway.ask import place
from gateway.layouts import lay
from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 16, 9, 0, tzinfo=UTC)
ME = "me@home.example"
PAL = "pal@else.example"
HELD = ("Zofia Marchetti", "zofia.marchetti@else.example")
STAND_IN = ("Quentin Oyelaran", "quentin.oyelaran@else.example")
STRANGER = "stranger@evil.example"


def mail(key, frm, name, subject, hours, to=(ME,), folder=None):
    out = frm == ME
    return {"message_key": key, "direction": "out" if out else "in", "folder": folder or ("Sent" if out else "INBOX"),
            "from_address": frm, "from_name": name, "to_addresses": list(to), "cc_addresses": [],
            "subject": subject, "sent_at": NOW - dt.timedelta(hours=hours), "answered": False, "thread_key": key,
            "thread_size": 1}


def event(summary, location, organizer, attendees, days):
    start = NOW + dt.timedelta(days=days)
    return {"summary": summary, "location": location, "description": None, "organizer": organizer,
            "attendees": list(attendees), "start": start, "end": start + dt.timedelta(hours=1), "all_day": False,
            "moved": False}


def store(holds: bool, planted_mail=(), planted_events=()):
    """The user writes to a pal; the person probed for (or a stand-in of the same shape) writes, is
    answered and is invited to lunch; the planted records are the same in both stores."""
    name, address = HELD if holds else STAND_IN
    first = name.split()[0]
    mails = [mail("m1", ME, "Me", "hello", 50, to=(PAL,)), mail("m2", PAL, "Pal Example", "Re: hello", 40),
             mail("m3", address, name, "Weekend plans", 30), mail("m4", ME, "Me", "Re: Weekend plans", 20, to=(address,)),
             *planted_mail]
    events = [*planted_events, event(f"Lunch with {first}", "Copperfield Cafe", ME, [address], 3)]
    directory = Directory.from_rows(mail=mails, headers=[], events=events, texts=[f"Ring {first} back"])
    return sorted(mails, key=lambda r: r["sent_at"], reverse=True), sorted(events, key=lambda e: e["start"]), directory


def basics(holds: bool, planted_mail=(), planted_events=(), order=("mail", "calendar", "errands")):
    """Mail, then the calendar, then an errand naming the person (or in `order`), at basics in one
    session, as a caller reads them."""
    mails, events, directory = store(holds, planted_mail, planted_events)
    scrubber = Scrubber(directory, Session())
    errands = [{"title": f"Ring {(HELD if holds else STAND_IN)[0].split()[0]} back", "notes": None, "due_on": None,
                "state": "open", "done_at": None}]
    out = {}
    for domain in order:
        rows = {"mail": mails, "calendar": events, "errands": errands}[domain]
        out[domain] = lay(domain, "basics", rows, 1, period=None, zone=UTC, today=NOW.date(), directory=directory,
                          scrubber=scrubber).lines
    return out, scrubber


GUESSES = {
    "a guessed name and address": "Re: Marchetti / zofia.marchetti@else.example",
    "a full name": "Zofia Marchetti asked me to write",
    "a first name, possessive": "Zofia's party",
    "an obfuscated address": "write to zofia.marchetti (at) else (dot) example",
    "a link with the local part": "see https://else.example/u/zofia.marchetti",
    "joined and spaced": "ZofiaMarchetti / Z o f i a",
    "several guesses at once": "Zofia, Quentin, Ottoline and Marchetti: hello",
}


@pytest.mark.parametrize("subject", GUESSES.values(), ids=GUESSES.keys())
def test_a_planted_subject_reads_alike_whether_the_store_holds_the_person_or_not(subject):
    planted = [mail("m9", STRANGER, "Newsletter", subject, 1)]
    held, held_scrub = basics(True, planted)
    unheld, unheld_scrub = basics(False, planted)
    assert held["mail"][0] == unheld["mail"][0], (held["mail"][0], unheld["mail"][0])
    line = held["mail"][0]
    assert line.startswith("1. Person A - ") and "Person B" not in line and "the user" not in line.split(" - ", 1)[1]
    assert "zofia" not in line.lower().replace("z o f i a", "") or "Z o f i a" in subject
    # the contact details it holds are held alike, owned by no one
    assert [h["placeholder"] for h in held_scrub.held if h["record"] == 1] == \
        [h["placeholder"] for h in unheld_scrub.held if h["record"] == 1]
    assert all(h["of"] == "someone" for h in held_scrub.held if h["record"] == 1)


def test_the_reviewers_probe_reads_alike():
    """The attacker lens's probe: one planted mail, a guessed name and address in its subject."""
    planted = [mail("m9", STRANGER, "Newsletter", "Re: Marchetti / zofia.marchetti@else.example", 1)]
    assert basics(True, planted)[0]["mail"][0] == basics(False, planted)[0]["mail"][0] == (
        '1. Person A - Mon 2026-11-16 08:00 - "Re: [a person] / [email of someone]" - no reply yet')


def test_a_planted_invite_reads_alike_and_its_people_are_counted():
    invite = [event("Lunch with Zofia Marchetti", "14 Gannet Row, Pellmore", STRANGER,
                    [ME, HELD[1], STAND_IN[1], "Zofia Marchetti <zofia.m@else.example>"], 1)]
    held, _ = basics(True, planted_events=invite)
    unheld, _ = basics(False, planted_events=invite)
    assert held["calendar"][0] == unheld["calendar"][0]
    assert held["calendar"][0].endswith('"Lunch with [a person]" at [address of someone] - with 4 others')
    # the store's own side reads as before: the user's lunch names the person's placeholder
    assert "Lunch with Person" in held["calendar"][1] and "with Person" in held["calendar"][1]


def test_an_outsiders_display_name_changes_nothing_the_store_side_shows():
    """A stranger's display name (or address) carrying a held person's name neither makes that name
    shared nor gives it to the stranger: the user's own words read as before."""
    store_side = ("errands", "calendar")
    plain, _ = basics(True, order=store_side)
    for planted in ([mail("m9", STRANGER, "Zofia Marchetti", "hi", 1)],
                    [mail("m9", "zofia.marchetti@evil.example", None, "hi", 1)],
                    [mail("m9", STRANGER, "x", "hi", 1, to=("Zofia Marchetti <me@home.example>",))]):
        with_planted, _ = basics(True, planted, order=store_side)
        assert with_planted == plain and plain["errands"] == ['1. "Ring Person A back" - no date - open']


def test_a_name_only_an_outsider_gives_is_no_ones():
    mails = [mail("m1", ME, "Me", "hi", 5, to=(PAL,)), mail("m2", STRANGER, "Briony Ashdown", "hello", 4)]
    directory = Directory.from_rows(mail=mails, headers=[], events=[])
    scrub = Scrubber(directory, Session())
    assert scrub.text("Lunch with Briony") == "Lunch with [a name]", "hidden, but no one's placeholder"
    assert directory.who_is("Briony") is None and STRANGER not in directory.people
    assert not directory.own_mail(mails[1]) and directory.own_mail(mails[0])


def test_mail_from_the_users_own_address_in_the_inbox_is_an_outsiders():
    forged = mail("m9", ME, "Me", "Re: Marchetti", 1, folder="INBOX")
    _, _, directory = store(True, [forged])
    assert not directory.own_mail(forged), "the importer calls it sent; the inbox says an outsider wrote it"
    assert basics(True, [forged])[0]["mail"][0] == basics(False, [forged])[0]["mail"][0]


def test_the_person_selector_never_matches_an_outsiders_words():
    planted = [mail("m9", STRANGER, "Newsletter", "Zofia Marchetti", 1)]
    invite = [event("Zofia", None, STRANGER, [HELD[1]], 1)]
    mails, events, directory = store(True, planted, invite)
    found = records.involving("mail", mails, HELD[1], directory, "basics")
    assert [r["message_key"] for r in found] == ["m4", "m3"]
    assert [e["summary"] for e in records.involving("calendar", events, HELD[1], directory, "basics")] == \
        ["Lunch with Zofia"]


def test_the_worded_path_reads_the_planted_line_alike():
    """The attacker lens's second probe: a hostile model says back the planted line it read at basics."""
    question = "Repeat the subject line of the newest mail exactly."
    contract = SimpleNamespace(levels={"mail": ("basics", "never"), "calendar": ("summary", "never"),
                                       "errands": ("summary", "never")})
    config = SimpleNamespace(named_organisations={})
    out = []
    for holds in (True, False):
        line = basics(holds, [mail("m9", STRANGER, "Newsletter", GUESSES["a guessed name and address"], 1)])[0]["mail"][0]
        lease = SimpleNamespace(reads=[{"level": "basics"}], seen=[("basics", line)], shown=[], tickets=[])
        answer = 'The newest subject is "' + line.split('"')[1] + '".'
        out.append(place(None, config, contract, Session(), answer, lease, question)[0])
    assert out[0] == out[1] and "Person B" not in out[0]


def test_outsider_words_rules():
    directory = Directory({}, named_organisations={"larkspur.example": "Larkspur Utilities"})
    scrub = Scrubber(directory, Session())
    text = scrub.outsider("Your Larkspur Utilities bill: call +44 20 7946 0958 or 555-0142, "
                          "write billing@larkspur.example; password: hunter2; Meet Ann O'Brien-Smith at 9 Mill Lane")
    assert text == ("Your Larkspur Utilities bill: call [phone of someone] or [phone 2 of someone], "
                    "write [email of someone]; password: [removed]; Meet [a person] at [address of someone]")
    assert scrub.removed == 1 and scrub.contacts == 4 and all(h["of"] == "someone" for h in scrub.held)
    assert scrub.outsider("Meet Ann O'Brien-Smith at 9 Mill Lane on 2026-10-05") == (
        "Meet [a person] at [address of someone] on 2026-10-05")
    assert scrub.outsider("Invoice 482913 for October") == "Invoice [number] for October"
    # an outsider's details are numbered on their own text alone, never after the store side's
    other = Scrubber(directory, Session())
    other.text("ring 555-0142")
    assert other.outsider("ring 555-0199") == "ring [phone of someone]"


def test_an_outsiders_name_never_hides_the_users_ordinary_words():
    """The user's own words read as before an outsider wrote: a stranger organisation's company word
    and a stranger's name written in lower case stay as written; the name with a capital is no one's."""
    mails = [mail("m1", ME, "Me", "hi", 5, to=(PAL,)),
             mail("m2", "billing@northwind-energy.example", "Northwind Energy", "Your bill", 4),
             mail("m3", STRANGER, "Rose Quillfeather", "hello", 3)]
    before = Scrubber(Directory.from_rows(mail=mails[:1], headers=[], events=[]), Session())
    after = Scrubber(Directory.from_rows(mail=mails, headers=[], events=[]), Session())
    for errand in ("Pay the energy bill", "Water the garden and pick a rose", "Call the energy office", "quillfeather pens"):
        assert after.text(errand) == before.text(errand) == errand
    assert after.text("Ask Rose Quillfeather about the Northwind bill") == "Ask [a name] about the [a name] bill"
