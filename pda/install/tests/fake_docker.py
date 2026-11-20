"""A stand-in for the docker command in the installer's tests (PDA_INSTALL_DOCKER, honoured only with
PDA_INSTALL_TEST=1), after redteam/tests/fake_docker.py: it runs nothing, writes each command it was given (and the
folder it was run in) to FAKE_DOCKER_LOG, and keeps "Docker's world" in the JSON file FAKE_DOCKER_WORLD:

    {"engine": true, "compose": "2.29.1", "info": "27.0.0|Docker Desktop" (docker info's version|system),
     "projects": [{"Name": "pda", "Status": "running(4)", "ConfigFiles": "<absolute paths, comma-separated>"}],
     "volumes": {"pda_store-data": {"CreatedAt": "...", "project": "pda"}},
     "health": "demo" | "own" | "unmarked" | null (no answer),
     "up_volumes": ["pda_store-data", ...],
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


def listed() -> list[dict]:
    """The project's containers as `ps` gives them: the line's services (or `ps` as the world says), less those
    removed, those stopped exited."""
    gone, stopped = set(world.get("removed", [])), set(world.get("stopped", []))
    if "ps" in world:
        out = [dict(c) for c in world["ps"]]
    else:
        out = [{"Service": s, "State": "running", "Health": "healthy", "Publishers": []}
               for s in world.get("last_up", {}).get("services", [])]
    out = [c for c in out if c.get("Service") not in gone]
    for c in out:
        if c.get("Service") in stopped:
            c.update(State="exited", Health="")
    return out


def service_of(name: str) -> str:
    """`pda-connector-sidecar-1` -> `connector-sidecar`."""
    return name.split("-", 1)[-1].rsplit("-", 1)[0]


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


if args[:1] == ["info"]:
    if world.get("engine", True) is False:
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        sys.exit(1)
    print(world.get("info", "27.0.0|Docker Desktop"))
elif args[:3] == ["compose", "version", "--short"]:
    print(world.get("compose", "2.29.1"))
elif args[:2] == ["compose", "ls"]:
    print(json.dumps(world.get("projects", [])))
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
            world["projects"] = [p for p in world.get("projects", []) if p["Name"] != project]
            for key in ("last_up", "ps", "removed", "stopped"):
                world.pop(key, None)
            save()
    elif "stop" in args or "rm" in args:
        verb = "stop" if "stop" in args else "rm"
        stop_or_rm(verb, [a for a in args[args.index(verb) + 1:] if not a.startswith("-")])
    elif "exec" in args and "connector-sidecar" in args:
        print(world.get("sidecar_reads", "readable"))
    elif "exec" in args and "health" in args:
        if world.get("health") is None:
            print("service not running", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"ok": True, "mode": world["health"]}))
    elif "ps" in args:
        for c in listed():
            if "ps" not in world and c["Service"] == "connector" and any("connector-dev" in f for f in files):
                c["Publishers"] = [{"URL": "127.0.0.1", "TargetPort": 8000, "PublishedPort": 7405, "Protocol": "tcp"}]
            print(json.dumps(c))
