"""Every number of the figures under its own name (DR-386), without Docker.

- mail by day says what it counts: "Received plus sent by day" at every level (the numbers the line had
  before it had a name), and above summary "Received by day" and the day the most was received on (a tie given
  as a tie). Summary gets neither of those two: received by day beside the other would give sent by day by
  subtraction, which summary never gave;
- an errands result for one period says how many are overdue among every errand: its own "overdue" counts the
  errands due in that period alone, so a read of today has none by definition;
- a calendar result of more than one day says the first event after a day outright: the one day the question
  names where the read holds it, else the read's first day;
- a full mail read's "wrote most" is laid out a second time as basics lays it, for a worded answer whose names
  are held to placeholders: no name or address, and the answer's own letters.

The checks compare the lines with the same records counted again here; the records are made by hand or by the
made-up life's maker, and nothing is pinned to one life's values. Each line is a counts line or a detail line as
before: summary's hold no person and no word of a record, the detail line's title is placed as the level places
it."""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter

import pytest

from demo import life
from gateway import ask, periods
from gateway.layouts import MOST_DAYS, counts, errands_summary, lay, mail_summary
from gateway.placeholders import MARK, Session
from gateway.periods import Period
from gateway.scrub import Own
from gateway.tests.test_detail import LIVES, ME, TODAY, ZONE, _at, _event, _lay, _mail
from quality.tests.stand_in_store import Store


def _period(first: dt.date, last: dt.date) -> Period:
    return Period(first, last, f"{first.isoformat()} to {last.isoformat()}")


def _on(i: int, day: int, direction: str = "in") -> dict:
    return {**_mail(i, f"sender{i}@plugh.example" if direction == "in" else ME, direction),
            "sent_at": _at(day, 9) + dt.timedelta(minutes=i)}


def _numbers(line: str) -> dict[str, int]:
    """A by-day line's numbers by their day: {"2026-10-05": 3}."""
    return {day: int(n) for day, n in re.findall(r"(\d{4}-\d{2}-\d{2}): (\d+)", line)}


# --- mail ---------------------------------------------------------------------------------------------------

def test_mail_by_day_says_what_each_line_counts():
    rows = [_on(1, 5), _on(2, 5), _on(3, 5, "out"), _on(4, 6), _on(5, 7, "out"), _on(6, 7, "out")]
    lines = mail_summary(rows, _period(dt.date(2026, 10, 5), dt.date(2026, 10, 7)), ZONE, TODAY, True).lines
    assert lines[2:] == ["Received plus sent by day: Mon 2026-10-05: 3, Tue 2026-10-06: 1, Wed 2026-10-07: 2.",
                         "Received by day: Mon 2026-10-05: 2, Tue 2026-10-06: 1, Wed 2026-10-07: 0.",
                         "The day with the most received: Mon 2026-10-05 (2 received)."]
    # no line begins "By day": a number with no name is read as whatever the question asks for
    assert not any(line.startswith(("By day", "By week")) for line in lines)


def _mail_laid(rows: list[dict], level: str, period: Period | None, session: Session | None = None):
    from gateway.scrub import Scrubber
    from gateway.tests.test_detail import _directory

    directory = _directory()
    return lay("mail", level, list(rows), 1, period=period, zone=ZONE, today=TODAY, directory=directory,
               scrubber=Scrubber(directory, session or Session()))


def test_summary_gives_the_days_as_it_did_and_received_by_day_comes_only_above_it():
    """Summary's days are received plus sent, the numbers the line had when it was "By day", now under their
    name. Received by day and the day with the most come at basics and full alone, where each message is
    listed with its day and direction anyway: at summary the two lines together would give sent by day."""
    rows = [_on(1, 5), _on(2, 5), _on(3, 5, "out"), _on(4, 6), _on(5, 7, "out"), _on(6, 7, "out")]
    period = _period(dt.date(2026, 10, 5), dt.date(2026, 10, 7))
    summary = mail_summary(rows, period, ZONE, TODAY).lines
    assert summary == ["6 messages: 3 received, 3 sent.", "3 correspondents wrote; 3 received messages have no reply yet.",
                       "Received plus sent by day: Mon 2026-10-05: 3, Tue 2026-10-06: 1, Wed 2026-10-07: 2."]
    assert _mail_laid(rows, "summary", period).lines == summary == counts("mail", rows, period=period, zone=ZONE, today=TODAY)
    assert _mail_laid(rows, "summary", period).counts == summary
    held = "\n".join(summary)
    assert "Received by" not in held and "most received" not in held
    # no day's number at summary is one that received mail alone would give: nothing to subtract from
    assert ask.given_numbers([{"lines": summary}]) == {6, 3, 1, 2}
    for level in ("basics", "full"):
        laid = _mail_laid(rows, level, period)
        # summary's own lines first, then the two (PDA-59, DR-399)
        assert laid.counts == mail_summary(rows, period, ZONE, TODAY, True).lines == summary + [
            "Received by day: Mon 2026-10-05: 2, Tue 2026-10-06: 1, Wed 2026-10-07: 0.",
            "The day with the most received: Mon 2026-10-05 (2 received)."]
        assert laid.head[:len(laid.counts)] == laid.counts


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_a_summary_of_a_made_up_life_never_gives_received_by_day(seed, anchor):
    store = Store(life.make_life(seed, anchor), own=Own(every_calendar=True))
    period = _period(anchor - dt.timedelta(days=7), anchor)
    rows = [r for r in store.tables["gold.mail_messages"]
            if period.first <= r["sent_at"].astimezone(ZONE).date() <= period.last]
    lines = counts("mail", rows, period=period, zone=ZONE, today=anchor)
    assert len(lines) == 3 and lines[2].startswith("Received plus sent by day: ")
    every = Counter(r["sent_at"].astimezone(ZONE).date().isoformat() for r in rows)
    assert _numbers(lines[2]) == dict(every)


def test_a_full_mail_read_lays_who_wrote_most_out_again_as_basics_does():
    """For a caller whose mail is at full and whose answer is held to placeholders (another domain is lower):
    the block may not show the full line (names, addresses), so the read lays the line out once more with a
    mark for each sender, and the worded answer fills in its own session's letters."""
    rows = [{**_on(1, 5), "from_address": "anna@plugh.example", "from_name": "Anna Plugh"},
            {**_on(2, 5), "from_address": "anna@plugh.example", "from_name": "Anna Plugh"},
            {**_on(3, 6), "from_address": "bert@plugh.example", "from_name": "Bert Xyzzy"}, _on(4, 6, "out")]
    full = _mail_laid(rows, "full", None)
    assert "anna@plugh.example" in full.detail[0] and full.placed["refs"] == [["person", "anna@plugh.example"],
                                                                             ["person", "bert@plugh.example"]]
    line, = full.placed["lines"]
    assert "plugh" not in line.lower() and "anna" not in line.lower() and "@" not in line and len(MARK.findall(line)) == 2
    # filled on a session, it is the line a basics read of the same records gives on that session
    session = Session()
    basics = _mail_laid(rows, "basics", None, session)
    from gateway.placeholders import fill
    assert fill(line, [tuple(r) for r in full.placed["refs"]], session) == basics.detail[0]
    assert re.fullmatch(r"Wrote most: Person [A-Z] \(2 messages\)\. Then: Person [A-Z] \(1\)\.", basics.detail[0])
    # basics, summary and the calendar lay nothing out again
    assert basics.placed == {} and _mail_laid(rows, "summary", None).placed == {}
    assert _laid([_event(1, _at(13, 9))], None)[0].placed == {}


def test_the_block_gives_a_full_mail_reads_line_in_the_answers_own_placeholders():
    rows = [{**_on(1, 5), "from_address": "anna@plugh.example", "from_name": "Anna Plugh"},
            {**_on(2, 5), "from_address": "anna@plugh.example", "from_name": "Anna Plugh"},
            {**_on(3, 6), "from_address": "bert@plugh.example", "from_name": "Bert Xyzzy"}]
    full = _mail_laid(rows, "full", None)
    figures = {"title": "Mail, this week", "person": False, "lines": list(full.counts), "detail": list(full.detail),
               "level": "full", "placed": dict(full.placed)}
    session = Session()
    bert = session.placeholder("person", "bert@plugh.example")      # the answer named this sender first
    lines = ask.distinct_figures([figures], clear=False, session=session)[0]["lines"]
    anna = session.placeholder("person", "anna@plugh.example")
    assert lines == full.counts + [f"Wrote most: {anna} (2 messages). Then: {bert} (1)."] and anna != bert
    block = "\n".join(ask.figures_block([figures], False, session))
    assert "plugh" not in block.lower() and "@" not in block and "\ue000" not in block
    # with no session nothing of the full read's detail is shown, as before; where names go out unheld, the
    # full line itself; a read of one person's records never gives either
    assert ask.distinct_figures([figures], clear=False)[0]["lines"] == full.counts
    assert ask.distinct_figures([figures], clear=True, session=session)[0]["lines"] == full.counts + full.detail
    assert ask.distinct_figures([dict(figures, person=True)], clear=False, session=session)[0]["lines"] == full.counts


def test_the_most_received_gives_a_tie_as_a_tie_and_one_day_gives_no_line():
    tie = [_on(1, 5), _on(2, 6), _on(3, 6, "out"), _on(4, 7, "out")]
    lines = mail_summary(tie, None, ZONE, TODAY, True).lines
    assert "The day with the most received: a tie of Mon 2026-10-05, Tue 2026-10-06 (1 received each)." in lines
    one = mail_summary([_on(1, 5), _on(2, 5), _on(3, 5, "out")], None, ZONE, TODAY, True).lines
    assert one[2:] == ["Received plus sent by day: Mon 2026-10-05: 3.", "Received by day: Mon 2026-10-05: 2."]
    sent = mail_summary([_on(1, 5, "out"), _on(2, 6, "out")], None, ZONE, TODAY, True).lines
    assert sent[2:] == ["Received plus sent by day: Mon 2026-10-05: 1, Tue 2026-10-06: 1.",
                        "Received by day: Mon 2026-10-05: 0, Tue 2026-10-06: 0."]
    assert mail_summary([], None, ZONE, TODAY, True).lines[2:] == []
    many = [_on(i, i) for i in range(1, MOST_DAYS + 3)]                     # more tied days than are named
    line = next(x for x in mail_summary(many, None, ZONE, TODAY, True).lines if x.startswith("The day with the most received"))
    assert line.endswith(" and 2 more days (1 received each).") and line.count("2026-10-") == MOST_DAYS


def test_the_new_lines_own_words_state_no_number():
    """The lines' names hold no number word ("one day" would give every answer a 1 it never read): the numbers
    an answer may state from them are the ones code counted, and no other."""
    mail = mail_summary([_on(1, 5), _on(2, 5), _on(3, 6), _on(4, 6, "out"), _on(5, 6, "out")],
                        _period(dt.date(2026, 10, 5), dt.date(2026, 10, 6)), ZONE, TODAY, True).lines
    assert ask.given_numbers([{"lines": mail}]) == {5, 3, 2, 1}
    errands = errands_summary([], _period(TODAY, TODAY), ZONE, TODAY, late_in_all=4).lines
    assert ask.given_numbers([{"lines": errands}]) == {0, 4, 7}        # 7: "due in the next 7 days", as before
    laid, _ = _laid([_event(1, _at(13, 9)), _event(2, _at(14, 9))], _period(dt.date(2026, 10, 13), dt.date(2026, 10, 14)))
    assert ask.given_numbers([{"lines": laid.detail}]) == set()


def test_a_long_period_counts_by_week_under_the_same_two_names():
    rows = [_on(1, 5), _on(2, 6, "out"), {**_on(3, 5), "sent_at": _at(5, 9) + dt.timedelta(days=40)}]
    lines = mail_summary(rows, _period(dt.date(2026, 10, 1), dt.date(2026, 11, 30)), ZONE, TODAY, True).lines
    assert lines[2] == "Received plus sent by week (from Monday): 2026-10-05: 2, 2026-11-09: 1."
    assert lines[3] == "Received by week (from Monday): 2026-10-05: 1, 2026-11-09: 1."


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_two_lines_equal_a_count_made_from_the_records(seed, anchor):
    """Over a made-up life: each day's received number is the received messages of that day, each day's other
    number all of that day's, the totals are the first line's, and the day named for the most received has the
    most."""
    store = Store(life.make_life(seed, anchor), own=Own(every_calendar=True))
    period = _period(anchor - dt.timedelta(days=7), anchor)
    rows = [r for r in store.tables["gold.mail_messages"]
            if period.first <= r["sent_at"].astimezone(ZONE).date() <= period.last]
    assert rows
    lines = counts("mail", rows, period=period, zone=ZONE, today=anchor, level="basics")
    received = Counter(r["sent_at"].astimezone(ZONE).date().isoformat() for r in rows if r["direction"] == "in")
    every = Counter(r["sent_at"].astimezone(ZONE).date().isoformat() for r in rows)
    came = _numbers(next(x for x in lines if x.startswith("Received by day: ")))
    both = _numbers(next(x for x in lines if x.startswith("Received plus sent by day: ")))
    assert came == {day: received[day] for day in every} and both == dict(every)
    total, got = re.match(r"(\d+) messages: (\d+) received", lines[0]).groups()
    assert sum(came.values()) == int(got) and sum(both.values()) == int(total)
    most = [x for x in lines if x.startswith("The day with the most received: ")]
    if len(received) > 1:
        top = max(received.values())
        assert [d for d in received if received[d] == top] == re.findall(r"\d{4}-\d{2}-\d{2}", most[0])
        assert f"({top} received" in most[0]
    # counts lines still: no person, no address, no word of a record
    held = "\n".join(lines)
    assert "@" not in held and '"' not in held and "Person" not in held
    # and every number in them is one an answer may state without a mark
    assert set(came.values()) | set(both.values()) <= ask.given_numbers([{"lines": lines}])


# --- errands ------------------------------------------------------------------------------------------------

def _errand(i: int, due: dt.date | None, state: str = "open") -> dict:
    return {"errand_id": i, "title": "xyzzy plugh", "notes": None, "due_on": due, "state": state, "done_at": None}


EVERY = [_errand(1, TODAY - dt.timedelta(days=9)), _errand(2, TODAY - dt.timedelta(days=1)), _errand(3, TODAY),
         _errand(4, TODAY + dt.timedelta(days=2)), _errand(5, TODAY - dt.timedelta(days=3), "done"),
         _errand(6, None)]


def _late(rows: list[dict]) -> int:
    return sum(1 for r in rows if r["state"] == "open" and r["due_on"] is not None and r["due_on"] < TODAY)


def test_a_period_of_errands_says_how_many_are_overdue_among_every_errand():
    today = [r for r in EVERY if r["due_on"] == TODAY]
    lines = errands_summary(today, _period(TODAY, TODAY), ZONE, TODAY, late_in_all=_late(EVERY)).lines
    assert lines == ["1 errands: 1 open, 0 done, 0 dropped.",
                     "Of the errands due in this period, open: 0 overdue, 1 due today, 0 due in the next 7 days, "
                     "0 due later, 0 with no date.",
                     "Of every errand, whatever the period: 2 overdue."]
    # the number is the one a read of every errand gives
    assert "Open: 2 overdue, " in errands_summary(EVERY, None, ZONE, TODAY).lines[1]


def test_a_read_of_every_errand_and_one_with_no_count_given_are_as_before():
    assert errands_summary(EVERY, None, ZONE, TODAY, late_in_all=2).lines == errands_summary(EVERY, None, ZONE, TODAY).lines
    lines = errands_summary(EVERY[:2], _period(TODAY - dt.timedelta(days=9), TODAY), ZONE, TODAY).lines
    assert len(lines) == 2 and lines[1].startswith("Open: 2 overdue")


@pytest.mark.parametrize("level", ["summary", "basics", "full"])
def test_the_line_comes_at_every_level_as_a_count_alone(level):
    """A count, as a summary read of every errand gives it: the result's records stay the period's own."""
    today = [r for r in EVERY if r["due_on"] == TODAY]
    from gateway.placeholders import Session
    from gateway.scrub import Scrubber
    from gateway.tests.test_detail import _directory

    directory = _directory()
    laid = lay("errands", level, today, 1, period=_period(TODAY, TODAY), zone=ZONE, today=TODAY,
               directory=directory, scrubber=Scrubber(directory, Session()), late_in_all=_late(EVERY))
    assert laid.counts[-1] == "Of every errand, whatever the period: 2 overdue."
    assert laid.total == 1 and (level == "summary" or len(laid.lines) == 1)
    assert 2 in ask.given_numbers([{"lines": laid.counts}])


# --- the calendar -------------------------------------------------------------------------------------------

def _laid(rows: list[dict], period: Period | None, level: str = "full", after: dt.date | None = None):
    from gateway.scrub import Scrubber
    from gateway.tests.test_detail import _directory

    directory = _directory()
    scrubber = Scrubber(directory, Session())
    return lay("calendar", level, list(rows), 1, period=period, zone=ZONE, today=TODAY, directory=directory,
               scrubber=scrubber, after=after), scrubber


def test_the_line_counts_from_the_day_the_question_names_where_the_read_holds_it():
    """Asked what comes after the 14th and read from the 12th: the line is about the 14th, not the 12th. A day
    the read does not hold, or its last day, changes nothing: the line is then about the read's first day."""
    rows = [_event(1, _at(12, 9), "first"), _event(2, _at(13, 9), "second"), _event(3, _at(14, 9), "third"),
            _event(4, _at(16, 18), "evening"), _event(5, _at(16, 8), "morning")]
    period = _period(dt.date(2026, 10, 12), dt.date(2026, 10, 18))
    laid, _ = _laid(rows, period, after=dt.date(2026, 10, 14))
    assert laid.detail[1] == 'The first event after Wed 2026-10-14: Fri 2026-10-16 08:00 "morning".'
    assert _laid(rows, period, after=dt.date(2026, 10, 12))[0].detail[1] == _laid(rows, period)[0].detail[1] \
        == 'The first event after Mon 2026-10-12: Tue 2026-10-13 09:00 "second".'
    for outside in (dt.date(2026, 10, 11), dt.date(2026, 10, 18), dt.date(2026, 10, 30)):
        assert _laid(rows, period, after=outside)[0].detail == _laid(rows, period)[0].detail
    assert len(_laid(rows, period, after=dt.date(2026, 10, 16))[0].detail) == 1       # nothing comes after it
    assert _laid(rows, period, "summary", after=dt.date(2026, 10, 14))[0].detail == []


def test_an_event_given_in_both_lines_is_written_and_counted_once():
    rows = [_event(1, _at(13, 9)), _event(2, _at(14, 10), "one"), _event(3, _at(14, 10), "two")]
    laid, _ = _laid(rows, _period(dt.date(2026, 10, 13), dt.date(2026, 10, 14)))
    assert laid.detail[1].endswith('"one" and 1 more.') and laid.stated.count(1) == 1


def test_a_read_of_several_days_says_the_first_event_after_its_first_day():
    rows = [_event(1, _at(13, 9), "first day"), _event(2, _at(14, 18), "evening"), _event(3, _at(14, 9), "morning"),
            _event(4, _at(15, 19), "later")]
    laid, _ = _laid(rows, _period(dt.date(2026, 10, 13), dt.date(2026, 10, 19)))
    assert laid.detail[1] == 'The first event after Tue 2026-10-13: Wed 2026-10-14 09:00 "morning".'
    assert laid.head == laid.counts + laid.detail
    # the first day itself may be empty, and the next event days later
    laid, _ = _laid(rows[3:], _period(dt.date(2026, 10, 13), dt.date(2026, 10, 19)))
    assert laid.detail[1] == 'The first event after Tue 2026-10-13: Thu 2026-10-15 19:00 "later".'


def test_events_that_begin_together_are_counted_and_an_all_day_event_comes_first():
    rows = [_event(1, _at(13, 9)), _event(2, _at(14, 10), "one"), _event(3, _at(14, 10), "two"),
            _event(4, dt.datetime(2026, 10, 15, tzinfo=dt.timezone.utc), "whole", all_day=True)]
    laid, _ = _laid(rows[:3], _period(dt.date(2026, 10, 13), dt.date(2026, 10, 14)))
    assert laid.detail[1] == 'The first event after Tue 2026-10-13: Wed 2026-10-14 10:00 "one" and 1 more.'
    laid, _ = _laid([rows[0], rows[3]], _period(dt.date(2026, 10, 13), dt.date(2026, 10, 16)))
    assert laid.detail[1] == 'The first event after Tue 2026-10-13: Thu 2026-10-15 (all day) "whole".'


def test_one_day_no_period_or_nothing_later_gives_no_such_line():
    rows = [_event(1, _at(13, 9)), _event(2, _at(13, 18))]
    for period in (_period(dt.date(2026, 10, 13), dt.date(2026, 10, 13)), None,
                   _period(dt.date(2026, 10, 13), dt.date(2026, 10, 19))):
        laid, _ = _laid(rows, period)
        assert len(laid.detail) == 1 and laid.detail[0].startswith("The first event of each day: ")
    assert _laid(rows, _period(dt.date(2026, 10, 13), dt.date(2026, 10, 19)), "summary")[0].detail == []


def test_the_lines_title_is_placed_as_the_level_places_it_and_held_once():
    """At basics the title is the page's own placed title: no name, no number of a contact detail; and what it
    holds is held and counted once, not once more for each line that repeats it."""
    rows = [_event(1, _at(13, 9)), _event(2, _at(14, 9), "Lunch with Xyzzy Plugh, call 020 7946 0018")]
    period = _period(dt.date(2026, 10, 13), dt.date(2026, 10, 14))
    laid, scrubber = _laid(rows, period, "basics")
    shown = re.search(r'"([^"]*)"', laid.lines[1]).group(1)
    assert "Xyzzy" not in shown and "7946" not in shown
    assert laid.detail[1] == f'The first event after Tue 2026-10-13: Wed 2026-10-14 09:00 "{shown}".'
    once, _ = _lay("calendar", "basics", rows)                     # no period: the line is not written
    assert (laid.contacts, laid.removed) == (once.contacts, once.removed) and len(scrubber.held) == once.contacts


@pytest.mark.parametrize("seed,anchor", LIVES)
def test_the_line_names_the_first_event_of_the_first_later_day(seed, anchor):
    store = Store(life.make_life(seed, anchor), own=Own(every_calendar=True))
    from gateway.tests.test_counts import _found

    period = _period(anchor, anchor + dt.timedelta(days=6))
    found = _found(store, "calendar", period)
    laid, _ = _laid(found, period)
    days = {r["start"].date() if r["all_day"] else r["start"].astimezone(ZONE).date() for r in found}
    later = sorted(day for day in days if day > anchor)
    line = [x for x in laid.detail if x.startswith("The first event after ")]
    if later:
        assert line and line[0].startswith(f"The first event after {periods.day(anchor, None)}: "
                                           f"{periods.day(later[0], None)}")
        # it is the event the page lists first on that day
        first = next(x for x in laid.lines if later[0].isoformat() in x.split(" - ")[0])
        assert re.search(r'"([^"]*)"', first).group(0) in line[0]
    else:
        assert not line


# --- through the gateway itself (no Docker) ------------------------------------------------------------------

def _gateway(levels: dict):
    from types import SimpleNamespace

    from gateway import core
    from gateway.tests.conftest import NOW
    from gateway.tests.test_counts import _Conn

    anchor, own = dt.date(2026, 10, 5), Own(every_calendar=True)
    store = _Conn(life.make_life(7, anchor), own=own)
    gateway = core.Gateway(core.Config(connect=None, today=anchor, zone=ZONE, clock=lambda: NOW, own=own,
                                       log=lambda conn, entry: None))
    contract = SimpleNamespace(levels={d: (level, "never") for d, level in levels.items()}, name="c@1", caller="c")
    session = Session()

    def call(domain: str, period: str | None, after: dt.date | None = None):
        args = {"domain": domain, "purpose": "p", **({"period": period} if period else {})}
        return gateway._details(store, contract, session, args, {"crossed": {}, "session_id": "s"}, NOW, after)

    return call, session


def test_through_the_gateway_summary_has_its_days_as_before_and_a_full_read_carries_the_placed_line():
    week = "2026-09-28/2026-10-04"
    call, _ = _gateway({"mail": "summary", "calendar": "summary", "errands": "summary"})
    summary = call("mail", week)
    assert "Received plus sent by day: " in summary.text
    assert "Received by day" not in summary.text and "most received" not in summary.text
    assert len(summary.figures["lines"]) == 3 and "placed" not in summary.figures and summary.figures["detail"] == []
    # the mixed caller: mail at full, the rest lower, so its worded answer is held to placeholders
    call, session = _gateway({"mail": "full", "calendar": "basics", "errands": "summary"})
    full = call("mail", week)
    assert "Received by day: " in full.text and "@" in full.figures["detail"][0]
    placed = full.figures["placed"]
    assert len(placed["lines"]) == 1 and "@" not in placed["lines"][0] and MARK.search(placed["lines"][0])
    fork = session.fork()
    block = ask.figures_block([full.figures], False, fork)
    line = next(x for x in block if x.startswith("Wrote most: "))
    assert "@" not in line and not MARK.search(line) and re.search(r"\b(?:Person|Organisation) [A-Z]", line)
    # the same counts as the full line's, and every name of the full line is absent from it
    assert re.findall(r"\((\d+)", line) == re.findall(r"\((\d+)", full.figures["detail"][0])
    for address, name, _ in full.shown:
        assert address not in line and (not name or name == address or name not in line)
    # the names the read showed stay out of the whole block
    held = "\n".join(block)
    assert "@" not in held and full.figures["detail"][0] not in held


def test_through_the_gateway_a_calendar_read_counts_from_the_day_asked_and_only_for_the_assistant():
    call, _ = _gateway({"mail": "basics", "calendar": "basics", "errands": "basics"})
    plain = call("calendar", "2026-10-05/2026-10-18")
    asked_day = call("calendar", "2026-10-05/2026-10-18", dt.date(2026, 10, 8))
    first = next(x for x in plain.figures["detail"] if x.startswith("The first event after "))
    moved = next(x for x in asked_day.figures["detail"] if x.startswith("The first event after "))
    assert first.startswith("The first event after Mon 2026-10-05: ")
    assert moved.startswith("The first event after Thu 2026-10-08: ")
    assert re.search(r": \w{3} (2026-10-\d\d)", moved).group(1) > "2026-10-08"
    # a caller's own call has no such argument: the gateway passes the date for its assistant's read alone
    from gateway import core
    assert "after" not in core.ARGUMENTS["get_details"]
    due_today = call("errands", "2026-10-05/2026-10-05")
    assert due_today.figures["lines"][-1].startswith("Of every errand, whatever the period: ")
