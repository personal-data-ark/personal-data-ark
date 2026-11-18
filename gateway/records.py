"""The read path of `get_details`: the records of one domain in a period, read by code from the
store (no model on this path, PDA-51), in a fixed order. Mail from `silver.mail`, the calendar's
occurrences worked out from `bronze.calendar_events` (the sources' own recurrence rules), errands
from `errands.errands`, read here and nowhere else in the gateway (it never imports the page's
data layer). The gateway only reads these tables."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
import secrets

from gateway.periods import Period
from gateway.scrub import Directory, Own, fold, normalise
from sources.calendar_ics import pipeline as calendar_pipeline


def _rows(conn, sql: str, params=()) -> list[dict]:
    cur = conn.execute(sql, params)
    names = [d.name for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


# The key records at the same moment are ordered by when no key is given: made at each start.
_ORDER_KEY = secrets.token_bytes(32)
_LAST = float("inf")


def _stamp(value) -> float:
    if value is None:
        return _LAST
    if isinstance(value, dt.datetime):
        return value.timestamp()
    return dt.datetime.combine(value, dt.time(), dt.timezone.utc).timestamp()


def _moment(r: dict, field: str, zone) -> object:
    """A record's date or moment as the order reads it: an all-day event's (`all_day`, kept at midnight UTC)
    is its date, at that date's start in `zone`, never the UTC instant (DR-119, DR-127)."""
    value = r.get(field)
    if zone is not None and r.get("all_day") and isinstance(value, dt.datetime):
        return dt.datetime.combine(value.astimezone(dt.timezone.utc).date(), dt.time(), zone)
    return value


def in_order(rows: list[dict], *, when: str, ident, end: str | None = None, newest_first: bool = False,
             first=None, key: bytes | None = None, zone=None) -> list[dict]:
    """The one order every listing of records follows, at every level (DR-103, DR-115): by the
    record's date (`when`; none: last), then its end where it has one (`end`), then a keyed hash
    (HMAC-SHA-256, under a key made at each start of the gateway) of the record's own stable id
    (`ident(row)`). Never a word anyone wrote (a subject, a summary, a place, a name, a Message-ID or
    a UID as text): records that differ only in what a sender wrote never move another record, so
    no page, page boundary, record number or ticket tells a reader how another record's hidden words
    compare with words a stranger chose. `first` (optional) ranks a record before its date (an
    errand's state). With `zone`, an all-day event sorts at its date's start there: before that day's
    timed events and after the day before's (DR-127)."""
    key = key or _ORDER_KEY
    sign = -1 if newest_first else 1

    def at(r: dict, field: str | None) -> float:
        value = _stamp(_moment(r, field, zone)) if field else 0.0
        return value if value == _LAST else sign * value

    def tie(r: dict) -> str:
        return hmac.new(key, str(ident(r)).encode("utf-8"), hashlib.sha256).hexdigest()
    return sorted(rows, key=lambda r: (first(r) if first else 0, at(r, when), at(r, end), tie(r)))


def in_mail_order(rows: list[dict], key: bytes | None = None) -> list[dict]:
    """Newest first; messages sent at the same moment by a keyed hash of each row's own header block
    (its SHA-256), never by its key: a Message-ID, or whether another message under it is held,
    never decides where a record falls on a page, in a ticket or between pages (DR-103; `in_order`)."""
    return in_order(rows, when="sent_at", ident=lambda r: r.get("sha256") or "", newest_first=True, key=key)


def mail(conn, period: Period, zone, order_key: bytes | None = None) -> list[dict]:
    """Messages sent in the period, newest first (`in_mail_order`), each with its thread's size in the
    store and "replied" as the importer worked them out (for `full`), and the server's \\Answered flag
    alone (`answered_flag`, for below full: `at_level`)."""
    start, end = period.bounds(zone)
    return in_mail_order(_rows(conn, """
        select m.message_key, m.direction, m.folder, m.from_address, m.from_name, m.to_addresses, m.cc_addresses,
               m.subject, m.sent_at, m.answered, m.answered_flag, m.thread_key, m.list_mail, m.sha256,
               (select count(*) from silver.mail t where t.thread_key = m.thread_key) as thread_size
          from silver.mail m
         where m.sent_at >= %s and m.sent_at < %s""", (start, end)), order_key)


# What a message is below full (DR-104, the user's decision of 2026-11-18): its own fields and the
# server's \Answered flag, nothing a thread or a header a sender writes (Message-ID, References,
# In-Reply-To) decides: no key, no thread, no thread size, and "replied" is the flag alone. (The
# order, newest first with a keyed tie-break, is made before: `in_mail_order`, DR-103.)
MAIL_BELOW_FULL = ("direction", "folder", "from_address", "from_name", "to_addresses",
                   "cc_addresses", "subject", "sent_at", "list_mail", "account")


def at_level(domain: str, level: str, rows: list[dict]) -> list[dict]:
    """The records as a level reads them. Below full a message carries only `MAIL_BELOW_FULL`, and
    its `answered` is the server's flag (`answered_flag`; none known: not answered): the summary's
    counts and the basics lines are laid from these alone, so no thread or header-derived reply can
    reach them however a layout is written (DR-104). At full, and for the other domains, the rows as
    read."""
    if domain != "mail" or level == "full":
        return rows
    return [{**{k: r[k] for k in MAIL_BELOW_FULL if k in r}, "answered": bool(r.get("answered_flag"))}
            for r in rows]


def calendar(conn, period: Period, zone, order_key: bytes | None = None) -> list[dict]:
    """Every occurrence that overlaps the period (a cancelled one has none): by start, then end, then
    a keyed hash of the occurrence's own id (its calendar, its VEVENT's hash, RECURRENCE-ID and start),
    never by its summary or any other word (`in_order`, DR-115)."""
    start, end = period.bounds(zone)
    events = _rows(conn, "select calendar, uid, recurrence_id, summary, location, description, organizer, "
                         "attendees, starts_at, ends_at, all_day, rrule, status, start_tzid, exdates, sha256 "
                         "from bronze.calendar_events")
    for e in events:
        e["exdates"] = list(e["exdates"] or [])
    warnings: list[str] = []
    out, ids = [], {}
    for e, begins, ends, all_day in calendar_pipeline.event_occurrences(events, start, end, warnings, zone):
        out.append({"calendar": e["calendar"], "summary": e["summary"], "location": e["location"], "description": e["description"],
                    "organizer": e["organizer"], "attendees": list(e["attendees"] or []), "start": begins,
                    "end": ends, "all_day": all_day, "moved": bool(e["recurrence_id"]),
                    "recurring": bool(e["rrule"]), "key": f"{e['calendar']}/{e['uid']}/{begins.isoformat()}"})
        # the VEVENT's own bytes (their hash: one row per distinct VEVENT, DR-116), then the occurrence
        ids[id(out[-1])] = f"{e['calendar']}\0{e.get('sha256') or e['uid']}\0{e['recurrence_id']}\0{begins.isoformat()}"
    return in_order(out, when="start", end="end", ident=lambda r: ids[id(r)], key=order_key, zone=zone)


def in_day_order(rows: list[dict], zone) -> list[dict]:
    """Calendar records as a page lists them (`gateway.layouts`): the order they came in (`calendar`'s, by
    `in_order`), with each all-day event at its date's start in `zone` (DR-127). Stable: rows `calendar`
    ordered with the same zone keep their order exactly."""
    return sorted(rows, key=lambda r: (_stamp(_moment(r, "start", zone)), _stamp(_moment(r, "end", zone))))


_STATES = {"open": 0, "done": 1}


def errands(conn, period: Period | None, order_key: bytes | None = None) -> list[dict]:
    """Errands due in the period (every errand when no period is given): open ones first by due
    date (undated last), then done, then dropped; errands due the same day by a keyed hash of their
    own id, never by their words (`in_order`, DR-115)."""
    where, params = ("where due_on between %s and %s", (period.first, period.last)) if period else ("", ())
    return in_order(_rows(conn, f"""
        select errand_id, title, notes, due_on, state, done_at
          from errands.errands {where}""", params),
        when="due_on", ident=lambda r: r["errand_id"], first=lambda r: _STATES.get(r["state"], 2), key=order_key)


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
    the first five people of an event, never people the line does not show (PDA-27), never an
    invite's people (DR-75: counted, never placed), and never by a record's words: below full free
    text is never read against the store, so it names no one (DR-96), and an errand, whose words
    are all it has, matches no one."""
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
                               else [])]
        if domain == "calendar":
            return [r for r in records if directory.own_event(r)
                    and key in list(dict.fromkeys(others([r["organizer"], *r["attendees"]])))[:5]]
        return []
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
