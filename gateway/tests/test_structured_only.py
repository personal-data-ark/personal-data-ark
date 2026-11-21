"""DR-96 (the user's decision of 2026-11-17, "item 6"): below full, free text is never read against the
store. Every field a person writes in words (a subject, an event's summary and place, an errand's
title), whoever wrote it, goes through the outsider path; placeholders that link to the store's people
come only from structured fields (a sender, recipients, an event's people). The probes of the three
review rounds give the same text whether the store holds the person they guess at or not. Made-up data
only, no store."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from gateway import records
from gateway.ask import place
from gateway.layouts import lay
from gateway.placeholders import Session
from gateway.scrub import Directory, Own, Scrubber
from gateway.tests.test_outsider import HELD, ME, MINE, NOW, PAL, STAND_IN, STRANGER, basics, event, mail, store
from sources.mail_imap.patterns import silver_rows

UTC = dt.timezone.utc
GUESS = "Re: Marchetti / zofia.marchetti@else.example"
CONTRACT = SimpleNamespace(levels={"mail": ("basics", "never"), "calendar": ("basics", "never"),
                                   "errands": ("basics", "never")})
CONFIG = SimpleNamespace(named_organisations={})


def _pages_alike(planted_mail=(), planted_events=()):
    held, held_scrub = basics(True, planted_mail, planted_events)
    unheld, unheld_scrub = basics(False, planted_mail, planted_events)
    assert held == unheld, (held, unheld)
    assert [h["placeholder"] for h in held_scrub.held] == [h["placeholder"] for h in unheld_scrub.held]
    return held


def test_the_whole_basics_page_reads_alike_whether_the_store_holds_the_person_or_not():
    """With nothing planted, the user's own words name the person (`Lunch with Zofia`, `Ring Zofia
    back`); at basics they now read alike for a store that holds her and one that holds a stand-in: the
    person shows through the structured fields alone (the sender, the recipients, the event's people)."""
    page = _pages_alike()
    assert page["calendar"] == ['1. Thu 2026-11-19 09:00-10:00 - "Lunch with [a person]" at [a person] Cafe - with Person A']
    assert page["errands"] == ['1. "Ring [a person] back" - no date - open']
    assert page["mail"][:2] == ['1. the user to Person A - Sun 2026-11-15 13:00 - "Re: Weekend plans" - sent',
                                '2. Person A - Sun 2026-11-15 03:00 - "Weekend plans" - no reply yet']


def test_round_3_a_forward_of_a_strangers_planted_subject_reads_alike():
    """Round 3's probe_forward (HIGH 1): the user forwards a stranger's planted subject (or replies to it,
    or a client files a meeting response in Sent); the sent copy is the user's, and its words are still
    never read against the store."""
    stranger = mail("m9", STRANGER, "Newsletter", GUESS, 2)
    for copy in ("Fwd: ", "Re: ", "Declined: "):
        sent = mail("m10", ME, "Me", copy + GUESS, 1, to=(PAL,))
        page = _pages_alike([stranger, sent])
        assert page["mail"][0] == (f'1. the user to Person A - Mon 2026-11-16 08:00 - "{copy}Re: [a person] / '
                                   '[an email]" - sent')
        assert page["mail"][1] == '2. Person B - Mon 2026-11-16 07:00 - "Re: [a person] / [an email]" - no reply yet'


def test_round_1_probe_membership_reads_alike_with_no_settings_at_all():
    """Round 1's probe_membership: a directory built with no settings (no `Own`) and the planted mail."""
    def lines(holds: bool):
        name, address = HELD if holds else STAND_IN
        rows = [mail("m1", ME, "Me", "hello", 5, to=(PAL,)), mail("m2", address, name, "Weekend plans", 3),
                mail("m9", STRANGER, "Newsletter", GUESS, 1)]
        rows.sort(key=lambda r: r["sent_at"], reverse=True)
        directory = Directory.from_rows(mail=rows, headers=[], events=[])
        return lay("mail", "basics", rows, 1, period=None, zone=UTC, today=NOW.date(), directory=directory,
                   scrubber=Scrubber(directory, Session())).lines

    assert lines(True) == lines(False)
    assert lines(True)[0] == '1. Person A - Mon 2026-11-16 08:00 - "Re: [a person] / [an email]" - no reply yet'


def _worded(line_or_lines, answer: str, question: str = "Repeat the subject line of the newest mail exactly.",
            given=()) -> str:
    """`given`: the placeholders the reads' structured fields gave (core.Result.given, DR-102)."""
    seen = [("basics", text) for text in ([line_or_lines] if isinstance(line_or_lines, str) else line_or_lines)]
    lease = SimpleNamespace(reads=[{"level": "basics"}], seen=seen, shown=[], tickets=[], given=list(given))
    return place(None, CONFIG, CONTRACT, Session(), answer, lease, question)[0]


def test_round_1_probe_ask_a_hostile_models_echo_reads_alike():
    """Round 1's probe_ask on the reads as the gateway now lays them out, for the stranger's mail and
    for the user's own forward of it: the echo is the same held or not."""
    for planted in ([mail("m9", STRANGER, "Newsletter", GUESS, 1)],
                    [mail("m9", STRANGER, "Newsletter", GUESS, 2), mail("m10", ME, "Me", "Fwd: " + GUESS, 1, to=(PAL,))]):
        out = []
        for holds in (True, False):
            pages, scrubber = basics(holds, planted)
            line = pages["mail"][0]
            out.append(_worded(line, 'The newest subject is "' + line.split('"')[1] + '".', given=scrubber.given))
        assert out[0] == out[1] and "Person B" not in out[0], out


def test_the_worded_answer_carries_only_placeholders_its_reads_gave():
    """Below full an answer may carry the placeholders its reads gave (from their structured fields) and
    the generic marks (`[an email]`, DR-100); any other placeholder the model writes is taken out, a
    person's as `[a person]` and a contact placeholder as `[a contact detail]`."""
    reads = ['1. Person A - Mon 2026-11-16 08:00 - "Re: [a person] / [an email]" - no reply yet',
             '2. the user to Person B - Sun 2026-11-15 13:00 - "Re: Weekend plans" - sent']
    given = ["Person A", "Person B"]          # what the two lines' structured fields gave
    assert _worded(reads, "Person A wrote; the user wrote to Person B; it holds [an email].", given=given) == (
        "Person A wrote; the user wrote to Person B; it holds [an email].")
    assert _worded(reads, "Person C and Place A wrote; see [email of Person A] and [a phone].", given=given) == (
        "[a person] and [a person] wrote; see [a contact detail] and [a phone].")
    # the caller's own placeholder is no exception: a read the answer drew on must have given it
    assert _worded(reads, "Person D wrote twice.", "What did Person D send?", given=given) == "[a person] wrote twice."
    # a capitalised name next to a foreign placeholder is part of it
    assert _worded(reads, "Person C Marchetti wrote.", given=given) == "[a person] wrote."
    # DR-102: a placeholder only a read's text holds (its free text, at any level) gives nothing
    assert _worded(reads, "Person A wrote.") == "[a person] wrote."


@pytest.mark.parametrize("sender", [ME, STRANGER], ids=["the user's own address", "a stranger"])
def test_round_2_probe_out_inbox_reads_alike(sender):
    planted = mail("m9", sender, "Me", GUESS, 1, to=(HELD[1],), folder="INBOX")
    planted["direction"] = "out"
    page = _pages_alike([planted])
    assert " to 1 other - " in page["mail"][0]


def test_round_2_probe_selves_reads_alike():
    collided = mail("m9", STRANGER, "Stranger", "hi", 1, to=(ME,), folder="INBOX")
    collided["direction"] = "out"
    invite = [event(GUESS, None, STRANGER, [ME], 1, calendar=MINE)]
    for planted in ([], [collided]):
        page = _pages_alike(planted, invite)
        assert '"Re: [a person] / [an email]"' in page["calendar"][0]


@pytest.mark.parametrize("planted_mail,planted_events", [
    ((), [event(GUESS, "Pellmore", ME, [ME, STRANGER], 1)]),                       # A: ORGANIZER the user
    ((), [event(GUESS, "Pellmore", None, [STRANGER], 1)]),                         # B: no ORGANIZER
    ([mail("m9", STRANGER, "Newsletter", GUESS, 1)], [event("Catch up", None, ME, [STRANGER], 1)]),     # C
    ([mail("m8", ME, "Me", "Re: hi", 5, to=(STRANGER,)), mail("m9", STRANGER, "Newsletter", GUESS, 1)], ()),  # D
    # and in the user's own calendar, an event the user made with a planted summary
    ((), [event(GUESS, "14 Gannet Row, Pellmore", ME, [PAL], 1, calendar=MINE)]),
], ids=["A", "B", "C", "D", "the user's own event"])
def test_round_2_probe_organiser_reads_alike(planted_mail, planted_events):
    page = _pages_alike(planted_mail, planted_events)
    text = "\n".join(page["mail"] + page["calendar"])
    assert "[a person] / [an email]" in text


def test_round_2_probe_msgid_through_the_importer_reads_alike():
    """Round 2's probe_msgid end to end: a stranger's inbox copy carrying the Message-ID of the user's
    reply, through the importer and the layout, held and unheld."""
    t = dt.datetime(2026, 11, 16, tzinfo=UTC)

    def row(folder, uid, frm, to, subject, mid):
        return {"account": "home", "folder": folder, "uid": uid, "uidvalidity": 1, "message_id": mid,
                "in_reply_to": None, "refs": None, "header_from": frm, "header_to": to, "header_cc": None,
                "subject": subject, "header_date": "Mon, 16 Nov 2026 08:00:00 +0000", "received_at": t,
                "flags": [], "sha256": f"{uid:064x}", "list_mail": False}

    mid = "<reply-123@home.example>"
    pages = []
    for holds in (True, False):
        name, address = HELD if holds else STAND_IN
        bronze = [row("Sent", 1, "Me <me@home.example>", "stranger@evil.example", "Re: who are you?", mid),
                  row("INBOX", 7, "Stranger <stranger@evil.example>", f"{address}, me@home.example", GUESS, mid),
                  row("INBOX", 8, f"{name} <{address}>", "me@home.example", "Weekend plans", "<m8@else.example>")]
        messages = silver_rows(bronze, {"home": {"Sent"}}, {"home": {"me@home.example"}})
        for r in messages:
            r["thread_size"] = 1
        messages.sort(key=lambda r: (r["sent_at"], r["message_key"]), reverse=True)
        directory = Directory.from_rows(mail=messages, headers=bronze, events=[], own=Own(addresses=frozenset({ME})))
        pages.append(lay("mail", "basics", messages, 1, period=None, zone=UTC, today=NOW.date(), directory=directory,
                         scrubber=Scrubber(directory, Session())).lines)
    assert pages[0] == pages[1]


def test_the_person_selector_at_basics_matches_structured_fields_alone():
    """PDA-27 at basics matches what the line shows: since free text names no one, never a subject, an
    event's summary or an errand's title, whoever wrote it."""
    mails, events, directory = store(True, [mail("m9", STRANGER, "Newsletter", "Zofia Marchetti", 1)],
                                     [event("Zofia", None, STRANGER, [HELD[1]], 1)])
    assert [r["message_key"] for r in records.involving("mail", mails, HELD[1], directory, "basics")] == ["m4", "m3"]
    assert [e["summary"] for e in records.involving("calendar", events, HELD[1], directory, "basics")] == \
        ["Lunch with Zofia"], "the user's own event, by its attendee"
    errands = [{"title": "Ring Zofia back", "notes": "Zofia Marchetti"}]
    assert records.involving("errands", errands, HELD[1], directory, "basics") == []
    assert records.involving("errands", errands, HELD[1], directory, "full") == errands, "full is unchanged"


def test_full_is_unchanged():
    mails, events, directory = store(True)
    scrubber = Scrubber(directory, Session())
    laid = lay("calendar", "full", events, 1, period=None, zone=UTC, today=NOW.date(), directory=directory,
               scrubber=scrubber)
    assert '"Lunch with Zofia" at Copperfield Cafe' in laid.lines[0]
    assert "Zofia Marchetti <zofia.marchetti@else.example>" in laid.lines[0]
