"""The suite against the reference build, in one command (for this machine and for CI, stage L):

    python -m conformance.reference [--keep] [--report FILE]

It starts the reference build from nothing in the tests' own compose project (the settings'
compose.test_project, `pda-test` by default: its own volumes, made-up rows alone; never the live
project or your data; it refuses to start when the settings cannot say which project is the tests'
or name the live one) with the conformance override,
the made-up life replaced by the fixture, the connector on http://127.0.0.1:7405; runs the suite
against it with the controls reached by `docker compose exec`; and takes the project down again,
volumes and all (unless --keep). No settings file, deploy/.env or `PDA_*`/`COMPOSE_*` variable of
yours is read: compose runs with those taken out of its environment, so the compose files' own
defaults (the example settings) apply. It refuses to start while the tests' project has
containers (a test run in progress, say), rather than take them down; and it takes the project down
with its volumes only when its own start brought the project up (after a start that failed, the
containers alone: the volumes are kept and named). The exit status is the suite's. Standard library
only, like the suite: it runs commands, it imports nothing of the build.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parents[1]
FILES = ["compose.yaml", "compose.connector.yaml", "compose.connector-dev.yaml", "compose.conformance.yaml"]
URL = "http://127.0.0.1:7405"
SERVICES = ["gateway", "connector", "sources"]     # and what they need: the store, the fixture's load, fake mail


def clean_env() -> dict:
    """This process's environment without the variables compose would read over the env file. PDA_SETTINGS stays
    (round 2 review, infrastructure L3): every runner reads the same settings file (store/testing.py and the night
    runner honour it), and no compose file reads it."""
    return {k: v for k, v in os.environ.items()
            if k.upper() == "PDA_SETTINGS" or not k.upper().startswith(("PDA_", "COMPOSE_"))}


def network_lines() -> str:
    """The tests' `store` subnet lines of `python -m pda.settings env --test` (DR-63): never the live
    project's, which the compose file's defaults name."""
    out = subprocess.run([sys.executable, "-m", "pda.settings", "env", "--test"], cwd=REPO, capture_output=True,
                         text=True, check=True, timeout=60, env=clean_env()).stdout
    lines = [line for line in out.splitlines() if line.startswith(("PDA_STORE_SUBNET=", "PDA_STORE_GATEWAY="))]
    if len(lines) != 2:
        raise SystemExit("conformance.reference: the settings gave no tests' store subnet")
    return "\n".join(lines) + "\n"


class Refused(Exception):
    """Nothing started: the message says why."""


def projects() -> tuple[str, str]:
    """(the live project, the tests' project): the settings' compose.project and compose.test_project as
    `python -m pda.settings projects` gives them (checked there); Refused when it gives none."""
    done = subprocess.run([sys.executable, "-m", "pda.settings", "projects"], cwd=REPO, capture_output=True,
                          text=True, timeout=60, env=clean_env())
    found = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    if done.returncode != 0 or set(found) != {"project", "test_project"}:
        raise Refused(f"the settings name no tests' compose project ({(done.stderr or '').strip()[-300:]})")
    return found["project"], found["test_project"]


def test_project() -> str:
    """The tests' compose project, never the live one (round 1 review, infrastructure M2): Refused when
    the settings name none or name the live project."""
    live, tests = projects()
    if not tests or tests == live:
        raise Refused("compose.test_project is the live project; nothing started")
    return tests


test_project.__test__ = False       # not a test, whatever its name


def compose_prefix(env_file: Path, project: str) -> list[str]:
    cmd = ["docker", "compose", "-p", project, "--env-file", env_file.as_posix()]
    for name in FILES:
        cmd += ["-f", (REPO / "deploy" / name).as_posix()]
    return cmd


def with_reference(run: Callable[[str], int], keep: bool, who: str = "conformance.reference") -> int:
    """The reference build up in the tests' project from nothing, `run(controls)` against it (its exit
    status is the answer), then the project down. Refused (2, nothing run) when the settings name no
    tests' project apart from the live one, or the project already has containers. `down -v` only after
    this run's own `up` succeeded; after a failed start, `down` keeps the volumes and says so."""
    try:
        project = test_project()
    except Refused as exc:
        print(f"{who}: {exc}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "tests.env"
        env_file.write_text(network_lines(), encoding="ascii")
        prefix = compose_prefix(env_file, project)
        env = clean_env()

        def compose(*more: str, timeout: int = 900) -> None:
            subprocess.run([*prefix, "--profile", "demo", *more], cwd=REPO, check=True, timeout=timeout, env=env)

        running = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={project}"],
                                 cwd=REPO, capture_output=True, text=True, check=True, env=env).stdout.strip()
        if running:
            print(f"{who}: the {project} project has containers (a test run?); take it down first "
                  f"(docker compose -p {project} down -v)", file=sys.stderr)
            return 2
        brought_up = False
        try:
            compose("build", *SERVICES)
            compose("up", "-d", "--wait", "--wait-timeout", "300", *SERVICES)
            brought_up = True
            controls = " ".join(shlex.quote(x) for x in [*prefix, "exec", "-T", "gateway", "python", "-m", "gateway",
                                                         "conformance"])
            return run(controls)
        finally:
            if keep:
                pass
            elif brought_up:
                compose("down", "-v", "--remove-orphans")
            else:
                compose("down", "--remove-orphans")
                print(f"{who}: the start failed: its containers were removed and the {project} project's volumes "
                      f"kept (docker compose -p {project} down -v removes them)", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m conformance.reference",
                                     description="Run the conformance suite against the reference build.")
    parser.add_argument("--keep", action="store_true", help="leave the project up afterwards")
    parser.add_argument("--report", type=Path, help="the suite's report, as JSON")
    parser.add_argument("--only", help="a comma-separated list of requirements")
    args = parser.parse_args(argv)

    def suite(controls: str) -> int:
        command = [sys.executable, "-m", "conformance", "--url", URL, "--controls", controls]
        if args.report:
            command += ["--report", str(args.report)]
        if args.only:
            command += ["--only", args.only]
        return subprocess.run(command, cwd=REPO).returncode

    return with_reference(suite, args.keep)


if __name__ == "__main__":
    sys.exit(main())
