"""INS-19, the connector's half (docs/designs/install.md, section 10; the installer's Part 5.1, DR-209): the demo's
mock AI (`DEMO_MOCK`) is listed by a connector started with plain http on 127.0.0.1 (the dev override) and by no
other: not one started with https (Funnel's) nor the `.invalid` placeholder; `build_app` refuses it beside an https
address; through the dev connector it signs in as claude.ai does (the window, the pairing code, the one card) and
enrols the connector's own caller. Made-up values only; no Docker, nothing listens on a fixed port."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from connector import __main__ as cli
from connector.oauth import (CLAUDE_AI, DEMO_MOCK, DEMO_MOCK_CALLBACK, DEMO_MOCK_CLIENT, PROVIDERS,
                             conformance_providers)
from connector.store import Store
from connector.tests.conftest import FakeLink, Running, authorize, pkce


def test_the_mock_ai_is_the_repositorys_own_loopback_client_and_not_on_the_fixed_list():
    assert DEMO_MOCK.client_ids == (DEMO_MOCK_CLIENT,) == ("http://localhost/ark-demo/mock-ai",)
    assert DEMO_MOCK.callbacks == (DEMO_MOCK_CALLBACK,) == ("http://127.0.0.1:7406/ark-demo/callback",)
    assert DEMO_MOCK.demo and DEMO_MOCK.caller is None and not DEMO_MOCK.needs_iss and not DEMO_MOCK.conformance
    assert DEMO_MOCK not in PROVIDERS and not any(p.demo for p in PROVIDERS)
    assert urlparse(DEMO_MOCK_CALLBACK).hostname == "127.0.0.1"


@pytest.mark.parametrize("public, listed", [
    ("http://127.0.0.1:7405", True),                     # the dev override (deploy/compose.connector-dev.yaml)
    ("http://127.0.0.1:7499", True),
    ("https://demo-mcp.example-tailnet.ts.net", False),  # Funnel's
    ("https://pda-mcp.example-tailnet.ts.net", False),
    ("https://connector.invalid", False),                # the placeholder
    ("https://invalid", False),
    ("http://localhost:7405", False),                    # check_public refuses it anyway; never listed here
])
def test_the_mock_ai_is_listed_by_the_dev_connector_alone(public, listed):
    found = cli.providers_for(public)
    assert (DEMO_MOCK in found) is listed, public
    assert found[:len(PROVIDERS)] == PROVIDERS
    with_suite = cli.providers_for(public, ["conformance-1"])
    assert with_suite[-1] == conformance_providers(["conformance-1"])[0]
    assert (DEMO_MOCK in with_suite) is listed


class _Stop(Exception):
    pass


@pytest.mark.parametrize("argv, listed", [
    (["--public-url", "http://127.0.0.1:7405"], True),
    (["--public-url", "https://demo-mcp.example-tailnet.ts.net", "--trusted-proxy", "10.240.77.5"], False),
    (["--public-url", "https://connector.invalid"], False),
])
def test_the_command_serves_the_mock_ai_on_plain_http_on_loopback_alone(monkeypatch, tmp_path, argv, listed):
    """`python -m connector serve` hands build_app exactly providers_for's list: nothing listens (build_app is
    stood in for and stops the command), and the dev override's check of the gateway is stood in for."""
    import connector.app

    seen = {}

    def built(public, caller, link, store, *, providers, trusted_proxies):
        seen["providers"] = providers
        raise _Stop

    monkeypatch.setattr(connector.app, "build_app", built)
    monkeypatch.setattr(cli, "check_dev", lambda link: seen.setdefault("dev", True))
    monkeypatch.delenv("PDA_CONNECTOR_CONFORMANCE_CALLERS", raising=False)
    monkeypatch.delenv("PDA_CONNECTOR_TRUSTED_PROXIES", raising=False)
    with pytest.raises(_Stop):
        cli.main(["serve", *argv, "--state-dir", str(tmp_path), "--secret-file", str(tmp_path / "secret")])
    assert (DEMO_MOCK in seen["providers"]) is listed
    assert seen.get("dev", False) is listed, "the dev override checks the gateway's demo mode first"


@pytest.mark.parametrize("public", ["https://demo-mcp.example-tailnet.ts.net", "https://connector.invalid",
                                    "http://localhost:7405"])
def test_build_app_refuses_the_mock_ai_beside_any_address_but_plain_http_on_loopback(tmp_path, public):
    from connector.app import build_app

    with pytest.raises(ValueError, match="mock AI"):
        build_app(public, "claude", FakeLink(), Store(tmp_path / "c.sqlite"), providers=PROVIDERS + (DEMO_MOCK,))
    build_app(public, "claude", FakeLink(), Store(tmp_path / "d.sqlite"))       # claude.ai's list alone: as before


def test_the_mock_ai_signs_in_through_the_window_the_pairing_code_and_the_card_as_claude(tmp_path):
    with Running(tmp_path, providers=cli.providers_for("http://127.0.0.1:7405"), caller="claude") as r:
        verifier, challenge = pkce()
        # no pairing code: the connector's own form, no card
        first = authorize(r, client=DEMO_MOCK_CLIENT, callback=DEMO_MOCK_CALLBACK, challenge=challenge, pairing=None)
        assert first.status_code == 302 and "/authorize/pair?" in first.headers["location"] and not r.link.consents
        wait = authorize(r, client=DEMO_MOCK_CLIENT, callback=DEMO_MOCK_CALLBACK, challenge=challenge)
        assert wait.status_code == 302 and "/authorize/wait?" in wait.headers["location"]
        card = r.link.consents[-1]
        assert card["caller"] == "claude" and card["client"] == DEMO_MOCK_CLIENT and card["redirect"] == DEMO_MOCK_CALLBACK
        r.link.cards[card["card"]] = "approved"
        back = urlparse(r.http.get(wait.headers["location"]).headers["location"])
        assert f"{back.scheme}://{back.netloc}{back.path}" == DEMO_MOCK_CALLBACK
        query = parse_qs(back.query)
        assert query["state"] == ["st-1"] and "iss" not in query        # claude.ai's list: no `iss` (DR-176)
        token = r.http.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0],
                                            "redirect_uri": DEMO_MOCK_CALLBACK, "client_id": DEMO_MOCK_CLIENT,
                                            "code_verifier": verifier}).json()
        assert r.store.token(token["access_token"], "access")["caller"] == "claude"


def test_the_mock_ai_is_refused_where_it_is_not_listed_and_its_callback_is_exact(tmp_path):
    with Running(tmp_path, providers=PROVIDERS) as r:           # an https connector's list
        _, challenge = pkce()
        found = authorize(r, client=DEMO_MOCK_CLIENT, callback=DEMO_MOCK_CALLBACK, challenge=challenge)
        assert found.status_code == 400 and not r.link.consents
    with Running(tmp_path / "dev", providers=cli.providers_for("http://127.0.0.1:7405")) as r:
        _, challenge = pkce()
        for callback in ("http://127.0.0.1:7407/ark-demo/callback", "http://127.0.0.1/ark-demo/callback",
                         "http://localhost:7406/ark-demo/callback", CLAUDE_AI.callbacks[0]):
            found = authorize(r, client=DEMO_MOCK_CLIENT, callback=callback, challenge=challenge)
            assert found.status_code == 400, callback
        assert not r.link.consents


def test_an_access_token_of_a_client_no_longer_listed_is_refused(tmp_path):
    """DR-216: the connector honours an access token only while it lists the client it was issued to: the mock AI's,
    issued by the dev connector, is refused by one that does not list it (claude.ai's list alone)."""
    import anyio

    from connector.oauth import ConnectorProvider

    store = Store(tmp_path / "c.sqlite")
    access, _, _ = store.issue(DEMO_MOCK_CLIENT, "claude", ["pda"])
    claude, _, _ = store.issue(CLAUDE_AI.client_ids[0], "claude", ["pda"])
    dev = ConnectorProvider("http://127.0.0.1:7405", "claude", store, FakeLink(), providers=PROVIDERS + (DEMO_MOCK,))
    plain = ConnectorProvider("http://127.0.0.1:7405", "claude", store, FakeLink(), providers=PROVIDERS)
    assert anyio.run(dev.load_access_token, access).client_id == DEMO_MOCK_CLIENT
    assert anyio.run(plain.load_access_token, access) is None
    assert anyio.run(plain.load_access_token, claude).client_id == CLAUDE_AI.client_ids[0]
