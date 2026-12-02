"""A demo installed as `pda`, before the rename (docs/designs/ark-rename.md, section 6; DR-311, DR-361), against a
stand-in Docker: `plan`, `check` and `doctor` say `install.renamed` with its fix, `start` never makes `ark-demo`
beside it (its own stopped containers are started again at most), and `remove --everything` takes it whole, by its
own names, carrying the model's download into `ark-demo_ollama-models` for the next first start, which takes it as
it takes a reset's. Nothing real is removed: Docker is the stand-in, and the clone is a folder of the test's own."""

from __future__ import annotations

import pytest

from pda.install import record
from pda.install.tests.conftest import agent, codes_of
from pda.install.tests.test_remove import _start

OLD = record.OLD_PROJECT


def _rename(name: str) -> str:
    return OLD + name[len(record.PROJECT):] if name.startswith(record.PROJECT) else name


@pytest.fixture
def old(clone, docker, capsys):
    """The demo the engine made, then named as the engine before the rename made it: its record, its project, its
    volumes and its built images all `pda`."""
    _start(clone, docker, capsys)
    rec = record.read(clone)
    rec.project = OLD
    rec.volumes = {_rename(n): c for n, c in rec.volumes.items()}
    record.write(clone, rec)
    world = docker.world
    volumes = {_rename(n): {**v, "project": OLD if v.get("project") == record.PROJECT else v.get("project")}
               for n, v in world["volumes"].items()}
    projects = [{**p, "Name": OLD if p["Name"] == record.PROJECT else p["Name"]} for p in world.get("projects", [])]
    images = {("pda-" + r[len("ark-"):] if r.startswith("ark-") else r): i for r, i in world["images"].items()}
    docker.set(volumes=volumes, projects=projects, images=images, containers=[])
    assert record.renamed(clone)
    return clone


def test_plan_check_and_doctor_say_it_was_installed_as_pda(old, docker, capsys):
    for argv in (["plan"], ["check"], ["doctor"]):
        env = agent(capsys, *argv)
        found = [f for f in env["findings"] if f["code"] == "install.renamed"]
        assert found, (argv, codes_of(env))
        assert "installed as pda" in found[0]["message"] and found[0]["fix"]["by"] == "agent"
        assert found[0]["fix"]["run"].endswith("--agent remove --everything --dry-run")


def test_start_never_makes_ark_demo_beside_it(old, docker, capsys):
    at = len(docker.calls())
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-1] == "install.renamed"
    assert not [c for c in docker.calls()[at:] if c[:1] == ["compose"] and "up" in c]
    assert {p["Name"] for p in docker.world["projects"]} == {OLD}


def test_start_wakes_its_own_stopped_containers_and_nothing_more(old, docker, capsys):
    assert agent(capsys, "stop", "--yes")["exit"] == 0
    assert all("exited" in p["Status"] for p in docker.world["projects"])
    at = len(docker.calls())
    env = agent(capsys, "start")
    assert env["exit"] == 2 and codes_of(env)[-2:] == ["start.old-woken", "install.renamed"]
    composed = [c for c in docker.calls()[at:] if c[:1] == ["compose"]]
    assert any("start" in c and c[2] == OLD for c in composed)
    assert not [c for c in composed if "up" in c or "--build" in c]


def test_remove_everything_takes_it_whole_and_carries_the_model(old, docker, capsys):
    dry = agent(capsys, "remove", "--everything", "--dry-run")
    assert dry["exit"] == 0, dry["findings"]
    runs = [s["run"] for s in dry["data"]["remove"] if s["kind"] == "docker"]
    assert runs[0].startswith(f"docker compose -p {OLD} ") and "down" in runs[0]
    assert any(r.startswith("docker volume create") and r.endswith("ark-demo_ollama-models") for r in runs)
    copy = next(r for r in runs if r.startswith("docker run"))
    assert "--network none" in copy and f"{OLD}_ollama-models:/from:ro" in copy and "ark-demo_ollama-models:/to" in copy
    order = [r.split()[1:3] for r in runs]
    assert order.index(["run", "--rm"]) < order.index(["volume", "rm"]), "copied before the old volume goes"
    assert any(r.startswith("docker image rm pda-gateway:") for r in runs), "its own images, by their old names"

    done = agent(capsys, "remove", "--everything", "--yes")
    assert done["exit"] == 0 and "remove.done" in codes_of(done), done["findings"]
    assert not [v for v in docker.world["volumes"] if v.startswith(f"{OLD}_")], "no pda_ volume afterwards"
    assert docker.world["volumes"]["ark-demo_ollama-models"]["project"] == record.PROJECT
    assert not any(r.startswith("pda-") for r in docker.world["images"])
    assert record.read(old) is None and not record.renamed(old)
    kept = record.read_kept(old)
    assert kept.project == record.PROJECT and list(kept.volumes) == ["ark-demo_ollama-models"]
    assert kept.images, "the pulled images carried too, not downloaded again"

    # the next install: the tie takes the carried volume, as it takes a reset's
    ours, why, _ = record.tie(old)
    assert ours, why


def test_without_the_ollama_image_nothing_is_carried(old, docker, capsys):
    images = {r: i for r, i in docker.world["images"].items() if "ollama" not in r}
    docker.set(images=images)
    done = agent(capsys, "remove", "--everything", "--yes")
    assert done["exit"] == 0, done["findings"]
    assert any(f["code"] == "remove.kept" and "not carried" in f["message"] for f in done["findings"])
    assert not [v for v in docker.world["volumes"] if v.startswith(f"{OLD}_") or v.startswith(record.PROJECT)]
    assert record.read_kept(old) is None and not docker.world.get("runs")


def test_with_its_containers_gone_the_store_is_left_to_the_user(old, docker, capsys):
    assert agent(capsys, "remove", "--yes")["exit"] == 0         # the containers and its images, not its volumes
    assert not docker.world.get("projects")
    done = agent(capsys, "remove", "--everything", "--yes")
    assert done["exit"] == 0, done["findings"]
    left = [f for f in done["findings"] if f["code"] == "remove.left" and f"{OLD}_store-data" in f["message"]]
    assert left and "by hand" in left[0]["message"]
    assert set(v for v in docker.world["volumes"] if v.startswith(f"{OLD}_")) == {f"{OLD}_store-data"}
