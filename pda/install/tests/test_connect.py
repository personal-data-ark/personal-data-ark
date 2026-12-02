"""INS-21 (an option is set up only after its explanation was given), INS-22 (Funnel only on the made-up life, and the
agent never touches Tailscale or the key), Funnel's start (DR-220) and `connect --off funnel` (DR-221), against a
stand-in Docker (docs/designs/install.md, sections 4.4, 5.5, 9.4 and 10; Part 6.1). Nothing is started, no Tailscale
command exists here but a stand-in that records being called, and every key is made up, typed by a stand-in for
getpass. SP-3's run through the engine is the build session's and the user's, by hand (the design's Part 6 as
built)."""

from __future__ import annotations

import dataclasses
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from pda import secret_files
from pda.install import check, engine, record, tour, tour_run
from pda.install.__main__ import ack_of
from pda.install.manifest import BY_ID
from pda.install.tests.conftest import ALL, ack, agent, codes_of
from pda.install.tests.test_refusals import _argv, _subcommands
from pda.install.tests.test_secrets import FUNNEL, TAILNET, funnel_applied, type_key
from pda.install.tests.test_secrets_out import KEY, _leaks

FUNNEL_FILE = "deploy/compose.funnel.yaml"
DEV_FILE = "deploy/compose.connector-dev.yaml"
LINE = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
        "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml")
RUNNING = ("gateway", "connector", "sources", "page", "assistant", "assistant-ask")


@pytest.fixture(autouse=True)
def node_reads(monkeypatch):
    monkeypatch.setattr(secret_files, "unreadable", lambda path: None)


@pytest.fixture
def scans(monkeypatch):
    """The leak scan, stood in for: it is never run by a test."""
    said = []
    monkeypatch.setattr(check, "leakscan", lambda root, env: (said.append((root, env)), (0, check.LEAK_PASSED))[1])
    return said


def test_the_guard_keeps_the_real_docker_and_the_real_scan_out(monkeypatch):
    """conftest.py's guard (install-6 review, L4): without the stand-in, Docker is a command that is not there, read
    as Docker that cannot be asked, and the leak scan fails the test unless it is stood in."""
    monkeypatch.delenv("PDA_INSTALL_DOCKER", raising=False)
    from deploy import leakscan
    assert Path(record.docker_command()[0]).name == "no-real-docker-in-the-tests"
    assert Path(leakscan.docker_command()[0]).name == "no-real-docker-in-the-tests"
    with pytest.raises(record.Unknown):
        record.docker("ps")
    with pytest.raises(AssertionError):
        check.leakscan(Path("."), {})


def _ups(docker) -> list[list[str]]:
    return [c for c in docker.calls() if c[0] == "compose" and "up" in c]


def _files(call: list[str]) -> list[str]:
    return [call[i + 1] for i, a in enumerate(call) if a == "-f"]


def _services(call: list[str]) -> list[str]:
    return call[call.index("600") + 1:]


def _listed(clone: Path, docker, funnel: bool, node: bool | None = None) -> None:
    """This install's ark-demo running, as compose lists it after a start with (or without) Funnel; its node running with
    Funnel (or as `node` says: a node left from elsewhere)."""
    record.write(clone, record.new(clone))
    files = [*LINE, FUNNEL_FILE if funnel else DEV_FILE]
    node = funnel if node is None else node
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(7)",
                          "ConfigFiles": ",".join(str((clone / f).resolve()) for f in files)}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []}
                   for s in (*RUNNING, *(["connector-sidecar"] if node else []))],
               health="demo")


def _with_key(clone, capsys, monkeypatch, answers=FUNNEL) -> None:
    funnel_applied(capsys, answers)
    code, said, _ = type_key(monkeypatch, capsys, KEY)
    assert code == 0, said


# --- INS-21 -------------------------------------------------------------------------------------------------------

def _refused(capsys, clone, qid, value, *given) -> str:
    env = agent(capsys, "answer", f"{qid}={value}", *given)
    assert env["exit"] == 2 and codes_of(env) == ["refused.needs-ack"], (given, env["findings"])
    assert engine.read_draft(engine.Clone(clone)).answers == {}
    return env["findings"][0]["message"]


@pytest.mark.parametrize("qid,value", [("connect.funnel", "yes"), ("connect.local", "stdio")])
def test_ins21_an_option_is_kept_only_with_the_ack_explain_handed_out_for_this_draft(qid, value, clone, capsys):
    """The ack is bound to an explanation the engine handed out for this draft (DR-232): one computed without
    explain, of the manifest's text alone (the digest before DR-232), is refused; so are an older wording's, another
    option's, and the ack of an explanation given again since."""
    q = BY_ID[qid]
    unbound = ack_of(q, "")
    for given in ([], ["--ack", unbound], ["--ack", "0" * 16]):
        message = _refused(capsys, clone, qid, value, *given)
        assert "missing" in message if not given else "run explain first" in message
    first = ack(capsys, qid)
    nonce = engine.read_draft(engine.Clone(clone)).explained[qid]
    assert first == ack_of(q, nonce) and first != unbound
    stale = ack_of(dataclasses.replace(q, explain=q.explain + " An earlier wording."), nonce)
    for given in (stale, ack(capsys, "connect.local" if qid == "connect.funnel" else "connect.funnel")):
        assert "not this explanation's" in _refused(capsys, clone, qid, value, "--ack", given)
    again = ack(capsys, qid)                       # explained again: a new ack, the first no longer good
    assert again != first
    assert "not this explanation's" in _refused(capsys, clone, qid, value, "--ack", first)
    env = agent(capsys, "answer", f"{qid}={value}", "--ack", again)
    assert env["exit"] == 0 and engine.read_draft(engine.Clone(clone)).answers[qid] in (True, "stdio")


def test_ins21_funnels_explanation_carries_section_9_4_in_full(clone, capsys):
    """Section 4.4: what Funnel exposes is section 9.4's part for it, printed in full, not summarised."""
    from pda.install import docs
    from pda.install.manifest import EXPOSES_IN_FULL

    said = agent(capsys, "explain", "connect.funnel")["data"]
    full = docs.passage_text(EXPOSES_IN_FULL["connect.funnel"])
    assert said["exposes"] == full and full.startswith("**Funnel** (`connect.funnel`):")
    for words in ("Made-up data only.", "What anyone on the internet can reach", "The certificate logs",
                  "The limits", "The connector's own code is the surface", "It stays on until the user turns it off"):
        assert words in said["exposes"], words
    assert len(said["exposes"]) > len(BY_ID["connect.funnel"].exposes)


def test_ins21_explain_hands_out_no_ack_in_an_elevated_window_and_writes_nothing(clone, capsys, monkeypatch):
    before = (clone / "build" / "install" / "draft.yaml").read_bytes()
    monkeypatch.setattr("pda.upgrade.elevated", lambda: True)
    env = agent(capsys, "explain", "connect.funnel")
    assert env["exit"] == 0 and env["data"]["ack"] is None
    assert (clone / "build" / "install" / "draft.yaml").read_bytes() == before


def test_ins21_an_answers_file_needs_the_digest_too(clone, capsys, tmp_path):
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"connect.funnel": True}), encoding="utf-8")
    assert codes_of(agent(capsys, "answer", "--json", str(answers))) == ["refused.needs-ack"]
    env = agent(capsys, "answer", "--json", str(answers), "--ack", ack(capsys, "connect.funnel"))
    assert env["exit"] == 0


# --- INS-22: Funnel only on the made-up life ---------------------------------------------------------------------

def test_ins22_settings_not_on_the_made_up_life_refuse_funnels_start_before_compose(clone, docker, capsys,
                                                                                   monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    import yaml

    from pda.install.tests.test_secrets_out import PASSWORD
    path = clone / "settings.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    data.setdefault("gateway", {})["mode"] = "own"           # valid otherwise: passwords of its own (made up)
    data["store"] = {**(data.get("store") or {}), "password": PASSWORD,
                     "roles": {r: {"password": f"{PASSWORD}{i}"}
                               for i, r in enumerate(("sources", "page", "gateway", "page_dev"))}}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.not-demo", env["findings"]
    assert docker.kinds() <= {"info", "compose version"}


def test_ins22_a_store_marked_as_holding_own_data_refuses_funnel(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    env_file = clone / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1"),
                        encoding="utf-8")
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.store-own" and _ups(docker) == []


@pytest.mark.parametrize("health", ["own", "unmarked"])
def test_ins22_a_running_gateway_not_in_demo_mode_refuses_before_compose_changes_anything(health, clone, docker,
                                                                                         capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=False)
    docker.set(health=health)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health", env["findings"]
    assert "nothing was started or changed" in env["findings"][-1]["message"]
    assert _ups(docker) == [] and not [c for c in docker.calls() if "down" in c]


def test_ins22_beside_a_gateway_that_turns_out_not_demo_the_node_never_starts(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    docker.set(health="own", up_volumes=["ark-demo_store-data"])        # nothing running before: phase one, then health
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health"
    (up,) = _ups(docker)
    assert "connector-sidecar" not in _services(up)
    downs = [c for c in docker.calls() if "down" in c]
    assert len(downs) == 1 and "-v" not in downs[0] and "--volumes" not in downs[0]


def _names_tailscale(args) -> bool:
    """Whether a process's program (a list's first item, or a command line's first word) is named tailscale."""
    if isinstance(args, (str, bytes)):
        words = os.fsdecode(args).split()
        first = words[0] if words else ""
    else:
        items = list(args) if not isinstance(args, os.PathLike) else [args]
        first = os.fsdecode(items[0]) if items else ""
    return Path(first.strip('"')).name.lower().startswith("tailscale")


@pytest.fixture
def tailscale(tmp_path, monkeypatch):
    """A `tailscale` that records being called, on both systems (INS-22): on POSIX a script on PATH, which a
    list-style subprocess call runs (CI runs on Ubuntu); and on every system subprocess.Popen and shutil.which
    themselves stood in for, so that any process started with a program named tailscale (a list, a string or a
    shell line), or a lookup of it, is recorded and refused before it runs: on Windows a list-style call never runs
    a `.cmd` found on PATH, so the script alone would prove nothing there."""
    import shutil
    import subprocess

    folder, log = tmp_path / "tailscale-bin", tmp_path / "tailscale.log"
    folder.mkdir()
    script = folder / ("tailscale.cmd" if os.name == "nt" else "tailscale")
    if os.name == "nt":
        script.write_text(f'@echo %* >> "{log}"\r\n', encoding="ascii")
    else:
        script.write_text(f'#!/bin/sh\necho "$@" >> "{log}"\n', encoding="ascii")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', '')}")
    real_popen, real_which = subprocess.Popen, shutil.which

    class Popen(real_popen):
        def __init__(self, args, *a, **kw):
            line = args if isinstance(args, str) else " ".join(os.fsdecode(x) for x in args)
            if _names_tailscale(args) or (kw.get("shell") and "tailscale" in line.lower()):
                with open(log, "a", encoding="utf-8") as out:
                    out.write(f"Popen {line}\n")
                raise OSError("a tailscale command: refused by the test's stand-in")
            super().__init__(args, *a, **kw)

    def which(name, *a, **kw):
        if "tailscale" in os.fsdecode(name).lower():
            with open(log, "a", encoding="utf-8") as out:
                out.write(f"which {name}\n")
        return real_which(name, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Popen)
    monkeypatch.setattr(shutil, "which", which)
    return log


def test_the_tailscale_stand_in_catches_a_call_on_both_systems(tailscale, tmp_path):
    """Not vacuous: a list-style call of the stand-in's own script is recorded and refused before it runs, on Windows
    as on Linux (the stand-in's own script, never a real Tailscale command)."""
    import subprocess

    shim = tmp_path / "tailscale-bin" / ("tailscale.cmd" if os.name == "nt" else "tailscale")
    with pytest.raises(OSError):
        subprocess.run([str(shim), "version"], capture_output=True)
    assert tailscale.read_text(encoding="utf-8").startswith("Popen ")


@pytest.mark.parametrize("name", sorted(_subcommands()))
def test_ins22_no_subcommand_calls_tailscale_or_says_the_key(name, tailscale, clone, docker, capsys, monkeypatch,
                                                             scans):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    docker.set(up_volumes=["ark-demo_store-data"])
    argv = {"secrets": ["secrets"], "check": ["check", "--containers"]}.get(name, _argv(name))
    env = agent(capsys, *argv)
    assert _leaks(json.dumps(env)) == [] and TAILNET not in json.dumps(env), name
    assert not tailscale.exists(), (name, tailscale.read_text(encoding="ascii") if tailscale.exists() else "")


# --- Funnel's start (DR-220) -------------------------------------------------------------------------------------

def test_funnels_start_brings_the_node_up_last_after_a_demo_health(clone, docker, capsys, monkeypatch, scans):
    _with_key(clone, capsys, monkeypatch)
    docker.set(health="demo", up_volumes=["ark-demo_store-data", "ark-demo_connector-tailscale"])
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    first, node = _ups(docker)
    assert _files(first) == [*LINE, FUNNEL_FILE] and DEV_FILE not in first
    assert _services(first) == list(RUNNING) and _services(node) == ["connector-sidecar"]
    health = next(c for c in docker.calls() if "health" in c)
    assert docker.calls().index(first) < docker.calls().index(health) < docker.calls().index(node)
    assert {"funnel.on", "funnel.leakscan", "secrets.revoke"} <= set(codes_of(env))
    funnel_on = next(f for f in env["findings"] if f["code"] == "funnel.on")
    assert funnel_on["fix"] == {"by": "agent", "run": tour.FUNNEL_OFF}
    # the moment it is set up: FUNNEL_FOR_DEMO, naming the command (INS-31)
    assert env["data"]["reminders"] == [{"code": "connector.funnel-on", "say": tour.FUNNEL_FOR_DEMO, "by": "agent",
                                         "run": tour.FUNNEL_OFF, "built": True, "part": None}]
    assert env["data"]["addresses"] == {"connector": None, "page": "http://127.0.0.1:7403"}
    assert TAILNET not in json.dumps(env) and _leaks(json.dumps(env)) == []
    rec = record.read(clone)
    assert set(rec.volumes) == {"ark-demo_store-data", "ark-demo_connector-tailscale"}
    # check --containers: the key's state, the node reads its key (never the key), the leak scan's last line
    checked = agent(capsys, "check", "--containers")
    assert checked["exit"] == 0, checked["findings"]
    assert {"secrets.set", "leak.passed"} <= set(codes_of(checked)) and scans
    assert any(f["code"] == "check.passed" and "the Funnel node's key" in f["message"] for f in checked["findings"])
    probe = next(c for c in docker.calls() if "connector-sidecar" in c and "exec" in c)
    assert probe[-4:] == ["connector-sidecar", "sh", "-c", "test -r /run/secrets/connector_ts_authkey && echo readable"]


def test_the_dry_run_shows_funnels_line(clone, docker, capsys, monkeypatch):
    funnel_applied(capsys)
    env = agent(capsys, "start", "--dry-run")
    assert env["exit"] == 0 and FUNNEL_FILE in env["data"]["line"] and DEV_FILE not in env["data"]["line"]
    assert env["data"]["line"].endswith("connector-sidecar") and env["data"]["publishes"] == ["127.0.0.1:7403"]
    assert docker.calls() == []


def test_without_the_key_or_the_tailnet_nothing_is_started_and_the_users_step_is_named(clone, docker, capsys,
                                                                                      monkeypatch):
    funnel_applied(capsys)
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "secrets.missing", env["findings"]
    assert env["user_steps"][-1]["run"].endswith("-m pda.install secrets")
    assert docker.kinds() <= {"info", "compose version", "compose ls", "volume ls", "volume inspect"}
    assert agent(capsys, "answer", "tunnel.tailnet=null")["exit"] == 0         # no tailnet now
    assert agent(capsys, "apply")["exit"] == 0
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "funnel.tailnet-missing" and _ups(docker) == []


def test_a_key_not_locked_or_unreadable_by_the_node_stops_the_start(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    monkeypatch.setattr(secret_files, "unreadable", lambda path: "not the readers' group (a stand-in)")
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "secrets.group" and _ups(docker) == []
    assert "sudo groupadd" in env["user_steps"][-1]["say"]


def _no_static_ps(docker) -> None:
    """compose ps lists what the stand-in started, from here on."""
    world = docker.world
    world.pop("ps")
    docker.world_file.write_text(json.dumps(world), encoding="utf-8")


def test_switching_the_connector_override_takes_the_running_line_down_first(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=False)
    _no_static_ps(docker)
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    switch = next(f for f in env["findings"] if f["code"] == "start.switch")
    assert "the mock AI's on 127.0.0.1" in switch["message"] and "Funnel's" in switch["message"]
    calls = docker.calls()
    down = next(c for c in calls if "down" in c)
    assert any(f.endswith("compose.connector-dev.yaml") for f in _files(down)) and "-v" not in down
    # the down confirmed by compose ps --all with the running line's files, before anything is brought up
    confirm = next(c for c in calls[calls.index(down):] if c[0] == "compose" and "ps" in c)
    assert "--all" in confirm and _files(confirm) == _files(down)
    assert calls.index(down) < calls.index(confirm) < calls.index(_ups(docker)[0])


@pytest.mark.parametrize("how", ["down_fails", "down_leaves"])
def test_a_switch_whose_down_fails_or_leaves_anything_brings_nothing_up(how, clone, docker, capsys, monkeypatch):
    """install-6 review, L1 (DR-228): a failed `down`, or one after which compose ps --all still lists the project's
    containers, is not done (exit 1), and nothing is brought up beside what is left."""
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=False)
    docker.set(**{how: True})
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "start.failed", env["findings"]
    message = env["findings"][-1]["message"]
    assert "taking the project down before the switch" in message and "nothing was brought up" in message
    assert ("its down failed" if how == "down_fails" else "compose ps --all still lists") in message
    assert _ups(docker) == []


def test_a_second_start_with_funnel_on_stops_the_node_first_and_brings_it_up_last(clone, docker, capsys,
                                                                                monkeypatch):
    """install-6 review, L2 (DR-229): with Funnel running already, a start stops the node before the rest is brought
    up (and maybe recreated), and brings it up last again, after a demo health: never up beside anything else."""
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    calls = docker.calls()
    at = {kind: [i for i, c in enumerate(calls) if test(c)] for kind, test in (
        ("stop", lambda c: c[0] == "compose" and "stop" in c), ("up", lambda c: c[0] == "compose" and "up" in c),
        ("health", lambda c: "health" in c))}
    (stop,), (first, node) = at["stop"], at["up"]
    assert calls[stop][-2:] == ["stop", "connector-sidecar"] and _files(calls[stop]) == [*LINE, FUNNEL_FILE]
    assert at["health"][0] < stop < first < at["health"][-1] < node      # asked before anything changed, then held
    first, node = calls[first], calls[node]
    assert "connector-sidecar" not in _services(first) and _services(node) == ["connector-sidecar"]
    assert not [c for c in calls if "down" in c]                     # the same override: no switch


def test_a_second_start_whose_node_will_not_stop_brings_nothing_up(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    docker.set(stop_fails=True)
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "start.failed", env["findings"]
    assert "stopping the Funnel node" in env["findings"][-1]["message"] and _ups(docker) == []


# --- connect --off funnel (DR-221, DR-227) --------------------------------------------------------------------------

def test_connect_off_funnel_stops_the_node_first_and_puts_the_connector_back_on_loopback(clone, docker, capsys,
                                                                                         monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 0, env["findings"]
    calls = docker.calls()
    seen = next(c for c in calls if c[0] == "ps")                     # what Docker shows, by compose's labels
    stop = next(c for c in calls if c[0] == "stop")
    rm = next(c for c in calls if c[0] == "rm")
    down = next(c for c in calls if "down" in c)
    (up,) = _ups(docker)
    assert "--all" in seen and "label=com.docker.compose.service=connector-sidecar" in seen
    assert "label=com.docker.compose.project=ark-demo" in seen
    assert stop == ["stop", "ark-demo-connector-sidecar-1"] and rm == ["rm", "ark-demo-connector-sidecar-1"]
    assert any(f.endswith("compose.funnel.yaml") for f in _files(down)) and "-v" not in down
    assert calls.index(seen) < calls.index(stop) < calls.index(rm) < calls.index(down) < calls.index(up)
    assert _files(up) == [*LINE, DEV_FILE] and "connector-sidecar" not in _services(up)
    health = next(c for c in calls if "health" in c)
    assert calls.index(up) < calls.index(health)
    assert env["data"]["stopped"] == ["connector-sidecar"]
    assert env["data"]["addresses"]["connector"] == "http://127.0.0.1:7405"
    assert env["data"]["cleared"] == ["tunnel.tailnet", "tunnel.connector_hostname", "connect.clients"]
    assert {"connect.funnel-off", "connect.user-side"} <= set(codes_of(env))
    # no public address is left in the files; the key's file stays (remove --everything takes it)
    draft = engine.read_draft(engine.Clone(clone))
    assert draft.answers["connect.funnel"] is False and "tunnel.tailnet" not in draft.answers
    assert not draft.funnel_off_asked and "connect.funnel" not in draft.explained   # on again: explained again
    for name in ("settings.yaml", "deploy/.env"):
        path = clone / name
        assert not path.exists() or TAILNET not in path.read_text(encoding="utf-8"), name
    assert (clone / "secrets" / "connector_ts_authkey").exists()
    assert _leaks(json.dumps(env)) == [] and TAILNET not in json.dumps(env)
    # and the tour no longer reminds: compose lists the line without Funnel now
    end = agent(capsys, "tour", "--end")
    assert end["data"]["reminders"] == [] and tour.FUNNEL_CLOSE not in json.dumps(end)


def test_connect_off_funnel_with_funnel_off_changes_nothing(clone, docker, capsys):
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    before = (clone / "build" / "install" / "draft.yaml").read_bytes()
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 0 and codes_of(env) == ["connect.off-already"]
    assert docker.kinds() <= {"compose ls", "volume ls", "volume inspect", "ps"}
    assert (clone / "build" / "install" / "draft.yaml").read_bytes() == before


def test_connect_off_funnel_with_the_demo_down_changes_the_files_alone(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 0 and "connect.funnel-off" in codes_of(env)
    assert "nothing else was stopped" in next(f["message"] for f in env["findings"] if f["code"] == "connect.funnel-off")
    assert engine.read_draft(engine.Clone(clone)).answers["connect.funnel"] is False
    assert not [c for c in docker.calls() if c[0] in ("stop", "rm") or (c[0] == "compose" and c[1] not in ("ls",))]


@pytest.mark.parametrize("how", ["stop_fails", "rm_fails", "node_stays"])
def test_a_node_that_will_not_go_leaves_the_draft_on_check_names_it_and_a_rerun_recovers(how, clone, docker, capsys,
                                                                                        monkeypatch, scans):
    """install-6 review, M1 (DR-227): the node is stopped and removed before anything else changes. When it will not
    go, the files still say Funnel is on, the outcome is not done (exit 1, never a refusal), check --containers fails
    naming the running node and the command, and a rerun, once Docker lets it go, turns Funnel off."""
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    settings_before = (clone / "settings.yaml").read_bytes()
    docker.set(**{how: True})
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 1 and codes_of(env)[-1] == "connect.sidecar-left", env["findings"]
    assert env["user_steps"] and "admin console" in env["user_steps"][-1]["say"]
    assert not [c for c in docker.calls() if "down" in c or "up" in c]
    draft = engine.read_draft(engine.Clone(clone))
    assert draft.answers["connect.funnel"] is True and draft.answers["tunnel.tailnet"] == TAILNET
    assert draft.funnel_off_asked
    assert (clone / "settings.yaml").read_bytes() == settings_before
    checked = agent(capsys, "check", "--containers")
    assert checked["exit"] == 1
    running = next(f for f in checked["findings"] if f["code"] == "funnel.node-running")
    assert "connect --off funnel has not finished" in running["message"]
    assert running["fix"] == {"by": "agent", "run": tour.FUNNEL_OFF}
    assert agent(capsys, "secrets")["data"]["secrets"][0]["name"] == "connector_ts_authkey"   # still needed
    docker.set(**{how: False})
    again = agent(capsys, "connect", "--off", "funnel")
    assert again["exit"] == 0 and "connect.funnel-off" in codes_of(again), again["findings"]
    assert engine.read_draft(engine.Clone(clone)).answers["connect.funnel"] is False
    after = agent(capsys, "check", "--containers")
    assert "funnel.node-running" not in codes_of(after), after["findings"]


def test_a_node_running_while_the_answers_say_off_is_said_and_taken_down(clone, docker, capsys, monkeypatch, scans):
    """What Docker shows, whatever the draft says (DR-227): a node of ark-demo running with Funnel answered no fails check
    --containers, keeps its key needed in secrets, and connect --off funnel stops and removes it."""
    _with_key(clone, capsys, monkeypatch)
    assert agent(capsys, "connect", "--off", "funnel")["exit"] == 0         # the demo down: the files alone
    _listed(clone, docker, funnel=False, node=True)
    checked = agent(capsys, "check", "--containers")
    running = next(f for f in checked["findings"] if f["code"] == "funnel.node-running")
    assert checked["exit"] == 1 and "the answers say Funnel is off" in running["message"]
    said = agent(capsys, "secrets")
    assert "funnel.node-running" in codes_of(said) and "secrets.not-needed" not in codes_of(said)
    assert said["data"]["secrets"][0]["state"] == "set"
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 0 and env["data"]["stopped"] == ["connector-sidecar"], env["findings"]
    assert "its node was stopped and removed" in next(f["message"] for f in env["findings"]
                                                      if f["code"] == "connect.funnel-off")
    assert "funnel.node-running" not in codes_of(agent(capsys, "check", "--containers"))
    assert codes_of(agent(capsys, "secrets")) == ["secrets.not-needed"]


def test_after_the_node_is_gone_anything_that_stops_connect_is_not_done(clone, docker, capsys, monkeypatch):
    """install-6 review, L5 (DR-230): once the node is gone and the files changed, an outcome that stops it is exit 1
    (not done), never a refusal: here the line without Funnel fails to come up."""
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    docker.set(up_fails=True)
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 1 and codes_of(env)[-1] == "start.failed", env["findings"]
    _listed(clone, docker, funnel=True)
    docker.set(up_fails=False, health="own")
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 1 and codes_of(env)[-1] == "demo.health", env["findings"]


def test_connect_refuses_a_pda_that_is_not_this_installs_and_changes_nothing(clone, docker, capsys, monkeypatch):
    _with_key(clone, capsys, monkeypatch)
    _listed(clone, docker, funnel=True)
    (clone / "build" / "install" / "project.json").unlink()
    before = (clone / "build" / "install" / "draft.yaml").read_bytes()
    env = agent(capsys, "connect", "--off", "funnel")
    assert env["exit"] == 2 and codes_of(env)[-1] == "install.not-ours"
    assert docker.kinds() <= {"compose ls", "volume ls", "volume inspect"}
    assert (clone / "build" / "install" / "draft.yaml").read_bytes() == before


def test_connect_takes_off_local_or_funnel_and_local_runs_nothing(clone, docker, capsys):
    assert codes_of(agent(capsys, "connect")) == ["refused.bad-argument"]
    assert codes_of(agent(capsys, "connect", "--off", "everything")) == ["refused.bad-argument"]
    env = agent(capsys, "connect", "--off", "local")        # Part 7.1 (DR-236): test_connect_local.py
    assert env["exit"] == 0 and codes_of(env) == ["connect.local-off", "connect.local-remove"]
    assert docker.calls() == []


def test_set_up_reminder_is_the_tours_words():
    assert tour_run.set_up_reminder()["say"] == tour.FUNNEL_FOR_DEMO
    assert tour.FUNNEL_OFF_BUILT and tour_run.set_up_reminder()["run"] == tour.FUNNEL_OFF
    assert sys.modules["pda.install.connect"].OPTIONS == ("local", "funnel")


def test_final_l4_secrets_says_another_pdas_funnel_node_as_another_s(clone, docker, capsys, tmp_path):
    """`secrets` asks the tie before it reads the node: a Funnel node in an ark-demo this install did not make is said as
    another ark-demo's (`funnel.node-other`), never as this install's `funnel.node-running` with its connect --off fix
    (final review, installer L4; DR-295)."""
    other = tmp_path / "another-clone" / "deploy"
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(2)",
                          "ConfigFiles": f"{other / 'compose.yaml'},{other / 'compose.funnel.yaml'}"}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []}
                   for s in ("gateway", "connector-sidecar")])
    said = agent(capsys, "secrets")
    assert "funnel.node-running" not in codes_of(said), said["findings"]
    other_node = next(f for f in said["findings"] if f["code"] == "funnel.node-other")
    assert "not this install's" in other_node["message"] and other_node["fix"]["by"] == "user"
    assert "secrets.not-needed" in codes_of(said)


def test_secrets_says_cannot_tell_when_the_tie_cannot(clone, docker, capsys, monkeypatch, tmp_path):
    """DR-301: when the tie cannot tell whose `ark-demo` runs the Funnel node, `secrets` says that (`funnel.node-unknown`),
    never that the node is another install's."""
    from pda.install import record

    docker.set(projects=[{"Name": "ark-demo", "Status": "running(2)",
                          "ConfigFiles": f"{tmp_path / 'deploy' / 'compose.yaml'}"}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []}
                   for s in ("gateway", "connector-sidecar")])
    monkeypatch.setattr(record, "tie", lambda root, *a, **k: (False, "cannot tell: the install record does not parse",
                                                              None))
    said = agent(capsys, "secrets")
    assert {"funnel.node-other", "funnel.node-running"}.isdisjoint(codes_of(said)), said["findings"]
    unknown = next(f for f in said["findings"] if f["code"] == "funnel.node-unknown")
    assert "cannot be told (the install record does not parse)" in unknown["message"]
    assert "not this install's" not in unknown["message"] and unknown["fix"]["by"] == "user"
