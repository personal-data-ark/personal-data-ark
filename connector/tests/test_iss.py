"""RFC 9207, issuer identification (DR-176; the installer's spike SP-4), only when a listed client needs it.

- With claude.ai alone (`connector.clients: [claude.ai]`, the default), the connector's metadata and its
  responses are byte for byte what they were before `iss` (install-1 review, M2): claude.ai first meets
  `iss` in spike SP-3, not in an update.
- With a listed client that needs it (its entry's `needs_iss`: ChatGPT's, once Part 7.2 adds it; here a
  made-up one), every authorization response the connector sends a client, a code or an error, carries
  `iss`, exactly the issuer its metadata says (and the protected resource's authorization server, the same
  string), and the metadata says it does. The connector's own pages (the pairing form, the wait, the shut
  page) never carry it. Without the SDK's handler changed: its own error redirects get `iss` in the
  connector's route. The MCP SDK's own OAuth client reads the code and the state alone.

All made up, no network but the test's own loopback."""

from __future__ import annotations

import inspect
import re
from urllib.parse import parse_qs, urlparse

import pytest
from mcp.server.auth.json_response import PydanticJSONResponse
from mcp.server.auth.routes import build_metadata
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions

from connector.oauth import CLAUDE_AI, PROVIDERS, SCOPES, Provider, conformance_providers, needs_iss, served
from connector.tests.conftest import CALLBACK, Running, authorize, pkce

# A made-up client whose entry says it needs `iss`, as ChatGPT's will (docs/designs/install-spikes.md, SP-4).
NEEDS_ISS = Provider(name="a made-up client that needs iss", client_ids=("https://client.example/oauth/metadata",),
                     callbacks=("https://client.example/oauth/callback",), caller="madeup", needs_iss=True)


@pytest.fixture
def iss_on(tmp_path):
    with Running(tmp_path, providers=PROVIDERS + (NEEDS_ISS,)) as r:
        yield r


def _query(location: str) -> dict:
    return parse_qs(urlparse(location).query)


def _to_callback(location: str) -> bool:
    back = urlparse(location)
    return f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK


def _issuer(r) -> str:
    meta = r.http.get("/.well-known/oauth-authorization-server").json()
    prm = r.http.get("/.well-known/oauth-protected-resource/mcp").json()
    assert meta["authorization_response_iss_parameter_supported"] is True
    assert prm["authorization_servers"] == [meta["issuer"]], "a client compares the two as strings"
    return meta["issuer"]


def _answered(r, approve: bool) -> str:
    r.link.window = 300
    _, challenge = pkce()
    first = authorize(r, challenge=challenge)
    wait = urlparse(first.headers["location"])
    assert first.status_code == 302 and "iss" not in _query(first.headers["location"]), "the wait page: not a response"
    r.http.get(wait.path + "?" + wait.query)
    r.link.cards[r.link.consents[-1]["card"]] = "approved" if approve else "declined"
    done = r.http.get(wait.path + "?" + wait.query)
    assert done.status_code == 302 and _to_callback(done.headers["location"])
    return done.headers["location"]


def _sdk_refusals(r) -> list:
    """The SDK's handler builds these (a resource that is not this server, `plain` PKCE)."""
    _, challenge = pkce()
    return [authorize(r, challenge=challenge, resource="https://elsewhere.example/mcp"),
            authorize(r, challenge=challenge, method="plain")]


# --- off: claude.ai alone, the default ------------------------------------------------------------------------

def test_only_a_client_that_needs_it_turns_iss_on():
    # The installer's Part 7.2 (DR-223): PROVIDERS holds ChatGPT's entry, which needs it, served only when chosen;
    # what a connector serves by default (claude.ai alone) does not.
    assert not CLAUDE_AI.needs_iss and not needs_iss(served(PROVIDERS))
    assert not needs_iss(served(PROVIDERS + conformance_providers(["a", "b"])))
    assert needs_iss(served(PROVIDERS, ("claude.ai", "chatgpt")))
    # A list without any client that needs it, then the made-up one added: the made-up one alone turns it on (the
    # Part 7.2 review, L3: PROVIDERS itself now holds ChatGPT's entry, which needs it).
    without = tuple(p for p in PROVIDERS if not p.needs_iss)
    assert without and not needs_iss(without), "a list without any client that needs it"
    assert needs_iss(without + (NEEDS_ISS,))


def test_with_claude_ai_alone_the_metadata_is_byte_for_byte_as_before(running):
    """The metadata as the connector built it before `iss` (a57a1fa), from the SDK's own builder."""
    before = build_metadata(running.public, None, ClientRegistrationOptions(enabled=False),
                            RevocationOptions(enabled=False))
    before.client_id_metadata_document_supported = True
    before.token_endpoint_auth_methods_supported = ["none"]
    before.scopes_supported = SCOPES
    found = running.http.get("/.well-known/oauth-authorization-server")
    assert found.status_code == 200 and found.content == PydanticJSONResponse(content=before).body
    assert "authorization_response_iss_parameter_supported" not in found.json()


def test_with_claude_ai_alone_no_response_carries_iss(running):
    code = _answered(running, approve=True)
    query = _query(code)
    assert set(query) == {"code", "state"} and code == f"{CALLBACK}?code={query['code'][0]}&state=st-1"
    refusal = _answered(running, approve=False)
    assert refusal == f"{CALLBACK}?error=access_denied&state=st-1"
    for refused in _sdk_refusals(running):
        assert refused.status_code == 302, refused.text
        location = refused.headers["location"]
        assert _to_callback(location) and "error" in _query(location) and "iss" not in _query(location), location


# --- on: a listed client needs it ------------------------------------------------------------------------------

def test_the_code_redirect_carries_iss_exactly_the_metadatas_issuer(iss_on):
    issuer = _issuer(iss_on)
    query = _query(_answered(iss_on, approve=True))
    assert query["iss"] == [issuer] and query["state"] == ["st-1"] and len(query["code"]) == 1


def test_a_refusal_carries_iss_too(iss_on):
    query = _query(_answered(iss_on, approve=False))
    assert query["error"] == ["access_denied"] and query["iss"] == [_issuer(iss_on)]


def test_the_sdks_own_error_redirects_carry_iss(iss_on):
    """The route adds `iss` to the SDK's own error redirects: each is a redirect to the callback, first."""
    issuer = _issuer(iss_on)
    for refused in _sdk_refusals(iss_on):
        assert refused.status_code == 302, refused.text
        location = refused.headers["location"]
        assert _to_callback(location) and "error" in _query(location)
        assert _query(location)["iss"] == [issuer], location


def test_the_connectors_own_pages_carry_no_iss(iss_on):
    _, challenge = pkce()
    iss_on.link.window = 0
    shut = authorize(iss_on, challenge=challenge)                 # the window is shut: the fixed page
    assert shut.status_code == 302 and "/authorize/shut" in shut.headers["location"]
    iss_on.link.window = 300
    form = authorize(iss_on, challenge=challenge, pairing=None)   # no code yet: the pairing form
    for location in (shut.headers["location"], form.headers["location"]):
        assert not _to_callback(location) and "iss" not in _query(location)


def test_an_unknown_client_or_callback_gets_no_redirect_at_all(iss_on):
    _, challenge = pkce()
    assert authorize(iss_on, client="https://elsewhere.example/oauth/metadata", challenge=challenge).status_code == 400
    off = authorize(iss_on, callback="https://elsewhere.example/callback", challenge=challenge)
    assert off.status_code == 400 and "location" not in off.headers


def test_the_sdks_client_reads_the_code_and_state_alone():
    """mcp 1.30.0's OAuth client takes (code, state) from the app's callback handler and checks the state:
    an added `iss` cannot change its flow (docs/designs/install-spikes.md, SP-4)."""
    from mcp.client.auth import oauth2

    source = inspect.getsource(oauth2)
    assert "auth_code, returned_state = await self.context.callback_handler()" in source
    assert re.search(r"\biss\b", source) is None, "it never reads an `iss`"
    assert re.search(r"\biss\b", "the 'iss' parameter") is not None, "the pattern finds the word itself"
