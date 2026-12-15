"""A fake IMAP server that serves a Maildir read-only: the demo's mailbox, and the tests'.

It serves the made-up life's generated Maildir (`<life>/mail/<folder>/{cur,new}/`) the way the
made-up life's rules say (`demo/files.py`), so the rows a mail source reads from it equal the
generator's own: a message's UID is its 1-based place among its folder's file names in sorted
order, UIDVALIDITY is 1, INTERNALDATE is its Date header, and the IMAP flags come from the
Maildir flags (`S` is \\Seen, `R` is \\Answered; `!` or `:` before `2,`).

It answers CAPABILITY, LOGIN, LIST, EXAMINE, UID SEARCH ALL, UID FETCH (flags, size, arrival
time, `BODY.PEEK[HEADER]`, and `BODY.PEEK[TEXT]`, the message's text after its header block, whole or
from a partial `<offset.length>`: DR-390), NOOP and LOGOUT. It refuses every command that could write (SELECT,
STORE, EXPUNGE, APPEND, COPY, MOVE, CREATE, DELETE, RENAME, CLOSE...) and any FETCH without PEEK
(which would mark a message read), and records them in `refused`; every command it is sent is
recorded in `commands` (the sign-in's arguments never), so a test can prove what a client did
not send. Made-up data only; standard library only, so it runs in a bare Python container.

    python -m sources fake-imap --maildir DIR [--listen 127.0.0.1] [--port 1143] [--cert C --key K]
"""

from __future__ import annotations

import email.utils
import re
import socketserver
import ssl
import threading
from pathlib import Path

USER, PASSWORD = "demo", "made-up-mailbox"  # the fake server's own made-up sign-in (sources.config)
UIDVALIDITY = 1
MAILDIR_FLAGS = {"S": "\\Seen", "R": "\\Answered", "F": "\\Flagged", "D": "\\Draft", "T": "\\Deleted"}
WRITES = frozenset({"SELECT", "STORE", "EXPUNGE", "APPEND", "COPY", "MOVE", "CREATE", "DELETE", "RENAME",
                    "CLOSE", "SUBSCRIBE", "UNSUBSCRIBE", "SETACL", "SETQUOTA", "SETMETADATA", "UNSELECT"})
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')
_PEEK = re.compile(r"BODY\.PEEK\[HEADER\]")
_PEEK_TEXT = re.compile(r"BODY\.PEEK\[TEXT\](?:<(\d+)\.(\d+)>)?")


def tokens(text: str) -> list[str]:
    return [re.sub(r"\\(.)", r"\1", q) if a == "" else a for q, a in _TOKEN.findall(text)]


def _flags(name: str) -> list[str]:
    for mark in ("!2,", ":2,"):
        if mark in name:
            return sorted(MAILDIR_FLAGS[c] for c in name.rsplit(mark, 1)[1] if c in MAILDIR_FLAGS)
    return []


def _header(data: bytes) -> bytes:
    end = data.find(b"\r\n\r\n")
    if end >= 0:
        return data[:end + 4]
    end = data.find(b"\n\n")
    return data[:end + 2] if end >= 0 else data


def _internaldate(data: bytes, name: str) -> str:
    when = None
    m = re.search(rb"^Date:[ \t]*(.+?)\r?$", _header(data), re.M | re.I)
    if m:
        try:
            when = email.utils.parsedate_to_datetime(m.group(1).decode("ascii", "replace").strip())
        except (TypeError, ValueError):
            when = None
    if when is None or when.tzinfo is None:
        import datetime as dt

        when = dt.datetime.fromtimestamp(int(name.split(".", 1)[0]) if name[:1].isdigit() else 0, dt.timezone.utc)
    off = int(when.utcoffset().total_seconds() // 60)
    sign, off = ("+" if off >= 0 else "-"), abs(off)
    return f"{when.day:02d}-{MONTHS[when.month - 1]}-{when.year} {when:%H:%M:%S} {sign}{off // 60:02d}{off % 60:02d}"


def load_folder(path: Path) -> list[tuple[int, str, bytes]]:
    """(UID, file name, bytes) of every message in one Maildir folder, in UID order."""
    names = sorted(p.name for sub in ("cur", "new") if (path / sub).is_dir() for p in (path / sub).iterdir()
                   if p.is_file())
    found = {p.name: p for sub in ("cur", "new") if (path / sub).is_dir() for p in (path / sub).iterdir()}
    return [(uid, name, found[name].read_bytes()) for uid, name in enumerate(names, start=1)]


def uid_set(text: str, highest: int) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        lo, _, hi = part.partition(":")
        a = highest if lo == "*" else int(lo)
        b = a if not hi else highest if hi == "*" else int(hi)
        out.update(range(min(a, b), max(a, b) + 1))
    return out


class _Session(socketserver.StreamRequestHandler):
    def send(self, line: str) -> None:
        self.wfile.write(line.encode("utf-8") + b"\r\n")

    def handle(self) -> None:  # noqa: C901 - one IMAP session, command by command
        fake: FakeImapServer = self.server.fake  # type: ignore[attr-defined]
        self.send("* OK [CAPABILITY IMAP4rev1] fake read-only IMAP server, made-up data")
        authed, folder, held = False, None, []
        while True:
            try:
                raw = self.rfile.readline(65536)
            except (OSError, ssl.SSLError):
                return
            if not raw:
                return
            tag, _, rest = raw.decode("utf-8", "replace").rstrip("\r\n").partition(" ")
            verb, _, args = rest.partition(" ")
            verb = verb.upper()
            if verb == "UID":
                sub, _, args = args.partition(" ")
                verb = "UID " + sub.upper()
            with fake.lock:
                fake.commands.append(verb if verb == "LOGIN" else f"{verb} {args}".strip())

            if verb == "CAPABILITY":
                self.send("* CAPABILITY IMAP4rev1")
                self.send(f"{tag} OK CAPABILITY completed")
            elif verb == "NOOP":
                self.send(f"{tag} OK NOOP completed")
            elif verb == "LOGOUT":
                self.send("* BYE logging out")
                self.send(f"{tag} OK LOGOUT completed")
                return
            elif verb == "LOGIN":
                given = tokens(args)
                authed = given == [fake.user, fake.password]
                self.send(f"{tag} OK LOGIN completed" if authed else f"{tag} NO [AUTHENTICATIONFAILED] refused")
            elif verb.split(" ")[-1] in WRITES:
                fake.refuse(verb)
                self.send(f"{tag} NO [CANNOT] this server is read-only")
            elif not authed:
                self.send(f"{tag} BAD sign in first")
            elif verb == "LIST":
                for name in fake.folders():
                    self.send(f'* LIST (\\HasNoChildren) "/" "{name}"')
                self.send(f"{tag} OK LIST completed")
            elif verb == "EXAMINE":
                name = (tokens(args) or [""])[0]
                if name not in fake.folders():
                    self.send(f"{tag} NO [NONEXISTENT] no such folder")
                    continue
                folder, held = name, load_folder(fake.root / name)
                self.send("* FLAGS (\\Answered \\Flagged \\Deleted \\Seen \\Draft)")
                self.send("* OK [PERMANENTFLAGS ()] nothing can be changed")
                self.send(f"* {len(held)} EXISTS")
                self.send("* 0 RECENT")
                self.send(f"* OK [UIDVALIDITY {fake.uidvalidity.get(name, UIDVALIDITY)}] UIDs valid")
                self.send(f"* OK [UIDNEXT {len(held) + 1}] next UID")
                self.send(f"{tag} OK [{fake.examine_reply}] EXAMINE completed")
            elif folder is None:
                self.send(f"{tag} BAD no folder is open")
            elif verb == "UID SEARCH":
                if args.strip().upper() != "ALL":
                    self.send(f"{tag} BAD only UID SEARCH ALL is served")
                    continue
                self.send("* SEARCH" + "".join(f" {uid}" for uid, _, _ in held))
                self.send(f"{tag} OK SEARCH completed")
            elif verb == "UID FETCH":
                which, _, items = args.partition(" ")
                items = items.upper()
                if re.search(r"BODY\[|RFC822(?!\.SIZE)|BINARY\[", items):  # would mark the message read
                    fake.refuse(f"UID FETCH {items}")
                    self.send(f"{tag} NO [CANNOT] only PEEK is served here")
                    continue
                wanted = uid_set(which, len(held)) if held else set()
                for seq, (uid, name, data) in enumerate(held, start=1):
                    if uid in wanted:
                        self.wfile.write(self._fetch(seq, uid, name, data, items))
                self.send(f"{tag} OK FETCH completed")
            else:
                self.send(f"{tag} BAD not served here")

    @staticmethod
    def _fetch(seq: int, uid: int, name: str, data: bytes, items: str) -> bytes:
        parts = [f"UID {uid}"]
        if "FLAGS" in items:
            parts.append(f"FLAGS ({' '.join(_flags(name))})")
        if "RFC822.SIZE" in items:
            parts.append(f"RFC822.SIZE {len(data)}")
        if "INTERNALDATE" in items:
            parts.append(f'INTERNALDATE "{_internaldate(data, name)}"')
        out = f"* {seq} FETCH ({' '.join(parts)}".encode("utf-8")
        if _PEEK.search(items):
            literal = _header(data)
            out += f" BODY[HEADER] {{{len(literal)}}}\r\n".encode("utf-8") + literal
        text = _PEEK_TEXT.search(items)
        if text:
            literal, origin = data[len(_header(data)):], ""
            if text.group(1) is not None:              # a partial fetch: <offset.length> (RFC 3501 6.4.5)
                start, length = int(text.group(1)), int(text.group(2))
                literal, origin = literal[start:start + length], f"<{start}>"
            out += f" BODY[TEXT]{origin} {{{len(literal)}}}\r\n".encode("utf-8") + literal
        return out + b")\r\n"


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, handler, context: ssl.SSLContext | None):
        self.context = context
        super().__init__(address, handler)

    def get_request(self):
        sock, addr = super().get_request()
        if self.context is not None:
            sock.settimeout(10)  # a client that never finishes the handshake does not hold the server
            try:
                sock = self.context.wrap_socket(sock, server_side=True)
            except OSError:
                sock.close()
                raise
            sock.settimeout(300)
        return sock, addr

    def handle_error(self, request, client_address):  # a client that went away: nothing to tell
        pass


class FakeImapServer:
    """Serves the Maildir folders under `root` (each a folder with cur/ and new/)."""

    def __init__(self, root: str | Path, *, host: str = "127.0.0.1", port: int = 0,
                 context: ssl.SSLContext | None = None, user: str = USER, password: str = PASSWORD):
        self.root, self.host, self.port, self.context = Path(root), host, port, context
        self.user, self.password = user, password
        self.uidvalidity: dict[str, int] = {}    # a test may change one folder's
        self.examine_reply = "READ-ONLY"        # a test may make it lie (READ-WRITE)
        self.commands: list[str] = []
        self.refused: list[str] = []
        self.lock = threading.Lock()
        self._server: _Server | None = None

    def folders(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and (p / "cur").is_dir())

    def refuse(self, what: str) -> None:
        with self.lock:
            self.refused.append(what)

    def start(self) -> int:
        self._server = _Server((self.host, self.port), _Session, self.context)
        self._server.fake = self  # type: ignore[attr-defined]
        threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.port = self._server.server_address[1]
        return self.port

    def serve_forever(self) -> None:
        self._server = _Server((self.host, self.port), _Session, self.context)
        self._server.fake = self  # type: ignore[attr-defined]
        self._server.serve_forever()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()


def main(args) -> int:
    context = None
    if args.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.key)
    server = FakeImapServer(args.maildir, host=args.listen, port=args.port, context=context)
    print(f"fake-imap: serving {len(server.folders())} made-up folders read-only on port {args.port}"
          f"{' over TLS' if context else ''}", flush=True)
    server.serve_forever()
    return 0
