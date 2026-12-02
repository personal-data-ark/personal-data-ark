"""`connect --off`: an option taken down, and what it replaced started again (docs/designs/install.md, sections 4.4
and 5.3; Part 6.1, DR-221, DR-227).

`connect --off funnel` takes the demo's connector off the internet, in this order:

1. the made-up life and the tie, as every writing command asks them (`ark-demo` must be this install's, by its record,
   its compose files and its volumes; an `ark-demo` it cannot tie is never touched);
2. the node first, by what Docker shows (`docker ps --all` by compose's labels, whatever the files or the draft
   say): the off recorded in the draft as asked (`funnel_off_asked`, so `check --containers` names the node until
   it is gone), then each node container stopped (`docker stop`: the address is off the internet from that moment)
   and removed (`docker rm`), and Docker asked again: a node still listed is `connect.sidecar-left`, not done
   (exit 1), and the draft's answers still say Funnel is on (DR-227);
3. only then the files: `connect.funnel` answered no, and Funnel's own answers (`tunnel.tailnet`,
   `tunnel.connector_hostname`, `connect.clients`) dropped from the draft, then `apply`: no public address is left
   in `settings.yaml` or `deploy/.env` (the tailnet's name, the user's own, goes with it);
4. while the running line holds the Funnel override: the running line taken down with its own files (`down
   --remove-orphans`, never a volume: the `connector` network's fixed addresses differ between the two connector
   overrides; a `down` that fails or leaves anything stops it there, DR-228), then the line without Funnel brought
   up (the connector on 127.0.0.1:7405 again with the mock AI, else on the demo's internal networks alone), the
   gateway's health held to demo as `start` holds it, and the node's absence checked again.

Anything that stops it after something has changed is not done (exit 1), never a refusal (DR-230): a rerun picks
up where it stopped.

It keeps the key's file and the node's identity (the `connector-tailscale` volume), so turning Funnel on again needs
no new key; `remove --everything` (Part 9.3) removes both. The node, its tag and its policy in the tailnet, and the
connector in an AI's settings, are the user's, named and never touched. It never runs a Tailscale command.

`connect.local: stdio` (Part 7.1, DR-234 to DR-236) is Claude Code on this computer through the gateway's local entry
(SP-1): nothing is started for it, and the engine never changes a client's settings. It gives the user one line for
their own terminal, `claude mcp add --transport stdio --scope local ark -- docker compose -p ark-demo -f
<clone>/deploy/compose.yaml exec -T gateway python -m gateway stdio --caller desktop --demo-only` (`client`), only
for this install's `ark-demo` (the tie) beside a gateway whose health says demo: `answer connect.local=stdio --ack ...`
gives it when the demo runs (`local_ready`), and `start` gives it after the health it holds to demo. It is given only
for a clone whose absolute path is within one safe set of characters (`connect.local-path` otherwise, DR-250); on
Windows the line is PowerShell's, `--` quoted, with a Git Bash form beside it (DR-251, DR-252). The entry itself
refuses a gateway that is not on the made-up life (`--demo-only`, and the gateway's local listener refuses its calls
unless it serves demo: DR-253), runs as the caller `desktop` with its levels, and is handed no token: the token stays
on the gateway container's tmpfs. `connect --off local` sets the answer back to
`none` and drops its explanation's nonce; what the user added to their client is theirs to remove, and the engine
names the line (`claude mcp remove --scope local ark`), as `answer connect.local=none` does after `stdio` (DR-253). It
touches no Docker: nothing runs for the option.

Beside the line, the Claude desktop app's route (DR-320): `claude` is looked for on the PATH first (Claude Code inside
the desktop app puts none there; `connect.local-no-claude` without it), and Claude Desktop's `mcpServers` entry is
given with the line's own arguments, `docker` by its full path where this computer shows one (`docker_path`), and the
words for where it goes in the app's Local MCP servers settings; its undo is named beside Claude Code's. The engine
never writes the app's file.
"""

from __future__ import annotations

import json
import os
import re
import shlex
from pathlib import Path, PurePosixPath, PureWindowsPath

from pda.install import engine, manifest, record, start

OPTIONS = ("local", "funnel")
# Claude Code's server entry (DR-234): its name, the local scope (kept in the user's own Claude Code file for this
# folder, nothing written into the clone), the caller it runs as, and the entry's command inside the container.
CLIENT_NAME = "ark"
CLIENT_SCOPE = "local"
CALLER = "desktop"
ENTRY = ("exec", "-T", "gateway", "python", "-m", "gateway", "stdio", "--caller", CALLER, "--demo-only")
# The one set of characters a clone's absolute path may hold for the line to be given (DR-250): ASCII letters, digits,
# space and `_ . - : \ /`. Anything else (`$`, a backtick, a quote of any kind, a percent sign, `;`, `&`, `|`,
# brackets, a newline, any non-ASCII letter) is refused, never quoted: a terminal could read it as more than a path.
_SAFE_PATH = re.compile(r"[A-Za-z0-9 _.:\\/-]+")
_PLAIN = re.compile(r"[A-Za-z0-9_.:\\/-]+")
_PS_QUOTES = "'‘’‚‛"        # PowerShell's single quotes: each doubled inside a quoted argument
SHELL, GIT_BASH = "PowerShell", "Git Bash"
# Docker Desktop's own copy of the docker command on Windows: an app started before Docker was installed, or a terminal
# opened before, has no `docker` on its PATH, and Claude Desktop runs the entry's command with its own (DR-320).
DESKTOP_DOCKER = r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"
DESKTOP_DOCKER_USER = r"%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe"    # a per-user install
# Where Claude Desktop keeps its servers, named as its settings show it (the file's place differs between installs).
DESKTOP_PLACE = "Settings, then Desktop app, then Local MCP servers, then Edit config"


def powershell(arg: str) -> str:
    """One argument as PowerShell reads it (DR-250): as itself when plain, else in single quotes, which PowerShell reads
    literally (no `$`, backtick or subexpression inside), each of its single-quote characters doubled. `--` is quoted
    too: both PowerShells drop a bare `--` before a .ps1's arguments, and npm's `claude` is `claude.ps1` (DR-251)."""
    if arg != "--" and _PLAIN.fullmatch(arg):
        return arg
    return "'" + "".join(c * 2 if c in _PS_QUOTES else c for c in arg) + "'"


def path_safe(root) -> bool:
    """Whether a clone's absolute path is within the one safe set the line is given for (DR-250)."""
    return bool(_SAFE_PATH.fullmatch(str(root)))


def argv(root, windows: bool) -> list[str]:
    """`claude mcp add`'s arguments for this clone, unquoted (SP-1's, DR-234)."""
    folder = (PureWindowsPath if windows else PurePosixPath)(str(root))
    return ["claude", "mcp", "add", "--transport", "stdio", "--scope", CLIENT_SCOPE, CLIENT_NAME, "--", "docker",
            "compose", "-p", record.PROJECT, "-f", str(folder / "deploy" / "compose.yaml"), *ENTRY]


def client(root, windows: bool | None = None, *, done: str = "nothing was kept") -> dict:
    """The client's setup for the local entry, for this clone (SP-1's line, DR-234): the command and its arguments,
    the `claude mcp add` line for the user's own terminal in this clone's folder, and its undo. No token, no
    environment variable, no address: the entry reaches the gateway from inside its container alone.

    The line is given only for a clone whose absolute path is within the safe set: `connect.local-path` (exit 2, no
    line, `done` saying what was left as it was) otherwise (DR-250). On Windows it is PowerShell's, Windows' own
    terminal (`shell`), and a second form for Git Bash is given beside it, with forward slashes and sh's quoting
    (`git_bash`); on Linux it is sh's (DR-252)."""
    here = windows is None
    if here:                            # this computer's own clone: its absolute path, as the tie resolves it
        windows, root = os.name == "nt", Path(root).resolve()
    if not path_safe(root):
        raise engine.Refusal("connect.local-path", done=done)
    folder = (PureWindowsPath if windows else PurePosixPath)(str(root))
    add = argv(root, windows)
    if windows:
        line = " ".join(powershell(a) for a in add)
        posix = [*add[:14], folder.as_posix() + "/deploy/compose.yaml", *add[15:]]
        git_bash = " ".join(shlex.quote(a) for a in posix)
    else:
        line, git_bash = " ".join(shlex.quote(a) for a in add), None
    docker = docker_path(windows) if here else "docker"
    return {"name": CLIENT_NAME, "scope": CLIENT_SCOPE, "caller": CALLER, "folder": str(folder),
            "command": "docker", "args": add[10:], "shell": SHELL if windows else "sh", "add": line,
            "git_bash": git_bash, "claude": (start.which("claude") is not None) if here else None,
            "desktop": {"mcpServers": {CLIENT_NAME: {"command": docker, "args": add[10:]}}}, **removal(folder)}


def docker_path(windows: bool) -> str:
    """The docker command for Claude Desktop's entry (DR-320): its full path where this computer shows one (on the PATH,
    or Docker Desktop's own copy on Windows), else `docker`. Claude Desktop starts the command itself, with the PATH it
    was started with, so a full path keeps working when Docker came after the app."""
    found = start.which("docker")
    if found:
        return str(Path(found).resolve())
    if windows:
        for each in (DESKTOP_DOCKER, DESKTOP_DOCKER_USER):
            path = os.path.expandvars(each)
            if "%" not in path and Path(path).is_file():
                return path
    return "docker"


def removal(folder) -> dict:
    """The user's undo for the client's setup: the line that removes the server, run in this clone's folder."""
    return {"folder": str(folder), "remove": f"claude mcp remove --scope {CLIENT_SCOPE} {CLIENT_NAME}",
            "list": "claude mcp list", "desktop_remove": f"in Claude Desktop, {DESKTOP_PLACE}: delete the "
                                                         f"{CLIENT_NAME} entry (or its trash icon on that page), "
                                                         f"then restart the app", "by": "user"}


def local_ready(clone: engine.Clone, current: engine.SettingsFile, answers: dict) -> dict | None:
    """Before `connect.local: stdio` is kept (DR-235): `ark-demo` must be this install's (the tie; an `ark-demo` it cannot tie,
    `ark-test` or Docker that cannot be asked is refused, and nothing is kept), and, while it runs, its gateway's health
    must say demo (`demo.health` otherwise, nothing kept). The client's setup when it runs, None when the demo is not
    running yet: `start` gives it then."""
    client(clone.root)                  # before Docker is asked: a path no line can carry is refused (DR-250)
    seen, _ = start.tied(clone)
    if seen is None or not seen.running:
        return None
    files = start.listed_files(seen)
    mode = start.health(clone, start.Line(files, []), start.compose_env(current.loaded, engine.values(answers,
                                                                                                     _facts())))
    if mode != "demo":
        raise engine.Refusal("demo.health", project=record.PROJECT, mode=mode,
                             done="nothing was kept: the local entry is given beside the made-up life alone")
    return client(clone.root)


def said_local(found: list, setup: dict | None) -> None:
    """The findings for the client's setup: the user's line, or that `start` gives it."""
    if setup is None:
        found.append(("connect.local-after-start", {}))
        return
    if setup["claude"] is False:
        # Claude Code inside the Claude desktop app puts no `claude` on the PATH: both routes are given (DR-320)
        found.append(("connect.local-no-claude", {}))
    other = f"; in {GIT_BASH}, this form instead: {setup['git_bash']}" if setup["git_bash"] else ""
    found.append(("connect.local-line", {"folder": setup["folder"], "shell": setup["shell"], "other": other,
                                         "run": setup["add"]}))
    found.append(("connect.local-desktop", {"place": DESKTOP_PLACE, "name": CLIENT_NAME,
                                            "entry": json.dumps(setup["desktop"], indent=None)}))


def said_removal(found: list, folder) -> None:
    """The user's removal of the server from their client, named, never run (DR-236, DR-253): Claude Code's line, and
    Claude Desktop's entry (DR-320)."""
    undo = removal(folder)
    found.append(("connect.local-remove", {"folder": str(folder), "run": undo["remove"],
                                           "desktop": undo["desktop_remove"]}))


def _facts() -> manifest.Facts:
    from pda.install import check
    return check.facts_cached()


def run(args, clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, r) -> None:
    what = getattr(args, "off", None)
    if what not in OPTIONS:
        raise engine.Refusal("refused.bad-argument", command="connect",
                             why="connect takes --off local or --off funnel; an option is set up by answer, apply and "
                                 "start")
    if what == "local":
        _off_local(clone, draft, r)
        return
    seen, _ = start.tied(clone)
    running = start.listed_files(seen)
    on_line = start.has_funnel(running)
    answered = draft.answers.get("connect.funnel") is True
    env = start.compose_env(current.loaded, engine.values(draft.answers, _facts()))
    there = start.nodes(clone, env)                 # what Docker shows, whatever the files or the draft say
    r.data = {"stopped": [], "started": [], "cleared": [], "line": None, "addresses": {}, "services": []}
    if not (on_line or answered or there or draft.funnel_off_asked):
        r.add("connect.off-already")
        return
    # 2. the node first: off the internet from this moment; the answers say Funnel on until it is gone
    if there:
        if not draft.funnel_off_asked:
            draft.funnel_off_asked = True
            engine.write_draft(clone, draft)
        _remove(clone, there, env)
        r.data["stopped"] = [start.SIDECAR]
    try:
        _rest(clone, draft, current, running, on_line, r)
    except engine.Refusal as exc:
        exc.exit = 1                    # something has changed: not done, never a refusal (DR-230)
        raise
    except record.Unknown as exc:
        raise engine.Refusal("install.unknown", exit=1, project=record.PROJECT, why=str(exc)) from None


def _off_local(clone: engine.Clone, draft: engine.Draft, r) -> None:
    """`connect --off local` (DR-236): nothing runs for the option, so nothing is stopped and Docker is not asked; the
    answer goes back to `none` and its explanation's nonce is dropped (on again, it is explained again: DR-232). The
    server the user added to their client is theirs: the engine names the line that removes it, never runs it."""
    was = draft.answers.get("connect.local")
    changed = was not in (None, "none") or "connect.local" in draft.explained
    if changed:
        draft.answers["connect.local"] = "none"
        draft.explained.pop("connect.local", None)
        engine.write_draft(clone, draft)
    setup = removal(Path(clone.root).resolve())     # the undo alone: no line is given here, whatever the path holds
    r.data = {"stopped": [], "started": [], "cleared": ["connect.local"] if changed else [], "client": setup}
    r.add("connect.local-off", done="connect.local is none in the draft now" if changed
          else "connect.local was not on: nothing was written")
    said_removal(r.found, setup["folder"])


def _remove(clone: engine.Clone, there: list[dict], env: dict) -> None:
    """Each node container stopped, then removed, by its name in `ark-demo` (the tie holds), and Docker asked again:
    `connect.sidecar-left`, not done, while any is still listed (DR-227)."""
    names = [n["name"] for n in there if n["name"]]
    for verb in ("stop", "rm"):
        try:
            done = record.docker(verb, *names, cwd=clone.root, env=env, check=False, timeout=180)
        except record.Unknown as exc:
            raise engine.Refusal("connect.sidecar-left", exit=1, state=f"its {verb} did not answer: {exc}") from None
        if done.returncode != 0:
            said = (done.stderr or "").strip().splitlines()
            raise engine.Refusal("connect.sidecar-left", exit=1,
                                 state=f"its {verb} failed: {said[-1][:200] if said else done.returncode}")
    try:
        left = start.nodes(clone, env)
    except record.Unknown as exc:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"Docker could not be asked again: {exc}") from None
    if left:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"{left[0]['state']}, after its stop and removal")


def _rest(clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, running: list[str], on_line: bool,
          r) -> None:
    """Steps 3 and 4: the files, then the line without Funnel; the node is gone."""
    cleared = [q.id for q in manifest.QUESTIONS if q.ask_if == "funnel_chosen" and q.id in draft.answers]
    draft.answers = {k: v for k, v in draft.answers.items() if k not in cleared}
    draft.answers["connect.funnel"] = False
    draft.funnel_off_asked = False
    draft.explained.pop("connect.funnel", None)     # on again, its explanation is handed out again (DR-232)
    engine.write_draft(clone, draft)
    done = engine.apply(clone, draft, _facts())
    r.found += done.pop("findings")
    chosen = engine.values(draft.answers, _facts())
    loaded = engine.settings_file(clone, draft).loaded or current.loaded
    new = start.line(chosen, loaded)
    r.data.update(cleared=cleared, line=new.shown())
    stopped = bool(r.data["stopped"])
    if not on_line:
        r.add("connect.funnel-off", done=("its node was stopped and removed; " if stopped else "")
              + "the demo was not running with it, so nothing else was stopped; its files no longer name it, and "
                "the next start brings the connector up without it")
        r.add("connect.user-side")
        return
    env = start.compose_env(loaded, chosen)
    start.switch_down(clone, running, new.files, env, r.found)
    rec = record.read(clone.root) or record.new(clone.root)
    before = start.tied(clone)[0]
    up = start.bring_up(clone, rec, new, env, new.services, before)
    start.demo_or_down(clone, new, env)
    start.succeeded(up, "docker compose up")
    left = start.nodes(clone, env)
    if left:
        raise engine.Refusal("connect.sidecar-left", exit=1, state=f"{left[0]['state']}, after the line came up")
    r.data["started"] = list(new.services)
    r.data["addresses"] = new.addresses()
    r.data["services"] = start.states(clone, new, env)
    r.add("connect.funnel-off", done=("its node was stopped and removed, and the connector " if stopped
                                      else "the line with Funnel was taken down, and the connector ")
          + ("answers on 127.0.0.1 again, for the mock AI" if new.publishes.get("connector")
             else "is back on the demo's internal networks alone"))
    for name, address in new.addresses().items():
        if address:
            r.add("start.address", what=start.PUBLISHED[name], address=address)
    r.add("connect.user-side")
