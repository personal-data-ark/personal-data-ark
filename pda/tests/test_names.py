"""The display names loader (docs/names.md): two themes load, a missing key falls back to the
plain default, unknown keys are reported, a bad file fails loudly naming the key, and no module
but the loader reads the names file."""

from __future__ import annotations

import re
import subprocess
import warnings
from pathlib import Path

import pytest

from pda import names, settings

REPO = Path(__file__).resolve().parents[2]
LIGHTHOUSE = REPO / "names.lighthouse.example.yaml"


def theme(tmp_path, text, name="names.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_plain_default_loads_complete():
    shown = names.load(names.DEFAULT_FILE)
    assert shown["assistant.name"] == "Assistant"
    assert shown["app.short_title"] == "Ark"
    assert shown["levels.summary"] == "Summary"
    assert shown["levels.none"] == "None"            # DR-391: the Domains page's fourth level
    assert shown.notification() == "Assistant needs you"
    assert shown.caller("claude") == "Claude"
    assert shown.warnings == ()
    for section, keys in names.KEYS.items():
        for key in keys:
            assert shown[f"{section}.{key}"]


def test_the_lighthouse_sample_loads():
    shown = names.load(LIGHTHOUSE)
    assert shown.source == "names.lighthouse.example.yaml"
    assert shown["assistant.name"] == "Keeper"
    assert shown["pages.connector"] == "Harbour gate"
    assert shown["levels.full"] == "Floodlight"
    assert shown["levels.none"] == "Dark"
    assert shown["cards.send_once"] == "Let it through"
    assert shown.notification() == "Keeper is signalling"
    assert shown.warnings == ()


def test_both_themes_have_exactly_the_same_keys():
    import yaml

    def keys(path):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return {(s, k) for s, v in data.items() if isinstance(v, dict) for k in v}

    assert keys(names.DEFAULT_FILE) == keys(LIGHTHOUSE)


def test_a_missing_key_falls_back_to_the_plain_default(tmp_path):
    path = theme(tmp_path, "version: 1\nassistant:\n  name: Juniper\nlevels:\n  full: Everything\n")
    shown = names.load(path)
    assert shown["assistant.name"] == "Juniper"
    assert shown["levels.full"] == "Everything"
    assert shown["assistant.greeting"] == "What can I help with?"     # same section, fallen back
    assert shown["levels.summary"] == "Summary"
    assert shown["pages.log"] == "Log"                                # whole section fallen back
    assert shown.notification() == "Juniper needs you"


def test_an_empty_theme_is_the_plain_default(tmp_path):
    assert dict(names.load(theme(tmp_path, "")).values) == dict(names.load(names.DEFAULT_FILE).values)


def test_unknown_keys_are_reported_and_ignored(tmp_path):
    path = theme(tmp_path, "assistant:\n  name: Juniper\n  mood: sunny\nrules:\n  share: everything\n")
    with pytest.warns(names.NamesWarning) as caught:
        shown = names.load(path)
    messages = [str(w.message) for w in caught]
    assert any("unknown key assistant.mood" in m for m in messages)
    assert any("unknown key rules" in m for m in messages)
    assert "assistant.mood" not in shown.values and "rules.share" not in shown.values
    assert len(shown.warnings) == 2


def test_callers_fall_back_and_an_unnamed_caller_shows_its_id(tmp_path):
    shown = names.load(theme(tmp_path, "callers:\n  scout: Scout AI\n"))
    assert shown.caller("scout") == "Scout AI"
    assert shown.caller("claude") == "Claude"
    assert shown.caller("other-ai") == "other-ai"


@pytest.mark.parametrize("text,key", [
    ("version: 2\n", "version"),
    ("assistant:\n  name: " + "x" * 41 + "\n", "assistant.name"),
    ("app:\n  short_title: Thirteen Char\n", "app.short_title"),
    ("assistant:\n  persona: " + "y " * 501 + "\n", "assistant.persona"),
    ("assistant:\n  name: \"two\\nlines\"\n", "assistant.name"),
    ("pages:\n  chat: \"<b>Chat</b>\"\n", "pages.chat"),
    ("assistant:\n  greeting: \"Hi {user}\"\n", "assistant.greeting"),
    ("assistant:\n  name: \"{assistant}\"\n", "assistant.name"),
    ("notification:\n  text: \"{assistant} saw {question}\"\n", "notification.text"),
    ("notification:\n  text: \"{assistant needs you\"\n", "notification.text"),
    ("app:\n  short_title: 2024\n", "app.short_title"),
    ("cards:\n  send_once: \"\"\n", "cards.send_once"),
    ("levels: [summary]\n", "levels"),
    ("callers:\n  Bad Id: X\n", "callers.Bad Id"),
])
def test_a_bad_file_fails_loudly_naming_the_key(tmp_path, text, key):
    with pytest.raises(names.NamesError) as caught:
        names.load(theme(tmp_path, text))
    assert key in str(caught.value)


def test_both_fields_are_allowed_in_the_notification(tmp_path):
    shown = names.load(theme(tmp_path, "notification:\n  text: \"{app}: {assistant} asks\"\n"))
    assert shown.notification() == "Personal Data Ark: Assistant asks"


def test_a_named_theme_that_is_missing_is_an_error(tmp_path):
    with pytest.raises(names.NamesError, match="does not exist"):
        names.load(tmp_path / "nowhere.yaml")


def test_the_settings_can_name_the_theme(tmp_path):
    path = theme(tmp_path, "assistant:\n  name: Juniper\n", name="my-theme.yaml")
    s = settings.load(theme(tmp_path, f"paths:\n  names: {path.as_posix()}\n", name="settings.yaml"))
    assert names.load(settings=s)["assistant.name"] == "Juniper"


def test_without_a_theme_the_plain_default_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(names, "THEME_FILE", tmp_path / "names.yaml")
    shown = names.load()
    assert shown.source == "the plain default"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        names.load()


# --- the one loader ----------------------------------------------------------

CODE_SUFFIXES = {".py", ".js", ".mjs", ".ts", ".svelte", ".sh", ".ps1", ".sql"}
NAMES_FILE = re.compile(r"names(\.lighthouse)?(\.example)?\.ya?ml")


def code_files():
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=REPO, capture_output=True, check=True).stdout
    for raw in out.split(b"\x00"):
        if raw:
            rel = raw.decode("utf-8")
            if Path(rel).suffix in CODE_SUFFIXES and (REPO / rel).is_file():
                yield rel


def test_no_module_but_the_loader_reads_the_names_file():
    # Every program reads display names through pda.names. Tests may name a theme file to hand
    # it to the loader; no other code may name the file at all.
    readers = [rel for rel in code_files()
               if NAMES_FILE.search((REPO / rel).read_text(encoding="utf-8", errors="replace"))
               and "/tests/" not in f"/{rel}" and not rel.startswith("tests/")]
    assert readers == ["pda/names.py"]
