"""The live stack's pinned copy (DR-118), without Docker and without the Ark's own repository: a temporary
origin with tagged and untagged commits in pytest's folder, a stand-in docker command that runs nothing
and writes what it was asked, and a stand-in `store` package in the made-up repository whose `migrate`
writes where it ran. Nothing here reaches a real project, store or remote."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pda import upgrade

FAKE_DOCKER = '''import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["docker", *args]) + "\\n")
if args[:2] == ["compose", "ls"] and not os.environ.get("FAKE_CONFIG_FILES"):
    print("[]")
elif args[:2] == ["compose", "ls"]:
    print(json.dumps([{"Name": "pda", "Status": "running(9)",
                       "ConfigFiles": os.environ["FAKE_CONFIG_FILES"]}]))
'''
FAKE_STORE = '''import json, os, sys
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as out:
    out.write(json.dumps(["migrate", os.getcwd(), open("VERSION").read().strip()]) + "\\n")
sys.exit(int(os.environ.get("FAKE_MIGRATE_FAIL", "0")))
'''
CHANGELOG = "# Changelog\n\n{sections}"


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
    # As the repository's own .gitignore: running the copy's Python leaves __pycache__ behind (on Linux).
    (work / ".gitignore").write_text("settings.yaml\nsecrets/\n__pycache__/\n", encoding="utf-8")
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
    monkeypatch.delenv("FAKE_MIGRATE_FAIL", raising=False)
    monkeypatch.delenv("PDA_RELEASE_DIR", raising=False)

    class World:
        pass

    w = World()
    w.origin, w.work, w.release, w.log, w.said = origin, work, tmp_path / "work-live", log, []
    w.entries = lambda: [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    w.run = lambda tag, **kw: upgrade.upgrade(tag, w.release, repo=work, say=w.said.append, **kw)
    return w


def _head(release: Path) -> str:
    return _git(release, "describe", "--tags", "--exact-match", "HEAD")


def test_the_first_upgrade_makes_the_copy_at_the_tag_and_runs_the_steps_in_order(world):
    assert world.run("v0.1.0") == 0
    assert _head(world.release) == "v0.1.0" and upgrade.is_release(world.release)
    assert (world.release / "VERSION").read_text().strip() == "0.1.0"
    entries = world.entries()
    kinds = [e[0] if e[0] == "migrate" else " ".join(e[1:3]) for e in entries]
    assert kinds == ["compose ls", "migrate", "compose -p", "compose -p"], entries
    assert Path(entries[1][1]) == world.release and entries[1][2] == "0.1.0", "migrate ran the copy's own code"
    build, up = entries[2], entries[3]
    assert build[-1] == "build" and up[-2:] == ["up", "-d"] and build[3] == "pda"
    files = [Path(build[i + 1]) for i, a in enumerate(build) if a == "-f"]
    assert files == [world.release / "deploy" / "compose.yaml", world.release / "deploy" / "compose.push.yaml"], \
        "the live project's own files, from the release copy: its bind mounts read the copy alone"
    said = "\n".join(world.said)
    order = [said.index(f"step {n}:") for n in range(1, 8)]
    assert order == sorted(order)
    assert "the first release" in said and "second release" not in said


def test_an_upgrade_prints_the_changelog_between_the_tags(world):
    world.run("v0.1.0")
    world.said.clear()
    assert world.run("v0.2.0") == 0 and _head(world.release) == "v0.2.0"
    said = "\n".join(world.said)
    assert "what changed since v0.1.0" in said and "a second release" in said
    assert "the first release" not in said and "not released" not in said


@pytest.mark.parametrize("name", ["main", "HEAD", "0" * 40, "v9.9.9"])
def test_a_name_that_is_no_tag_is_refused_and_nothing_runs(world, name):
    world.run("v0.1.0")
    before = len(world.entries())
    if name == "0" * 40:
        name = _git(world.work, "rev-parse", "main")      # the untagged commit on main
    with pytest.raises(upgrade.Refused, match="no tag"):
        world.run(name)
    assert len(world.entries()) == before and _head(world.release) == "v0.1.0"


def test_a_copy_with_changes_of_its_own_is_refused(world):
    world.run("v0.1.0")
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
    (world.release / "settings.yaml").write_text("mine: true\n", encoding="utf-8")
    assert world.run("v0.2.0") == 0 and (world.release / "settings.yaml").exists()


def test_a_failed_migrate_restarts_nothing_and_puts_the_copy_back(world, monkeypatch):
    world.run("v0.1.0")
    monkeypatch.setenv("FAKE_MIGRATE_FAIL", "1")
    with pytest.raises(upgrade.Refused, match="migrate failed"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"
    last = world.entries()[-1]
    assert last[0] == "migrate" and last[2] == "0.2.0", "no build or up after a failed migrate"


def test_a_tag_moved_upstream_is_refused(world):
    world.run("v0.1.0")
    _git(world.work, "tag", "-f", "-a", "v0.1.0", "-m", "moved", "main")
    _git(world.work, "push", "-q", "-f", "origin", "v0.1.0")
    with pytest.raises(upgrade.Refused, match="fetch"):
        world.run("v0.2.0")
    assert _head(world.release) == "v0.1.0"


def test_never_a_development_checkout_nor_the_tests_project(world, tmp_path):
    with pytest.raises(upgrade.Refused, match="development checkout"):
        upgrade.upgrade("v0.1.0", world.work, repo=world.work, say=world.said.append)
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(world.origin), str(other))
    with pytest.raises(upgrade.Refused, match="not made by this command"):
        upgrade.upgrade("v0.1.0", other, repo=world.work, say=world.said.append)
    with pytest.raises(upgrade.Refused, match="tests' project"):
        world.run("v0.1.0", project="pda-test")
    assert world.entries() == []


def test_named_compose_files_and_a_dry_run(world, monkeypatch):
    assert world.run("v0.1.0", dry_run=True) == 0 and not world.release.exists() and world.entries() == []
    monkeypatch.setenv("FAKE_CONFIG_FILES", "")
    with pytest.raises(upgrade.Refused, match="--file"):
        world.run("v0.1.0")
    assert world.run("v0.1.0", files=["compose.yaml"]) == 0
    build = world.entries()[-2]
    assert [a for a in build if a.endswith(".yaml")] == [str(world.release / "deploy" / "compose.yaml")]
    with pytest.raises(upgrade.Refused, match="compose files"):
        world.run("v0.2.0", files=["../../elsewhere.yaml"])


def test_prepare_stops_after_the_checkout(world):
    """The first move: the copy at the tag, nothing migrated, built or restarted, so the live stack's
    private files can be moved in before it starts from there."""
    assert world.run("v0.1.0", prepare=True) == 0
    assert _head(world.release) == "v0.1.0" and world.entries() == []
    assert world.run("v0.1.0") == 0 and [e[0] for e in world.entries()][1] == "migrate"


def test_the_wrappers_run_the_one_command():
    scripts = Path(upgrade.REPO) / "scripts"
    for name in ("upgrade-live.sh", "upgrade-live.ps1"):
        text = (scripts / name).read_text(encoding="utf-8")
        assert "-m pda.upgrade" in text and chr(13) not in text


def test_the_page_is_built_from_the_tag_before_the_images(world, monkeypatch, tmp_path):
    """The page's built files are no part of the repository: a tag with web/app is built there (npm ci with
    no install scripts, then npm run build) after migrate and before the images; a failed build restarts
    nothing and puts the copy back."""
    world.run("v0.1.0")
    (world.work / "web" / "app").mkdir(parents=True)
    (world.work / "web" / "app" / "package.json").write_text("{}\n", encoding="utf-8")
    _commit(world.work, "0.4.0", ["## [0.4.0]\n\n- a page\n"], "v0.4.0")
    _git(world.work, "push", "-q", "origin", "main", "--tags")
    fake = tmp_path / "fake_npm.py"
    fake.write_text("import json, os, sys\nwith open(os.environ['FAKE_LOG'], 'a', encoding='utf-8') as out:\n"
                    "    out.write(json.dumps(['npm', os.getcwd(), *sys.argv[1:]]) + chr(10))\n"
                    "sys.exit(int(os.environ.get('FAKE_NPM_FAIL', '0')))\n", encoding="utf-8")
    monkeypatch.setenv("PDA_UPGRADE_NPM", f"{Path(sys.executable).as_posix()} {fake.as_posix()}")
    monkeypatch.setenv("FAKE_NPM_FAIL", "1")
    before = len(world.entries())
    with pytest.raises(upgrade.Refused, match="npm ci failed"):
        world.run("v0.4.0")
    assert _head(world.release) == "v0.1.0" and world.entries()[-1][0] == "npm"
    monkeypatch.setenv("FAKE_NPM_FAIL", "0")
    assert world.run("v0.4.0") == 0
    steps = [e[0] if e[0] != "docker" else e[-1] for e in world.entries()[before:]]
    assert steps[-5:] == ["migrate", "npm", "npm", "build", "-d"], steps
    ci, build = world.entries()[-4], world.entries()[-3]
    assert Path(ci[1]) == world.release / "web" / "app" and ci[2:] == ["ci", "--no-audit", "--no-fund", "--ignore-scripts"]
    assert build[2:] == ["run", "build"]
