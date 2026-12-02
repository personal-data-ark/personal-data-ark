"""Where the live Ark runs from (DR-118, DR-125, DR-129): its release copy, and whether this folder is it.

After the move onto a release copy, the live compose project (`compose.project`), its store and the host side belong to
the copy alone. A development checkout (or a worktree of it) that ran them again would hand the live
store the example's passwords (`python -m store migrate` reads the example settings there), recreate
the live services on the made-up life's defaults, or make the host side's secrets afresh. Every command
that touches the live Ark asks `gate()` first, the one shared check (DR-130), and stops when it refuses.

**The signal**: a release copy in use is a folder whose own git config (`--local`, never a global or
system one) holds `pda.release = true`, the mark `pda.upgrade` gives the copy it makes (a worktree of
the copy shares its config, so it is one too), found at:

- the folder `PDA_RELEASE_DIR` names, when it is set: that alone, and a variable that names no release
  copy refuses (DR-129: a typo is never read as "no copy");
- else the folder `pda.upgrade` recorded in the checkout's shared git folder (`<git common dir>/
  pda-release-copy`, written at each move; a worktree of the checkout shares it);
- else `<checkout>-live` beside the checkout and beside the main checkout of a worktree (DR-118's
  default, for a copy made before the record).

**Can't tell means refuse** (DR-129). Whether a folder is a release copy has three answers: yes, no, and
unknown (`Unknown`). A folder with a `.git` that git cannot read (git missing, a time-out, dubious
ownership, a corrupt repository: any exit but 0, or 1 for "not set") is read from its git config file
directly; when that file says yes, it is a copy, else the answer is unknown. A record that cannot be read
or is not UTF-8 is unknown too. Unknown refuses every live command, with git's own error and how to fix
it; it never falls back to "no copy" nor to the checkout's values (`image_tag`).

Every git call drops what an outer git (a hook, a worktree's shell) would hand it (`GIT_DIR`,
`GIT_WORK_TREE`, `GIT_CONFIG*` and the like), runs no hook (`core.hooksPath=/dev/null`: an empty value is
a path, the drive's root), never looks above the folder asked about, and is hardened as Part K's reads.
A folder that is itself a release copy is never refused. Reads only; no Docker.
"""

from __future__ import annotations

import functools
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import run as _subprocess_run   # bound here: a caller's stand-in for subprocess.run is not git

REPO = Path(__file__).resolve().parent.parent
MARK = "pda.release"                 # in a release copy's own git config (never a checkout's)
RECORD = "pda-release-copy"          # in the checkout's git common dir: the copy pda.upgrade moved last
DIR_VARIABLE = "PDA_RELEASE_DIR"
STAGE = Path("build") / "release-next"   # in a copy: pda.upgrade's build worktree, never a copy itself (DR-134)
GIT_TIMEOUT_S = 60
# Part K's hardening of a git that reads (action_agent/tasks.py _git_read): no pager, no fsmonitor hook,
# no optional locks, never a prompt; and no hook at all (round 5, crypto-auth INFO 2): `git checkout` in
# the copy never runs its .git/hooks.
# hooksPath: /dev/null (nul on Windows), never empty, which git reads as the drive's root (DR-134)
GIT_FLAGS = ("--no-pager", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")
# What an outer git hands its children, which would make `git -C <copy>` read another repository (a hook
# run in a worktree carries an absolute GIT_DIR) or another config (round 5, infrastructure M1).
_INHERITED = frozenset({"GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_CEILING_DIRECTORIES"})
HOW_TO_FIX = ("If git says \"dubious ownership\", the folder belongs to another account (a copy made from an "
              "elevated window, or with sudo): run this as the account that owns it, make the folder yours, or "
              "trust it with `git config --global --add safe.directory <the folder>`. If git is not found, put it "
              "on PATH. A corrupt .git needs repairing, or a fresh copy (python -m pda.upgrade TAG --release DIR)")


class Unknown(RuntimeError):
    """Whether a release copy is in use cannot be told: every live command refuses (DR-129)."""


def git_env(folder: Path | None = None) -> dict[str, str]:
    """This process's environment for git: without what an outer git handed it, never a prompt nor an
    optional lock; with `folder`, git never looks above it for a repository."""
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in _INHERITED and not k.upper().startswith("GIT_CONFIG")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    if folder is not None:
        env["GIT_CEILING_DIRECTORIES"] = str(Path(os.path.abspath(folder)).parent)
    return env


def _git(folder: Path, *args: str) -> subprocess.CompletedProcess | str:
    """git's answer in `folder`, or why git could not run (a string)."""
    try:
        return _subprocess_run(["git", *GIT_FLAGS, "-C", str(folder), *args], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S, env=git_env(folder))
    except subprocess.TimeoutExpired:
        return f"git took longer than {GIT_TIMEOUT_S} s and was stopped"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"git could not run ({type(exc).__name__}: {getattr(exc, 'strerror', None) or exc})"


def _said(done: subprocess.CompletedProcess | str) -> str:
    """What git said when it failed, in one line."""
    if isinstance(done, str):
        return done
    lines = [line.strip() for line in (done.stderr or done.stdout or "").splitlines() if line.strip()]
    return (lines[0][:300] if lines else "") or f"git exited {done.returncode}"


def same(a: Path, b: Path) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def _present(path: Path) -> bool:
    """`path` is there; False when it is not; Unknown when it cannot even be looked at."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        raise Unknown(f"{path} cannot be looked at ({getattr(exc, 'strerror', None) or exc})") from None
    return True


def _git_folder(entry: Path) -> Path:
    """The shared git folder behind a `.git` entry, read without git: the folder itself, or for a worktree's
    `.git` file, the `commondir` its `gitdir:` names. OSError or ValueError when it cannot be read."""
    if entry.is_dir():
        return entry
    text = entry.read_bytes().decode("utf-8").strip()
    if not text.startswith("gitdir:"):
        raise ValueError(f"{entry} names no git folder")
    own = Path(text.removeprefix("gitdir:").strip())
    own = own if own.is_absolute() else entry.parent / own
    common = own / "commondir"
    if common.is_file():
        shared = Path(common.read_bytes().decode("utf-8").strip())
        return shared if shared.is_absolute() else own / shared
    return own


_SECTION = re.compile(r'\[\s*([A-Za-z0-9.-]+)\s*(?:"((?:[^"\\]|\\.)*)")?\s*\](.*)')
_ENTRY = re.compile(r"([A-Za-z][A-Za-z0-9-]*)\s*(?:=(.*))?")


def _value(raw: str) -> str:
    """A git config value as `git config --get` says it: quotes taken out, an unquoted comment dropped."""
    out, quoted, escaped = [], False, False
    for ch in raw:
        if escaped:
            out.append({"n": "\n", "t": "\t", "b": "\b"}.get(ch, ch))
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            quoted = not quoted
        elif ch in "#;" and not quoted:
            break
        else:
            out.append(ch)
    if quoted or escaped:
        raise ValueError("an unclosed quote or a line continued")
    return "".join(out).strip()


def config_mark(text: str) -> bool | None:
    """Whether a git config file's text holds the mark (`[pda] release = true`, the last one counting):
    True, False, or None when the text is not a git config git would read."""
    section, value = None, None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            head = _SECTION.fullmatch(line)
            if not head:
                return None
            section = head.group(1).lower() + (f' "{head.group(2)}"' if head.group(2) is not None else "")
            line = head.group(3).strip()
        if not line or line[0] in "#;":
            continue
        entry = _ENTRY.fullmatch(line)
        if not entry or section is None:
            return None
        try:
            found = "" if entry.group(2) is None else _value(entry.group(2))
        except ValueError:
            return None
        if section == "pda" and entry.group(1).lower() == "release":
            value = found
    return value == "true"


def _mark_from_file(entry: Path) -> bool | None:
    """The mark read from the repository's config file itself (git could not run): None when unreadable."""
    try:
        text = (_git_folder(entry) / "config").read_bytes().decode("utf-8")
    except (OSError, ValueError):       # UnicodeDecodeError is a ValueError
        return None
    return config_mark(text)


def is_release(folder: Path) -> bool:
    """`folder` is a release copy: its own git config (`--local` alone; a worktree's is its copy's) holds the
    mark. False when it has no `.git`; Unknown when it has one that cannot be read (DR-129)."""
    folder = Path(folder)
    entry = folder / ".git"
    if not _present(entry):
        return False
    done = _git(folder, "config", "--local", "--get", MARK)
    if isinstance(done, subprocess.CompletedProcess) and done.returncode in (0, 1):
        return done.returncode == 0 and done.stdout.strip() == "true"
    found = _mark_from_file(entry)
    if found:
        return True               # the file says so: a copy, whatever git could not do
    if isinstance(done, subprocess.CompletedProcess):
        # `config --local` says only "not inside a git repository"; git's own reason (dubious ownership, a
        # corrupt HEAD) is what finding the repository says
        found_repo = _git(folder, "rev-parse", "--git-dir")
        if not (isinstance(found_repo, subprocess.CompletedProcess) and found_repo.returncode == 0):
            done = found_repo
    raise Unknown(f"git cannot read {folder} ({_said(done)})"
                  + ("; nor can its git config be read" if found is None else "")
                  + f", so whether it is the live Ark's release copy cannot be told. {HOW_TO_FIX}")


def common_dir(repo: Path) -> Path | None:
    """The checkout's shared git folder (a worktree's main `.git`), or None when it is no git checkout;
    Unknown when it has a `.git` whose folder neither git nor its files can say."""
    repo = Path(repo)
    entry = repo / ".git"
    if not _present(entry):
        return None
    done = _git(repo, "rev-parse", "--git-common-dir")
    if isinstance(done, subprocess.CompletedProcess) and done.returncode == 0 and done.stdout.strip():
        found = Path(done.stdout.strip())
        return (found if found.is_absolute() else repo / found).resolve()
    try:
        return _git_folder(entry).resolve()
    except (OSError, ValueError) as exc:
        raise Unknown(f"the git folder of {repo} cannot be found (git: {_said(done)}; its .git: {exc}). "
                      f"{HOW_TO_FIX}") from None


def recorded(repo: Path) -> Path | None:
    """The copy `pda.upgrade` recorded for this checkout, or None; Unknown when the record is there but
    cannot be read, or is not UTF-8 (DR-129)."""
    shared = common_dir(repo)
    if shared is None:
        return None
    path = shared / RECORD
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise Unknown(f"the record of the release copy ({path}) cannot be read "
                      f"({getattr(exc, 'strerror', None) or exc}): make it readable, or remove it and run "
                      "`python -m pda.upgrade TAG --prepare` again, which writes it") from None
    try:
        text = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        raise Unknown(f"the record of the release copy ({path}) is not UTF-8: remove it and run "
                      "`python -m pda.upgrade TAG --prepare` again, which writes it") from None
    return Path(text) if text else None


def record(repo: Path, copy: Path) -> None:
    """Record `copy` as this checkout's release copy (beside its git folder, never in the repository)."""
    shared = common_dir(repo)
    if shared is not None and shared.is_dir():
        (shared / RECORD).write_text(str(Path(copy).resolve()) + "\n", encoding="utf-8")


def candidates(repo: Path) -> list[Path]:
    """Where a release copy of this checkout would be when PDA_RELEASE_DIR is not set, in the order the
    signal reads them."""
    repo = Path(repo)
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


def _copy_of_stage(repo: Path) -> Path | None:
    """The release copy whose build stage (`<copy>/build/release-next`, a worktree at the next tag that
    pda.upgrade makes and removes) `repo` is, else None. A stage is a worktree of the copy, so its git says
    "copy"; it holds none of the private files, so nothing live may run from it. Read by its place alone."""
    try:
        here = repo.resolve()
    except OSError:
        return None
    if here.parts[-len(STAGE.parts):] != STAGE.parts:
        return None
    copy = here.parents[len(STAGE.parts) - 1]
    return copy if _present(copy / ".git") and is_release(copy) else None


def copy_in_use(repo: Path | None = None) -> Path | None:
    """The release copy the live Ark runs from when `repo` is not it, else None; Unknown when that cannot be
    told (this folder or a copy git cannot read, a record that cannot be read, PDA_RELEASE_DIR naming no
    copy)."""
    repo = Path(REPO if repo is None else repo)
    staged = _copy_of_stage(repo)
    if staged is not None:
        return staged             # pda.upgrade's build stage, left by a Ctrl+C: its copy's, never a copy (DR-134)
    if is_release(repo):
        return None
    named = os.environ.get(DIR_VARIABLE)
    if named:
        copy = Path(named)
        if not same(copy, repo) and _present(copy) and is_release(copy):
            return copy
        raise Unknown(f"{DIR_VARIABLE} names {copy}, which is no release copy"
                      + (" (it is this folder)" if same(copy, repo) else "")
                      + ": point it at the copy the live Ark runs from, or unset it")
    for each in candidates(repo):
        if not same(each, repo) and _present(each) and is_release(each):
            return each
    return None


def refusal(what: str, repo: Path | None = None) -> str | None:
    """Why `what` may not run from `repo` (a release copy is in use and this is not it, or that cannot be
    told), or None."""
    repo = Path(REPO if repo is None else repo)
    try:
        copy = copy_in_use(repo)
    except Unknown as exc:
        return (f"{what}: refused: whether the live Ark runs from a release copy cannot be told, so nothing of it "
                f"runs from here (DR-129): {exc}")
    if copy is None:
        return None
    return (f"{what}: refused: the live Ark runs from its release copy {copy} (DR-118), and this folder "
            f"({repo}) is not it. The compose project of the live stack, its store and the host side are "
            "the copy's alone: run this from the copy, with its own .venv (deploy/README.md, \"The live copy\"); "
            "here, the tests' project (--test, --standin) alone")


# --- the one shared check (DR-130) ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Rule:
    """One subcommand: `live` (it touches the live Ark: refused from a checkout while a copy is in use, or
    when that cannot be told) or not (allowed anywhere, and why). `unless`: the named flags (an argument's
    name: truthy or falsy) that make a live command the tests' or the elevated build's own instead."""
    live: bool
    why: str
    unless: dict[str, bool] = field(default_factory=dict)


def _live(why: str, **unless: bool) -> Rule:
    return Rule(True, why, unless)


def _allowed(why: str) -> Rule:
    return Rule(False, why)


_TESTS = "--test: the tests' project and port alone"
# Every subcommand of every Ark command that has subcommands (a test walks their parsers against this list:
# a subcommand missing here is refused by gate() wherever it runs, and fails that test).
COMMANDS: dict[str, dict[str, Rule]] = {
    "action_agent": {
        "vm-config": _allowed("read-only: prints the settings as the VM scripts read them"),
        "seed": _live("writes a new door-to-agent key into the VM's folder and the page key into the seed; "
                      "--config is the elevated build's own (build.ps1, from the administrator's copy, with the "
                      "settings it checked)", config=True),
        "stage-seed": _live("stages a rebuild's seed with a new key for the SYSTEM task"),
        "register-prepare": _live("prepares what register.ps1 registers: the scheduled tasks' command lines"),
        "boot-iso": _allowed("copies an ISO from one file to another: nothing of the live Ark"),
        "check-sums": _allowed("read-only: checks a signature over a list of checksums"),
        "host": _live("the host side: the door, its token and record, the page key, the proxy, the controller"),
        "netcheck": _live("asks the live door with its token"),
        "secure-secrets": _live("locks the live stack's secrets/, settings.yaml and deploy/.env; --folder is the "
                                "tests' own folder", folder=True),
    },
    "assistant": {
        "profile": _allowed("writes the profiles into the folder --out names alone; the live ones are made by "
                            "the live project's own assistant-setup container"),
    },
    "connector": {
        "serve": _allowed("holds no credential: its state folder and the gateway it reaches are given to it; "
                          "the live one runs in the live project's container, from the copy's code"),
    },
    "demo": {
        "generate": _allowed("writes the made-up life's files into a folder: nothing of the live Ark"),
        "load": _live("loads into the demo database through the dev override's port; " + _TESTS, test=True),
    },
    "gateway": {
        "serve": _live("serves the store the settings name, through the dev override's port on this machine; "
                       + _TESTS, test=True),
        "stdio": _allowed("the local MCP entry: run inside the gateway's container by `docker compose exec`, "
                          "whose project names the stack"),
        "health": _allowed("read-only: the running gateway's health inside its container (the installer reads its "
                           "mode through docker compose exec)"),
        "conformance": _allowed("the conformance suite's controls: refused unless the gateway serves the made-up "
                                "life in conformance mode"),
        "act-link": _allowed("run inside the gateway's container by the host side, which is itself checked"),
        "rotate-secrets": _live("makes the assistant's profiles' tokens and keys anew"),
    },
    "pda.release": {
        "check": _live("the check itself: scripts/demo.sh and demo.ps1 ask it before -p ark-demo"),
    },
    # The demo installer (docs/designs/install.md, section 5.3): what reads only is allowed; what writes this
    # clone's files or starts containers in `ark-demo` is refused while this clone's Ark runs from a release copy.
    "ark.install": {
        "plan": _allowed("read-only: the preflight and what the engine will and will not touch"),
        "questions": _allowed("read-only: the manifest's questions and the draft's answers"),
        "explain": _allowed("read-only on the Ark: a question's explanation or the documents' quoted passages; "
                            "for an option that needs its ack, the ack it hands out kept in build/install/draft.yaml "
                            "(DR-232)"),
        "tour": _allowed("read-only on the Ark: the tour's step, kept in build/install/tour.json"),
        "check": _allowed("read-only: the files against the engine's render, and the containers' state; with "
                          "Funnel, the node's test -r and the connector's own leak scan, each run inside a running "
                          "container by docker exec; it makes no container (never the scan's --each: DR-231)"),
        "doctor": _allowed("read-only: the running demo's findings; the bundle is a file the user names"),
        "prepare": _live("makes this clone's .venv for the installer, which a release copy's Ark does not use"),
        "answer": _live("writes the installer's draft, the first step to the demo's settings"),
        "apply": _live("writes settings.yaml, deploy/.env and deploy/services.local.yaml"),
        "start": _live("starts the demo in the compose project ark-demo, on the ports a release copy's Ark holds"),
        "connect": _live("stops and starts the demo's connector or its Funnel node in ark-demo"),
        "secrets": _live("writes secrets/connector_ts_authkey, the live stack's secrets folder"),
        "change": _live("answers one question, then apply and start"),
        "adopt": _live("writes settings.yaml in the engine's form"),
        "restore": _live("writes the engine's settings.yaml back over a hand edit"),
        "stop": _live("stops the containers of ark-demo"),
        "restart": _live("restarts one container of ark-demo"),
        "remove": _live("removes the containers, images and with --everything the volumes of ark-demo"),
        "reset": _live("removes the demo's configuration and its volumes but two"),
    },
    "pda.gpu": {
        "check": _allowed("read-only: says the GPU's memory against the settings' model (DR-143)"),
        "env": _allowed("read-only: prints the assistant's model, window and cache type from the settings"),
    },
    "pda.settings": {
        "check": _allowed("read-only: validates the settings file"),
        "env": _live("prints, or writes into deploy/.env (--write), the values a compose call of the live "
                     "project reads; --test without --write prints the tests' values alone", test=True, write=False),
        "demo-only": _live("says whether the settings serve the made-up life alone, before the demo's --wipe"),
        "projects": _allowed("read-only: prints the compose projects' names"),
        "page-folder": _allowed("makes the folder this checkout's page mounts (its build/model-quality, or what "
                                "its env file names) before a start, as the user: never anything of the live copy's"),
    },
    "push": {
        "serve": _allowed("the push container's own command: its key is that container's /run/secrets"),
        "keys": _live("makes the VAPID key pair into secrets/, the live stack's own"),
    },
    "quality": {
        "life": _allowed("writes or prints the made-up quality life"),
        "calibrate": _allowed("the tests' project alone (TestStore), which refuses the live one"),
        "rejudge": _allowed("read-only: grades a results file again"),
        "night": _allowed("the tests' compose project alone: it refuses to start when the settings name the "
                          "live project there"),
        "watchdog": _allowed("the night's own helper, in the tests' project"),
        "split": _allowed("writes the made-up cases' halves: the tuning half and the lock in the checkout, the "
                          "held-back half in the private folder (refused inside any work tree)"),
        "ship": _allowed("copies a verified night's card and its made-up results into demo/quality/ in this "
                         "checkout: no stack, no store, nothing of the live Ark"),
    },
    "redteam": {
        "corpus": _allowed("read-only: lists the probes"),
        "day": _allowed("the tests' store alone"),
        "night": _allowed("the tests' compose project alone: it refuses to start when the settings name the "
                          "live project there"),
        "watchdog": _allowed("the night's own helper, in the tests' project"),
        "life": _allowed("writes the made-up stores' fixture files into the folder --out names"),
    },
    "sources": {
        "run": _live("reads the sources into the store the settings name; " + _TESTS, test=True),
        "checksums": _allowed("read-only: each table's row count and checksum"),
        "fake-imap": _allowed("a read-only IMAP server over a Maildir (the demo's and the tests')"),
    },
    "store": {
        "migrate": _live("applies the schemas and hands the store its passwords; " + _TESTS, test=True),
    },
    "web": {
        "serve": _live("serves the page over the store the settings name, through the dev override's port on "
                       "this machine; " + _TESTS, test=True),
        "names": _allowed("read-only: prints the display names the page is given"),
        "vm-link": _allowed("run inside the page's container by the VM's controller (the host side, itself "
                            "checked)"),
        "approval-key": _allowed("run inside the page's container by the host side (itself checked): prints the "
                                 "public key"),
    },
}
# The one command without subcommands that moves the live Ark: it runs from the checkout by design
# (scripts/upgrade-live.*), refuses an elevated run and a copy git cannot read on its own (pda/upgrade.py).
COMMANDS["pda.upgrade"] = {"upgrade": _allowed("moves the release copy: from the checkout or the copy by design")}


def gate(module: str, command: str, args=None, repo: Path | None = None, what: str | None = None) -> str | None:
    """The one check every command that touches the live Ark asks first (DR-130): why `module command` may
    not run from this folder, or None. A subcommand not in COMMANDS is refused; an allowed one passes; a live
    one is refused from a checkout while a release copy is in use, or when that cannot be told, unless its
    rule's named flags are given exactly (the tests' project, the elevated build)."""
    what = what or f"{module}: {command}"
    rule = COMMANDS.get(module, {}).get(command)
    if rule is None:
        return f"{what}: refused: not in pda.release's list of commands (DR-130)"
    if not rule.live:
        return None
    if rule.unless and args is not None and all(bool(getattr(args, name, None)) == wanted
                                                for name, wanted in rule.unless.items()):
        return None
    return refusal(what, repo)


@functools.lru_cache(maxsize=8)
def image_tag(repo: Path = REPO, project: str = "ark") -> str | None:
    """The live images' own tag when `repo` is a release copy (`<project>-live`), else None: builds in a
    checkout (the demo, the tests, the conformance suite) never re-tag what the live project runs. Unknown
    when that cannot be told: never the checkout's tag for what may be the copy (DR-129)."""
    return f"{project}-live" if is_release(repo) else None


def main(argv: list[str] | None = None) -> int:
    """`python -m pda.release check [WHAT]`: exit 0 when this folder may run the live project, 1 (and why)
    when a release copy is in use and this is not it, or that cannot be told (scripts/demo.sh and demo.ps1
    ask before `-p ark-demo`)."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m pda.release", description="Where the live Ark runs from.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="exit 1 when a release copy is in use and this folder is not it")
    check.add_argument("what", nargs="?", default="this")
    check.add_argument("--json", action="store_true", help="the envelope on stdout (docs/commands.md)")
    args = parser.parse_args(argv)
    problem = gate("pda.release", args.command, args, what=args.what)
    if args.json:
        from pda import output

        copy = None
        if problem:
            try:
                copy = copy_in_use()
            except Unknown:
                copy = None
        found = [("release.refused", {"why": problem})] if problem else [("release.may-run", {"what": args.what})]
        return output.emit_codes("pda.release check", found, 1 if problem else 0,
                                 {"copy": str(copy) if copy else None})
    if problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
