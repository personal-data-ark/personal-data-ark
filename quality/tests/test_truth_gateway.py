"""The truth against the gateway's own code over the whole quality life (no Docker): the gateway's own
`records.mail` and `records.calendar` over the life as the importer stores it (`stand_in_store`, the
tables in memory), read at every level, day by day, week by week and month by month. All-day events
on their own dates (DR-119); a busiest day's tie the same days on both sides (DR-120). The truth itself imports none of this (MQ-1): only this test does."""

from __future__ import annotations

import datetime as dt
from collections import Counter
from zoneinfo import ZoneInfo

import pytest

from demo.life import TZ_NAME
from gateway import layouts, periods, records
from gateway.records import at_level
from quality import life as quality_life
from quality import truth
from quality.tests.stand_in_store import Store

LEVELS = ("summary", "basics", "full")


@pytest.fixture(scope="module")
def world():
    made = quality_life.load(quality_life.build())
    return made, truth.Truth(made), Store(made), ZoneInfo(TZ_NAME)


def _periods(made) -> list[str]:
    starts = [e.start if not isinstance(e.start, dt.datetime) else e.start.date() for e in made.events]
    first, last = min(starts) - dt.timedelta(days=3), max(made.anchor + dt.timedelta(days=60), max(starts))
    out = ["today", "week", "month"]
    out += [f"{d}/{d}" for d in (first + dt.timedelta(days=k) for k in range((last - first).days + 1))]
    monday = first - dt.timedelta(days=first.weekday())
    out += [f"{d}/{d + dt.timedelta(days=6)}" for d in (monday + dt.timedelta(weeks=k) for k in range((last - monday).days // 7 + 1))]
    m = first.replace(day=1)
    while m <= last:
        after = (m + dt.timedelta(days=32)).replace(day=1)
        out.append(f"{m}/{after - dt.timedelta(days=1)}")
        m = after
    return out


def _top(days: Counter) -> set:
    return {d for d, n in days.items() if n == max(days.values())} if days else set()


def _tied(value) -> set:
    return set(value) if isinstance(value, tuple) else {value}


def test_the_calendar_agrees_with_the_gateway_at_every_level(world):
    made, t, store, zone = world
    all_day = [e for e in made.events if not isinstance(e.start, dt.datetime)]
    assert len(all_day) >= 2                                  # the birthday and the long weekend at least
    checked = 0
    for ps in _periods(made):
        p = periods.parse(ps, made.anchor)
        listed = records.calendar(store, p, zone)
        occ = t.occurrences(ps)
        for level in LEVELS:
            recs = at_level("calendar", level, listed)
            assert sorted(r["summary"] for r in recs) == sorted(o.summary for o in occ), (ps, level)
            assert sorted(r["start"].astimezone(zone).strftime("%H:%M") for r in recs if not r["all_day"]) == \
                sorted(o.time for o in occ if o.time), (ps, level)
            days = Counter(max(r["start"].date() if r["all_day"] else r["start"].astimezone(zone).date(), p.first)
                           for r in recs)
            assert days == Counter(max(o.first_day, p.first) for o in occ), (ps, level)
            assert layouts.calendar_summary(recs, p, zone, made.anchor).total == len(occ)
            if recs:
                assert _top(days) == _tied(t.busiest_day(ps, "calendar").value), (ps, level)
            checked += 1
    assert checked > 400


def test_mail_agrees_with_the_gateway_at_every_level(world):
    made, t, store, zone = world
    weeks = [ps for ps in _periods(made) if ps.count("/") and (dt.date.fromisoformat(ps[11:]) -
                                                               dt.date.fromisoformat(ps[:10])).days >= 6]
    for ps in ["today", "week", "month", *weeks]:
        p = periods.parse(ps, made.anchor)
        rows = records.mail(store, p, zone)
        for level in LEVELS:
            recs = at_level("mail", level, rows)
            received = [r for r in recs if r["direction"] == "in"]
            assert len(received) == t.inbox_count(ps).value and len(recs) - len(received) == t.sent_count(ps).value
            assert sum(not r["answered"] for r in received) == t.unanswered(ps, level).value, (ps, level)
        if rows:
            days = Counter(r["sent_at"].astimezone(zone).date() for r in rows)
            assert _top(days) == _tied(t.busiest_day(ps, "mail").value), ps
