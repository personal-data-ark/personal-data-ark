"""INS-29 (a removal touches only what the installer made, and says so first) and INS-30 (each level keeps what it
says it keeps), against a stand-in Docker (docs/designs/install.md, sections 5.9 and 10; Part 9.3, DR-276 to DR-280).

The demo here is one the engine made for it: answered, applied and started through the engine against the stand-in,
so its install record holds its volumes as a real start would. Nothing real is removed: Docker is the stand-in, and
the clone is a folder of the test's own."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from pda.install import engine, record, remove, start
from pda.install.tests.conftest import ALL, agent, codes_of

VOLUMES = ["ark-demo_store-data", "ark-demo_demo-life", "ark-demo_ollama-models", "ark-demo_connector-tailscale"]
KEPT = ["ark-demo_connector-tailscale", "ark-demo_ollama-models"]
MUTATING = ("down", "stop", "rm")
PLACEHOLDER_KEY = "not-a-key: a placeholder file for the test\n"


def _pairs(answers: dict) -> list[str]:
    return [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in answers.items()]


def _images() -> dict:
    """Every image the compose files name, as Docker holds it once compose has built and pulled it: a built one by
    its `ark-*:<tag>`, a pulled one by its digest reference alone (compose pulls `repo:tag@digest` by the digest),
    each its own id."""
    built, pulled = remove.images_of({"PDA_IMAGE_TAG": "0.1-dev"})
    refs = [*built, *sorted({remove.digest_ref(p) for p in pulled})]
    return {ref: {"Id": f"sha256:{i:04d}"} for i, ref in enumerate(refs)}


def _start(clone: Path, docker, capsys, answers=None) -> None:
    """The start, as compose builds and pulls the images during `up` (the stand-in's `up_images`): the record holds
    the pulled ones that were not there before it."""
    answers = answers or {**ALL, "machine.assistant": "standin"}
    assert agent(capsys, "answer", *_pairs(answers))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="demo", up_volumes=VOLUMES, up_images=_images())
    assert agent(capsys, "start")["exit"] == 0, "the demo did not start against the stand-in"


@pytest.fixture
def made(clone, docker, capsys):
    """A demo the engine made: started, its volumes recorded, its images present, the mock AI signed in, the key's
    file in place (a placeholder), and a copy adopt or restore kept."""
    _start(clone, docker, capsys)
    assert docker.world["images"] == _images()
    docker.set(containers=[])
    tokens = clone / "build" / "install" / "mock-ai" / "tokens.json"
    tokens.parent.mkdir(parents=True, exist_ok=True)
    tokens.write_text('{"access_token": "made-up"}', encoding="utf-8")
    (clone / "secrets").mkdir(exist_ok=True)
    (clone / "secrets" / "connector_ts_authkey").write_text(PLACEHOLDER_KEY, encoding="utf-8")
    (clone / "settings.yaml.before-restore-20261120T000000Z").write_text("made up\n", encoding="utf-8")
    (clone / "build" / "model-quality").mkdir(parents=True, exist_ok=True)
    return clone


def _files(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and "mock-ai" not in p.parts}


def _mutations(docker, since: int) -> list[str]:
    out = []
    for call in docker.calls()[since:]:
        if call[:2] in (["volume", "rm"], ["image", "rm"]) or (call[0] == "compose" and set(MUTATING) & set(call)):
            out.append("docker " + " ".join(call))
    return out


ARGV = {"stop": ["stop"], "remove": ["remove"], "reset": ["reset"], "everything": ["remove", "--everything"]}


# --- INS-29: says so first, and the list is the calls ------------------------------------------------------------

@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_dry_run_changes_nothing_and_its_list_is_the_calls_made_with_yes(level, made, docker, capsys):
    before_files, before_world = _files(made), docker.world
    at = len(docker.calls())
    dry = agent(capsys, *ARGV[level], "--dry-run")
    assert dry["exit"] == 0 and codes_of(dry)[-1] == "remove.dry-run"
    assert _files(made) == before_files and docker.world == before_world and _mutations(docker, at) == []
    assert dry["data"]["keep"] == list(remove.KEEPS[level])
    listed = [s["run"] for s in dry["data"]["remove"] if s["kind"] == "docker"]
    at = len(docker.calls())
    done = agent(capsys, *ARGV[level], "--yes")
    assert done["exit"] == 0 and "remove.done" in codes_of(done), done["findings"]
    assert _mutations(docker, at) == listed
    assert done["data"]["removed"] == [s["what"] for s in dry["data"]["remove"]]


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_in_agent_mode_without_yes_nothing_is_removed_and_the_exit_is_1(level, made, docker, capsys):
    before_files, before_world = _files(made), docker.world
    env = agent(capsys, *ARGV[level])
    assert env["exit"] == 1 and "remove.needs-yes" in codes_of(env)
    assert _files(made) == before_files and docker.world == before_world
    assert (made / "build" / "install" / "mock-ai" / "tokens.json").exists()
    fix = next(f for f in env["findings"] if f["code"] == "remove.needs-yes")["fix"]
    assert fix["by"] == "agent" and f"--agent {' '.join(ARGV[level])} --yes" in fix["say"]


def _refused(env, code) -> None:
    assert env["exit"] == 2 and code in codes_of(env), env["findings"]


def _nothing_changed(made, docker, files, world, at) -> None:
    assert _files(made) == files and docker.world == world and _mutations(docker, at) == []


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_a_pda_with_no_install_record_is_refused(level, made, docker, capsys):
    (made / "build" / "install" / "project.json").unlink()
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "install.not-ours")
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_a_pda_listed_from_another_folder_is_refused(level, made, docker, capsys, tmp_path):
    other = tmp_path / "another-clone" / "deploy"
    docker.set(projects=[{"Name": "ark-demo", "Status": "running(4)",
                          "ConfigFiles": f"{other / 'compose.yaml'},{other / 'compose.connector.yaml'}"}])
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "install.not-ours")
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_pda_test_is_refused_by_name(level, made, docker, capsys):
    settings_file = made / "settings.yaml"
    raw = yaml.safe_load(settings_file.read_text(encoding="utf-8")) if settings_file.exists() else {}
    raw = raw or {}
    raw.setdefault("compose", {})["project"] = "ark-test"
    settings_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    files, world, at = _files(made), docker.world, len(docker.calls())
    env = agent(capsys, *ARGV[level], "--yes")
    assert env["exit"] == 2 and set(codes_of(env)) & {"refused.test-project", "settings.invalid"}, env["findings"]
    assert docker.calls()[at:] == []
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_a_volume_made_again_breaks_the_tie(level, made, docker, capsys):
    volumes = docker.world["volumes"]
    volumes["ark-demo_store-data"]["CreatedAt"] = "2030-01-01T00:00:00Z"
    docker.set(volumes=volumes)
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "install.not-ours")
    _nothing_changed(made, docker, files, world, at)


def test_ins29_a_declared_volume_with_another_projects_label_is_left_and_named(made, docker, capsys):
    volumes = docker.world["volumes"]
    volumes["ark-demo_demo-life"]["project"] = "someone-else"
    docker.set(volumes=volumes)
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0
    left = [f for f in env["findings"] if f["code"] == "remove.left"]
    assert any("ark-demo_demo-life" in f["message"] for f in left) and left[0]["fix"]["by"] == "user"
    assert "ark-demo_demo-life" in docker.world["volumes"]
    assert not [v for v, s in docker.world["volumes"].items() if s.get("project") == "ark-demo"]


@pytest.mark.parametrize("level", ["reset", "everything"])
@pytest.mark.parametrize("health", ["own", None], ids=["own", "no-answer"])
def test_ins29_a_gateway_not_saying_demo_refuses_any_volume_removal(level, health, made, docker, capsys):
    docker.set(health=health)
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "demo.health")
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", ["reset", "everything"])
def test_ins29_a_stopped_demo_names_start_first(level, made, docker, capsys):
    assert agent(capsys, "stop", "--yes")["exit"] == 0
    files, world, at = _files(made), docker.world, len(docker.calls())
    env = agent(capsys, *ARGV[level], "--yes")
    _refused(env, "remove.needs-start")
    assert next(f for f in env["findings"] if f["code"] == "remove.needs-start")["fix"]["run"].endswith(" start")
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_settings_not_on_the_made_up_life_refuse(level, made, docker, capsys):
    (made / "settings.yaml").write_text("gateway:\n  mode: own\npage:\n  mode: own\n", encoding="utf-8")
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "demo.not-demo")
    _nothing_changed(made, docker, files, world, at)


@pytest.mark.parametrize("level", list(ARGV))
def test_ins29_a_store_marked_as_holding_own_data_refuses(level, made, docker, capsys):
    env_file = made / "deploy" / ".env"
    env_file.write_text(env_file.read_text(encoding="utf-8").replace("PDA_STORE_OWN_DATA=0", "PDA_STORE_OWN_DATA=1"),
                        encoding="utf-8")
    files, world, at = _files(made), docker.world, len(docker.calls())
    _refused(agent(capsys, *ARGV[level], "--yes"), "demo.store-own")
    _nothing_changed(made, docker, files, world, at)


def test_ins29_a_pulled_image_used_outside_the_project_is_kept_and_an_unused_one_removed(made, docker, capsys):
    images = docker.world["images"]
    postgres = next(r for r in images if r.startswith("postgres@"))
    python = next(r for r in images if r.startswith("python@"))
    docker.set(containers=[{"Image": images[postgres]["Id"], "project": "ark-test"},
                           {"Image": images[next(r for r in images if r.startswith("ark-gateway"))]["Id"],
                            "project": None}])
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0
    kept = [f["message"] for f in env["findings"] if f["code"] == "remove.kept"]
    assert any("postgres" in m for m in kept) and any("ark-gateway" in m for m in kept)
    left = docker.world["images"]
    assert postgres in left and python not in left and not any(r.startswith("ark-page") for r in left)


def test_ins29_remove_keeps_every_pulled_image_and_removes_the_built_ones(made, docker, capsys):
    assert agent(capsys, "remove", "--yes")["exit"] == 0
    left = docker.world["images"]
    assert not any(r.startswith("ark-") for r in left)
    assert any(r.startswith("postgres") for r in left) and any(r.startswith("python") for r in left)


def _link_out(link: Path, target: Path) -> bool:
    target.mkdir(parents=True, exist_ok=True)
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError:
        return False
    return True


@pytest.mark.parametrize("where", ["build/install/elsewhere", "build/model-quality/elsewhere"])
def test_ins29_a_link_inside_the_clone_leading_out_is_refused(where, made, docker, capsys, tmp_path):
    outside = tmp_path / "outside"
    if not _link_out(made / where, outside):
        pytest.skip("this system makes no link or junction for the test")
    (outside / "keep.txt").write_text("outside the clone\n", encoding="utf-8")
    at = len(docker.calls())
    env = agent(capsys, "remove", "--everything", "--yes")
    _refused(env, "remove.link-out")
    assert _mutations(docker, at) == [] and (outside / "keep.txt").exists()
    assert (made / "build" / "install" / "project.json").exists()


# --- INS-30: each level keeps what it says it keeps ----------------------------------------------------------------

def test_ins30_stop_keeps_everything_and_start_brings_it_back(made, docker, capsys):
    files, volumes, images = _files(made), dict(docker.world["volumes"]), dict(docker.world["images"])
    env = agent(capsys, "stop", "--yes")
    assert env["exit"] == 0 and docker.world["projects"][0]["Status"].startswith("exited")
    assert _files(made) == files and docker.world["volumes"] == volumes and docker.world["images"] == images
    assert agent(capsys, "start")["exit"] == 0


def test_ins30_remove_keeps_volumes_files_secret_and_pulled_images(made, docker, capsys):
    volumes = dict(docker.world["volumes"])
    kept = {k: v for k, v in _files(made).items()}
    env = agent(capsys, "remove", "--yes")
    assert env["exit"] == 0 and "remove.user-side" in codes_of(env)
    assert docker.world["volumes"] == volumes and not docker.world.get("projects")
    assert _files(made) == kept                                   # settings, draft, record, the key, the copies
    assert not (made / "build" / "install" / "mock-ai" / "tokens.json").exists()     # signed out
    assert env["user_steps"] and any("Tailscale" in s["say"] for s in env["user_steps"])


def test_ins30_reset_keeps_two_volumes_in_kept_json_and_the_next_first_start_takes_them(made, docker, capsys):
    key_before = (made / "secrets" / "connector_ts_authkey").read_bytes()
    created = {v: docker.world["volumes"][v]["CreatedAt"] for v in KEPT}
    env = agent(capsys, "reset", "--yes")
    assert env["exit"] == 0, env["findings"]
    assert sorted(docker.world["volumes"]) == KEPT
    for gone in ("settings.yaml", "deploy/.env", "deploy/services.local.yaml", "build/install/project.json",
                 "build/install/draft.yaml", "build/install/mock-ai"):
        assert not (made / gone).exists(), gone
    kept = json.loads((made / "build" / "install" / "kept.json").read_text(encoding="utf-8"))
    assert kept["volumes"] == created and Path(kept["folder"]) == made.resolve()
    assert sorted(p.name for p in (made / "build" / "install").iterdir()) == ["kept.json"]
    assert (made / "secrets" / "connector_ts_authkey").read_bytes() == key_before
    assert (made / "settings.yaml.before-restore-20261120T000000Z").exists()
    assert any(r.startswith("postgres") for r in docker.world["images"])
    # after reset, the installer begins again; the next first start takes the two volumes without refusing
    assert agent(capsys, "answer", "orientation.done=true")["exit"] == 0
    plan = agent(capsys, "plan")
    assert plan["exit"] == 0 and "install.tied" in codes_of(plan)
    _start(made, docker, capsys)
    rec = record.read(made)
    assert all(rec.volumes[v] == created[v] for v in KEPT) and not (made / "build" / "install" / "kept.json").exists()


def test_ins30_everything_leaves_the_clone_alone(made, docker, capsys):
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0
    assert not [v for v, s in docker.world["volumes"].items() if s.get("project") == "ark-demo"]
    for gone in ("secrets/connector_ts_authkey", "build/model-quality", "build/install/project.json",
                 "settings.yaml", "deploy/.env"):
        assert not (made / gone).exists(), gone
    assert not (made / "build" / "install" / "kept.json").exists()
    assert made.is_dir() and (made / "deploy").is_dir()
    assert (made / "settings.yaml.before-restore-20261120T000000Z").exists()
    assert docker.world["images"] == {}
    assert {"remove.user-side", "remove.clone"} <= set(codes_of(env))


def test_ins30_the_tailscale_and_ai_side_steps_are_named_never_run(made, docker, capsys, monkeypatch):
    ran = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: (ran.append(argv), real(argv, *a, **k))[1])
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0
    for argv in ran:
        argv = [str(a) for a in (argv if isinstance(argv, (list, tuple)) else [argv])]
        assert Path(argv[0]).stem.lower() not in ("tailscale", "claude"), argv
        assert not {"tailscale", "claude", "mcp"} & set(argv), argv
    assert any("claude mcp remove" in f["message"] for f in env["findings"] if f["code"] == "remove.user-side")


def test_ins30_a_hand_edited_settings_file_is_left_by_reset(made, docker, capsys):
    (made / "settings.yaml").write_text("page:\n  today: 2026-10-05\n", encoding="utf-8")
    env = agent(capsys, "reset", "--yes")
    assert env["exit"] == 0 and (made / "settings.yaml").exists()
    assert any(f["code"] == "remove.left" and "settings.yaml" in f["message"] for f in env["findings"])


# --- a person's yes ------------------------------------------------------------------------------------------------

def test_a_person_types_yes_for_reset_and_y_is_not_enough(made, docker, capsys, monkeypatch):
    from pda.install import __main__ as main
    from pda.install.tests.test_drivers import Tty

    monkeypatch.setattr("sys.stdin", Tty("y\n"))
    assert main.main(["reset"]) == 1 and (made / "build" / "install" / "project.json").exists()
    capsys.readouterr()
    monkeypatch.setattr("sys.stdin", Tty("yes\n"))
    assert main.main(["reset"]) == 0 and not (made / "build" / "install" / "project.json").exists()


def test_a_person_without_a_terminal_is_refused_and_yes_is_an_agents(made, docker, capsys, monkeypatch):
    from pda.install import check

    monkeypatch.setattr(check, "interactive", lambda: False)
    files, world = _files(made), docker.world
    for flag in ("--json",):
        env = agent(capsys, "remove", "--yes", flag=flag)
        assert env["exit"] == 2 and codes_of(env)[-1] == "refused.yes-in-terminal"
    assert _files(made) == files and docker.world == world


def test_a_rerun_after_a_failed_volume_removal_picks_up_where_it_stopped(made, docker, capsys):
    steps = [s["what"] for s in agent(capsys, "remove", "--everything", "--dry-run")["data"]["remove"]]
    docker.set(volume_rm_fails=True)
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 1 and "remove.failed" in codes_of(env)
    # the steps that completed, and the one that failed (install-9 review, L4)
    failed = env["data"]["failed"]
    assert failed.startswith("the volumes ") and env["data"]["removed"] == steps[:steps.index(failed)]
    assert env["data"]["removed"], "the sign-out and the down ran before it"
    assert (made / "build" / "install" / "project.json").exists()        # the record is last: the tie still holds
    docker.set(volume_rm_fails=False)
    assert agent(capsys, "start")["exit"] == 0
    assert agent(capsys, "remove", "--everything", "--yes")["exit"] == 0


def test_the_compose_files_declare_the_volumes_and_images_the_table_names(clone):
    declared = remove.declared_volumes()
    assert {"ark-demo_store-data", "ark-demo_ollama-models", "ark-demo_connector-tailscale"} <= declared
    built, pulled = remove.images_of({"PDA_IMAGE_TAG": "9.9-test"})
    assert built and all(b.startswith("ark-") and b.endswith(":9.9-test") for b in built)
    assert {p.split(":")[0].split("@")[0] for p in pulled} == {"postgres", "python", "ollama/ollama",
                                                               "tailscale/tailscale", "node"}


# --- the install-9 review's fixes ------------------------------------------------------------------------------------

windows = pytest.mark.skipif(os.name != "nt", reason="a junction is Windows's")


def _junction(link: Path, target: Path) -> None:
    """A real junction, as action_agent/tests/test_admin_copy.py makes one: inside the test's own folders alone."""
    target.mkdir(parents=True, exist_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@pytest.fixture
def no_isjunction(monkeypatch):
    """Python 3.10 and 3.11, stood in for: `os.path.isjunction` (3.12 on) is not there."""
    monkeypatch.delattr(os.path, "isjunction", raising=False)
    assert not hasattr(os.path, "isjunction")


@windows
@pytest.mark.parametrize("where", ["build/install/tour/j", "build/model-quality"])
def test_h1_a_junction_out_of_the_clone_is_refused_without_isjunction(where, made, docker, capsys, tmp_path,
                                                                      no_isjunction):
    """A junction inside a folder the level removes (build/install/), and one at a folder the levels remove itself
    (build/model-quality, the page's mount): each seen by its reparse point, the level refused, the target's file
    kept (install-9 review, H1)."""
    outside = tmp_path / "outside"
    link = made / where
    if link.is_dir():
        link.rmdir()                          # the fixture's empty mount folder, made a junction in its place
    _junction(link, outside)
    (outside / "keep.txt").write_text("outside the clone\n", encoding="utf-8")
    folder = made / "/".join(where.split("/")[:2])        # build/install, or build/model-quality itself
    assert remove._is_link(link) and remove.leads_out(made, folder)
    at = len(docker.calls())
    env = agent(capsys, "remove", "--everything", "--yes")
    _refused(env, "remove.link-out")
    assert _mutations(docker, at) == [] and (outside / "keep.txt").read_text(encoding="utf-8")
    assert (made / "build" / "install" / "project.json").exists()


@windows
def test_h1_the_removal_walk_removes_a_junction_itself_never_its_target(tmp_path, no_isjunction):
    """Inside a folder removed: a junction to a folder outside, and one back to the clone's own root (a loop), are
    each removed themselves; what they lead to is kept, and the walk never goes into either."""
    clone, outside = tmp_path / "clone", tmp_path / "outside"
    (clone / "build" / "install" / "tour").mkdir(parents=True)
    (clone / "deploy").mkdir()
    (clone / "deploy" / "keep.txt").write_text("the clone's own\n", encoding="utf-8")
    _junction(clone / "build" / "install" / "tour" / "out", outside)
    (outside / "keep.txt").write_text("outside the clone\n", encoding="utf-8")
    _junction(clone / "build" / "install" / "loop", clone)
    assert remove.leads_out(clone, clone / "build" / "install")
    (clone / "build" / "install" / "tour" / "out").rmdir()          # the junction alone: its target stays
    assert (outside / "keep.txt").exists()
    assert not remove.leads_out(clone, clone / "build" / "install")   # the loop leads inside, and is not walked
    _junction(clone / "build" / "install" / "tour" / "out", outside)
    remove._remove_tree(clone / "build" / "install")
    assert not (clone / "build" / "install").exists()
    assert (outside / "keep.txt").exists() and (clone / "deploy" / "keep.txt").exists()


def _tag_of(prefix: str) -> str:
    _, pulled = remove.images_of({})
    return next(p for p in pulled if p.startswith(prefix)).split("@")[0]


def test_m1_a_users_own_repo_tag_with_its_own_id_is_kept(made, docker, capsys):
    """`postgres:17.11-alpine` pulled by the user (another image than the install's digest): never planned, never
    removed (install-9 review, M1)."""
    tag = _tag_of("postgres:")
    images = docker.world["images"]
    images[tag] = {"Id": "sha256:users-own-postgres"}
    docker.set(images=images)
    dry = agent(capsys, "remove", "--everything", "--dry-run")
    assert not [s for s in dry["data"]["remove"] if tag in s["what"] or tag in s.get("run", "")]
    assert any("repo:tag" in k for k in dry["data"]["keep"])
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0, env["findings"]
    assert docker.world["images"] == {tag: {"Id": "sha256:users-own-postgres"}}


def test_m1_a_digest_image_here_before_the_install_is_kept_and_said(clone, docker, capsys):
    postgres = remove.digest_ref(next(p for p in remove.images_of({})[1] if p.startswith("postgres:")))
    docker.set(images={postgres: _images()[postgres]})
    _start(clone, docker, capsys)
    rec = record.read(clone)
    assert postgres not in rec.images and sorted(rec.images) == sorted(set(remove.pulled_refs()) - {postgres})
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0, env["findings"]
    kept = [f["message"] for f in env["findings"] if f["code"] == "remove.kept"]
    assert any(postgres in m and "before the install" in m for m in kept)
    assert set(docker.world["images"]) == {postgres}


def test_m1_a_digest_image_the_install_pulled_is_removed(made, docker, capsys):
    pulled = remove.pulled_refs()
    assert sorted(record.read(made).images) == pulled
    dry = agent(capsys, "remove", "--everything", "--dry-run")
    assert {s["run"] for s in dry["data"]["remove"] if "image rm" in s.get("run", "")} >= {
        f"docker image rm {ref}" for ref in pulled}
    assert agent(capsys, "remove", "--everything", "--yes")["exit"] == 0
    assert not set(pulled) & set(docker.world["images"])


def test_m1_reset_carries_the_pulled_images_into_kept_json_and_the_next_start_takes_them(made, docker, capsys):
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    kept = json.loads((made / "build" / "install" / "kept.json").read_text(encoding="utf-8"))
    assert kept["images"] == remove.pulled_refs()
    assert agent(capsys, "answer", "orientation.done=true")["exit"] == 0
    _start(made, docker, capsys)
    assert sorted(record.read(made).images) == remove.pulled_refs()


def test_l2_a_clone_that_never_installed_plans_no_image_removal(made, docker, capsys):
    """No install record and nothing of ark-demo in Docker (the reviewer's test_probe_two): the installer made nothing
    here, so no image is planned or removed (install-9 review, L2)."""
    (made / "build" / "install" / "project.json").unlink()
    docker.set(projects=[], volumes={})
    images = docker.world["images"]
    dry = agent(capsys, "remove", "--dry-run")
    assert not [s for s in dry["data"]["remove"] if s["kind"] == "docker"], dry["data"]["remove"]
    assert agent(capsys, "remove", "--yes")["exit"] == 0
    assert docker.world["images"] == images


@pytest.mark.parametrize("change", ["tie", "list"])
def test_l1_a_change_between_the_list_and_the_yes_runs_nothing(change, made, docker, capsys, monkeypatch):
    """A person's yes may wait: what is there is read again before the first step, and a difference runs nothing
    (`remove.changed`): the tie broken (a volume made again), or the list itself changed (a container outside the
    project now made from a built image) (install-9 review, L1)."""
    from pda.install import __main__ as main
    from pda.install import check

    level = "reset" if change == "tie" else "remove"

    def yes_after_a_change(term, p, data):
        if change == "tie":
            volumes = docker.world["volumes"]
            volumes["ark-demo_store-data"]["CreatedAt"] = "2030-01-01T00:00:00Z"
            docker.set(volumes=volumes)
        else:
            gateway = docker.world["images"]["ark-gateway:0.1-dev"]["Id"]
            docker.set(containers=[{"Image": gateway, "project": None}])
        return True

    monkeypatch.setattr(check, "interactive", lambda: True)
    monkeypatch.setattr(remove, "confirm", yes_after_a_change)
    files, at = _files(made), len(docker.calls())
    code = main.main(["--json", level])
    env = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert code == 2 and codes_of(env)[-1] == "remove.changed", env["findings"]
    assert _mutations(docker, at) == [] and _files(made) == files
    assert (made / "build" / "install" / "mock-ai" / "tokens.json").exists() and env["data"]["removed"] == []


def test_reset_and_everything_remove_the_answers_own_values_with_the_draft_and_remove_does_not(made, docker, capsys):
    """The user's own values the draft says are given (`secrets/install-personal.yaml`, DR-290) go with the draft:
    listed and removed by `reset` and `remove --everything`, kept by `remove`, which keeps the draft."""
    from pda import secret_files

    private = made / "secrets" / engine.PERSONAL_FILE
    secret_files.write(private, f"format: {engine.PERSONAL_FORMAT}\n", encoding="utf-8", shared=False)
    rel = f"secrets/{engine.PERSONAL_FILE}"
    assert rel not in str(agent(capsys, "remove", "--dry-run"))
    for level in (["reset"], ["remove", "--everything"]):
        assert rel in str(agent(capsys, *level, "--dry-run")), level
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    assert not private.exists() and (made / "secrets" / "connector_ts_authkey").exists()


# --- the final review's fixes (installer lens) -------------------------------------------------------------------

def _running(docker) -> list[str]:
    """The services the stand-in shows running in ark-demo, whatever profile: what Docker itself would show (`docker ps`
    by the project's label)."""
    if not any(p["Name"] == "ark-demo" for p in docker.world.get("projects", [])):
        return []
    gone, stopped = set(docker.world.get("removed", [])), set(docker.world.get("stopped", []))
    return sorted(s for s in docker.world.get("last_up", {}).get("services", []) if s not in gone | stopped)


def _profile_flags(call: list[str]) -> list[str]:
    return [call[i + 1] for i, a in enumerate(call) if a == "--profile"]


def _line_calls(docker, since: int = 0) -> list[list[str]]:
    """Every compose call that names the line: all but `ls`, `version` and the model's one-off pull (`run`)."""
    return [c for c in docker.calls()[since:] if c[0] == "compose" and c[1] not in ("ls", "version")
            and "run" not in c]


@pytest.mark.parametrize("level", list(ARGV))
def test_final_m1_each_level_leaves_nothing_running_with_the_profiled_services(level, made, docker, capsys):
    """`sources` is `profiles: [demo]` (deploy/compose.yaml) and the start's up enables it; a stop or down without
    the profile would leave it running, and its volumes in use (final review, installer M1; DR-291)."""
    assert "sources" in _running(docker)
    env = agent(capsys, *ARGV[level], "--yes")
    assert env["exit"] == 0, env["findings"]
    assert _running(docker) == []
    if level == "stop":
        assert docker.world["projects"][0]["Status"].startswith("exited")
    else:
        assert not docker.world.get("projects"), "compose still lists ark-demo after its down"


@pytest.mark.parametrize("level", list(ARGV))
def test_final_m1_every_compose_call_of_start_and_the_removals_carries_the_ups_profiles(level, made, docker,
                                                                                         capsys):
    ups = [c for c in docker.calls() if c[0] == "compose" and "up" in c]
    assert ups and all(_profile_flags(c) == list(start.PROFILES) == ["demo"] for c in ups)
    assert agent(capsys, *ARGV[level], "--yes")["exit"] == 0
    calls = _line_calls(docker)
    assert {c[c.index("--profile") + 2] for c in calls if "--profile" in c} >= {"up", "ps", "exec"}
    assert any(set(c) & {"down", "stop"} for c in calls)
    for call in calls:
        assert _profile_flags(call) == _profile_flags(ups[0]), call


def test_final_m1_a_failed_health_takes_the_profiled_services_down_too(clone, docker, capsys):
    """INS-14's takedown (`demo_or_down`): the gateway answering own, the project is taken down whole."""
    assert agent(capsys, "answer", *_pairs({**ALL, "machine.assistant": "standin"}))["exit"] == 0
    assert agent(capsys, "apply")["exit"] == 0
    docker.set(health="own", up_volumes=VOLUMES)
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "demo.health", env["findings"]
    assert _running(docker) == [] and not docker.world.get("projects")
    downs = [c for c in docker.calls() if c[0] == "compose" and "down" in c]
    assert downs and all(_profile_flags(c) == ["demo"] for c in downs)


def test_final_m1_the_switch_takes_the_running_line_down_whole(made, docker, capsys):
    """`switch_down` (a start or `connect --off funnel` that changes the connector override): its down and its
    `ps --all` check carry the profile, so nothing of the old line is left beside the new one."""
    clone = engine.Clone(made)
    seen = record.view()
    running = start.listed_files(seen)
    assert "sources" in _running(docker)
    at = len(docker.calls())
    start.switch_down(clone, running, [*running, start.FUNNEL], start.compose_env(), [])
    assert _running(docker) == [] and not docker.world.get("projects")
    calls = _line_calls(docker, at)
    assert [c[c.index("--profile") + 2] for c in calls] == ["down", "ps"]
    assert all(_profile_flags(c) == ["demo"] for c in calls)


def test_final_m1_the_stand_in_leaves_a_disabled_profile_as_compose_does(made, docker, capsys, monkeypatch):
    """The stand-in held to Compose v5.6.1 (the reviewer's run on ark-test): a stop or down without the profile
    leaves the profiled service running, and compose still lists the project; the profile takes it all."""
    monkeypatch.setattr(start, "PROFILES", ())          # the engine as it was before the fix
    assert agent(capsys, "stop", "--yes")["exit"] == 0
    assert _running(docker) == ["sources"]
    assert docker.world["projects"][0]["Status"].startswith("running")
    assert agent(capsys, "remove", "--yes")["exit"] == 0
    assert _running(docker) == ["sources"] and docker.world.get("projects")
    monkeypatch.setattr(start, "PROFILES", ("demo",))
    assert agent(capsys, "remove", "--yes")["exit"] == 0
    assert _running(docker) == [] and not docker.world.get("projects")


def test_final_l1_a_mount_that_was_there_before_the_install_is_kept_by_everything(clone, docker, capsys):
    """build/model-quality holds a developer's cards and reports before the installer's first start: no start made
    it, so `remove --everything` keeps it and says why (final review, installer L1; DR-292)."""
    cards = clone / "build" / "model-quality" / "card.json"
    cards.parent.mkdir(parents=True)
    cards.write_text("{}\n", encoding="utf-8")
    _start(clone, docker, capsys)
    assert record.read(clone).made == []
    dry = agent(capsys, "remove", "--everything", "--dry-run")
    assert not [s for s in dry["data"]["remove"] if "model-quality" in s["what"]]
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0, env["findings"]
    kept = [f["message"] for f in env["findings"] if f["code"] == "remove.kept"]
    assert any("build/model-quality" in m and "before the installer" in m for m in kept)
    assert cards.read_text(encoding="utf-8") == "{}\n"


def test_final_l1_a_mount_a_start_made_is_recorded_and_carried_through_a_reset(made, docker, capsys):
    assert record.read(made).made == ["build/model-quality"]
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    kept = json.loads((made / "build" / "install" / "kept.json").read_text(encoding="utf-8"))
    assert kept["made"] == ["build/model-quality"]
    assert agent(capsys, "answer", "orientation.done=true")["exit"] == 0
    _start(made, docker, capsys)
    assert record.read(made).made == ["build/model-quality"]
    assert agent(capsys, "remove", "--everything", "--yes")["exit"] == 0
    assert not (made / "build" / "model-quality").exists()


@pytest.mark.parametrize("level", ["reset", "everything"])
@pytest.mark.parametrize("mark, code", [("t", "demo.store-own"), ("fails", "remove.mark-unread"),
                                        ("garbled", "remove.mark-unread")], ids=["on", "fails", "garbled"])
def test_final_l2_the_stores_own_mark_is_read_from_the_store_before_its_volume_goes(level, mark, code, made, docker,
                                                                                    capsys):
    """settings and deploy/.env say demo, and the store itself says it holds the user's data (`pda.own_data`, set by
    a migrate and never unset): nothing is removed; a mark that cannot be read refuses too (DR-293)."""
    docker.set(own_mark=mark)
    files, world, at = _files(made), docker.world, len(docker.calls())
    env = agent(capsys, *ARGV[level], "--yes")
    _refused(env, code)
    said = next(f["message"] for f in env["findings"] if f["code"] == code)
    assert "pda.own_data" in said
    _nothing_changed(made, docker, files, world, at)
    reads = [c for c in docker.calls()[at:] if "exec" in c and "store" in c]
    assert reads and all(c[c.index("store") + 1:c.index("store") + 3] == ["sh", "-c"] for c in reads)
    assert all("pg_db_role_setting" in c[-1] and "unset PGOPTIONS" in c[-1] for c in reads)


def test_final_l2_the_mark_read_off_lets_the_store_volume_go(made, docker, capsys):
    docker.set(own_mark="f")
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    assert "ark-demo_store-data" not in docker.world["volumes"]


def test_final_l2_remove_and_stop_never_read_the_mark(made, docker, capsys):
    docker.set(own_mark="fails")
    for level in ("stop", "remove"):
        assert agent(capsys, *ARGV[level], "--yes")["exit"] == 0, level
    assert not [c for c in docker.calls() if "exec" in c and "store" in c]


def test_final_l3_everything_after_a_reset_removes_what_kept_json_names_without_a_start(made, docker, capsys):
    """After `reset`, `remove --everything` takes the two kept volumes, the pulled images kept.json carries and
    kept.json itself, last, without the orientation, the answers, apply or start (DR-294)."""
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    assert sorted(docker.world["volumes"]) == KEPT
    at = len(docker.calls())
    dry = agent(capsys, "remove", "--everything", "--dry-run")
    assert dry["exit"] == 0, dry["findings"]
    whats = [s["what"] for s in dry["data"]["remove"]]
    assert whats[-1].startswith("build/install/kept.json")
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0 and "remove.done" in codes_of(env), env["findings"]
    assert docker.world["volumes"] == {}
    assert not set(remove.pulled_refs()) & set(docker.world["images"])
    assert not (made / "build" / "install" / "kept.json").exists()
    assert not (made / "secrets" / "connector_ts_authkey").exists()
    assert not (made / "build" / "model-quality").exists()
    assert not [c for c in docker.calls()[at:] if c[0] == "compose" and "up" in c], "it started nothing"


def test_final_l3_kept_json_naming_another_volume_leaves_it(made, docker, capsys):
    """kept.json may name only the two volumes a reset keeps: any other it names is left and said."""
    assert agent(capsys, "reset", "--yes")["exit"] == 0
    path = made / "build" / "install" / "kept.json"
    kept = json.loads(path.read_text(encoding="utf-8"))
    volumes = docker.world["volumes"]
    volumes["ark-demo_store-data"] = {"CreatedAt": "2026-11-20T00:00:00Z", "project": "ark-demo"}
    docker.set(volumes=volumes)
    kept["volumes"]["ark-demo_store-data"] = "2026-11-20T00:00:00Z"
    record.write_kept(made, record.Kept(kept["project"], kept["folder"], kept["volumes"], kept["images"]))
    env = agent(capsys, "remove", "--everything", "--yes")
    assert env["exit"] == 0, env["findings"]
    assert "ark-demo_store-data" in docker.world["volumes"]
    assert any(f["code"] == "remove.left" and "ark-demo_store-data" in f["message"] for f in env["findings"])
