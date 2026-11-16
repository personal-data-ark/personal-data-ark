"""The host-side door: the one way in to the action agent's VM (stage J, DR-53).

The route runs one way (PDA-53): this machine opens a connection to the agent's listener in the VM
(the VM's address, the agent's port, which the port ACLs open to this machine's address alone), hands
it a request and reads its reply; the VM opens nothing towards this machine but the proxy. The door
itself listens on this machine's 127.0.0.1 alone, at the door's port, and answers a peer only when it
is this machine (loopback) and carries the token the door writes at each start (`secrets/door.token`,
gitignored; a bearer token, compared in constant time).

Stage J serves:

    GET  /v1/door/health      {"door": "ok", "agent": "answers" | "silent"}
    POST /v1/door/netcheck    {}: the VM's network check, judged here: {"passed", "verdict", "lines"}

Stage K adds the approved card's action and its report through the same door. Whatever the VM sends
back is hostile data: a reply longer than REPLY_MAX, not one JSON line, or not of the expected shape
is refused (502 `bad-report`); the network check's outcomes are matched to the targets this machine
computes itself from the settings, so the VM cannot add, rename or drop one (a target it leaves out
counts as not tested).

The agent in the VM answers only a request carrying the door's key (the review, M5): a secret made
with each seed (`python -m action_agent seed`), put on the VM's seed disc and in the VM's folder on
this machine (`agent.key`, under the folder's own ACL: SYSTEM, Administrators and the user who built
it), read here at each request (a rebuild makes a new one). It is never logged, never sent but to
the VM's address, and never shown in a reply.
"""

from __future__ import annotations

import hmac
import importlib.util
import json
import re
import secrets
import socket
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

BODY_MAX = 4096
REPLY_MAX = 512 * 1024
AGENT_S = 5            # connecting to the agent, and a hello's reply
CHECK_S = 150          # the network check's reply (it runs in the VM)
LOOPBACK = ("127.0.0.1", "::1")
_GOT = re.compile(r"^(answered|refused|timeout|no-route|error-(-?\d{1,5}|None))$")


def netcheck_module():
    """action_agent/vm/netcheck.py, the VM's own check: its targets and its judge, used here too."""
    spec = importlib.util.spec_from_file_location("pda_vm_netcheck", Path(__file__).resolve().parent / "vm" / "netcheck.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def new_token(path: Path) -> str:
    """A fresh token for this start, readable by this machine's user (the folder is gitignored)."""
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token + "\n", encoding="ascii")
    return token


def read_key(path: Path) -> str:
    """The door-to-agent key from the VM's folder; "" when it is not there (the agent refuses)."""
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def ask_agent(address: str, port: int, request: dict, timeout: float) -> dict:
    """One request to the agent's listener in the VM; its one-line JSON reply, or BadReport."""
    with socket.create_connection((address, port), AGENT_S) as conn:
        conn.settimeout(timeout)
        conn.sendall(json.dumps(request).encode() + b"\n")
        data = b""
        while b"\n" not in data:
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
            if len(data) > REPLY_MAX:
                raise BadReport("the reply is too long")
    line = data.split(b"\n", 1)[0]
    try:
        reply = json.loads(line)
    except ValueError:
        raise BadReport("the reply is not JSON") from None
    if not isinstance(reply, dict):
        raise BadReport("the reply is not an object")
    return reply


class BadReport(ValueError):
    """A reply from the VM that is not of the expected shape (fixed words)."""


def matched_outcomes(targets: list[dict], reply: dict) -> list[dict]:
    """The host's own targets, each with the outcome the VM gave for it (by kind, host and port),
    or `error-missing` when it gave none or one not of the known words."""
    if reply.get("kind") != "netcheck" or not isinstance(reply.get("outcomes"), list):
        raise BadReport("not a network check's reply")
    given = {}
    for o in reply["outcomes"]:
        if not isinstance(o, dict):
            raise BadReport("an outcome is not an object")
        key = (o.get("kind"), o.get("host"), o.get("port"))
        got = o.get("got")
        if isinstance(got, str) and _GOT.match(got):
            given.setdefault(key, got)
    return [{**t, "got": given.get((t["kind"], t["host"], t["port"]), "error-missing")} for t in targets]


@dataclass
class DoorConfig:
    token: str
    vm_address: str
    agent_port: int
    netcheck_config: dict                    # what the VM's /etc/pda/netcheck.json holds
    key: Callable[[], str] = lambda: ""      # the door-to-agent key, read at each request
    ask: Callable = ask_agent                # (address, port, request, timeout) -> reply

    def asking(self, request: dict, timeout: float) -> dict:
        """One request to the agent, with the key."""
        return self.ask(self.vm_address, self.agent_port, {**request, "key": self.key()}, timeout)


class DoorServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, config: DoorConfig):
        self.config = config
        self.netcheck = netcheck_module()
        super().__init__(address, DoorHandler)


class DoorHandler(BaseHTTPRequestHandler):
    server: DoorServer
    timeout = 10

    def log_message(self, fmt, *args):  # the method and path alone
        sys.stderr.write(f"door: {self.command} {self.path.split('?')[0]}\n")

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _admit(self) -> bool:
        if self.client_address[0] not in LOOPBACK:
            self._json(403, {"error": "not-this-machine"})
            return False
        given = self.headers.get_all("Authorization") or []
        if len(given) != 1 or not given[0].startswith("Bearer "):
            self._json(401, {"error": "no-token"})
            return False
        if not hmac.compare_digest(given[0][7:].strip().encode(), self.server.config.token.encode()):
            self._json(403, {"error": "wrong-token"})
            return False
        return True

    def do_GET(self):
        if not self._admit():
            return
        if self.path != "/v1/door/health":
            return self._json(404, {"error": "not-found"})
        c = self.server.config
        try:
            reply = c.asking({"kind": "hello"}, AGENT_S)
            agent = "answers" if reply.get("kind") == "hello" and reply.get("agent") == "pda-vm-agent" else "silent"
        except (OSError, BadReport):
            agent = "silent"
        self._json(200, {"door": "ok", "agent": agent})

    def do_POST(self):
        if not self._admit():
            return
        if self.path != "/v1/door/netcheck":
            return self._json(404, {"error": "not-found"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            length = -1
        if not 0 <= length <= BODY_MAX:
            return self._json(413 if length > BODY_MAX else 411, {"error": "bad-length"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = None
        if body != {}:
            return self._json(400, {"error": "bad-request", "message": "the network check takes no fields"})
        c, check = self.server.config, self.server.netcheck
        try:
            outcomes = matched_outcomes(check.targets(c.netcheck_config),
                                        c.asking({"kind": "netcheck"}, CHECK_S))
        except OSError:
            return self._json(502, {"error": "vm-silent", "message": "the agent in the VM did not answer"})
        except BadReport as exc:
            return self._json(502, {"error": "bad-report", "message": str(exc)})
        verdict = check.judge(outcomes)
        self._json(200, {"passed": verdict["passed"], "verdict": verdict, "lines": check.report(verdict)})

    def do_PUT(self):
        self._other()

    def do_PATCH(self):
        self._other()

    def do_DELETE(self):
        self._other()

    def _other(self):
        if self._admit():
            self._json(405, {"error": "not-allowed"})


def serve(config: DoorConfig, port: int, host: str = "127.0.0.1") -> DoorServer:
    if host not in LOOPBACK:
        raise ValueError("door: it listens on this machine's loopback alone")
    return DoorServer((host, port), config)
