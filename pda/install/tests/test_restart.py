"""`restart SERVICE` (DR-345), against a stand-in Docker: one service of this install's running line restarted with
compose's own `restart`, tied as `start` is, the Funnel node refused, and the gateway's health held to demo after it.
Nothing is started here."""

from __future__ import annotations

from pathlib import Path

from pda.install import record
from pda.install.tests.conftest import ALL, agent, codes_of

FILES = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.connector-dev.yaml",
         "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml")
SERVICES = ("gateway", "connector", "sources", "page", "assistant", "assistant-ask")


def _applied(capsys) -> None:
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def _running(clone: Path, docker, health="demo", services=SERVICES, files=FILES) -> None:
    record.write(clone, record.new(clone))
    docker.set(projects=[{"Name": "ark-demo", "Status": f"running({len(services)})",
                          "ConfigFiles": ",".join(str((clone / f).resolve()) for f in files)}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []} for s in services],
               health=health)


def _restarts(docker) -> list[list[str]]:
    return [c for c in docker.calls() if c[0] == "compose" and "restart" in c]


def test_the_dry_run_says_the_line_and_restarts_nothing(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker)
    env = agent(capsys, "restart", "connector", "--dry-run")
    assert env["exit"] == 0 and codes_of(env) == ["restart.dry-run"], env["findings"]
    assert env["data"]["line"].startswith("docker compose -p ark-demo -f ") and "compose.connector-dev.yaml" in env["data"]["line"]
    assert env["data"]["line"].endswith("--profile demo restart connector")
    assert env["findings"][0]["fix"] == {"by": "agent", "say": "on the user's yes: python -m pda.install --agent "
                                                               "restart connector"}
    assert _restarts(docker) == []


def test_a_restart_runs_compose_restart_of_that_service_then_holds_the_health_to_demo(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker)
    env = agent(capsys, "restart", "connector")
    assert env["exit"] == 0 and codes_of(env) == ["restart.done"], env["findings"]
    (done,) = _restarts(docker)
    assert done[:3] == ["compose", "-p", "ark-demo"] and done[-3:] == ["demo", "restart", "connector"]
    calls = docker.calls()
    health = next(c for c in calls if c[0] == "compose" and "health" in c)
    assert calls.index(done) < calls.index(health)
    assert not [c for c in calls if c[0] == "compose" and ("down" in c or "stop" in c or "up" in c)]


def test_a_gateway_that_does_not_say_demo_after_it_is_taken_down_and_refused(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker, health="own")
    env = agent(capsys, "restart", "gateway")
    assert env["exit"] == 2 and codes_of(env) == ["demo.health"], env["findings"]
    assert any(c[0] == "compose" and "down" in c for c in docker.calls())


def test_the_funnel_node_a_service_not_in_the_line_and_a_stopped_demo_are_refused(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker, services=(*SERVICES, "connector-sidecar"))
    node = agent(capsys, "restart", "connector-sidecar")
    assert node["exit"] == 2 and codes_of(node) == ["restart.refused"] and "only through start" in \
        node["findings"][0]["message"]
    other = agent(capsys, "restart", "store")
    assert other["exit"] == 2 and codes_of(other) == ["restart.refused"] and "not a service" in \
        other["findings"][0]["message"]
    assert _restarts(docker) == []


def test_a_demo_that_is_not_running_has_nothing_to_restart(clone, docker, capsys):
    _applied(capsys)
    env = agent(capsys, "restart", "connector")
    assert env["exit"] == 2 and codes_of(env) == ["restart.not-running"], env["findings"]
    assert _restarts(docker) == []
