"""Release detection fails closed (round 5, infrastructure M1; DR-129): "can't tell" means refuse, never "not a
release". One test per case of the reviewer's table (probe_release_failclosed.py), each run against
copy_in_use and through the real callers with docker faked: `python -m store migrate`, the host side,
`python -m pda.settings demo-only`, and `python -m pda.release check` (in process, and as its own process for
the cases a child process can carry). Then the copy's own side: its image tag and the host side's check never
fall back to a checkout's answer. Made-up folders in pytest's own; no Docker, no real copy."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pda import release

REPO = Path(__file__).resolve().parent.parent.parent
ENV_DROP = ("PYTHONPATH", "PDA_SETTINGS", release.DIR_VARIABLE)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c",
                           "commit.gpgsign=false", "-c", "core.hooksPath=", "-c", "init.defaultBranch=main", *args],
                          cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()


def _git_takes_another_owner(tmp_path: Path) -> bool:
    """Whether git here honours its stand-in for another owner (GIT_TEST_ASSUME_DIFFERENT_OWNER): not where its
    system or global config trusts every folder (`safe.directory = *`, as some CI images set), which the check
    rightly leaves as the user's own choice."""
    probe = tmp_path / "owner-probe"
    probe.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=probe, check=True, capture_output=True)
    env = {**release.git_env(), "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}
    done = subprocess.run(["git", "rev-parse", "--git-dir"], cwd=probe, env=env, capture_output=True, text=True)
    return done.returncode != 0 and "dubious ownership" in done.stderr


OTHER_OWNER = "git here trusts every folder (safe.directory), so its stand-in for another owner does nothing"


@pytest.fixture
def world(tmp_path):
    """A development checkout with a commit (and the check's own module, so `python -m pda.release` in it asks
    about it), and its release copy beside it: a clone marked in its own config."""
    co = tmp_path / "ark"
    co.mkdir()
    _git(co, "init", "-q")
    (co / "f.txt").write_text("x\n", encoding="utf-8")
    _git(co, "add", "-A")
    _git(co, "commit", "-q", "-m", "one")
    (co / "pda").mkdir()
    for name in ("__init__.py", "release.py"):
        shutil.copy2(REPO / "pda" / name, co / "pda" / name)
    live = tmp_path / "ark-live"
    _git(tmp_path, "clone", "-q", str(co), str(live))
    _git(live, "config", "--local", release.MARK, "true")
    assert release.copy_in_use(co) == live, "the baseline finds the copy"
    return co, live


def _child_check(co: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
    if os.environ.get(release.DIR_VARIABLE):
        env[release.DIR_VARIABLE] = os.environ[release.DIR_VARIABLE]
    return subprocess.run([sys.executable, "-m", "pda.release", "check", "demo"], cwd=co, env=env, text=True,
                          capture_output=True, timeout=120)


def _refused_everywhere(co: Path, monkeypatch, capsys, child: bool = True) -> str:
    """Every real caller refuses `co`: nothing reaches docker, the host side never starts."""
    import store.__main__ as sm
    from action_agent import __main__ as agent
    from pda import settings as settings_module

    if child:
        done = _child_check(co)
        assert done.returncode == 1 and "demo: refused" in done.stderr, done.stdout + done.stderr
    try:
        found = release.copy_in_use(co)
    except release.Unknown:
        found = "unknown"
    assert found is not None, "copy_in_use: a copy in use, or cannot be told"
    said = release.refusal("x", co)
    assert said and said.startswith("x: refused")
    monkeypatch.setattr(release, "REPO", co)
    release.image_tag.cache_clear()
    calls = []
    monkeypatch.setattr(sm.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    assert sm.migrate(argparse.Namespace(test=False)) == 2 and calls == [], "store migrate: no docker call"
    monkeypatch.setattr(agent, "_host", lambda args: pytest.fail("the host side started"))
    assert agent.main(["host"]) == 2
    assert settings_module.main(["demo-only"]) == 1
    assert release.main(["check", "demo"]) == 1
    out = capsys.readouterr()
    assert "store: migrate: refused" in out.err and "host: refused" in out.out
    assert "settings: demo-only: refused" in out.err and "demo: refused" in out.err
    return said


# --- 1. git cannot read a folder --------------------------------------------------------------------------------

def test_1a_dubious_ownership_of_every_repository(world, monkeypatch, capsys, tmp_path):
    if not _git_takes_another_owner(tmp_path):
        pytest.skip(OTHER_OWNER)
    co, live = world
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")       # git's own stand-in for another owner
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "detected dubious ownership" in said and "safe.directory" in said, "git's own error, and how to fix it"


def test_1b_dubious_ownership_of_the_copy_alone(world, monkeypatch, capsys, tmp_path):
    co, live = world
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(f"[safe]\n\tdirectory = {co.as_posix()}\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    assert release.is_release(co) is False, "the checkout itself reads"
    assert release.is_release(live) is True, "the copy read from its config file: git could not"
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert f"release copy {live}" in said


def test_1c_git_missing_from_path(world, monkeypatch, capsys, tmp_path):
    co, live = world
    empty = tmp_path / "no-git"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "git could not run" in said


def test_1d_a_corrupt_git_config_in_the_copy(world, monkeypatch, capsys):
    co, live = world
    config = live / ".git" / "config"
    config.write_text(config.read_text(encoding="utf-8") + "\n[broken\n", encoding="utf-8")
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "cannot be told" in said and "nor can its git config be read" in said


def test_1e_a_corrupt_head_in_the_copy(world, monkeypatch, capsys):
    co, live = world
    (live / ".git" / "HEAD").write_text("garbage\n", encoding="utf-8")
    assert release.is_release(live) is True, "its config still says so"
    _refused_everywhere(co, monkeypatch, capsys)


def test_1f_git_times_out(world, monkeypatch, capsys):
    co, live = world
    real = release._subprocess_run

    def slow(cmd, **kw):
        if "config" in cmd:
            raise subprocess.TimeoutExpired(cmd, release.GIT_TIMEOUT_S)
        return real(cmd, **kw)

    monkeypatch.setattr(release, "_subprocess_run", slow)
    said = _refused_everywhere(co, monkeypatch, capsys, child=False)   # a child process has its own git
    assert "took longer than" in said
    # and a copy whose config cannot be read either: unknown, refused
    (live / ".git" / "config").write_bytes(b"\xff\xfe not utf-8")
    with pytest.raises(release.Unknown, match="nor can its git config be read"):
        release.is_release(live)


# --- 2. the record ----------------------------------------------------------------------------------------------

def _moved(co: Path, live: Path) -> Path:
    """The copy at a folder of its own (--release), recorded by the checkout; nothing at <checkout>-live."""
    elsewhere = live.parent / "elsewhere" / "pda-live"
    elsewhere.parent.mkdir()
    shutil.move(str(live), str(elsewhere))
    release.record(co, elsewhere)
    assert release.copy_in_use(co) == elsewhere.resolve()
    return elsewhere


def test_2a_a_record_that_cannot_be_read(world, monkeypatch, capsys):
    co, live = world
    _moved(co, live)
    record = release.common_dir(co) / release.RECORD
    record.unlink()
    record.mkdir()                                     # there, and no file to read
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "record of the release copy" in said and "cannot be read" in said


def test_2b_a_record_that_is_not_utf8(world, monkeypatch, capsys):
    co, live = world
    elsewhere = _moved(co, live)
    (release.common_dir(co) / release.RECORD).write_bytes(b"\xff\xfe" + str(elsewhere).encode() + b"\n")
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "is not UTF-8" in said


# --- 3. PDA_RELEASE_DIR -----------------------------------------------------------------------------------------

def test_3a_a_release_dir_that_names_no_copy(world, monkeypatch, capsys):
    """DR-129's choice: PDA_RELEASE_DIR naming no release copy refuses (a typo is never "no copy")."""
    co, live = world
    monkeypatch.setenv(release.DIR_VARIABLE, str(live.parent / "Ark-liev"))
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "names" in said and "no release copy" in said


def test_3b_a_release_dir_that_names_the_checkout(world, monkeypatch, capsys):
    co, live = world
    monkeypatch.setenv(release.DIR_VARIABLE, str(co))
    said = _refused_everywhere(co, monkeypatch, capsys)
    assert "it is this folder" in said


# --- 4. a worktree of the copy ----------------------------------------------------------------------------------

def test_4_a_worktree_of_the_copy_is_a_copy(world, monkeypatch, capsys):
    co, live = world
    tree = live.parent / "live-tree"
    _git(live, "worktree", "add", "-q", "--detach", str(tree))
    assert release.is_release(tree) is True and release.copy_in_use(tree) is None
    release.image_tag.cache_clear()
    assert release.image_tag(tree) == "pda-live"
    # recorded by the checkout, with nothing at <checkout>-live: the checkout is refused
    shutil.move(str(live), str(live.parent / "moved-live"))
    _git(live.parent / "moved-live", "worktree", "repair", str(tree))
    release.record(co, tree)
    _refused_everywhere(co, monkeypatch, capsys)


# --- 5. what an outer git hands down ----------------------------------------------------------------------------

def test_5_an_inherited_git_dir_never_makes_the_copy_read_as_the_checkout(world, monkeypatch, capsys):
    co, live = world
    monkeypatch.setenv("GIT_DIR", str((co / ".git").resolve()))      # as git hands a hook in a worktree
    monkeypatch.setenv("GIT_WORK_TREE", str(co.resolve()))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "*")
    assert release.is_release(live) is True and release.is_release(co) is False
    _refused_everywhere(co, monkeypatch, capsys)


def test_a_folder_inside_another_repository_never_reads_its_parents_config(world, tmp_path):
    """A copy whose .git is broken, inside a folder that is itself a repository: git never looks above it."""
    co, live = world
    outer = tmp_path / "outer"
    outer.mkdir()
    _git(outer, "init", "-q")
    inner = outer / "inner"
    inner.mkdir()
    (inner / ".git").mkdir()                            # a .git git cannot use
    with pytest.raises(release.Unknown):
        release.is_release(inner)


# --- the copy's own side ----------------------------------------------------------------------------------------

def test_the_copys_own_side_reads_its_config_when_git_cannot(world, monkeypatch):
    """probe_copy_side: under dubious ownership or without git, the copy read as no copy, so its image tag was
    the checkout's and the host side's check was skipped. Now: its config file says so."""
    from action_agent import __main__ as agent

    co, live = world
    for name, value in (("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1"), ("PATH", str(live / "no-git-here"))):
        with monkeypatch.context() as m:
            m.setenv(name, value)
            release.image_tag.cache_clear()
            assert release.is_release(live) is True and release.copy_in_use(live) is None
            assert release.image_tag(live) == "pda-live"
            assert "has no secrets/ folder" in agent.where_problem("host", live)


def test_the_copys_own_side_refuses_when_it_cannot_be_told(world, monkeypatch, capsys):
    """A copy whose git git cannot read and whose config cannot be read either: its tag, `env`, and the host side
    refuse; never the checkout's values."""
    from action_agent import __main__ as agent
    from pda import settings as settings_module

    co, live = world
    (live / ".git" / "config").write_text("[broken\n", encoding="utf-8")
    release.image_tag.cache_clear()
    with pytest.raises(release.Unknown):
        release.image_tag(live)
    assert "cannot be told" in agent.where_problem("host", live)
    monkeypatch.setattr(settings_module, "REPO", live)
    monkeypatch.setattr(release, "REPO", live)
    release.image_tag.cache_clear()
    monkeypatch.delenv("PDA_SETTINGS", raising=False)
    assert settings_module.main(["env"]) == 2
    assert "cannot be told" in capsys.readouterr().err


def test_the_config_files_own_reading():
    mark = release.config_mark
    assert mark("[core]\n\tbare = false\n[pda]\n\trelease = true\n") is True
    assert mark('[pda]\n\trelease = "true" ; a comment\n') is True
    assert mark("[pda] release = true\n") is True
    assert mark("[pda]\n\trelease = false\n") is False
    assert mark('[pda "x"]\n\trelease = true\n') is False, "a subsection is another section"
    assert mark("[core]\n\tbare = false\n") is False
    assert mark("[broken\n") is None and mark("[pda]\n\trelease = \"true\n") is None
    assert mark("release = true\n") is None, "a key before any section"
