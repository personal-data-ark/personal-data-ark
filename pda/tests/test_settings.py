"""The settings file: the example values, a user's file over them key by key, and loud refusals
naming the key."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pda import settings

REPO = Path(__file__).resolve().parents[2]


def user_file(tmp_path, text):
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_example_values_load():
    s = settings.load(settings.EXAMPLE_FILE)
    assert s.get("compose.project") == "pda"
    assert s.get("store.demo_database") == "store_demo"
    assert s.get("demo.anchor") == dt.date(2026, 10, 5)
    assert s.path("names") is None
    assert s.path("demo_life") == REPO / "demo" / "life"


def test_a_users_file_overrides_key_by_key(tmp_path):
    s = settings.load(user_file(tmp_path, "store:\n  password: my-own-password-1\nports:\n  store_dev: 7450\n"))
    assert s.get("store.password") == "my-own-password-1"
    assert s.get("store.user") == "pda"                      # left out: the example's
    assert s.get("ports.store_dev") == 7450 and s.get("ports.store_test") == 7402
    assert s.source == "settings.yaml"
    assert s.compose_env()["PDA_STORE_PORT"] == "7450"
    assert s.compose_env(test=True)["PDA_STORE_PORT"] == "7402"


def test_the_variable_names_another_file(tmp_path, monkeypatch):
    monkeypatch.setenv(settings.PATH_VARIABLE, str(user_file(tmp_path, "demo:\n  seed: 11\n")))
    assert settings.load().get("demo.seed") == 11


def test_callers_starting_levels(tmp_path):
    s = settings.load(user_file(tmp_path, "callers:\n  scout:\n    mail: {level: basics, beyond: never}\n"))
    assert s.start_level("scout", "mail") == {"level": "basics", "beyond": "never"}
    assert s.start_level("scout", "errands") == {"level": "summary", "beyond": "ask"}
    assert s.start_level("unknown", "calendar") == {"level": "summary", "beyond": "ask"}
    example = settings.load(settings.EXAMPLE_FILE)
    for domain in settings.DOMAINS:
        assert example.start_level("claude", domain) == {"level": "summary", "beyond": "ask"}


@pytest.mark.parametrize("text,key", [
    ("colour: blue\n", "colour"),
    ("store:\n  port: 1\n", "store.port"),
    ("version: 2\n", "version"),
    ("ports:\n  store_dev: 80\n", "ports.store_dev"),
    ("ports:\n  store_dev: 7402\n", "ports"),
    ("ports:\n  store_dev: \"7401\"\n", "ports.store_dev"),
    ("store:\n  database: store_demo\n", "store.demo_database"),
    ("store:\n  demo_database: store\n", "store.demo_database"),
    ("store:\n  demo_database: postgres\n", "store.demo_database"),
    ("store:\n  database: template1\n", "store.database"),
    ("store:\n  demo_database: Store-Demo\n", "store.demo_database"),
    ("store:\n  user: \"Robert'); drop\"\n", "store.user"),
    ("store:\n  password: short\n", "store.password"),
    ("store:\n  password: \"has space in it\"\n", "store.password"),
    ("compose:\n  test_project: pda\n", "compose.test_project"),
    ("tunnel:\n  page_hostname: pda-connector\n", "tunnel.page_hostname"),
    ("callers:\n  claude:\n    mail: {level: everything}\n", "callers.claude.mail.level"),
    ("callers:\n  claude:\n    mail: {beyond: maybe}\n", "callers.claude.mail.beyond"),
    ("callers:\n  claude:\n    photos: {level: full}\n", "callers.claude.photos"),
    ("callers:\n  Claude AI:\n    mail: {level: full}\n", "callers.Claude AI"),
    ("demo:\n  anchor: someday\n", "demo.anchor"),
    ("demo:\n  seed: -1\n", "demo.seed"),
    ("store: plain\n", "store"),
])
def test_a_bad_value_is_refused_naming_the_key(tmp_path, text, key):
    with pytest.raises(settings.SettingsError) as caught:
        settings.load(user_file(tmp_path, text))
    assert key in str(caught.value)


@pytest.mark.parametrize("key", ["store_dev", "store_test"])
def test_the_standard_postgres_port_is_refused(tmp_path, key):
    with pytest.raises(settings.SettingsError) as caught:
        settings.load(user_file(tmp_path, f"ports:\n  {key}: 5432\n"))
    message = str(caught.value)
    assert f"ports.{key}" in message and "5432, the standard Postgres port" in message


def test_a_named_file_that_is_missing_is_an_error(tmp_path):
    with pytest.raises(settings.SettingsError, match="does not exist"):
        settings.load(tmp_path / "nope.yaml")


def test_env_text_is_what_compose_reads():
    text = settings.env_text(settings.load(settings.EXAMPLE_FILE))
    assert "PDA_STORE_PORT=7401\n" in text and "PDA_DEMO_ANCHOR=2026-10-05\n" in text
    assert text.startswith("# Written by")


def test_the_command_line_checks(tmp_path):
    env = {**os.environ, "PDA_SETTINGS": str(user_file(tmp_path, "demo:\n  seed: 3\n"))}
    result = subprocess.run([sys.executable, "-m", "pda.settings", "check"], cwd=REPO, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0 and "read settings.yaml; valid" in result.stdout
    user_file(tmp_path, "demo:\n  seed: x\n")
    result = subprocess.run([sys.executable, "-m", "pda.settings", "env"], cwd=REPO, env=env,
                            capture_output=True, text=True)
    assert result.returncode == 2 and "demo.seed" in result.stderr
