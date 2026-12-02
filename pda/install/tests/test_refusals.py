"""INS-7 (the engine never runs elevated), INS-8 (it never touches a project it did not make) and INS-14 (the demo
installer runs on the made-up life alone), against a stand-in Docker (docs/designs/install.md, section 10)."""

from __future__ import annotations

import argparse
import json

import pytest

from pda.install import __main__ as main
from pda.install import record
from pda.install.tests.conftest import ALL, agent, codes_of

# What the preflight and the tie may ask Docker when they refuse: reads alone (section 4.0, section 5.5).
READS = {"info", "compose version", "compose ls", "volume ls", "volume inspect"}
FUNNEL_FREE = {**ALL, "tour.mock_ai": False}


def _subcommands() -> dict[str, argparse.ArgumentParser]:
    return next(a for a in main.parser()._actions if isinstance(a, argparse._SubParsersAction)).choices


def _argv(name: str) -> list[str]:
    return {"answer": ["answer", "demo.page=true"], "explain": ["explain", "demo"], "change": ["change", "demo.page"],
            "connect": ["connect", "--off", "funnel"], "restart": ["restart", "connector"]}.get(name, [name])


def _applied(capsys, answers=FUNNEL_FREE) -> None:
    pairs = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]
    assert agent(capsys, "answer", *pairs)["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0


# --- INS-7 -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(_subcommands()))
def test_elevated_every_subcommand_but_explain_questions_and_tour_refuses(name, clone, capsys, monkeypatch):
    monkeypatch.setattr("pda.upgrade.elevated", lambda: True)
    env = agent(capsys, *_argv(name))
    if name in ("explain", "questions"):
        assert env["exit"] == 0 and "refused.elevated" not in codes_of(env)
    elif name == "tour":
        assert "refused.elevated" not in codes_of(env)          # the demo is not running here: tour.demo-down
    else:
        assert env["exit"] == 2 and codes_of(env) == ["refused.elevated"], env
        assert env["user_steps"] and "ordinary" in env["user_steps"][0]["say"]
    assert not (clone / "settings.yaml").exists() and not (clone / "deploy" / ".env").exists()
    assert sorted(p.name for p in (clone / "build" / "install").iterdir()) == ["draft.yaml"]


def test_elevated_the_wizard_refuses_too(clone, capsys, monkeypatch):
    monkeypatch.setattr("pda.upgrade.elevated", lambda: True)
    assert codes_of(agent(capsys, flag="--json")) == ["refused.elevated"]


# --- INS-8 -------------------------------------------------------------------------------------------------------

def _record(clone, volumes: dict, folder=None, project="ark-demo") -> None:
    rec = record.Record(project, str(folder or clone), "0" * 32, "2026-11-19T00:00:00+00:00",
                        "2026-11-19T00:00:00+00:00", volumes)
    (clone / "build" / "install").mkdir(parents=True, exist_ok=True)
    (clone / "build" / "install" / "project.json").write_text(rec.as_json(), encoding="utf-8")


def _listed(clone, folder=None) -> list[dict]:
    where = (folder or clone) / "deploy"
    return [{"Name": "ark-demo", "Status": "running(4)",
             "ConfigFiles": f"{where / 'compose.yaml'},{where / 'compose.connector.yaml'}"}]


T0 = "2026-11-19T10:00:00Z"
CASES = {
    "containers-no-record": dict(record=None, projects="here", volumes={}),
    "bare-volumes-no-record": dict(record=None, projects=None, volumes={"ark-demo_store-data": T0}),
    "listed-from-another-folder": dict(record={"ark-demo_store-data": T0}, projects="elsewhere",
                                       volumes={"ark-demo_store-data": T0}),
    "volume-made-again": dict(record={"ark-demo_store-data": T0}, projects="here",
                              volumes={"ark-demo_store-data": "2026-11-20T09:00:00Z"}),
    "volume-not-in-record": dict(record={"ark-demo_store-data": T0}, projects="here",
                                 volumes={"ark-demo_store-data": T0, "ark-demo_other": T0}),
    "record-of-another-clone": dict(record={"ark-demo_store-data": T0}, record_folder="elsewhere", projects=None,
                                    volumes={"ark-demo_store-data": T0}),
}


def _world(case, clone, tmp_path, docker) -> None:
    elsewhere = tmp_path / "another-clone"
    if case["record"] is not None:
        _record(clone, case["record"], elsewhere if case.get("record_folder") else None)
    projects = {"here": _listed(clone), "elsewhere": _listed(clone, elsewhere), None: []}[case["projects"]]
    docker.set(projects=projects, volumes={n: {"CreatedAt": t, "project": "ark-demo"} for n, t in case["volumes"].items()},
               health="demo")


@pytest.mark.parametrize("name", sorted(CASES))
def test_plan_and_start_refuse_a_pda_they_did_not_make_with_reads_alone(name, clone, tmp_path, docker, capsys):
    _applied(capsys)
    _world(CASES[name], clone, tmp_path, docker)
    before = docker.world
    for argv in (["plan"], ["start"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env)[-1] == "install.not-ours", (argv, env["findings"])
        assert env["findings"][-1]["message"].startswith("ark-demo is not this install's")
        assert env["user_steps"] and "demo.ps1 -Down" in env["user_steps"][0]["say"]
    assert docker.kinds() <= READS, docker.kinds()
    assert docker.world == before


def test_with_a_matching_record_they_go_on(clone, docker, capsys):
    _applied(capsys)
    _record(clone, {"ark-demo_store-data": T0})
    docker.set(projects=_listed(clone), volumes={"ark-demo_store-data": {"CreatedAt": T0, "project": "ark-demo"}},
               health="demo", ps=[])
    plan = agent(capsys, "plan")
    assert plan["exit"] == 0 and "install.tied" in codes_of(plan)
    start = agent(capsys, "start")
    assert start["exit"] == 0 and "start.up" in codes_of(start), start["findings"]
    assert "compose up" in docker.kinds()


def test_the_tests_project_is_refused_by_name(clone, docker, capsys, tmp_path):
    ok, why, _ = record.tie(clone, project="ark-test")
    assert (ok, why) == (False, "the tests' project") and docker.calls() == []
    # pda.settings itself refuses ark-test as the project, by name; another project is not the installer's
    for text, code, name in (("compose:\n  project: ark-test\n  test_project: pda-tests2\n", "settings.invalid",
                              "ark-test"),
                             ("compose:\n  project: pda-demo\n", "install.not-ours", "pda-demo")):
        (clone / "settings.yaml").write_text(text, encoding="utf-8")
        for argv in (["plan"], ["start"], ["apply"], ["start", "--dry-run"]):
            env = agent(capsys, *argv)
            assert env["exit"] == 2 and codes_of(env)[-1] == code, (argv, env["findings"])
            assert name in env["findings"][-1]["message"]
    assert "compose up" not in docker.kinds()


def test_docker_that_cannot_be_asked_is_a_refusal(clone, docker, capsys):
    _applied(capsys)
    docker.set(engine=False)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "preflight.docker-missing"
    assert docker.kinds() == {"info"}


def test_the_install_record_is_locked_and_holds_no_secret(clone, docker, capsys):
    _applied(capsys)
    docker.set(health="demo", up_volumes=["ark-demo_store-data"])
    assert agent(capsys, "start")["exit"] == 0
    data = json.loads((clone / "build" / "install" / "project.json").read_text(encoding="utf-8"))
    assert set(data) == {"format", "project", "folder", "install_id", "first_start", "last_start", "volumes", "images",
                         "made"}
    assert data["project"] == "ark-demo" and list(data["volumes"]) == ["ark-demo_store-data"]
    from pda import secret_files
    assert secret_files.problems(clone / "build" / "install" / "project.json") == []


# --- INS-14 ------------------------------------------------------------------------------------------------------

OWN = "gateway:\n  mode: own\npage:\n  mode: own\n"


def test_a_settings_file_serving_own_data_is_refused_by_every_writing_command(clone, docker, capsys):
    (clone / "settings.yaml").write_text(OWN, encoding="utf-8")
    for argv in (["plan"], ["apply"], ["start"], ["start", "--dry-run"], ["answer", "demo.page=true"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2, argv
        assert codes_of(env)[-1] in ("demo.not-demo", "settings.invalid"), (argv, env["findings"])
    # adopt and restore read a file that need not validate: they refuse own data by any sign (install-8 review, H1)
    for argv in (["adopt"], ["adopt", "--dry-run"], ["restore"], ["restore", "--dry-run"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env) == ["demo.not-demo"], (argv, env["findings"])
        assert (clone / "settings.yaml").read_text(encoding="utf-8") == OWN, argv
    assert sorted(p.name for p in clone.iterdir() if p.name.startswith("settings")) == ["settings.yaml"]
    assert agent(capsys, "check")["exit"] == 1
    for later in (["connect", "--off", "funnel"], ["tour"]):
        assert agent(capsys, *later)["exit"] == 2
    from pda.install import engine
    assert "compose up" not in docker.kinds() and engine.read_draft(engine.Clone(clone)).answers == {}


def test_a_store_marked_as_holding_own_data_is_refused(clone, docker, capsys):
    _applied(capsys)
    env_file = clone / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1"),
                        encoding="utf-8")
    for argv in (["plan"], ["apply"], ["start"]):
        env = agent(capsys, *argv)
        assert env["exit"] == 2 and codes_of(env)[-1] == "demo.store-own", (argv, env["findings"])
    assert "compose up" not in docker.kinds()


@pytest.mark.parametrize("health", ["own", "unmarked", None], ids=["own", "unmarked", "no-answer"])
def test_a_start_whose_health_is_not_demo_takes_the_project_down_and_refuses(health, clone, docker, capsys):
    _applied(capsys)
    docker.set(health=health, up_volumes=["ark-demo_store-data"])
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health", env["findings"]
    assert "took the project down" in env["findings"][-1]["message"]
    downs = [c for c in docker.calls() if "down" in c]
    assert len(downs) == 1 and "-v" not in downs[0] and "--volumes" not in downs[0]
    assert docker.world["projects"] == [] and "ark-demo_store-data" in docker.world["volumes"]
