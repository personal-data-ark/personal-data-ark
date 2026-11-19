"""A smaller GPU (DR-143, DR-144): the GPU check warns and never refuses, with a stand-in `nvidia-smi` first
on PATH (8 GB, 6 GB, 24 GB, none), never the real one; the small GPU's settings (`assistant.small_gpu`,
`assistant.num_ctx`, `assistant.model`) validated and handed to compose."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pda import gpu, settings

REPO = Path(__file__).resolve().parents[2]
CARDS = {"8gb": "NVIDIA GeForce GTX 1080, 8192, 7900", "6gb": "NVIDIA GeForce GTX 1060 6GB, 6144, 5800",
         "24gb": "NVIDIA GeForce RTX 4090, 24564, 23800"}
SMI_NAMES = ("nvidia-smi", "nvidia-smi.exe", "nvidia-smi.cmd", "nvidia-smi.bat")


def standin_smi(folder: Path, line: str | None) -> Path:
    """A stand-in nvidia-smi in `folder` printing `line` (None: failing, as with no driver)."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        body = f"@echo {line}\r\n@exit /b 0\r\n" if line else "@exit /b 9\r\n"
        (folder / "nvidia-smi.cmd").write_text(body, encoding="ascii", newline="")
    else:
        body = f"#!/bin/sh\necho '{line}'\n" if line else "#!/bin/sh\nexit 9\n"
        (folder / "nvidia-smi").write_text(body, encoding="ascii", newline="\n")
        (folder / "nvidia-smi").chmod(0o755)
    return folder


def path_with(folder: Path) -> str:
    """PATH with `folder` first and no folder holding another nvidia-smi: the real one is never reached."""
    rest = [d for d in os.environ.get("PATH", "").split(os.pathsep)
            if d and not any(os.path.exists(os.path.join(d, n)) for n in SMI_NAMES)]
    return os.pathsep.join([str(folder), *rest])


def test_the_estimates():
    assert gpu.need("qwen3.5:9b", 65536, False) == 8400
    assert gpu.need("qwen3.5:9b", 65536, True) == 7900
    assert gpu.need("qwen3.5:4b", 65536, True) == 4500
    assert gpu.need("qwen3.5:9b", 131072, False) == 9400
    assert gpu.need("made-up:1b", 65536, False) is None


@pytest.mark.parametrize("card", list(CARDS))
def test_the_standin_is_read_and_not_the_real_one(tmp_path, monkeypatch, card):
    monkeypatch.setenv("PATH", path_with(standin_smi(tmp_path / "bin", CARDS[card])))
    found = gpu.cards()
    name, total, free = CARDS[card].split(", ")
    assert found == [(name, int(total), int(free))]


def test_no_nvidia_smi_or_a_failing_one_is_none(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", path_with(standin_smi(tmp_path / "bin", None)))
    assert gpu.cards() is None
    assert gpu.cards(which=lambda name: None) is None
    assert gpu.cards(run=lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="garbage\n,,\n")) is None


def lines(card: str | None, model="qwen3.5:9b", num_ctx=65536, small=False):
    found = None
    if card:
        name, total, free = CARDS[card].split(", ")
        found = [(name, int(total), int(free))]
    fits, said = gpu.verdict(found, model, num_ctx, small)
    return fits, "\n".join(said)


def test_8gb_warns_what_is_slower_and_which_setting_and_goes_on():
    fits, said = lines("8gb")
    assert not fits
    assert "GTX 1080, 8192 MiB" in said and "about 8400 MiB" in said
    assert "warning" in said and "processor" in said and "answers slower" in said and "much slower" not in said
    assert "`assistant.small_gpu: true`" in said and "qwen3.5:4b (about 4500 MiB" in said and "q4_0" in said
    assert said.rstrip().endswith("going on; the timing printout after the start says how slow.")
    assert "refus" not in said.lower()


def test_6gb_warns_much_slower():
    fits, said = lines("6gb")
    assert not fits and "much slower" in said and "`assistant.small_gpu: true`" in said and "going on" in said


def test_24gb_is_enough():
    fits, said = lines("24gb")
    assert fits and said.endswith("gpu: enough.") and "warning" not in said


def test_the_small_gpu_setup_fits_8gb_and_6gb():
    for card in ("8gb", "6gb"):
        fits, said = lines(card, "qwen3.5:4b", small=True)
        assert fits and "about 4500 MiB" in said and "q4_0" in said, said


def test_a_small_gpu_still_short_names_the_model_and_the_window():
    fits, said = lines("6gb", "qwen3.5:9b", num_ctx=131072, small=True)
    assert not fits and "`assistant.model`" in said and "leave it null: qwen3.5:4b" in said
    assert "`assistant.num_ctx` (65536 at least)" in said


def test_too_little_free_on_a_large_card_warns():
    fits, said = gpu.verdict([("NVIDIA made-up", 24564, 3000)], "qwen3.5:9b", 65536, False)
    assert not fits and "only 3000 MiB are free" in "\n".join(said) and said[-1] == "gpu: going on."


def test_no_gpu_and_an_unknown_model_go_on():
    fits, said = lines(None)
    assert not fits and "no NVIDIA GPU" in said and said.endswith("gpu: going on.")
    fits, said = lines("8gb", "made-up:1b")
    assert fits and "no estimate for made-up:1b" in said


def settings_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def run_gpu(tmp_path: Path, card: str | None, settings_text: str, *args: str):
    env = {**os.environ, "PATH": path_with(standin_smi(tmp_path / "bin", CARDS.get(card or ""))),
           "PDA_SETTINGS": str(settings_file(tmp_path, settings_text)), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "pda.gpu", *args], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=120)


@pytest.mark.parametrize("card, warned", [("8gb", True), ("6gb", True), ("24gb", False), (None, True)])
def test_the_command_always_exits_0(tmp_path, card, warned):
    done = run_gpu(tmp_path, card, "assistant:\n  small_gpu: false\n", "check")
    assert done.returncode == 0, done.stderr
    assert ("warning" in done.stdout) == warned, done.stdout
    assert ("going on" in done.stdout) == warned, done.stdout


def test_the_command_reads_the_small_gpu_settings(tmp_path):
    done = run_gpu(tmp_path, "8gb", "assistant:\n  small_gpu: true\n", "check")
    assert done.returncode == 0 and "qwen3.5:4b wants about 4500 MiB" in done.stdout and "enough" in done.stdout
    env = run_gpu(tmp_path, None, "assistant:\n  small_gpu: true\n  num_ctx: 98304\n", "env")
    assert env.returncode == 0 and env.stdout.splitlines() == [
        "PDA_ASSISTANT_MODEL=qwen3.5:4b", "PDA_ASSISTANT_NUM_CTX=98304", "PDA_ASSISTANT_KV_CACHE=q4_0"]


def test_bad_settings_are_said(tmp_path):
    done = run_gpu(tmp_path, "8gb", "assistant:\n  num_ctx: 4096\n", "env")
    assert done.returncode == 2 and "assistant.num_ctx" in done.stderr and done.stdout == ""


# --- the settings (DR-144) -----------------------------------------------------------------------------------

def test_the_small_gpu_switch_the_window_and_the_model_reach_compose(tmp_path):
    """Null model and window take their defaults (the small GPU's model with the switch); a named model is
    kept whatever the switch; the window is Hermes's least or more; compose gets all three."""
    example = settings.load(settings.EXAMPLE_FILE)
    assert (example.get("assistant.model"), example.get("assistant.num_ctx"),
            example.get("assistant.small_gpu")) == ("qwen3.5:9b", 65536, False)
    assistant = {k: v for k, v in example.compose_env().items() if k.startswith("PDA_ASSISTANT_")}
    assert assistant == {"PDA_ASSISTANT_MODEL": "qwen3.5:9b", "PDA_ASSISTANT_NUM_CTX": "65536",
                         "PDA_ASSISTANT_KV_CACHE": "q8_0"}
    small = settings.load(settings_file(tmp_path, "assistant:\n  small_gpu: true\n"))
    assert settings.assistant_env(small.data) == {"PDA_ASSISTANT_MODEL": "qwen3.5:4b", "PDA_ASSISTANT_NUM_CTX": "65536",
                                                  "PDA_ASSISTANT_KV_CACHE": "q4_0"}
    named = settings.load(settings_file(tmp_path, "assistant:\n  small_gpu: true\n  model: qwen3.5:9b\n"
                                                  "  num_ctx: 131072\n"))
    assert settings.assistant_env(named.data) == {"PDA_ASSISTANT_MODEL": "qwen3.5:9b", "PDA_ASSISTANT_NUM_CTX": "131072",
                                                  "PDA_ASSISTANT_KV_CACHE": "q4_0"}
    written = settings.env_text(named, test=True)
    assert "PDA_ASSISTANT_NUM_CTX=131072\n" in written and "PDA_ASSISTANT_KV_CACHE=q4_0\n" in written


@pytest.mark.parametrize("bad", ["32768", "65535", "262145", "'65536'", "true", "65536.0", "[65536]"])
def test_a_window_hermes_refuses_or_not_a_number_is_refused(tmp_path, bad):
    with pytest.raises(settings.SettingsError, match=r"assistant\.num_ctx.*Hermes refuses"):
        settings.load(settings_file(tmp_path, f"assistant:\n  num_ctx: {bad}\n"))


@pytest.mark.parametrize("bad", ["'yes please'", "1", "null"])
def test_the_switch_is_true_or_false(tmp_path, bad):
    with pytest.raises(settings.SettingsError, match=r"assistant\.small_gpu"):
        settings.load(settings_file(tmp_path, f"assistant:\n  small_gpu: {bad}\n"))


def test_a_bad_model_tag_is_refused_with_the_switch_too(tmp_path):
    with pytest.raises(settings.SettingsError, match=r"assistant\.model"):
        settings.load(settings_file(tmp_path, "assistant:\n  small_gpu: true\n  model: 'Qwen 4B'\n"))


def test_the_example_documents_each_assistant_setting():
    text = settings.EXAMPLE_FILE.read_text(encoding="utf-8")
    block = text[text.index("\nassistant:\n"):text.index("\naction_agent:")]
    for key in ("model: null", "small_gpu: false", "num_ctx: null"):
        assert f"\n  {key}\n" in block, key
    for words in ("qwen3.5:9b", "qwen3.5:4b", "65536", "Hermes", "8 GB"):
        assert words in block, words


def test_the_compose_file_reads_each_value_with_the_defaults_of_the_settings():
    """deploy/compose.assistant.yaml: the window, the cache type and the model reach Ollama, the profiles'
    setup and the door's timed call, each defaulting to what the example settings give."""
    compose = (REPO / "deploy" / "compose.assistant.yaml").read_text(encoding="utf-8")
    env = settings.assistant_env(settings.load(settings.EXAMPLE_FILE).data)
    for key, value in env.items():
        assert f"${{{key}:-{value}}}" in compose, key
    assert compose.count("${PDA_ASSISTANT_NUM_CTX:-65536}") == 3      # Ollama, the setup, the door
    assert compose.count("${PDA_ASSISTANT_KV_CACHE:-q8_0}") == 2      # Ollama, the setup
    redteam = (REPO / "redteam" / "compose.redteam.yaml").read_text(encoding="utf-8")
    assert '"--num-ctx", "${PDA_ASSISTANT_NUM_CTX:-65536}"' in redteam and "${PDA_ASSISTANT_KV_CACHE:-q8_0}" in redteam
