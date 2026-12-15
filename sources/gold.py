"""Gold: the curated records every reader reads (docs/designs/gold-first.md, G1: GF1, GF2, GF12; DR-240, DR-241).

Built by the sources after silver, from silver and bronze, with the rules of the user's own side decided here once
(`sources.people`), so the gateway reads them and works none of them out:

- `gold.mail_messages`: one row per message (silver's), with its thread's size in the store (for `full`, DR-98),
  whether it is the user's own side (`own_side`: DR-75, DR-86, DR-88) and its plain-text body (`body`, read at
  `full` alone: DR-390).
- `gold.people`: one row per address the records give (`sources.people.people_rows`): the gateway's directory.
- `gold.calendar_occurrences`: one row per occurrence that overlaps the window (`sources.calendar_days_back` days
  before the reference date to `sources.calendar_days_ahead` after it, 400 and 400 by default), with the event's
  own id pieces (its calendar, its VEVENT's SHA-256, RECURRENCE-ID) for the gateway's keyed order (DR-115) and
  whether it is an event the user made (`own_event`, DR-87).
- `gold.calendar_window`: one row, the window those occurrences were worked out for (the gateway says it when a
  period reaches past it, GF12) and how many of bronze's events it read.

Each `rebuild_*` replaces its tables inside the caller's transaction (the runner's guarded steps, DR-20); a second
build over unchanged rows writes the same rows. **Lock order** (DR-248): a rebuild truncates its tables in one
statement, in the order the gateway reads them (`gold.people`, then `gold.mail_messages`, then
`gold.calendar_occurrences`, then `gold.calendar_window`: `gateway.scrub.Directory.load`, then `gateway.records`), so a
rebuild and a gateway call wait on each other, never deadlock. **Memory** (DR-249): the occurrences are inserted in
batches of `BATCH` rows, and a run keeps at most `MOST_OCCURRENCES` of them (the rest counted, said in the warnings, and
their calendars marked failed), so a hostile feed cannot exhaust the sources' memory. `gold.errands` is a view of the page's table (store/schema), and
`gold.source_runs` is the runner's (`sources.runner`).
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from zoneinfo import ZoneInfo

from sources import people as people_module
from sources.calendar_ics import pipeline
from sources.people import Own, Side

UTC = dt.timezone.utc
DAYS_BACK = DAYS_AHEAD = 400          # the settings' defaults (sources.calendar_days_back / _ahead)
MAIL = ("message_key", "account", "folder", "direction", "from_address", "from_name", "to_addresses",
        "cc_addresses", "subject", "sent_at", "thread_key", "thread_size", "in_reply_to", "answered", "answered_flag",
        "list_mail", "sha256", "own_side", "body")
OCCURRENCES = ("calendar", "uid", "recurrence_id", "event_sha256", "starts_at", "ends_at", "all_day", "moved",
               "recurring", "status", "summary", "location", "description", "organizer", "attendees", "own_event")
WINDOW = ("one", "first_day", "last_day", "timezone", "events")
PEOPLE = people_module.PEOPLE
BATCH = 2_000                 # rows per insert: memory stays flat whatever the window holds
MOST_OCCURRENCES = 200_000    # occurrences a run keeps (250 daily series over the default 801-day window)
# The order the gateway reads gold in (DR-248); every rebuild truncates in this order, in one statement.
LOCK_ORDER = ("gold.people", "gold.mail_messages", "gold.calendar_occurrences", "gold.calendar_window")

_SILVER = ("select message_key, account, folder, direction, from_address, from_name, to_addresses, cc_addresses, "
           "subject, sent_at, thread_key, in_reply_to, answered, answered_flag, list_mail, sha256, body from silver.mail "
           "order by message_key")
_HEADERS = ("select account, folder, header_from, header_to, header_cc, list_mail from bronze.mail_messages "
            "order by account, folder, uidvalidity, uid")
_EVENTS = ("select calendar, uid, recurrence_id, summary, location, description, organizer, attendees, starts_at, "
           "ends_at, all_day, rrule, status, start_tzid, exdates, sha256 from bronze.calendar_events "
           "order by calendar, uid, recurrence_id")


def _rows(conn, sql: str) -> list[dict]:
    cur = conn.execute(sql)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _events(conn) -> list[dict]:
    events = _rows(conn, _EVENTS)
    for e in events:
        e["exdates"] = list(e["exdates"] or [])
        e["attendees"] = list(e["attendees"] or [])
    return events


def mail_rows(silver: list[dict], side: Side) -> list[dict]:
    """`gold.mail_messages` from silver's rows: each with its thread's size in the store and its own side."""
    sizes = Counter(r["thread_key"] for r in silver)
    return [{**{c: r.get(c) for c in MAIL if c not in ("thread_size", "own_side")},
             "thread_size": sizes[r["thread_key"]], "own_side": side.mail(r)} for r in silver]


def window(timezone: str, reference: dt.date, days_back: int = DAYS_BACK,
           days_ahead: int = DAYS_AHEAD) -> tuple[dt.date, dt.date, dt.datetime, dt.datetime]:
    """The window's first and last days (both included), and its start and end (UTC) in the zone's days."""
    zone = ZoneInfo(timezone)
    first, last = reference - dt.timedelta(days=days_back), reference + dt.timedelta(days=days_ahead)
    start = dt.datetime.combine(first, dt.time(), zone).astimezone(UTC)
    end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), zone).astimezone(UTC)
    return first, last, start, end


def occurrence_rows(events: list[dict], side: Side, timezone: str, start: dt.datetime, end: dt.datetime,
                    warnings: list[str], failed: set[str], most: int | None = None):
    """`gold.calendar_occurrences`, one row at a time: every occurrence that overlaps the window (a cancelled one
    has none), with its event's words and people and whether the user made it. At most `most` occurrences
    (`MOST_OCCURRENCES` by default) are kept; past it, the rest are counted, said in `warnings`, and their
    calendars added to `failed` (DR-249). The warnings and `failed` are complete once the first row is given."""
    found = pipeline.event_occurrences(events, start, end, warnings, ZoneInfo(timezone), failed,
                                       most=MOST_OCCURRENCES if most is None else most)
    return (_occurrence(e, begins, ends, all_day, side) for e, begins, ends, all_day in found)


def _occurrence(e: dict, begins: dt.datetime, ends: dt.datetime | None, all_day: bool, side: Side) -> dict:
    return {"calendar": e["calendar"], "uid": e["uid"], "recurrence_id": e["recurrence_id"],
            "event_sha256": e["sha256"], "starts_at": begins, "ends_at": ends, "all_day": all_day,
            "moved": bool(e["recurrence_id"]), "recurring": bool(e["rrule"]), "status": e["status"],
            "summary": e["summary"], "location": e["location"], "description": e["description"],
            "organizer": e["organizer"], "attendees": list(e["attendees"] or []), "own_event": side.event(e)}


def _side(conn, own: Own, silver: list[dict] | None = None, events: list[dict] | None = None) -> Side:
    return people_module.side_of(silver if silver is not None else _rows(conn, _SILVER),
                                 events if events is not None else _events(conn), own)


def _truncate(cur, *tables: str) -> None:
    """The tables emptied in one statement, in the gateway's read order (`LOCK_ORDER`, DR-248)."""
    cur.execute(f"truncate {', '.join(sorted(tables, key=LOCK_ORDER.index))}")  # nosec B608  # the table names are the module's own constants


def _insert(cur, table: str, columns: tuple[str, ...], rows) -> int:
    """`rows` (any iterable) inserted `BATCH` at a time (DR-249); how many."""
    sql = f"insert into {table} ({', '.join(columns)}) values ({', '.join('%s' for _ in columns)})"  # nosec B608  # the table and column names are the module's own constants; every value is a bound parameter
    count, batch = 0, []
    for r in rows:
        batch.append([r[c] for c in columns])
        if len(batch) >= BATCH:
            cur.executemany(sql, batch)
            count, batch = count + len(batch), []
    if batch:
        cur.executemany(sql, batch)
        count += len(batch)
    return count


def rebuild_mail(conn, own: Own) -> dict:
    """Replace gold.mail_messages and gold.people from silver.mail, bronze's headers and the calendar's events,
    inside the caller's transaction."""
    silver = _rows(conn, _SILVER)
    events = _events(conn)
    side = _side(conn, own, silver, events)
    mail = mail_rows(silver, side)
    found = people_module.people_rows(silver, _rows(conn, _HEADERS), events, own, side)
    cur = conn.cursor()
    _truncate(cur, "gold.mail_messages", "gold.people")
    _insert(cur, "gold.people", PEOPLE, found)
    _insert(cur, "gold.mail_messages", MAIL, mail)
    return {"gold.mail_messages": len(mail), "gold.people": len(found)}


def rebuild_calendar(conn, own: Own, timezone: str, reference: dt.date, days_back: int = DAYS_BACK,
                     days_ahead: int = DAYS_AHEAD) -> dict:
    """Replace gold.calendar_occurrences and gold.calendar_window from bronze, inside the caller's transaction.
    `failed` lists the calendars with an event whose occurrences could not be worked out (the rest are in)."""
    first, last, start, end = window(timezone, reference, days_back, days_ahead)
    events = _events(conn)
    side = _side(conn, own, events=events)
    warnings: list[str] = []
    failed: set[str] = set()
    rows = occurrence_rows(events, side, timezone, start, end, warnings, failed)
    cur = conn.cursor()
    _truncate(cur, "gold.calendar_occurrences", "gold.calendar_window")
    count = _insert(cur, "gold.calendar_occurrences", OCCURRENCES, rows)
    _insert(cur, "gold.calendar_window", WINDOW,
            [{"one": True, "first_day": first, "last_day": last, "timezone": timezone, "events": len(events)}])
    return {"gold.calendar_occurrences": count, "window": (first.isoformat(), last.isoformat()),
            "warnings": sorted(set(warnings)), "failed": sorted(failed)}


def rebuild(conn, own: Own, timezone: str, reference: dt.date, days_back: int = DAYS_BACK,
            days_ahead: int = DAYS_AHEAD) -> dict:
    """All of gold the sources build, from silver and bronze as they are (silver is not rebuilt here): for the
    tests' stores and the quality and red-team stores, which load bronze and silver themselves."""
    return {**rebuild_mail(conn, own), **rebuild_calendar(conn, own, timezone, reference, days_back, days_ahead)}
