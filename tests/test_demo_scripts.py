"""The one-command demo (stage L, DR-72): scripts/demo.sh and scripts/demo.ps1 offer the same choices, bring
up the same services from the same compose files, keep the stand-in model to the tests' project, and parse.
Nothing is started here: CI's Linux job runs `sh scripts/demo.sh --standin` for real. What `--down --wipe`
does is run here against a fake `docker` first on PATH that records its calls (Part L's fix round, M3); the
tests check that PATH finds the fake before running a script, so the real Docker is never reached."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SH = (REPO / "scripts" / "demo.sh").read_text(encoding="utf-8")
PS = (REPO / "scripts" / "demo.ps1").read_text(encoding="utf-8")


def test_the_two_scripts_offer_the_same_choices():
    sh = set(re.findall(r"^\s+--([a-z-]+)\)", SH, re.M)) - {"help"}
    ps = {re.sub(r"(?<!^)([A-Z])", r"-\1", name).lower() for name in re.findall(r"\[switch\]\$(\w+)", PS)}
    assert sh == ps == {"page-local", "assistant", "standin", "down", "wipe"}


def test_the_two_scripts_use_the_same_files_and_services():
    for path in ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.page-dev.yaml",
                 "deploy/compose.assistant.yaml", "assistant/tests/standin.compose.yaml"):
        assert path in SH and path in PS, path
        assert (REPO / path).is_file(), path
    for service in ("gateway", "connector", "sources", "page", "assistant", "assistant-ask"):
        assert re.search(rf"\b{service}\b", SH) and f"'{service}'" in PS, service
    assert "--wait" in SH and "'--wait'" in PS


def test_the_stand_in_runs_in_the_tests_project_on_the_tests_subnet():
    """The stand-in model never takes Ollama's place in `pda` (assistant/tests/standin.compose.yaml says so)."""
    assert "--standin) assistant=standin; standin=1; project=pda-test" in SH
    assert "$project = 'pda-test'" in PS
    for text in (SH, PS):
        assert "env --test" in text and "PDA_STORE_(SUBNET|GATEWAY)" in text


def test_neither_script_removes_volumes_unless_asked():
    assert SH.count("down -v") == 1 and 'if [ -z "$wipe" ]' in SH
    assert PS.count("'-v'") == 1 and "if (-not $Wipe)" in PS


def test_both_scripts_name_the_same_demo_volumes_and_none_of_the_arks():
    """--wipe in `pda` removes the made-up life's own volumes alone: never the store's data, the page's approval
    key, the connector's state or any other volume a compose file of the Ark declares."""
    sh = re.search(r'^DEMO_VOLUMES="([^"]+)"', SH, re.M).group(1).split()
    ps = re.findall(r"'([a-z-]+)'", re.search(r"^\$demoVolumes = @\(([^)]*)\)", PS, re.M).group(1))
    assert sh == ps == ["demo-life", "demo-ca", "demo-tls"]
    for path in (REPO / "deploy").glob("compose*.yaml"):
        top = re.search(r"^volumes:\n((?:[ #].*\n|\n)*)", path.read_text(encoding="utf-8") + "\n", re.M)
        declared = set(re.findall(r"^  ([a-z0-9-]+):", top.group(1), re.M)) if top else set()
        if path.name == "compose.yaml":
            assert set(sh) <= declared and {"store-data", "page-approval-key"} <= declared - set(sh)
        else:
            assert not declared & set(sh), f"{path.name} declares a volume --wipe removes"


# --- what --down --wipe does, with a fake docker -------------------------------------------------------------

DOCKER_NAMES = ("docker", "docker.exe", "docker.cmd", "docker.bat")


def _fake_env(tmp_path: Path, settings_text: str) -> tuple[dict, Path]:
    """An environment whose PATH finds a fake docker first (on Windows, no folder holding the real one at all),
    and whose settings file is the test's own."""
    fake = tmp_path / "fake-docker-bin"
    fake.mkdir()
    (fake / "docker").write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$FAKE_DOCKER_LOG\"\nexit 0\n", encoding="ascii",
                                 newline="\n")
    (fake / "docker").chmod(0o755)
    (fake / "docker.cmd").write_text('@echo off\r\n>>"%FAKE_DOCKER_LOG%" echo %*\r\nexit /b 0\r\n', encoding="ascii",
                                     newline="")
    rest = os.environ.get("PATH", "").split(os.pathsep)
    if os.name == "nt":
        rest = [d for d in rest if d and not any(os.path.exists(os.path.join(d, n)) for n in DOCKER_NAMES)]
    settings = tmp_path / "settings.yaml"
    settings.write_text(settings_text, encoding="utf-8")
    log = tmp_path / "docker-calls.txt"
    log.write_text("", encoding="utf-8")
    env = {**os.environ, "PATH": os.pathsep.join([str(fake), *rest]), "FAKE_DOCKER_LOG": str(log),
           "PDA_SETTINGS": str(settings), "PYTHONIOENCODING": "utf-8"}
    return env, log


def _calls(log: Path) -> list[str]:
    return [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]


OWN = "gateway:\n  mode: own\n"
DEMO = "gateway:\n  mode: demo\npage:\n  mode: demo\n"
REAL_SOURCES = DEMO + "sources:\n  calendars:\n    - {calendar: home, file: /data/home.ics}\n"
ARKS_VOLUMES = ("store-data", "page-approval-key", "connector-state", "connector-secret", "gateway-page-token",
                "assistant-", "ollama-models", "push-subscriptions", "tailscale")


def _sh(tmp_path: Path, settings_text: str, *args: str):
    env, log = _fake_env(tmp_path, settings_text)
    found = subprocess.run(["sh", "-c", "command -v docker"], env=env, capture_output=True, text=True)
    assert "fake-docker-bin" in found.stdout, "the fake docker must come first, or nothing runs"
    done = subprocess.run(["sh", str(REPO / "scripts" / "demo.sh"), *args], cwd=REPO, env=env, capture_output=True,
                          text=True, timeout=300)
    return done, _calls(log)


def _ps(tmp_path: Path, settings_text: str, *args: str):
    env, log = _fake_env(tmp_path, settings_text)
    found = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "(Get-Command docker).Source"],
                           env=env, capture_output=True, text=True, timeout=120)
    assert "fake-docker-bin" in found.stdout, "the fake docker must come first, or nothing runs"
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           str(REPO / "scripts" / "demo.ps1"), *args], cwd=REPO, env=env, capture_output=True, text=True,
                          timeout=300)
    return done, _calls(log)


NO_SH = shutil.which("sh") is None
NO_PS = sys.platform != "win32" or shutil.which("powershell.exe") is None


def _removes_the_demo_volumes_alone(calls: list[str]) -> None:
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p pda " in downs[0] and " -v" not in downs[0], calls
    removed = [c for c in calls if c.startswith("volume rm")]
    assert removed and all(c.startswith("volume rm --force pda_demo-") for c in removed), calls
    assert {c.rsplit(" ", 1)[1] for c in removed} == {"pda_demo-life", "pda_demo-ca", "pda_demo-tls"}
    assert not any(v in c for c in calls for v in ARKS_VOLUMES), calls


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES, "gateway:\n  mode: mine\n"])
def test_sh_wipe_is_refused_when_the_settings_say_your_own_data(tmp_path, settings_text):
    done, calls = _sh(tmp_path, settings_text, "--down", "--wipe")
    assert done.returncode == 1 and "--wipe refused" in done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing taken down, no volume removed"


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_wipe_removes_the_made_up_lifes_volumes_alone(tmp_path):
    done, calls = _sh(tmp_path, DEMO, "--down", "--wipe")
    assert done.returncode == 0, done.stdout + done.stderr
    _removes_the_demo_volumes_alone(calls)


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_wipe_with_the_standin_is_the_tests_project_whole(tmp_path):
    done, calls = _sh(tmp_path, OWN, "--standin", "--down", "--wipe")
    assert done.returncode == 0, done.stdout + done.stderr
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p pda-test " in downs[0] and "down -v --remove-orphans" in downs[0], calls
    assert not any(c.startswith("volume rm") for c in calls)


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_down_alone_removes_no_volume(tmp_path):
    done, calls = _sh(tmp_path, OWN, "--down")
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls if c != "info"] and not any(" -v" in c or "volume rm" in c for c in calls), calls


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("order", [("--standin", "--assistant"), ("--assistant", "--standin")])
def test_sh_refuses_the_standin_and_the_model_together(tmp_path, order):
    """L7: as demo.ps1 does; the last flag no longer silently wins."""
    done, calls = _sh(tmp_path, DEMO, *order, "--down")
    assert done.returncode == 2 and "pick one" in done.stderr and calls == []


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES])
def test_powershell_wipe_is_refused_when_the_settings_say_your_own_data(tmp_path, settings_text):
    done, calls = _ps(tmp_path, settings_text, "-Down", "-Wipe")
    assert done.returncode != 0 and "-Wipe refused" in done.stdout + done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing taken down, no volume removed"


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_wipe_removes_the_made_up_lifes_volumes_alone(tmp_path):
    done, calls = _ps(tmp_path, DEMO, "-Down", "-Wipe")
    assert done.returncode == 0, done.stdout + done.stderr
    _removes_the_demo_volumes_alone(calls)


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_wipe_with_the_standin_is_the_tests_project_whole(tmp_path):
    done, calls = _ps(tmp_path, OWN, "-Standin", "-Down", "-Wipe")
    assert done.returncode == 0, done.stdout + done.stderr
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p pda-test " in downs[0] and "down -v --remove-orphans" in downs[0], calls
    assert not any(c.startswith("volume rm") for c in calls)


def test_the_walkthroughs_question_refuses_any_project_but_the_tests(monkeypatch, capsys):
    """L6: `--question pda` (the Ark's own project) is refused before anything is asked."""
    from demo import walkthrough
    asked = []
    monkeypatch.setattr(walkthrough, "ask_question", lambda project: asked.append(project) or 0)
    for project in ("pda", "pda-test2", ""):
        assert walkthrough.main(["--question", project]) == 2, project
    assert asked == [] and "only the tests' project" in capsys.readouterr().err
    assert walkthrough.main(["--question", walkthrough.PROJECT]) == 0 and asked == [walkthrough.PROJECT]


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh here")
def test_the_sh_script_parses():
    assert subprocess.run(["sh", "-n", str(REPO / "scripts" / "demo.sh")], capture_output=True).returncode == 0


@pytest.mark.skipif(sys.platform != "win32" or shutil.which("powershell.exe") is None,
                    reason="Windows PowerShell is not here")
def test_the_powershell_script_parses():
    script = ("$errs = $null; [System.Management.Automation.Language.Parser]::ParseFile("
              f"'{REPO / 'scripts' / 'demo.ps1'}', [ref]$null, [ref]$errs) | Out-Null; exit $errs.Count")
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
