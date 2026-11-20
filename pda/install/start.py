"""Starting the demo in `pda` (docs/designs/install.md, section 5.5; Part 2.2, DR-178).

`start` runs the demo scripts' steps, in their order, from Python (the scripts stay as they are for the README's
path), after the preflight has tied `pda` to this install (record.py):

1. the release copy, the made-up life and the settings, each refused as in the scripts (the preflight);
2. the page's mount, made as the user (`pda.settings.page_mount_made`);
3. the page's build when Node.js is here (`npm ci --no-audit --no-fund --ignore-scripts`, `npm run build`);
4. on the first start, the install record, before compose creates anything;
5. with the local model: the settings' model, window and cache into the environment, the GPU check's lines, the
   tie again, the one-off model pull, its volume into the record, and its network's removal;
6. the tie again, then `docker compose -p pda <files> --profile demo up -d --build --wait --wait-timeout 600
   <services>`, then the project's volumes that were not there at that tie into the record (DR-188);
7. the gateway's health, read through `docker compose ... exec -T gateway python -m gateway health`: anything
   but `"mode": "demo"`, or no answer, and the engine asks the tie once more, takes the project down (`down
   --remove-orphans`, never a volume) only when it is still provably the install's, and refuses (INS-14). With
   the model, the timed call.

Docker that does not answer in time is `start.unanswered`, with what compose made in the record (DR-187).
Compose gets a minimal environment, never a `PDA_*` of the shell (DR-189).

The files come from the answers (section 5.5's table). The two connector overrides are never in one line. The
demo page (Part 3.1, DR-192) adds deploy/compose.page-demo.yaml, published on 127.0.0.1 at ports.page_dev
(7403), and its address is in the start's output. An option whose part is not built yet says so: Funnel (Part
6.1) refuses the start. Every command runs without stdin.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field

from pda import settings
from pda.install import engine, record

PROJECT = record.PROJECT
BASE = ("deploy/compose.yaml", "deploy/compose.connector.yaml")
ASSISTANT = "deploy/compose.assistant.yaml"
STANDIN = "assistant/tests/standin.compose.yaml"
PAGE_DEMO = "deploy/compose.page-demo.yaml"
CONNECTOR_DEV = "deploy/compose.connector-dev.yaml"
FUNNEL = "deploy/compose.funnel.yaml"
SERVICES = ("gateway", "connector", "sources", "page")
CONNECTOR_OVERRIDES = (CONNECTOR_DEV, FUNNEL)
UP = ("--profile", "demo", "up", "-d", "--build", "--wait", "--wait-timeout", "600")
HEALTH = ("exec", "-T", "gateway", "python", "-m", "gateway", "health")
PULL_TIMEOUT, UP_TIMEOUT = 3600, 1200     # seconds; the tests shorten them
# The volume the model's one-off pull makes (deploy/compose.assistant.yaml's ollama-models): the only one taken
# into the record after the pull (DR-188).
PULL_VOLUMES = (f"{PROJECT}_ollama-models",)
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


def tied(clone: engine.Clone) -> tuple[record.View | None, str]:
    """The tie (record.tie), refused as the preflight refuses it: `pda` must be this install's now. Docker's view
    and why, when it is."""
    ours, why, seen = record.tie(clone.root)
    if not ours:
        if why == "the tests' project":
            raise engine.Refusal("refused.test-project", project="pda-test")
        if why.startswith("cannot tell"):
            raise engine.Refusal("install.unknown", project=PROJECT, why=why.removeprefix("cannot tell: "))
        raise engine.Refusal("install.not-ours", project=PROJECT, why=why)
    return seen, why


# What each published port is, by the service that publishes it (the preflight's and the start's words).
PUBLISHED = {"page": "the demo page", "connector": "the mock AI's connector"}


@dataclass
class Line:
    files: list[str]
    services: list[str]
    later: list[tuple[str, str]] = field(default_factory=list)    # (what, the part that builds it)
    refused: tuple[str, str] | None = None                         # (what, the part) when it cannot start yet
    publishes: dict[str, int] = field(default_factory=dict)       # service -> its host port on 127.0.0.1

    def addresses(self) -> dict[str, str | None]:
        """Each published service's address on this computer, None where it publishes nothing."""
        return {name: f"http://127.0.0.1:{self.publishes[name]}" if name in self.publishes else None
                for name in ("connector", "page")}

    def compose(self, project: str = PROJECT) -> list[str]:
        out = ["compose", "-p", project]
        for f in self.files:
            out += ["-f", f]
        return out

    def up(self, project: str = PROJECT) -> list[str]:
        return [*self.compose(project), *UP, *self.services]

    def shown(self, project: str = PROJECT) -> str:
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
        out.refused = ("a start with Funnel (connect.funnel)", "Part 6.1")
        files.append(FUNNEL)
        services.append("connector-sidecar")
    elif chosen.get("tour.mock_ai"):
        files.append(CONNECTOR_DEV)
        out.publishes["connector"] = int((loaded.get("ports.connector_dev") if loaded else None) or 7405)
    both = [f for f in files if f in CONNECTOR_OVERRIDES]
    if len(both) > 1:                       # never: the answers cannot make it, and it is held here too
        raise engine.Refusal("refused.both-connectors", first=both[0], second=both[1])
    return out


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


UNREAD = "its volumes could not be read into the install record: a rerun may refuse pda as not this install's"


def start(clone: engine.Clone, current: engine.SettingsFile, chosen: dict, found: record.View | None,
          findings: list) -> dict:
    """Bring the demo up (steps 2 to 7 above; the preflight has run). Appends findings; Refusal to stop. The tie
    is asked again just before the model's pull and just before `up` (the page's build and the pull may take
    minutes), and before a `down` (DR-188)."""
    ln = line(chosen, current.loaded)
    if ln.refused:
        raise engine.Refusal("refused.not-built", command=ln.refused[0], part=ln.refused[1])
    for what, part in ln.later:
        findings.append(("later.part", {"what": what, "part": part}))
    problem = settings.page_mount_made(clone.env, None, clone.root / "deploy")
    if problem:
        findings.append(("files.cards-folder", {"said": problem}))
    npm = which("npm")
    if npm:
        for argv in ([npm, "ci", "--no-audit", "--no-fund", "--ignore-scripts"], [npm, "run", "build"]):
            code, said = _run(argv, clone.root / "web" / "app", 900)
            if code != 0:
                raise engine.Refusal("start.failed", exit=1, step=" ".join(["npm", *argv[1:3]]), why=said)
    else:
        findings.append(("preflight.node-missing", {}))
    rec = record.read(clone.root)
    if rec is None:
        rec = record.new(clone.root)
        record.write(clone.root, rec)
    env = compose_env(current.loaded, chosen)
    model = chosen.get("machine.assistant") == "model"
    if model:
        findings += gpu_lines(current.loaded)
        before = tied(clone)[0]
        try:
            pull = record.docker("compose", "-p", PROJECT, "-f", BASE[0], "-f", ASSISTANT, "--profile", "model-pull",
                                 "run", "--rm", "ollama-pull", cwd=clone.root, env=env, timeout=PULL_TIMEOUT,
                                 check=False)
            _adopt(clone, rec, before, PULL_VOLUMES)
            record.docker("network", "rm", f"{PROJECT}_model-pull-egress", cwd=clone.root, env=env, check=False)
        except record.Unknown as exc:
            raise _unanswered(clone, rec, before, "the model's pull", exc, PULL_VOLUMES) from None
        if pull.returncode != 0:
            raise engine.Refusal("start.failed", exit=1, step="the model's pull", why=f"exit {pull.returncode}")
    before = tied(clone)[0]
    try:
        up = record.docker(*ln.up(), cwd=clone.root, env=env, timeout=UP_TIMEOUT, check=False)
    except record.Unknown as exc:
        raise _unanswered(clone, rec, before, "docker compose up", exc) from None
    try:
        _adopt(clone, rec, before)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step="reading the volumes after docker compose up",
                             why=str(exc), kept=UNREAD) from None
    mode = health(clone, ln, env)
    if mode != "demo":
        ours, why, _ = record.tie(clone.root)
        if not ours:
            raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                                 done=f"the engine did not take it down, as {PROJECT} is no longer provably this "
                                      f"install's ({why.removeprefix('cannot tell: ')}), and refuses to go on")
        try:
            record.docker(*ln.compose(), "down", "--remove-orphans", cwd=clone.root, env=env, check=False,
                          timeout=600)
        except record.Unknown as exc:
            raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                                 done=f"the engine's down did not answer ({exc}), and it refuses to go on") from None
        raise engine.Refusal("demo.health", project=PROJECT, mode=mode,
                             done="the engine took the project down (its volumes kept) and refuses to go on")
    if up.returncode != 0:
        said = (up.stderr or "").strip().splitlines()
        raise engine.Refusal("start.failed", exit=1, step="docker compose up",
                             why=said[-1][:200] if said else f"exit {up.returncode}")
    if model:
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
    try:
        each = states(clone, ln, env)
    except record.Unknown as exc:
        raise engine.Refusal("start.unanswered", exit=1, step="docker compose ps", why=str(exc),
                             kept="the project is up and its volumes are in the install record") from None
    return {"line": ln.shown(), "services": each, "addresses": addresses}
