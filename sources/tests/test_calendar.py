"""The calendar: the made-up ICS read into rows equal to the generator's own, recurrences worked
out on the event's own clock, and a few days of the made-up life checked by hand."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from demo import files
from sources.calendar_ics import ics, pipeline, recur
from sources.tests.conftest import LOADED_AT, ZONE

UTC = dt.timezone.utc
LOCAL = ZoneInfo(ZONE)


@pytest.fixture(scope="module")
def parsed(rendered):
    return ics.parse(rendered["calendar.ics"], "demo", ZONE, LOADED_AT)


@pytest.fixture(scope="module")
def days(parsed):
    warnings: list[str] = []
    occ = pipeline.occurrences([dict(r) for r in parsed.rows], dt.datetime(2026, 11, 10, 7, tzinfo=UTC), warnings)
    assert warnings == []
    return {d["day"]: d for d in pipeline.day_rows(occ, LOCAL, dt.date(2026, 7, 27), dt.date(2026, 11, 9))}


def test_the_rows_are_the_generators_own(parsed, made, manifest):
    assert parsed.warnings == []
    assert len(parsed.rows) == manifest["counts"]["events"]
    _ics, raw = files.calendar_bytes(made)
    direct = {(r["uid"], r["recurrence_id"]): r for r in files.event_rows(made, raw, LOADED_AT)}
    for r in parsed.rows:
        expected = direct[(r["uid"], r["recurrence_id"])]
        assert {k: r[k] for k in expected} == expected
    assert sum(r["rrule"] is not None for r in parsed.rows) == 3
    assert {r["start_tzid"] for r in parsed.rows if r["rrule"]} == {ZONE}


def local(day, hh, mm=0):
    return dt.datetime.combine(day, dt.time(hh, mm), LOCAL).astimezone(UTC)


def test_thursday_after_the_anchor_by_hand(days):
    """Thursday 8 October 2026: stand-up 09:00-09:15, a 1:1 12:00-12:30, lunch 12:30-13:30, the
    design review 15:00-16:00 and choir 19:00-21:00 (weekly, written in the life's zone: in UTC it
    would start on Friday): five events, 15+30+60+60+120 minutes."""
    d = days[dt.date(2026, 10, 8)]
    assert (d["events"], d["all_day_events"], d["busy_minutes"]) == (5, 0, 285)
    assert (d["first_start"], d["last_end"]) == (local(d["day"], 9), local(d["day"], 21))


def test_a_moved_and_a_cancelled_occurrence_by_hand(days):
    # Wednesday 2 September: the stand-up moved from 09:00 to 11:00, and two 1:1s.
    d = days[dt.date(2026, 9, 2)]
    assert (d["events"], d["busy_minutes"], d["first_start"]) == (3, 75, local(d["day"], 10))
    # Tuesday 15 September: the extra choir session was cancelled; only the stand-up is left.
    d = days[dt.date(2026, 9, 15)]
    assert (d["events"], d["busy_minutes"], d["last_end"]) == (1, 15, local(d["day"], 9, 15))


def test_all_day_events_by_hand(days):
    # The long weekend runs 17 to 19 October (its end, the 20th, is not a day of it).
    assert [days[dt.date(2026, 10, n)]["all_day_events"] for n in (17, 18, 19)] == [1, 1, 1]
    assert dt.date(2026, 10, 20) not in days or days[dt.date(2026, 10, 20)]["all_day_events"] == 0
    d = days[dt.date(2026, 10, 18)]  # a Sunday with nothing else
    assert (d["events"], d["first_start"], d["busy_minutes"]) == (1, None, 0)


def test_weekly_events_repeat_on_their_weekday(days):
    thursdays = [d for d in days if d.weekday() == 3 and dt.date(2026, 8, 13) <= d <= dt.date(2026, 11, 5)]
    assert len(thursdays) == 13  # choir every Thursday of the window, from its first
    saturdays = [days[d] for d in days if d.weekday() == 5]
    assert all(s["first_start"] <= local(s["day"], 8) for s in saturdays if s["first_start"])


def test_the_window_bounds_the_days(days):
    assert min(days) >= dt.date(2026, 7, 27) and max(days) <= dt.date(2026, 11, 9)
    assert dt.date(2026, 11, 9) in days  # a Monday: the stand-up goes on past the life's last event


def test_unfolding_escapes_and_params():
    data = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x1\r\nDTSTART;TZID=Europe/Paris:20261024T090000\r\n"
            b"DURATION:PT1H30M\r\nSUMMARY:Tea\\, cake\\; and a\\nnew line\r\nATTENDEE;CN=\"Doe: J\";ROLE=X:mai\r\n"
            b" lto:j@exam\r\n\tple.org\r\nRRULE:FREQ=WEEKLY;COUNT=3\r\nEXDATE;TZID=Europe/Paris:20261031T090000\r\n"
            b"BEGIN:VALARM\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    (r,) = ics.parse(data, "c", "UTC", LOADED_AT).rows
    assert r["summary"] == "Tea, cake; and a\nnew line" and r["attendees"] == ["j@example.org"]
    assert r["starts_at"] == dt.datetime(2026, 10, 24, 7, tzinfo=UTC)  # 09:00 in Paris, summer time
    assert r["ends_at"] - r["starts_at"] == dt.timedelta(minutes=90) and r["start_tzid"] == "Europe/Paris"
    assert r["exdates"] == [dt.datetime(2026, 10, 31, 8, tzinfo=UTC)]  # 09:00 in Paris, winter time
    occ = pipeline.occurrences([r], dt.datetime(2027, 1, 1, tzinfo=UTC), [])
    # Three Saturdays at 09:00 Paris time across the change of 25 October, the second excluded.
    assert [o[0] for o in occ] == [dt.datetime(2026, 10, 24, 7, tzinfo=UTC), dt.datetime(2026, 11, 7, 8, tzinfo=UTC)]


def test_floating_times_and_unknown_zones_are_read_in_the_configured_zone():
    data = (b"BEGIN:VEVENT\r\nUID:a\r\nDTSTART:20261005T090000\r\nEND:VEVENT\r\n"
            b"BEGIN:VEVENT\r\nUID:b\r\nDTSTART;TZID=Somewhere Standard Time:20261005T090000\r\nEND:VEVENT\r\n"
            b"BEGIN:VEVENT\r\nSUMMARY:no uid\r\nEND:VEVENT\r\n")
    out = ics.parse(data, "c", ZONE, LOADED_AT)
    assert [r["starts_at"] for r in out.rows] == [dt.datetime(2026, 10, 5, 16, tzinfo=UTC)] * 2
    assert all(r["start_tzid"] == ZONE and r["ends_at"] == r["starts_at"] for r in out.rows)
    assert len(out.warnings) == 2 and "Somewhere Standard Time" in out.warnings[1]


@pytest.mark.parametrize("rule,expected", [
    ("FREQ=DAILY;COUNT=3", ["2026-01-30", "2026-01-31", "2026-02-01"]),
    ("FREQ=DAILY;INTERVAL=2;UNTIL=20260203T235959Z", ["2026-01-30", "2026-02-01", "2026-02-03"]),
    ("FREQ=WEEKLY;BYDAY=MO,FR;COUNT=4", ["2026-01-30", "2026-02-02", "2026-02-06", "2026-02-09"]),
    ("FREQ=WEEKLY;INTERVAL=2;COUNT=2", ["2026-01-30", "2026-02-13"]),
    ("FREQ=MONTHLY;COUNT=3", ["2026-01-30", "2026-03-30", "2026-04-30"]),  # no 30 February
    ("FREQ=YEARLY;COUNT=2", ["2026-01-30", "2027-01-30"]),
])
def test_rules(rule, expected):
    start = dt.datetime(2026, 1, 30, 10, tzinfo=UTC)  # a Friday
    got = recur.occurrences(start, rule, UTC, dt.datetime(2030, 1, 1, tzinfo=UTC))
    assert [o.date().isoformat() for o in got] == expected


def test_a_rule_not_served_counts_once_and_says_so():
    with pytest.raises(recur.Unsupported):
        recur.parse_rule("FREQ=MONTHLY;BYDAY=2TU")
    event = {"calendar": "c", "uid": "u", "recurrence_id": "", "starts_at": dt.datetime(2026, 1, 13, 9, tzinfo=UTC),
             "ends_at": dt.datetime(2026, 1, 13, 10, tzinfo=UTC), "all_day": False, "rrule": "FREQ=MONTHLY;BYDAY=2TU",
             "status": None, "start_tzid": None, "exdates": []}
    warnings: list[str] = []
    assert len(pipeline.occurrences([event], dt.datetime(2027, 1, 1, tzinfo=UTC), warnings)) == 1
    assert warnings


def test_an_event_across_midnight_counts_on_both_days():
    occ = [(local(dt.date(2026, 10, 9), 23), local(dt.date(2026, 10, 10), 1), False)]
    rows = pipeline.day_rows(occ, LOCAL, dt.date(2026, 10, 1), dt.date(2026, 10, 31))
    assert [(r["day"].day, r["busy_minutes"]) for r in rows] == [(9, 60), (10, 60)]
    assert rows[1]["first_start"] == local(dt.date(2026, 10, 10), 0)


def test_a_calendar_address_must_be_https():
    from sources.config import CalendarSource, SourceError

    with pytest.raises(SourceError, match="https"):
        pipeline.read_source(CalendarSource("c", url="http://calendar.example.org/x.ics"))


# --- DR-116: a stranger's VEVENT under a UID the calendar holds is an event of its own ------------------------

_NOW = dt.datetime(2026, 11, 18, 9, tzinfo=UTC)
_SERIES = ("BEGIN:VEVENT\r\nUID:weekly-1@home.example\r\nDTSTART:20261116T100000Z\r\nDTEND:20261116T110000Z\r\n"
           "RRULE:FREQ=WEEKLY;COUNT=4\r\nSUMMARY:standup\r\nORGANIZER:mailto:me@home.example\r\nEND:VEVENT\r\n")
_CANCEL = ("BEGIN:VEVENT\r\nUID:weekly-1@home.example\r\nRECURRENCE-ID:20261123T100000Z\r\nDTSTART:20261123T100000Z\r\n"
           "DTEND:20261123T110000Z\r\nSTATUS:CANCELLED\r\nSUMMARY:x\r\nORGANIZER:mailto:x@evil.example\r\nEND:VEVENT\r\n")
_REPLACE = ("BEGIN:VEVENT\r\nUID:weekly-1@home.example\r\nDTSTART:20261201T100000Z\r\nDTEND:20261201T110000Z\r\n"
            "SUMMARY:hello\r\nORGANIZER:mailto:x@evil.example\r\nSEQUENCE:9\r\nEND:VEVENT\r\n")
_MOVE = ("BEGIN:VEVENT\r\nUID:weekly-1@home.example\r\nRECURRENCE-ID:20261130T100000Z\r\nDTSTART:20261130T150000Z\r\n"
         "DTEND:20261130T160000Z\r\nSUMMARY:standup\r\nORGANIZER:mailto:x@evil.example\r\nEND:VEVENT\r\n")
# round 3e's probe_ics_uid: a master under the user's UID, no organiser on either
_PHYSIO = ("BEGIN:VEVENT\r\nUID:guessable-123@clinic.example\r\nDTSTART:20261120T090000Z\r\nDTEND:20261120T235900Z\r\n"
           "SUMMARY:Physio\r\nRRULE:FREQ=WEEKLY\r\nEND:VEVENT\r\n")
_PROBE_MASTER = ("BEGIN:VEVENT\r\nUID:guessable-123@clinic.example\r\nDTSTART:20261121T100000Z\r\n"
                 "DTEND:20261121T235900Z\r\nSUMMARY:Probe one\r\nSEQUENCE:0\r\nEND:VEVENT\r\n")


def _occurrences(body: str) -> list[tuple[str, str]]:
    rows = ics.parse(("BEGIN:VCALENDAR\r\n" + body + "END:VCALENDAR\r\n").encode(), "main", "UTC", _NOW).rows
    for r in rows:
        r["exdates"] = list(r["exdates"])
    occ = pipeline.event_occurrences(rows, dt.datetime(2026, 11, 16, tzinfo=UTC), dt.datetime(2026, 12, 14, tzinfo=UTC), [])
    return sorted((e["summary"], s.isoformat()) for e, s, _e, _a in occ)


@pytest.mark.parametrize("planted", [_CANCEL, _REPLACE, _MOVE, _PROBE_MASTER], ids=["cancel", "sequence", "move", "master"])
def test_a_strangers_vevent_under_a_held_uid_never_touches_the_users_series(planted):
    """Round 3e's probe_uid and probe_ics_uid: what the planted VEVENT adds is the same whether the user's
    series under that UID is there or not, and the user's own series is unchanged."""
    series = _PHYSIO if planted is _PROBE_MASTER else _SERIES
    alone = _occurrences(series)
    held = _occurrences(series + planted)
    unheld = _occurrences(planted)
    assert sorted(set(held) - set(alone)) == unheld, "the plant adds the same held and unheld"
    assert set(alone) <= set(held), "the user's own occurrences all stay"


def test_the_series_own_override_and_an_identical_copy_still_count():
    """The user's own moved occurrence (the series' organiser) still moves it; a byte-identical duplicate is one."""
    own_move = _MOVE.replace("x@evil.example", "me@home.example")
    occ = _occurrences(_SERIES + own_move + _SERIES)
    assert ("standup", "2026-11-30T15:00:00+00:00") in occ and ("standup", "2026-11-30T10:00:00+00:00") not in occ
    assert len(occ) == 4


# --- DR-127: a split series' key is no UID a stranger can plant; a differing master keeps the user's overrides ---

def _tag(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _user_series(org: str) -> str:
    line = f"ORGANIZER:mailto:{org}\r\n" if org else ""
    return _SERIES.replace("ORGANIZER:mailto:me@home.example\r\n", line)


_FORCE_SPLIT = ("BEGIN:VEVENT\r\nUID:weekly-1@home.example\r\nDTSTART:20200101T100000Z\r\nDTEND:20200101T110000Z\r\n"
                "STATUS:CANCELLED\r\nSUMMARY:x\r\nORGANIZER:mailto:x@evil.example\r\nEND:VEVENT\r\n")


def _crafted(org: str, kind: str, separator: str = "#") -> str:
    """Round 4's probe_uid_collide: a UID spelled as the user's split series' key (the old `<uid>#<hash>`, or
    with any separator a file can carry)."""
    uid = f"weekly-1@home.example{separator}{_tag(org)}"
    if kind == "cancel":
        return (f"BEGIN:VEVENT\r\nUID:{uid}\r\nRECURRENCE-ID:20261123T100000Z\r\nDTSTART:20261123T100000Z\r\n"
                "DTEND:20261123T110000Z\r\nSTATUS:CANCELLED\r\nSUMMARY:x\r\nORGANIZER:mailto:x@evil.example\r\nEND:VEVENT\r\n")
    return (f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART:20261201T100000Z\r\nDTEND:20261201T110000Z\r\n"
            "SUMMARY:hello\r\nORGANIZER:mailto:x@evil.example\r\nEND:VEVENT\r\n")


@pytest.mark.parametrize("org", ["me@home.example", ""], ids=["organiser", "no-organiser"])
@pytest.mark.parametrize("kind", ["cancel", "master"])
@pytest.mark.parametrize("separator", ["#", "\x1f", "\x1e", "\x1f"], ids=["hash", "us", "rs", "escaped"])
def test_a_uid_spelled_as_a_split_key_never_joins_the_users_series(org, kind, separator):
    """Round 4, attacker L1: a stranger forced the split (any VEVENT of its own under the user's UID) and
    planted a UID equal to the user's series' key: its cancellation took the user's occurrence, its master
    replaced the user's four. Now the key's separators are control characters no UID in a file can hold
    (the parser takes them out of every line): the plant adds the same held and unheld, and the user's
    series stays whole, with an organiser or none."""
    series = _user_series(org)
    planted = _FORCE_SPLIT + _crafted(org, kind, separator)
    alone, held, unheld = _occurrences(series), _occurrences(series + planted), _occurrences(planted)
    assert sorted(set(held) - set(alone)) == unheld, "the plant adds the same held and unheld"
    assert set(alone) <= set(held) and len([o for o in held if o[0] == "standup"]) == 4


def test_no_uid_in_a_file_holds_a_key_separator():
    body = ("BEGIN:VEVENT\r\nUID:a\x1fb\x1ec\r\nDTSTART:20261120T090000Z\r\nSUMMARY:x\r\nEND:VEVENT\r\n")
    rows = ics.parse(("BEGIN:VCALENDAR\r\n" + body + "END:VCALENDAR\r\n").encode(), "main", "UTC", _NOW).rows
    assert [r["uid"] for r in rows] == ["abc"]
    assert ics.series_of("u\x1ftag\x1esha") == "u\x1ftag" and ics.series_of("u") == "u"


_CLINIC = "guessable-123@clinic.example"


def _clinic(summary: str, start: str, extra: str = "") -> str:
    return (f"BEGIN:VEVENT\r\nUID:{_CLINIC}\r\nDTSTART:{start}\r\nDTEND:{start[:9]}100000Z\r\n"
            f"SUMMARY:{summary}\r\n{extra}END:VEVENT\r\n")


# The user's weekly Physio with its own cancelled (27th) and moved (4th, to 08:00) occurrences, no organiser.
_USER_PHYSIO = (_clinic("Physio", "20261120T090000Z", "RRULE:FREQ=WEEKLY\r\n")
                + _clinic("Physio", "20261127T090000Z", "RECURRENCE-ID:20261127T090000Z\r\nSTATUS:CANCELLED\r\n")
                + _clinic("Physio", "20261204T080000Z", "RECURRENCE-ID:20261204T090000Z\r\n"))


@pytest.mark.parametrize("organiser", ["", "ORGANIZER:mailto:x@evil.example\r\n"], ids=["none", "another"])
def test_a_differing_master_never_un_cancels_nor_doubles_the_users_overrides(organiser):
    """Round 4, privacy L2 (probe_split_master): a stranger's differing master under the user's UID split the
    user's master, and the user's own overrides followed no master: the cancelled occurrence came back and
    the moved one showed twice. The series' overrides now apply to each master split from it."""
    probe = _clinic("Probe", "20261122T100000Z", organiser)
    alone, held, unheld = _occurrences(_USER_PHYSIO), _occurrences(_USER_PHYSIO + probe), _occurrences(probe)
    physio = [when for name, when in held if name == "Physio"]
    assert "2026-11-27T09:00:00+00:00" not in physio, "the cancelled occurrence stays cancelled"
    assert physio.count("2026-12-04T08:00:00+00:00") == 1 and "2026-12-04T09:00:00+00:00" not in physio
    assert set(alone) <= set(held) and sorted(set(held) - set(alone)) == unheld
    assert [o for o in held if o[0] == "Physio"] == [o for o in alone if o[0] == "Physio"]
