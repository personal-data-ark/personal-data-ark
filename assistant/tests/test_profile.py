"""The assistant's two profiles: the gateway's tools alone (every built-in toolset off, the API
server's list empty, tool search off), memory off, approvals manual, the Ark's own Ollama with the
64K window; the persona from the names file, style alone, under either theme (P9)."""

from __future__ import annotations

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


def test_the_red_teams_profile_alone_fixes_the_models_sampling():
    """(R1, DR-60) Temperature 0 and a fixed seed through Hermes's custom provider entry, whose
    base_url must be the model's own (Hermes matches them); the user's profile has no such entry."""
    from assistant import profile

    for role in profile.ROLES:
        plain = profile.config(role, "qwen3.5:9b")
        fixed = profile.config(role, "qwen3.5:9b", fixed_sampling=True)
        assert "custom_providers" not in plain
        assert fixed["custom_providers"] == [{"name": "ark-ollama", "base_url": fixed["model"]["base_url"],
                                              "extra_body": {"temperature": 0, "seed": profile.FIXED_SAMPLING["seed"]}}]
        assert fixed["model"]["provider"] == "custom"
        assert {k: v for k, v in fixed.items() if k != "custom_providers"} == plain
