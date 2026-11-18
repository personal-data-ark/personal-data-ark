"""The live stack's own pinned copy, and the one deliberate command that moves it (DR-118).

The live compose project runs from a **release copy**: a clone of the Ark's repository of its own,
checked out (detached) at a **tag**, never at a branch, and changed by nothing but this command. A
merge on the development checkout no longer reaches the live stack at its next restart: the compose
files' bind mounts (`../gateway`, `../sources`...) are relative to the compose file, so the live
project, started from the release copy's `deploy/`, reads the release copy's code alone.

    python -m pda.upgrade TAG [--release DIR] [--project NAME] [--file NAME ...] [--from URL] [--dry-run]
                              [--prepare]

In order: (1) fetch the tags into the release copy (a clone made on first use from the development
checkout's `origin`; never a tag moved since it was fetched); (2) refuse a name that is no tag (a branch,
a commit) and a copy with any change of its own; (3) check the tag out, detached; (4) `python -m store
migrate` from the release copy (on failure the copy goes back to where it was, and nothing restarts);
(5) build the page (`npm ci`, `npm run build` in web/app: its built files are no part of the repository)
and the images, and (6) start the live project from the release copy's compose files (the ones it runs with
now, from `docker compose ls`, or `--file`); (7) print what changed: the CHANGELOG between the old tag
and the new. `--prepare` stops after (3): the first move, before the live stack's private files are
in the copy. `scripts/upgrade-live.ps1` and `scripts/upgrade-live.sh` run it with the checkout's `.venv`.

The release copy holds the live stack's own private files (`settings.yaml`, `deploy/.env`,
`deploy/services.local.yaml`, `secrets/`, the names file): gitignored, so no checkout touches them;
deploy/README.md says how to move them there once.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MARK = "pda.release"            # git config of a release copy this command made (never a checkout's)
TEST_PROJECTS = frozenset({"pda-test"})
STEPS = ("fetch", "check", "checkout", "migrate", "build", "up", "changes")


class Refused(Exception):
    """Nothing changed: the reason is said."""


def docker_command() -> list[str]:
    """`docker`; the tests' stand-in (PDA_UPGRADE_DOCKER) only when a test also sets PDA_UPGRADE_TEST=1."""
    if os.environ.get("PDA_UPGRADE_TEST") == "1" and os.environ.get("PDA_UPGRADE_DOCKER"):
        return shlex.split(os.environ["PDA_UPGRADE_DOCKER"])
    return ["docker"]


def npm_command() -> list[str] | None:
    """npm (npm.cmd on Windows); the tests' stand-in (PDA_UPGRADE_NPM) only with PDA_UPGRADE_TEST=1."""
    if os.environ.get("PDA_UPGRADE_TEST") == "1" and os.environ.get("PDA_UPGRADE_NPM"):
        return shlex.split(os.environ["PDA_UPGRADE_NPM"])
    found = shutil.which("npm")
    return [found] if found else None


def _run(cmd: list[str], cwd: Path | None = None, env: dict | None = None, check: bool = True,
         timeout: int = 1800) -> subprocess.CompletedProcess:
    done = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    if check and done.returncode != 0:
        raise Refused(f"{' '.join(cmd[:3])} ... failed: {(done.stderr or done.stdout).strip()[-400:]}")
    return done


def git(release: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    done = _run(["git", "-C", str(release), *args], check=False, timeout=600)
    if check and done.returncode != 0:
        word = next(a for a in args if not a.startswith("-") and "=" not in a)
        raise Refused(f"git {word} failed: {(done.stderr or done.stdout).strip()[-400:]}")
    return done


def default_release(repo: Path = REPO) -> Path:
    """The release copy: PDA_RELEASE_DIR, else this folder when it is a release copy itself, else a
    folder beside the development checkout, `<checkout>-live`."""
    if os.environ.get("PDA_RELEASE_DIR"):
        return Path(os.environ["PDA_RELEASE_DIR"])
    if is_release(repo):
        return repo
    return repo.parent / f"{repo.name}-live"


def is_release(folder: Path) -> bool:
    done = subprocess.run(["git", "-C", str(folder), "config", "--get", MARK], text=True, capture_output=True)
    return done.returncode == 0 and done.stdout.strip() == "true"


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def compose_files(project: str, release: Path, named: list[str]) -> list[Path]:
    """The release copy's compose files for the live project: those it runs with now (by their names,
    from `docker compose ls`), or those named (`--file`, a name under deploy/)."""
    if not named:
        done = _run([*docker_command(), "compose", "ls", "--all", "--format", "json"], timeout=120)
        try:
            projects = json.loads(done.stdout or "[]")
        except json.JSONDecodeError:
            raise Refused("docker compose ls gave no list of projects") from None
        found = next((p for p in projects if p.get("Name") == project), None)
        if not found or not found.get("ConfigFiles"):
            raise Refused(f"the project {project} is not there to read its compose files from: name them with --file")
        named = [re.split(r"[\\/]", f.strip())[-1] for f in found["ConfigFiles"].split(",") if f.strip()]
    files = []
    for name in named:
        if not re.fullmatch(r"compose(?:\.[a-z0-9-]+)?\.yaml", name):
            raise Refused(f"not one of the Ark's compose files: {name!r}")
        files.append(release / "deploy" / name)
    if files[0].name != "compose.yaml":
        raise Refused("the live project's first compose file must be deploy/compose.yaml")
    return files


def changes(release: Path, old: str | None, new: str) -> str:
    """The CHANGELOG's entries between the old tag and the new (all of the new tag's when there was none)."""
    text = git(release, "show", f"{new}:CHANGELOG.md", check=False).stdout
    if not text:
        return "(no CHANGELOG at this tag)"
    lines = text.splitlines()
    heads = [i for i, line in enumerate(lines) if line.startswith("## ")]
    if not heads:
        return text
    if old:
        version = old.removeprefix("v")
        end = next((i for i in heads if re.match(rf"## \[v?{re.escape(version)}\]", lines[i])), None)
        if end is not None:
            return "\n".join(lines[heads[0]:end]).strip() or "(nothing new in the CHANGELOG)"
        added = git(release, "diff", "--no-color", "-U0", old, new, "--", "CHANGELOG.md", check=False).stdout
        return "\n".join(line[1:] for line in added.splitlines()
                         if line.startswith("+") and not line.startswith("+++")).strip() or "(nothing new in the CHANGELOG)"
    end = heads[1] if len(heads) > 1 else len(lines)
    return "\n".join(lines[heads[0]:end]).strip()


def upgrade(tag: str, release: Path, project: str = "pda", files: list[str] = (), source: str | None = None,
            dry_run: bool = False, prepare: bool = False, say=print, repo: Path = REPO) -> int:
    """Move the live project to `tag` (module docstring). Raises Refused, having changed nothing, or,
    after the checkout, having put the copy back."""
    if project in TEST_PROJECTS:
        raise Refused(f"{project} is the tests' project, never the live one")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", tag) or ".." in tag:
        raise Refused(f"not a tag name: {tag!r}")
    if _same(release, repo) and not is_release(repo):
        raise Refused("the release copy cannot be the development checkout: name another folder (--release)")
    fresh = not release.exists()
    if not fresh:
        if not (release / ".git").exists():
            raise Refused(f"{release} is there and is no git copy: name another folder (--release)")
        if not is_release(release):
            raise Refused(f"{release} was not made by this command (no {MARK} in its git config): "
                          "never a development checkout")
    url = source or git(repo, "remote", "get-url", "origin").stdout.strip()
    plan = (f"upgrade: {'make the release copy ' + str(release) + ' from ' + url if fresh else 'the release copy ' + str(release)}"
            f"; the tag {tag}; the project {project}")
    say(plan)
    if dry_run:
        say("upgrade: steps (nothing run): " + ", ".join(STEPS))
        return 0
    # 1. fetch
    if fresh:
        _run(["git", "clone", "--quiet", "--no-checkout", url, str(release)], timeout=1800)
        git(release, "config", MARK, "true")
        say(f"upgrade: step 1: made the release copy {release}")
    # never --force: a tag moved upstream since this copy fetched it is refused here
    git(release, "fetch", "--tags", "origin")
    say("upgrade: step 1: fetched the tags")
    # 2. check: a tag, and a copy with no change of its own
    sha = git(release, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", check=False).stdout.strip()
    if not sha:
        raise Refused(f"{tag!r} is no tag: the live copy runs a tagged commit alone (tag it, push the tag, run again)")
    # the commit the copy is at; none when it was never checked out (made, then refused, before step 3)
    head = None
    if not fresh and git(release, "ls-files").stdout.strip():
        head = git(release, "rev-parse", "--verify", "--quiet", "HEAD", check=False).stdout.strip() or None
    old = None
    if head:
        dirty = git(release, "status", "--porcelain").stdout.strip()
        if dirty:
            raise Refused(f"the release copy has changes of its own (git status: {dirty.splitlines()[0]} ...): "
                          "it is changed by this command alone")
        old = git(release, "describe", "--tags", "--exact-match", "HEAD", check=False).stdout.strip() or None
    compose = [] if prepare else compose_files(project, release, list(files))
    npm = npm_command()
    if not prepare and npm is None and git(release, "cat-file", "-e", f"{sha}:web/app/package.json", check=False).returncode == 0:
        raise Refused("no npm here: the page is built from the tag's web/app (Node.js 24.15 or 22.22)")
    say(f"upgrade: step 2: {tag} is {sha[:12]}; the copy is clean" + (f" at {old}" if old else ""))
    # 3. checkout
    git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", sha)
    say(f"upgrade: step 3: checked out {tag}")
    if prepare:
        say(f"upgrade: prepared: {release} is at {tag}; nothing migrated or restarted. Move the live stack's "
            "private files into it (deploy/README.md, \"The live copy\"), then run this again without --prepare.")
        return 0
    def back(why: str) -> Refused:
        if head:
            git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", head)
        return Refused(f"{why}, nothing restarted; the copy is back where it was{' (' + old + ')' if old else ''}")

    # 4. migrate, from the release copy, with its own code
    python = release / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = _run([str(python) if python.exists() else sys.executable, "-m", "store", "migrate"], cwd=release,
                env=env, check=False, timeout=600)
    if done.returncode != 0:
        raise back(f"python -m store migrate failed ({(done.stderr or done.stdout).strip()[-400:]})")
    say("upgrade: step 4: migrated the store")
    # 5. build: the page (its built files are no part of the repository), then the images
    app = release / "web" / "app"
    if (app / "package.json").exists():
        for args in (["ci", "--no-audit", "--no-fund", "--ignore-scripts"], ["run", "build"]):
            done = _run([*npm, *args], cwd=app, check=False, timeout=1800)
            if done.returncode != 0:
                raise back(f"npm {args[0]} failed in web/app ({(done.stderr or done.stdout).strip()[-400:]})")
        say("upgrade: step 5: built the page")
    # 5. the images, 6. up: the live project from the release copy's compose files
    prefix = [*docker_command(), "compose", "-p", project, *[a for f in compose for a in ("-f", str(f))]]
    _run([*prefix, "build"], cwd=release / "deploy", timeout=3600)
    say("upgrade: step 5: built the images")
    _run([*prefix, "up", "-d"], cwd=release / "deploy", timeout=1800)
    say(f"upgrade: step 6: {project} restarted from {release} at {tag}")
    # 7. what changed
    say(f"upgrade: step 7: what changed{' since ' + old if old else ''}:\n" + changes(release, old, tag))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.upgrade", description=__doc__.split("\n\n")[0])
    parser.add_argument("tag", help="the tag to run live (never a branch or a commit)")
    parser.add_argument("--release", type=Path, help="the release copy (default: <checkout>-live beside this one)")
    parser.add_argument("--project", default="pda", help="the live compose project (default: pda)")
    parser.add_argument("--file", action="append", default=[], metavar="NAME",
                        help="a compose file under deploy/ (repeat; default: those the project runs with now)")
    parser.add_argument("--from", dest="source", help="where to clone from (default: this checkout's origin)")
    parser.add_argument("--dry-run", action="store_true", help="say what would happen, run nothing")
    parser.add_argument("--prepare", action="store_true",
                        help="make or move the copy to the tag and stop there: no migrate, no restart (the first move)")
    args = parser.parse_args(argv)
    try:
        return upgrade(args.tag, args.release or default_release(), args.project, args.file, args.source,
                       args.dry_run, args.prepare)
    except Refused as exc:
        print(f"upgrade: refused: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
