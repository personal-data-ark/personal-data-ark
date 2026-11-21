"""DR-119: an all-day event's date is a date, not a moment. Bronze keeps it at midnight UTC; the
gateway read it as that instant against the period's instants in the user's zone, so west of UTC an
all-day event also showed on the day before (the quality life's birthday on the 30th read on the 29th)
and east of UTC on the day after its last. Now it shows on its own dates alone, at every level and in
every period, in zones east and west of UTC and across a DST change, a multi-day one to the day before
its DTEND (exclusive, RFC 5545). No store: a fake connection hands back gold's occurrences, built from the
parsed rows by the sources' own code for a window around them (G1). Made-up data."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from gateway import records
from gateway.layouts import calendar_summary, lay
from gateway.periods import Period
from gateway.placeholders import Session
from gateway.scrub import Directory, Own, Scrubber
from sources import gold, people
from sources.calendar_ics import ics

UTC = dt.timezone.utc
ICS = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r\nUID:birthday@home.example\r\nDTSTART;VALUE=DATE:20261130\r\nDTEND;VALUE=DATE:20261201\r
SUMMARY:Birthday\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nUID:trip@home.example\r\nDTSTART;VALUE=DATE:20261127\r\nDTEND;VALUE=DATE:20261130\r
SUMMARY:Trip\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nUID:clocks@home.example\r\nDTSTART;VALUE=DATE:20261101\r\nSUMMARY:Clocks change\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nUID:span@home.example\r\nDTSTART;VALUE=DATE:20261031\r\nDTEND;VALUE=DATE:20261103\r
SUMMARY:Across the change\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nUID:bins@home.example\r\nDTSTART;VALUE=DATE:20261123\r\nRRULE:FREQ=WEEKLY;COUNT=2\r
SUMMARY:Bins\r\nEND:VEVENT\r
BEGIN:VEVENT\r\nUID:noon@home.example\r\nDTSTART:20261130T120000Z\r\nDTEND:20261130T130000Z\r
SUMMARY:Lunch\r\nEND:VEVENT\r
END:VCALENDAR\r
"""
# Each all-day event's own dates (the last one included).
DATES = {"Birthday": ["2026-11-30"], "Trip": ["2026-11-27", "2026-11-28", "2026-11-29"],
         "Clocks change": ["2026-11-01"], "Across the change": ["2026-10-31", "2026-11-01", "2026-11-02"],
         "Bins": ["2026-11-23", "2026-11-30"]}
ZONES = ["Etc/GMT-13", "Etc/GMT+10", "UTC", "America/Los_Angeles", "Pacific/Kiritimati"]


class _Cur:
    def __init__(self, rows):
        self.description = [type("D", (), {"name": n}) for n in (rows[0] if rows else gold.OCCURRENCES)]
        self._rows = [tuple(r.values()) for r in rows]

    def fetchall(self):
        return self._rows


class _Conn:
    def __init__(self):
        rows = ics.parse(ICS.encode(), "home", "UTC", dt.datetime(2026, 10, 1, tzinfo=UTC)).rows
        events = [{k: (list(v) if k == "exdates" else v) for k, v in r.items()} for r in rows]
        side = people.side_of([], events, people.Own(calendars=frozenset({"home"})))
        _first, _last, start, end = gold.window("UTC", dt.date(2026, 11, 15))
        self.rows = list(gold.occurrence_rows(events, side, "UTC", start, end, [], set()))

    def execute(self, sql, params=()):
        assert "from gold.calendar_occurrences" in sql
        return _Cur([r for r in self.rows if r["starts_at"] < params[0] and (r["ends_at"] or r["starts_at"]) >= params[1]])


def _read(first: dt.date, last: dt.date, zone) -> list[dict]:
    return records.calendar(_Conn(), Period(first, last, "the period"), zone)


@pytest.mark.parametrize("name", ZONES)
def test_an_all_day_event_shows_on_its_own_dates_alone_in_any_zone(name):
    zone = ZoneInfo(name)
    for day in (dt.date(2026, 10, 30) + dt.timedelta(days=n) for n in range(34)):
        shown = sorted(r["summary"] for r in _read(day, day, zone) if r["all_day"])
        assert shown == sorted(s for s, dates in DATES.items() if day.isoformat() in dates), (name, day)


@pytest.mark.parametrize("name", ZONES)
def test_a_weeks_read_its_summary_counts_and_its_lines_agree(name):
    zone = ZoneInfo(name)
    period = Period(dt.date(2026, 11, 23), dt.date(2026, 11, 29), "that week")
    found = _read(period.first, period.last, zone)
    all_day = sorted(r["summary"] for r in found if r["all_day"])
    assert all_day == ["Bins", "Trip"], name                  # never the birthday on the 30th, nor the 30th's bins
    summary = calendar_summary(found, period, zone, period.first)
    assert summary.lines[0] == "2 events on 2 days (2 all day)."
    directory = Directory.from_rows(mail=[], headers=[], events=found, texts=[], own=Own(calendars=frozenset({"home"})))
    lines = lay("calendar", "basics", found, 1, period=period, zone=zone, today=period.first, directory=directory,
                scrubber=Scrubber(directory, Session())).lines
    assert any("Mon 2026-11-23 (all day)" in line for line in lines), lines
    assert any("Fri 2026-11-27 to Sun 2026-11-29 (all day)" in line for line in lines), lines


def test_the_birthday_read_west_of_utc_is_on_the_30th_not_the_29th():
    """The quality life's case: the user's zone is UTC-7."""
    zone = ZoneInfo("Etc/GMT+7")
    assert "Birthday" not in [r["summary"] for r in _read(dt.date(2026, 11, 29), dt.date(2026, 11, 29), zone)]
    on_30 = [r["summary"] for r in _read(dt.date(2026, 11, 30), dt.date(2026, 11, 30), zone)]
    assert "Birthday" in on_30 and "Lunch" in on_30


def _timed(summary: str, start: dt.datetime, hours: int = 1) -> dict:
    return {"calendar": "home", "summary": summary, "location": None, "description": None, "organizer": None,
            "attendees": [], "start": start.astimezone(UTC), "end": (start + dt.timedelta(hours=hours)).astimezone(UTC),
            "all_day": False, "moved": False, "recurring": False}


@pytest.mark.parametrize("name", ZONES)
def test_an_all_day_event_is_listed_at_its_dates_start(name):
    """DR-127 (round 4, attacker L2, probe_allday_order): one rule end to end. The 30th's birthday is listed
    first among the 30th's events and after the 29th's, in every zone: by `records.calendar` (its order, with
    the zone), by `in_order` given the zone, and by the layouts whatever order they are handed."""
    zone = ZoneInfo(name)
    period = Period(dt.date(2026, 11, 29), dt.date(2026, 11, 30), "two days")
    evening = _timed("Sunday evening", dt.datetime(2026, 11, 29, 18, 0, tzinfo=zone))
    late = _timed("Sunday late", dt.datetime(2026, 11, 29, 23, 30, tzinfo=zone), hours=0)
    morning = _timed("Monday breakfast", dt.datetime(2026, 11, 30, 0, 30, tzinfo=zone))
    birthday = next(r for r in _read(period.first, period.last, zone) if r["summary"] == "Birthday")
    wanted = ["Sunday evening", "Sunday late", "Birthday", "Monday breakfast"]
    rows = [morning, birthday, late, evening]
    assert [r["summary"] for r in records.in_order(rows, when="start", end="end", ident=lambda r: r["summary"],
                                                   zone=zone)] == wanted
    assert [r["summary"] for r in records.in_day_order(rows, zone)] == wanted
    utc_order = records.in_order(rows, when="start", end="end", ident=lambda r: r["summary"])
    directory = Directory.from_rows(mail=[], headers=[], events=rows, texts=[], own=Own(calendars=frozenset({"home"})))
    lines = lay("calendar", "basics", utc_order, 1, period=period, zone=zone, today=period.first, directory=directory,
                scrubber=Scrubber(directory, Session())).lines
    shown = [next(w for w in wanted if f'"{w}"' in line) for line in lines if line[:1].isdigit()]
    assert shown == wanted, lines
    # what records.calendar lists, read whole: the 30th's all-day events before its lunch, after the 29th's
    found = [r["summary"] for r in _read(period.first, period.last, zone)]
    assert "Lunch" not in found or found.index("Birthday") < found.index("Lunch")   # Lunch is the 1st east of +12
    assert found.index("Trip") < found.index("Birthday")
