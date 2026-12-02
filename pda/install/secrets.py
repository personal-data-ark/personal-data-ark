"""The one secret: the Funnel node's Tailscale auth key, typed by the user (docs/designs/install.md, section 6;
Part 6.1, DR-218, DR-219).

A demo needs no password of the user's; the one secret the installer can ask for is the Funnel sidecar's auth key,
and only with `connect.funnel`. It goes in by one way alone: the user types it into the Ark's own prompt, in a
terminal window of the user's own, which reads it with `getpass` (no echo), strips one trailing line end, checks
its shape, writes it through `pda.secret_files.write` (locked from the start, in a locked folder, `.new` then
replaced: DR-81) and runs `secure-secrets` over this clone's secrets folder, `settings.yaml` and `deploy/.env`.

**The engine never takes the key from an agent.** In agent mode (and with `--json`) `secrets` never prompts and
never reads stdin (INS-6): it says each secret's name, its state (`set` or `missing`), whether it is locked, its
shape verdict (it begins `tskey-`, yes or no) and, on Linux's Docker Engine, whether the node's group can read it,
and gives the command the user runs in a window of their own (a `user_steps` entry). There is no argument, no
environment variable, no file and no pipe through which a key can be handed to the engine; a key given as an
answer is refused whole and never repeated (section 5.6). Run by a person outside a terminal, `secrets` refuses
(`secrets.no-terminal`) rather than read a pipe. On Windows, `--open-window` opens a console of its own running the
prompt: its standard handles are that console's, never the agent's pipes, so the agent never sees what is typed
or said there.

Nothing here prints, logs or returns the key, its length, a part of it or a digest of it (INS-5): the shape
verdict reads the file's first six bytes, compares them with `tskey-` and drops them. secure-secrets's lines are
said with this clone's folder shown as `<clone>`.

The user's own values that are not secret (`tunnel.tailnet`, section 6.3) may be typed into the same prompt
instead of the chat: checked as an answer is, kept in the owner-only `secrets/install-personal.yaml` (the draft
says `given`: DR-290) and written to the settings by the engine's own `apply`, shown back to an agent as `given`.

On Linux's Docker Engine the node reads its key as the group 10001 (DR-90). When this account cannot give the
file that group, the file stays 0600 and the engine says the one-time group step as the user's (`secrets.group`),
naming it and never running it: the only elevated step anywhere near the demo (DR-219).
"""

from __future__ import annotations

import getpass as _getpass
import os
import re
import subprocess
import sys
from pathlib import Path

from pda import secret_files
from pda.install import engine, manifest, record

NAME = "connector_ts_authkey"
# The installer's secrets: each name, what it is for, and the settings key that names its file.
FOR = {NAME: "the demo's Funnel node"}
KEY_SETTING = {NAME: "tunnel.connector_authkey_file"}
KNOWN = tuple(FOR)
# A Tailscale auth key's shape: `tskey-` and letters, digits, `-` and `_` alone (ASCII), within a sane length.
SHAPE = re.compile(r"tskey-[A-Za-z0-9_-]{8,250}")
PREFIX = b"tskey-"
SHAPE_WORDS = ("what was typed is not a Tailscale auth key's shape: it begins tskey- and holds letters, digits, - "
               "and _ alone")
ASK = {NAME: ("The Funnel node's Tailscale auth key: in the admin console, Settings, Keys, Generate auth key, "
              "reusable off, ephemeral off, tagged with the node's tag (deploy/README.md, Going live: steps 1 and 2). "
              "It is not shown as you type, and is written locked to secrets/connector_ts_authkey.")}
ASK_PERSONAL = {"tunnel.tailnet": "Your tailnet's DNS name, as the admin console's DNS page shows it (like "
                                  "example-tailnet.ts.net); it is yours, not a secret. Press Enter to give it in the "
                                  "chat instead: ",
                "tunnel.connector_hostname": "The connector's machine name in your tailnet (its whole name goes into "
                                             "the public certificate logs); it is yours, not a secret. Press Enter "
                                             "to keep the demo's demo-mcp, or to give it in the chat instead: "}


def _ask(prompt: str) -> str:
    """A line typed by the user, its prompt on stderr: stdout holds the envelope alone with --json, even while the
    wizard's Funnel step asks here (install-8 review, L3). EOFError at the end of the input, as `input`."""
    sys.stderr.write(prompt)
    sys.stderr.flush()
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line.rstrip("\r\n")


# The tests replace these: no key is ever typed by a test, no window opened, no terminal asked. getpass writes its
# prompt to the terminal itself (the console on Windows, /dev/tty or stderr elsewhere), never to stdout.
getpass = _getpass.getpass
ask = _ask


def windows() -> bool:
    return os.name == "nt"


def interactive() -> bool:
    """A terminal of the user's own: stdin a console indeed (`check.console`: on Windows, NUL is none) and stderr a
    terminal, where the prompts go (install-8 review, L2, L3)."""
    from pda.install import check

    try:
        return bool(check.console(sys.stdin) and sys.stderr is not None and sys.stderr.isatty())
    except (AttributeError, ValueError):
        return False


def _python() -> str:
    return ".venv\\Scripts\\python" if windows() else ".venv/bin/python"


def command(replace: str | None = None) -> str:
    """What the user runs in a terminal window of their own, in the clone."""
    return f"{_python()} -m ark.install secrets" + (f" --replace {replace}" if replace else "")


def needed(draft: engine.Draft) -> list[str]:
    """The secrets the draft's answers need: an asked question with secrets whose answer is yes."""
    chosen = engine.values(draft.answers, manifest.Facts())
    return [name for q in manifest.QUESTIONS if q.secrets and chosen.get(q.id) is True for name in q.secrets]


def path_of(clone: engine.Clone, current: engine.SettingsFile, name: str) -> Path:
    """The secret's file: `secrets/<name>` in this clone. A settings file naming another (a hand edit) is refused:
    the installer writes the key into the secrets folder alone, which secure-secrets locks."""
    wanted = clone.secrets / name
    named = (current.loaded.get(KEY_SETTING[name]) if current.loaded else None) or f"secrets/{name}"
    try:
        same = (clone.root / str(named).removeprefix("./")).resolve() == wanted.resolve()
    except (OSError, ValueError):
        same = False
    if not same:
        raise engine.Refusal("secrets.elsewhere", name=name)
    return wanted


def state(path: Path) -> dict:
    """What may be said of a secret (section 6.3): its name, `set` or `missing`, whether it is locked, its shape
    verdict and whether the node's group can read it (None where not known). Never its value, length or a part."""
    out = {"name": path.name, "for": FOR.get(path.name, ""), "state": "missing", "locked": None, "shape": None,
           "readable": None}
    if not (path.exists() or path.is_symlink()):
        half = path.with_name(path.name + ".new")
        if half.exists() or half.is_symlink():
            out["state"] = "partial"        # a write that never finished: its own state, its contents never read
        return out
    out["state"] = "set"
    try:
        if secret_files._is_link(path) or not path.is_file():
            out["locked"] = False
            return out
        found = secret_files.problems(path) + secret_files.problems(path.parent)
        loose = secret_files._loose(path, shared=secret_files.for_a_container(path.name))
        out["locked"] = not found and loose is None
        with open(path, "rb") as f:
            out["shape"] = f.read(len(PREFIX)) == PREFIX        # six bytes, compared and dropped
        out["readable"] = secret_files.unreadable(path) is None
    except OSError:
        out["locked"] = False
    return out


def findings_for(st: dict) -> list:
    """The findings a secret's state gives: set and well, or each thing that waits, with its fix."""
    name = st["name"]
    if st["state"] == "missing":
        return [("secrets.missing", {"name": name, "run": command()})]
    if st["state"] == "partial":
        return [("secrets.partial", {"name": name, "run": command()})]
    out = []
    if st["locked"] is False:
        out.append(("secrets.unlocked", {"name": name}))
    if st["shape"] is False:
        out.append(("secrets.shape", {"name": name, "run": command(name)}))
    if st["readable"] is False:
        out.append(("secrets.group", {"name": name}))
    return out or [("secrets.set", {"name": name})]


def secure(clone: engine.Clone) -> list:
    """secure-secrets, in process, over this clone's secrets folder, settings.yaml and deploy/.env (section 5.4):
    its lines as findings, this clone's folder shown as `<clone>`."""
    lines, _ = secret_files.secure(clone.secrets, also=(clone.settings, clone.env))
    root = str(clone.root)
    return [("secrets.secured", {"said": line.replace(root, "<clone>")}) for line in lines]


def personal(draft: engine.Draft) -> list[dict]:
    """The user's own values asked with the answers so far (section 6.3): `given` or `missing`, never the value."""
    chosen = engine.values(draft.answers, manifest.Facts())
    return [{"id": q.id, "state": "given" if draft.answers.get(q.id) is not None else "missing"}
            for q in manifest.QUESTIONS if q.personal and q.id in chosen]


def _node_runs(clone: engine.Clone) -> tuple[bool, str]:
    """Whether Docker shows the Funnel node running in `ark-demo` (start.running_nodes: compose's labels, a read), and
    when it does, why `ark-demo` is not this install's ("" when it is). The tie is asked first, so another install's
    `ark-demo` is said as another's, never as this one's (final review, installer L4; DR-295). Not running when Docker
    cannot be asked, where the answers alone say what is needed."""
    from pda.install import start

    ours, why, _ = record.tie(clone.root)
    try:
        runs = bool(start.running_nodes(clone))
    except record.Unknown:
        return False, ""
    return runs, "" if ours else why          # "cannot tell: ..." when the tie could not tell (DR-301)


def open_window(clone: engine.Clone, replace: str | None) -> None:
    """Windows: the prompt in a console of its own. No standard handle is redirected, so the new process's are the
    new console's, never this process's pipes: the agent that ran this sees nothing of that window."""
    argv = [sys.executable, "-m", "ark.install", "secrets", "--in-window", *(["--replace", replace] if replace else [])]
    subprocess.Popen(argv, cwd=clone.root, close_fds=True,                     # noqa: S603 - fixed argv, no shell
                     creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def _one_line_end_stripped(typed: str) -> str:
    for end in ("\r\n", "\n", "\r"):
        if typed.endswith(end):
            return typed[: -len(end)]
    return typed


def run(args, clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile, r, agent: bool) -> None:
    """`secrets [--replace NAME] [--open-window]`: r.data names and states alone, r.found the findings."""
    replace = getattr(args, "replace", None)
    if replace is not None and replace not in KNOWN:
        raise engine.Refusal("refused.bad-argument", command="secrets",
                             why=f"--replace takes the name of a secret the installer asks for: {', '.join(KNOWN)}")
    names = [replace] if replace else needed(draft)
    runs, other = _node_runs(clone) if not names else (False, "")
    if runs and other.startswith("cannot tell"):
        # whose ark-demo it is cannot be told: said so, never as another's (DR-301)
        r.add("funnel.node-unknown", state="running", project=record.PROJECT, why=other.removeprefix("cannot tell: "))
    elif runs and other:
        # another ark-demo's node: not this install's to keep a key for, nor to take off (DR-295)
        r.add("funnel.node-other", state="running", project=record.PROJECT, why=other)
    elif runs:
        # the answers say Funnel is off, and Docker shows its node running: its key is still needed (DR-227)
        r.add("funnel.node-running", state="running", why="the answers say Funnel is off")
        names = list(KNOWN)
    if not names:
        r.add("secrets.not-needed")
        r.data = {"secrets": [], "personal": personal(draft), "next": None}
        return
    paths = {name: path_of(clone, current, name) for name in names}
    if getattr(args, "open_window", False):
        if not windows():
            raise engine.Refusal("refused.bad-argument", command="secrets",
                                 why="--open-window is for Windows; elsewhere the user runs the command in a terminal "
                                     "window of their own")
        open_window(clone, replace)
        for name in names:
            r.add("secrets.window", name=name)
        r.data = {"secrets": [state(p) for p in paths.values()], "personal": personal(draft),
                  "next": "python -m ark.install --agent secrets"}
        r.exit = 1
        return
    if agent or not interactive():
        if not agent:
            raise engine.Refusal("secrets.no-terminal", run=command(replace))
        states = [state(p) for p in paths.values()]
        for st in states:
            if replace and st["state"] == "set":       # asked to replace: the user's own window asks again
                r.add("secrets.replace", name=st["name"], run=command(replace))
            else:
                r.found += findings_for(st)
        r.data = {"secrets": states, "personal": personal(draft), "run": command(replace),
                  "next": "python -m ark.install --agent secrets"}
        return
    _prompt(clone, draft, paths, replace, r)


def _prompt(clone: engine.Clone, draft: engine.Draft, paths: dict, replace: str | None, r) -> None:
    """The user's own terminal: each missing (or replaced) secret asked without echo, checked, written locked."""
    for name, path in paths.items():
        st = state(path)
        if st["state"] == "set" and not replace:
            r.found += findings_for(st)
            continue
        print(ASK[name], file=sys.stderr, flush=True)
        try:
            typed = getpass(f"{name} (not shown as you type): ")
        except (EOFError, KeyboardInterrupt):
            typed = ""
        key = _one_line_end_stripped(typed or "")
        typed = ""
        if not key:
            r.add("secrets.not-written", name=name, why="nothing was typed", run=command(replace))
            continue
        if not SHAPE.fullmatch(key):
            key = ""
            r.add("secrets.not-written", name=name, why=SHAPE_WORDS, run=command(replace))
            continue
        try:
            secret_files.write(path, key + "\n")
        except secret_files.Unsafe:
            r.add("secrets.unsafe")
            continue
        except OSError as exc:
            r.add("secrets.not-written", name=name, why=f"it could not be written ({type(exc).__name__})",
                  run=command(replace))
            continue
        finally:
            key = ""
        r.found += secure(clone)
        r.found += findings_for(state(path))
        r.add("secrets.revoke")
    _ask_personal(clone, draft, r)
    r.data = {"secrets": [state(p) for p in paths.values()], "personal": personal(draft)}


def _ask_personal(clone: engine.Clone, draft: engine.Draft, r) -> None:
    """The user's own values not given yet, typed here instead of the chat (section 6.3): checked as an answer is,
    kept in their owner-only file (never the draft's text: DR-290), and written to the settings by the engine's
    apply."""
    from pda.install import check

    for item in personal(draft):
        if item["state"] == "given" or item["id"] not in ASK_PERSONAL:
            continue
        try:
            said = (ask(ASK_PERSONAL[item["id"]]) or "").strip()
        except (EOFError, KeyboardInterrupt):
            said = ""
        if not said:
            continue
        trial = {**draft.answers, item["id"]: said}
        try:
            engine.check(trial, check.facts_cached(), draft.kept)
        except engine.AnswerError as exc:
            r.add("answer.invalid", id=item["id"], error=exc.message)
            continue
        draft.answers = trial
        engine.write_draft(clone, draft)
        done = engine.apply(clone, draft, check.facts_cached())
        r.found += done.pop("findings")


def hold_window() -> None:
    """The window `--open-window` opened stays until the user has read what it said."""
    try:
        ask("Press Enter to close this window. ")
    except (EOFError, KeyboardInterrupt):
        pass
