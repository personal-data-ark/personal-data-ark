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
import http.client
import ipaddress
import socket
import ssl
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

from sources.calendar_ics import ics, recur
from sources.config import CalendarSource, SourceError

UTC = dt.timezone.utc
MAX_BYTES = 20_000_000
TIMEOUT = 30            # seconds for each connect and read
DEADLINE = 120          # seconds for the whole download, redirects included
CHUNK = 65_536
DAYS = ("day", "events", "all_day_events", "first_start", "last_end", "busy_minutes")
# Names that reach this machine from a container, whatever they resolve to.
HOST_NAMES = frozenset({"localhost", "host.docker.internal", "gateway.docker.internal", "host-gateway",
                        "kubernetes.docker.internal", "docker.for.win.localhost", "docker.for.mac.localhost"})


def _resolve(host: str, port: int):
    """Every address the host resolves to (tests replace it: `read_source(..., resolver=)`)."""
    return [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def vetted_address(host: str | None, port: int, resolver=_resolve) -> str:
    """The one address to connect to, after checking every address the name gives: a private,
    loopback, link-local, shared (CGNAT) or otherwise non-public address is refused, so a
    calendar address (or a redirect) cannot point the sources at this machine or its network."""
    name = (host or "").strip("[]").lower().rstrip(".")
    if not name or name in HOST_NAMES or name.endswith((".localhost", ".internal")):
        raise SourceError("calendar: refused an address on this machine or its own network")
    try:
        addresses = resolver(name, port)
    except (OSError, UnicodeError):
        raise SourceError("calendar: the address's host name did not resolve") from None
    if not addresses:
        raise SourceError("calendar: the address's host name did not resolve")
    for text in addresses:
        try:
            ip = ipaddress.ip_address(str(text).split("%", 1)[0])
        except ValueError:
            raise SourceError("calendar: the address's host resolved to something that is not an address") from None
        mapped = getattr(ip, "ipv4_mapped", None)
        if not (mapped or ip).is_global:
            raise SourceError("calendar: refused an address that resolves to a private, local or shared network")
    return str(addresses[0]).split("%", 1)[0]


def _connection_class(resolver):
    class _VettedHTTPS(http.client.HTTPSConnection):
        """https to the vetted address, the certificate checked against the host's name."""

        def connect(self):
            address = vetted_address(self.host, self.port, resolver)
            sock = socket.create_connection((address, self.port), self.timeout)
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)

    return _VettedHTTPS


class _VettedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, resolver):
        super().__init__(context=ssl.create_default_context())
        self._class = _connection_class(resolver)

    def https_open(self, req):
        return self.do_open(self._class, req, context=self._context)


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise SourceError("calendar: refused a redirect away from https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_url(url: str) -> None:
    """An https address with a host and no space or control character; the words never repeat it."""
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise SourceError("the address holds a space or a control character")
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise SourceError("the address cannot be read as an address") from None
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise SourceError("an address is read over https only, and must name a host")
    if port is not None and not 1 <= port <= 65535:
        raise SourceError("the address's port is not a port")


def build_opener(resolver=_resolve):
    """https only, every connection's address vetted, no proxy from the environment."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _VettedHTTPSHandler(resolver), _HttpsOnly())


def read_source(source: CalendarSource, *, resolver=_resolve, opener=None, clock=time.monotonic) -> bytes:
    """The calendar's bytes: its file, or its address over https (the certificate checked, every
    address vetted, at most MAX_BYTES within DEADLINE seconds). Errors name the calendar and the
    kind of failure, never the address, which may carry a private token."""
    if source.file is not None:
        try:
            data = source.file.read_bytes()
        except OSError:
            raise SourceError(f"calendar {source.calendar}: cannot read its file") from None
        if len(data) > MAX_BYTES:
            raise SourceError(f"calendar {source.calendar}: the file is larger than {MAX_BYTES} bytes")
        return data
    try:
        check_url(source.url or "")
    except SourceError as exc:
        raise SourceError(f"calendar {source.calendar}: {exc}") from None
    opener = opener or build_opener(resolver)
    deadline = clock() + DEADLINE
    chunks, size = [], 0
    try:
        with opener.open(urllib.request.Request(source.url, headers={"User-Agent": "personal-data-ark"}),
                         timeout=TIMEOUT) as resp:
            while True:
                if clock() > deadline:
                    raise SourceError(f"calendar {source.calendar}: the download took longer than {DEADLINE} seconds")
                chunk = resp.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise SourceError(f"calendar {source.calendar}: the address gave more than {MAX_BYTES} bytes")
                chunks.append(chunk)
    except SourceError as exc:
        raise SourceError(str(exc) if str(exc).startswith(f"calendar {source.calendar}:")
                          else f"calendar {source.calendar}: {str(exc).removeprefix('calendar: ')}") from None
    except Exception as exc:  # noqa: BLE001 - the address may hold a private token: never repeat it
        raise SourceError(f"calendar {source.calendar}: could not read its address ({type(exc).__name__})") from None
    return b"".join(chunks)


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

def _event_occurrences(e: dict, overrides: dict, window_end: dt.datetime, window_start, warnings: list[str]):
    if e["recurrence_id"]:  # a moved or cancelled occurrence stands for itself
        return [] if e["status"] == "CANCELLED" else [(e["starts_at"], e["ends_at"], e["all_day"])]
    if e["status"] == "CANCELLED":
        return []
    zone = ZoneInfo(e["start_tzid"]) if e["start_tzid"] else UTC
    start = e["starts_at"].astimezone(UTC).date() if e["all_day"] else e["starts_at"].astimezone(zone)
    length = (e["ends_at"] or e["starts_at"]) - e["starts_at"]
    try:
        starts = recur.occurrences(start, e["rrule"], zone, window_end, window_start)
    except recur.Unsupported:
        warnings.append("an event's recurrence rule is not served: it counts once, at its start")
        starts = [start]
    skip = overrides.get((e["calendar"], e["uid"]), set()) | {ics.key_of(x) for x in e["exdates"]}
    skip_utc = set(e["exdates"])
    out = []
    for s in starts:
        begins = ics.utc_of(s)
        if ics.key_of(s) in skip or begins in skip_utc:
            continue
        out.append((begins, begins + length, e["all_day"]))
    return out


def occurrences(events: list[dict], window_end: dt.datetime, warnings: list[str],
                window_start: dt.datetime | None = None, failed: set[str] | None = None):
    """(start UTC, end UTC, all_day) of every occurrence starting before `window_end`. An event
    whose occurrences cannot be worked out, for whatever reason, is left out, and its calendar's
    name added to `failed`: one bad event never stops the others' days."""
    overrides: dict[tuple[str, str], set[str]] = {}
    for e in events:
        if e["recurrence_id"]:
            overrides.setdefault((e["calendar"], e["uid"]), set()).add(e["recurrence_id"])
    out = []
    for e in events:
        try:
            out += _event_occurrences(e, overrides, window_end, window_start, warnings)
        except Exception as exc:  # noqa: BLE001 - counted by kind and calendar, never by its words
            warnings.append(f"an event's days could not be worked out ({type(exc).__name__}): left out")
            if failed is not None:
                failed.add(e["calendar"])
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
            d0 = start.astimezone(UTC).date()  # an all-day event's dates are midnight UTC (bronze's rule)
            d1 = max(end.astimezone(UTC).date(), d0 + dt.timedelta(days=1)) if end else d0 + dt.timedelta(days=1)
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


def rebuild_days(conn, timezone: str, reference: dt.date, days_back: int, days_ahead: int) -> dict:
    """Replace gold.calendar_days from bronze, inside the caller's transaction. `failed` lists
    the calendars with an event whose days could not be worked out (the rest are in)."""
    zone = ZoneInfo(timezone)
    first, last = reference - dt.timedelta(days=days_back), reference + dt.timedelta(days=days_ahead)
    window_start = dt.datetime.combine(first, dt.time(), zone).astimezone(UTC)
    window_end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(), zone).astimezone(UTC)
    cur = conn.cursor()
    cur.execute("select calendar, uid, recurrence_id, starts_at, ends_at, all_day, rrule, status, start_tzid, "
                "exdates from bronze.calendar_events order by calendar, uid, recurrence_id")
    names = [d.name for d in cur.description]
    events = [dict(zip(names, rec)) for rec in cur.fetchall()]
    for e in events:
        e["exdates"] = list(e["exdates"] or [])
    warnings: list[str] = []
    failed: set[str] = set()
    rows = day_rows(occurrences(events, window_end, warnings, window_start, failed), zone, first, last)
    cur.execute("truncate gold.calendar_days")
    if rows:
        cur.executemany(f"insert into gold.calendar_days ({', '.join(DAYS)}) values ({', '.join('%s' for _ in DAYS)})",
                        [[r[c] for c in DAYS] for r in rows])
    return {"gold.calendar_days": len(rows), "window": (first.isoformat(), last.isoformat()),
            "warnings": sorted(set(warnings)), "failed": sorted(failed)}
