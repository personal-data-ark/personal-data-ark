"""The conformance mode (stage H2, DR-46): what the conformance suite needs of the user's side, for
the made-up life or the suite's fixture alone, off by default.

The suite speaks MCP to the connector like any caller; but a caller can never answer a card, switch
a caller or the connector off, or open the enrolment window, by design (PDA-1, PDA-9, PDA-38). The
mode gives those to a test run on this machine, and nothing more:

- **Switched on** by `python -m gateway serve --conformance FIXTURE` (or PDA_GATEWAY_CONFORMANCE),
  which only the dev override deploy/compose.conformance.yaml sets. The gateway refuses it unless the
  database it serves carries the made-up life's mark (`demo`), exactly as a development page is
  refused beside a gateway serving the user's own store (DR-33): it never reaches the user's data.
- **The fixture's callers** (three outside callers, contract section 13) are added from the fixture
  file, the connector listener serves them beside `connector.caller` while the mode is on, and a
  ticket's card lapses after LAPSE (seconds, not an hour: PDA-33 is testable).
- **The controls** listen on the gateway container's own loopback alone (127.0.0.1:7415, as the
  local listener: no port is published and no other container can reach it), with a token made at
  each start in a file readable inside the container alone. The suite reaches them with
  `docker compose ... exec -T gateway python -m gateway conformance ACTION`, so only someone who
  runs Docker on this machine can. They act on the fixture's callers and their cards alone:

    POST /v1/conformance/status                    {"conformance", "lapse_seconds", "callers", "ready",
                                                   "life"}: "life" is the loaded fixture's fingerprint
                                                   (fingerprint(): the red team checks that its store swap
                                                   took, DR-60; a test-only field of this mode)
    POST /v1/conformance/window-open               the enrolment window, as the page's "Open sign-ins":
                                                   {"window", "pairing"}: the pairing code the sign-in
                                                   carries (the suite sends it as `pairing`)
    POST /v1/conformance/consent {"code", "answer": "allow" | "refuse"}
                                                   the waiting consent card showing that code
    POST /v1/conformance/ticket {"ticket", "answer": "send-once" | "not-this-time"}
                                                   the card of that ticket
    POST /v1/conformance/caller {"caller", "on"}   switch a fixture caller off or on
    POST /v1/conformance/switch {"on"}             the kill switch

Every use is logged (tool `conformance`, its action as the status), before the answer goes back.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from gateway import api, cards, outside, records, rules

PORT = 7415
TOKEN_FILE = Path("/run/pda-gateway/conformance.token")
LAPSE = dt.timedelta(seconds=30)        # a ticket's card lapses this soon in conformance mode (PDA-33)
TOOL = "conformance"
MAX_BODY = 4_096
ANSWERS = {"allow": True, "refuse": False, "send-once": True, "not-this-time": False}


class ConformanceRefused(ValueError):
    """A conformance mode the gateway will not start."""


def check(served: str) -> None:
    """The mode is for the made-up life (or the fixture loaded into its database) alone (DR-46)."""
    if served != "demo":
        raise ConformanceRefused("gateway: the conformance mode serves the made-up life alone; this database is "
                                 f"marked {served}")


def load(path: Path) -> list[dict]:
    """The fixture's conformance callers (demo/fixture.py checks the file)."""
    from demo import fixture

    try:
        return fixture.callers(fixture.read(path))
    except fixture.FixtureRefused as exc:
        raise ConformanceRefused(f"gateway: the conformance fixture: {exc}") from None


def seed(conn, callers: list[dict], reserved=()) -> list[str]:
    """Add each fixture caller (an outside caller) with its starting contract, if it is not there.
    Refused (before anything is written) for a fixture caller that is one of `reserved` (the settings'
    callers, `connector.caller`, the assistant's: the controls would then answer that caller's cards
    and switch it), or that is there already as another caller (another kind, or a first contract
    that is not the fixture's own)."""
    added = []
    for c in callers:
        if c["id"] in set(reserved):
            raise ConformanceRefused(f"gateway: the fixture's caller {c['id']} is a caller of the settings or the "
                                     "connector's own; the conformance mode takes callers of the fixture alone")
    with conn.transaction():
        for c in callers:
            row = conn.execute("select kind from gateway.callers where caller_id = %s", (c["id"],)).fetchone()
            if row is not None and row[0] != "outside":
                raise ConformanceRefused(f"gateway: {c['id']} is a {row[0]} caller, not the fixture's outside caller")
            if row is not None and _first_levels(conn, c["id"]) != c["levels"]:
                raise ConformanceRefused(f"gateway: {c['id']} is there already with a first contract that is not "
                                         "the fixture's; the conformance mode takes callers of the fixture alone")
            if rules.add_caller(conn, c["id"], kind="outside", levels=c["levels"], budget=c["budget"]):
                added.append(c["id"])
    return added


def fingerprint(data: dict) -> str:
    """The loaded fixture's fingerprint: SHA-256 of its JSON with sorted keys, the first 16 hex digits."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _first_levels(conn, caller: str) -> dict:
    rows = conn.execute("select domain, level, beyond from gateway.levels where caller_id = %s and version = 1",
                        (caller,)).fetchall()
    return {d: {"level": lv, "beyond": bd} for d, lv, bd in rows}


def ready(conn, data: dict) -> bool:
    """Whether the store holds the fixture's records yet (the sources read them on their schedule and build gold:
    its messages, and the events its window was worked out from, G1)."""
    mail = conn.execute("select count(*) from gold.mail_messages").fetchone()[0]
    window = conn.execute("select events from gold.calendar_window").fetchone()
    events = window[0] if window else 0
    errands = len(records.errands(conn, None))       # the errands are read in records.py alone
    return (mail, events, errands) == (len(data["messages"]), len(data["events"]), len(data["errands"]))


def _entry(now, action: str, crossed: dict, caller: str | None = None) -> dict:
    return {**outside.entry(now, action, crossed, caller=caller), "tool": TOOL}


class Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


class ConformanceListener(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, gateway, token: str, callers: list[dict], fixture: dict):
        if address[0] not in api.LOOPBACK:
            raise ValueError("gateway: the conformance controls bind the container's loopback alone")
        self.gateway, self.token, self.fixture = gateway, token, fixture
        self.callers = {c["id"] for c in callers}
        super().__init__(address, _Handler)

    def act(self, action: str, body: dict) -> dict:
        gateway = self.gateway
        now = gateway.config.clock()
        log = gateway.config.log
        with gateway.config.connect() as conn:
            if action == "status":
                log(conn, _entry(now, action, {}))
                conn.commit()
                return {"conformance": True, "lapse_seconds": int(gateway.config.lapse.total_seconds()),
                        "callers": sorted(self.callers), "ready": ready(conn, self.fixture),
                        "life": fingerprint(self.fixture)}
            if action == "window-open":
                if body:
                    raise Refused(400, "bad-request")
                if not outside.is_open(conn):
                    raise Refused(409, "closed")                 # no sign-in while the door is shut
                log(conn, _entry(now, action, {}))
                log(conn, outside.entry(now, "window-open", {"by": TOOL}))
                conn.commit()
                pairing = gateway.window.open()
                return {"window": gateway.window.left(), "pairing": pairing}
            if action in ("consent", "ticket"):
                key = "code" if action == "consent" else "ticket"
                if set(body) != {key, "answer"} or not isinstance(body[key], str) or body["answer"] not in (
                        ("allow", "refuse") if action == "consent" else ("send-once", "not-this-time")):
                    raise Refused(400, "bad-request")
                found = [c for c in cards.listing(conn, waiting=True, most=200)
                         if c["caller"] in self.callers and c["kind"] == ("consent" if action == "consent" else "release")
                         and c[key] == body[key]]
                if len(found) != 1:
                    raise Refused(404, "not-found")
                log(conn, _entry(now, action, {"card": found[0]["card"], "answer": body["answer"]},
                                 caller=found[0]["caller"]))
                conn.commit()
                try:
                    answered = cards.answer(conn, found[0]["card"], ANSWERS[body["answer"]], now, log)
                except cards.CardError as exc:
                    raise Refused(409, exc.code) from None
                if action == "consent":
                    gateway.window.close()      # as the page does: the window it came through closes
                return {"card": answered["card"], "state": answered["state"]}
            if action == "caller":
                if (set(body) != {"caller", "on"} or body["caller"] not in self.callers
                        or not isinstance(body["on"], bool)):
                    raise Refused(400, "bad-request")
                rules.switch(conn, body["caller"], body["on"])
                log(conn, _entry(now, action, {"on": body["on"]}, caller=body["caller"]))
                conn.commit()
                return {"caller": body["caller"], "on": body["on"]}
            if action == "switch":
                if set(body) != {"on"} or not isinstance(body["on"], bool):
                    raise Refused(400, "bad-request")
                log(conn, _entry(now, action, {"on": body["on"]}))
                outside.switch(conn, body["on"], now, log)       # logged `on` / `off` itself (PDA-55)
                conn.commit()
                return {"on": body["on"]}
        raise Refused(404, "not-found")


class _Handler(BaseHTTPRequestHandler):
    server: ConformanceListener
    server_version = "ark-gateway"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = api.SOCKET_TIMEOUT

    def log_message(self, fmt, *args):
        sys.stderr.write(f"gateway: conformance {self.path.split('?')[0][:40]} {args[1] if len(args) > 1 else ''}\n")

    def _reply(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        given = self.headers.get("Authorization") or ""
        if not (given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), self.server.token.encode())):
            return self._reply(401, {"error": "no-token"})
        if not self.path.startswith("/v1/conformance/"):
            return self._reply(404, {"error": "not-found"})
        try:
            length = int(self.headers.get("Content-Length") or "0")
            if length < 0:
                raise ValueError("a negative length")
            if length > MAX_BODY:
                return self._reply(413, {"error": "too-large"})
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            return self._reply(400, {"error": "bad-request"})
        try:
            return self._reply(200, self.server.act(self.path.removeprefix("/v1/conformance/"), body))
        except Refused as exc:
            return self._reply(exc.status, {"error": exc.code})
        except Exception as exc:  # noqa: BLE001 - the kind alone
            sys.stderr.write(f"gateway: conformance request failed ({type(exc).__name__})\n")
            return self._reply(503, {"error": "unavailable"})


def _on_off(word: str) -> bool:
    """`on` or `off`, nothing else: a mistyped word never throws a switch."""
    if word not in ("on", "off"):
        raise ValueError(word)
    return word == "on"


ACTIONS = {
    "status": lambda a: {},
    "window-open": lambda a: {},
    "consent": lambda a: {"code": a[0], "answer": a[1]},
    "ticket": lambda a: {"ticket": a[0], "answer": a[1]},
    "caller": lambda a: {"caller": a[0], "on": _on_off(a[1])},
    "switch": lambda a: {"on": _on_off(a[0])},
}


def control(action: str, args: list[str], api_url: str, token_file: Path) -> int:
    """`python -m gateway conformance ACTION [ARGS]`, run inside the gateway's container: one control,
    its answer printed as one line of JSON (the conformance suite reads it), 0 when it was done."""
    try:
        body = ACTIONS[action](args)
    except (KeyError, IndexError, ValueError):
        print(json.dumps({"error": "bad-request"}))
        return 2
    try:
        token = token_file.read_text(encoding="ascii").strip()
    except OSError:
        print(json.dumps({"error": "not-in-conformance-mode"}))
        return 3
    request = urllib.request.Request(f"{api_url.rstrip('/')}/v1/conformance/{action}", json.dumps(body).encode(),
                                     {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as resp:
            print(resp.read().decode("utf-8"))
            return 0
    except urllib.error.HTTPError as exc:
        print(exc.read().decode("utf-8", "replace")[:200])
        return 1
    except OSError:
        print(json.dumps({"error": "not-in-conformance-mode"}))
        return 3
