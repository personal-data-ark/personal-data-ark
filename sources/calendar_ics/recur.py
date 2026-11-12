"""Working out a recurring event's occurrences (RFC 5545 RRULE), as far as v0.1 needs.

Served: FREQ=DAILY, WEEKLY, MONTHLY or YEARLY with INTERVAL, COUNT, UNTIL, WKST, and BYDAY as
plain weekdays (MO,TU...) for DAILY and WEEKLY. MONTHLY and YEARLY repeat DTSTART's day of the
month (and month), skipping months that lack it, as RFC 5545 says. Any other part (BYMONTHDAY,
BYSETPOS, an ordinal BYDAY such as 2TU...) raises `Unsupported`: the event then counts once, at
its start, and the run says so.

Occurrences are stepped on the event's own wall clock (its zone, or UTC), so a weekly 09:00
stays 09:00 across a daylight saving change, then turned into UTC.
"""

from __future__ import annotations

import calendar as _calendar
import datetime as dt

UTC = dt.timezone.utc
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
SERVED = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "WKST"}
LIMIT = 100_000  # steps at most, whatever the rule: a run never spins


class Unsupported(ValueError):
    """A rule this reader does not work out."""


def parse_rule(text: str) -> dict[str, str]:
    rule = {}
    for part in text.split(";"):
        if part.strip():
            k, _, v = part.partition("=")
            rule[k.strip().upper()] = v.strip().upper()
    unknown = set(rule) - SERVED
    if unknown or rule.get("FREQ") not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        raise Unsupported(f"rule parts not served: {sorted(unknown) or rule.get('FREQ')}")
    days = [d for d in rule.get("BYDAY", "").split(",") if d]
    if any(d not in WEEKDAYS for d in days) or (days and rule["FREQ"] not in ("DAILY", "WEEKLY")):
        raise Unsupported("BYDAY is served as plain weekdays, for DAILY and WEEKLY")
    return rule


def _until(text: str, zone: dt.tzinfo | None):
    """UNTIL as something comparable with a local start: an aware UTC time, or a date."""
    if len(text) == 8:
        return dt.date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    naive = dt.datetime(int(text[:4]), int(text[4:6]), int(text[6:8]), int(text[9:11]), int(text[11:13]),
                        int(text[13:15]))
    return naive.replace(tzinfo=UTC) if text.endswith("Z") else naive.replace(tzinfo=zone or UTC)


def _candidates(start, rule: dict):
    """Wall-clock candidates from `start` on (naive datetimes, or dates), in order."""
    freq, step = rule["FREQ"], int(rule.get("INTERVAL", "1") or 1)
    if step < 1:
        raise Unsupported("INTERVAL must be 1 or more")
    days = [WEEKDAYS.index(d) for d in rule.get("BYDAY", "").split(",") if d]
    if freq == "DAILY":
        k = 0
        while True:
            c = start + dt.timedelta(days=k * step)
            if not days or c.weekday() in days:
                yield c
            k += 1
    elif freq == "WEEKLY":
        wkst = WEEKDAYS.index(rule.get("WKST", "MO") or "MO")
        days = days or [start.weekday()]
        order = sorted(days, key=lambda d: (d - wkst) % 7)
        week0 = start - dt.timedelta(days=(start.weekday() - wkst) % 7)
        k = 0
        while True:
            base = week0 + dt.timedelta(weeks=k * step)
            for d in order:
                c = base + dt.timedelta(days=(d - wkst) % 7)
                if c >= start:
                    yield c
            k += 1
    else:
        k = 0
        while True:
            months = k * step * (12 if freq == "YEARLY" else 1)
            y, m = divmod(start.month - 1 + months, 12)
            year, month = start.year + y, m + 1
            if start.day <= _calendar.monthrange(year, month)[1]:
                yield start.replace(year=year, month=month)
            k += 1
            if year > 9000:
                return


def occurrences(start: dt.datetime | dt.date, rrule: str | None, zone: dt.tzinfo | None,
                window_end: dt.datetime) -> list[dt.datetime | dt.date]:
    """Occurrence starts from `start` (aware in `zone`, or a date) that begin before `window_end`
    (UTC): the start alone without a rule. Raises Unsupported for a rule it does not serve."""
    if not rrule:
        return [start]
    rule = parse_rule(rrule)
    timed = isinstance(start, dt.datetime)
    local = start.astimezone(zone).replace(tzinfo=None) if timed else start
    count = int(rule["COUNT"]) if rule.get("COUNT") else None
    until = _until(rule["UNTIL"], zone) if rule.get("UNTIL") else None
    out = []
    for i, c in enumerate(_candidates(local, rule)):
        if i >= LIMIT or (count is not None and len(out) >= count):
            break
        when = c.replace(tzinfo=zone).astimezone(UTC) if timed else c
        begins = when if timed else dt.datetime.combine(c, dt.time(), UTC)
        if until is not None:
            if isinstance(until, dt.datetime) and timed and when > until:
                break
            if isinstance(until, dt.datetime) and not timed and c > until.date():
                break
            if not isinstance(until, dt.datetime) and (c.date() if timed else c) > until:
                break
        if begins >= window_end:
            break
        out.append(when if timed else c)
    return out
