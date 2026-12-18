"""The narrated mock AI (docs/designs/install.md, sections 8.3 and 10; the installer's Part 5.3, DR-211 to DR-213).

INS-17: the narration is the gateway's answers, unaltered, and at `summary` and `basics` counts and placeholders
alone: against a stand-in returning answers in the gateway's own shape (demo/tests/fake_ark.py), every answer's
text is in the narration byte for byte; at `summary` and `basics` the narration holds no name, address or number of
`walkthrough.made_up_people()`; the released detail shows only after the stand-in records the card's answer, once;
`--json` holds no record text at all; an answer naming a made-up person at `basics`, or at no level, fails.
(test_narrate_gateway.py holds the same against the gateway itself, on the made-up life: Docker.)
INS-18: it runs against the installer's `ark-demo` alone, through the engine's checks, with no Docker call but the tie's
reads, the gateway's health and `compose ps` (the connector's published address); the walk-through and the mock AI
make the same tool calls in the same order for S1, S2, S3 and S5 from demo/script.py, and the walk-through's calls
are pinned to the script, with every argument.
One mock AI at a time (DR-214): a second run is refused while one holds the lock, a crashed run's lock blocks
nothing, and `--last --json` (what the guide runs) opens no socket, asks Docker nothing and holds no record text.
Its tokens (DR-216): the host's own (0600 on POSIX), `--sign-out` deletes them, refreshed before a request when about
to lapse and never replayed, a lapse said as its own code; the listener (DR-215) drops an idle connection, keeps to
its deadline and never shares its port.
INS-19: its client is the dev connector's alone (connector/tests/test_demo_mock.py holds the connector's half): its
id and callback are connector/oauth.py's DEMO_MOCK, it listens on 127.0.0.1 alone, and a whole sign-in through the
connector (in this process, on ports the system picks) opens no connection but to 127.0.0.1.
No Docker, no model, no port of the demo's (7403, 7405, 7406) bound."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse, urlsplit

import anyio
import httpx
import pytest

from demo import narrate, script, walkthrough
from demo.tests.fake_ark import BASICS, HEADLINE, SUMMARY, FakeArk, FakeStack
from pda import output, secret_files
from pda.install import codes, record
from pda.install.tests.conftest import agent, clone, docker  # noqa: F401 (fixtures)
from pda.install.tests.test_tour import BASE_FILES, VOLUME, _applied, _running, _volume

REPO = Path(__file__).resolve().parents[2]
MADE_UP = walkthrough.made_up_people()
RELEASED = next(v for v in MADE_UP if "@" in v)      # a made-up contact: the detail the ticket releases
TOKEN = "mockai-marker-QZ7Y-4421-access"             # made up: never printed
CONNECTOR = "http://127.0.0.1:7499"                  # never bound: the stand-in session answers


# --- the steps, against the stand-in -------------------------------------------------------------------------------

def _user(step: str):
    """The user's side on the page, done while the mock AI waits: after it has asked once more and seen nothing."""
    counted = {"n": 0}

    def act(ark: FakeArk, tool: str, arguments: dict) -> None:
        if step == "levels" and tool == "get_details":
            counted["n"] += 1
            if counted["n"] == 3:
                ark.levels["mail"] = "basics"
        elif step == "ticket" and tool == "get_answer":
            counted["n"] += 1
            if counted["n"] == 3:
                ark.approve()
        elif step == "switch" and tool == "get_details":
            counted["n"] += 1
            if counted["n"] == 2:
                ark.switch(False)
            elif counted["n"] == 4:
                ark.switch(True)
    return act


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    """narrate against the stand-in: its checks passed (ready stood in for), signed in with a marker token."""
    from pda.install import engine

    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "ready", lambda clone: CONNECTOR)
    monkeypatch.setattr(narrate, "POLL_S", 0)
    monkeypatch.setattr(narrate, "WAIT_S", 5)
    narrate.keep_tokens(engine.Clone(root), {"access_token": TOKEN, "refresh_token": TOKEN + "-r",
                                             "expires_in": 3600})
    ark = FakeArk(released=RELEASED)
    monkeypatch.setattr(narrate, "SESSION", ark.session)
    return ark


def run(capsys, *argv) -> tuple[int, str, str]:
    code = narrate.main(list(argv))
    said = capsys.readouterr()
    return code, said.out, said.err


@pytest.mark.parametrize("step", ["levels", "ticket", "plate", "ask", "switch"])
def test_ins17_every_answer_is_narrated_byte_for_byte_and_held_back_below_full(step, stand_in, capsys, monkeypatch):
    texts = []
    real = stand_in.answer
    monkeypatch.setattr(stand_in, "answer", lambda *a: texts.append(real(*a)) or texts[-1])
    stand_in.on_call = _user(step)
    code, out, err = run(capsys, step)
    assert code == 0, out + err
    assert texts and all(text in out for text in texts), "every answer, byte for byte"
    if step == "ticket":
        assert out.count(RELEASED) == 1, "the released detail, once"
        before, _, after = out.partition(RELEASED)
        assert narrate.DO["s1.card"] in before and narrate.SAID["collected"] in after
        out = out.replace(RELEASED, "")
    assert not [v for v in MADE_UP if v.casefold() in out.casefold()], "no made-up name or contact below full"
    assert all(line.startswith(("mock AI", "gateway <-")) or any(line in t for t in texts)
               for line in out.splitlines()), "every line is the gateway's or marked as the mock AI's own"


def test_ins17_without_the_cards_answer_the_detail_never_shows(stand_in, capsys, monkeypatch):
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(narrate, "clock", lambda: next(clock))
    code, out, err = run(capsys, "ticket")
    assert code == 1 and RELEASED not in out
    assert "narrate.timeout" not in out and "was not seen within ten minutes" in out


@pytest.mark.parametrize("step", ["levels", "ticket", "plate", "ask", "switch"])
def test_ins17_json_holds_the_verdicts_and_no_record_text(step, stand_in, capsys):
    stand_in.on_call = _user(step)
    code, out, err = run(capsys, step, "--json")
    lines = out.splitlines()
    assert len(lines) == 1 and code == 0, out + err
    env = json.loads(lines[0])
    assert output.validate(env) == [] and env["exit"] == 0 and env["command"] == f"demo.narrate {step}"
    assert [f["code"] for f in env["findings"]] == ["narrate.passed"]
    data = env["data"]
    assert data["step"] == step and data["caller"] == "claude" and data["calls"]
    for call in data["calls"]:
        assert set(call) == {"id", "tool", "status", "level", "reason", "ticket", "placeholders", "contacts",
                             "made_up", "passed", "shows", "polls"}
        assert call["passed"] is True and call["id"] in script.BY_ID
    said = out + err
    for text in [*SUMMARY.values(), *BASICS.values(), HEADLINE, RELEASED, "Person A", "t-1", TOKEN,
                 narrate.script.S1_QUESTION]:
        assert text not in said, text
    assert "gateway <-" not in said and "mock AI ->" not in said


def test_the_verdicts_say_what_each_answer_showed(stand_in, capsys):
    stand_in.on_call = _user("switch")
    _, out, _ = run(capsys, "switch", "--json")
    data = json.loads(out)["data"]
    assert [(c["id"], c["status"], c["reason"]) for c in data["calls"]] == [
        ("s5.refused", "refused", "connector-off"), ("s5.answered", "ok", None)]
    assert [(w["act"], w["seen"], w["polls"]) for w in data["waits"]] == [("s5.off", True, 2), ("s5.on", True, 2)]
    stand_in.on_call = None
    stand_in.calls.clear()
    stand_in.on_call = _user("ticket")
    data = json.loads(run(capsys, "ticket", "--json")[1])["data"]
    beyond = data["calls"][0]
    assert beyond["id"] == "s1.beyond" and beyond["ticket"] is True and beyond["placeholders"] == 1
    assert beyond["contacts"] == 1 and beyond["level"] == "summary" and beyond["made_up"] == 0
    assert [c["status"] for c in data["calls"][1:]] == ["waiting", "released", "collected"]


def test_a_change_never_seen_ends_the_step_after_its_wait_and_says_so(stand_in, capsys, monkeypatch):
    clock = iter(range(0, 10_000, 100))
    monkeypatch.setattr(narrate, "clock", lambda: next(clock))
    code, out, _ = run(capsys, "levels", "--json")
    env = json.loads(out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.timeout"]
    assert env["data"]["waits"][-1]["seen"] is False
    assert all(t == "get_details" for _, t, _ in stand_in.calls)        # it asked; it never acted


def test_not_signed_in_asks_nothing(stand_in, capsys):
    narrate.tokens_path(_clone()).unlink()
    code, out, _ = run(capsys, "levels", "--json")
    assert code == 1 and [f["code"] for f in json.loads(out)["findings"]] == ["narrate.signed-out"]
    assert stand_in.calls == []


def _clone():
    from pda.install import engine
    return engine.Clone(narrate.ROOT)


def test_its_tokens_are_kept_locked_in_its_own_folder_and_never_printed(stand_in, capsys):
    path = narrate.tokens_path(_clone())
    assert path.parent == narrate.ROOT / "build" / "install" / "mock-ai"
    assert narrate.read_tokens(_clone())["access_token"] == TOKEN
    # locked: no other account may change the file or its folder, nor read them (Windows: its own access list, no
    # inherited entry; POSIX: 0600 and 0700, the host's own, never the containers' group)
    for each in (path, path.parent):
        assert secret_files.problems(each) == [] and secret_files._loose(each) is None, each
    if not secret_files.WINDOWS:
        assert (path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777) == (0o600, 0o700)
    for argv in (["levels"], ["plate", "--json"], ["ask"], ["ask", "--json"]):
        stand_in.on_call = _user(argv[0])
        _, out, err = run(capsys, *argv)
        assert TOKEN not in out + err and TOKEN[:6] not in out + err


def test_the_exit_codes_are_the_documented_ones(stand_in, capsys, monkeypatch):
    from pda.install.tests.test_output import documented

    seen = set()
    stand_in.on_call = _user("plate")
    seen.add(run(capsys, "plate", "--json")[0])
    narrate.tokens_path(_clone()).unlink()
    seen.add(run(capsys, "plate", "--json")[0])

    def refused(clone):
        from pda.install import engine
        raise engine.Refusal("narrate.no-mock-ai")
    monkeypatch.setattr(narrate, "ready", refused)
    seen.add(run(capsys, "plate", "--json")[0])
    assert seen == documented()["demo.narrate STEP"] == {0, 1, 2}
    # --last exits as the run it reports (here 2, refused), 1 with none, 0 after a pass
    last = {run(capsys, "--last", "--json")[0]}
    monkeypatch.setattr(narrate, "ready", lambda clone: CONNECTOR)
    narrate.keep_tokens(_clone(), {"access_token": TOKEN, "expires_in": 3600})
    stand_in.on_call = _user("plate")
    run(capsys, "plate", "--json")
    last.add(run(capsys, "--last", "--json")[0])
    (narrate.ROOT / "build" / "install" / "mock-ai" / "last.json").unlink()
    last.add(run(capsys, "--last", "--json")[0])
    assert last == documented()["demo.narrate --last"] == {0, 1, 2}
    out = {run(capsys, "--sign-out", "--json")[0]}
    with narrate.one_at_a_time(_clone(), "plate"):
        out.add(run(capsys, "--sign-out", "--json")[0])
    assert out == documented()["demo.narrate --sign-out"] == {0, 2}


def test_every_code_it_gives_is_registered_and_documented():
    import inspect
    import re as _re
    found = set(_re.findall(r'"(narrate\.[a-z-]+)"', inspect.getsource(narrate)))
    assert found and found <= set(codes.REGISTRY)
    assert {c for c in codes.REGISTRY if c.startswith("narrate.")} == found


# --- INS-18: the same calls as the walk-through ------------------------------------------------------------------

def _walkthrough_calls() -> dict[str, list]:
    from conformance.checks import Fixture

    fx = Fixture(REPO / "conformance" / "fixture" / "life.json")
    ark = FakeArk(levels={"mail": "basics"})
    steps = walkthrough.Steps(set(walkthrough.WALKED))
    with pytest.MonkeyPatch.context() as m:
        m.setattr(walkthrough.wire, "Session", ark.session)
        anyio.run(walkthrough.caller_side, FakeStack(ark), steps, fx, "made-up")
    assert steps.passed() and len(steps.rows) == 10
    out, i = {}, 0
    for scenario in walkthrough.WALKED:
        n = len(script.calls(scenario))
        out[scenario] = [(t, {k: v for k, v in a.items() if k != "period"}) for _, t, a in ark.calls[i:i + n]]
        i += n
    assert i == len(ark.calls)
    return out


def test_ins18_the_walkthrough_and_the_mock_ai_make_the_same_calls_in_the_same_order(stand_in, capsys):
    walked = _walkthrough_calls()
    capsys.readouterr()                                    # the walk-through's own rows
    narrated: dict[str, list] = {}
    # the tour's steps, each scenario's in the script's order (S1: its words, then its detail)
    for scenario, steps in (("S1", ("ask", "ticket")), ("S2", ("levels",)), ("S3", ("plate",)),
                            ("S5", ("switch",))):
        for step in steps:
            stand_in.calls.clear()
            stand_in.on_call = _user(step)
            data = json.loads(run(capsys, step, "--json")[1])["data"]
            sent = [(t, a) for _, t, a in stand_in.calls]
            # the polls are the next call, asked again until its answer shows the user's change
            expanded = [(script.BY_ID[c["id"]].tool, c["id"]) for c in data["calls"] for _ in range(c["polls"])]
            assert [t for t, _ in sent] == [t for t, _ in expanded], (step, sent)
            for (tool, arguments), (_, step_id) in zip(sent, expanded):
                expected = script.BY_ID[step_id].arguments({"s1.beyond": "t-1"})
                assert arguments == expected, (step_id, arguments)
            narrated.setdefault(scenario, []).extend(
                (script.BY_ID[c["id"]].tool, script.BY_ID[c["id"]].arguments({"s1.beyond": "t-1"}))
                for c in data["calls"])
    for scenario in ("S1", "S2", "S3", "S5"):
        assert narrated[scenario] == walked[scenario], scenario
        assert [t for t, _ in walked[scenario]] == [c.tool for c in script.calls(scenario)]


def test_ins18_the_mock_ais_steps_are_the_scripts_and_the_tours():
    from pda.install import tour

    assert narrate.STEPS == tour.NARRATE_STEPS
    walked = [i for ids in narrate.WALKS.values() for i in ids]
    assert sorted(walked) == sorted(script.BY_ID) and len(walked) == len(set(walked))
    for step, ids in narrate.WALKS.items():
        assert len({script.scenario_of(i) for i in ids}) == 1, step
        for i, step_id in enumerate(ids):
            item = script.BY_ID[step_id]
            if isinstance(item, script.Act) and item.seen:
                assert isinstance(script.BY_ID[ids[i + 1]], script.Call), "a wait is seen in the next call"
    assert script.PURPOSE == walkthrough.PURPOSE and script.S1_QUESTION == walkthrough.S1_QUESTION
    assert script.ERRAND == walkthrough.ERRAND


# --- INS-18: the installer's ark-demo alone -------------------------------------------------------------------------------

@pytest.fixture
def demo(clone, docker, capsys, monkeypatch):     # noqa: F811
    """This install's demo, running with the mock AI's connector, its gateway in demo mode (the stand-in Docker)."""
    _applied(capsys)
    _running(clone, docker)
    docker.set(health="demo", ps=_ps())
    monkeypatch.setattr(narrate, "ROOT", clone)
    return clone


def _ps(*published: tuple[str, int]) -> list[dict]:
    """`compose ps` of the line: every service running, the connector publishing `published` (127.0.0.1:7405)."""
    from pda.install.tests.test_tour import SERVICES

    published = published or (("127.0.0.1", 7405),)
    return [{"Service": s, "State": "running", "Health": "",
             "Publishers": [{"URL": u, "TargetPort": 7440, "PublishedPort": p, "Protocol": "tcp"} for u, p in published]
             if s == "connector" else []} for s in SERVICES]


READS = {"compose ls", "volume ls", "volume inspect", "compose exec", "compose ps"}


def _refused(capsys, docker, code: str, exit: int = 2) -> dict:
    out = run(capsys, "levels", "--json")[1]
    env = json.loads(out)
    assert env["exit"] == exit and [f["code"] for f in env["findings"]] == [code], env["findings"]
    assert output.validate(env) == []
    kinds = docker.kinds()
    assert kinds <= READS, kinds
    for args in docker.calls():
        if "exec" in args:
            assert args[args.index("exec"):] == ["exec", "-T", "gateway", "python", "-m", "gateway", "health"]
            assert args[:3] == ["compose", "-p", "ark-demo"]
        if "ps" in args:
            assert args[:3] == ["compose", "-p", "ark-demo"] and args[args.index("ps"):] == ["ps", "--all", "--format",
                                                                                         "json"]
    return env


def test_ins18_this_installs_demo_is_ready_and_only_read(demo, docker):
    from pda.install import engine

    assert narrate.ready(engine.Clone(demo)) == "http://127.0.0.1:7405"
    assert docker.kinds() <= READS and "compose ps" in docker.kinds()


def test_l7_the_address_is_the_running_connectors_and_on_loopback_alone(demo, docker, capsys):
    from pda.install import engine

    docker.set(ps=_ps(("127.0.0.1", 7466)))              # published elsewhere than the settings say: what runs wins
    assert narrate.ready(engine.Clone(demo)) == "http://127.0.0.1:7466"
    for published in ((("0.0.0.0", 7405),), (("127.0.0.1", 7405), ("0.0.0.0", 7405)), ()):
        docker.set(ps=_ps(*published) if published else [{**c, "Publishers": []} for c in _ps()])
        env = _refused(capsys, docker, "narrate.connector-address")
        assert ("nothing" if not published else "0.0.0.0:7405") in env["findings"][0]["message"]


@pytest.mark.parametrize("case", ["no-record", "another-folder", "a-record-of-another-clone", "unrecorded-volume",
                                  "made-again"])
def test_ins18_a_pda_that_is_not_this_installs_is_refused(case, clone, docker, capsys, tmp_path, monkeypatch):  # noqa: F811
    _applied(capsys)
    monkeypatch.setattr(narrate, "ROOT", clone)
    docker.set(health="demo")
    if case == "no-record":
        _running(clone, docker, with_record=False)
    elif case == "another-folder":
        _running(clone, docker, folder=tmp_path / "elsewhere")
    elif case == "a-record-of-another-clone":
        _running(clone, docker)
        record.write(clone, record.new(tmp_path / "another-clone"))
    else:
        _running(clone, docker)
        _volume(clone, docker, recorded=case == "made-again", created="2026-11-19T08:00:00Z")
    _refused(capsys, docker, "install.not-ours")
    assert "compose exec" not in docker.kinds(), "the gateway of an ark-demo not this install's is never asked"


def test_ins18_docker_that_cannot_be_asked_is_a_refusal(demo, docker, capsys):
    docker.world_file.write_text("not json", encoding="utf-8")       # the stand-in fails every call
    env = json.loads(run(capsys, "levels", "--json")[1])
    assert env["exit"] == 2 and [f["code"] for f in env["findings"]] == ["install.unknown"]


def test_ins18_the_tests_project_is_refused_by_name(demo, docker, capsys):
    settings = demo / "settings.yaml"
    import re
    text = settings.read_text(encoding="utf-8") if settings.exists() else ""
    text = re.sub(r"(?ms)^compose:\n(?:  .*\n)*", "", text)       # the settings' compose block, said again below
    settings.write_text(text + "compose:\n  project: ark-test\n  test_project: pda-other\n", encoding="utf-8")
    env = json.loads(run(capsys, "levels", "--json")[1])
    # pda.settings itself refuses a live project named ark-test (DR-80): refused before Docker is asked
    assert env["exit"] == 2 and [f["code"] for f in env["findings"]] == ["settings.invalid"]
    assert "ark-test" in env["findings"][0]["message"]
    assert docker.calls() == []
    ours, why, _ = record.tie(demo, project="ark-test")
    assert not ours and why == "the tests' project"


def test_ins18_settings_on_own_data_or_a_marked_store_are_refused(demo, docker, capsys, monkeypatch):
    monkeypatch.setenv("PDA_STORE_OWN_DATA", "1")
    _refused(capsys, docker, "demo.store-own")
    monkeypatch.delenv("PDA_STORE_OWN_DATA")
    env_file = demo / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1"),
                        encoding="utf-8")
    _refused(capsys, docker, "demo.store-own")
    (demo / "settings.yaml").write_text("gateway:\n  mode: own\npage:\n  mode: own\n", encoding="utf-8")
    env = json.loads(run(capsys, "levels", "--json")[1])
    assert env["exit"] == 2 and env["findings"][-1]["code"] in ("demo.not-demo", "settings.invalid")
    assert docker.calls() == [], "refused before Docker is asked"


@pytest.mark.parametrize("health", ["own", "unmarked", None])
def test_ins18_a_gateway_whose_health_is_not_demo_is_refused(demo, docker, capsys, health):
    docker.set(health=health)
    env = _refused(capsys, docker, "demo.health")
    assert "compose exec" in docker.kinds()


def test_ins18_without_the_mock_ais_connector_or_with_funnel_it_asks_nothing(demo, docker, capsys):
    files = [f for f in BASE_FILES if "connector-dev" not in f]
    _running(demo, docker, files=files)
    _refused(capsys, docker, "narrate.no-mock-ai")
    _running(demo, docker, files=files, funnel=True)
    _refused(capsys, docker, "narrate.funnel")
    assert "compose exec" not in docker.kinds()


def test_ins18_a_demo_not_running_is_said(demo, docker, capsys):
    docker.set(projects=[])
    _refused(capsys, docker, "narrate.demo-down", exit=1)


def test_ins18_it_never_reads_the_page_or_drives_docker_beyond_its_reads(demo, docker, capsys, monkeypatch):
    """Once ready, a step's requests are the MCP session's alone (stood in for here), and Docker's calls the reads."""
    ark = FakeArk(released=RELEASED)
    ark.on_call = _user("switch")
    monkeypatch.setattr(narrate, "SESSION", ark.session)
    monkeypatch.setattr(narrate, "POLL_S", 0)
    from pda.install import engine
    narrate.keep_tokens(engine.Clone(demo), {"access_token": TOKEN, "expires_in": 3600})
    code, out, _ = run(capsys, "switch", "--json")
    assert code == 0, out
    assert ark.page_calls == [] and docker.kinds() <= READS


# --- INS-19: its client, its callback, loopback alone ----------------------------------------------------------------

def test_ins19_its_client_and_callback_are_the_dev_connectors_demo_mock():
    from connector.oauth import DEMO_MOCK, PROVIDERS

    assert narrate.CLIENT_ID in DEMO_MOCK.client_ids and DEMO_MOCK.callbacks == (narrate.CALLBACK,)
    assert DEMO_MOCK not in PROVIDERS
    where = urlsplit(narrate.CALLBACK)
    assert (where.hostname, where.port, where.path) == ("127.0.0.1", 7406, "/ark-demo/callback")


def test_ins19_its_listener_is_on_loopback_alone(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(narrate, "CALLBACK", f"http://127.0.0.1:{port}/ark-demo/callback")
    server = narrate.listen("st")
    try:
        assert server.server_address == ("127.0.0.1", port)
    finally:
        server.server_close()


def test_ins19_a_whole_sign_in_reaches_127_0_0_1_alone(tmp_path, monkeypatch, capsys):
    """The sign-in for real, against the connector in this process (its gateway stood in for, connector/tests'
    FakeLink), the browser and the user's taps played by a thread: every host it looks up or connects to is
    127.0.0.1, the code comes back to its listener, the tokens are kept, and the connector's tools are listed."""
    from connector.oauth import DEMO_MOCK, Provider
    from connector.tests.conftest import Running
    from pda.install import engine

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    callback = f"http://127.0.0.1:{port}/ark-demo/callback"
    mock = Provider(name=DEMO_MOCK.name, client_ids=DEMO_MOCK.client_ids, callbacks=(callback,), demo=True)
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "CALLBACK", callback)
    monkeypatch.setattr(narrate, "WAIT_S", 30)
    hosts = []
    real_getaddrinfo, real_connect = socket.getaddrinfo, socket.socket.connect

    def getaddrinfo(host, *a, **k):
        hosts.append(host)
        return real_getaddrinfo(host, *a, **k)

    def connect(self, address):
        hosts.append(address[0] if isinstance(address, tuple) else address)
        return real_connect(self, address)

    with Running(tmp_path / "connector", providers=(*__import__("connector.oauth").oauth.PROVIDERS, mock)) as r:
        monkeypatch.setattr(narrate, "ready", lambda clone: r.public)
        done = {}

        def browser(address: str) -> bool:
            def taps():
                with httpx.Client(follow_redirects=False, timeout=30, trust_env=False) as b:
                    query = {k: v[0] for k, v in parse_qs(urlparse(address).query).items()}
                    first = b.get(address)                               # no pairing code yet: the form
                    assert "/authorize/pair?" in first.headers["location"]
                    wait = b.post(r.public + "/authorize", data={**query, "pairing": r.link.pairing})
                    r.link.cards[r.link.consents[-1]["card"]] = "approved"   # the user's Allow, on the page
                    location = wait.headers["location"]
                    back = b.get(location if location.startswith("http") else r.public + location)
                    done["landed"] = b.get(back.headers["location"]).status_code
            threading.Thread(target=taps, daemon=True).start()
            return True

        monkeypatch.setattr(narrate.webbrowser, "open", browser)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr(socket.socket, "connect", connect)
        code, out, err = run(capsys, "sign-in", "--json")
        monkeypatch.setattr(socket, "getaddrinfo", real_getaddrinfo)
        monkeypatch.setattr(socket.socket, "connect", real_connect)
        env = json.loads(out)
        assert code == 0, env["findings"]
        assert env["data"]["signed_in"] is True and env["data"]["tools"] == 3 and done["landed"] == 200
        card = r.link.consents[-1]
        assert card["client"] == narrate.CLIENT_ID and card["redirect"] == callback and card["caller"] == "claude"
        kept = narrate.read_tokens(engine.Clone(root))
        assert r.store.token(kept["access_token"], "access")["caller"] == "claude"
        assert kept["access_token"] not in out + err and kept["refresh_token"] not in out + err
        # a token about to lapse is refreshed, and the new pair kept
        path = narrate.tokens_path(engine.Clone(root))
        old = json.loads(path.read_text(encoding="ascii"))
        narrate.keep_tokens(engine.Clone(root), {**old, "expires_in": 0})
        from conformance import wire
        fresh = narrate.access_token(wire.Raw(wire.Pace()), r.public, engine.Clone(root))
        assert fresh and fresh != old["access_token"] and r.store.token(fresh, "access")["caller"] == "claude"
    assert hosts and set(hosts) <= {"127.0.0.1"}, set(hosts)


def test_ins19_a_refused_sign_in_is_said_and_keeps_nothing(tmp_path, monkeypatch, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    callback = f"http://127.0.0.1:{port}/ark-demo/callback"
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "CALLBACK", callback)
    monkeypatch.setattr(narrate, "WAIT_S", 30)
    monkeypatch.setattr(narrate, "ready", lambda clone: CONNECTOR)

    def browser(address: str) -> bool:
        state = parse_qs(urlparse(address).query)["state"][0]

        def back():
            time.sleep(0.2)
            with httpx.Client(trust_env=False, timeout=10) as b:
                assert b.get(callback.replace("/ark-demo/callback", "/elsewhere"), params={"state": state}).status_code == 404
                assert b.get(callback, params={"state": "not-this-one", "code": "x"}).status_code == 404
                b.get(callback, params={"state": state, "error": "access_denied"})
        threading.Thread(target=back, daemon=True).start()
        return True

    monkeypatch.setattr(narrate.webbrowser, "open", browser)
    code, out, _ = run(capsys, "sign-in", "--json")
    env = json.loads(out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.declined"]
    from pda.install import engine
    assert narrate.read_tokens(engine.Clone(root)) is None


# --- INS-17: the check itself fails an answer that names a made-up person below full (L3) ---------------------------

@pytest.mark.parametrize("level", ["basics", None])
def test_ins17_a_made_up_person_at_basics_or_at_no_level_fails(level, stand_in, capsys, monkeypatch):
    """The stand-in answers `plate` naming a made-up person, at `basics` or with no level in its footer: the step
    fails (`narrate.failed`), whether the footer names the level or not (fail closed)."""
    from demo.tests import fake_ark

    named = next(v for v in MADE_UP if "@" not in v and not any(ch.isdigit() for ch in v))
    real = stand_in.answer

    def answer(caller, tool, arguments):
        text = real(caller, tool, arguments)
        body, _, _ = text.rpartition("\n" + fake_ark.words.FOOTER_LINE + "\n")
        fields = {"status": "ok", "contract": f"{caller}@1", **({"level": level} if level else {})}
        return f"{body}\n- 2 errands for {named}\n" + fake_ark.footer(**fields)
    monkeypatch.setattr(stand_in, "answer", answer)
    code, out, _ = run(capsys, "plate", "--json")
    env = json.loads(out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.failed"], env["findings"]
    call = env["data"]["calls"][0]
    assert call["made_up"] >= 1 and call["passed"] is False and call["level"] == level
    assert named not in out


def test_ins17_the_same_answer_without_the_name_passes(stand_in, capsys):
    stand_in.on_call = _user("plate")
    code, out, _ = run(capsys, "plate", "--json")
    assert code == 0 and json.loads(out)["data"]["calls"][0]["made_up"] == 0


# --- INS-18: the walk-through's calls, pinned to demo/script.py ------------------------------------------------------

def test_ins18_the_walkthroughs_calls_are_the_scripts_with_every_argument_in_order():
    """Every call the walk-through sends for S1, S2, S3 and S5, against the stand-in: exactly the script's, in its
    order, each argument named and in the order sent, `period` (the conformance fixture's) among them."""
    from conformance.checks import Fixture

    fx = Fixture(REPO / "conformance" / "fixture" / "life.json")
    ark = FakeArk(levels={"mail": "basics"})
    steps = walkthrough.Steps(set(walkthrough.WALKED))
    with pytest.MonkeyPatch.context() as m:
        m.setattr(walkthrough.wire, "Session", ark.session)
        anyio.run(walkthrough.caller_side, FakeStack(ark), steps, fx, "made-up")
    purpose, period = ("purpose", script.PURPOSE), ("period", fx.period)
    pinned = [
        ("ask", [("question", script.S1_QUESTION), purpose]),                                  # S1
        ("get_details", [("domain", "mail"), purpose, period, ("level", "full")]),
        ("get_answer", [("ticket", "t-1")]),
        ("get_answer", [("ticket", "t-1")]),
        ("get_answer", [("ticket", "t-1")]),
        ("get_details", [("domain", "mail"), purpose, period]),                                 # S2
        ("get_details", [("domain", "mail"), purpose, period]),
        ("get_details", [("domain", "errands"), purpose, period]),                              # S3
        ("get_details", [("domain", "calendar"), purpose, period]),                             # S5
        ("get_details", [("domain", "calendar"), purpose, period]),
    ]
    sent = [(tool, list(arguments.items())) for _, tool, arguments in ark.calls]
    assert sent == pinned
    # and the pinned list is the script's own calls, scenario by scenario
    assert [t for t, _ in pinned] == [c.tool for s in walkthrough.WALKED for c in script.calls(s)]
    assert set(walkthrough.WALKED) == {"S1", "S2", "S3", "S5"}


# --- one mock AI at a time, and the guide's read of its verdicts (DR-214) ----------------------------------------------

_HOLD = """
import sys
from pathlib import Path
from demo import narrate
from pda.install import engine
with narrate.one_at_a_time(engine.Clone(Path(sys.argv[1])), sys.argv[2]):
    print("held", flush=True)
    sys.stdin.read()
"""


def _holding(root: Path, step: str) -> subprocess.Popen:
    """Another process holding the lock for `step`, as a window running that step would."""
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    proc = subprocess.Popen([sys.executable, "-c", _HOLD, str(root), step], cwd=REPO, env=env, text=True,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdout.readline().strip() == "held"
    return proc


def test_a_second_mock_ai_is_refused_while_one_runs_and_a_crashed_one_blocks_nothing(stand_in, capsys):
    proc = _holding(narrate.ROOT, "ticket")
    try:
        code, out, _ = run(capsys, "levels", "--json")
        env = json.loads(out)
        assert code == 2 and env["exit"] == 2 and [f["code"] for f in env["findings"]] == ["narrate.running"]
        assert "ticket" in env["findings"][0]["message"] and output.validate(env) == []
        assert stand_in.calls == [], "the second run asked nothing"
        assert run(capsys, "--sign-out", "--json")[0] == 2 and narrate.read_tokens(_clone()) is not None
    finally:
        proc.kill()                                       # the window's run, crashed: nothing let the lock go
        proc.wait(timeout=30)
    # the operating system lets a dead process's lock go (Windows: within moments of its end)
    deadline = time.monotonic() + 15
    while narrate.running(_clone()) is not None and time.monotonic() < deadline:
        time.sleep(0.1)
    assert narrate.running(_clone()) is None
    stand_in.on_call = _user("levels")
    code, out, _ = run(capsys, "levels", "--json")
    assert code == 0, out


def test_a_second_mock_ai_is_refused_in_the_same_process_too(stand_in, capsys):
    with narrate.one_at_a_time(_clone(), "switch"):
        code, out, _ = run(capsys, "plate")
        assert code == 2 and stand_in.calls == []
        with pytest.raises(narrate.Held) as held:
            with narrate.one_at_a_time(_clone(), "plate"):
                pass
        assert held.value.step == "switch" and narrate.running(_clone()) == "switch"
    assert narrate.running(_clone()) is None


def _no_way_out(monkeypatch):
    """No socket may connect or be looked up, no process start, and the readiness checks may not run."""
    def refused(*a, **k):
        raise AssertionError("--last opened a connection or ran something")
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refused)
    for target, name in ((socket, "getaddrinfo"), (socket, "create_connection"), (subprocess, "Popen"),
                         (subprocess, "run"), (narrate, "ready"), (narrate, "run"), (narrate.webbrowser, "open")):
        monkeypatch.setattr(target, name, refused)


def test_the_guide_reads_the_windows_verdicts_with_last_and_runs_nothing(stand_in, capsys, monkeypatch):
    stand_in.on_call = _user("ticket")
    code, window, _ = run(capsys, "ticket")                 # the user's window
    assert code == 0 and RELEASED in window
    calls = list(stand_in.calls)
    _no_way_out(monkeypatch)
    code, out, err = run(capsys, "--last", "--json")
    env = json.loads(out)
    assert code == 0 and env["exit"] == 0 and output.validate(env) == [] and env["command"] == "demo.narrate --last"
    assert [f["code"] for f in env["findings"]] == ["narrate.passed"]
    data = env["data"]
    assert data["last"] is True and data["step"] == "ticket" and [c["id"] for c in data["calls"]] == [
        "s1.beyond", "s1.waiting", "s1.released", "s1.collected"]
    assert stand_in.calls == calls, "nothing asked again"
    kept = (narrate.ROOT / "build" / "install" / "mock-ai" / "last.json").read_text(encoding="ascii")
    for text in [*SUMMARY.values(), *BASICS.values(), HEADLINE, RELEASED, "Person A", "t-1", TOKEN,
                 TOKEN + "-r", script.S1_QUESTION, *MADE_UP]:
        assert text not in out + err and text not in kept, text


def test_last_says_a_step_still_running_one_interrupted_and_none(stand_in, capsys, monkeypatch):
    _no_way_out(monkeypatch)
    env = json.loads(run(capsys, "--last", "--json")[1])
    assert env["exit"] == 1 and [f["code"] for f in env["findings"]] == ["narrate.no-last"]
    narrate.keep_last(_clone(), "switch", "running")
    with narrate.one_at_a_time(_clone(), "switch"):
        env = json.loads(run(capsys, "--last", "--json")[1])
        assert env["exit"] == 1 and [f["code"] for f in env["findings"]] == ["narrate.in-progress"]
        assert env["findings"][0]["level"] == "info" and "switch" in env["findings"][0]["message"]
    env = json.loads(run(capsys, "--last", "--json")[1])      # its run ended without its verdicts: crashed
    assert env["exit"] == 1 and [f["code"] for f in env["findings"]] == ["narrate.interrupted"]
    path = narrate.ROOT / "build" / "install" / "mock-ai" / "last.json"
    secret_files.write(path, json.dumps({"format": 1, "step": "plate", "state": "done", "at": 0,
                                         "findings": [["no.such-code", {}]], "data": {}, "exit": 0}), shared=False)
    env = json.loads(run(capsys, "--last", "--json")[1])
    assert env["exit"] == 1 and [f["code"] for f in env["findings"]] == ["narrate.no-last"]


def test_a_refused_step_leaves_its_refusal_as_the_last_verdicts(stand_in, capsys, monkeypatch):
    stand_in.on_call = _user("plate")
    assert run(capsys, "plate")[0] == 0

    def refused(clone):
        from pda.install import engine
        raise engine.Refusal("narrate.funnel")
    monkeypatch.setattr(narrate, "ready", refused)
    assert run(capsys, "plate")[0] == 2
    env = json.loads(run(capsys, "--last", "--json")[1])
    assert env["exit"] == 2 and [f["code"] for f in env["findings"]] == ["narrate.funnel"]


# --- its tokens: the host's own, signed out, refreshed, never replayed (DR-216) ----------------------------------------

def test_its_tokens_are_never_a_containers_secret(tmp_path, monkeypatch):
    from pda.install import engine

    seen = []
    real = secret_files.lock
    monkeypatch.setattr(secret_files, "lock", lambda path, shared=False: seen.append((Path(path).name, shared))
                        or real(path, shared))
    (tmp_path / "build" / "install").mkdir(parents=True)
    narrate.keep_tokens(engine.Clone(tmp_path), {"access_token": TOKEN, "expires_in": 60})
    assert ("tokens.json.new", False) in seen and not any(shared for _, shared in seen)


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_its_tokens_are_0600_even_where_the_readers_group_is_this_accounts(tmp_path, monkeypatch):
    """With the readers' group free to give (no other account in it), a container's secret would be 0640: the mock
    AI's tokens stay 0600, the host's own."""
    from pda.install import engine

    monkeypatch.setattr(secret_files, "reader_group_problem", lambda *a, **k: None)
    monkeypatch.setattr(os, "chown", lambda *a, **k: None)
    (tmp_path / "build" / "install").mkdir(parents=True)
    narrate.keep_tokens(engine.Clone(tmp_path), {"access_token": TOKEN, "expires_in": 60})
    assert narrate.tokens_path(engine.Clone(tmp_path)).stat().st_mode & 0o777 == 0o600


def test_sign_out_deletes_the_tokens_and_opens_no_connection(stand_in, capsys, monkeypatch):
    _no_way_out(monkeypatch)
    code, out, _ = run(capsys, "--sign-out", "--json")
    env = json.loads(out)
    assert code == 0 and [f["code"] for f in env["findings"]] == ["narrate.sign-out"] and output.validate(env) == []
    assert env["data"]["deleted"] is True and "no revocation endpoint" in env["findings"][0]["message"]
    assert not narrate.tokens_path(_clone()).exists() and TOKEN not in out
    env = json.loads(run(capsys, "--sign-out", "--json")[1])
    assert env["exit"] == 0 and env["data"]["deleted"] is False


def test_a_token_folder_another_account_may_change_is_a_refusal_not_a_traceback(stand_in, capsys, monkeypatch):
    real = secret_files.check

    def check(path, folder=None):
        if Path(path).name == "tokens.json":
            raise secret_files.Unsafe("made-up: its group may change it")
        return real(path, folder)
    monkeypatch.setattr(secret_files, "check", check)
    code, out, _ = run(capsys, "plate", "--json")
    env = json.loads(out)
    assert code == 2 and [f["code"] for f in env["findings"]] == ["narrate.unsafe"] and output.validate(env) == []
    assert stand_in.calls == []
    assert [f["code"] for f in json.loads(run(capsys, "--last", "--json")[1])["findings"]] == ["narrate.unsafe"]
    # and when the tokens are kept (a refresh): the same refusal
    monkeypatch.setattr(secret_files, "check", real)
    narrate.keep_tokens(_clone(), {"access_token": TOKEN, "refresh_token": TOKEN + "-r", "expires_in": 0})
    monkeypatch.setattr(narrate, "_form", lambda raw, url, fields: SimpleNamespace(
        status=200, body=json.dumps({"access_token": "made-up-new", "expires_in": 3600}).encode()))
    monkeypatch.setattr(secret_files, "write", lambda path, *a, **k: (_ for _ in ()).throw(
        secret_files.Unsafe("made-up")) if Path(path).name == "tokens.json" else real_write(path, *a, **k))
    code, out, _ = run(capsys, "plate", "--json")
    assert code == 2 and [f["code"] for f in json.loads(out)["findings"]] == ["narrate.unsafe"]


real_write = secret_files.write


def test_a_token_request_is_never_sent_twice(monkeypatch):
    """A dropped connection on POST /token is said (HTTP 0), never tried again: the code or refresh token it carried
    may have been spent."""
    from conformance import wire

    raw = wire.Raw(wire.Pace())
    sent = []

    def dropped(request, timeout=None):
        sent.append(request.full_url)
        raise ConnectionResetError("made-up drop")
    monkeypatch.setattr(raw.opener, "open", dropped)
    monkeypatch.setattr(wire.time, "sleep", lambda s: None)
    answer = narrate._form(raw, CONNECTOR + "/token", {"grant_type": "refresh_token", "refresh_token": "x"})
    assert answer.status == 0 and len(sent) == 1
    sent.clear()
    raw.send("GET", CONNECTOR + "/x", paced=False)       # anything else: tried again, as before
    assert len(sent) == 6


def _clock_at(monkeypatch, start: int = 1_000_000) -> dict:
    now = {"t": start}
    monkeypatch.setattr(narrate, "wall", lambda: now["t"])
    return now


def test_l8_a_token_about_to_lapse_mid_step_is_refreshed_once_and_the_session_opened_again(stand_in, capsys,
                                                                                           monkeypatch):
    now = _clock_at(monkeypatch)
    narrate.keep_tokens(_clone(), {"access_token": TOKEN, "refresh_token": TOKEN + "-r", "expires_in": 3600})
    opened, sent = [], []
    real_session = stand_in.session
    monkeypatch.setattr(narrate, "SESSION", lambda base, token, *a: opened.append(token) or real_session(
        base, token, *a))
    monkeypatch.setattr(narrate, "_form", lambda raw, url, fields: sent.append(fields) or SimpleNamespace(
        status=200, body=json.dumps({"access_token": "made-up-new", "refresh_token": "made-up-new-r",
                                     "expires_in": 3600}).encode()))
    user = _user("levels")

    def later(ark, tool, arguments):
        user(ark, tool, arguments)
        now["t"] += 1600                                    # the wait goes on: the token nears its lapse
    stand_in.on_call = later
    code, out, _ = run(capsys, "levels", "--json")
    assert code == 0, out
    assert opened == [TOKEN, "made-up-new"] and [f["refresh_token"] for f in sent] == [TOKEN + "-r"]
    assert narrate.read_tokens(_clone())["refresh_token"] == "made-up-new-r"


def test_l8_a_refresh_refused_mid_step_is_a_lapse_said_as_such(stand_in, capsys, monkeypatch):
    now = _clock_at(monkeypatch)
    narrate.keep_tokens(_clone(), {"access_token": TOKEN, "refresh_token": TOKEN + "-r", "expires_in": 3600})
    sent = []
    monkeypatch.setattr(narrate, "_form", lambda raw, url, fields: sent.append(fields) or SimpleNamespace(
        status=400, body=b'{"error": "invalid_grant"}'))

    def later(ark, tool, arguments):
        now["t"] += 3500
    stand_in.on_call = later
    code, out, _ = run(capsys, "levels", "--json")
    env = json.loads(out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.lapsed"] and len(sent) == 1


def test_l8_a_401_from_the_connector_is_a_lapse_not_unanswered(stand_in, capsys):
    def refused(ark, tool, arguments):
        raise httpx.HTTPStatusError("401", request=httpx.Request("POST", CONNECTOR + "/mcp"),
                                    response=httpx.Response(401))
    stand_in.on_call = refused
    code, out, _ = run(capsys, "plate", "--json")
    assert code == 1 and [f["code"] for f in json.loads(out)["findings"]] == ["narrate.lapsed"]


# --- the callback's listener (DR-215) ---------------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_an_idle_connection_never_holds_the_listener_past_its_wait(monkeypatch):
    port = _free_port()
    callback = f"http://127.0.0.1:{port}/ark-demo/callback"
    monkeypatch.setattr(narrate, "CALLBACK", callback)
    monkeypatch.setattr(narrate, "READ_S", 0.5)
    monkeypatch.setattr(narrate, "WAIT_S", 8)
    server = narrate.listen("st")
    idle = socket.create_connection(("127.0.0.1", port))   # connects and sends nothing

    def back():
        time.sleep(1.5)
        with httpx.Client(trust_env=False, timeout=10) as b:
            b.get(callback, params={"state": "st", "code": "made-up-code"})
    threading.Thread(target=back, daemon=True).start()
    started = time.monotonic()
    try:
        assert narrate.wait_callback(server) == {"code": "made-up-code", "error": None}
        assert time.monotonic() - started < 6
    finally:
        idle.close()
    # and with the read longer than the wait: the wait's end bounds it. A port of its own: the first half's closed
    # connections hold theirs in TIME_WAIT on Linux, and the listener sets no SO_REUSEADDR (by design)
    port = _free_port()
    monkeypatch.setattr(narrate, "CALLBACK", f"http://127.0.0.1:{port}/ark-demo/callback")
    monkeypatch.setattr(narrate, "READ_S", 30)
    monkeypatch.setattr(narrate, "WAIT_S", 1.5)
    server = narrate.listen("st")
    idle = socket.create_connection(("127.0.0.1", port))
    started = time.monotonic()
    try:
        assert narrate.wait_callback(server) is None
        assert time.monotonic() - started < 4
    finally:
        idle.close()


def test_the_callback_port_is_never_shared(monkeypatch):
    port = _free_port()
    monkeypatch.setattr(narrate, "CALLBACK", f"http://127.0.0.1:{port}/ark-demo/callback")
    server = narrate.listen("st")
    other = socket.socket()
    try:
        assert server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) == 0
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            assert server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE) != 0
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", port))                 # a program binding after it, address reuse asked
    finally:
        other.close()
        server.server_close()
    held = socket.socket()
    try:
        held.bind(("127.0.0.1", port))
        held.listen()
        with pytest.raises(OSError):
            narrate.listen("st")                             # a program holding it first
    finally:
        held.close()


def test_a_callback_port_held_is_callback_taken_and_nothing_opened(tmp_path, monkeypatch, capsys):
    port = _free_port()
    root = tmp_path / "clone"
    (root / "build" / "install").mkdir(parents=True)
    monkeypatch.setattr(narrate, "ROOT", root)
    monkeypatch.setattr(narrate, "CALLBACK", f"http://127.0.0.1:{port}/ark-demo/callback")
    monkeypatch.setattr(narrate, "ready", lambda clone: CONNECTOR)
    opened = []
    monkeypatch.setattr(narrate.webbrowser, "open", lambda address: opened.append(address) or True)
    held = socket.socket()
    try:
        held.bind(("127.0.0.1", port))
        held.listen()
        code, out, _ = run(capsys, "sign-in", "--json")
    finally:
        held.close()
    env = json.loads(out)
    assert code == 1 and [f["code"] for f in env["findings"]] == ["narrate.callback-taken"] and opened == []


def test_email_set_to_none_in_the_levels_step_is_a_change_said_in_fixed_words():
    """DR-391: the tour's levels step with Email lowered to None: the next answer is refused no-access, which the
    narration takes as the change it waits for and passes, in its own fixed words, never "at None"."""
    from demo.tests.fake_ark import Answer, footer

    before = Answer("claude", "get_details", {"domain": "mail"}, "12 messages.\n" + footer(
        status="ok", contract="claude@1", level="summary"))
    after = Answer("claude", "get_details", {"domain": "mail"}, "This request was refused.\n" + footer(
        status="refused", reason="no-access", contract="claude@2"))
    ok, shown = narrate.check_answer("s2.after", after, {"s2.before": before})
    assert ok and shown == "mail at summary, then at none: nothing given"
    assert narrate.said_of("s2.after", after) == narrate.SAID["no-access"]
    assert narrate.seen(SimpleNamespace(seen="level"), after, {"s2.before": before})
