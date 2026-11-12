"""The page's server: the built page and its JSON API, for the one owner the settings name.

Standard library only (`http.server`, DR-22). It listens on the internal network it shares with
the page's sidecar and publishes no port; `tailscale serve` in the sidecar (deploy/
compose.page-tailnet.yaml) carries the page to the user's tailnet and sets the
`Tailscale-User-Login` header to the signed-in tailnet user making each request, replacing any
such header the client sent. So the header is believed only on a request that comes from the
sidecar itself, and every request is refused unless all of these hold:

1. it comes from a trusted peer: an address the sidecar's name resolves to (`page-sidecar`), or,
   for the dev override alone, any peer (`--dev`);
2. it carries exactly one `Tailscale-User-Login` header (none: 401), and
3. that login is the owner's (`page.owner_login`; anyone else, or no owner set: 403).

A request that changes something (POST, PATCH) must also be JSON and carry the page's own
header (`X-Ark-Request: page`), which a form on another site cannot send, and its Origin and
Sec-Fetch-Site, when given, must say it came from this page: the sidecar signs in the device,
so a hostile page open in the owner's browser must not be able to write through it.

API:
    GET   /api/session              the owner, the display names, the page's "today", the mode
    GET   /api/errands[?state=S]    every errand (or those in state S)
    POST  /api/errands              {title, notes?, due_on?}: a new open errand
    PATCH /api/errands/<id>         {title?, notes?, due_on?, state?}: an edit, a tick, an untick
    GET   /manifest.webmanifest     the installable page's manifest, named from the names file
    GET   /, /assets/..., /icons/..., /sw.js     the built page (web/app/dist)
"""

from __future__ import annotations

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

from web import errands

IDENTITY_HEADER = "Tailscale-User-Login"
REQUEST_HEADER = "X-Ark-Request"      # the page's own header on every write
REQUEST_VALUE = "page"
MAX_BODY = 16_384
PEER_TTL = 30                         # seconds a resolved sidecar address is kept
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
    dev: bool = False                        # the dev override: any peer (the developer sends the header)
    dist: Path = DIST
    resolver: Callable = field(default=lambda name: [i[4][0] for i in socket.getaddrinfo(name, None)])


class PageServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, config: Config):
        self.config = config
        self._peers: tuple[float, frozenset[str]] = (0.0, frozenset())
        self._lock = threading.Lock()
        super().__init__(address, Handler)

    def trusted(self, peer: str) -> bool:
        """Whether a request from `peer` may be believed: it comes from the sidecar."""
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
    server_version = "pda-page"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # --- the gate --------------------------------------------------------------------------------

    def _admit(self) -> str:
        """The owner's login, or Refused: from the sidecar, with one identity header, the owner's."""
        config = self.server.config
        if not self.server.trusted(self.client_address[0]):
            raise Refused(403, "not-through-the-sidecar", "this page answers its sidecar alone")
        logins = self.headers.get_all(IDENTITY_HEADER) or []
        if not logins or not logins[0].strip():
            raise Refused(401, "no-identity", "sign in to your tailnet to open this page")
        if len(logins) != 1:
            raise Refused(403, "not-the-owner", "this page admits its owner alone")
        if config.owner is None:
            raise Refused(403, "no-owner-set", "no owner is set: put your tailnet login in page.owner_login")
        if logins[0].strip().lower() != config.owner.lower():
            raise Refused(403, "not-the-owner", "this page admits its owner alone")
        return config.owner

    def _check_write(self) -> None:
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise Refused(415, "json-only", "send JSON")
        if self.headers.get(REQUEST_HEADER) != REQUEST_VALUE:
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")
        site = self.headers.get("Sec-Fetch-Site")
        if site is not None and site not in ("same-origin", "none"):
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")
        # The page's own address: the Host the sidecar passes on (or its X-Forwarded-Host, set by
        # the sidecar's proxy, never believed from anyone else, since only the sidecar is admitted).
        origin = self.headers.get("Origin")
        hosts = {h.strip().lower() for h in (self.headers.get("Host"), self.headers.get("X-Forwarded-Host")) if h}
        if origin is not None and urlsplit(origin).netloc.lower() not in hosts:
            raise Refused(403, "not-from-the-page", "a change must come from the page itself")

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            raise Refused(400, "bad-request", "a body of unknown length") from None
        if length > MAX_BODY:
            raise Refused(413, "too-large", f"a body of at most {MAX_BODY} bytes")
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise Refused(400, "bad-json", "the body is not JSON") from None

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

    def _handle(self, method: str) -> None:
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
        raise Refused(404, "not-found", "no such address")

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


def page_names(shown) -> dict:
    """The display names the page needs, from the loader: every value but the persona, and the
    callers' names under `callers.<id>`."""
    out = {k: v for k, v in shown.values.items() if k != "assistant.persona"}
    out.update({f"callers.{k}": v for k, v in shown.callers.items()})
    return out
