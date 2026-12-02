"""The live stack's pinned copy (DR-118, DR-125, DR-126), without Docker and without the Ark's own repository: a
temporary origin with tagged and untagged commits in pytest's folder, a stand-in docker command that runs
nothing and writes what it was asked, and a stand-in `store` package in the made-up repository whose
`migrate` writes where it ran. Nothing here reaches a real project, store or remote."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pda import release, upgrade

FAKE_DOCKER = '''import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["docker", *args, "tag=" + os.environ.get("PDA_IMAGE_TAG", "")]) + "\\n")
if os.environ.get("FAKE_SEEN"):          # what the copy and the folder built from held at each call
    def held(*path):
        try:
            return open(os.path.join(*path)).read().strip()
        except OSError:
            return None
    copy = os.environ["FAKE_COPY"]
    with open(os.environ["FAKE_SEEN"], "a", encoding="utf-8") as out:
        out.write(json.dumps({"args": args, "here": held("..", "VERSION"), "copy": held(copy, "VERSION"),
                              "page": held(copy, "web", "app", "dist", "index.html")}) + "\\n")
if args[:2] == ["compose", "ls"] and not os.environ.get("FAKE_CONFIG_FILES"):
    print("[]")
elif args[:2] == ["compose", "ls"]:
    print(json.dumps([{"Name": "ark", "Status": "running(9)",
                       "ConfigFiles": os.environ["FAKE_CONFIG_FILES"]}]))
elif "up" in args:
    time.sleep(float(os.environ.get("FAKE_UP_SLEEP", "0")))
    calls = os.environ.get("FAKE_UP_FAIL", "")
    if calls:
        left = int(calls)
        sys.exit(1 if left else 0)
elif "config" in args and "--images" in args:
    tag = os.environ.get("PDA_IMAGE_TAG", "")
    print(f"ark-gateway:{tag}\\nark-page:{tag}\\npostgres:17-alpine")
elif "build" in args and os.environ.get("FAKE_BUILD_FAIL") == "1":
    sys.exit(1)
'''
FAKE_STORE = '''import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["migrate", os.getcwd(), open("VERSION").read().strip()]) + "\\n")
code = int(os.environ.get("FAKE_MIGRATE_FAIL", "0"))
if code == 0:
    print("data store: schemas applied to store")
    print("settings: the calendar's window: gold holds the calendar from 400 days before the reference date to 400 "
          "days after it (sources.calendar_days_back / _ahead)")
sys.exit(code)
'''
# Writes what it was asked; `run build -- --outDir DIR` makes DIR/index.html with the tag's VERSION in it.
FAKE_NPM = '''import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["npm", os.getcwd(), *sys.argv[1:]]) + chr(10))
if os.environ.get("FAKE_NPM_FAIL") == "1":
    sys.exit(1)
if "--outDir" in sys.argv:
    where = sys.argv[sys.argv.index("--outDir") + 1]
    os.makedirs(where, exist_ok=True)
    version = open(os.path.join("..", "..", "VERSION")).read().strip()
    open(os.path.join(where, "index.html"), "w").write(version)
'''
CHANGELOG = "# Changelog\n\n{sections}"
UP_TAIL = ["up", "-d", "--force-recreate", "--wait", "--wait-timeout", "600"]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c",
                           "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                           *args], cwd=cwd, check=True, text=True, capture_output=True).stdout.strip()


def _commit(work: Path, version: str, sections: list[str], tag: str | None) -> None:
    (work / "VERSION").write_text(version + "\n", encoding="utf-8")
    (work / "CHANGELOG.md").write_text(CHANGELOG.format(sections="\n".join(sections)), encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", f"version {version}")
    if tag:
        _git(work, "tag", "-a", tag, "-m", tag)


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
def world(tmp_path, monkeypatch):
    """An origin with v0.1.0, v0.2.0 and an untagged commit on main; a development checkout cloned from
    it; the stand-in docker; a log of every docker command and every migrate."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    _git(work, "checkout", "-q", "-b", "main")
    (work / "store").mkdir()
    (work / "store" / "__init__.py").write_text("", encoding="utf-8")
    (work / "store" / "__main__.py").write_text(FAKE_STORE, encoding="utf-8")
    (work / "deploy").mkdir()
    for name in ("compose.yaml", "compose.push.yaml"):
        (work / "deploy" / name).write_text("services: {}\n", encoding="utf-8")
    # As the repository's own .gitignore: the private files, the page's builds, and what running the
    # copy's Python leaves behind (on Linux).
    (work / ".gitignore").write_text("settings.yaml\n.env\nsecrets/\n__pycache__/\nbuild/\ndist/\n", encoding="utf-8")
    one = "## [0.1.0]\n\n- the first release\n"
    two = "## [0.2.0]\n\n- a second release: run `python -m store migrate`\n"
    _commit(work, "0.1.0", [one], "v0.1.0")
    _commit(work, "0.2.0", [two, one], "v0.2.0")
    _commit(work, "0.3.0-dev", ["## [Unreleased]\n\n- not released\n", two, one], None)
    _git(work, "push", "-q", "origin", "main", "--tags")
    fake = tmp_path / "fake_docker.py"
    fake.write_text(FAKE_DOCKER, encoding="utf-8")
    log = tmp_path / "log.jsonl"
    old_checkout = tmp_path / "old-checkout" / "deploy"
    monkeypatch.setenv("PDA_UPGRADE_TEST", "1")
    monkeypatch.setenv("PDA_UPGRADE_DOCKER", f"{Path(sys.executable).as_posix()} {fake.as_posix()}")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{old_checkout / 'compose.yaml'},{old_checkout / 'compose.push.yaml'}")
    for name in ("FAKE_MIGRATE_FAIL", "FAKE_UP_FAIL", "FAKE_BUILD_FAIL", "FAKE_UP_SLEEP", "PDA_RELEASE_DIR",
                 "PDA_IMAGE_TAG"):
        monkeypatch.delenv(name, raising=False)

    class World:
        pass

    w = World()
    w.origin, w.work, w.release, w.log, w.said = origin, work, tmp_path / "work-live", log, []
    w.entries = lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    w.run = lambda tag, **kw: upgrade.upgrade(tag, w.release, repo=work, say=w.said.append, **kw)

    def settle(where: Path | None = None) -> None:
        """The live stack's private files moved into the copy (deploy/README.md step 3)."""
        where = where or w.release
        (where / "settings.yaml").write_text("gateway: {mode: own}\n", encoding="utf-8")
        (where / "deploy").mkdir(exist_ok=True)
        (where / "deploy" / ".env").write_text("PDA_STORE_PASSWORD=made-up-own-one\n", encoding="utf-8")

    def first(tag: str = "v0.1.0", **kw) -> int:
        """The first move: --prepare, the private files in, then the command."""
        w.run(tag, prepare=True)
        settle()
        return w.run(tag, **kw)

    w.settle, w.first = settle, first
    return w


def _head(release_copy: Path) -> str:
    return _git(release_copy, "describe", "--tags", "--exact-match", "HEAD")


def git_tracked(release_copy: Path) -> str:
    return _git(release_copy, "ls-files")


# --- round 5: build first, then switch and restart in one step (attacker L3, DR-131) ----------------------------

def test_the_build_runs_beside_the_running_stack_and_the_switch_comes_after_it(world, monkeypatch, tmp_path):
    """The images are built from a worktree of the copy at the new tag while the copy itself (whose code the
    running services bind-mount) stays at the old one; the copy switches only after the build, then migrate,
    the re-tag and `up --wait` follow at once."""
    world.first("v0.1.0")
    seen = tmp_path / "seen.jsonl"
    monkeypatch.setenv("FAKE_SEEN", str(seen))
    monkeypatch.setenv("FAKE_COPY", str(world.release))
    before = len(world.entries())
    assert world.run("v0.2.0") == 0
    calls = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
    build = next(c for c in calls if c["args"][-1] == "build")
    assert build["here"] == "0.2.0" and build["copy"] == "0.1.0", "built from the tag while the copy stays at the old"
    tags = [c for c in calls if c["args"][0] == "tag"]
    up = next(c for c in calls if "up" in c["args"])
    assert tags and all(c["copy"] == "0.2.0" for c in tags) and up["copy"] == "0.2.0"
    steps = _steps(world.entries()[before:])
    assert steps.index("build") < steps.index("migrate") < steps.index("tag") < steps.index("600")
    said = "\n".join(world.said)
    assert said.index("step 3: built the images") < said.index("step 4: switched the copy to v0.2.0")


def test_a_failed_build_leaves_the_copy_its_page_and_the_stack_untouched(world, monkeypatch, tmp_path):
    world.first("v0.1.0")
    seen = tmp_path / "seen.jsonl"
    monkeypatch.setenv("FAKE_SEEN", str(seen))
    monkeypatch.setenv("FAKE_COPY", str(world.release))
    monkeypatch.setenv("FAKE_BUILD_FAIL", "1")
    before = len(world.entries())
    with pytest.raises(upgrade.Refused, match="nothing changed: the copy stays at v0.1.0"):
        world.run("v0.2.0")
    calls = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
    assert all(c["copy"] == "0.1.0" for c in calls) and _head(world.release) == "v0.1.0"
    assert _steps(world.entries()[before:]) == ["json", "build"], "no tag, migrate or up"
    assert not (world.release / upgrade.STAGE).exists()
    assert len(_git(world.release, "worktree", "list").splitlines()) == 1


def test_an_elevated_run_is_refused_before_anything(world, monkeypatch):
    """Round 5, infrastructure M1: a copy made from an elevated window belongs to the administrators, and git
    then refuses an ordinary window's reads of it (dubious ownership)."""
    monkeypatch.setattr(upgrade, "elevated", lambda: True)
    with pytest.raises(upgrade.Refused, match="never elevated"):
        world.run("v0.1.0", prepare=True)
    assert not world.release.exists() and world.entries() == []


def test_a_copy_git_cannot_read_is_refused_with_gits_own_error(world, monkeypatch, tmp_path):
    """Round 5, infrastructure LOW 1: dubious ownership said as git says it, with how to fix it, never "not
    made by this command"."""
    if not _git_takes_another_owner(tmp_path):
        pytest.skip(OTHER_OWNER)
    world.first("v0.1.0")
    before = len(world.entries())
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    with pytest.raises(upgrade.Refused) as caught:
        world.run("v0.2.0")
    said = str(caught.value)
    assert "git cannot read the release copy" in said and "detected dubious ownership" in said and "safe.directory" in said
    assert "not made by this command" not in said and len(world.entries()) == before
    monkeypatch.delenv("GIT_TEST_ASSUME_DIFFERENT_OWNER")
    assert _head(world.release) == "v0.1.0"


def test_prepare_never_moves_a_copy_already_checked_out(world):
    world.first("v0.1.0")
    with pytest.raises(upgrade.Refused, match="--prepare is the first move alone"):
        world.run("v0.2.0", prepare=True)
    assert _head(world.release) == "v0.1.0"
    assert world.run("v0.1.0", prepare=True) == 0, "the same tag again changes nothing"


def test_an_inherited_git_dir_and_the_copys_hooks_are_never_used(world, monkeypatch):
    """A hook's absolute GIT_DIR (or a GIT_CONFIG_*) handed down never makes `git -C <copy>` read the checkout;
    the copy's own .git/hooks never run (round 5, crypto-auth INFO 2)."""
    world.first("v0.1.0")
    hook = world.release / ".git" / "hooks" / "post-checkout"
    marker = world.release.parent / "hook-ran"
    hook.write_text(f"#!/bin/sh\necho ran > '{marker.as_posix()}'\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    monkeypatch.setenv("GIT_DIR", str((world.work / ".git").resolve()))
    monkeypatch.setenv("GIT_WORK_TREE", str(world.work.resolve()))
    assert world.run("v0.2.0") == 0
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_WORK_TREE")
    assert _head(world.release) == "v0.2.0" and not marker.exists()
    assert _git(world.work, "rev-parse", "--abbrev-ref", "HEAD") == "main", "the checkout untouched"


def _kinds(entries: list) -> list[str]:
    return [e[0] if e[0] != "docker" else " ".join(a for a in e[1:3]) + (" " + e[-2] if e[1] == "compose" and e[2] == "-p" else "")
            for e in entries]


def _steps(entries: list) -> list[str]:
    """Each command by its kind: migrate, npm, a docker tag, or a compose call by its next-to-last word."""
    return [e[0] if e[0] != "docker" else ("tag" if e[1] == "tag" else e[-2]) for e in entries]


def test_the_first_upgrade_makes_the_copy_at_the_tag_and_runs_the_steps_in_order(world):
    assert world.first("v0.1.0") == 0
    assert _head(world.release) == "v0.1.0" and upgrade.is_release(world.release)
    assert (world.release / "VERSION").read_text().strip() == "0.1.0"
    entries = world.entries()
    assert _steps(entries) == ["json", "build", "--images", "migrate", "tag", "tag", "600"], entries
    build, images, migrate, tags, up = entries[1], entries[2], entries[3], entries[4:6], entries[6]
    assert Path(migrate[1]) == world.release and migrate[2] == "0.1.0", "migrate ran the copy's own code"
    assert up[-7:-1] == UP_TAIL and build[3] == "ark", "the images before migrate; up recreates and waits"
    assert build[-1] == images[-1] == "tag=ark-next" and up[-1] == "tag=ark-live", \
        "built under a tag of their own, beside what the live project runs"
    assert [t[2:4] for t in tags] == [["ark-gateway:ark-next", "ark-gateway:ark-live"],
                                      ["ark-page:ark-next", "ark-page:ark-live"]], "only the Ark's own images re-tagged"
    stage = world.release / upgrade.STAGE
    files = [Path(build[i + 1]) for i, a in enumerate(build) if a == "-f"]
    assert files == [stage / "deploy" / "compose.yaml", stage / "deploy" / "compose.push.yaml"], \
        "the images built from a worktree of the copy at the tag, never the copy's own tree"
    assert Path(build[build.index("--env-file") + 1]) == world.release / "deploy" / ".env"
    files = [Path(up[i + 1]) for i, a in enumerate(up) if a == "-f"]
    assert files == [world.release / "deploy" / "compose.yaml", world.release / "deploy" / "compose.push.yaml"], \
        "the live project's own files, from the release copy: its bind mounts read the copy alone"
    assert not stage.exists() and len(_git(world.release, "worktree", "list").splitlines()) == 1, "the stage is gone"
    said = "\n".join(world.said)
    order = [said.rindex(f"step {n}:") for n in range(1, 8)]
    assert order == sorted(order)
    # the first move goes to the tag --prepare checked out: nothing new since it
    assert "what changed since v0.1.0" in said and "second release" not in said and "recreated and healthy" in said


def test_an_upgrade_prints_the_changelog_between_the_tags(world):
    world.first("v0.1.0")
    world.said.clear()
    assert world.run("v0.2.0") == 0 and _head(world.release) == "v0.2.0"
    said = "\n".join(world.said)
    assert "what changed since v0.1.0" in said and "a second release" in said
    assert "the first release" not in said and "not released" not in said


@pytest.mark.parametrize("name", ["main", "HEAD", "0" * 40, "v9.9.9"])
def test_a_name_that_is_no_tag_is_refused_and_nothing_runs(world, name):
    world.first("v0.1.0")
    before = len(world.entries())
    if name == "0" * 40:
        name = _git(world.work, "rev-parse", "main")      # the untagged commit on main
    with pytest.raises(upgrade.Refused, match="no tag"):
        world.run(name)
    assert len(world.entries()) == before and _head(world.release) == "v0.1.0"


def test_a_copy_with_changes_of_its_own_is_refused(world):
    world.first("v0.1.0")
    before = len(world.entries())
    (world.release / "VERSION").write_text("edited\n", encoding="utf-8")
    with pytest.raises(upgrade.Refused, match="changes of its own"):
        world.run("v0.2.0")
    (world.release / "VERSION").write_text("0.1.0\n", encoding="utf-8")
    (world.release / "stray.py").write_text("", encoding="utf-8")
    with pytest.raises(upgrade.Refused, match="changes of its own"):
        world.run("v0.2.0")
    assert len(world.entries()) == before and _head(world.release) == "v0.1.0"
    # the live stack's private files are gitignored: never a change
    (world.release / "stray.py").unlink()
    assert world.run("v0.2.0") == 0 and (world.release / "settings.yaml").exists()


def test_a_copy_without_the_live_stacks_settings_is_refused_and_nothing_runs(world, tmp_path):
    """Round 4, infrastructure M1: a copy without settings.yaml and deploy/.env would migrate the live
    store to the example's demo passwords and recreate it on the made-up life. Refused before anything,
    a new folder (--release) too; --prepare alone runs without them."""
    with pytest.raises(upgrade.Refused, match="a new release copy has no settings.yaml and no deploy/.env"):
        world.run("v0.1.0")
    assert not world.release.exists() and world.entries() == []
    assert world.run("v0.1.0", prepare=True) == 0
    for missing in ("settings.yaml", "deploy/.env"):
        world.settle()
        (world.release / missing).unlink()
        with pytest.raises(upgrade.Refused, match=f"has no {missing}.*--prepare"):
            world.run("v0.1.0")
    assert world.entries() == [] and _head(world.release) == "v0.1.0"
    elsewhere = tmp_path / "another-live"
    with pytest.raises(upgrade.Refused, match="a new release copy has no"):
        upgrade.upgrade("v0.1.0", elsewhere, repo=world.work, say=world.said.append)
    assert not elsewhere.exists()


def test_a_failed_migrate_restarts_nothing_and_puts_the_copy_back(world, monkeypatch):
    world.first("v0.1.0")
    monkeypatch.setenv("FAKE_MIGRATE_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="migrate failed.*the copy is back at v0.1.0.*nothing restarted"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"
    last = world.entries()[-1]
    assert last[0] == "migrate" and last[2] == "0.2.0", "no up after a failed migrate"


def test_a_failed_image_build_leaves_the_store_and_the_stack_alone(world, monkeypatch):
    """The images are built before migrate (DR-126): a failed build changes neither the store nor the
    running stack."""
    world.first("v0.1.0")
    before = len(world.entries())
    monkeypatch.setenv("FAKE_BUILD_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="failed.*nothing changed: the copy stays at v0.1.0, its page, the store "
                                              "and the running stack as they were"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"
    assert _steps(world.entries()[before:]) == ["json", "build"], "no switch, migrate, re-tag or start"
    assert not (world.release / upgrade.STAGE).exists()


def test_a_failed_start_brings_the_old_stack_back_up(world, monkeypatch):
    """`up --wait` fails (a crash-looping service): the copy goes back to the old tag and the old stack
    is built and started again from it; the message says so."""
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'},{deploy / 'compose.push.yaml'}")
    before = len(world.entries())
    monkeypatch.setenv("FAKE_UP_FAIL", "1")
    with pytest.raises(upgrade.Refused) as caught:
        world.run("v0.2.0")
    assert "failed" in str(caught.value) and "the copy is back at v0.1.0" in str(caught.value)
    assert "the old stack (v0.1.0) did NOT come back up" not in str(caught.value)
    assert _head(world.release) == "v0.1.0"
    steps = _steps(world.entries()[before:])
    assert steps == ["json", "build", "--images", "migrate", "tag", "tag", "600", "build", "600"], steps
    monkeypatch.setenv("FAKE_UP_FAIL", "")
    assert world.run("v0.2.0") == 0 and _head(world.release) == "v0.2.0"


def test_a_failed_start_says_the_old_stack_came_back(world, monkeypatch, tmp_path):
    """The stand-in fails the first `up` alone: the rollback's `up` succeeds and is said."""
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'}")
    counter = tmp_path / "ups"
    fake = tmp_path / "fake_docker_once.py"
    fake.write_text(FAKE_DOCKER.replace(
        'calls = os.environ.get("FAKE_UP_FAIL", "")',
        f'calls = "1" if not os.path.exists({str(counter)!r}) else ""\n    open({str(counter)!r}, "a").close()'),
        encoding="utf-8")
    monkeypatch.setenv("PDA_UPGRADE_DOCKER", f"{Path(sys.executable).as_posix()} {fake.as_posix()}")
    with pytest.raises(upgrade.Refused, match="the copy is back at v0.1.0; the old stack \\(v0.1.0\\) is back up"):
        world.run("v0.2.0")


def test_a_failed_first_start_never_restarts_the_checkout(world, monkeypatch):
    """The first move: the live project ran from the development checkout. A failed start leaves it be
    (its private files are in the copy now) and says so."""
    world.run("v0.1.0", prepare=True)
    world.settle()
    monkeypatch.setenv("FAKE_UP_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="old-checkout.*not started from there again"):
        world.run("v0.1.0")
    assert sum(1 for e in world.entries() if e[0] == "docker" and "up" in e) == 1


def test_a_time_out_goes_through_the_rollback_never_a_traceback(world, monkeypatch):
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'}")
    monkeypatch.setattr(upgrade, "WAIT_S", -298)              # `up` given two seconds
    monkeypatch.setenv("FAKE_UP_SLEEP", "8")
    with pytest.raises(upgrade.Refused, match="took longer than 2 s.*the copy is back at v0.1.0"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"


def test_a_copy_never_checked_out_says_nothing_was_there_before(world, monkeypatch):
    with pytest.raises(upgrade.Refused, match="no tag"):
        world.run("v9.9.9", prepare=True)                     # made, never checked out
    world.settle()
    monkeypatch.setenv("FAKE_BUILD_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="nothing changed: the copy was never checked out"):
        world.run("v0.1.0")
    assert not git_tracked(world.release)
    monkeypatch.setenv("FAKE_BUILD_FAIL", "0")
    monkeypatch.setenv("FAKE_MIGRATE_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="nothing was there before: the copy stays at v0.1.0, never started"):
        world.run("v0.1.0")


def test_a_tag_moved_upstream_is_refused(world):
    world.first("v0.1.0")
    _git(world.work, "tag", "-f", "-a", "v0.1.0", "-m", "moved", "main")
    _git(world.work, "push", "-q", "-f", "origin", "v0.1.0")
    with pytest.raises(upgrade.Refused, match="fetch"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"


def test_never_a_development_checkout_nor_the_tests_project(world, tmp_path):
    with pytest.raises(upgrade.Refused, match="development checkout"):
        upgrade.upgrade("v0.1.0", world.work, repo=world.work, say=world.said.append, prepare=True)
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(world.origin), str(other))
    with pytest.raises(upgrade.Refused, match="not made by this command"):
        upgrade.upgrade("v0.1.0", other, repo=world.work, say=world.said.append, prepare=True)
    with pytest.raises(upgrade.Refused, match="tests' project"):
        world.run("v0.1.0", project="ark-test")
    assert world.entries() == []


def test_the_mark_is_read_from_the_copys_own_config_alone(world, tmp_path, monkeypatch):
    """A `pda.release` set in a global (or system) git config never makes a clone a release copy."""
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(world.origin), str(other))
    glob = tmp_path / "global.gitconfig"
    glob.write_text("[pda]\n\trelease = true\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    assert subprocess.run(["git", "-C", str(other), "config", "--get", "pda.release"], capture_output=True,
                          text=True).stdout.strip() == "true"
    assert not upgrade.is_release(other)
    with pytest.raises(upgrade.Refused, match="not made by this command"):
        upgrade.upgrade("v0.1.0", other, repo=world.work, say=world.said.append, prepare=True)


def test_named_compose_files_and_a_dry_run(world, monkeypatch):
    assert world.run("v0.1.0", dry_run=True, prepare=True) == 0 and not world.release.exists()
    assert world.entries() == []
    world.run("v0.1.0", prepare=True)
    world.settle()
    monkeypatch.setenv("FAKE_CONFIG_FILES", "")
    with pytest.raises(upgrade.Refused, match="--file"):
        world.run("v0.1.0")
    assert world.run("v0.1.0", files=["compose.yaml"]) == 0
    build = [e for e in world.entries() if e[0] == "docker" and e[-2] == "build"][-1]
    up = [e for e in world.entries() if e[0] == "docker" and e[-2] == "600"][-1]
    assert [a for a in build if a.endswith(".yaml")] == [str(world.release / upgrade.STAGE / "deploy" / "compose.yaml")]
    assert [a for a in up if a.endswith(".yaml")] == [str(world.release / "deploy" / "compose.yaml")]
    with pytest.raises(upgrade.Refused, match="compose files"):
        world.run("v0.2.0", files=["../../elsewhere.yaml"])


def test_prepare_stops_after_the_checkout_and_records_the_copy(world):
    """The first move: the copy at the tag, nothing built, migrated or restarted, so the live stack's
    private files can be moved in before it starts from there; the checkout records where it is."""
    (world.work / "settings.yaml").write_text("gateway: {mode: own}\n", encoding="utf-8")
    assert world.run("v0.1.0", prepare=True) == 0
    assert _head(world.release) == "v0.1.0" and world.entries() == []
    assert "this checkout still holds settings.yaml" in world.said[-1]
    assert release.recorded(world.work) == world.release.resolve()
    assert upgrade.default_release(world.work) == world.release.resolve()
    world.settle()
    assert world.run("v0.1.0") == 0 and _steps(world.entries())[3] == "migrate"


def test_the_upgrade_names_the_calendars_window_its_migrate_gives(world):
    """G1's review, M2 (DR-246): the window in use, as the copy's own migrate names it, is said by the upgrade;
    migrate's other lines are not repeated."""
    assert world.first() == 0
    said = [line for line in world.said if "calendar's window" in line]
    assert said == ["upgrade: settings: the calendar's window: gold holds the calendar from 400 days before the "
                    "reference date to 400 days after it (sources.calendar_days_back / _ahead)"]
    assert not any("schemas applied" in line for line in world.said)


def test_the_wrappers_run_the_one_command_and_show_the_first_move():
    scripts = Path(upgrade.REPO) / "scripts"
    for name in ("upgrade-live.sh", "upgrade-live.ps1"):
        text = (scripts / name).read_text(encoding="utf-8")
        assert "-m pda.upgrade" in text and chr(13) not in text
        assert "--prepare" in text, f"{name}'s usage shows the first move"


def test_the_page_is_built_into_a_folder_of_its_own_and_swapped_in_whole(world, monkeypatch, tmp_path):
    """The page's built files are no part of the repository: a tag with web/app is built (npm ci with no
    install scripts, then npm run build into web/app/build/page-next) before the images and migrate, and
    swapped in as web/app/dist only before the start; a failed build serves nothing of it."""
    world.first("v0.1.0")
    (world.work / "web" / "app").mkdir(parents=True)
    (world.work / "web" / "app" / "package.json").write_text("{}\n", encoding="utf-8")
    _commit(world.work, "0.4.0", ["## [0.4.0]\n\n- a page\n"], "v0.4.0")
    _commit(world.work, "0.5.0", ["## [0.5.0]\n\n- another page\n"], "v0.5.0")
    _git(world.work, "push", "-q", "origin", "main", "--tags")
    fake = tmp_path / "fake_npm.py"
    fake.write_text(FAKE_NPM, encoding="utf-8")
    monkeypatch.setenv("PDA_UPGRADE_NPM", f"{Path(sys.executable).as_posix()} {fake.as_posix()}")
    monkeypatch.setenv("FAKE_NPM_FAIL", "1")
    before = len(world.entries())
    with pytest.raises(upgrade.Refused, match="npm ci failed"):
        world.run("v0.4.0")
    assert _head(world.release) == "v0.1.0" and world.entries()[-1][0] == "npm"
    monkeypatch.setenv("FAKE_NPM_FAIL", "0")
    assert world.run("v0.4.0") == 0
    steps = _steps(world.entries()[before:])
    assert steps[-9:] == ["json", "npm", "npm", "build", "--images", "migrate", "tag", "tag", "600"], steps
    ci, build = world.entries()[-8], world.entries()[-7]
    assert Path(ci[1]) == world.release / upgrade.STAGE / "web" / "app", "built in the stage, never the copy's tree"
    assert ci[2:] == ["ci", "--no-audit", "--no-fund", "--ignore-scripts"]
    assert build[2:] == ["run", "build", "--", "--outDir", "build/page-next", "--emptyOutDir"]
    dist = world.release / "web" / "app" / "dist"
    assert (dist / "index.html").read_text() == "0.4.0"
    assert not (world.release / "web" / "app" / "build").exists() or not any((world.release / "web" / "app" / "build").iterdir())
    # A start that fails after the swap: the page served goes back to the one before.
    monkeypatch.setenv("FAKE_UP_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="the copy is back at v0.4.0"):
        world.run("v0.5.0")
    assert (dist / "index.html").read_text() == "0.4.0"


def test_a_url_with_a_credential_is_never_printed_nor_kept(world, tmp_path, monkeypatch):
    """Round 4, crypto-auth L2: the origin URL's user and password are taken out of what is said and of the
    copy's stored remote, with a warning; the fetch still works (git's insteadOf maps the made-up URL to the
    temporary origin here)."""
    secret_url = "https://someone:made-up-token@example.invalid/ark.git"
    # git's own config in a home of the test's own (GIT_CONFIG_* is never handed to git: pda/release.py)
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(f'[url "{world.origin.as_posix()}"]\n\tinsteadOf = {secret_url}\n', encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    assert world.run("v0.1.0", prepare=True, source=secret_url) == 0
    said = "\n".join(world.said)
    assert "made-up-token" not in said and "someone" not in said and "WARNING" in said
    assert "https://example.invalid/ark.git" in said
    stored = (world.release / ".git" / "config").read_text(encoding="utf-8")
    assert "made-up-token" not in stored and "https://example.invalid/ark.git" in stored
    assert upgrade.safe_url("git@example.invalid:me/ark.git") == ("git@example.invalid:me/ark.git", False)
    assert upgrade.safe_url("ssh://git@example.invalid/ark.git") == ("ssh://git@example.invalid/ark.git", False)
    assert upgrade.safe_url("ssh://git:pw@example.invalid/ark.git") == ("ssh://git@example.invalid/ark.git", True)
    assert upgrade.safe_url("https://tok@example.invalid/a.git") == ("https://example.invalid/a.git", True)
    assert upgrade.scrub("fatal: https://u:p@example.invalid/x not found") == "fatal: https://example.invalid/x not found"
    # round 5, crypto-auth INFO 1: a raw @ in a password, and a token in the query, go whole
    assert upgrade.safe_url("https://tok:p@ss@example.invalid/a.git") == ("https://example.invalid/a.git", True)
    assert upgrade.safe_url("https://example.invalid/a.git?access_token=made-up") == ("https://example.invalid/a.git", True)
    assert upgrade.scrub("https://user:pa ss@example.invalid/r") == "https://example.invalid/r", "a space in a password"
    assert upgrade.scrub("fatal: unable to access 'https://tok:p@ss@example.invalid/a.git/?access_token=made-up': no") \
        == "fatal: unable to access 'https://example.invalid/a.git/': no"


def test_every_git_call_is_hardened(world, monkeypatch):
    """Part K's hardening (action_agent/tasks.py `_git_read`): no pager, no fsmonitor hook, no optional locks."""
    seen = []
    real = upgrade.subprocess.run

    def spy(cmd, **kw):
        if cmd[0] == "git":
            seen.append((cmd, kw.get("env") or {}))
        return real(cmd, **kw)

    monkeypatch.setattr(upgrade.subprocess, "run", spy)
    world.first("v0.1.0")
    assert seen
    for cmd, env in seen:
        assert cmd[1:6] == ["--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"], cmd
        assert env.get("GIT_OPTIONAL_LOCKS") == "0" and env.get("GIT_TERMINAL_PROMPT") == "0"
        assert not {k for k in env if k.startswith(("GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG"))}
    diffs = [cmd for cmd, _ in seen if "diff" in cmd]
    assert all("--no-ext-diff" in cmd and "--no-textconv" in cmd for cmd in diffs)


def test_a_copy_that_would_inherit_a_loose_access_list_is_locked_first(world, monkeypatch):
    """A copy at a drive's root (C:\\Ark gives C:\\Ark-live) inherits the root's access list: it is locked as
    the secrets folder is before the clone fills it; one that cannot be locked is refused and removed."""
    from pda import secret_files

    state = {"loose": True, "locked": []}
    monkeypatch.setattr(upgrade, "_loose", lambda folder: ["every signed-in account may change it"] if state["loose"] else [])

    def lock(folder):
        state["locked"].append(Path(folder))
        state["loose"] = False

    monkeypatch.setattr(secret_files, "lock", lock)
    assert world.run("v0.1.0", prepare=True) == 0
    assert state["locked"] == [world.release] and any("locked" in line for line in world.said)
    state["loose"] = True
    monkeypatch.setattr(secret_files, "lock", lambda folder: None)
    elsewhere = world.release.parent / "loose-live"
    with pytest.raises(upgrade.Refused, match="may still be changed by other accounts"):
        upgrade.upgrade("v0.1.0", elsewhere, repo=world.work, say=world.said.append, prepare=True)
    assert not elsewhere.exists()
    with pytest.raises(upgrade.Refused, match="may still be changed"):
        world.run("v0.1.0", prepare=True)                     # an existing copy that turned loose


# The schema files' statements that remove or rename something, each checked against the rule DR-126 chose:
# a release's schema keeps the previous release's code working (a column is dropped only a release after the
# code stopped reading it), since a failed start after migrate brings the previous tag back up on that store.
KNOWN_REMOVALS = {
    # thread_proven (DR-101) went with DR-104, before any tag: no released code reads it
    ("20_silver.sql", "alter table silver.mail drop column if exists thread_proven;"),
    # gold's two aggregate tables, read by nothing (G1, GF3; DR-242), before any tag: no released code reads them
    ("30_gold.sql", "drop table if exists gold.mail_patterns;"),
    ("30_gold.sql", "drop table if exists gold.calendar_days;"),
}


def test_a_schema_change_keeps_the_previous_releases_code_working():
    import re

    schema = Path(upgrade.REPO) / "store" / "schema"
    found = set()
    for path in sorted(schema.glob("*.sql")):
        for line in path.read_text(encoding="utf-8").splitlines():
            code = line.split("--", 1)[0].strip().lower()
            if re.search(r"\bdrop\s+(column|table|schema|view|function|type)\b|\brename\b", code):
                found.add((path.name, code))
    assert found == KNOWN_REMOVALS, ("a schema change removes or renames something: keep the previous release's "
                                     "code working (DR-126) and list it here with why", found - KNOWN_REMOVALS)


# --- round 6 (DR-134) ----------------------------------------------------------------------------------------------

def test_every_start_recreates_the_services_the_rollbacks_too(world, monkeypatch):
    """The images hold the pinned packages alone, so a release that changes only code builds the same images:
    without --force-recreate compose would leave the old processes running and the upgrade say "restarted"."""
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'}")
    assert world.run("v0.2.0") == 0
    monkeypatch.setenv("FAKE_UP_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="the copy is back at v0.2.0"):
        world.run("v0.1.0")
    ups = [e for e in world.entries() if e[0] == "docker" and "up" in e]
    assert len(ups) >= 4 and all("--force-recreate" in e for e in ups), ups
    assert "host side" in " ".join(world.said), "the host side is the user's to restart, and said so"


@pytest.mark.parametrize("where", ["build", "migrate", "up"])
def test_ctrl_c_at_any_step_goes_through_the_same_way_back(world, monkeypatch, where):
    """A Ctrl+C (KeyboardInterrupt, no Exception) during the build, migrate or the start: no traceback, the
    copy back at its tag, the build's stage gone."""
    world.first("v0.1.0")
    real = upgrade._run
    fired = []

    def interrupted(cmd, *args, **kw):
        hit = {"build": cmd[-1:] == ["build"] and "--env-file" in cmd, "migrate": "migrate" in cmd,
               "up": "up" in cmd}[where]
        if hit and not fired:
            fired.append(cmd)
            raise KeyboardInterrupt
        return real(cmd, *args, **kw)

    monkeypatch.setattr(upgrade, "_run", interrupted)
    with pytest.raises(upgrade.Refused, match=r"interrupted \(Ctrl\+C\)") as caught:
        world.run("v0.2.0")
    assert fired and _head(world.release) == "v0.1.0", str(caught.value)
    assert not (world.release / upgrade.STAGE).exists()
    if where == "build":
        assert "nothing changed" in str(caught.value)
    else:
        assert "the copy is back at v0.1.0" in str(caught.value)


def test_the_build_stage_is_never_taken_for_a_release_copy(world):
    """A stage left behind (a worktree of the copy at the next tag, without the private files) answered "a copy"
    to the check; it is its copy's, and refused as any other folder that is not the copy."""
    world.first("v0.1.0")
    stage = world.release / upgrade.STAGE
    stage.parent.mkdir(parents=True, exist_ok=True)
    _git(world.release, "worktree", "add", "--quiet", "--detach", str(stage), "v0.1.0")
    assert release.is_release(stage), "git says copy: a worktree of it"
    assert release.copy_in_use(stage) == world.release.resolve()
    said = release.refusal("python -m store migrate", stage)
    assert said and "refused" in said
    assert release.copy_in_use(world.release) is None, "the copy itself stays itself"


def test_a_url_git_cannot_split_is_said_without_a_traceback():
    for url in ("https://[tok@h/", "https://user:p[ss@example.invalid/ark.git"):
        printed, held = upgrade.safe_url(url)
        assert held and "tok" not in printed and "p[ss" not in printed, printed


def test_no_hook_path_is_a_folder_git_would_look_in(world):
    """An empty core.hooksPath is a path to git (the drive's root); /dev/null (nul on Windows) never is a folder."""
    assert "core.hooksPath=/dev/null" in release.GIT_FLAGS
    found = subprocess.run(["git", *release.GIT_FLAGS, "rev-parse", "--git-path", "hooks/post-checkout"],
                           cwd=world.work, capture_output=True, text=True, check=True).stdout.strip()
    assert not Path(found).parent.is_dir(), found


def test_a_password_holding_a_slash_a_hash_or_a_question_mark_is_never_printed():
    """Round 6, privacy L1 (DR-134): urlsplit ends the address at the first "/", "?" or "#", so a raw one in a
    pasted password left the rest of it in what was printed. The user part runs to the last @."""
    for url in ("https://user:pa/ss+w=@git-codecommit.example.invalid/v1/repos/ark",
                "https://user:pa#ss@example.invalid/r.git", "https://user:pa?ss@example.invalid/r.git"):
        printed, held = upgrade.safe_url(url)
        assert held and "user" not in printed and "pa/ss" not in printed and "ss@" not in printed, printed
        assert printed.startswith("https://") and "example.invalid" in printed, printed
    said = upgrade.scrub("fatal: unable to access 'https://user:ab/cd@example.invalid/x/': not found")
    assert "user" not in said and "ab/cd" not in said and "example.invalid/x/" in said, said
    assert upgrade.safe_url("https://example.invalid/r.git#frag")[1], "a dropped fragment is a credential too"


def test_a_token_in_the_url_is_never_handed_to_gits_credential_helper(world, monkeypatch):
    """Round 6, privacy L2 (DR-134): the clone and the fetch that carry a credential URL run with no credential
    helper, so the token is used for them alone (Git for Windows' helper would keep it)."""
    seen = []
    real = upgrade.subprocess.run

    def spy(cmd, **kw):
        if cmd[0] == "git":
            seen.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(upgrade, "read_url", lambda url: upgrade.Reading(url, True, url))  # as a token would read
    monkeypatch.setattr(upgrade.subprocess, "run", spy)
    world.run("v0.1.0", prepare=True, source=world.origin.as_uri())
    carrying = [c for c in seen if "clone" in c or "fetch" in c]
    assert carrying and all("credential.helper=" in c for c in carrying), carrying


# --- round 7's lows (DR-136) ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("url, expected", [
    ("https://example.invalid/o/r@v1", ("https://example.invalid/o/r@v1", False)),
    ("https://example.invalid/@scope/ark.git", ("https://example.invalid/@scope/ark.git", False)),
    ("https://host.example/scm/~me@corp.example/repo.git", ("https://host.example/scm/~me@corp.example/repo.git", False)),
    ("https://example.invalid/r.git?ref=a@b", ("https://example.invalid/r.git", True)),
    ("https://tok@example.invalid/o/r.git#x@other.invalid", ("https://example.invalid/o/r.git", True)),
    ("https://user:pa/ss+w=@git-codecommit.example.invalid/v1/repos/ark",
     ("https://git-codecommit.example.invalid/v1/repos/ark", True)),
    ('https://user:a"b/c@example.invalid/o/r.git', ("https://example.invalid/o/r.git", True)),
    ("https://user:a>b?c@example.invalid/o/r.git", ("https://example.invalid/o/r.git", True)),
    ("  https://tok:se/cret@host.example/r", ("https://host.example/r", True)),
])
def test_an_at_sign_in_the_path_is_the_paths_and_a_password_is_never_printed(url, expected):
    """Round 7, every lens's L3: the greedy user part took an @ in the path or the query for a user part (the
    stored origin rewritten to another host), and a quote or a leading space kept a password printed."""
    assert upgrade.safe_url(url) == expected


def test_a_quote_in_a_password_never_keeps_it_in_an_error():
    said = upgrade.scrub("fatal: unable to access 'https://user:a\"b/c@example.invalid/o/r.git/': not found")
    assert "user" not in said and 'a"b' not in said and "example.invalid/o/r.git/" in said, said


def test_ctrl_c_while_making_the_copy_removes_it(world, monkeypatch):
    """Round 7, infrastructure L2: a Ctrl+C during the first clone left the folder (and the given URL in its
    config), and the next run refused it; now the half-made copy goes, said, never a traceback."""
    real = upgrade._run

    def interrupted(cmd, *args, **kw):
        if "clone" in cmd:
            raise KeyboardInterrupt
        return real(cmd, *args, **kw)

    monkeypatch.setattr(upgrade, "_run", interrupted)
    with pytest.raises(upgrade.Refused, match=r"interrupted \(Ctrl\+C\) while making the copy: nothing was made"):
        world.run("v0.1.0", prepare=True)
    assert not world.release.exists()
    monkeypatch.setattr(upgrade, "_run", real)
    assert world.run("v0.1.0", prepare=True) == 0, "the next run makes it afresh"


def test_a_second_ctrl_c_during_the_way_back_is_said_with_what_to_do_by_hand(world, monkeypatch):
    """Round 7, attacker and infrastructure L1: a Ctrl+C at the start, then another while the old stack is
    built again, escaped as a traceback; now said, with the commands to run by hand."""
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'}")
    real = upgrade._run
    fired = []

    def interrupted(cmd, *args, **kw):
        if ("up" in cmd and not fired) or (cmd[-1:] == ["build"] and fired and "--env-file" not in cmd):
            fired.append(cmd)
            raise KeyboardInterrupt
        return real(cmd, *args, **kw)

    monkeypatch.setattr(upgrade, "_run", interrupted)
    with pytest.raises(upgrade.Refused) as caught:
        world.run("v0.2.0")
    said = str(caught.value)
    assert len(fired) == 2, fired
    assert "the copy is back at v0.1.0" in said and "did NOT come back up" in said and "by hand" in said, said
    assert any("putting the copy and the stack back" in line for line in world.said)
    assert _head(world.release) == "v0.1.0"


def test_a_failed_migrate_restarts_the_old_stack_when_it_ran_from_the_copy(world, monkeypatch):
    """Round 7, infrastructure L6: the running services saw the new tag's files from the switch on; when the
    live project runs from the copy, a failed migrate starts them again on their own code."""
    world.first("v0.1.0")
    deploy = world.release / "deploy"
    monkeypatch.setenv("FAKE_CONFIG_FILES", f"{deploy / 'compose.yaml'}")
    monkeypatch.setenv("FAKE_MIGRATE_FAIL", "1")
    before = len(world.entries())
    with pytest.raises(upgrade.Refused, match="migrate failed.*the copy is back at v0.1.0.*restarted on its own code"):
        world.run("v0.2.0")
    steps = _steps(world.entries()[before:])
    assert steps[steps.index("migrate") + 1:] == ["600"], steps


# --- round 9 (DR-164): the URL read as git reads it, printed conservatively -------------------------------------

@pytest.mark.parametrize("url", ["https://me:pa/ss@gitea:3000/me/ark.git", "https://me:pa?ss@gitea/me/ark",
                                 "https://user:p/ss@gitserver/o/r.git", "https://tok/en@git.example.invalid/o/r.git",
                                 "https://a:pa#ss@gitea/r.git", "https://me:p@ss@gitea/r"])
def test_a_password_before_a_host_git_would_not_connect_to_is_never_printed(url):
    """Round 9, privacy L1, crypto-auth's note, infrastructure L4: a one-label host, or a token holding a raw
    "/" with no ":", brought the password back into the printed plan. Such a URL is masked to its last "@"."""
    reading = upgrade.read_url(url)
    secret = url.split("://", 1)[1].rsplit("@", 1)[0]
    assert reading.held and secret not in reading.shown, reading
    assert all(part not in reading.shown for part in ("me:", "user:", "tok/", "pa/ss", "pa?ss", "p/ss", "pa#ss")), reading
    said = upgrade.scrub(f"fatal: unable to access '{url}/': not found")
    assert secret not in said and "ss@" not in said, said


@pytest.mark.parametrize("url", ["https://git.example:8443/o/r@v1.2/x.git", "https://git.example:8443/team/@ark.io/repo.git",
                                 "http://localhost:3000/o/r@v1.2/x", "https://git.example.com/a@b.example/c.git"])
def test_an_at_sign_in_the_path_after_a_port_keeps_its_origin(url):
    """Round 9, privacy L2: the port's ":" was taken for user:password and the origin rewritten to the host
    after the path's "@"; git reads the authority to the first "/", so the URL is credential-free and kept."""
    assert upgrade.read_url(url) == (url, False, url)
    assert upgrade.safe_url(url) == (url, False)


def test_a_credential_before_a_host_with_an_at_sign_in_its_path_is_taken_out_and_the_host_kept():
    """Round 9, crypto-auth L2: `https://user:TOKEN@git.example.com/a@b.example/c.git` stored b.example as the
    origin (a later fetch would go there). git's reading keeps git.example.com and the path."""
    reading = upgrade.read_url("https://user:TOKEN@git.example.com/a@b.example/c.git")
    assert reading == ("https://git.example.com/a@b.example/c.git", True, "https://git.example.com/a@b.example/c.git")


def test_a_url_read_two_ways_is_refused_before_anything_is_made(world):
    """A host git would not connect to with an "@" after its "/": git would connect to the first name, the
    printed line masks to the last "@". The two readings differ, so the upgrade refuses it, says so without the
    credential, and makes nothing."""
    with pytest.raises(upgrade.Refused, match="can be read two ways") as refused:
        world.run("v0.1.0", prepare=True, source="https://tok/en@gitserver.example/o/r.git")
    assert "tok/en" not in str(refused.value) and "%2F" in str(refused.value)
    assert not world.release.exists()


def test_the_stored_origin_is_gits_reading_never_the_printed_one(world, monkeypatch):
    """set-url stores git's own reading without the credential (`Reading.origin`), never the printed line. A
    stand-in reading (no git is run against a URL with a user part here): the copy's remote is the origin."""
    stored = "https://git.example.invalid/a@b.example/c.git"
    monkeypatch.setattr(upgrade, "read_url", lambda url: upgrade.Reading("https://b.example/c.git", True, stored))
    world.run("v0.1.0", prepare=True, source=world.origin.as_uri())
    config = (world.release / ".git" / "config").read_text(encoding="utf-8")
    assert stored in config and "https://b.example/c.git" not in config


def test_scrub_scrubs_the_whole_text_before_it_is_cut():
    """Round 9, crypto-auth's note: `scrub(text[-400:])` could cut just after `scheme://`, leaving
    `user:token@host` behind. The callers scrub, then cut."""
    import inspect

    source = inspect.getsource(upgrade)
    assert "strip()[-400:])" not in source and "scrub((done.stderr or done.stdout).strip())[-400:]" in source
    text = "x" * 390 + " https://user:made-up-token@git.example.invalid/o/r.git: not found"
    assert "made-up-token" not in upgrade.scrub(text)[-400:]


STUB_SETTINGS = r'''import sys
if sys.argv[1:] == ["env"]:
    sys.stdout.write("# Written by the stand-in\nPDA_STORE_PASSWORD=made-up-own-one\nPDA_CONNECTOR_ADDRESS=10.240.74.13\n")
'''


def test_an_old_deploy_env_is_said_after_the_upgrade_and_refused_before_the_next(world):
    """Round 9, infrastructure L3 (DR-164): the stack starts from the copy's deploy/.env, which an older
    release wrote: a release that adds a value (the connector's fixed address) started on the old file, in
    silence. After the upgrade, the new release's `pda.settings env` is asked and the names that differ are
    said (never their values) with the command to run; before the next upgrade, the copy's own is asked and a
    difference refused, nothing changed."""
    world.first("v0.1.0")
    (world.work / "pda").mkdir()
    (world.work / "pda" / "__init__.py").write_text("", encoding="utf-8")
    (world.work / "pda" / "settings.py").write_text(STUB_SETTINGS, encoding="utf-8")
    _commit(world.work, "0.4.0", ["## [0.4.0]\n\n- a new address\n"], "v0.4.0")
    _commit(world.work, "0.5.0", ["## [0.5.0]\n\n- another\n"], "v0.5.0")
    _git(world.work, "push", "-q", "origin", "main", "--tags")
    assert world.run("v0.4.0") == 0
    said = "\n".join(world.said)
    assert "WARNING: v0.4.0 writes deploy/.env otherwise" in said and "PDA_CONNECTOR_ADDRESS" in said
    assert "python -m pda.settings env --write" in said and "made-up-own-one" not in said
    world.said.clear()
    with pytest.raises(upgrade.Refused, match="deploy/.env is not what `python -m pda.settings env --write` writes") \
            as refused:
        world.run("v0.5.0")
    assert "PDA_CONNECTOR_ADDRESS" in str(refused.value) and "made-up-own-one" not in str(refused.value)
    assert _head(world.release) == "v0.4.0"
    (world.release / "deploy" / ".env").write_text(
        "PDA_STORE_PASSWORD=made-up-own-one\nPDA_CONNECTOR_ADDRESS=10.240.74.13\n", encoding="utf-8")
    assert world.run("v0.5.0") == 0 and "WARNING" not in "\n".join(world.said)
    assert _head(world.release) == "v0.5.0"



def test_r10_the_copys_page_folder_is_made_before_its_start(world):
    """Round 10: an upgrade's start on an older deploy/.env (no PDA_QUALITY_DIR) mounts the copy's
    build/model-quality, which Docker would make as root on Linux: it is made first, as the user."""
    world.first("v0.1.0")
    assert (world.release / "build" / "model-quality").is_dir()



# --- round 10: a backslash in the authority, git's transport::address, pip's git+https ------------------------------

@pytest.mark.parametrize("url, shown", [
    ("http://u:made-up-token@127.0.0.1:7461\\@other.example/r7.git", "http://other.example/r7.git"),
    ("http://127.0.0.1:7461\\x@y.example/r8.git", "http://y.example/r8.git"),
])
def test_r10_a_backslash_before_the_authoritys_end_is_a_url_read_two_ways(url, shown):
    """crypto-auth's LOW 1: Git for Windows reads "\\" as "/" in the authority, so git connected to
    127.0.0.1:7461 while read_url stored the host after the "@". Refused (no origin), printed without the token."""
    reading = upgrade.read_url(url)
    assert reading.origin is None and reading.held and reading.shown == shown
    assert "made-up-token" not in upgrade.scrub(f"fatal: unable to access '{url}'")
    assert upgrade.read_url("https://host.example/a\\b.git").origin == "https://host.example/a\\b.git", \
        "a backslash in the path is the path's"


def test_r10_a_backslash_url_is_refused_before_anything_is_made(world):
    with pytest.raises(upgrade.Refused, match="can be read two ways") as refused:
        world.run("v0.1.0", prepare=True, source="http://u:made-up-token@127.0.0.1:7461\\@other.example/r7.git")
    assert "made-up-token" not in str(refused.value) and "%5C" in str(refused.value)
    assert not world.release.exists()


@pytest.mark.parametrize("url, origin", [
    ("http::http://u:made-up-token@git.example.invalid/r9.git", "http::http://git.example.invalid/r9.git"),
    ("HTTPS::https://made-up-token@git.example.invalid/r.git", "HTTPS::https://git.example.invalid/r.git"),
    ("git+https://made-up-token@git.example.invalid/o/r.git", "git+https://git.example.invalid/o/r.git"),
    ("git+http://u:made-up-token@git.example.invalid/o/r.git", "git+http://git.example.invalid/o/r.git"),
])
def test_r10_transport_and_pip_forms_are_read_for_their_credential(world, monkeypatch, url, origin):
    """crypto-auth's LOW 2 and infrastructure's note: `http::http://u:SECRET@...` and pip's `git+https://TOKEN@...`
    were kept as given (held=False): the plan line printed the password, the clone ran with git's credential
    helper, and .git/config kept it. Now each is read for its credential: printed without it, the clone and the
    fetch with no credential helper, and the origin stored without it. No git runs against the URL here: the
    stand-in swaps it for the made-up origin's path before git sees it."""
    reading = upgrade.read_url(url)
    assert reading.held and reading.origin == origin and "made-up-token" not in reading.shown
    seen = []
    real = upgrade.subprocess.run
    local = world.origin.as_uri()

    def spy(cmd, **kw):
        if cmd[0] == "git":
            seen.append(list(cmd))
            cmd = [local if part == url else part for part in cmd]
        return real(cmd, **kw)

    monkeypatch.setattr(upgrade.subprocess, "run", spy)
    world.run("v0.1.0", prepare=True, source=url)
    carrying = [c for c in seen if url in c]
    assert carrying and all("credential.helper=" in c for c in carrying), carrying
    assert not any("made-up-token" in line for line in world.said), "never printed"
    config = (world.release / ".git" / "config").read_text(encoding="utf-8")
    assert "made-up-token" not in config and origin in config


def test_a_page_swap_stopped_after_the_served_page_moved_aside_puts_it_back(tmp_path, monkeypatch):
    """DR-300: the swap moves web/app/dist to page-previous, then page-next to dist. When the second move fails,
    the rollback (`back`, then `clear`) puts the served page back; it no longer leaves nothing served."""
    app = tmp_path / "app"
    (app / "dist").mkdir(parents=True)
    (app / "dist" / "index.html").write_text("served", encoding="utf-8")
    (app / upgrade.PAGE_NEXT).mkdir(parents=True)
    (app / upgrade.PAGE_NEXT / "index.html").write_text("next", encoding="utf-8")
    page = upgrade._Page(app)
    real = os.replace

    def replace(src, dst):
        if Path(src) == app / upgrade.PAGE_NEXT:
            raise PermissionError("the folder is in use")
        return real(src, dst)

    monkeypatch.setattr(upgrade.os, "replace", replace)
    with pytest.raises(PermissionError):
        page.swap()
    assert not (app / "dist").exists() and page.moved and not page.swapped
    page.back()
    page.clear()
    assert (app / "dist" / "index.html").read_text(encoding="utf-8") == "served"
    assert not (app / upgrade.PAGE_PREVIOUS).exists() and not (app / upgrade.PAGE_NEXT).exists()
