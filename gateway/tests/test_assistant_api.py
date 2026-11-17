"""The assistant's doors (DR-34): MCP over streamable HTTP, spoken to by the MCP SDK's own client. Each
door answers its own profile's container with its own token alone; the chat's tools are the read
tool and the errand proposal, the ask's the read tool alone; nothing writes, answers a card or
changes a level; a read outside an open lease reads nothing, inside one it reads as the lease's
caller."""

from __future__ import annotations

import asyncio
import socket
import time

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from gateway import assistant_api, words


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def doors(gateway, tmp_path):
    started = {}
    for identity in ("chat", "ask"):
        port = free_port()
        thread = assistant_api.serve(gateway, identity, "127.0.0.1", port=port, key_dir=tmp_path,
                                     peers=("127.0.0.1",))
        for _ in range(100):
            if getattr(thread.server, "started", False):
                break
            time.sleep(0.05)
        token = (tmp_path / identity / "mcp.token").read_text(encoding="ascii").strip()
        started[identity] = (f"http://127.0.0.1:{port}/mcp", token, thread)
    yield started
    for _, _, thread in started.values():
        thread.server.should_exit = True
        thread.join(timeout=10)


async def _session(url, token, work):
    async with streamablehttp_client(url, headers={"Authorization": f"Bearer {token}"}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await work(session)


def run(url, token, work):
    return asyncio.run(_session(url, token, work))


def test_each_door_offers_the_gateways_read_tool_and_the_chat_its_proposal_alone(doors):
    async def tools(session):
        return {t.name: t for t in (await session.list_tools()).tools}

    chat = run(doors["chat"][0], doors["chat"][1], tools)
    ask = run(doors["ask"][0], doors["ask"][1], tools)
    assert set(chat) == {"get_details", "propose_errand", "propose_action"} and set(ask) == {"get_details"}
    assert set(chat["get_details"].inputSchema["properties"]) == {"domain", "period", "person", "page"}, \
        "no level, no purpose: the model asks neither"


def test_a_read_outside_a_lease_reads_nothing_and_inside_one_reads_as_its_caller(doors, gateway, caller):
    async def details(session):
        out = await session.call_tool("get_details", {"domain": "errands"})
        return out.content[0].text

    url, token, _ = doors["ask"]
    assert run(url, token, details) == words.NO_QUESTION
    name = caller(errands=("basics", "ask"))
    with gateway.leases.open("ask", name, "s-door", "planning the week") as lease:
        text = run(url, token, details)
    assert text.startswith("Errands, every errand, at basics.") and lease.reads[0]["level"] == "basics"


def test_the_chats_proposal_lands_on_the_chats_lease_alone(doors, gateway):
    async def propose(session):
        out = await session.call_tool("propose_errand", {"title": "Pick up dry cleaning", "due": "2026-10-09"})
        return out.content[0].text

    url, token, _ = doors["chat"]
    with gateway.leases.open("chat", "assistant", "chat", "p") as lease:
        assert run(url, token, propose) == words.PROPOSED
    assert lease.proposals == [{"title": "Pick up dry cleaning", "due": "2026-10-09"}]


def test_a_door_refuses_no_token_the_other_profiles_token_and_another_peer(doors, gateway, tmp_path):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    chat_url, chat_token, _ = doors["chat"]
    ask_url, ask_token, _ = doors["ask"]
    assert httpx.post(chat_url, json=body, headers=headers).status_code == 401
    assert httpx.post(chat_url, json=body, headers={**headers, "Authorization": f"Bearer {ask_token}"}).status_code == 401
    assert httpx.post(ask_url, json=body, headers={**headers, "Authorization": f"Bearer {chat_token}"}).status_code == 401
    port = free_port()
    elsewhere = assistant_api.serve(gateway, "chat", "127.0.0.1", port=port, key_dir=tmp_path, peers=("10.0.0.9",))
    try:
        for _ in range(100):
            if getattr(elsewhere.server, "started", False):
                break
            time.sleep(0.05)
        refused = httpx.post(f"http://127.0.0.1:{port}/mcp", json=body,
                             headers={**headers, "Authorization": f"Bearer {chat_token}"})
        assert refused.status_code == 403 and refused.json() == {"error": "not-the-assistant"}
    finally:
        elsewhere.server.should_exit = True
        elsewhere.join(timeout=10)


def test_the_secrets_are_made_once_and_kept(tmp_path):
    first = assistant_api.ensure_secret(tmp_path / "chat" / "api.key")
    assert assistant_api.ensure_secret(tmp_path / "chat" / "api.key") == first and len(first) >= 32
    assert assistant_api.ensure_secret(tmp_path / "ask" / "api.key") != first


def test_the_secrets_can_be_made_anew_and_the_command_names_files_alone(tmp_path, capsys):
    """(Round 1 review, crypto-auth L2; DR-84) `renew` makes a secret anew; `python -m gateway
    rotate-secrets` renews each assistant profile's token and key there (never printing one), and
    leaves a profile not set up alone."""
    from gateway import __main__ as cli

    kept = assistant_api.ensure_secret(tmp_path / "chat" / "api.key")
    token = assistant_api.ensure_secret(tmp_path / "chat" / "mcp.token")
    renewed = assistant_api.ensure_secret(tmp_path / "chat" / "api.key", renew=True)
    assert renewed != kept and len(renewed) >= 32
    assert (tmp_path / "chat" / "api.key").read_text(encoding="ascii").strip() == renewed
    assert cli.main(["rotate-secrets", "--assistant-keys", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "chat/mcp.token made anew" in out and "chat/api.key made anew" in out and "ask/" not in out
    assert (tmp_path / "chat" / "mcp.token").read_text(encoding="ascii").strip() != token
    assert renewed not in out and not (tmp_path / "ask").exists()
    assert cli.main(["rotate-secrets", "--assistant-keys", str(tmp_path / "none")]) == 0
    assert "not set up" in capsys.readouterr().out


def test_the_gateway_makes_the_connectors_secret_anew_at_each_start():
    """The connector reads its secret at each request (connector/link.py), so the gateway renews it at
    each start: a secret taken from a compromised connector lasts until the gateway's next start."""
    import inspect

    from gateway import __main__ as cli

    source = inspect.getsource(cli.serve)
    assert "ensure_secret(args.connector_secret_file, renew=True)" in source
