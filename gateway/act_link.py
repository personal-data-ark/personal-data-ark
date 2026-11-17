"""The act link (stage K, DR-67): how an approved action leaves the gateway for the action agent.

The gateway runs on internal networks alone and never opens a route out of its container (T6): it
cannot reach the action agent's door on this machine. So the host side reaches in, as the VM's
controller reaches the page (DR-55): `python -m action_agent host` runs `docker exec -i <the
gateway's container> python -m gateway act-link`, a small process inside this container that
speaks to the gateway on the container's own loopback (PORT), with a token the gateway writes at
each start (TOKEN_FILE, its user's alone). The listener answers no other peer and no request
without the token; nothing outside the container can reach it.

    POST /v1/act-link/next     {}: the next approved action, handed out once (actions.claim), waiting
                               up to WAIT_S: {"action": {"card", "action", "hash"} | null}
    POST /v1/act-link/report   the host side's report on one handed action (actions.report):
                               {"lines": [...]} (the words the gateway made of it), or 400

Over the act-link process's standard output, one approved action per line ({"card", "action",
"hash", "approval"}: the approval is the page's signature, which the door and the VM check; DR-68);
over its standard input, one report per line. A report the gateway does not take is dropped; an
action handed out and never reported is closed `unknown` by the sweep (it is never handed out again).
When the listener stops answering for good (GIVE_UP failures in a row), the act-link process exits,
closing its standard output, so the host side sees the link end and opens a new one after its wait
(action_agent/gate.py); it never stays up asking nothing.

The listener keeps one connection to the store and uses it again for each poll (a new one only
after an error), so an idle link costs one connection, not one a second.
"""

from __future__ import annotations

import hmac
import json
import os
import select
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gateway import actions

PORT = 7417
PEER = "127.0.0.1"                                     # the one peer: a process in this container
TOKEN_FILE = Path("/run/pda-gateway/act-link.token")   # the tmpfs the gateway's user alone reads
TOKEN_HEADER = "X-Ark-Link-Token"
WAIT_S = 20
POLL_S = 1.0
BODY_MAX = 4096
GIVE_UP = 30            # failures in a row (2 s apart) after which the act-link process exits


class ActLink:
    """The link's rules apart from HTTP: when the host side last asked, and the claims and reports."""

    def __init__(self, gateway, clock=time.monotonic, sleep=time.sleep):
        self.gateway, self.clock, self.sleep = gateway, clock, sleep
        self.seen: float | None = None
        self._conn = None
        self._lock = threading.Lock()

    def linked(self, within: float = 60) -> bool:
        return self.seen is not None and self.clock() - self.seen < within

    def _using(self, work):
        """`work(conn)` on the one kept connection, made again (once) after a connection error."""
        import psycopg

        with self._lock:
            for attempt in (1, 2):
                if self._conn is None or self._conn.closed:
                    self._conn = self.gateway.config.connect()
                try:
                    return work(self._conn)
                except (psycopg.OperationalError, psycopg.InterfaceError, OSError):
                    self.close()
                    if attempt == 2:
                        raise

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - closing a broken connection
                pass

    def next(self, wait: float = WAIT_S, gone=lambda: False) -> dict | None:
        """The next approved action, claimed; None after `wait`, or at once when the asking process
        is gone (nothing is claimed for no one)."""
        end = self.clock() + wait
        while True:
            if gone():
                return None
            self.seen = self.clock()
            config = self.gateway.config
            found = self._using(lambda conn: actions.claim(conn, config.clock(), config.log))
            if found is not None or self.clock() >= end:
                return found
            self.sleep(POLL_S)

    def give_back(self, found: dict) -> None:
        """An action claimed for a host side that went before it could be sent: handed out again later."""
        config = self.gateway.config
        self._using(lambda conn: actions.give_back(conn, found["card"], config.clock(), config.log))

    def report(self, message) -> list[str] | None:
        self.seen = self.clock()
        config = self.gateway.config
        return self._using(lambda conn: actions.report(conn, message, config.clock(), config.log))


class LinkServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, link: ActLink, token: str, port: int = PORT, host: str = "127.0.0.1"):
        if host != "127.0.0.1":
            raise ValueError("act link: it listens on the container's loopback alone")
        self.link, self.token = link, token
        super().__init__((host, port), LinkHandler)


class LinkHandler(BaseHTTPRequestHandler):
    server: LinkServer
    timeout = WAIT_S + 10

    def log_message(self, fmt, *args):  # nothing: the link asks every few seconds
        pass

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._json(405, {"error": "not-allowed"})

    def do_POST(self):
        if self.client_address[0] != PEER:
            return self._json(403, {"error": "not-this-container"})
        given = self.headers.get_all(TOKEN_HEADER) or []
        if len(given) != 1:
            return self._json(401, {"error": "no-token"})
        if not hmac.compare_digest(given[0].encode(), self.server.token.encode()):
            return self._json(403, {"error": "wrong-token"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if not 0 <= length <= BODY_MAX:
            return self._json(413, {"error": "bad-length"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad-request"})
        try:
            if self.path == "/v1/act-link/next" and body == {}:
                found = self.server.link.next(gone=lambda: _closed(self.connection))
                try:
                    return self._json(200, {"action": found})
                except OSError:
                    # The act-link process went while this waited: nothing reached it, so the
                    # action is not lost (the VM and the door still run a card once).
                    if found is not None:
                        self.server.link.give_back(found)
                    return
            if self.path == "/v1/act-link/report":
                lines = self.server.link.report(body)
                return self._json(200, {"lines": lines}) if lines is not None else self._json(400, {"error": "not-handed"})
        except Exception as exc:  # noqa: BLE001 - the kind alone
            sys.stderr.write(f"gateway: act link failed ({type(exc).__name__})\n")
            return self._json(503, {"error": "unavailable"})
        return self._json(404, {"error": "not-found"})


def _closed(conn) -> bool:
    """Whether the asking process has closed its end (it sends nothing more after its request)."""
    try:
        ready, _, _ = select.select([conn], [], [], 0)
        return bool(ready) and conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def start(gateway, token: str, port: int = PORT) -> LinkServer:
    """The listener in a thread of its own (the token made by the caller, api.make_token)."""
    server = LinkServer(ActLink(gateway), token, port)
    threading.Thread(target=server.serve_forever, name="act-link", daemon=True).start()
    return server


# --- python -m gateway act-link: run inside the container by the host side ------------------------------

# The loopback in this container, never through a proxy its environment names (round 1): a proxy
# would see the token and could answer in the other side's place.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(port: int, token: str, path: str, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={TOKEN_HEADER: token, "Content-Type": "application/json"})
    with _LOCAL.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def link_main(stdin=sys.stdin, stdout=sys.stdout, token_file: Path = TOKEN_FILE, port: int = PORT,
              exit_now=os._exit) -> int:
    """Carry approved actions to the host side (one JSON line each, on standard output) and its
    reports back (standard input), until the host side goes, or until the listener has not answered
    GIVE_UP times in a row: then the process exits at once (`exit_now`, os._exit after a flush: the
    main thread is blocked reading standard input), which closes its streams, and the host side
    opens a new link."""
    try:
        token = token_file.read_text(encoding="ascii").strip()
    except OSError:
        print("act-link: the gateway has not started its act link", file=sys.stderr)
        return 2
    done = threading.Event()

    def ask() -> None:
        failures = 0
        while not done.is_set():
            try:
                found = _post(port, token, "/v1/act-link/next", {}, WAIT_S + 10).get("action")
                failures = 0
            except (OSError, ValueError, urllib.error.URLError):
                failures += 1
                if failures >= GIVE_UP:
                    done.set()
                    print("act-link: the gateway's act link does not answer: ending", file=sys.stderr, flush=True)
                    try:
                        stdout.flush()
                    except (OSError, ValueError):
                        pass
                    exit_now(3)
                    return
                time.sleep(2)
                continue
            if found:
                stdout.write(json.dumps(found) + "\n")
                stdout.flush()

    threading.Thread(target=ask, daemon=True).start()
    for line in stdin:
        if done.is_set():
            break
        if len(line) > BODY_MAX:
            continue
        try:
            _post(port, token, "/v1/act-link/report", json.loads(line), 30)
        except urllib.error.HTTPError:
            continue
        except (OSError, ValueError, urllib.error.URLError):
            continue
    done.set()
    return 0
