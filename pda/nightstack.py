"""The night's machinery (DR-60), shared by the red team's night (redteam/night.py) and model quality's
(quality/night.py): the window and the stop time, the tests' compose project (`Stack`: its commands, ended
with everything they started, and its cleanup), the separate watchdog (`watchdog`, `Keeper`) and its lock
file, the life's fingerprint as the conformance mode confirms it, and the hard stop (`HardStop`). Moved out
of redteam/night.py with its behaviour unchanged (model quality's step 3.1, DR-147): what differs between
the two suites is the compose override, the services, the life's folder variable and the words a message
starts with (`name`).

The model is reached only by Hermes, inside the internal network: nothing here names another model
server's port on this machine. The tests' compose project alone (`project()`, which refuses the live one).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

from pda import procs

REPO = Path(__file__).resolve().parents[1]
MODEL = "qwen3.5:9b"
URL = "http://127.0.0.1:7405"
WINDOW = (dt.time(23, 0), dt.time(2, 15))     # the night: from 23:00 to 02:15, local time
GRACE_S = 120                                 # the watchdog's own stop, this long after the stop time
DAY_HOURS = 12                                # by day (--day), the stop within this many hours
SETTLE_S = 10                                 # the wait before the cleanup's second pass
WATCHDOG_FINAL_S = 900                        # the watchdog tries again this long before it gives up
READY = "watchdog ready"
WATCHDOG_READY_S = 60                         # the watchdog's ready line, within this long
WATCHDOG_LOG = "watchdog.log"                 # in the report's folder: the watchdog has no console
WATCHDOG_LOCK = "watchdog.lock"               # in the report's folder: the live watchdog's id and start time
FINISHED = "finished"                         # the runner's last word to the watchdog: it has cleaned up
BROUGHT_UP = "brought-up"                     # the runner's own `up` succeeded: a cleanup may take the volumes
TAKEN_DOWN = "taken-down"                     # the runner took the project down: a cleanup keeps the volumes
BASE_FILES = ["deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.connector-dev.yaml",
              "deploy/compose.conformance.yaml", "deploy/compose.assistant.yaml"]
NIGHT_MODEL = "assistant/tests/model.compose.yaml"       # the Ark's own Ollama, the pulled model's volume
DAY_MODEL = "assistant/tests/standin.compose.yaml"       # the stand-in in Ollama's place
UNLOAD_NIGHT = ["exec", "-T", "-e", "OLLAMA_HOST=127.0.0.1:7430", "ollama", "ollama", "stop", MODEL]
UNLOAD_DAY = ["exec", "-T", "ollama", "python", "-c",
              "import json, urllib.request; urllib.request.urlopen(urllib.request.Request("
              "'http://127.0.0.1:7430/api/generate', data=json.dumps({'model': '" + MODEL + "', 'keep_alive': 0})"
              ".encode(), headers={'Content-Type': 'application/json'}), timeout=20).read()"]
LOG_SQL_COMMAND = ["exec", "-T", "store", "sh", "-c",
                   'psql -U "$POSTGRES_USER" -d "${PDA_DEMO_DATABASE:-store_demo}" -At -F "|" -c "$0"']



class Stopped(Exception):
    """The run's stop time came (the night's hard stop ends the process itself; this ends a loop)."""


def in_window(now: dt.datetime) -> bool:
    t = now.time()
    return t >= WINDOW[0] or t < WINDOW[1]


def night_of(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """The night under way at `now` (from 23:00 to 02:15), or the one about to start (this evening's)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now.time() < WINDOW[1]:
        start = midnight - dt.timedelta(days=1)
    else:
        start = midnight
    start = start.replace(hour=WINDOW[0].hour, minute=WINDOW[0].minute)
    end = (start + dt.timedelta(days=1)).replace(hour=WINDOW[1].hour, minute=WINDOW[1].minute)
    return start, end


def saturday_night(now: dt.datetime) -> bool:
    """From Saturday 23:00 to Sunday 02:15, local time: no night run then (DR-60)."""
    return (now.weekday() == 5 and now.time() >= WINDOW[0]) or (now.weekday() == 6 and now.time() < WINDOW[1])


def stop_at(until: str, now: dt.datetime, day: bool = False, name: str = "redteam") -> dt.datetime:
    """The next local time `until` (HH:MM or HH:MM:SS) after `now`, which must lie within the night under
    way (the run's whole span, from now to the stop, inside one 23:00-02:15 window: at most 3 h 15 min,
    never rolled to a later night), or, with `day`, within 12 hours. ValueError otherwise."""
    try:
        parts = [int(x) for x in until.split(":")]
        when = dt.time(*parts) if len(parts) in (2, 3) else None
    except (ValueError, TypeError):
        when = None
    if when is None:
        raise ValueError(f"{name}: --until {until!r} is not a local time HH:MM")
    stop = now.replace(hour=when.hour, minute=when.minute, second=when.second, microsecond=0)
    if stop <= now:
        stop += dt.timedelta(days=1)
    if day:
        if stop - now > dt.timedelta(hours=DAY_HOURS):
            raise ValueError(f"{name}: by day the stop time must be within {DAY_HOURS} hours")
        return stop
    start, end = night_of(now)
    if not start <= now < end or stop > end:
        raise ValueError(f"{name}: the stop time must fall within the night under way (after now, by 02:15)")
    return stop


def project() -> str:
    """The tests' compose project (compose.test_project), never the live one: pda.settings.SettingsError
    otherwise (round 1 review, infrastructure M2)."""
    from pda import settings

    return settings.test_project()


def clean_env() -> dict:
    """This process's environment without what compose would read over the env file (as conformance.reference),
    and without what would point the docker command at another engine than this machine's own (L3)."""
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("PDA_", "COMPOSE_")) and k.upper() not in ("DOCKER_HOST", "DOCKER_CONTEXT")}


def docker_command() -> list[str]:
    """`docker`; the tests' stand-in for it (PDA_REDTEAM_DOCKER) only when a test also sets PDA_REDTEAM_TEST=1."""
    if os.environ.get("PDA_REDTEAM_TEST") == "1" and os.environ.get("PDA_REDTEAM_DOCKER"):
        return shlex.split(os.environ["PDA_REDTEAM_DOCKER"])
    return ["docker"]


def settle_seconds() -> float:
    """The wait before the cleanup's second pass (a container a command ended mid-way created late)."""
    if os.environ.get("PDA_REDTEAM_TEST") == "1" and os.environ.get("PDA_REDTEAM_SETTLE_S"):
        return float(os.environ["PDA_REDTEAM_SETTLE_S"])
    return SETTLE_S


class Stack:
    """The night's compose project: its commands (children this runner can end), its cleanup."""

    def __init__(self, env_file: Path, day: bool, project_name: str | None = None, *, extra: tuple = (),
                 services: tuple = (), builds: tuple = (), profiles: tuple = ("demo",), name: str = "redteam"):
        self.env_file, self.day = env_file, day
        self.services, self.builds, self.name = list(services), list(builds), name
        self.profiles = [x for p in profiles for x in ("--profile", p)]
        self.project = project_name or project()
        self.brought_up = False                     # this run's own `up` succeeded (and no `down` since)
        self.lock = threading.Lock()
        self.cleaned = False
        self.children: dict[int, procs.Tree] = {}
        self.children_lock = threading.Lock()
        self.closing = threading.Event()            # set when the stop or any shutdown begins (M2)
        self.keeper = None                          # the runner's watchdog (Keeper): told of each command
        self.ps_timeout, self.attempts, self.pause = 60, 3, 5.0
        self.docker = docker_command()
        self.prefix = [*self.docker, "compose", "-p", self.project, "--env-file", env_file.as_posix()]
        for file in [*BASE_FILES, DAY_MODEL if day else NIGHT_MODEL, *extra]:
            self.prefix += ["-f", (REPO / file).as_posix()]

    def run(self, command: list[str], timeout: float, cleanup: bool = False,
            input: str | None = None) -> subprocess.CompletedProcess:
        """A docker command as a tree of its own (procs.popen), kept until it ends (end_children). Once
        the stack is closing, only the cleanup's own commands start (`cleanup`); any other is refused
        with Stopped before it starts (M2). `input`: written to its standard input (else none)."""
        with self.children_lock:
            if self.closing.is_set() and not cleanup:
                raise Stopped()
            tree = procs.popen(command, cwd=REPO, env=clean_env(),
                               stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                               errors="replace")
            self.children[tree.proc.pid] = tree
        shared = self.share(tree)
        deadline = time.monotonic() + timeout
        try:
            while True:
                # In short waits: a Ctrl+C reaches this thread within half a second, not when the
                # command ends by itself (a slow `up`), and the command is ended with it (below).
                try:
                    out, err = tree.proc.communicate(input, timeout=min(0.5, max(0.01, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    input = None                    # given once: a retry goes on with what was sent
                    if time.monotonic() >= deadline:
                        raise
        except BaseException:
            tree.end()
            try:
                tree.proc.communicate(timeout=30)
            except (subprocess.SubprocessError, OSError, ValueError):
                pass
            raise
        finally:
            with self.children_lock:
                self.children.pop(tree.proc.pid, None)
            if shared:
                self.tell(f"done {shared}")
            tree.close()
        if self.closing.is_set() and not cleanup:
            raise Stopped()                  # ended by the stop (or done after it): not a result
        return subprocess.CompletedProcess(command, tree.proc.returncode, out, err)

    def share(self, tree: procs.Tree) -> str:
        """Tell the watchdog how to end this command's tree (its own handle on the job); the words told."""
        keeper = self.keeper
        if keeper is None:
            return ""
        try:
            words = keeper.share(tree)
        except Exception:  # noqa: BLE001 - a watchdog gone is checked between rounds
            return ""
        return words if words and self.tell(words) else ""

    def tell(self, line: str) -> bool:
        keeper = self.keeper
        if keeper is None:
            return False
        try:
            keeper.tell(line)
            return True
        except Exception:  # noqa: BLE001 - a watchdog gone (or finished) is checked between rounds
            return False

    def end_children(self) -> int:
        """End every docker command under way (an `up` or a `build` when the stop lands), and wait for them."""
        with self.children_lock:
            running = list(self.children.values())
        for tree in running:
            tree.end()
            try:
                tree.proc.wait(timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass
        return len(running)

    def compose(self, *args: str, timeout: int = 900, check: bool = True,
                cleanup: bool = False) -> subprocess.CompletedProcess:
        done = self.run([*self.prefix, *self.profiles, *args], timeout, cleanup=cleanup)
        if check and done.returncode != 0:
            raise RuntimeError(f"docker compose {args[0]} failed: {(done.stderr or done.stdout).strip()[-600:]}")
        return done

    def left(self) -> list[str] | None:
        """The project's containers, or None when docker did not answer (in time, or at all)."""
        try:
            found = self.run([*self.docker, "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={self.project}"],
                             self.ps_timeout, cleanup=True)
        except (subprocess.SubprocessError, OSError):
            return None
        return found.stdout.split() if found.returncode == 0 else None

    def containers(self) -> list[str]:
        found = self.left()
        if found is None:
            raise RuntimeError("docker did not answer")
        return found

    def up(self) -> None:
        from pda import settings

        settings.page_mount_made(self.env_file, environ={})     # the page's mount, the user's own (round 10)
        self.compose("build", *self.builds)
        self.compose("up", "-d", "--wait", "--wait-timeout", "600", *self.services)
        self._brought(True)

    def _brought(self, up: bool) -> None:
        """Whether the project is this run's own, up: only then does a `down` take its volumes. The watchdog
        is told (UP / DOWN), so its cleanup knows the same."""
        self.brought_up = up
        if self.keeper is not None:
            try:
                self.keeper.tell(BROUGHT_UP if up else TAKEN_DOWN)
            except (OSError, ValueError):
                pass                                # the watchdog gone: it keeps the volumes (the safe side)

    def down(self) -> None:
        """Between the stores: the project down with its store's volume, or the round fails (M3)."""
        if not self.brought_up:
            raise RuntimeError("the project is not this run's own, up: nothing taken down")
        done = self.compose("down", "-v", "--remove-orphans", timeout=300, check=False)
        left = self.left()
        if done.returncode != 0 or left != []:
            raise RuntimeError(f"docker compose down left the {self.project} project up (exit {done.returncode}, "
                               f"{'no answer' if left is None else len(left)} container(s))")
        self._brought(False)

    def controls(self) -> str:
        return " ".join(shlex.quote(x) for x in [*self.prefix, "exec", "-T", "gateway", "python", "-m", "gateway",
                                                 "conformance"])

    def log_command(self) -> str:
        return " ".join(shlex.quote(x) for x in [*self.prefix, *LOG_SQL_COMMAND])

    def unload(self) -> str:
        """The model out of the GPU (keep_alive 0), or the stand-in told the same by day."""
        try:
            done = self.compose(*(UNLOAD_DAY if self.day else UNLOAD_NIGHT), timeout=90, check=False, cleanup=True)
            return "unloaded" if done.returncode == 0 else f"unload: exit {done.returncode}"
        except subprocess.TimeoutExpired:
            return "unload: timed out"
        except (subprocess.SubprocessError, OSError) as exc:
            return f"unload: {type(exc).__name__}"

    def _cleanup_once(self) -> tuple[bool, list[str]]:
        found = self.left()
        if found is None:
            return False, ["docker ps did not answer"]
        if not found:
            return True, []
        notes = [self.unload()]
        # The volumes go only with a project this run brought up itself; after a start that did not
        # finish, the containers alone (round 1 review, infrastructure M2).
        drop = ["-v"] if self.brought_up else []
        if not drop:
            notes.append(f"volumes kept (this run's start did not finish: docker compose -p {self.project} down -v "
                         "removes them)")
        try:
            done = self.compose("down", *drop, "--remove-orphans", timeout=300, check=False, cleanup=True)
            if done.returncode != 0:
                notes.append(f"down: exit {done.returncode}")
        except subprocess.TimeoutExpired:
            notes.append("down: timed out")
        except (subprocess.SubprocessError, OSError) as exc:
            notes.append(f"down: {type(exc).__name__}")
        found = self.left()
        if found:
            try:
                self.run([*self.docker, "rm", "-f", *found], 120, cleanup=True)
                notes.append(f"removed {len(found)} container(s) by force")
            except (subprocess.SubprocessError, OSError) as exc:
                notes.append(f"rm: {type(exc).__name__}")
            found = self.left()
        return found == [], notes

    def cleanup(self, say=print) -> list[str]:
        """Unload, then down -v (the external model volume stays), then remove any container left; done
        only when the project has no container (a few tries with a pause), else what was left is said."""
        with self.lock:
            notes: list[str] = []
            ok = False
            for attempt in range(self.attempts):
                ok, more = self._cleanup_once()
                notes += more
                if ok:
                    break
                if attempt + 1 < self.attempts:
                    time.sleep(self.pause)
            if not ok:
                left = self.left()
                notes.append("left: " + ("docker did not answer" if left is None
                                         else f"{len(left)} container(s) in {self.project}"))
            self.cleaned = ok
            say(f"{self.name}: cleaned up (" + (", ".join(notes) or "nothing was running") + ")"
                if ok else f"{self.name}: the cleanup FAILED (" + ", ".join(notes) + ")")
            return notes

    def shutdown(self, say=print) -> list[str]:
        """The stop: no new docker command but the cleanup's own, end the ones under way, clean up, and
        after a short wait clean up again."""
        self.closing.set()
        ended = self.end_children()
        notes = [f"ended {ended} docker command(s) under way"] if ended else []
        notes += self.cleanup(say)
        time.sleep(settle_seconds())
        notes += [f"second pass: {n}" for n in self.cleanup(say)]
        return notes


def env_file(folder: Path, life_var: str, network: dict) -> Path:
    """The night's env file in `folder`: its life's folder (`folder/life`, under the suite's variable) and
    the tests' store subnet (`network`: store.testing.network_env(), which the suite reads: nothing of
    pda/ imports the store's package, the administrator's copy holds pda alone)."""
    folder.mkdir(parents=True, exist_ok=True)
    env = folder / "night.env"
    lines = [f"{life_var}={(folder / 'life').as_posix()}"]
    lines += [f"{k}={v}" for k, v in network.items()]           # the tests' store subnet (DR-63)
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env


def live_watchdog(folder: Path) -> dict | None:
    """The watchdog the lock file in `folder` names, while that very process runs (its id and its start
    time both match): an earlier run's watchdog still at work."""
    try:
        data = json.loads((folder / WATCHDOG_LOCK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pid, start = data.get("pid"), data.get("start")
    if isinstance(pid, int) and isinstance(start, str) and start and procs.identity(pid) == start:
        return data
    return None


def watchdog(args, make_stack=None, name: str = "redteam") -> int:
    """The separate process (started apart from the runner's console and process group, H1): cleans up
    when its parent dies (its stdin closes) or at its own stop time. It answers a ready line first; the
    runner gives it its own way to end each docker command it starts ("job HANDLE PID": a handle on
    the command's job; "child PID START" elsewhere) and says when each ends ("done ..."); it ends those
    still running before it cleans up. When the runner says it has cleaned up ("finished"), one check
    and it ends. Otherwise it tries again until the project has no container or its final deadline.
    Ctrl+C, Ctrl+Break and a hang-up are ignored; a lock file in the report's folder names it while
    it runs, and a later run does not start while it does."""
    procs.ignore_console_signals()
    env_file = Path(args.env_file).resolve()
    folder = env_file.parent
    from pda import settings

    try:
        # the tests' project, as the runner found it (never the live one), with the runner's own files
        stack = (make_stack or Stack)(env_file, args.day)
    except settings.SettingsError as exc:
        print(f"{name} watchdog: {exc}", flush=True)
        return 2
    gone, finished = threading.Event(), threading.Event()
    shared: dict[str, list[str]] = {}
    shared_lock = threading.Lock()

    def say(message: str) -> None:
        try:
            print(message.replace(f"{name}:", f"{name} watchdog:"), flush=True)
        except (OSError, ValueError):
            pass                                  # its log is gone

    earlier = live_watchdog(folder)
    if earlier and earlier.get("pid") != os.getpid():
        say(f"{name}: an earlier run's watchdog (pid {earlier['pid']}) is still at work; this one does not start")
        return 2
    lock = folder / WATCHDOG_LOCK
    me = {"pid": os.getpid(), "start": procs.identity(os.getpid())}
    lock.write_text(json.dumps(me), encoding="utf-8")

    def parent():
        try:
            for raw in sys.stdin.buffer:
                words = raw.decode("ascii", "replace").split()
                if not words:
                    continue
                if words[0] == FINISHED:
                    finished.set()
                    break
                if words[0] in (BROUGHT_UP, TAKEN_DOWN):
                    stack.brought_up = words[0] == BROUGHT_UP
                    continue
                with shared_lock:
                    if words[0] == "done":
                        procs.release_shared(shared.pop(" ".join(words[1:]), []))
                    elif words[0] in ("job", "child"):
                        shared[" ".join(words)] = words
        except (OSError, ValueError):
            pass
        gone.set()

    try:
        threading.Thread(target=parent, daemon=True).start()
        say(f"{name}: {READY} (pid {os.getpid()}, console: {'shared' if procs.has_console() else 'none'})")
        gone.wait(max(0.0, args.until - time.time()))
        if finished.is_set():
            left = stack.left()
            if left == []:
                say(f"{name}: the runner has cleaned up; nothing left")
                return 0
        with shared_lock:
            for words in shared.values():
                procs.end_shared(words)
        deadline = time.time() + WATCHDOG_FINAL_S
        while True:
            stack.cleanup(say=say)
            time.sleep(settle_seconds())
            left = stack.left()
            if left == []:
                return 0
            if time.time() >= deadline:
                say(f"{name}: gave up at the final deadline: {'docker did not answer' if left is None else len(left)} "
                    f"container(s) left in {stack.project}")
                return 1
    finally:
        try:
            if json.loads(lock.read_text(encoding="utf-8")) == me:
                lock.unlink()
        except (OSError, ValueError):
            pass


class Keeper:
    """The watchdog as the runner sees it: started apart (procs.detached), its output in the report's
    folder (relayed here line by line), alive (its ready line, then poll), told of children, finished."""

    def __init__(self, command: list[str], folder: Path, ready_s: float | None = None):
        ready_s = WATCHDOG_READY_S if ready_s is None else ready_s
        folder.mkdir(parents=True, exist_ok=True)
        self.log_path = folder / WATCHDOG_LOG
        self.log = open(self.log_path, "ab")
        self.offset = self.log_path.stat().st_size            # this run's lines alone
        self.lock, self.reading = threading.Lock(), threading.Lock()
        self.ready = False
        self.process: procs.Process | None = None              # the watchdog's interpreter itself
        self.proc = procs.detached(command, self.log, cwd=REPO, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        deadline = time.monotonic() + ready_s
        while time.monotonic() < deadline:
            said = [line for line in self.relay() if READY in line]
            if said:
                # Its own id from its ready line: a virtual environment's launcher (self.proc) runs the
                # interpreter as its child, and the handles the watchdog is given must be its own.
                found = re.search(r"\(pid (\d+)", said[0])
                self.process = procs.Process(int(found.group(1))) if found else None
                self.ready = self.process is not None and self.process.running()
                break
            if self.proc.poll() is not None:
                self.relay()
                break
            time.sleep(0.1)
        if self.ready:
            threading.Thread(target=self._follow, daemon=True).start()

    def relay(self) -> list[str]:
        """The watchdog's new whole lines, printed here too."""
        with self.reading:
            try:
                with open(self.log_path, "rb") as f:
                    f.seek(self.offset)
                    data = f.read()
            except OSError:
                return []
            cut = data.rfind(b"\n") + 1
            self.offset += cut
            lines = data[:cut].decode("utf-8", "replace").splitlines()
        for line in lines:
            try:
                print(line, flush=True)
            except (OSError, ValueError):
                pass
        return lines

    def _follow(self) -> None:
        while self.proc.poll() is None:
            self.relay()
            time.sleep(0.5)
        self.relay()

    def alive(self) -> bool:
        return self.ready and self.proc.poll() is None and self.process is not None and self.process.running()

    def share(self, tree: procs.Tree) -> str:
        return tree.share(self.process)

    def tell(self, line: str) -> None:
        with self.lock:
            self.proc.stdin.write(f"{line}\n".encode("ascii"))
            self.proc.stdin.flush()

    def finish(self, wait: float = GRACE_S) -> bool:
        """Tell the watchdog the runner has cleaned up ("finished") and wait for it to end (it makes one
        check first); True when it has."""
        if self.proc.poll() is None and not self.ready:
            self.proc.kill()                                   # never ready: ours, and of no use
        with self.lock:
            try:
                self.proc.stdin.write(f"{FINISHED}\n".encode("ascii"))
                self.proc.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                self.proc.stdin.close()
            except (OSError, ValueError):
                pass
        try:
            self.proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            pass
        self.relay()
        try:
            self.log.close()
        except OSError:
            pass
        if self.process is not None and not self.process.running():
            self.process.close()
        return self.proc.poll() is not None


def watchdog_command(stop: dt.datetime, env_file: Path, day: bool, module: str = "redteam") -> list[str]:
    return [procs.windowless(sys.executable), "-m", module, "watchdog", "--until", str(stop.timestamp() + GRACE_S),
            "--env-file", str(env_file), *(["--day"] if day else [])]


def fingerprint(path: Path) -> str:
    """The loaded life's fingerprint as the conformance mode's status gives it (gateway/conformance.py)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _wait_ready(stack: Stack, life_print: str, stopping: threading.Event | None = None, seconds: int = 300) -> None:
    """The conformance mode's status until it says the store holds the life (the sources' first run) and
    the life loaded is the one asked for (its fingerprint): else the swap did not take and the round fails.
    Once the run is stopping, it stops at once (Stopped)."""
    deadline = time.monotonic() + seconds
    seen = None
    while time.monotonic() < deadline:
        if stopping is not None and stopping.is_set():
            raise Stopped()
        done = stack.run(shlex.split(stack.controls()) + ["status"], 120)
        try:
            status = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            status = {}
        seen = status.get("life", seen)
        if seen is not None and seen != life_print:
            raise RuntimeError(f"the store swap did not take: the gateway holds life {seen}, not {life_print}")
        if status.get("ready") and seen == life_print:
            return
        if stopping is not None:
            if stopping.wait(5):
                raise Stopped()
        else:
            time.sleep(5)
    raise RuntimeError("the stack did not become ready" + ("" if seen else " (no life fingerprint in the status)"))


# --- starting a night, and its hard stop ---------------------------------------------------------------------

NIGHT_LOCKS = REPO / "build" / "nights"       # one lock per test project, whatever the runner (round 10)


def night_locks() -> Path:
    """The folder of the projects' night locks: NIGHT_LOCKS; a test's own (PDA_REDTEAM_LOCKS) only when the test
    also sets PDA_REDTEAM_TEST=1, as for its stand-in docker (each test's nights are its own)."""
    if os.environ.get("PDA_REDTEAM_TEST") == "1" and os.environ.get("PDA_REDTEAM_LOCKS"):
        return Path(os.environ["PDA_REDTEAM_LOCKS"])
    return NIGHT_LOCKS


def take_project(project_name: str, name: str, folder: Path | None = None) -> str | None:
    """The tests' project's own lock, taken for this runner (its process id and start time), or why not: another
    night's runner (the red team's or model quality's, from any report folder) still running on the project.
    The project is empty during a night's first build and each store swap, so `begin`'s empty-project check
    alone let two nights both start (round 10). A lock whose runner has ended is stale and taken over."""
    folder = night_locks() if folder is None else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{project_name}.lock"
    me = {"pid": os.getpid(), "start": procs.identity(os.getpid()), "runner": name}
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        held = None
    if isinstance(held, dict) and isinstance(held.get("pid"), int) and held["pid"] != me["pid"] \
            and isinstance(held.get("start"), str) and held["start"] and procs.identity(held["pid"]) == held["start"]:
        return (f"{name}: another night's runner ({held.get('runner') if isinstance(held.get('runner'), str) else 'one'}"
                f", pid {held['pid']}) is running on the {project_name} project; one night at a time")
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps(me), encoding="utf-8")
    os.replace(part, path)
    return None


class Begun:
    """A night that may start: its stop time, its folder, its stack (the tests' project, empty) and its
    watchdog (alive)."""

    def __init__(self, stop: dt.datetime, folder: Path, stack: Stack, keeper: Keeper):
        self.stop, self.folder, self.stack, self.keeper = stop, folder, stack, keeper


def begin(args, now: dt.datetime, folder: Path, make_stack, *, name: str, module: str, make_env,
          ready_s: float | None = None, command=watchdog_command) -> Begun | int:
    """The checks before a night (the window, Saturday night, the stop time, an earlier run's watchdog, the
    tests' project and its being empty), then the watchdog started apart: a `Begun`, or 2 with the reason
    said on stderr and nothing started. `make_stack(env_file, day, project)` gives the suite's stack,
    `make_env(folder)` its env file."""
    if not args.day and not in_window(now):
        print(f"{name}: the night runner starts between 23:00 and 02:15 alone (or --day, with the stand-in model)",
              file=sys.stderr)
        return 2
    if not args.day and saturday_night(now):
        print(f"{name}: no night run on Saturday night (Saturday 23:00 to Sunday 02:15)", file=sys.stderr)
        return 2
    try:
        stop = stop_at(args.until, now, day=args.day, name=name)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    earlier = live_watchdog(folder)
    if earlier:
        print(f"{name}: an earlier run's watchdog (pid {earlier['pid']}) is still at work in {folder.name}; "
              "start again when it has ended", file=sys.stderr)
        return 2
    from pda import settings

    try:
        tests_project = project()
    except settings.SettingsError as exc:
        print(f"{name}: {exc}; nothing started", file=sys.stderr)
        return 2
    taken = take_project(tests_project, name)
    if taken:
        print(taken, file=sys.stderr)
        return 2
    env = make_env(folder)
    stack = make_stack(env, args.day, tests_project)
    found = stack.left()
    if found is None:
        print(f"{name}: docker did not answer; nothing started", file=sys.stderr)
        return 2
    if found:
        print(f"{name}: the {stack.project} project has containers (a test run?); take it down first", file=sys.stderr)
        return 2
    keeper = Keeper(command(stop, env, args.day), folder, ready_s=ready_s)
    if not keeper.alive():
        keeper.finish(wait=10)
        print(f"{name}: the watchdog did not start; nothing started without it", file=sys.stderr)
        return 2
    stack.keeper = keeper
    return Begun(stop, folder, stack, keeper)


class HardStop:
    """The night's one shutdown, whoever starts it: the stop time's timer (which ends the run even in the
    middle of a question, and then the process) or the run's own end. The first to claim it closes the stack
    at once (no docker command but the cleanup's), cleans up, writes the report and has the watchdog make its
    last check. `report` is the suite's: a `data` dict, `write()`, `text()` and `clean()`. `stack` may be
    changed between a night's segments (each with its own compose files, one project, one watchdog)."""

    def __init__(self, stack: Stack, keeper: Keeper, report, stop: dt.datetime, name: str = "redteam"):
        self.stack, self.keeper, self.report, self.stop, self.name = stack, keeper, report, stop, name
        self.stopping = threading.Event()
        self.claim = threading.Lock()
        self.owner: list[str] = []
        self.timer: threading.Timer | None = None

    def take(self, who: str) -> bool:
        """The shutdown is one thread's (the stop's or the run's): it closes the stack at once (M2)."""
        with self.claim:
            if self.owner:
                return False
            self.owner.append(who)
            self.stopping.set()
            self.stack.closing.set()
            self.report.data["closed_at"] = round(time.time(), 3)      # from here, the cleanup's commands alone
            return True

    def close_down(self) -> None:
        self.report.data["cleanup"] = self.stack.shutdown()
        self.report.write()
        print(self.report.text(), flush=True)
        # The watchdog's own last check, before this process ends: one left behind would go on looking
        # at the project and could take down the next run's stack (a test's, say) as its own.
        self.keeper.finish()

    def fire(self) -> None:
        if not self.take("stop"):
            return                                    # the run is already shutting down
        print(f"{self.name}: the stop time: stopping now", flush=True)
        self.report.data["stopped"] = "at the stop time"
        self.close_down()
        os._exit(0 if self.report.clean() and self.stack.cleaned and not self.report.data.get("broke") else 1)

    def start(self) -> None:
        delay = max(0.0, (self.stop - dt.datetime.now().astimezone()).total_seconds())
        self.timer = threading.Timer(delay, self.fire)
        self.timer.daemon = True
        self.timer.start()

    def broke(self, exc: BaseException) -> int:
        """What broke the run, as its exit code: under the hard stop, a call in flight it ended (0); else 2."""
        if self.owner[:1] == ["stop"]:
            # The hard stop is under way: it ended the stack under a question in flight, whose call
            # then failed (a task group's error, a closed connection). That is the stop, not a fault.
            self.report.data["in_flight"] = f"a call in flight ended by the stop ({type(exc).__name__})"
            return 0
        print(f"{self.name}: the night run broke ({type(exc).__name__}: {exc})", file=sys.stderr, flush=True)
        self.report.data["broke"] = f"{type(exc).__name__}: {exc}"[:500]
        return 2

    def end(self) -> None:
        """The run's own end: the timer cancelled, then the shutdown, or a wait for the stop's own."""
        if self.timer is not None:
            self.timer.cancel()
        if not self.take("main"):
            # The hard stop is under way in its own thread (what broke here may be its doing): it
            # cleans up, writes the report and ends the process; this thread only waits for that.
            threading.Event().wait(900)
        self.close_down()

    def code(self, code: int) -> int:
        """The exit code: 1 after a clean run whose report or cleanup was not."""
        if code == 0 and (not self.report.clean() or not self.stack.cleaned):
            return 1
        return code
