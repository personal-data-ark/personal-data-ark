"""The one-command demo (stage L, DR-72): scripts/demo.sh and scripts/demo.ps1 offer the same choices, bring
up the same services from the same compose files, keep the stand-in model to the tests' project, and parse.
Nothing is started here: CI's Linux job runs `sh scripts/demo.sh --standin` for real. What `--down --wipe`
does is run here against a fake `docker` first on PATH that records its calls (Part L's fix round, M3); the
tests check that PATH finds the fake before running a script, so the real Docker is never reached. The scripts
run from a copy of what they use in a scratch folder (`demo_tree`), so the .venv a start makes lands there, never in
the checkout (DR-305)."""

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
    """The stand-in model never takes Ollama's place in `ark-demo` (assistant/tests/standin.compose.yaml says so)."""
    assert "--standin) assistant=standin; standin=1; project=ark-test" in SH
    assert "$project = 'ark-test'" in PS
    for text in (SH, PS):
        assert "env --test" in text and "PDA_STORE_(SUBNET|GATEWAY)" in text


def test_neither_script_removes_volumes_unless_asked():
    assert SH.count("down -v") == 1 and 'if [ -z "$wipe" ]' in SH
    assert PS.count("'-v'") == 1 and "if (-not $Wipe)" in PS


def test_both_scripts_name_the_same_demo_volumes_and_none_of_the_arks():
    """--wipe in `ark-demo` removes the made-up life's own volumes alone: never the store's data, the page's approval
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


def _fake_env(tmp_path: Path, settings_text: str, shortcuts: str = "") -> tuple[dict, Path]:
    """An environment whose PATH finds a fake docker first (on Windows, no folder holding the real one at all),
    and whose settings file is the test's own. With `shortcuts`, a folder of Microsoft Store shortcuts stands next on
    PATH: "first" keeps the real Pythons behind them, "only" leaves no other Python on PATH."""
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
    front = [str(fake)]
    if shortcuts:
        front.append(str(_store_shortcuts(tmp_path)))
    if shortcuts == "only":
        rest = [d for d in rest if d and not any(os.path.exists(os.path.join(d, n)) for n in PYTHON_NAMES)]
    settings = tmp_path / "settings.yaml"
    settings.write_text(settings_text, encoding="utf-8")
    log = tmp_path / "docker-calls.txt"
    log.write_text("", encoding="utf-8")
    env = {**os.environ, "PATH": os.pathsep.join([*front, *rest]), "FAKE_DOCKER_LOG": str(log),
           "PDA_SETTINGS": str(settings), "PYTHONIOENCODING": "utf-8"}
    return env, log


PYTHON_NAMES = tuple(f"{n}{ext}" for n in ("python3", "python", "py") for ext in ("", ".exe", ".cmd", ".bat"))
STORE_SAYS = "Python was not found; run without arguments to install from the Microsoft Store"


def _store_shortcuts(tmp_path: Path) -> Path:
    """Stand-ins for Windows' "python3" and "python" shortcuts that only open the Microsoft Store: each says so
    and fails, as the real ones do, whatever it is asked."""
    folder = tmp_path / "store-shortcuts"
    folder.mkdir()
    for name in ("python3", "python"):
        (folder / name).write_text(f"#!/bin/sh\necho '{STORE_SAYS}' >&2\nexit 9009\n", encoding="ascii", newline="\n")
        (folder / name).chmod(0o755)
        (folder / f"{name}.cmd").write_text(f"@echo off\r\necho {STORE_SAYS} 1>&2\r\nexit /b 9009\r\n",
                                            encoding="ascii", newline="")
    return folder


def _calls(log: Path) -> list[str]:
    return [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]


OWN = "gateway:\n  mode: own\n"
DEMO = "gateway:\n  mode: demo\npage:\n  mode: demo\n"
REAL_SOURCES = DEMO + "sources:\n  calendars:\n    - {calendar: home, file: /data/home.ics}\n"
ARKS_VOLUMES = ("store-data", "page-approval-key", "connector-state", "connector-secret", "gateway-page-token",
                "assistant-", "ollama-models", "push-subscriptions", "tailscale")


# What the scripts run from: themselves, the pda package (the release check, the settings' reader) and the files
# a start reads before it is refused. Tracked files alone, copied as git holds them.
TREE = ("scripts/", "pda/", "deploy/", "requirements.txt", "requirements.lock", "settings.example.yaml")


@pytest.fixture(scope="session")
def demo_tree(tmp_path_factory) -> Path:
    """A git folder in pytest's scratch space holding what the scripts run from: a script run there makes its .venv
    there (a start refused on the settings makes one first), never in the checkout (DR-305)."""
    return _copy_tree(tmp_path_factory.mktemp("demo-tree"))


def _copy_tree(root: Path) -> Path:
    listed = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--", *TREE], capture_output=True, check=True)
    for name in filter(None, listed.stdout.decode("utf-8").split("\0")):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, target)
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    return root


def _sh(tmp_path: Path, settings_text: str, *args: str, root: Path, shortcuts: str = ""):
    env, log = _fake_env(tmp_path, settings_text, shortcuts)
    found = subprocess.run(["sh", "-c", "command -v docker"], env=env, capture_output=True, text=True)
    assert "fake-docker-bin" in found.stdout, "the fake docker must come first, or nothing runs"
    done = subprocess.run(["sh", str(root / "scripts" / "demo.sh"), *args], cwd=root, env=env, capture_output=True,
                          text=True, timeout=300)
    return done, _calls(log)


def _ps(tmp_path: Path, settings_text: str, *args: str, root: Path, shortcuts: str = ""):
    env, log = _fake_env(tmp_path, settings_text, shortcuts)
    found = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "(Get-Command docker).Source"],
                           env=env, capture_output=True, text=True, timeout=120)
    assert "fake-docker-bin" in found.stdout, "the fake docker must come first, or nothing runs"
    done = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                           str(root / "scripts" / "demo.ps1"), *args], cwd=root, env=env, capture_output=True,
                          text=True, timeout=300)
    return done, _calls(log)


NO_SH = shutil.which("sh") is None
NO_PS = sys.platform != "win32" or shutil.which("powershell.exe") is None


def _removes_the_demo_volumes_alone(calls: list[str]) -> None:
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p ark-demo " in downs[0] and " -v" not in downs[0], calls
    removed = [c for c in calls if c.startswith("volume rm")]
    assert removed and all(c.startswith("volume rm --force ark-demo_demo-") for c in removed), calls
    assert {c.rsplit(" ", 1)[1] for c in removed} == {"ark-demo_demo-life", "ark-demo_demo-ca", "ark-demo_demo-tls"}
    assert not any(v in c for c in calls for v in ARKS_VOLUMES), calls


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES, "gateway:\n  mode: mine\n"])
def test_sh_wipe_is_refused_when_the_settings_say_your_own_data(demo_tree, tmp_path, settings_text):
    done, calls = _sh(tmp_path, settings_text, "--down", "--wipe", root=demo_tree)
    assert done.returncode == 1 and "--wipe refused" in done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing taken down, no volume removed"


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_wipe_removes_the_made_up_lifes_volumes_alone(demo_tree, tmp_path):
    done, calls = _sh(tmp_path, DEMO, "--down", "--wipe", root=demo_tree)
    assert done.returncode == 0, done.stdout + done.stderr
    _removes_the_demo_volumes_alone(calls)


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_wipe_with_the_standin_is_the_tests_project_whole(demo_tree, tmp_path):
    done, calls = _sh(tmp_path, OWN, "--standin", "--down", "--wipe", root=demo_tree)
    assert done.returncode == 0, done.stdout + done.stderr
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p ark-test " in downs[0] and "down -v --remove-orphans" in downs[0], calls
    assert not any(c.startswith("volume rm") for c in calls)


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_down_alone_removes_no_volume(demo_tree, tmp_path):
    done, calls = _sh(tmp_path, OWN, "--down", root=demo_tree)
    assert done.returncode == 0, done.stdout + done.stderr
    assert [c for c in calls if c != "info"] and not any(" -v" in c or "volume rm" in c for c in calls), calls


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("order", [("--standin", "--assistant"), ("--assistant", "--standin")])
def test_sh_refuses_the_standin_and_the_model_together(demo_tree, tmp_path, order):
    """L7: as demo.ps1 does; the last flag no longer silently wins."""
    done, calls = _sh(tmp_path, DEMO, *order, "--down", root=demo_tree)
    assert done.returncode == 2 and "pick one" in done.stderr and calls == []


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES])
def test_powershell_wipe_is_refused_when_the_settings_say_your_own_data(demo_tree, tmp_path, settings_text):
    done, calls = _ps(tmp_path, settings_text, "-Down", "-Wipe", root=demo_tree)
    assert done.returncode != 0 and "-Wipe refused" in done.stdout + done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing taken down, no volume removed"


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_wipe_removes_the_made_up_lifes_volumes_alone(demo_tree, tmp_path):
    done, calls = _ps(tmp_path, DEMO, "-Down", "-Wipe", root=demo_tree)
    assert done.returncode == 0, done.stdout + done.stderr
    _removes_the_demo_volumes_alone(calls)


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_wipe_with_the_standin_is_the_tests_project_whole(demo_tree, tmp_path):
    done, calls = _ps(tmp_path, OWN, "-Standin", "-Down", "-Wipe", root=demo_tree)
    assert done.returncode == 0, done.stdout + done.stderr
    downs = [c for c in calls if " down " in f" {c} "]
    assert len(downs) == 1 and "-p ark-test " in downs[0] and "down -v --remove-orphans" in downs[0], calls
    assert not any(c.startswith("volume rm") for c in calls)


def test_the_walkthroughs_question_refuses_any_project_but_the_tests(monkeypatch, capsys):
    """L6: `--question ark-demo` (the demo's project) is refused before anything is asked."""
    from demo import walkthrough
    asked = []
    monkeypatch.setattr(walkthrough, "ask_question", lambda project: asked.append(project) or 0)
    for project in ("ark-demo", "pda-test2", ""):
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


# Round 2 of the whole-system review, infrastructure L1 and L5 (DR-92): the demo starts in `ark-demo`
# only where the settings serve the made-up life alone, the check made before anything is installed
# or started; and it installs the hash-pinned lock where the lock fits, the page's packages without install scripts.
@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES])
def test_sh_up_in_pda_is_refused_when_the_settings_say_your_own_data(demo_tree, tmp_path, settings_text):
    done, calls = _sh(tmp_path, settings_text, root=demo_tree)
    assert done.returncode == 1 and "demo: refused: these settings say this Ark holds your own data" in done.stderr, \
        done.stdout + done.stderr
    assert calls == ["info"], "nothing built, started or recreated"


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
@pytest.mark.parametrize("settings_text", [OWN, REAL_SOURCES])
def test_powershell_up_in_pda_is_refused_when_the_settings_say_your_own_data(demo_tree, tmp_path, settings_text):
    done, calls = _ps(tmp_path, settings_text, root=demo_tree)
    said = done.stdout + done.stderr
    assert done.returncode != 0 and "demo: refused: these settings say this Ark holds your own data" in said, said
    assert calls == ["info"], "nothing built, started or recreated"


def test_both_scripts_check_the_settings_before_installing_and_install_the_lock_where_it_fits():
    up = SH[SH.index('if [ "$project" = ark-demo ]; then\n    # `ark-demo` is the demo'):]
    assert up.index("pda.settings demo-only") < up.index("\nrequirements\n") < up.index("compose up -d")
    assert '--require-hashes -r requirements.lock' in SH and "sys.version_info < (3, 12)" in SH
    ps_up = PS[PS.index("if ($project -eq 'ark-demo') {\n        # `ark-demo` is the demo"):]
    assert ps_up.index("pda.settings demo-only") < ps_up.index("Invoke-Checked $py $install\n    Invoke-Checked $py @('-m', 'pda.settings', 'check')")
    assert "npm ci --no-audit --no-fund --ignore-scripts" in SH and "'ci', '--no-audit', '--no-fund', '--ignore-scripts'" in PS
    # The page's build needs no install script: the only package of its lock with one is fsevents (macOS, optional).
    lock = (REPO / "web" / "app" / "package-lock.json").read_text(encoding="utf-8")
    import json
    packages = json.loads(lock)["packages"]
    assert [name for name, p in packages.items() if p.get("hasInstallScript")] == ["node_modules/fsevents"]
    assert packages["node_modules/fsevents"].get("optional") is True and packages["node_modules/fsevents"]["os"] == ["darwin"]


@pytest.mark.parametrize("fails_at, wanted", [("build", ["down", "--remove-orphans"]),
                                              ("up", ["down", "--remove-orphans"]),
                                              ("controls", ["down", "-v", "--remove-orphans"])])
def test_the_walkthrough_removes_its_volumes_only_after_its_own_start(monkeypatch, capsys, fails_at, wanted):
    """Round 2 review, infrastructure L3 (DR-80): `down -v` only after its own `up` succeeded; after a failed build
    or start the containers go and the volumes stay, and the words say how to remove them. No Docker: the stack
    is stood in for."""
    from demo import walkthrough

    calls = []

    class FakeStack:
        def __init__(self, env_file):
            pass

        def compose(self, *args, **kwargs):
            calls.append(list(args))
            if args and args[0] == fails_at:
                raise RuntimeError(f"made-up: {fails_at} failed")

        def controls(self):
            raise RuntimeError("made-up: controls failed")

    monkeypatch.setattr(walkthrough, "Stack", FakeStack)
    monkeypatch.setattr(walkthrough.reference, "network_lines", lambda: "PDA_STORE_SUBNET=10.240.77.16/28\n")
    with pytest.raises(RuntimeError, match="made-up"):
        walkthrough.run_stack(None, None, keep=False)
    assert calls[-1] == wanted, calls
    assert sum(c[0] == "down" for c in calls) == 1
    said = capsys.readouterr().err
    assert ("volumes kept" in said) == (wanted == ["down", "--remove-orphans"])
    calls.clear()
    with pytest.raises(RuntimeError):
        walkthrough.run_stack(None, None, keep=True)
    assert not any(c[0] == "down" for c in calls), "--keep leaves it as it is"


def test_every_runner_reads_the_same_settings_file(monkeypatch):
    """Round 2 review, infrastructure L3: the conformance runner's (and the walk-through's) environment keeps
    PDA_SETTINGS, as store/testing.py and the night runner honour it, and drops what compose would read."""
    from conformance import reference

    monkeypatch.setenv("PDA_SETTINGS", "made-up-settings.yaml")
    monkeypatch.setenv("PDA_STORE_SUBNET", "10.240.77.0/28")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "ark-demo")
    env = reference.clean_env()
    assert env.get("PDA_SETTINGS") == "made-up-settings.yaml"
    assert not any(k.upper() in ("PDA_STORE_SUBNET", "COMPOSE_PROJECT_NAME") for k in env)
    for path in (REPO / "deploy").glob("compose*.yaml"):
        assert not re.search(r"\$\{PDA_SETTINGS[:}]", path.read_text(encoding="utf-8")), path.name



def test_r10_both_scripts_make_the_pages_folder_before_compose_starts_it():
    """Round 10: on rootful Linux Docker makes a bind mount's missing source as root, so build/ and
    build/model-quality became root's and the nights could not write there. Both scripts make the folder the
    page mounts, as the user, before their `up` (and with the tests' env file when they use one)."""
    assert SH.index("pda.settings page-folder") < SH.index("compose up -d --build")
    assert '--env-file "$envfile"' in SH[SH.index("pda.settings page-folder") - 120:SH.index("compose up -d --build")]
    assert PS.index("'pda.settings', 'page-folder'") < PS.index("'up', '-d'")
    assert "$envArgs" in PS[PS.index("'page-folder'"):PS.index("'page-folder'") + 40]


# --- Windows' Microsoft Store shortcuts are no Python (a first run on Windows) ------------------------------


@pytest.mark.skipif(NO_SH, reason="no sh here")
def test_sh_skips_a_store_shortcut_and_finds_the_python_behind_it(demo_tree, tmp_path):
    """Git Bash on Windows finds "python3" as the Store's shortcut before a real Python: the demo said "Python 3.10
    or newer is needed" with Python 3.12 installed. A candidate that does not run is skipped."""
    done, calls = _sh(tmp_path, OWN, "--down", root=demo_tree, shortcuts="first")
    assert done.returncode == 0 and "Python 3.10" not in done.stderr, done.stdout + done.stderr
    assert [c for c in calls if c != "info"], calls


@pytest.mark.skipif(NO_SH, reason="no sh here")
@pytest.mark.skipif(os.name != "nt", reason="the Store's shortcuts are Windows' alone; elsewhere Python shares a "
                                         "folder with sh, and taking it off PATH takes sh too")
def test_sh_with_the_store_shortcuts_alone_says_python_was_not_found(tmp_path):
    # A tree of its own: one another test ran in holds a .venv, whose Python the script takes before PATH's.
    done, calls = _sh(tmp_path, OWN, "--down", root=_copy_tree(tmp_path / "tree"), shortcuts="only")
    assert done.returncode == 1, done.stdout + done.stderr
    assert "Python 3.10 or newer was not found" in done.stderr and "python.org" in done.stderr, done.stderr
    assert calls == ["info"], "nothing taken down"


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_skips_a_store_shortcut_and_finds_the_python_behind_it(demo_tree, tmp_path):
    done, calls = _ps(tmp_path, OWN, "-Down", root=demo_tree, shortcuts="first")
    assert done.returncode == 0 and "Python 3.10" not in done.stderr, done.stdout + done.stderr
    assert [c for c in calls if c != "info"], calls


@pytest.mark.skipif(NO_PS, reason="Windows PowerShell is not here")
def test_powershell_with_the_store_shortcuts_alone_says_python_was_not_found(tmp_path):
    done, calls = _ps(tmp_path, OWN, "-Down", root=_copy_tree(tmp_path / "tree"), shortcuts="only")
    assert done.returncode != 0, done.stdout + done.stderr
    assert "Python 3.10 or newer was not found" in done.stdout + done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing taken down"
