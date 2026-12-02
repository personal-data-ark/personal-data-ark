"""Once the live Ark runs from its release copy, nothing runs it from a development checkout, and nothing of
it points back there (round 4, infrastructure M1 and crypto-auth L1; DR-125). Without Docker: a stand-in
docker where one is asked, and a release copy made of the repository's own files in pytest's folder."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pda import release
from tests.test_demo_scripts import demo_tree  # noqa: F401 - the fixture: the demo scripts' scratch copy


REPO = Path(__file__).resolve().parent.parent.parent


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c",
                           "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, check=True,
                          text=True, capture_output=True).stdout.strip()


def _marked(folder: Path) -> Path:
    """A folder that is a release copy by the signal: a git copy of its own, marked in its own config."""
    folder.mkdir(parents=True, exist_ok=True)
    _git(folder, "init", "-q")
    _git(folder, "config", "--local", release.MARK, "true")
    return folder


@pytest.fixture
def copy_in_use(tmp_path, monkeypatch):
    """This checkout while a release copy is in use (PDA_RELEASE_DIR names it, as a user may set it)."""
    copy = _marked(tmp_path / "ark-live")
    monkeypatch.setenv(release.DIR_VARIABLE, str(copy))
    return copy


# --- the signal -----------------------------------------------------------------------------------------------

def test_the_signal_finds_the_copy_by_its_own_mark_and_never_refuses_the_copy_itself(tmp_path, monkeypatch):
    monkeypatch.delenv(release.DIR_VARIABLE, raising=False)
    checkout = tmp_path / "ark"
    checkout.mkdir()
    _git(checkout, "init", "-q")
    assert release.copy_in_use(checkout) is None and release.refusal("x", checkout) is None
    # DR-118's default place, unmarked: no copy; marked: in use
    beside = tmp_path / "ark-live"
    beside.mkdir()
    _git(beside, "init", "-q")
    assert release.copy_in_use(checkout) is None
    _git(beside, "config", "--local", release.MARK, "true")
    assert release.copy_in_use(checkout) == beside
    assert "refused" in release.refusal("store: migrate", checkout) and str(beside) in release.refusal("x", checkout)
    assert release.copy_in_use(beside) is None, "the copy itself runs the live Ark"
    # a mark in a global config marks nothing
    shutil.rmtree(beside / ".git")
    _git(beside, "init", "-q")
    glob = tmp_path / "global.gitconfig"
    glob.write_text("[pda]\n\trelease = true\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    assert release.copy_in_use(checkout) is None


def test_the_record_finds_a_copy_elsewhere_and_a_worktree_shares_it(tmp_path, monkeypatch):
    monkeypatch.delenv(release.DIR_VARIABLE, raising=False)
    checkout = tmp_path / "ark"
    checkout.mkdir()
    _git(checkout, "init", "-q", "-b", "main")
    (checkout / "f.txt").write_text("x\n", encoding="utf-8")
    _git(checkout, "add", "-A")
    _git(checkout, "commit", "-q", "-m", "one")
    tree = tmp_path / "trees" / "a-branch"
    _git(checkout, "worktree", "add", "-q", "-b", "a-branch", str(tree))
    elsewhere = _marked(tmp_path / "profile" / "my-live")
    assert release.copy_in_use(tree) is None
    release.record(checkout, elsewhere)
    assert release.copy_in_use(checkout) == elsewhere.resolve()
    assert release.copy_in_use(tree) == elsewhere.resolve(), "a worktree of the checkout is no release copy"
    assert not release.is_release(tree)
    # and without the record, the main checkout's <checkout>-live is found from a worktree too
    (release.common_dir(checkout) / release.RECORD).unlink()
    beside = _marked(tmp_path / "ark-live")
    assert release.copy_in_use(tree) == beside


def test_the_release_check_command(copy_in_use, capsys):
    assert release.main(["check", "demo"]) == 1
    assert "demo: refused" in capsys.readouterr().err
    # DR-129: a PDA_RELEASE_DIR that names no release copy refuses (it never reads as "no copy")
    os.environ[release.DIR_VARIABLE] = str(copy_in_use.parent / "nothing-here")
    assert release.main(["check", "demo"]) == 1
    assert "which is no release copy" in capsys.readouterr().err
    del os.environ[release.DIR_VARIABLE]
    assert release.main(["check", "demo"]) == 0


# --- (b) and (c): migrate, demo-only, the demo, from a checkout ------------------------------------------------

def test_the_probes_migrate_is_refused_in_a_checkout_while_a_copy_is_in_use(copy_in_use, monkeypatch, capsys):
    """wsr4 infrastructure probe_migrate_example: the checkout's `python -m store migrate` read the example
    settings and handed the live store the example's passwords through `-p ark-demo`. Refused now, before any
    docker call."""
    import store.__main__ as sm

    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    seen = []
    monkeypatch.setattr(sm.subprocess, "run", lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    assert sm.migrate(argparse.Namespace(test=False)) == 2
    assert seen == [] and "store: migrate: refused" in capsys.readouterr().err
    # the tests' project stays the checkout's
    assert sm.migrate(argparse.Namespace(test=True)) == 0 and seen and seen[0][seen[0].index("-p") + 1] == "ark-test"


def test_migrate_hands_the_store_the_example_passwords_to_refuse_and_the_own_data_mark(tmp_path, monkeypatch):
    """The store's side (store/initdb/20_roles.sh) refuses an example password on a store marked as yours;
    migrate hands it the example's list always, and the mark when the settings say your own data."""
    import store.__main__ as sm
    from pda import settings as settings_module

    seen = {}

    def fake(cmd, env=None, **kw):
        seen["cmd"], seen["env"] = cmd, env
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(sm.subprocess, "run", fake)
    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    assert sm.migrate(argparse.Namespace(test=False)) == 0
    handed = [seen["cmd"][i + 1] for i, a in enumerate(seen["cmd"]) if a == "-e"]
    assert sm.DEMO_VARIABLE in handed and sm.OWN_VARIABLE not in handed
    assert set(seen["env"][sm.DEMO_VARIABLE].split()) == settings_module.example_passwords()
    assert seen["cmd"][-1].startswith("set -eu; PDA_STORE_CHECK_ONLY=1 sh "), "the check before any schema file"
    own = tmp_path / "settings.yaml"
    own.write_text("gateway: {mode: own}\nstore:\n  password: made-up-own-store\n  roles:\n"
                   + "".join(f"    {r}: {{password: made-up-own-{r.replace('_', '-')}}}\n" for r in settings_module.ROLES),
                   encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(own))
    assert sm.migrate(argparse.Namespace(test=False)) == 0
    handed = [seen["cmd"][i + 1] for i, a in enumerate(seen["cmd"]) if a == "-e"]
    assert sm.OWN_VARIABLE in handed and seen["env"][sm.OWN_VARIABLE] == "1"
    assert all(v not in seen["cmd"] for v in settings_module.example_passwords()), "never on a command line"


def test_demo_only_is_refused_in_a_checkout_while_a_copy_is_in_use(copy_in_use, monkeypatch, capsys):
    from pda import settings as settings_module

    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    assert settings_module.main(["demo-only"]) == 1
    assert "settings: demo-only: refused" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("sh") is None, reason="no sh here")
@pytest.mark.parametrize("args", [(), ("--down",), ("--down", "--wipe")])
def test_the_demo_never_touches_pda_from_a_checkout_while_a_copy_is_in_use(copy_in_use, demo_tree, tmp_path, args):
    """scripts/demo.sh in the moved checkout recreated (or took down) the live project. Refused before any
    compose call; the tests' project (--standin) is the checkout's still. The script runs from a copy in a scratch
    folder (`demo_tree`, DR-305)."""
    from tests.test_demo_scripts import DEMO, _sh

    venv = demo_tree / ".venv"
    had = venv.exists()
    done, calls = _sh(tmp_path, DEMO, *args, root=demo_tree)
    assert done.returncode == 1 and "demo: refused" in done.stderr, done.stdout + done.stderr
    assert calls == ["info"], "nothing built, started, taken down or removed"
    assert venv.exists() == had, "asked before anything is made here, a .venv included (DR-134)"


@pytest.mark.skipif(sys.platform != "win32" or shutil.which("powershell.exe") is None, reason="Windows PowerShell is not here")
def test_the_powershell_demo_never_touches_pda_from_a_checkout_while_a_copy_is_in_use(copy_in_use, demo_tree,
                                                                                       tmp_path):
    from tests.test_demo_scripts import DEMO, _ps

    done, calls = _ps(tmp_path, DEMO, "-Down", root=demo_tree)
    said = done.stdout + done.stderr
    assert done.returncode != 0 and "demo: refused" in said, said
    assert calls == ["info"]


# --- 2: the host side ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("command", [["host"], ["register-prepare"], ["stage-seed"], ["netcheck"], ["secure-secrets"]])
def test_the_host_side_is_refused_in_a_checkout_while_a_copy_is_in_use(copy_in_use, command, capsys):
    from action_agent import __main__ as agent

    had = (REPO / "secrets").exists()
    assert agent.main(command) == 2
    assert f"{command[0]}: refused" in capsys.readouterr().out
    assert (REPO / "secrets").exists() == had, "no secrets folder made"


def test_the_host_side_is_refused_in_a_copy_without_its_secrets(tmp_path):
    from action_agent import __main__ as agent

    copy = _marked(tmp_path / "ark-live")
    for command in ("host", "netcheck", "stage-seed", "seed"):
        assert "has no secrets/ folder" in agent.where_problem(command, copy)
    assert agent.where_problem("register-prepare", copy) is None
    (copy / "secrets").mkdir()
    assert agent.where_problem("host", copy) is None


# --- round 5, crypto-auth L1: the keys themselves, never just the folder (DR-132) --------------------------------

@pytest.mark.parametrize("command", ["host", "stage-seed", "seed"])
def test_a_secrets_folder_without_the_keys_is_refused_once_a_vm_is_set_up(tmp_path, monkeypatch, command):
    """probe_secrets_dir: an empty secrets/ (made by hand, or by `push keys`) let the host side start and pin
    whatever key the page showed. Once a VM is built (its agent.key) or registered, the pinned page key, and
    for the host side the door's record of cards passed on, must be there, in a copy or a checkout."""
    from action_agent import __main__ as agent

    for folder in (_marked(tmp_path / "ark-live"), tmp_path / "plain"):
        (folder / "secrets").mkdir(parents=True)
        monkeypatch.setattr(agent, "vm_in_use", lambda: "the VM's key made-up/agent.key")
        said = agent.where_problem(command, folder)
        assert said and f"{command}: refused" in said and "secrets/page-approval.pub" in said and "--anew" in said
        assert ("door-handed.txt" in said) == (command == "host")
        (folder / "secrets" / "page-approval.pub").write_text("made-up\n", encoding="utf-8")
        if command == "host":
            assert "door-handed.txt" in agent.where_problem(command, folder)
            (folder / "secrets" / "door-handed.txt").write_text("", encoding="utf-8")
        assert agent.where_problem(command, folder) is None
        # no VM set up yet: the first start pins, as before
        (folder / "secrets" / "page-approval.pub").unlink()
        monkeypatch.setattr(agent, "vm_in_use", lambda: None)
        assert agent.where_problem(command, folder) is None


def test_whether_a_vm_is_there_is_read_from_its_key_and_its_tasks(tmp_path, monkeypatch):
    from action_agent import __main__ as agent
    from action_agent import config, tasks

    c = config.load()
    key = Path(config.agent_key_file(c))
    assert agent.vm_in_use() is None
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text("made-up\n", encoding="ascii")
    assert "agent.key" in agent.vm_in_use()
    key.unlink()
    monkeypatch.setattr(tasks.Tasks, "registered", lambda self: {"files": {}})
    assert agent.vm_in_use() == "its registered tasks"
    # settings that cannot be read: whether a VM is there cannot be told, so the keys must be there
    monkeypatch.setattr(agent, "vm_in_use", lambda: (_ for _ in ()).throw(ValueError("made-up")))
    (tmp_path / "secrets").mkdir()
    assert "cannot be told" in agent.where_problem("host", tmp_path)


def test_host_anew_is_the_one_way_past_and_is_said_loudly(tmp_path, monkeypatch, capsys):
    from action_agent import __main__ as agent

    (tmp_path / "secrets").mkdir()
    monkeypatch.setattr(agent, "vm_in_use", lambda: "the VM's key made-up/agent.key")
    assert agent.where_problem("host", tmp_path, argparse.Namespace(command="host", anew=False))
    assert agent.where_problem("host", tmp_path, argparse.Namespace(command="host", anew=True)) is None
    # main() with --anew reaches the host side, which says it first
    started = {}
    monkeypatch.setattr(agent, "_host", lambda args: started.setdefault("anew", args.anew) and 0)
    monkeypatch.setattr(release, "REPO", tmp_path)
    assert agent.main(["host", "--anew"]) == 0 and started == {"anew": True}


def test_the_host_side_writes_the_doors_record_at_its_first_start():
    """From the first start on, the record is there (empty), so a later start without it is a lost record."""
    from action_agent import __main__ as agent

    text = Path(agent.__file__).read_text(encoding="utf-8")
    start = text[text.index("def _host(args)"):text.index("def _netcheck(")]
    assert "secret_files.write(HANDED_FILE, \"\")" in start and start.index("new_token") < start.index("HANDED_FILE, \"\"")
    assert "--anew: WITHOUT THE PINNED KEY OR THE DOOR'S RECORD" in start and "file still there is kept" in start, \
        "said loudly, and truly: a key file still there is kept (round 6, crypto-auth INFO 1)"
    # round 7's L2 (DR-136): a broken or weak key file at the start counts as a key had, so deleting it during
    # the run never lets the act link pin the page's key in silence
    assert "PAGE_KEY_FILE.exists() or approval.PAGE_KEY_FILE.is_symlink()" in start


# --- 2: after an upgrade, nothing of the live Ark points at the checkout ---------------------------------------

PROBE = r'''
import json, os, re, sys
from pathlib import Path
import yaml
from pda import settings, release
from action_agent import __main__ as agent, approval, config, tasks
import web.server
copy = Path.cwd().resolve()
s = settings.load()
assert settings.main(["env", "--write"]) == 0
env = dict(line.split("=", 1) for line in (copy / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
           if "=" in line and not line.startswith("#"))
mounts = []
for path in sorted((copy / "deploy").glob("compose*.yaml")):
    text = re.sub(r"\$\{([A-Z_]+)(?::[-?][^}]*)?\}", lambda m: env.get(m.group(1), ""), path.read_text(encoding="utf-8"))
    for service in (yaml.safe_load(text.replace("!override", "")) or {}).get("services", {}).values():
        for v in service.get("volumes", []) or []:
            source = v.get("source") if isinstance(v, dict) else (v.split(":")[0] if v.startswith(".") else None)
            if source:
                mounts.append(str((copy / "deploy" / source).resolve()))
        for f in (service.get("env_file") or []):
            mounts.append(str((copy / "deploy" / (f if isinstance(f, str) else f["path"])).resolve()))
out = copy.parent / "out"
out.mkdir()
_, prepared, lines = tasks.prepare_registration(config.load(), out / "registration.json", run=lambda *a, **k: None,
    elevated=lambda: False, account=lambda: ("someone", "S-1-5-21-1-2-3-1001"), which=lambda name: None)
print(json.dumps({
    "host_code": agent.__file__, "token": str(agent.TOKEN_FILE), "handed": str(agent.HANDED_FILE),
    "page_key": str(approval.PAGE_KEY_FILE), "settings_read": str(s.path_read), "settings_file": str(settings.USER_FILE),
    "env_file": str(settings.ENV_FILE), "page_dist": str(web.server.DIST), "vm_scripts": str(tasks.VM),
    "registration": json.dumps(prepared), "registration_lines": lines, "mounts": mounts,
    "image_tag": env.get("PDA_IMAGE_TAG"), "settings_for_services": env.get("PDA_SETTINGS_FILE"),
    "release": release.is_release(copy), "refusal": release.refusal("host", copy),
}))
'''


def test_after_a_move_nothing_of_the_live_ark_points_at_the_checkout(tmp_path, monkeypatch):
    """A release copy made of this repository's files (as a tag would hold them), its own settings.yaml in
    it, run with its own code and the checkout's Python (PYTHONPATH left out): the compose bind mounts and
    env files, the host side's code, secrets and settings, the scheduled tasks' registration as
    register-prepare writes it (generated, never registered) and the page's build all name the copy."""
    copy = _marked(tmp_path / "ark-live")
    skip = shutil.ignore_patterns("node_modules", "dist", "__pycache__", "tests", ".pytest_cache", "build")
    for name in ("pda", "action_agent", "deploy", "store", "web", "gateway", "sources", "push", "connector",
                 "assistant", "demo"):
        shutil.copytree(REPO / name, copy / name, ignore=skip)
    for name in ("settings.example.yaml", "names.example.yaml"):
        shutil.copy2(REPO / name, copy / name)
    for name in (".env", "services.local.yaml"):
        (copy / "deploy" / name).unlink(missing_ok=True)
    from pda import settings as settings_module

    (copy / "settings.yaml").write_text(
        "compose: {project: ark}\ngateway: {mode: own}\nstore:\n  password: made-up-own-store\n  roles:\n"
        + "".join(f"    {r}: {{password: made-up-own-{r.replace('_', '-')}}}\n" for r in settings_module.ROLES),
        encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PDA_SETTINGS", release.DIR_VARIABLE)}
    done = subprocess.run([sys.executable, "-c", PROBE], cwd=copy, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    found = json.loads(done.stdout.strip().splitlines()[-1])
    checkout = str(REPO.resolve())
    inside = str(copy.resolve())
    assert found["release"] and found["refusal"] is None and found["image_tag"] == "ark-live"
    for key in ("host_code", "token", "handed", "page_key", "settings_file", "env_file", "page_dist", "vm_scripts"):
        assert str(Path(found[key]).resolve()).startswith(inside), (key, found[key])
    assert found["settings_read"] == "settings.yaml", "the copy's own settings, read from beside its code"
    assert found["settings_for_services"] == "./services.local.yaml"
    assert found["mounts"] and all(m.startswith(inside) or not m.startswith(checkout) for m in found["mounts"])
    assert not [m for m in found["mounts"] if m.startswith(checkout)], "a bind mount names the checkout"
    code_mounts = [m for m in found["mounts"] if Path(m).name in ("gateway", "sources", "web", "pda", "store")]
    assert code_mounts and all(m.startswith(inside) for m in code_mounts)
    assert checkout not in found["registration"] and checkout.replace("\\", "\\\\") not in found["registration"]
    assert not any(checkout in line for line in found["registration_lines"])
