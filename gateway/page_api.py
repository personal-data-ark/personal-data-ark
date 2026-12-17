"""The gateway's page listener (DR-25, DR-29): the one door through which the user's own page reaches
the gateway, to answer cards, change a caller's levels or switch it, and read the log.

Only the page's server may use it, and two things say so, both required on every request:

1. **Where it listens and who may connect.** In compose the listener binds the gateway's address
   on the internal network it shares with the page's server alone (`gateway-page`, reached under
   the alias `gateway-for-page`), never the store's network where other containers sit, and it
   answers a peer only if that address is the page's server's (`page-for-gateway`, resolved again
   every 30 seconds). No caller, connector, assistant or action agent is on that network.
2. **A token made at each start**, written to a volume that the gateway and the page's server
   alone mount (`gateway-page-token`), readable by their one user (0600): `Authorization: Bearer`.

    GET   /v1/health                                    {"ok": true, "mode": "own" | "demo"}
    GET   /v1/page/cards[?state=waiting|answered|all]   cards, newest first, each read from its ticket
    GET   /v1/page/cards/<card>                        one card
    POST  /v1/page/cards/<card>/answer {"answer": "send-once" | "not-this-time", "approval"?: <the page's
                                       signature, on an action card's send-once alone (DR-68)>}
    POST  /v1/page/cards/claim                         ids of waiting cards no notice was sent for
    GET   /v1/page/domains                             each caller: kind, on/off, contract, levels;
                                                       the assistant's ask profile ({"state": free |
                                                       answering | closed | stuck, "seconds"?}); each
                                                       profile's failed deletes of Hermes's sessions
                                                       since the start ({"ask"?: N, "chat"?: N}, DR-95)
    PATCH /v1/page/callers/<id> {"levels"?: {domain: {level?, beyond?}}, "on"?: bool}
    GET   /v1/page/log[?before=N][&most=N]             log entries, newest first
    POST  /v1/page/chat {"messages": [{role, text}]}   one turn of the user's chat with the assistant
                                                       (ask.converse): {"text", "proposals", "actions", "reads",
                                                       "figures", "marked", "dates"} (code's figures, the mark
                                                       of a number no read gave: GF9, GF10; the dates asked
                                                       that no read covered: DR-383)
    GET   /v1/page/connector                           the connector (stage H): set up, its switch, a
                                                       spike close, the enrolment window's seconds left
                                                       and its pairing code (stage I's step 0), why
                                                       the last window closed early (`window_ended`),
                                                       its public address (`public_url`, Part J2)
    PATCH /v1/page/connector {"on"?: bool, "window"?: "open" | "close", "reopen"?: true,
                              "sign_out"?: true}       the kill switch, the window, a reopen after a
                                                       spike, every outside sign-in ended; logged

A level change makes a new contract version (rules.change), in force from the caller's next call
(PDA-19); a level change and a switch are logged like any crossing. Refusals are bare HTTP errors
with a short code. Nothing on this listener is reachable by a caller (PDA-1, PDA-9, PDA-38, PDA-43).

A page's server in development mode (which trusts any peer on its machine) says so on every request
(`X-Ark-Page-Dev: 1`); a gateway serving the user's own store refuses each such request but the
health check with 403 `dev-page-refused`, and the health answer carries the gateway's mode, so the page's server can
refuse to start beside it (DR-33).
"""

from __future__ import annotations

import hmac
import ipaddress
import json
import re
import socket
import sys
import threading
import time
from typing import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import psycopg

from gateway import ask, cards, outside, rules
from gateway.core import Gateway
from pda import deadlines

MAX_BODY = 16_384
MAX_CHAT_BODY = 120_000      # a chat's turns (ask.MOST_MESSAGES of ask.MOST_MESSAGE characters at most)
SOCKET_TIMEOUT = 15
MAX_CONNECTIONS = 8          # requests served at once, chats apart
CHAT_SLOTS = deadlines.CHAT_SLOTS   # chats served at once (one answering, one waiting); more: 409 busy
PEER_TTL = 30
PAGE_PEER = "page-for-gateway"
_CARD = re.compile(r"^/v1/page/cards/(c-[A-Za-z0-9_-]{16,40})(/answer)?$")
_CALLER = re.compile(r"^/v1/page/callers/([a-z][a-z0-9_-]{0,31})$")
ANSWERS = {"send-once": True, "not-this-time": False}
DEV_HEADER = "X-Ark-Page-Dev"


def _plain(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return address
    return str(getattr(ip, "ipv4_mapped", None) or ip)


def bind_address(name: str, resolver: Callable = socket.gethostbyname) -> str:
    """The address to bind: a literal address as given, else what a name (the gateway's alias on
    the page's network) resolves to, which is the gateway's address on that network alone."""
    try:
        ipaddress.ip_address(name)
        return name
    except ValueError:
        return resolver(name)


class PageListener(ThreadingHTTPServer):
    daemon_threads = True
    handler = None               # the request handler; another listener of the same shape names its own

    def __init__(self, address, gateway: Gateway, token: str, *, trusted_peers=(PAGE_PEER,), mode: str = "own",
                 resolver: Callable = lambda name: [i[4][0] for i in socket.getaddrinfo(name, None)]):
        if mode not in ("own", "demo"):
            raise ValueError("gateway: the page listener's mode must be own or demo")
        self.gateway, self.token, self.trusted_peers, self.resolver = gateway, token, tuple(trusted_peers), resolver
        self.mode = mode
        self._peers: tuple[float, frozenset[str]] = (0.0, frozenset())
        self._lock = threading.Lock()
        # A chat holds its connection for minutes: chats have slots of their own on top, so the
        # Approvals, Domains and Log pages are answered whatever the chats do.
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS + CHAT_SLOTS)
        self.chats = threading.BoundedSemaphore(CHAT_SLOTS)
        super().__init__(address, self.handler or _Handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request, client_address):
        sys.stderr.write(f"gateway: page connection ended ({type(sys.exc_info()[1]).__name__})\n")

    def trusted(self, peer: str) -> bool:
        address = _plain(peer)
        with self._lock:
            when, known = self._peers
            if time.monotonic() - when > PEER_TTL or address not in known:
                found = set()
                for name in self.trusted_peers:
                    try:
                        found.update(_plain(a) for a in ([name] if _is_address(name) else self.resolver(name)))
                    except OSError:
                        continue
                self._peers = (time.monotonic(), frozenset(found))
                known = self._peers[1]
        return address in known


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


class _Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


class _Handler(BaseHTTPRequestHandler):
    server: PageListener
    server_version = "ark-gateway"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT

    def log_message(self, fmt, *args):  # the method and path's shape only
        path = re.sub(r"/(c|t)-[A-Za-z0-9_-]+", r"/\1-...", urlsplit(self.path).path)[:60]
        sys.stderr.write(f"gateway: page {self.command} {path} {args[1] if len(args) > 1 else ''}\n")

    def _reply(self, status: int, data) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _body(self, most: int = MAX_BODY) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise _Refused(400, "bad-request") from None
        if length > most:
            raise _Refused(413, "too-large")
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise _Refused(400, "bad-json") from None
        if not isinstance(body, dict):
            raise _Refused(400, "bad-request")
        return body

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")

    def _handle(self, method: str) -> None:
        try:
            if not self.server.trusted(self.client_address[0]):
                raise _Refused(403, "not-the-page")
            given = self.headers.get("Authorization") or ""
            if not (given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), self.server.token.encode())):
                raise _Refused(401, "no-token")
            if (self.headers.get(DEV_HEADER) is not None and self.server.mode != "demo"
                    and urlsplit(self.path).path != "/v1/health"):
                # A development page trusts any peer on its machine: never the user's own store (DR-33).
                raise _Refused(403, "dev-page-refused")
            self._route(method, urlsplit(self.path))
        except _Refused as exc:
            self._reply(exc.status, {"error": exc.code})
        except Exception as exc:  # noqa: BLE001 - the kind alone
            sys.stderr.write(f"gateway: page request failed ({type(exc).__name__})\n")
            self._reply(503, {"error": "unavailable"})

    def _route(self, method: str, url) -> None:
        gateway = self.server.gateway
        path, query = url.path, parse_qs(url.query)
        now = gateway.config.clock()
        log = gateway.config.log
        if path == "/v1/health" and method == "GET":
            return self._reply(200, {"ok": True, "mode": self.server.mode})
        if path == "/v1/page/cards" and method == "GET":
            state = query.get("state", ["all"])[0]
            if state not in ("waiting", "answered", "all"):
                raise _Refused(400, "bad-request")
            with gateway.config.connect() as conn:
                found = cards.listing(conn, waiting={"waiting": True, "answered": False, "all": None}[state])
            return self._reply(200, {"cards": found})
        if path == "/v1/page/cards/claim" and method == "POST":
            self._body()
            with gateway.config.connect() as conn:
                return self._reply(200, {"cards": cards.claim_for_notice(conn, now)})
        match = _CARD.match(path)
        if match and method == "GET" and not match.group(2):
            with gateway.config.connect() as conn:
                found = cards.view(conn, match.group(1))
            if found is None:
                raise _Refused(404, "not-found")
            return self._reply(200, found)
        if match and method == "POST" and match.group(2):
            body = self._body()
            choice = body.get("answer")
            # Do it once on an action card carries the page's signature of it (DR-68); nothing else does.
            if choice not in ANSWERS or not set(body) <= {"answer", "approval"} \
                    or ("approval" in body and choice != "send-once"):
                raise _Refused(400, "bad-request")
            try:
                with gateway.config.connect() as conn:
                    found = cards.answer(conn, match.group(1), ANSWERS[choice], now, log, approval=body.get("approval"))
            except cards.CardError as exc:
                status = {"not-found": 404, "unsigned": 400}.get(exc.code, 409)
                raise _Refused(status, exc.code) from None
            if found.get("kind") == "consent" and hasattr(gateway, "window"):
                gateway.window.close()     # a sign-in allowed or not: the window it came through closes
            return self._reply(200, found)
        if path == "/v1/page/domains" and method == "GET":
            with gateway.config.connect() as conn:
                found = domains(conn, gateway=gateway)
            # The assistant's ask profile as it stands: closed after a question, or stuck (DR-39); and
            # the deletes of Hermes's sessions that failed for good since the gateway started (DR-95).
            return self._reply(200, {**found, "ask": gateway.leases.state("ask"),
                                     "failed_deletes": ask.failed_deletes(gateway.config)})
        match = _CALLER.match(path)
        if match and method == "PATCH":
            return self._reply(200, self._change(match.group(1), self._body(), now, log))
        if path == "/v1/page/chat" and method == "POST":
            body = self._body(MAX_CHAT_BODY)
            if set(body) != {"messages"}:
                raise _Refused(400, "bad-request")
            if not self.server.chats.acquire(blocking=False):
                raise _Refused(409, "busy")
            try:
                return self._reply(200, ask.converse(gateway, body["messages"]))
            except ValueError:
                raise _Refused(400, "bad-request") from None
            except ask.ChatUnavailable as exc:
                raise _Refused(409 if exc.code == "busy" else 503, exc.code) from None
            finally:
                self.server.chats.release()
        if path == "/v1/page/connector" and method == "GET":
            with gateway.config.connect() as conn:
                return self._reply(200, connector(conn, gateway))
        if path == "/v1/page/connector" and method == "PATCH":
            return self._reply(200, self._connector(self._body(), now, log))
        if path == "/v1/page/log" and method == "GET":
            try:
                before = int(query["before"][0]) if "before" in query else None
                most = int(query.get("most", ["50"])[0])
            except ValueError:
                raise _Refused(400, "bad-request") from None
            with gateway.config.connect() as conn:
                return self._reply(200, {"entries": log_entries(conn, before=before, most=most)})
        raise _Refused(404, "not-found")

    def _connector(self, body: dict, now, log) -> dict:
        """The user's own controls for the connector (DR-42, DR-44): each change logged."""
        allowed = {"on": bool, "window": str, "reopen": bool, "sign_out": bool}
        if not body or set(body) - set(allowed) or not all(isinstance(body[k], allowed[k]) for k in body):
            raise _Refused(400, "bad-request")
        if (body.get("window") not in (None, "open", "close") or body.get("reopen") is False
                or body.get("sign_out") is False):
            raise _Refused(400, "bad-request")
        gateway = self.server.gateway
        with gateway.config.connect() as conn:
            if "on" in body:
                outside.switch(conn, body["on"], now, log)
            if body.get("reopen"):
                outside.reopen(conn, now, log)
            if body.get("sign_out"):
                outside.sign_out(conn, now, log)
            if "window" in body:
                if body["window"] == "open" and not outside.is_open(conn):
                    raise _Refused(409, "closed")               # no sign-in while the door is shut
                log(conn, outside.entry(now, "window-" + body["window"], {}))
            conn.commit()
            if body.get("window") == "open":
                gateway.window.open()
            elif body.get("window") == "close":
                gateway.window.close()
            return connector(conn, gateway)

    def _change(self, caller: str, body: dict, now, log) -> dict:
        levels, on = body.get("levels"), body.get("on")
        if set(body) - {"levels", "on"} or (levels is None and on is None):
            raise _Refused(400, "bad-request")
        if levels is not None and (not isinstance(levels, dict) or not all(
                isinstance(r, dict) and set(r) <= {"level", "beyond"} and all(isinstance(v, str) for v in r.values())
                for r in levels.values())):
            raise _Refused(400, "bad-request")
        if on is not None and not isinstance(on, bool):
            raise _Refused(400, "bad-request")
        gateway = self.server.gateway
        try:
            with gateway.config.connect() as conn:
                if rules.contract(conn, caller) is None:
                    raise _Refused(404, "not-found")
                if levels:
                    closed = []
                    rules.change(conn, caller, levels=levels, now=now, closed=closed)
                    found = rules.contract(conn, caller)
                    rule = "; ".join(f"{d}: {lv}, beyond {bd}" for d, (lv, bd) in found.levels.items())
                    log(conn, _entry(now, caller, found.name, "levels", "changed", rule, {"levels": levels}))
                    for each in closed:     # a domain lowered to none: its waiting cards declined with it (DR-391)
                        entry = _entry(now, caller, found.name, "card", "declined", f"{each['domain']}: none",
                                       {"card": each["card"], "answer": "level none"})
                        log(conn, {**entry, "domain": each["domain"], "ticket_id": each["ticket"]})
                if on is not None:
                    rules.switch(conn, caller, on)
                    found = rules.contract(conn, caller)
                    log(conn, _entry(now, caller, found.name, "switch", "on" if on else "off", None, {}))
                conn.commit()
                return domains(conn, only=caller)["callers"][0]
        except rules.RuleError:
            raise _Refused(400, "bad-request") from None
        except psycopg.errors.CheckViolation:
            # a store made before the level none, not migrated yet (DR-391): said, never a crash
            raise _Refused(409, "migrate-needed") from None


def _entry(now, caller, contract, tool, status, rule, crossed) -> dict:
    return {"at": now, "caller_id": caller, "contract": contract, "session_id": None, "tool": tool, "domain": None,
            "purpose": None, "question": None, "status": status, "reason": None, "rule": rule, "level": None,
            "ticket_id": None, "crossed": crossed}


def connector(conn, gateway) -> dict:
    """The connector as the page shows it: whether this gateway serves it (`set_up`), the switch,
    a spike close, the enrolment window's seconds left and its pairing code (shown to the user, who
    types it on the sign-in page), why the last window closed before its time (`window_ended`:
    "wrong-codes" when wrong pairing codes closed it, else null), when every sign-in was last ended,
    and the connector's public address from the settings (`public_url`, null while it has none: the
    page's "Connect your actual AI" guide shows it to copy; read only, DR-57)."""
    found = outside.state(conn)
    return {"set_up": bool(getattr(gateway, "connector_set_up", False)), "switch": found["on"],
            "closed": found["closed"], "refused": found["refused"],
            "window": gateway.window.left() if hasattr(gateway, "window") else 0,
            "pairing": gateway.window.pairing() if hasattr(gateway, "window") else None,
            "window_ended": gateway.window.ended() if hasattr(gateway, "window") else None,
            "window_seconds": outside.WINDOW_S, "signed_out_at": found["signed_out_at"],
            "public_url": getattr(gateway, "connector_public_url", None)}


def domains(conn, only: str | None = None, gateway=None) -> dict:
    """Every caller (or one) with its contract in force: what it may see of each domain, and the
    connector's switch as it stands (stage H)."""
    ids = [r[0] for r in conn.execute("select caller_id from gateway.callers order by caller_id").fetchall()
           if only is None or r[0] == only]
    callers = []
    for caller in ids:
        found = rules.contract(conn, caller)
        if found is None:
            continue
        callers.append({"caller": caller, "kind": found.kind, "on": found.is_on, "contract": found.name,
                        "levels": {d: {"level": lv, "beyond": bd} for d, (lv, bd) in found.levels.items()}})
    found = connector(conn, gateway) if gateway is not None else {"set_up": False, "switch": None}
    return {"callers": callers, "connector": found}


LOG_FIELDS = ("log_id", "at", "caller_id", "contract", "tool", "domain", "purpose", "question", "status", "reason",
              "rule", "level", "ticket_id", "crossed")


def log_entries(conn, *, before: int | None = None, most: int = 50) -> list[dict]:
    """Log entries newest first, `most` at a time (at most 200), before a log id when given."""
    most = min(max(most, 1), 200)
    rows = conn.execute(
        f"select {', '.join(LOG_FIELDS)} from gateway.log where (%s::bigint is null or log_id < %s) "  # nosec B608  # the column list is the module's own constant; every value is a bound parameter
        "order by log_id desc limit %s", (before, before, most)).fetchall()
    out = []
    for row in rows:
        entry = dict(zip(LOG_FIELDS, row))
        entry["at"] = entry["at"].isoformat()
        crossed = entry["crossed"] if isinstance(entry["crossed"], dict) else json.loads(entry["crossed"] or "{}")
        entry["crossed"] = {k: crossed[k] for k in ("text", "records", "total", "page", "removed", "held", "names",
                                                    "markers", "marked", "placeholders",
                                                    "arguments", "card", "answer", "levels", "via", "door", "sign_in", "address", "switch",
                                                    "spike") if k in crossed}
        out.append(entry)
    return out

