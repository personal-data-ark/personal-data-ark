"""The live stack's pinned copy (DR-118, DR-125, DR-126), without Docker and without the Ark's own repository: a
temporary origin with tagged and untagged commits in pytest's folder, a stand-in docker command that runs
nothing and writes what it was asked, and a stand-in `store` package in the made-up repository whose
`migrate` writes where it ran. Nothing here reaches a real project, store or remote."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pda import release, upgrade

FAKE_DOCKER = '''import json, os, sys, time
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["docker", *args, "tag=" + os.environ.get("PDA_IMAGE_TAG", "")]) + "\\n")
if args[:2] == ["compose", "ls"] and not os.environ.get("FAKE_CONFIG_FILES"):
    print("[]")
elif args[:2] == ["compose", "ls"]:
    print(json.dumps([{"Name": "pda", "Status": "running(9)",
                       "ConfigFiles": os.environ["FAKE_CONFIG_FILES"]}]))
elif "up" in args:
    time.sleep(float(os.environ.get("FAKE_UP_SLEEP", "0")))
    calls = os.environ.get("FAKE_UP_FAIL", "")
    if calls:
        left = int(calls)
        sys.exit(1 if left else 0)
elif "build" in args and os.environ.get("FAKE_BUILD_FAIL") == "1":
    sys.exit(1)
'''
FAKE_STORE = '''import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["migrate", os.getcwd(), open("VERSION").read().strip()]) + "\\n")
sys.exit(int(os.environ.get("FAKE_MIGRATE_FAIL", "0")))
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
UP_TAIL = ["up", "-d", "--wait", "--wait-timeout", "600"]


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


def _kinds(entries: list) -> list[str]:
    return [e[0] if e[0] != "docker" else " ".join(a for a in e[1:3]) + (" " + e[-2] if e[1] == "compose" and e[2] == "-p" else "")
            for e in entries]


def test_the_first_upgrade_makes_the_copy_at_the_tag_and_runs_the_steps_in_order(world):
    assert world.first("v0.1.0") == 0
    assert _head(world.release) == "v0.1.0" and upgrade.is_release(world.release)
    assert (world.release / "VERSION").read_text().strip() == "0.1.0"
    entries = world.entries()
    assert [e[0] if e[0] == "migrate" else e[1:3] for e in entries] == [
        ["compose", "ls"], ["compose", "-p"], "migrate", ["compose", "-p"]], entries
    build, migrate, up = entries[1], entries[2], entries[3]
    assert Path(migrate[1]) == world.release and migrate[2] == "0.1.0", "migrate ran the copy's own code"
    assert build[-2] == "build" and up[-6:-1] == UP_TAIL and build[3] == "pda", "the images before migrate; up waits"
    assert build[-1] == up[-1] == "tag=pda-live", "the live images' own tag, never a checkout's"
    files = [Path(build[i + 1]) for i, a in enumerate(build) if a == "-f"]
    assert files == [world.release / "deploy" / "compose.yaml", world.release / "deploy" / "compose.push.yaml"], \
        "the live project's own files, from the release copy: its bind mounts read the copy alone"
    said = "\n".join(world.said)
    order = [said.rindex(f"step {n}:") for n in range(1, 8)]
    assert order == sorted(order)
    # the first move goes to the tag --prepare checked out: nothing new since it
    assert "what changed since v0.1.0" in said and "second release" not in said and "services healthy" in said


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
    with pytest.raises(upgrade.Refused, match="failed.*the copy is back at v0.1.0; nothing restarted; the store was not migrated"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"
    assert [e[-2] for e in world.entries()[before:] if e[0] == "docker"][-1] == "build"
    assert "migrate" not in [e[0] for e in world.entries()[before:]]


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
    steps = [e[0] if e[0] != "docker" else e[-2] for e in world.entries()[before:]]
    assert steps == ["json", "build", "migrate", "600", "build", "600"], steps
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
        world.run("v0.1.0", project="pda-test")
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
    assert [a for a in build if a.endswith(".yaml")] == [str(world.release / "deploy" / "compose.yaml")]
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
    assert world.run("v0.1.0") == 0 and [e[0] for e in world.entries()][2] == "migrate"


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
    steps = [e[0] if e[0] != "docker" else e[-2] for e in world.entries()[before:]]
    assert steps[-6:] == ["json", "npm", "npm", "build", "migrate", "600"], steps
    ci, build = world.entries()[-5], world.entries()[-4]
    assert Path(ci[1]) == world.release / "web" / "app" and ci[2:] == ["ci", "--no-audit", "--no-fund", "--ignore-scripts"]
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
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{world.origin.as_posix()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", secret_url)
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
        assert cmd[1:4] == ["--no-pager", "-c", "core.fsmonitor=false"], cmd
        assert env.get("GIT_OPTIONAL_LOCKS") == "0" and env.get("GIT_TERMINAL_PROMPT") == "0"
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
