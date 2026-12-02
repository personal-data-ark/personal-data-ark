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
a commit), a copy with any change of its own, a copy git cannot read (git's own error said), and a copy
without the live stack's settings (`settings.yaml` and `deploy/.env`: a copy without them would run the
example's demo passwords and the made-up life); (3) build, beside the running stack: a worktree of the copy
at the tag (`build/release-next` in it, gitignored), the page from its web/app (`npm ci`, `npm run build`:
its built files are no part of the repository) and the images from its compose files (tagged
`<project>-next`), while the copy's own tree, its page, the store and the running stack stay as they were
(DR-131); then, in one step: (4) switch the copy to the tag and swap the built page in whole, (5) `python -m
store migrate` from the copy, (6) the images re-tagged `<project>-live` (which no checkout's build uses) and
the live project started from the copy's compose files (the ones it runs with now, from `docker compose ls`,
or `--file`), waiting until its services are healthy; (7) print what changed: the CHANGELOG between the old
tag and the new. A failure before (4) changes nothing (the images built stay tagged `<project>-next`, unused);
a failure from (4) on puts the copy back at its old tag and the old page, and a failure at (6) also brings
the old stack back up from it; the message says which. `--prepare` fetches, checks and checks the tag out,
then stops, and needs no private files: the first move, before the live stack's private files are moved into
the copy (a copy already checked out at another tag is refused: that is a move, with its build). It never runs
elevated (an Administrators token, or root): the copy would belong to the administrators, and git refuses an
ordinary account's reads of it. `scripts/upgrade-live.ps1` and `scripts/upgrade-live.sh` run it with the
checkout's `.venv`.

The release copy holds the live stack's own private files (`settings.yaml`, `deploy/.env`,
`deploy/services.local.yaml`, `secrets/`, the names file): gitignored, so no checkout touches them;
deploy/README.md says how to move them there once. Every git call runs as Part K's reads do (no pager, no
fsmonitor hook, no optional locks, no prompt, no hook, nothing an outer git handed down: pda/release.py); a URL's
user, password and query are never printed nor stored.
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
from typing import NamedTuple

from pda import release as release_module

REPO = Path(__file__).resolve().parent.parent
MARK = release_module.MARK      # git config of a release copy this command made (never a checkout's)
TEST_PROJECTS = frozenset({"ark-test", "pda-test"})   # the tests' project, and its name before DR-311
STEPS = ("fetch", "check", "build", "switch", "migrate", "up", "changes")
WINDOW_LINE = "settings: the calendar's window: "     # `python -m store migrate`'s line naming it (DR-246)
# The live stack's settings: a copy without them would run the example's (DR-125). The others it holds
# (deploy/services.local.yaml, secrets/, a names file) are said by --prepare when the checkout still has them.
PRIVATE = ("settings.yaml", "deploy/.env")
ALSO_PRIVATE = ("deploy/services.local.yaml", "secrets")   # and the names theme (pda.names.THEME_FILE)
PAGE_NEXT = Path("build") / "page-next"          # web/app/build/ (gitignored): the page built, not yet served
PAGE_PREVIOUS = Path("build") / "page-previous"  # the page served before, until the new stack is up
STAGE = release_module.STAGE                       # in the copy (gitignored): a worktree at the new tag, built from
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


_URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s'\"<>]+")
_SCHEME = re.compile(r"(?i)^([a-z][a-z0-9+.-]*)://")
_TRANSPORT = re.compile(r"(?i)^[a-z][a-z0-9+.-]*::")       # git's `transport::address` (round 10)
# a host git would plausibly connect to: a dotted name, localhost or an IP literal, with a port of digits
_HOST = re.compile(r"(?i)(\[[0-9a-f:.]+\]|localhost|[a-z0-9-]+(\.[a-z0-9-]+)+)(:\d+)?")
NO_HELPER = ("-c", "credential.helper=")         # git: no credential helper (an empty value resets the list)
_NO_HELPER_HINT = ("; the URL names a user or a token, so git ran it with no credential helper (DR-134): if that "
                   "user is only a login name (as Azure DevOps' and Bitbucket's clone URLs give), set the origin "
                   "without it (git remote set-url origin https://HOST/PATH) so git's helper can sign in")


class Reading(NamedTuple):
    shown: str              # what may be printed: anything that could be a credential taken out
    held: bool              # whether the URL held one (a user part, a password, a query or a fragment)
    origin: str | None      # git's own reading without the credential, to store; None when the readings differ


def _split(rest: str) -> tuple[str, str, str, bool]:
    """git's reading of what follows `scheme://`: (the user part with its "@", the host and port, the path,
    whether a query or a fragment followed). The authority runs to the first "/", "?" or "#"; the user part
    is everything before the last "@" within it."""
    cut = re.search(r"[/?#]", rest)
    authority, tail = (rest[:cut.start()], rest[cut.start():]) if cut else (rest, "")
    user, at, host = authority.rpartition("@")
    mark = re.search(r"[?#]", tail)
    path = tail[:mark.start()] if mark else tail
    return user + at, host, path, bool(mark and tail[mark.end():])


def read_url(url: str) -> Reading:
    """A URL read twice (round 9 review, DR-164):

    - **git's reading**, for what is stored: the authority runs from after `scheme://` to the first "/",
      "?" or "#"; the user part is everything before the last "@" within it. The origin kept is the scheme,
      the host and port, and the path, as git would connect: never another host.
    - **the conservative reading**, for what is printed and for the credential decision: when git's host is
      no plausible host (a dotted name, localhost or an IP literal, with a port of digits), a raw "/", "?"
      or "#" may sit inside a password (`https://me:pa/ss@host/...`) or a token (`https://tok/en@host/...`),
      so everything up to the URL's last "@" may be a credential and is taken out. A URL git cannot use may
      be printed over-masked, never with a password.

    When the two differ (a host that is not plausible, with an "@" after its "/", "?" or "#"), `origin` is
    None, and the upgrade refuses the URL rather than store a host git did not connect to. The user part,
    the query and the fragment of an http(s) or ftp(s) URL are credentials (a token is often given as the
    user); the user of another scheme (ssh) is a login name, kept, its password taken out. A URL with no
    `scheme://` (git's `user@host:path`) is kept as it is.

    Round 10: git's `transport::address` (`http::http://u:p@host/r.git`, which git hands to git-remote-http)
    is read as its address, the transport kept in front; pip's `git+https://` (and `git+http://`) is read as
    https for its credential; and a backslash before the authority's end, which Git for Windows reads as "/"
    (`http://u:t@host:1\\@other/r.git` connects to `host:1`), makes the URL one read two ways: refused, never
    stored."""
    url = url.strip()
    found = _SCHEME.match(url)
    transport = None if found else _TRANSPORT.match(url)
    if transport:
        inner = read_url(url[transport.end():])
        front = transport.group(0)
        return Reading(front + inner.shown, inner.held, None if inner.origin is None else front + inner.origin)
    if not found:
        return Reading(url, False, url)
    scheme, rest = found.group(1), url[found.end():]
    cut = re.search(r"[/?#\\]", rest)
    if cut and cut.group() == "\\":
        tail = rest[rest.rindex("@") + 1:] if "@" in rest else rest
        _, host, path, _ = _split(tail.replace("\\", "/"))
        return Reading(f"{scheme}://{host}{path}", "@" in rest or "?" in rest or "#" in rest, None)
    user, host, path, query = _split(rest)
    login = ""
    if scheme.lower().removeprefix("git+") in ("http", "https", "ftp", "ftps"):
        held = query or bool(user)
    else:
        held = query or ":" in user
        login = user[:-1].split(":", 1)[0] + "@" if user else ""
    origin = f"{scheme}://{login}{host}{path}"
    if _HOST.fullmatch(host) or "@" not in rest[len(user) + len(host):]:
        return Reading(origin, bool(held), origin)
    _, host, path, _ = _split(rest[rest.rindex("@") + 1:])
    return Reading(f"{scheme}://{host}{path}", True, None)


# to the last @ on the line, "/" and spaces included (a password may hold them): an error line may lose more
# than the credential, never less (DR-134)
_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^\r\n]*@")     # quotes too: a password may hold one (DR-136)


def scrub(text: str) -> str:
    """`text` with every URL's user, password and query taken out (a git error may repeat the URL it was given):
    first anything between a scheme and the last @ on its line (a password may hold a raw @ or a space; what is
    printed loses the user too), then each URL by its conservative reading (`read_url`). Callers scrub the whole
    text before they cut it short, so a cut never leaves part of a credential behind (DR-164)."""
    return _URL.sub(lambda m: read_url(m.group(0)).shown, _USERINFO.sub(r"\1", text or ""))


def safe_url(url: str) -> tuple[str, bool]:
    """(the URL as it may be printed, whether it held a credential): `read_url`'s conservative reading."""
    reading = read_url(url)
    return reading.shown, reading.held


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
        raise Refused(f"{scrub(word)} ... failed: {scrub((done.stderr or done.stdout).strip())[-400:]}")
    return done


def git(release: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    """git in `release`, hardened as Part K's reads (action_agent/tasks.py `_git_read`)."""
    done = _run(["git", *release_module.GIT_FLAGS, "-C", str(release), *args], check=False, timeout=600,
                env=release_module.git_env())
    if check and done.returncode != 0:
        word = next(a for a in args if not a.startswith("-") and "=" not in a)
        raise Refused(f"git {word} failed: {scrub((done.stderr or done.stdout).strip())[-400:]}")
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


ENV_COMMAND = "python -m pda.settings env --write"


def _env_lines(text: str) -> dict[str, str]:
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.lstrip().startswith("#"))


def env_drift(release: Path) -> list[str] | None:
    """The names (never the values: deploy/.env holds the store's passwords) of what the copy's deploy/.env
    holds otherwise than `python -m pda.settings env` in the copy, with its own code and settings, would write
    now; None when the copy's release has no settings module to ask (round 9 review, DR-164). Refused when
    the settings cannot be read (the copy's own error, scrubbed)."""
    if not (release / "pda" / "settings.py").is_file() or not (release / "deploy" / ".env").is_file():
        return None
    python = release / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}       # as migrate runs
    done = _run([str(python) if python.exists() else sys.executable, "-m", "pda.settings", "env"], cwd=release,
                env=env, check=False, timeout=120)
    if done.returncode != 0:
        said = scrub((done.stderr or done.stdout).strip())[-400:]
        raise Refused(f"`python -m pda.settings env` failed in the copy ({said})")
    now = _env_lines(done.stdout or "")
    kept = _env_lines((release / "deploy" / ".env").read_text(encoding="utf-8", errors="replace"))
    return sorted(k for k in now.keys() | kept.keys() if now.get(k) != kept.get(k))


class _Page:
    """The page built into web/app/build/page-next, swapped in only when whole, and swapped back on a
    rollback: the page served never holds half a build."""

    def __init__(self, app: Path):
        # `moved`: the served page was moved aside to page-previous, so a rollback puts it back even when the
        # swap stopped before the new page was in (DR-300)
        self.app, self.swapped, self.moved = app, False, False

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
            self.moved = True
        os.replace(nxt, self.dist)
        self.swapped = True

    def back(self) -> None:
        if not (self.swapped or self.moved):
            return
        prev = self.app / PAGE_PREVIOUS
        shutil.rmtree(self.dist, ignore_errors=True)
        if prev.exists():
            os.replace(prev, self.dist)
        self.swapped = self.moved = False


def elevated() -> bool:
    """This process runs elevated: an administrator's token on Windows (IsUserAnAdmin reads the token), root
    elsewhere."""
    if os.name == "nt":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _readable(release: Path) -> None:
    """Refused, with git's own error and how to fix it, when git cannot read the copy (round 5, infrastructure
    LOW 1: dubious ownership, git missing, a corrupt .git), never "not made by this command"."""
    try:
        done = _run(["git", *release_module.GIT_FLAGS, "-C", str(release), "rev-parse", "--git-dir"], check=False,
                    timeout=120, env=release_module.git_env(release))
    except Refused as exc:
        raise Refused(f"git cannot read the release copy {release} ({exc}). {release_module.HOW_TO_FIX}") from None
    if done.returncode != 0:
        said = scrub((done.stderr or done.stdout).strip())[-400:] or f"git exited {done.returncode}"
        raise Refused(f"git cannot read the release copy {release} ({said}). {release_module.HOW_TO_FIX}")


def upgrade(tag: str, release: Path, project: str = "ark", files: list[str] = (), source: str | None = None,
            dry_run: bool = False, prepare: bool = False, say=print, repo: Path = REPO) -> int:
    """Move the live project to `tag` (module docstring). Raises Refused, having changed nothing, or,
    after the switch, having put the copy (and, after a failed start, the old stack) back."""
    if elevated():
        raise Refused("this runs as your daily account, never elevated (an administrator's token, or root): the "
                      "copy would belong to the administrators, and git refuses an ordinary account's reads of it. "
                      "Open an ordinary window and run it there")
    if project in TEST_PROJECTS:
        raise Refused(f"{project} is the tests' project, never the live one")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}", tag) or ".." in tag:
        raise Refused(f"not a tag name: {tag!r}")
    try:
        if _same(release, repo) and not is_release(repo):
            raise Refused("the release copy cannot be the development checkout: name another folder (--release)")
        fresh = not release.exists()
        if not fresh:
            if not (release / ".git").is_dir():
                raise Refused(f"{release} is there and is no git copy of its own: name another folder (--release)")
            _readable(release)
            if not is_release(release):
                raise Refused(f"{release} was not made by this command (no {MARK} in its own git config): "
                              "never a development checkout")
    except release_module.Unknown as exc:
        raise Refused(str(exc)) from None
    if not prepare:
        missing = list(PRIVATE) if fresh else _missing(release)
        if missing:
            raise Refused(f"{'a new release copy' if fresh else str(release)} has no {' and no '.join(missing)}: "
                          "without them the live project would run the example's demo passwords and the made-up "
                          f"life. Run `python -m pda.upgrade {tag} --prepare` first, move the live stack's private "
                          "files into the copy (deploy/README.md, \"The live copy\"), then run this again")
        # The stack starts from the copy's deploy/.env: one an older release or older settings wrote would
        # start it on values the settings no longer say (round 9 review, DR-164)
        drift = None if fresh else env_drift(release)
        if drift:
            raise Refused(f"the copy's deploy/.env is not what `{ENV_COMMAND}` writes from its settings now "
                          f"({len(drift)} differ: {', '.join(drift[:12])}{' ...' if len(drift) > 12 else ''}): run "
                          f"it in {release}, with the copy's .venv, then this again; nothing changed")
    given = source or git(repo, "remote", "get-url", "origin").stdout.strip()
    reading = read_url(given)
    shown, credential = reading.shown, reading.held
    if reading.origin is None:
        raise Refused(f"the URL {shown} (printed without anything that may be a credential) can be read two ways: "
                      "git would connect to the name before its first \"/\", \"?\" or \"#\" (or \"\\\", which Git "
                      "for Windows reads as \"/\"), which is no host name or not the one the rest names, while an "
                      "\"@\" after it suggests a user name or password holding one of them raw. Write a \"/\", "
                      "\"?\", \"#\", \"\\\" or \"@\" in a user name, password or token as %2F, %3F, %23, %5C or %40 "
                      "(or leave it out and let git's credential helper sign in); nothing was made (DR-164)")
    if credential:
        say(f"upgrade: WARNING: the URL {shown} was given with a user, password or query in it: it is used for this "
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
            # no credential helper for a clone or fetch with a token in the URL: used for them alone, never
            # kept by git's helper (Git for Windows' default keeps it in the Credential Manager: DR-134)
            _run(["git", *release_module.GIT_FLAGS, *(NO_HELPER if credential else ()), "clone", "--quiet",
                  "--no-checkout", given, str(release)],
                 timeout=1800, env=release_module.git_env())
            if credential:
                git(release, "remote", "set-url", "origin", reading.origin)
            git(release, "config", "--local", MARK, "true")
        except (Refused, KeyboardInterrupt) as exc:  # Ctrl+C too: the half-made copy goes, its URL with it (DR-136)
            shutil.rmtree(release, ignore_errors=True)
            if isinstance(exc, KeyboardInterrupt):
                raise Refused(f"interrupted (Ctrl+C) while making the copy: nothing was made ({release} removed)") from None
            raise Refused(f"{exc}{_NO_HELPER_HINT if credential else ''}") from None
        say(f"upgrade: step 1: made the release copy {release}")
    else:
        _lock(release, say)
    # never --force: a tag moved upstream since this copy fetched it is refused here
    try:
        git(release, *(NO_HELPER if credential else ()), "fetch", "--tags", given if credential else "origin")
    except KeyboardInterrupt:
        raise Refused("interrupted (Ctrl+C) while fetching the tags: nothing changed") from None
    except Refused as exc:
        raise Refused(f"{exc}{_NO_HELPER_HINT if credential else ''}") from None
    say("upgrade: step 1: fetched the tags")
    # 2. check: a tag, and a copy with no change of its own
    sha = git(release, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}^{{commit}}", check=False).stdout.strip()
    if not sha:
        raise Refused(f"{tag!r} is no tag: the live copy runs a tagged commit alone (tag it, push the tag, run again)")
    # the commit the copy is at; none when it was never checked out (made, then refused, before the switch)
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
    if prepare and head and head != sha:
        raise Refused(f"--prepare is the first move alone, and {release} is checked out at {old or head[:12]} already: "
                      f"moving it to {tag} is an upgrade, with its build (run this again without --prepare)")
    compose, before = ([], None) if prepare else compose_files(project, release, list(files))
    npm = npm_command()
    if not prepare and npm is None and git(release, "cat-file", "-e", f"{sha}:web/app/package.json", check=False).returncode == 0:
        raise Refused("no npm here: the page is built from the tag's web/app (Node.js 24.15 or 22.22)")
    say(f"upgrade: step 2: {tag} is {sha[:12]}; the copy is clean" + (f" at {old}" if old else ""))
    if prepare:
        # the first move: no live stack runs from the copy yet, so it is checked out here, nothing built
        git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", sha)
        _record(repo, release)
        from pda import names

        theme = names.THEME_FILE.name
        here = [name for name in (*PRIVATE, *ALSO_PRIVATE, theme) if (repo / name).exists() and not (release / name).exists()]
        say(f"upgrade: step 4: checked out {tag}")
        say(f"upgrade: prepared: {release} is at {tag}; nothing built, migrated or restarted. Move the live stack's "
            "private files into it (deploy/README.md, \"The live copy\")"
            + (f" (this checkout still holds {', '.join(here)})" if here else "")
            + ", then run this again without --prepare.")
        return 0
    return _move(tag, sha, release, project, compose, before, head, old, say, repo)


def _record(repo: Path, release: Path) -> None:
    try:
        release_module.record(repo, release)
    except (release_module.Unknown, OSError) as exc:
        raise Refused(f"the copy is at its tag, but this checkout could not record where it is ({exc}): set "
                      f"{release_module.DIR_VARIABLE} to {release}") from None


def _clear_stage(release: Path) -> None:
    """The build's worktree (build/release-next) gone, and git's note of it."""
    stage = release / STAGE
    if stage.exists():
        git(release, "worktree", "remove", "--force", str(stage), check=False)
        shutil.rmtree(stage, ignore_errors=True)
    git(release, "worktree", "prune", check=False)


def _page_folder(release: Path, env: dict, say) -> None:
    """The folder the copy's page mounts (its deploy/.env's PDA_QUALITY_DIR, or compose's default, the copy's
    build/model-quality), made as the user before the start: an older deploy/.env names none, and Docker would
    make it as root on Linux, where the nights and the red team could no longer write (round 10). Said, never
    fatal."""
    from pda import settings

    problem = settings.page_mount_made(release / "deploy" / ".env", environ=env, deploy=release / "deploy")
    if problem:
        say(f"upgrade: WARNING: {problem}")


def _move(tag: str, sha: str, release: Path, project: str, compose: list[Path], before: Path | None,
          head: str | None, old: str | None, say, repo: Path = REPO) -> int:
    """Steps 3 to 7: the build beside the running stack, then the switch, migrate and start in one step; any
    failure goes through the same rollback."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PDA_IMAGE_TAG"] = f"{project}-live"       # the live images' own tag (release.image_tag, DR-125)
    staged_env = {**env, "PDA_IMAGE_TAG": f"{project}-next"}
    deploy = release / "deploy"
    stage = release / STAGE
    prefix = [*docker_command(), "compose", "-p", project, *[a for f in compose for a in ("-f", str(f))]]
    # The stage's compose files read the copy's own deploy/.env (the stage, a worktree, has none of the
    # private files); their build contexts (`..`) are the stage's tree, at the tag.
    staged = [*docker_command(), "compose", "-p", project, "--env-file", str(deploy / ".env"),
              *[a for f in compose for a in ("-f", str(stage / "deploy" / f.name))]]
    # --force-recreate: the images hold the pinned packages alone and the code is mounted from the copy, so a
    # release that changes only code builds the same images; without it compose would leave every container
    # running the old release's code (DR-134). The rollback's start is the same command.
    up = [*prefix, "up", "-d", "--force-recreate", "--wait", "--wait-timeout", str(WAIT_S)]
    page = _Page(release / "web" / "app")
    state = {"switched": False, "migrated": False, "started": False}

    # 3. build, beside the running stack: the copy's tree, its page, the store and the stack stay as they were
    npm = npm_command()
    images: list[str] = []
    built_page = built = False
    try:
        _clear_stage(release)
        stage.parent.mkdir(parents=True, exist_ok=True)
        git(release, "-c", "advice.detachedHead=false", "worktree", "add", "--quiet", "--detach", str(stage), sha)
        staged_app = stage / "web" / "app"
        built_page = (staged_app / "package.json").exists()
        if built_page:
            for args in (["ci", "--no-audit", "--no-fund", "--ignore-scripts"],
                         ["run", "build", "--", "--outDir", PAGE_NEXT.as_posix(), "--emptyOutDir"]):
                done = _run([*npm, *args], cwd=staged_app, check=False, timeout=1800)
                if done.returncode != 0:
                    raise Refused(f"npm {args[0]} failed in web/app ({scrub((done.stderr or done.stdout).strip())[-400:]})")
            if not (staged_app / PAGE_NEXT / "index.html").is_file():
                raise Refused("the page's build left no index.html: not served")
            say("upgrade: step 3: built the page")
        built = True
        _run([*staged, "build"], cwd=stage / "deploy", env=staged_env, timeout=3600)
        listed = _run([*staged, "config", "--images"], cwd=stage / "deploy", env=staged_env, timeout=300).stdout
        images = sorted({line.strip() for line in (listed or "").splitlines()
                         if line.strip().endswith(f":{project}-next")})
        say(f"upgrade: step 3: built the images ({project}-next) from {tag}, beside the running stack")
    except (Exception, KeyboardInterrupt) as exc:  # anything on the way, Ctrl+C too: nothing changed, no traceback
        why = (str(exc) if isinstance(exc, Refused) else "interrupted (Ctrl+C)" if isinstance(exc, KeyboardInterrupt)
               else f"{type(exc).__name__}: {scrub(str(exc))[-400:]}")
        try:
            _clear_stage(release)
        except Refused:
            pass
        where = f"the copy stays at {old or head[:12]}" if head else "the copy was never checked out"
        raise Refused(f"{why}; nothing changed: {where}, its page, the store and the running stack as they were"
                      + (f"; what was built for {tag} stays tagged {project}-next, unused" if built else "")) from None

    def back(why: str) -> Refused:
        # Said first: putting it back may take a while (a build, a start), and a second Ctrl+C during it is
        # caught too, said with what is left to do by hand, never a traceback (DR-136).
        say(f"upgrade: {why}: putting the copy and the stack back as they were; let it finish")
        said = [why]
        command = " ".join(prefix)
        by_hand = f"build and start it by hand, in {deploy}: {command} build, then {command} up -d --force-recreate"
        try:
            page.back()
            page.clear()
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
            said.append(f"the page could NOT be put back ({type(exc).__name__}): run this again")
        if head:
            try:
                git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", head)
                said.append(f"the copy is back at {old or head[:12]}")
            except (Refused, KeyboardInterrupt) as exc:
                said.append(f"the copy could NOT be put back ({exc or 'interrupted'}): check it out by hand at "
                            f"{old or head[:12]}")
        else:
            said.append(f"nothing was there before: the copy stays at {tag}, never started")
        ran_here = bool(head and before is not None and _same(before, deploy))
        if not state["started"] and state["switched"] and ran_here:
            # the running services saw the new tag's files from the switch on (lazy imports): they start
            # again on their own release's code (DR-136)
            try:
                _page_folder(release, env, say)
                _run(up, cwd=deploy, env=env, timeout=WAIT_S + 300)
                said.append(f"the old stack ({old or head[:12]}) restarted on its own code; " + (
                    "the store was migrated (a release's schema keeps the previous release's code working, "
                    "DR-126)" if state["migrated"] else "the store was not migrated"))
            except (Refused, KeyboardInterrupt) as exc:
                said.append(f"the old stack did NOT restart ({exc or 'interrupted'}): {by_hand}")
        elif not state["started"]:
            said.append("nothing restarted; " + ("the store was migrated (a release's schema keeps the previous "
                                                 "release's code working, DR-126)" if state["migrated"]
                                                 else "the store was not migrated"))
        elif ran_here:
            try:
                _run([*prefix, "build"], cwd=deploy, env=env, timeout=3600)
                _page_folder(release, env, say)
                _run(up, cwd=deploy, env=env, timeout=WAIT_S + 300)
                said.append(f"the old stack ({old or head[:12]}) is back up")
            except (Refused, KeyboardInterrupt) as exc:
                said.append(f"the old stack did NOT come back up ({exc or 'interrupted'}): {by_hand}")
        elif before is not None:
            said.append(f"the live project ran from {before} before; it was not started from there again (the live "
                        "stack's private files are in the copy now): fix the cause and run this again")
        else:
            said.append(f"nothing was running as {project} before")
        return Refused("; ".join(said))

    try:
        # 4. switch: the copy to the tag, the page built in the stage swapped in whole
        state["switched"] = True
        git(release, "-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", sha)
        _record(repo, release)
        if built_page:
            page.clear()
            (page.app / PAGE_NEXT).parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage / "web" / "app" / PAGE_NEXT, page.app / PAGE_NEXT)
            page.swap()
        say(f"upgrade: step 4: switched the copy to {tag}")
        # 5. migrate, from the release copy, with its own code
        python = release / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
        state["migrated"] = True
        done = _run([str(python) if python.exists() else sys.executable, "-m", "store", "migrate"], cwd=release,
                    env=env, check=False, timeout=600)
        if done.returncode != 0:
            raise Refused(f"python -m store migrate failed ({scrub((done.stderr or done.stdout).strip())[-400:]})")
        say("upgrade: step 5: migrated the store")
        for line in (done.stdout or "").splitlines():
            if line.startswith(WINDOW_LINE):     # the calendar's window in use, as the copy's migrate names it
                say(f"upgrade: {line}")
        # 6. up: the images built in step 3 under the live tag, then the live project from the copy's compose
        # files, called restarted only once its services are healthy
        state["started"] = True
        for image in images:
            _run([*docker_command(), "tag", image, image.removesuffix(f":{project}-next") + f":{project}-live"],
                 timeout=120)
        _page_folder(release, env, say)
        _run(up, cwd=deploy, env=env, timeout=WAIT_S + 300)
        shutil.rmtree(page.app / PAGE_PREVIOUS, ignore_errors=True)
        say(f"upgrade: step 6: {project} restarted from {release} at {tag}, every service recreated and healthy; "
            "the host side (if you run it) is yours to restart from the copy")
    except Refused as exc:
        raise back(str(exc)) from None
    except KeyboardInterrupt:  # Ctrl+C while migrate or the start runs: the same rollback (DR-134)
        raise back("interrupted (Ctrl+C)") from None
    except Exception as exc:  # anything else on the way: the same rollback, never a traceback
        raise back(f"{type(exc).__name__}: {scrub(str(exc))[-400:]}") from None
    finally:
        try:
            _clear_stage(release)
        except Refused:
            pass
    # 7. what changed
    say(f"upgrade: step 7: what changed{' since ' + old if old else ''}:\n" + changes(release, old, tag))
    # The new release may write deploy/.env otherwise (a new setting, a new address), and the stack started on
    # the old file: say what to run (DR-164)
    try:
        drift, failed = env_drift(release), ""
    except Refused as exc:
        drift, failed = None, str(exc)
    if drift or failed:
        say(f"upgrade: WARNING: {tag} writes deploy/.env otherwise than the copy holds ("
            + (f"{len(drift)} differ: {', '.join(drift[:12])}" if drift else failed)
            + f"): in {release}, with its .venv, run `{ENV_COMMAND}`, then start the stack again "
            "(docker compose ... up -d, as deploy/README.md says), so it runs on what the settings say")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pda.upgrade", description=__doc__.split("\n\n")[0])
    parser.add_argument("tag", help="the tag to run live (never a branch or a commit)")
    parser.add_argument("--release", type=Path, help="the release copy (default: the one this checkout moved last, "
                        "else <checkout>-live beside this one)")
    parser.add_argument("--project", default="ark", help="the live compose project (default: ark; an Ark made "
                        "before DR-311 runs in pda: --project pda)")
    parser.add_argument("--file", action="append", default=[], metavar="NAME",
                        help="a compose file under deploy/ (repeat; default: those the project runs with now)")
    parser.add_argument("--from", dest="source", help="where to clone from (default: this checkout's origin)")
    parser.add_argument("--dry-run", action="store_true", help="say what would happen, run nothing")
    parser.add_argument("--prepare", action="store_true",
                        help="make or move the copy to the tag and stop there, without the live stack's private "
                             "files: no build, migrate or restart (the first move)")
    args = parser.parse_args(argv)
    # The one shared check (DR-130): this command is on its list as the one that moves the copy, from the
    # checkout by design; it refuses an elevated run and a copy git cannot read itself.
    problem = release_module.gate("pda.upgrade", "upgrade", args)
    if problem:
        print(f"upgrade: {problem}", file=sys.stderr)
        return 1
    try:
        return upgrade(args.tag, args.release or default_release(), args.project, args.file, args.source,
                       args.dry_run, args.prepare)
    except Refused as exc:
        print(f"upgrade: refused: {exc}", file=sys.stderr)
        return 1
    except release_module.Unknown as exc:
        print(f"upgrade: refused: {scrub(str(exc))}", file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"upgrade: refused: {type(exc).__name__}: {scrub(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
