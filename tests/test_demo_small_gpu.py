"""A smaller GPU (DR-143 to DR-145): `demo.ps1 -Assistant` and `demo.sh --assistant` on an 8 GB card warn and go
on, never refuse; on 6 GB too, and 24 GB says enough. Nothing is started: a fake `docker` first on PATH records
its calls (as tests/test_demo_scripts.py's), a stand-in `nvidia-smi` first on PATH says the card, and Node.js is
taken off PATH so the page is not built. Each run checks that PATH finds the fakes before the script runs, so
the real Docker and the real GPU are never reached."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
VENV = (REPO / ".venv" / "Scripts" / "python.exe").exists() or (REPO / ".venv" / "bin" / "python").exists()
CARDS = {"8gb": "NVIDIA GeForce GTX 1080, 8192, 7900", "6gb": "NVIDIA GeForce GTX 1060 6GB, 6144, 5800",
         "24gb": "NVIDIA GeForce RTX 4090, 24564, 23800"}
TAKEN_OFF = ("docker", "docker.exe", "docker.cmd", "docker.bat", "npm", "npm.cmd", "npm.exe")
DEMO = "gateway:\n  mode: demo\npage:\n  mode: demo\n"
TIMING = "model-door: timing load_s=1.00 first_token_s=2.00 tokens_per_s=3.00 tokens=4 total_s=5.00"


def _fakes(tmp_path: Path, card: str) -> Path:
    fake = tmp_path / "fake-bin"
    fake.mkdir()
    # docker: records each call with the assistant's values compose would read; the timed call prints a line.
    (fake / "docker").write_text(
        "#!/bin/sh\nprintf '%s [%s %s %s]\\n' \"$*\" \"${PDA_ASSISTANT_MODEL:-}\" \"${PDA_ASSISTANT_NUM_CTX:-}\" "
        "\"${PDA_ASSISTANT_KV_CACHE:-}\" >> \"$FAKE_DOCKER_LOG\"\n"
        f"case \"$*\" in *'model_door.py time'*) echo '{TIMING}' ;; esac\nexit 0\n", encoding="ascii", newline="\n")
    (fake / "docker.cmd").write_text(
        "@echo off\r\n>>\"%FAKE_DOCKER_LOG%\" echo %* [%PDA_ASSISTANT_MODEL% %PDA_ASSISTANT_NUM_CTX% "
        "%PDA_ASSISTANT_KV_CACHE%]\r\n"
        f"echo %* | findstr /C:\"model_door.py time\" >nul && echo {TIMING}\r\nexit /b 0\r\n",
        encoding="ascii", newline="")
    (fake / "nvidia-smi").write_text(f"#!/bin/sh\necho '{CARDS[card]}'\n", encoding="ascii", newline="\n")
    (fake / "nvidia-smi.cmd").write_text(f"@echo {CARDS[card]}\r\n", encoding="ascii", newline="")
    for name in ("docker", "nvidia-smi"):
        (fake / name).chmod(0o755)
    return fake


def _env(tmp_path: Path, card: str, settings_text: str) -> tuple[dict, Path]:
    fake = _fakes(tmp_path, card)
    rest = [d for d in os.environ.get("PATH", "").split(os.pathsep)
            if d and not any(os.path.exists(os.path.join(d, n)) for n in TAKEN_OFF)]
    settings = tmp_path / "settings.yaml"
    settings.write_text(settings_text, encoding="utf-8")
    log = tmp_path / "docker-calls.txt"
    log.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PDA_ASSISTANT_")}
    env.update({"PATH": os.pathsep.join([str(fake), *rest]), "FAKE_DOCKER_LOG": str(log), "PDA_SETTINGS": str(settings),
                "PYTHONIOENCODING": "utf-8"})
    return env, log


def _calls(log: Path) -> list[str]:
    return [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]


NO_SH = shutil.which("sh") is None
NO_PS = sys.platform != "win32" or shutil.which("powershell.exe") is None


def _run_sh(tmp_path: Path, card: str, settings_text: str = DEMO):
    env, log = _env(tmp_path, card, settings_text)
    found = subprocess.run(["sh", "-c", "command -v docker; command -v npm || true"], env=env, capture_output=True,
                           text=True)
    assert "fake-bin" in found.stdout and "npm" not in found.stdout.replace("fake-bin", ""), found.stdout
    done = subprocess.run(["sh", str(REPO / "scripts" / "demo.sh"), "--assistant"], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=600)
    return done, _calls(log)


def _run_ps(tmp_path: Path, card: str, settings_text: str = DEMO):
    env, log = _env(tmp_path, card, settings_text)
    found = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "(Get-Command docker).Source; (Get-Command nvidia-smi).Source; "
                            "[bool](Get-Command npm -ErrorAction SilentlyContinue)"],
                           env=env, capture_output=True, text=True, timeout=120)
    where = found.stdout.splitlines()
    assert "fake-bin" in where[0] and "fake-bin" in where[1] and where[2] == "False", found.stdout + found.stderr
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           str(REPO / "scripts" / "demo.ps1"), "-Assistant"], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=600)
    return done, _calls(log)


def _went_on(done, calls: list[str], model="qwen3.5:9b", cache="q8_0") -> str:
    said = done.stdout + done.stderr
    assert done.returncode == 0, said
    pull = [c for c in calls if "run --rm ollama-pull" in c]
    up = [c for c in calls if " up -d " in f" {c} "]
    timed = [c for c in calls if "exec -T model-door python /door/model_door.py time" in c]
    assert len(pull) == 1 and len(up) == 1 and len(timed) == 1, calls
    for call in pull + up + timed:      # the settings' model, window and cache reach each compose call
        assert call.endswith(f"[{model} 65536 {cache}]"), call
    assert "assistant assistant-ask" in up[0]
    assert said.index("gpu: ") < said.index("demo: up (compose project ark-demo)") < said.index(TIMING)
    assert "refus" not in said.lower()
    return said


pytestmark = pytest.mark.skipif(not VENV, reason="no .venv here: the demo would make one and install into it")


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("card", ["8gb", "6gb"])
def test_powershell_assistant_on_a_small_gpu_warns_and_goes_on(tmp_path, card):
    done, calls = _run_ps(tmp_path, card)
    said = _went_on(done, calls)
    assert "gpu: warning:" in said and "`assistant.small_gpu: true`" in said and "going on" in said
    assert ("much slower" in said) == (card == "6gb")


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_assistant_on_24gb_is_enough(tmp_path):
    done, calls = _run_ps(tmp_path, "24gb")
    said = _went_on(done, calls)
    assert "gpu: enough." in said and "warning" not in said


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_assistant_hands_the_small_gpu_settings_to_compose(tmp_path):
    done, calls = _run_ps(tmp_path, "8gb", DEMO + "assistant:\n  small_gpu: true\n")
    said = _went_on(done, calls, model="qwen3.5:4b", cache="q4_0")
    assert "qwen3.5:4b wants about 4500 MiB" in said and "gpu: enough." in said


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("card", ["8gb", "6gb"])
def test_sh_assistant_on_a_small_gpu_warns_and_goes_on(tmp_path, card):
    done, calls = _run_sh(tmp_path, card)
    said = _went_on(done, calls)
    assert "gpu: warning:" in said and "`assistant.small_gpu: true`" in said and "going on" in said
    assert ("much slower" in said) == (card == "6gb")


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_assistant_on_24gb_is_enough_and_hands_the_settings_over(tmp_path):
    done, calls = _run_sh(tmp_path, "24gb", DEMO + "assistant:\n  small_gpu: true\n")
    said = _went_on(done, calls, model="qwen3.5:4b", cache="q4_0")
    assert "gpu: enough." in said and "warning" not in said
