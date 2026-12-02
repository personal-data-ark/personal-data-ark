"""Doctor: what is wrong with the running demo now, read only (docs/designs/install.md, section 5.7; Part 9.1,
DR-272, DR-273, DR-281).

`check` answers "is this what the engine would write?"; `python -m pda.install doctor` answers "what is wrong now?",
and is what an agent runs first when something breaks. It **reads only** (INS-23): no file written, no container
started, stopped or recreated, no `git fetch`, no network beyond Docker's own socket; with `--containers` alone it
runs `check`'s item 6 inside the running containers (the gateway's health and the Funnel node's `test -r` of its key,
each printing a word, never a value). It never takes a fix: there is no `--fix`; each finding names its fix, `by` the
agent (on the user's yes) or the user.

The areas, in order (section 5.7's table):
- **The made-up life** first, from the files alone: settings that serve the user's own data (read from a file that
  does not parse too, as `restore` reads it) or a store marked as holding it give `demo.not-demo` or `demo.store-own`
  and **nothing else is read** (section 9.4).
- **Versions**: the commit, the manifest, Python, the system, Docker and Compose (`version.compose-old`).
- **Settings and files, the secret, the GPU, where it runs from**: `check`'s items 1 to 5, as `check` says them.
- **The install record**: `ark-demo` tied to this install (`install.tied`), or not (`install.not-ours`, `install.unknown`):
  an `ark-demo` not this install's is never read further.
- **Containers, logs, ports, the connector**: `compose ps --all` of the running line, one `docker inspect` of its
  containers (restarts, exit code, log driver, start time), each service's log of the window read in this process and
  counted by kind (`ERROR_KINDS`), never a line shown (`logs.errors`); the published ports (`ports.published`); which
  connector override runs (`connector.both`, and `connector.funnel-on` with its days on every run while Funnel is on,
  INS-31's last clause); an untested client served (`connector.untested-client`).
- **Networks**: the demo's fixed subnets against this computer's own networks (`ip -j addr` on Linux,
  `Get-NetIPAddress` on Windows; never shown) and the other Docker networks (`networks.overlap`).
- **The tour and the mock AI**: `build/install/tour.json` (`tour.unfinished`); whether the mock AI's sign-in is kept
  (`mockai.signed-out`): the file's presence alone, never its contents.
- **Disk**: the clone's drive (`disk.low` below 10 GB, `disk.full` below 2 GB) and `docker system df`.

The window of `logs.errors` is the last 24 hours (`--since HOURS`); the support bundle's is since the demo was last
started, up to seven days back (bundle.py). Errors are counted by kind, never by text (DR-273).
"""

from __future__ import annotations

import datetime
import ipaddress
import json
import os
import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pda import lazy_yaml, output, settings
from pda.install import check, engine, manifest, record, start, tour, tour_run

WINDOW_HOURS = 24
BUNDLE_DAYS = 7
GB = 10 ** 9
DISK_WARN_GB, DISK_FAIL_GB = 10, 2
# The clients connector/oauth.py marks `tested=False` (INS-33): test_doctor.py holds this equal to its list.
UNTESTED = ("chatgpt",)
# Errors by kind, never by text (DR-273): each line of a service's log in the window is matched against these in
# order; a line with an error mark that matches none is `other`. A Python traceback counts once (its frames and its
# exception line are its own). DR-138's refusal totals (a JSON line with "refused") are refusals, counted apart.
ERROR_KINDS = (
    ("traceback", re.compile(r"Traceback \(most recent call last\)")),
    ("store-fatal", re.compile(r"\b(?:FATAL|PANIC):")),
    ("model-out-of-memory", re.compile(r"out of memory|CUDA error|cudaMalloc failed|OutOfMemory", re.IGNORECASE)),
    ("tailscale-key-refused", re.compile(r"(?:invalid|expired|revoked) (?:auth ?)?key|auth ?key (?:is )?(?:invalid|"
                                         r"expired|revoked|not valid)", re.IGNORECASE)),
)
OTHER = "other"
ERROR_MARK = re.compile(r"\b(?:error|exception|critical|fatal|panic)\b", re.IGNORECASE)
REFUSAL_TOTALS = re.compile(r'"refused"\s*:')
_STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d):\d\d:\d\d(?:\.\d+)?Z?\s?")
LOGS_TIMEOUT = 120


@dataclass
class Report:
    """What doctor found: findings (code, values) and its data."""
    found: list
    data: dict


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def parse_time(text) -> datetime.datetime | None:
    """An ISO time as Docker and the record write it (nanoseconds and `Z` allowed), in UTC; None when it is not one."""
    if not isinstance(text, str) or not text:
        return None
    found = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(Z|[+-]\d\d:\d\d)?$", text.strip())
    if not found:
        return None
    try:
        when = datetime.datetime.fromisoformat(found.group(1) + ({"Z": "+00:00", None: "+00:00"}.get(found.group(2))
                                                                  or found.group(2)))
    except ValueError:
        return None
    if when.year < 2000:                  # Docker's zero time for a container never started
        return None
    return when.astimezone(datetime.timezone.utc)


def stamp(when: datetime.datetime) -> str:
    return when.astimezone(datetime.timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def count_errors(text: str) -> tuple[dict, int]:
    """A log's lines counted by kind (ERROR_KINDS): {kind: {count, first, last}} with the hours of the first and the
    last, and the refusal totals' lines. No line, part of one or match is kept."""
    kinds: dict = {}
    refusals = 0
    in_traceback = False
    for line in (text or "").splitlines():
        found = _STAMP.match(line)
        hour = f"{found.group(1)}:00Z" if found else None
        body = line[found.end():] if found else line
        if in_traceback:
            if body[:1].isspace() or not body.strip():
                continue                  # a frame of the traceback
            in_traceback = False          # its exception line: the traceback's own
            continue
        if REFUSAL_TOTALS.search(body):
            refusals += 1
            continue
        kind = next((k for k, pattern in ERROR_KINDS if pattern.search(body)), None)
        if kind == "traceback":
            in_traceback = True
        if kind is None and ERROR_MARK.search(body):
            kind = OTHER
        if kind is None:
            continue
        entry = kinds.setdefault(kind, {"count": 0, "first": None, "last": None})
        entry["count"] += 1
        if hour:
            entry["first"] = entry["first"] or hour
            entry["last"] = hour
    return kinds, refusals


def host_networks() -> list:
    """This computer's own IPv4 networks (read only: `ip -j addr` on Linux, `Get-NetIPAddress` on Windows), loopback
    left out; [] when they cannot be read. Never shown: an address of this machine is the user's. The tests replace
    it."""
    out = []
    try:
        if os.name == "nt":
            argv = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object { $_.IPAddress + '/' + $_.PrefixLength }"]
            done = subprocess.run(argv, capture_output=True, text=True, timeout=30,  # noqa: S603 - fixed argv
                                  stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
            texts = done.stdout.split()
        else:
            done = subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True, timeout=30,  # noqa: S603
                                  stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
            texts = [f"{a['local']}/{a['prefixlen']}" for each in json.loads(done.stdout or "[]")
                     for a in each.get("addr_info", []) if a.get("family") == "inet"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return []
    for text in texts:
        try:
            net = ipaddress.ip_interface(text.strip()).network
        except ValueError:
            continue
        if not net.is_loopback:
            out.append(net)
    return out


def _versions(found: list, data: dict) -> bool:
    """The commit, the manifest, Python, the system, Docker and Compose; whether Docker answered."""
    data["versions"] = {**output.version(manifest.MANIFEST_VERSION), "python": platform.python_version(),
                        "os": platform.system() or "unknown", "docker": None, "engine": None, "compose": None}
    try:
        info = record.docker("info", "--format", "{{.ServerVersion}}|{{.OperatingSystem}}", timeout=60).stdout
    except record.Unknown as exc:
        found.append(check.docker_down(platform.system(), exc))
        return False
    version, _, system = info.strip().partition("|")
    data["versions"]["docker"] = version.strip()[:20] or None
    data["versions"]["engine"] = "Docker Desktop" if "docker desktop" in system.lower() else "Docker Engine"
    try:
        said = record.docker("compose", "version", "--short", timeout=60, check=False).stdout.strip()
        data["versions"]["compose"] = said[:20] or None
    except record.Unknown:
        pass
    compose = settings.compose_problem(check._compose_run, unread=settings.COMPOSE_UNREAD)
    if compose == settings.COMPOSE_UNREAD:
        found.append(("preflight.compose-unread", {"said": compose}))
    elif compose:
        found.append(("version.compose-old", {"said": compose}))
    else:
        found.append(("doctor.passed", {"area": "versions", "said": "Docker Compose 2.24.4 or newer"}))
    return True


def _made_up_life(clone: engine.Clone, draft: engine.Draft) -> tuple[list, engine.SettingsFile | None]:
    """Settings or a store not on the made-up life: the one finding, and nothing else is read (section 9.4)."""
    try:
        current = engine.settings_file(clone, draft)
    except engine.Refusal:
        current = None                     # not UTF-8: its signs are read from its bytes
    signs = current.own if current is not None and current.own else []
    if current is None or current.error:
        signs = check.own_signs(clone)
    if signs:
        return [("demo.not-demo", {"keys": ", ".join(signs)})], current
    mark = check.own_mark(clone)
    if mark:
        return [("demo.store-own", {"where": mark})], current
    return [], current


def _before_venv(clone: engine.Clone, data: dict) -> Report:
    """Doctor in a Python without PyYAML, before `prepare` makes .venv (DR-308): what the standard library reads (the
    made-up life from the settings' text, versions, Docker and Compose, disk) and `preflight.no-venv` for the rest
    (the settings and files, the install record, the containers and the tour), which wait for .venv."""
    signs = check.own_signs(clone)         # read as text, as a file that does not parse is
    if signs:
        return Report([("demo.not-demo", {"keys": ", ".join(signs)})], data)
    mark = check.own_mark(clone)
    if mark:
        return Report([("demo.store-own", {"where": mark})], data)
    found: list = [("preflight.no-venv", {"what": "doctor's check of the settings, the files, the install record "
                                                  "and the containers"})]
    docker_ok = _versions(found, data)
    _disk(clone, docker_ok, found, data)
    return Report(found, data)


def examine(clone: engine.Clone, draft: engine.Draft, containers: bool = False, hours: float | None = WINDOW_HOURS,
            ) -> Report:
    """Every area, read only. `hours`: the window of the logs' errors; None: the bundle's, since the demo's last start
    up to BUNDLE_DAYS back. Refusal when PDA_SETTINGS names another file (the doctor reads this clone's alone)."""
    named = os.environ.get(settings.PATH_VARIABLE)
    if named and Path(named).resolve() != clone.settings.resolve():
        raise engine.Refusal("refused.settings-variable")
    data: dict = {"versions": {}, "tied": None, "window": None, "containers": [], "errors": [], "refusals": {},
                  "disk": {}}
    if not lazy_yaml.available():
        return _before_venv(clone, data)
    found, current = _made_up_life(clone, draft)
    if found:
        return Report(found, data)
    docker_ok = _versions(found, data)
    try:
        check.check(clone, draft, False, found)       # items 1 to 5: the files, validation, the secret, the GPU
    except engine.Refusal as exc:
        found.append((exc.code, exc.values))
    loaded = current.loaded if current is not None and current.loaded is not None else settings.validate(
        {}, "the example values")
    chosen = engine.values(draft.answers, check.facts_cached())
    for client in loaded.get("connector.clients") or []:
        if client in UNTESTED:
            found.append(("connector.untested-client", {"client": client}))
    seen = None
    if docker_ok:
        project = loaded.get("compose.project")
        if record.renamed(clone.root):
            found.append(("install.renamed", {"old": record.OLD_PROJECT}))      # DR-361: removed and installed again
            data["tied"] = False
        elif project != record.PROJECT:
            found.append(("install.not-ours", {"project": project, "why": "the settings name another compose project "
                                                                          "than ark-demo, where the installer runs the demo"}))
        else:
            ours, why, seen = record.tie(clone.root)
            if ours:
                found.append(("install.tied", {"project": record.PROJECT, "why": why}))
                data["tied"] = True
            else:
                found.append(("install.unknown" if why.startswith("cannot tell") else "install.not-ours",
                              {"project": record.PROJECT, "why": why.removeprefix("cannot tell: ")}))
                data["tied"] = False
                seen = None
    if seen is not None:
        try:
            _containers(clone, draft, chosen, loaded, seen, containers, hours, found, data)
        except record.Unknown as exc:
            found.append(("install.unknown", {"project": record.PROJECT, "why": str(exc)}))
    _tour(clone, chosen, found)
    _disk(clone, docker_ok, found, data)
    return Report(found, data)


def _window(hours: float | None, last_start: str | None, gateway_started: str | None) -> dict:
    now = _now()
    if hours is not None:
        return {"since": stamp(now - datetime.timedelta(hours=hours)), "basis": f"the last {hours:g} hours"}
    floor = now - datetime.timedelta(days=BUNDLE_DAYS)
    starts = [t for t in (parse_time(last_start), parse_time(gateway_started)) if t is not None]
    start_at = max(starts) if starts else None
    if start_at is None or start_at < floor:
        return {"since": stamp(floor), "basis": f"{BUNDLE_DAYS} days back (the demo's last start is earlier or "
                                                f"not known)"}
    return {"since": stamp(start_at), "basis": "the demo's last start"}


def _rows(clone: engine.Clone, files: list[str], env: dict) -> list[dict]:
    done = record.docker(*start.compose_of(files), "ps", "--all", "--format", "json", cwd=clone.root, env=env)
    return [c for c in record._json_lines(done.stdout) if isinstance(c, dict)]


def _inspected(clone: engine.Clone, rows: list[dict], env: dict) -> dict:
    """`docker inspect` of the line's containers, by service (read only)."""
    names = [str(c.get("Name") or c.get("ID") or "") for c in rows]
    names = [n for n in names if n]
    if not names:
        return {}
    done = record.docker("inspect", *names, cwd=clone.root, env=env)
    by_name = {str(i.get("Name", "")).lstrip("/"): i for i in record._json_lines(done.stdout) if isinstance(i, dict)}
    return {str(c.get("Service", "")): by_name.get(str(c.get("Name", "")), {}) for c in rows}


def _tag(image) -> str:
    """An image's tag, without its digest or its name: what the bundle may say of it."""
    ref = str(image or "").split("@", 1)[0]
    last = ref.rsplit("/", 1)[-1]
    return last.split(":", 1)[1] if ":" in last else "latest"


def _containers(clone: engine.Clone, draft: engine.Draft, chosen: dict, loaded, seen: record.View, containers: bool,
                hours: float | None, found: list, data: dict) -> None:
    files = start.listed_files(seen)
    funnel = start.has_funnel(files)
    ln = start.line({**chosen, "connect.funnel": funnel}, loaded)
    env = start.compose_env(loaded, chosen)
    rec = record.read(clone.root)
    if not seen.listed:
        for service in ln.services:
            found.append(("containers.down", {"service": service, "state": "not there"}))
        data["window"] = _window(hours, rec.last_start if rec else None, None)
        return
    names = {Path(f).name for f in files}
    both = [f for f in start.CONNECTOR_OVERRIDES if Path(f).name in names]
    if len(both) > 1:
        found.append(("connector.both", {"first": both[0], "second": both[1]}))
    rows = _rows(clone, files, env)
    inspected = _inspected(clone, rows, env)
    by_service = {str(c.get("Service", "")): c for c in rows}
    for service in ln.services:
        c = by_service.get(service)
        if c is None or str(c.get("State", "")) != "running":
            found.append(("containers.down", {"service": service,
                                              "state": "not there" if c is None else str(c.get("State", ""))}))
    for service, c in by_service.items():
        info = inspected.get(service, {})
        restarts = int(info.get("RestartCount") or 0)
        state, health = str(c.get("State", "")), str(c.get("Health", ""))
        if health == "unhealthy":
            found.append(("containers.unhealthy", {"service": service, "count": restarts}))
        elif state == "restarting" or restarts:
            found.append(("containers.restarting", {"service": service, "count": restarts,
                                                     "exit_code": (info.get("State") or {}).get("ExitCode", "unknown")}))
        driver = ((info.get("HostConfig") or {}).get("LogConfig") or {}).get("Type")
        if driver and driver != "local":
            found.append(("logs.unbounded", {"service": service, "driver": str(driver)[:20]}))
        for p in c.get("Publishers") or []:
            if isinstance(p, dict) and p.get("PublishedPort") and str(p.get("URL")) != "127.0.0.1":
                found.append(("ports.published", {"service": service,
                                                  "address": f"{p.get('URL')}:{p.get('PublishedPort')}"}))
        data["containers"].append({"service": service, "state": state, "health": health, "restarts": restarts,
                                   "image_tag": _tag((info.get("Config") or {}).get("Image") or c.get("Image"))})
    gateway = (inspected.get("gateway", {}).get("State") or {}).get("StartedAt")
    data["window"] = window = _window(hours, rec.last_start if rec else None, gateway)
    for service in sorted(by_service):
        done = record.docker(*start.compose_of(files), "logs", "--since", window["since"], "--timestamps",
                             "--no-color", "--no-log-prefix", service, cwd=clone.root, env=env, check=False,
                             timeout=LOGS_TIMEOUT)
        kinds, refusals = count_errors(done.stdout)
        done = None                       # the lines go now: counted, never kept
        if refusals:
            data["refusals"][service] = refusals
        for kind, e in sorted(kinds.items()):
            found.append(("logs.errors", {"service": service, "count": e["count"], "kind": kind,
                                          "first": e["first"] or "an unknown hour", "last": e["last"] or "now"}))
            data["errors"].append({"service": service, "kind": kind, **e})
    if funnel:
        created = parse_time((inspected.get(start.SIDECAR, {}) or {}).get("Created"))
        days = max(0, (_now() - created).days) if created else "an unknown number of"
        found.append(("connector.funnel-on", {"days": days}))
    found.extend(check._node_running(clone, draft, chosen, env))
    if containers:
        line = start.Line(files, [])
        mode = start.health(clone, line, env)
        found.append(("doctor.passed", {"area": "the gateway's health", "said": "demo"}) if mode == "demo" else
                     ("demo.health", {"project": record.PROJECT, "mode": mode, "done": "doctor changed nothing"}))
        if funnel:
            found.append(_key_readable(clone, line, env))
    _networks(clone, loaded, funnel, env, found)


def _key_readable(clone: engine.Clone, line: start.Line, env: dict) -> tuple:
    """`check`'s item 6 for Funnel: the node can read its key inside its container (`test -r`, a word printed; the key
    is never read)."""
    try:
        done = record.docker(*line.compose(), "exec", "-T", start.SIDECAR, "sh", "-c",
                             "test -r /run/secrets/connector_ts_authkey && echo readable", cwd=clone.root, env=env,
                             check=False, timeout=60)
        said = (done.stdout or "").strip().splitlines()
        if said and said[-1] == "readable":
            return ("doctor.passed", {"area": "the Funnel node's key", "said": "readable inside its container"})
        why = "not readable" if done.returncode in (0, 1) else f"exit {done.returncode}"
    except record.Unknown as exc:
        why = str(exc)
    return ("funnel.key-unreadable", {"said": why})


def _networks(clone: engine.Clone, loaded, funnel: bool, env: dict, found: list) -> None:
    """The demo's fixed subnets against this computer's networks and the other Docker networks (read only)."""
    ours = [("store", loaded.get("store.subnet"))]
    if funnel:
        ours.append(("connector", loaded.get("tunnel.connector_subnet")))
    nets = []
    for name, value in ours:
        try:
            nets.append((name, ipaddress.ip_network(str(value), strict=False)))
        except ValueError:
            continue
    others = [("a network of this computer", n) for n in host_networks()]
    listed = [n for n in record._json_lines(record.docker("network", "ls", "--format", "json", cwd=clone.root,
                                                          env=env).stdout) if isinstance(n, dict)]
    foreign = [str(n.get("ID") or n.get("Name")) for n in listed
               if f"{record.LABEL}={record.PROJECT}" not in str(n.get("Labels") or "").split(",")]
    if foreign:
        for n in record._json_lines(record.docker("network", "inspect", *foreign, cwd=clone.root, env=env).stdout):
            if not isinstance(n, dict):
                continue
            for cfg in (n.get("IPAM") or {}).get("Config") or []:
                try:
                    others.append((f"the Docker network {str(n.get('Name', ''))[:60]}",
                                   ipaddress.ip_network(str((cfg or {}).get("Subnet")), strict=False)))
                except ValueError:
                    continue
    clean = True
    for name, net in nets:
        for other, theirs in others:
            if net.version == theirs.version and net.overlaps(theirs):
                found.append(("networks.overlap", {"network": name, "subnet": str(net), "other": other}))
                clean = False
    if clean:
        found.append(("doctor.passed", {"area": "networks", "said": "the demo's subnets overlap no other network"}))


def _tour(clone: engine.Clone, chosen: dict, found: list) -> None:
    try:
        state, there = tour_run.read(clone)
    except engine.Refusal as exc:
        found.append((exc.code, exc.values))
        state, there = None, False
    if there and state is not None:
        taken = set(state.get("done", [])) | set(state.get("skipped", [])) | set(state.get("passed", []))
        left = [s.id for s in tour.STEPS if s.id not in taken]
        if left:
            found.append(("tour.unfinished", {"left": len(left)}))
    if chosen.get("tour.mock_ai") and not chosen.get("connect.funnel"):
        from demo import narrate

        tokens = narrate.tokens_path(clone)
        if not (tokens.exists() or tokens.is_symlink()):       # its presence alone: the file is never read
            found.append(("mockai.signed-out", {}))


def _disk(clone: engine.Clone, docker_ok: bool, found: list, data: dict) -> None:
    try:
        free = shutil.disk_usage(clone.root).free
    except OSError:
        free = None
    if free is not None:
        shown = round(free / GB, 1)
        data["disk"]["free_gb"] = shown
        if free < DISK_FAIL_GB * GB:
            found.append(("disk.full", {"free": shown}))
        elif free < DISK_WARN_GB * GB:
            found.append(("disk.low", {"free": shown}))
        else:
            found.append(("doctor.passed", {"area": "disk", "said": f"{shown} GB free on this clone's drive"}))
    if docker_ok:
        try:
            rows = record._json_lines(record.docker("system", "df", "--format", "json", timeout=120).stdout)
            data["disk"]["docker"] = [{k: str(r.get(k, "")) for k in ("Type", "Size", "Reclaimable")}
                                      for r in rows if isinstance(r, dict)]
        except record.Unknown:
            pass


def run(args, clone: engine.Clone, draft: engine.Draft, r) -> None:
    """`doctor [--containers] [--since HOURS]`: the findings, each with its fix; exit 1 when one fails."""
    hours = args.since if args.since is not None else WINDOW_HOURS
    if not (0 < hours <= 24 * 366):
        raise engine.Refusal("refused.bad-argument", command="doctor", why="--since takes a number of hours above 0")
    report = examine(clone, draft, bool(args.containers), hours)
    r.found += report.found
    r.data = report.data
