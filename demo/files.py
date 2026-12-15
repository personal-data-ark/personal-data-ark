"""Writing the made-up life to files, the same bytes every time.

    <out>/mail/INBOX/{cur,new,tmp}/   the mailbox, as two Maildir folders of RFC 5322 messages
    <out>/mail/Sent/{cur,new,tmp}/    (CRLF line ends). File names are `<unix time>.M<nnnn>.demo!2,<flags>`:
                                      `!` stands for Maildir's `:`, which Windows file names cannot
                                      hold (Python's mailbox.Maildir reads it with colon='!').
    <out>/calendar.ics                the calendar (RFC 5545: times in UTC, a repeating event's on the
                                      life's own zone, TZID Etc/GMT+7, so its weekday holds)
    <out>/people.json                 the person and every contact: names, addresses, phones
    <out>/errands.json                the errands
    <out>/store_demo.sql              the rows for the demo database: bronze and errands
    <out>/manifest.json               the generator's mark (its schema id), seed, anchor, counts,
                                      the planted cases, every folder and every file's SHA-256

The demo's own path for mail and the calendar is the files (later stages read them through a
fake IMAP server and the calendar source). store_demo.sql is stage B's direct load of the same
data, until those sources exist. For the mailbox, a message's UID is its 1-based place among its
folder's file names in sorted order, UIDVALIDITY is 1, and INTERNALDATE is its Date header: a
fake IMAP server that serves these files should follow that, so its rows match these.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import format_datetime, formataddr
from pathlib import Path

from demo.life import PLANTED, TZ, TZ_NAME, Errand, Event, Life, Message, Person

GENERATOR_VERSION = 2  # 2: bronze's sha256 is of the header block (stage C)
# The manifest's `schema`: what marks a folder as one this generator wrote (see write()).
MANIFEST_SCHEMA = "personal-data-ark/made-up-life/manifest/1"
# The comment the store's init script puts on the demo database, and nowhere else. The SQL loads
# only into a database that carries it (see sql_bytes()).
DEMO_DATABASE_MARK = "personal-data-ark: the made-up life's database"
DATABASE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
RESERVED_DATABASES = frozenset({"postgres", "template0", "template1"})
UIDVALIDITY = 1
FLAGS = {"S": "\\Seen", "R": "\\Answered"}
UTC = dt.timezone.utc


def message_bytes(m: Message) -> bytes:
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = formataddr((m.sender.name, m.sender.email))
    msg["To"] = ", ".join(formataddr((p.name, p.email)) for p in m.to)
    if m.cc:
        msg["Cc"] = ", ".join(formataddr((p.name, p.email)) for p in m.cc)
    msg["Subject"] = m.subject
    msg["Date"] = format_datetime(m.sent)
    msg["Message-ID"] = m.message_id
    if m.in_reply_to:
        msg["In-Reply-To"] = m.in_reply_to
        msg["References"] = " ".join(m.references)
    msg.set_content(m.body)
    return msg.as_bytes()


def maildir_name(m: Message) -> str:
    flags = "".join(sorted(f for f, on in (("R", m.answered), ("S", m.seen)) if on))
    return f"{int(m.sent.timestamp())}.M{m.n:04d}.demo!2,{flags}"


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> bytes:
    """An ICS content line, folded at 75 octets (RFC 5545 3.1), never inside a character."""
    out, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(chunk) + len(b) > (75 if not out else 74):
            out.append(chunk)
            chunk = b""
        chunk += b
    out.append(chunk)
    return b"\r\n ".join(out) + b"\r\n"


def _ics_time(value: dt.datetime | dt.date) -> str:
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return value.strftime("%Y%m%d")


def _zoned(e: Event) -> bool:
    """A repeating timed event is written on the life's own zone: its rule's weekdays are wall-clock
    weekdays there (written in UTC, an evening event's BYDAY would fall on the next UTC day)."""
    return bool(e.rrule) and isinstance(e.start, dt.datetime)


def event_lines(e: Event, stamp: str) -> list[str]:
    date = ";VALUE=DATE" if not isinstance(e.start, dt.datetime) else ""
    lines = ["BEGIN:VEVENT", f"UID:{e.uid}", f"DTSTAMP:{stamp}"]
    if e.recurrence_id is not None:
        rid_date = ";VALUE=DATE" if not isinstance(e.recurrence_id, dt.datetime) else ""
        lines.append(f"RECURRENCE-ID{rid_date}:{_ics_time(e.recurrence_id)}")
    if _zoned(e):
        local = "%Y%m%dT%H%M%S"
        lines += [f"DTSTART;TZID={TZ_NAME}:{e.start.astimezone(TZ).strftime(local)}",
                  f"DTEND;TZID={TZ_NAME}:{e.end.astimezone(TZ).strftime(local)}"]
    else:
        lines += [f"DTSTART{date}:{_ics_time(e.start)}", f"DTEND{date}:{_ics_time(e.end)}"]
    lines += [f"SUMMARY:{_esc(e.summary)}"]
    if e.location:
        lines.append(f"LOCATION:{_esc(e.location)}")
    if e.description:
        lines.append(f"DESCRIPTION:{_esc(e.description)}")
    if e.organizer:
        lines.append(f"ORGANIZER;CN={e.organizer.name}:mailto:{e.organizer.email}")
    for a in e.attendees:
        lines.append(f"ATTENDEE;CN={a.name}:mailto:{a.email}")
    if e.rrule:
        if any(c in e.rrule for c in "\r\n:") or not e.rrule.isascii():
            raise ValueError("a repeat rule is one line of RFC 5545 parts")     # never a line of its own
        lines.append(f"RRULE:{e.rrule}")
    lines += [f"STATUS:{e.status}", f"SEQUENCE:{e.sequence}", "END:VEVENT"]
    return lines


def calendar_bytes(life: Life) -> tuple[bytes, list[bytes]]:
    """The ICS file, and each event's own bytes (for its row's checksum)."""
    stamp = dt.datetime.combine(life.anchor, dt.time(), UTC).strftime("%Y%m%dT%H%M%SZ")
    offset = TZ.utcoffset(None)
    sign, minutes = ("-" if offset < dt.timedelta() else "+"), abs(int(offset.total_seconds())) // 60
    tzoffset = f"{sign}{minutes // 60:02d}{minutes % 60:02d}"
    head = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Personal Data Ark//made-up life//EN",
            "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{life.account}",
            "BEGIN:VTIMEZONE", f"TZID:{TZ_NAME}", "BEGIN:STANDARD", "DTSTART:19700101T000000",
            f"TZOFFSETFROM:{tzoffset}", f"TZOFFSETTO:{tzoffset}", "END:STANDARD", "END:VTIMEZONE"]
    events = [b"".join(_fold(x) for x in event_lines(e, stamp)) for e in life.events]
    data = b"".join(_fold(x) for x in head) + b"".join(events) + _fold("END:VCALENDAR")
    return data, events


def _person(p: Person) -> dict:
    return {"key": p.key, "name": p.name, "email": p.email, "relation": p.relation, "org": p.org,
            "phone": p.phone, "address": p.address}


def _errand(e: Errand) -> dict:
    return {"title": e.title, "notes": e.notes, "due_on": e.due_on and e.due_on.isoformat(), "state": e.state,
            "done_at": e.done_at and e.done_at.isoformat(), "created_at": e.created_at.isoformat()}


def _json(value) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii")


# --- the rows -----------------------------------------------------------------

def header_block(data: bytes) -> bytes:
    """A message's header block, up to and including the blank line: what IMAP's BODY[HEADER]
    gives (bronze's sha256 is of these bytes)."""
    end = data.find(b"\r\n\r\n")
    return data[:end + 4] if end >= 0 else data


BODY_MAX = 4_000                                     # sources.mail_imap.bronze.BODY_MAX (DR-390)
_BODY_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_BLANK_LINES = re.compile(r"\n{3,}")


def body(msg) -> str:
    """A made-up message's body as the mail source keeps it (sources.mail_imap.bronze.body_text, DR-390): its
    text/plain part decoded, line feeds, no control character but the tab and line feed, at most two blank
    lines in a row, trimmed, its first `BODY_MAX` characters cut at a word's end. The rule is written again
    here, not imported: the demo's container mounts this folder alone (a test holds the two to the same
    bodies)."""
    part = msg.get_body(preferencelist=("plain",))
    text = part.get_content() if part is not None else ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _BLANK_LINES.sub("\n\n", _BODY_CONTROL.sub("", text)).strip()
    if len(text) > BODY_MAX:                      # cut at a word's end, a split word dropped whole
        cut = text[:BODY_MAX]
        if not text[BODY_MAX].isspace() and not cut[-1].isspace():
            cut = cut[:len(cut) - len(cut.split()[-1])]
        text = cut
    return text.rstrip()


def mail_rows(life: Life, files: dict[str, bytes], loaded_at: dt.datetime) -> list[dict]:
    """bronze.mail_messages, read back from the message files as a mail source would."""
    rows = []
    parser = BytesParser(policy=policy.default)
    for folder in ("INBOX", "Sent"):
        names = sorted(n for n in files if n.startswith(f"mail/{folder}/cur/"))
        for uid, name in enumerate(names, start=1):
            data = files[name]
            msg = parser.parsebytes(data)
            flags = name.rsplit("!2,", 1)[1]
            rows.append({
                "account": life.account, "folder": folder, "uidvalidity": UIDVALIDITY, "uid": uid,
                "message_id": msg["Message-ID"], "in_reply_to": msg["In-Reply-To"], "refs": msg["References"],
                "header_from": str(msg["From"]), "header_to": str(msg["To"]),
                "header_cc": None if msg["Cc"] is None else str(msg["Cc"]),
                "header_date": msg["Date"], "subject": str(msg["Subject"]),
                "received_at": msg["Date"].datetime.astimezone(UTC),
                "flags": [FLAGS[f] for f in flags], "size_bytes": len(data),
                "sha256": hashlib.sha256(header_block(data)).hexdigest(), "loaded_at": loaded_at,
                # no made-up message carries a list header (sources' is_list agrees: test_patterns);
                # the demo's container mounts this folder alone, so the rule is not imported here
                "list_mail": False,
                "body": body(msg),
            })
    return rows


def _utc_day(value: dt.datetime | dt.date) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value.astimezone(UTC)
    return dt.datetime.combine(value, dt.time(), UTC)


def event_rows(life: Life, event_bytes: list[bytes], loaded_at: dt.datetime) -> list[dict]:
    return [{
        "calendar": life.account, "uid": e.uid,
        "recurrence_id": _ics_time(e.recurrence_id) if e.recurrence_id else "",
        "summary": e.summary, "location": e.location, "description": e.description,
        "organizer": e.organizer.email if e.organizer else None, "attendees": [a.email for a in e.attendees],
        "starts_at": _utc_day(e.start), "ends_at": _utc_day(e.end), "all_day": not isinstance(e.start, dt.datetime),
        "rrule": e.rrule, "status": e.status, "sequence": e.sequence, "start_tzid": TZ_NAME if _zoned(e) else None,
        "sha256": hashlib.sha256(raw).hexdigest(), "loaded_at": loaded_at,
    } for e, raw in zip(life.events, event_bytes)]


def errand_rows(life: Life) -> list[dict]:
    return [{"title": e.title, "notes": e.notes, "due_on": e.due_on, "state": e.state, "done_at": e.done_at,
             "source": "demo", "created_at": e.created_at, "updated_at": e.done_at or e.created_at}
            for e in life.errands]


def _literal(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dt.datetime):
        return f"'{value.isoformat()}'"
    if isinstance(value, dt.date):
        return f"'{value.isoformat()}'"
    if isinstance(value, list):
        return "'{}'::text[]" if not value else "array[" + ", ".join(_literal(v) for v in value) + "]::text[]"
    return "'" + str(value).replace("'", "''") + "'"


def _inserts(table: str, rows: list[dict]) -> list[str]:
    out = []
    for row in rows:
        cols = ", ".join(row)
        out.append(f"insert into {table} ({cols}) values ({', '.join(_literal(v) for v in row.values())});")
    return out


class DatabaseRefused(ValueError):
    """A demo or user database name the made-up life will not be written for."""


def check_databases(database: str, user_database: str) -> None:
    """The demo database and the user's own: plain identifiers, not Postgres's own, and different."""
    for what, name in (("demo database", database), ("user's database", user_database)):
        if not isinstance(name, str) or not DATABASE_NAME.match(name):
            raise DatabaseRefused(f"the {what} {name!r} is not a plain lower-case identifier")
        if name in RESERVED_DATABASES:
            raise DatabaseRefused(f"the {what} {name!r} is one of Postgres's own databases")
    if database == user_database:
        raise DatabaseRefused(f"the demo database must not be the user's own database ({user_database!r}): "
                              "the made-up life replaces every row it loads into")


def sql_bytes(database: str, user_database: str, mail: list[dict], events: list[dict],
              errands: list[dict]) -> bytes:
    """Plain SQL that psql and psycopg both run: it refuses any database but the demo's (by its
    name, never the user's own name, and only with the demo database's mark), then replaces the
    demo's rows in one transaction."""
    check_databases(database, user_database)
    mark = DEMO_DATABASE_MARK.replace("'", "''")
    lines = [
        "-- The made-up life's rows for the demo database. Written by `python -m demo generate`; do not edit.",
        "begin;",
        "do $$ begin",
        f"    if current_database() <> '{database}' or current_database() = '{user_database}' then",
        f"        raise exception 'the made-up life loads only into {database}, never into {user_database}; "
        "this is %', current_database();",
        "    end if;",
        "    if coalesce(shobj_description((select oid from pg_database where datname = current_database()),",
        f"                                  'pg_database'), '') <> '{mark}' then",
        "        raise exception 'the made-up life loads only into a database the store made for it; "
        "% does not carry its mark', current_database();",
        "    end if;",
        "end $$;",
        "truncate bronze.mail_messages, bronze.calendar_events, silver.mail, gold.mail_messages,",
        "         gold.calendar_occurrences, gold.calendar_window, gold.people, gold.source_runs,",
        "         errands.errands restart identity;",
        *_inserts("bronze.mail_messages", mail),
        *_inserts("bronze.calendar_events", events),
        *_inserts("errands.errands", errands),
        "commit;",
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


# --- the whole -----------------------------------------------------------------

def _folders(files: dict[str, bytes]) -> list[str]:
    """Every folder the files make, each ending in `/`: `mail/`, `mail/INBOX/`, ..."""
    out = set()
    for name in files:
        parts = name.rstrip("/").split("/")
        stop = len(parts) if name.endswith("/") else len(parts) - 1
        out |= {"/".join(parts[:i]) + "/" for i in range(1, stop + 1)}
    return sorted(out)


def render(life: Life, database: str = "store_demo", user_database: str = "store") -> dict[str, bytes]:
    """Every output file, by its path under the output folder. `database` is the demo database
    the SQL loads into; `user_database` the user's own, which the SQL refuses."""
    check_databases(database, user_database)
    files: dict[str, bytes] = {}
    for folder in ("INBOX", "Sent"):
        for sub in ("new", "tmp"):
            files[f"mail/{folder}/{sub}/"] = b""  # an empty folder
    for m in life.messages:
        files[f"mail/{m.folder}/cur/{maildir_name(m)}"] = message_bytes(m)
    ics, event_bytes = calendar_bytes(life)
    files["calendar.ics"] = ics
    files["people.json"] = _json({"me": _person(life.me), "contacts": [_person(p) for p in life.people]})
    files["errands.json"] = _json([_errand(e) for e in life.errands])
    loaded_at = dt.datetime.combine(life.anchor, dt.time(), UTC)
    files["store_demo.sql"] = sql_bytes(database, user_database, mail_rows(life, files, loaded_at),
                                        event_rows(life, event_bytes, loaded_at), errand_rows(life))
    files["manifest.json"] = _json({
        "schema": MANIFEST_SCHEMA, "generator_version": GENERATOR_VERSION, "seed": life.seed,
        "anchor": life.anchor.isoformat(), "account": life.account, "database": database, "uidvalidity": UIDVALIDITY,
        "counts": {"contacts": len(life.people), "messages": len(life.messages),
                   "inbox": sum(m.folder == "INBOX" for m in life.messages),
                   "sent": sum(m.folder == "Sent" for m in life.messages),
                   "events": len(life.events), "errands": len(life.errands)},
        "planted": {key: {"about": about, "files": sorted(f"mail/{m.folder}/cur/{maildir_name(m)}"
                                                          for m in life.messages if m.planted == key)}
                    for key, about in PLANTED.items()},
        "folders": _folders(files),
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())
                   if not name.endswith("/")},
    })
    return files


class FolderRefused(FileExistsError):
    """An output folder write() will not empty: it holds something the generator did not write."""


_BAD_PART = re.compile(r'[\\:*?"<>|\x00]')


def _plain(name, folder: bool) -> bool:
    """A plain relative path as the manifest lists it: no `..`, no drive, no backslash."""
    if not isinstance(name, str) or name.endswith("/") is not folder:
        return False
    parts = name.rstrip("/").split("/")
    return all(p and p not in (".", "..") and not _BAD_PART.search(p) for p in parts)


def _listed(out: Path) -> tuple[set[str], set[str]]:
    """The files and folders a previous run's manifest under `out` lists, once the folder is shown
    to be the generator's own: the manifest carries the generator's schema id, it lists only plain
    relative paths, and the folder holds nothing else (every file unchanged since it was written).
    Otherwise FolderRefused, before anything is removed."""
    manifest = out / "manifest.json"
    refuse = FolderRefused(f"{out} holds something other than a made-up life this generator wrote; "
                           "choose an empty folder (or empty this one yourself)")
    if manifest.is_symlink() or not manifest.is_file():
        raise refuse
    try:
        data = json.loads(manifest.read_bytes().decode("ascii"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise refuse from None
    if not isinstance(data, dict) or data.get("schema") != MANIFEST_SCHEMA:
        raise refuse
    sums, folders = data.get("sha256"), data.get("folders")
    if not isinstance(sums, dict) or not isinstance(folders, list) or "manifest.json" in sums:
        raise refuse
    if not all(_plain(n, False) and isinstance(h, str) for n, h in sums.items()):
        raise refuse
    if not all(_plain(n, True) for n in folders):
        raise refuse
    files, dirs = set(sums), set(folders)
    for root, subdirs, names in os.walk(out, followlinks=False):
        rel = Path(root).relative_to(out).as_posix()
        prefix = "" if rel == "." else rel + "/"
        for d in subdirs:
            if prefix + d + "/" not in dirs or (Path(root) / d).is_symlink():
                raise refuse
        for n in names:
            name, path = prefix + n, Path(root) / n
            if name == "manifest.json":
                continue
            if name not in files or path.is_symlink() or not path.is_file():
                raise refuse
            if hashlib.sha256(path.read_bytes()).hexdigest() != sums[name]:
                raise FolderRefused(f"{out}: {name} was changed after the generator wrote it; "
                                    "move your copy out of the folder, or empty it yourself")
    return files, dirs


def write(files: dict[str, bytes], out: Path) -> None:
    """Write the files under `out`. A folder that is not empty is replaced only when it is a
    previous run's output (see _listed()), and then only the files and folders its manifest
    lists are removed; anything else is refused before a file is touched. The manifest is
    written last, so a run cut short leaves a folder the next run refuses rather than empties."""
    out = Path(out)
    if out.is_symlink() or (out.exists() and not out.is_dir()):
        raise FolderRefused(f"{out} is not a folder")
    if out.exists() and any(out.iterdir()):
        old_files, old_dirs = _listed(out)
        for name in sorted(old_files):
            (out / name).unlink(missing_ok=True)
        (out / "manifest.json").unlink()
        for name in sorted(old_dirs, key=lambda n: n.count("/"), reverse=True):
            path = out / name
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    for name, data in sorted(files.items(), key=lambda kv: (kv[0] == "manifest.json", kv[0])):
        path = out / name
        if name.endswith("/"):
            path.mkdir(parents=True, exist_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
