"""Docker's own answers to the reads doctor and the removals make, against the tests' project (`ark-test`): run in
`ark-test` with the Docker Engine (marked `docker` by the `test_store` fixture; never run without it). Every call here
is a read: nothing is started, stopped or removed by these tests but the tests' own store, which the shared fixture
(store/testing.py) brings up and takes down in `ark-test` as every Docker test does. They hold the stand-in
(fake_docker.py) to the real thing where the engine parses what Docker says (Part 9, DR-272, DR-273, DR-279).

The design's two checks on a real demo (doctor on the demo's running project has no fail; on an `ark-demo` the engine made,
each level leaves what the table says) run in `ark-demo` through the engine, which never touches `ark-test`: they are
by-hand steps (docs/designs/install.md, section 11, Part 9 as built)."""

from __future__ import annotations

import json
import subprocess

import pytest

from pda.install import doctor, record, remove
from store import testing

pytestmark = pytest.mark.docker      # the Docker Engine, in ark-test: never run without it


@pytest.fixture(scope="module")
def test_store():
    yield from testing.session_store()


@pytest.fixture
def real_docker(monkeypatch):
    """The real docker command, for reads alone (conftest.py's guard stands it out otherwise)."""
    monkeypatch.delenv("PDA_INSTALL_TEST", raising=False)
    monkeypatch.setattr(record, "docker_command", lambda: ["docker"])


def _store_container(store) -> str:
    done = store.compose("ps", "--all", "--format", "json", timeout=60)
    rows = record._json_lines(done.stdout)
    name = next(str(r.get("Name")) for r in rows if r.get("Service") == "store")
    assert name
    return name


def test_inspect_gives_what_doctor_reads(test_store, real_docker):
    name = _store_container(test_store)
    found = record._json_lines(record.docker("inspect", name).stdout)
    assert len(found) == 1
    info = found[0]
    assert str(info["Name"]).lstrip("/") == name
    assert isinstance(info["RestartCount"], int)
    assert info["HostConfig"]["LogConfig"]["Type"] == "local"          # DR-138: logs.unbounded stays quiet
    assert doctor.parse_time(info["State"]["StartedAt"]) is not None
    assert doctor.parse_time(info["Created"]) is not None
    assert doctor._tag(info["Config"]["Image"]) == "17.11-alpine"


def test_compose_logs_lines_carry_the_timestamp_doctor_counts_by(test_store, real_docker):
    since = doctor.stamp(doctor._now().replace(year=doctor._now().year - 1))
    done = test_store.compose("logs", "--since", since, "--timestamps", "--no-color", "--no-log-prefix", "store",
                              timeout=120)
    lines = [ln for ln in done.stdout.splitlines() if ln.strip()]
    assert lines and all(doctor._STAMP.match(ln) for ln in lines), lines[:3]
    kinds, _ = doctor.count_errors(done.stdout)
    assert all(e["count"] > 0 and e["first"] for e in kinds.values())


def test_a_pinned_pulled_image_is_found_by_its_references_and_its_users_by_ancestor(test_store, real_docker):
    """The store's image is postgres, pinned by digest in deploy/compose.yaml: `image inspect` finds it by
    `repo@digest` (the reference compose pulls it by, and the only one a removal takes), and `ps --filter
    ancestor=<its id>` lists the tests' store, labelled ark-test, so a removal of `ark-demo` would keep it
    (remove._images)."""
    _, pulled = remove.images_of({"PDA_IMAGE_TAG": "0.1-dev"})
    postgres = next(p for p in pulled if p.startswith("postgres:"))
    ref = remove.digest_ref(postgres)
    assert ref and ref.startswith("postgres@sha256:") and ref in remove.pulled_refs()
    done = record.docker("image", "inspect", "--format", "{{.Id}}", ref, check=False)
    assert done.returncode == 0, done.stderr
    image_id = done.stdout.strip().splitlines()[-1]
    users = record._json_lines(record.docker("ps", "--all", "--filter", f"ancestor={image_id}", "--format",
                                             "json").stdout)
    projects = {lbl.split("=", 1)[1] for u in users for lbl in str(u.get("Labels") or "").split(",")
                if lbl.startswith(f"{record.LABEL}=")}
    assert test_store.project in projects
    plan = remove.Plan("everything")
    remove._images(type("C", (), {"root": remove.settings.REPO})(), plan, [(ref, None)], {})
    assert not plan.steps and plan.kept, "a removal of ark-demo would have taken the tests' store's image"


def test_network_ls_and_inspect_give_the_labels_and_subnets_doctor_compares(test_store, real_docker):
    listed = record._json_lines(record.docker("network", "ls", "--format", "json").stdout)
    ours = [n for n in listed if f"{record.LABEL}={test_store.project}" in str(n.get("Labels") or "").split(",")]
    assert ours, "the tests' store network is labelled for its project"
    found = record._json_lines(record.docker("network", "inspect", *[str(n["ID"]) for n in ours]).stdout)
    subnets = [c.get("Subnet") for n in found for c in (n.get("IPAM") or {}).get("Config") or []]
    assert subnets and all(isinstance(s, str) and "/" in s for s in subnets)


def test_system_df_answers_json_lines(test_store, real_docker):
    done = subprocess.run(["docker", "system", "df", "--format", "json"], capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    rows = [json.loads(ln) for ln in done.stdout.splitlines() if ln.strip()]
    assert rows and all({"Type", "Size", "Reclaimable"} <= set(r) for r in rows)
