"""The host-side door: the one way in to the action agent's VM (stage J, DR-53).

The route runs one way (PDA-53): this machine opens a connection to the agent's listener in the VM
(the VM's address, the agent's port, which the port ACLs open to this machine's address alone), hands
it a request and reads its reply; the VM opens nothing towards this machine but the proxy. The door
itself listens on this machine's 127.0.0.1 alone, at the door's port, and answers a peer only when it
is this machine (loopback) and carries the token the door writes at each start (`secrets/door.token`,
gitignored; a bearer token, compared in constant time).

It serves:

    GET  /v1/door/health      {"door": "ok", "agent": "answers" | "silent"}
    POST /v1/door/netcheck    {}: the VM's network check, judged here: {"passed", "verdict", "lines"}
    POST /v1/door/act         {"action": {...}, "hash": "<sha256>", "approval": "<signature>" | null}
                              (stage K, DR-65, DR-68): an approved action, as the gateway handed it
                              out; checked here (its shape, its hash, its lapse by this machine's
                              clock, and never further ahead than a card is given: LAPSE_WINDOW and
                              CLOCK_ALLOWANCE; the user's approval signed by the page's key as this
                              machine pinned it, never twice through this door, kept in a record
                              beside the token until the card's lapse) and then handed to the VM's
                              agent, which checks it again before it acts. An approval missing or
                              not the page's signature is refused before the VM is asked, written to
                              this process's log, and reported `unknown` (`not-approved`: some part
                              of the chain carried what the user never approved):
                              {"card", "hash", "outcome": "done" | "refused" | "failed" | "unknown",
                               "why"?, "status"?, "sent"?}

Whatever the VM sends back is hostile data: a reply longer than REPLY_MAX, not one JSON line, or not
of the expected shape is refused (502 `bad-report`; for an action, outcome `unknown`, since it may
have run); the network check's outcomes are matched to the targets this machine computes itself from
the settings, so the VM cannot add, rename or drop one (a target it leaves out counts as not tested).
An action's report passes on fixed words and numbers alone (act.WHY, the page's HTTP status, the
names of the fields sent, which must be the card's): never a word the page or the VM wrote.

The agent in the VM answers only a request carrying the door's key (the review, M5): a secret made
with each seed (`python -m action_agent seed`), put on the VM's seed disc and in the VM's folder on
this machine (`agent.key`, under the folder's own ACL: SYSTEM, Administrators and the user who built
it), read here at each request (a rebuild makes a new one). It is never logged, never sent but to
the VM's address, and never shown in a reply.
"""

from __future__ import annotations

import datetime as dt
import hmac
import importlib.util
import threading
import json
import re
import secrets
import socket
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from action_agent import secret_files

BODY_MAX = 16384
REPLY_MAX = 512 * 1024
AGENT_S = 5            # connecting to the agent, and a hello's reply
CHECK_S = 150          # the network check's reply (it runs in the VM)
ACT_S = 90             # an action's reply (the page read, the form sent)
LAPSE_WINDOW = dt.timedelta(minutes=10)       # gateway/actions.py LAPSE: a card lapses this long after it is raised
CLOCK_ALLOWANCE = dt.timedelta(seconds=60)    # the containers' and this machine's clocks may differ a little
HANDED_MOST = 1000                            # cards in the record at once (each kept until its lapse)
LOOPBACK = ("127.0.0.1", "::1")
_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_HANDED_LINE = re.compile(r"^c-[A-Za-z0-9_-]{16,40} \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_GOT = re.compile(r"^(answered|refused|timeout|no-route|error-(-?\d{1,5}|None))$")


def netcheck_module():
    """action_agent/vm/netcheck.py, the VM's own check: its targets and its judge, used here too."""
    spec = importlib.util.spec_from_file_location("pda_vm_netcheck", Path(__file__).resolve().parent / "vm" / "netcheck.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def act_module():
    """action_agent/vm/act.py, the VM's own gate: the action's shape and hash, checked here too."""
    spec = importlib.util.spec_from_file_location("pda_vm_act", Path(__file__).resolve().parent / "vm" / "act.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lapse(lapses_at) -> dt.datetime | None:
    """A lapse of the one shape (`YYYY-MM-DDTHH:MM:SSZ`, nothing after it), as a time; None otherwise."""
    if not (isinstance(lapses_at, str) and _AT.fullmatch(lapses_at)):
        return None
    try:
        return dt.datetime.strptime(lapses_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def lapsed(action: dict, now: dt.datetime) -> bool:
    """Whether the action's lapse has passed; a lapse that is not one (Part K's third fix round, L-a) is
    taken as passed: refused, never raised."""
    at = _lapse(action.get("lapses_at"))
    return at is None or at <= now


def too_far(action: dict, now: dt.datetime) -> bool:
    """A signed lapse further ahead than the gateway gives a card (Part K's second fix round, M1): the
    page signs none such, so one that comes here was not made by the gateway and the page together."""
    at = _lapse(action.get("lapses_at"))
    return at is None or at > now + LAPSE_WINDOW + CLOCK_ALLOWANCE


def checked_acted(reply: dict, action: dict, hashed: str, why: tuple) -> dict:
    """The VM's report on an action, of its one shape, as the door passes it on; BadReport otherwise."""
    if reply.get("kind") != "acted" or reply.get("card") != action["card"] or reply.get("hash") != hashed:
        raise BadReport("not this action's report")
    outcome = reply.get("outcome")
    out = {"card": action["card"], "hash": hashed, "outcome": outcome}
    if outcome == "done":
        status, sent = reply.get("status"), reply.get("sent")
        if set(reply) != {"kind", "card", "hash", "outcome", "status", "sent"} or isinstance(status, bool) \
                or not isinstance(status, int) or not 100 <= status <= 599 \
                or sent != [f["name"] for f in action["fields"]]:
            raise BadReport("not a report of the approved fields")
        return {**out, "status": status, "sent": sent}
    if outcome in ("refused", "failed") and set(reply) == {"kind", "card", "hash", "outcome", "why"} \
            and reply["why"] in why:
        return {**out, "why": reply["why"]}
    raise BadReport("not a report of a known outcome")


def new_token(path: Path) -> str:
    """A fresh token for this start, written locked: readable and changeable by this machine's user,
    SYSTEM and the Administrators alone (action_agent/secret_files.py; the folder is gitignored)."""
    token = secrets.token_urlsafe(32)
    secret_files.write(path, token + "\n")
    return token


class Handed:
    """The cards this door passed on, each with its lapse (Part K's second fix round, L3), kept in a
    file beside the door's token (`secrets/door-handed.txt`, locked like it), so that a restart of the
    host side, or a rebuild of the VM (whose own record starts afresh), does not let a card through
    twice while it could still run. One card a line, `<card> <lapse>`; a card stays until its lapse
    (and the clocks' allowance) has passed, when the door refuses it as lapsed anyway. A file that
    cannot be read or trusted, or holds a line of another shape, refuses every action
    (`door-not-recorded`, which the card words as this machine's host side's) until it is fixed: it never
    starts empty, and it is read again at each action while it is broken, so fixing it (or locking it)
    needs no restart (the third fix round, L-b). No file: nothing passed yet. `path` None: memory alone."""

    def __init__(self, path: Path | None = None):
        self.path = path
        self.cards: dict[str, str] = {}
        self.broken: str | None = None
        self.lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        """Read the record (again): the cards in it, or why it cannot be used (`broken`)."""
        self.cards, self.broken = {}, None
        if self.path is None:
            return
        path = self.path
        try:
            text = secret_files.read(path)
        except secret_files.Unsafe as exc:
            self.broken = str(exc)
            return
        except (OSError, UnicodeError) as exc:
            self.broken = f"{path} cannot be read ({type(exc).__name__})"
            return
        lines = (text or "").split("\n")
        if lines[-1] != "" or not all(_HANDED_LINE.fullmatch(line) and _lapse(line.split(" ")[1]) is not None
                                      for line in lines[:-1]):
            self.broken = f"{path} holds a line that is not a card and its lapse: fix or remove it"
            return
        self.cards = dict(line.split(" ") for line in lines[:-1])

    def take(self, card: str, lapses_at: str, now: dt.datetime) -> str | None:
        """None the first time a card comes (written down before it goes on); else why not."""
        with self.lock:
            if self.broken:
                self._load()                    # fixed since? (no restart needed)
            if self.broken:
                sys.stderr.write(f"door: refused card {card}: the record of cards passed on is not usable: "
                                 f"{self.broken}\n")
                return "door-not-recorded"
            if card in self.cards:
                return "run-before"
            kept = {c: at for c, at in self.cards.items() if (_lapse(at) or now) > now - CLOCK_ALLOWANCE}
            if len(kept) >= HANDED_MOST:
                sys.stderr.write(f"door: refused card {card}: {HANDED_MOST} cards are recorded and none has lapsed yet\n")
                return "door-not-recorded"
            kept[card] = lapses_at
            if self.path is not None:
                try:
                    secret_files.write(self.path, "".join(f"{c} {at}\n" for c, at in kept.items()))
                except (OSError, secret_files.Unsafe) as exc:
                    sys.stderr.write(f"door: refused card {card}: it could not be written down: {exc}\n")
                    return "door-not-recorded"
            self.cards = kept
            return None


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
        if isinstance(got, str) and _GOT.fullmatch(got):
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
    clock: Callable = lambda: dt.datetime.now(dt.timezone.utc)
    approval_key: Callable[[], bytes | None] = lambda: None   # the page's pinned public key (action_agent/approval.py)
    handed_file: Path | None = None          # the record of the cards passed on (Handed); None: memory alone

    def asking(self, request: dict, timeout: float) -> dict:
        """One request to the agent, with the key."""
        return self.ask(self.vm_address, self.agent_port, {**request, "key": self.key()}, timeout)


class DoorServer(ThreadingHTTPServer):
    daemon_threads = True
    # Its port is its own (round 1 review, infrastructure L1): the standard library's default sets
    # SO_REUSEADDR, which on Windows lets a later socket bind the same port and take its callers (and
    # lets the door start on a port another program already listens on). Without it, and with
    # SO_EXCLUSIVEADDRUSE on Windows, a second bind is refused either way round.
    allow_reuse_address = False
    allow_reuse_port = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, config: DoorConfig):
        self.config = config
        self.netcheck = netcheck_module()
        self.act = act_module()
        self.handed = Handed(config.handed_file)   # the cards this door passed on (once each)
        super().__init__(address, DoorHandler)

    def act_on(self, body) -> dict:
        """One approved action through the door: its checks, the VM's agent, the report's shape."""
        act, c = self.act, self.config
        action = body.get("action") if isinstance(body, dict) else None
        hashed = body.get("hash") if isinstance(body, dict) else None
        card = action.get("card") if isinstance(action, dict) and isinstance(action.get("card"), str) else None
        base = {"card": card, "hash": hashed if isinstance(hashed, str) else None}
        if not isinstance(body, dict) or set(body) != {"action", "hash", "approval"}:
            return {**base, "outcome": "refused", "why": "bad-action"}
        problem = act.shape_problem(action)
        if problem:
            return {**base, "outcome": "refused", "why": problem}
        if not isinstance(hashed, str) or act.digest(action) != hashed:
            return {**base, "outcome": "refused", "why": "hash-differs"}
        now = c.clock()
        if lapsed(action, now):
            return {**base, "outcome": "refused", "why": "lapsed"}
        if too_far(action, now):
            sys.stderr.write(f"door: refused card {card}: its lapse is further ahead than a card is given\n")
            return {**base, "outcome": "refused", "why": "lapse-too-far"}
        problem = act.approved(action, hashed, body["approval"], c.approval_key())
        if problem == "no-approval-key":
            return {**base, "outcome": "refused", "why": problem}
        if problem:
            sys.stderr.write(f"door: refused card {card}: its approval is not the page's signature of this action\n")
            return {**base, "outcome": "unknown", "why": problem}
        problem = self.handed.take(card, action["lapses_at"], now)
        if problem:
            return {**base, "outcome": "refused", "why": problem}
        try:
            reply = c.asking({"kind": "act", "action": action, "hash": hashed, "approval": body["approval"]}, ACT_S)
        except ConnectionRefusedError:
            return {**base, "outcome": "failed", "why": "vm-silent"}
        except OSError:
            return {**base, "outcome": "unknown", "why": "vm-silent"}
        except BadReport:
            return {**base, "outcome": "unknown", "why": "bad-report"}
        try:
            return checked_acted(reply, action, hashed, (*act.WHY, "lapsed"))
        except BadReport:
            return {**base, "outcome": "unknown", "why": "bad-report"}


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
        if self.path not in ("/v1/door/netcheck", "/v1/door/act"):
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
        if self.path == "/v1/door/act":
            return self._json(200, self.server.act_on(body))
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
