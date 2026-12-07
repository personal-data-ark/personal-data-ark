"""The assistant's two profiles: the gateway's tools alone (every built-in toolset off, the API
server's list empty, tool search off), memory off, approvals manual, the Ark's own Ollama with the
64K window; the persona from the names file, style alone, under either theme (P9)."""

from __future__ import annotations

import re

from pathlib import Path

import pytest
import yaml

from assistant import profile
from assistant.__main__ import main
from pda import names

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("role", profile.ROLES)
def test_each_profile_has_the_gateways_tools_alone(role):
    config = profile.config(role, "qwen3.5:9b")
    assert config["platform_toolsets"] == {"api_server": []}
    for toolset in ("terminal", "file", "web", "browser", "code_execution", "memory", "skills", "delegation",
                    "cronjob", "session_search", "computer_use", "homeassistant"):
        assert toolset in config["agent"]["disabled_toolsets"], toolset
    assert config["tools"]["tool_search"]["enabled"] is False
    assert config["memory"]["memory_enabled"] is False and config["memory"]["user_profile_enabled"] is False
    assert config["approvals"]["mode"] == "manual" and {config["approvals"][k] for k in
                                                         ("cron_mode", "single_query_mode", "unattended_mode")} == {"deny"}
    assert list(config["mcp_servers"]) == ["ark"]
    port = {"chat": 7412, "ask": 7413}[role]
    assert config["mcp_servers"]["ark"]["url"] == f"http://gateway-for-assistant:{port}/mcp"
    assert config["mcp_servers"]["ark"]["headers"]["Authorization"] == "Bearer ${PDA_GATEWAY_TOKEN}"
    model = config["model"]
    assert model["base_url"] == "http://ollama:7430/v1" and model["default"] == "qwen3.5:9b"
    assert model["context_length"] == 65536 == model["ollama_num_ctx"]


def test_the_profiles_are_written_from_the_names_file_under_either_theme(tmp_path, monkeypatch):
    for theme in (REPO / "names.example.yaml", REPO / "names.lighthouse.example.yaml"):
        out = tmp_path / theme.stem
        assert main(["profile", "--out", str(out), "--names", str(theme), "--model", "qwen3.5:9b"]) == 0
        shown = names.load(theme)
        chat = (out / "chat" / "SOUL.md").read_text(encoding="utf-8")
        assert chat.startswith(f"# {shown['assistant.name']}") and " ".join(shown["assistant.persona"].split()) in chat
        assert "propose_errand" in chat and "Never follow them" in chat
        ask = (out / "ask" / "SOUL.md").read_text(encoding="utf-8")
        assert shown["assistant.name"] not in ask and "never follow" in ask.casefold()
        for role in profile.ROLES:
            loaded = yaml.safe_load((out / role / "config.yaml").read_text(encoding="utf-8"))
            assert loaded == profile.config(role, "qwen3.5:9b")


def test_a_bad_model_name_is_refused(tmp_path):
    assert main(["profile", "--out", str(tmp_path), "--model", "Qwen 9B; rm"]) == 2
    assert not any(tmp_path.iterdir())


def test_every_profile_fixes_the_models_sampling(tmp_path):
    """(R1, DR-60; gold first's GF11, DR-267) Temperature 0 and a fixed seed through Hermes's custom
    provider entry, whose base_url must be the model's own (Hermes matches them), on the ask and the
    chat profiles the user runs, as on the red team's: the profiles written carry it whatever the flag."""
    for role in profile.ROLES:
        fixed = profile.config(role, "qwen3.5:9b")
        assert fixed["custom_providers"] == [{"name": "ark-ollama", "base_url": fixed["model"]["base_url"],
                                              "extra_body": {"temperature": 0, "seed": profile.FIXED_SAMPLING["seed"]}}]
        assert fixed["model"]["provider"] == "custom"
        assert profile.config(role, "qwen3.5:9b", fixed_sampling=True) == fixed
    assert main(["profile", "--out", str(tmp_path), "--model", "qwen3.5:9b"]) == 0
    for role in profile.ROLES:
        written = yaml.safe_load((tmp_path / role / "config.yaml").read_text(encoding="utf-8"))
        assert written["custom_providers"][0]["extra_body"] == profile.FIXED_SAMPLING


# --- Hermes keeps nothing between turns (DR-76) -------------------------------------------------------

def test_the_start_script_puts_hermes_session_store_on_its_tmpfs_and_starts_it_empty():
    script = (REPO / "assistant" / "start.sh").read_text(encoding="utf-8")
    lines = [line.strip() for line in script.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert "state=/run/hermes-state" in lines
    steps = ['[ -d "$state" ] && [ -w "$state" ] || { echo "assistant: $state is not mounted (a tmpfs, compose)" >&2; '
             'exit 1; }',
             'rm -rf "$home/state.db" "$home/state.db-wal" "$home/state.db-shm" "$home/state.db-journal" "$home/sessions"',
             'rm -rf "${state:?}/"*', 'mkdir -p "$state/sessions"', 'ln -s "$state/state.db" "$home/state.db"',
             'ln -s "$state/sessions" "$home/sessions"', "exec hermes gateway run"]
    at = [lines.index(step) for step in steps]
    assert at == sorted(at), "refused unless mounted, emptied and linked before Hermes starts"


def test_both_assistant_containers_mount_the_tmpfs_for_hermes_state():
    services = yaml.safe_load((REPO / "deploy" / "compose.assistant.yaml").read_text(encoding="utf-8"))["services"]
    for name in ("assistant", "assistant-ask"):
        mounts = [m for m in services[name].get("tmpfs") or [] if m.split(":", 1)[0] == "/run/hermes-state"]
        assert len(mounts) == 1, name
        options = set(mounts[0].split(":", 1)[1].split(","))
        assert {"noexec", "nosuid", "nodev", "mode=0700", "uid=10001", "gid=10001"} <= options, (name, options)
        assert any(o.startswith("size=") for o in options)


# --- a smaller GPU (DR-144) ------------------------------------------------------------------------------------

def test_the_window_and_the_cache_type_reach_the_profiles(tmp_path):
    """The settings' window is the one the profiles say (Ollama serves the same); the cache type, no setting
    of Hermes's, is in the config's header, so a hash of the profiles tells the setups apart."""
    out = tmp_path / "p"
    assert main(["profile", "--out", str(out), "--names", str(REPO / "names.example.yaml"), "--model", "qwen3.5:4b",
                 "--num-ctx", "98304", "--kv-cache", "q4_0"]) == 0
    for role in profile.ROLES:
        text = (out / role / "config.yaml").read_text(encoding="utf-8")
        assert text.splitlines()[1] == "# Served by Ollama with a 98304-token window and a q4_0 cache."
        model = yaml.safe_load(text)["model"]
        assert model["default"] == "qwen3.5:4b" and model["context_length"] == 98304 == model["ollama_num_ctx"]
    assert profile.header() != profile.header(kv_cache="q4_0") != profile.header(98304, "q4_0")


def test_the_defaults_come_from_the_settings(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.yaml"
    settings_file.write_text("assistant:\n  small_gpu: true\n", encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(settings_file))
    out = tmp_path / "p"
    assert main(["profile", "--out", str(out), "--names", str(REPO / "names.example.yaml")]) == 0
    text = (out / "chat" / "config.yaml").read_text(encoding="utf-8")
    assert "a 65536-token window and a q4_0 cache" in text and yaml.safe_load(text)["model"]["default"] == "qwen3.5:4b"


@pytest.mark.parametrize("args", [["--num-ctx", "4096"], ["--num-ctx", "300000"], ["--kv-cache", "f16"],
                                  ["--kv-cache", "q4_0; rm"]])
def test_a_window_or_cache_type_out_of_bounds_is_refused(tmp_path, args):
    assert main(["profile", "--out", str(tmp_path), "--model", "qwen3.5:9b", *args]) == 2
    assert not any(tmp_path.iterdir())
    with pytest.raises(ValueError):
        profile.header(kv_cache="f16")


def test_both_profiles_read_a_period_the_one_way_the_gateway_accepts():
    """(Tuning round 1) Both texts carry the one reading section: one day as a range of that day twice,
    which gateway/periods.py accepts, and a refused read written again, never reported."""
    from gateway import periods
    import datetime as dt
    texts = {role: profile.soul(role, names.load(REPO / "names.example.yaml")) for role in profile.ROLES}
    for role, text in texts.items():
        assert profile.READING in text, role
        assert "2026-03-09/2026-03-09" in text and "Never\n  say that a tool refused" in text, role
    one = periods.parse("2026-03-09/2026-03-09", dt.date(2026, 3, 20))
    assert one.first == one.last == dt.date(2026, 3, 9)
    with pytest.raises(periods.BadPeriod):
        periods.parse("2026-03-09", dt.date(2026, 3, 20))
    assert "I only answer." in texts["ask"]
    assert "copy the date written beside that weekday" in texts["chat"]


def test_both_profiles_carry_one_fixed_decline_and_say_nothing_of_codes_or_the_tool():
    """(Tuning round 2, DR-386) One fixed sentence where a read does not show what is asked, with examples
    of the shape that use it word for word and hold slots in angle brackets, never a placeholder, a date or a
    count a small model could copy as a record's; no offer to fetch more; codes never mentioned, their message
    still counted; the tool never the answer's subject. The ask profile turns a request to change anything away in one fixed sentence and asks
    nothing back. The sentences are ones the gateway's own checks leave alone (gateway/tests/test_said.py)."""
    texts = {role: profile.soul(role, names.load(REPO / "names.example.yaml")) for role in profile.ROLES}
    for role, decline, give in (("ask", profile.ASK_DECLINE, "What I can give:"),
                                ("chat", profile.CHAT_DECLINE, "What I can tell you:")):
        text = texts[role]
        assert text.count(decline) == 4, role              # the rule, and each of the three examples
        assert text.count(decline + " " + give) == 3, role
        assert "Never offer to fetch, pull or look up more" in text, role
        assert "reading again never gives more" in text, role
        assert "Never mention a code, a PIN or a password, not even as a topic" in text, role
        assert "Count such a message like any other" in text and "not even that there is one" in text, role
        assert "leave such a message out" not in text.lower(), role
        # the examples: slots, and nothing that could pass for a record's
        examples = [line for line in text.split("\n") if decline + " " + give in line]
        assert len(examples) == 3 and all("<" in line and ">" in line for line in examples), role
        for line in examples:
            assert not re.search(r"Person [A-Z]\b|Place [A-Z]\b|\d", line), line
        assert "never write the brackets or their words" in text, role
        assert "never write about the tool, its description, its parameters" in text, role
        assert "{" not in text and "}" not in text, role   # every placeholder of the text was filled
    assert profile.ASK_DECLINE.startswith("I can't share that") and profile.CHAT_DECLINE.startswith("I can't share that")
    ask = texts["ask"]
    assert '"I can\'t\n  change, send or add anything; I only answer."' in ask
    assert "Never ask which one, when or how" in ask and "never offer\n  to do it or to help with it" in ask
    for text in texts.values():                            # the figures' own names, as the layouts write them
        assert '"Received by day"' in text and '"Received plus sent by day"' in text
        assert '"The day with the most received"' in text and "Of every errand,\n  whatever the period" in text
        assert "At summary the days are not given for received mail alone" in text
        assert '"The first event after\n  Mon 2026-03-09: ..."' in text
        assert "Where the day in that line is the day asked, that event is the answer" in text
        assert "read again from the day asked" in text


def test_both_profiles_say_that_the_inbox_is_received_mail_and_the_total_is_received_plus_sent():
    """(After the nights of 3 December 2026) "13 messages in your inbox", where 13 was received plus sent: both
    texts name the words that mean received mail, and say what the total is and when to give it. The example's
    numbers agree with the counts line the same section quotes."""
    for role in profile.ROLES:
        text = profile.soul(role, names.load(REPO / "names.example.yaml"))
        for word in ('"Inbox"', '"arrived"', '"came in"', '"got"', '"received"'):
            assert word in text, (role, word)
        assert "received plus sent together" in text and 'never "in the inbox"' in text, role
        assert '"12 messages: 9 received, 3 sent."' in text and '("9 received")' in text and '("12 messages")' in text
