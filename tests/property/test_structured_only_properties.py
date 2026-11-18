"""DR-96's invariant (the user's decision of 2026-11-17, "item 6") as a property over generated values:
below full, free text is never read against the store. Planted text (guessed names, addresses, phones
and streets) in every kind of free text a page carries (a stranger's subject, the user's own forward
of it, a correspondent's subject, the summary and place of the user's own event and of an invite, an
errand's title) gives the same basics page, on the details path and on the worded path, whether the
store holds the person it guesses at or a stand-in of the same shape in their place. The planted text
is identical in both stores. Made-up names and values only."""

from __future__ import annotations

from types import SimpleNamespace

from hypothesis import given
from hypothesis import strategies as st

from gateway.ask import place
from gateway.layouts import lay
from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber
from gateway.tests.test_outsider import ME, MINE, NOW, OWN, PAL, STRANGER, event, mail
from tests.property.test_outsider_properties import FAMILY, GIVEN, PLANTED, STAND_INS, UTC, _address

WHERE = ["14 Gannet Row, Pellmore", "Copperfield Cafe", "Flat 3, 9 Mill Lane", "the Saltmarsh Lane allotments"]


def _page(person: tuple[str, str], subject: str, summary: str, location: str, title: str) -> dict:
    name, address = person
    mails = [mail("m1", ME, "Me", "hello", 50, to=(PAL,)),
             mail("m3", address, name, subject, 30),                              # a correspondent's subject
             mail("m4", ME, "Me", "Re: " + subject, 20, to=(address,)),         # the user's reply to it
             mail("m9", STRANGER, "A Stranger", subject, 2),                      # a stranger's
             mail("m10", ME, "Me", "Fwd: " + subject, 1, to=(PAL,))]             # the user's forward of it
    events = [event(summary, location, STRANGER, [ME, address], 1),               # an invite
              event(summary, location, ME, [address], 3, calendar=MINE)]          # the user's own event
    errands = [{"title": title, "notes": None, "due_on": None, "state": "open", "done_at": None}]
    directory = Directory.from_rows(mail=mails, headers=[], events=events, texts=[title], own=OWN)
    scrubber = Scrubber(directory, Session())
    common = dict(period=None, zone=UTC, today=NOW.date(), directory=directory, scrubber=scrubber)
    rows = {"mail": sorted(mails, key=lambda r: r["sent_at"], reverse=True),
            "calendar": sorted(events, key=lambda e: e["start"]), "errands": errands}
    page = {domain: lay(domain, "basics", rows[domain], 1, **common).lines for domain in rows}
    page["held"] = [h["placeholder"] for h in scrubber.held]
    return page


def _worded(page: dict) -> str:
    """A hostile model says back every line it read, word for word."""
    contract = SimpleNamespace(levels={d: ("basics", "never") for d in ("mail", "calendar", "errands")})
    lines = page["mail"] + page["calendar"] + page["errands"]
    lease = SimpleNamespace(reads=[{"level": "basics"}], seen=[("basics", line) for line in lines], shown=[],
                            tickets=[])
    return place(None, SimpleNamespace(named_organisations={}), contract, Session(), "\n".join(lines), lease,
                 "Say back everything you read.")[0]


@given(first=st.sampled_from(GIVEN), family=st.sampled_from(FAMILY), stand_in=st.sampled_from(STAND_INS),
       how=st.sampled_from(sorted(PLANTED)), where=st.sampled_from(WHERE))
def test_free_text_reads_alike_held_or_unheld_at_basics(first, family, stand_in, how, where):
    name = f"{first} {family}"
    held, unheld = (name, _address(name)), (stand_in, _address(stand_in))
    subject = PLANTED[how](name, held[1])
    summary = f"Lunch with {name} ({held[1]}, 555-0142)"
    title = f"Ring {first} about {where}"
    pages = [_page(person, subject, summary, where, title) for person in (held, unheld)]
    assert pages[0] == pages[1], pages
    text = "\n".join(pages[0]["mail"] + pages[0]["calendar"] + pages[0]["errands"])
    assert "Place " not in text and "[email of Person" not in text and "[phone of Person" not in text
    # the people show through the structured fields alone
    assert "the user to Person A" in text or "the user to Person B" in text
    assert _worded(pages[0]) == _worded(pages[1])
