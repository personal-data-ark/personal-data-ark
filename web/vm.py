"""The action agent's VM on the page: its state, and start, stop and rebuild (stage J, DR-55).

The VM is managed by the controller on this machine (action_agent/controller.py), which the page's
server cannot reach: the server is on internal networks alone. So the controller reaches the page:
it runs `python -m web vm-link` inside this container (`docker exec`), and that process speaks to
the server on the container's own loopback (LINK_PORT), with a token the server writes at each start
to a folder only its user reads (TOKEN_FILE). The link listener answers no other peer and no request
without the token; nothing outside the container can reach it.

    POST /v1/vm-link/next      {}: the next request for the controller (waits up to WAIT_S), or none
    POST /v1/vm-link/report    one message from the controller (hello, a state, an outcome)

The page asks (`GET /api/vm`, `POST /api/vm {action}`), the server queues the request with the VM's
name as the controller announced it, and the controller, which knows the settings' name, refuses any
other. Every word the page shows is fixed: states, outcomes and reasons come from short lists here.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LINK_PORT = 7416
LINK_PEER = "127.0.0.1"         # the one peer: a process in this container
TOKEN_FILE = Path("/tmp/pda-vm-link/link.token")  # nosec B108  # inside the page's own container, a folder made mode 0700 (DR-55)
TOKEN_HEADER = "X-Ark-Link-Token"
WAIT_S = 20                 # a `next` waits this long for a request
LINKED_S = 60               # the controller counts as there while it asked within this
STATE_S = 20                # the VM's state is asked again when older than this, while the page looks
BUSY_MAX_S = 2 * 3600       # an action never answered is forgotten after this (the longest is a rebuild)
QUEUED_MAX_S = 60           # a request no controller took within this is dropped, never handed out later
STATE_ASK_S = WAIT_S + 15   # a state asked and not answered within this is asked again
ACTIONS = ("start", "stop", "rebuild")
STATES = ("running", "off", "starting", "stopping", "saved", "paused", "missing", "other")
OUTCOMES = ("started", "done", "failed", "refused")
WHY = ("not-this-vm", "not-an-action", "busy", "bad-request", "script-failed", "agent-silent", "wall-failed",
       "task-failed", "task-silent", "seed-failed", "seed-refused", "secrets-unlocked")
# The VM's SYSTEM tasks (Part J3, DR-64): registered (running what the repository holds), stale (register
# again), none; and the last result a task wrote, in these words alone.
TASKS = ("registered", "stale", "none")
TASK_ACTIONS = ("state", "start", "stop", "rebuild")
TASK_RESULTS = ("running", "done", "failed")
TASK_WHY = ("seed-refused", "not-ours", "not-built", "boot-iso-changed", "busy", "error")
# When stale, which files differ from the copy registered (the review of J3, M1: the page says which).
TASK_FILES = ("vm.ps1", "common.ps1", "config.json")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_VM = re.compile(r"^[a-z][a-z0-9-]{2,39}$")
_ID = re.compile(r"^r-[A-Za-z0-9_-]{8,40}$")
_PROCESS = re.compile(r"^p-[A-Za-z0-9_-]{8,40}$")
BODY_MAX = 4096


class NoController(Exception):
    """No controller has asked lately: the host side is not running (or the page restarted)."""


class Busy(Exception):
    """An action is under way."""


class VmControl:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._cond = threading.Condition()
        self._queue: deque[dict] = deque()        # {"id", "vm", "action", "at"}
        self.vm: str | None = None
        self.process: str | None = None           # the controller's process, from its hello
        self.state: str | None = None
        self._state_at = -1e9
        self._seen = -1e9
        self._busy: dict | None = None            # {"id", "action", "at"}
        self.last: dict | None = None             # {"action", "outcome", "why"?}
        self._state_asked: float | None = None   # when a state was asked and not yet answered
        self.tasks: str | None = None             # the VM's SYSTEM tasks, as the controller last said
        self.ran: dict | None = None              # the last result a task wrote
        self.changed: list | None = None          # when stale, the files that differ from the copy registered

    # --- the page's side ---------------------------------------------------------------------
    def linked(self) -> bool:
        return self.clock() - self._seen < LINKED_S and self.vm is not None

    def view(self) -> dict:
        with self._cond:
            self._forget_stale()
            asked = self._state_asked is not None and self.clock() - self._state_asked < STATE_ASK_S
            if self.linked() and not asked and self.clock() - self._state_at > STATE_S:
                self._queue.append({"id": _new_id(), "vm": self.vm, "action": "state", "at": self.clock()})
                self._state_asked = self.clock()
                self._cond.notify_all()
            return {"set_up": self.linked(), "vm": self.vm if self.linked() else None,
                    "state": self.state if self.linked() else None,
                    "busy": self._busy["action"] if self._busy else None, "last": self.last,
                    "tasks": self.tasks if self.linked() else None, "ran": self.ran if self.linked() else None,
                    "changed": self.changed if self.linked() else None}

    def request(self, action: str) -> dict:
        if action not in ACTIONS:
            raise ValueError(action)
        with self._cond:
            self._forget_stale()
            if not self.linked():
                raise NoController()
            if self._busy:
                raise Busy()
            rid = _new_id()
            self._busy = {"id": rid, "action": action, "at": self.clock()}
            self._queue.append({"id": rid, "vm": self.vm, "action": action, "at": self.clock()})
            self._cond.notify_all()
        return self.view()

    def _forget_stale(self) -> None:
        """Requests no controller took within QUEUED_MAX_S are dropped (an action among them is
        failed); an action never answered is failed after BUSY_MAX_S, and its request goes with it:
        nothing the page reported failed is ever handed out later (the review, M3)."""
        now = self.clock()
        while self._queue and now - self._queue[0]["at"] > QUEUED_MAX_S:
            self._queue.popleft()
        if self._busy and (now - self._busy["at"] > BUSY_MAX_S or (
                not self._busy.get("taken") and now - self._busy["at"] > QUEUED_MAX_S)):
            self._fail_busy()

    def _fail_busy(self) -> None:
        busy, self._busy = self._busy, None
        if busy:
            self.last = {"action": busy["action"], "outcome": "failed", "why": "agent-silent"}
            self._queue = deque(each for each in self._queue if each["id"] != busy["id"])

    # --- the link's side ---------------------------------------------------------------------
    def next(self, wait: float = WAIT_S) -> dict | None:
        end = self.clock() + wait
        with self._cond:
            self._seen = self.clock()
            while True:
                self._forget_stale()
                if self._queue:
                    break
                left = end - self.clock()
                if left <= 0:
                    return None
                self._cond.wait(min(left, 1.0))
            self._seen = self.clock()
            found = self._queue.popleft()
            if self._busy and found["id"] == self._busy["id"]:
                self._busy["taken"] = True
            return {key: found[key] for key in ("id", "vm", "action")}

    def report(self, message) -> bool:
        """One message from the controller; False when it is not of a known shape (dropped)."""
        if not isinstance(message, dict):
            return False
        with self._cond:
            self._seen = self.clock()
            if message.get("event") == "hello" and set(message) == {"event", "vm", "process"}:
                if not (isinstance(message["vm"], str) and _VM.match(message["vm"])):
                    return False
                if not (isinstance(message["process"], str) and _PROCESS.match(message["process"])):
                    return False
                if message["vm"] != self.vm or message["process"] != self.process:
                    # Another VM's name, or a controller process that has started since: nothing
                    # queued is sent, and an action the old one held is failed (the review, M3).
                    self._queue.clear()
                    self._fail_busy()
                    self._state_asked = None
                self.vm, self.process = message["vm"], message["process"]
                return True
            if message.get("event") == "state" and set(message) == {"event", "state"}:
                return self._set_state(message["state"])
            if message.get("event") == "tasks" and set(message) == {"event", "tasks", "ran", "changed"}:
                ran, changed = message["ran"], message["changed"]
                if message["tasks"] not in TASKS or not (ran is None or _task_result(ran)):
                    return False
                if not _task_files(changed) or (changed and message["tasks"] != "stale"):
                    return False
                self.tasks, self.ran, self.changed = message["tasks"], ran, list(changed)
                return True
            if "event" in message:
                return False
            rid = message.get("id")
            if set(message) - {"id", "outcome", "why", "state"} or message.get("outcome") not in OUTCOMES:
                return False
            if "why" in message and message["why"] not in WHY:
                return False
            if "state" in message and not self._set_state(message["state"]):
                return False
            busy = self._busy
            if busy and rid == busy["id"]:
                if message["outcome"] != "started":
                    self.last = {"action": busy["action"], "outcome": message["outcome"],
                                 **({"why": message["why"]} if "why" in message else {})}
                    self._busy = None
            elif "state" in message:
                self._state_asked = None
            return True

    def _set_state(self, state) -> bool:
        if state not in STATES:
            return False
        self.state, self._state_at, self._state_asked = state, self.clock(), None
        return True


def _task_files(changed) -> bool:
    """The files a stale registration differs in: distinct names of TASK_FILES, in a list."""
    return (isinstance(changed, list) and len(set(changed)) == len(changed)
            and all(isinstance(f, str) and f in TASK_FILES for f in changed))


def _task_result(ran) -> bool:
    """A task's result as the controller passes it: {"action", "result", "at", "why"?} in fixed words."""
    return (isinstance(ran, dict) and {"action", "result", "at"} <= set(ran) <= {"action", "result", "at", "why"}
            and ran["action"] in TASK_ACTIONS and ran["result"] in TASK_RESULTS
            and isinstance(ran["at"], str) and bool(_AT.match(ran["at"]))
            and ("why" not in ran or ran["why"] in TASK_WHY))


def _new_id() -> str:
    return "r-" + secrets.token_urlsafe(12)


# --- the link listener, on the container's loopback ---------------------------------------------------

class LinkServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, control: VmControl, token: str, port: int = LINK_PORT, host: str = "127.0.0.1"):
        if host != "127.0.0.1":
            raise ValueError("vm link: it listens on the container's loopback alone")
        self.control, self.token = control, token
        super().__init__((host, port), LinkHandler)


class LinkHandler(BaseHTTPRequestHandler):
    server: LinkServer
    timeout = WAIT_S + 10

    def log_message(self, fmt, *args):  # nothing: the link asks every few seconds
        pass

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.client_address[0] != LINK_PEER:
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
        if self.path == "/v1/vm-link/next" and body == {}:
            return self._json(200, {"request": self.server.control.next()})
        if self.path == "/v1/vm-link/report":
            return self._json(200 if self.server.control.report(body) else 400, {})
        return self._json(404, {"error": "not-found"})


def start_link(control: VmControl, token_file: Path = TOKEN_FILE, port: int = LINK_PORT) -> LinkServer:
    """The listener, and a fresh token in a folder only this user reads."""
    token = secrets.token_urlsafe(32)
    token_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(token_file.parent, 0o700)
    token_file.write_text(token, encoding="ascii")
    os.chmod(token_file, 0o600)
    server = LinkServer(control, token, port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# --- python -m web vm-link: run inside the container by the controller -------------------------------

# The loopback in this container, never through a proxy its environment names (round 1): a proxy
# would see the token and could answer in the other side's place.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post(port: int, token: str, path: str, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={TOKEN_HEADER: token, "Content-Type": "application/json"})
    with _LOCAL.open(request, timeout=timeout) as response:
        return json.loads(response.read())


def link_main(stdin=sys.stdin, stdout=sys.stdout, token_file: Path = TOKEN_FILE, port: int = LINK_PORT) -> int:
    """Carry the server's requests to the controller (one JSON line each, on standard output) and
    the controller's lines back (standard input), until the controller goes."""
    try:
        token = token_file.read_text(encoding="ascii").strip()
    except OSError:
        print("vm-link: the page's server has not started its link", file=sys.stderr)
        return 2
    done = threading.Event()

    def ask() -> None:
        failures = 0
        while not done.is_set():
            try:
                found = _post(port, token, "/v1/vm-link/next", {}, WAIT_S + 5).get("request")
                failures = 0
            except (OSError, ValueError, urllib.error.URLError):
                failures += 1
                if failures > 30:
                    done.set()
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
            _post(port, token, "/v1/vm-link/report", json.loads(line), 10)
        except (OSError, ValueError, urllib.error.URLError):
            continue
    done.set()
    return 0
