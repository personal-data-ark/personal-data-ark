"""The page's server: the built page and its JSON API, for the one owner the settings name.

Standard library only (`http.server`, DR-22). It listens on its address on the internal network
it shares with the page's sidecar alone (compose: `--listen page-for-sidecar`, its alias there; round 1
review, infrastructure L4: from its other networks nothing reaches its port) and publishes no port; `tailscale serve` in the sidecar (deploy/
compose.page-tailnet.yaml) carries the page to the user's tailnet and sets the
`Tailscale-User-Login` header to the signed-in tailnet user making each request, replacing any
such header the client sent. So the header is believed only on a request that comes from the
sidecar itself, and every request is refused unless all of these hold:

1. it comes from a trusted peer: an address the sidecar's name resolves to (`page-sidecar`), or,
   for the dev override alone, any peer (`--dev`, which only the demo's page may use);
2. it names a host the page answers to: the sidecar's tailnet name (`page.hosts`, else
   `<tunnel.page_hostname>.<tailnet>.ts.net`), or in development `127.0.0.1:<port>` and
   `localhost:<port>` alone, so a website that rebinds its own name to this machine is refused;
3. it carries exactly one `Tailscale-User-Login` header (none: 401), and
4. that login is the owner's, compared without ASCII case (`page.owner_login`; anyone else, a
   login that is not ASCII, or no owner set: 403).

Each connection has a socket timeout and a deadline, and at most MAX_CONNECTIONS are served at
once (others are closed at once), so a peer cannot hold the server's threads open.

A request that changes something (POST, PATCH) must also be JSON and carry the page's own
header (`X-Ark-Request: page`), which a form on another site cannot send, and its Origin and
Sec-Fetch-Site, when given, must say it came from this page: the sidecar signs in the device,
so a hostile page open in the owner's browser must not be able to write through it.

The demo page (`--demo-local`, deploy/compose.page-demo.yaml; docs/designs/install.md, section 4.2) is
development mode with the demo's gateway: the made-up life alone, any peer on this machine trusted, the
loopback names alone, and the gateway reached as a development page's (which a gateway serving the user's
own store refuses, DR-33). A browser sends no identity header, so a request with none is the demo's fixed
owner (`demo-owner`); any identity header but that one is refused, and every change must carry an Origin,
one of the page's own (DR-191).

API:
    GET   /api/session              the owner, the display names, the page's "today", the mode
    GET   /api/errands[?state=S]    every errand (or those in state S)
    POST  /api/errands              {title, notes?, due_on?}: a new open errand
    PATCH /api/errands/<id>         {title?, notes?, due_on?, state?}: an edit, a tick, an untick
    GET   /api/cards[?state=S]      approval cards (waiting, answered, all), from the gateway
    GET   /api/cards/<card>         one card (the page opens at it from a notification)
    POST  /api/cards/<card>/answer  {answer: send-once | not-this-time, hash?}: the owner's one answer; on
                                    an action card, Do it once carries the hash the card showed, and this
                                    server signs it with the page's own key (web/approvals.py, DR-68)
    GET   /api/domains              each caller's levels per domain; the connector's switch
    PATCH /api/callers/<id>         {levels?: {domain: {level?, beyond?}}, on?}: a level change, a switch
    GET   /api/connector            the connector (stage H): its switch, a spike close, the enrolment window,
                                    its public address (Part J2's guide shows it)
    PATCH /api/connector            {on?, window?: open | close, reopen?, sign_out?}: the owner's controls
    GET   /api/log[?before=N]       the log, newest first
    POST  /api/chat                 {messages: [{role, text}]}: one turn of the chat with the assistant,
                                    through the gateway (which holds the assistant): {text, proposals}
    GET   /api/vm                   the action agent's VM (stage J): its state, an action under way, the last outcome
    POST  /api/vm                   {action: start | stop | rebuild}: passed to the VM's controller (web/vm.py)
    GET   /api/quality              model quality's report card: grades, ranges, bands, the trend, the setup and
                                    the canary, from the night's cards (web/quality.py); never an answer's words
    GET   /api/push                 whether notifications are set up, and the push key to subscribe with
    POST  /api/push/subscribe       {endpoint, keys: {p256dh, auth}}: this device's subscription
    POST  /api/push/unsubscribe     {endpoint}

Cards, domains and the log are the gateway's: the server passes each request on to the gateway's
page listener (web/gateway_client.py) and the gateway's answer back, after the same gate as
every other request, so only the owner, from the page itself, answers a card (PDA-38).
    GET   /manifest.webmanifest     the installable page's manifest, named from the names file
    GET   /, /assets/..., /icons/..., /sw.js     the built page (web/app/dist)
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import json
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from pda import deadlines
from web import approvals, errands
from web.gateway_client import GatewayError
from web.notices import Invalid as BadSubscription

IDENTITY_HEADER = "Tailscale-User-Login"
REQUEST_HEADER = "X-Ark-Request"      # the page's own header on every write
REQUEST_VALUE = "page"
MOCK_AI_NAME = "Mock AI"               # how the demo page names the caller the mock AI signs in as (DR-396)
MOCK_AI_CALLER = "claude"              # demo.narrate.CALLER, held equal by a test
DEMO_OWNER = "demo-owner"             # the demo page's fixed owner (--demo-local): a request with no identity header
MAX_BODY = 16_384
SOCKET_TIMEOUT = 10                   # seconds a connection may stay silent
CONNECTION_DEADLINE = 60              # seconds a connection may last, whatever it sends
CHAT_DEADLINE = deadlines.PAGE_CHAT_DEADLINE   # a chat's answer (a local model), once its request is read
CHAT_TIMEOUT = deadlines.PAGE_CHAT_WAIT          # how long the page waits for the gateway's chat answer
MAX_CHAT_BODY = 100_000               # a chat's turns (20 of 2,000 characters at most)
DRAIN_MOST = MAX_CHAT_BODY            # a refused request's unread body, read and dropped up to this much (DR-304)
_deadline = threading.local()         # the handler's own connection deadline, for a chat to extend
MAX_CONNECTIONS = 32                  # connections served at once; more are closed unanswered
PEER_TTL = 30                         # seconds a resolved sidecar address is kept
DEMO_PEER_GATEWAY = "gateway"         # the demo page's peer: the gateway of the network it listens on (DR-195)
DIST = Path(__file__).resolve().parent / "app" / "dist"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
         ".json": "application/json", ".webmanifest": "application/manifest+json", ".ico": "image/x-icon",
         ".txt": "text/plain; charset=utf-8", ".woff2": "font/woff2"}
SECURITY_HEADERS = {
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                "connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; "
                                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_ERRAND = re.compile(r"^/api/errands/(\d{1,12})$")
_CARD = re.compile(r"^/api/cards/(c-[A-Za-z0-9_-]{16,40})(/answer)?$")
_CALLER = re.compile(r"^/api/callers/([a-z][a-z0-9_-]{0,31})$")
GATEWAY_WORDS = {"no-gateway": "the page cannot reach the gateway just now", "answered": "this card was answered already",
                 "lapsed": "this card lapsed before it was answered", "not-found": "no such card or caller",
                 "bad-request": "the gateway could not take that change",
                 "migrate-needed": ("the data store was made before the level None: run python -m store migrate, "
                                    "then choose it again"),
                 "no-assistant": "the assistant is not set up (deploy/README.md, \"The assistant\")",
                 "assistant-unavailable": "the assistant could not answer just now",
                 "busy": "the assistant is answering something else; try again in a minute",
                 "closed": "the connector is switched off or closed: turn it on or reopen it first",
                 "unsigned": "an action is approved on its card alone, with the hash the card shows",
                 "changed": "the action is not the one this page showed you: look at its card again",
                 "no-approval-key": "this page has no key to sign an approval with (its volume is not mounted)",
                 "lapse": "the action's lapse is past, or further ahead than the gateway gives a card: it is not signed"}
VM_WORDS = {"no-controller": "the VM's controller is not running on the computer (python -m action_agent host)",
            "busy": "the VM is already being started, stopped or rebuilt"}
NOT_BUILT = ("<!doctype html><meta charset='utf-8'><title>{title}</title><p>{title}: the page is not built "
             "yet. Run <code>npm ci</code> and <code>npm run build</code> in <code>web/app</code>, then reload.</p>")


@dataclass
class Config:
    owner: str | None                       # the one login admitted; None: nobody
    names: dict                              # display names the page shows (the names file, through pda.names)
    connect: Callable                        # a new connection to the store's database for this mode
    mode: str = "own"                        # own | demo
    today: str | None = None                 # ISO date, or None: the page uses the device's own date
    trusted_peers: tuple[str, ...] = ("page-sidecar",)
    dev: bool = False                        # the dev override: any peer (the developer sends the header); demo only
    hosts: tuple[str, ...] = ()              # the Host values answered (a `*` stands for one label); none: nobody
    dist: Path = DIST
    resolver: Callable = field(default=lambda name: [i[4][0] for i in socket.getaddrinfo(name, None)])
    gateway: object | None = None            # web.gateway_client.GatewayClient: cards, levels, the log
    push_key: str | None = None              # the VAPID public key a device subscribes with; None: no push
    subscriptions: object | None = None      # web.notices.Subscriptions, on the volume the push sender reads
    vm: object | None = None                 # web.vm.VmControl: the action agent's VM, through its controller
    approver: object | None = None           # web.approvals.Signer: signs the owner's Do it once on an action card
    clock: Callable = field(default=lambda: dt.datetime.now(dt.timezone.utc))   # what an action's lapse is checked against
    quality_dir: Path | None = None          # model quality's cards: the read-only mount, or the demo's shipped card
    model: str | None = None                 # the model the settings run: the demo's shipped card is compared with it
    demo_local: bool = False                 # the demo page: development's rules, the demo's gateway, DEMO_OWNER
    demo_peer: str = DEMO_PEER_GATEWAY       # the demo page's one peer: its network's gateway, or an address (DR-195)
    routes: Path | None = None               # the route table the demo peer comes from (default: /proc/net/route)


class PageServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, config: Config):
        if config.dev and config.mode != "demo":
            raise ValueError("page: development mode serves the made-up life alone (--mode demo)")
        if config.dev and config.gateway is not None and not getattr(config.gateway, "dev", False):
            # Its every request must say it comes from a development page, which a gateway serving
            # the user's own store refuses (DR-33).
            raise ValueError("page: development mode reaches the gateway only as a development page")
        if config.demo_local:
            # The demo page (DR-191): development mode in front of the made-up life, with the demo's gateway
            # and its fixed owner, and never the action agent VM's link.
            if not config.dev or config.mode != "demo":
                raise ValueError("page: the demo page is development mode on the made-up life alone (--mode demo)")
            if config.gateway is None:
                raise ValueError("page: the demo page needs the demo's gateway (--gateway)")
            if config.owner != DEMO_OWNER or config.vm is not None:
                raise ValueError("page: the demo page admits the demo's owner alone, and never the VM's link")
            if not getattr(config.gateway, "on_link", False):
                # Its ordinary network asks the outside for a name Docker does not hold (DR-193).
                raise ValueError("page: the demo page reaches its gateway only on its own networks (on_link, DR-193)")
            if config.demo_peer != DEMO_PEER_GATEWAY and not _peer_address(config.demo_peer):
                raise ValueError("page: the demo page's peer is `gateway` or one address (PDA_PAGE_DEMO_PEER, DR-195)")
        self.config = config
        self._peers: tuple[float, frozenset[str]] = (0.0, frozenset())
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(address, Handler)
        # The demo page's one peer, worked out once from the address it is bound to; None: nobody (DR-195).
        self.demo_peer = (demo_peer_address(self.server_address[0], config.demo_peer, routes=config.routes)
                          if config.demo_local else None)

    def process_request(self, request, client_address):
        """Serve a connection in its own thread while a slot is free; otherwise close it at once."""
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def handle_error(self, request, client_address):  # the kind alone (a connection cut at its deadline)
        sys.stderr.write(f"page: connection ended ({type(sys.exc_info()[1]).__name__})\n")

    def process_request_thread(self, request, client_address):
        # The deadline shuts the socket down, which ends any read the handler is blocked in.
        timer = threading.Timer(CONNECTION_DEADLINE, _shut, (request,))
        timer.daemon = True
        timer.start()
        _deadline.timer, _deadline.request = timer, request
        try:
            super().process_request_thread(request, client_address)
        finally:
            _deadline.timer.cancel()
            self._slots.release()

    def trusted(self, peer: str) -> bool:
        """Whether a request from `peer` may be believed: it comes from the sidecar (the demo page: from its
        published port, DR-195)."""
        if self.config.demo_local:
            return self.demo_peer is not None and _plain(peer) == self.demo_peer
        if self.config.dev:
            return True
        address = _plain(peer)
        with self._lock:
            when, known = self._peers
            if time.monotonic() - when > PEER_TTL or address not in known:
                found = set()
                for name in self.config.trusted_peers:
                    try:
                        found.update(_plain(a) for a in ([name] if _is_address(name) else self.config.resolver(name)))
                    except OSError:
                        continue  # the sidecar is not up: nobody is trusted
                self._peers = (time.monotonic(), frozenset(found))
                known = self._peers[1]
        return address in known


def _peer_address(text: str) -> str | None:
    """One address a demo page's peer may be given as (not unspecified, not multicast), plain; None otherwise."""
    try:
        ip = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    if ip.is_unspecified or ip.is_multicast:
        return None
    return _plain(str(ip))


def demo_peer_address(bound: str, setting: str = DEMO_PEER_GATEWAY, *, routes: Path | None = None,
                      routes6: Path | None = None) -> str | None:
    """The one peer the demo page answers (DR-195): an address given (`setting`, from PDA_PAGE_DEMO_PEER), or by
    default the gateway of the one network the page is bound on, its first address, as Docker gives it (where
    docker-proxy, or the masquerade of a port published on loopback, connects from), read from the container's own
    route tables (`store.db.connected_networks`, as DR-193 reads them). None, so every peer is refused, where it
    cannot be told: no route table, an address bound on no network or on more than one, a network with no room."""
    if setting != DEMO_PEER_GATEWAY:
        return _peer_address(setting)
    from store.db import ROUTES, connected_networks

    try:
        address = ipaddress.ip_address(_plain(bound))
    except ValueError:
        return None
    if address.is_unspecified:
        return None                      # bound on every address: no one network to take a gateway from
    networks = connected_networks(routes or ROUTES, routes6)
    home = [n for n in networks or () if n.version == address.version and address in n]
    if len(home) != 1 or home[0].num_addresses < 4:
        return None
    gateway = home[0].network_address + 1
    return None if gateway == address else str(gateway)


def extend_deadline(seconds: float) -> None:
    """This connection's deadline, from now: a chat's request is read whole before it is extended,
    so a slow sender gains nothing; only the wait for the assistant's answer is longer."""
    timer = getattr(_deadline, "timer", None)
    if timer is None:
        return
    timer.cancel()
    _deadline.timer = threading.Timer(seconds, _shut, (_deadline.request,))
    _deadline.timer.daemon = True
    _deadline.timer.start()


def _shut(sock) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def host_allowed(host: str | None, allowed: tuple[str, ...]) -> bool:
    """Whether a Host value (`name[:port]`, without case) is one the page answers to. A `*` in an
    allowed entry stands for one label of letters, digits and '-'; `:443` is the same as none."""
    if not host or not host.isascii():
        return False
    host = host.strip().lower()
    if host.endswith(":443"):
        host = host[:-4]
    for entry in allowed:
        entry = entry.lower()
        if entry.endswith(":443"):
            entry = entry[:-4]
        if host == entry:
            return True
        if "*" in entry:
            pattern = "^" + "[a-z0-9-]+".join(re.escape(part) for part in entry.split("*")) + "$"
            if re.match(pattern, host):
                return True
    return False


def same_login(login: str, owner: str) -> bool:
    """Logins compare without ASCII case alone; one that is not ASCII never matches (Unicode case
    folding would make the Kelvin sign a 'k')."""
    return login.isascii() and owner.isascii() and login.lower() == owner.lower()


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def _plain(address: str) -> str:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return address
    mapped = getattr(ip, "ipv4_mapped", None)
    return str(mapped or ip)


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field


class Handler(BaseHTTPRequestHandler):
    server: PageServer
    server_version = "ark-page"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT

    # --- the gate --------------------------------------------------------------------------------

    def _admit(self) -> str:
        """The owner's login, or Refused: from the sidecar, with one identity header, the owner's."""
        config = self.server.config
        if not self.server.trusted(self.client_address[0]):
            if config.demo_local:
                # Before anything else: a machine on the LAN routed to the container's address, another container.
                sys.stderr.write(f"page: refused a peer off the published port ({_plain(self.client_address[0])})\n")
                raise Refused(403, "not-the-published-port",
                              "this demo page answers its published port on 127.0.0.1 alone")
            raise Refused(403, "not-through-the-sidecar", "this page answers its sidecar alone")
        if not self._host_allowed():
            raise Refused(403, "not-this-host", "this page answers its own address alone")
        logins = self.headers.get_all(IDENTITY_HEADER) or []
        if config.demo_local:
            # No identity header is the demo's owner; any other identity, two, or an empty one is refused.
            if logins and (len(logins) != 1 or not same_login(logins[0].strip(), DEMO_OWNER)):
                raise Refused(403, "not-the-owner", "this demo page admits the demo's owner alone")
            return DEMO_OWNER
        if not logins or not logins[0].strip():
            raise Refused(401, "no-identity", "sign in to your tailnet to open this page")
        if len(logins) != 1:
            raise Refused(403, "not-the-owner", "this page admits its owner alone")
        if config.owner is None:
            raise Refused(403, "no-owner-set", "no owner is set: put your tailnet login in page.owner_login")
        if not same_login(logins[0].strip(), config.owner):
            raise Refused(403, "not-the-owner", "this page admits its owner alone")
        return config.owner

    def _host_allowed(self) -> bool:
        """The address the request was sent to is one of the page's own: the one Host header must
        be on the allow list, and an X-Forwarded-Host, when sent, must be one header and on the
        list too. `tailscale serve` keeps the browser's Host and sets X-Forwarded-Host to it,
        replacing any the browser sent (its reverse proxy: `r.Out.Host = r.In.Host` and
        `Header.Set("X-Forwarded-Host", r.In.Host)`), so both name the tailnet address."""
        allowed = self.server.config.hosts
        hosts = self.headers.get_all("Host") or []
        forwarded = self.headers.get_all("X-Forwarded-Host") or []
        if len(hosts) != 1 or len(forwarded) > 1 or not host_allowed(hosts[0], allowed):
            return False
        return not forwarded or host_allowed(forwarded[0], allowed)

    def _check_write(self) -> None:
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise Refused(415, "json-only", "send JSON")
        if self.headers.get(REQUEST_HEADER) != REQUEST_VALUE:
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site not in ("same-origin", "none"):
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")
        # The Origin, when sent, must name one of the page's own addresses (the same allow list as
        # the Host: never whatever Host the request claims).
        origin = self.headers.get("Origin")
        if origin is None and self.server.config.demo_local:
            # The demo page trusts any peer: a change must say where it came from (a browser always does).
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")
        if origin is not None and not host_allowed(urlsplit(origin).netloc, self.server.config.hosts):
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")

    def _body(self, most: int = MAX_BODY, field: str | None = None) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise Refused(400, "bad-request", "a body of unknown length") from None
        if length > most:
            raise Refused(413, "too-large", f"a body of at most {most} bytes")
        raw = self.rfile.read(length) if length > 0 else b""
        self._body_read = True
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise Refused(400, "bad-json", "the body is not JSON") from None
        if not isinstance(body, dict):      # every write takes an object (R1: a list here was a 500)
            raise Refused(400, "bad-json", "the body is not a JSON object", field)
        return body

    # --- answers ---------------------------------------------------------------------------------

    def _send(self, status: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _refuse(self, exc: Refused) -> None:
        self.close_connection = True  # a body left unread must not be taken for the next request
        self._drain()
        body = {"error": exc.code, "message": exc.message}
        if exc.field:
            body["field"] = exc.field
        self._json(exc.status, body)

    def log_message(self, fmt, *args):  # the method and path only: never a login, a header or a body
        sys.stderr.write(f"page: {self.command} {urlsplit(self.path).path} {args[1] if len(args) > 1 else ''}\n")

    # --- routes ----------------------------------------------------------------------------------

    def do_GET(self):
        self._handle("GET")

    def do_HEAD(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PATCH(self):
        self._handle("PATCH")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _drain(self) -> None:
        """A refusal sent before the request's body was read: the body is read and dropped first (DRAIN_MOST at
        most), since a socket closed with bytes unread sends a reset, which can reach the client before it has
        read the answer (WinError 10053 on Windows: a refused write lost about one time in four; DR-304). A
        larger body, or one that does not come, is left: the connection is closed after the answer as before."""
        if getattr(self, "_body_read", True):
            return
        self._body_read = True
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return
        if 0 < length <= DRAIN_MOST:
            try:
                self.rfile.read(length)
            except OSError:
                pass

    def _handle(self, method: str) -> None:
        self._body_read = False
        try:
            self._admit()
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                self._api(method, path)
            elif method == "GET":
                self._static(path)
            else:
                raise Refused(405, "not-allowed", "not here")
        except Refused as exc:
            if exc.status != 404:
                sys.stderr.write(f"page: refused {self.command} ({exc.code})\n")
            self._refuse(exc)
        except Exception as exc:  # noqa: BLE001 - the kind alone: never a record's words
            sys.stderr.write(f"page: {self.command} failed ({type(exc).__name__})\n")
            self._json(500, {"error": "failed", "message": "the page's server could not do that"})

    def _api(self, method: str, path: str) -> None:
        config = self.server.config
        if path == "/api/session" and method == "GET":
            return self._json(200, {"owner": config.owner, "names": config.names, "today": config.today,
                                    "mode": config.mode})
        # Each answer is sent after its connection's block has ended, so a write is committed
        # before the page hears it succeeded.
        if path == "/api/errands" and method == "GET":
            state = parse_qs(urlsplit(self.path).query).get("state", [None])[0]
            with config.connect() as conn:
                try:
                    found = errands.list_errands(conn, state)
                except errands.Invalid as exc:
                    raise Refused(400, "invalid", str(exc), exc.field) from None
            return self._json(200, {"errands": found})
        if path == "/api/errands" and method == "POST":
            self._check_write()
            body = self._body()
            with config.connect() as conn:
                try:
                    made = errands.add(conn, body)
                except errands.Invalid as exc:
                    raise Refused(400, "invalid", str(exc), exc.field) from None
            return self._json(201, made)
        match = _ERRAND.match(path)
        if match and method == "PATCH":
            self._check_write()
            body = self._body()
            with config.connect() as conn:
                try:
                    found = errands.update(conn, int(match.group(1)), body)
                except errands.Invalid as exc:
                    raise Refused(400, "invalid", str(exc), exc.field) from None
            if found is None:
                raise Refused(404, "not-found", "no such errand")
            return self._json(200, found)
        if match or path == "/api/errands":
            raise Refused(405, "not-allowed", "not with this method")
        if path == "/api/push" or path.startswith("/api/push/"):
            return self._push(method, path)
        if path == "/api/vm":
            return self._vm(method)
        if path == "/api/quality":
            return self._quality(method)
        return self._gateway(method, path)

    def _quality(self, method: str) -> None:
        """Model quality's report card (DR-155): read from its folder alone, nothing of the gateway or the store;
        fixed words on any failure."""
        from web import quality

        if method != "GET":
            raise Refused(405, "not-allowed", "not with this method")
        config = self.server.config
        folder = config.quality_dir or quality.folder_for(config.mode, model=config.model)
        try:
            return self._json(200, quality.view(folder, demo=config.mode == "demo", model=config.model))
        except quality.Unreadable as exc:
            sys.stderr.write(f"page: model quality could not be read ({exc})\n")
            raise Refused(503, "quality-unreadable", quality.QUALITY_WORDS) from None

    def _vm(self, method: str) -> None:
        """The action agent's VM (stage J, DR-55): its state; start, stop or rebuild, passed to the
        controller on this machine through its link (web/vm.py). The action is one of three words."""
        from web import vm

        control = self.server.config.vm
        if method == "GET":
            return self._json(200, control.view() if control else {"set_up": False, "vm": None, "state": None,
                                                                   "busy": None, "last": None, "tasks": None, "ran": None,
                                                                   "changed": None})
        if method != "POST":
            raise Refused(405, "not-allowed", "not with this method")
        self._check_write()
        body = self._body(field="action")
        if not isinstance(body, dict) or set(body) != {"action"} or body["action"] not in vm.ACTIONS:
            raise Refused(400, "invalid", "the action must be start, stop or rebuild, and nothing else", "action")
        if control is None:
            raise Refused(503, "no-controller", VM_WORDS["no-controller"])
        try:
            return self._json(202, control.request(body["action"]))
        except vm.NoController:
            raise Refused(503, "no-controller", VM_WORDS["no-controller"]) from None
        except vm.Busy:
            raise Refused(409, "busy", VM_WORDS["busy"]) from None

    def _gateway(self, method: str, path: str) -> None:
        """Cards, domains and the log: the gateway's page listener answers (gateway/page_api.py)."""
        query = parse_qs(urlsplit(self.path).query)
        card, caller = _CARD.match(path), _CALLER.match(path)
        if path == "/api/cards" and method == "GET":
            state = query.get("state", ["all"])[0]
            upstream = ("GET", f"/v1/page/cards?state={state if state in ('waiting', 'answered') else 'all'}", None)
        elif card and method == "GET" and not card.group(2):
            upstream = ("GET", f"/v1/page/cards/{card.group(1)}", None)
        elif card and method == "POST" and card.group(2):
            self._check_write()
            body = self._body()
            answer = body.get("answer")
            if answer not in ("send-once", "not-this-time") or not set(body) <= {"answer", "hash"}:
                raise Refused(400, "invalid", "the answer is send-once or not-this-time", "answer")
            upstream = ("POST", f"/v1/page/cards/{card.group(1)}/answer", {"answer": answer})
            if answer == "send-once" and "hash" in body:
                upstream[2]["approval"] = self._approval(card.group(1), body["hash"])
        elif path == "/api/domains" and method == "GET":
            upstream = ("GET", "/v1/page/domains", None)
        elif caller and method == "PATCH":
            self._check_write()
            upstream = ("PATCH", f"/v1/page/callers/{caller.group(1)}", self._body())
        elif path == "/api/connector" and method == "GET":
            upstream = ("GET", "/v1/page/connector", None)
        elif path == "/api/connector" and method == "PATCH":
            self._check_write()
            upstream = ("PATCH", "/v1/page/connector", self._body())
        elif path == "/api/log" and method == "GET":
            before = query.get("before", [""])[0]
            if before and not (before.isascii() and before.isdigit() and len(before) <= 18):
                raise Refused(400, "invalid", "before is a log entry's number", "before")
            upstream = ("GET", "/v1/page/log?most=50" + (f"&before={before}" if before else ""), None)
        elif path == "/api/chat" and method == "POST":
            self._check_write()
            body = self._body(MAX_CHAT_BODY)
            if not isinstance(body, dict) or set(body) != {"messages"}:
                raise Refused(400, "invalid", "a chat is its messages", "messages")
            upstream = ("POST", "/v1/page/chat", {"messages": body["messages"]})
            extend_deadline(CHAT_DEADLINE)
        elif path in ("/api/cards", "/api/domains", "/api/log", "/api/chat", "/api/connector") or card or caller:
            raise Refused(405, "not-allowed", "not with this method")
        else:
            raise Refused(404, "not-found", "no such address")
        client = self.server.config.gateway
        if client is None:
            raise Refused(503, "no-gateway", GATEWAY_WORDS["no-gateway"])
        try:
            found = client.request(*upstream, **({"timeout": CHAT_TIMEOUT} if path == "/api/chat" else {}))
        except GatewayError as exc:
            raise Refused(exc.status if exc.status in (400, 404, 409, 503) else 502, exc.code,
                          GATEWAY_WORDS.get(exc.code, "the gateway could not do that")) from None
        if path == "/api/cards" or card:
            # An action card's action and hash as computed here from its stored text (DR-68).
            for each in (found.get("cards") or []) if path == "/api/cards" else [found]:
                approvals.shown(each, self.server.config.approver)
        return self._json(200, found)

    def _approval(self, card_id: str, shown_hash) -> str:
        """The page's signature of the owner's Do it once on an action card: the card read from the
        gateway again, its hash computed here from its text, which must be the one the card showed (the
        browser sends it back, and this server must have computed and shown it for this card itself),
        its lapse ahead and within the gateway's window (web/approvals.py)."""
        signer, client = self.server.config.approver, self.server.config.gateway
        if client is None:
            raise Refused(503, "no-gateway", GATEWAY_WORDS["no-gateway"])
        if signer is None:
            raise Refused(503, "no-approval-key", GATEWAY_WORDS["no-approval-key"])
        try:
            found = client.request("GET", f"/v1/page/cards/{card_id}", None)
        except GatewayError as exc:
            raise Refused(exc.status if exc.status in (400, 404, 409, 503) else 502, exc.code,
                          GATEWAY_WORDS.get(exc.code, "the gateway could not do that")) from None
        if not isinstance(found, dict) or found.get("kind") != "action" or found.get("state") != "waiting":
            raise Refused(409, "changed", GATEWAY_WORDS["changed"])
        try:
            return approvals.approve(found, shown_hash, signer, now=self.server.config.clock())
        except approvals.Unsignable as exc:
            code = "lapse" if str(exc) == "lapse" else "changed"
            raise Refused(409, code, GATEWAY_WORDS[code]) from None

    def _push(self, method: str, path: str) -> None:
        """This device's notifications: the key to subscribe with, and its subscription kept or
        dropped. Set up only when the push sender is (deploy/compose.push.yaml)."""
        config = self.server.config
        if path == "/api/push" and method == "GET":
            ready = bool(config.push_key and config.subscriptions)
            return self._json(200, {"available": ready, "key": config.push_key if ready else None})
        if path not in ("/api/push/subscribe", "/api/push/unsubscribe"):
            raise Refused(404, "not-found", "no such address")
        if method != "POST":
            raise Refused(405, "not-allowed", "not with this method")
        self._check_write()
        body = self._body()
        if not (config.push_key and config.subscriptions):
            raise Refused(503, "no-push", "notifications are not set up on this computer")
        if path == "/api/push/unsubscribe":
            return self._json(200, {"removed": config.subscriptions.remove(body.get("endpoint"))})
        try:
            config.subscriptions.add(body)
        except BadSubscription as exc:
            raise Refused(400, "invalid", str(exc), "endpoint") from None
        return self._json(201, {"subscribed": True})

    def _static(self, path: str) -> None:
        config = self.server.config
        if path == "/manifest.webmanifest":
            return self._send(200, manifest(config.names), TYPES[".webmanifest"], "no-cache")
        dist = config.dist.resolve()
        if path in ("/", "/index.html"):
            index = dist / "index.html"
            if not index.is_file():
                title = escape(config.names.get("app.title", ""))
                return self._send(503, NOT_BUILT.format(title=title).encode("utf-8"), TYPES[".html"])
            return self._send(200, render_index(index.read_text(encoding="utf-8"), config.names), TYPES[".html"],
                              "no-cache")
        parts = [p for p in path.split("/") if p]
        if not parts or any(p.startswith(".") or "\\" in p for p in parts):
            raise Refused(404, "not-found", "no such address")
        target = dist.joinpath(*parts).resolve()
        if dist not in target.parents or not target.is_file() or target.suffix not in TYPES:
            raise Refused(404, "not-found", "no such address")
        cache = "public, max-age=31536000, immutable" if parts[0] == "assets" else "no-cache"
        return self._send(200, target.read_bytes(), TYPES[target.suffix], cache)


def render_index(html: str, names: dict) -> bytes:
    """The built index.html with the app's display names in its title (escaped as text)."""
    return (html.replace("__PDA_APP_TITLE__", escape(names["app.title"]))
                .replace("__PDA_SHORT_TITLE__", escape(names["app.short_title"]))).encode("utf-8")


def manifest(names: dict) -> bytes:
    """The web app manifest: what the phone shows under the home-screen icon comes from the names file."""
    icons = [{"src": f"/icons/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any"}
             for n in (192, 512)]
    icons.append({"src": "/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
                  "purpose": "maskable"})
    icons.append({"src": "/icons/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"})
    return json.dumps({
        "name": names["app.title"], "short_name": names["app.short_title"], "id": "/", "start_url": "/",
        "scope": "/", "display": "standalone", "background_color": "#f4f1ea", "theme_color": "#1d5c63",
        "icons": icons,
    }, ensure_ascii=False).encode("utf-8")


def page_names(shown, mock_ai: bool = False) -> dict:
    """The display names the page needs, from the loader: every value but the persona, and the
    callers' names under `callers.<id>`. `mock_ai`: the demo page beside the mock AI's connector, where the mock
    AI alone signs in under Claude's id, so that caller shows as the mock AI whatever the theme calls Claude, and
    `demo.mock_ai` names the id (DR-396)."""
    out = {k: v for k, v in shown.values.items() if k != "assistant.persona"}
    out.update({f"callers.{k}": v for k, v in shown.callers.items()})
    if mock_ai:
        out[f"callers.{MOCK_AI_CALLER}"] = MOCK_AI_NAME
        out["demo.mock_ai"] = MOCK_AI_CALLER
    return out
