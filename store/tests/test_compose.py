"""The compose files keep the network rule: every container on an internal network (or none),
no port published by the default start, the dev override's port on 127.0.0.1 alone, the
real-sources override's way out for its one service alone, images pinned by exact version and
digest (a built image's base too); and the compose defaults are the settings' example values.
These read the files; they need no Docker.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from pda import settings

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
BASE = yaml.safe_load((DEPLOY / "compose.yaml").read_text(encoding="utf-8"))
DEV = yaml.safe_load((DEPLOY / "compose.dev.yaml").read_text(encoding="utf-8"))
REAL = yaml.safe_load((DEPLOY / "compose.real-sources.yaml").read_text(encoding="utf-8"))
PINNED = re.compile(r"^[a-z0-9./-]+:\d+(\.\d+)+(-[a-z0-9.]+)?@sha256:[0-9a-f]{64}$")


def test_project_name():
    assert BASE["name"] == "pda"


def test_every_network_of_the_default_start_is_internal():
    assert BASE["networks"], "the compose file defines its networks"
    for name, net in BASE["networks"].items():
        assert net.get("internal") is True, f"network {name} must be internal: true"


def test_every_service_is_on_an_internal_network_or_none():
    for name, svc in BASE["services"].items():
        if svc.get("network_mode") == "none":
            continue
        assert "network_mode" not in svc, f"{name}: no other network mode"
        nets = svc.get("networks")
        assert nets, f"{name} must name its networks (else Docker gives it the default, ordinary one)"
        for net in nets:
            assert BASE["networks"][net]["internal"] is True, f"{name} is on {net}, which is not internal"


def test_the_default_start_publishes_no_port():
    for name, svc in BASE["services"].items():
        assert "ports" not in svc and "expose" not in svc, name


def test_the_dev_override_publishes_on_loopback_only():
    ports = [p for svc in DEV["services"].values() for p in svc.get("ports", [])]
    assert ports, "the dev override publishes the store"
    for p in ports:
        assert isinstance(p, str) and p.startswith("127.0.0.1:"), p
    assert set(DEV["services"]) == {"store"}, "the override touches the data store alone"


def test_images_are_pinned_by_version_and_digest():
    images = [svc["image"] for svc in BASE["services"].values() if "build" not in svc]
    assert images
    for image in images:
        assert PINNED.match(image), image


def test_a_built_image_starts_from_a_pinned_image_and_copies_no_code():
    built = [svc for svc in [*BASE["services"].values(), *REAL["services"].values()] if "build" in svc]
    assert built
    for svc in built:
        dockerfile = (DEPLOY.parent / svc["build"]["dockerfile"]).read_text(encoding="utf-8")
        bases = re.findall(r"^FROM\s+(\S+)", dockerfile, re.M)
        assert bases and all(PINNED.match(b) for b in bases), bases
        assert re.findall(r"^COPY\s+(\S+)", dockerfile, re.M) == ["requirements.txt"]


def test_the_real_sources_override_gives_one_service_a_way_out_and_nothing_else():
    assert set(REAL["services"]) == {"sources-real"}, "it adds the real sources and touches nothing else"
    svc = REAL["services"]["sources-real"]
    assert "ports" not in svc and "expose" not in svc and "profiles" not in svc
    assert svc["networks"] == ["store", "sources-egress"]
    assert REAL["networks"] == {"sources-egress": {}}, "the one ordinary network"
    assert "--demo" not in svc["command"]
    binds = {v["target"]: v for v in svc["volumes"] if isinstance(v, dict)}
    for target in ("/src/settings.yaml", "/run/secrets"):
        assert binds[target]["read_only"] and binds[target]["bind"]["create_host_path"] is False
    assert all(v.endswith(":ro") for v in svc["volumes"] if isinstance(v, str))


def test_the_demos_sources_stay_internal_and_write_the_demo_database():
    for name in ("sources", "fake-imap", "demo-certs"):
        assert BASE["services"][name]["profiles"] == ["demo"], name
    assert BASE["services"]["fake-imap"]["networks"] == ["sources"]
    assert set(BASE["services"]["sources"]["networks"]) == {"store", "sources"}
    command = BASE["services"]["sources"]["command"]
    assert "--demo" in command and command[command.index("--database") + 1] == "${PDA_DEMO_DATABASE:-store_demo}"


def test_compose_defaults_are_the_example_settings():
    text = "".join((DEPLOY / name).read_text(encoding="utf-8")
                   for name in ("compose.yaml", "compose.dev.yaml", "compose.real-sources.yaml"))
    defaults: dict[str, set[str]] = {}
    for var, value in re.findall(r"\$\{(PDA_[A-Z_]+):-([^}]*)\}", text):
        defaults.setdefault(var, set()).add(value)
    expected = settings.load(settings.EXAMPLE_FILE).compose_env(test=False)
    assert set(defaults) == set(expected)
    for var, values in defaults.items():
        assert values == {expected[var]}, var


def test_default_ports_are_in_the_arks_range():
    s = settings.load(settings.EXAMPLE_FILE)
    for key in ("store_dev", "store_test"):
        assert 7400 <= s.get(f"ports.{key}") <= 7499
