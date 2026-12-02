"""The preflight and the check (docs/designs/install.md, sections 4.0 and 5.7; Part 2.1 and 2.2, DR-177).

`preflight` is what `plan` reports and what `start` asks first: each check of section 4.0, in its order, stopping
at the first that refuses (an engine.Refusal). `check` says, pass or fail with the reason, whether the files are
what the engine would write: a hand edit warns and never blocks; only a file that fails validation or serves
anything but the made-up life fails. Both read only: nothing written, nothing started. Each finding is
(code, values), turned into the envelope by `__main__`.
"""

from __future__ import annotations

import io
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from pda import lazy_yaml
from pda.lazy_yaml import yaml

from pda import release, settings
from pda.install import engine, manifest, record, start

PROJECT_ADDRESS = "https://github.com/personal-data-ark/personal-data-ark"
ENGINE_FORWARDS_LOOPBACK = 28      # Docker Engine before 28 forwards the LAN to a port published on 127.0.0.1 (DR-199)
# The Node.js versions the page is built with: web/app/package.json's `engines.node` (^22.22.2 || ^24.15.0 ||
# >=26.0.0), held equal to it by test_check.py (DR-343). The first install's v26.13.1 was warned about though the file
# accepts it, and so would have been any 24.16.
NODE = ((22, 22, 2, 22), (24, 15, 0, 24), (26, 0, 0, None))     # (major, minor, patch, the highest major or None)


def node_fits(version: str) -> bool:
    """Whether `node --version`'s answer is one web/app/package.json accepts."""
    found = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", version.strip())
    if not found:
        return False
    got = tuple(int(n) for n in found.groups())
    return any(got >= (major, minor, patch) and (top is None or got[0] <= top) for major, minor, patch, top in NODE)
which = shutil.which             # the tests replace it


def _compose_run(argv, **kw):
    """pda.settings.compose_problem's call, through the engine's docker."""
    return subprocess.run([*record.docker_command(), *argv[1:]], stdin=subprocess.DEVNULL, **kw)


def facts() -> manifest.Facts:
    """What the defaults are computed from: the GPU check's largest card, if any."""
    from pda import gpu

    if os.environ.get("PDA_INSTALL_TEST") == "1" and os.environ.get("PDA_INSTALL_GPU"):
        stand_in = os.environ["PDA_INSTALL_GPU"]      # the tests' card: "none", or its MiB; nvidia-smi never asked
        return manifest.Facts() if stand_in == "none" else manifest.Facts(nvidia=True, memory_mib=int(stand_in))
    found = gpu.cards()
    if not found:
        return manifest.Facts()
    return manifest.Facts(nvidia=True, memory_mib=max(card[1] for card in found))


def origin(root: Path) -> tuple[str | None, bool]:
    """This checkout's origin, as it may be printed (no credential), and whether it is the project's own."""
    from pda import upgrade

    try:
        done = subprocess.run(["git", *release.GIT_FLAGS, "-C", str(root), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                              env=release.git_env(root))
    except (OSError, subprocess.SubprocessError):
        return None, False
    url = done.stdout.strip() if done.returncode == 0 else ""
    if not url:
        return None, False
    shown, _ = upgrade.safe_url(url)
    own = shown.removesuffix(".git").rstrip("/") == PROJECT_ADDRESS
    return shown, own


def own_mark(clone: engine.Clone) -> str | None:
    """Where the store's own-data mark is set (DR-125), or None."""
    if os.environ.get("PDA_STORE_OWN_DATA") == "1":
        return "PDA_STORE_OWN_DATA in this window's environment"
    if engine._env_values(clone.text(clone.env)).get("PDA_STORE_OWN_DATA", "").strip() == "1":
        return "PDA_STORE_OWN_DATA=1 in deploy/.env"
    return None


# Own-data signs read from the text of a settings file that does not parse (DR-257, amended): a `mode` key whose
# value is not demo, a mailbox or calendar list that is not empty, a password, and the store's mark.
_MODE_TEXT = re.compile(r"""(?<![A-Za-z0-9_])["']?mode["']?[ \t]*:[ \t]*["']?([^\s"',}\]#]*)""")
_SOURCE_TEXT = re.compile(r"""(?<![A-Za-z0-9_])["']?(mail|calendars)["']?[ \t]*:[ \t]*([^#\n]*)""")
_PASSWORD_TEXT = re.compile(r"""(?<![A-Za-z0-9_])["']?password["']?[ \t]*:[ \t]*["']?([^\s"',}\]#]*)""")


def _get(raw: dict, key: str):
    node = raw
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(key)
        node = node[part]
    return node


def own_signs(clone: engine.Clone) -> list[str]:
    """What in settings.yaml says it may serve the user's own data, by name alone (never a value), for `restore`
    and `adopt`, which read a file that need not validate (design section 9.4; DR-257, amended). A file that parses:
    `gateway.mode` or `page.mode` set to other than demo (or either section not a mapping), a mailbox or calendar
    listed, `PDA_STORE_OWN_DATA` anywhere in it. A file that does not parse, or is not UTF-8, is read as text and
    refused when in doubt: a `mode` that is not demo, a `mail` or `calendars` that is not `[]`, a password that is not
    one of the example's, the mark; and a file with a NUL byte (UTF-16, or not text) or that cannot be read at all."""
    from pda import settings

    try:
        data = clone.settings.read_bytes()
    except FileNotFoundError:
        return []
    except OSError:
        return ["settings.yaml cannot be read, so its own-data settings cannot be told"]
    signs = ["PDA_STORE_OWN_DATA"] if b"PDA_STORE_OWN_DATA" in data else []
    raw, parsed = None, False
    if lazy_yaml.available():              # else read as text, as a file that does not parse is (DR-308)
        try:
            raw = yaml.safe_load(data.decode("utf-8"))
            parsed = raw is None or isinstance(raw, dict)
        except (UnicodeDecodeError, yaml.YAMLError):
            raw, parsed = None, False
    if parsed:
        raw = raw or {}
        for section in ("gateway", "page"):
            if section in raw and not isinstance(raw[section], dict):
                signs.append(f"{section}.mode")
                continue
            try:
                if _get(raw, f"{section}.mode") != "demo":
                    signs.append(f"{section}.mode")
            except KeyError:
                pass
        for key in ("sources.mail", "sources.calendars"):
            try:
                if _get(raw, key):
                    signs.append(key)
            except KeyError:
                pass
        return signs
    if b"\x00" in data:
        return [*signs, "settings.yaml is not text the installer can read, so its own-data settings cannot be told"]
    text = data.decode("utf-8", errors="replace")
    if any(m.group(1) != "demo" for m in _MODE_TEXT.finditer(text)):
        signs.append("a mode that is not demo")
    if any(_listed(m.group(2).strip(), text, m.end()) for m in _SOURCE_TEXT.finditer(text)):
        signs.append("a mailbox or calendar")
    passwords = [m.group(1) for m in _PASSWORD_TEXT.finditer(text)]
    # the example's passwords are read (YAML) only when the file names one: without PyYAML, a file that names none is
    # read whole (DR-308)
    if passwords and any(p not in settings.example_passwords() for p in passwords):
        signs.append("a password that is not the example's")
    return signs


def _listed(value: str, text: str, at: int) -> bool:
    """A `mail:` or `calendars:` that lists something: a value of its own that is neither `[]` nor a mapping (a
    caller's `mail: {level: ...}`), or nothing on its line and a list item on the next."""
    if value:
        return value != "[]" and not value.startswith("{")
    return _list_follows(text, at)


def _list_follows(text: str, at: int) -> bool:
    """Whether the next line that holds anything after `at` is a list item (`mail:` with its mailboxes below)."""
    for line in text[at:].splitlines()[1:]:
        if line.strip() and not line.strip().startswith("#"):
            return line.strip().startswith("-")
    return False


def settings_refusals(clone: engine.Clone, draft: engine.Draft) -> tuple[engine.SettingsFile, list]:
    """The checks every writing command asks, without Docker: PDA_SETTINGS, a release copy, settings.yaml's
    validation, the made-up life, the store's mark. Refusal on the first that refuses; the hand edit's warning
    returned."""
    named = os.environ.get(settings.PATH_VARIABLE)
    if named and Path(named).resolve() != clone.settings.resolve():
        raise engine.Refusal("refused.settings-variable")
    why = release.refusal("ark.install", clone.root)
    if why:
        raise engine.Refusal("refused.release-copy", command="ark.install", why=why)
    current = engine.settings_file(clone, draft)
    if current.error:
        raise engine.Refusal("settings.invalid", error=current.error)
    if current.own:
        raise engine.Refusal("demo.not-demo", keys=", ".join(current.own))
    mark = own_mark(clone)
    if mark:
        raise engine.Refusal("demo.store-own", where=mark)
    project = current.loaded.get("compose.project")
    if project in ("ark-test", current.loaded.get("compose.test_project")):
        raise engine.Refusal("refused.test-project", project=project)
    if project != record.PROJECT:
        raise engine.Refusal("install.not-ours", project=project,
                             why="the settings name a compose project other than ark-demo, where the installer runs the demo")
    found = []
    if current.hand_edit:
        keys = [k["key"] for k in engine.difference(current.expected, current.text)["keys"]]
        found.append(("files.hand-edit", {"keys": ", ".join(keys) or "comments or layout"}))
    return current, found


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def engine_findings(system: str, info: str) -> list:
    """The Docker Engine's version, from `docker info` (`version|operating system`): on Linux, an Engine (not
    Docker Desktop, whose ports come in through its own VM) before 28 forwards traffic from the LAN to a
    container's published port whatever address it is published on, so the preflight warns (DR-199): the demo
    page refuses every such request (DR-195), the rest is Docker's to close. Elsewhere, or unread, it says the
    version alone."""
    version, _, system_name = (info or "").strip().partition("|")
    version = version.strip()
    major = re.match(r"^(\d+)\.", version)
    desktop = "docker desktop" in system_name.lower()
    if system == "Linux" and not desktop and major and int(major.group(1)) < ENGINE_FORWARDS_LOOPBACK:
        return [("preflight.engine-old", {"version": version[:20]})]
    if not major:
        return [("preflight.passed", {"check": "Docker Engine", "said": "its version not read"})]
    return [("preflight.passed", {"check": "Docker Engine", "said": version[:20]})]


# Docker Desktop's own copy of the docker command on Windows, for a machine-wide install and a per-user one: there when
# Docker Desktop is installed, on the PATH only of terminals opened after its installer ran (DR-326).
DESKTOP_DOCKER = (r"C:\Program Files\Docker\Docker\resources\bin\docker.exe",
                  r"%LOCALAPPDATA%\Programs\DockerDesktop\resources\bin\docker.exe")


def desktop_docker() -> Path | None:
    """Docker Desktop's docker command where it is installed on this Windows, or None (the tests replace it)."""
    for each in DESKTOP_DOCKER:
        path = Path(os.path.expandvars(each))
        if "%" not in str(path) and path.is_file():
            return path
    return None
# One line per platform that installs Docker, the user's own to run (the demo's first install: DR-326).
DOCKER_INSTALL = {
    "Windows": "winget install -e --id Docker.DockerDesktop (or Docker Desktop from docs.docker.com), then open a new "
               "terminal",
    "Linux": "Docker Engine from docs.docker.com/engine/install, your distribution's page, then open a new terminal",
}


def windows_build() -> int | None:
    """This Windows' build number (Windows 11 is 22000 and above; `platform.release()` says 10 for both)."""
    try:
        return sys.getwindowsversion().build
    except AttributeError:
        return None


def platform_status(system: str) -> tuple[str, str]:
    """(the system as named, its status) from README.md's Platforms table (DR-326): never more than it claims."""
    if system == "Windows":
        build = windows_build()
        if build is not None and build < 22000:
            return "Windows 10", "untested: built for it, not yet run on one (README.md, Platforms)"
        return "Windows 11", "tested, with Docker Desktop (README.md, Platforms)"
    if system == "Linux":
        return "Linux", ("the core is checked by CI's Linux job; the GPU is documented, untested; the action agent "
                         "is not available (README.md, Platforms)")
    if system == "Darwin":
        return "macOS", "untested (README.md, Platforms)"
    return system or "this system", "not claimed: the demo is claimed on Windows and Linux alone (README.md, Platforms)"


def docker_down(system: str, exc: Exception) -> tuple[str, dict]:
    """Why `docker info` could not answer, as a finding: this account cannot reach it (Linux), it is installed and
    this terminal cannot see it (Windows, DR-326), or it is missing or stopped, with the line that installs it."""
    if "permission denied" in str(exc).lower() and system == "Linux":
        return "preflight.docker-access", {"why": str(exc)}
    found = desktop_docker() if system == "Windows" and which("docker") is None else None
    if found is not None:
        # installed, and this terminal was opened before its installer put docker on the PATH
        return "preflight.docker-not-on-path", {"where": str(found)}
    return "preflight.docker-missing", {"why": str(exc), "install": DOCKER_INSTALL.get(system, "Docker from "
                                                                                            "docs.docker.com")}


def machine(found: list) -> None:
    """The machine's own checks, read only (section 4.0's first part: the system, Python, git, Node.js, Docker and
    Compose), each finding appended to `found`; Refusal on the first that refuses. Before the user's ready, `plan`
    asks these beside the orientation (DR-326); nothing here writes, asks the GPU or reads the clone's settings."""
    system = platform.system()
    named, status = platform_status(system)
    found.append(("preflight.os", {"system": named, "said": status}))
    found.append(("preflight.passed", {"check": "Python", "said": platform.python_version()}))
    if not which("git"):
        raise engine.Refusal("preflight.git-missing")
    found.append(("preflight.passed", {"check": "git", "said": "found"}))
    node = which("node")
    if not node:
        found.append(("preflight.node-missing", {}))
    else:
        code, version = start._run([node, "--version"], None, 30)
        if code == 0 and node_fits(version):
            found.append(("preflight.passed", {"check": "Node.js", "said": version}))
        else:
            found.append(("preflight.node-version", {"found": version[:20] or "of unknown version"}))
    try:
        info = record.docker("info", "--format", "{{.ServerVersion}}|{{.OperatingSystem}}", timeout=60).stdout
    except record.Unknown as exc:
        code, values = docker_down(system, exc)
        raise engine.Refusal(code, **values) from None
    found.append(("preflight.passed", {"check": "Docker", "said": "running"}))
    found.extend(engine_findings(system, info))
    compose = settings.compose_problem(_compose_run, unread=settings.COMPOSE_UNREAD)
    if compose == settings.COMPOSE_UNREAD:
        found.append(("preflight.compose-unread", {"said": compose}))
    elif compose:
        raise engine.Refusal("preflight.compose-old", said=compose)
    else:
        found.append(("preflight.passed", {"check": "Docker Compose", "said": "2.24.4 or newer"}))


def preflight(clone: engine.Clone, draft: engine.Draft, found: list) -> record.View | None:
    """Section 4.0, in order; each finding appended to `found`; Refusal on the first that refuses. Returns
    Docker's view of `ark-demo` when the tie holds."""
    machine(found)
    current, warned = settings_refusals(clone, draft)
    found.append(("preflight.passed", {"check": "the release copy", "said": "none in use"}))
    found.append(("preflight.passed", {"check": "the settings", "said": "the made-up life alone"}))
    seen, why = start.tied(clone)
    found.append(("install.tied", {"project": record.PROJECT, "why": why}))
    if seen is not None and not seen.running:
        chosen = engine.values(draft.answers, facts_cached())
        for name, port in start.line(chosen, current.loaded).publishes.items():
            if not _port_free(port):
                raise engine.Refusal("preflight.port-taken", port=port, what=start.PUBLISHED[name])
    found.extend(warned)
    return seen


_FACTS: list = []


def facts_cached() -> manifest.Facts:
    if not _FACTS:
        _FACTS.append(facts())
    return _FACTS[0]


def check(clone: engine.Clone, draft: engine.Draft, containers: bool, found: list) -> dict:
    """Section 5.7's items 1 to 6. Returns the data (the hand edit's difference); findings appended."""
    data: dict = {}
    named = os.environ.get(settings.PATH_VARIABLE)
    if named and Path(named).resolve() != clone.settings.resolve():
        raise engine.Refusal("refused.settings-variable")
    current = engine.settings_file(clone, draft)
    # 1. the engine's own form, and every answer the manifest needs
    chosen = engine.values(draft.answers, facts_cached())
    if current.hand_edit:
        diff = engine.difference(current.expected, current.text)
        data["difference"] = diff
        found.append(("files.hand-edit", {"keys": ", ".join(k["key"] for k in diff["keys"]) or "comments or layout"}))
    else:
        try:
            wanted = engine.render(draft.answers, facts_cached(), draft.kept)
        except engine.AnswerError as exc:
            wanted = current.text
            found.append(("answer.invalid", {"id": exc.qid, "error": exc.message}))
        if wanted != current.text:
            found.append(("files.not-applied", {"file": "settings.yaml"}))
        else:
            found.append(("check.passed", {"check": "settings.yaml", "said": "the engine's form"}))
    for stage in manifest.STAGES_ORDER:
        missing = [q for q in manifest.questions_of(stage) if q.kind != "check" and not q.advanced
                   and manifest.asked(q, chosen) and q.id not in draft.answers]
        if missing:
            found.append(("questions.unanswered", {"count": len(missing), "stage": stage}))
    # 2. validation: pda.settings check's own rules, and the made-up life
    if current.error:
        found.append(("settings.invalid", {"error": current.error}))
        return data
    if current.own:
        found.append(("demo.not-demo", {"keys": ", ".join(current.own)}))
        return data
    problem = settings.demo_password_problem(current.loaded)
    if problem:
        found.append(("settings.invalid", {"error": problem}))
        return data
    found.append(("check.passed", {"check": "validation", "said": "pda.settings's own rules, the made-up life"}))
    mark = own_mark(clone)
    if mark:
        found.append(("demo.store-own", {"where": mark}))
    # 3. deploy/.env and deploy/services.local.yaml against env --write
    try:
        made = engine.derived(current.loaded)
    except settings.SettingsError as exc:
        found.append(("settings.invalid", {"error": str(exc)}))
        return data
    for name, path, text in (("deploy/.env", clone.env, made["env"]),
                             (f"deploy/{clone.services.name}", clone.services, made["services"])):
        on_disk = clone.text(path)
        if on_disk is None or (on_disk != text and current.hand_edit):
            # not written yet, or behind a hand edit of settings.yaml, which apply writes them from
            found.append(("files.not-applied", {"file": name}))
        elif on_disk != text:
            found.append(("files.env-stale", {"file": name}))
        else:
            found.append(("check.passed", {"check": name, "said": "what env --write would write"}))
    # 4. the secret, with Funnel alone: set, locked, of its shape, and on Linux readable by the node's group; its
    # value is never read (six bytes are compared with tskey- and dropped) (DR-218, DR-219)
    if chosen.get("connect.funnel"):
        from pda.install import secrets
        try:
            found.extend(secrets.findings_for(secrets.state(secrets.path_of(clone, current, secrets.NAME))))
        except engine.Refusal as exc:
            found.append((exc.code, exc.values))
    # 5. the GPU, and where it runs from
    if chosen.get("machine.assistant") == "model":
        found.extend(start.gpu_lines(current.loaded))
    why = release.refusal("ark.install", clone.root)
    if why:
        found.append(("release.refused", {"why": why}))
    else:
        found.append(("check.passed", {"check": "where it runs from", "said": "this clone, no release copy in use"}))
    if record.renamed(clone.root):
        found.append(("install.renamed", {"old": record.OLD_PROJECT}))          # DR-361, with or without --containers
    # 6. the running demo
    if containers:
        data["containers"] = _containers(clone, draft, chosen, current, found)
    return data


def _containers(clone: engine.Clone, draft: engine.Draft, chosen: dict, current: engine.SettingsFile,
                found: list) -> list:
    if record.renamed(clone.root):
        return []                                                                 # said once, above (DR-361)
    ours, why, seen = record.tie(clone.root)
    if not ours:
        code = "install.unknown" if why.startswith("cannot tell") else "install.not-ours"
        found.append((code, {"project": record.PROJECT, "why": why.removeprefix("cannot tell: ")}))
        return []
    found.append(("install.tied", {"project": record.PROJECT, "why": why}))
    ln = start.line(chosen, current.loaded)
    env = start.compose_env(current.loaded, chosen)
    try:
        each = start.states(clone, ln, env)
    except record.Unknown as exc:
        found.append(("install.unknown", {"project": record.PROJECT, "why": str(exc)}))
        return []
    running = {c["service"]: c for c in each}
    for service in ln.services:
        c = running.get(service)
        if c is None or c["state"] != "running" or c["health"] not in ("", "healthy"):
            found.append(("containers.down", {"service": service,
                                              "state": "not there" if c is None else f"{c['state']} {c['health']}".strip()}))
    for c in each:
        for address in c["published"]:
            if not address.startswith("127.0.0.1:"):
                found.append(("ports.published", {"service": c["service"], "address": address}))
    mode = start.health(clone, ln, env)
    if mode == "demo":
        found.append(("check.passed", {"check": "the gateway's health", "said": "demo"}))
    else:
        found.append(("demo.health", {"project": record.PROJECT, "mode": mode, "done": "nothing was changed"}))
    found.extend(_node_running(clone, draft, chosen, env))
    if chosen.get("connect.funnel"):
        found.extend(_funnel_containers(clone, ln, env))
    return each


def _node_running(clone: engine.Clone, draft: engine.Draft, chosen: dict, env: dict) -> list:
    """The Funnel node as Docker shows it (compose's labels, whatever the files or the draft say): running while
    the answers say Funnel is off, or there at all while a `connect --off funnel` has not finished, it fails, naming
    that command (DR-227)."""
    try:
        # while an off has not finished, any node container is named (stopped, it may still be started again)
        there = start.nodes(clone, env) if draft.funnel_off_asked else start.running_nodes(clone, env)
    except record.Unknown as exc:
        return [("install.unknown", {"project": record.PROJECT, "why": str(exc)})]
    if not there:
        return []
    if draft.funnel_off_asked:
        why = "connect --off funnel has not finished"
    elif not chosen.get("connect.funnel"):
        why = "the answers say Funnel is off"
    else:
        return []
    return [("funnel.node-running", {"state": there[0]["state"], "why": why})]


# The leak scan's last line when it passed (deploy/leakscan.py, report_lines).
LEAK_PASSED = "passed: only the gateway's connector port is reachable from the connector"


def leakscan(root: Path, env: dict) -> tuple[int, str]:
    """`python -m deploy.leakscan --project ark-demo`, its exit and its last line: the connector's own scan alone (a
    probe run inside the running connector by `docker exec`, and Docker's reads), never `--each`, whose throwaway
    containers (`docker run --rm`) a read-only command does not make (DR-231). It gets compose's minimal environment
    (`env`, DR-189), and so the engine's docker: the scan honours the tests' stand-in as `record.docker_command`
    does. The tests replace it: no scan is run by a test (conftest.py's guard)."""
    try:
        done = subprocess.run([sys.executable, "-m", "deploy.leakscan", "--project", record.PROJECT], cwd=root,
                              capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL, env=env,
                              encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return 2, type(exc).__name__
    lines = (done.stdout or "").strip().splitlines()
    return done.returncode, lines[-1] if lines else ""


def _funnel_containers(clone: engine.Clone, ln: start.Line, env: dict) -> list:
    """With Funnel (section 5.7, item 6): the node can read its key inside its container (`test -r`, printing
    `readable` or not; the key is never read), and the leak scan's last line."""
    out = []
    try:
        done = record.docker(*ln.compose(), "exec", "-T", start.SIDECAR, "sh", "-c",
                             "test -r /run/secrets/connector_ts_authkey && echo readable", cwd=clone.root, env=env,
                             check=False, timeout=60)
        said = (done.stdout or "").strip().splitlines()
        readable = bool(said) and said[-1] == "readable"
        why = "not readable" if done.returncode in (0, 1) else f"exit {done.returncode}"
    except record.Unknown as exc:
        readable, why = False, str(exc)
    out.append(("check.passed", {"check": "the Funnel node's key", "said": "readable inside its container"})
               if readable else ("funnel.key-unreadable", {"said": why}))
    code, last = leakscan(clone.root, env)
    if code == 0 and last.strip() == LEAK_PASSED:
        out.append(("leak.passed", {"project": record.PROJECT, "count": 1}))
    elif code == 1:
        out.append(("leak.found", {"project": record.PROJECT, "count": "one or more"}))
    else:
        out.append(("leak.could-not-run", {"why": f"exit {code}"}))
    return out


def not_applied(clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile) -> list[str]:
    """The files `apply` has still to write before a start: settings.yaml (unless a hand edit, which stands),
    deploy/.env and deploy/services.local.yaml."""
    out = []
    if not current.hand_edit:
        try:
            if engine.render(draft.answers, facts_cached(), draft.kept) != current.text:
                out.append("settings.yaml")
        except engine.AnswerError:
            out.append("settings.yaml")
    made = engine.derived(current.loaded)
    for name, path, text in (("deploy/.env", clone.env, made["env"]),
                             (f"deploy/{clone.services.name}", clone.services, made["services"])):
        if clone.text(path) != text:
            out.append(name)
    return out


def windows_console(stream) -> bool:
    """On Windows, whether `stream` is a console indeed: GetConsoleMode on its handle. The NUL device says isatty()
    and is none (install-8 review, L2). A console faked through a pseudo console (ConPTY) passes: the residual DR-270
    records. The tests stand it in for their scripted terminal (conftest.py)."""
    try:
        import ctypes
        import msvcrt

        handle = msvcrt.get_osfhandle(stream.fileno())
        mode = ctypes.c_ulong()
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        return bool(kernel32.GetConsoleMode(ctypes.c_void_p(handle), ctypes.byref(mode)))
    except (ImportError, AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return False


def console(stream) -> bool:
    """A person's terminal: isatty(), and on Windows a console indeed (`windows_console`)."""
    try:
        if stream is None or not stream.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    return os.name != "nt" or windows_console(stream)


def interactive() -> bool:
    """stdin is a person's terminal (`console`): the wizard, `change`, and `adopt` and `restore`'s yes."""
    return console(sys.stdin)
