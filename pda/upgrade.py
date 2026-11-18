"""The live stack's own pinned copy, and the one deliberate command that moves it (DR-118, DR-125, DR-126).

The live compose project runs from a **release copy**: a clone of the Ark's repository of its own,
checked out (detached) at a **tag**, never at a branch, and changed by nothing but this command. A
merge on the development checkout no longer reaches the live stack at its next restart: the compose
files' bind mounts (`../gateway`, `../sources`...) are relative to the compose file, so the live
project, started from the release copy's `deploy/`, reads the release copy's code alone.

    python -m pda.upgrade TAG [--release DIR] [--project NAME] [--file NAME ...] [--from URL] [--dry-run]
                              [--prepare]

In order: (1) fetch the tags into the release copy (a clone made on first use from the development
checkout's `origin`; never a tag moved since it was fetched); (2) refuse a name that is no tag (a branch,
a commit), a copy with any change of its own, and a copy without the live stack's settings (`settings.yaml`
and `deploy/.env`: a copy without them would run the example's demo passwords and the made-up life); (3)
check the tag out; (4) build the page into a folder of its own (`npm ci`, `npm run build` in web/app: its
built files are no part of the repository) and the images (tagged `<project>-live`, which no checkout's
build uses); (5) `python -m store migrate` from the release copy; (6) swap the built page in and start the
live project from the release copy's compose files (the ones it runs with now, from `docker compose ls`,
or `--file`), waiting until its services are healthy; (7) print what changed: the CHANGELOG between the
old tag and the new. Any failure from (4) on puts the copy back at its old tag (and the old page); a
failure at (6) also brings the old stack back up from it; the message says which. `--prepare` stops after
(3) and needs no private files: the first move, before the live stack's private files are moved into the
copy. `scripts/upgrade-live.ps1` and `scripts/upgrade-live.sh` run it with the checkout's `.venv`.

The release copy holds the live stack's own private files (`settings.yaml`, `deploy/.env`,
`deploy/services.local.yaml`, `secrets/`, the names file): gitignored, so no checkout touches them;
deploy/README.md says how to move them there once. Every git call runs as Part K's reads do (no pager, no
fsmonitor hook, no optional locks, no prompt); a URL's user and password are never printed nor stored.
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
import urllib.parse
from pathlib import Path

from pda import release as release_module

REPO = Path(__file__).resolve().parent.parent
MARK = release_module.MARK      # git config of a release copy this command made (never a checkout's)
TEST_PROJECTS = frozenset({"pda-test"})
STEPS = ("fetch", "check", "checkout", "build", "migrate", "up", "changes")
# The live stack's settings: a copy without them would run the example's (DR-125). The others it holds
# (deploy/services.local.yaml, secrets/, a names file) are said by --prepare when the checkout still has them.
PRIVATE = ("settings.yaml", "deploy/.env")
ALSO_PRIVATE = ("deploy/services.local.yaml", "secrets")   # and the names theme (pda.names.THEME_FILE)
PAGE_NEXT = Path("build") / "page-next"          # web/app/build/ (gitignored): the page built, not yet served
PAGE_PREVIOUS = Path("build") / "page-previous"  # the page served before, until the new stack is up
WAIT_S = 600                                     # `up --wait`: the services healthy within ten minutes


class Refused(Exception):
    """Nothing changed, or the copy was put back: the reason is said."""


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


_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/@\s]*@")


def scrub(text: str) -> str:
    """`text` with any URL's user and password taken out (a git error may repeat the URL it was given)."""
    return _USERINFO.sub(r"\1", text or "")


def safe_url(url: str) -> tuple[str, bool]:
    """(the URL without its user and password, whether it held a credential). An http(s) or ftp(s) URL's
    user part is a credential (a token is often given as the user); any URL's password is one; the user of
    an ssh URL or of git's `user@host:path` form is a login name, kept."""
    parts = urllib.parse.urlsplit(url)
    if not parts.scheme or "@" not in parts.netloc:
        return url, False
    userinfo, _, host = parts.netloc.rpartition("@")
    if parts.scheme.lower() in ("http", "https", "ftp", "ftps"):
        return urllib.parse.urlunsplit(parts._replace(netloc=host)), True
    if ":" in userinfo:
        user = userinfo.split(":", 1)[0]
        return urllib.parse.urlunsplit(parts._replace(netloc=f"{user}@{host}")), True
    return url, False


def _run(cmd: list[str], cwd: Path | None = None, env: dict | None = None, check: bool = True,
         timeout: int = 1800) -> subprocess.CompletedProcess:
    """Run `cmd`; a failure, a time-out or a command not there is Refused, never a traceback."""
    word = " ".join([Path(cmd[0]).name, *cmd[1:3]])
    try:
        done = subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Refused(f"{scrub(word)} ... took longer than {timeout} s and was stopped") from None
    except OSError as exc:
        raise Refused(f"{scrub(word)} ... could not run ({type(exc).__name__}: {exc.strerror or exc})") from None
    if check and done.returncode != 0:
        raise Refused(f"{scrub(word)} ... failed: {scrub((done.stderr or done.stdout).strip()[-400:])}")
    return done


def git(release: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """git in `release`, hardened as Part K's reads (action_agent/tasks.py `_git_read`)."""
    done = _run(["git", *release_module.GIT_FLAGS, "-C", str(release), *args], check=False, timeout=600,
                env=release_module.git_env())
    if check and done.returncode != 0:
        word = next(a for a in args if not a.startswith("-") and "=" not in a)
        raise Refused(f"git {word} failed: {scrub((done.stderr or done.stdout).strip()[-400:])}")
    return done


def default_release(repo: Path = REPO) -> Path:
    """The release copy: PDA_RELEASE_DIR, else this folder when it is a release copy itself, else the copy
    this checkout recorded (its last move), else a folder beside the development checkout, `<checkout>-live`."""
    if os.environ.get(release_module.DIR_VARIABLE):
        return Path(os.environ[release_module.DIR_VARIABLE])
    if is_release(repo):
        return repo
    return release_module.recorded(repo) or repo.parent / f"{repo.name}-live"


def is_release(folder: Path) -> bool:
    """A release copy: its own git config (`--local` alone) holds the mark."""
    return release_module.is_release(folder)


_same = release_module.same


def _loose(folder: Path) -> list[str]:
    """Why another account could change `folder` (Windows: a folder at a drive's root inherits the root's
    access list, which lets every signed-in account make and change files there), or []."""
    from pda import secret_files

    if not secret_files.WINDOWS:
        return []
    return secret_files.problems(folder)


def _lock(folder: Path, say) -> None:
    """Lock the copy's folder as the repository locks its private folders (pda/secret_files.py: you, SYSTEM
    and the Administrators, inheriting nothing; what is inside inherits that) when another account could
    change it; Refused when it stays loose."""
    from pda import secret_files

    found = _loose(folder)
    if not found:
        return
    try:
        secret_files.lock(folder)
    except OSError as exc:
        raise Refused(f"{folder} may be changed by other accounts ({'; '.join(found)}) and could not be locked "
                      f"({exc}): lock it to you, SYSTEM and the Administrators, or name a folder in your profile "
                      "(--release)") from None
    still = _loose(folder)
    if still:
        raise Refused(f"{folder} may still be changed by other accounts ({'; '.join(still)}): name a folder in "
                      "your profile (--release)")
    say(f"upgrade: locked {folder} to you, SYSTEM and the Administrators (it inherited: {'; '.join(found)})")


def compose_files(project: str, release: Path, named: list[str]) -> tuple[list[Path], Path | None]:
    """The release copy's compose files for the live project, and the folder the project runs from now
    (None when it is not there): those it runs with now (by their names, from `docker compose ls`), or
    those named (`--file`, a name under deploy/)."""
    done = _run([*docker_command(), "compose", "ls", "--all", "--format", "json"], timeout=120, check=not named)
    try:
        projects = json.loads(done.stdout or "[]") if done.returncode == 0 else []
    except json.JSONDecodeError:
        if not named:
            raise Refused("docker compose ls gave no list of projects") from None
        projects = []
    found = next((p for p in projects if isinstance(p, dict) and p.get("Name") == project), None)
    running = [f.strip() for f in (found or {}).get("ConfigFiles", "").split(",") if f.strip()]
    before = Path(running[0]).parent if running else None
    if not named:
        if not running:
            raise Refused(f"the project {project} is not there to read its compose files from: name them with --file")
        named = [re.split(r"[\\/]", f)[-1] for f in running]
    files = []
    for name in named:
        if not re.fullmatch(r"compose(?:\.[a-z0-9-]+)?\.yaml", name):
            raise Refused(f"not one of the Ark's compose files: {name!r}")
        files.append(release / "deploy" / name)
    if files[0].name != "compose.yaml":
        raise Refused("the live project's first compose file must be deploy/compose.yaml")
    return files, before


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
        added = git(release, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "-U0", old, new, "--",
                    "CHANGELOG.md", check=False).stdout
        return "\n".join(line[1:] for line in added.splitlines()
                         if line.startswith("+") and not line.startswith("+++")).strip() or "(nothing new in the CHANGELOG)"
    end = heads[1] if len(heads) > 1 else len(lines)
    return "\n".join(lines[heads[0]:end]).strip()


def _missing(release: Path) -> list[str]:
    return [name for name in PRIVATE if not (release / name).is_file()]


class _Page:
    """The page built into web/app/build/page-next, swapped in only when whole, and swapped back on a
    rollback: the page served never holds half a build."""

    def __init__(self, app: Path):
        self.app, self.swapped = app, False

    @property
    def dist(self) -> Path:
        return self.app / "dist"

    def clear(self) -> None:
        for each in (PAGE_NEXT, PAGE_PREVIOUS):
            shutil.rmtree(self.app / each, ignore_errors=True)

    def swap(self) -> None:
        nxt, prev = self.app / PAGE_NEXT, self.app / PAGE_PREVIOUS
        if not (nxt / "index.html").is_file():
            raise Refused("the page's build left no index.html: not served")
        shutil.rmtree(prev, ignore_errors=True)
        if self.dist.exists():
            os.replace(self.dist, prev)
        os.replace(nxt, self.dist)
        self.swapped = True

    def back(self) -> None:
        if not self.swapped:
            return
        prev = self.app / PAGE_PREVIOUS
        shutil.rmtree(self.dist, ignore_errors=True)
        if prev.exists():
            os.replace(prev, self.dist)
        self.swapped = False


def upgrade(tag: str, release: Path, project: str = "pda", files: list[str] = (), source: str | None = None,
            dry_run: bool = False, prepare: bool = False, say=print, repo: Path = REPO) -> int:
    """Move the live project to `tag` (module docstring). Raises Refused, having changed nothing, or,
    after the checkout, having put the copy (and, after a failed start, the old stack) back."""
    if project in TEST_PROJECTS:
        raise Refused(f"{project} is the tests' project, never the live one")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", tag) or ".." in tag:
        raise Refused(f"not a tag name: {tag!r}")
    if _same(release, repo) and not is_release(repo):
        raise Refused("the release copy cannot be the development checkout: name another folder (--release)")
    fresh = not release.exists()
    if not fresh:
        if not (release / ".git").is_dir():
            raise Refused(f"{release} is there and is no git copy of its own: name another folder (--release)")
        if not is_release(release):
            raise Refused(f"{release} was not made by this command (no {MARK} in its own git config): "
                          "never a development checkout")
    if not prepare:
        missing = list(PRIVATE) if fresh else _missing(release)
        if missing:
            raise Refused(f"{'a new release copy' if fresh else str(release)} has no {' and no '.join(missing)}: "
                          "without them the live project would run the example's demo passwords and the made-up "
                          f"life. Run `python -m pda.upgrade {tag} --prepare` first, move the live stack's private "
                          "files into the copy (deploy/README.md, \"The live copy\"), then run this again")
    given = source or git(repo, "remote", "get-url", "origin").stdout.strip()
    shown, credential = safe_url(given)
    if credential:
        say(f"upgrade: WARNING: the URL {shown} was given with a user or password in it: it is used for this "
            "fetch alone, never printed nor kept in the copy (use git's credential helper instead)")
    plan = (f"upgrade: {'make the release copy ' + str(release) + ' from ' + shown if fresh else 'the release copy ' + str(release)}"
            f"; the tag {tag}; the project {project}")
    say(plan)
    if dry_run:
        say("upgrade: steps (nothing run): " + ", ".join(STEPS))
        return 0
    # 1. fetch
    if fresh:
        release.mkdir(parents=True)
        try:
            _lock(release, say)
            _run(["git", *release_module.GIT_FLAGS, "clone", "--quiet", "--no-checkout", given, str(release)],
                 timeout=1800, env=release_module.git_env())
        except Refused:
            shutil.rmtree(release, ignore_errors=True)
            raise
        if credential:
            git(release, "remote", "set-url", "origin", shown)
        git(release, "config", "--local", MARK, "true")
        say(f"upgrade: step 1: made the release copy {release}")
    else:
        _lock(release, say)
    # never --force: a tag moved upstream since this copy fetched it is refused here
    git(release, "fetch", "--tags", given if credential else "origin")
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
    compose, before = ([], None) if prepare else compose_files(project, release, list(files))
    npm = npm_command()
    if not prepare and npm is None and git(release, "cat-file", "-e", f"{sha}:web/app/package.json", check=False).returncode == 0:
        raise Refused("no npm here: the page is built from the tag's web/app (Node.js 24.15 or 22.22)")
    say(f"upgrade: step 2: {tag} is {sha[:12]}; the copy is clean" + (f" at {old}" if old else ""))
    # 3. checkout
    git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", sha)
    release_module.record(repo, release)
    say(f"upgrade: step 3: checked out {tag}")
    if prepare:
        from pda import names

        theme = names.THEME_FILE.name
        here = [name for name in (*PRIVATE, *ALSO_PRIVATE, theme) if (repo / name).exists() and not (release / name).exists()]
        say(f"upgrade: prepared: {release} is at {tag}; nothing built, migrated or restarted. Move the live stack's "
            "private files into it (deploy/README.md, \"The live copy\")"
            + (f" (this checkout still holds {', '.join(here)})" if here else "")
            + ", then run this again without --prepare.")
        return 0
    return _move(tag, release, project, compose, before, head, old, say)


def _move(tag: str, release: Path, project: str, compose: list[Path], before: Path | None, head: str | None,
          old: str | None, say) -> int:
    """Steps 4 to 7, with the copy at `tag`: any failure goes through the same rollback."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PDA_IMAGE_TAG"] = f"{project}-live"       # the live images' own tag (release.image_tag, DR-125)
    deploy = release / "deploy"
    prefix = [*docker_command(), "compose", "-p", project, *[a for f in compose for a in ("-f", str(f))]]
    up = [*prefix, "up", "-d", "--wait", "--wait-timeout", str(WAIT_S)]
    page = _Page(release / "web" / "app")
    state = {"migrated": False, "started": False}

    def back(why: str) -> Refused:
        said = [why]
        page.back()
        page.clear()
        if head:
            try:
                git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", head)
                said.append(f"the copy is back at {old or head[:12]}")
            except Refused as exc:
                said.append(f"the copy could NOT be put back ({exc}): check it out by hand at {old or head[:12]}")
        else:
            said.append(f"nothing was there before: the copy stays at {tag}, never started")
        if not state["started"]:
            said.append("nothing restarted; " + ("the store was migrated (a release's schema keeps the previous "
                                                 "release's code working, DR-126)" if state["migrated"]
                                                 else "the store was not migrated"))
        elif head and before is not None and _same(before, deploy):
            try:
                _run([*prefix, "build"], cwd=deploy, env=env, timeout=3600)
                _run(up, cwd=deploy, env=env, timeout=WAIT_S + 300)
                said.append(f"the old stack ({old or head[:12]}) is back up")
            except Refused as exc:
                said.append(f"the old stack did NOT come back up ({exc}): start it from {deploy} by hand")
        elif before is not None:
            said.append(f"the live project ran from {before} before; it was not started from there again (the live "
                        "stack's private files are in the copy now): fix the cause and run this again")
        else:
            said.append(f"nothing was running as {project} before")
        return Refused("; ".join(said))

    npm = npm_command()
    try:
        # 4. build: the page into a folder of its own (its built files are no part of the repository), then
        # the images under the live project's own tag; the store and the running stack are untouched so far
        built_page = (page.app / "package.json").exists()
        if built_page:
            page.clear()
            for args in (["ci", "--no-audit", "--no-fund", "--ignore-scripts"],
                         ["run", "build", "--", "--outDir", PAGE_NEXT.as_posix(), "--emptyOutDir"]):
                done = _run([*npm, *args], cwd=page.app, check=False, timeout=1800)
                if done.returncode != 0:
                    raise Refused(f"npm {args[0]} failed in web/app ({scrub((done.stderr or done.stdout).strip()[-400:])})")
            say("upgrade: step 4: built the page")
        _run([*prefix, "build"], cwd=deploy, env=env, timeout=3600)
        say(f"upgrade: step 4: built the images ({env['PDA_IMAGE_TAG']})")
        # 5. migrate, from the release copy, with its own code
        python = release / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
        state["migrated"] = True
        done = _run([str(python) if python.exists() else sys.executable, "-m", "store", "migrate"], cwd=release,
                    env=env, check=False, timeout=600)
        if done.returncode != 0:
            raise Refused(f"python -m store migrate failed ({scrub((done.stderr or done.stdout).strip()[-400:])})")
        say("upgrade: step 5: migrated the store")
        # 6. up: the page swapped in whole, then the live project from the release copy's compose files,
        # called restarted only once its services are healthy
        if built_page:
            page.swap()
        state["started"] = True
        _run(up, cwd=deploy, env=env, timeout=WAIT_S + 300)
        shutil.rmtree(page.app / PAGE_PREVIOUS, ignore_errors=True)
        say(f"upgrade: step 6: {project} restarted from {release} at {tag}, its services healthy")
    except Refused as exc:
        raise back(str(exc)) from None
    except Exception as exc:  # anything else on the way: the same rollback, never a traceback
        raise back(f"{type(exc).__name__}: {scrub(str(exc))[-400:]}") from None
    # 7. what changed
    say(f"upgrade: step 7: what changed{' since ' + old if old else ''}:\n" + changes(release, old, tag))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.upgrade", description=__doc__.split("\n\n")[0])
    parser.add_argument("tag", help="the tag to run live (never a branch or a commit)")
    parser.add_argument("--release", type=Path, help="the release copy (default: the one this checkout moved last, "
                        "else <checkout>-live beside this one)")
    parser.add_argument("--project", default="pda", help="the live compose project (default: pda)")
    parser.add_argument("--file", action="append", default=[], metavar="NAME",
                        help="a compose file under deploy/ (repeat; default: those the project runs with now)")
    parser.add_argument("--from", dest="source", help="where to clone from (default: this checkout's origin)")
    parser.add_argument("--dry-run", action="store_true", help="say what would happen, run nothing")
    parser.add_argument("--prepare", action="store_true",
                        help="make or move the copy to the tag and stop there, without the live stack's private "
                             "files: no build, migrate or restart (the first move)")
    args = parser.parse_args(argv)
    try:
        return upgrade(args.tag, args.release or default_release(), args.project, args.file, args.source,
                       args.dry_run, args.prepare)
    except Refused as exc:
        print(f"upgrade: refused: {exc}", file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"upgrade: refused: {type(exc).__name__}: {scrub(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
