"""Starting the demo in `ark-demo` (docs/designs/install.md, section 5.5; Part 2.2, DR-178).

`start` runs the demo scripts' steps, in their order, from Python (the scripts stay as they are for the README's
path), after the preflight has tied `ark-demo` to this install (record.py):

1. the release copy, the made-up life and the settings, each refused as in the scripts (the preflight);
2. the page's mount, made as the user (`pda.settings.page_mount_made`); when it is the default,
   `build/model-quality`, and was not there before, the record says this start made it (`made`, DR-292): only then
   may `remove --everything` remove it;
3. the page's build when Node.js is here (`npm ci --no-audit --no-fund --ignore-scripts`, `npm run build`); without
   it, the same build in a throwaway Node.js container once the images before the start are known (page_build.py,
   DR-389), its image the install's when this start pulled it; a failed build there is a warning, and the start
   goes on without the page;
4. on the first start, the install record, before compose creates anything;
5. with the local model: the settings' model, window and cache into the environment, the GPU check's lines, the
   tie again, the one-off model pull, its volume into the record, and its network's removal;
6. the tie again, then `docker compose -p ark-demo <files> --profile demo up -d --build --wait --wait-timeout 600
   <services>`, then the project's volumes that were not there at that tie into the record (DR-188); every other
   compose call that names the line (its `stop`, `down`, `ps`, `exec`) passes the same `--profile demo`
   (`compose_of`, DR-291);
7. the gateway's health, read through `docker compose ... exec -T gateway python -m gateway health`: anything
   but `"mode": "demo"`, or no answer, and the engine asks the tie once more, takes the project down (`down
   --remove-orphans`, never a volume) only when it is still provably the install's, and refuses (INS-14). With
   the model, the timed call.

Docker that does not answer in time is `start.unanswered`, with what compose made in the record (DR-187).
Compose gets a minimal environment, never a `PDA_*` of the shell (DR-189).

The files come from the answers (section 5.5's table). The two connector overrides are never in one line. The
demo page (Part 3.1, DR-192) adds deploy/compose.page-demo.yaml, published on 127.0.0.1 at ports.page_dev
(7403), and its address is in the start's output. Every command runs without stdin.

Funnel (Part 6.1, DR-220) adds deploy/compose.funnel.yaml in place of the dev connector's, and `connector-sidecar`.
Before compose changes anything it needs the tailnet's name and the key, set, locked, of its shape and readable by
the node (secrets.py), and, when the project answers, a gateway in demo mode; then every service but the node comes
up, the gateway's health must say demo (else the project is taken down, as above), and only then the node itself:
it never starts beside anything but the made-up life (INS-22). A start whose connector override differs from the
running line's (the dev connector's for Funnel's, or back) takes the project down first (`down --remove-orphans`,
never a volume), as the `connector` network's fixed addresses differ between them (deploy/README.md, Going live,
step 4); a `down` that fails, or leaves anything of the project in `compose ps --all`, stops the start there (not
done, exit 1: DR-228). A start with Funnel while its node runs already stops the node first and brings it up last
again, so it is never up while the gateway or the connector is recreated beside it (DR-229). Its output carries
Funnel's reminder for the moment it is set up (`FUNNEL_FOR_DEMO`, INS-31).

With `connect.local: stdio` (Part 7.1, DR-234) nothing more is started: after the health has said demo, the output
carries the client's line for the user's own terminal (`client`, `connect.local-line`), which the engine never runs.

What Docker shows of the node (`nodes`) is read by compose's labels (`docker ps --all`), whatever files or answers
say: `connect --off funnel`, `check --containers` and `secrets` go by it (DR-227).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pda import settings
from pda.install import engine, page_build, record

PROJECT = record.PROJECT
BASE = ("deploy/compose.yaml", "deploy/compose.connector.yaml")
ASSISTANT = "deploy/compose.assistant.yaml"
STANDIN = "assistant/tests/standin.compose.yaml"
PAGE_DEMO = "deploy/compose.page-demo.yaml"
CONNECTOR_DEV = "deploy/compose.connector-dev.yaml"
FUNNEL = "deploy/compose.funnel.yaml"
SERVICES = ("gateway", "connector", "sources", "page")
SIDECAR = "connector-sidecar"           # the Funnel node (deploy/compose.funnel.yaml)
CONNECTOR_OVERRIDES = (CONNECTOR_DEV, FUNNEL)
# The compose profiles every start line comes up with: `sources`, `fake-imap` and the made-up life's one-offs are
# `profiles: [demo]` in deploy/compose.yaml. Every compose call that names a line (up, stop, down, ps, exec, logs)
# passes them, from here alone (`compose_of`), or a `stop` or `down` leaves those services running and their volumes
# in use (final review, installer M1; DR-291).
PROFILES = ("demo",)
UP = ("up", "-d", "--build", "--wait", "--wait-timeout", "600")
HEALTH = ("exec", "-T", "gateway", "python", "-m", "gateway", "health")
PULL_TIMEOUT, UP_TIMEOUT = 3600, 1200     # seconds; the tests shorten them
# The volume the model's one-off pull makes (deploy/compose.assistant.yaml's ollama-models): the only one taken
# into the record after the pull (DR-188).
PULL_VOLUMES = (f"{PROJECT}_ollama-models",)
# The page's default mount (deploy/compose.yaml's `../build/model-quality`), relative to the clone: the one folder
# outside build/install/ a start may make, recorded when it does (DR-292).
MOUNT = "build/model-quality"
# What compose is handed of this window's environment (DR-189): enough to run docker and reach its daemon, and
# nothing compose interpolates, which is PDA_* alone; those come from deploy/.env and the engine. A name ending in
# "_" stands for every name it begins (case ignored, as Windows does).
ENV_KEEP = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "HOME", "USERPROFILE", "HOMEDRIVE",
            "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
            "PROGRAMW6432", "TEMP", "TMP", "TMPDIR", "USER", "USERNAME", "LOGNAME", "LANG", "LC_", "TZ",
            "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "SSH_AUTH_SOCK", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG",
            "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY", "DOCKER_TLS", "DOCKER_API_VERSION", "DOCKER_BUILDKIT",
            "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "PDA_INSTALL_TEST", "PDA_INSTALL_DOCKER")
which = shutil.which             # the tests replace it: no npm is ever run by a test


def compose_env(loaded: settings.Settings | None = None, chosen: dict | None = None) -> dict[str, str]:
    """The environment every compose call of the engine gets: ENV_KEEP's names from this window, and with the local
    model the settings' model, window and cache (DR-144). A `PDA_*` of the shell never reaches compose, where it
    would win over deploy/.env (DR-189)."""
    keep = tuple(k.upper() for k in ENV_KEEP)
    env = {name: value for name, value in os.environ.items()
           if any(name.upper().startswith(k) if k.endswith("_") else name.upper() == k for k in keep)}
    if loaded is not None and (chosen or {}).get("machine.assistant") == "model":
        env.update(settings.assistant_env(loaded.data))
    return env


def tied(clone: engine.Clone, old_ok: bool = False) -> tuple[record.View | None, str]:
    """The tie (record.tie), refused as the preflight refuses it: `ark-demo` must be this install's now. Docker's view
    and why, when it is. A demo installed as `pda`, before the rename, is refused (`install.renamed`, DR-361) but
    where `old_ok` (the removals, which take it whole): then the tie is asked of `pda`."""
    project = record.project_of(clone.root)
    if project != PROJECT and not old_ok:
        raise engine.Refusal("install.renamed", old=project)
    ours, why, seen = record.tie(clone.root, project)
    if not ours:
        if why == "the tests' project":
            raise engine.Refusal("refused.test-project", project="ark-test")
        if why.startswith("cannot tell"):
            raise engine.Refusal("install.unknown", project=project, why=why.removeprefix("cannot tell: "))
        raise engine.Refusal("install.not-ours", project=project, why=why)
    return seen, why


def wake_old(clone: engine.Clone, env: dict, findings: list) -> None:
    """`start` beside a demo installed as `pda` (DR-361): never `up`, never a build, never `ark-demo` beside it. When
    its containers are there and stopped, compose starts them again as they are (`compose start`), so the removals can
    read its gateway and its store; the gateway must then say demo, or they are stopped again. Then refused
    (`install.renamed`): the fix is `remove --everything`."""
    seen, _ = tied(clone, old_ok=True)
    if seen is not None and seen.listed and not seen.running:
        ln = Line(listed_files(seen), [], project=record.OLD_PROJECT)
        done = record.docker(*ln.compose(), "start", cwd=clone.root, env=env, check=False, timeout=600)
        if done.returncode != 0:
            said = (done.stderr or "").strip().splitlines()
            raise engine.Refusal("start.failed", exit=1, step="compose start (the old demo's containers)",
                                 why=said[-1][:200] if said else f"exit {done.returncode}")
        mode = health(clone, ln, env)
        if mode != "demo":
            record.docker(*ln.compose(), "stop", cwd=clone.root, env=env, check=False, timeout=600)
            raise engine.Refusal("demo.health", project=record.OLD_PROJECT, mode=mode,
                                 done="the engine stopped its containers again and refuses to go on")
        findings.append(("start.old-woken", {"project": record.OLD_PROJECT}))
    raise engine.Refusal("install.renamed", old=record.OLD_PROJECT)


# What each published port is, by the service that publishes it (the preflight's and the start's words).
PUBLISHED = {"page": "the demo page", "connector": "the mock AI's connector"}


@dataclass
class Line:
    files: list[str]
    services: list[str]
    later: list[tuple[str, str]] = field(default_factory=list)    # (what, the part that builds it)
    refused: tuple[str, str] | None = None                         # (what, the part) when it cannot start yet
    publishes: dict[str, int] = field(default_factory=dict)       # service -> its host port on 127.0.0.1
    project: str = PROJECT                                         # `pda` for a demo installed before the rename

    def addresses(self) -> dict[str, str | None]:
        """Each published service's address on this computer, None where it publishes nothing."""
        return {name: f"http://127.0.0.1:{self.publishes[name]}" if name in self.publishes else None
                for name in ("connector", "page")}

    def compose(self, project: str | None = None) -> list[str]:
        return compose_of(self.files, project or self.project)

    def up(self, project: str | None = None) -> list[str]:
        return [*self.compose(project), *UP, *self.services]

    def shown(self, project: str | None = None) -> str:
        return " ".join(["docker", *self.up(project)])


def line(chosen: dict, loaded: settings.Settings | None = None) -> Line:
    """The start line the answers make (every asked question's value, `engine.values`)."""
    files, services = list(BASE), list(SERVICES)
    out = Line(files, services)
    assistant = chosen.get("machine.assistant")
    if assistant in ("model", "standin"):
        files.append(ASSISTANT)
        if assistant == "standin":
            files.append(STANDIN)
        services += ["assistant", "assistant-ask"]
    if chosen.get("demo.page"):
        files.append(PAGE_DEMO)
        out.publishes["page"] = int((loaded.get("ports.page_dev") if loaded else None) or 7403)
    if chosen.get("connect.funnel"):
        files.append(FUNNEL)
        services.append(SIDECAR)
    elif chosen.get("tour.mock_ai"):
        files.append(CONNECTOR_DEV)
        out.publishes["connector"] = int((loaded.get("ports.connector_dev") if loaded else None) or 7405)
    both = [f for f in files if f in CONNECTOR_OVERRIDES]
    if len(both) > 1:                       # never: the answers cannot make it, and it is held here too
        raise engine.Refusal("refused.both-connectors", first=both[0], second=both[1])
    return out


def default_mount(clone: engine.Clone) -> bool:
    """Whether the page's mount, as compose reads it from deploy/.env (the engine hands compose no PDA_*, DR-189), is
    its default under this clone, `build/model-quality`."""
    mount = settings.page_mount(clone.env, {}, clone.root / "deploy")
    return Path(mount) == Path(os.path.abspath(clone.root / MOUNT))


def health(clone: engine.Clone, ln: Line, env: dict | None = None) -> str:
    """The gateway's served mode, read now inside its container: `demo`, `own`, `unmarked`, or why not."""
    try:
        done = record.docker(*ln.compose(), *HEALTH, cwd=clone.root, timeout=60, check=False,
                             env=compose_env() if env is None else env)
    except record.Unknown as exc:
        return f"no answer ({exc})"
    try:
        said = json.loads((done.stdout or "").strip().splitlines()[-1])
        mode = said.get("mode") if isinstance(said, dict) else None
    except (json.JSONDecodeError, IndexError):
        mode = None
    if done.returncode != 0 or mode not in ("demo", "own", "unmarked"):
        return "no answer"
    return mode


def states(clone: engine.Clone, ln: Line, env: dict | None = None) -> list[dict]:
    """Each service's state, health and published ports (`compose ps --all`): a read."""
    done = record.docker(*ln.compose(), "ps", "--all", "--format", "json", cwd=clone.root,
                         env=compose_env() if env is None else env)
    out = []
    for c in record._json_lines(done.stdout):
        if not isinstance(c, dict):
            continue
        published = sorted({f"{p.get('URL')}:{p.get('PublishedPort')}" for p in (c.get("Publishers") or [])
                            if isinstance(p, dict) and p.get("PublishedPort")})
        out.append({"service": str(c.get("Service", "")), "state": str(c.get("State", "")),
                    "health": str(c.get("Health", "")), "published": published})
    return out


def gpu_lines(loaded: settings.Settings) -> list:
    """`pda.gpu check`'s lines as findings: a warning is never a refusal (DR-143)."""
    from pda import gpu

    _, said = gpu.verdict(gpu.cards(), loaded.get("assistant.model"), loaded.get("assistant.num_ctx"),
                          loaded.get("assistant.small_gpu"))
    return [("gpu.small" if "warning" in each else "gpu.said", {"said": each}) for each in said]


def _run(argv: list[str], cwd, timeout: float) -> tuple[int, str]:
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, type(exc).__name__
    said = (done.stderr or done.stdout or "").strip().splitlines()
    return done.returncode, said[-1][:200] if said else ""


def _adopt(clone: engine.Clone, rec: record.Record, before: record.View | None,
           only: tuple[str, ...] | None = None) -> list[str]:
    """The project's volumes that were not there at the tie just before (`before`) into the record, with the
    creation time Docker reports, and the record written; a volume that was there then is never adopted (DR-188).
    Unknown when Docker's view cannot be read."""
    had = set(before.volumes) if before is not None else set()
    seen = record.view(PROJECT)
    made = sorted(n for n in seen.volumes if n not in had and n not in rec.volumes and (only is None or n in only))
    for name in made:
        rec.volumes[name] = seen.volumes[name]
    rec.last_start = record._now()
    record.write(clone.root, rec)
    return made


def _unanswered(clone: engine.Clone, rec: record.Record, before: record.View | None, step: str,
                exc: record.Unknown, only: tuple[str, ...] | None = None) -> engine.Refusal:
    """A Docker call that did not answer during the start (DR-187): what compose made since the tie just before is
    taken into the record when Docker's view can still be read, so a rerun is not refused as not this install's."""
    try:
        made = _adopt(clone, rec, before, only)
        kept = (f"its new volumes ({', '.join(made)}) were taken into the install record" if made else
                "no new volume of it was found")
    except record.Unknown:
        kept = UNREAD
    return engine.Refusal("start.unanswered", exit=1, step=step, why=str(exc), kept=kept)


UNREAD = "its volumes could not be read into the install record: a rerun may refuse ark-demo as not this install's"


def listed_files(seen: record.View | None) -> list[str]:
    """The compose files `compose ls` lists the running project with (absolute; the tie held them to this clone)."""
    return record._config_files(seen.listed) if seen is not None and seen.listed else []


def has_funnel(files) -> bool:
    return any(Path(f).name == Path(FUNNEL).name for f in files)


def override_of(files) -> str:
    """Which connector a line's files give, in words."""
    names = {Path(f).name for f in files}
    if Path(FUNNEL).name in names:
        return "Funnel's"
    if Path(CONNECTOR_DEV).name in names:
        return "the mock AI's on 127.0.0.1"
    return "the internal one alone"


def compose_of(files: list[str], project: str = PROJECT) -> list[str]:
    """`compose -p PROJECT -f FILE ... --profile demo`: the start of every compose call that names a line, the line's
    `up` and everything that stops, takes down or lists it, so they all see the same services (DR-291)."""
    out = ["compose", "-p", project]
    for f in files:
        out += ["-f", f]
    for name in PROFILES:
        out += ["--profile", name]
    return out


def funnel_ready(clone: engine.Clone, current: engine.SettingsFile) -> None:
    """What Funnel needs before compose changes anything (DR-220): the tailnet's name, and the key set, locked, of
    its shape and readable by the node. Refusal (exit 1: a step of the user's waits) on the first missing."""
    from pda.install import secrets

    if not current.loaded or not current.loaded.get("tunnel.tailnet"):
        raise engine.Refusal("funnel.tailnet-missing", exit=1)
    for name in secrets.KNOWN:
        for code, values in secrets.findings_for(secrets.state(secrets.path_of(clone, current, name))):
            if code != "secrets.set":
                raise engine.Refusal(code, exit=1, **values)


def bring_up(clone: engine.Clone, rec: record.Record, ln: Line, env: dict, services: list[str],
             before: record.View | None, step: str = "docker compose up") -> subprocess.CompletedProcess:
    """`up --wait` of the line's named services, then the volumes made since the tie just before into the record."""
    try:
        up = record.docker(*ln.compose(), *UP, *services, cwd=clone.root, env=env, timeout=UP_TIMEOUT, check=False)
    except record.Unknown as exc:
        raise _unanswered(clone, rec, before, step, exc) from None
    try:
        _adopt(clone, rec, before)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step=f"reading the volumes after {step}",
                             why=str(exc), kept=UNREAD) from None
    return up


def absent_images(clone: engine.Clone, env: dict) -> set[str]:
    """The pulled images (their digest references, remove.pulled_refs) Docker does not hold before this start: one
    that is here after it, this start pulled, and the record says so (`took_images`). Docker that cannot be asked
    claims nothing: an image is then never the install's."""
    from pda.install import remove

    try:
        return {ref for ref in remove.pulled_refs() if remove.image_id(clone, ref, env) is None}
    except record.Unknown:
        return set()


def took_images(clone: engine.Clone, rec: record.Record, absent: set[str], env: dict) -> None:
    """Of the images not here before this start (`absent`), those here now: into the record (`Record.images`),
    what `remove --everything` may take (DR-279). A pulled image that was here before is never claimed."""
    from pda.install import remove

    if not absent:
        return
    try:
        now = {ref for ref in sorted(absent) if remove.image_id(clone, ref, env) is not None}
    except record.Unknown:
        return
    absent -= now
    if now - set(rec.images):
        rec.images = sorted({*rec.images, *now})
        record.write(clone.root, rec)


def demo_or_down(clone: engine.Clone, ln: Line, env: dict) -> None:
    """The gateway's health, read now: anything but demo, and the project is taken down (never a volume) when it
    is still provably this install's, and refused (INS-14)."""
    mode = health(clone, ln, env)
    if mode == "demo":
        return
    ours, why, _ = record.tie(clone.root)
    if not ours:
        raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                             done=f"the engine did not take it down, as {PROJECT} is no longer provably this "
                                  f"install's ({why.removeprefix('cannot tell: ')}), and refuses to go on")
    try:
        record.docker(*ln.compose(), "down", "--remove-orphans", cwd=clone.root, env=env, check=False, timeout=600)
    except record.Unknown as exc:
        raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                             done=f"the engine's down did not answer ({exc}), and it refuses to go on") from None
    raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                         done="the engine took the project down (its volumes kept) and refuses to go on")


def succeeded(done: subprocess.CompletedProcess, step: str) -> None:
    if done.returncode != 0:
        said = (done.stderr or "").strip().splitlines()
        raise engine.Refusal("start.failed", exit=1, step=step,
                             why=said[-1][:200] if said else f"exit {done.returncode}")


def switch_down(clone: engine.Clone, running: list[str], now: list[str], env: dict, findings: list) -> None:
    """The running line taken down (its own files; never a volume) before a line with the other connector
    override: the `connector` network's fixed addresses differ between them (deploy/README.md, Going live, step 4).
    The tie is asked again first (DR-188). A `down` that fails, or after which `compose ps --all` still lists any
    container of the project, is not done (exit 1): nothing is brought up beside what is left (DR-228)."""
    tied(clone)
    findings.append(("start.switch", {"was": override_of(running), "now": override_of(now)}))
    step = "taking the project down before the switch"
    try:
        down = record.docker(*compose_of(running), "down", "--remove-orphans", cwd=clone.root, env=env, check=False,
                             timeout=600)
        if down.returncode != 0:
            said = (down.stderr or "").strip().splitlines()
            raise engine.Refusal("start.failed", exit=1, step=step,
                                 why=f"its down failed ({said[-1][:200] if said else f'exit {down.returncode}'}); "
                                     "nothing was brought up")
        left = record._json_lines(record.docker(*compose_of(running), "ps", "--all", "--format", "json",
                                                cwd=clone.root, env=env).stdout)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step=step, why=str(exc),
                             kept="its volumes are kept") from None
    names = sorted({str(c.get("Service", "?")) for c in left if isinstance(c, dict)})
    if names:
        raise engine.Refusal("start.failed", exit=1, step=step,
                             why=f"compose ps --all still lists {', '.join(names)} after its down; nothing was "
                                 "brought up")


def restart(clone: engine.Clone, current: engine.SettingsFile, chosen: dict, service: str, dry_run: bool,
            findings: list) -> dict:
    """`restart SERVICE` (DR-345): one service of this install's running line restarted with compose's own `restart`,
    so code its container mounts (the connector's, the gateway's) is read again, without the full stop and start the
    demo's first install needed. Tied as start is; the Funnel node is refused (it comes up only through start, beside
    a gateway that has just said demo: INS-22); after the restart the gateway's health is held to demo as start holds
    it (`demo_or_down`)."""
    seen, _ = tied(clone)
    files = listed_files(seen)
    if seen is None or not seen.running or not files:
        raise engine.Refusal("restart.not-running", project=PROJECT)
    ln = Line(files, [])
    env = compose_env(current.loaded, chosen)
    services = sorted({s["service"] for s in states(clone, ln, env) if s["service"]})
    if service == SIDECAR:
        raise engine.Refusal("restart.refused", service=service,
                             why="the Funnel node comes up only through start, beside a gateway that has just said "
                                 "demo")
    if service not in services:
        raise engine.Refusal("restart.refused", service=service,
                             why=f"it is not a service of the running line ({', '.join(services) or 'none'})")
    argv = (*compose_of(files), "restart", service)
    data = {"service": service, "line": " ".join(["docker", *argv])}
    if dry_run:
        findings.append(("restart.dry-run", {"service": service, "run": f"python -m ark.install --agent restart "
                                                                          f"{service}"}))
        return data
    try:
        done = record.docker(*argv, cwd=clone.root, env=env, check=False, timeout=300)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step=f"the restart of {service}", why=str(exc),
                             kept="nothing was removed") from None
    succeeded(done, f"the restart of {service}")
    demo_or_down(clone, ln, env)
    findings.append(("restart.done", {"service": service}))
    return data


def nodes(clone: engine.Clone, env: dict | None = None) -> list[dict]:
    """The Funnel node's containers in `ark-demo` as Docker shows them, by compose's labels (`docker ps --all`), whatever
    the files or the draft say: each one's name and state. A read; Unknown when Docker cannot be asked (DR-227)."""
    done = record.docker("ps", "--all", "--filter", f"label={record.LABEL}={PROJECT}", "--filter",
                         f"label=com.docker.compose.service={SIDECAR}", "--format", "json", cwd=clone.root,
                         env=compose_env() if env is None else env)
    return [{"name": str(c.get("Names", "")), "state": str(c.get("State", ""))}
            for c in record._json_lines(done.stdout) if isinstance(c, dict)]


def running_nodes(clone: engine.Clone, env: dict | None = None) -> list[dict]:
    return [n for n in nodes(clone, env) if n["state"] in ("running", "restarting", "paused")]


def stop_node(clone: engine.Clone, ln: Line, env: dict) -> None:
    """With Funnel already running, the node stopped before the rest of the line is brought up again, so it is never
    up while the gateway or the connector is recreated beside it; the start brings it up last again (DR-229). Not
    done (exit 1) when it cannot be stopped: nothing else is brought up."""
    step = "stopping the Funnel node before the rest is brought up"
    try:
        if not running_nodes(clone, env):
            return
        done = record.docker(*ln.compose(), "stop", SIDECAR, cwd=clone.root, env=env, check=False, timeout=180)
        if done.returncode != 0:
            said = (done.stderr or "").strip().splitlines()
            raise engine.Refusal("start.failed", exit=1, step=step,
                                 why=said[-1][:200] if said else f"exit {done.returncode}")
        left = running_nodes(clone, env)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step=step, why=str(exc),
                             kept="nothing else was brought up") from None
    if left:
        raise engine.Refusal("start.failed", exit=1, step=step,
                             why=f"it is still {left[0]['state']} after its stop; nothing else was brought up")


# While it runs, the start says each long step on stderr (DR-344): stdout stays the one envelope, at the end. The
# first start took 14 minutes on the demo's first install (images built, the model's image and the model pulled),
# with nothing said until it ended.
PHASES = {
    "page": "building the demo page (npm ci, npm run build): a minute or two",
    "page-docker": "building the demo page in Docker, as Node.js was not found (the first time downloads Node.js's "
                   "image, about 80 MB): a minute or two",
    "pull": "pulling the local model (the first time, several GB): minutes, on the network's speed",
    "up": "building and starting the services (docker compose up --build --wait): the first start builds and pulls "
          "the images, often 10 minutes or more; later starts take a minute",
    "node": "starting the Funnel node, beside a gateway that said demo",
    "timed": "the model's timed call: the first answer loads the model, up to a few minutes",
}
WHILE_IT_RUNS = ("while it runs, each step is said on stderr; in a terminal of your own, docker compose -p ark-demo ps "
                 "shows the services as they come up")


def progress(phase: str) -> None:
    """One step of a running start, on stderr: never on stdout, which holds the envelope alone (DR-344)."""
    print(f"ark.install start: {PHASES[phase]} ...", file=sys.stderr, flush=True)


def start(clone: engine.Clone, current: engine.SettingsFile, chosen: dict, found: record.View | None,
          findings: list) -> dict:
    """Bring the demo up (steps 2 to 7 above; the preflight has run). Appends findings; Refusal to stop. The tie
    is asked again just before the model's pull and just before `up` (the page's build and the pull may take
    minutes), and before a `down` (DR-188). With Funnel, the node comes up last, after a demo health (DR-220)."""
    ln = line(chosen, current.loaded)
    if ln.refused:
        raise engine.Refusal("refused.not-built", command=ln.refused[0], part=ln.refused[1])
    if chosen.get("connect.local") == "stdio":
        from pda.install import connect

        # a clone whose path no line can carry safely is refused before anything starts (DR-250)
        connect.client(clone.root, done="nothing was started or changed")
    funnel = SIDECAR in ln.services
    env = compose_env(current.loaded, chosen)
    if funnel:
        funnel_ready(clone, current)
        if found is not None and found.listed:
            # the project answers now: Funnel goes on beside the made-up life alone, asked before anything changes
            mode = health(clone, ln, env)
            if mode in ("own", "unmarked"):
                raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                                     done="nothing was started or changed: Funnel goes on beside the made-up life "
                                          "alone")
    for what, part in ln.later:
        findings.append(("later.part", {"what": what, "part": part}))
    # the page's default mount, made by this start alone when it was not there: the record says so below (DR-292)
    makes_mount = default_mount(clone) and not os.path.lexists(clone.root / MOUNT)
    problem = settings.page_mount_made(clone.env, None, clone.root / "deploy")
    if problem:
        findings.append(("files.cards-folder", {"said": problem}))
    npm = which("npm")
    if npm:
        progress("page")
        for argv in ([npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts"], [npm, "run", "build"]):
            code, said = _run(argv, clone.root / "web" / "app", 900)
            if code != 0:
                raise engine.Refusal("start.failed", exit=1, step=" ".join(["npm", *argv[1:3]]), why=said)
    else:
        findings.append(("preflight.node-missing", {}))
    rec = record.read(clone.root)
    if rec is None:
        rec = record.new(clone.root)
        # the volumes a reset kept for this clone, as the tie just saw them: the new record's own (DR-278)
        rec.volumes.update(record.taken_back(clone.root, found))
        record.write(clone.root, rec)
    if record.kept_path(clone.root).exists():
        for name, created in record.taken_back(clone.root, found).items():
            rec.volumes.setdefault(name, created)
        rec.images = sorted({*rec.images, *record.taken_back_images(clone.root)})
        rec.made = sorted({*rec.made, *record.taken_back_made(clone.root)})
        record.write(clone.root, rec)
        record.kept_path(clone.root).unlink()          # the record holds them now: kept.json's part is done
    if makes_mount and (clone.root / MOUNT).is_dir() and MOUNT not in rec.made:
        rec.made = sorted({*rec.made, MOUNT})
        record.write(clone.root, rec)
    absent = absent_images(clone, env)     # those this start pulls are the install's to remove (DR-279)
    if not npm and "page" in ln.publishes:
        # no Node.js here, and the demo page in the start: the same build in Docker, which the install has (DR-389)
        progress("page-docker")
        why = page_build.build(clone.root / "web" / "app", env)
        took_images(clone, rec, absent, env)
        if why is not None:          # no refusal: the start goes on without the page, as it did without Node.js
            findings.append(("start.page-not-built", {"why": why}))
    model = chosen.get("machine.assistant") == "model"
    if model:
        findings += gpu_lines(current.loaded)
        before = tied(clone)[0]
        progress("pull")
        try:
            pull = record.docker("compose", "-p", PROJECT, "-f", BASE[0], "-f", ASSISTANT, "--profile", "model-pull",
                                 "run", "--rm", "ollama-pull", cwd=clone.root, env=env, timeout=PULL_TIMEOUT,
                                 check=False)
            _adopt(clone, rec, before, PULL_VOLUMES)
            took_images(clone, rec, absent, env)
            record.docker("network", "rm", f"{PROJECT}_model-pull-egress", cwd=clone.root, env=env, check=False)
        except record.Unknown as exc:
            raise _unanswered(clone, rec, before, "the model's pull", exc, PULL_VOLUMES) from None
        if pull.returncode != 0:
            raise engine.Refusal("start.failed", exit=1, step="the model's pull", why=f"exit {pull.returncode}")
    running = listed_files(found)
    if running and has_funnel(running) != funnel:
        switch_down(clone, running, ln.files, env, findings)
    elif funnel:
        stop_node(clone, ln, env)          # never up while the rest is recreated: brought up last again (DR-229)
    before = tied(clone)[0]
    progress("up")
    up = bring_up(clone, rec, ln, env, [s for s in ln.services if s != SIDECAR], before)
    took_images(clone, rec, absent, env)
    demo_or_down(clone, ln, env)
    succeeded(up, "docker compose up")
    if funnel:
        # the node last, beside a gateway that has just said demo (INS-22)
        before = tied(clone)[0]
        progress("node")
        node = bring_up(clone, rec, ln, env, [SIDECAR], before, "the Funnel node's up")
        took_images(clone, rec, absent, env)
        succeeded(node, "the Funnel node's up")
    if model:
        progress("timed")
        try:
            timed = record.docker(*ln.compose(), "exec", "-T", "model-door", "python", "/door/model_door.py", "time",
                                  cwd=clone.root, env=env, check=False, timeout=900)
            answered = timed.returncode == 0
        except record.Unknown:
            answered = False
        findings.append(("gpu.said", {"said": "the timed call answered" if answered else
                                      "the timed call did not answer; the assistant may still be loading"}))
    findings.append(("start.up", {"project": PROJECT, "services": " ".join(ln.services)}))
    addresses = ln.addresses()
    for name, address in addresses.items():
        if address:
            findings.append(("start.address", {"what": PUBLISHED[name], "address": address}))
    out: dict = {"line": ln.shown(), "services": [], "addresses": addresses, "reminders": [], "client": None}
    if chosen.get("connect.local") == "stdio":
        from pda.install import connect

        # the line for the user's own client, beside a gateway that has just said demo (DR-234, DR-235)
        out["client"] = connect.client(clone.root)
        connect.said_local(findings, out["client"])
    if funnel:
        from pda.install import tour_run

        findings += [("funnel.on", {}), ("funnel.leakscan", {}), ("secrets.revoke", {})]
        out["reminders"] = [tour_run.set_up_reminder()]       # the moment it is set up (section 4.4, INS-31)
    try:
        out["services"] = states(clone, ln, env)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step="docker compose ps", why=str(exc),
                             kept="the project is up and its volumes are in the install record") from None
    return out
