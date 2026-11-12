"""Reading an ICS file (RFC 5545) into `bronze.calendar_events` rows. Standard library only.

Content lines are unfolded first (a line break followed by a space or tab continues the line,
so a folded address is whole again). Each VEVENT becomes one row; a VALARM inside it is skipped.
Times are made explicit: a time ending in `Z` is UTC; one with a TZID is read in that IANA zone
(`start_tzid` keeps it, so recurrences are worked out on that zone's wall clock across daylight
saving changes); a time with neither ("floating") is read in the configured zone, which
`start_tzid` then names; an all-day date is midnight UTC of that date, with no zone. A TZID that
is not an IANA name (some calendar programs write their own) is read in the configured zone and
counted as a warning. Control characters (NUL included, which Postgres refuses in text) are
taken out of every line as it is read; tabs and escaped line breaks stay. A time outside the
years 1900 to 2200, an event or duration longer than ten years, an unreadable SEQUENCE, or a
recurrence rule whose values are out of bounds (`recur.check_rule`) skips the event, and the
run says so: no one event can stall or break a run. `recurrence_id` and `exdates` are kept in UTC (a date as YYYYMMDD), so an
overridden or excluded occurrence matches its occurrence whatever zone it was written in.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sources.calendar_ics import recur

UTC = dt.timezone.utc
COLUMNS = ("calendar", "uid", "recurrence_id", "summary", "location", "description", "organizer", "attendees",
           "starts_at", "ends_at", "all_day", "rrule", "status", "sequence", "start_tzid", "exdates", "sha256",
           "loaded_at")
_DATE = re.compile(r"^(\d{4})(\d\d)(\d\d)$")
_DATETIME = re.compile(r"^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)(Z?)$")
_DURATION = re.compile(r"^([+-])?P(?:(\d{1,7})W)?(?:(\d{1,7})D)?(?:T(?:(\d{1,9})H)?(?:(\d{1,9})M)?(?:(\d{1,10})S)?)?$")
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")  # every control character but the tab
MAX_LENGTH = dt.timedelta(days=3660)                 # an event (or a duration) longer than this is not read


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # counts and reasons, never an event's words


def logical_lines(data: bytes) -> list[tuple[str, bytes]]:
    """(unfolded line, its physical bytes) for every content line."""
    out: list[tuple[str, bytes]] = []
    for physical in data.splitlines(keepends=True):
        text = _CONTROL.sub("", physical.rstrip(b"\r\n").decode("utf-8", "replace"))
        if physical[:1] in (b" ", b"\t") and out:
            prev, raw = out[-1]
            out[-1] = (prev + text[1:], raw + physical)
        elif text.strip():
            out.append((text, physical))
        elif out:
            out[-1] = (out[-1][0], out[-1][1] + physical)
    return out


def split_line(line: str) -> tuple[str, dict[str, str], str]:
    """NAME;PARAM=value;PARAM="quoted":value -> (NAME, {PARAM: value}, value)."""
    i, quoted = 0, False
    while i < len(line):
        ch = line[i]
        if ch == '"':
            quoted = not quoted
        elif ch == ":" and not quoted:
            break
        i += 1
    head, value = line[:i], line[i + 1:]
    parts, buf, quoted = [], "", False
    for ch in head:
        if ch == '"':
            quoted = not quoted
        if ch == ";" and not quoted:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    parts.append(buf)
    params = {}
    for p in parts[1:]:
        k, _, v = p.partition("=")
        params[k.upper()] = v.strip('"')
    return parts[0].upper(), params, value


def unescape(text: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text)


class _Zones:
    def __init__(self, default: str):
        self.default = default
        self.unknown: set[str] = set()

    def get(self, tzid: str | None) -> tuple[dt.tzinfo, str]:
        if tzid is None:
            return ZoneInfo(self.default), self.default
        name = tzid.lstrip("/")
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError):
            self.unknown.add(tzid)
            return ZoneInfo(self.default), self.default


def parse_time(value: str, params: dict, zones: _Zones) -> tuple[dt.datetime | dt.date, str | None]:
    """A DATE or DATE-TIME value: (a date, None) or (an aware datetime, the zone it was written in or None for UTC)."""
    value = value.strip()
    m = _DATE.match(value)
    if m and params.get("VALUE", "").upper() != "DATE-TIME":
        if not recur.YEARS[0] <= int(m[1]) <= recur.YEARS[1]:
            raise ValueError("a date outside the years read")
        return dt.date(int(m[1]), int(m[2]), int(m[3])), None
    m = _DATETIME.match(value)
    if not m:
        raise ValueError("not a date or time")
    if not recur.YEARS[0] <= int(m[1]) <= recur.YEARS[1]:
        raise ValueError("a time outside the years read")
    naive = dt.datetime(*(int(m[i]) for i in range(1, 7)))
    if m[7] == "Z":
        return naive.replace(tzinfo=UTC), None
    zone, name = zones.get(params.get("TZID"))
    return naive.replace(tzinfo=zone), name


def utc_of(value: dt.datetime | dt.date) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC)
    return dt.datetime.combine(value, dt.time(), UTC)


def key_of(value: dt.datetime | dt.date) -> str:
    """An occurrence's key: its UTC time as YYYYMMDDTHHMMSSZ, or its date as YYYYMMDD."""
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return value.strftime("%Y%m%d")


def duration(value: str) -> dt.timedelta:
    m = _DURATION.match(value.strip())
    if not m or not any(m.groups()[1:]):
        raise ValueError("not a duration")
    sign, w, d, h, mi, s = m.groups()
    seconds = (((int(w or 0) * 7 + int(d or 0)) * 24 + int(h or 0)) * 60 + int(mi or 0)) * 60 + int(s or 0)
    if seconds > MAX_LENGTH.total_seconds():
        raise ValueError("a duration longer than the longest event read")
    total = dt.timedelta(seconds=seconds)
    return -total if sign == "-" else total


def _address(value: str) -> str:
    value = value.strip()
    return value[7:] if value.lower().startswith("mailto:") else value


def parse(data: bytes, calendar: str, timezone: str, loaded_at: dt.datetime) -> Parsed:
    """Every VEVENT of an ICS file as a bronze row (duplicates of one UID and occurrence: the
    highest SEQUENCE, then the last, is kept)."""
    out, zones = Parsed(), _Zones(timezone)
    found: dict[tuple[str, str], dict] = {}
    event: list[tuple[str, bytes]] | None = None
    depth = 0
    for text, raw in logical_lines(data):
        name, _, value = split_line(text)
        if name == "BEGIN" and value.upper() == "VEVENT" and event is None:
            event, depth = [(text, raw)], 0
        elif event is not None:
            event.append((text, raw))
            if name == "BEGIN":
                depth += 1
            elif name == "END" and depth:
                depth -= 1
            elif name == "END" and value.upper() == "VEVENT":
                row = _event(event, calendar, zones, loaded_at, out.warnings)
                if row is not None:
                    key = (row["uid"], row["recurrence_id"])
                    if key in found:
                        out.warnings.append("an event appears twice: the higher SEQUENCE is kept")
                    if key not in found or row["sequence"] >= found[key]["sequence"]:
                        found[key] = row
                event = None
    if event is not None:
        out.warnings.append("the file ends inside an event: that event is skipped")
    for tzid in sorted(zones.unknown):
        out.warnings.append(f"time zone {tzid!r} is not an IANA name: read in {timezone}")
    out.rows = [found[k] for k in sorted(found)]
    return out


def _event(lines: list[tuple[str, bytes]], calendar: str, zones: _Zones, loaded_at, warnings) -> dict | None:
    props: dict[str, list[tuple[dict, str]]] = {}
    depth = 0
    for text, _raw in lines[1:-1]:
        name, params, value = split_line(text)
        if name == "BEGIN":
            depth += 1
        elif name == "END":
            depth -= 1
        elif depth == 0:
            props.setdefault(name, []).append((params, value))

    def one(name):
        return props.get(name, [(None, None)])[0]

    uid = one("UID")[1]
    params, start_text = one("DTSTART")
    if not uid or start_text is None:
        warnings.append("an event without a UID or a start is skipped")
        return None
    try:
        start, start_tz = parse_time(start_text, params, zones)
        all_day = not isinstance(start, dt.datetime)
        end_params, end_text = one("DTEND")
        if end_text is not None:
            end = parse_time(end_text, end_params, zones)[0]
        elif one("DURATION")[1] is not None:
            end = start + duration(one("DURATION")[1])
        else:  # RFC 5545: a date lasts the day; a time, no time at all
            end = start + dt.timedelta(days=1) if all_day else start
        rid = ""
        rid_params, rid_text = one("RECURRENCE-ID")
        if rid_text is not None:
            rid = key_of(parse_time(rid_text, rid_params, zones)[0])
        exdates = []
        for ex_params, ex_text in props.get("EXDATE", []):
            for part in ex_text.split(","):
                if part.strip():
                    exdates.append(utc_of(parse_time(part, ex_params, zones)[0]))
        seq_text = (one("SEQUENCE")[1] or "0").strip() or "0"
        if not (seq_text.isascii() and seq_text.isdigit() and len(seq_text) <= 9):
            raise ValueError("not a sequence number")
        sequence = int(seq_text)
        if abs(utc_of(end) - utc_of(start)) > MAX_LENGTH:
            raise ValueError("an event longer than the longest read")
    except (ValueError, OverflowError):
        warnings.append("an event with a time, duration or sequence that cannot be read is skipped")
        return None
    rrule = (one("RRULE")[1] or "").strip() or None
    if rrule is not None:
        try:
            recur.check_rule(rrule)
        except recur.BadRule:
            warnings.append("an event whose recurrence rule is out of bounds is skipped")
            return None
    text = {k: unescape(one(k)[1]) if one(k)[1] is not None else None for k in ("SUMMARY", "LOCATION", "DESCRIPTION")}
    status = (one("STATUS")[1] or "").strip().upper() or None
    organizer = one("ORGANIZER")[1]
    raw = b"".join(r for _t, r in lines)
    return {
        "calendar": calendar, "uid": uid.strip(), "recurrence_id": rid,
        "summary": text["SUMMARY"], "location": text["LOCATION"], "description": text["DESCRIPTION"],
        "organizer": _address(organizer) if organizer else None,
        "attendees": [_address(v) for _p, v in props.get("ATTENDEE", [])],
        "starts_at": utc_of(start), "ends_at": utc_of(end), "all_day": all_day,
        "rrule": rrule, "status": status, "sequence": sequence,
        "start_tzid": None if all_day else start_tz, "exdates": sorted(set(exdates)),
        "sha256": hashlib.sha256(raw).hexdigest(), "loaded_at": loaded_at,
    }
