"""The local entry: an MCP server on stdin/stdout for a client on this machine (contract §11).

    docker compose -f deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop [--demo-only]

A client (a desktop app, a coding tool) runs that line as its MCP server command. The process runs
inside the gateway's container, so it adds no network route; it is one session of one named local
caller, which has its own contract, levels and budget like any caller, and is switched off as a
caller. It holds no rule of its own: each tool call goes to the gateway's local listener on the
container's loopback, with the token made at the gateway's start (readable inside the container
alone), and the gateway answers, logs and lays out. stdout belongs to the protocol; anything else
goes to stderr. The MCP Python SDK is pinned below 2 (`mcp<2`, docs/connector.md).

With `--demo-only` (the line the demo installer prints, DR-235) the entry serves the made-up life alone: it asks the
listener's health (`/v1/health`, the served database's mark) when it starts and before each call, and refuses a
gateway that says anything but `demo`. At the start it exits (2) when the gateway says `own` or `unmarked`; a call is
never forwarded unless the health has just said `demo`, and is answered as unavailable otherwise. Each call it sends
says `demo_only`, and the local listener refuses such a call itself (409 `not-demo`) unless it serves the made-up
life, so the check holds at the gateway too, whichever project the line reached (DR-253). The token never leaves the
container: the client is handed the protocol's answers alone.
"""

from __future__ import annotations

import datetime as dt
import json
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

import anyio
from mcp.server.fastmcp import FastMCP

from gateway import words
from pda import deadlines, tools
from store.catalog import terms

INSTRUCTIONS = tools.INSTRUCTIONS


class Forwarder:
    """Sends each call to the gateway's local listener, as one caller in one session."""

    def __init__(self, caller: str, api: str, token_file: Path, timeout: float = deadlines.STDIO_WAIT,
                 demo_only: bool = False):
        # longer than the longest `ask` in the gateway (a wait for the assistant, then its answer)
        self.caller, self.api, self.token_file, self.timeout = caller, api.rstrip("/"), token_file, timeout
        self.demo_only = demo_only
        self.session = secrets.token_urlsafe(24)     # one process, one session: placeholders start afresh

    @staticmethod
    def _opener():
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def mode(self) -> str | None:
        """The served database's mark as the local listener says it now (`demo`, `own`, `unmarked`), or None when it
        does not answer."""
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
            request = urllib.request.Request(f"{self.api}/v1/health", headers={"Authorization": f"Bearer {token}"})
            with self._opener().open(request, timeout=10) as resp:
                said = json.loads(resp.read(4096).decode("utf-8"))
        except Exception:  # noqa: BLE001 - not there, or not this gateway's answer: no mode
            return None
        mode = said.get("mode") if isinstance(said, dict) else None
        return mode if mode in ("demo", "own", "unmarked") else None

    def call(self, tool: str, arguments: dict) -> str:
        if self.demo_only:
            mode = self.mode()
            if mode != "demo":
                print(f"gateway stdio: --demo-only, and the gateway serves {mode or 'nothing that answers'}, not the "
                      "made-up life: the call was not forwarded", file=sys.stderr, flush=True)
                now = dt.datetime.now(dt.timezone.utc)
                return words.UNAVAILABLE + "\n" + words.footer(status="unavailable", now=now)
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
            body = {"caller": self.caller, "session": self.session, "tool": tool,
                    "arguments": {k: v for k, v in arguments.items() if v is not None}}
            if self.demo_only:
                body["demo_only"] = True    # the listener's own half: it refuses the call unless it serves demo
            data = json.dumps(body).encode()
            request = urllib.request.Request(f"{self.api}/v1/call", data=data, method="POST", headers={
                "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
            with self._opener().open(request, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))["text"]
        except Exception as exc:  # noqa: BLE001 - the gateway is not there, or refused this entry
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 409:
                print("gateway stdio: --demo-only, and the gateway refused the call: it does not serve the made-up "
                      "life", file=sys.stderr, flush=True)
            else:
                print(f"gateway stdio: the gateway did not answer ({type(exc).__name__})", file=sys.stderr, flush=True)
            now = dt.datetime.now(dt.timezone.utc)
            return words.UNAVAILABLE + "\n" + words.footer(status="unavailable", now=now)


def build(forwarder: Forwarder) -> FastMCP:
    server = FastMCP(name="personal-data-ark", instructions=tools.INSTRUCTIONS)

    async def forward(tool: str, arguments: dict, ctx=None) -> str:
        return await anyio.to_thread.run_sync(lambda: forwarder.call(tool, arguments))

    tools.register(server, forward, terms=terms.described())     # the catalog's terms (GF7, DR-261)
    return server


def refused_at_start(forwarder: Forwarder) -> str | None:
    """With `--demo-only`: why the entry refuses to start (a gateway that says it serves another database), else None.
    A gateway that does not answer yet is not refused here: each call asks again (DR-235)."""
    if not forwarder.demo_only:
        return None
    mode = forwarder.mode()
    if mode in ("own", "unmarked"):
        return (f"gateway stdio: --demo-only, and this gateway serves the {mode} store, not the made-up life: "
                "refused, nothing served")
    return None


def run(caller: str, api: str, token_file: Path, demo_only: bool = False) -> int:
    forwarder = Forwarder(caller, api, token_file, demo_only=demo_only)
    why = refused_at_start(forwarder)
    if why:
        print(why, file=sys.stderr, flush=True)
        return 2
    build(forwarder).run("stdio")
    return 0
