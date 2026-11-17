#!/usr/bin/env python3
"""The commits a push or a pull request adds, checked in CI (stage L, DR-73):

    python scripts/ci_commits.py BASE HEAD [--ref REF] [--title-body FILE]

Which commits (never history older than the branch's own):

- a push to a branch other than `main` (`--ref refs/heads/<branch>`): every commit from the branch's merge
  base with `origin/main` to HEAD, whatever BASE says, so a commit whose own run was cancelled by a newer
  push is still checked by the newer one;
- a push to `main` (`--ref refs/heads/main`; CI never cancels those runs) and a pull request (no `--ref`):
  BASE..HEAD. A BASE of all zeros (a new branch) is replaced by the merge base with `origin/main`; a BASE
  that is not an ancestor of HEAD (a force-push) by its merge base with HEAD; a BASE this clone does not
  hold (a force-push whose old head is on no branch) by the merge base with `origin/main`. When that leaves
  nothing to check although BASE named a commit (a rewritten `main`), what was added cannot be told and
  the check stops (exit 2).

What each must pass:

- its **author** email is a GitHub no-reply address (`<id>+<login>@users.noreply.github.com`, or the older
  `<login>@users.noreply.github.com`, an app's with `[bot]`), and so is its **committer** email, or the
  committer is GitHub's own no-reply address (GITHUB_COMMITTER: a merge made on its web page; never an author);
  otherwise the check fails, naming the commit and which of the two, never printing the address;
- its **message** passes the privacy check's message mode (`privacy_check.py --message`), which the
  commit-msg hook runs on a contributor's machine, and which a rebase, a cherry-pick or a squash on
  GitHub never passes through. Only the kind of each finding and its line are printed, never the text it
  matched: the run's log is public once the repository is.

`--title-body FILE`: a pull request's title and body, checked by the same message mode.

This runs after the push: the commits are on GitHub already. It blocks a merge only as a required check;
GitHub's own "Block command line pushes that expose my email" refuses such a push before it lands.

Exit status 0 clean, 1 a finding, 2 the check could not run. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CHECK = REPO / "scripts" / "privacy_check.py"
# GitHub's no-reply shape: an optional numeric id and `+`, the login (letters, digits, hyphens), `[bot]` for an app.
NOREPLY = re.compile(r"^(\d+\+)?[A-Za-z0-9-]+(\[bot\])?@users\.noreply\.github\.com$")
GITHUB_COMMITTER = "noreply@github.com"  # privacy-check: allow (GitHub's own committer address for merges made on its web page, not a person's)
MAIN_REF = "refs/heads/main"
MAIN = "origin/main"
# A finding line of the privacy check's message mode: "(commit message)[:LINE]: KIND[: what it matched]".
FINDING = re.compile(r"^\(commit message\)(?::(\d+))?: (.*)$")


class Unknown(Exception):
    """What the push added cannot be told (exit 2)."""


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True,
                          encoding="utf-8", errors="replace").stdout


def email_problems(author: str, committer: str) -> list[str]:
    """Which of the two emails is not a GitHub no-reply address (the addresses themselves never named)."""
    found = []
    if not NOREPLY.fullmatch(author):
        found.append("its author email is not a GitHub no-reply address (<id>+<login>@users.noreply.github.com)")
    if not (NOREPLY.fullmatch(committer) or committer == GITHUB_COMMITTER):
        found.append("its committer email is not a GitHub no-reply address")
    return found


def message_findings(text: str) -> list[str] | None:
    """The kinds of the privacy check's findings in a message, each with its line, never what they matched;
    None when the check could not run."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "message.txt"
        path.write_text(text, encoding="utf-8")
        done = subprocess.run([sys.executable, str(CHECK), "--message", str(path)], cwd=REPO, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
    if done.returncode == 0:
        return []
    kinds = []
    for line in done.stdout.splitlines():
        m = FINDING.match(line)
        if m:
            kind = m.group(2).split(": ", 1)[0]
            kinds.append(f"line {m.group(1)}: {kind}" if m.group(1) else kind)
    if done.returncode != 1 or not kinds:
        return None
    return kinds


def _commit(rev: str) -> str | None:
    done = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], cwd=REPO,
                          capture_output=True, text=True)
    return (done.stdout.strip() or None) if done.returncode == 0 else None


def _ancestor(older: str, newer: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", older, newer], cwd=REPO,
                          capture_output=True).returncode == 0


def commits(base: str, head: str, ref: str | None = None) -> list[str]:
    """The commits to check, oldest first (the module's docstring says which)."""
    tip = _commit(head)
    if tip is None:
        raise Unknown("HEAD is not a commit in this clone")
    if ref is not None and ref != MAIN_REF:
        start = git("merge-base", tip, MAIN).strip()        # a branch: all it holds that main does not
    elif not base.strip("0"):
        start = git("merge-base", tip, MAIN).strip()        # a new branch's first push
    else:
        old = _commit(base)
        if old is None:                                     # a force-push whose old head this clone never got
            start = git("merge-base", tip, MAIN).strip()
            if start == tip:
                raise Unknown("the push's old head is not in this clone and HEAD is on main, so what it added "
                              "cannot be told (a rewritten main?): check its commits by hand")
        elif not _ancestor(old, tip):                       # a force-push: from where the two part
            start = git("merge-base", old, tip).strip()
        else:
            start = old
    return git("rev-list", "--reverse", f"{start}..{tip}").split()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The commits a push or pull request adds: no-reply emails, messages.")
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--ref", help="the pushed ref (github.ref): a branch other than main is checked from its "
                        "merge base with origin/main")
    parser.add_argument("--title-body", type=Path, help="a pull request's title and body, as one file")
    args = parser.parse_args(argv)
    try:
        found = commits(args.base, args.head, args.ref)
    except Unknown as exc:
        print(f"ci_commits: {exc}", file=sys.stderr)
        return 2
    except (subprocess.CalledProcessError, OSError) as exc:
        print(f"ci_commits: could not list the commits ({type(exc).__name__})", file=sys.stderr)
        return 2
    bad = 0
    for sha in found:
        author, committer = git("show", "-s", "--format=%ae%x00%ce", sha).rstrip("\n").split("\x00")
        for problem in email_problems(author, committer):
            print(f"commit {sha[:12]}: {problem}")
            bad += 1
        kinds = message_findings(git("show", "-s", "--format=%B", sha))
        if kinds is None:
            print(f"commit {sha[:12]}: the privacy check could not read its message")
            bad += 1
        for kind in kinds or []:
            print(f"commit {sha[:12]}: its message was refused by the privacy check ({kind})")
            bad += 1
    if args.title_body is not None:
        kinds = message_findings(args.title_body.read_text(encoding="utf-8"))
        if kinds is None:
            print("the privacy check could not read the pull request's title and body")
            bad += 1
        for kind in kinds or []:
            print(f"the pull request's title or body was refused by the privacy check ({kind})")
            bad += 1
    print(f"ci_commits: {len(found)} commits checked, " + ("clean" if not bad else f"{bad} findings"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
