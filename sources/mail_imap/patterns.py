"""From bronze's headers to `silver.mail` (one row per message) and `gold.mail_patterns` (one row
per correspondent per week): who wrote, how often, and how many still wait on a reply.

Rules, in one place (the catalog says the same column by column):

- **The message's key** is its Message-ID (the first `<...>` of the header), or, without one, the
  SHA-256 of its header block. The same message in two folders, or two mailboxes, is one row:
  the copy in a sent folder is kept (its headers are the user's: a copy anywhere else, even under
  the same Message-ID, is a sender's to write and never replaces them, DR-86), else the inbox's,
  then the first by account, folder, UID.
- **Direction**: `out` only for a row that is itself the copy in one of the account's sent folders
  (the folders the settings name as sent); `in` otherwise, whatever its From says (a sender can
  write the user's own address there, DR-86).
- **List mail** (`list_mail`): the copy kept came from a mailing list or a bulk sender (bronze's
  `list_mail`: a `List-*` header, `Precedence: list`, `bulk` or `junk`, or a From rewritten "via" a
  list); unknown counts as list mail. It can only make a message less trusted (DR-88).
- **Thread**: the first id of References, else In-Reply-To, else the message's own key.
  `in_reply_to` is kept only when it names a message the store holds.
- **Answered** (received messages only): the server's \\Answered flag, or a message the user sent
  later in the same thread.
- **Weeks** start on Monday in the configured time zone (`sources.timezone`; the demo's
  `demo.timezone`), counted from each message's `sent_at`, so no clock is read.
- **Correspondents**: for a received message, its sender; for a sent one, each To and Cc
  address that is not the user's own. A message with no address on that side, and a received one
  from one of the user's own addresses, is counted nowhere.
"""

from __future__ import annotations

import datetime as dt
import re
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
SILVER = ("message_key", "account", "folder", "direction", "from_address", "from_name", "to_addresses",
          "cc_addresses", "subject", "sent_at", "thread_key", "in_reply_to", "answered", "sha256", "list_mail")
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


def silver_rows(bronze: list[dict], sent_folders: dict[str, set[str]], own: dict[str, set[str]]) -> list[dict]:
    """silver.mail from bronze rows. `sent_folders` and `own` (the user's addresses) by account;
    `own` is extended in place with every sender found in a sent folder."""
    for r in bronze:
        if r["folder"] in sent_folders.get(r["account"], set()):
            name, addr = parseaddr(r["header_from"] or "")
            if "@" in addr:
                own.setdefault(r["account"], set()).add(addr.strip().lower())
    groups: dict[str, list[dict]] = {}
    for r in bronze:
        groups.setdefault(_first_id(r["message_id"]) or r["sha256"], []).append(r)

    def in_sent(r) -> bool:
        return r["folder"] in sent_folders.get(r["account"], set())

    def rank(r):
        # The sent folder's own copy first: an outside copy carrying its Message-ID never wins (DR-86).
        return (not in_sent(r), r["folder"].upper() != "INBOX", r["account"], r["folder"], r["uid"])

    rows = []
    for key, copies in groups.items():
        r = min(copies, key=rank)
        name, addr = parseaddr(r["header_from"] or "")
        addr = addr.strip().lower() if "@" in addr else None
        refs = _ID.findall(r["refs"] or "")
        parent = _first_id(r["in_reply_to"])
        flags = set().union(*(set(c["flags"]) for c in copies))
        rows.append({
            "message_key": key, "account": r["account"], "folder": r["folder"],
            "direction": "out" if in_sent(r) else "in",
            "from_address": addr, "from_name": name.strip() or None,
            "to_addresses": _addresses(r["header_to"]), "cc_addresses": _addresses(r["header_cc"]),
            "subject": r["subject"], "sent_at": _sent_at(r), "thread_key": refs[0] if refs else parent or key,
            "in_reply_to": parent, "answered": "\\Answered" in flags, "sha256": r["sha256"],
            "list_mail": r.get("list_mail") is not False,
        })
    keys = {r["message_key"] for r in rows}
    latest_out: dict[str, dt.datetime] = {}
    for r in rows:
        if r["in_reply_to"] not in keys:
            r["in_reply_to"] = None
        if r["direction"] == "out":
            t = latest_out.get(r["thread_key"])
            latest_out[r["thread_key"]] = r["sent_at"] if t is None or r["sent_at"] > t else t
    for r in rows:
        if r["direction"] == "in":
            later = latest_out.get(r["thread_key"])
            r["answered"] = r["answered"] or (later is not None and later > r["sent_at"])
        else:
            r["answered"] = False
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
            g["awaiting_reply"] += 0 if r["answered"] else 1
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
