"""The host side of the action agent's gate (stage K, DR-67): approved actions from the gateway to the door.

The gateway runs in a container on internal networks alone and opens no route out of it (T6); the
action agent's door listens on this machine's 127.0.0.1 alone. So this process, in the host side
(`python -m action_agent host`), reaches into the gateway's container the way the controller reaches
the page (DR-55): `docker exec -i <the gateway's container> python -m gateway act-link`. Each line
that process writes is one approved action the gateway handed out once ({"card", "action", "hash",
"approval"}: the approval is the page's signature of the user's Do it once, DR-68, which nothing on
this side can make); this side passes it to the door (POST /v1/door/act, with the door's token), which
checks it and hands it to the VM's agent with the agent's key; the door's answer goes back to the gateway as one line,
under the card and hash the GATEWAY sent (never ones from the door's answer), and the gateway words
the report itself (gateway/actions.py).

Nothing here decides anything: it carries an action and its report, and refuses a line that is not
of the gateway's shape. The gateway's container is found by its compose labels (project, service
`gateway`); there must be exactly one. A line longer than LINE_MAX ends the link (it is read with a
bounded read, never whole); a link that ends (the act-link process gave up and exited, or the
container went) is opened again after a wait that doubles from WAIT_FIRST_S to WAIT_MOST_S while
links keep ending at once, and starts again from WAIT_FIRST_S after one that lasted. Before each link
the page's approval key is fetched and pinned the first time (action_agent/approval.py).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

LINE_MAX = 16384
DOOR_S = 120
WAIT_FIRST_S = 2       # the first wait before a link is opened again
WAIT_MOST_S = 120      # the longest
LASTED_S = 60          # a link that lasted this long resets the wait
_CARD = re.compile(r"^c-[A-Za-z0-9_-]{16,40}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_SIGNATURE = re.compile(r"^[0-9a-f]{128}$")


def local_opener() -> urllib.request.OpenerDirector:
    """An opener for this machine's own loopback services that never asks a proxy: urllib follows
    HTTP_PROXY and the Windows proxy settings even for 127.0.0.1, and a proxy would see the door's
    token and the approved values, and could forge the door's answer (round 1 review, infrastructure M1)."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))
REPORT_KEYS = ("outcome", "why", "status", "sent")


def gateway_container(project: str, run=subprocess.run) -> str | None:
    """The gateway's container in this compose project, by its labels; None unless exactly one."""
    done = run(["docker", "ps", "--filter", f"label=com.docker.compose.project={project}",
                "--filter", "label=com.docker.compose.service=gateway", "--format", "{{.ID}}"],
               capture_output=True, text=True, timeout=30)
    found = done.stdout.split()
    return found[0] if done.returncode == 0 and len(found) == 1 else None


def handed(line: str) -> dict | None:
    """One line from the act link: an approved action of the gateway's shape, or None."""
    if len(line) > LINE_MAX:
        return None
    try:
        item = json.loads(line)
    except ValueError:
        return None
    if not isinstance(item, dict) or set(item) != {"card", "action", "hash", "approval"}:
        return None
    if not (isinstance(item["card"], str) and _CARD.fullmatch(item["card"]) and isinstance(item["hash"], str)
            and _HASH.fullmatch(item["hash"]) and isinstance(item["action"], dict)
            and item["action"].get("card") == item["card"]):
        return None
    if item["approval"] is not None and not (isinstance(item["approval"], str) and _SIGNATURE.fullmatch(item["approval"])):
        return None
    return item


def door_caller(port: int, token: Callable[[], str]) -> Callable[[dict], dict]:
    """POST /v1/door/act on this machine's door; its answer, or the outcome when it gave none."""

    def call(body: dict) -> dict:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/door/act", data=json.dumps(body).encode(),
                                         method="POST", headers={"Authorization": f"Bearer {token()}",
                                                                 "Content-Type": "application/json"})
        try:
            with local_opener().open(request, timeout=DOOR_S) as response:
                found = json.loads(response.read(LINE_MAX + 1))
        except urllib.error.HTTPError:
            return {"outcome": "failed", "why": "no-door"}
        except urllib.error.URLError as exc:
            # Refused: nothing reached the door. Anything else (a timeout): it may have run.
            refused = isinstance(getattr(exc, "reason", None), ConnectionRefusedError)
            return {"outcome": "failed" if refused else "unknown", "why": "no-door"}
        except (OSError, ValueError):
            return {"outcome": "unknown", "why": "no-door"}
        return found if isinstance(found, dict) else {"outcome": "unknown", "why": "bad-report"}

    return call


def carry(item: dict, door: Callable[[dict], dict]) -> dict:
    """One approved action through the door: the report line for the gateway."""
    found = door({"action": item["action"], "hash": item["hash"], "approval": item["approval"]})
    report = {"card": item["card"], "hash": item["hash"]}
    report.update({k: found[k] for k in REPORT_KEYS if k in found})
    return report


def link_once(project: str, door: Callable[[dict], dict], popen=subprocess.Popen, find=gateway_container) -> str:
    """One act link to the gateway, for as long as it lasts; why it ended."""
    container = find(project)
    if container is None:
        return "no gateway container"
    proc = popen(["docker", "exec", "-i", container, "python", "-m", "gateway", "act-link"],
                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1, encoding="utf-8")
    why = "the act link ended"
    while True:
        line = proc.stdout.readline(LINE_MAX + 1)       # bounded: a longer line is never read whole
        if not line:
            break
        if len(line) > LINE_MAX:
            why = "the act link sent a line longer than a line may be: ended"
            break
        item = handed(line)
        if item is None:
            continue
        report = carry(item, door)
        try:
            proc.stdin.write(json.dumps(report) + "\n")
            proc.stdin.flush()
        except (OSError, ValueError):
            break
    for stream in (proc.stdin, proc.stdout):
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    if why != "the act link ended":
        proc.kill()
    proc.wait()
    return why


def link_forever(project: str, door: Callable[[dict], dict], *, stop: threading.Event, link=None,
                 before: Callable[[], str | None] | None = None, clock=time.monotonic) -> None:
    """Act links one after another while the host side runs, with a growing wait between links that
    end at once (the module's docstring); `before` (the approval key's refresh) runs before each link,
    and its line is written when it changes."""
    link = link or link_once
    wait, said = WAIT_FIRST_S, None
    while not stop.is_set():
        if before is not None:
            try:
                line = before()
            except (OSError, subprocess.SubprocessError) as exc:
                line = f"page approval key: not fetched ({type(exc).__name__})"
            if line and line != said:
                sys.stderr.write(line + "\n")
                said = line
        began = clock()
        try:
            why = link(project, door)
        except (OSError, subprocess.SubprocessError) as exc:
            why = type(exc).__name__
        if clock() - began >= LASTED_S:
            wait = WAIT_FIRST_S
        sys.stderr.write(f"act link: {why}; again in {wait:g} s\n")
        stop.wait(wait)
        wait = min(wait * 2, WAIT_MOST_S)
