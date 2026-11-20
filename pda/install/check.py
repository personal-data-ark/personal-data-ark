"""The preflight and the check (docs/designs/install.md, sections 4.0 and 5.7; Part 2.1 and 2.2, DR-177).

`preflight` is what `plan` reports and what `start` asks first: each check of section 4.0, in its order, stopping
at the first that refuses (an engine.Refusal). `check` says, pass or fail with the reason, whether the files are
what the engine would write: a hand edit warns and never blocks; only a file that fails validation or serves
anything but the made-up life fails. Both read only: nothing written, nothing started. Each finding is
(code, values), turned into the envelope by `__main__`.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from pda import release, settings
from pda.install import engine, manifest, record, start

PROJECT_ADDRESS = "https://github.com/personal-data-ark/personal-data-ark"
ENGINE_FORWARDS_LOOPBACK = 28      # Docker Engine before 28 forwards the LAN to a port published on 127.0.0.1 (DR-199)
NODE = (r"^v24\.15\.", r"^v22\.22\.")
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


def settings_refusals(clone: engine.Clone, draft: engine.Draft) -> tuple[engine.SettingsFile, list]:
    """The checks every writing command asks, without Docker: PDA_SETTINGS, a release copy, settings.yaml's
    validation, the made-up life, the store's mark. Refusal on the first that refuses; the hand edit's warning
    returned."""
    named = os.environ.get(settings.PATH_VARIABLE)
    if named and Path(named).resolve() != clone.settings.resolve():
        raise engine.Refusal("refused.settings-variable")
    why = release.refusal("pda.install", clone.root)
    if why:
        raise engine.Refusal("refused.release-copy", command="pda.install", why=why)
    current = engine.settings_file(clone, draft)
    if current.error:
        raise engine.Refusal("settings.invalid", error=current.error)
    if current.own:
        raise engine.Refusal("demo.not-demo", keys=", ".join(current.own))
    mark = own_mark(clone)
    if mark:
        raise engine.Refusal("demo.store-own", where=mark)
    project = current.loaded.get("compose.project")
    if project in ("pda-test", current.loaded.get("compose.test_project")):
        raise engine.Refusal("refused.test-project", project=project)
    if project != record.PROJECT:
        raise engine.Refusal("install.not-ours", project=project,
                             why="the settings name a compose project other than pda, where the installer runs the demo")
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


def preflight(clone: engine.Clone, draft: engine.Draft, found: list) -> record.View | None:
    """Section 4.0, in order; each finding appended to `found`; Refusal on the first that refuses. Returns
    Docker's view of `pda` when the tie holds."""
    system = platform.system()
    said = {"Windows": "the demo runs on Windows 11", "Linux": "the demo runs on Linux"}.get(
        system, "the demo is claimed on Windows 11 and Linux alone (README.md, Platforms)")
    found.append(("preflight.os", {"system": system or "this system", "said": said}))
    found.append(("preflight.passed", {"check": "Python", "said": platform.python_version()}))
    if not which("git"):
        raise engine.Refusal("preflight.git-missing")
    found.append(("preflight.passed", {"check": "git", "said": "found"}))
    node = which("node")
    if not node:
        found.append(("preflight.node-missing", {}))
    else:
        code, version = start._run([node, "--version"], None, 30)
        if code == 0 and any(re.match(p, version) for p in NODE):
            found.append(("preflight.passed", {"check": "Node.js", "said": version}))
        else:
            found.append(("preflight.node-version", {"found": version[:20] or "of unknown version"}))
    try:
        info = record.docker("info", "--format", "{{.ServerVersion}}|{{.OperatingSystem}}", timeout=60).stdout
    except record.Unknown as exc:
        denied = "permission denied" in str(exc).lower()
        raise engine.Refusal("preflight.docker-access" if denied and system == "Linux" else "preflight.docker-missing",
                             why=str(exc)) from None
    found.append(("preflight.passed", {"check": "Docker", "said": "running"}))
    found.extend(engine_findings(system, info))
    compose = settings.compose_problem(_compose_run, unread=settings.COMPOSE_UNREAD)
    if compose == settings.COMPOSE_UNREAD:
        found.append(("preflight.compose-unread", {"said": compose}))
    elif compose:
        raise engine.Refusal("preflight.compose-old", said=compose)
    else:
        found.append(("preflight.passed", {"check": "Docker Compose", "said": "2.24.4 or newer"}))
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
            wanted = engine.render(draft.answers, facts_cached())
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
    # 4. the secret: with Funnel alone, which Part 6.1 builds
    if chosen.get("connect.funnel"):
        found.append(("later.part", {"what": "the Funnel key's check (set and locked)", "part": "Part 6.1"}))
    # 5. the GPU, and where it runs from
    if chosen.get("machine.assistant") == "model":
        found.extend(start.gpu_lines(current.loaded))
    why = release.refusal("pda.install", clone.root)
    if why:
        found.append(("release.refused", {"why": why}))
    else:
        found.append(("check.passed", {"check": "where it runs from", "said": "this clone, no release copy in use"}))
    # 6. the running demo
    if containers:
        data["containers"] = _containers(clone, chosen, current, found)
    return data


def _containers(clone: engine.Clone, chosen: dict, current: engine.SettingsFile, found: list) -> list:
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
    if chosen.get("connect.funnel"):
        found.append(("later.part", {"what": "the sidecar's key and the leak scan", "part": "Part 6.1"}))
    return each


def not_applied(clone: engine.Clone, draft: engine.Draft, current: engine.SettingsFile) -> list[str]:
    """The files `apply` has still to write before a start: settings.yaml (unless a hand edit, which stands),
    deploy/.env and deploy/services.local.yaml."""
    out = []
    if not current.hand_edit:
        try:
            if engine.render(draft.answers, facts_cached()) != current.text:
                out.append("settings.yaml")
        except engine.AnswerError:
            out.append("settings.yaml")
    made = engine.derived(current.loaded)
    for name, path, text in (("deploy/.env", clone.env, made["env"]),
                             (f"deploy/{clone.services.name}", clone.services, made["services"])):
        if clone.text(path) != text:
            out.append(name)
    return out


def interactive() -> bool:
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False
