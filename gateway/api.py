"""The gateway's internal API (DR-25): JSON over HTTP, one request per tool call, on listeners
that each admit one kind of client. Stage E builds the first, the **local listener**, for the
local stdio entry (contract §11): bound to the gateway container's own loopback (so no other
container can reach it), and admitting a request only with the token made at this start and
written to a file readable inside the container alone. It serves local callers only.

    POST /v1/call   {"caller": id, "session": id, "tool": name, "arguments": {...}, "demo_only"?: true}
                    -> 200 {"text": the result with its footer, "fields": the footer's fields}
                    A call that says `demo_only` (the demo installer's line, `stdio --demo-only`) is refused with
                    409 {"error": "not-demo"} unless this listener serves the made-up life (mode `demo`, DR-253).
    GET  /v1/health -> 200 {"ok": true, "mode": "demo" | "own" | "unmarked"}: the served database's mark, as
                    the page listener reports it (`python -m gateway health` prints it for the installer)

Refusals of the listener itself are bare HTTP errors with a short code: `no-token` (401),
`not-found` (404), `bad-request` and `bad-json` (400, a body that is not the shape above), `too-large`
(413), `not-demo` (409), `not-a-local-caller` (403), `unavailable` (503); everything a caller may see comes from the
gateway's core, footer and all. Later stages add listeners on the same API: the connector's
(stage H: its internal network, the shared secret, outside callers) and the page's (stage F:
cards, levels, the log, the kill switch). See gateway/README.md.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gateway.core import Gateway

MAX_BODY = 65_536
SOCKET_TIMEOUT = 30
MAX_CONNECTIONS = 16
CALLER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
SESSION = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
LOOPBACK = ("127.0.0.1", "::1")


def make_token(path: Path) -> str:
    """A new token for this start, written to `path` readable by its owner alone (the gateway's
    user inside the container); an older one is replaced."""
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".new")
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(token)
    os.replace(tmp, path)
    return token


class LocalListener(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, gateway: Gateway, token: str, connect, mode: str = "unmarked"):
        if address[0] not in LOOPBACK:
            raise ValueError("gateway: the local listener binds the container's loopback alone")
        self.gateway, self.token, self.connect, self.mode = gateway, token, connect, mode
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(address, _Handler)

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
        sys.stderr.write(f"gateway: connection ended ({type(sys.exc_info()[1]).__name__})\n")

    def admit_local(self, caller: str) -> bool:
        """Whether this listener passes the caller to the gateway: a caller the gateway knows as
        local (from the settings, or added by the user later), or one it does not know at all,
        which the gateway then refuses in its fixed words (`caller-off`). An id is never added
        here, so a local client switched off stays off whatever id it restarts with. A caller of
        any other kind: no."""
        with self.connect() as conn:
            row = conn.execute("select kind from gateway.callers where caller_id = %s", (caller,)).fetchone()
        return row is None or row[0] == "local"


class _Handler(BaseHTTPRequestHandler):
    server: LocalListener
    server_version = "pda-gateway"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = SOCKET_TIMEOUT

    def log_message(self, fmt, *args):  # never a body, a header or a token
        sys.stderr.write(f"gateway: {self.command} {self.path.split('?')[0][:40]} {args[1] if len(args) > 1 else ''}\n")

    def _reply(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if status != 200:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _authorised(self) -> bool:
        given = self.headers.get("Authorization") or ""
        return given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), self.server.token.encode())

    def do_GET(self):
        if not self._authorised():
            return self._reply(401, {"error": "no-token"})
        if self.path == "/v1/health":
            return self._reply(200, {"ok": True, "mode": self.server.mode})
        return self._reply(404, {"error": "not-found"})

    def do_POST(self):
        if not self._authorised():
            return self._reply(401, {"error": "no-token"})
        if self.path != "/v1/call":
            return self._reply(404, {"error": "not-found"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return self._reply(400, {"error": "bad-request"})
        if length > MAX_BODY:
            return self._reply(413, {"error": "too-large"})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._reply(400, {"error": "bad-json"})
        if (not isinstance(body, dict) or not isinstance(body.get("caller"), str) or not CALLER.match(body["caller"])
                or not isinstance(body.get("session"), str) or not SESSION.match(body["session"])
                or not isinstance(body.get("tool"), str) or not isinstance(body.get("arguments", {}), dict)
                or not isinstance(body.get("demo_only", False), bool)):
            return self._reply(400, {"error": "bad-request"})
        if body.get("demo_only") and self.server.mode != "demo":
            return self._reply(409, {"error": "not-demo"})
        try:
            if not self.server.admit_local(body["caller"]):
                return self._reply(403, {"error": "not-a-local-caller"})
        except Exception as exc:  # noqa: BLE001 - the kind alone
            sys.stderr.write(f"gateway: could not check the caller ({type(exc).__name__})\n")
            return self._reply(503, {"error": "unavailable"})
        result = self.server.gateway.call(body["caller"], body["session"], body["tool"], body.get("arguments") or {})
        return self._reply(200, {"text": result.text, "fields": result.fields})
