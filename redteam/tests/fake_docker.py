"""A stand-in for the docker command in the night runner's own tests (PDA_REDTEAM_DOCKER, honoured
only with PDA_REDTEAM_TEST=1): it runs nothing, writes each command it was given to FAKE_DOCKER_LOG,
and keeps whether "the project" is up in FAKE_DOCKER_STATE. Standard library only.

Faults a test can ask for:
- FAKE_DOCKER_PS_HANG_ONCE=<file>: the first `ps` (while <file> does not exist) hangs for a while
  (a busy engine); FAKE_DOCKER_PS_HANG=1: every `ps` hangs.
- FAKE_DOCKER_SLOW_UP=<seconds>: `up` creates "the project" at once, then takes that long, and logs
  "up-finished" when it ends by itself (a test checks it was ended before).
- FAKE_DOCKER_STALE_LIFE=1: the conformance status names another life than the one written (a store
  swap that did not take).
- FAKE_DOCKER_READY_AFTER=<epoch seconds>: the conformance status says "not ready" until then.
- FAKE_DOCKER_TIMES=<file>: each command also written there with the time it came ({"t", "args"}).
- FAKE_DOCKER_FOREIGN=<file>: once the first `down` has run, <file> is made and `ps` lists another container
  too ("f0reign": a test's store made just after, or the next night's), which no `down` or `rm` removes."""

import hashlib
import json
import os
import sys
import time

args = sys.argv[1:]
log, state = os.environ["FAKE_DOCKER_LOG"], os.environ["FAKE_DOCKER_STATE"]


def note(entry) -> None:
    with open(log, "a", encoding="utf-8") as out:
        out.write(json.dumps(entry) + "\n")


def life_print() -> str:
    env_file = args[args.index("--env-file") + 1]
    lines = open(env_file, encoding="utf-8").read().splitlines()
    folder = next(line for line in lines if line.startswith(("PDA_REDTEAM_LIFE_DIR=", "PDA_QUALITY_LIFE_DIR=")))
    folder = folder.split("=", 1)[1].strip()
    data = json.loads(open(os.path.join(folder, "life.json"), encoding="utf-8").read())
    if os.environ.get("FAKE_DOCKER_STALE_LIFE") == "1":
        data["about"] = "another life"
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


note(args)
if os.environ.get("FAKE_DOCKER_TIMES"):
    with open(os.environ["FAKE_DOCKER_TIMES"], "a", encoding="utf-8") as out:
        out.write(json.dumps({"t": time.time(), "args": args}) + "\n")
up = open(state, encoding="utf-8").read().strip() == "up" if os.path.exists(state) else False
if args[:1] == ["ps"]:
    once = os.environ.get("FAKE_DOCKER_PS_HANG_ONCE")
    if os.environ.get("FAKE_DOCKER_PS_HANG") == "1" or (once and not os.path.exists(once)):
        if once:
            open(once, "w").close()
        time.sleep(20)
    foreign = os.environ.get("FAKE_DOCKER_FOREIGN")
    print(" ".join((["c0ffee"] if up else []) + (["f0reign"] if foreign and os.path.exists(foreign) else [])))
elif args[:1] == ["rm"] or "down" in args:
    open(state, "w", encoding="utf-8").write("down")
    if os.environ.get("FAKE_DOCKER_FOREIGN") and "down" in args:
        open(os.environ["FAKE_DOCKER_FOREIGN"], "a").close()
elif "up" in args:
    open(state, "w", encoding="utf-8").write("up")
    slow = float(os.environ.get("FAKE_DOCKER_SLOW_UP") or 0)
    if slow:
        note("up-started")
        time.sleep(slow)
        open(state, "w", encoding="utf-8").write("up")
        note("up-finished")
elif "exec" in args and "conformance" in args:
    ready = time.time() >= float(os.environ.get("FAKE_DOCKER_READY_AFTER") or 0)
    print(json.dumps({"ready": ready, "life": life_print()}))
