"""`start` in `ark-demo`, the install record and the tie (docs/designs/install.md, section 5.5; Part 2.2), against a
stand-in Docker: the commands it would run, in their order, and what it refuses. Nothing is started here; the
by-hand run on a machine with Docker is the build session's (Part 2.2's "Done when")."""

from __future__ import annotations

import json

import pytest

from pda.install import start
from pda.install.tests.conftest import ALL, ack, agent, codes_of


def _applied(capsys, answers: dict, *extra: str) -> None:
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs, *extra)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


def _ups(docker) -> list[list[str]]:
    return [c for c in docker.calls() if c[0] == "compose" and "up" in c]


def test_a_first_start_writes_the_record_before_compose_and_its_volumes_after(clone, docker, capsys, monkeypatch):
    monkeypatch.setenv("FAKE_RECORD", str(clone / "build" / "install" / "project.json"))
    _applied(capsys, ALL)
    docker.set(health="demo", up_volumes=["ark-demo_store-data", "ark-demo_demo-life"])
    env = agent(capsys, "start")
    assert env["exit"] == 0 and env["ok"], env["findings"]
    assert docker.world["record_at_up"] is True
    rec = json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))
    assert rec["volumes"] == {n: v["CreatedAt"] for n, v in docker.world["volumes"].items()}
    assert rec["folder"] == str(clone.resolve())
    (up,) = _ups(docker)
    assert up[:3] == ["compose", "-p", "ark-demo"]
    files = [up[i + 1] for i, a in enumerate(up) if a == "-f"]
    assert files == ["deploy/compose.yaml", "deploy/compose.connector.yaml", "deploy/compose.assistant.yaml",
                     "assistant/tests/standin.compose.yaml", "deploy/compose.page-demo.yaml",
                     "deploy/compose.connector-dev.yaml"]
    assert up[up.index("--profile") + 1] == "demo"
    assert up[up.index("up"):] == ["up", "-d", "--build", "--wait", "--wait-timeout", "600", "gateway", "connector",
                                   "sources", "page", "assistant", "assistant-ask"]
    # Part 3.1 (DR-192): the demo page is in the line, and both addresses are in the start's output
    assert env["data"]["addresses"] == {"connector": "http://127.0.0.1:7405", "page": "http://127.0.0.1:7403"}
    said = [f["message"] for f in env["findings"] if f["code"] == "start.address"]
    assert said == ["the mock AI's connector is at http://127.0.0.1:7405, for this computer alone",
                    "the demo page is at http://127.0.0.1:7403, for this computer alone"]
    assert not [f for f in env["findings"] if f["code"] == "later.part" and "Part 3" in f["message"]]
    # the health was read through exec in the gateway's container, after the start
    health = [c for c in docker.calls() if "health" in c]
    assert len(health) == 1 and health[0][-6:] == ["-T", "gateway", "python", "-m", "gateway", "health"]
    assert docker.calls().index(health[0]) > docker.calls().index(up)
    # and check --containers passes on what it started
    checked = agent(capsys, "check", "--containers")
    assert checked["exit"] == 0 and checked["ok"], checked["findings"]
    assert {"install.tied"} <= set(codes_of(checked))


def test_a_later_start_with_its_record_goes_on_and_keeps_its_first_start(clone, docker, capsys):
    _applied(capsys, ALL)
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    assert agent(capsys, "start")["exit"] == 0
    first = json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))
    again = agent(capsys, "start")
    assert again["exit"] == 0, again["findings"]
    second = json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))
    assert second["install_id"] == first["install_id"] and second["first_start"] == first["first_start"]
    assert len(_ups(docker)) == 2


def test_the_local_model_pulls_once_with_the_settings_model_and_removes_the_pull_network(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "model", "assistant.small_gpu": True})
    docker.set(health="demo")
    env = agent(capsys, "start")
    assert env["exit"] == 0, env["findings"]
    calls = docker.calls()
    pull = next(c for c in calls if "ollama-pull" in c)
    assert pull[-4:] == ["model-pull", "run", "--rm", "ollama-pull"]
    assert ["network", "rm", "ark-demo_model-pull-egress"] in calls
    assert calls.index(pull) < calls.index(_ups(docker)[0])
    log = [json.loads(line) for line in docker.log.read_text(encoding="utf-8").splitlines()]
    assert {e["model"] for e in log if "ollama-pull" in e["args"] or "up" in e["args"]} == {"qwen3.5:4b"}
    up = _ups(docker)[0]
    assert "assistant/tests/standin.compose.yaml" not in up and "deploy/compose.assistant.yaml" in up
    assert any("/door/model_door.py" in c for c in calls)
    assert any(f["code"] in ("gpu.small", "gpu.said") for f in env["findings"])


def test_no_assistant_and_no_mock_ai_make_the_scripts_own_line(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "none", "tour.mock_ai": False, "demo.page": False})
    docker.set(health="demo")
    dry = agent(capsys, "start", "--dry-run")
    assert dry["exit"] == 0 and docker.calls() == []
    assert dry["data"]["line"] == ("docker compose -p ark-demo -f deploy/compose.yaml -f deploy/compose.connector.yaml "
                                   "--profile demo up -d --build --wait --wait-timeout 600 gateway connector "
                                   "sources page")
    assert dry["data"]["publishes"] == []


def test_funnel_is_built_and_its_start_waits_for_the_key_before_compose(clone, docker, capsys):
    """Part 6.1 (DR-220): Funnel's line is shown, and its start waits for the user's key before compose runs
    (test_connect.py has the rest)."""
    funnel = {**ALL, "connect.funnel": True, "tunnel.tailnet": "example-tailnet.ts.net"}
    _applied(capsys, funnel, "--ack", ack(capsys, "connect.funnel"))
    docker.set(health="demo")
    dry = agent(capsys, "start", "--dry-run")
    assert dry["exit"] == 0 and "deploy/compose.funnel.yaml" in dry["data"]["line"]
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "secrets.missing", env["findings"]
    assert _ups(docker) == []


def test_the_two_connector_overrides_are_never_in_one_line():
    for chosen in ({"tour.mock_ai": True, "connect.funnel": True}, {"tour.mock_ai": True}, {"connect.funnel": True}):
        ln = start.line(chosen)
        assert len([f for f in ln.files if f in start.CONNECTOR_OVERRIDES]) == 1


def test_a_start_before_apply_is_not_done(clone, docker, capsys):
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in ALL.items()]
    agent(capsys, "answer", *pairs)
    docker.set(health="demo")
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "files.not-applied" and _ups(docker) == []


def test_an_up_that_fails_beside_a_demo_gateway_is_not_done_and_takes_nothing_down(clone, docker, capsys):
    _applied(capsys, ALL)
    docker.set(health="demo", up_fails=True)
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "start.failed"
    assert not [c for c in docker.calls() if "down" in c]


def test_a_port_the_options_publish_that_is_taken_is_refused(clone, docker, capsys, monkeypatch):
    from pda.install import check
    _applied(capsys, ALL)
    monkeypatch.setattr(check, "_port_free", lambda port: port != 7405)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "preflight.port-taken" and _ups(docker) == []


def test_the_demo_page_taken_by_another_program_is_refused_before_compose(clone, docker, capsys, monkeypatch):
    from pda.install import check
    _applied(capsys, ALL)
    monkeypatch.setattr(check, "_port_free", lambda port: port != 7403)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "preflight.port-taken" and _ups(docker) == []
    assert "127.0.0.1:7403 is taken" in env["findings"][-1]["message"]
    assert "the demo page" in env["findings"][-1]["message"]


@pytest.mark.parametrize("page", [True, False])
def test_the_demo_page_is_in_the_line_exactly_when_chosen(clone, docker, capsys, page):
    """Part 3.1 (DR-192): `demo.page` adds deploy/compose.page-demo.yaml after the assistant's files and before
    the connector's override, published on 127.0.0.1 at ports.page_dev; without it the page publishes nothing."""
    _applied(capsys, {**ALL, "demo.page": page, "tour.mock_ai": False})
    dry = agent(capsys, "start", "--dry-run")
    assert dry["exit"] == 0 and docker.calls() == []
    assert ("-f deploy/compose.page-demo.yaml" in dry["data"]["line"]) == page
    assert dry["data"]["publishes"] == (["127.0.0.1:7403"] if page else [])
    assert dry["data"]["addresses"] == {"connector": None, "page": "http://127.0.0.1:7403" if page else None}
    ln = start.line({"machine.assistant": "standin", "demo.page": True, "tour.mock_ai": True})
    assert ln.files.index(start.PAGE_DEMO) == ln.files.index(start.STANDIN) + 1
    assert ln.files.index(start.PAGE_DEMO) < ln.files.index(start.CONNECTOR_DEV)
    assert "page" in ln.services and ln.services.count("page") == 1


def test_the_demo_pages_port_is_the_settings(clone, docker, capsys):
    from pda import settings

    loaded = settings.load(settings.EXAMPLE_FILE)
    ln = start.line({"demo.page": True}, loaded)
    assert ln.publishes == {"page": loaded.get("ports.page_dev")}
    # the override publishes the page at the port deploy/.env carries for it (PDA_PAGE_PORT, from ports.page_dev)
    assert loaded.compose_env(test=False)["PDA_PAGE_PORT"] == str(loaded.get("ports.page_dev"))


def test_every_command_is_run_without_stdin(clone, docker, capsys, monkeypatch):
    import subprocess

    real, seen = subprocess.run, []

    def spy(argv, *a, **kw):
        seen.append(kw.get("stdin"))
        return real(argv, *a, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    _applied(capsys, ALL)
    docker.set(health="demo")
    assert agent(capsys, "start")["exit"] == 0
    assert seen and all(s is subprocess.DEVNULL for s in seen), seen


@pytest.mark.parametrize("assistant", ["standin", "model", "none"])
def test_the_standin_is_in_pda_only_by_the_installer(assistant):
    ln = start.line({"machine.assistant": assistant, "tour.mock_ai": True})
    assert (start.STANDIN in ln.files) == (assistant == "standin")
    assert ln.compose()[:3] == ["compose", "-p", "ark-demo"]


# --- the review of Part 2: Docker that does not answer, the tie again, compose's environment ---------------------

def _record_of(clone) -> dict:
    return json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))


def test_an_up_that_never_answers_is_an_envelope_its_volumes_recorded_and_a_rerun_goes_on(clone, docker, capsys,
                                                                                           monkeypatch):
    monkeypatch.setattr(start, "UP_TIMEOUT", 8)
    _applied(capsys, ALL)
    docker.set(health="demo", up_volumes=["ark-demo_store-data", "ark-demo_demo-life"], up_hangs=True)
    env = agent(capsys, "start")
    assert env["exit"] == 1 and codes_of(env)[-1] == "start.unanswered", env["findings"]
    said = env["findings"][-1]
    assert "docker compose up" in said["message"] and "TimeoutExpired" in said["message"]
    assert "ark-demo_demo-life, ark-demo_store-data" in said["message"] and said["fix"]["by"] == "user"
    assert set(_record_of(clone)["volumes"]) == {"ark-demo_store-data", "ark-demo_demo-life"}
    assert not [c for c in docker.calls() if "down" in c]
    # the rerun: Docker answers again, and ark-demo is the install's own
    docker.set(up_hangs=False)
    for argv in (["plan"], ["check", "--containers"]):
        again = agent(capsys, *argv)
        assert "install.tied" in codes_of(again) and "install.not-ours" not in codes_of(again), again["findings"]
    rerun = agent(capsys, "start")
    assert rerun["exit"] == 0 and rerun["ok"], rerun["findings"]


def test_docker_that_cannot_be_asked_anywhere_else_is_an_envelope_not_a_traceback(clone, docker, capsys,
                                                                                  monkeypatch):
    from pda.install import record

    _applied(capsys, ALL)
    docker.set(health="demo")

    def unknown(root):
        raise record.Unknown("build/install/project.json cannot be read")

    monkeypatch.setattr(record, "read", unknown)
    monkeypatch.setattr(start, "tied", lambda clone: (None, "this install's"))
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "install.unknown", env["findings"]


def test_a_foreign_volume_made_between_the_preflight_and_up_is_refused_before_up(clone, docker, capsys, monkeypatch):
    _applied(capsys, ALL)
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    foreign = {"ark-demo_store-data": {"CreatedAt": "2026-11-19T10:00:00Z", "project": "ark-demo"}}

    def build(argv, cwd, timeout):             # the page's build, while someone else makes an ark-demo volume
        docker.set(volumes=foreign)
        return 0, ""

    monkeypatch.setattr(start, "which", lambda name: "npm")
    monkeypatch.setattr(start, "_run", build)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "install.not-ours", env["findings"]
    assert "ark-demo_store-data" in env["findings"][-1]["message"]
    assert _ups(docker) == [] and _record_of(clone)["volumes"] == {}


def test_a_volume_there_before_up_is_never_adopted(clone, docker):
    from pda.install import engine, record

    docker.set(volumes={"ark-demo_foreign": {"CreatedAt": "2026-11-19T10:00:00Z", "project": "ark-demo"}},
               up_volumes=["ark-demo_store-data"])
    rec = record.new(clone)
    before = record.view()
    docker.set(volumes={**docker.world["volumes"],
                        "ark-demo_store-data": {"CreatedAt": "2026-11-19T11:00:00Z", "project": "ark-demo"}})
    made = start._adopt(engine.Clone(clone), rec, before)
    assert made == ["ark-demo_store-data"] and set(_record_of(clone)["volumes"]) == {"ark-demo_store-data"}


def test_a_failed_health_takes_nothing_down_once_pda_is_no_longer_provably_the_installs(clone, docker, capsys,
                                                                                        monkeypatch):
    _applied(capsys, ALL)
    docker.set(health="own", up_volumes=["ark-demo_store-data"])
    real = start.health

    def health(clone_, ln, env=None):           # someone else's volume lands while the gateway is read
        docker.set(volumes={**docker.world["volumes"],
                            "ark-demo_other": {"CreatedAt": "2026-11-19T12:00:00Z", "project": "ark-demo"}})
        return real(clone_, ln, env)

    monkeypatch.setattr(start, "health", health)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health", env["findings"]
    assert "did not take it down" in env["findings"][-1]["message"]
    assert "ark-demo_other" in env["findings"][-1]["message"]
    assert not [c for c in docker.calls() if "down" in c]


def test_a_failed_health_on_the_installs_own_pda_takes_it_down(clone, docker, capsys):
    _applied(capsys, ALL)
    docker.set(health="own", up_volumes=["ark-demo_store-data"])
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health"
    assert "took the project down" in env["findings"][-1]["message"]
    assert [c for c in docker.calls() if "down" in c]


def test_a_pda_variable_of_the_shell_never_reaches_compose(clone, docker, capsys, monkeypatch):
    monkeypatch.setenv("PDA_PAGE_MODE", "own")
    monkeypatch.setenv("COMPOSE_PROFILES", "real-sources")
    _applied(capsys, {**ALL, "machine.assistant": "model", "assistant.small_gpu": True})
    docker.set(health="demo")
    assert agent(capsys, "start")["exit"] == 0
    log = [json.loads(line) for line in docker.log.read_text(encoding="utf-8").splitlines()]
    composed = [e for e in log if e["args"][0] == "compose" and e["args"][1] not in ("ls", "version")]
    assert composed and all(e["page_mode"] is None for e in composed)
    # the engine's own values still go: the settings' model, for the pull and the up
    assert {e["model"] for e in composed if "ollama-pull" in e["args"] or "up" in e["args"]} == {"qwen3.5:4b"}
    made = start.compose_env()
    assert "PDA_PAGE_MODE" not in made and "COMPOSE_PROFILES" not in made and "PATH" in {k.upper() for k in made}


# --- the Docker Engine's version (the review, M1; DR-199) --------------------------------------------------------

@pytest.mark.parametrize("system, info, expected", [
    ("Linux", "27.5.1|Ubuntu 24.04.1 LTS", ("preflight.engine-old", "27.5.1")),
    ("Linux", "26.1.3|Debian GNU/Linux 12 (bookworm)", ("preflight.engine-old", "26.1.3")),
    ("Linux", "28.0.0|Ubuntu 24.04.1 LTS", ("preflight.passed", "28.0.0")),
    ("Linux", "29.1.2|Fedora Linux 41", ("preflight.passed", "29.1.2")),
    ("Linux", "27.5.1|Docker Desktop", ("preflight.passed", "27.5.1")),     # its ports come in through its own VM
    ("Windows", "27.5.1|Docker Desktop", ("preflight.passed", "27.5.1")),
    ("Linux", "", ("preflight.passed", "its version not read")),
    ("Linux", "unknown|Ubuntu", ("preflight.passed", "its version not read")),
])
def test_the_preflight_reads_the_docker_engines_version(system, info, expected):
    from pda.install import check

    ((code, values),) = check.engine_findings(system, info)
    assert (code, values.get("version") or values.get("said")) == expected


def test_on_linux_an_engine_before_28_is_a_warning_and_the_start_goes_on(clone, docker, capsys, monkeypatch):
    """A warning, not a refusal (DR-199): the demo page refuses every peer but its published port's (DR-195)."""
    from pda.install import check

    monkeypatch.setattr(check.platform, "system", lambda: "Linux")
    docker.set(info="27.5.1|Ubuntu 24.04.1 LTS")
    env = agent(capsys, "plan")
    old = [f for f in env["findings"] if f["code"] == "preflight.engine-old"]
    assert len(old) == 1 and old[0]["level"] == "warn" and "27.5.1" in old[0]["message"], env["findings"]
    assert env["exit"] != 2
    docker.set(info="28.1.1|Ubuntu 24.04.1 LTS")
    env = agent(capsys, "plan")
    assert "preflight.engine-old" not in codes_of(env)



# --- what a start says while it runs (DR-344) ------------------------------------------------------------------------
# The demo's first install: the first start took 14 minutes with one envelope at the end and nothing before it.

def test_a_start_says_each_long_step_on_stderr_and_stdout_holds_the_envelope_alone(clone, docker, capsys,
                                                                                   monkeypatch):
    monkeypatch.setattr(start, "which", lambda name: "npm" if name == "npm" else None)
    monkeypatch.setattr(start, "_run", lambda argv, cwd, timeout: (0, ""))
    _applied(capsys, {**ALL, "machine.assistant": "model", "assistant.small_gpu": True})
    docker.set(health="demo")
    env = agent(capsys, "start")                 # agent() holds stdout to exactly one JSON object
    assert env["exit"] == 0, env["findings"]
    said = [line for line in env["stderr"].splitlines() if line.startswith("ark.install start: ")]
    assert said == [f"ark.install start: {start.PHASES[p]} ..." for p in ("page", "pull", "up", "timed")]


def test_a_start_without_the_model_or_the_page_says_the_up_alone(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "none", "tour.mock_ai": False, "demo.page": False})
    docker.set(health="demo")
    env = agent(capsys, "start")
    said = [line for line in env["stderr"].splitlines() if line.startswith("ark.install start: ")]
    assert said == [f"ark.install start: {start.PHASES['up']} ..."]


def test_the_dry_run_says_what_shows_the_start_while_it_runs(clone, docker, capsys):
    _applied(capsys, {**ALL, "machine.assistant": "none", "tour.mock_ai": False, "demo.page": False})
    dry = agent(capsys, "start", "--dry-run")
    assert dry["data"]["while_it_runs"] == start.WHILE_IT_RUNS and "docker compose -p ark-demo ps" in start.WHILE_IT_RUNS
    assert dry["stderr"] == "" and docker.calls() == []
