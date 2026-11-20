"""`pda.settings.validate`, the public check the installer uses (docs/designs/install.md, Part 1.1): a dict
is held to exactly the rules a file is; `connector.clients` chooses among the connector's listed clients,
claude.ai first; and each chosen client's own caller is the one the gateway's connector door accepts beside
the connector's (DR-176)."""

from __future__ import annotations

import copy

import pytest
import yaml

from pda import settings


def _from_file(tmp_path, raw: dict) -> settings.Settings:
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return settings.load(path)


def _error(call) -> str:
    with pytest.raises(settings.SettingsError) as caught:
        call()
    return str(caught.value)


def test_validate_of_nothing_is_the_example_and_names_its_source():
    checked = settings.validate({})
    assert checked.data == settings.load(settings.EXAMPLE_FILE).data
    assert checked.source == "the given values" and checked.path_read is None


@pytest.mark.parametrize("raw", [
    {"made_up": 1},
    {"ports": {"page_dev": 80}},
    {"tunnel": {"connector_hostname": "pda-page"}},
    {"assistant": {"num_ctx": 1024}},
    {"connector": {"clients": ["elsewhere"]}},
    {"store": "not a mapping"},
])
def test_a_dict_with_a_bad_key_gives_the_same_error_as_a_file_with_it(tmp_path, raw):
    from_dict = _error(lambda: settings.validate(raw))
    assert from_dict.startswith("settings: ")
    assert from_dict == _error(lambda: _from_file(tmp_path, raw))


def test_a_good_dict_gives_what_the_same_file_gives(tmp_path):
    raw = {"assistant": {"small_gpu": True}, "tunnel": {"tailnet": "example-tailnet.ts.net",
                                                        "connector_hostname": "demo-mcp"}}
    assert settings.validate(raw).data == _from_file(tmp_path, raw).data


def test_validate_leaves_its_argument_as_it_was():
    raw = {"demo": {"anchor": "2026-10-05"}, "callers": {"claude": {"mail": {"level": "basics"}}}}
    before = copy.deepcopy(raw)
    settings.validate(raw)
    assert raw == before


def test_validate_refuses_what_is_not_a_mapping():
    assert "must be a mapping" in _error(lambda: settings.validate(["not", "a", "mapping"]))


def test_the_example_serves_claude_ai_alone_and_gives_chatgpt_claudes_starting_values():
    example = settings.validate({})
    assert example.get("connector.clients") == ["claude.ai"]
    assert example.get("callers.chatgpt") == example.get("callers.claude")


def test_chatgpts_caller_is_seeded_only_while_it_is_chosen(tmp_path):
    """install-1 review, L1: the gateway seeds `seeded_callers()`, so an Ark gets no new caller, and no new
    Domains row, while ChatGPT is off; the example's file copied whole gives the same."""
    assert settings.validate({}).seeded_callers() == ["claude", "desktop"]
    assert settings.load(settings.EXAMPLE_FILE).seeded_callers() == ["claude", "desktop"]
    on = settings.validate({"connector": {"clients": ["claude.ai", "chatgpt"]}})
    assert on.seeded_callers() == ["claude", "chatgpt", "desktop"] and on.caller_kind("chatgpt") == "outside"
    mine = settings.validate({"callers": {"claude": {}, "chatgpt": {}, "mine": {"kind": "local"}}})
    assert mine.seeded_callers() == ["claude", "mine"], "a listed client's caller id is that client's"


def test_the_gateways_seed_adds_the_seeded_callers_alone(monkeypatch):
    from contextlib import nullcontext

    from gateway import rules

    added = []
    monkeypatch.setattr(rules, "add_caller", lambda conn, caller, **kw: added.append((caller, kw["kind"])) or True)
    conn = type("Conn", (), {"transaction": lambda self: nullcontext()})()
    assert rules.seed(conn, settings.validate({})) == ["claude", "desktop"]
    assert added == [("claude", "outside"), ("desktop", "local")]
    added.clear()
    assert rules.seed(conn, settings.validate({"connector": {"clients": ["claude.ai", "chatgpt"]}})) == \
        ["claude", "chatgpt", "desktop"]
    assert ("chatgpt", "outside") in added


def test_the_connectors_caller_is_never_a_clients_own():
    """install-1 review, M1: with `caller: chatgpt`, claude.ai's sign-ins and ChatGPT's would share one caller,
    each client's tokens acting as the other's."""
    for clients in (["claude.ai", "chatgpt"], ["claude.ai"]):
        error = _error(lambda: settings.validate({"connector": {"caller": "chatgpt", "clients": clients}}))
        assert error.startswith("settings: connector.caller must not be 'chatgpt', the caller of the connector's "
                                "client 'chatgpt'")


def test_two_chosen_clients_never_share_a_caller(monkeypatch):
    monkeypatch.setattr(settings, "CONNECTOR_CLIENTS", {"claude.ai": None, "chatgpt": "shared", "other": "shared"})
    callers = {"claude": {}, "shared": {}}
    error = _error(lambda: settings.validate({"connector": {"clients": ["claude.ai", "chatgpt", "other"]},
                                              "callers": callers}))
    assert error == "settings: connector.clients names two clients that share one caller"
    assert settings.validate({"connector": {"clients": ["claude.ai", "chatgpt"]}, "callers": callers})


def test_the_listed_clients_callers_are_distinct():
    own = [c for c in settings.CONNECTOR_CLIENTS.values() if c]
    assert len(set(own)) == len(own)


@pytest.mark.parametrize("callers,key,why", [
    ({"claude": {"mail": {"level": "summary", "beyond": "ask"}}}, "callers.chatgpt", "must be set"),
    ({"claude": {}, "chatgpt": {"kind": "local"}}, "callers.chatgpt.kind", "must be outside"),
])
def test_a_chosen_clients_caller_is_an_outside_caller_under_callers(callers, key, why):
    """install-1 review, L1: a settings error that names the key, not a door that fails closed later."""
    error = _error(lambda: settings.validate({"connector": {"clients": ["claude.ai", "chatgpt"]},
                                              "callers": callers}))
    assert error.startswith(f"settings: {key} ") and why in error


@pytest.mark.parametrize("clients,why", [
    (["claude.ai", "grok"], "does not list"),
    (["chatgpt"], "must start with claude.ai"),
    (["chatgpt", "claude.ai"], "must start with claude.ai"),
    (["claude.ai", "claude.ai"], "each named once"),
    ([], "each named once"),
    ("claude.ai", "each named once"),
    ([None], "each named once"),
])
def test_connector_clients_names_listed_clients_alone_claude_ai_first(clients, why):
    error = _error(lambda: settings.validate({"connector": {"clients": clients}}))
    assert error.startswith("settings: connector.clients ") and why in error


def test_the_door_accepts_the_connectors_caller_and_each_chosen_clients_own():
    from gateway.__main__ import connector_door_callers

    alone = settings.validate({})
    both = settings.validate({"connector": {"clients": ["claude.ai", "chatgpt"]}})
    renamed = settings.validate({"connector": {"caller": "my-claude", "clients": ["claude.ai", "chatgpt"]}})
    assert alone.connector_callers() == ("claude",), "an Ark that chooses no other client: today's one caller"
    assert both.connector_callers() == ("claude", "chatgpt")
    assert renamed.connector_callers() == ("my-claude", "chatgpt")
    assert connector_door_callers(alone) == ("claude",)
    assert connector_door_callers(both, [{"id": "conformance-a"}]) == ("claude", "chatgpt", "conformance-a")


def test_the_settings_clients_are_the_connectors_providers():
    """Each provider the connector lists (but the conformance suite's) is a client the settings may choose,
    enrolling the same caller (None: the connector's own). A client the settings know before its provider is
    in the code is listed in PENDING with the part that adds it; INS-33 (Part 7.2) empties it."""
    from connector import oauth

    PENDING = {"chatgpt": "the installer's Part 7.2 adds CHATGPT to PROVIDERS, untested, served only when chosen"}
    listed = {p.name: p.caller for p in oauth.PROVIDERS if not p.conformance}
    assert listed == {name: caller for name, caller in settings.CONNECTOR_CLIENTS.items() if name not in PENDING}
    assert set(PENDING) <= set(settings.CONNECTOR_CLIENTS) and not set(PENDING) & set(listed)
    assert next(iter(settings.CONNECTOR_CLIENTS)) == settings.CONNECTOR_CLIENT_FIRST == oauth.PROVIDERS[0].name
