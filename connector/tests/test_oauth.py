"""P5, sign-in (DR-40): the connector serves only a signed-in, known caller. No token, a malformed
or made-up token, an expired token, a token the user signed out, an unknown client, a callback off
the list, `plain` or no PKCE and registration are all refused; a signed-in caller gets exactly the
three tools, each call forwarded as the caller its sign-in enrolled, in the session of its sign-in.
Refresh tokens rotate, and a used one coming back ends its whole sign-in (so does losing a race of
two uses, and a used code coming back). The user's sign-out is read at every /token request, before
a code is issued, and checked again by the gateway on every call; no token or code is issued while
the switch is off, whatever a request carries; a token needs the `pda` scope. All made up."""

from __future__ import annotations

import asyncio
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.auth.provider import TokenError

from connector.link import LinkError
from connector.store import ACCESS_S
from pda import tools
from connector.tests.conftest import CALLBACK, CLIENT, Running, authorize, pkce, sign_in

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
ACCEPT = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def mcp_post(r, token=None):
    headers = dict(ACCEPT, **({"Authorization": f"Bearer {token}"} if token else {}))
    return r.http.post("/mcp", json=INIT, headers=headers)


async def _session(r, token, work):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=30) as http:
        async with streamable_http_client(r.public + "/mcp", http_client=http) as (rd, wr, _):
            async with ClientSession(rd, wr) as session:
                await session.initialize()
                return await work(session)


def tools_of(r, token):
    async def work(session):
        return sorted(t.name for t in (await session.list_tools()).tools)
    return asyncio.run(_session(r, token, work))


def call(r, token, tool, arguments):
    async def work(session):
        return (await session.call_tool(tool, arguments)).content[0].text
    return asyncio.run(_session(r, token, work))


def test_discovery_names_this_resource_and_no_registration(running):
    refused = mcp_post(running)
    assert refused.status_code == 401
    assert f'resource_metadata="{running.public}/.well-known/oauth-protected-resource/mcp"' in \
        refused.headers["www-authenticate"]
    assert "tools" not in refused.text
    prm = running.http.get("/.well-known/oauth-protected-resource/mcp").json()
    assert prm["resource"] == running.public + "/mcp" and prm["authorization_servers"] == [running.public + "/"]
    meta = running.http.get("/.well-known/oauth-authorization-server").json()
    assert meta["code_challenge_methods_supported"] == ["S256"] and "registration_endpoint" not in meta
    assert meta["client_id_metadata_document_supported"] is True
    assert meta["token_endpoint_auth_methods_supported"] == ["none"]
    assert running.http.post("/register", json={"redirect_uris": [CALLBACK]}).status_code == 404


def test_no_token_a_malformed_or_made_up_token_is_refused(running):
    for token in (None, "not a token", "made-up-token-never-issued-here"):
        resp = mcp_post(running, token)
        assert resp.status_code == 401 and "tools" not in resp.text
    assert running.link.calls == [] and running.link.states == 0, "nothing unsigned reaches the gateway"


def test_a_signed_in_caller_gets_the_three_tools_as_the_caller_it_enrolled(running):
    tokens = sign_in(running)
    assert running.link.consents[0]["caller"] == "claude" and running.link.consents[0]["client"] == CLIENT
    assert tools_of(running, tokens["access_token"]) == ["ask", "get_answer", "get_details"]
    text = call(running, tokens["access_token"], "get_details", {"domain": "errands", "purpose": "planning"})
    assert text.startswith("answered get_details for claude")
    caller, session, tool, arguments = running.link.calls[-1]
    assert (caller, tool, arguments) == ("claude", "get_details", {"domain": "errands", "purpose": "planning"})
    again = sign_in(running)
    call(running, again["access_token"], "get_answer", {"ticket": "t-made-up"})
    assert running.link.calls[-1][1] != session, "each sign-in is its own session"


def test_an_unknown_client_a_callback_off_the_list_and_bad_pkce_are_refused_and_raise_no_card(running):
    verifier, challenge = pkce()
    assert authorize(running, client="https://elsewhere.example/oauth/metadata", challenge=challenge).status_code == 400
    off = authorize(running, callback="https://elsewhere.example/callback", challenge=challenge)
    assert off.status_code == 400 and "location" not in off.headers
    for refused in (authorize(running, challenge=challenge, method="plain"), authorize(running, challenge=None)):
        assert refused.status_code in (302, 400)
        if refused.status_code == 302:     # the error goes to the listed callback, never a code
            assert refused.headers["location"].startswith(CALLBACK) and "error=" in refused.headers["location"]
    wrong = authorize(running, challenge=challenge, resource="https://elsewhere.example/mcp")
    assert "error=invalid_request" in wrong.headers.get("location", "")
    assert running.link.consents == []


def test_a_declined_card_sends_access_denied(running):
    query = sign_in(running, approve=False)
    assert query["error"] == ["access_denied"] and "code" not in query


def test_an_expired_token_is_refused(tmp_path):
    now = {"t": time.time()}
    with Running(tmp_path, wall=lambda: now["t"]) as r:
        tokens = sign_in(r)
        assert mcp_post(r, tokens["access_token"]).status_code == 200
        now["t"] += ACCESS_S + 1
        assert mcp_post(r, tokens["access_token"]).status_code == 401


def test_signing_every_client_out_on_the_page_refuses_its_tokens_at_once(running):
    tokens = sign_in(running)
    assert mcp_post(running, tokens["access_token"]).status_code == 200
    running.link.signed_out_at = time.time() + 1
    assert mcp_post(running, tokens["access_token"]).status_code == 401
    refreshed = running.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                                  "refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 400 and refreshed.json()["error"] == "invalid_grant"


def test_refresh_tokens_rotate_and_a_used_one_ends_the_sign_in(running):
    tokens = sign_in(running)
    form = {"grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]}
    first = running.http.post("/token", data=form)
    assert first.status_code == 200 and first.json()["refresh_token"] != tokens["refresh_token"]
    later = time.time() + 30
    running.store.clock = lambda: later
    assert running.http.post("/token", data=form).json()["error"] == "invalid_grant"
    assert mcp_post(running, first.json()["access_token"]).status_code == 401, "the whole sign-in ended"


def test_a_duplicate_refresh_within_seconds_ends_the_sign_in_whoever_went_first(running):
    """Part I's review: stage I's step 0 (c) kept a sign-in when a used refresh token came back from
    the same client id within five seconds. claude.ai's client id is public, so a thief who refreshed
    first kept the pair it was given while the real client's refresh was merely refused. No grace
    now: the duplicate, a second later, ends the whole sign-in, the first use's new pair with it."""
    tokens = sign_in(running)
    form = {"grant_type": "refresh_token", "client_id": CLIENT, "refresh_token": tokens["refresh_token"]}
    first = running.http.post("/token", data=form)                    # the thief, first
    again = running.http.post("/token", data=form)                    # the real client, a second later
    assert first.status_code == 200 and again.json()["error"] == "invalid_grant"
    assert mcp_post(running, first.json()["access_token"]).status_code == 401, "the thief's access ended"
    assert _refresh(running, first.json()["refresh_token"]).status_code == 400, "and its refresh"


def test_a_code_is_good_once(running):
    verifier, challenge = pkce()
    first = authorize(running, challenge=challenge)
    path = first.headers["location"]
    running.http.get(path)
    running.link.cards[running.link.consents[-1]["card"]] = "approved"
    code = running.http.get(path).headers["location"].split("code=")[1].split("&")[0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK, "client_id": CLIENT,
            "code_verifier": verifier}
    assert running.http.post("/token", data=form).status_code == 200
    assert running.http.post("/token", data=form).json()["error"] == "invalid_grant"
    bad = dict(form, code_verifier="x" * 50)
    assert running.http.post("/token", data=bad).status_code == 400


@pytest.mark.parametrize("ending", ["switch", "unavailable"])
def test_no_token_is_issued_while_the_door_is_shut(running, ending):
    verifier, challenge = pkce()
    path = authorize(running, challenge=challenge).headers["location"]
    running.http.get(path)
    running.link.cards[running.link.consents[-1]["card"]] = "approved"
    code = running.http.get(path).headers["location"].split("code=")[1].split("&")[0]
    if ending == "switch":
        running.link.on = False
    else:
        running.link.down = True
    token = running.http.post("/token", data={"grant_type": "authorization_code", "code": code,
                                              "redirect_uri": CALLBACK, "client_id": CLIENT,
                                              "code_verifier": verifier})
    assert token.status_code == 503 and token.json() == {"error": "temporarily_unavailable"}


# --- the review of stage H ---------------------------------------------------------------------

def _approved_code(r):
    """A sign-in up to its code: (code, verifier)."""
    r.link.window = 300
    verifier, challenge = pkce()
    wait = authorize(r, challenge=challenge).headers["location"]
    r.http.get(wait)
    r.link.cards[r.link.consents[-1]["card"]] = "approved"
    return parse_qs(urlparse(r.http.get(wait).headers["location"]).query)["code"][0], verifier


def _exchange(r, code, verifier, **extra):
    return r.http.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK,
                                       "client_id": CLIENT, "code_verifier": verifier, **extra})


def _refresh(r, refresh_token):
    return r.http.post("/token", data={"grant_type": "refresh_token", "client_id": CLIENT,
                                       "refresh_token": refresh_token})


def test_a_refresh_after_the_sign_out_is_refused_before_any_mcp_request(running):
    """The user signs every client out; the client refreshes before it makes any MCP request (which
    used to be the only moment the connector heard of it): refused, and the old pair is dead."""
    tokens = sign_in(running)
    assert mcp_post(running, tokens["access_token"]).status_code == 200
    time.sleep(0.02)
    running.link.signed_out_at = time.time()
    time.sleep(0.02)
    refreshed = _refresh(running, tokens["refresh_token"])
    assert refreshed.status_code == 400 and refreshed.json()["error"] == "invalid_grant"
    assert mcp_post(running, tokens["access_token"]).status_code == 401


def test_a_code_issued_before_the_sign_out_is_refused_after_it(running):
    code, verifier = _approved_code(running)
    time.sleep(0.02)
    running.link.signed_out_at = time.time()
    assert _exchange(running, code, verifier).json()["error"] == "invalid_grant"


def test_a_refresh_made_before_the_connector_synced_a_sign_out_is_refused_by_the_gateway(running):
    """Should the connector's own store miss the sign-out (its state read lost), the sign-in's start
    goes with every call, and the gateway refuses a sign-in begun before the sign-out."""
    tokens = sign_in(running)
    time.sleep(0.02)
    signed_out = time.time()
    real_state = running.link.state

    async def stale_state():                       # the connector does not hear of the sign-out
        found = await real_state()
        return dict(found, signed_out_at=None)

    running.link.state = stale_state
    running.link.signed_out_at = signed_out        # the gateway knows of it
    time.sleep(0.02)
    stale = _refresh(running, tokens["refresh_token"]).json()
    assert "access_token" in stale, "the connector's own check was missed"
    text = call(running, stale["access_token"], "get_details", {"domain": "errands", "purpose": "planning"})
    assert text == tools.unavailable() and running.link.calls == [], "the gateway refused it"


def test_no_token_is_issued_while_off_whatever_fields_a_request_carries(running):
    code, verifier = _approved_code(running)
    running.link.on = False
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK, "client_id": CLIENT,
            "code_verifier": verifier}
    for extra in ({}, {"refresh_token": "x"}, {"refresh_token": ""}, {"grant_type": "refresh_token"}):
        refused = running.http.post("/token", data={**form, **extra})
        assert refused.status_code == 503 and refused.json() == {"error": "temporarily_unavailable"}
    junk = running.http.post("/token", data={"grant_type": "made-up", "code": code})
    assert junk.status_code == 503
    running.link.on = True
    assert _exchange(running, code, verifier, refresh_token="x").status_code == 200, "the field grant_type names"


@pytest.mark.parametrize("ending", ["switch", "closed", "unavailable"])
def test_an_allowed_card_issues_no_code_while_the_door_is_shut(running, ending):
    verifier, challenge = pkce()
    wait = authorize(running, challenge=challenge).headers["location"]
    running.http.get(wait)
    running.link.cards[running.link.consents[-1]["card"]] = "approved"
    states = running.link.states
    if ending == "switch":
        running.link.on = False
    elif ending == "closed":
        running.link.closed = True
    else:
        async def down():
            raise LinkError("ConnectError")
        running.link.state = down
    done = running.http.get(wait)
    assert done.status_code == 403 and "location" not in done.headers and "code=" not in done.text
    assert ending == "unavailable" or running.link.states > states, "the state was read before a code"
    assert running.http.get(wait).status_code == 400, "the sign-in has ended"


def test_a_leaked_used_code_without_its_verifier_ends_nothing(running):
    """Stage I's step 0 (c): a used code from browser history or a referrer, replayed without the
    sign-in's PKCE verifier (or by another client), is refused and the live sign-in goes on."""
    code, verifier = _approved_code(running)
    first = _exchange(running, code, verifier)
    assert first.status_code == 200
    for replay in (_exchange(running, code, "y" * 60), _exchange(running, code, verifier, client_id="https://x.example/c")):
        assert replay.status_code in (400, 401)
    assert mcp_post(running, first.json()["access_token"]).status_code == 200, "the sign-in goes on"


def test_a_reused_code_ends_the_sign_in_it_was_exchanged_for(running):
    code, verifier = _approved_code(running)
    first = _exchange(running, code, verifier)
    assert first.status_code == 200
    assert mcp_post(running, first.json()["access_token"]).status_code == 200
    assert _exchange(running, code, verifier).json()["error"] == "invalid_grant"
    assert mcp_post(running, first.json()["access_token"]).status_code == 401
    assert _refresh(running, first.json()["refresh_token"]).status_code == 400


def test_the_loser_of_two_refreshes_at_once_ends_the_chain(running):
    tokens = sign_in(running)
    provider = running.built.provider
    client = asyncio.run(provider.get_client(CLIENT))

    async def race():
        a = await provider.load_refresh_token(client, tokens["refresh_token"])
        b = await provider.load_refresh_token(client, tokens["refresh_token"])
        assert a is not None and b is not None, "both passed the first look"
        won = await provider.exchange_refresh_token(client, a, [])
        with pytest.raises(TokenError):
            await provider.exchange_refresh_token(client, b, [])
        return won

    won = asyncio.run(race())
    assert mcp_post(running, won.access_token).status_code == 401, "the race's loser is a reuse: all ended"
    assert running.store.token(won.refresh_token, "refresh") is None


def test_a_token_without_the_pda_scope_is_refused(running):
    store = running.store
    access, _, _ = store.issue(CLIENT, "claude", ["offline_access"])
    resp = mcp_post(running, access)
    assert resp.status_code == 403 and "insufficient_scope" in resp.headers.get("www-authenticate", "")
