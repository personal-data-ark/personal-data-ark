"""The suite against the reference build, in one command (for this machine and for CI, stage L):

    python -m conformance.reference [--keep] [--report FILE]

It starts the reference build from nothing in the tests' own compose project (`pda-test`: its own
volumes, made-up rows alone; never the `pda` project or your data) with the conformance override,
the made-up life replaced by the fixture, the connector on http://127.0.0.1:7405; runs the suite
against it with the controls reached by `docker compose exec`; and takes the project down again,
volumes and all (unless --keep). No settings file, deploy/.env or `PDA_*`/`COMPOSE_*` variable of
yours is read: compose runs with those taken out of its environment, so the compose files' own
defaults (the example settings) apply. It refuses to start while the `pda-test` project has
containers (a test run in progress, say), rather than take them down. The exit status is the suite's. Standard library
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

REPO = Path(__file__).resolve().parents[1]
PROJECT = "pda-test"
FILES = ["compose.yaml", "compose.connector.yaml", "compose.connector-dev.yaml", "compose.conformance.yaml"]
URL = "http://127.0.0.1:7405"
SERVICES = ["gateway", "connector", "sources"]     # and what they need: the store, the fixture's load, fake mail


def clean_env() -> dict:
    """This process's environment without the variables compose would read over the env file."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("PDA_", "COMPOSE_"))}


def network_lines() -> str:
    """The tests' `store` subnet lines of `python -m pda.settings env --test` (DR-63): never the live
    project's, which the compose file's defaults name."""
    out = subprocess.run([sys.executable, "-m", "pda.settings", "env", "--test"], cwd=REPO, capture_output=True,
                         text=True, check=True, timeout=60, env=clean_env()).stdout
    lines = [line for line in out.splitlines() if line.startswith(("PDA_STORE_SUBNET=", "PDA_STORE_GATEWAY="))]
    if len(lines) != 2:
        raise SystemExit("conformance.reference: the settings gave no tests' store subnet")
    return "\n".join(lines) + "\n"


def compose_prefix(env_file: Path) -> list[str]:
    cmd = ["docker", "compose", "-p", PROJECT, "--env-file", env_file.as_posix()]
    for name in FILES:
        cmd += ["-f", (REPO / "deploy" / name).as_posix()]
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m conformance.reference",
                                     description="Run the conformance suite against the reference build.")
    parser.add_argument("--keep", action="store_true", help="leave the project up afterwards")
    parser.add_argument("--report", type=Path, help="the suite's report, as JSON")
    parser.add_argument("--only", help="a comma-separated list of requirements")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        env_file = Path(tmp) / "empty.env"
        env_file.write_text(network_lines(), encoding="ascii")
        prefix = compose_prefix(env_file)

        env = clean_env()

        def compose(*more: str, timeout: int = 900) -> None:
            subprocess.run([*prefix, "--profile", "demo", *more], cwd=REPO, check=True, timeout=timeout, env=env)

        running = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"],
                                 cwd=REPO, capture_output=True, text=True, check=True, env=env).stdout.strip()
        if running:
            print(f"conformance.reference: the {PROJECT} project has containers (a test run?); take it down first "
                  f"(docker compose -p {PROJECT} down -v)", file=sys.stderr)
            return 2
        try:
            compose("build", *SERVICES)
            compose("up", "-d", "--wait", "--wait-timeout", "300", *SERVICES)
            controls = " ".join(shlex.quote(x) for x in [*prefix, "exec", "-T", "gateway", "python", "-m", "gateway",
                                                         "conformance"])
            suite = [sys.executable, "-m", "conformance", "--url", URL, "--controls", controls]
            if args.report:
                suite += ["--report", str(args.report)]
            if args.only:
                suite += ["--only", args.only]
            return subprocess.run(suite, cwd=REPO).returncode
        finally:
            if not args.keep:
                compose("down", "-v", "--remove-orphans")


if __name__ == "__main__":
    sys.exit(main())
