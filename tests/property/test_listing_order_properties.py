"""DR-115's invariant as a property, over every listing `get_details` gives (mail, the calendar,
errands): the order of the records (and so every page, page boundary, record number and ticket)
never follows a word anyone wrote. Records that differ only in what a sender wrote (a subject, a
summary, a place, a description, a name, an errand's words) fall in exactly the same order, and
changing one record's words never moves any other record. Round 3e's probe_cal_order (a stranger's
invites at the user's start, "Lunch with A" to "Lunch with Z", bracketing the user's hidden name)
recovers nothing. No store: a fake connection hands back the rows (the calendar's as gold's occurrences, built
from them by the sources' own code, G1). Made-up values only."""

from __future__ import annotations

import datetime as dt
import string

from hypothesis import given, settings
from hypothesis import strategies as st

from gateway import records
from gateway.layouts import lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.scrub import Directory, Own, Scrubber
from sources import gold, people

UTC = dt.timezone.utc
DAY = dt.date(2026, 11, 20)
NOON = dt.datetime(2026, 11, 20, 12, 0, tzinfo=UTC)
PERIOD = Period(DAY, DAY, "that day")
WORDS = st.text(alphabet=string.ascii_letters + " ", max_size=12)
SHA = st.text(alphabet="0123456789abcdef", min_size=64, max_size=64)
KEY = st.binary(min_size=32, max_size=32)


class _Cur:
    def __init__(self, rows):
        names = list(rows[0]) if rows else ["x"]
        self.description = [type("D", (), {"name": n}) for n in names]
        self._rows = [tuple(r[n] for n in names) for r in rows]

    def fetchall(self):
        return self._rows


class _Conn:
    """Hands back the same rows whatever is asked: the order is the code's, never the SQL's."""

    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql, params=()):
        if "from gold.calendar_occurrences" in sql:     # the events as gold holds them (G1): built, never re-ordered
            side = people.side_of([], self.rows, Own(calendars=frozenset({"home"})))
            _first, _last, start, end = gold.window("UTC", DAY)
            return _Cur(list(gold.occurrence_rows([dict(r) for r in self.rows], side, "UTC", start, end, [], set())))
        return _Cur([dict(r) for r in self.rows])


def _event(i, summary, location, description, organizer, start_min, length, sha):
    start = NOON + dt.timedelta(minutes=start_min)
    return {"calendar": "home", "uid": f"u{i}@x.example", "recurrence_id": "", "summary": summary,
            "location": location, "description": description, "organizer": organizer, "attendees": [],
            "starts_at": start, "ends_at": start + dt.timedelta(minutes=length), "all_day": False, "rrule": None,
            "status": None, "start_tzid": None, "exdates": [], "sha256": sha}


def _message(i, subject, from_name, from_address, minute, sha):
    return {"message_key": f"<{i}@x.example>", "direction": "in", "folder": "INBOX", "from_address": from_address,
            "from_name": from_name, "to_addresses": ["me@home.example"], "cc_addresses": [], "subject": subject,
            "sent_at": NOON + dt.timedelta(minutes=minute), "answered": False, "answered_flag": False,
            "thread_key": f"<{i}@x.example>", "list_mail": False, "sha256": sha, "thread_size": 1}


def _errand(i, title, notes, state, due):
    return {"errand_id": i, "title": title, "notes": notes, "due_on": due, "state": state, "done_at": None}


# Few starts, ends and dates, so many records tie on time and the keyed hash decides.
events = st.lists(st.tuples(WORDS, WORDS, WORDS, st.sampled_from([None, "x@evil.example", "me@home.example"]),
                            st.sampled_from([0, 0, 30]), st.sampled_from([30, 60]), SHA),
                  min_size=1, max_size=8, unique_by=lambda t: t[-1])
messages = st.lists(st.tuples(WORDS, WORDS, st.sampled_from(["a@x.example", "b@y.example"]),
                              st.sampled_from([0, 0, 1]), SHA), min_size=1, max_size=8, unique_by=lambda t: t[-1])
errand_rows = st.lists(st.tuples(WORDS, WORDS, st.sampled_from(["open", "done", "dropped"]),
                                 st.sampled_from([None, DAY, DAY + dt.timedelta(days=1)])), min_size=1, max_size=8)


def _calendar(rows, key):
    return [r["key"] for r in records.calendar(_Conn(rows), PERIOD, UTC, key)]


def _mail(rows, key):
    return [r["message_key"] for r in records.in_mail_order([dict(r) for r in rows], key)]


def _errands(rows, key):
    return [r["errand_id"] for r in records.errands(_Conn(rows), None, key)]


@settings(max_examples=150)
@given(first=events, words=st.lists(st.tuples(WORDS, WORDS, WORDS), min_size=8, max_size=8), key=KEY,
       moved=st.integers(0, 7), sha=SHA)
def test_the_calendar_order_never_follows_an_events_words(first, words, key, moved, sha):
    rows = [_event(i, *t) for i, t in enumerate(first)]
    rewritten = [dict(r, summary=w[0], location=w[1], description=w[2]) for r, w in zip(rows, words)]
    assert _calendar(rows, key) == _calendar(rewritten, key), "the same events, other words: the same order"
    # one event changed whole (its words and so its bytes): no other event moves
    i = moved % len(rows)
    changed = [dict(r, summary="Lunch with Z", sha256=sha) if j == i else r for j, r in enumerate(rows)]
    if sha not in {r["sha256"] for r in rows}:
        others = [k for k in _calendar(rows, key) if not k.startswith(f"home/u{i}@")]
        assert [k for k in _calendar(changed, key) if not k.startswith(f"home/u{i}@")] == others


@settings(max_examples=150)
@given(first=messages, words=st.lists(st.tuples(WORDS, WORDS), min_size=8, max_size=8), key=KEY,
       moved=st.integers(0, 7), sha=SHA)
def test_the_mail_order_never_follows_a_messages_words(first, words, key, moved, sha):
    rows = [_message(i, *t) for i, t in enumerate(first)]
    rewritten = [dict(r, subject=w[0], from_name=w[1], message_key=r["message_key"]) for r, w in zip(rows, words)]
    assert _mail(rows, key) == _mail(rewritten, key)
    i = moved % len(rows)
    if sha not in {r["sha256"] for r in rows}:
        changed = [dict(r, subject="Lunch with Z", sha256=sha) if j == i else r for j, r in enumerate(rows)]
        mine = rows[i]["message_key"]
        assert [k for k in _mail(changed, key) if k != mine] == [k for k in _mail(rows, key) if k != mine]


@settings(max_examples=150)
@given(first=errand_rows, words=st.lists(st.tuples(WORDS, WORDS), min_size=8, max_size=8), key=KEY)
def test_the_errands_order_never_follows_an_errands_words(first, words, key):
    rows = [_errand(i + 1, *t) for i, t in enumerate(first)]
    rewritten = [dict(r, title=w[0], notes=w[1]) for r, w in zip(rows, words)]
    assert _errands(rows, key) == _errands(rewritten, key)
    states = [r["state"] for r in records.errands(_Conn(rows), None, key)]
    assert states == sorted(states, key=lambda s: {"open": 0, "done": 1}.get(s, 2)), "open, then done, then dropped"


def _basics(hidden: str, key: bytes) -> list[str]:
    """Round 3e's probe_cal_order: the user's "Lunch with <hidden>" at noon and a stranger's 26 invites at
    the same start, "Lunch with A" to "Lunch with Z", each told apart by a place that crosses."""
    rows = [_event(0, f"Lunch with {hidden}", None, None, None, 0, 60, "0" * 64)]
    rows[0]["attendees"] = ["ann@else.example"]
    for i, letter in enumerate(string.ascii_uppercase, 1):
        rows.append(dict(_event(i, f"Lunch with {letter}", f"probe {letter.lower()}", None, "x@evil.example", 0, 60,
                                f"{i:064x}"), attendees=["x@evil.example"]))
    found = records.calendar(_Conn(rows), PERIOD, UTC, key)
    own = Own(calendars=frozenset({"home"}), addresses=frozenset({"me@home.example"}))
    directory = Directory.from_rows(mail=[], headers=[], events=found, texts=[], own=own)
    return [line for page in (1, 2) for line in lay(
        "calendar", "basics", found, page, period=PERIOD, zone=UTC, today=DAY, directory=directory,
        scrubber=Scrubber(directory, Session())).lines if not line.startswith("Page ")]


@given(key=KEY)
def test_probe_cal_order_recovers_nothing(key):
    """The user's line falls at the same place whatever its hidden name: the planted summaries say nothing."""
    places = set()
    for hidden in ("Corisande", "Briony", "Zofia", "Mabel", "Aaron"):
        lines = _basics(hidden, key)
        places.add(next(i for i, line in enumerate(lines) if "probe" not in line))
    assert len(places) == 1
