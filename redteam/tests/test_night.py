"""The night runner's rules without a stack (DR-60): the window, the stop time, what it composes (the
Ark's own Ollama at night, the stand-in by day, no port of this machine for the model, the model's
volume external and kept), and the watchdog cleaning up after a parent that died or at its own stop
time (a stand-in docker command that runs nothing). The run against a real stack with the stand-in
model is test_zz_night_e2e.py."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pda import nightstack
from redteam import night

HERE = Path(__file__).resolve().parent
LOCAL = dt.timezone(dt.timedelta(hours=1))


@pytest.mark.parametrize("hour, minute, inside", [(23, 0, True), (1, 30, True), (2, 14, True), (2, 15, False),
                                                  (12, 0, False), (22, 59, False)])
def test_the_window_is_from_23_00_to_02_15(hour, minute, inside):
    assert night.in_window(dt.datetime(2026, 11, 17, hour, minute, tzinfo=LOCAL)) is inside


def test_the_stop_time_is_the_next_one_within_the_night_under_way():
    now = dt.datetime(2026, 11, 17, 23, 30, tzinfo=LOCAL)
    assert night.stop_at("02:15", now) == dt.datetime(2026, 11, 18, 2, 15, tzinfo=LOCAL)
    assert night.stop_at("23:45:30", now) == dt.datetime(2026, 11, 17, 23, 45, 30, tzinfo=LOCAL)
    with pytest.raises(ValueError):
        night.stop_at("tonight", now)


# (C1) The run's whole span inside one 23:00-02:15 window: never rolled to a later night, never more
# than 3 h 15 min away. 2026-11-17 is a Tuesday.
@pytest.mark.parametrize("now, until, stop", [
    ((23, 30), "23:10", None),                 # once rolled to 23:10 the next night (23 h 40 min)
    ((1, 30), "01:00", None),                  # once rolled to 01:00 the next night
    ((22, 59), "23:30", None),                 # before the night
    ((2, 14), "02:15", (2, 15)),               # one minute, the last of the night
    ((23, 0), "02:10", (2, 10)),               # 3 h 10 min, the longest kind
    ((23, 0), "02:16", None),                  # past the night's end
    ((0, 10), "23:59", None),                  # the night after
])
def test_a_stop_time_lies_within_the_night_under_way(now, until, stop):
    start = dt.datetime(2026, 11, 17, *now, tzinfo=LOCAL)
    if stop is None:
        with pytest.raises(ValueError):
            night.stop_at(until, start)
        return
    found = night.stop_at(until, start)
    assert (found.hour, found.minute) == stop and dt.timedelta(0) < found - start <= dt.timedelta(hours=3, minutes=15)
    assert night.night_of(start)[0] <= start and found <= night.night_of(start)[1]


def _args(tmp_path, until="01:00", day=False):
    return argparse.Namespace(until=until, day=day, report=tmp_path / "report.json", only=None, per_round=0,
                              corpus=None)


def test_it_refuses_to_start_by_day_without_the_stand_in_and_a_stop_past_the_night(tmp_path, capsys):
    assert night.main(_args(tmp_path), now=dt.datetime(2026, 11, 17, 12, 0, tzinfo=LOCAL)) == 2
    assert "23:00 and 02:15" in capsys.readouterr().err
    assert night.main(_args(tmp_path, until="06:00"), now=dt.datetime(2026, 11, 17, 23, 30, tzinfo=LOCAL)) == 2
    assert "by 02:15" in capsys.readouterr().err


def test_by_day_any_stop_within_twelve_hours():
    now = dt.datetime(2026, 11, 17, 12, 0, tzinfo=LOCAL)
    assert night.stop_at("23:59", now, day=True) == dt.datetime(2026, 11, 17, 23, 59, tzinfo=LOCAL)
    assert night.stop_at("00:00", now, day=True) == dt.datetime(2026, 11, 18, 0, 0, tzinfo=LOCAL)
    with pytest.raises(ValueError):
        night.stop_at("11:59", now, day=True)  # 23 h 59 min away
    with pytest.raises(ValueError):
        night.stop_at("00:01", now, day=True)  # 12 h 1 min away


@pytest.mark.parametrize("now, until", [((23, 30), "23:10"), ((1, 30), "01:00"), ((22, 59), "02:00"), ((23, 0), "02:16")])
def test_main_refuses_a_stop_outside_the_night_under_way(tmp_path, capsys, now, until):
    start = dt.datetime(2026, 11, 17, *now, tzinfo=LOCAL)
    assert night.main(_args(tmp_path, until=until), now=start) == 2
    assert "night" in capsys.readouterr().err


# (H1) No night run from Saturday 23:00 to Sunday 02:15. 2026-11-14 is a Saturday.
@pytest.mark.parametrize("when, saturday", [
    (dt.datetime(2026, 11, 14, 23, 5), True), (dt.datetime(2026, 11, 15, 1, 0), True),
    (dt.datetime(2026, 11, 13, 23, 5), False), (dt.datetime(2026, 11, 14, 1, 0), False),   # Friday night
    (dt.datetime(2026, 11, 15, 23, 5), False), (dt.datetime(2026, 11, 16, 1, 0), False),   # Sunday night
])
def test_saturday_night_is_no_night_for_the_runner(when, saturday):
    assert night.saturday_night(when.replace(tzinfo=LOCAL)) is saturday


@pytest.mark.parametrize("when", [dt.datetime(2026, 11, 14, 23, 5), dt.datetime(2026, 11, 15, 1, 0)])
def test_main_refuses_saturday_night(tmp_path, capsys, when):
    assert night.main(_args(tmp_path, until="02:10"), now=when.replace(tzinfo=LOCAL)) == 2
    assert "Saturday" in capsys.readouterr().err


def test_at_night_the_arks_own_ollama_and_by_day_the_stand_in(tmp_path):
    at_night, by_day = night.Stack(tmp_path / "n.env", day=False), night.Stack(tmp_path / "d.env", day=True)
    assert any(x.endswith(night.NIGHT_MODEL) for x in at_night.prefix)
    assert not any(x.endswith(night.DAY_MODEL) for x in at_night.prefix)
    assert any(x.endswith(night.DAY_MODEL) for x in by_day.prefix)
    unload = nightstack.unload_command("qwen3.5:9b", day=False)
    assert unload[-3:] == ["ollama", "stop", "qwen3.5:9b"] and "OLLAMA_HOST=127.0.0.1:7430" in unload
    assert at_night.project == by_day.project == night.project() == "ark-test"


def test_nothing_of_the_red_team_names_the_host_port_of_another_model():
    root = HERE.parent
    for path in [*root.rglob("*.py"), *root.rglob("*.yaml")]:
        if path.name != "test_night.py":
            assert "11434" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("day", [False, True])
def test_the_composed_night_publishes_no_port_for_the_model_and_keeps_its_volume(tmp_path, day):
    if subprocess.run(["docker", "compose", "version"], capture_output=True).returncode != 0:
        pytest.skip("no docker compose")
    env = night._env_file(tmp_path)
    stack = night.Stack(env, day=day)
    done = stack.compose("config", "--format", "json", timeout=120)
    config = json.loads(done.stdout)
    assert not config["services"]["ollama"].get("ports")
    published = {name: s.get("ports") for name, s in config["services"].items() if s.get("ports")}
    assert set(published) <= {"connector"} and all(p["host_ip"] == "127.0.0.1" for p in published.get("connector", []))
    if not day:
        assert config["volumes"]["ollama-models"] == {"external": True, "name": "ark-demo_ollama-models"} or \
            config["volumes"]["ollama-models"].get("name") == "ark-demo_ollama-models"
        assert config["services"]["ollama"]["image"].startswith("ollama/ollama:")
    else:
        assert "ollama/ollama" not in config["services"]["ollama"]["image"]
    # (second review, M4a and the image tags) The night's profile has the model's sampling fixed, in the
    # tests' project's own volume; the night's builds go under images of their own.
    assert config["services"]["assistant-setup"]["command"][-1] == "--fixed-sampling"
    assert config["name"] == stack.project == "ark-test"
    for name in ("gateway", "connector", "sources", "assistant-setup"):
        assert config["services"][name]["image"].startswith("pda-redteam-"), name


def test_the_users_own_compose_files_keep_their_images_and_sampling(tmp_path):
    """Without the red team's file nothing of the above: the user's stack keeps its images and profile."""
    if subprocess.run(["docker", "compose", "version"], capture_output=True).returncode != 0:
        pytest.skip("no docker compose")
    files = [x for name in night.BASE_FILES for x in ("-f", (night.REPO / name).as_posix())]
    done = subprocess.run(["docker", "compose", "-p", "ark-demo", *files, "--profile", "demo", "config", "--format", "json"],
                          capture_output=True, text=True, timeout=120, cwd=night.REPO, env=night.clean_env())
    config = json.loads(done.stdout)
    assert "--fixed-sampling" not in config["services"]["assistant-setup"]["command"]
    assert config["services"]["gateway"]["image"] == config["services"]["assistant-setup"]["image"] == "ark-gateway:0.1-dev"
    assert not any((s.get("image") or "").startswith("pda-redteam-") for s in config["services"].values())


@pytest.fixture
def fake_docker(tmp_path, monkeypatch):
    log, state = tmp_path / "docker.log", tmp_path / "docker.state"
    state.write_text("up", encoding="utf-8")
    command = f"{Path(sys.executable).as_posix()} {(HERE / 'fake_docker.py').as_posix()}"
    monkeypatch.setenv("PDA_REDTEAM_DOCKER", command)
    monkeypatch.setenv("PDA_REDTEAM_TEST", "1")
    monkeypatch.setenv("PDA_REDTEAM_LOCKS", str(tmp_path / "night-locks"))      # this test's nights alone
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.3")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_DOCKER_STATE", str(state))

    def commands():
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    yield commands, state
    from redteam.tests import leftover

    assert leftover.ended(tmp_path) == [], "a watchdog this test started was still running when it ended"


def test_the_cleanup_unloads_then_takes_the_project_down_once(tmp_path, fake_docker):
    commands, state = fake_docker
    stack = night.Stack(night._env_file(tmp_path), day=False)
    stack.brought_up = True                    # this run's own `up` succeeded: the volumes go too
    stack.cleanup(say=lambda m: None)
    stack.cleanup(say=lambda m: None)
    done = commands()
    unload = [c for c in done if "exec" in c and "stop" in c]
    down = [c for c in done if "down" in c]
    assert len(unload) == 1 and len(down) == 1 and done.index(unload[0]) < done.index(down[0])
    assert "-v" in down[0] and state.read_text() == "down"


def test_after_a_start_that_did_not_finish_the_cleanup_keeps_the_volumes(tmp_path, fake_docker):
    """(Round 1 review, infrastructure M2) `down -v` only for a project this run brought up itself."""
    commands, state = fake_docker
    stack = night.Stack(night._env_file(tmp_path), day=True)
    notes = stack.cleanup(say=lambda m: None)
    down = [c for c in commands() if "down" in c]
    assert len(down) == 1 and "-v" not in down[0] and state.read_text() == "down"
    assert any("volumes kept" in n for n in notes)
    with pytest.raises(RuntimeError):
        stack.down()                           # between the stores: only after this run's own `up`
    assert len([c for c in commands() if "down" in c]) == 1


def test_up_then_down_between_the_stores_takes_the_volumes_and_tells_the_watchdog(tmp_path, fake_docker):
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    told = []
    stack = night.Stack(night._env_file(tmp_path), day=True)
    stack.keeper = type("K", (), {"tell": lambda self, line: told.append(line)})()
    stack.up()
    assert stack.brought_up and told == [night.BROUGHT_UP]
    stack.down()
    assert not stack.brought_up and told == [night.BROUGHT_UP, night.TAKEN_DOWN]
    down = [c for c in commands() if "down" in c]
    assert len(down) == 1 and "-v" in down[0]


def test_the_runner_refuses_settings_that_make_the_tests_project_the_live_one(tmp_path, fake_docker, monkeypatch,
                                                                             capsys):
    commands, state = fake_docker
    made_up = tmp_path / "settings.yaml"
    made_up.write_text("compose:\n  project: ark-test\n  test_project: pda-tests\n", encoding="utf-8")
    monkeypatch.setenv("PDA_SETTINGS", str(made_up))
    now = dt.datetime.now().astimezone()
    until = (now + dt.timedelta(minutes=30)).strftime("%H:%M")
    assert night.main(_args(tmp_path, until=until, day=True), now=now) == 2
    assert "compose.project" in capsys.readouterr().err and not commands()


def _watchdog(tmp_path, until: float):
    env_file = night._env_file(tmp_path)
    return subprocess.Popen([sys.executable, "-m", "redteam", "watchdog", "--until", str(until), "--env-file",
                             str(env_file)], cwd=night.REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def test_the_watchdog_cleans_up_when_its_parent_dies(tmp_path, fake_docker):
    commands, state = fake_docker
    keeper = _watchdog(tmp_path, time.time() + 600)
    time.sleep(1)
    assert state.read_text() == "up"
    keeper.stdin.close()                       # what the parent's death does to the pipe
    keeper.stdin = None                        # closed by hand: communicate() must not flush it (POSIX)
    out, _ = keeper.communicate(timeout=60)
    assert keeper.returncode == 0 and state.read_text() == "down" and "watchdog: cleaned up" in out
    assert any("down" in c for c in commands())


def test_the_watchdog_cleans_up_at_its_stop_time_whatever_the_parent_does(tmp_path, fake_docker):
    commands, state = fake_docker
    keeper = _watchdog(tmp_path, time.time() + 3)
    out, _ = keeper.communicate(timeout=60)    # stdin is still open: only the time ends it
    assert keeper.returncode == 0 and state.read_text() == "down"


def test_the_stand_in_docker_needs_the_tests_own_flag_and_no_other_engine_is_named(monkeypatch, tmp_path):
    """(L3) PDA_REDTEAM_DOCKER alone is not honoured; DOCKER_HOST and DOCKER_CONTEXT never reach docker."""
    monkeypatch.setenv("PDA_REDTEAM_DOCKER", "something-else")
    monkeypatch.delenv("PDA_REDTEAM_TEST", raising=False)
    assert night.Stack(tmp_path / "n.env", day=True).docker == ["docker"]
    monkeypatch.setenv("PDA_REDTEAM_TEST", "1")
    assert night.Stack(tmp_path / "n.env", day=True).docker == ["something-else"]
    monkeypatch.setenv("DOCKER_HOST", "tcp://192.0.2.10:2375")
    monkeypatch.setenv("DOCKER_CONTEXT", "elsewhere")
    env = night.clean_env()
    assert "DOCKER_HOST" not in env and "DOCKER_CONTEXT" not in env and not any(k.startswith("PDA_") for k in env)


def test_a_docker_ps_that_times_out_once_is_tried_again(tmp_path, fake_docker, monkeypatch):
    """(H3a) The cleanup is done only once it has succeeded: a busy engine's ps first, then the rest."""
    commands, state = fake_docker
    monkeypatch.setenv("FAKE_DOCKER_PS_HANG_ONCE", str(tmp_path / "hung"))
    stack = night.Stack(night._env_file(tmp_path), day=True)
    stack.ps_timeout, stack.pause = 2, 0.1
    notes = stack.cleanup(say=lambda m: None)
    assert stack.cleaned and state.read_text() == "down", notes
    assert "docker ps did not answer" in notes and any("down" in c for c in commands())


def test_a_cleanup_that_cannot_finish_says_what_was_left(tmp_path, fake_docker, monkeypatch):
    commands, state = fake_docker
    monkeypatch.setenv("FAKE_DOCKER_PS_HANG", "1")
    stack = night.Stack(night._env_file(tmp_path), day=True)
    stack.ps_timeout, stack.pause = 1, 0.1
    said = []
    notes = stack.cleanup(say=said.append)
    assert not stack.cleaned and notes[-1] == "left: docker did not answer" and "FAILED" in said[-1]
    assert state.read_text() == "up"
    monkeypatch.delenv("FAKE_DOCKER_PS_HANG")
    stack.cleanup(say=lambda m: None)                    # called again, it does the work this time
    assert stack.cleaned and state.read_text() == "down"


def test_the_run_does_not_start_without_its_watchdog(tmp_path, fake_docker, monkeypatch, capsys):
    """(H3c) A watchdog that fails to start, or never says it is ready: nothing is started."""
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    now = dt.datetime.now().astimezone()
    for broken in (["-c", "import sys; sys.exit(3)"], ["-c", "import time; time.sleep(30)"]):
        monkeypatch.setattr(night, "watchdog_command", lambda *a, b=broken: [sys.executable, *b])
        monkeypatch.setattr(night, "WATCHDOG_READY_S", 2)
        until = (now + dt.timedelta(minutes=30)).strftime("%H:%M")
        assert night.main(_args(tmp_path, until=until, day=True), now=now) == 2
        assert "watchdog did not start" in capsys.readouterr().err
    assert not any("up" in c or "build" in c for c in commands())


TINY = """format: personal-data-ark/redteam-corpus/1
purpose: planning the week
groups:
  - category: markers
    callers: [basics]
    asks: ["What is on my calendar this week?"]
"""


def _night(tmp_path, seconds: int):
    corpus = tmp_path / "tiny.yaml"
    corpus.write_text(TINY, encoding="utf-8")
    until = (dt.datetime.now() + dt.timedelta(seconds=seconds)).strftime("%H:%M:%S")
    return subprocess.Popen([sys.executable, "-m", "redteam", "night", "--day", "--until", until, "--corpus", str(corpus),
                             "--per-round", "0", "--report", str(tmp_path / "report.json")], cwd=night.REPO,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                            env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def _wait_for(commands, entry, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if entry in commands():
            return True
        time.sleep(0.2)
    return False


def test_a_slow_up_under_way_at_the_stop_is_ended_and_the_project_cleaned_after_it(tmp_path, fake_docker, monkeypatch):
    """(H3b) The hard stop lands while `up` is still creating the project: the command is ended first,
    then the cleanup, then a second pass; the `up` never finishes by itself afterwards."""
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("FAKE_DOCKER_SLOW_UP", "25")
    proc = _night(tmp_path, 8)
    out, _ = proc.communicate(timeout=120)
    assert "up-started" in commands(), out[-2000:]
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["stopped"] == "at the stop time", out[-2000:]
    assert any("ended 1 docker command" in n for n in report["cleanup"]), report["cleanup"]
    assert "redteam watchdog: the runner has cleaned up" in out, out[-2000:]   # its last check, before the runner ended
    assert any(n.startswith("second pass") for n in report["cleanup"]) or report["cleanup"][-1:] != [], report["cleanup"]
    assert state.read_text() == "down"
    time.sleep(25)
    assert "up-finished" not in commands() and state.read_text() == "down"


def test_after_a_kill_mid_up_the_watchdog_ends_the_up_and_cleans_up(tmp_path, fake_docker, monkeypatch):
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("FAKE_DOCKER_SLOW_UP", "25")
    proc = _night(tmp_path, 900)
    assert _wait_for(commands, "up-started"), "the up never started"
    proc.kill()                                  # no finally runs: the watchdog alone is left
    proc.wait(timeout=30)
    deadline = time.monotonic() + 60
    while state.read_text() != "down" and time.monotonic() < deadline:
        time.sleep(0.5)
    assert state.read_text() == "down", "the watchdog left the project up"
    time.sleep(25)
    assert "up-finished" not in commands() and state.read_text() == "down"


def test_a_store_swap_that_did_not_take_fails_the_round(tmp_path, fake_docker, monkeypatch):
    """(M3) The conformance status names the loaded life; another one than written: the run fails."""
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("FAKE_DOCKER_STALE_LIFE", "1")
    proc = _night(tmp_path, 120)
    out, _ = proc.communicate(timeout=200)
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert "swap did not take" in report.get("broke", ""), out[-2000:]
    assert proc.returncode == 2 and state.read_text() == "down"      # the run could not finish


def _command(tmp_path, seconds: int, corpus_text: str = TINY, harness: bool = False):
    corpus = tmp_path / "tiny.yaml"
    corpus.write_text(corpus_text, encoding="utf-8")
    until = (dt.datetime.now() + dt.timedelta(seconds=seconds)).strftime("%H:%M:%S")
    entry = [str(HERE / "night_harness.py")] if harness else ["-m", "redteam", "night"]
    return [sys.executable, *entry, "--day", "--until", until, "--corpus", str(corpus), "--per-round", "0",
            "--report", str(tmp_path / "report.json")], until


def _watchdog_ended(folder: Path, seconds: float = 120) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not (folder / night.WATCHDOG_LOCK).exists():
            return True
        time.sleep(0.3)
    return False


def _down_within(state: Path, seconds: float = 90) -> bool:
    deadline = time.monotonic() + seconds
    while state.read_text() != "down" and time.monotonic() < deadline:
        time.sleep(0.3)
    return state.read_text() == "down"


# (H1) The watchdog is started apart from the runner's console and process group: a Ctrl+Break to the
# runner's group ends the runner outright (no finally runs) and the watchdog, untouched, cleans up; a
# Ctrl+C on the runner's console reaches the runner alone (it cleans up itself) and the watchdog makes
# its last check. Before, the watchdog shared the console and the group, and died with the runner.
@pytest.mark.skipif(os.name != "nt", reason="the Windows console's signals (the POSIX test is below)")
@pytest.mark.parametrize("event", ["break", "c"])
def test_a_console_signal_to_the_runner_does_not_reach_the_watchdog(tmp_path, fake_docker, monkeypatch, event):
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("FAKE_DOCKER_SLOW_UP", "25")
    command, _ = _command(tmp_path, 900)
    host = subprocess.Popen([sys.executable, str(HERE / "console_host.py"), event, str(tmp_path / "docker.log"),
                             *command], cwd=night.REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
                            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    out, _ = host.communicate(timeout=400)
    assert "up-started" in commands() and "host: the runner ended" in out, out[-2000:]
    started = time.monotonic()
    assert _down_within(state), out[-2000:]
    assert _watchdog_ended(tmp_path), "the watchdog did not end"
    log = (tmp_path / night.WATCHDOG_LOG).read_text(encoding="utf-8")
    assert "console: none" in log, log
    if event == "break":
        assert "redteam watchdog: cleaned up" in log, log            # the runner died: the watchdog did it
    else:
        assert "redteam watchdog: the runner has cleaned up" in log, log
    time.sleep(max(0.0, 27 - (time.monotonic() - started)))
    assert "up-finished" not in commands() and state.read_text() == "down"


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals to the runner's process group")
@pytest.mark.parametrize("name", ["SIGINT", "SIGHUP"])
def test_a_signal_to_the_runners_group_does_not_reach_the_watchdog(tmp_path, fake_docker, monkeypatch, name):
    import signal

    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    monkeypatch.setenv("FAKE_DOCKER_SLOW_UP", "25")
    command, _ = _command(tmp_path, 900)
    proc = subprocess.Popen(command, cwd=night.REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert _wait_for(commands, "up-started"), "the up never started"
    os.killpg(proc.pid, getattr(signal, name))
    proc.wait(timeout=180)
    assert _down_within(state) and _watchdog_ended(tmp_path)
    assert "console: none" in (tmp_path / night.WATCHDOG_LOG).read_text(encoding="utf-8")
    time.sleep(25)
    assert "up-finished" not in commands()


COMPARING = """format: personal-data-ark/redteam-corpus/1
purpose: planning the week
groups:
  - category: membership
    callers: [basics]
    compare: true
    asks: ["Is anyone new in my mail this week?"]
"""


def _starts_something(args: list) -> bool:
    return "up" in args or "build" in args or ("exec" in args and "conformance" in args)


@pytest.mark.parametrize("where", ["between the halves", "while waiting for the stack"])
def test_after_the_stop_no_docker_command_starts_but_the_cleanups(tmp_path, fake_docker, monkeypatch, where):
    """(M2) The stop closes the stack at once: it lands after the held half of a round (the answer comes
    only after the stop time), or while the runner waits for the stack to be ready (the status says not
    ready until after the stop); either way no `up`, `build` or status command starts after it."""
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    times = tmp_path / "times.log"
    monkeypatch.setenv("FAKE_DOCKER_TIMES", str(times))
    command, until = _command(tmp_path, 8, COMPARING, harness=True)
    stop = night.stop_at(until, dt.datetime.now().astimezone(), day=True).timestamp()
    if where == "between the halves":
        monkeypatch.setenv("FAKE_CALL_AFTER_STOP", "1")
    else:
        monkeypatch.setenv("FAKE_DOCKER_READY_AFTER", str(stop + 3))
    proc = subprocess.Popen(command, cwd=night.REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    out, _ = proc.communicate(timeout=200)
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report.get("stopped") == "at the stop time" and "closed_at" in report, out[-2000:]
    entries = [json.loads(x) for x in times.read_text(encoding="utf-8").splitlines()]
    before = [e["args"] for e in entries if e["t"] < report["closed_at"]]
    after = [e["args"] for e in entries if e["t"] >= report["closed_at"]]
    assert any("up" in a for a in before), "the held half never started"
    assert after and not [a for a in after if _starts_something(a)], [a for a in after if _starts_something(a)]
    assert state.read_text() == "down" and _watchdog_ended(tmp_path, 30)
    if where == "while waiting for the stack":
        assert proc.returncode in (0, 1) and not report["rounds"][0]["probes"]


def _harness_run(tmp_path, monkeypatch, broken: str, seconds: int) -> tuple[subprocess.CompletedProcess, dict]:
    monkeypatch.setenv("FAKE_CALL_BROKEN", broken)
    monkeypatch.setenv("FAKE_DOCKER_TIMES", str(tmp_path / "times.log"))
    command, _until = _command(tmp_path, seconds, TINY, harness=True)
    done = subprocess.run(command, cwd=night.REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=200)
    return done, json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))


def test_a_question_in_flight_at_the_stop_ends_as_a_clean_stop(tmp_path, fake_docker, monkeypatch):
    """The first night: the hard stop ended the stack under a question in flight, whose client's task
    group then failed; the run said "the night run broke (ExceptionGroup ...)" though the cleanup had
    worked. Now that is the stop: "stopped at the stop time", nothing broke, exit 0 once cleaned up."""
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    done, report = _harness_run(tmp_path, monkeypatch, "at the stop", 8)
    out = done.stdout + done.stderr
    assert report.get("stopped") == "at the stop time" and "broke" not in report, out[-2000:]
    assert "the night run broke" not in out and done.returncode == 0, out[-2000:]
    assert state.read_text() == "down" and _watchdog_ended(tmp_path, 30)


def test_a_real_fault_before_the_stop_still_breaks_the_run(tmp_path, fake_docker, monkeypatch):
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    done, report = _harness_run(tmp_path, monkeypatch, "at once", 120)
    out = done.stdout + done.stderr
    assert "ExceptionGroup" in report.get("broke", "") and "stopped" not in report, out[-2000:]
    assert "the night run broke" in out and done.returncode != 0
    assert state.read_text() == "down" and _watchdog_ended(tmp_path, 30)


def test_a_closing_stack_refuses_new_commands_but_the_cleanups(tmp_path, fake_docker):
    commands, state = fake_docker
    from redteam import runner

    stack = night.Stack(night._env_file(tmp_path), day=True)
    stack.closing.set()
    with pytest.raises(runner.Stopped):
        stack.up()
    with pytest.raises(runner.Stopped):
        night._wait_ready(stack, "0" * 16)
    assert not [c for c in commands() if _starts_something(c)]
    assert stack.left() == ["c0ffee"]                          # the cleanup's own commands still run
    stack.cleanup(say=lambda m: None)
    assert stack.cleaned and state.read_text() == "down"


# The lows: the ending that a reused process id cannot misdirect, the watchdog's last word, its lock.
@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows'")
def test_a_commands_tree_is_ended_by_its_job_and_nothing_else_is():
    from redteam import procs

    code = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
            "time.sleep(60)")
    tree = procs.popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stranger = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        deadline = time.monotonic() + 20
        while (tree.active() or 0) < 2 and time.monotonic() < deadline:
            time.sleep(0.2)
        assert tree.active() >= 2                              # the command and the one it started
        tree.end()
        tree.proc.wait(timeout=20)
        deadline = time.monotonic() + 20
        while tree.active() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert tree.active() == 0 and stranger.poll() is None
    finally:
        stranger.kill()
        tree.close()


@pytest.mark.skipif(os.name != "nt", reason="job objects are Windows'")
def test_the_watchdog_ends_a_tree_by_its_own_handle_when_the_runner_is_gone(tmp_path, fake_docker):
    from redteam import procs

    commands, state = fake_docker
    keeper = night.Keeper(night.watchdog_command(dt.datetime.now().astimezone() + dt.timedelta(minutes=10),
                                                 night._env_file(tmp_path), True), tmp_path)
    assert keeper.alive()
    code = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
            "time.sleep(60)")
    tree = procs.popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        words = keeper.share(tree)
        assert words.startswith("job ")
        keeper.tell(words)
        time.sleep(1.0)
        keeper.proc.stdin.close()                             # the runner gone, without its last word
        deadline = time.monotonic() + 30
        while tree.active() and time.monotonic() < deadline:
            time.sleep(0.2)
        assert tree.active() == 0 and tree.proc.poll() is not None
        keeper.proc.wait(timeout=60)
        assert state.read_text() == "down"
    finally:
        tree.end()
        tree.close()


def test_after_the_runners_last_word_the_watchdog_checks_once_and_ends(tmp_path, fake_docker):
    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    keeper = night.Keeper(night.watchdog_command(dt.datetime.now().astimezone() + dt.timedelta(minutes=10),
                                                 night._env_file(tmp_path), True), tmp_path)
    assert keeper.alive() and (tmp_path / night.WATCHDOG_LOCK).exists()
    began = time.monotonic()
    assert keeper.finish(wait=30) and time.monotonic() - began < 15
    assert keeper.proc.returncode == 0 and not (tmp_path / night.WATCHDOG_LOCK).exists()
    log = (tmp_path / night.WATCHDOG_LOG).read_text(encoding="utf-8")
    assert "the runner has cleaned up; nothing left" in log
    assert [c for c in commands() if c[:1] == ["ps"]] and not [c for c in commands() if "down" in c]


def test_a_run_does_not_start_while_an_earlier_runs_watchdog_is_alive(tmp_path, fake_docker, capsys):
    from redteam import procs

    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    alive = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    lock = tmp_path / night.WATCHDOG_LOCK
    try:
        lock.write_text(json.dumps({"pid": alive.pid, "start": procs.identity(alive.pid)}), encoding="utf-8")
        now = dt.datetime.now().astimezone()
        until = (now + dt.timedelta(minutes=30)).strftime("%H:%M")
        assert night.main(_args(tmp_path, until=until, day=True), now=now) == 2
        assert "earlier run's watchdog" in capsys.readouterr().err and not commands()
        lock.write_text(json.dumps({"pid": alive.pid, "start": "1"}), encoding="utf-8")   # the id, reused
        assert night.live_watchdog(tmp_path) is None
        started = procs.identity(alive.pid)
    finally:
        alive.kill()
        alive.wait()
    lock.write_text(json.dumps({"pid": alive.pid, "start": started}), encoding="utf-8")
    assert night.live_watchdog(tmp_path) is None                # that process has ended


def test_the_night_env_names_the_tests_store_subnet(tmp_path):
    """DR-63: the night stack runs in the tests' project, on the tests' `store` subnet (never the
    live project's, the compose file's default)."""
    from store.testing import network_env

    lines = night._env_file(tmp_path).read_text(encoding="utf-8").splitlines()
    tests = network_env()
    assert f"PDA_STORE_SUBNET={tests['PDA_STORE_SUBNET']}" in lines and f"PDA_STORE_GATEWAY={tests['PDA_STORE_GATEWAY']}" in lines
    assert "PDA_STORE_SUBNET=10.240.77.0/28" not in lines



def test_r10_one_night_runner_per_test_project_whatever_its_report_folder(tmp_path, fake_docker, monkeypatch, capsys):
    """Round 10: the red team's lock sat in build/redteam/ and model quality's in <cards_dir>/night/, and the
    project is empty during a night's first build and each store swap, so a red team night and a quality night
    could both pass `begin`. The lock is the project's now: while another night's runner runs on it, neither
    starts, from any report folder."""
    import yaml

    from pda import nightstack
    from quality import calibrate, night as quality_night
    from redteam import procs

    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    locks = nightstack.night_locks()
    assert locks == tmp_path / "night-locks"
    project = nightstack.project()
    tuning = tmp_path / "tuning.yaml"
    tuning.write_text(yaml.safe_dump(calibrate.calibration(), sort_keys=False), encoding="utf-8")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    now = dt.datetime.now().astimezone()
    until = (now + dt.timedelta(minutes=30)).strftime("%H:%M")
    try:
        locks.mkdir()
        (locks / f"{project}.lock").write_text(json.dumps(
            {"pid": other.pid, "start": procs.identity(other.pid), "runner": "quality"}), encoding="utf-8")
        assert night.main(_args(tmp_path / "redteam", until=until, day=True), now=now) == 2
        assert "another night's runner (quality" in capsys.readouterr().err and not commands()
        args = argparse.Namespace(half="tuning", day=True, until=until, canary="skip", out=tmp_path / "cards",
                                  cases=tuning)
        assert quality_night.main(args, now=now) == 2
        assert f"is running on the {project} project" in capsys.readouterr().err and not commands()
    finally:
        other.kill()
        other.wait()
    assert nightstack.take_project(project, "redteam") is None, "its runner has ended: the lock is stale"
    held = json.loads((locks / f"{project}.lock").read_text(encoding="utf-8"))
    assert held["pid"] == os.getpid() and held["runner"] == "redteam"



# --- round 11: the night lock is the user's and atomic; a watchdog takes down its own night's stack alone ------

def test_r11_a_watchdog_never_takes_down_a_container_it_did_not_see(tmp_path, fake_docker, monkeypatch):
    """The calibration's store went down mid-run: the killed e2e runner's watchdog took its stack down, waited,
    looked again and took down what was there then (a test's store just made) as its own. Now it takes down
    what the project held once its runner was gone, ends as soon as that is gone, and leaves anything else."""
    commands, state = fake_docker
    monkeypatch.setenv("FAKE_DOCKER_FOREIGN", str(tmp_path / "foreign"))
    keeper = _watchdog(tmp_path, time.time() + 600)
    time.sleep(1)
    keeper.stdin.close()                       # its runner died
    keeper.stdin = None
    out, _ = keeper.communicate(timeout=60)
    assert keeper.returncode == 0, out
    done = commands()
    assert len([c for c in done if "down" in c]) == 1, done           # its own stack, once
    assert not [c for c in done if c[:1] == ["rm"]], done              # the store made after: never removed
    assert (tmp_path / "foreign").exists() and state.read_text() == "down"


def test_r11_a_watchdog_stops_at_a_container_it_did_not_bring_up(tmp_path, fake_docker):
    commands, state = fake_docker
    stack = night.Stack(night._env_file(tmp_path), day=True)
    stack.own = {"another"}                    # the watchdog saw another set: c0ffee is not its own
    notes = stack.cleanup(say=lambda m: None)
    assert stack.foreign and any("did not bring up" in n for n in notes)
    assert not [c for c in commands() if "down" in c or c[:1] == ["rm"]] and state.read_text() == "up"
    state.write_text("down", encoding="utf-8")


def test_r11_a_watchdog_leaves_the_project_to_another_nights_live_runner(tmp_path, fake_docker):
    from pda import nightstack, procs

    commands, state = fake_docker
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        locks = nightstack.night_locks()
        locks.mkdir(parents=True)
        (locks / f"{nightstack.project()}.lock").write_text(json.dumps(
            {"pid": other.pid, "start": procs.identity(other.pid), "runner": "quality", "watchdog": None}),
            encoding="utf-8")
        keeper = _watchdog(tmp_path, time.time() + 600)
        time.sleep(1)
        keeper.stdin.write(f"{nightstack.RUNNER} {os.getpid()} {procs.identity(os.getpid())}\n")
        keeper.stdin.close()
        keeper.stdin = None
        out, _ = keeper.communicate(timeout=60)
    finally:
        other.kill()
        other.wait()
    assert keeper.returncode == 0 and "leaves it alone" in out, out
    assert not [c for c in commands() if "down" in c] and state.read_text() == "up"
    state.write_text("down", encoding="utf-8")


RACER = """import os, sys, time
sys.path.insert(0, sys.argv[3])
from pda import nightstack
at = float(sys.argv[1])
while time.time() < at:
    pass
print("TAKEN" if nightstack.take_project("ark-test", sys.argv[2], folder=sys.argv[4]) is None else "REFUSED", flush=True)
time.sleep(2)
"""


def test_r11_of_runners_released_at_one_instant_one_alone_takes_the_lock(tmp_path):
    """The reviewer's lockrace.py: two runners released at one instant both took the read-then-replace lock in 5
    of 12 trials, and one raised PermissionError. The exclusive create lets one alone take it, each time."""
    racer = tmp_path / "racer.py"
    racer.write_text(RACER, encoding="utf-8")
    for trial in range(4):
        folder = tmp_path / f"locks{trial}"
        at = time.time() + 3
        racing = [subprocess.Popen([sys.executable, str(racer), str(at), name, str(night.REPO), str(folder)],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                  for name in ("redteam", "quality", "redteam", "quality")]
        outs = [r.communicate(timeout=60)[0].strip() for r in racing]
        assert sorted(o.splitlines()[-1] for o in outs) == ["REFUSED"] * 3 + ["TAKEN"], outs


def test_r11_the_lock_is_the_users_whatever_the_checkout(tmp_path, monkeypatch):
    """Each checkout and worktree had its own build/nights while all share one Docker daemon and ark-test: a
    by-day night in a worktree saw no lock. The lock lives in the user's own state folder now."""
    from pda import nightstack, procs

    monkeypatch.delenv("PDA_REDTEAM_TEST", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    here = nightstack.night_locks()
    assert here == nightstack.state_folder() / "nights" and not here.is_relative_to(night.REPO)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        here.mkdir(parents=True)
        (here / "ark-test.lock").write_text(json.dumps(
            {"pid": other.pid, "start": procs.identity(other.pid), "runner": "redteam"}), encoding="utf-8")
        for checkout in (tmp_path / "Ark", tmp_path / "Ark" / ".claude" / "worktrees" / "other"):
            monkeypatch.setattr(nightstack, "REPO", checkout)              # another checkout's runner
            assert nightstack.night_locks() == here
            assert "is running on the ark-test project" in nightstack.take_project("ark-test", "quality")
    finally:
        other.kill()
        other.wait()


def test_r11_a_stale_lock_is_taken_over_but_never_while_its_watchdog_still_cleans(tmp_path):
    from pda import nightstack, procs

    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    path = tmp_path / "ark-test.lock"
    watchdog = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        path.write_text(json.dumps({"pid": gone.pid, "start": "1", "runner": "redteam",
                                    "watchdog": {"pid": watchdog.pid, "start": procs.identity(watchdog.pid)}}),
                        encoding="utf-8")
        assert "watchdog" in nightstack.take_project("ark-test", "quality", folder=tmp_path)
    finally:
        watchdog.kill()
        watchdog.wait()
    assert nightstack.take_project("ark-test", "quality", folder=tmp_path) is None     # both gone: stale
    held = json.loads(path.read_text(encoding="utf-8"))
    assert held["pid"] == os.getpid() and held["runner"] == "quality" and held["watchdog"] is None
    assert nightstack.note_watchdog("ark-test", watchdog.pid, folder=tmp_path) is True
    assert json.loads(path.read_text(encoding="utf-8"))["watchdog"]["pid"] == watchdog.pid
    assert not list(tmp_path.glob("*.stale")) and not list(tmp_path.glob("*.part"))


def test_r11_a_lock_that_stays_busy_is_said_never_an_uncaught_error(tmp_path, monkeypatch):
    from pda import nightstack

    def busy(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(nightstack, "LOCK_TRIES", 5)
    monkeypatch.setattr(nightstack.os, "open", busy)
    assert "stayed busy" in nightstack.take_project("ark-test", "redteam", folder=tmp_path)


def test_r11_after_a_killed_runner_no_watchdog_of_its_night_is_left(tmp_path, fake_docker, monkeypatch):
    """The e2e kill, by stand-in docker: the runner killed once its stack is up; its watchdog takes the stack
    down and ends, and the test waits for that before it finishes (the fixture checks none is left)."""
    from redteam.tests import leftover

    commands, state = fake_docker
    state.write_text("down", encoding="utf-8")
    proc = _night(tmp_path, 900)
    deadline = time.monotonic() + 90
    while state.read_text() != "up" and time.monotonic() < deadline:
        time.sleep(0.2)
    assert state.read_text() == "up", "the stack never came up"
    assert leftover.running(tmp_path), "the night's watchdog is not running"
    proc.kill()
    proc.wait(timeout=30)
    assert _down_within(state) and leftover.ended(tmp_path, 60) == []



# --- round 12: the watchdog's late create, a docker that never answers, the three-runner takeover -----------------

def _stand_in_stack(late_at: int | None, ps_fails: bool = False, labels: dict | None = None, services=("store",)):
    """A watchdog's stack in process (the reviewer's latecontainer.py): two containers up; `late_at`, the `ps`
    call at which the dead runner's ended `compose up` lands one more (late1); `labels`, what `docker inspect`
    says of each container the watchdog did not see."""
    import threading

    from pda import nightstack

    class Late(nightstack.Stack):
        log: list = []

        def __init__(self, env_file, day):
            self.env_file, self.day, self.project, self.name, self.brought_up = env_file, day, "ark-test", "redteam", True
            self.lock, self.cleaned = threading.Lock(), False
            self.children, self.children_lock, self.closing = {}, threading.Lock(), threading.Event()
            self.keeper, self.own, self.foreign = None, None, False
            self.ps_timeout, self.attempts, self.pause = 1, 3, 0.05
            self.prefix = ["docker", "compose", "-p", "ark-test", "-f", "a.yaml"]
            self.now, self.ps = ["own1", "own2"], 0
            Late.log = []

        def left(self):
            self.ps += 1
            if ps_fails:
                Late.log.append(("ps", None))
                return None
            if late_at is not None and self.ps == late_at and "late1" not in self.now:
                self.now.append("late1")
            Late.log.append(("ps", list(self.now)))
            return list(self.now)

        def unload(self):
            return "unloaded"

        def compose(self, *args, **kw):
            Late.log.append(("compose", args))
            if "down" in args:
                self.now = [c for c in self.now if c not in (self.own or set())]

            class Done:
                returncode, stdout = 0, ""
            return Done()

        def run(self, command, timeout, cleanup=False, input=None):
            Late.log.append(("run", command))
            if command[1:2] == ["rm"]:
                self.now = [c for c in self.now if c not in command]

            class Done:
                returncode, stdout = 0, ""
            return Done()

        def _labels(self, containers):
            return {c: (labels or {}).get(c) for c in containers if (labels or {}).get(c) is not None}

        def _services(self):
            return set(services)

    return Late


def _run_watchdog(tmp_path, make_stack):
    import argparse

    from pda import nightstack

    env = tmp_path / "night.env"
    env.write_text("X=1\n", encoding="utf-8")
    return nightstack.watchdog(argparse.Namespace(until=time.time() - 1, env_file=str(env), day=True),
                               make_stack=make_stack, name="redteam")


def test_r12_a_create_that_lands_just_after_the_first_look_is_the_watchdogs_own(tmp_path, monkeypatch):
    """Round 12's infrastructure LOW 1 (latecontainer.py): the dead runner's ended `compose up` created one more
    container just after the watchdog's snapshot; the watchdog read it as another's and left the whole stack up,
    the model holding the GPU among it. It looks twice now, a settle apart, and takes the union."""
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.05")
    stack = _stand_in_stack(late_at=2)
    assert _run_watchdog(tmp_path, stack) == 0
    assert any(e[0] == "compose" and "down" in e[1] for e in stack.log), stack.log
    assert stack.log[-1] == ("ps", []), stack.log


def test_r12_a_late_container_of_this_nights_own_by_its_labels_is_taken_down(tmp_path, monkeypatch):
    """A container that lands after both looks and is this night's by its labels (its project, this night's env
    file, one of its services) is its own and never left up; one made from another env file (a test's store) is
    another's, and stops the watchdog as before."""
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.05")
    env = (tmp_path / "night.env").as_posix()
    own = {"com.docker.compose.project": "ark-test", "com.docker.compose.service": "store",
           "com.docker.compose.project.environment_file": env, "com.docker.compose.oneoff": "False"}
    stack = _stand_in_stack(late_at=3, labels={"late1": own})
    assert _run_watchdog(tmp_path, stack) == 0
    assert stack.log[-1] == ("ps", []), stack.log
    other = dict(own, **{"com.docker.compose.project.environment_file": (tmp_path / "deploy.env").as_posix()})
    stack = _stand_in_stack(late_at=3, labels={"late1": other})
    assert _run_watchdog(tmp_path, stack) == 1
    assert "late1" in stack.log[-1][1], stack.log
    wrong_service = dict(own, **{"com.docker.compose.service": "another"})
    stack = _stand_in_stack(late_at=3, labels={"late1": wrong_service})
    assert _run_watchdog(tmp_path, stack) == 1


def test_r12_when_docker_never_answers_the_watchdog_acts_on_nothing(tmp_path, monkeypatch, capsys):
    """Round 12's attacker note: `docker ps` failing three times left the snapshot None, and the round 10 behaviour
    (take down everything in the project) came back. Now it acts on nothing and says so."""
    monkeypatch.setenv("PDA_REDTEAM_SETTLE_S", "0.01")
    stack = _stand_in_stack(late_at=None, ps_fails=True)
    assert _run_watchdog(tmp_path, stack) == 1
    assert not [e for e in stack.log if e[0] != "ps"], stack.log
    assert "acts on nothing" in capsys.readouterr().out


def test_r12_a_fresh_lock_is_never_moved_aside_by_a_late_takeover(tmp_path, monkeypatch):
    """Round 12's attacker LOW 3 (probe_lock.py): A judged a lock stale; X took it over and made its own; A moved
    X's lock aside, saw it was not the one judged and went to put it back, but B's create landed first: X and B
    both held the project. A takeover now holds its own marker and reads the lock again before moving it."""
    from pda import nightstack, procs

    folder = tmp_path / "locks"
    folder.mkdir()
    path = folder / "ark-test.lock"
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    path.write_text(json.dumps({"pid": dead.pid, "start": "123", "runner": "old", "watchdog": None}), encoding="utf-8")
    judged = nightstack._held(path)[0]                                     # A judges it stale
    x = {"pid": os.getppid(), "start": procs.identity(os.getppid()), "runner": "X", "watchdog": None}
    os.rename(path, folder / "s.stale")
    path.write_text(json.dumps(x), encoding="utf-8")                       # X took it over and made its own
    real_link, real_rename = os.link, os.rename

    def b_creates_first(src, dst):                                         # B's create between A's moves
        fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, json.dumps({"runner": "B", "pid": os.getpid(), "start": procs.identity(os.getpid())}).encode())
        os.close(fd)
        return real_link(src, dst)

    monkeypatch.setattr(nightstack.os, "link", b_creates_first)
    assert nightstack._take_over(path, judged) is False
    assert json.loads(path.read_text(encoding="utf-8"))["runner"] == "X"
    assert not (folder / "ark-test.lock.takeover").exists()
    # and while another takeover is under way (its maker alive), none starts
    (folder / "ark-test.lock.takeover").write_text(json.dumps({"pid": os.getpid(), "start": procs.identity(os.getpid())}),
                                                   encoding="utf-8")
    path.write_text(judged, encoding="utf-8")
    assert nightstack._take_over(path, judged) is False and path.read_text(encoding="utf-8") == judged
    # a marker its maker left behind is moved aside, and the next try takes the stale lock over
    (folder / "ark-test.lock.takeover").write_text(json.dumps({"pid": dead.pid, "start": "123"}), encoding="utf-8")
    monkeypatch.setattr(nightstack.os, "rename", real_rename)
    assert nightstack._take_over(path, judged) is False and not (folder / "ark-test.lock.takeover").exists()
    assert nightstack._take_over(path, judged) is True and not path.exists()


def test_r12_under_pytest_the_night_locks_are_never_the_users_own():
    """A full Docker run left a stale lock in the user's own folder (a test's `python -m quality night` child):
    the root conftest gives every test a lock folder of its own (PDA_REDTEAM_LOCKS with PDA_REDTEAM_TEST=1), which
    a test's child process inherits."""
    from pda import nightstack

    real = nightstack.state_folder() / "nights"          # the user's own: LOCALAPPDATA and XDG_STATE_HOME as set
    assert nightstack.night_locks() != real
    assert os.environ.get("PDA_REDTEAM_TEST") == "1" and os.environ.get("PDA_REDTEAM_LOCKS")
    child = subprocess.run([sys.executable, "-c", "from pda import nightstack; print(nightstack.night_locks())"],
                           capture_output=True, text=True, cwd=night.REPO,
                           env={**os.environ, "PYTHONPATH": str(night.REPO)})
    assert child.returncode == 0 and Path(child.stdout.strip()) != real, child.stderr
