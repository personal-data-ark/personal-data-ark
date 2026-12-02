"""The quality stack in the tests' project (step 3.2, section 7.1, DR-149) and a real night by day (step 3.3's
Q6 through compose). `test_the_quality_stack_as_composed` reads `docker compose config` alone (skipped without
the docker CLI); the two tests marked `docker` start the stack with the stand-in model (no GPU) and leave the
tests' project down: they wait for a run with Docker (the orchestrator's)."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time

import pytest
import yaml

from pda import nightstack
from quality import calibrate, card, night


def _docker(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("day", [False, True])
def test_the_quality_stack_as_composed(tmp_path, day):
    try:
        if _docker("compose", "version").returncode != 0:
            pytest.skip("no docker compose")
    except OSError:
        pytest.skip("no docker compose")
    stack = night.Stack(night.env_file(tmp_path), day=day)
    config = json.loads(stack.compose("config", "--format", "json", timeout=120).stdout)
    assert config["name"] == stack.project == "ark-test" and not config["services"]["ollama"].get("ports")
    assert "--fixed-sampling" not in config["services"]["assistant-setup"]["command"]      # the user's sampling
    for name in ("gateway", "connector", "sources", "assistant-setup", "page", "assistant", "assistant-ask"):
        assert config["services"][name]["image"].startswith("pda-quality-"), name
    assert config["services"]["gateway"]["environment"]["PDA_GATEWAY_CONFORMANCE"] == "/quality/life.json"
    assert {"page-sidecar", "assistant", "assistant-ask"} <= set(config["services"])
    assert _outside(config, night.SERVICES, "quality") == {}


def _outside(config: dict, started, label: str) -> dict:
    """The services a night starts (with what they depend on) whose image is neither the night's own nor pinned
    by digest: the user's own images (DR-352). After the rename the night met `ark-gateway:0.1-dev` for
    model-door, an image the user's machine need not have, and the night broke before starting."""
    seen, todo = set(), list(started)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo += list((config["services"][name].get("depends_on") or {}))
    return {n: config["services"][n].get("image") for n in sorted(seen)
            if not (str(config["services"][n].get("image", "")).startswith(f"pda-{label}-")
                    or "@sha256:" in str(config["services"][n].get("image", "")))}


@pytest.mark.parametrize("day", [False, True])
def test_the_red_teams_stack_runs_no_image_of_the_users(tmp_path, day):
    from redteam import night as red

    try:
        if _docker("compose", "version").returncode != 0:
            pytest.skip("no docker compose")
    except OSError:
        pytest.skip("no docker compose")
    stack = red.Stack(red._env_file(tmp_path), day=day)
    config = json.loads(stack.compose("config", "--format", "json", timeout=120).stdout)
    assert _outside(config, red.SERVICES, "redteam") == {}


@pytest.fixture
def free_project():
    from store import testing

    reason = testing.docker_unavailable()
    if reason:
        pytest.skip(reason)
    if _docker("ps", "-a", "-q", "--filter", f"label=com.docker.compose.project={nightstack.project()}").stdout.strip():
        testing.TestStore().down()
    yield


def _users_own() -> dict:
    """The user's stack's images and profile volume, by name: what the night must never touch."""
    found = {}
    for image in ("ark-gateway:0.1-dev", "ark-page:0.1-dev", "ark-connector:0.1-dev", "ark-sources:0.1-dev",
                  "ark-assistant:0.1-dev"):
        found[image] = _docker("image", "inspect", "--format", "{{.Id}}", image).stdout.strip()
    found["ark-demo_assistant-profile"] = _docker("volume", "inspect", "--format", "{{.CreatedAt}}",
                                             "ark-demo_assistant-profile").stdout.strip()
    return found


@pytest.mark.docker
def test_the_stack_comes_up_with_the_stand_in_and_both_profiles_answer(free_project, tmp_path):
    before = _users_own()
    stack = night.Stack(night.env_file(tmp_path), day=True)
    try:
        life_path, _ = night.write_life(tmp_path)
        stack.up()
        nightstack._wait_ready(stack, nightstack.fingerprint(life_path))          # the life's fingerprint confirmed
        target = night.make_target(stack, True)
        from quality import cases, life

        checked = {c.kind + c.profile: c for c in cases.check(calibrate.calibration(), life.build())}
        ask = target.run(checked["countask"], 0)
        chat = target.run(checked["countchat"], 0)
        assert ask.turns and ask.turns[0].logged and ask.turns[0].status, ask
        assert chat.turns and chat.turns[0].status == "ok" and chat.turns[0].text, chat
    finally:
        stack.cleanup(say=lambda m: None)
    assert stack.cleaned and _users_own() == before


@pytest.mark.docker
def test_a_day_night_through_compose_writes_a_machinery_card(free_project, tmp_path):
    items = calibrate.calibration()[:12]
    tuning = tmp_path / "tuning.yaml"
    tuning.write_text(yaml.safe_dump(items, sort_keys=False), encoding="utf-8")
    until = (dt.datetime.now() + dt.timedelta(minutes=40)).strftime("%H:%M")
    done = subprocess.run([sys.executable, "-m", "quality", "night", "--day", "--half", "tuning", "--canary", "skip",
                           "--until", until, "--cases", str(tuning), "--out", str(tmp_path / "out")], cwd=night.REPO,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=2700,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    out = done.stdout + done.stderr
    cards = list((tmp_path / "out" / "cards").glob("*.json"))
    assert done.returncode == 0 and len(cards) == 1, out[-3000:]
    assert card.read(cards[0])["mode"] == "machinery", out[-2000:]
    time.sleep(1)
    assert not _docker("ps", "-a", "-q", "--filter",
                       f"label=com.docker.compose.project={nightstack.project()}").stdout.strip()



def test_r10_the_nights_page_sidecar_lives_as_long_as_the_night():
    """Round 10's MEDIUM: the probe file's sidecar sleeps an hour, and every chat turn of a night goes through it,
    so a night past its first hour lost every chat run. The quality override, merged over the probe file as
    compose merges a service (a later file's `command` replaces the earlier's), runs it with no time limit, or
    restarts it; the probe file's own users keep their hour. Read from the files: no Docker."""
    probe = yaml.safe_load((night.REPO / night.PROBE).read_text(encoding="utf-8"))["services"]["page-sidecar"]
    override = yaml.safe_load((night.REPO / night.OVERRIDE).read_text(encoding="utf-8"))["services"]["page-sidecar"]
    merged = probe | override
    assert "page-sidecar" in night.SERVICES
    command = merged.get("command") or []
    restarts = merged.get("restart") in ("always", "unless-stopped")
    assert restarts or command == ["sleep", "infinity"], merged
    assert probe["command"] == ["sleep", "3600"], "the page's own probes and the walk-through keep their hour"
