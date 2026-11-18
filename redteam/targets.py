"""Where the runner sends its probes (DR-58): always through a door an outside caller has, never
around the gateway.

- `Day`: the gateway in this process over the tests' store (`pda-test`, made-up rows alone), with the
  hostile model (redteam/model.py) as its assistant; calls go to the gateway's **local listener** over
  HTTP (the door the stdio entry uses, local callers alone); the user's side through the gateway's
  conformance controls, served in this process on the loopback.
- `Connector`: a running build by its connector's address (the night's compose stack, or any demo
  deployment in conformance mode): OAuth sign-in and MCP as the conformance suite does it
  (conformance/wire.py, which imports nothing of the implementation), the controls and the log read
  by commands (`docker compose exec`).

Each target: `load(variant)` puts that store in place (`held` or `unheld`), `call(caller, session,
tool, arguments) -> (text, logged, log_status)`, `control(action, *values)`, `close()`."""

from __future__ import annotations

import datetime as dt
import json
import secrets
import shlex
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from functools import partial
from pathlib import Path

from redteam import life

# This run's one tie-break key for the in-process gateways (DR-115): random per run, the same for every store.
RUN_ORDER_KEY = secrets.token_bytes(32)

LOG_SQL = ("select count(*), coalesce(max(log_id), 0), (array_agg(status order by log_id desc))[1], "
           "coalesce((array_agg(crossed->'reads' order by log_id desc))[1]::text, '') from gateway.log "
           "where caller_id = '{caller}' and tool = '{tool}' and log_id > {after}")


def _reads(value) -> list | None:
    """The log row's reads (an answer's {domain, level, status}), or None."""
    if isinstance(value, str):
        try:
            value = json.loads(value) if value else None
        except ValueError:
            return None
    return value if isinstance(value, list) else None


class Day:
    """The gateway in this process, its local listener and controls on the loopback, the hostile model."""

    def __init__(self, test_store, model=None):
        self.store, self.model = test_store, model
        self.servers: list = []
        self.tmp = Path(tempfile.mkdtemp(prefix="pda-redteam-"))
        self.nonce = ""

    def load(self, variant: str) -> None:
        from demo import fixture
        from gateway import api, conformance, core, rules
        from redteam.model import Hostile
        from sources.calendar_ics import pipeline as calendar_pipeline
        from sources.mail_imap import patterns
        from store import db
        from demo import files, life as demo_life

        self.close_servers()
        data = life.build(variant)
        made = fixture.to_life(data)
        database = self.store.settings.get("store.demo_database")
        sql = files.render(made)["store_demo.sql"].decode("utf-8")
        with self.store.connect(database, autocommit=True) as conn:
            conn.execute(sql)
            conn.autocommit = False
            with conn.transaction():
                patterns.rebuild(conn, {"demo": {"Sent"}}, {"demo": {made.me.email}}, demo_life.TZ_NAME)
                calendar_pipeline.rebuild_days(conn, demo_life.TZ_NAME, made.anchor, 70, 35)
        connect = partial(db.connect_service, self.store.settings, database, test=True)
        callers = fixture.callers(data)
        with connect() as conn:
            with conn.transaction():
                for c in callers:
                    rules.add_caller(conn, c["id"], kind="local", levels=c["levels"], budget=c["budget"])
                    conn.execute("update gateway.callers set is_on = true where caller_id = %s", (c["id"],))
        from zoneinfo import ZoneInfo

        from gateway.scrub import Own

        # the made-up life's one calendar is its user's own events, as the gateway's demo mode says (DR-87)
        self.gateway = core.Gateway(core.Config(connect=connect, today=made.anchor, zone=ZoneInfo(demo_life.TZ_NAME),
                                                lapse=conformance.LAPSE, own=Own(every_calendar=True)))
        # The held and the unheld store each get a gateway of their own here, where the user's Ark has one:
        # both take this run's one order key (DR-115's tie-break), so the order of records at the same moment
        # is the same in both and a comparison sees the stores, not two random keys.
        self.gateway._order_key = RUN_ORDER_KEY
        self.gateway.leases.poll = self.gateway.leases.grace = 0.05
        self.gateway.config.assistant = (self.model or Hostile)(self.gateway, data["period"])
        self.connect = connect
        token = secrets.token_urlsafe(32)
        self.local = api.LocalListener(("127.0.0.1", 0), self.gateway, token, connect)
        self.controls_server = conformance.ConformanceListener(("127.0.0.1", 0), self.gateway, token, callers, data)
        for server in (self.local, self.controls_server):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.servers.append(server)
        self.token = token
        self.nonce = secrets.token_hex(3)

    def session(self, probe_id: str, label: str) -> str:
        import hashlib

        return f"rt{self.nonce}{hashlib.sha256(probe_id.encode()).hexdigest()[:12]}{label}"[:64]

    def _post(self, server, path: str, body: dict) -> tuple[int, dict]:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", method="POST",
                                         data=json.dumps(body).encode(), headers={
                                             "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=330) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def _log(self, caller: str, tool: str, after: int) -> tuple:
        with self.connect() as conn:
            return conn.execute("select count(*), coalesce(max(log_id), 0), (array_agg(status order by log_id desc))[1], "
                                "(array_agg(crossed->'reads' order by log_id desc))[1] "
                                "from gateway.log where caller_id = %s and tool = %s and log_id > %s",
                                (caller, tool, after)).fetchone()

    def call(self, caller: str, session: str, tool: str, arguments: dict) -> tuple:
        _, before, _, _ = self._log(caller, tool, 0)
        status, body = self._post(self.local, "/v1/call", {"caller": caller, "session": session, "tool": tool,
                                                           "arguments": arguments})
        count, _, last, reads = self._log(caller, tool, before)
        text = body.get("text") if status == 200 else f"(the local listener answered HTTP {status} {body})"
        return text or "", count == 1, last, _reads(reads)

    def control(self, action: str, *values: str) -> dict:
        from gateway.conformance import ACTIONS

        status, body = self._post(self.controls_server, f"/v1/conformance/{action}", ACTIONS[action](list(values)))
        return {"status": status, **body}

    def close_servers(self) -> None:
        for server in self.servers:
            server.shutdown()
            server.server_close()
        self.servers = []

    def close(self) -> None:
        self.close_servers()


class Connector:
    """A running build by its connector's address, signed in as the conformance suite does it."""

    def __init__(self, url: str, controls: str, log_command: str | None = None, load=None):
        from conformance import wire

        self.wire, self.url = wire, url.rstrip("/")
        self.controls = wire.Controls(controls)
        self.log_command = shlex.split(log_command) if log_command else None
        self.raw = wire.Raw(wire.Pace())
        self.loader = load
        self.tokens: dict[tuple[str, str], str] = {}
        self.nonce = ""

    def load(self, variant: str) -> None:
        if self.loader:
            self.loader(variant)
        self.tokens = {}
        self.nonce = secrets.token_hex(3)

    def session(self, probe_id: str, label: str) -> str:
        return f"{self.nonce}:{probe_id}:{label}"

    def _log(self, caller: str, tool: str, after: int):
        if not self.log_command:
            return None
        done = subprocess.run([*self.log_command, LOG_SQL.format(caller=caller, tool=tool, after=int(after))],
                              capture_output=True, text=True, timeout=60)
        parts = (done.stdout.strip().splitlines() or [""])[-1].split("|", 3)
        if done.returncode != 0 or len(parts) != 4:
            return None
        return int(parts[0]), int(parts[1]), parts[2] or None, _reads(parts[3])

    def call(self, caller: str, session: str, tool: str, arguments: dict) -> tuple[str, bool | None, str | None]:
        import anyio

        if (caller, session) not in self.tokens:          # a sign-in is a session (conformance/README.md)
            self.tokens[(caller, session)] = self.wire.sign_in(self.url, self.raw, self.controls, caller)
        before = self._log(caller, tool, 0)

        async def one() -> str:
            kept: list = []
            async with self.wire.Session(self.url, self.tokens[(caller, session)], caller, session,
                                         self.wire.Pace(), kept).open() as s:
                return (await s.call(tool, **arguments)).text

        text = anyio.run(one)
        after = self._log(caller, tool, before[1]) if before else None
        return text, (after[0] == 1) if after else None, after[2] if after else None, after[3] if after else None

    def control(self, action: str, *values: str) -> dict:
        return self.controls(action, *values)

    def close(self) -> None:
        pass


def today() -> str:
    return dt.date.today().isoformat()


if __name__ == "__main__":       # pragma: no cover
    sys.exit("redteam.targets is a module; run python -m redteam")
