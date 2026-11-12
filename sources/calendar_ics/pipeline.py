"""A calendar into `bronze.calendar_events`, and every calendar's occurrences into `gold.calendar_days`.

Bronze is brought in step row by row: an event no longer in the file is deleted, a new one
inserted, and one whose columns changed rewritten; an unchanged row is left alone, `loaded_at`
included, so reading an unchanged file again writes nothing.

Gold covers the days of a window around a reference date (`sources.calendar_days_back` before
it to `sources.calendar_days_ahead` after it, both included): recurring events have no end, so
a window is what makes their days finite. Days are counted in the configured time zone. An
event cancelled as a whole (STATUS:CANCELLED on the event itself) has no days; a cancelled or
moved occurrence (a RECURRENCE-ID row) replaces the occurrence it names; EXDATE removes one.
An event counts on every day it touches; `busy_minutes` counts timed events only, overlaps
once, clipped to the day.
"""

from __future__ import annotations

import datetime as dt
import ssl
import urllib.request
from zoneinfo import ZoneInfo

from sources.calendar_ics import ics, recur
from sources.config import CalendarSource, SourceError

UTC = dt.timezone.utc
MAX_BYTES = 20_000_000
TIMEOUT = 60
LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
DAYS = ("day", "events", "all_day_events", "first_start", "last_end", "busy_minutes")


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise SourceError("calendar: refused a redirect away from https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_source(source: CalendarSource) -> bytes:
    """The calendar's bytes: its file, or its address over https (the certificate checked)."""
    if source.file is not None:
        try:
            data = source.file.read_bytes()
        except OSError:
            raise SourceError(f"calendar {source.calendar}: cannot read its file") from None
        if len(data) > MAX_BYTES:
            raise SourceError(f"calendar {source.calendar}: the file is larger than {MAX_BYTES} bytes")
        return data
    url = source.url or ""
    plain_ok = source.insecure_for_tests and url.startswith(tuple(f"http://{h}" for h in LOOPBACK))
    if not url.lower().startswith("https://") and not plain_ok:
        raise SourceError(f"calendar {source.calendar}: an address is read over https only")
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                                         _HttpsOnly())
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "personal-data-ark"}),
                         timeout=TIMEOUT) as resp:
            data = resp.read(MAX_BYTES + 1)
    except SourceError:
        raise
    except (OSError, ValueError) as exc:  # the address may hold a private token: never repeat it
        raise SourceError(f"calendar {source.calendar}: could not read its address ({type(exc).__name__})") from None
    if len(data) > MAX_BYTES:
        raise SourceError(f"calendar {source.calendar}: the address gave more than {MAX_BYTES} bytes")
    return data


def _same(a: dict, b: dict) -> bool:
    return all(a[c] == b[c] for c in ics.COLUMNS if c != "loaded_at")


def load_calendar(conn, source: CalendarSource, timezone: str, loaded_at: dt.datetime) -> dict:
    """Bring bronze in step with one calendar, inside the caller's transaction; what changed."""
    parsed = ics.parse(read_source(source), source.calendar, timezone, loaded_at)
    cur = conn.cursor()
    cur.execute(f"select {', '.join(ics.COLUMNS)} from bronze.calendar_events where calendar = %s",
                (source.calendar,))
    names = [d.name for d in cur.description]
    held = {(r["uid"], r["recurrence_id"]): r for r in (dict(zip(names, rec)) for rec in cur.fetchall())}
    rows = {(r["uid"], r["recurrence_id"]): r for r in parsed.rows}
    gone = sorted(set(held) - set(rows))
    for uid, rid in gone:
        cur.execute("delete from bronze.calendar_events where calendar = %s and uid = %s and recurrence_id = %s",
                    (source.calendar, uid, rid))
    new = [rows[k] for k in sorted(set(rows) - set(held))]
    changed = [rows[k] for k in sorted(set(rows) & set(held)) if not _same(rows[k], held[k])]
    for r in changed:
        cur.execute("delete from bronze.calendar_events where calendar = %s and uid = %s and recurrence_id = %s",
                    (source.calendar, r["uid"], r["recurrence_id"]))
    if new or changed:
        cur.executemany(f"insert into bronze.calendar_events ({', '.join(ics.COLUMNS)}) "
                        f"values ({', '.join('%s' for _ in ics.COLUMNS)})",
                        [[r[c] for c in ics.COLUMNS] for r in new + changed])
    return {"new": len(new), "changed": len(changed), "gone": len(gone), "warnings": parsed.warnings}


# --- the days -------------------------------------------------------------------------------------

def occurrences(events: list[dict], window_end: dt.datetime, warnings: list[str]):
    """(start UTC, end UTC, all_day) of every occurrence starting before `window_end`."""
    overrides: dict[tuple[str, str], set[str]] = {}
    for e in events:
        if e["recurrence_id"]:
            overrides.setdefault((e["calendar"], e["uid"]), set()).add(e["recurrence_id"])
    out = []
    for e in events:
        if e["recurrence_id"]:  # a moved or cancelled occurrence stands for itself
            if e["status"] != "CANCELLED":
                out.append((e["starts_at"], e["ends_at"], e["all_day"]))
            continue
        if e["status"] == "CANCELLED":
            continue
        zone = ZoneInfo(e["start_tzid"]) if e["start_tzid"] else UTC
        start = e["starts_at"].astimezone(UTC).date() if e["all_day"] else e["starts_at"].astimezone(zone)
        length = (e["ends_at"] or e["starts_at"]) - e["starts_at"]
        try:
            starts = recur.occurrences(start, e["rrule"], zone, window_end)
        except recur.Unsupported:
            warnings.append("an event's recurrence rule is not served: it counts once, at its start")
            starts = [start]
        skip = overrides.get((e["calendar"], e["uid"]), set()) | {ics.key_of(x) for x in e["exdates"]}
        skip_utc = set(e["exdates"])
        for s in starts:
            begins = ics.utc_of(s)
            if ics.key_of(s) in skip or begins in skip_utc:
                continue
            out.append((begins, begins + length, e["all_day"]))
    return out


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
    """gold.calendar_days for the days from `first` to `last` (both included) that have an event."""
    days: dict[dt.date, dict] = {}

    def day(d):
        return days.setdefault(d, {"day": d, "events": 0, "all_day_events": 0, "first_start": None,
                                   "last_end": None, "spans": []})

    for start, end, all_day in occ:
        if all_day:
            d0 = start.astimezone(UTC).date()  # an all-day event's dates are midnight UTC (bronze's rule)
            d1 = max(end.astimezone(UTC).date(), d0 + dt.timedelta(days=1)) if end else d0 + dt.timedelta(days=1)
            d = d0
            while d < d1:
                if first <= d <= last:
                    row = day(d)
                    row["events"] += 1
                    row["all_day_events"] += 1
                d += dt.timedelta(days=1)
            continue
        end = end if end and end > start else start
        d = start.astimezone(zone).date()
        while True:
            lo = dt.datetime.combine(d, dt.time(), zone)
            hi = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), zone)
            if lo > end or (lo == end and end > start):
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


def rebuild_days(conn, timezone: str, reference: dt.date, days_back: int, days_ahead: int) -> dict:
    """Replace gold.calendar_days from bronze, inside the caller's transaction."""
    zone = ZoneInfo(timezone)
    first, last = reference - dt.timedelta(days=days_back), reference + dt.timedelta(days=days_ahead)
    window_end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), zone).astimezone(UTC)
    cur = conn.cursor()
    cur.execute("select calendar, uid, recurrence_id, starts_at, ends_at, all_day, rrule, status, start_tzid, "
                "exdates from bronze.calendar_events order by calendar, uid, recurrence_id")
    names = [d.name for d in cur.description]
    events = [dict(zip(names, rec)) for rec in cur.fetchall()]
    for e in events:
        e["exdates"] = list(e["exdates"] or [])
    warnings: list[str] = []
    rows = day_rows(occurrences(events, window_end, warnings), zone, first, last)
    cur.execute("truncate gold.calendar_days")
    if rows:
        cur.executemany(f"insert into gold.calendar_days ({', '.join(DAYS)}) values ({', '.join('%s' for _ in DAYS)})",
                        [[r[c] for c in DAYS] for r in rows])
    return {"gold.calendar_days": len(rows), "window": (first.isoformat(), last.isoformat()),
            "warnings": sorted(set(warnings))}
