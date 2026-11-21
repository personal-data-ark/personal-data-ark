"""The gateway in its container, in the tests' project, serving the made-up life: a local MCP
client runs the stdio entry inside the container (`docker compose exec`, as a desktop client
would) and reads made-up records; the container publishes nothing and reaches neither the
internet nor this machine."""

from __future__ import annotations

import asyncio
import os

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from gateway import words
from store import testing

ENV = {"PDA_GATEWAY_MODE": "demo"}


@pytest.fixture(scope="module")
def gateway_up(life_store):
    life_store.compose("build", "gateway", timeout=230)
    life_store.compose("up", "-d", "--wait", "gateway", env=ENV, timeout=230)
    yield life_store
    life_store.compose("rm", "-s", "-f", "gateway", env=ENV, timeout=120)


def _entry(store, caller: str) -> StdioServerParameters:
    """The command a desktop client would run, on the tests' project."""
    args = ["compose", "-p", store.project]
    for f in testing.COMPOSE_FILES:
        args += ["-f", str(f)]
    args += ["exec", "-T", "gateway", "python", "-m", "gateway", "stdio", "--caller", caller]
    return StdioServerParameters(command="docker", args=args, env={**store.env, **ENV, "PATH": os.environ["PATH"]},
                                 cwd=str(testing.REPO))


async def _read(params: StdioServerParameters) -> dict:
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            errand_list = await session.call_tool("get_details", {"domain": "errands", "purpose": "the week's errands"})
            mail = await session.call_tool("get_details", {"domain": "mail", "purpose": "who wrote",
                                                           "level": "full", "period": "week"})
            return {"tools": sorted(t.name for t in tools.tools),
                    "errands": "\n".join(c.text for c in errand_list.content), "mail": "\n".join(c.text for c in mail.content)}


def test_a_local_client_reads_made_up_records_through_the_entry_in_the_container(gateway_up, made):
    got = asyncio.run(_read(_entry(gateway_up, "desktop")))
    assert got["tools"] == ["ask", "get_answer", "get_details"]
    # The settings' local caller starts at summary: errands as counts, mail held to summary.
    footer = words.parse_footer(got["errands"])
    assert (footer["status"], footer["contract"], footer["level"]) == ("ok", "desktop@1", "summary")
    assert "12 errands" in got["errands"] and not any(e.title in got["errands"] for e in made.errands)
    mail = words.parse_footer(got["mail"])
    assert (mail["status"], mail["reason"], mail["level"]) == ("partial", "beyond-ask", "summary") and mail["ticket"]
    with gateway_up.connect(gateway_up.settings.get("store.demo_database")) as conn:
        logged = conn.execute("select count(*) from gateway.log where caller_id = 'desktop'").fetchone()[0]
    assert logged >= 2


def test_the_gateway_publishes_nothing_and_has_no_way_out(gateway_up):
    ports = gateway_up.compose("port", "gateway", "7410", check=False, env=ENV)
    assert ports.returncode != 0 or not ports.stdout.strip()
    probe = ("import socket\n"
             "for host, port in (('example.org', 443),('host.docker.internal', 7402)):\n"
             "    try:\n"
             "        socket.create_connection((host, port), 3).close(); print('reached', host)\n"
             "    except OSError:\n"
             "        print('unreachable', host)\n")
    out = gateway_up.compose("exec", "-T", "gateway", "python", "-c", probe, env=ENV, timeout=60).stdout
    assert "reached" not in out and out.count("unreachable") == 2


def test_the_token_is_readable_inside_the_container_alone(gateway_up):
    out = gateway_up.compose("exec", "-T", "gateway", "sh", "-c", "stat -c '%a %U' /run/pda-gateway/local.token",
                             env=ENV, timeout=60).stdout.strip()
    assert out == "600 pda"
