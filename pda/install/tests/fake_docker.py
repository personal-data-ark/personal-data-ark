"""A stand-in for the docker command in the installer's tests (PDA_INSTALL_DOCKER, honoured only with
PDA_INSTALL_TEST=1), after redteam/tests/fake_docker.py: it runs nothing, writes each command it was given (and the
folder it was run in) to FAKE_DOCKER_LOG, and keeps "Docker's world" in the JSON file FAKE_DOCKER_WORLD:

    {"engine": true, "compose": "2.29.1", "info": "27.0.0|Docker Desktop" (docker info's version|system),
     "projects": [{"Name": "ark-demo", "Status": "running(4)", "ConfigFiles": "<absolute paths, comma-separated>"}],
     "volumes": {"ark-demo_store-data": {"CreatedAt": "...", "project": "ark-demo"}},
     "health": "demo" | "own" | "unmarked" | null (no answer),
     "up_volumes": ["ark-demo_store-data", ...],
     "up_hangs": true (up makes its volumes, then never answers: the engine's timeout ends it),
     "sidecar_reads": "readable" (what `exec ... connector-sidecar ... test -r` prints; "" for not readable),
     "stop_fails": true (`stop` exits 1), "rm_fails": true (`rm` exits 1), "node_stays": true (`stop` and `rm` of
     the Funnel node answer 0 and leave it running), "down_fails": true (`down` exits 1 and leaves the project),
     "down_leaves": true (`down` answers 0 and leaves the project)}

`up` lists the project from the files it was given (resolved in its folder) and makes `up_volumes` that are not
there (an `up` of more services with the same files adds them to the line's: Funnel's node comes up last); `down`
takes the project's entry away (never a volume); `exec ... gateway health` answers `health`; `ps` lists the line's
services, running and healthy, the dev connector published on 127.0.0.1:7405 (or as `ps` says), less those `rm`
removed, those `stop` stopped shown exited. `docker ps --all --filter label=...` (no compose) lists the same
containers by their compose labels, each named `<project>-<service>-1`; `docker stop NAME` and `docker rm NAME`
(and `compose ... stop SERVICE`, `compose ... rm ... SERVICE`) stop and remove them.
Profiles, as Compose has them (final review, installer M1; DR-291): a service with `profiles: [...]` in the compose
files a call names (read from those files, in the call's folder or else this repository's own; the world's
"profiles": {service: [...]} in their place when it gives them) is enabled only by that call's `--profile` flags.
`compose ps`, `stop` and `down` act on the enabled services alone (a service a call names is enabled, as Compose
enables a service it is asked for by name): a `stop` without the profile leaves a profiled service running, and a
`down` (`--remove-orphans` or not) removes what is enabled, leaves the rest running and listed by `compose ls`, and
says its network is still in use, answering 0, as Compose v5 does. `up` enables what it names.
Part 9 (doctor and the removals) adds, each a read but the last three:
     "inspect": {service: {"RestartCount": 3, "Health": "unhealthy", "LogType": "json-file", "Created": "...",
                 "StartedAt": "...", "ExitCode": 1, "Image": "ark-gateway:0.1-dev"}} (`docker inspect NAME...`),
     "logs": {service: "<lines, each with its timestamp>"} (`compose ... logs ... SERVICE`),
     "own_mark": "f" | "t" | "fails" (what the store's own-data mark, `pda.own_data` (DR-125), reads through
     `compose ... exec -T store ...`; "f" when the world says nothing; "fails" exits 1; DR-293),
     "networks": [{"Name", "ID", "Labels", "Subnets": [...]}] (`network ls`, `network inspect`),
     "df": [{"Type", "Size", "Reclaimable"}] (`system df`),
     "images": {ref: {"Id": "sha256:..."}} (`image inspect REF`), "containers": [{"Image": id, "project": name}]
     (`ps --all --filter ancestor=ID`), and `image rm REF`, `volume rm NAME...` remove from the world;
     "up_images": {ref: {"Id": ...}} are the images `up` pulls: each not in "images" is put there by `up`;
     `run` of a `node:` image (the page's build in Docker) is recorded in "page_builds", puts "page_build_images"
     there, and fails with "page_build_fails".
Standard library only."""

import datetime
import json
import os
import sys
import time

args = sys.argv[1:]
LOG, WORLD = os.environ["FAKE_DOCKER_LOG"], os.environ["FAKE_DOCKER_WORLD"]
with open(LOG, "a", encoding="utf-8") as out:
    out.write(json.dumps({"args": args, "cwd": os.getcwd(), "model": os.environ.get("PDA_ASSISTANT_MODEL"),
                          "page_mode": os.environ.get("PDA_PAGE_MODE")}) + "\n")
world = json.load(open(WORLD, encoding="utf-8")) if os.path.exists(WORLD) else {}


def save() -> None:
    with open(WORLD, "w", encoding="utf-8") as out:
        json.dump(world, out)


def flag_values(name: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args[:-1]) if a == name]


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


def _profiles_in(path: str) -> dict:
    """{service: [profile, ...]} of one compose file, read by its lines (standard library only): a service is a key
    two spaces in under `services:`, and its `profiles: [a, b]` four spaces in."""
    out, in_services, service = {}, False, None
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return out
    for line in lines:
        if line and not line[0].isspace() and not line.startswith("#"):
            in_services, service = line.rstrip() == "services:", None
        elif in_services and line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            service = line.strip()[:-1]
        elif in_services and service and line.startswith("    profiles:"):
            inside = line.split(":", 1)[1].strip().strip("[]")
            out[service] = [p.strip().strip("'\"") for p in inside.split(",") if p.strip()]
    return out


def profiles_of(files: list[str]) -> dict:
    """Each profiled service of the files a call names: the world's "profiles" when it gives them, else the files'
    own (in the call's folder, or else this repository's: the tests' clone holds no compose file)."""
    if "profiles" in world:
        return world["profiles"]
    out = {}
    for f in files:
        path = f
        if not os.path.exists(path):        # the clone's own deploy/ is empty: the file of that name here
            folder, name = os.path.split(os.path.normpath(f))
            path = os.path.join(REPO, f) if not os.path.isabs(f) else os.path.join(
                REPO, "assistant" if os.path.basename(os.path.dirname(folder)) == "assistant" else "",
                os.path.basename(folder), name)
        out.update(_profiles_in(path))
    return out


def enabled(service: str, files: list[str]) -> bool:
    """Whether a compose call with these files and its `--profile` flags enables `service`: it has no profile, or one
    of its profiles is given (a service the call names is acted on whatever its profile: `stop SERVICE`)."""
    wanted = profiles_of(files).get(service) or []
    return not wanted or bool(set(wanted) & set(flag_values("--profile")))


def listed(files: list[str] | None = None) -> list[dict]:
    """The project's containers as `ps` gives them: the line's services (or `ps` as the world says), less those
    removed, those stopped exited; with `files`, a compose call's, those its profiles enable alone."""
    gone, stopped = set(world.get("removed", [])), set(world.get("stopped", []))
    if "ps" in world:
        out = [dict(c) for c in world["ps"]]
    else:
        out = [{"Service": s, "State": "running", "Health": "healthy", "Publishers": []}
               for s in world.get("last_up", {}).get("services", [])]
    out = [c for c in out if c.get("Service") not in gone]
    if files is not None:
        out = [c for c in out if enabled(str(c.get("Service")), files)]
    for c in out:
        if c.get("Service") in stopped:
            c.update(State="exited", Health="")
    return out


def service_of(name: str) -> str:
    """`ark-demo-connector-sidecar-1` -> `connector-sidecar`."""
    return name.removeprefix("ark-demo-").rsplit("-", 1)[0]


def stop_or_rm(verb: str, services: list[str]) -> None:
    if world.get(f"{verb}_fails"):
        print(f"Error response from daemon: cannot {verb} the container", file=sys.stderr)
        sys.exit(1)
    for service in services:
        if world.get("node_stays") and service == "connector-sidecar":
            continue
        key = "removed" if verb == "rm" else "stopped"
        world.setdefault(key, [])
        if service not in world[key]:
            world[key].append(service)
    save()


if args[:1] == ["run"] and any(a.startswith("node:") for a in args):     # the page's build (page_build.py, DR-389)
    world.setdefault("page_builds", []).append(args)
    for ref, spec in (world.get("page_build_images") or {}).items():
        world.setdefault("images", {}).setdefault(ref, spec)
    save()
    if world.get("page_build_fails"):
        print("npm error code E404", file=sys.stderr)
        sys.exit(1)
elif args[:1] == ["info"]:
    if world.get("engine", True) is False:
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        sys.exit(1)
    print(world.get("info", "27.0.0|Docker Desktop"))
elif args[:3] == ["compose", "version", "--short"]:
    print(world.get("compose", "2.29.1"))
elif args[:2] == ["compose", "ls"]:
    print(json.dumps(world.get("projects", [])))
elif args[:1] == ["ps"] and any(a.startswith("ancestor=") for a in flag_values("--filter")):
    wanted = next(a for a in flag_values("--filter") if a.startswith("ancestor=")).split("=", 1)[1]
    for i, c in enumerate(world.get("containers", [])):
        if c.get("Image") == wanted:
            labels = f"com.docker.compose.project={c['project']}" if c.get("project") else ""
            print(json.dumps({"Names": f"other-{i}", "State": "exited", "Labels": labels}))
elif args[:2] == ["image", "inspect"]:
    refs = [a for a in args[2:] if not a.startswith("-") and a not in flag_values("--format")]
    found = [{"Id": world["images"][r]["Id"], "RepoTags": [r]} for r in refs if r in world.get("images", {})]
    if not found:
        print(f"Error response from daemon: No such image: {args[-1]}", file=sys.stderr)
        sys.exit(1)
    if "--format" in args:
        print("\n".join(f["Id"] for f in found))
    else:
        print(json.dumps(found))
elif args[:2] == ["image", "rm"]:
    for ref in args[2:]:
        world.get("images", {}).pop(ref, None)
    save()
elif args[:2] == ["volume", "rm"]:
    if world.get("volume_rm_fails"):
        print("Error response from daemon: remove: volume is in use", file=sys.stderr)
        sys.exit(1)
    for name in args[2:]:
        world.get("volumes", {}).pop(name, None)
    save()
elif args[:1] == ["inspect"]:
    out = []
    for name in args[1:]:
        if name.startswith("-"):
            continue
        service = service_of(name)
        mine = world.get("inspect", {}).get(service, {})
        state = next((c for c in listed() if c.get("Service") == service), {})
        out.append({"Id": name, "Name": "/" + name, "RestartCount": mine.get("RestartCount", 0),
                    "Created": mine.get("Created", "2026-11-19T10:00:00Z"),
                    "State": {"Status": state.get("State", "running"), "ExitCode": mine.get("ExitCode", 0),
                              "StartedAt": mine.get("StartedAt", "2026-11-19T10:00:00Z")},
                    "HostConfig": {"LogConfig": {"Type": mine.get("LogType", "local")}},
                    "Config": {"Image": mine.get("Image", f"ark-{service}:0.1-dev")}})
    print(json.dumps(out))
elif args[:2] == ["network", "ls"]:
    for n in world.get("networks", []):
        print(json.dumps({"Name": n["Name"], "ID": n["ID"], "Labels": n.get("Labels", "")}))
elif args[:2] == ["network", "inspect"]:
    print(json.dumps([{"Name": n["Name"], "Id": n["ID"],
                       "IPAM": {"Config": [{"Subnet": s} for s in n.get("Subnets", [])]}}
                      for n in world.get("networks", []) if n["ID"] in args[2:] or n["Name"] in args[2:]]))
elif args[:2] == ["system", "df"]:
    for row in world.get("df", []):
        print(json.dumps(row))
elif args[:1] == ["ps"]:
    labels = dict(a.split("=", 2)[1:] for a in flag_values("--filter") if a.startswith("label=") and a.count("=") == 2)
    project, service = labels.get("com.docker.compose.project"), labels.get("com.docker.compose.service")
    running = {p["Name"] for p in world.get("projects", [])}
    for c in listed() if project in running else []:
        if service in (None, c.get("Service")) and ("--all" in args or c.get("State") == "running"):
            print(json.dumps({"Names": f"{project}-{c.get('Service')}-1", "State": c.get("State", "running"),
                              "Status": "Up" if c.get("State", "running") == "running" else "Exited (0)",
                              "Labels": f"com.docker.compose.project={project},"
                                        f"com.docker.compose.service={c.get('Service')}"}))
elif args[:1] in (["stop"], ["rm"]):
    stop_or_rm(args[0], [service_of(a) for a in args[1:] if not a.startswith("-")])
elif args[:2] == ["volume", "create"]:              # the model's carry-over (DR-361): labelled as compose would
    labels = dict(v.split("=", 1) for v in flag_values("--label"))
    world.setdefault("volumes", {})[args[-1]] = {"CreatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                                 "project": labels.get("com.docker.compose.project")}
    save()
elif args[:1] == ["run"]:                            # a one-off container: the carry-over's copy (DR-361)
    if world.get("run_fails"):
        print("Error response from daemon: the copy failed", file=sys.stderr)
        sys.exit(1)
    world.setdefault("runs", []).append(args)
    save()
elif args[:2] == ["volume", "ls"]:
    label = next(a for a in args if a.startswith("label=")).split("=", 2)[2]
    for name, v in sorted(world.get("volumes", {}).items()):
        if v.get("project") == label:
            print(json.dumps({"Name": name, "Driver": "local"}))
elif args[:2] == ["volume", "inspect"]:
    print(json.dumps([{"Name": n, "CreatedAt": world["volumes"][n]["CreatedAt"],
                       "Labels": {"com.docker.compose.project": world["volumes"][n].get("project")}}
                      for n in args[2:] if n in world.get("volumes", {})]))
elif args[:1] == ["compose"]:
    project = flag_values("-p")[0]
    files = flag_values("-f")
    if "up" in args:
        paths = ",".join(os.path.abspath(f) for f in files)
        world["projects"] = [p for p in world.get("projects", []) if p["Name"] != project]
        world["projects"].append({"Name": project, "Status": "running(4)", "ConfigFiles": paths})
        named = args[args.index("600") + 1:]
        before = world.get("last_up") or {}
        if before.get("files") == files:            # more of the same line (Funnel's node, after the rest)
            named = [*before.get("services", []), *[s for s in named if s not in before.get("services", [])]]
        world["last_up"] = {"files": files, "services": named}
        for key in ("removed", "stopped"):           # what this up names is there and running again
            world[key] = [s for s in world.get(key, []) if s not in named]
        if os.environ.get("FAKE_RECORD"):
            world["record_at_up"] = os.path.exists(os.environ["FAKE_RECORD"])
        for name in world.get("up_volumes", []):
            world.setdefault("volumes", {}).setdefault(name, {
                "CreatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(), "project": project})
        for ref, spec in (world.get("up_images") or {}).items():
            world.setdefault("images", {}).setdefault(ref, spec)
        save()
        if world.get("up_hangs"):        # Docker that never answers: the engine's timeout ends it
            time.sleep(300)
        if world.get("up_fails"):
            print("dependency failed to start", file=sys.stderr)
            sys.exit(1)
    elif "down" in args:
        if world.get("down_fails"):
            print("Error response from daemon: a container could not be removed", file=sys.stderr)
            sys.exit(1)
        if not world.get("down_leaves"):
            # a service whose profile this down does not enable is no orphan: Compose leaves it, and its network
            taken = {c["Service"] for c in listed(files)}
            left = [c for c in listed() if c["Service"] not in taken]
            if left:
                world["removed"] = sorted({*world.get("removed", []), *taken})
                running = [c for c in left if c.get("State") == "running"]
                for p in world.get("projects", []):
                    if p["Name"] == project:
                        p["Status"] = f"running({len(running)})" if running else f"exited({len(left)})"
                print(f" Network {project}_default  Resource is still in use", file=sys.stderr)
            else:
                world["projects"] = [p for p in world.get("projects", []) if p["Name"] != project]
                for key in ("last_up", "ps", "removed", "stopped"):
                    world.pop(key, None)
            save()
    elif "start" in args:                             # the project's own containers started again, as they are
        world.pop("stopped", None)
        for p in world.get("projects", []):
            if p["Name"] == project:
                p["Status"] = "running(4)"
        save()
    elif "stop" in args or "rm" in args:
        verb = "stop" if "stop" in args else "rm"
        named = [a for a in args[args.index(verb) + 1:] if not a.startswith("-")]
        if verb == "stop" and not named:          # the project's enabled services stopped
            named = [c.get("Service") for c in listed(files)]
            still = [c for c in listed() if c.get("Service") not in named and c.get("State") == "running"]
            for p in world.get("projects", []):
                if p["Name"] == project:       # compose lists it exited once nothing of it runs
                    p["Status"] = f"running({len(still)})" if still else f"exited({len(named)})"
        stop_or_rm(verb, named)
    elif "exec" in args and "store" in args:        # the store's own-data mark (DR-125), read (DR-293)
        mark = world.get("own_mark", "f")
        if mark == "fails":
            print('service "store" is not running', file=sys.stderr)
            sys.exit(1)
        print(mark)
    elif "exec" in args and "connector-sidecar" in args:
        print(world.get("sidecar_reads", "readable"))
    elif "exec" in args and "health" in args:
        if world.get("health") is None:
            print("service not running", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"ok": True, "mode": world["health"]}))
    elif "logs" in args:
        print(world.get("logs", {}).get(args[-1], ""), end="")
    elif "ps" in args:
        for c in listed(files):
            if "ps" not in world and c["Service"] == "connector" and any("connector-dev" in f for f in files):
                c["Publishers"] = [{"URL": "127.0.0.1", "TargetPort": 8000, "PublishedPort": 7405, "Protocol": "tcp"}]
            c.setdefault("Name", f"{project}-{c.get('Service')}-1")
            c.setdefault("ID", c["Name"])
            print(json.dumps(c))
