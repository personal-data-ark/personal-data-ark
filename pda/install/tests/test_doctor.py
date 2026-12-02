"""INS-23: doctor reads only and never takes a fix (docs/designs/install.md, sections 5.7 and 10; Part 9.1, DR-272,
DR-273, DR-281). Against a clone holding a problem for every area of section 5.7, with a stand-in Docker that records
each call: every finding is reported; no Docker call but reads (and, with `--containers` alone, check's item 6 inside
the running containers: the gateway's health and the node's `test -r`); no `git fetch`; every file under the clone
unchanged. And: settings serving your own data give `demo.not-demo` and nothing else; Funnel on gives
`connector.funnel-on` on every run (INS-31's last clause); the logs are counted by kind, never shown."""

from __future__ import annotations

import datetime
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from pda.install import doctor, record, tour_run
from pda.install.tests.conftest import ALL, ack, agent, codes_of
from pda.install.tests.test_secrets import TAILNET

# What doctor may ask Docker: reads alone (and `docker ps --all --filter label=...`, the node's read, DR-227).
READS = {"info", "compose version", "compose ls", "volume ls", "volume inspect", "compose ps", "inspect",
         "compose logs", "network ls", "network inspect", "system df", "ps"}
T0 = "2026-11-19T10:00:00Z"
FILES = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
         "deploy/compose.page-demo.yaml", "deploy/compose.connector-dev.yaml", "deploy/compose.funnel.yaml")
MADE_UP_LINE = "a made-up subject line from the demo, sent to someone at example.org"
LOGS = "\n".join([
    "2026-11-20T08:15:00.123456789Z Traceback (most recent call last):",
    '2026-11-20T08:15:00.123456789Z   File "x.py", line 1, in <module>',
    f"2026-11-20T08:15:00.123456789Z ValueError: {MADE_UP_LINE}",
    f"2026-11-20T09:01:00.5Z ERROR could not send {MADE_UP_LINE}",
    '2026-11-20T09:30:00Z {"refused": {"/mcp 429": 12}}',
    "2026-11-20T10:00:00Z an ordinary line",
]) + "\n"


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def _snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


def _ago(**kw) -> str:
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**kw)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def troubled(clone, docker, capsys, monkeypatch):
    """A clone with a problem in every area: Compose too old, deploy/.env stale, Funnel's key missing, the local
    model on no GPU, both connector overrides running, an untested client served, a service missing, one unhealthy,
    one restarting, one logging unbounded, one publishing beyond 127.0.0.1, errors in a log, a subnet overlapping
    another Docker network, the tour unfinished, the disk low."""
    answers = {**ALL, "machine.assistant": "model", "connect.funnel": True, "tunnel.tailnet": TAILNET,
               "tunnel.connector_hostname": "demo-mcp", "connect.clients": "claude.ai,chatgpt"}
    assert agent(capsys, "answer", *_pairs(answers), "--ack", ack(capsys, "connect.funnel"))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    env_file = clone / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8") + "PDA_SOMETHING_BY_HAND=1\n", encoding="utf-8")
    rec = record.new(clone)
    rec.volumes = {"ark-demo_store-data": T0}
    record.write(clone, rec)
    docker.set(compose="2.20.0", volumes={"ark-demo_store-data": {"CreatedAt": T0, "project": "ark-demo"}},
               projects=[{"Name": "ark-demo", "Status": "running(7)",
                          "ConfigFiles": ",".join(str((clone / f).resolve()) for f in FILES)}],
               ps=[{"Service": "gateway", "State": "running", "Health": "healthy", "Publishers": []},
                   {"Service": "connector", "State": "restarting", "Health": "", "Publishers": []},
                   {"Service": "page", "State": "running", "Health": "",
                    "Publishers": [{"URL": "0.0.0.0", "PublishedPort": 7403, "TargetPort": 8080}]},
                   {"Service": "assistant", "State": "running", "Health": "unhealthy", "Publishers": []},
                   {"Service": "assistant-ask", "State": "running", "Health": "", "Publishers": []},
                   {"Service": "connector-sidecar", "State": "running", "Health": "", "Publishers": []}],
               inspect={"assistant": {"RestartCount": 4}, "connector": {"RestartCount": 2, "ExitCode": 1},
                        "page": {"LogType": "json-file"}, "connector-sidecar": {"Created": _ago(days=3)},
                        "gateway": {"StartedAt": _ago(days=2)}},
               logs={"gateway": LOGS},
               networks=[{"Name": "ark-demo_store", "ID": "n0", "Labels": "com.docker.compose.project=ark-demo",
                          "Subnets": ["10.240.77.0/28"]},
                         {"Name": "someone-elses", "ID": "n1", "Labels": "", "Subnets": ["10.240.77.0/24"]}],
               df=[{"Type": "Images", "Size": "9GB", "Reclaimable": "1GB"}])
    state = tour_run.fresh()
    state["done"] = ["welcome"]
    tour_run.write(engine_clone(clone), state)
    monkeypatch.setattr(doctor.shutil, "disk_usage", lambda path: type("U", (), {"free": 5 * doctor.GB})())
    return clone


def engine_clone(root):
    from pda.install import engine
    return engine.Clone(root)


EVERY_AREA = {"version.compose-old", "files.env-stale", "secrets.missing", "gpu.small", "install.tied",
              "connector.both", "connector.funnel-on", "connector.untested-client", "containers.down",
              "containers.unhealthy", "containers.restarting", "logs.unbounded", "logs.errors", "ports.published",
              "networks.overlap", "tour.unfinished", "disk.low"}


@pytest.mark.parametrize("containers", [False, True], ids=["reads", "containers"])
def test_ins23_every_area_is_reported_by_reads_alone_and_nothing_changes(containers, troubled, docker, capsys,
                                                                        monkeypatch):
    ran = []
    real = subprocess.run

    def spy(argv, *a, **k):
        ran.append(list(argv) if isinstance(argv, (list, tuple)) else [argv])
        return real(argv, *a, **k)

    monkeypatch.setattr(subprocess, "run", spy)
    docker.set(health="demo", sidecar_reads="readable")
    before = _snapshot(troubled)
    start = len(docker.calls())
    env = agent(capsys, "doctor", *(["--containers"] if containers else []))
    assert env["exit"] == 1 and not env["ok"]
    found = set(codes_of(env))
    assert EVERY_AREA <= found, EVERY_AREA - found
    for f in env["findings"]:
        assert f["fix"] is None or f["fix"]["by"] in ("agent", "user")
    assert start == 0                    # the fixture asked Docker nothing: every call below is doctor's
    calls = docker.calls()
    assert docker.kinds() <= READS | ({"compose exec"} if containers else set()), docker.kinds()
    for call in calls:
        if call[0] == "compose" and "exec" in call:
            assert containers
            assert call[-3:] == ["python", "-m", "gateway", "health"][-3:] or call[-1].startswith("test -r ")
        assert not ({"up", "down", "stop", "rm", "run", "restart", "kill", "create", "prune"} & set(call)), call
    assert not any("fetch" in argv for argv in ran if argv and "git" in str(argv[0]))
    assert _snapshot(troubled) == before
    if containers:
        assert any(f["code"] == "doctor.passed" and "health" in f["message"] for f in env["findings"])


def test_ins23_errors_are_counted_by_kind_never_shown(troubled, docker, capsys):
    env = agent(capsys, "doctor")
    errors = [f for f in env["findings"] if f["code"] == "logs.errors"]
    kinds = {e["kind"]: e for e in env["data"]["errors"]}
    assert set(kinds) == {"traceback", "other"} and kinds["traceback"]["count"] == 1 and kinds["other"]["count"] == 1
    assert kinds["traceback"]["first"] == "2026-11-20T08:00Z" and kinds["other"]["last"] == "2026-11-20T09:00Z"
    assert env["data"]["refusals"] == {"gateway": 1}
    said = json.dumps(env)
    assert "made-up subject" not in said and "example.org" not in said and len(errors) == 2
    since = [c for c in docker.calls() if "logs" in c]
    assert since and all("--timestamps" in c and "--no-log-prefix" in c for c in since)


def test_the_window_is_the_last_24_hours_or_since(troubled, docker, capsys):
    env = agent(capsys, "doctor", "--since", "6")
    assert env["data"]["window"]["basis"] == "the last 6 hours"
    assert agent(capsys, "doctor", "--since", "0")["exit"] == 2
    assert agent(capsys, "doctor", "--out", "x")["exit"] == 2              # --out is the bundle's


def test_count_errors_takes_a_traceback_once_and_keeps_no_text():
    kinds, refusals = doctor.count_errors(LOGS)
    assert kinds == {"traceback": {"count": 1, "first": "2026-11-20T08:00Z", "last": "2026-11-20T08:00Z"},
                     "other": {"count": 1, "first": "2026-11-20T09:00Z", "last": "2026-11-20T09:00Z"}}
    assert refusals == 1
    more, _ = doctor.count_errors("2026-11-20T01:00:00Z FATAL:  the database system is shutting down\n"
                                  "2026-11-20T02:00:00Z CUDA error: out of memory\n"
                                  "2026-11-20T03:00:00Z backend error: invalid key: unable to validate API key\n")
    assert set(more) == {"store-fatal", "model-out-of-memory", "tailscale-key-refused"}


def test_own_data_gives_demo_not_demo_and_nothing_else(clone, docker, capsys):
    (clone / "settings.yaml").write_text("gateway:\n  mode: own\npage:\n  mode: own\n", encoding="utf-8")
    env = agent(capsys, "doctor")
    assert codes_of(env) == ["demo.not-demo"] and env["exit"] == 1
    assert docker.calls() == []
    (clone / "settings.yaml").write_text("gateway: {mode: own\n", encoding="utf-8")       # does not parse
    assert codes_of(agent(capsys, "doctor")) == ["demo.not-demo"]


def test_a_store_marked_own_gives_that_alone(clone, docker, capsys, monkeypatch):
    monkeypatch.setenv("PDA_STORE_OWN_DATA", "1")
    assert codes_of(agent(capsys, "doctor")) == ["demo.store-own"]
    assert docker.calls() == []


def test_a_pda_not_this_installs_is_never_read_further(clone, docker, capsys):
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(4)",
                          "ConfigFiles": str((clone / "deploy" / "compose.yaml").resolve())}])
    env = agent(capsys, "doctor")
    assert "install.not-ours" in codes_of(env)
    assert not {"compose ps", "compose logs", "inspect"} & docker.kinds()


def test_ins31_funnel_on_is_said_on_every_run_while_it_is_on(troubled, docker, capsys):
    for _ in range(2):
        env = agent(capsys, "doctor")
        on = [f for f in env["findings"] if f["code"] == "connector.funnel-on"]
        assert len(on) == 1 and "for 3 day(s)" in on[0]["message"]
        assert on[0]["fix"] == {"by": "agent", "run": "python -m ark.install --agent connect --off funnel"}


def test_the_mock_ais_sign_in_is_told_by_its_file_alone(clone, docker, capsys):
    pairs = _pairs({**ALL, "machine.assistant": "standin"})
    assert agent(capsys, "answer", *pairs)["exit"] == 0 and agent(capsys, "apply")["exit"] == 0
    assert "mockai.signed-out" in codes_of(agent(capsys, "doctor"))
    tokens = clone / "build" / "install" / "mock-ai" / "tokens.json"
    tokens.parent.mkdir(parents=True)
    tokens.write_text("not read by doctor", encoding="utf-8")
    assert "mockai.signed-out" not in codes_of(agent(capsys, "doctor"))


def test_a_healthy_running_demo_has_no_fail(clone, docker, capsys):
    """The stand-in's version of the design's check on the demo's running project (that check itself is a by-hand
    step: the report names it)."""
    assert agent(capsys, "answer", *_pairs(ALL))["exit"] == 0 and agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    assert agent(capsys, "start")["exit"] == 0
    env = agent(capsys, "doctor", "--containers")
    assert env["exit"] == 0 and not [f for f in env["findings"] if f["level"] == "fail"], env["findings"]


def test_untested_is_connectors_own_list():
    from connector import oauth

    assert set(doctor.UNTESTED) == {p.name for p in oauth.PROVIDERS if not p.tested}


def test_this_computers_networks_are_compared_and_never_shown(troubled, docker, capsys, monkeypatch):
    import ipaddress

    docker.set(networks=[])
    monkeypatch.setattr(doctor, "host_networks", lambda: [ipaddress.ip_network("10.240.77.0/26")])
    env = agent(capsys, "doctor")
    over = [f for f in env["findings"] if f["code"] == "networks.overlap"]
    assert over and "a network of this computer" in over[0]["message"] and "10.240.77.0/26" not in json.dumps(env)
