"""The VM's actions through narrow SYSTEM tasks (Part J3, DR-64): the controller's side, as the user.

register.ps1, run once as administrator, copies vm.ps1 and common.ps1 into the task folder inside the
VM's folder (SYSTEM and the Administrators write it, the user only reads it), with the settings as
they were then (config.json) and the SHA-256 of what it copied (registered.json), and registers one
task per action (state, start, stop, rebuild) running that copy as SYSTEM with fixed arguments. The
tasks' security descriptor lets the user run them, not change them; a task takes no argument.

From here the controller only asks: `schtasks /Run /TN <the action's task>`, by name, and nothing of a
request reaches it. Each task writes its result to `last-<action>.json` in the task folder (atomically:
a whole file or the one before), with the time and the action's result; the controller waits for one
newer than its ask and reads it. The words it passes on are fixed (RESULTS, WHY).

A rebuild's seed (a new door-to-agent key, its user-data, the seed ISO) is rendered here, as the user,
into a staging folder of the user's (`seed_staging`, outside the VM's folder): user-data and meta-data
by Python (action_agent.seed), the ISO by Windows' own IMAPI2 (vm/seed.ps1, no administrator), then
seed.json records each file's SHA-256 and size. The task reads the staged files once, checks them
(sizes, the ISO's shape, the recorded hashes) on the bytes it read, and only then writes those bytes
into the VM's folder; it runs no Python and nothing of the repository or of the user's environment.

Whether the copy the tasks run is the repository's: `status()` compares the registered hashes with the
repository's vm.ps1, common.ps1 and the settings as `vm-config` gives them now: "stale" asks the user to
register again (the page says so, naming the files that changed: `changed()`); the tasks keep running
the copy an administrator put there.

Which result is the ask's: one written after the ask (five seconds' slack, one machine's clock) and, where
Task Scheduler's last run time of the task can be read (the task's descriptor lets the user read it), not
before that run began. Where it cannot be read, a run of the same action someone else started within
those seconds may be taken for the ask's (the same action, on the same VM).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import ntpath
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Callable

from action_agent import config as config_module
from action_agent import secret_files
from action_agent import seed as seed_module

VM = Path(__file__).resolve().parent / "vm"
SEED_SCRIPT = VM / "seed.ps1"
POWERSHELL = ("powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File")
SCHTASKS = "schtasks.exe"
REGISTERED = "registered.json"
COPIED = ("vm.ps1", "common.ps1")
RESULTS = ("running", "done", "failed")
# The task's reasons (vm.ps1 in task mode, Stop-Here -Why), as the page may show them. A run that stops
# before it trusts its own folder (not SYSTEM, the copy moved, its folder changeable) writes no result at
# all: the controller sees none (task-silent).
TASK_WHY = ("seed-refused", "not-ours", "not-built", "boot-iso-changed", "busy", "error")
# The files whose registered SHA-256 the controller compares with the repository's (and names when stale).
TASK_FILES = (*COPIED, "config.json")
STATUS = ("registered", "stale", "none")
ASK_SLACK_S = 5          # a result timed this much before the ask still counts (the two clocks are one machine's)
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_HEX64 = re.compile(rb"^[0-9a-f]{64}\n$")


class SeedError(ValueError):
    """A staged seed this side will not hand over (or the task would refuse)."""


class RegistrationError(ValueError):
    """A registration this side will not prepare."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the seed's check: the same rules as the task's (vm/common.ps1, Test-StagedSeed) ----------------------

def iso_problem(data: bytes, low: int = config_module.SEED_ISO_MIN, high: int = config_module.SEED_ISO_MAX) -> str | None:
    """Why `data` is not a seed ISO (None when it is one): its size within the bounds and in whole
    2048-byte sectors; an ISO 9660 primary volume descriptor at sector 16 whose volume name is CIDATA
    (cloud-init's NoCloud label); a set terminator among the next fifteen descriptors."""
    if not low <= len(data) <= high:
        return f"its size ({len(data)} bytes) is outside {low} to {high}"
    if len(data) % 2048:
        return "its size is not whole 2048-byte sectors"
    pvd = data[16 * 2048:17 * 2048]
    if pvd[0:1] != b"\x01" or pvd[1:6] != b"CD001" or pvd[6:7] != b"\x01":
        return "no ISO 9660 primary volume descriptor at sector 16"
    if pvd[40:72].decode("ascii", "replace").strip().upper() != "CIDATA":
        return "its volume name is not CIDATA"
    for n in range(17, 32):
        d = data[n * 2048:n * 2048 + 6]
        if d == b"\xffCD001":
            return None
        if d[1:6] != b"CD001":
            break
    return "no volume descriptor set terminator"


def check_staged(iso: bytes, key: bytes, manifest: bytes, vm_name: str) -> dict:
    """The staged seed as the task checks it; the manifest read, or SeedError naming why not."""
    if len(manifest) > config_module.SEED_MANIFEST_MAX:
        raise SeedError("seed.json is too large")
    try:
        found = json.loads(manifest.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise SeedError("seed.json is not JSON") from None
    want = {"format", "vm", "iso_sha256", "iso_bytes", "key_sha256", "made"}
    if not isinstance(found, dict) or set(found) != want or found["format"] != config_module.SEED_FORMAT:
        raise SeedError("seed.json is not of the seed's format")
    if found["vm"] != vm_name:
        raise SeedError("seed.json is for another VM")
    problem = iso_problem(iso)
    if problem:
        raise SeedError(f"seed.iso: {problem}")
    if found["iso_bytes"] != len(iso) or found["iso_sha256"] != sha256(iso):
        raise SeedError("seed.iso is not the one recorded (its size or SHA-256 differs)")
    if not _HEX64.match(key):
        raise SeedError("agent.key is not one key of 64 hex digits")
    if found["key_sha256"] != sha256(key):
        raise SeedError("agent.key is not the one recorded (its SHA-256 differs)")
    return found


# --- the user's side of a rebuild: the staged seed ---------------------------------------------------------

def _plain_folder(path: Path) -> None:
    """A folder of the user's that is not a link (a junction or symbolic link), or SeedError."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise SeedError(f"{path.name} is a link, not a folder")
    if not stat.S_ISDIR(st.st_mode):
        raise SeedError(f"{path.name} is not a folder")


def _clear(staging: Path) -> None:
    for name in ("seed.iso", "agent.key", "seed.json", "seed.json.new"):
        path = staging / name
        if path.is_symlink() or path.is_file():
            path.unlink()
    files = staging / "files"
    _plain_folder(files)
    if files.exists():
        shutil.rmtree(files)


def write_atomically(path: Path, data: bytes) -> None:
    new = path.with_name(path.name + ".new")
    new.write_bytes(data)
    os.replace(new, path)


def prepare_seed(c, staging: Path, *, run=subprocess.run, now: Callable[[], dt.datetime] | None = None) -> dict:
    """Render a rebuild's seed into `staging` (the user's own folder): user-data and meta-data with a new
    key, the seed ISO (vm/seed.ps1), then seed.json with their hashes. The rendered files go once the
    ISO holds them; the key and the ISO stay for the task, which copies them into the VM's folder."""
    staging = Path(staging)
    _plain_folder(staging.parent)
    _plain_folder(staging)
    staging.mkdir(parents=True, exist_ok=True)
    _clear(staging)
    files, key_file, iso_file = staging / "files", staging / "agent.key", staging / "seed.iso"
    try:
        seed_module.write(c, files, key_file)
    except secret_files.Unsafe:
        # The pinned page key, or the secrets folder, may be changed by another account: no seed carries
        # it (the caller says `secrets-unlocked`; Part K's third fix round, L-c).
        shutil.rmtree(files, ignore_errors=True)
        raise
    try:
        done = run([*POWERSHELL, str(SEED_SCRIPT), "-Folder", str(files), "-Iso", str(iso_file)],
                   capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SeedError(f"the seed ISO could not be made ({type(exc).__name__})") from None
    finally:
        shutil.rmtree(files, ignore_errors=True)
    if done.returncode != 0 or not iso_file.is_file():
        raise SeedError("the seed ISO could not be made (vm/seed.ps1 failed)")
    iso, key = iso_file.read_bytes(), key_file.read_bytes()
    made = (now or (lambda: dt.datetime.now(dt.timezone.utc)))().strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = {"format": config_module.SEED_FORMAT, "vm": c.vm_name, "iso_sha256": sha256(iso),
                "iso_bytes": len(iso), "key_sha256": sha256(key), "made": made}
    text = json.dumps(manifest, indent=2).encode("utf-8")
    check_staged(iso, key, text, c.vm_name)             # what the task will ask, asked first here
    write_atomically(staging / "seed.json", text)
    return manifest


# --- asking the tasks, and reading what they wrote --------------------------------------------------------

def read_result(path: Path) -> dict | None:
    """One task's result file, in fixed words: {"action", "result", "at", "why"?, "state"?}; None when
    missing or not of that shape."""
    try:
        if path.stat().st_size > 8192:
            return None
        found = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict):
        return None
    action, result, at = found.get("action"), found.get("result"), found.get("at")
    if action not in config_module.TASK_ACTIONS or result not in RESULTS or not (isinstance(at, str) and _STAMP.match(at)):
        return None
    out = {"action": action, "result": result, "at": at[:19] + "Z"}
    if found.get("why") in TASK_WHY:
        out["why"] = found["why"]
    state = str(found.get("state") or "").lower()
    if state:
        out["state"] = state
    return out


def _stamp(at: str) -> dt.datetime:
    return dt.datetime.strptime(at[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)


LAST_RUN_LOOKS = 10      # how many polls ask Task Scheduler when the run began, until it says
_TASK = re.compile(r"^\\pda-action-agent\\[a-z][a-z0-9-]{2,39}-(state|start|stop|rebuild)$")


def last_run_time(task: str, *, run=subprocess.run) -> dt.datetime | None:
    """When Task Scheduler last started `task` (its LastRunTime: the task's descriptor lets the user read
    it), in UTC; None when it cannot be read. Only a read (Get-ScheduledTaskInfo) of a fixed name."""
    if not _TASK.match(task):
        return None
    folder, name = task.rsplit("\\", 1)
    script = (f"$i = Get-ScheduledTaskInfo -TaskPath '{folder}\\' -TaskName '{name}' -ErrorAction Stop; "
              "$i.LastRunTime.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')")
    try:
        done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                   timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    text = (done.stdout or "").strip()
    return _stamp(text) if done.returncode == 0 and _STAMP.match(text) else None


class Tasks:
    """The registered tasks, as the unelevated controller sees them."""

    def __init__(self, c, *, run=subprocess.run, now: Callable[[], dt.datetime] | None = None,
                 sleep=time.sleep, every: float = 2.0, prepare=prepare_seed,
                 last_run: Callable[[str], dt.datetime | None] | None = None):
        self.c = c
        data = json.loads(config_module.as_json(c))
        self.dir = Path(data["task_dir"])
        self.path = data["task_path"]
        self.names = data["tasks"]
        self.staging = Path(data["seed_staging"])
        self.config_text = config_module.as_json(c)
        self.run, self.sleep, self.every, self.prepare = run, sleep, every, prepare
        self.now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self.last_run = last_run or (lambda task: last_run_time(task, run=run))

    def registered(self) -> dict | None:
        try:
            found = json.loads((self.dir / REGISTERED).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return None
        return found if isinstance(found, dict) and isinstance(found.get("files"), dict) else None

    def changed(self) -> list[str]:
        """The files (of TASK_FILES) whose registered SHA-256 differs from the repository's now; all of
        them when nothing is registered."""
        found = self.registered()
        if found is None:
            return list(TASK_FILES)
        now = {name: sha256((VM / name).read_bytes()) for name in COPIED}
        now["config.json"] = sha256(self.config_text.encode("utf-8"))
        return [name for name in TASK_FILES if found["files"].get(name) != now[name]]

    def status(self) -> str:
        """"registered" when the tasks run what the repository holds now, "stale" when the repository's
        scripts or the settings have changed since (register again), "none" when nothing is registered."""
        if self.registered() is None:
            return "none"
        return "stale" if self.changed() else "registered"

    def last(self, action: str | None = None) -> dict | None:
        """The newest result the tasks wrote (of `action`, or of any)."""
        found = [r for a in ([action] if action else config_module.TASK_ACTIONS)
                 if (r := read_result(self.dir / f"last-{a}.json"))]
        return max(found, key=lambda r: r["at"]) if found else None

    def act(self, action: str, timeout: float) -> tuple[bool, str | None, str | None]:
        """Ask the action's task and wait for its result: (done, why, the VM's state as it wrote it)."""
        if action == "rebuild":
            try:
                self.prepare(self.c, self.staging)
            except secret_files.Unsafe:
                return False, "secrets-unlocked", None     # secure-secrets first (Part K's third fix round, L-c)
            except (SeedError, OSError, ValueError):
                return False, "seed-failed", None
        before = self.last(action)
        asked = self.now()
        try:
            done = self.run([SCHTASKS, "/Run", "/TN", self.path + self.names[action]], capture_output=True, text=True,
                            timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False, "task-failed", None
        if done.returncode != 0:
            return False, "task-failed", None
        floor = asked - dt.timedelta(seconds=ASK_SLACK_S)
        began, looks = None, 0
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if began is None and looks < LAST_RUN_LOOKS:
                looks += 1
                began = self._began(action, floor)
                if began is not None:
                    floor = max(floor, began)
            found = self.last(action)
            if found and found["result"] != "running" and found != before and _stamp(found["at"]) >= floor:
                if found["result"] == "done":
                    return True, None, found.get("state")
                why = found.get("why")
                return False, (why if why in ("seed-refused", "busy") else "task-failed"), found.get("state")
            self.sleep(self.every)
        return False, "task-silent", None

    def _began(self, action: str, floor: dt.datetime) -> dt.datetime | None:
        """When the run that answers this ask began (Task Scheduler's last run time of the task, where it
        is readable and not before the ask), or None."""
        try:
            began = self.last_run(self.path + self.names[action])
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return began if began is not None and began >= floor else None


# --- the registration, prepared as the daily account (the second review of J3, C1, M-a, M-b) ----------------
# register.ps1 runs elevated and starts no program from the checkout or the user's environment: no git, no
# Python. So this side, as the daily account and never elevated, prepares what it registers: the settings
# as `vm-config` gives them (config.json's very text), the account the tasks are for (its name and SID),
# its seed staging folder, and the SHA-256 of vm.ps1, common.ps1 and config.json as the user saw them, in
# a JSON file in that account's own folder; it prints the checkout's git state beside them. register.ps1
# reads that file as data, checks every value in PowerShell, shows them and the hashes, and asks.

REGISTRATION_FORMAT = "personal-data-ark/vm-registration/1"
REGISTRATION_NAME = "registration.json"
REPO = VM.parent.parent
# What git is asked (unelevated, reading only): no pager, no file-system monitor, no optional lock (so
# `git status` never rewrites the index), no external diff or text conversion, no prompt.
_GIT = ("--no-pager", "-c", "core.fsmonitor=false")
_SID = re.compile(r"^S-1-(5-21|12-1)(-\d+){4}$")


def registration_file() -> Path:
    """Where the prepared registration goes: the daily account's own local application data (register.ps1
    finds it there through the account's profile, `-User <account>`)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return Path(base) / config_module.PREFIX / REGISTRATION_NAME


def is_elevated() -> bool:
    """Whether this process's token is an administrator's elevated one (IsUserAnAdmin reads the token)."""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def current_account(*, run=subprocess.run) -> tuple[str, str]:
    """This account's name and SID, as Windows' own whoami says them (by its full path)."""
    whoami = ntpath.join(os.environ.get("SystemRoot") or "C:\\Windows", "System32", "whoami.exe")   # a Windows path on any host
    try:
        done = run([whoami, "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        raise RegistrationError("this account's SID could not be read (whoami)") from None
    found = re.match(r'^"([^"]+)","(S-1-[0-9-]+)"\s*$', (done.stdout or "").strip())
    if done.returncode != 0 or not found:
        raise RegistrationError("this account's SID could not be read (whoami)")
    return found.group(1), found.group(2)


def _git_read(git: str, repo: Path, args: list[str], run) -> list[str] | None:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        done = run([git, *_GIT, "-C", str(repo), *args], capture_output=True, text=True, timeout=60, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return [line for line in (done.stdout or "").splitlines() if line]


def git_state(repo: Path = REPO, *, run=subprocess.run, which=shutil.which) -> list[str]:
    """The checkout's git state, as lines: the commit, whether a remote-tracking branch holds it (a commit
    pulled, not made here), whether the VM's scripts differ from it, `git diff --stat`. Reads only."""
    git = which("git")
    if not git:
        return ["git: not found, so the checkout's state is not shown (check by hand that the scripts are as you pulled them)"]
    head = _git_read(git, repo, ["log", "-1", "--format=%H %cs %s", "HEAD"], run)
    if not head:
        return [f"git: {repo} is not a git checkout git could read, so its state is not shown"]
    out = [f"git: the checkout is at {head[0]}"]
    remotes = _git_read(git, repo, ["for-each-ref", "--contains", "HEAD", "--format=%(refname:short)", "refs/remotes"], run)
    out.append(f"git: that commit is on {', '.join(remotes)}" if remotes
               else "git: NO remote-tracking branch holds that commit: it was made here, not pulled")
    status = _git_read(git, repo, ["status", "--porcelain", "--untracked-files=no", "--", "action_agent/vm"], run)
    if status is None:
        out.append("git: the VM scripts' state could not be read")
    elif status:
        out += [f"git: CHANGED from that commit: {line}" for line in status]
    else:
        out.append("git: the VM scripts (action_agent/vm) are as that commit has them")
    stat_lines = _git_read(git, repo, ["diff", "--stat", "--no-ext-diff", "--no-textconv", "HEAD"], run)
    if stat_lines:
        out.append("git: the checkout differs from that commit (git diff --stat HEAD):")
        out += [f"      {line}" for line in stat_lines]
    elif stat_lines is not None:
        out.append("git: no tracked file differs from that commit")
    return out


def prepare_registration(c, out: Path | None = None, *, run=subprocess.run, elevated: Callable[[], bool] = is_elevated,
                         account: Callable[[], tuple[str, str]] | None = None, which=shutil.which,
                         now: Callable[[], dt.datetime] | None = None, repo: Path = REPO) -> tuple[Path, dict, list[str]]:
    """Write the prepared registration (as the daily account, never elevated): (where, what, the lines to
    print). Refuses an elevated run before anything: git and Python then run unelevated alone."""
    if elevated():
        raise RegistrationError("this runs as your daily account, not elevated: open an ordinary window and run it "
                                "there (register.ps1, as administrator, is the step after)")
    name, sid = (account or (lambda: current_account(run=run)))()
    if not _SID.match(sid):
        raise RegistrationError(f"the tasks are for a person's account of this machine or its domain, not {sid}")
    text = config_module.as_json(c)
    data = json.loads(text)
    files = {n: sha256((VM / n).read_bytes()) for n in COPIED}
    files["config.json"] = sha256(text.encode("utf-8"))
    made = (now or (lambda: dt.datetime.now(dt.timezone.utc)))().strftime("%Y-%m-%dT%H:%M:%SZ")
    prepared = {"format": REGISTRATION_FORMAT, "prepared": made, "account": {"name": name, "sid": sid},
                "seed_staging": data["seed_staging"], "files": files, "config": text}
    path = Path(out) if out else registration_file()
    _plain_folder(path.parent.parent)
    _plain_folder(path.parent)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise RegistrationError(f"{path} is a link")
    write_atomically(path, json.dumps(prepared, indent=2).encode("utf-8"))
    lines = [f"the tasks are for the account {name} ({sid})",
             f"the VM {c.vm_name}: its folder {data['vm_dir']}, the tasks' copy in {data['task_dir']}, "
             f"its tasks in Task Scheduler's {data['task_path']}",
             f"a rebuild's seed staged in {data['seed_staging']}",
             *(f"SHA-256 of {n}: {h}" for n, h in files.items()),
             *git_state(repo, run=run, which=which),
             f"prepared: {path}",
             "next, signed in as the administrator (never Run as different user from this session): the administrator's copy "
             "at the commit above (action_agent/README.md step 5), "
             f"then from it powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\\action_agent\\vm\\register.ps1 "
             f"-User {name} -WhatIf, then without -WhatIf; register only if it shows these SHA-256 and the git state above is a "
             "commit you pulled"]
    return path, prepared, lines
