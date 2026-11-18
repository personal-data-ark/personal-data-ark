"""From bronze's headers to `silver.mail` (one row per message) and `gold.mail_patterns` (one row
per correspondent per week): who wrote, how often, and how many still wait on a reply.

Rules, in one place (the catalog says the same column by column):

- **The message's key** is its Message-ID (the first `<...>` of the header), or, without one, the
  SHA-256 of its header block. The same message in two folders, or two mailboxes, is one row:
  copies under one Message-ID are one message only when their header blocks agree (the same
  SHA-256, or the same From, Date and Subject, DR-101); of those the copy in a sent folder is kept
  (its headers are the user's, DR-86), else the inbox's, then the first by account, folder, UID. A
  copy that disagrees is a message of its own, never merged with nor replacing another (a sender
  can write any Message-ID): the bare id stays with the sent folder's own copy alone, and every
  received part is keyed alike, `<id>#<its header block's SHA-256>` (DR-103). A sent message
  naming such an id is credited to the one part whose subject it quotes and whose References
  are its own before the id, or to none; never by arrival.
- **Direction**: `out` only for a row that is itself the copy in one of the account's sent folders
  (the folders the settings name as sent); `in` otherwise, whatever its From says (a sender can
  write the user's own address there, DR-86).
- **List mail** (`list_mail`): the copy kept came from a mailing list or a bulk sender (bronze's
  `list_mail`: a `List-*` header, `Precedence: list`, `bulk` or `junk`, or a From rewritten "via" a
  list); unknown counts as list mail. It can only make a message less trusted (DR-88).
- **Sender** (`from_address`, `from_name`): the one address of the From bronze kept (bronze keeps
  none for a From with any defect, more than one address, or a second From header), read again
  with the same parser; else unknown (null), and the message is no one's (DR-97).
- **Thread** (DR-98: only what the user's own account proves, never a sender's References or
  Date): a sent message's thread is the first id of its References, else its In-Reply-To, else
  its own key (headers the user's own client wrote). A received message joins a thread only
  through the user's own sent messages: the thread of a sent message that names it in its
  In-Reply-To or References, else that of a sent message it answers (its In-Reply-To, else its
  References, last first); otherwise it is a thread of its own. A sent message names only what
  had arrived when it was sent (DR-101). `in_reply_to` is kept only when it names a message the
  store holds. The thread serves `full` alone: below full nothing shows a thread (DR-104).
- **Answered** (received messages only): the server's \\Answered flag, or a message the user sent
  that names it (In-Reply-To or References), or one the user sent in its thread dated after the
  message arrived (the server's arrival time, never the sender's Date). It serves `full` alone.
- **The server's flag** (`answered_flag`, received messages only): the \\Answered flag the user's
  own mail client sets on the server, on any copy kept as this message. Below full "replied" and
  every "no reply yet" count come from it alone (DR-104, the user's decision of 2026-11-18), and
  so does gold's `awaiting_reply`: no Message-ID, References or In-Reply-To a sender writes moves
  them.
- **Weeks** start on Monday in the configured time zone (`sources.timezone`; the demo's
  `demo.timezone`), counted from each message's `sent_at`, so no clock is read.
- **Correspondents**: for a received message, its sender; for a sent one, each To and Cc
  address that is not the user's own. A message with no address on that side, and a received one
  from one of the user's own addresses, is counted nowhere.
"""

from __future__ import annotations

import datetime as dt
import re
from email.utils import getaddresses, parsedate_to_datetime
from zoneinfo import ZoneInfo

from sources.mail_imap.bronze import read_sender

UTC = dt.timezone.utc
SILVER = ("message_key", "account", "folder", "direction", "from_address", "from_name", "to_addresses",
          "cc_addresses", "subject", "sent_at", "thread_key", "in_reply_to", "answered", "sha256", "list_mail",
          "answered_flag")
GOLD = ("account", "correspondent", "week_start", "messages_in", "messages_out", "awaiting_reply",
        "last_in_at", "last_out_at")
_ID = re.compile(r"<[^<>\s]+>")


def _first_id(value: str | None) -> str | None:
    m = _ID.search(value or "")
    return m.group(0) if m else None


def _addresses(value: str | None) -> list[str]:
    out = []
    for _name, addr in getaddresses([value or ""]):
        addr = addr.strip().lower()
        if "@" in addr and addr not in out:
            out.append(addr)
    return out


def _sent_at(row: dict) -> dt.datetime:
    try:
        when = parsedate_to_datetime(row["header_date"]) if row.get("header_date") else None
    except (TypeError, ValueError, IndexError):
        when = None
    if when is None or when.tzinfo is None:  # unreadable, or a zone of "-0000": when it arrived
        return row["received_at"].astimezone(UTC)
    return when.astimezone(UTC)


def _agree(a: dict, b: dict) -> bool:
    """Whether two copies under one Message-ID are one message (DR-101): the same SHA-256 of their
    header blocks, or the same From, Date and Subject (a From present)."""
    if a["sha256"] == b["sha256"]:
        return True
    same = all((a.get(h) or "").strip() == (b.get(h) or "").strip() for h in ("header_from", "header_date", "subject"))
    return same and bool((a.get("header_from") or "").strip())


_REPLY_PREFIX = re.compile(r"^(?:\s*(?:re|fwd?|aw|sv|vs|antw)\s*(?:\[\d+\])?\s*:\s*)+", re.I)


def _quoted(subject: str | None) -> str:
    """A subject as a reply quotes it: the reply and forward prefixes off, spaces and case folded."""
    return " ".join(_REPLY_PREFIX.sub("", subject or "").split()).casefold()


def _credited(sent: dict, ref: str, parts: list[dict]) -> str | None:
    """The key of the one received part, under an id several disagreeing messages carry, that a sent
    message naming that id answers (DR-103): its subject is the one the sent message quotes, and its
    own References are the sent message's References before the id; none when no part, or more
    than one, matches."""
    before = sent["_refs"][:sent["_refs"].index(ref)] if ref in sent["_refs"] else None
    quoted = _quoted(sent["subject"])
    matches = [p for p in parts if quoted and _quoted(p["subject"]) == quoted
               and (before is None or p["_refs"] == before)]
    return matches[0]["message_key"] if len(matches) == 1 else None


def silver_rows(bronze: list[dict], sent_folders: dict[str, set[str]], own: dict[str, set[str]]) -> list[dict]:
    """silver.mail from bronze rows. `sent_folders` and `own` (the user's addresses) by account;
    `own` is extended in place with every sender found in a sent folder."""
    for r in bronze:
        if r["folder"] in sent_folders.get(r["account"], set()):
            _name, addr = read_sender(r["header_from"])
            if addr:
                own.setdefault(r["account"], set()).add(addr)
    groups: dict[str, list[dict]] = {}
    for r in bronze:
        groups.setdefault(_first_id(r["message_id"]) or r["sha256"], []).append(r)

    def in_sent(r) -> bool:
        return r["folder"] in sent_folders.get(r["account"], set())

    def rank(r):
        # The sent folder's own copy first: an outside copy carrying its Message-ID never wins (DR-86).
        return (not in_sent(r), r["folder"].upper() != "INBOX", r["account"], r["folder"], r["uid"])

    messages: list[tuple[str, list[dict]]] = []
    split: dict[str, list[str]] = {}       # an id no part kept -> the keys of its received parts
    for key, copies in groups.items():
        # Copies under one Message-ID are one message only when their header blocks agree (DR-101):
        # a sender can write any Message-ID, so a copy that disagrees is a message of its own.
        parts: list[list[dict]] = []
        for c in sorted(copies, key=rank):
            part = next((p for p in parts if any(_agree(c, o) for o in p)), None)
            if part is None:
                parts.append([c])
            else:
                part.append(c)
        if len(parts) > 1:
            # The id stays with the sent folder's own copy alone; every received part is keyed alike,
            # `<id>#<its header block's SHA-256>`, whichever arrived first (DR-103: a key that
            # depended on the order of arrival told whether the store held the id).
            first = next((p for p in parts if in_sent(p[0])), None)
            messages += [(key if p is first else f"{key}#{p[0]['sha256']}", p) for p in parts]
            if first is None:
                split[key] = [f"{key}#{p[0]['sha256']}" for p in parts]
        else:
            messages.append((key, parts[0]))

    rows = []
    for key, copies in messages:
        r = copies[0]
        name, addr = read_sender(r["header_from"])
        refs = _ID.findall(r["refs"] or "")
        parent = _first_id(r["in_reply_to"])
        flags = set().union(*(set(c["flags"]) for c in copies))
        rows.append({
            "message_key": key, "account": r["account"], "folder": r["folder"],
            "direction": "out" if in_sent(r) else "in",
            "from_address": addr, "from_name": name,
            "to_addresses": _addresses(r["header_to"]), "cc_addresses": _addresses(r["header_cc"]),
            "subject": r["subject"], "sent_at": _sent_at(r), "thread_key": refs[0] if refs else parent or key,
            "in_reply_to": parent, "answered": "\\Answered" in flags, "sha256": r["sha256"],
            "list_mail": r.get("list_mail") is not False,
            # the server's flag alone, what basics and summary read (DR-104); a sent row answers nothing
            "answered_flag": "\\Answered" in flags and not in_sent(r),
            "_refs": refs, "_arrived": r["received_at"].astimezone(UTC),
        })
    keys = {r["message_key"] for r in rows}
    # What the user's own sent messages prove (DR-98): each id one of them names (In-Reply-To or
    # References) -> that sent message's thread, and each sent message's own key -> its thread.
    # A sent message names only what had arrived when it was sent (DR-101: its own Date, the user's
    # client's, against the server's arrival time, as for "replied" below), so a message that came
    # later under an id the user's mail names joins nothing and is replied by nothing.
    naming: dict[str, list[tuple[dt.datetime, str]]] = {}
    sent_threads: dict[str, str] = {}
    by_key = {r["message_key"]: r for r in rows}
    for r in sorted((r for r in rows if r["direction"] == "out"), key=lambda r: r["message_key"]):
        sent_threads[r["message_key"]] = r["thread_key"]
        for ref in dict.fromkeys(filter(None, [r["in_reply_to"], *r["_refs"]])):
            # an id no part kept names the one part the sent message's own headers point to, or none
            # (DR-103: never the part that arrived first)
            target = _credited(r, ref, [by_key[k] for k in split[ref]]) if ref in split else ref
            if target is None:
                continue
            naming.setdefault(target, []).append((r["sent_at"], r["thread_key"]))

    def named_by_sent(r) -> str | None:
        return next((thread for at, thread in naming.get(r["message_key"], []) if at >= r["_arrived"]), None)

    for r in rows:
        if r["direction"] == "in":
            # a received message's own References and In-Reply-To are the sender's to write: they
            # can join it only to a message the user sent, never to anyone else's thread
            answers = [ref for ref in [r["in_reply_to"], *reversed(r["_refs"])] if ref in sent_threads]
            r["_named"] = named_by_sent(r)
            r["thread_key"] = r["_named"] or (sent_threads[answers[0]] if answers else r["message_key"])
        else:
            r["_named"] = None
    latest_out: dict[str, dt.datetime] = {}
    for r in rows:
        if r["in_reply_to"] not in keys:
            r["in_reply_to"] = None
        if r["direction"] == "out":
            t = latest_out.get(r["thread_key"])
            latest_out[r["thread_key"]] = r["sent_at"] if t is None or r["sent_at"] > t else t
    for r in rows:
        if r["direction"] == "in":
            # the user's own sent copy's date against when the message arrived (the server's), never
            # against the sender's Date, which a sender can set back to look answered
            later = latest_out.get(r["thread_key"])
            r["answered"] = (r["answered"] or r["_named"] is not None
                             or (later is not None and later > r["_arrived"]))
        else:
            r["answered"] = False
    for r in rows:
        del r["_refs"], r["_arrived"], r["_named"]
    return sorted(rows, key=lambda r: r["message_key"])


def week_start(when: dt.datetime, zone: ZoneInfo) -> dt.date:
    day = when.astimezone(zone).date()
    return day - dt.timedelta(days=day.weekday())


def gold_rows(silver: list[dict], own: dict[str, set[str]], zone: ZoneInfo) -> list[dict]:
    groups: dict[tuple, dict] = {}

    def group(account, who, week):
        return groups.setdefault((account, who, week), {
            "account": account, "correspondent": who, "week_start": week, "messages_in": 0, "messages_out": 0,
            "awaiting_reply": 0, "last_in_at": None, "last_out_at": None})

    for r in silver:
        week = week_start(r["sent_at"], zone)
        mine = own.get(r["account"], set())
        if r["direction"] == "in":
            if not r["from_address"] or r["from_address"] in mine:
                continue
            g = group(r["account"], r["from_address"], week)
            g["messages_in"] += 1
            # the server's flag alone, as summary counts (DR-104): no header a sender writes moves it
            g["awaiting_reply"] += 0 if r["answered_flag"] else 1
            g["last_in_at"] = max(filter(None, (g["last_in_at"], r["sent_at"])))
        else:
            for who in dict.fromkeys(r["to_addresses"] + r["cc_addresses"]):
                if who in mine:
                    continue
                g = group(r["account"], who, week)
                g["messages_out"] += 1
                g["last_out_at"] = max(filter(None, (g["last_out_at"], r["sent_at"])))
    return [groups[k] for k in sorted(groups)]


def rebuild(conn, sent_folders: dict[str, set[str]], own: dict[str, set[str]], timezone: str) -> dict:
    """Replace silver.mail and gold.mail_patterns from bronze, inside the caller's transaction."""
    cur = conn.cursor()
    cur.execute("select account, folder, uid, message_id, in_reply_to, refs, header_from, header_to, header_cc, "
                "header_date, subject, received_at, flags, sha256, list_mail from bronze.mail_messages "
                "order by account, folder, uidvalidity, uid")
    names = [d.name for d in cur.description]
    bronze = [dict(zip(names, rec)) for rec in cur.fetchall()]
    own = {k: set(v) for k, v in own.items()}
    silver = silver_rows(bronze, sent_folders, own)
    gold = gold_rows(silver, own, ZoneInfo(timezone))
    cur.execute("truncate silver.mail, gold.mail_patterns")
    if silver:
        cur.executemany(f"insert into silver.mail ({', '.join(SILVER)}) values ({', '.join('%s' for _ in SILVER)})",  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
                        [[r[c] for c in SILVER] for r in silver])
    if gold:
        cur.executemany(f"insert into gold.mail_patterns ({', '.join(GOLD)}) values ({', '.join('%s' for _ in GOLD)})",  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
                        [[r[c] for c in GOLD] for r in gold])
    return {"silver.mail": len(silver), "gold.mail_patterns": len(gold)}
