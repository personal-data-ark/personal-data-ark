"""DR-75: below full, the words an outsider wrote (a subject from an address the user never wrote to,
an invite the user did not make, a display name) are placed without asking the store, so a planted
record reads the same whether the store holds the person it names or not, on the details path and
on the worded path; the store's own side is read as before. Made-up data only, no store."""

from __future__ import annotations

import datetime as dt
import re
from types import SimpleNamespace

import pytest

from gateway import records
from gateway.ask import place
from gateway.layouts import lay
from gateway.placeholders import Session
from gateway.scrub import Directory, Own, Scrubber

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 16, 9, 0, tzinfo=UTC)
ME = "me@home.example"
PAL = "pal@else.example"
HELD = ("Zofia Marchetti", "zofia.marchetti@else.example")
STAND_IN = ("Quentin Oyelaran", "quentin.oyelaran@else.example")
STRANGER = "stranger@evil.example"
# The calendar the settings mark as the user's own events (DR-87); every other calendar (the main one
# invitations reach, a subscribed feed) is an outsider's.
MINE = "mine"
OWN = Own(calendars=frozenset({MINE}))


def mail(key, frm, name, subject, hours, to=(ME,), folder=None):
    out = frm == ME
    return {"message_key": key, "direction": "out" if out else "in", "folder": folder or ("Sent" if out else "INBOX"),
            "from_address": frm, "from_name": name, "to_addresses": list(to), "cc_addresses": [],
            "subject": subject, "sent_at": NOW - dt.timedelta(hours=hours), "answered": False, "thread_key": key,
            "thread_size": 1}


def event(summary, location, organizer, attendees, days, calendar="main"):
    start = NOW + dt.timedelta(days=days)
    return {"calendar": calendar, "summary": summary, "location": location, "description": None, "organizer": organizer,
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
    events = [*planted_events, event(f"Lunch with {first}", "Copperfield Cafe", ME, [address], 3, calendar=MINE)]
    directory = Directory.from_rows(mail=mails, headers=[], events=events, texts=[f"Ring {first} back"], own=OWN)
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
    # the contact details it holds are held alike, owned by no one (no owner at all since DR-100)
    assert [h["placeholder"] for h in held_scrub.held if h["record"] == 1] == \
        [h["placeholder"] for h in unheld_scrub.held if h["record"] == 1]
    assert all(h["of"] is None for h in held_scrub.held if h["record"] == 1)


def test_the_reviewers_probe_reads_alike():
    """The attacker lens's probe: one planted mail, a guessed name and address in its subject."""
    planted = [mail("m9", STRANGER, "Newsletter", "Re: Marchetti / zofia.marchetti@else.example", 1)]
    assert basics(True, planted)[0]["mail"][0] == basics(False, planted)[0]["mail"][0] == (
        '1. Person A - Mon 2026-11-16 08:00 - "Re: [a person] / [an email]" - no reply yet')


def test_a_planted_invite_reads_alike_and_its_people_are_counted():
    invite = [event("Lunch with Zofia Marchetti", "14 Gannet Row, Pellmore", STRANGER,
                    [ME, HELD[1], STAND_IN[1], "Zofia Marchetti <zofia.m@else.example>"], 1)]
    held, _ = basics(True, planted_events=invite)
    unheld, _ = basics(False, planted_events=invite)
    assert held["calendar"][0] == unheld["calendar"][0]
    assert held["calendar"][0].endswith('"Lunch with [a person]" at [an address] - with 4 others')
    # the user's own lunch: its words read against no one since DR-96, its person shown by the attendee
    assert '"Lunch with [a person]"' in held["calendar"][1] and held["calendar"][1].endswith("with Person A")


def test_an_outsiders_display_name_changes_nothing_the_store_side_shows():
    """A stranger's display name (or address) carrying a held person's name neither makes that name
    shared nor gives it to the stranger: the user's own words read as before."""
    store_side = ("errands", "calendar")
    plain, _ = basics(True, order=store_side)
    for planted in ([mail("m9", STRANGER, "Zofia Marchetti", "hi", 1)],
                    [mail("m9", "zofia.marchetti@evil.example", None, "hi", 1)],
                    [mail("m9", STRANGER, "x", "hi", 1, to=("Zofia Marchetti <me@home.example>",))]):
        with_planted, _ = basics(True, planted, order=store_side)
        assert with_planted == plain and plain["errands"] == ['1. "Ring [a person] back" - no date - open']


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
    # a contact detail is the fixed word of its kind, with no number and no owner (DR-100)
    assert text == ("Your Larkspur Utilities bill: call [a phone] or [a phone], "
                    "write [an email]; password: [removed]; Meet [a person] at [an address]")
    assert scrub.removed == 1 and scrub.contacts == 4 and all(h["of"] is None for h in scrub.held)
    assert scrub.outsider("Meet Ann O'Brien-Smith at 9 Mill Lane on 2026-10-05") == (
        "Meet [a person] at [an address] on 2026-10-05")
    assert scrub.outsider("Invoice 482913 for October") == "Invoice [number] for October"
    # a detail is never numbered, after the store side's or another record's (DR-100)
    other = Scrubber(directory, Session())
    other.text("ring 555-0142")
    assert other.outsider("ring 555-0199") == "ring [a phone]"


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


# --- round 2 (DR-86 to DR-88): "the user's own" comes from the user's account, never from a header ---

GUESS = "Re: Marchetti / zofia.marchetti@else.example"


def _alike(planted_mail=(), planted_events=(), domain="mail", index=0):
    held, held_scrub = basics(True, planted_mail, planted_events)
    unheld, unheld_scrub = basics(False, planted_mail, planted_events)
    assert held[domain][index] == unheld[domain][index], (held[domain][index], unheld[domain][index])
    return held[domain][index]


@pytest.mark.parametrize("sender", [ME, STRANGER], ids=["the user's own address", "a stranger"])
def test_an_out_row_outside_the_sent_folder_counts_its_recipients(sender):
    """The attacker lens's probe_out_inbox (HIGH 1): an `out` row in the inbox (a From of the user's
    address, or a Message-ID collision an older import made) names the held person as its recipient:
    counted, never placed, so it reads alike whether the store holds her or not."""
    planted = mail("m9", sender, "Me", "hello", 1, to=(HELD[1],), folder="INBOX")
    planted["direction"] = "out"
    line = _alike([planted])
    assert " to 1 other - " in line and "Person B" not in line
    _, _, directory = store(True, [planted])
    assert records.involving("mail", [planted], HELD[1], directory, "basics") == []


def test_a_received_copy_from_the_users_own_address_with_planted_recipients_reads_alike():
    """What the importer now gives such a copy (DR-86): `in`, its recipients never shown, its subject an
    outsider's."""
    planted = mail("m9", ME, "Me", GUESS, 1, to=(HELD[1], STAND_IN[1]), folder="INBOX")
    planted["direction"] = "in"
    line = _alike([planted])
    assert line.startswith("1. the user - ") and "[a person] / [an email]" in line


def test_a_stranger_the_importer_once_called_out_is_never_the_user():
    """probe_selves: an `out` row in the inbox from a stranger does not make the stranger one of the
    user's own addresses, so its invites stay an outsider's."""
    collided = mail("m9", STRANGER, "Stranger", "hi", 1, to=(ME,), folder="INBOX")
    collided["direction"] = "out"
    invite = [event(GUESS, None, STRANGER, [ME], 1, calendar=MINE)]
    for planted in ([], [collided]):
        line = _alike(planted, invite, "calendar")
        assert '"Re: [a person] / [an email]"' in line and line.endswith("with 1 other")
    _, _, directory = store(True, [collided], invite)
    assert STRANGER not in directory.selves


@pytest.mark.parametrize("organizer", [ME, None], ids=["ORGANIZER the user", "no ORGANIZER"])
def test_an_invite_is_never_the_users_by_its_organiser(organizer):
    """probe_organiser A and B (HIGH 2): an event outside the calendars the settings mark as the
    user's own events is an outsider's, whatever ORGANIZER says or when it says nothing."""
    invite = [event(GUESS, "Pellmore", organizer, [ME, STRANGER], 1)]
    line = _alike(planted_events=invite, domain="calendar")
    assert '"Re: [a person] / [an email]" at [a person] - with 1 other' in line


def test_an_invites_attendee_is_never_a_correspondent():
    """probe_organiser C: an invite outside the user's own events makes no one a correspondent, so
    the attendee's later mail is an outsider's."""
    invite = [event("Catch up", None, ME, [STRANGER], 1)]
    line = _alike([mail("m9", STRANGER, "Newsletter", GUESS, 1)], invite)
    assert '"Re: [a person] / [an email]"' in line
    assert STRANGER not in store(True, [], invite)[2].correspondents


def test_in_the_users_own_calendar_an_event_another_organised_is_still_an_invite():
    mails, events, directory = store(True, [], [event("Lunch with Zofia", None, STRANGER, [ME], 1, calendar=MINE)])
    assert not directory.own_event(events[0]) and directory.own_event(events[1])
    assert directory.own_event(event("Swim", None, None, [], 1, calendar=MINE))
    assert not directory.own_event(event("Swim", None, None, [], 1, calendar="main"))


def test_list_mail_is_an_outsiders_even_from_a_correspondent():
    """probe_organiser D, the list case (MEDIUM 3): the user once wrote to a list (or to someone who
    then writes through one); a message any list or bulk sender sent reads alike."""
    wrote = mail("m8", ME, "Me", "Re: hi", 5, to=(STRANGER,))
    listed = mail("m9", STRANGER, "Garden Club", GUESS, 1)
    listed["list_mail"] = True
    line = _alike([wrote, listed])
    assert '"Re: [a person] / [an email]"' in line
    _, _, directory = store(True, [wrote, listed])
    assert STRANGER in directory.correspondents and not directory.own_mail(listed)


@pytest.mark.parametrize("role", ["noreply@shop.example", "no-reply@shop.example", "info@shop.example",
                                  "support@shop.example", "notifications@shop.example",
                                  "mailer-daemon@else.example", "garden-club-owner@lists.example",
                                  "owner-garden-club@lists.example", "garden-club-request@lists.example"])
def test_a_role_or_a_lists_own_address_is_never_a_correspondent(role):
    wrote = mail("m8", ME, "Me", "Re: your order", 5, to=(role,))
    line = _alike([wrote, mail("m9", role, "Shop", GUESS, 1)])
    assert '"Re: [a person] / [an email]"' in line
    assert role not in store(True, [wrote])[2].correspondents


def test_the_users_own_addresses_come_from_the_settings_and_the_sent_folder_alone():
    from gateway.scrub import Own as OwnOf

    other = "me.too@home.example"
    mails = [mail("m1", ME, "Me", "hi", 5, to=(PAL,)), mail("m2", other, "Me Too", "note", 4, folder="INBOX")]
    plain = Directory.from_rows(mail=mails, headers=[], events=[])
    listed = Directory.from_rows(mail=mails, headers=[], events=[], own=OwnOf(addresses=frozenset({other})))
    assert plain.selves == {ME} and listed.selves == {ME, other}
    # a header block from the user's own address outside a sent folder names no one the user's
    planted = {"account": None, "folder": "Archive", "header_from": f"Me <{ME}>", "header_to": "Zofia <x@else.example>"}
    assert "x@else.example" not in Directory.from_rows(mail=mails, headers=[planted], events=[]).people
    planted["folder"] = "Sent"
    assert "x@else.example" in Directory.from_rows(mail=mails, headers=[planted], events=[]).people


def test_the_users_own_comes_from_the_settings_through_the_sources_and_not_the_gateway():
    """The user's own side is the sources' decision (G1, DR-241), made when gold is built: the mailboxes' own
    addresses and the calendars marked `own_events` (every calendar of the demo's store). The gateway no longer
    reads them from the settings."""
    import gateway.__main__ as gateway_main
    from sources import config, runner

    assert not hasattr(gateway_main, "own_of")
    box = config.MailAccount("home", "imap.home.example", 993, "me", "made-up", addresses=("me@home.example",))
    calendars = (config.CalendarSource("mine", own_events=True), config.CalendarSource("main"),
                 config.CalendarSource("feed", own_events=False))
    plan = config.Plan((box,), calendars, "UTC", 400, 400, None, None, demo=False)
    assert runner.own_of(plan) == Own(addresses=frozenset({ME}), calendars=frozenset({MINE}))
    demo = config.Plan((), (config.CalendarSource("demo"),), "UTC", 400, 400, None, None, demo=True)
    assert runner.own_of(demo) == Own(every_calendar=True)


def test_a_caseless_scripts_words_may_be_a_name_in_an_outsiders_words():
    """Round 2, privacy LOW 1: a script without capitals cannot show a name by its first letter."""
    scrub = Scrubber(Directory({}), Session())
    assert scrub.outsider("Lunch with 王芳 on Friday") == "Lunch with [a person] on Friday"
    assert scrub.outsider("Dinner with نور الهدى and שרה") == "Dinner with [a person] and [a person]"
    assert scrub.outsider("lunch on friday") == "lunch on friday", "lower-case Latin words stay as before"


def test_one_street_with_and_without_its_number_is_one_place():
    """Round 2, privacy LOW 2 (probe_place): one placeholder, keyed by the street alone (no number in the map)."""
    mails = [mail("m1", ME, "Me", "Meet at 14 Rosemary Lane", 5, to=(PAL,))]
    session = Session()
    scrub = Scrubber(Directory.from_rows(mail=mails, headers=[], events=[], texts=["Drop keys at 14 Rosemary Lane"]),
                     session)
    assert scrub.text("Drop keys at 14 Rosemary Lane, then Rosemary Lane again, and Rosemary Lane 14, Pellmore") == (
        "Drop keys at Place A, then Place A again, and Place A")
    assert session.by_placeholder == {"Place A": ("place", "rosemary lane")}
    assert scrub.text("and 3 Gannet Row") == "and Place B", "another street, another place"


def test_a_header_block_whose_list_mail_is_unknown_is_list_mail():
    """Round 3's LOW 4 (DR-99): a bronze row read before `list_mail` was kept (null) counts as list mail,
    as silver counts it: a correspondent's header block names no one then."""
    mails = [mail("m1", ME, "Me", "hi", 5, to=(PAL,))]
    block = {"account": "a", "folder": "INBOX", "header_from": f"Pal <{PAL}>",
             "header_to": "Zofia Marchetti <zofia.marchetti@else.example>", "header_cc": None}
    for list_mail, named in ((None, False), (True, False), (False, True)):
        directory = Directory.from_rows(mail=mails, headers=[dict(block, list_mail=list_mail)], events=[])
        assert ("zofia.marchetti@else.example" in directory.people) is named, list_mail


def test_round_3b_probe_numbering_a_planted_detail_never_compares_with_the_users():
    """Round 3b's HIGH 1 (DR-100): a stranger's planted address or email on the user's page read the same
    whether the user's own event or subject held the same value or another; free-text marks carry no
    number to compare."""
    def calendar(users_place):
        events = [event("Physio", users_place, ME, [], 1, calendar=MINE),
                  event("Coffee?", "14 Fernhill Road", STRANGER, [ME], 2)]
        d = Directory.from_rows(mail=[mail("m1", ME, "Me", "hi", 5, to=(PAL,))], headers=[], events=events, own=OWN)
        return lay("calendar", "basics", events, 1, period=None, zone=UTC, today=NOW.date(), directory=d,
                   scrubber=Scrubber(d, Session())).lines

    def mailbox(real):
        rows = [mail("m2", STRANGER, "S", "About zofia.marchetti@else.example", 1),
                mail("m1", ME, "Me", f"Fwd: invoice for {real}", 2, to=(PAL,))]
        d = Directory.from_rows(mail=rows, headers=[], events=[], own=OWN)
        return lay("mail", "basics", sorted(rows, key=lambda r: r["sent_at"]), 1, period=None, zone=UTC,
                   today=NOW.date(), directory=d, scrubber=Scrubber(d, Session())).lines

    assert calendar("14 Fernhill Road") == calendar("3 Larch Close")
    assert '"Coffee?" at [an address]' in calendar("14 Fernhill Road")[1]
    assert mailbox("zofia.marchetti@else.example") == mailbox("quentin@else.example")
    assert '"About [an email]"' in mailbox("quentin@else.example")[1]


@pytest.mark.parametrize("text, expected", [
    ("Re: Person B / [email of Person B] / the user", "Re: [a person] / [a person] / [a person]"),
    ("Organisation A invoice", "[a person] invoice"),
    ("Lunch w Place A", "Lunch w [a person]"),
    ("PERSON B", "[a person]"),
    ("Fwd: Person  B and Person C", "Fwd: [a person] and [a person]"),
    ("Person AB", "[a person]"),
    ("Person B's notes", "[a person]'s notes"),
    ("PersonB wrote", "[a person] wrote"),
    ("see [phone 2 of Person A] or [an email]", "see [a person] or [a person]"),
    ("[a person] said hi", "[a person] said hi"),
    ("Personal note on the Place", "Personal note on the Place"),
])
def test_round_3b_probe_words_placeholder_shaped_free_text_is_no_placeholder(text, expected):
    """Round 3b's LOW 3 (DR-102): below full, free text shaped like a placeholder or a mark the gateway
    writes is `[a person]`, never kept as one the gateway gave."""
    assert Scrubber(Directory({}), Session()).words(text) == expected


def test_below_full_no_thread_and_replied_only_from_the_servers_flag():
    """DR-104 (the user's decision of 2026-11-18; it replaces DR-101's proven size): below full a line
    shows no thread at all, and "replied" only where the server's \\Answered flag is set, whatever the
    importer's own `answered` says; at full the store's own count and "replied" as before. The summary's
    "no reply yet" count follows the flag alone too."""
    row = dict(mail("m1", STRANGER, "S", "hello", 1), thread_size=3, answered=True, answered_flag=False)
    d = Directory.from_rows(mail=[row], headers=[], events=[], own=OWN)

    def line(level, r):
        return lay("mail", level, [r], 1, period=None, zone=UTC, today=NOW.date(), directory=d,
                   scrubber=Scrubber(d, Session())).lines[0]

    def waiting(r):
        period = SimpleNamespace(days=lambda: 1)
        laid = lay("mail", "summary", [r], 1, period=period, zone=UTC, today=NOW.date(), directory=d, scrubber=None)
        return laid.lines[1]
    assert line("full", row).endswith(" - replied (3 in the thread)")
    assert line("basics", row).endswith(" - no reply yet"), "no thread, and the importer's own reply unread"
    assert line("basics", dict(row, answered=False, answered_flag=True)).endswith(" - replied")
    assert line("basics", {k: v for k, v in row.items() if k != "answered_flag"}).endswith(" - no reply yet")
    assert waiting(row).endswith("1 received messages have no reply yet.")
    assert waiting(dict(row, answered=False, answered_flag=True)).endswith("0 received messages have no reply yet.")


@pytest.mark.parametrize("text", ["write to jo.bloggs@PLACE-UK.EXAMPLE today", "write to jo.bloggs@PERSON-AB.EXAMPLE",
                                  "mail ORGANISATION.AB@x.example"])
def test_round_3c_probe_shaped_an_address_shaped_like_a_placeholder_is_still_an_email(text):
    """Round 3c's LOW 4 (DR-103): the placeholder-shaped pass runs after the contact details, so an email
    whose domain or local part looks like a placeholder is `[an email]`, held for its ticket, and no part
    of it crosses."""
    scrub = Scrubber(Directory({}), Session())
    out = scrub.words(text)
    assert "[an email]" in out and "@" not in out and "[a person]" not in out
    assert [h["placeholder"] for h in scrub.held] == ["[an email]"]


@pytest.mark.parametrize("text, expected", [
    ("[email of jo@x.example]", "[a person] [an email]"),
    ("[an email jo@x.example]", "[a person] [an email]"),
    ("[an email jo@x.example and more]", "[a person] [an email]"),
    ("[a phone +44 20 7946 0958]", "[a person] [a phone]"),
    ("[address of 10 Downing Street]", "[a person] [an address]"),
    ("[email of jo@x.example] and [email of al@y.example]", "[a person] [an email] and [a person] [an email]"),
    ("Person jo@x.example", "Person [an email]")])
def test_round_3d_probe_mark_swallowed_a_held_detail_always_shows_its_mark(text, expected):
    """Round 3d's LOW 4: the placeholder-shaped pass swallowed a contact detail's mark set aside inside a
    bracket shaped like a mark (`[email of jo@x.example]` read `[a person]` while its `[an email]` was
    still held for a ticket), or left it inside one (`[an email [an email]]`). Now the mark follows the
    `[a person]` that stands for the shape: exactly one mark of its kind per held detail, never nested."""
    scrub = Scrubber(Directory({}), Session())
    out = scrub.words(text)
    assert out == expected
    held = [h["placeholder"] for h in scrub.held]
    assert sorted(held) == sorted(m for m in re.findall(r"\[an email\]|\[a phone\]|\[an address\]", out))
    assert not re.search(r"\[[^\[\]]*\[", out), "no mark inside another bracket"


MARK = re.compile(r"\[(?:an email|a phone|an address)\]")


@pytest.mark.parametrize("text", [
    # round 3e, the attacker's probe_marks
    "[email of jo@x.example]", "[email " + "x" * 45 + " jo@x.example]", "[email of " + "y" * 45 + " jo@x.example]",
    "[the person jo@x.example ann@y.example]", "[email of jo@x.example] and [phone +44 20 7946 0958]",
    "[[email jo@x.example]]", "[address 10 Downing Street London]",
    "[email of Person B 2 jo@x.example " + "z" * 41 + "]", "Person jo@x.example", "[ email\tjo@x.example ]",
    "[email%20jo@x.example]", "[email](mailto:jo@x.example)",
    # round 3e, the privacy lens's probe_marks
    "[Email: jo@x.example]", "[email of [jo@x.example]]", "[email of jo@x.example and +44 20 7946 0958]",
    "[the address 3 of 14 Rosemary Lane]", "[a person jo@x.example]", "[contact detail 2 jo@x.example]",
    "[name of Person B, jo@x.example, 07700 900123, 14 Rosemary Lane]", "[email of " + "x" * 39 + " jo@x.example]",
    "[ an email\tjo@x.example ]", "[email of jo@x.example]" * 3, "Person B jo@x.example",
    # longer and deeper still
    "[email of " + "w " * 400 + "jo@x.example]", "[email of [[[[jo@x.example]]]] and [x] more]",
    "[name [of [Person B] jo@x.example] 14 Rosemary Lane]", "[" * 40 + "email jo@x.example" + "]" * 40])
def test_round_3e_no_mark_inside_a_mark_shaped_bracket_whatever_its_length_or_nesting(text):
    """Round 3e's LOW 3 (both lenses, DR-117): past 40 characters, or nested, a contact detail's mark was
    left inside a bracket shaped like a mark (`[email xxx... [an email]]`, `[email of [[an email]]]`). Now
    no mark is inside any bracket, and each held detail shows exactly one mark of its kind."""
    scrub = Scrubber(Directory({}), Session())
    out = scrub.words(text)
    held = sorted(h["placeholder"] for h in scrub.held)
    assert held and sorted(MARK.findall(out)) == held
    depth = 0
    for m in re.finditer(r"\[(?:an email|a phone|an address)\]|[\[\]]", out.replace("[a person]", "")):
        if m.group() == "[":
            depth += 1
        elif m.group() == "]":
            depth = max(0, depth - 1)
        else:
            assert depth == 0, f"a mark inside a bracket: {out!r}"


def test_messages_sent_at_one_moment_are_ordered_by_a_keyed_hash_never_their_key():
    """DR-103: newest first; at the same moment by a keyed hash of each row's own header block, so the
    order never follows a Message-ID or whether another message under it is held."""
    from gateway.records import in_mail_order
    at = NOW
    rows = [{"message_key": "<a@x>", "sha256": "1" * 64, "sent_at": at},
            {"message_key": "<a@x>#" + "2" * 64, "sha256": "2" * 64, "sent_at": at},
            {"message_key": "<z@x>", "sha256": "3" * 64, "sent_at": at + dt.timedelta(minutes=1)}]
    for key in (b"k" * 32, b"j" * 32):
        ordered = in_mail_order(rows, key)
        assert ordered[0]["message_key"] == "<z@x>"
        renamed = in_mail_order([dict(r, message_key=f"<{i}@y>") for i, r in enumerate(rows)], key)
        assert [r["sha256"] for r in renamed] == [r["sha256"] for r in ordered], "the key plays no part"
