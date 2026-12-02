"""The line's profile on every compose call, against the real Docker Engine (final review, installer M1; DR-291).

The start's `up` passes `--profile demo` (`sources`, `fake-imap` and the made-up life's one-offs are `profiles:
[demo]`); Compose acts on a profiled service only when the call enables its profile, so a `stop` or `down` without it
leaves that service running and its network in use. This holds the engine's compose calls (`start.compose_of`, the
same function `stop`, `remove`, `reset`, `demo_or_down` and `switch_down` build theirs with) and the stand-in
(fake_docker.py) to the real thing, in the tests' project (`ark-test`) with a compose file of the test's own: two
`alpine:3.20` services (already pulled: `pull_policy: never`, nothing is pulled), one in the profile. Never `ark-demo`.

It refuses to run beside anything already in `ark-test` (another Docker test's store): its `down --remove-orphans`
would take that too. Marked `docker`: never run without the Docker Engine."""

from __future__ import annotations

import subprocess

import pytest

from pda.install import record, start
from store import testing

pytestmark = pytest.mark.docker

PROJECT = "ark-test"
COMPOSE = """services:
  plain:
    image: alpine:3.20
    pull_policy: never
    init: true
    command: ["sleep", "600"]
  profiled:
    image: alpine:3.20
    pull_policy: never
    init: true
    command: ["sleep", "600"]
    profiles: [demo]
"""


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL,
                          encoding="utf-8", errors="replace")
    assert not check or done.returncode == 0, done.stderr
    return done


def _containers() -> dict[str, str]:
    """Every container of the tests' project, by its compose service, with its state (`docker ps --all` by the
    project's label: whatever profile)."""
    done = _docker("ps", "--all", "--filter", f"label={record.LABEL}={PROJECT}", "--format", "json")
    out = {}
    for row in record._json_lines(done.stdout):
        labels = dict(kv.split("=", 1) for kv in str(row.get("Labels") or "").split(",") if "=" in kv)
        out[labels.get("com.docker.compose.service", "?")] = str(row.get("State"))
    return out


def _networks() -> list[str]:
    """The test file's own network (compose's default for the project), when it is there."""
    done = _docker("network", "ls", "--filter", f"name=^{PROJECT}_default$", "--format", "{{.Name}}")
    return [n for n in done.stdout.split() if n]


@pytest.fixture
def line(tmp_path):
    reason = testing.docker_unavailable()
    if reason:
        pytest.skip(reason)
    if _containers():
        pytest.skip(f"{PROJECT} holds containers already (another test's store): this test's down would take them")
    path = tmp_path / "compose.profiles.yaml"
    path.write_text(COMPOSE, encoding="utf-8")
    files = [str(path)]
    plain = ["compose", "-p", PROJECT, "-f", str(path)]           # the engine's calls as they were: no profile
    yield files, plain
    _docker(*start.compose_of(files, PROJECT), "down", "--remove-orphans", "--timeout", "1", check=False)


def _up(files: list[str]) -> None:
    _docker(*start.compose_of(files, PROJECT), *start.UP, "plain", "profiled")
    assert _containers() == {"plain": "running", "profiled": "running"}


def test_the_engines_stop_and_down_take_the_profiled_service_too(line):
    files, plain = line
    # the stand-in's premise, on the real thing: without the profile a stop and a down leave it running
    _up(files)
    _docker(*plain, "stop", "--timeout", "1")
    assert _containers()["profiled"] == "running"
    _docker(*plain, "down", "--remove-orphans", "--timeout", "1", check=False)    # "Resource is still in use"
    assert _containers() == {"profiled": "running"} and _networks(), "Compose took a disabled profile down"
    # the engine's calls (start.compose_of): the stop stops it, the down removes it, its network, everything
    _docker(*start.compose_of(files, PROJECT), "down", "--remove-orphans", "--timeout", "1")
    assert _containers() == {} and _networks() == []
    _up(files)
    _docker(*start.compose_of(files, PROJECT), "stop", "--timeout", "1")
    assert set(_containers().values()) == {"exited"}
    ps = _docker(*start.compose_of(files, PROJECT), "ps", "--all", "--format", "json")
    assert sorted(str(r.get("Service")) for r in record._json_lines(ps.stdout)) == ["plain", "profiled"]
    _docker(*start.compose_of(files, PROJECT), "down", "--remove-orphans", "--timeout", "1")
    assert _containers() == {} and _networks() == []
    ps = _docker(*start.compose_of(files, PROJECT), "ps", "--all", "--format", "json")
    assert record._json_lines(ps.stdout) == []
