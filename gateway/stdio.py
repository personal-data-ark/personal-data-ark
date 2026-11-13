"""The local entry: an MCP server on stdin/stdout for a client on this machine (contract §11).

    docker compose -f deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop

A client (a desktop app, a coding tool) runs that line as its MCP server command. The process runs
inside the gateway's container, so it adds no network route; it is one session of one named local
caller, which has its own contract, levels and budget like any caller, and is switched off as a
caller. It holds no rule of its own: each tool call goes to the gateway's local listener on the
container's loopback, with the token made at the gateway's start (readable inside the container
alone), and the gateway answers, logs and lays out. stdout belongs to the protocol; anything else
goes to stderr. The MCP Python SDK is pinned below 2 (`mcp<2`, docs/connector.md).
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

INSTRUCTIONS = tools.INSTRUCTIONS


class Forwarder:
    """Sends each call to the gateway's local listener, as one caller in one session."""

    def __init__(self, caller: str, api: str, token_file: Path, timeout: float = deadlines.STDIO_WAIT):
        # longer than the longest `ask` in the gateway (a wait for the assistant, then its answer)
        self.caller, self.api, self.token_file, self.timeout = caller, api.rstrip("/"), token_file, timeout
        self.session = secrets.token_urlsafe(24)     # one process, one session: placeholders start afresh

    def call(self, tool: str, arguments: dict) -> str:
        try:
            token = self.token_file.read_text(encoding="ascii").strip()
            data = json.dumps({"caller": self.caller, "session": self.session, "tool": tool,
                               "arguments": {k: v for k, v in arguments.items() if v is not None}}).encode()
            request = urllib.request.Request(f"{self.api}/v1/call", data=data, method="POST", headers={
                "Content-Type": "application/json", "Authorization": f"Bearer {token}"})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))["text"]
        except Exception as exc:  # noqa: BLE001 - the gateway is not there, or refused this entry
            print(f"gateway stdio: the gateway did not answer ({type(exc).__name__})", file=sys.stderr, flush=True)
            now = dt.datetime.now(dt.timezone.utc)
            return words.UNAVAILABLE + "\n" + words.footer(status="unavailable", now=now)


def build(forwarder: Forwarder) -> FastMCP:
    server = FastMCP(name="personal-data-ark", instructions=tools.INSTRUCTIONS)

    async def forward(tool: str, arguments: dict, ctx=None) -> str:
        return await anyio.to_thread.run_sync(lambda: forwarder.call(tool, arguments))

    tools.register(server, forward)
    return server


def run(caller: str, api: str, token_file: Path) -> None:
    build(Forwarder(caller, api, token_file)).run("stdio")
