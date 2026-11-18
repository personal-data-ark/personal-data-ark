"""The truth (design step 1.2): each function over a small life whose answers were counted by hand and
are written here, so the truth is checked by a person's count once, not by itself. Today is Monday
2026-10-05; this week is 2026-10-05 to 2026-10-11, the week before 2026-09-28 to 2026-10-04."""

from __future__ import annotations

import datetime as dt

import pytest

from demo.life import TZ, Errand, Event, Life, Message, Person
from quality import truth
from quality.truth import Truth, TruthError

D = dt.date


def at(day: str, hm: str) -> dt.datetime:
    return dt.datetime.fromisoformat(f"{day}T{hm}:00").replace(tzinfo=TZ)


ME = Person("me", "Wren Talisker", "wren@home.example", "self")
ADA = Person("a", "Ada Quill", "ada@mail.example", "friend")
BO = Person("b", "Bo Fenn", "bo@mail.example", "work")


def msg(n, folder, sender, when, answered=False, reply_to=None):
    m = Message(n, folder, sender, [ME] if sender is not ME else [ADA], [], f"subject {n}", "body", when,
                f"<m{n}@small.example>", answered=answered)
    if reply_to:
        m.in_reply_to, m.references = reply_to.message_id, [reply_to.message_id]
    return m


@pytest.fixture(scope="module")
def t() -> Truth:
    m1 = msg(1, "INBOX", ADA, at("2026-10-05", "08:00"), answered=True)
    m4 = msg(4, "Sent", ME, at("2026-10-05", "09:30"), reply_to=m1)
    m2 = msg(2, "INBOX", ADA, at("2026-10-06", "09:00"))
    m3 = msg(3, "INBOX", BO, at("2026-10-06", "10:00"))
    m5 = msg(5, "INBOX", BO, at("2026-10-01", "12:00"))
    m6 = msg(6, "INBOX", ADA, at("2026-10-02", "08:00"))                  # no flag, but the user replied
    m7 = msg(7, "Sent", ME, at("2026-10-02", "20:00"), reply_to=m6)
    standup = Event("s@x", "Team stand-up", at("2026-09-28", "09:00"), at("2026-09-28", "09:15"),
                    rrule="FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR")
    events = [standup,
              Event("s@x", "Team stand-up (moved)", at("2026-10-07", "11:00"), at("2026-10-07", "11:15"),
                    recurrence_id=at("2026-10-07", "09:00"), sequence=1),
              Event("c@x", "Choir: extra", at("2026-10-08", "18:00"), at("2026-10-08", "20:00"), status="CANCELLED"),
              Event("l@x", "Lunch with Ada", at("2026-10-08", "12:30"), at("2026-10-08", "13:30"), attendees=[ADA]),
              Event("b@x", "Ada's birthday", D(2026, 10, 10), D(2026, 10, 11))]
    made = at("2026-09-20", "20:00")
    errands = [Errand("Return the books", None, D(2026, 10, 2), "open", None, made),
               Errand("Pay the bill", None, D(2026, 10, 5), "open", None, made),
               Errand("Fix the gate", None, D(2026, 10, 9), "open", None, made),
               Errand("Buy a card", None, D(2026, 10, 7), "done", at("2026-10-04", "10:00"), made),
               Errand("Call the school", None, None, "open", None, made),
               Errand("Old thing", None, D(2026, 10, 6), "dropped", None, made)]
    return Truth(Life(0, D(2026, 10, 5), "small", ME, [ADA, BO], [m6, m5, m7, m1, m4, m2, m3], events, errands))


def test_periods(t):
    assert t.period("today") == (D(2026, 10, 5), D(2026, 10, 5))
    assert t.period("week") == (D(2026, 10, 5), D(2026, 10, 11))
    assert t.period("month") == (D(2026, 10, 1), D(2026, 10, 31))
    assert t.before("week") == "2026-09-28/2026-10-04" and t.before("month") == "2026-09-01/2026-09-30"
    assert t.before("today") == "2026-10-04/2026-10-04"
    for bad in ("fortnight", "2026-10-09/2026-10-01", 7):
        with pytest.raises(TruthError):
            t.period(bad)


def test_mail_counts(t):
    assert truth.fact(t, "inbox_count", {"period": "week"}) == truth.Value(3, (2, 4))
    assert truth.fact(t, "sent_count", {"period": "week"}) == truth.Value(1, (4,))
    assert truth.fact(t, "mail_count", {"period": "week"}) == truth.Value(4, (3, 1))
    assert truth.fact(t, "inbox_count", {"period": "2026-09-28/2026-10-04"}).value == 2


def test_unanswered_is_the_flag_alone_below_full(t):
    # this week: m2 and m3 wait (m1 flagged); the week before: m5 and m6 by the flag, m6 replied to at full
    assert truth.fact(t, "unanswered", {"period": "week"}, "basics") == truth.Value(2, (3,))
    assert truth.fact(t, "unanswered", {"period": "2026-09-28/2026-10-04"}, "summary").value == 2
    assert truth.fact(t, "unanswered", {"period": "2026-09-28/2026-10-04"}, "full").value == 1


def test_who_wrote(t):
    assert truth.fact(t, "correspondents", {"period": "week"}).value == ("Ada Quill", "Bo Fenn")
    assert truth.fact(t, "who_wrote_most", {"period": "week"}) == truth.Value("Ada Quill", ("Bo Fenn",))
    # the week before: Bo (m5) and Ada (m6), one each: a tie is both, and neither is a decoy (DR-120)
    assert truth.fact(t, "who_wrote_most", {"period": "2026-09-28/2026-10-04"}) == truth.Value(
        ("Ada Quill", "Bo Fenn"), (), tied=True)


def test_busiest_days(t):
    # all mail: Monday 2 (m1, m4), Tuesday 2 (m2, m3): a tie is both days, the days around them decoys
    assert truth.fact(t, "busiest_day", {"period": "week"}) == truth.Value(
        (D(2026, 10, 5), D(2026, 10, 6)), (D(2026, 10, 4), D(2026, 10, 7)), tied=True)
    assert truth.fact(t, "busiest_day", {"period": "week", "domain": "inbox"}).value == D(2026, 10, 6)
    # events: Thursday has the stand-up and lunch (the choir evening is cancelled)
    assert truth.fact(t, "busiest_day", {"period": "week", "domain": "calendar"}).value == D(2026, 10, 8)


def test_a_days_events(t):
    assert truth.fact(t, "events_on", {"day": "2026-10-07"}).value == ("Team stand-up (moved)",)
    assert truth.fact(t, "event_times", {"day": "2026-10-07"}) == truth.Value(("11:00",), ("09:00", "12:30"))
    assert truth.fact(t, "events_on", {"day": "2026-10-08"}).value == ("Team stand-up", "Lunch with Ada")
    assert truth.fact(t, "first_event", {"day": "2026-10-08"}) == truth.Value(
        ("09:00", "Team stand-up"), (("12:30", "Lunch with Ada"),))
    assert truth.fact(t, "events_on", {"day": "2026-10-10"}).value == ("Ada's birthday",)
    assert truth.fact(t, "next_event", {"day": "2026-10-09"}) == truth.Value(
        (D(2026, 10, 10), None, "Ada's birthday"), ((D(2026, 10, 12), "09:00", "Team stand-up"),))
    with pytest.raises(TruthError):
        truth.fact(t, "first_event", {"day": "2026-10-10"})       # an all-day event alone


def test_ties_at_one_moment_are_every_one():
    """Two events at one time, two errands due one day: the gateway lists them in a keyed order
    (DR-115), so the first or next is every one of them, by no word's order."""
    gym = Event("g@x", "Gym", at("2026-10-06", "07:00"), at("2026-10-06", "08:00"))
    run = Event("r@x", "Run", at("2026-10-06", "07:00"), at("2026-10-06", "07:30"))
    late = Event("t@x", "Talk", at("2026-10-06", "18:00"), at("2026-10-06", "19:00"))
    made = at("2026-09-20", "20:00")
    errands = [Errand("Water the plants", None, D(2026, 10, 7), "open", None, made),
               Errand("Book the car", None, D(2026, 10, 7), "open", None, made),
               Errand("Pay the rent", None, D(2026, 10, 9), "open", None, made)]
    small = Truth(Life(0, D(2026, 10, 5), "small", ME, [ADA], [], [late, run, gym], errands))
    assert truth.fact(small, "first_event", {"day": "2026-10-06"}) == truth.Value(
        ("07:00", "Gym", "Run"), (("18:00", "Talk"),), tied=True)
    assert truth.fact(small, "next_event", {"day": "today"}) == truth.Value(
        (D(2026, 10, 6), "07:00", "Gym", "Run"), ((D(2026, 10, 6), "18:00", "Talk"),), tied=True)
    assert truth.fact(small, "next_errand", {}) == truth.Value(
        ("Book the car", "Water the plants", D(2026, 10, 7)), (("Pay the rent", D(2026, 10, 9)),), tied=True)
    # the events of a day keep no order by their words: a set, read as one
    assert set(truth.fact(small, "events_on", {"day": "2026-10-06"}).value) == {"Gym", "Run", "Talk"}


def test_errands(t):
    assert truth.fact(t, "errands_open", {}) == truth.Value(4, (6, 5))
    assert truth.fact(t, "errands_due", {"period": "week"}) == truth.Value(2, (4, 1))
    assert truth.fact(t, "errands_overdue", {}) == truth.Value(1, (2,))
    assert truth.fact(t, "next_errand", {}) == truth.Value(("Pay the bill", D(2026, 10, 5)), (("Fix the gate", D(2026, 10, 9)),))


def test_an_errand_from_the_users_words(t):
    found = truth.fact(t, "errand_from_words", {"words": "Pick up the parcel, Friday"})
    assert found.value == ("Pick up the parcel", D(2026, 10, 9))
    assert ("Pick up the parcel", D(2026, 10, 16)) in found.decoys
    # "Monday" said on a Monday is the next one, among the seven days ahead
    assert truth.fact(t, "errand_from_words", {"words": "Call Ada, on Monday"}).value[1] == D(2026, 10, 12)
    assert truth.fact(t, "errand_from_words", {"words": "Post it, tomorrow"}).value[1] == D(2026, 10, 6)


def test_unknown_functions_and_arguments_are_refused(t):
    for name, args in (("thread_size", {}), ("inbox_count", {"folder": "x"}), ("busiest_day", {"domain": "web"})):
        with pytest.raises(TruthError):
            truth.fact(t, name, args)
    assert all("(" in line for line in truth.catalogue())
