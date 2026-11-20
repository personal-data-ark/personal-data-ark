"""INS-33, the installer's Part 7.2 (decision 4, DR-223, DR-224): an untested client is marked so everywhere,
served only when chosen, with a caller and origins of its own.

- Every provider with `tested=False` (ChatGPT's) is absent from a connector whose `connector.clients` does not name
  it, whatever list it is handed, and present when it does; a name the fixed list does not hold is refused.
- Its sign-in goes through the same window, pairing code and card as claude.ai's, and enrols its own caller
  (`chatgpt`), never `claude`; the gateway's connector door refuses that caller while the client is not chosen
  (403 `not-the-connectors-caller`), and chosen, lets it past to the next check (the stand-in store: 503). A token
  issued while it was chosen is refused once it is not, over HTTP (`/mcp` and a refresh: 401); a connector started
  without it deletes its enrolment, codes and tokens, so choosing it again begins anew from a pairing code and card
  (the Part 7.2 review, L1 and L6; DR-238).
- The gateway reads `connector.clients` from the connector's own variable, PDA_CONNECTOR_CLIENTS
  (`pda.settings.with_connector_clients`, passed to both by deploy/compose.connector.yaml), and each mismatch fails
  closed: a client the connector serves that the door does not accept is refused at the door, one the door accepts
  that the connector does not serve is refused at the connector's sign-in (L2; DR-238).
- The guard's extra origins are the served providers' callbacks' origins, computed: claude.ai's alone gives exactly
  the two it always had; ChatGPT's adds `https://chatgpt.com` only while it is chosen.
- docs/connector.md's "Untested clients", the page's `AIS` and the manifest's `connect.clients` explanation each
  mark every untested provider untested; `pda.settings.CONNECTOR_CLIENTS` is `PROVIDERS` but the conformance and
  mock AI clients.

All made up, no network but the test's own loopback; no Docker."""

from __future__ import annotations

import datetime as dt
import http.client
import json
import re
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
import yaml

from connector import __main__ as cli
from connector.oauth import (CHATGPT, CLAUDE_AI, DEFAULT_CLIENTS, DEMO_MOCK, PROVIDERS, client_origins,
                             conformance_providers, served)
from connector.store import Store
from connector.tests.conftest import FakeLink, Running, authorize, pkce, sign_in

ROOT = Path(__file__).resolve().parents[2]
UNTESTED = [p for p in PROVIDERS if not p.tested]
BOTH = (CLAUDE_AI.name, CHATGPT.name)


def test_chatgpts_entry_is_untested_and_needs_its_own_caller_and_iss():
    assert UNTESTED == [CHATGPT], "the untested clients on the fixed list"
    assert CLAUDE_AI.tested and not CHATGPT.tested
    assert CHATGPT.client_ids == ("https://chatgpt.com/oauth/client.json",)
    assert CHATGPT.callbacks == ("https://chatgpt.com/connector_platform_oauth_redirect",)
    assert CHATGPT.caller == "chatgpt" and CHATGPT.needs_iss
    assert PROVIDERS[0] is CLAUDE_AI and DEFAULT_CLIENTS == ("claude.ai",)
    # each untested entry carries the address of the document it was written from and the day it was read
    text = (ROOT / "connector" / "oauth.py").read_text(encoding="utf-8")
    assert "https://developers.openai.com/apps-sdk/build/auth, read 2026-11-19" in text


def test_an_untested_client_is_served_only_when_connector_clients_names_it():
    extra = conformance_providers(["conformance-1"])
    for given in (PROVIDERS, PROVIDERS + (DEMO_MOCK,), PROVIDERS + extra):
        assert all(p not in served(given) for p in UNTESTED), "not named: never served, whatever list is handed"
        assert all(p in served(given, BOTH) for p in UNTESTED)
        assert [p for p in served(given) if p.tested] == [p for p in given if p.tested], "every tested one stays"
    with pytest.raises(ValueError, match="does not list"):
        served(PROVIDERS, ("claude.ai", "grok"))


def test_the_command_reads_connector_clients_and_refuses_a_name_the_list_does_not_hold(monkeypatch):
    assert cli.chosen_clients(None, "") == DEFAULT_CLIENTS
    assert cli.chosen_clients(None, "claude.ai, chatgpt") == BOTH
    assert cli.chosen_clients(["claude.ai", "chatgpt"], "claude.ai") == BOTH, "--client wins over the variable"
    for wrong in ("claude.ai,grok", "claude.ai,the demo's mock AI"):
        with pytest.raises(SystemExit, match="does not list"):
            cli.chosen_clients(None, wrong)


class _Stop(Exception):
    pass


@pytest.mark.parametrize("env, untested", [(None, False), ("claude.ai", False), ("claude.ai,chatgpt", True)])
def test_serve_hands_build_app_the_choice(monkeypatch, tmp_path, env, untested):
    """`python -m connector serve` with PDA_CONNECTOR_CLIENTS: claude.ai alone is build_app's own default, any other
    choice is handed to it, which then serves ChatGPT's entry. Nothing listens: build_app is stood in for."""
    import connector.app

    seen = {}
    real = connector.app.build_app

    def built(*args, **kwargs):
        seen["providers"] = real(*args, **kwargs).provider.providers
        raise _Stop

    monkeypatch.setattr(connector.app, "build_app", built)
    monkeypatch.delenv("PDA_CONNECTOR_CONFORMANCE_CALLERS", raising=False)
    monkeypatch.delenv("PDA_CONNECTOR_TRUSTED_PROXIES", raising=False)
    if env is None:
        monkeypatch.delenv("PDA_CONNECTOR_CLIENTS", raising=False)
    else:
        monkeypatch.setenv("PDA_CONNECTOR_CLIENTS", env)
    with pytest.raises(_Stop):
        cli.main(["serve", "--public-url", "https://demo-mcp.example-tailnet.ts.net", "--trusted-proxy", "10.240.77.5",
                  "--state-dir", str(tmp_path), "--secret-file", str(tmp_path / "secret")])
    assert (CHATGPT in seen["providers"]) is untested and CLAUDE_AI in seen["providers"]


def _metadata(r) -> dict:
    return r.http.get("/.well-known/oauth-authorization-server").json()


def test_a_connector_not_choosing_it_refuses_its_sign_in_before_any_page(tmp_path):
    with Running(tmp_path, providers=PROVIDERS) as r:
        assert CHATGPT not in r.built.provider.providers
        _, challenge = pkce()
        found = authorize(r, client=CHATGPT.client_ids[0], callback=CHATGPT.callbacks[0], challenge=challenge)
        assert found.status_code == 400 and not r.link.consents, "the SDK refuses an unknown client: no card"
        assert "authorization_response_iss_parameter_supported" not in _metadata(r), "claude.ai's list: no iss"


def test_chosen_it_signs_in_through_the_window_the_pairing_code_and_the_card_as_its_own_caller(tmp_path):
    with Running(tmp_path, providers=PROVIDERS, clients=BOTH, caller="claude") as r:
        assert CHATGPT in r.built.provider.providers
        meta = _metadata(r)
        assert meta["authorization_response_iss_parameter_supported"] is True, "it needs RFC 9207's iss (DR-176)"
        verifier, challenge = pkce()
        client, callback = CHATGPT.client_ids[0], CHATGPT.callbacks[0]
        first = authorize(r, client=client, callback=callback, challenge=challenge, pairing=None)
        assert first.status_code == 302 and "/authorize/pair?" in first.headers["location"] and not r.link.consents
        wait = authorize(r, client=client, callback=callback, challenge=challenge)
        assert wait.status_code == 302 and "/authorize/wait?" in wait.headers["location"]
        card = r.link.consents[-1]
        assert card["caller"] == "chatgpt" and card["client"] == client and card["redirect"] == callback
        r.link.cards[card["card"]] = "approved"
        back = urlparse(r.http.get(wait.headers["location"]).headers["location"])
        assert f"{back.scheme}://{back.netloc}{back.path}" == callback
        query = parse_qs(back.query)
        assert query["state"] == ["st-1"] and query["iss"] == [meta["issuer"]]
        token = r.http.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0],
                                            "redirect_uri": callback, "client_id": client, "code_verifier": verifier,
                                            "resource": r.public + "/mcp"})
        assert token.status_code == 200, token.text
        access = token.json()["access_token"]
        assert r.store.token(access, "access")["caller"] == "chatgpt", "never claude's levels or budget"
        # claude.ai's own callback is not ChatGPT's: refused before any page
        _, challenge = pkce()
        assert authorize(r, client=client, callback=CLAUDE_AI.callbacks[0], challenge=challenge).status_code == 400


def test_a_token_issued_while_it_was_chosen_is_refused_once_it_is_not(tmp_path):
    import anyio

    from connector.oauth import ConnectorProvider

    store = Store(tmp_path / "c.sqlite")
    access, _, _ = store.issue(CHATGPT.client_ids[0], "chatgpt", ["pda"])
    chosen = ConnectorProvider("https://pda.example", "claude", store, FakeLink(), providers=served(PROVIDERS, BOTH))
    alone = ConnectorProvider("https://pda.example", "claude", store, FakeLink(), providers=served(PROVIDERS))
    assert anyio.run(chosen.load_access_token, access).client_id == CHATGPT.client_ids[0]
    assert anyio.run(alone.load_access_token, access) is None


# --- the gateway's connector door -------------------------------------------------------------------------------

class _Config:
    log = None

    @staticmethod
    def clock():
        return dt.datetime(2026, 10, 5, 11, 0, tzinfo=dt.timezone.utc)

    @staticmethod
    def connect():
        raise RuntimeError("past the door: the store is reached")     # answered 503, after the caller check


class _Gateway:
    config = _Config()

    def flush_quiet(self, now):
        return None


def _door(callers):
    from gateway import connector_api

    server = connector_api.ConnectorListener(("127.0.0.1", 0), _Gateway(), "made-up-secret-0123456789",
                                             trusted_peers=("127.0.0.1",), callers=callers, mode="demo")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _post(server, path, body):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    conn.request("POST", path, body=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer made-up-secret-0123456789"})
    resp = conn.getresponse()
    out = resp.status, json.loads(resp.read() or b"null")
    conn.close()
    return out


def test_the_gateways_door_refuses_its_caller_while_it_is_not_chosen():
    from gateway.__main__ import connector_door_callers
    from pda import settings

    alone = connector_door_callers(settings.validate({}))
    both = connector_door_callers(settings.validate({"connector": {"clients": list(BOTH)}}))
    assert alone == ("claude",) and both == ("claude", "chatgpt")
    asks = [("/v1/connector/consent", {"caller": "chatgpt", "client": CHATGPT.client_ids[0],
                                       "redirect": CHATGPT.callbacks[0], "code": "K7Q2MX"}),
            ("/v1/connector/call", {"caller": "chatgpt", "session": "s-made-up-1", "tool": "get_details",
                                    "arguments": {}}),
            ("/v1/connector/sign-in", {"caller": "chatgpt", "card": "c-" + "a" * 22, "session": "s-made-up-1"})]
    for callers, passes in ((alone, False), (both, True)):
        server = _door(callers)
        try:
            for path, body in asks:
                # Chosen, past the caller check to the store, which the stand-in's `connect` refuses: 503 exactly,
                # the door's own answer to a store it cannot reach (the Part 7.2 review, L4).
                expected = (503, {"error": "unavailable"}) if passes else (403, {"error": "not-the-connectors-caller"})
                assert _post(server, path, body) == expected, path
        finally:
            server.shutdown()
            server.server_close()


def _sign_in_chatgpt(r) -> dict:
    """ChatGPT's sign-in, chosen: the window, the pairing code, the card allowed, the code, the token."""
    r.link.window = 300
    verifier, challenge = pkce()
    client, callback = CHATGPT.client_ids[0], CHATGPT.callbacks[0]
    wait = authorize(r, client=client, callback=callback, challenge=challenge)
    assert wait.status_code == 302 and "/authorize/wait?" in wait.headers["location"], wait.text
    r.link.cards[r.link.consents[-1]["card"]] = "approved"
    query = parse_qs(urlparse(r.http.get(wait.headers["location"]).headers["location"]).query)
    token = r.http.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0],
                                        "redirect_uri": callback, "client_id": client, "code_verifier": verifier,
                                        "resource": r.public + "/mcp"})
    assert token.status_code == 200, token.text
    return token.json()


def _mcp(r, access):
    return r.http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                       headers={"Authorization": f"Bearer {access}", "Accept": "application/json, text/event-stream"})


def _refresh(r, refresh):
    return r.http.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh,
                                       "client_id": CHATGPT.client_ids[0], "resource": r.public + "/mcp"})


def test_taking_it_off_ends_its_sign_in_and_choosing_it_again_needs_a_new_pairing_code_and_card(tmp_path):
    """The Part 7.2 review, L1 (DR-238): over HTTP, signed in while chosen; the connector restarted without it
    refuses its tokens (`/mcp` and a refresh: 401) and has deleted them, its codes and its enrolment; restarted with
    it again, the old tokens still do not work, and a new sign-in begins at the pairing form, with no card raised.
    claude.ai's own sign-in is untouched throughout."""
    with Running(tmp_path, providers=PROVIDERS, clients=BOTH) as r:
        old = _sign_in_chatgpt(r)
        claude = sign_in(r)
        assert r.store.token(old["access_token"], "access")["caller"] == "chatgpt"
    with Running(tmp_path, providers=PROVIDERS) as r:                       # taken off connector.clients
        assert _mcp(r, old["access_token"]).status_code == 401
        refused = _refresh(r, old["refresh_token"])
        assert refused.status_code == 401 and refused.json()["error"] == "unauthorized_client", refused.text
        assert r.store.known(old["access_token"], "access") is None, "deleted, not merely refused"
        assert r.store.known(old["refresh_token"], "refresh") is None
        for table in ("clients", "codes", "tokens"):
            assert not r.store._run(f"select 1 from {table} where client_id = ?", (CHATGPT.client_ids[0],)), table
        assert r.store.token(claude["access_token"], "access") is not None, "claude.ai's sign-in is kept"
        assert r.store.token(claude["refresh_token"], "refresh") is not None
    with Running(tmp_path, providers=PROVIDERS, clients=BOTH) as r:         # chosen again
        assert _mcp(r, old["access_token"]).status_code == 401
        again = _refresh(r, old["refresh_token"])
        assert again.status_code == 400 and again.json()["error"] == "invalid_grant", again.text
        _, challenge = pkce()
        first = authorize(r, client=CHATGPT.client_ids[0], callback=CHATGPT.callbacks[0], challenge=challenge,
                          pairing=None)
        assert first.status_code == 302 and "/authorize/pair?" in first.headers["location"]
        assert not r.link.consents, "no card without the pairing code: the sign-in begins anew"
        new = _sign_in_chatgpt(r)
        assert r.link.consents[-1]["caller"] == "chatgpt" and new["access_token"] != old["access_token"]
        assert r.store.token(claude["access_token"], "access") is not None


def test_a_live_token_of_a_client_not_served_is_refused_over_http(tmp_path):
    """The Part 7.2 review, L6: DR-216's rule over HTTP, for a token the start's clean-up did not see (written
    after it): live in the store, its client not served, `/mcp` and a refresh are both refused 401."""
    with Running(tmp_path, providers=PROVIDERS) as r:
        access, refresh, _ = r.store.issue(CHATGPT.client_ids[0], "chatgpt", ["pda"])
        assert r.store.token(access, "access") is not None and r.store.token(refresh, "refresh") is not None
        assert _mcp(r, access).status_code == 401
        refused = _refresh(r, refresh)
        assert refused.status_code == 401 and refused.json()["error"] == "unauthorized_client", refused.text
        assert not r.link.calls, "nothing reached the gateway"


def test_the_store_forgets_every_client_but_those_it_is_told_to_keep(tmp_path):
    store = Store(tmp_path / "c.sqlite")
    chatgpt, claude, mock = CHATGPT.client_ids[0], CLAUDE_AI.client_ids[0], DEMO_MOCK.client_ids[0]
    for client, caller in ((chatgpt, "chatgpt"), (claude, "claude"), (mock, "claude")):
        store.enrol(client, caller)
        store.put_code(f"code-{caller}-{client[-6:]}", client_id=client, caller=caller, scopes=["pda"],
                       challenge="x" * 43, redirect_uri="https://made-up.example/cb", explicit=True)
        store.issue(client, caller, ["pda"])
    assert store.forget_clients({claude}) == sorted([chatgpt, mock])
    for table in ("clients", "codes", "tokens"):
        assert {row[0] for row in store._run(f"select distinct client_id from {table}")} == {claude}, table
    assert store.forget_clients({claude}) == [], "nothing more to forget"


# --- one value for the connector and the gateway's door (L2, DR-238) --------------------------------------------

def test_the_gateway_reads_connector_clients_from_the_connectors_own_variable():
    from gateway.__main__ import connector_door_callers
    from pda import settings

    alone, both = settings.validate({}), settings.validate({"connector": {"clients": list(BOTH)}})
    # unset or empty: the settings as they are (a gateway without the connector)
    for value in (None, "", " "):
        assert settings.with_connector_clients(both, value) is both
    # set: the variable wins over a stale settings file, either way
    assert connector_door_callers(settings.with_connector_clients(alone, "claude.ai,chatgpt")) == ("claude", "chatgpt")
    assert connector_door_callers(settings.with_connector_clients(both, "claude.ai")) == ("claude",)
    assert "chatgpt" not in settings.with_connector_clients(both, "claude.ai").seeded_callers()
    # the same rules as the file's: a name the list does not hold, or a client whose caller is not set, stops it
    with pytest.raises(settings.SettingsError, match="connector.clients"):
        settings.with_connector_clients(alone, "claude.ai,grok")
    with pytest.raises(settings.SettingsError, match="connector.clients"):
        settings.with_connector_clients(alone, "chatgpt")
    no_caller = settings.validate({"callers": {"claude": alone.data["callers"]["claude"]}})
    with pytest.raises(settings.SettingsError, match="callers.chatgpt"):
        settings.with_connector_clients(no_caller, "claude.ai,chatgpt")


def test_compose_passes_the_one_variable_to_the_connector_and_the_gateway():
    compose = yaml.safe_load((ROOT / "deploy" / "compose.connector.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert services["gateway"]["environment"]["PDA_CONNECTOR_CLIENTS"] == \
        services["connector"]["environment"]["PDA_CONNECTOR_CLIENTS"] == "${PDA_CONNECTOR_CLIENTS:-claude.ai}"
    text = (ROOT / "gateway" / "__main__.py").read_text(encoding="utf-8")
    assert 'with_connector_clients(settings, os.environ.get("PDA_CONNECTOR_CLIENTS"))' in text


def test_a_gateway_with_a_refused_value_does_not_start(monkeypatch, capsys):
    """`python -m gateway serve` with a PDA_CONNECTOR_CLIENTS the settings' rules refuse: refused (exit 2) before any
    store is reached."""
    from gateway import __main__ as gw

    monkeypatch.setenv("PDA_CONNECTOR_CLIENTS", "claude.ai,grok")
    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    monkeypatch.setattr(gw, "configure", lambda *a, **k: pytest.fail("past the refusal"))
    assert gw.main(["serve", "--mode", "demo"]) == 2
    assert "PDA_CONNECTOR_CLIENTS" in capsys.readouterr().err


@pytest.mark.parametrize("connector_clients, door_clients", [(BOTH, DEFAULT_CLIENTS), (DEFAULT_CLIENTS, BOTH)])
def test_each_mismatch_between_the_connector_and_the_door_fails_closed(tmp_path, connector_clients, door_clients):
    """Should the two ever disagree (one restarted, the other not): a client the connector serves but the door does
    not accept gets no card (the door's 403); one the door accepts but the connector does not serve is refused at
    the connector's sign-in, before any page (the SDK's 400). Neither raises a card."""
    from gateway.__main__ import connector_door_callers
    from pda import settings

    door = _door(connector_door_callers(settings.validate({"connector": {"clients": list(door_clients)}})))
    try:
        consent = {"caller": "chatgpt", "client": CHATGPT.client_ids[0], "redirect": CHATGPT.callbacks[0],
                   "code": "K7Q2MX"}
        at_door = _post(door, "/v1/connector/consent", consent)
    finally:
        door.shutdown()
        door.server_close()
    with Running(tmp_path, providers=PROVIDERS, clients=connector_clients) as r:
        _, challenge = pkce()
        at_connector = authorize(r, client=CHATGPT.client_ids[0], callback=CHATGPT.callbacks[0], challenge=challenge)
        if "chatgpt" in connector_clients:
            assert at_connector.status_code == 302 and r.link.consents, "the connector asks the gateway"
            assert at_door == (403, {"error": "not-the-connectors-caller"}), "and the door refuses: no card"
        else:
            assert at_connector.status_code == 400 and not r.link.consents, "refused before any page"
            assert at_door == (503, {"error": "unavailable"}), "the door would have taken it (the stand-in store)"


# --- origins ----------------------------------------------------------------------------------------------------

def test_the_guards_extra_origins_are_the_served_callbacks_origins():
    assert client_origins(served(PROVIDERS)) == ("https://claude.ai", "https://claude.com"), "today's two, exactly"
    assert client_origins(served(PROVIDERS, BOTH)) == ("https://claude.ai", "https://claude.com", "https://chatgpt.com")
    # a loopback callback is a native program's listener: the mock AI and the conformance suite add none (DR-224)
    assert client_origins(served(PROVIDERS + (DEMO_MOCK,) + conformance_providers(["a"]))) == client_origins(
        served(PROVIDERS))
    for clients in (DEFAULT_CLIENTS, BOTH):
        listed = served(PROVIDERS, clients)
        computed = {f"{urlparse(c).scheme}://{urlparse(c).netloc}" for p in listed for c in p.callbacks}
        assert set(client_origins(listed)) == computed


@pytest.mark.parametrize("clients, chatgpt", [(DEFAULT_CLIENTS, 403), (BOTH, 200)])
def test_the_guard_takes_chatgpts_origin_only_while_it_is_chosen(tmp_path, clients, chatgpt):
    with Running(tmp_path, providers=PROVIDERS, clients=clients) as r:
        path = "/.well-known/oauth-authorization-server"
        assert r.http.get(path, headers={"Origin": "https://chatgpt.com"}).status_code == chatgpt
        for origin in ("https://claude.ai", "https://claude.com", r.public):
            assert r.http.get(path, headers={"Origin": origin}).status_code == 200, origin
        assert r.http.get(path, headers={"Origin": "https://elsewhere.example"}).status_code == 403


# --- marked untested everywhere ---------------------------------------------------------------------------------

def _section(text: str, heading: str) -> str:
    found = re.search(rf"^(#+) {re.escape(heading)}\s*$(.*?)(?=^#{{1,3}} |\Z)", text, re.M | re.S)
    assert found, f"the section {heading!r}"
    return found.group(2)


def test_each_untested_provider_is_marked_untested_in_the_docs_the_page_and_the_manifest():
    from pda.install.manifest import BY_ID

    docs = _section((ROOT / "docs" / "connector.md").read_text(encoding="utf-8"), "Untested clients")
    page = (ROOT / "web" / "app" / "src" / "lib" / "connect.js").read_text(encoding="utf-8")
    entries = {m.group(1): m.group(0) for m in re.finditer(r"\{\s*key: '([^']+)'[^{}]*\}", page)}
    manifest = BY_ID["connect.clients"].explain
    for p in UNTESTED:
        assert re.search(rf"`{re.escape(p.name)}`[^\n]*\buntested\b", docs, re.I), f"docs/connector.md: {p.name}"
        assert re.search(r"\buntested: true\b", entries.get(p.name, "")), f"the page's AIS: {p.name}"
        assert re.search(rf"{re.escape(p.name)}\b[^.]*\buntested\b", manifest, re.I), f"the manifest: {p.name}"
        assert manifest.lower().index("untested") < manifest.lower().index("each other ai"), "said before the rest"
    for p in PROVIDERS:
        if p.tested and p.name in entries:
            assert "untested" not in entries[p.name]
    assert "untested" not in entries["claude"]


def test_the_settings_clients_are_providers_but_the_conformance_and_mock_ai_clients():
    from pda import settings

    assert {p.name: p.caller for p in PROVIDERS if not p.conformance and not p.demo} == settings.CONNECTOR_CLIENTS
    example = yaml.safe_load((ROOT / "settings.example.yaml").read_text(encoding="utf-8"))
    assert example["connector"]["clients"] == list(DEFAULT_CLIENTS)


def test_connector_clients_reach_the_connector_through_its_variable():
    from pda import settings

    assert settings.validate({}).compose_env()["PDA_CONNECTOR_CLIENTS"] == "claude.ai"
    both = settings.validate({"connector": {"clients": list(BOTH)}})
    assert both.compose_env()["PDA_CONNECTOR_CLIENTS"] == "claude.ai,chatgpt"
    compose = yaml.safe_load((ROOT / "deploy" / "compose.connector.yaml").read_text(encoding="utf-8"))
    assert compose["services"]["connector"]["environment"]["PDA_CONNECTOR_CLIENTS"] == "${PDA_CONNECTOR_CLIENTS:-claude.ai}"
