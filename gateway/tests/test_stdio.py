"""The local entry: a local MCP client (the SDK's own) starts `python -m gateway stdio` as a
subprocess, lists the tools and reads made-up records through the gateway's local listener; the
listener admits only its start's token, local callers, and binds the loopback alone."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gateway import api, rules, words

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def listener(gateway, connect, tmp_path):
    token_file = tmp_path / "run" / "local.token"
    token = api.make_token(token_file)
    server = api.LocalListener(("127.0.0.1", 0), gateway, token, connect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, token_file
    server.shutdown()
    server.server_close()


def _texts(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")


async def _speak(port: int, token_file: Path, caller: str) -> dict:
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "gateway", "stdio", "--caller", caller, "--api",
                                         f"http://127.0.0.1:{port}", "--token-file", str(token_file)],
                                   cwd=str(REPO), env={**os.environ, "PYTHONPATH": str(REPO)})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            errands = await session.call_tool("get_details", {"domain": "errands", "purpose": "planning the week",
                                                              "level": "basics"})
            mail = await session.call_tool("get_details", {"domain": "mail", "purpose": "who wrote this week",
                                                           "level": "basics", "period": "week"})
            again = await session.call_tool("get_details", {"domain": "mail", "purpose": "the same again",
                                                            "level": "basics", "period": "week"})
            refused = await session.call_tool("get_details", {"domain": "mail"})
            ask = await session.call_tool("ask", {"question": "What is on?", "purpose": "planning"})
            return {"tools": sorted(t.name for t in tools.tools), "errands": _texts(errands), "mail": _texts(mail),
                    "again": _texts(again), "refused": _texts(refused), "ask": _texts(ask)}


def test_a_local_mcp_client_lists_the_tools_and_reads_made_up_records(listener, caller, made):
    server, token_file = listener
    name = caller(kind="local", mail=("basics", "ask"), errands=("basics", "ask"))
    got = asyncio.run(_speak(server.server_address[1], token_file, name))
    assert got["tools"] == ["ask", "get_answer", "get_details"], "exactly the contract's tools (PDA-1)"
    for errand in made.errands:
        assert f'"{errand.title}"' in got["errands"]
    assert words.parse_footer(got["errands"])["contract"] == f"{name}@1"
    assert "Person A" in got["mail"] and got["mail"].split("-- pda --")[0] == got["again"].split("-- pda --")[0], \
        "one process is one session: the same placeholders"
    assert words.parse_footer(got["refused"])["reason"] == "no-purpose"
    assert words.parse_footer(got["ask"])["status"] == "unavailable"


def test_a_new_entry_process_is_a_new_session(listener, caller):
    server, token_file = listener
    name = caller(kind="local", mail=("basics", "ask"))
    one = asyncio.run(_speak(server.server_address[1], token_file, name))
    two = asyncio.run(_speak(server.server_address[1], token_file, name))
    assert one["mail"].split("-- pda --")[0] == two["mail"].split("-- pda --")[0], "both start at A, in the same order"
    sessions = {s for (c, s) in server.gateway.sessions._sessions if c == name}
    assert len(sessions) == 2


def _post(port: int, body: dict, token: str | None) -> tuple[int, dict]:
    request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/call", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_the_local_listener_admits_its_token_and_local_callers_alone(listener, caller, connect):
    server, token_file = listener
    port, token = server.server_address[1], token_file.read_text(encoding="ascii")
    call = {"caller": caller(kind="local"), "session": "s-12345678", "tool": "get_details",
            "arguments": {"domain": "errands", "purpose": "x"}}
    assert _post(port, call, None)[0] == 401
    assert _post(port, call, token + "x")[0] == 401
    status, reply = _post(port, call, token)
    assert status == 200 and words.parse_footer(reply["text"])["status"] == "ok"
    outside = {**call, "caller": caller(kind="outside")}
    assert _post(port, outside, token) == (403, {"error": "not-a-local-caller"})
    # An id the settings never named (a local client switched off, restarted under another id):
    # refused by the gateway in its fixed words, and never added.
    fresh = {**call, "caller": "local-new-one"}
    status, reply = _post(port, fresh, token)
    footer = words.parse_footer(reply["text"])
    assert status == 200 and (footer["status"], footer["reason"]) == ("refused", "caller-off")
    assert reply["text"].startswith(words.REFUSED["caller-off"])
    with connect() as conn:
        assert rules.contract(conn, "local-new-one") is None
    for bad in ({**call, "caller": "Not An Id"}, {**call, "session": "x"}, {**call, "arguments": []}, ["no"]):
        assert _post(port, bad, token)[0] == 400


def test_the_local_listener_binds_the_loopback_alone(gateway, connect):
    with pytest.raises(ValueError, match="loopback"):
        api.LocalListener(("0.0.0.0", 0), gateway, "token", connect)


def test_the_token_file_is_new_at_each_start(tmp_path):
    path = tmp_path / "local.token"
    first = api.make_token(path)
    second = api.make_token(path)
    assert first != second and path.read_text(encoding="ascii") == second and len(second) >= 40
    if os.name == "posix":
        assert (path.stat().st_mode & 0o777) == 0o600


async def _speak_demo_only(port: int, token_file: Path, caller: str) -> dict:
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "gateway", "stdio", "--caller", caller, "--demo-only", "--api",
                                         f"http://127.0.0.1:{port}", "--token-file", str(token_file)],
                                   cwd=str(REPO), env={**os.environ, "PYTHONPATH": str(REPO)})
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            errands = await session.call_tool("get_details", {"domain": "errands", "purpose": "planning the week"})
            return {"tools": sorted(t.name for t in tools.tools), "errands": _texts(errands)}


def test_the_demo_installers_line_serves_a_demo_gateway_at_the_callers_levels(gateway, connect, caller, tmp_path):
    """The installer's line (`--demo-only`, DR-235) beside a listener that serves the made-up life: the three tools, an
    answer at the local caller's own level (summary), in the log as that caller. Needs Docker (the tests' store)."""
    token_file = tmp_path / "run" / "local.token"
    server = api.LocalListener(("127.0.0.1", 0), gateway, api.make_token(token_file), connect, mode="demo")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        name = caller(kind="local", errands=("summary", "ask"))
        got = asyncio.run(_speak_demo_only(server.server_address[1], token_file, name))
    finally:
        server.shutdown()
        server.server_close()
    assert got["tools"] == ["ask", "get_answer", "get_details"]
    footer = words.parse_footer(got["errands"])
    assert (footer["status"], footer["level"]) == ("ok", "summary") and footer["contract"] == f"{name}@1"
    with connect() as conn:         # in the Log as that caller: the one call, at its level
        logged = conn.execute("select caller_id, tool, status, level from gateway.log where caller_id = %s",
                              (name,)).fetchall()
    assert [tuple(row) for row in logged] == [(name, "get_details", "ok", "summary")]
