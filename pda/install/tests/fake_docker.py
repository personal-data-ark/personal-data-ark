"""A stand-in for the docker command in the installer's tests (PDA_INSTALL_DOCKER, honoured only with
PDA_INSTALL_TEST=1), after redteam/tests/fake_docker.py: it runs nothing, writes each command it was given (and the
folder it was run in) to FAKE_DOCKER_LOG, and keeps "Docker's world" in the JSON file FAKE_DOCKER_WORLD:

    {"engine": true, "compose": "2.29.1", "info": "27.0.0|Docker Desktop" (docker info's version|system),
     "projects": [{"Name": "pda", "Status": "running(4)", "ConfigFiles": "<absolute paths, comma-separated>"}],
     "volumes": {"pda_store-data": {"CreatedAt": "...", "project": "pda"}},
     "health": "demo" | "own" | "unmarked" | null (no answer),
     "up_volumes": ["pda_store-data", ...],
     "up_hangs": true (up makes its volumes, then never answers: the engine's timeout ends it)}

`up` lists the project from the files it was given (resolved in its folder) and makes `up_volumes` that are not
there; `down` takes the project's entry away (never a volume); `exec ... gateway health` answers `health`; `ps`
lists the line's services, running and healthy, the dev connector published on 127.0.0.1:7405 (or as `ps` says).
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


if args[:1] == ["info"]:
    if world.get("engine", True) is False:
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        sys.exit(1)
    print(world.get("info", "27.0.0|Docker Desktop"))
elif args[:3] == ["compose", "version", "--short"]:
    print(world.get("compose", "2.29.1"))
elif args[:2] == ["compose", "ls"]:
    print(json.dumps(world.get("projects", [])))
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
        world["last_up"] = {"files": files, "services": args[args.index("600") + 1:]}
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
        world["projects"] = [p for p in world.get("projects", []) if p["Name"] != project]
        save()
    elif "exec" in args and "health" in args:
        if world.get("health") is None:
            print("service not running", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"ok": True, "mode": world["health"]}))
    elif "ps" in args:
        if "ps" in world:
            print("\n".join(json.dumps(c) for c in world["ps"]))
        else:
            for service in world.get("last_up", {}).get("services", []):
                published = ([{"URL": "127.0.0.1", "TargetPort": 8000, "PublishedPort": 7405, "Protocol": "tcp"}]
                             if service == "connector" and any("connector-dev" in f for f in files) else [])
                print(json.dumps({"Service": service, "State": "running", "Health": "healthy",
                                  "Publishers": published}))
