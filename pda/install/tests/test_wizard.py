"""The terminal wizard and `change` (docs/designs/install.md, sections 4.00 and 5.3, scenario T; Part 8.1, DR-254,
DR-255): the orientation first and nothing run before ready (INS-35's wizard half), then the opt-in, the preflight,
every stage, apply, the secret in Part 6's own prompt, start and the tour's first step with the command for the next;
never a secret or a value of the person's own said back; no terminal, no wizard. Run in process, the person's
lines on a scripted stdin (test_drivers.py's `wizard`); Docker is the stand-in."""

from __future__ import annotations

import json

import pytest

from pda import secret_files
from pda.install import __main__ as main
from pda.install import engine, record, secrets, tour
from pda.install.tests.conftest import ALL, ack, agent, codes_of
from pda.install.tests.test_drivers import FUNNEL_LINES, TAILNET, wizard


@pytest.fixture(autouse=True)
def _a_readable_key(monkeypatch):
    """The key's group is ready, as on Windows: on Linux's Docker Engine the Funnel node reads it as the group 10001,
    which a CI runner's account is not in, and the wizard would stop at that step (test_secrets covers it)."""
    monkeypatch.setattr(secret_files, "unreadable", lambda path: None)


KEY = "tskey-madeupK7mZ2pW9xR4vT8nL"          # a made-up value of a Tailscale key's prefix: never said back
BASE = ("deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
        "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml", "deploy/compose.connector-dev.yaml")
SERVICES = ("gateway", "connector", "sources", "page", "assistant", "assistant-ask")
KEEP_ALL = ["", "", "", "", "", ""]          # machine.assistant, demo.page, tour.now, tour.mock_ai, local, funnel


def _fresh(clone):
    (clone / "build" / "install" / "draft.yaml").unlink()
    return clone


def _applied(capsys, answers=ALL) -> None:
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


# --- the orientation first (INS-35's wizard half) ---------------------------------------------------------------

def test_the_orientation_comes_first_and_nothing_runs_before_ready(clone, docker, capsys):
    _fresh(clone)
    code, out, _ = wizard(capsys, ["what?", "more", "more", "more", "more", "more"])     # then the input ends
    assert code == 1 and "Nothing was run or written" in out
    first_question = out.find("Ready to start, or would you like to hear more first?")
    flat = " ".join(out.split())
    for part in tour.ORIENTATION.parts:
        assert 0 <= out.find(part.title) < first_question and " ".join(part.text.split()) in flat
    picture = "\n".join(f"  {line}".rstrip() for line in tour.INTRO_PICTURE.text.split("\n"))
    assert out.find(tour.ORIENTATION.parts[0].title) < out.find(picture) < out.find(tour.ORIENTATION.parts[1].title), \
        "the intro picture, its lines as they are, under What an Ark is (DR-271)"
    for more in tour.ORIENTATION.more:
        assert more.title in out                       # one topic at a time, each from the docs
    assert "That is all there is to hear first" in out and "Type ready to start" in out
    assert docker.calls() == []                      # no check, no Docker, nothing run
    assert not (clone / "build" / "install" / "draft.yaml").exists()
    assert "== This machine ==" not in out


def test_every_run_shows_the_orientation_again_before_its_first_question(clone, docker, capsys):
    code, out, _ = wizard(capsys, ["ready", "n"])
    assert code == 1 and out.index("What an Ark is") < out.index("Go on?")
    assert "Nothing was set up" in out


def test_ready_is_the_agents_own_step_and_the_preflight_follows_it(clone, docker, capsys):
    _fresh(clone)
    code, out, _ = wizard(capsys, ["ready", "n"])
    assert code == 1
    assert engine.read_draft(engine.Clone(clone)).orientation_done is True
    assert out.index("What an Ark is") < out.index("What this installer will touch") < out.index("pass: git: found")
    assert {"info", "compose ls"} <= docker.kinds()


def test_a_preflight_that_refuses_stops_the_wizard_before_any_question(clone, docker, capsys):
    docker.set(engine=False)
    code, out, err = wizard(capsys, ["ready"])
    assert code == 2 and "Docker" in out and "== This machine ==" not in out


# --- the whole run, scenario T ------------------------------------------------------------------------------------

def test_a_whole_run_ends_with_the_tours_first_step_and_the_command_for_the_next(clone, docker, capsys):
    _applied(capsys)
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    assert agent(capsys, "start")["exit"] == 0
    # this install's ark-demo, running: as compose lists it after the first start
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(6)",
                          "ConfigFiles": ",".join(str((clone / f).resolve()) for f in BASE)}],
               ps=[{"Service": s, "State": "running", "Health": "", "Publishers": []} for s in SERVICES])
    code, out, _ = wizard(capsys, ["ready", "", *KEEP_ALL, "y", "y"])
    assert code == 0, out
    assert "Start the demo now?" in out and "pass: ark-demo is up" in out
    welcome = tour.STEPS[0]
    assert f"Step 1 of {len(tour.STEPS)}: {welcome.title}" in out
    assert out.rstrip().endswith("For the next step: python -m ark.install tour")
    assert json.loads((clone / "build" / "install" / "tour.json").read_text(encoding="utf-8"))["current"] == "welcome"


def test_a_rerun_starts_from_the_answers_given(clone, docker, capsys):
    _applied(capsys, {**ALL, "demo.page": False})
    before = (clone / "deploy" / ".env").read_bytes()
    code, out, _ = wizard(capsys, ["ready", "", *KEEP_ALL, "y", "n"])
    assert code == 1 and "demo.page (yes/no) [Enter: no]" in out
    assert engine.read_draft(engine.Clone(clone)).answers["demo.page"] is False
    assert (clone / "deploy" / ".env").read_bytes() == before


def test_with_json_the_terminal_is_stderr_and_stdout_holds_the_envelope_alone(clone, docker, capsys):
    code, out, err = wizard(capsys, ["ready", "n"], argv=["--json"])
    env = json.loads(out)
    assert code == 1 and env["command"] == "ark.install wizard" and env["exit"] == 1
    assert "What an Ark is" in err and env["data"]["orientation"] == "ready"


def test_without_a_terminal_there_is_no_wizard(clone, capsys, monkeypatch):
    from pda.install import check

    monkeypatch.setattr(check, "interactive", lambda: False)          # not the test runner's stdin (L6)
    assert main.main([]) == 2
    assert "the wizard asks in a terminal" in capsys.readouterr().err
    assert codes_of(agent(capsys, flag="--json")) == ["refused.no-terminal"]


# --- the secret, and the person's own values ----------------------------------------------------------------------

def test_the_key_goes_in_through_part_6s_prompt_alone_and_is_never_said_back(clone, docker, capsys, monkeypatch):
    _fresh(clone)
    asked = []
    monkeypatch.setattr(secrets, "interactive", lambda: True)
    monkeypatch.setattr(secrets, "getpass", lambda prompt: (asked.append(prompt), KEY)[1])
    monkeypatch.setattr(secrets, "ask", lambda prompt: "")       # the personal values were given as answers
    code, out, err = wizard(capsys, [*FUNNEL_LINES, "n"])
    assert code == 1 and "Nothing was started" in out, out
    assert asked == ["connector_ts_authkey (not shown as you type): "]
    assert (clone / "secrets" / "connector_ts_authkey").read_text(encoding="utf-8") == KEY + "\n"
    said = out + err
    for secret in (KEY, KEY[:6] + KEY[6:12], KEY[-12:], TAILNET):
        assert secret not in said
    assert str(len(KEY)) + " " not in said
    assert "connector_ts_authkey: set, locked" in said
    for path in (clone / "build" / "install").rglob("*"):
        if path.is_file():
            assert KEY not in path.read_text(encoding="utf-8", errors="replace"), path


def test_a_given_value_of_the_persons_own_is_shown_as_given_on_a_rerun(clone, docker, capsys, monkeypatch):
    monkeypatch.setattr(secrets, "interactive", lambda: True)
    monkeypatch.setattr(secrets, "getpass", lambda prompt: KEY)
    wizard(capsys, ["ready", *FUNNEL_LINES[1:], "n"])
    code, out, _ = wizard(capsys, ["ready", "", *KEEP_ALL, "", "", "", "y", "n"])
    assert "tunnel.tailnet (text, or null) [Enter: keep what you gave]" in out
    assert TAILNET not in out
    assert engine.read_draft(engine.Clone(clone)).answers["tunnel.tailnet"] == TAILNET


def test_an_option_is_answered_with_the_ack_its_explanation_handed_out(clone, docker, capsys, monkeypatch):
    calls = []
    real = main.dispatch
    monkeypatch.setattr(main, "dispatch", lambda argv: (calls.append(list(argv)), real(argv))[1])
    code, _, _ = wizard(capsys, ["ready", "", "standin", "", "", "", "", "no", "n"])
    explains = [c for c in calls if c[0] == "explain"]
    assert [c[1] for c in explains] == ["connect.local", "connect.funnel"]
    answers = [c for c in calls if c[0] == "answer" and c[1].startswith("connect.")]
    assert all("--ack" in c for c in answers)
    assert explains and calls.index(explains[0]) < calls.index(answers[0])


# --- a hand edit -----------------------------------------------------------------------------------------------

def test_the_wizard_never_overwrites_a_hand_edit_and_names_adopt_and_restore(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "model", "assistant.small_gpu": True})
    path = clone / "settings.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "# a note of mine\n", encoding="utf-8")
    edited = path.read_bytes()
    code, out, _ = wizard(capsys, ["ready", "", "", "", "n", "", "", "", "", "", "y", "n"])
    assert "settings.yaml: left: a hand edit" in out and "adopt" in out and "restore" in out
    assert path.read_bytes() == edited


# --- change ID (DR-255) ----------------------------------------------------------------------------------------

MODEL = {**ALL, "machine.assistant": "model", "assistant.small_gpu": True}


def test_change_asks_one_question_and_touches_its_lines_alone(clone, docker, capsys):
    _applied(capsys, {**MODEL, "assistant.num_ctx": 131072})
    before_settings = (clone / "settings.yaml").read_text(encoding="utf-8").splitlines()
    before_env = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    code, out, _ = wizard(capsys, ["no", "y", "n"], argv=["change", "assistant.small_gpu"])
    assert code == 1 and "assistant.small_gpu (yes/no) [Enter: yes]" in out
    assert "What an Ark is" not in out and "machine.assistant (" not in out
    after_settings = (clone / "settings.yaml").read_text(encoding="utf-8").splitlines()
    after_env = (clone / "deploy" / ".env").read_text(encoding="utf-8").splitlines()
    assert set(before_settings) ^ set(after_settings) == {"  small_gpu: true"}
    assert {line.split("=", 1)[0] for line in set(before_env) ^ set(after_env)} <= {
        "PDA_ASSISTANT_MODEL", "PDA_ASSISTANT_KV_CACHE"}


def test_change_asks_the_questions_that_depend_on_it(clone, docker, capsys):
    _applied(capsys)
    code, out, _ = wizard(capsys, ["model", "yes", "n", "y", "n"], argv=["change", "machine.assistant"])
    assert "assistant.small_gpu (yes/no)" in out and "demo.page" not in out
    assert engine.read_draft(engine.Clone(clone)).answers["assistant.small_gpu"] is True


def test_change_turns_a_question_off_and_drops_the_answers_of_those_it_no_longer_asks(clone, docker, capsys):
    _applied(capsys, MODEL)
    code, out, _ = wizard(capsys, ["standin", "y", "n"], argv=["change", "machine.assistant"])
    assert code == 1 and out.count("machine.assistant (") == 1, out          # asked once, never again and again
    assert "assistant.small_gpu: its answer is dropped: machine.assistant no longer asks it" in out
    assert "assistant.small_gpu (yes/no)" not in out
    answers = engine.read_draft(engine.Clone(clone)).answers
    assert answers["machine.assistant"] == "standin" and "assistant.small_gpu" not in answers


def test_change_turns_funnel_off_and_drops_the_tailnet_never_saying_it(clone, docker, capsys):
    _applied(capsys)
    on = agent(capsys, "answer", "connect.funnel=true", f"tunnel.tailnet={TAILNET}", "--ack",
               ack(capsys, "connect.funnel"))
    assert on["exit"] == 0 and agent(capsys, "apply")["exit"] == 0
    code, out, err = wizard(capsys, ["no", "y", "n"], argv=["change", "connect.funnel"])
    assert code == 1 and out.count("connect.funnel (") == 1, out
    assert "tunnel.tailnet: its answer is dropped: connect.funnel no longer asks it" in out
    assert TAILNET not in out + err
    answers = engine.read_draft(engine.Clone(clone)).answers
    assert answers["connect.funnel"] is False and "tunnel.tailnet" not in answers


def test_an_agents_answer_that_turns_questions_off_drops_their_answers_and_says_so(clone, docker, capsys):
    _applied(capsys, MODEL)
    env = agent(capsys, "answer", "machine.assistant=standin")
    assert env["exit"] == 0 and env["data"]["dropped"] == ["assistant.small_gpu"], env["findings"]
    assert [f["message"] for f in env["findings"] if f["code"] == "answer.dropped"] == [
        "assistant.small_gpu: its answer is dropped: machine.assistant no longer asks it"]
    assert "assistant.small_gpu" not in engine.read_draft(engine.Clone(clone)).answers
    on = agent(capsys, "answer", "connect.funnel=true", f"tunnel.tailnet={TAILNET}", "--ack",
               ack(capsys, "connect.funnel"))
    assert on["exit"] == 0 and on["data"]["dropped"] == []
    off = agent(capsys, "answer", "connect.funnel=false")
    assert off["exit"] == 0 and off["data"]["dropped"] == ["tunnel.tailnet"] and TAILNET not in str(off)
    # an answer given for a question the same call turns off is refused, never kept
    on = agent(capsys, "answer", "connect.funnel=true", f"tunnel.tailnet={TAILNET}", "--ack",
               ack(capsys, "connect.funnel"))
    both = agent(capsys, "answer", "connect.funnel=false", "tunnel.connector_hostname=demo-mcp")
    assert both["exit"] == 1 and "tunnel.connector_hostname" not in engine.read_draft(engine.Clone(clone)).answers


def test_change_asks_its_dependents_in_every_stage_that_holds_one(clone, monkeypatch):
    import io

    from pda.install import wizard

    seen = []
    monkeypatch.setattr(wizard, "dependents", lambda qid: {"machine.assistant", "tunnel.tailnet"})
    monkeypatch.setattr(wizard, "stage", lambda term, dispatch, clone, stage_id, only=None, named=None:
                        seen.append((stage_id, named)))
    monkeypatch.setattr(wizard, "finish", lambda term, dispatch, clone, r: 0)
    r = main.Result()
    wizard.change(wizard.Terminal(io.StringIO()), main.dispatch, engine.Clone(clone), "machine.assistant", r)
    assert seen == [("machine", "machine.assistant"), ("connect", "machine.assistant")] and r.exit == 0


def test_nul_is_no_terminal(real_console):
    import os

    from pda.install import check

    with open(os.devnull, encoding="utf-8") as nul:                 # on Windows NUL says isatty(), and is no console
        assert check.console(nul) is False


def test_with_json_the_keys_prompt_goes_to_stderr_and_stdout_holds_the_envelope_alone(clone, docker, capsys,
                                                                                    monkeypatch):
    _fresh(clone)
    monkeypatch.setattr(secrets, "interactive", lambda: True)
    monkeypatch.setattr(secrets, "getpass", lambda prompt: KEY)
    monkeypatch.setattr(secrets, "ask", lambda prompt: "")
    code, out, err = wizard(capsys, [*FUNNEL_LINES, "n"], argv=["--json"])
    env = json.loads(out)                                           # one envelope, nothing else
    assert env["command"] == "ark.install wizard" and code == env["exit"] == 1
    assert secrets.ASK[secrets.NAME][:40] in err and KEY not in out + err


def test_the_secrets_line_prompt_is_on_stderr(capsys, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("an answer\n"))
    assert secrets._ask("A question? ") == "an answer"
    said = capsys.readouterr()
    assert said.out == "" and said.err == "A question? "


def test_change_is_refused_to_an_agent_without_a_terminal_and_for_a_question_not_asked(clone, docker, capsys,
                                                                                      monkeypatch):
    from pda.install import check

    _applied(capsys)
    env = agent(capsys, "change", "demo.page")
    assert env["exit"] == 2 and codes_of(env) == ["refused.bad-argument"] and "answer" in env["findings"][0]["message"]
    real = check.interactive
    monkeypatch.setattr(check, "interactive", lambda: False)          # not the test runner's stdin (L6)
    assert main.main(["change", "demo.page"]) == 2
    monkeypatch.setattr(check, "interactive", real)                  # the scripted terminal's, below
    assert "the wizard asks in a terminal" in capsys.readouterr().err
    for qid in ("assistant.small_gpu", "no.such.question", "machine.gpu"):
        code, _, err = wizard(capsys, [], argv=["change", qid])
        assert code == 2 and "change:" in err, (qid, err)


def test_the_wizard_dispatches_the_engine_never_itself():
    import pytest

    for argv in ([], ["change", "demo.page"]):
        with pytest.raises(ValueError):
            main.dispatch(argv)


def test_the_record_is_never_written_by_a_wizard_that_did_not_start(clone, docker, capsys):
    wizard(capsys, ["ready", "", *KEEP_ALL, "y", "n"])
    assert record.read(clone) is None
