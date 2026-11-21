"""Days, worked out from occurrences: what gold.calendar_days held before G1 dropped it (unread, GF3). Kept here as
the tests' own measure of the occurrences the sources work out: how many events a day holds, its first start, its
last end, its busy minutes (a test checks a day of the made-up life by hand)."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from sources.calendar_ics.pipeline import all_day_dates

UTC = dt.timezone.utc


def _union_minutes(spans: list[tuple[dt.datetime, dt.datetime]]) -> int:
    total, end = dt.timedelta(), None
    for a, b in sorted(spans):
        if end is None or a > end:
            total += b - a
            end = b
        elif b > end:
            total += b - end
            end = b
    return int(total.total_seconds() // 60)


def day_rows(occ, zone: ZoneInfo, first: dt.date, last: dt.date) -> list[dict]:
    """gold.calendar_days for the days from `first` to `last` (both included) that have an event.
    Each occurrence is clipped to the window before its days are walked, so a long event costs
    no more than the window's days."""
    days: dict[dt.date, dict] = {}
    window_lo = dt.datetime.combine(first, dt.time(), zone)
    window_hi = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), zone)

    def day(d):
        return days.setdefault(d, {"day": d, "events": 0, "all_day_events": 0, "first_start": None,
                                   "last_end": None, "spans": []})

    for start, end, all_day in occ:
        if all_day:
            d0, d1 = all_day_dates(start, end)  # an all-day event's dates are midnight UTC (bronze's rule)
            d, d1 = max(d0, first), min(d1, last + dt.timedelta(days=1))
            while d < d1:
                row = day(d)
                row["events"] += 1
                row["all_day_events"] += 1
                d += dt.timedelta(days=1)
            continue
        end = end if end and end > start else start
        lasting = end > start  # an event of no length counts on the day it is at
        if start >= window_hi or end < window_lo or (lasting and end == window_lo):
            continue
        start, end = max(start, window_lo), min(end, window_hi)
        d = start.astimezone(zone).date()
        while True:
            lo = dt.datetime.combine(d, dt.time(), zone)
            hi = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), zone)
            if lo > end or (lo == end and lasting):
                break
            if first <= d <= last:
                a, b = max(start, lo).astimezone(UTC), min(end, hi).astimezone(UTC)
                row = day(d)
                row["events"] += 1
                row["first_start"] = a if row["first_start"] is None else min(row["first_start"], a)
                row["last_end"] = b if row["last_end"] is None else max(row["last_end"], b)
                row["spans"].append((a, b))
            if d > last:
                break
            d += dt.timedelta(days=1)
    for row in days.values():
        row["busy_minutes"] = _union_minutes(row.pop("spans"))
    return [days[d] for d in sorted(days)]
