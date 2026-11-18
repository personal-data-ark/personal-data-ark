"""The read path of `get_details`: the records of one domain in a period, read by code from the
store (no model on this path, PDA-51), in a fixed order. Mail from `silver.mail`, the calendar's
occurrences worked out from `bronze.calendar_events` (the sources' own recurrence rules), errands
from `errands.errands`, read here and nowhere else in the gateway (it never imports the page's
data layer). The gateway only reads these tables."""

from __future__ import annotations

import datetime as dt
import re

from gateway.periods import Period
from gateway.scrub import Directory, Own, fold, normalise
from sources.calendar_ics import pipeline as calendar_pipeline


def _rows(conn, sql: str, params=()) -> list[dict]:
    cur = conn.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def mail(conn, period: Period, zone) -> list[dict]:
    """Messages sent in the period, newest first, each with its thread's size in the store."""
    start, end = period.bounds(zone)
    return _rows(conn, """
        select m.message_key, m.direction, m.folder, m.from_address, m.from_name, m.to_addresses, m.cc_addresses,
               m.subject, m.sent_at, m.answered, m.thread_key, m.list_mail,
               (select count(*) from silver.mail t where t.thread_key = m.thread_key) as thread_size
          from silver.mail m
         where m.sent_at >= %s and m.sent_at < %s
         order by m.sent_at desc, m.message_key""", (start, end))


def calendar(conn, period: Period, zone) -> list[dict]:
    """Every occurrence that overlaps the period, in time order (a cancelled one has none)."""
    start, end = period.bounds(zone)
    events = _rows(conn, "select calendar, uid, recurrence_id, summary, location, description, organizer, "
                         "attendees, starts_at, ends_at, all_day, rrule, status, start_tzid, exdates "
                         "from bronze.calendar_events order by calendar, uid, recurrence_id")
    for e in events:
        e["exdates"] = list(e["exdates"] or [])
    warnings: list[str] = []
    out = []
    for e, begins, ends, all_day in calendar_pipeline.event_occurrences(events, start, end, warnings):
        out.append({"calendar": e["calendar"], "summary": e["summary"], "location": e["location"], "description": e["description"],
                    "organizer": e["organizer"], "attendees": list(e["attendees"] or []), "start": begins,
                    "end": ends, "all_day": all_day, "moved": bool(e["recurrence_id"]),
                    "recurring": bool(e["rrule"]), "key": f"{e['calendar']}/{e['uid']}/{begins.isoformat()}"})
    return out


def errands(conn, period: Period | None) -> list[dict]:
    """Errands due in the period (every errand when no period is given): open ones first by due
    date (undated last), then done, then dropped."""
    where, params = ("where due_on between %s and %s", (period.first, period.last)) if period else ("", ())
    return _rows(conn, f"""
        select errand_id, title, notes, due_on, state, done_at
          from errands.errands {where}
         order by case state when 'open' then 0 when 'done' then 1 else 2 end,
                  due_on nulls last, errand_id""", params)


def directory(conn, named_organisations=frozenset(), own: Own = Own()) -> Directory:
    """The people directory, with the errands' words for the streets they name, and what the
    settings say is the user's own (`own`: DR-86, DR-87)."""
    words = [w for r in _rows(conn, "select title, notes from errands.errands") for w in (r["title"], r["notes"])]
    return Directory.load(conn, named_organisations, texts=words, own=own)


def _names_person(text: str | None, directory: Directory, key: str) -> bool:
    if not text or directory.pattern is None:
        return False
    return any(directory.who_is(m.group("name")) == key
               for m in directory.pattern.finditer(fold(normalise(text))))


def involving(domain: str, records: list[dict], key: str, directory: Directory, level: str = "full") -> list[dict]:
    """The records a person (by the gateway's key) is in. At `full`: a sender or recipient, an
    organiser or attendee, or named in any of the record's words. At `basics`, only what the
    basics layout shows: the sender (a message received), the first three recipients (one sent),
    the first five people of an event, and the headline (subject, title, summary and location),
    never notes, descriptions or people the line does not show (PDA-27), and never an outsider's words
    or an invite's people (DR-75: basics places them without the store, so they name no one)."""
    def lowered(values):
        return [(v or "").strip().lower() for v in values]

    def others(addresses):
        return [a for a in lowered(addresses) if a and not (directory.get(a) and directory.get(a).is_self)]

    if level != "full":
        if domain == "mail":
            # the recipients of an `out` row only where it is the sent folder's own copy (DR-86)
            return [r for r in records
                    if key in (lowered([r["from_address"]]) if r["direction"] == "in"
                               else list(dict.fromkeys(lowered(r["to_addresses"])))[:3] if directory.own_mail(r)
                               else [])
                    or (directory.own_mail(r) and _names_person(r["subject"], directory, key))]
        if domain == "calendar":
            return [r for r in records if directory.own_event(r)
                    and (key in list(dict.fromkeys(others([r["organizer"], *r["attendees"]])))[:5]
                         or any(_names_person(r[f], directory, key) for f in ("summary", "location")))]
        return [r for r in records if _names_person(r["title"], directory, key)]
    if domain == "mail":
        return [r for r in records if key in lowered([r["from_address"], *r["to_addresses"], *r["cc_addresses"]])
                or _names_person(r["subject"], directory, key)]
    if domain == "calendar":
        return [r for r in records if key in lowered([r["organizer"], *r["attendees"]])
                or any(_names_person(r[f], directory, key) for f in ("summary", "location", "description"))]
    return [r for r in records if _names_person(r["title"], directory, key) or _names_person(r["notes"], directory, key)]


def overdue(errand: dict, today: dt.date) -> bool:
    return errand["state"] == "open" and errand["due_on"] is not None and errand["due_on"] < today


ONE_LINE = re.compile(r"[\x00-\x1f\x7f  ]+")


def one_line(text: str | None) -> str:
    """A record's words on one line, normalised (NFKC, no zero-width or other format characters):
    control characters and line breaks become one space, so no record can start a line of its own
    (a forged footer or end-of-records line)."""
    return " ".join(ONE_LINE.sub(" ", normalise(text)).split())
