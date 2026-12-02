"""The one envelope every command an agent runs answers in (docs/designs/install.md, section 5.3; DR-177).

In agent mode, and with `--json` in any mode, a command prints exactly one JSON object on stdout and nothing
else there:

    {"format": "personal-data-ark/result/1", "command": "ark.install plan",
     "version": {"ark": ..., "commit": ..., "manifest": ...}, "ok": true, "exit": 0,
     "findings": [{"code", "level", "message", "fix": {"by", "run" | "say"}, "docs"}],
     "user_steps": [{"say", "run"?}], "data": {...}}

`ok` is true when no finding is `fail`; `exit` repeats the process's exit code. A finding's message is fixed text
from its code's template with the values the code names, never a secret's value. `validate` is what the tests
hold every output to (INS-27). Standard library alone: `plan` runs before any `.venv` exists.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORMAT = "personal-data-ark/result/1"
LEVELS = ("fail", "warn", "info", "pass")
BY = ("agent", "user")
EXITS = (0, 1, 2)
CODE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)+$")
REPO = Path(__file__).resolve().parent.parent
_KEYS = ("format", "command", "version", "ok", "exit", "findings", "user_steps", "data")


_SHA = re.compile(r"^[0-9a-f]{40,64}$")


def _commit(repo: Path = REPO) -> str | None:
    """HEAD's commit, short, read from the git folder's files (no git run: an envelope is printed after a
    refusal too, when nothing else may run)."""
    try:
        git = repo / ".git"
        if git.is_file():                                  # a worktree: "gitdir: <its folder>"
            git = Path(git.read_text(encoding="utf-8").split(":", 1)[1].strip())
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if _SHA.match(head):
            return head[:7]
        ref = head.removeprefix("ref: ").strip()
        common = git
        if (git / "commondir").is_file():
            common = (git / (git / "commondir").read_text(encoding="utf-8").strip()).resolve()
        for folder in (git, common):
            if (folder / ref).is_file():
                sha = (folder / ref).read_text(encoding="utf-8").strip()
                return sha[:7] if _SHA.match(sha) else None
        for line in (common / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref) and _SHA.match(line.split(" ", 1)[0]):
                return line[:7]
    except (OSError, IndexError, ValueError):
        return None
    return None


def _released(repo: Path = REPO) -> str | None:
    """The latest release CHANGELOG.md names (`## [0.1.0]`), as its tag; None before the first."""
    try:
        for line in (repo / "CHANGELOG.md").read_text(encoding="utf-8").splitlines():
            found = re.match(r"^## \[(\d+\.\d+\.\d+)\]", line)
            if found:
                return f"v{found.group(1)}"
    except OSError:
        return None
    return None


_VERSION: dict | None = None


def version(manifest: int | None = None) -> dict:
    """What ran: the latest release (None: none yet), the commit, the manifest."""
    global _VERSION
    if _VERSION is None:
        _VERSION = {"ark": _released(), "commit": _commit()}
    return {**_VERSION, "manifest": manifest}


def envelope(command: str, findings=(), *, data: dict | None = None, user_steps=(), exit: int | None = None,
             manifest: int | None = None) -> dict:
    """The envelope; `exit` defaults to 1 when a finding fails, else 0."""
    findings = list(findings)
    ok = not any(f["level"] == "fail" for f in findings)
    code = (0 if ok else 1) if exit is None else exit
    return {"format": FORMAT, "command": command, "version": version(manifest), "ok": ok, "exit": code,
            "findings": findings, "user_steps": list(user_steps), "data": data or {}}


def emit(env: dict, stream=None) -> int:
    """Print the envelope as one line of JSON on stdout, in UTF-8 whatever the console's code page; returns its exit
    code.

    The demo's first install (Windows, DR-341): the tour's curly quotes came out as U+FFFD, because a pipe's text
    layer encoded them in the console's code page and the agent read UTF-8, and with PYTHONIOENCODING=utf-8 the
    text layer once failed outright (`OSError: [Errno 22]`). The line is written to the stream's own byte buffer as
    UTF-8, never through its text layer; a stream with no buffer (a test's StringIO) takes the text."""
    problems = validate(env)
    if problems:                       # never an envelope the agent cannot trust: a bug, said as one
        raise ValueError(f"pda.output: not a valid envelope: {problems}")
    out = stream or sys.stdout
    line = json.dumps(env, ensure_ascii=False) + "\n"
    raw = getattr(out, "buffer", None)
    if raw is None:
        out.write(line)
        out.flush()
        return env["exit"]
    out.flush()                        # what the text layer holds goes first, in order
    raw.write(line.encode("utf-8"))
    raw.flush()
    return env["exit"]


def validate(env) -> list[str]:
    """What is wrong with an envelope (empty: nothing)."""
    if not isinstance(env, dict):
        return ["not an object"]
    out = []
    if tuple(env) != _KEYS:
        out.append(f"its keys are {list(env)}, not {list(_KEYS)}")
        return out
    if env["format"] != FORMAT:
        out.append("format")
    if not isinstance(env["command"], str) or not env["command"]:
        out.append("command")
    v = env["version"]
    if not (isinstance(v, dict) and set(v) == {"ark", "commit", "manifest"}):
        out.append("version")
    if env["exit"] not in EXITS or isinstance(env["exit"], bool):
        out.append("exit")
    if not isinstance(env["findings"], list):
        return out + ["findings"]
    for i, f in enumerate(env["findings"]):
        out += [f"findings[{i}]: {p}" for p in _finding_problems(f)]
    fails = any(isinstance(f, dict) and f.get("level") == "fail" for f in env["findings"])
    if env["ok"] is not (not fails):
        out.append("ok must be true exactly when no finding fails")
    if not env["ok"] and env["exit"] == 0:
        out.append("a failing finding with exit 0")
    if not isinstance(env["user_steps"], list) or not all(
            isinstance(s, dict) and isinstance(s.get("say"), str) and set(s) <= {"say", "run"}
            for s in env["user_steps"]):
        out.append("user_steps")
    if not isinstance(env["data"], dict):
        out.append("data")
    return out


def _finding_problems(f) -> list[str]:
    if not isinstance(f, dict) or set(f) != {"code", "level", "message", "fix", "docs"}:
        return ["not a finding of code, level, message, fix and docs"]
    out = []
    if not isinstance(f["code"], str) or not CODE.match(f["code"]):
        out.append("code")
    if f["level"] not in LEVELS:
        out.append("level")
    if not isinstance(f["message"], str) or not f["message"]:
        out.append("message")
    fix = f["fix"]
    if fix is not None and not (isinstance(fix, dict) and fix.get("by") in BY and len(fix) == 2
                                and (isinstance(fix.get("run"), str) or isinstance(fix.get("say"), str))):
        out.append("fix")
    if f["docs"] is not None and not isinstance(f["docs"], str):
        out.append("docs")
    return out


def finding(code: str, level: str, message: str, fix: dict | None = None, docs: str | None = None) -> dict:
    return {"code": code, "level": level, "message": message, "fix": fix, "docs": docs}


def emit_codes(command: str, found, exit: int, data: dict | None = None) -> int:
    """For an existing command's `--json`: the envelope of registered findings ((code, values) pairs) with the
    command's own exit code, which `--json` never changes (docs/commands.md)."""
    from pda.install import codes

    env = envelope(command, [codes.finding(code, **values) for code, values in found], data=data, exit=exit)
    return emit(env)
