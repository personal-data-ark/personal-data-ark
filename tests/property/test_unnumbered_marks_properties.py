"""DR-100's invariant as a property over generated values: below full, a contact detail in free text is
the fixed word of its kind with no number and no owner, so the page never says whether two details are
one. A planted detail next to a record holding the same value or a different one gives the same page
(on one page, across records and domains), and two equal details in one record read as two different
ones do; the tickets hold each occurrence on its own and name them within their record alone. Made-up
values only."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from gateway import cards
from gateway.layouts import lay, release
from gateway.placeholders import Session
from gateway.scrub import Directory, Scrubber
from gateway.tests.test_outsider import ME, MINE, NOW, OWN, PAL, STRANGER, event, mail
from tests.property.test_outsider_properties import UTC

LOCALS = ["zofia.marchetti", "quentin", "ann.smith", "o.brien", "rose-q", "will.turner"]
DOMAINS = ["else.example", "home.example", "clinic.example"]
STREETS = ["Fernhill Road", "Larch Close", "Gannet Row", "Mill Lane", "Saltmarsh Lane"]


def _value(kind: str, i: int, j: int) -> str:
    if kind == "email":
        return f"{LOCALS[i % len(LOCALS)]}@{DOMAINS[j % len(DOMAINS)]}"
    if kind == "phone":
        return f"555-01{i % 10}{j % 10}"
    return f"{i % 40 + 1} {STREETS[j % len(STREETS)]}"


KIND = st.sampled_from(["email", "phone", "address"])
PICK = st.tuples(st.integers(0, 39), st.integers(0, 4))


def _distinct(kind: str, a: tuple, b: tuple) -> tuple[str, str]:
    """A value and a different one of the same kind (the second shifted when they would be equal)."""
    one, other = _value(kind, *a), _value(kind, *b)
    if one == other:
        other = _value(kind, a[0] + 1, a[1] + 1)
    return one, other


def _page(users: str, guess: str):
    """The user's own event and sent mail hold `users`; a stranger's invite and mail plant `guess`."""
    events = [event("Physio", users, ME, [], 1, calendar=MINE),
              event("Coffee?", guess, STRANGER, [ME], 2)]
    mails = [mail("m2", STRANGER, "S", f"About {guess}", 1), mail("m1", ME, "Me", f"Fwd: note for {users}", 2, to=(PAL,))]
    directory = Directory.from_rows(mail=mails, headers=[], events=events, own=OWN)
    scrubber = Scrubber(directory, Session())
    common = dict(period=None, zone=UTC, today=NOW.date(), directory=directory, scrubber=scrubber)
    page = (lay("calendar", "basics", events, 1, **common).lines
            + lay("mail", "basics", sorted(mails, key=lambda r: r["sent_at"]), 1, **common).lines)
    return page, scrubber


@given(kind=KIND, a=PICK, b=PICK)
def test_a_planted_detail_reads_alike_next_to_an_equal_or_a_different_value_on_one_page(kind, a, b):
    guess, other = _distinct(kind, a, b)
    same, same_scrub = _page(guess, guess)
    different, different_scrub = _page(other, guess)
    assert same == different, (same, different)
    assert [(h["record"], h["placeholder"], h["label"], h["of"]) for h in same_scrub.held] == \
        [(h["record"], h["placeholder"], h["label"], h["of"]) for h in different_scrub.held]
    assert guess not in "\n".join(same) and other not in "\n".join(different)


def _one_record(first: str, second: str):
    rows = [mail("m1", STRANGER, "S", f"About {first} and {second}", 1)]
    directory = Directory.from_rows(mail=rows, headers=[], events=[], own=OWN)
    scrubber = Scrubber(directory, Session())
    lines = lay("mail", "basics", rows, 1, period=None, zone=UTC, today=NOW.date(), directory=directory,
                scrubber=scrubber).lines
    return lines, scrubber


@given(kind=KIND, a=PICK, b=PICK)
def test_two_equal_details_in_one_record_read_as_two_different_ones(kind, a, b):
    one, other = _distinct(kind, a, b)
    equal, equal_scrub = _one_record(one, one)
    different, different_scrub = _one_record(one, other)
    assert equal == different, (equal, different)
    # each occurrence its own ticket item, equal values or not; named within the record alone
    assert len(equal_scrub.held) == len(different_scrub.held) == 2
    held_equal = {"kind": "contacts", "contacts": equal_scrub.held}
    held_different = {"kind": "contacts", "contacts": different_scrub.held}
    names = cards.contact_names(release(held_equal, Session())["contacts"])
    assert names == cards.contact_names(release(held_different, Session())["contacts"])
    word = equal_scrub.held[0]["placeholder"]
    assert names == [f"{word} (1 of 2 in this record)", f"{word} (2 of 2 in this record)"]
    assert [c["value"] for c in release(held_equal, Session())["contacts"]] == [one, one]
    assert [c["value"] for c in release(held_different, Session())["contacts"]] == [one, other]
