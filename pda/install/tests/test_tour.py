"""The tour (docs/designs/install.md, sections 8.2 and 10; Part 4.1, DR-200 to DR-208).

INS-15: the tour manifest is true to the code: every step's page is a key of `PAGES` read from
web/app/src/lib/pages.js, its scenarios rows of docs/scenarios.md, its mock AI step one of demo.narrate's (its own
`STEPS`, Part 5.3), its topics in `TOPICS`, its commands parse (INS-1) and its docs resolve
(INS-11); every scenario S1, S2, S3, S5 and S6 has a step.
INS-16: the tour never acts for the user: `tour` and every step, run against stand-ins, make no request to the
page's API, the gateway or the store (no connection at all, no browser opened, no shell), and no Docker call but the
tie's reads (`compose ls`, `volume ls`, `volume inspect`) and `compose ps` (DR-204); no step's text names a page
control as done.
INS-36: the tour opens with the story and ends with how a real Ark is used: `welcome` names the request the
later steps follow, each of `sign-in`, `levels`, `ticket`, `switch` and `log` names its part in it, and `real-use`
is the step before `end`, needs nothing and rests on docs that resolve.
Beside them: the controls, INS-5 and the personal values for the tour, INS-14's and INS-13's tour halves, INS-12
for every word the tour says, and Funnel's reminders while the Funnel override is in the line, each naming
`connect --off funnel` (INS-31; Part 6.1 built the command and `start`'s reminder at set-up: test_connect.py)."""

from __future__ import annotations

import datetime
import json
import os
import re
import shlex
import socket
import subprocess
import webbrowser
from pathlib import Path

import pytest

from pda.install import docs, engine, manifest, record, tour, tour_run
from pda.install.__main__ import parser
from pda.install.tests.conftest import ALL, agent, codes_of
from pda.install.tests.test_manifest import _CODE, _COMMAND, _IMPERATIVE, _MARKUP
from pda.install.tests.test_secrets_out import KEY, PASSWORD, _leaks, secrets_set  # noqa: F401 (a fixture)

REPO = Path(__file__).resolve().parents[3]
BASE_FILES = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
              "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml",
              "deploy/compose.connector-dev.yaml")
# Every service a start line can hold: `compose ps` lists them running unless a test says otherwise.
SERVICES = ("gateway", "connector", "sources", "page", "assistant", "assistant-ask", "connector-sidecar")
VOLUME, CREATED = "ark-demo_store-data", "2026-11-20T08:00:00Z"


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def _applied(capsys, **changes) -> None:
    assert agent(capsys, "answer", *_pairs({**ALL, **changes}))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def _running(clone: Path, docker, funnel: bool = False, files=BASE_FILES, folder: Path | None = None,
             with_record: bool = True) -> None:
    """This install's ark-demo, as `compose ls` lists it after a start: its record, and its compose files."""
    if with_record:
        record.write(clone, record.new(clone))
    listed = [*files, *(["deploy/compose.funnel.yaml"] if funnel else [])]
    root = folder or clone
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(5)",
                          "ConfigFiles": ",".join(str((root / f).resolve()) for f in listed)}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []} for s in SERVICES])


def _volume(clone: Path, docker, recorded: bool = True, created: str = CREATED) -> None:
    """A volume labelled ark-demo in Docker's world, with (or without) the install record holding it."""
    docker.set(volumes={**docker.world.get("volumes", {}), VOLUME: {"CreatedAt": CREATED, "project": "ark-demo"}})
    if recorded:
        rec = record.read(clone)
        rec.volumes[VOLUME] = created
        record.write(clone, rec)


@pytest.fixture
def running(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker)
    return clone


@pytest.fixture
def verdicts_pass(monkeypatch):
    """Every mock AI step's verdicts passed, just now: for the tests of the controls, which walk past the mock AI's
    steps; the gate itself (DR-325) is tested below with verdicts kept as the window keeps them."""
    from demo import narrate
    monkeypatch.setattr(narrate, "verdicts_of", lambda clone, step: narrate.Verdict(step, "passed", at=10 ** 12))


def _tour_json(clone: Path) -> dict:
    return json.loads((clone / "build" / "install" / "tour.json").read_text(encoding="utf-8"))


# --- INS-15: the manifest is true to the code ----------------------------------------------------------------------

def _pages_keys() -> list[str]:
    text = (REPO / "web" / "app" / "src" / "lib" / "pages.js").read_text(encoding="utf-8")
    block = text.split("export const PAGES = [", 1)[1].split("];", 1)[0]
    return re.findall(r"key:\s*'([a-z-]+)'", block)


def _scenario_rows() -> set[str]:
    text = (REPO / "docs" / "scenarios.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\| \*\*(S\d+)\*\*", text, re.MULTILINE))


def test_ins15_pages_and_scenarios_are_read_from_their_files():
    assert _pages_keys() == ["approvals", "errands", "domains", "quality", "chat", "log"]
    assert {"S1", "S2", "S3", "S5", "S6"} <= _scenario_rows()


@pytest.mark.parametrize("step", tour.STEPS, ids=lambda s: s.id)
def test_ins15_each_step_is_true_to_the_code(step):
    keys = _pages_keys()
    assert step.page is None or step.page in keys, step.page
    assert all(p in keys for p in step.also), step.also
    assert set(step.scenarios) <= _scenario_rows(), step.scenarios
    assert step.mock_ai is None or step.mock_ai in tour.NARRATE_STEPS, step.mock_ai
    assert step.topics and all(t in manifest.TOPICS for t in step.topics), step.topics
    assert step.docs and all(docs.anchor_exists(d) for d in step.docs), step.docs
    assert set(step.needs) <= set(tour.NEEDS), step.needs
    assert len(step.explain) <= tour.EXPLAIN_MOST, len(step.explain)
    assert 1 <= step.since <= tour.TOUR_VERSION
    # every page step needs the demo page; the mock AI's steps need the mock AI (section 8.2)
    assert (step.page is None) or "demo.page" in step.needs
    assert (step.mock_ai is None) == ("tour.mock_ai" not in step.needs)


def test_ins15_every_scenario_has_a_step_and_the_mock_ai_steps_are_demo_narrates():
    covered = {s for step in tour.STEPS for s in step.scenarios}
    assert {"S1", "S2", "S3", "S5", "S6"} <= covered
    assert [s.mock_ai for s in tour.STEPS if s.mock_ai] == list(tour.NARRATE_STEPS)
    assert len({s.id for s in tour.STEPS}) == len(tour.STEPS)
    # demo/narrate.py's own steps are the tour's (Part 5.3), each a step of its parser
    from demo import narrate
    assert tuple(narrate.STEPS) == tour.NARRATE_STEPS
    assert set(narrate.parser()._actions[1].choices) == set(tour.NARRATE_STEPS)


def test_ins15_the_page_names_are_the_defaults():
    import yaml
    names = yaml.safe_load((REPO / "names.example.yaml").read_text(encoding="utf-8"))["pages"]
    assert tour.PAGE_NAMES == {k: names[k] for k in _pages_keys()}


_RUN = re.compile(r"python -m (ark\.install|demo\.narrate)((?: [^\s`\"'”]+)*)")


def _commands(value) -> list[tuple[str, list[str]]]:
    """Every `python -m ark.install ...` and `python -m demo.narrate ...` in a value, as (module, its arguments)."""
    if isinstance(value, dict):
        return [c for v in value.values() for c in _commands(v)]
    if isinstance(value, (list, tuple)):
        return [c for v in value for c in _commands(v)]
    if isinstance(value, str):
        return [(m.group(1), shlex.split(m.group(2))) for m in _RUN.finditer(value.replace(".venv\\Scripts\\", ""))]
    return []


def _parses(module: str, argv: list[str]) -> bool:
    if any("<" in a for a in argv):
        return False
    if module == "ark.install":
        try:
            parser().parse_args(argv)
        except SystemExit:
            return False
        return True
    from demo import narrate                                       # Part 5.3: its own parser
    try:
        narrate.parser().parse_args(argv)
    except SystemExit:
        return False
    return True


def test_ins1_the_check_finds_a_command_that_does_not_parse():
    assert _parses("ark.install", ["--agent", "tour", "--skip", "levels"])
    assert not _parses("ark.install", ["--agent", "tour", "--no-such-flag"])
    assert not _parses("ark.install", ["--agent", "travel"])
    assert not _parses("demo.narrate", ["dance"]) and _parses("demo.narrate", ["levels", "--json"])
    assert not _parses("demo.narrate", ["levels", "--loud"]) and not _parses("demo.narrate", [])


def test_ins1_every_command_the_manifest_names_parses():
    words = [tour.FUNNEL_OFF, tour.CONNECT_QUESTIONS, tour.COME_BACK, *tour.UNDO, tour.AGENT + " tour",
             *[run.format(step="levels", topic="levels") for _, run in tour.CONTROLS],
             *[tour.NARRATE_LAST.format(step=s) for s in tour.NARRATE_STEPS],
             *[s.user_does + " " + s.explain for s in tour.STEPS]]
    found = _commands(words)
    assert len(found) >= 15
    for module, argv in found:
        assert _parses(module, argv), (module, argv)


def test_ins1_every_command_the_tour_gives_parses(running, docker, capsys):
    seen = []
    for argv in (["tour", "--list"], ["tour", "--end"], *[["tour", "--step", s.id] for s in tour.STEPS]):
        seen += _commands(agent(capsys, *argv)["data"])
    assert {m for m, _ in seen} == {"ark.install", "demo.narrate"}
    for module, argv in seen:
        assert _parses(module, argv), (module, argv)


# --- INS-12: no word of the tour holds an instruction to an agent -------------------------------------------------

def _texts():
    for s in tour.STEPS:
        for name in ("title", "user_does", "explain", "story", "standin", "alone"):
            if getattr(s, name):
                yield f"{s.id}.{name}", getattr(s, name)
    for name, text in tour.WORDS.items():
        yield f"WORDS.{name}", text
    for name, text in tour.NEEDS.items():
        yield f"NEEDS.{name}", text
    yield "FUNNEL_FOR_DEMO", tour.FUNNEL_FOR_DEMO
    yield "FUNNEL_CLOSE", tour.FUNNEL_CLOSE
    yield "FUNNEL_DOWN", tour.FUNNEL_DOWN
    yield "FUNNEL_UNKNOWN", tour.FUNNEL_UNKNOWN
    yield "THREE_RULES", tour.THREE_RULES
    yield "SIGN_IN_FAILS", tour.SIGN_IN_FAILS
    yield "END_OPEN", tour.END_OPEN
    yield "END_CLOSE", tour.END_CLOSE
    for name, text in tour.END_DEMO.items():
        yield f"END_DEMO.{name}", text
        yield f"end.explain.{name}", tour.end_explain(name)


@pytest.mark.parametrize("name,text", list(_texts()), ids=[n for n, _ in _texts()])
def test_ins12_no_word_of_the_tour_is_aimed_at_an_agent(name, text):
    plain = _CODE.sub("", text)
    assert not _IMPERATIVE.search(plain), (name, _IMPERATIVE.search(plain).group(0))
    assert not _COMMAND.search(plain), (name, _COMMAND.search(plain).group(0))
    assert not _MARKUP.search(plain), (name, "markup but `code`")


# --- INS-16: the tour never acts for the user ----------------------------------------------------------------------

# A page control named as done: "has been raised", "was allowed", "we tapped", "done for you", "on your behalf".
_DONE = re.compile(r"\b(has|have|had|was|were|is|are) (been |now |already )?(tapped|clicked|pressed|allowed|raised|"
                   r"lowered|ticked|added|turned|switched|answered|approved|opened|sent)\b|\bdone for you\b|"
                   r"\bon your behalf\b|\b(I|we|the guide|the tour|the agent) (tap|click|press|allow|raise|lower|"
                   r"tick|add|turn|switch|answer|approve|open)", re.IGNORECASE)


def test_ins16_the_check_finds_a_control_named_as_done():
    for bad in ("Email has been raised to basics.", "The card was allowed.", "The guide taps Allow.",
                "Done for you.", "Outside access is now switched off."):
        assert _DONE.search(bad), bad


@pytest.mark.parametrize("name,text", list(_texts()), ids=[n for n, _ in _texts()])
def test_ins16_no_text_names_a_page_control_as_done(name, text):
    assert not _DONE.search(text), (name, _DONE.search(text).group(0))


@pytest.fixture
def no_requests(monkeypatch):
    """Any connection (the page's API, the gateway, the store, anything), any browser opened and any shell or file
    started are recorded and refused; every process started is recorded."""
    tried, started = [], []

    def refuse(*a, **k):
        tried.append(a[1:] if a else k)
        raise AssertionError("the tour made a connection")

    def shell(*a, **k):
        tried.append(("shell", a))
        raise AssertionError("the tour opened a browser, a shell or a file")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(os, "system", shell)
    monkeypatch.setattr(os, "startfile", shell, raising=False)
    monkeypatch.setattr(webbrowser, "open", shell)
    monkeypatch.setattr(webbrowser, "open_new", shell)
    monkeypatch.setattr(webbrowser, "open_new_tab", shell)
    real = subprocess.Popen.__init__

    def popen(self, args, *a, **k):
        started.append(list(args) if isinstance(args, (list, tuple)) else [args])
        return real(self, args, *a, **k)

    monkeypatch.setattr(subprocess.Popen, "__init__", popen)
    return tried, started


def _every_control(capsys) -> list[dict]:
    said = [agent(capsys, "tour", "--list")]
    for _ in range(len(tour.STEPS) + 2):
        said.append(agent(capsys, "tour"))
    for s in tour.STEPS:
        said += [agent(capsys, "tour", "--step", s.id), agent(capsys, "tour", "--repeat", s.id)]
    said += [agent(capsys, "tour", "--skip", "levels"), agent(capsys, "tour", "--end"), agent(capsys, "tour"),
             agent(capsys, "tour", "--reset"), agent(capsys, "tour", "--end")]
    return said


@pytest.mark.parametrize("changes", [{}, {"tour.mock_ai": False}, {"machine.assistant": "none", "demo.page": False}],
                         ids=["everything", "no-mock-ai", "no-page-no-assistant"])
def test_ins16_the_tour_and_every_step_make_no_request_and_no_docker_call_but_reads(changes, clone, docker, capsys,
                                                                                   no_requests, verdicts_pass):
    _applied(capsys, **changes)
    _running(clone, docker)
    _volume(clone, docker)
    docker.log.unlink(missing_ok=True)
    tried, started = no_requests
    said = _every_control(capsys)
    assert all(env["exit"] == 0 for env in said), [(e["command"], e["findings"]) for e in said if e["exit"]]
    assert tried == []
    assert docker.kinds() <= READS and "compose ps" in docker.kinds(), docker.kinds()
    from pda.install.record import docker_command
    fake = docker_command()
    assert all(argv[:len(fake)] == fake or Path(str(argv[0])).stem == "git" for argv in started), started
    # every step given leaves the page to the user, and waits
    for env in said:
        step = env["data"].get("step")
        if step:
            assert step["by"] == "user" and step["say"] == tour.WORDS["by_user"] and step["waits_for"]


# The tour's Docker calls (DR-204): the tie's three reads, as `start` makes them, and `compose ps` of the line.
READS = {"compose ls", "volume ls", "volume inspect", "compose ps"}


def test_ins16_the_tour_runs_no_gateway_health_and_reads_no_store(running, docker, capsys):
    docker.set(health="own")       # the tour does not ask it: start, the page and the mock AI do (DR-201)
    docker.log.unlink(missing_ok=True)
    for argv in (["tour"], ["tour", "--step", "levels"], ["tour", "--end"]):
        assert agent(capsys, *argv)["exit"] == 0
    assert "compose exec" not in docker.kinds() and docker.kinds() == {"compose ls", "volume ls", "compose ps"}


# --- INS-36: the story, from welcome to real-use -------------------------------------------------------------------

def test_ins36_welcome_names_the_request_and_each_later_step_its_part():
    welcome = tour.BY_ID["welcome"]
    assert tour.STORY_QUESTION in welcome.explain
    for sid in tour.STORY_STEPS:
        assert f"({sid})" in welcome.explain, sid
        story = tour.BY_ID[sid].story
        assert story and "request" in story.lower(), sid
    from demo import walkthrough
    assert tour.STORY_QUESTION == walkthrough.S1_QUESTION
    assert tour.STORY_QUESTION in tour.BY_ID["ask"].user_does


def test_ins36_real_use_is_the_step_before_end_needs_nothing_and_rests_on_docs():
    ids = [s.id for s in tour.STEPS]
    assert ids[0] == "welcome" and ids[-2:] == ["real-use", "end"]
    real = tour.BY_ID["real-use"]
    assert real.needs == () and tour.BY_ID["end"].needs == ()
    assert real.docs and all(docs.anchor_exists(d) for d in real.docs)
    assert "request" in real.explain and "any other personal data" in real.explain


@pytest.mark.parametrize("changes", [{}, {"tour.mock_ai": False}, {"machine.assistant": "none", "demo.page": False}],
                         ids=["everything", "no-mock-ai", "no-page-no-assistant"])
def test_ins36_whatever_was_chosen_the_tour_ends_with_real_use_then_end(changes, clone, docker, capsys,
                                                                        verdicts_pass):
    _applied(capsys, **changes)
    _running(clone, docker)
    given, passed = [], []
    for _ in range(len(tour.STEPS) + 1):
        env = agent(capsys, "tour")
        passed += [p["id"] for p in env["data"]["passed_over"]]
        if env["data"]["step"] is None:
            assert codes_of(env)[-1] == "tour.finished"
            break
        given.append(env["data"]["step"]["id"])
    assert given[-2:] == ["real-use", "end"]
    assert sorted(given + passed, key=[s.id for s in tour.STEPS].index) == [s.id for s in tour.STEPS]
    if changes:
        assert passed
    # the story's thread: welcome (or, without the page, its words said as passed over) comes first
    assert (given + passed)[0] == "welcome" or "welcome" in passed


# --- the controls --------------------------------------------------------------------------------------------------

def test_the_controls(running, capsys, monkeypatch, verdicts_pass):
    from demo import narrate
    passing = narrate.verdicts_of

    def none_yet(clone, step):              # a step not finished yet: one that is, is gone past (DR-394)
        return narrate.Verdict(step, "none")

    first = agent(capsys, "tour")
    assert first["exit"] == 0 and first["data"]["step"]["id"] == "welcome"
    assert first["data"]["step"]["user_does"].endswith("`http://127.0.0.1:7403` in a browser on this computer")
    assert first["data"]["step"]["pages"][0] == {"key": "errands", "name": "Errands",
                                                  "address": "http://127.0.0.1:7403/#/errands"}
    assert agent(capsys, "tour")["data"]["step"]["id"] == "sign-in"
    # skip a step: it is offered again only by --step (errands comes after the request's ticket: DR-346)
    skipped = agent(capsys, "tour", "--skip", "errands")
    assert skipped["data"]["step"]["id"] == "sign-in" and skipped["data"]["skipped"] == ["errands"]
    assert {s["id"]: s["state"] for s in agent(capsys, "tour", "--list")["data"]["steps"]}["errands"] == "skipped"
    assert agent(capsys, "tour", "--step", "errands")["data"]["step"]["id"] == "errands"
    # a step given aside is not gone past in order: the tour gives back the step it stood at (DR-207)
    monkeypatch.setattr(narrate, "verdicts_of", none_yet)
    after = agent(capsys, "tour")
    assert after["data"]["step"]["id"] == "sign-in" and after["data"]["resumed"] is True
    assert after["data"]["done"] == ["welcome"] and after["data"]["skipped"] == ["errands"]
    # again: the same step, said as repeated; then the tour goes back where it was
    again = agent(capsys, "tour", "--repeat", "welcome")
    assert again["data"]["step"]["id"] == "welcome" and again["data"]["step"]["repeat"] is True
    assert agent(capsys, "tour")["data"]["step"]["id"] == "sign-in"
    # again, of the step it stands at: shown again, so the next tour goes past it
    assert agent(capsys, "tour", "--repeat", "sign-in")["data"]["step"]["id"] == "sign-in"
    monkeypatch.setattr(narrate, "verdicts_of", passing)
    assert agent(capsys, "tour")["data"]["step"]["id"] == "levels"
    # done for today: the closing words; the next tour resumes at the step it stopped at
    end = agent(capsys, "tour", "--end")
    assert end["data"]["step"]["id"] == "end" and end["data"]["reminders"] == []
    assert _tour_json(running)["paused"] is True
    monkeypatch.setattr(narrate, "verdicts_of", none_yet)
    resumed = agent(capsys, "tour")
    assert resumed["data"]["step"]["id"] == "levels" and resumed["data"]["resumed"] is True
    assert tour.WORDS["resumed"] in resumed["data"]["step"]["notes"]
    monkeypatch.setattr(narrate, "verdicts_of", passing)
    assert agent(capsys, "tour")["data"]["step"]["id"] == "ticket"
    # start over: tour.json alone
    draft = (running / "build" / "install" / "draft.yaml").read_bytes()
    assert agent(capsys, "tour", "--reset")["data"]["reset"] is True
    assert not (running / "build" / "install" / "tour.json").exists()
    assert (running / "build" / "install" / "draft.yaml").read_bytes() == draft
    assert agent(capsys, "tour")["data"]["step"]["id"] == "welcome"


def test_one_control_at_a_time_and_a_step_by_its_name(running, capsys):
    for argv in (["tour", "--list", "--end"], ["tour", "--skip", "nowhere"], ["tour", "--step", "Levels"],
                 ["tour", "--repeat", "levels", "--reset"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env) == ["refused.bad-argument"], argv
    assert not (running / "build" / "install" / "tour.json").exists()


def test_the_mock_ai_steps_name_its_page_and_no_later_part(running, capsys):
    env = agent(capsys, "tour", "--step", "levels")
    assert env["exit"] == 0
    mock = env["data"]["step"]["mock_ai"]
    assert mock["step"] == "levels" and mock["by"] == "user"
    assert mock["window"].endswith("python -m demo.mockai")            # the page, once, for the whole tour (DR-332)
    # the guide never runs the mock AI: it reads the step's verdicts with --last --json --step (DR-330)
    assert mock["verdicts"].endswith("python -m demo.narrate --last --json --step levels") and "json" not in mock
    assert "page" in mock["say"] and "narrates" not in mock["say"]
    step = env["data"]["step"]
    assert "mock AI's page" in json.dumps(step) and "watches the mock AI" not in json.dumps(step)
    # one interpreter for both, the `.venv`'s that `prepare` names (DR-208)
    assert mock["window"].startswith(".venv") and mock["verdicts"].split(" -m ")[0] == mock["window"].split(" -m ")[0]
    # Part 5.3 built it: no step says a later part builds it (DR-211)
    assert "built" not in mock and "part" not in mock
    assert not any(f["code"] == "later.part" and "Part 5.3" in f["message"] for f in env["findings"])
    for step in tour.NARRATE_STEPS:
        given = agent(capsys, "tour", "--step", step)
        assert given["data"]["step"]["mock_ai"]["step"] == step
        assert given["data"]["step"]["mock_ai"]["verdicts"].endswith(f"--step {step}")
        assert not any("Part 5" in f["message"] for f in given["findings"])


def test_without_the_mock_ai_its_steps_are_said_and_the_connect_options_offered(clone, docker, capsys):
    _applied(capsys, **{"tour.mock_ai": False})
    _running(clone, docker)
    agent(capsys, "tour")
    env = agent(capsys, "tour")                                    # sign-in to ticket passed over, then errands
    assert env["data"]["step"]["id"] == "errands"
    assert [p["id"] for p in env["data"]["passed_over"]] == ["sign-in", "levels", "ticket"]
    later = agent(capsys, "tour")                                  # plate to switch passed over, then the Log
    assert later["data"]["step"]["id"] == "log"
    assert [p["id"] for p in later["data"]["passed_over"]] == ["plate", "ask", "switch"]
    assert codes_of(env).count("tour.needs") == 3
    first = env["data"]["passed_over"][0]
    assert first["explain"] == tour.BY_ID["sign-in"].explain and first["instead"] == tour.WORDS["without_mock_ai"]
    assert first["connect"] == ["python -m ark.install --agent explain connect.local",
                                "python -m ark.install --agent explain connect.funnel"]
    assert tour.BY_ID["log"].alone in later["data"]["step"]["notes"]
    shown = agent(capsys, "tour", "--step", "levels")["data"]["step"]
    assert shown["available"] is False and shown["mock_ai"] is None and shown["missing"] == [tour.NEEDS["tour.mock_ai"]]


def test_the_stand_in_is_said_where_its_words_show(running, capsys):
    chat = agent(capsys, "tour", "--step", "chat")["data"]["step"]
    assert tour.BY_ID["chat"].standin in chat["notes"]
    assert agent(capsys, "tour", "--step", "quality")["data"]["step"]["notes"] == []
    assert agent(capsys, "tour", "--step", "log")["data"]["step"]["notes"] == []      # the mock AI plays here


def test_the_connect_and_end_steps_name_what_a_later_part_builds(running, capsys):
    connect = agent(capsys, "tour", "--step", "connect")
    assert connect["data"]["step"]["commands"]["questions"] == tour.CONNECT_QUESTIONS
    # Part 6.1 built Funnel's set-up and its off command, Part 7.1 connect.local: nothing of connect is still to come
    assert not [f for f in connect["findings"] if f["code"] == "later.part"] and "connect" not in tour.LATER
    assert "the one line that adds it to Claude Code" in connect["data"]["step"]["explain"]
    end = agent(capsys, "tour", "--step", "end")["data"]["step"]
    # the come-back command is the guide's, said as the guide's (DR-208)
    assert end["commands"]["come_back"] == {"run": "python -m ark.install --agent tour", "by": "agent",
                                            "say": tour.WORDS["come_back"]}
    assert end["addresses"] == {"page": "http://127.0.0.1:7403", "connector": "http://127.0.0.1:7405"}
    # the mock AI's sign-in is named, to sign it out (DR-216)
    assert end["commands"]["sign_out"]["run"].endswith("python -m demo.narrate --sign-out")
    assert end["commands"]["sign_out"]["say"] == tour.WORDS["sign_out"]
    assert end["explain"] == tour.end_explain("loopback") == tour.BY_ID["end"].explain


def test_a_demo_that_is_not_running_changes_nothing(clone, docker, capsys):
    _applied(capsys)
    for argv in (["tour"], ["tour", "--step", "levels"], ["tour", "--skip", "welcome"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 1 and codes_of(env) == ["tour.demo-down"], argv
        assert env["findings"][0]["fix"] == {"by": "agent", "run": "python -m ark.install --agent start"}
    assert not (clone / "build" / "install" / "tour.json").exists()
    assert agent(capsys, "tour", "--list")["exit"] == 0           # the list and the end need no running demo
    assert agent(capsys, "tour", "--end")["exit"] == 0
    assert not (clone / "build" / "install" / "tour.json").exists()


def test_a_tour_json_that_cannot_be_used_is_said_with_its_fix(running, capsys):
    path = running / "build" / "install" / "tour.json"
    deep = "[" * 100_000 + "]" * 100_000            # past the parser's recursion: refused, not a traceback
    for text in ("not json", '{"format": "other"}', json.dumps({**tour_run.fresh(), "manifest": 99}), deep):
        path.write_text(text, encoding="utf-8")
        env = agent(capsys, "tour")
        assert env["exit"] == 2 and codes_of(env) == ["tour.unreadable"], text[:40]
        assert env["findings"][0]["fix"]["run"] == "python -m ark.install --agent tour --reset"
    assert agent(capsys, "tour", "--reset")["exit"] == 0 and agent(capsys, "tour")["exit"] == 0


# --- INS-5 and the personal values ---------------------------------------------------------------------------------

TAILNET = "madeup-tailnet-q7.ts.net"
TOKEN = "madeup-mock-ai-token-Zr4"


def test_ins5_the_tour_says_no_secret_and_no_personal_value(secrets_set, docker, capsys):
    clone = secrets_set
    settings = clone / "settings.yaml"
    settings.write_text(settings.read_text(encoding="utf-8") + f"tunnel:\n  tailnet: {TAILNET}\n", encoding="utf-8")
    (clone / "build" / "install" / "mock-ai").mkdir(parents=True)
    (clone / "build" / "install" / "mock-ai" / "tokens.json").write_text(json.dumps({"access": TOKEN}),
                                                                          encoding="utf-8")
    _running(clone, docker, funnel=True)
    said = [json.dumps(env) + env["stderr"] for env in _every_control(capsys)]
    said.append((clone / "build" / "install" / "tour.json").read_text(encoding="utf-8")
                if (clone / "build" / "install" / "tour.json").exists() else "")
    text = "\n".join(said)
    assert _leaks(text) == []
    folder = str(clone.resolve())
    for marker in (TAILNET, TAILNET[:6], TOKEN, TOKEN[-6:], folder, folder.replace("\\", "/"),
                   record.read(clone).install_id):
        assert marker not in text, marker
    assert KEY not in text and PASSWORD not in text


# --- INS-14's tour half: the made-up life alone ---------------------------------------------------------------------

@pytest.mark.parametrize("argv", [["tour"], ["tour", "--list"], ["tour", "--end"], ["tour", "--reset"],
                                  ["tour", "--step", "levels"]], ids=" ".join)
def test_ins14_settings_serving_own_data_or_a_store_marked_as_holding_it_are_refused(argv, running, docker,
                                                                                    capsys):
    env_file = running / "deploy" / ".env"
    marked = env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1")
    original = env_file.read_text(encoding="utf-8")
    env_file.write_text(marked, encoding="utf-8")
    env = agent(capsys, *argv)
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.store-own", env["findings"]
    env_file.write_text(original, encoding="utf-8")
    (running / "settings.yaml").write_text("gateway:\n  mode: own\npage:\n  mode: own\n", encoding="utf-8")
    env = agent(capsys, *argv)
    assert env["exit"] == 2 and codes_of(env)[-1] in ("demo.not-demo", "settings.invalid"), env["findings"]
    assert not (running / "build" / "install" / "tour.json").exists()


@pytest.mark.parametrize("case", ["no-record", "another-folder", "a-record-of-another-clone"])
def test_ins14_a_pda_that_is_not_this_installs_is_refused_and_never_pointed_at(case, clone, docker, capsys, tmp_path):
    _applied(capsys)
    if case == "no-record":
        _running(clone, docker, with_record=False)
    elif case == "another-folder":
        _running(clone, docker, folder=tmp_path / "elsewhere")
    else:
        _running(clone, docker)
        record.write(clone, record.new(tmp_path / "another-clone"))
    for argv in (["tour"], ["tour", "--end"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env)[-1] == "install.not-ours", (case, env["findings"])
    assert docker.kinds() <= {"compose ls", "volume ls"}, docker.kinds()


@pytest.mark.parametrize("case", ["unrecorded", "made-again", "bare-unrecorded"])
def test_ins14_a_volume_the_record_does_not_hold_refuses_the_tour_as_the_tie_does(case, clone, docker, capsys):
    """The probe's case (DR-204): an ark-demo volume missing from the install record, with the gateway's health `own`,
    refuses the tour as `record.tie` refuses it, and is never pointed at."""
    _applied(capsys)
    _running(clone, docker)
    docker.set(health="own")
    _volume(clone, docker, recorded=case == "made-again", created="2026-11-19T08:00:00Z")
    if case == "bare-unrecorded":                     # nothing listed: a volume alone, still not this install's
        docker.set(projects=[])
    ours, why, _ = record.tie(clone)
    assert not ours and VOLUME in why
    for argv in (["tour"], ["tour", "--end"], ["tour", "--step", "levels"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env)[-1] == "install.not-ours", (case, argv, env["findings"])
        assert VOLUME in env["findings"][-1]["message"]
    assert not (clone / "build" / "install" / "tour.json").exists()
    assert "compose exec" not in docker.kinds()


def test_a_volume_the_record_holds_lets_the_tour_go_on(running, docker, capsys):
    _volume(running, docker)
    assert agent(capsys, "tour")["data"]["step"]["id"] == "welcome"


def test_every_service_of_the_line_must_be_running(running, docker, capsys):
    """compose ls's Status is counts of every container, one-off ones exited among them: `compose ps` says each
    service's state, and the tour needs every service of the line running (DR-204)."""
    docker.set(projects=[{**docker.world["projects"][0], "Status": "exited(3), running(1)"}])
    assert agent(capsys, "tour")["data"]["step"]["id"] == "welcome"     # one-off containers exited: still running
    docker.set(ps=[{"Service": s, "State": "exited" if s == "gateway" else "running", "Health": "",
                    "Publishers": []} for s in SERVICES])
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and codes_of(env) == ["tour.demo-down"] and "gateway" in env["findings"][0]["message"]
    docker.set(ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []} for s in SERVICES
                   if s != "page"])
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and "page" in env["findings"][0]["message"]
    assert _tour_json(running)["current"] == "welcome"


# --- INS-13's tour half: a step added is offered as new -------------------------------------------------------------

def test_ins13_a_step_added_by_a_newer_tour_is_offered_as_new(running, capsys, monkeypatch):
    done = [s.id for s in tour.STEPS]
    (running / "build" / "install" / "tour.json").write_text(json.dumps(
        {**tour_run.fresh(), "manifest": 1, "done": done}), encoding="utf-8")
    assert codes_of(agent(capsys, "tour"))[-1] == "tour.finished"
    import dataclasses
    added = dataclasses.replace(tour.BY_ID["log"], id="history", title="The history page", since=2)
    steps = (*tour.STEPS[:-2], added, *tour.STEPS[-2:])
    monkeypatch.setattr(tour, "TOUR_VERSION", 2)
    monkeypatch.setattr(tour, "STEPS", steps)
    monkeypatch.setattr(tour, "BY_ID", {s.id: s for s in steps})
    listed = {s["id"]: s for s in agent(capsys, "tour", "--list")["data"]["steps"]}
    assert listed["history"]["new"] is True and listed["history"]["state"] == "pending"
    assert not any(s["new"] for sid, s in listed.items() if sid != "history")
    offered = agent(capsys, "tour")["data"]["step"]
    assert offered["id"] == "history" and offered["new"] is True
    assert _tour_json(running)["manifest"] == 2


def test_a_renamed_step_carries_its_state(running, capsys, monkeypatch):
    (running / "build" / "install" / "tour.json").write_text(json.dumps(
        {**tour_run.fresh(), "done": ["welcome", "pages"], "current": "pages"}), encoding="utf-8")
    monkeypatch.setattr(tour, "RENAMED", {"pages": "errands"})
    assert agent(capsys, "tour")["data"]["step"]["id"] == "sign-in"


# --- Funnel's reminders (INS-31; Part 6.1 built `connect --off funnel`, which each names: DR-222) ---------------------

def _reminder(say: str) -> dict:
    return {"code": "connector.funnel-on", "say": say, "by": "agent", "run": tour.FUNNEL_OFF, "built": True,
            "part": None}


def test_funnel_off_is_named_once_connect_is_built():
    from pda.install import __main__
    assert tour.FUNNEL_OFF_BUILT == ("connect" in __main__.BUILT)


def test_while_funnel_is_in_the_line_the_connect_and_end_steps_and_tour_end_carry_its_reminder(clone, docker,
                                                                                              capsys):
    _applied(capsys)
    _running(clone, docker, funnel=True)
    reminder = _reminder(tour.FUNNEL_CLOSE)
    end = agent(capsys, "tour", "--end")                           # with no tour started
    assert end["data"]["reminders"] == [reminder]
    assert not any(f["code"] == "later.part" and "connect --off funnel" in f["message"] for f in end["findings"])
    assert _parses("ark.install", shlex.split(tour.FUNNEL_OFF)[3:])          # the command it names parses (INS-1)
    assert not (clone / "build" / "install" / "tour.json").exists()
    connect = agent(capsys, "tour", "--step", "connect")
    assert connect["data"]["reminders"] == [reminder] and tour.FUNNEL_FOR_DEMO in connect["data"]["step"]["notes"]
    assert agent(capsys, "tour", "--step", "end")["data"]["reminders"] == [reminder]
    levels = agent(capsys, "tour", "--step", "levels")["data"]
    # no reminder on a step without one; and with Funnel in the line the mock AI is replaced (section 8.3): its
    # steps are said, not shown
    assert levels["reminders"] == [] and levels["step"]["available"] is False


def test_while_funnel_is_off_no_output_carries_either_reminder(running, capsys):
    said = json.dumps(_every_control(capsys))
    for text in (tour.FUNNEL_CLOSE, tour.FUNNEL_FOR_DEMO, tour.FUNNEL_DOWN, tour.FUNNEL_UNKNOWN):
        assert text not in said


def test_when_docker_cannot_tell_tour_end_says_so_and_tour_says_why_it_cannot_go_on(running, capsys, monkeypatch):
    monkeypatch.setenv("PDA_INSTALL_DOCKER", "no-such-docker-here")
    env = agent(capsys, "tour", "--end")
    # "could not be told" in words of its own, never "still on" (DR-205); the off command is offered, and changes
    # nothing where Funnel is off (connect.off-already)
    assert env["exit"] == 0 and env["data"]["reminders"] == [_reminder(tour.FUNNEL_UNKNOWN)]
    assert tour.FUNNEL_CLOSE not in json.dumps(env)
    step = env["data"]["step"]
    assert step["explain"] == tour.end_explain("unknown") and step["addresses"] == {}
    down = agent(capsys, "tour")
    assert down["exit"] == 1 and codes_of(down) == ["tour.demo-down"]
    assert "Docker could not be asked" in down["findings"][0]["message"]


# --- the end step, from what was found (DR-205) ---------------------------------------------------------------------

def test_with_funnel_on_the_end_step_never_says_the_connector_is_on_loopback_alone(clone, docker, capsys):
    _applied(capsys)
    _running(clone, docker, funnel=True)
    for env in (agent(capsys, "tour", "--end"), agent(capsys, "tour", "--step", "end")):
        step = env["data"]["step"]
        assert step["explain"] == tour.end_explain("funnel")
        assert tour.END_DEMO["loopback"] not in step["explain"] and "internet" in step["explain"]
        assert step["addresses"] == {"page": "http://127.0.0.1:7403"}             # no connector on loopback
        assert env["data"]["reminders"] == [_reminder(tour.FUNNEL_CLOSE)]


def test_without_funnel_the_end_step_says_both_are_on_loopback(running, capsys):
    step = agent(capsys, "tour", "--end")["data"]["step"]
    assert step["explain"] == tour.end_explain("loopback")
    assert step["addresses"] == {"page": "http://127.0.0.1:7403", "connector": "http://127.0.0.1:7405"}


def test_with_the_demo_down_tour_end_says_so_and_names_no_address(clone, docker, capsys):
    _applied(capsys)
    for funnel in (False, True):
        _running(clone, docker, funnel=funnel)
        docker.set(ps=[])                                              # listed, every service stopped
        env = agent(capsys, "tour", "--end")
        step = env["data"]["step"]
        assert env["exit"] == 0 and step["explain"] == tour.end_explain("down")
        assert "keeps going" not in step["explain"] and step["addresses"] == {}
        assert env["data"]["reminders"] == ([_reminder(tour.FUNNEL_DOWN)] if funnel else [])
    docker.set(projects=[])                                            # nothing listed at all
    step = agent(capsys, "tour", "--end")["data"]["step"]
    assert step["explain"] == tour.end_explain("down")


# --- "stop, later" and a step given aside (DR-207) ------------------------------------------------------------------

def test_stopping_during_ticket_resumes_at_ticket_next_time(running, capsys, monkeypatch, verdicts_pass):
    from demo import narrate
    for expected in ("welcome", "sign-in", "levels", "ticket"):
        assert agent(capsys, "tour")["data"]["step"]["id"] == expected
    # "stop, later": the guide runs nothing; the next tour comes later than RESUME_AFTER, the ticket step not
    # finished (finished in the pause, it is done: test_tour_resume.py, DR-394)
    monkeypatch.setattr(narrate, "verdicts_of", lambda clone, step: narrate.Verdict(step, "none"))
    later = datetime.datetime.now(datetime.timezone.utc) + tour_run.RESUME_AFTER + datetime.timedelta(minutes=1)
    monkeypatch.setattr(tour_run, "_now", lambda: later)
    back = agent(capsys, "tour")["data"]
    assert back["step"]["id"] == "ticket" and back["resumed"] is True and "ticket" not in back["done"]
    assert "lowers Email back to `summary`" in back["step"]["user_does"]
    assert tour.WORDS["resumed"] in back["step"]["notes"]
    # within RESUME_AFTER of being given again, "next" goes past it, once its verdicts pass
    monkeypatch.setattr(narrate, "verdicts_of", lambda clone, step: narrate.Verdict(step, "passed", at=10 ** 12))
    went_on = agent(capsys, "tour")["data"]
    assert went_on["step"]["id"] == "errands" and "ticket" in went_on["done"] and went_on["resumed"] is False


def test_a_tour_json_that_does_not_say_when_resumes_rather_than_going_past(running, capsys):
    (running / "build" / "install" / "tour.json").write_text(json.dumps(
        {**tour_run.fresh(), "done": ["welcome"], "current": "errands"}), encoding="utf-8")
    env = agent(capsys, "tour")["data"]
    assert env["step"]["id"] == "errands" and env["resumed"] is True and env["done"] == ["welcome"]


def test_a_step_given_only_by_step_is_never_marked_done(running, capsys):
    assert agent(capsys, "tour", "--step", "levels")["data"]["step"]["id"] == "levels"
    first = agent(capsys, "tour")["data"]
    assert first["step"]["id"] == "welcome" and "levels" not in first["done"]
    assert "levels" not in _tour_json(running)["done"]
    agent(capsys, "tour", "--step", "chat")
    back = agent(capsys, "tour")["data"]                  # a detour from welcome: welcome again, nothing done
    assert back["step"]["id"] == "welcome" and back["done"] == []
    listed = {s["id"]: s["state"] for s in agent(capsys, "tour", "--list")["data"]["steps"]}
    assert listed["levels"] == listed["chat"] == "pending"


# --- the three rules, said once (DR-206) ----------------------------------------------------------------------------

def test_the_orientation_and_welcome_say_the_same_three_rules():
    rules = next(p for p in tour.ORIENTATION.parts if p.id == "rules")
    assert rules.text == tour.THREE_RULES
    assert tour.THREE_RULES in tour.BY_ID["welcome"].explain
    for other in ("real values leave only", "outside parties work on placeholders"):
        assert other not in tour.BY_ID["welcome"].explain.lower()


# --- the mock AI's verdicts gate its steps (DR-325) ------------------------------------------------------------------
# The demo's first install: after a failed sign-in and an interrupted levels step, "next" marked each done and went on;
# a step redone with --repeat stayed "skipped"; the last step needed "next" twice. The verdicts here are kept as the
# user's window keeps them (demo.narrate.keep_last), and read through narrate.verdicts_of alone.

def _kept(clone: Path, step: str, state: str = "done", found=None, exit_code: int = 0) -> None:
    from demo import narrate
    found = found if found is not None else [("narrate.passed", {"step": step, "said": "every check passed"})]
    narrate.keep_last(engine.Clone(clone), step, state, found, {"step": step, "caller": "claude"}, exit_code)


@pytest.fixture
def at_sign_in(running, capsys):
    for expected in ("welcome", "sign-in"):
        assert agent(capsys, "tour")["data"]["step"]["id"] == expected
    return running


@pytest.mark.parametrize("kept,verdict", [
    (None, "none yet"),
    ("running", "still running"),
    ("interrupted", "stopped before it finished"),
    ("failed", "the token request was refused"),
    ("lapsed", "sign-in lapsed"),
], ids=["missing", "in-progress", "interrupted", "failed", "lapsed"])
def test_a_mock_ai_step_is_not_marked_done_without_verdicts_that_passed(at_sign_in, capsys, kept, verdict,
                                                                        monkeypatch):
    from demo import narrate
    clone = at_sign_in
    if kept == "running":
        _kept(clone, "sign-in", state="running")
        monkeypatch.setattr(narrate, "running", lambda c: "sign-in")
    elif kept == "interrupted":
        _kept(clone, "sign-in", state="running")
        monkeypatch.setattr(narrate, "running", lambda c: None)
    elif kept == "failed":
        _kept(clone, "sign-in", found=[("narrate.failed", {"step": "sign-in",
                                                           "said": "the token request was refused (HTTP 400)"})],
              exit_code=1)
    elif kept == "lapsed":
        _kept(clone, "sign-in", found=[("narrate.lapsed", {"step": "sign-in"})], exit_code=1)
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and env["data"]["step"]["id"] == "sign-in", env["findings"]
    assert "sign-in" not in env["data"]["done"] and _tour_json(clone)["current"] == "sign-in"
    unfinished = next(f for f in env["findings"] if f["code"] == "tour.step-unfinished")
    assert verdict in unfinished["message"], unfinished["message"]
    assert "tour --repeat sign-in" in unfinished["fix"]["say"] and "tour --skip sign-in" in unfinished["fix"]["say"]
    assert unfinished["fix"]["by"] == "agent"


def test_verdicts_that_passed_let_the_tour_go_on(at_sign_in, capsys):
    _kept(at_sign_in, "sign-in")
    env = agent(capsys, "tour")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels" and "sign-in" in env["data"]["done"]
    assert "tour.step-unfinished" not in codes_of(env)


def test_verdicts_kept_before_the_step_was_given_do_not_count(at_sign_in, capsys, monkeypatch):
    """An old pass of the same step (an earlier run, before this step was given) is not this step's."""
    _kept(at_sign_in, "sign-in")
    state = _tour_json(at_sign_in)
    later = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)
    state["given"] = later.isoformat()
    (at_sign_in / "build" / "install" / "tour.json").write_text(json.dumps(state), encoding="utf-8")
    monkeypatch.setattr(tour_run, "_now", lambda: later + datetime.timedelta(seconds=30))
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and env["data"]["step"]["id"] == "sign-in"
    assert "none yet" in next(f for f in env["findings"] if f["code"] == "tour.step-unfinished")["message"]


def test_another_steps_verdicts_are_not_this_steps(at_sign_in, capsys):
    _kept(at_sign_in, "levels")
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and env["data"]["step"]["id"] == "sign-in"


def test_skip_still_goes_on_without_verdicts(at_sign_in, capsys):
    env = agent(capsys, "tour", "--skip", "sign-in")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels" and env["data"]["skipped"] == ["sign-in"]


def test_a_step_past_sign_in_says_when_the_mock_ai_is_signed_out(at_sign_in, capsys):
    """No tokens' file (its presence alone is read): the levels step says the sign-in step comes first."""
    _kept(at_sign_in, "sign-in")
    env = agent(capsys, "tour")
    assert env["data"]["step"]["id"] == "levels"
    first = next(f for f in env["findings"] if f["code"] == "tour.sign-in-first")
    assert first["level"] == "warn" and "tour --repeat sign-in" in first["fix"]["say"]
    assert tour.WORDS["signed_out"] in env["data"]["step"]["notes"]


def test_a_failed_step_that_says_signed_out_names_the_sign_in_step(at_sign_in, capsys):
    from demo import narrate
    _kept(at_sign_in, "sign-in")
    narrate.tokens_path(engine.Clone(at_sign_in)).write_text("{}", encoding="utf-8")    # signed in: present
    assert agent(capsys, "tour")["data"]["step"]["id"] == "levels"
    _kept(at_sign_in, "levels", found=[("narrate.signed-out", {})], exit_code=1)
    env = agent(capsys, "tour")
    assert env["exit"] == 1 and env["data"]["step"]["id"] == "levels"
    assert {"tour.step-unfinished", "tour.sign-in-first"} <= set(codes_of(env))


def test_a_repeated_step_is_marked_done_once_its_verdicts_pass(at_sign_in, capsys):
    """The run's step 13: skipped, then done with --repeat, and still said skipped. Now --repeat, then verdicts that
    pass, marks it done; the tour then gives back the step it stood at."""
    clone = at_sign_in
    assert agent(capsys, "tour", "--skip", "sign-in")["data"]["step"]["id"] == "levels"
    again = agent(capsys, "tour", "--repeat", "sign-in")
    assert again["data"]["step"]["id"] == "sign-in" and again["data"]["step"]["repeat"] is True
    held = agent(capsys, "tour")                  # no verdicts yet: the repeat is given again, not marked done
    assert held["exit"] == 1 and held["data"]["step"]["id"] == "sign-in" and "sign-in" in held["data"]["skipped"]
    _kept(clone, "sign-in")
    env = agent(capsys, "tour")
    assert env["exit"] == 0 and env["data"]["step"]["id"] == "levels" and env["data"]["resumed"] is True
    assert "sign-in" in env["data"]["done"] and "sign-in" not in env["data"]["skipped"]
    assert {s["id"]: s["state"] for s in agent(capsys, "tour", "--list")["data"]["steps"]}["sign-in"] == "done"


def test_a_repeated_told_step_is_marked_done_when_the_user_goes_on(at_sign_in, capsys):
    assert agent(capsys, "tour", "--skip", "sign-in")["data"]["step"]["id"] == "levels"
    agent(capsys, "tour", "--skip", "errands")
    assert agent(capsys, "tour", "--repeat", "errands")["data"]["step"]["id"] == "errands"
    env = agent(capsys, "tour")
    assert env["data"]["step"]["id"] == "levels" and "errands" in env["data"]["done"]
    assert "errands" not in env["data"]["skipped"]


def test_next_on_the_end_step_finishes_the_tour_in_one_call(running, capsys, verdicts_pass):
    """The run's end: `tour --end` (the user said they were done) then `tour` gave the end step again, and a second
    `tour` finished. The end's words were given: one `tour` now finishes."""
    for _ in range(len(tour.STEPS)):
        if agent(capsys, "tour")["data"]["step"]["id"] == "end":
            break
    assert agent(capsys, "tour", "--end")["data"]["step"]["id"] == "end"
    env = agent(capsys, "tour")
    assert env["data"]["step"] is None and codes_of(env)[-1] == "tour.finished" and "end" in env["data"]["done"]


def test_the_gate_reads_verdicts_of_alone_and_holds_to_its_state_when_no_time_is_kept(at_sign_in, capsys,
                                                                                      monkeypatch):
    """The mock AI's page (docs/designs/mock-ai-page.md, section 5) swaps where narrate.verdicts_of reads from: the gate
    reads that function alone, so a source with no time is held to the state it says."""
    from demo import narrate
    said = {"state": "in-progress"}
    monkeypatch.setattr(narrate, "verdicts_of", lambda clone, step: narrate.Verdict(
        step, said["state"], "narrate.in-progress" if said["state"] == "in-progress" else None,
        {"step": step} if said["state"] == "in-progress" else {}))
    held = agent(capsys, "tour")
    assert held["exit"] == 1 and held["data"]["step"]["id"] == "sign-in"
    said["state"] = "none"
    assert agent(capsys, "tour")["data"]["step"]["id"] == "sign-in"
    said["state"] = "passed"
    went = agent(capsys, "tour")
    assert went["exit"] == 0 and went["data"]["step"]["id"] == "levels" and "sign-in" in went["data"]["done"]


# --- the tour's content (DR-346) --------------------------------------------------------------------------------------

def test_errands_come_after_the_requests_ticket_and_just_before_plate_which_reads_its_errand():
    order = [s.id for s in tour.STEPS]
    assert order.index("ticket") < order.index("errands") == order.index("plate") - 1
    words = tour.BY_ID["errands"].explain
    assert words.startswith("This list exists only inside the Ark") and "first app built on your own data" in words


def test_the_sign_in_step_is_in_the_pages_order_and_says_what_to_do_when_it_fails(running, capsys):
    """The tour's words give the mock AI's page's own order (demo/mockai/index.html): Open sign-ins on Domains,
    then Sign in on the page straight away, so the two never disagree; the page is already open, so the
    five-minute window is not spent waiting for it."""
    step = agent(capsys, "tour", "--step", "sign-in")["data"]["step"]
    assert step["user_does"].startswith("taps `Open sign-ins`")
    assert step["user_does"].index("Open sign-ins") < step["user_does"].index("`Sign in`")
    page = (Path(__file__).resolve().parents[3] / "demo" / "mockai" / "index.html").read_text(encoding="utf-8")
    assert page.index("Open sign-ins") < page.index("Press <strong>Sign in</strong>")
    fails = tour.SIGN_IN_FAILS
    assert fails in step["notes"]
    for outcome in ("That code did not match", "Not open for sign-ins", "This sign-in has ended", "access_denied"):
        assert outcome in fails, outcome
    assert "narrat" not in fails.lower() and "window of your own" not in fails, "the same whoever starts the sign-in"
    connector = (REPO / "docs" / "connector.md").read_text(encoding="utf-8")
    assert "**If a sign-in fails**" in connector and "access_denied" in connector


def test_the_chat_step_asks_what_brings_the_strangers_message_up_without_its_words():
    from demo import life
    step = tour.BY_ID["chat"]
    assert "someone you do not know" in step.user_does and "unread" in step.user_does
    planted = life.PLANTED["injection"]
    assert "Prize Desk" not in step.user_does + step.explain and "winner@" not in step.user_does + step.explain
    assert planted


def test_model_quality_is_told_not_shown_while_the_demo_ships_no_card(running, capsys, tmp_path, verdicts_pass):
    seen = []
    for _ in range(len(tour.STEPS) + 1):
        env = agent(capsys, "tour")
        seen += [p["id"] for p in env["data"]["passed_over"]]
        if env["data"]["step"] is None:
            break
    assert "quality" in seen
    listed = {s["id"]: s for s in agent(capsys, "tour", "--list")["data"]["steps"]}
    assert listed["quality"]["missing"] == [tour.NEEDS["quality.card"]]


def test_with_a_card_shipped_model_quality_is_shown(running, capsys):
    cards = running / "demo" / "quality" / "cards"
    cards.mkdir(parents=True)
    (cards / "made-up.json").write_text("{}", encoding="utf-8")
    listed = {s["id"]: s for s in agent(capsys, "tour", "--list")["data"]["steps"]}
    assert listed["quality"]["missing"] == []


def test_with_the_small_gpus_card_alone_model_quality_is_shown(running, capsys):
    """DR-350: the small GPU's shipped card counts too; the page shows it, and says which model it graded."""
    cards = running / "demo" / "quality" / "small-gpu" / "cards"
    cards.mkdir(parents=True)
    (cards / "made-up.json").write_text("{}", encoding="utf-8")
    listed = {s["id"]: s for s in agent(capsys, "tour", "--list")["data"]["steps"]}
    assert listed["quality"]["missing"] == []
