"""Working out a recurring event's occurrences (RFC 5545 RRULE), as far as v0.1 needs.

Served: FREQ=DAILY, WEEKLY, MONTHLY or YEARLY with INTERVAL, COUNT, UNTIL, WKST, and BYDAY as
plain weekdays (MO,TU...) for DAILY and WEEKLY. MONTHLY and YEARLY repeat DTSTART's day of the
month (and month), skipping months that lack it, as RFC 5545 says. Any other part (BYMONTHDAY,
BYSETPOS, an ordinal BYDAY such as 2TU...) raises `Unsupported`: the event then counts once, at
its start, and the run says so.

Every value is checked when the event is read (`check_rule`, called by ics.py), within sane
bounds: INTERVAL 1 to 1,000, COUNT 1 to 10,000, UNTIL a real date or time between the years
1900 and 2200. A rule outside them is refused there (the event is skipped and the run says so),
so no rule can make a run spin or overflow. A rule without COUNT is stepped from close to the
window rather than from its first occurrence, and no event gives more than `MAX_OCCURRENCES`.

Occurrences are stepped on the event's own wall clock (its zone, or UTC), so a weekly 09:00
stays 09:00 across a daylight saving change, then turned into UTC.
"""

from __future__ import annotations

import calendar as _calendar
import datetime as dt
import re

UTC = dt.timezone.utc
WEEKDAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
SERVED = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "WKST"}
LIMIT = 100_000           # steps at most, whatever the rule: a run never spins
MAX_OCCURRENCES = 10_000  # occurrences kept per event (more than 20 years of days)
MAX_INTERVAL = 1_000
MAX_COUNT = 10_000
YEARS = (1900, 2200)      # an UNTIL (and an event's times, ics.py) outside these years is not read
_UNTIL = re.compile(r"^\d{8}(T\d{6}Z?)?$")


class Unsupported(ValueError):
    """A rule this reader does not work out."""


class BadRule(ValueError):
    """A rule whose values cannot be read, or are out of bounds: the event is not read."""


def check_rule(text: str) -> dict[str, str]:
    """The rule's parts with their values checked; BadRule for a value that cannot be used.
    Parts it does not serve are left for `parse_rule` (the event then counts once)."""
    rule = {}
    for part in text.split(";"):
        if part.strip():
            k, _, v = part.partition("=")
            rule[k.strip().upper()] = v.strip().upper()
    for part, top in (("INTERVAL", MAX_INTERVAL), ("COUNT", MAX_COUNT)):
        if part in rule:
            value = rule[part]
            if not (value.isascii() and value.isdigit() and len(value) <= 6 and 1 <= int(value) <= top):
                raise BadRule(f"{part} must be a whole number from 1 to {top}")
    if "UNTIL" in rule:
        try:
            _until(rule["UNTIL"], UTC)
        except (ValueError, OverflowError):
            raise BadRule("UNTIL must be a date or a time between the years 1900 and 2200") from None
    return rule


def parse_rule(text: str) -> dict[str, str]:
    """The rule, checked; Unsupported for a part or frequency this reader does not serve."""
    try:
        rule = check_rule(text)
    except BadRule as exc:
        raise Unsupported(str(exc)) from None
    unknown = set(rule) - SERVED
    if unknown or rule.get("FREQ") not in FREQS:
        raise Unsupported(f"rule parts not served: {sorted(unknown) or rule.get('FREQ')}")
    days = [d for d in rule.get("BYDAY", "").split(",") if d]
    if any(d not in WEEKDAYS for d in days) or (days and rule["FREQ"] not in ("DAILY", "WEEKLY")):
        raise Unsupported("BYDAY is served as plain weekdays, for DAILY and WEEKLY")
    if (rule.get("WKST") or "MO") not in WEEKDAYS:
        raise Unsupported("WKST must be a weekday")
    return rule


def _until(text: str, zone: dt.tzinfo | None):
    """UNTIL as something comparable with a local start: an aware UTC time, or a date."""
    if not _UNTIL.match(text) or not YEARS[0] <= int(text[:4]) <= YEARS[1]:
        raise ValueError("not a date or a time in range")
    if len(text) == 8:
        return dt.date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    naive = dt.datetime(int(text[:4]), int(text[4:6]), int(text[6:8]), int(text[9:11]), int(text[11:13]),
                        int(text[13:15]))
    return naive.replace(tzinfo=UTC) if text.endswith("Z") else naive.replace(tzinfo=zone or UTC)


def _first_step(base, skip_to: dt.date | None, days_per_step: int) -> int:
    """The step to begin at, so the first candidate falls at most one step before `skip_to`."""
    if skip_to is None:
        return 0
    first = base.date() if isinstance(base, dt.datetime) else base
    return max(0, (skip_to - first).days // days_per_step - 1)


def _candidates(start, rule: dict, skip_to: dt.date | None = None):
    """Wall-clock candidates from `start` on (naive datetimes, or dates), in order. `skip_to`
    (given only for a rule without COUNT, whose earlier occurrences need not be counted): begin
    close to that day instead of at the start."""
    freq, step = rule["FREQ"], int(rule.get("INTERVAL", "1") or 1)
    days = [WEEKDAYS.index(d) for d in rule.get("BYDAY", "").split(",") if d]
    if freq == "DAILY":
        k = _first_step(start, skip_to, step)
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
        k = _first_step(week0, skip_to, 7 * step)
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
            if year > YEARS[1]:
                return
            if start.day <= _calendar.monthrange(year, month)[1]:
                yield start.replace(year=year, month=month)
            k += 1


def occurrences(start: dt.datetime | dt.date, rrule: str | None, zone: dt.tzinfo | None,
                window_end: dt.datetime, window_start: dt.datetime | None = None) -> list[dt.datetime | dt.date]:
    """Occurrence starts from `start` (aware in `zone`, or a date) that begin before `window_end`
    (UTC): the start alone without a rule. With `window_start`, a rule without COUNT is stepped
    from close to it (the caller clips what is left to the window). Raises Unsupported for a
    rule it does not serve."""
    if not rrule:
        return [start]
    rule = parse_rule(rrule)
    timed = isinstance(start, dt.datetime)
    local = start.astimezone(zone).replace(tzinfo=None) if timed else start
    count = int(rule["COUNT"]) if rule.get("COUNT") else None
    until = _until(rule["UNTIL"], zone) if rule.get("UNTIL") else None
    # Two days' margin for zone offsets; occurrences ending before the window are clipped away later.
    skip_to = (window_start - dt.timedelta(days=2)).date() if window_start is not None and count is None else None
    out = []
    for i, c in enumerate(_candidates(local, rule, skip_to)):
        if i >= LIMIT or len(out) >= MAX_OCCURRENCES or (count is not None and len(out) >= count):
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
