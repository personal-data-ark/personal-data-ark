"""Where the live Ark runs from (DR-118, DR-125): its release copy, and whether this folder is it.

After the move onto a release copy, the compose project `pda`, its store and the host side belong to
the copy alone. A development checkout (or a worktree of it) that ran them again would hand the live
store the example's passwords (`python -m store migrate` reads the example settings there), recreate
the live services on the made-up life's defaults, or make the host side's secrets afresh. The commands
that would do so ask `refusal()` first and stop.

**The signal**: a release copy in use is a folder whose own git config (`--local`, never a global or
system one) holds `pda.release = true`, the mark `pda.upgrade` gives the copy it makes, found at:

- the folder `PDA_RELEASE_DIR` names, when it is set (that alone);
- else the folder `pda.upgrade` recorded in the checkout's shared git folder (`<git common dir>/
  pda-release-copy`, written at each move; a worktree of the checkout shares it);
- else `<checkout>-live` beside the checkout and beside the main checkout of a worktree (DR-118's
  default, for a copy made before the record).

A folder that is itself a release copy is never refused. Reads only; no Docker.
"""

from __future__ import annotations

import functools
import os
import subprocess
from pathlib import Path
from subprocess import run as _subprocess_run   # bound here: a caller's stand-in for subprocess.run is not git

REPO = Path(__file__).resolve().parent.parent
MARK = "pda.release"                 # in a release copy's own git config (never a checkout's)
RECORD = "pda-release-copy"          # in the checkout's git common dir: the copy pda.upgrade moved last
DIR_VARIABLE = "PDA_RELEASE_DIR"
# Part K's hardening of a git that reads (action_agent/tasks.py _git_read): no pager, no fsmonitor hook,
# no optional locks, never a prompt.
GIT_FLAGS = ("--no-pager", "-c", "core.fsmonitor=false")


def git_env() -> dict[str, str]:
    return {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess | None:
    try:
        return _subprocess_run(["git", *GIT_FLAGS, "-C", str(folder), *args], text=True, capture_output=True,
                              timeout=60, env=git_env())
    except (OSError, subprocess.SubprocessError):
        return None


def same(a: Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def is_release(folder: Path) -> bool:
    """`folder` is a release copy: a clone of its own (its `.git` a folder, never a worktree's file) whose
    own git config (`--local` alone) holds the mark."""
    folder = Path(folder)
    if not (folder / ".git").is_dir():
        return False
    done = _git(folder, "config", "--local", "--get", MARK)
    return done is not None and done.returncode == 0 and done.stdout.strip() == "true"


def common_dir(repo: Path) -> Path | None:
    """The checkout's shared git folder (a worktree's main `.git`), or None when it is no git checkout."""
    done = _git(repo, "rev-parse", "--git-common-dir")
    if done is None or done.returncode != 0 or not done.stdout.strip():
        return None
    found = Path(done.stdout.strip())
    return (found if found.is_absolute() else Path(repo) / found).resolve()


def recorded(repo: Path) -> Path | None:
    """The copy `pda.upgrade` recorded for this checkout, or None."""
    shared = common_dir(repo)
    if shared is None:
        return None
    try:
        text = (shared / RECORD).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return Path(text) if text else None


def record(repo: Path, copy: Path) -> None:
    """Record `copy` as this checkout's release copy (beside its git folder, never in the repository)."""
    shared = common_dir(repo)
    if shared is not None and shared.is_dir():
        (shared / RECORD).write_text(str(Path(copy).resolve()) + "\n", encoding="utf-8")


def candidates(repo: Path) -> list[Path]:
    """Where a release copy of this checkout would be, in the order the signal reads them."""
    repo = Path(repo)
    if os.environ.get(DIR_VARIABLE):
        return [Path(os.environ[DIR_VARIABLE])]
    out = []
    found = recorded(repo)
    if found is not None:
        out.append(found)
    out.append(repo.parent / f"{repo.name}-live")
    shared = common_dir(repo)
    if shared is not None and shared.name == ".git":
        main = shared.parent
        out.append(main.parent / f"{main.name}-live")
    return out


def copy_in_use(repo: Path = REPO) -> Path | None:
    """The release copy the live Ark runs from when `repo` is not it, else None."""
    repo = Path(repo)
    if is_release(repo):
        return None
    for each in candidates(repo):
        if each.is_dir() and not same(each, repo) and is_release(each):
            return each
    return None


def refusal(what: str, repo: Path = REPO) -> str | None:
    """Why `what` may not run from `repo` (a release copy is in use and this is not it), or None."""
    copy = copy_in_use(repo)
    if copy is None:
        return None
    return (f"{what}: refused: the live Ark runs from its release copy {copy} (DR-118), and this folder "
            f"({Path(repo)}) is not it. The compose project of the live stack, its store and the host side are "
            "the copy's alone: run this from the copy, with its own .venv (deploy/README.md, \"The live copy\"); "
            "here, the tests' project (--test, --standin) alone")


@functools.lru_cache(maxsize=8)
def image_tag(repo: Path = REPO, project: str = "pda") -> str | None:
    """The live images' own tag when `repo` is a release copy (`<project>-live`), else None: builds in a
    checkout (the demo, the tests, the conformance suite) never re-tag what the live project runs."""
    return f"{project}-live" if is_release(repo) else None


def main(argv: list[str] | None = None) -> int:
    """`python -m pda.release check [WHAT]`: exit 0 when this folder may run the live project, 1 (and why)
    when a release copy is in use and this is not it (scripts/demo.sh and demo.ps1 ask before `-p pda`)."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m pda.release", description="Where the live Ark runs from.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="exit 1 when a release copy is in use and this folder is not it")
    check.add_argument("what", nargs="?", default="this")
    args = parser.parse_args(argv)
    problem = refusal(args.what)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
