"""The page's controller for the action agent's VM: start, stop and rebuild (stage J, DR-55).

It runs on this machine, in the host process (`python -m action_agent host`), as the user, never
elevated. Where register.ps1 has registered the VM's tasks (Part J3, DR-64: an administrator's one-off
step), each action asks its SYSTEM task by name and reads the result the task writes (action_agent/
tasks.py); a rebuild's seed is rendered here first, into the user's own staging folder. Where nothing
is registered, it runs the Ark's own script (action_agent/vm/vm.ps1) as the user, which works for
state, start and stop only if the user is in the "Hyper-V Administrators" group (the documented
fallback, with its trade-off); a rebuild then fails (script-failed), since only SYSTEM and the
Administrators may write the VM's folder.
It acts on the VM the settings name alone, and only through a fixed task name or one of four fixed
argument lists: nothing of a request ever reaches a command line.

The page's server runs in a container on internal networks alone (no route to this machine), so
the page cannot call the controller; the controller reaches the page instead, the way an operator
reaches the gateway's local entry: it runs `docker exec -i <the page's container> python -m web
vm-link`, a small process inside the page's container that speaks to the page's server on that
container's own loopback, with a token the server makes at each start (web/vm.py). Over that
process's standard input and output, one JSON object per line:

    from the page:  {"id": "r-...", "vm": "<name>", "action": "start" | "stop" | "rebuild" | "state"}
    to the page:    {"event": "hello", "vm": "<name>", "process": "p-..."}   when the link opens (the
                    process: this controller process's own id, so the page drops what an earlier one left)
                    {"event": "state", "state": "running" | "off" | ...}
                    {"event": "tasks", "tasks": "registered" | "stale" | "none", "changed": [<file>...],
                     "ran": null | {"action", "result": "running" | "done" | "failed", "at": "<UTC time>",
                     "why"?: <task's code>}}   (changed: when stale, which of vm.ps1, common.ps1 and
                     config.json differ from the copy registered)
                    {"id": "r-...", "outcome": "started" | "done" | "failed" | "refused", "why"?: <code>, "state"?: ...}

A request for another VM, an action not in the list, or a second action while one runs is refused.
A rebuild is done when the new VM's agent answers the host-side door and its network check passes
(DR-54): a clean VM, walled as it should be.
"""

from __future__ import annotations

import json
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

SCRIPT = Path(__file__).resolve().parent / "vm" / "vm.ps1"
POWERSHELL = ("powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File")
ACTIONS = {"state": "State", "start": "Start", "stop": "Stop", "rebuild": "Rebuild"}
TIMEOUTS = {"state": 60, "start": 300, "stop": 300, "rebuild": 1800}
STATES = ("running", "off", "starting", "stopping", "saved", "paused", "missing", "other")
WHY = ("not-this-vm", "not-an-action", "busy", "bad-request", "script-failed", "agent-silent", "wall-failed",
       "task-failed", "task-silent", "seed-failed", "seed-refused", "secrets-unlocked")
REBUILT_WAIT_S = 45 * 60      # the install, from the ISO, through the proxy
_ID = re.compile(r"^r-[A-Za-z0-9_-]{8,40}$")


def argv(action: str, script: Path = SCRIPT) -> list[str]:
    """The one command line for an action: fixed, from the table above."""
    return [*POWERSHELL, str(script), "-Action", ACTIONS[action]]


def run_script(args: list[str], timeout: float) -> tuple[int, str]:
    done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return done.returncode, done.stdout


def parse_state(stdout: str) -> str:
    """The script's last line, {"state": "<Hyper-V's word>"}, as one of STATES."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            found = json.loads(line)
        except ValueError:
            continue
        word = str(found.get("state", "")).lower() if isinstance(found, dict) else ""
        return word if word in STATES else "other"
    return "other"


class Controller:
    """The controller's rules, apart from how it is reached (a test hands it lines)."""

    def __init__(self, vm_name: str, send: Callable[[dict], None], *, runner: Callable = run_script,
                 rebuilt: Callable[[], str] | None = None, script: Path = SCRIPT, tasks=None):
        self.vm_name = vm_name
        self.tasks = tasks          # action_agent.tasks.Tasks, or None: vm.ps1 as the user alone
        self.send = send
        self.runner = runner
        self.rebuilt = rebuilt or (lambda: "done")     # after a rebuild: "done", "agent-silent" or "wall-failed"
        self.script = script
        self._busy: str | None = None
        self._lock = threading.Lock()
        self.threads: list[threading.Thread] = []
        self.process = "p-" + secrets.token_urlsafe(12)    # this process's id, new at each start

    def hello(self) -> None:
        self.send({"event": "hello", "vm": self.vm_name, "process": self.process})
        self.tell_tasks()

    def _by_tasks(self) -> bool:
        return self.tasks is not None and self.tasks.status() != "none"

    def tell_tasks(self) -> None:
        """Whether the tasks are registered (and run what the repository holds), and the last result
        they wrote, for the page (fixed words alone)."""
        if self.tasks is None:
            return
        try:
            status, ran = self.tasks.status(), self.tasks.last()
            changed = list(self.tasks.changed()) if status == "stale" else []
        except (OSError, ValueError):
            status, ran, changed = "none", None, []
        if ran is not None:
            ran = {k: ran[k] for k in ("action", "result", "at", "why") if k in ran}
        self.send({"event": "tasks", "tasks": status, "changed": changed, "ran": ran})

    def handle(self, request) -> None:
        rid = request.get("id") if isinstance(request, dict) else None
        rid = rid if isinstance(rid, str) and _ID.match(rid) else None
        if rid is None or set(request) != {"id", "vm", "action"}:
            return self.send({"id": rid, "outcome": "refused", "why": "bad-request"})
        if request["vm"] != self.vm_name:
            return self.send({"id": rid, "outcome": "refused", "why": "not-this-vm"})
        action = request["action"]
        if not isinstance(action, str) or action not in ACTIONS:
            return self.send({"id": rid, "outcome": "refused", "why": "not-an-action"})
        if action == "state":
            self.send({"id": rid, "outcome": "done", "state": self._state()})
            return self.tell_tasks()
        with self._lock:
            if self._busy:
                return self.send({"id": rid, "outcome": "refused", "why": "busy"})
            self._busy = action
        self.send({"id": rid, "outcome": "started"})
        worker = threading.Thread(target=self._act, args=(rid, action), daemon=True)
        self.threads.append(worker)
        worker.start()

    def _state(self) -> str:
        if self._by_tasks():
            done, _, state = self.tasks.act("state", TIMEOUTS["state"])
            return state if done and state in STATES else "other"
        try:
            code, out = self.runner(argv("state", self.script), TIMEOUTS["state"])
        except (OSError, subprocess.SubprocessError):
            return "other"
        return parse_state(out) if code == 0 else "other"

    def _act(self, rid: str, action: str) -> None:
        try:
            if self._by_tasks():
                done, why, _ = self.tasks.act(action, TIMEOUTS[action])
                code, failed = (0, None) if done else (1, why if why in WHY else "task-failed")
            else:
                try:
                    code, out = self.runner(argv(action, self.script), TIMEOUTS[action])
                except (OSError, subprocess.SubprocessError):
                    code, out = 1, ""
                failed = "script-failed"
            if code != 0:
                reply = {"id": rid, "outcome": "failed", "why": failed}
            elif action == "rebuild":
                found = self.rebuilt()
                reply = {"id": rid, "outcome": "done"} if found == "done" else {"id": rid, "outcome": "failed", "why": found}
            else:
                reply = {"id": rid, "outcome": "done"}
            reply["state"] = self._state()
            self.send(reply)
            self.tell_tasks()
        finally:
            with self._lock:
                self._busy = None


def wait_rebuilt(door_health: Callable[[], str], netcheck: Callable[[], bool], wait_s: float = REBUILT_WAIT_S,
                 every: float = 20, clock=time.monotonic, sleep=time.sleep) -> str:
    """After a rebuild: wait for the new VM's agent to answer the door, then run its network check."""
    end = clock() + wait_s
    while door_health() != "answers":
        if clock() > end:
            return "agent-silent"
        sleep(every)
    return "done" if netcheck() else "wall-failed"


def page_container(project: str, run=subprocess.run) -> str | None:
    """The page's server's container in this compose project, by its labels; none when that
    container is in development mode (it trusts any local peer: the review, M1)."""
    done = run(["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
                "--filter", "label=com.docker.compose.service=page", "--format", "{{.ID}}"],
               capture_output=True, text=True, timeout=30)
    found = done.stdout.split()
    if done.returncode != 0 or len(found) != 1:
        return None
    seen = run(["docker", "inspect", "--type", "container", found[0]], capture_output=True, text=True, timeout=30)
    if seen.returncode != 0 or dev_mode(seen.stdout):
        return None
    return found[0]


def dev_mode(inspected: str) -> bool:
    """Whether a page container (`docker inspect`'s output) is, or may be, in development mode:
    PDA_PAGE_DEV set, `--dev` on its command, or a published port (the dev override's; the page
    itself publishes none). Anything unreadable counts as development mode."""
    try:
        (found,) = json.loads(inspected)
        config, host = found["Config"], found.get("HostConfig") or {}
        env = [str(each) for each in config.get("Env") or []]
        command = [str(each) for each in (config.get("Cmd") or []) + (config.get("Entrypoint") or [])]
    except (ValueError, TypeError, KeyError, AttributeError):
        return True
    if any(each.startswith("PDA_PAGE_DEV=") and each != "PDA_PAGE_DEV=" for each in env) or "--dev" in command:
        return True
    published = ((found.get("NetworkSettings") or {}).get("Ports") or {}).values()
    return bool(host.get("PortBindings")) or any(published)


LINK_LINE_MAX = 4096       # a longer line from the page's link is dropped, read in pieces of this size


def read_lines(stream, limit: int = LINK_LINE_MAX):
    """The stream's lines of at most `limit` characters (the line end counted); a longer one is read
    in pieces of `limit` and dropped, so no line is ever held whole (round 1 review, infrastructure L5)."""
    while True:
        line = stream.readline(limit + 1)
        if not line:
            return
        if len(line) > limit:
            while line and not line.endswith("\n"):
                line = stream.readline(limit + 1)
            continue
        yield line


def link_once(project: str, controller: Controller, popen=subprocess.Popen, find=page_container) -> str:
    """One link to the page's server, for as long as it lasts; why it ended. The one controller
    outlives its links: an action running when a link ends reports on the next."""
    container = find(project)
    if container is None:
        return "no page container"
    proc = popen(["docker", "exec", "-i", container, "python", "-m", "web", "vm-link"],
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    lock = threading.Lock()

    def send(message: dict) -> None:
        with lock:
            try:
                proc.stdin.write(json.dumps(message) + "\n")
                proc.stdin.flush()
            except (OSError, ValueError):
                pass

    controller.send = send
    controller.hello()
    for line in read_lines(proc.stdout):
        try:
            controller.handle(json.loads(line))
        except ValueError:
            controller.handle(None)
    proc.wait()
    return "the link ended"


def link_forever(project: str, controller: Controller, *, stop: threading.Event, wait_s: float = 15) -> None:
    while not stop.is_set():
        try:
            why = link_once(project, controller)
        except (OSError, subprocess.SubprocessError) as exc:
            why = type(exc).__name__
        sys.stderr.write(f"controller: {why}; again in {int(wait_s)} s\n")
        stop.wait(wait_s)
