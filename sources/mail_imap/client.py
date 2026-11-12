"""Reading a mailbox over IMAP, read-only, and only its headers.

`ReadOnlyMailbox` is the only code that talks to a mail server, and it can send seven commands:
CAPABILITY, LOGIN, LIST, EXAMINE, UID SEARCH, UID FETCH and LOGOUT (and NOOP). Anything else,
SELECT, STORE, EXPUNGE, APPEND, COPY, MOVE, CREATE, DELETE, RENAME, CLOSE included, is refused
here before a byte is sent. A folder is opened with EXAMINE and read only when the server says
READ-ONLY. A FETCH asks for the flags, size, arrival time and `BODY.PEEK[HEADER]`: the header
block alone, with PEEK, so a message is never marked read and its body never leaves the server.

TLS is on: IMAPS with the system's certificate store (or a CA file the account names) checking
the certificate and the host name. Plaintext is refused, except to a loopback address for an
account built in code with `insecure_for_tests` (only the fake server's own tests do that).
Errors never repeat what the server said: it may name the account's address.
"""

from __future__ import annotations

import datetime as dt
import imaplib
import re
import ssl
from dataclasses import dataclass

from sources.config import MailAccount, SourceError

# One SEARCH answer can list every UID of a large mailbox on one line.
imaplib._MAXLINE = max(getattr(imaplib, "_MAXLINE", 0), 20_000_000)

ALLOWED = frozenset({"CAPABILITY", "LOGIN", "LIST", "EXAMINE", "UID", "NOOP", "LOGOUT"})
ALLOWED_UID = frozenset({"SEARCH", "FETCH"})
HEADER_ITEMS = "(UID FLAGS RFC822.SIZE INTERNALDATE BODY.PEEK[HEADER])"
FLAG_ITEMS = "(UID FLAGS)"
FETCH_ITEMS = frozenset({HEADER_ITEMS, FLAG_ITEMS})
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
BATCH = 200
TIMEOUT = 60
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
SESSION_FLAGS = frozenset({"\\Recent"})  # true for one session only: never kept

_INTERNALDATE = re.compile(r'INTERNALDATE "\s?(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d\d):(\d\d):(\d\d) ([+-])(\d\d)(\d\d)"')
_UID = re.compile(r"\bUID (\d+)")
_SIZE = re.compile(r"\bRFC822\.SIZE (\d+)")
_FLAGS = re.compile(r"\bFLAGS \(([^)]*)\)")
_NEW = re.compile(rb"^\d+ \(")


class WriteRefused(SourceError):
    """A command that could change a mailbox (or mark a message read), refused before it was sent."""


class MailError(SourceError):
    """A mailbox that could not be read; the message repeats nothing the server said."""


class _Guard:
    """Refuses, before sending, every command but the read-only few."""

    def _command(self, name, *args):  # imaplib sends every command through here
        verb = str(name).upper()
        if verb not in ALLOWED:
            raise WriteRefused(f"mail: refused to send {verb}: the mail source only reads")
        if verb == "UID":
            sub = str(args[0]).upper() if args else ""
            if sub not in ALLOWED_UID:
                raise WriteRefused(f"mail: refused to send UID {sub}: the mail source only reads")
            if sub == "FETCH" and (len(args) != 3 or str(args[2]) not in FETCH_ITEMS):
                raise WriteRefused("mail: refused a FETCH that is not of headers with PEEK, or flags")
        return super()._command(name, *args)


class _GuardedTLS(_Guard, imaplib.IMAP4_SSL):
    pass


class _GuardedPlain(_Guard, imaplib.IMAP4):
    pass


@dataclass
class Fetched:
    uid: int
    flags: list[str]
    size: int | None = None
    internaldate: dt.datetime | None = None
    header: bytes | None = None


def quote(folder: str) -> str:
    return '"' + folder.replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_internaldate(text: str) -> dt.datetime | None:
    m = _INTERNALDATE.search(text)
    if not m or m.group(2).title() not in MONTHS:
        return None
    day, mon, year, hh, mm, ss, sign, oh, om = m.groups()
    offset = dt.timedelta(hours=int(oh), minutes=int(om)) * (1 if sign == "+" else -1)
    return dt.datetime(int(year), MONTHS.index(mon.title()) + 1, int(day), int(hh), int(mm), int(ss),
                       tzinfo=dt.timezone(offset))


MAX_UID = 2**32 - 1  # RFC 3501: a UID is a 32-bit number


def checked_uid(token) -> int:
    """A UID the server sent, as a number; MailError for anything that is not one (the words
    repeat nothing the server said)."""
    text = token.decode("ascii", "replace") if isinstance(token, bytes) else str(token)
    if not (text.isascii() and text.isdigit() and len(text) <= 10 and 0 < int(text) <= MAX_UID):
        raise MailError("mail: the server sent a UID that is not a 32-bit number; nothing of this folder was kept")
    return int(text)


def parse_fetch(data: list) -> list[Fetched]:
    """imaplib's FETCH data, one Fetched per message. A response with a literal comes as a tuple
    (its text up to the literal, the literal), then its tail as bytes; one without is bytes alone."""
    parts: list[list] = []
    for item in data or []:
        if isinstance(item, tuple):
            parts.append([item[0], item[1]])
        elif isinstance(item, bytes):
            if parts and not _NEW.match(item):
                parts[-1][0] += b" " + item
            else:
                parts.append([item, None])
    out = []
    for head, literal in parts:
        text = head.decode("utf-8", "replace")
        uid = _UID.search(text)
        if not uid:
            continue
        checked_uid(uid.group(1))
        flags = _FLAGS.search(text)
        size = _SIZE.search(text)
        out.append(Fetched(
            uid=int(uid.group(1)),
            flags=sorted(f for f in (flags.group(1).split() if flags else []) if f not in SESSION_FLAGS),
            size=int(size.group(1)) if size else None, internaldate=parse_internaldate(text), header=literal))
    return out


def _chunks(uids: list[int]):
    for i in range(0, len(uids), BATCH):
        yield ",".join(str(u) for u in uids[i:i + BATCH])


class ReadOnlyMailbox:
    """One signed-in, read-only session with one mailbox."""

    def __init__(self, account: MailAccount, *, timeout: int = TIMEOUT):
        self.account = account
        name = account.account
        if any(ch in account.username + account.password for ch in ("\r", "\n", "\x00")):
            raise MailError(f"mail {name}: the user name or password holds a line break or a NUL; nothing was sent")
        try:
            if account.insecure_for_tests:
                if account.host not in LOOPBACK:
                    raise MailError(f"mail {name}: plaintext IMAP is allowed only to a loopback address, in tests")
                self._imap = _GuardedPlain(account.host, account.port, timeout=timeout)
            else:
                context = ssl.create_default_context(cafile=account.ca_file)  # certificate and host name checked
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                self._imap = _GuardedTLS(account.host, account.port, ssl_context=context, timeout=timeout)
        except MailError:
            raise
        except ssl.SSLCertVerificationError:
            raise MailError(f"mail {name}: the server's certificate did not check out; nothing was read") from None
        except (OSError, imaplib.IMAP4.error) as exc:
            raise MailError(f"mail {name}: could not reach the server ({type(exc).__name__})") from None
        try:
            # imaplib quotes the password itself; the user name is quoted here, so a space or a
            # quote in it stays inside its one argument.
            self._imap.login(quote(account.username), account.password)
        except imaplib.IMAP4.error:
            self.close()
            raise MailError(f"mail {name}: the server refused the sign-in") from None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self) -> None:
        try:
            self._imap.logout()
        except Exception:  # already gone; nothing to tell
            pass

    def _ok(self, typ, what: str):
        if typ != "OK":
            raise MailError(f"mail {self.account.account}: the server refused {what}")

    def examine(self, folder: str) -> int:
        """Open `folder` read-only; its UIDVALIDITY. Refused unless the server says READ-ONLY."""
        try:
            typ, _ = self._imap.select(quote(folder), readonly=True)  # imaplib sends EXAMINE for readonly
        except imaplib.IMAP4.error:
            typ = "NO"
        self._ok(typ, f"to open the folder {folder!r}")
        if "READ-ONLY" not in self._imap.untagged_responses:
            raise MailError(f"mail {self.account.account}: the server did not open {folder!r} read-only; "
                            "nothing was read from it")
        values = self._imap.untagged_responses.get("UIDVALIDITY") or [b""]
        try:
            return int(values[-1])
        except ValueError:
            raise MailError(f"mail {self.account.account}: the folder {folder!r} has no UIDVALIDITY") from None

    def uids(self) -> list[int]:
        typ, data = self._imap.uid("SEARCH", "ALL")
        self._ok(typ, "a search")
        return sorted({checked_uid(x) for x in b" ".join(d for d in data if isinstance(d, bytes)).split()})

    def _fetch(self, uids: list[int], items: str) -> list[Fetched]:
        out = []
        for chunk in _chunks(sorted(uids)):
            typ, data = self._imap.uid("FETCH", chunk, items)
            self._ok(typ, "a fetch")
            out += parse_fetch(data)
        wanted = set(uids)
        return [f for f in out if f.uid in wanted]

    def headers(self, uids: list[int]) -> list[Fetched]:
        """Flags, size, arrival time and the header block of each message (never its body)."""
        return self._fetch(uids, HEADER_ITEMS)

    def flags(self, uids: list[int]) -> list[Fetched]:
        return self._fetch(uids, FLAG_ITEMS)
