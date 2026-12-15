"""A mailbox into `bronze.mail_messages`: one row per message per folder, its headers as given and
its plain-text body.

The sync is incremental and leaves unchanged rows alone. Per folder: open it read-only, list its
UIDs, fetch the headers and text of the UIDs bronze does not hold, fetch the flags of those it holds and
rewrite only the rows whose flags changed, and delete the rows of UIDs the folder no longer has.
A changed UIDVALIDITY (the server renumbered the folder) drops the folder's rows and reads it
again. Rows of folders the account no longer lists are deleted. So a second run against an
unchanged mailbox writes nothing, and `loaded_at` says when each row was last written.

What is kept: the headers bronze has columns for, the flags, the size, the arrival time, the
SHA-256 of the header block, and whether the message came through a mailing list or a bulk sender
(`list_mail`, DR-88). The From is kept only when it is exactly one well-formed address in exactly
one From header (`sender`, DR-97): a From the parser found any defect in, one with more than one
address, or a second From header is unknown (null), so the message is no one's: never a
correspondent's, never the user's. A row written before `list_mail` was kept (null there) is read again once.

The body (`body`, DR-390): the message's first text/plain part, its transfer encoding and charset decoded (a
message with HTML alone: its text with the tags taken out), line ends as line feeds, control characters but the
line feed and the tab taken out, and cut to its first `BODY_MAX` (4000) characters; empty when the message has
no text (or the server gave none). It is read from the first 64 KB of the message's text
(`client.TEXT_BYTES`), with PEEK, so the message is never marked read. A row written before bodies were kept
(null there) is read again once. Bronze's `sha256` stays the header block's, so no order changes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

from sources.config import MailAccount
from sources.mail_imap.client import Fetched, ReadOnlyMailbox

UTC = dt.timezone.utc
COLUMNS = ("account", "folder", "uidvalidity", "uid", "message_id", "in_reply_to", "refs", "header_from",
           "header_to", "header_cc", "header_date", "subject", "received_at", "flags", "size_bytes", "sha256",
           "loaded_at", "list_mail", "body")
_PARSER = BytesParser(policy=policy.default)
_CONTROL = re.compile(r"[\x00-\x08\x0a-\x1f\x7f]")  # every control character but the tab
# A header field longer than this is never parsed: CPython's address parser is quadratic in a field's
# defects (100 KB of "\" in a To took 88 s; 32,000 encoded words in a Cc 78 s), and a sender writes them
# (round 9 review, DR-162). 16 KB is several times any real header: a To or Cc naming a hundred people is
# about 5 KB, RFC 5322 asks for lines of 78 characters, and References is not parsed as addresses.
HEADER_MAX = 16_384
# The From names one address (DR-97): 2 KB is several times any real one, and it is the field parsed most (its
# addresses, and is_list's display name), so it has a smaller cap of its own (round 10)
FROM_MAX = 2_048
_COLUMN_OF = {"message-id": "message_id", "in-reply-to": "in_reply_to", "references": "refs",
              "from": "header_from", "to": "header_to", "cc": "header_cc", "date": "header_date",
              "subject": "subject"}
INT_MAX = 2**31 - 1      # size_bytes is a Postgres integer
# A body is kept to its first 4000 characters (DR-390): several screens of a letter, and a full page of 20
# messages stays a size a model reads. docs/decisions.md and store/catalog/mail.yaml say the same number.
BODY_MAX = 4_000
_BODY_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")    # every control character but the tab and line feed
_HIDDEN = frozenset({"script", "style", "head"})       # an HTML body's elements whose words are no text
_BLOCK = frozenset({"p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"})
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_BLANK_LINES = re.compile(r"\n{3,}")


def _cap(header: bytes) -> tuple[bytes, set[str]]:
    """The header block with every field (a line and its folded continuations) longer than HEADER_MAX
    (a From longer than FROM_MAX) emptied, its name kept (a `List-*` header still marks list mail, a second
    From still makes the From unknown), and the names (lower case) of the fields emptied: such a value is
    never parsed, and its column is unknown (DR-162)."""
    if len(header) <= FROM_MAX:
        return header, set()
    fields: list[list[bytes]] = []
    for line in header.splitlines(keepends=True):
        if fields and line[:1] in (b" ", b"\t"):
            fields[-1].append(line)
        else:
            fields.append([line])
    out, over = [], set()
    for field in fields:
        name, colon, _ = field[0].partition(b":")
        most = FROM_MAX if name.strip().lower() == b"from" else HEADER_MAX
        if sum(len(line) for line in field) <= most:
            out.extend(field)
            continue
        if colon and name.strip():
            over.add(name.strip().decode("ascii", "replace").lower())
            out.append(name + b":\r\n")
    return b"".join(out), over


def _clean(text: str) -> str:
    """Text a Postgres text column takes: the bytes the parser kept as lone surrogates (an 8-bit byte of a
    header read as ASCII with surrogateescape) decoded as UTF-8, U+FFFD for what is not UTF-8, as the header
    parser's own path does; then NUL (which Postgres refuses) and every other control character but the tab
    taken out (DR-135, DR-161)."""
    try:
        text = text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except UnicodeEncodeError:  # a surrogate that is no escaped byte: replaced
        text = text.encode("utf-8", "replace").decode("utf-8")
    return _CONTROL.sub("", text)


def fits(row: dict) -> bool:
    """Whether Postgres takes every value of a row: each string (each flag too) encodes as UTF-8 and holds
    no NUL, and the size fits its integer. Checked inside the per-message guard, so a message that would
    fail the folder's batch is counted unreadable instead, never the batch failed (DR-161)."""
    for value in row.values():
        for text in (value if isinstance(value, list) else [value]):
            if isinstance(text, str):
                try:
                    text.encode("utf-8")
                except UnicodeEncodeError:
                    return False
                if "\x00" in text:
                    return False
    size = row.get("size_bytes")
    return isinstance(size, int) and 0 <= size <= INT_MAX


def _raw(msg, name: str) -> str | None:
    """A header's first value exactly as written, read without the header parser; None when missing or
    when even that cannot be read."""
    try:
        for key, value in msg.raw_items():
            if key.lower() == name.lower():
                return _clean(value) if isinstance(value, str) else None
    except Exception:  # noqa: BLE001 - a header block that cannot even be listed: unknown
        return None
    return None


def _text(msg, name: str) -> str | None:
    """A header decoded (RFC 2047), or as written if it cannot be decoded; None when missing. A header the
    parser cannot model raises inside it (`Cc: "` an IndexError, `To: a@[` an UnboundLocalError, and more;
    `get_all` runs the same parser), so it is read as written, never through the parser again: one
    stranger's malformed header never stops a mailbox's run (DR-135)."""
    try:
        value = msg[name]
        text = None if value is None else str(value)
    except Exception:  # noqa: BLE001 - a header the parser cannot model: kept as written
        text = _raw(msg, name)
    if text is None:
        return None
    return _clean(text)  # lone surrogates, NUL (which Postgres refuses) and other control characters


def parsed_from(msg) -> tuple[object | None, str | None]:
    """The From header parsed once for the row (round 10: `sender` and `is_list` share it): the parsed header
    (None when missing or when the parser cannot model it) and its text as `_text` reads it."""
    try:
        header = msg["From"]
    except Exception:  # noqa: BLE001 - a From the parser cannot model: its text as written
        return None, _raw(msg, "From")
    return header, (None if header is None else _clean(str(header)))


def sender(msg, parsed: tuple | None = None) -> str | None:
    """The From header as written, only when it is exactly one well-formed address (DR-97): a From
    the parser found any defect in (an address after an address, text after the angle brackets, an
    obsolete form), one with more than one address, or more than one From header is unknown (None).
    The parser keeps the first address of a malformed From and drops the rest, which may be the one
    the sender's provider checked: what the Ark keeps must never be another address than that.
    `parsed`: `parsed_from(msg)`, when the caller has it."""
    try:
        # counted as written, never through the parser: each of a hundred From headers would be parsed
        if sum(1 for key, _ in msg.raw_items() if key.lower() == "from") != 1:
            return None
        header = (parsed_from(msg) if parsed is None else parsed)[0]
        if header is None or getattr(header, "defects", None) or len(header.addresses) != 1:
            return None
        if "@" not in (header.addresses[0].addr_spec or ""):
            return None
    except Exception:  # noqa: BLE001 - a From the parser cannot model is unknown
        return None
    return _clean(str(header))     # the header already parsed above, never parsed twice


def read_sender(value: str | None) -> tuple[str | None, str | None]:
    """(display name, address in lower case) of a kept From, else (None, None): the stored text read
    again with the same parser, never another (no parser differential), so a From an older import
    kept with more than one address is unknown too (DR-97)."""
    if not value:
        return None, None
    try:
        header = policy.default.header_factory("From", value)
        addresses = header.addresses
    except Exception:  # noqa: BLE001 - unreadable: unknown
        return None, None
    if header.defects or len(addresses) != 1 or "@" not in (addresses[0].addr_spec or ""):
        return None, None
    return (addresses[0].display_name or "").strip() or None, addresses[0].addr_spec.strip().lower()


_BULK = frozenset({"list", "bulk", "junk"})
_VIA = re.compile(r"(?i)(?:^|\s)via\s")


def is_list(msg, parsed: tuple | None = None) -> bool:
    """Whether a message came through a mailing list or from a bulk sender (DR-88): any `List-*`
    header (RFC 2369, RFC 2919), `Precedence: list`, `bulk` or `junk`, or a From whose display name a
    list rewrote ("Ann via Garden Club"). A sender writes all of these: they only ever make its
    message less trusted, never more. `parsed`: `parsed_from(msg)`, when the caller has it."""
    try:
        names = [str(k).lower() for k in msg.keys()]
    except Exception:  # noqa: BLE001 - a header block the parser cannot list: counted as list mail
        return True
    if any(n.startswith("list-") for n in names):
        return True
    if (_text(msg, "Precedence") or "").strip().lower() in _BULK:
        return True
    shown, _address = parseaddr((parsed_from(msg) if parsed is None else parsed)[1] or "")
    return bool(_VIA.search(shown))


def header_row(account: str, folder: str, uidvalidity: int, f: Fetched, loaded_at: dt.datetime) -> dict:
    """One bronze row from what a FETCH gave: the header block, flags, size, arrival time and the start of
    the message's text (its body, DR-390)."""
    header = f.header or b""
    capped, over = _cap(header)
    msg = _PARSER.parsebytes(capped, headersonly=True)
    received = f.internaldate
    date_text = _text(msg, "Date")
    from_ = parsed_from(msg)                  # the From parsed once, for `sender` and `is_list` (round 10)
    if received is None:  # a server that gave no INTERNALDATE: the Date header, else the epoch
        try:
            received = msg["Date"].datetime if msg["Date"] is not None else None
        except Exception:  # noqa: BLE001 - a Date the parser cannot model: the epoch below
            received = None
    if received is None or received.tzinfo is None:
        received = dt.datetime(1970, 1, 1, tzinfo=UTC)
    row = {
        "account": account, "folder": folder, "uidvalidity": uidvalidity, "uid": f.uid,
        "message_id": _text(msg, "Message-ID"), "in_reply_to": _text(msg, "In-Reply-To"),
        "refs": _text(msg, "References"), "header_from": sender(msg, from_), "header_to": _text(msg, "To"),
        "header_cc": _text(msg, "Cc"), "header_date": date_text, "subject": _text(msg, "Subject"),
        "received_at": received.astimezone(UTC), "flags": list(f.flags),
        "size_bytes": f.size if f.size is not None else len(header),
        "sha256": hashlib.sha256(header).hexdigest(), "loaded_at": loaded_at, "list_mail": is_list(msg, from_),
        "body": body_text(header, f.text),
    }
    for name in over:                     # a field over HEADER_MAX: unknown, never parsed (DR-162)
        if name in _COLUMN_OF:
            row[_COLUMN_OF[name]] = None
    return row


def _part_text(part) -> str:
    """A MIME part's text, its transfer encoding and charset decoded: a charset Python does not know is read
    as UTF-8, what is not UTF-8 replaced."""
    try:
        return part.get_content()
    except (LookupError, UnicodeError, AssertionError, ValueError):
        raw = part.get_payload(decode=True) or b""
        return raw.decode("utf-8", "replace")


def _untagged(html: str) -> str:
    """HTML's text, simply, in one pass (no regular expression that a stranger's `<<<<` could make slow): what
    a <script>, <style> or <head> holds dropped, a tag a space (a <br>, </p>, </div>, </li>, </tr> or heading's
    end a line feed), the entities read."""
    import html as html_module

    out: list[str] = []
    low = html.translate(_ASCII_LOWER)                # the same length as html, whatever its letters
    i, n = 0, len(html)
    while i < n:
        lt = html.find("<", i)
        if lt < 0:
            out.append(html[i:])
            break
        out.append(html[i:lt])
        if html.startswith("<!--", lt):               # a comment is skipped whole, a `>` inside it included
            end = html.find("-->", lt + 4)
            if end < 0:
                break
            out.append(" ")
            i = end + 3
            continue
        gt = html.find(">", lt + 1)
        if gt < 0:                                    # a tag never closed: the rest is no text
            break
        inner = low[lt + 1:gt].strip()
        closing, words = inner.startswith("/"), inner.lstrip("/").split(None, 1)
        name = words[0].rstrip("/") if words else ""
        empty = inner.endswith("/")                    # `<style/>`: self-closing, it holds nothing to skip
        if not closing and not empty and name in _HIDDEN:   # skip to its end tag, or drop the rest
            stop = low.find(f"</{name}", gt + 1)
            if stop < 0:
                break
            gt = low.find(">", stop)
            if gt < 0:
                break
            out.append(" ")
        elif name == "br" or (closing and name in _BLOCK):
            out.append("\n")
        else:
            out.append(" ")
        i = gt + 1
    return html_module.unescape("".join(out))


# A MIME field (Content-Type, Content-Disposition...) longer than this is never parsed for a body (DR-390): the
# parser's parameter reading is quadratic in a field's quoting (64 KB of `a=""""` in a part's Content-Type took 13 s,
# a 16 KB top-level one 3 s), and a sender writes both. 2 KB is many times any real Content-Type or disposition.
MIME_FIELD_MAX = 2_048
_MIME_FIELDS = (b"content-", b"mime-version")


def _fields(lines) -> list[bytes]:
    """A header block's fields, each a line and its folded continuations joined."""
    fields: list[bytes] = []
    for line in lines:
        if fields and line[:1] in (b" ", b"\t"):
            fields[-1] += line
        else:
            fields.append(line)
    return fields


def _mime_header(header: bytes) -> bytes | None:
    """What a body is parsed with from the message's own header block: its MIME fields alone (Content-*,
    MIME-Version), ended by a blank line; None when one of them is longer than `MIME_FIELD_MAX`."""
    kept = []
    for field in _fields(header.splitlines(keepends=True)):
        if field.strip() and field.lower().startswith(_MIME_FIELDS):
            if len(field) > MIME_FIELD_MAX:
                return None
            kept.append(field if field.endswith(b"\n") else field + b"\r\n")
    return b"".join(kept) + b"\r\n"


def _long_part_field(text: bytes) -> bool:
    """Whether a part's header block inside the text (after a line that begins `--`, a boundary, up to its blank
    line; and after that, the next block too when the part holds a message) has a field longer than
    `MIME_FIELD_MAX`, continuations counted. Read line by line, in one pass."""
    state, field, nested = None, 0, False       # state: None (text), "head" (a part's header block)
    for line in text.splitlines(keepends=True):
        if state == "head":
            if not line.strip():
                state, field = ("head", 0) if nested else (None, 0)
                nested = False
                continue
            field = field + len(line) if line[:1] in (b" ", b"\t") else len(line)
            if field > MIME_FIELD_MAX:
                return True
            if line[:13].lower() == b"content-type:" and b"message/" in line.lower():
                nested = True
        elif line.startswith(b"--"):
            state, field, nested = "head", 0, False
    return False


def body_text(header: bytes, text: bytes | None) -> str:
    """A message's plain-text body as bronze keeps it (DR-390), from its header block (the parts' types, the
    transfer encoding, the charset) and the start of its text: the first text/plain part (a message with
    HTML alone: that text untagged), decoded, line ends as line feeds, control characters but the line feed
    and the tab taken out, blank runs shortened, cut to `BODY_MAX` characters. Empty when there is no text,
    or when it cannot be read: one stranger's malformed message never stops a mailbox's run (DR-135)."""
    if not text:
        return ""
    try:
        mime = _mime_header(header)
        if mime is None:                               # a field the parser would take seconds over: no body
            return ""
        if (b"multipart/" in mime.lower() or b"message/" in mime.lower()) and _long_part_field(text):
            return ""
        msg = _PARSER.parsebytes(mime + text)
        part = msg.get_body(preferencelist=("plain",))
        if part is not None:
            found = _part_text(part)
        else:
            part = msg.get_body(preferencelist=("html",))
            found = _untagged(_part_text(part)) if part is not None else ""
    except Exception:  # noqa: BLE001 - a body the parser cannot read is none, never a failed run
        return ""
    return clean_body(found)


def clean_body(found: str) -> str:
    """Decoded text as a body is kept: line feeds, no control character but the tab and line feed, no NUL,
    lone surrogates read as `_clean` reads them, at most two blank lines in a row, trimmed, at most
    `BODY_MAX` characters, cut at a word's end (a word the cut would split is dropped whole). demo/files.py keeps
    the made-up life's bodies by the same rule."""
    try:
        found = found.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except UnicodeEncodeError:
        found = found.encode("utf-8", "replace").decode("utf-8")
    found = found.replace("\r\n", "\n").replace("\r", "\n")
    found = _BLANK_LINES.sub("\n\n", _BODY_CONTROL.sub("", found)).strip()
    if len(found) > BODY_MAX:
        # cut at a word's end: a word the cut would split (a key, a password) is dropped whole, so no prefix of
        # it is left for the gateway's credential rules to miss
        cut = found[:BODY_MAX]
        if not found[BODY_MAX].isspace() and not cut[-1].isspace():
            cut = cut[:len(cut) - len(cut.split()[-1])]
        found = cut
    return found.rstrip()


def _insert(cur, rows: list[dict]) -> None:
    if rows:
        cur.executemany(f"insert into bronze.mail_messages ({', '.join(COLUMNS)}) "  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
                        f"values ({', '.join('%s' for _ in COLUMNS)})", [[r[c] for c in COLUMNS] for r in rows])


def sync_account(conn, account: MailAccount, loaded_at: dt.datetime, *, opener=ReadOnlyMailbox) -> dict:
    """Bring bronze in step with one mailbox, inside the caller's transaction; what changed."""
    stats = {"new": 0, "flags_changed": 0, "gone": 0, "folders": 0}
    cur = conn.cursor()
    cur.execute("delete from bronze.mail_messages where account = %s and not (folder = any(%s))",
                (account.account, list(account.folders)))
    stats["gone"] += cur.rowcount
    with opener(account) as box:
        for folder in account.folders:
            uidvalidity = box.examine(folder)
            stats["folders"] += 1
            cur.execute("delete from bronze.mail_messages where account = %s and folder = %s and uidvalidity <> %s",
                        (account.account, folder, uidvalidity))
            stats["gone"] += cur.rowcount
            # rows written before list_mail (DR-88) or the body (DR-390) was kept are read again, once
            cur.execute("delete from bronze.mail_messages where account = %s and folder = %s "
                        "and (list_mail is null or body is null)", (account.account, folder))
            cur.execute("select uid, flags from bronze.mail_messages where account = %s and folder = %s",
                        (account.account, folder))
            held = {uid: list(flags) for uid, flags in cur.fetchall()}
            present = set(box.uids())
            gone = sorted(set(held) - present)
            if gone:
                cur.execute("delete from bronze.mail_messages where account = %s and folder = %s and uid = any(%s)",
                            (account.account, folder, gone))
                stats["gone"] += cur.rowcount
            kept = sorted(set(held) & present)
            changed = [(f.flags, loaded_at, account.account, folder, uidvalidity, f.uid)
                       for f in box.flags(kept) if f.flags != held[f.uid]] if kept else []
            if changed:
                cur.executemany("update bronze.mail_messages set flags = %s, loaded_at = %s where account = %s "
                                "and folder = %s and uidvalidity = %s and uid = %s", changed)
                stats["flags_changed"] += len(changed)
            new = sorted(present - set(held))
            # one batch at a time (DR-390): its rows built and inserted, and its raw text let go, before the next
            # batch is fetched, so a large mailbox (every row read again after a migrate) never sits in memory whole
            for batch in box.messages(new) if new else []:
                rows = []
                for f in batch:
                    try:
                        row = header_row(account.account, folder, uidvalidity, f, loaded_at)
                        if not fits(row):     # a value the batch's insert would refuse (DR-161)
                            raise ValueError("a value Postgres would refuse")
                        rows.append(row)
                    except Exception:  # noqa: BLE001 - one message that still cannot be read is skipped and
                        # counted, never the whole mailbox's run (DR-135); it is tried again on the next run
                        stats["unreadable"] = stats.get("unreadable", 0) + 1
                    finally:
                        f.text = None         # the raw text is done with once its body is kept
                _insert(cur, rows)
                stats["new"] += len(rows)
                del batch, rows
    return stats
