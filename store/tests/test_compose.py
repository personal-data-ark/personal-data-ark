"""The compose files keep the network rule: every container on an internal network (or none),
no port published by the default start, the dev override's port on 127.0.0.1 alone, the
real-sources override's way out for its one service alone, images pinned by exact version and
digest (a built image's base too); and the compose defaults are the settings' example values.
These read the files; they need no Docker.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from pda import settings

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
BASE = yaml.safe_load((DEPLOY / "compose.yaml").read_text(encoding="utf-8"))
DEV = yaml.safe_load((DEPLOY / "compose.dev.yaml").read_text(encoding="utf-8"))
REAL = yaml.safe_load((DEPLOY / "compose.real-sources.yaml").read_text(encoding="utf-8"))


class _Loader(yaml.SafeLoader):
    """Compose's own tags too: `!override` replaces the base file's value instead of merging."""


_Loader.add_constructor("!override", lambda loader, node: (
    loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode) else loader.construct_mapping(node)))
PAGE_DEV = yaml.load((DEPLOY / "compose.page-dev.yaml").read_text(encoding="utf-8"), Loader=_Loader)
TAILNET = yaml.safe_load((DEPLOY / "compose.page-tailnet.yaml").read_text(encoding="utf-8"))
PUSH = yaml.safe_load((DEPLOY / "compose.push.yaml").read_text(encoding="utf-8"))
ASSISTANT = yaml.safe_load((DEPLOY / "compose.assistant.yaml").read_text(encoding="utf-8"))
PINNED = re.compile(r"^[a-z0-9./-]+:v?\d+(\.\d+)+(-[a-z0-9.]+)?@sha256:[0-9a-f]{64}$")


def test_project_name():
    assert BASE["name"] == "ark-demo"


INHIBIT = {"com.docker.network.bridge.inhibit_ipv4": "true"}


def test_every_network_of_the_default_start_is_internal():
    assert BASE["networks"], "the compose file defines its networks"
    for name, net in BASE["networks"].items():
        assert net.get("internal") is True, f"network {name} must be internal: true"


def test_no_internal_network_carries_an_address_of_this_machine():
    """The security review (DR-49): an internal network's bridge holds its gateway address, where this
    machine's own kernel answers the containers on it. No internal network of the Ark gives one (as
    `connector` since Part I; `store` since DR-63, on a fixed subnet whose first address is kept as
    the gateway and given to no container); the ordinary ones (the named exceptions' ways out, the
    dev overrides' published ports) keep theirs, which they need."""
    files = ["compose.yaml", "compose.assistant.yaml", "compose.push.yaml", "compose.connector.yaml"]
    seen = set()
    for file in files:
        for name, net in yaml.safe_load((DEPLOY / file).read_text(encoding="utf-8"))["networks"].items():
            if net and net.get("internal"):
                assert net.get("driver_opts") == INHIBIT, f"{file}: {name}"
                seen.add(name)
            else:
                assert not (net or {}).get("driver_opts"), f"{file}: {name} is a way out and keeps its address"
    assert seen == {"store", "sources", "page", "gateway-page", "assistant", "model", "model-backend", "push",
                    "connector"}
    assert BASE["networks"]["store"] == {
        "internal": True, "driver_opts": INHIBIT,
        "ipam": {"config": [{"subnet": "${PDA_STORE_SUBNET:-10.240.77.0/28}",
                             "gateway": "${PDA_STORE_GATEWAY:-10.240.77.1}"}]}}


# Every service of every compose file that joins `store` (DR-63): the subnet must hold them all at
# once, with a one-off `run` of one beside them and the first address kept as the gateway.
ON_STORE = {"compose.yaml": {"store", "demo-load", "sources", "page", "gateway"},
            "compose.real-sources.yaml": {"sources-real"}, "compose.dev.yaml": {"store"},
            "compose.page-dev.yaml": {"page"}, "compose.page-demo.yaml": {"page"}}
PROBES_ON_STORE = {"push/tests/probe.compose.yaml": {"push-egress-probe"},
                   "sources/tests/probe.compose.yaml": {"probe-store-only"},
                   "web/tests/probe.compose.yaml": {"probe-store-side"}}


class _AnyTag(yaml.SafeLoader):
    """Every compose tag (`!override`, `!reset`) read as its plain value."""


_AnyTag.add_multi_constructor("!", lambda loader, suffix, node: (
    loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
    else loader.construct_mapping(node) if isinstance(node, yaml.MappingNode) else loader.construct_scalar(node)))


def _on_store(path: Path) -> set[str]:
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=_AnyTag) or {}
    found = set()
    for name, svc in (data.get("services") or {}).items():
        nets = (svc or {}).get("networks") or []
        if "store" in (nets if isinstance(nets, list) else list(nets)):
            found.add(name)
    return found


def test_every_service_on_store_is_counted_and_fits_its_subnet():
    import ipaddress

    repo = DEPLOY.parent
    files = sorted({p for p in repo.glob("**/*compose*.yaml") if ".venv" not in p.parts and "node_modules" not in p.parts})
    counted = {**ON_STORE, **PROBES_ON_STORE}
    for path in files:
        rel = path.relative_to(repo).as_posix()
        key = path.name if path.parent == DEPLOY else rel
        assert _on_store(path) == counted.get(key, set()), f"{rel}: count the services that join store (DR-63)"
    live = set().union(*ON_STORE.values())
    tests = set().union(*ON_STORE.values(), *PROBES_ON_STORE.values())
    s = settings.load(settings.EXAMPLE_FILE)
    for key, names in (("store.subnet", live), ("store.test_subnet", tests)):
        net, gateway = settings.store_subnet(s.get(key))
        free = net.num_addresses - 3         # the network's own, its broadcast, the kept gateway
        assert gateway == net.network_address + 1
        assert len(names) + 1 <= free, f"{key}: {len(names)} services and a one-off run need more than {free}"
        assert not net.overlaps(ipaddress.ip_network("10.240.76.0/29")), "never the VM's switch"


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
        assert re.findall(r"^COPY\s+(\S+)", dockerfile, re.M) == ["requirements.lock"]


@pytest.mark.parametrize("dockerfile, lock, source", [
    ("gateway.Dockerfile", "requirements.lock", "requirements.txt"),
    ("page.Dockerfile", "requirements.lock", "requirements.txt"),
    ("sources.Dockerfile", "requirements.lock", "requirements.txt"),
    ("connector.Dockerfile", "connector/requirements.lock", "connector/requirements.txt"),
    ("push.Dockerfile", "push/requirements.lock", "push/requirements.txt"),     # round 1 review, infrastructure L5
])
def test_an_image_installs_a_hash_pinned_lock_of_its_requirements(dockerfile, lock, source):
    """The security review: the images' packages were pinned by version alone (the connector's only
    two of them). Each image installs a lock (scripts/lock_requirements.py) with --require-hashes:
    every package pinned, with the hash of each of its files, and each requirement in it as pinned."""
    text = (DEPLOY / dockerfile).read_text(encoding="utf-8")
    assert re.findall(r"^COPY\s+(\S+)", text, re.M) == [lock]
    assert "--require-hashes" in text and "--no-deps" in text
    assert (DEPLOY / f"{dockerfile}.dockerignore").read_text(encoding="utf-8").splitlines()[-1] == f"!{lock}"
    locked, name = {}, None
    for line in (DEPLOY.parent / lock).read_text(encoding="utf-8").splitlines():
        found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+) \\$", line)
        if found:
            name = found.group(1).lower().replace("_", "-")
            locked[name] = (found.group(2), [])
        elif line.strip().startswith("--hash=sha256:"):
            assert name and re.fullmatch(r"--hash=sha256:[0-9a-f]{64}( \\)?", line.strip()), line
            locked[name][1].append(line)
        else:
            assert not line.strip() or line.startswith("#"), line
    assert locked and all(hashes for _, hashes in locked.values())
    for line in (DEPLOY.parent / source).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            want, version = line.split("==")
            assert locked[want.split("[")[0].lower()][0] == version.strip(), line


def test_the_push_sender_is_the_one_way_out_it_adds_and_holds_the_private_key_alone():
    assert set(PUSH["services"]) == {"push", "page"}
    push = PUSH["services"]["push"]
    assert push["networks"] == ["push", "push-egress"]
    assert PUSH["networks"] == {"push": {"internal": True, "driver_opts": INHIBIT}, "push-egress": {}}
    assert "ports" not in push and "expose" not in push
    assert push["environment"]["PDA_PUSH_CONTACT"].startswith("${PDA_PUSH_CONTACT:?"), "required, no default"
    keys = [v["source"] for v in push["volumes"] if isinstance(v, dict)]
    assert keys == ["../secrets/vapid_private.pem"]
    assert all(v["read_only"] and not v["bind"]["create_host_path"] for v in push["volumes"] if isinstance(v, dict))
    assert all(v.endswith(":ro") for v in push["volumes"] if isinstance(v, str)), "it reads the subscriptions"
    page = PUSH["services"]["page"]
    assert page["networks"] == {"push": {}}, "the page reaches the sender; no way out for it"
    assert [v["source"] for v in page["volumes"] if isinstance(v, dict)] == ["../secrets/vapid_public.txt"]
    assert "push-subscriptions:/var/lib/pda-push" in page["volumes"]
    dockerfile = (DEPLOY.parent / push["build"]["dockerfile"]).read_text(encoding="utf-8")
    assert all(PINNED.match(b) for b in re.findall(r"^FROM\s+(\S+)", dockerfile, re.M))
    assert re.findall(r"^COPY\s+(\S+)", dockerfile, re.M) == ["push/requirements.lock"]   # its hash-pinned lock
    for line in (DEPLOY.parent / "push" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        assert not line.strip() or line.startswith("#") or re.match(r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*$", line), line


def test_the_real_sources_override_gives_one_service_a_way_out_and_nothing_else():
    assert set(REAL["services"]) == {"sources-real"}, "it adds the real sources and touches nothing else"
    svc = REAL["services"]["sources-real"]
    assert "ports" not in svc and "expose" not in svc and "profiles" not in svc
    assert svc["networks"] == ["store", "sources-egress"]
    assert REAL["networks"] == {"sources-egress": {}}, "the one ordinary network"
    assert "--demo" not in svc["command"]
    binds = [v for v in svc["volumes"] if isinstance(v, dict)]
    assert [v["target"] for v in binds][:1] == ["/src/settings.yaml"]
    for bind in binds:
        assert bind["read_only"] and bind["bind"]["create_host_path"] is False, bind["target"]
    assert all(v.endswith(":ro") for v in svc["volumes"] if isinstance(v, str))


def _interpolate(text: str, env: dict[str, str]) -> str:
    """Compose's `${NAME:-default}`, with `env` as deploy/.env would give it."""
    return re.sub(r"\$\{(PDA_[A-Z_]+):[-?]([^}]*)\}", lambda m: env.get(m.group(1)) or m.group(2), text)


def _mounted_sources(env: dict[str, str]) -> dict[str, set[Path]]:
    """Every file or folder of this machine each compose file's services mount, resolved (deploy/ is the
    project folder): {compose file: {path}}."""
    out: dict[str, set[Path]] = {}
    for path in sorted(DEPLOY.glob("compose*.yaml")):
        data = yaml.load(_interpolate(path.read_text(encoding="utf-8"), env), Loader=_Loader)
        found = out.setdefault(path.name, set())
        for svc in (data.get("services") or {}).values():
            for volume in svc.get("volumes") or []:
                source = volume.get("source") if isinstance(volume, dict) else volume.split(":")[0]
                if isinstance(volume, dict) and volume.get("type") not in (None, "bind"):
                    continue
                if source and source.startswith("."):
                    found.add((DEPLOY / source).resolve())
    return out


HOST_SECRETS = ("door.token", "door-handed.txt", "page-approval.pub")


def test_no_service_mounts_the_secrets_folder_whole_nor_the_host_sides_files(tmp_path):
    """Part K's third fix round, M-a: the secrets folder holds the host side's door token, its record of
    the cards passed on and the page's pinned approval key besides each service's own key; a service
    mounts its own files, each by name, never the folder, and never one of the host side's."""
    secrets = DEPLOY.parent / "secrets"
    mine = tmp_path / "settings.yaml"
    mine.write_text(yaml.safe_dump({"sources": {
        "mail": [{"account": "home", "host": "imap.example.org", "username": "you@example.org",
                  "password_secret": "home_mail"}],
        "calendars": [{"calendar": "family", "url_secret": "family_calendar"}]}}), encoding="utf-8")
    for env in (settings.load(settings.EXAMPLE_FILE).compose_env(), settings.load(mine).compose_env(), {}):
        for name, sources in _mounted_sources(env).items():
            for source in sources:
                assert source != secrets.resolve(), f"{name} mounts the secrets folder whole"
                assert not (source.is_relative_to(secrets.resolve()) and source != secrets.resolve()
                            and source.parent != secrets.resolve()), f"{name} mounts a folder inside it"
                assert source.name not in HOST_SECRETS, f"{name} mounts the host side's {source.name}"
    for path in DEPLOY.glob("compose*.yaml"):
        assert not any(h in path.read_text(encoding="utf-8") for h in HOST_SECRETS), path.name
    # sources-real mounts the secrets the settings name, each by name, at its name in /run/secrets.
    env = settings.load(mine).compose_env()
    real = yaml.load(_interpolate((DEPLOY / "compose.real-sources.yaml").read_text(encoding="utf-8"), env),
                     Loader=_Loader)["services"]["sources-real"]
    named = {v["target"]: v["source"] for v in real["volumes"] if isinstance(v, dict) and v["target"] != "/src/settings.yaml"}
    assert named["/run/secrets/home_mail"] == "../secrets/home_mail"
    assert named["/run/secrets/family_calendar"] == "../secrets/family_calendar"
    unused = {t: s for t, s in named.items() if s == settings.NO_SECRET_FILE}
    assert len(named) == len(settings.SOURCE_SECRET_SLOTS) and len(unused) == len(settings.SOURCE_SECRET_SLOTS) - 2
    assert all(t.startswith("/run/secrets/.unused-") for t in unused)
    assert (DEPLOY / "no-secret.txt").read_text(encoding="utf-8").startswith("No secret: ")
    # More secrets than places: refused when the settings are read, never mounted in part.
    many = tmp_path / "many.yaml"
    many.write_text(yaml.safe_dump({"sources": {"mail": [
        {"account": f"box{i}", "host": "imap.example.org", "username": "you@example.org", "password_secret": f"box{i}"}
        for i in range(len(settings.SOURCE_SECRET_SLOTS) + 1)]}}), encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="more than 8 different secrets"):
        settings.load(many)
    # A name with a line end after it is not a secret's name (fullmatch, not a `$` that lets a line end by).
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump({"sources": {"mail": [{"account": "home", "host": "imap.example.org",
                                                         "username": "you@example.org", "password_secret": "home\n"}]}}),
                   encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="password_secret"):
        settings.load(bad)


def test_the_demos_sources_stay_internal_and_write_the_demo_database():
    for name in ("sources", "fake-imap", "demo-certs"):
        assert BASE["services"][name]["profiles"] == ["demo"], name
    assert BASE["services"]["fake-imap"]["networks"] == ["sources"]
    assert set(BASE["services"]["sources"]["networks"]) == {"store", "sources"}
    command = BASE["services"]["sources"]["command"]
    assert "--demo" in command and command[command.index("--database") + 1] == "${PDA_DEMO_DATABASE:-store_demo}"


def test_compose_defaults_are_the_example_settings():
    text = "".join((DEPLOY / name).read_text(encoding="utf-8")
                   for name in ("compose.yaml", "compose.dev.yaml", "compose.real-sources.yaml",
                                "compose.page-dev.yaml", "compose.page-demo.yaml", "compose.page-tailnet.yaml",
                                "compose.push.yaml",
                                "compose.assistant.yaml", "compose.connector.yaml", "compose.connector-dev.yaml",
                                "compose.funnel.yaml"))
    defaults: dict[str, set[str]] = {}
    for var, value in re.findall(r"\$\{(PDA_[A-Z_]+):-([^}]*)\}", text):
        defaults.setdefault(var, set()).add(value)
    # A value with no default: compose stops with the message until the user sets it.
    required = set(re.findall(r"\$\{(PDA_[A-Z_]+):\?[^}]+\}", text))
    expected = settings.load(settings.EXAMPLE_FILE).compose_env(test=False)
    # the project's name is compose's own variable, its default the compose file's `name:` (DR-363)
    assert expected.pop("COMPOSE_PROJECT_NAME") == BASE["name"] == settings.DEFAULT_PROJECT
    assert required == {"PDA_PUSH_CONTACT"} and expected["PDA_PUSH_CONTACT"] == ""
    assert set(defaults) | required == set(expected) and not set(defaults) & required
    # The names file is the one value that depends on this machine (a names.yaml of your own, if
    # there is one); its default is the plain default's file.
    assert defaults.pop("PDA_NAMES_FILE") == {"../names.example.yaml"}
    assert defaults.pop("PDA_SETTINGS_FILE") == {"../settings.example.yaml"}
    for var, values in defaults.items():
        assert values == {expected[var]}, var


def test_default_ports_are_in_the_arks_range():
    s = settings.load(settings.EXAMPLE_FILE)
    for key in ("store_dev", "store_test", "page_dev", "page_vite", "connector_dev"):
        assert 7400 <= s.get(f"ports.{key}") <= 7499


def test_the_page_server_is_internal_and_believes_its_sidecar_alone():
    page = BASE["services"]["page"]
    assert page["networks"] == {"store": {}, "page": {"aliases": ["page-for-sidecar"]},
                                "gateway-page": {"aliases": ["page-for-gateway"]}}
    assert "profiles" not in page and "ports" not in page and "expose" not in page
    assert page["environment"]["PDA_PAGE_TRUSTED_PEERS"] == "page-sidecar"
    assert page["environment"]["PDA_PAGE_GATEWAY"] == "http://gateway-for-page:7411"
    assert "PDA_PAGE_DEV" not in page["environment"]
    # Every mount read-only (the gateway's token too: read, never written) but the page's own approval key's
    # volume (Part K's fix round, DR-68), which it writes once at its first start and no other service mounts.
    own = "page-approval-key:/var/lib/pda-page-approval"
    assert all(v.endswith(":ro") for v in page["volumes"] if v != own) and own in page["volumes"]
    assert not any(v.startswith("page-approval-key:") for name, service in BASE["services"].items() if name != "page"
                   for v in service.get("volumes") or []), "the gateway never mounts the page's key"
    assert "gateway-page-token:/run/pda-gateway-page:ro" in page["volumes"]
    command = page["command"]
    assert command[command.index("--mode") + 1] == "${PDA_PAGE_MODE:-demo}"   # a fresh clone: the made-up life


def test_the_page_dev_override_publishes_the_page_on_loopback_alone():
    assert set(PAGE_DEV["services"]) == {"page"}
    page = PAGE_DEV["services"]["page"]
    assert page["ports"] == ["127.0.0.1:${PDA_PAGE_PORT:-7403}:8080"]
    assert page["environment"] == {"PDA_PAGE_DEV": "1", "PDA_PAGE_PORT": "${PDA_PAGE_PORT:-7403}",
                                   "PDA_PAGE_GATEWAY": "",
                                   # never the VM's link: this page trusts any local peer (DR-55, the review's M1)
                                   "PDA_PAGE_VM_LINK": "",
                                   # its own role: the made-up life's errands alone (store/tests/test_roles.py)
                                   "PDA_STORE_USER": "${PDA_STORE_PAGE_DEV_USER:-ark_page_dev}",
                                   "PDA_STORE_PASSWORD": "${PDA_STORE_PAGE_DEV_PASSWORD:-ark-page-dev-demo-only}"}
    assert "!override [store, page, page-dev]" in (DEPLOY / "compose.page-dev.yaml").read_text(encoding="utf-8")
    assert PAGE_DEV["networks"] == {"page-dev": {}}
    # Development trusts any peer: it serves the made-up life alone, whatever PDA_PAGE_MODE says.
    command = page["command"]
    assert command[command.index("--mode") + 1] == "demo"


def test_the_page_sidecar_is_tailnet_only_and_the_one_service_with_a_way_out():
    import json

    # It adds the sidecar, and the page server's fixed address on `page` alone (DR-137).
    assert set(TAILNET["services"]) == {"page-sidecar", "page"}
    assert TAILNET["services"]["page"] == {"networks": {"page": {"ipv4_address": "${PDA_PAGE_ADDRESS:-10.240.75.13}"}}}
    side = TAILNET["services"]["page-sidecar"]
    assert "ports" not in side and "expose" not in side and "profiles" not in side
    assert side["networks"] == ["page", "page-egress"]
    assert TAILNET["networks"] == {"page-egress": {}, "page": {"ipam": {"config": [
        {"subnet": "${PDA_PAGE_SUBNET:-10.240.75.0/28}", "ip_range": "${PDA_PAGE_IP_RANGE:-10.240.75.0/29}"}]}}}
    assert PINNED.match(side["image"]) and side["image"].startswith("tailscale/tailscale:")
    # Its machine name is the settings', and never the page server's own service name.
    assert side["hostname"] == side["environment"]["TS_HOSTNAME"] == "${PDA_PAGE_HOSTNAME:-ark-page}"
    assert settings.load(settings.EXAMPLE_FILE).get("tunnel.page_hostname") not in settings.PAGE_SERVICES
    env = side["environment"]
    assert env["TS_USERSPACE"] == "true" and "TS_AUTHKEY" not in env and "TS_AUTH_KEY" not in env
    # Read without a line ending: a key file saved on Windows ends in CR LF.
    assert "tr -d '\\r\\n' < /run/secrets/page_ts_authkey" in side["entrypoint"][-1]
    binds = {v["target"]: v for v in side["volumes"] if isinstance(v, dict)}
    key = binds["/run/secrets/page_ts_authkey"]
    assert key["read_only"] and key["bind"]["create_host_path"] is False and key["source"].startswith("../secrets/")
    serve = json.loads((DEPLOY / "page-serve.json").read_text(encoding="utf-8"))
    assert serve["AllowFunnel"] and not any(serve["AllowFunnel"].values()), "never Funnel"
    handlers = [h for site in serve["Web"].values() for h in site["Handlers"].values()]
    assert handlers == [{"Proxy": "http://page:8080"}]
    assert "funnel" not in " ".join(side["entrypoint"]).lower()


def test_the_pages_dev_server_ports_are_the_settings():
    s = settings.load(settings.EXAMPLE_FILE)
    vite = (DEPLOY.parent / "web" / "app" / "vite.config.js").read_text(encoding="utf-8")
    assert f"PDA_PAGE_VITE_PORT || {s.get('ports.page_vite')})" in vite
    assert f"'http://127.0.0.1:{s.get('ports.page_dev')}'" in vite


def test_the_gateway_is_internal_with_no_port_and_its_local_listener_inside():
    gateway = BASE["services"]["gateway"]
    assert gateway["networks"] == {"store": {}, "gateway-page": {"aliases": ["gateway-for-page"]}}
    assert "profiles" not in gateway and "ports" not in gateway and "expose" not in gateway
    # Its code and settings read-only; the one volume it writes holds the page's token, which the
    # page's server alone also mounts (DR-29).
    assert [v for v in gateway["volumes"] if not v.endswith(":ro")] == ["gateway-page-token:/run/pda-gateway-page"]
    users = [n for n, svc in BASE["services"].items() if any("gateway-page-token" in v for v in svc.get("volumes", []))]
    assert sorted(users) == ["gateway", "page"]
    members = [n for n, svc in BASE["services"].items() if "gateway-page" in (svc.get("networks") or [])]
    assert sorted(members) == ["gateway", "page"], "the page listener's network: the two alone"
    command = gateway["command"]
    assert command[command.index("--page-bind") + 1] == "gateway-for-page"
    assert gateway["tmpfs"] == ["/run/pda-gateway:uid=10001,gid=10001,mode=0700", "/tmp"], "the token: its user alone"
    # the live images by their own tag (DR-125): 0.1-dev in a checkout, <project>-live in a release copy
    assert gateway["image"] == "ark-gateway:${PDA_IMAGE_TAG:-0.1-dev}" and gateway["build"]["dockerfile"] == "deploy/gateway.Dockerfile"
    for override in (DEV, PAGE_DEV):
        assert "gateway" not in override["services"], "no override publishes the gateway"


def test_the_page_dev_overrides_page_has_no_route_to_the_gateway():
    """DR-33: compose's own merge of the two files (`docker compose config`, no daemon needed). The
    development page is off the gateway's page network, without its address or its token; the one
    network it shares with the gateway is the store's, where the gateway listens on nothing (its local
    listener is on its own loopback, its page listener on its address on `gateway-page` alone)."""
    import json
    import shutil
    import subprocess

    import pytest

    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    merged = subprocess.run(["docker", "compose", "-p", "pda-config-check", "-f", str(DEPLOY / "compose.yaml"),
                             "-f", str(DEPLOY / "compose.page-dev.yaml"), "--profile", "demo", "config",
                             "--format", "json"], capture_output=True, text=True, timeout=60, check=True)
    services = json.loads(merged.stdout)["services"]
    page, gateway = services["page"], services["gateway"]
    assert set(page["networks"]) == {"store", "page", "page-dev"}
    assert set(page["networks"]) & set(gateway["networks"]) == {"store"}
    assert not page["environment"].get("PDA_PAGE_GATEWAY"), "no gateway address"
    assert not any(v.get("source") == "gateway-page-token" for v in page["volumes"]), "no gateway token"
    assert page["environment"]["PDA_PAGE_DEV"] == "1"
    command = gateway["command"]
    assert command[command.index("--page-bind") + 1] == "gateway-for-page"
    assert gateway["networks"]["gateway-page"]["aliases"] == ["gateway-for-page"]
    assert "ports" not in gateway


def test_each_service_connects_with_its_own_role_and_no_container_reads_a_password_file():
    """DR-32: the superuser makes and migrates the store, and loads the made-up life; every other
    service connects as its own role, handed its own password alone; the settings a container
    mounts are the copy without a password."""
    own = {"sources": "SOURCES", "page": "PAGE", "gateway": "GATEWAY"}
    services = {**BASE["services"], **REAL["services"]}
    own["sources-real"] = "SOURCES"
    for name, svc in services.items():
        env = svc.get("environment") or {}
        text = yaml.safe_dump(env)
        if name in own:
            role = own[name]
            assert env["PDA_STORE_USER"].startswith("${PDA_STORE_%s_USER:-" % role), name
            assert env["PDA_STORE_PASSWORD"].startswith("${PDA_STORE_%s_PASSWORD:-" % role), name
            others = [r for r in ("SOURCES", "PAGE", "GATEWAY") if r != role]
            assert not any(f"PDA_STORE_{r}_" in text for r in others), name
        elif name == "store":
            assert all(f"PDA_STORE_{r}_PASSWORD" in env for r in ("SOURCES", "PAGE", "GATEWAY"))
        elif name == "demo-load":
            assert env["PGUSER"] == "${PDA_STORE_USER:-ark}", "the made-up life's own loader"
        else:
            assert "PASSWORD" not in text, name
    for path in DEPLOY.glob("compose*.yaml"):
        assert "../settings.yaml" not in path.read_text(encoding="utf-8"), path.name
    mounts = [m for m in REAL["services"]["sources-real"]["volumes"] if isinstance(m, dict)]
    assert any(m["source"] == "./services.local.yaml" and m["target"] == "/src/settings.yaml" for m in mounts)
    assert "${PDA_SETTINGS_FILE:-../settings.example.yaml}:/src/settings.yaml:ro" in BASE["services"]["gateway"]["volumes"]
    for svc in (BASE["services"]["gateway"], REAL["services"]["sources-real"]):
        assert svc["environment"]["PDA_SETTINGS_SERVICE"] == "1", "a mounted file with a password is refused"


def test_the_assistant_is_internal_and_its_model_pull_the_one_way_out():
    """Stage G: the assistant reaches the gateway and its Ollama alone, Ollama reaches nothing, and the
    model pull (the threat model's exception 5) is the one way out, in a profile of its own."""
    assert ASSISTANT["networks"] == {"assistant": {"internal": True, "driver_opts": INHIBIT},
                                     "model": {"internal": True, "driver_opts": INHIBIT},
                                     "model-backend": {"internal": True, "driver_opts": INHIBIT}, "model-pull-egress": {}}
    s = ASSISTANT["services"]
    assert set(s) == {"gateway", "assistant-setup", "assistant", "assistant-ask", "model-door", "ollama", "ollama-pull"}
    # Ollama behind its door (DR-78): the profiles reach `ollama` on `model`, which is the door.
    assert s["ollama"]["networks"] == {"model-backend": {"aliases": ["ollama-backend"]}}
    assert s["model-door"]["networks"] == {"model": {"aliases": ["ollama"]}, "model-backend": {}}
    assert s["model-door"]["command"] == ["python", "/door/model_door.py", "7430", "ollama-backend", "7430"]
    assert s["model-door"]["volumes"] == ["../assistant/model_door.py:/door/model_door.py:ro"]
    for name in ("model-door", "ollama"):
        assert s[name]["cap_drop"] == ["ALL"] and s[name]["security_opt"] == ["no-new-privileges:true"], name
        assert s[name]["read_only"] is True and s[name]["tmpfs"] == ["/tmp"], name
    assert s["ollama"]["volumes"] == ["ollama-models:/root/.ollama"]
    for name in ("assistant", "assistant-ask"):
        assert s[name]["networks"] == ["assistant", "model"], name
        assert all(v.endswith(":ro") for v in s[name]["volumes"]), "the profile and its secrets, read-only"
        assert not any("store" in v or "gateway-page" in v for v in s[name]["volumes"])
    assert s["assistant"]["environment"] == {"PDA_ASSISTANT_ROLE": "chat"}
    assert s["assistant-ask"]["environment"] == {"PDA_ASSISTANT_ROLE": "ask"}
    assert "assistant-chat-keys:/run/pda-assistant:ro" in s["assistant"]["volumes"]
    assert "assistant-ask-keys:/run/pda-assistant:ro" in s["assistant-ask"]["volumes"]
    assert s["gateway"]["networks"] == {"assistant": {"aliases": ["gateway-for-assistant"]}}
    assert s["gateway"]["command"][-2:] == ["--assistant-bind", "gateway-for-assistant"]
    assert s["gateway"]["command"][:-2] == BASE["services"]["gateway"]["command"]
    assert s["assistant-setup"]["network_mode"] == "none"
    # No capabilities and no privilege gained, for each container that runs the assistant or writes
    # its profiles; the setup's root is read-only too (Hermes cannot run that way: DR-34).
    for name in ("assistant-setup", "assistant", "assistant-ask"):
        assert s[name]["cap_drop"] == ["ALL"] and s[name]["security_opt"] == ["no-new-privileges:true"], name
    assert s["assistant-setup"]["read_only"] is True and s["assistant-setup"]["tmpfs"] == ["/tmp"]
    assert s["ollama-pull"]["profiles"] == ["model-pull"] and s["ollama-pull"]["networks"] == ["model-pull-egress"]
    for name, svc in s.items():
        assert "ports" not in svc, name
        if name != "ollama-pull":
            assert "model-pull-egress" not in (svc.get("networks") or []), name
    for name in ("ollama", "ollama-pull"):
        assert PINNED.match(s[name]["image"]), name
    assert s["ollama"]["environment"] == {
        "OLLAMA_HOST": "0.0.0.0:7430", "OLLAMA_CONTEXT_LENGTH": "${PDA_ASSISTANT_NUM_CTX:-65536}",
        "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "${PDA_ASSISTANT_KV_CACHE:-q8_0}", "OLLAMA_KEEP_ALIVE": "1m", "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_NUM_PARALLEL": "1"}
    dockerfile = (DEPLOY / "assistant.Dockerfile").read_text(encoding="utf-8")
    assert all(PINNED.match(b) for b in re.findall(r"^FROM\s+(\S+)", dockerfile, re.M))
    assert "ARG HERMES_PIN=952c941e741e922a9be8fc403c8944c6e96318bb" in dockerfile
    assert not re.findall(r"^COPY", dockerfile, re.M), "no code in the image: it is mounted"


# Round 1 review, infrastructure L2: every service the Ark builds or runs with a way out or a secret is
# hardened like the connector; L4: the page listens on its `page` address alone; privacy L1: the
# Tailscale sidecars upload no logs.
FUNNEL = yaml.safe_load((DEPLOY / "compose.funnel.yaml").read_text(encoding="utf-8"))
HARDENED = [("compose.yaml", BASE, "page", "512m"), ("compose.yaml", BASE, "gateway", "1g"),
            ("compose.page-tailnet.yaml", TAILNET, "page-sidecar", "256m"), ("compose.push.yaml", PUSH, "push", "256m"),
            ("compose.real-sources.yaml", REAL, "sources-real", "512m"),
            ("compose.funnel.yaml", FUNNEL, "connector-sidecar", "256m")]


@pytest.mark.parametrize("file, data, name, memory", HARDENED, ids=[h[2] for h in HARDENED])
def test_each_service_with_a_way_out_or_a_secret_is_hardened(file, data, name, memory):
    service = data["services"][name]
    assert service["cap_drop"] == ["ALL"] and "cap_add" not in service, (file, name)
    assert service["security_opt"] == ["no-new-privileges:true"], (file, name)
    assert service["read_only"] is True, (file, name)
    assert "/tmp" in service["tmpfs"], (file, name)
    assert service["mem_limit"] == memory and 0 < float(service["cpus"]) <= 2, (file, name)
    assert 0 < service["pids_limit"] <= 256, (file, name)


def test_the_page_listens_on_its_page_address_alone():
    page = BASE["services"]["page"]
    command = page["command"]
    listen = command[command.index("--listen") + 1]
    assert listen == "page-for-sidecar" and listen in page["networks"]["page"]["aliases"]
    assert not any(listen in (net or {}).get("aliases", []) for name, net in page["networks"].items() if name != "page")
    assert "page-for-sidecar" in " ".join(page["healthcheck"]["test"])
    # The development override listens on all its addresses (its published port), asked on its loopback.
    dev = PAGE_DEV["services"]["page"]
    assert "127.0.0.1" in " ".join(dev["healthcheck"]["test"])
    assert any(t.startswith("/var/lib/pda-page-approval:") for t in dev["tmpfs"])


@pytest.mark.parametrize("data, name", [(TAILNET, "page-sidecar"), (FUNNEL, "connector-sidecar")])
def test_the_tailscale_sidecars_upload_no_logs(data, name):
    service = data["services"][name]
    assert service["environment"]["TS_TAILSCALED_EXTRA_ARGS"] == "--no-logs-no-support"
    assert service["environment"]["TS_USERSPACE"] == "true"


# Round 2 of the whole-system review, infrastructure M1 (DR-90): on Linux's Docker Engine a bind-mounted
# secret keeps the host's owner and mode; secure-secrets gives a container's secret the group 10001, mode
# 0640, and every service that mounts one joins that group, the root sidecars (no capability) too.
def _all_compose() -> dict[str, dict]:
    return {p.name: yaml.load(p.read_text(encoding="utf-8"), Loader=_Loader) or {}
            for p in sorted(DEPLOY.glob("compose*.yaml"))}


def _secret_targets(service: dict) -> list[str]:
    out = []
    for volume in service.get("volumes") or []:
        target = volume.get("target") if isinstance(volume, dict) else volume.split(":")[1]
        if str(target).startswith("/run/secrets/"):
            out.append(str(target))
    return out


def test_every_service_that_mounts_a_secret_joins_the_readers_group_and_no_other_does():
    from pda import secret_files

    readers = set()
    for file, data in _all_compose().items():
        for name, service in (data.get("services") or {}).items():
            joined = [str(g) for g in service.get("group_add") or []]
            if _secret_targets(service):
                readers.add(name)
                assert joined == [str(secret_files.READER_GID)], (file, name)
            else:
                assert str(secret_files.READER_GID) not in joined, (file, name)
    assert readers == {"push", "page", "page-sidecar", "connector-sidecar", "sources-real"}


def test_a_source_may_not_name_another_services_secret(tmp_path):
    """Crypto-auth L2: a source's password_secret or url_secret naming another service's secret would have it
    mounted into sources-real. The refused names are every secret the compose files mount for another service
    and the host side's own files, read from the files here so the list cannot drift."""
    from pda import secret_files

    others = set(secret_files.HOST_ONLY)
    for file, data in _all_compose().items():
        for name, service in (data.get("services") or {}).items():
            if name == "sources-real":
                continue
            others |= {t.rsplit("/", 1)[1] for t in _secret_targets(service)}
            for volume in service.get("volumes") or []:
                source = volume.get("source") if isinstance(volume, dict) else volume.split(":")[0]
                if isinstance(source, str) and "secrets/" in source:
                    others.add(re.sub(r"\}$", "", source).rsplit("/", 1)[1])
    assert others >= {"page_ts_authkey", "connector_ts_authkey", "vapid_private.pem", "vapid_public.txt"}
    assert others <= set(settings.OTHER_SECRETS), sorted(others - set(settings.OTHER_SECRETS))
    for taken in sorted(n for n in settings.OTHER_SECRETS if settings._NAME.fullmatch(n)):
        for text in (f"sources:\n  mail:\n    - {{account: home, host: imap.example.org, username: you@example.org, "
                     f"password_secret: {taken}}}\n",
                     f"sources:\n  calendars:\n    - {{calendar: family, url_secret: {taken}}}\n"):
            mine = tmp_path / "settings.yaml"
            mine.write_text(text, encoding="utf-8")
            with pytest.raises(settings.SettingsError, match="another service's secret"):
                settings.load(mine)
    mine.write_text("sources:\n  calendars:\n    - {calendar: family, url_secret: family_calendar}\n", encoding="utf-8")
    assert settings.load(mine).get("sources.calendars")[0]["url_secret"] == "family_calendar"


# Round 2 review, infrastructure L4 (DR-92): the store (it shares `store` with sources-real) and the demo profile's
# sources and fake mail server hardened like the others.
def test_the_store_keeps_only_the_capabilities_its_entrypoint_needs():
    store = BASE["services"]["store"]
    assert store["cap_drop"] == ["ALL"]
    assert sorted(store["cap_add"]) == ["CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"]
    assert store["security_opt"] == ["no-new-privileges:true"]
    assert store["mem_limit"] == "1g" and 0 < float(store["cpus"]) <= 2 and 0 < store["pids_limit"] <= 256


@pytest.mark.parametrize("name, memory, caps", [("sources", "512m", None), ("fake-imap", "256m", ["NET_BIND_SERVICE"])])
def test_the_demos_sources_and_fake_mail_are_hardened(name, memory, caps):
    service = BASE["services"][name]
    assert service["profiles"] == ["demo"]
    assert service["cap_drop"] == ["ALL"] and service.get("cap_add") == caps, name
    assert service["security_opt"] == ["no-new-privileges:true"] and service["read_only"] is True, name
    assert "/tmp" in service["tmpfs"] and service["mem_limit"] == memory, name
    assert 0 < float(service["cpus"]) <= 1 and 0 < service["pids_limit"] <= 128, name


def test_the_live_images_have_a_tag_no_checkouts_build_uses():
    """Round 4, infrastructure L1: builds in a checkout (the demo, conformance, ark-test) re-tagged the images
    the live project runs. Every image the Ark builds is tagged by PDA_IMAGE_TAG: 0.1-dev in a checkout and for
    the tests' project, `<project>-live` in a release copy (pda.upgrade hands it too)."""
    for path in DEPLOY.glob("compose*.yaml"):
        for image in re.findall(r"image: (ark-[a-z-]+:\S+)", path.read_text(encoding="utf-8")):
            assert image.endswith(":${PDA_IMAGE_TAG:-0.1-dev}"), (path.name, image)
    example = settings.load(settings.EXAMPLE_FILE)
    assert example.compose_env()["PDA_IMAGE_TAG"] == "0.1-dev" == example.compose_env(test=True)["PDA_IMAGE_TAG"]
    from pda import release

    assert release.image_tag.__wrapped__(DEPLOY.parent, "pda") is None, "a checkout is no release copy"


# Round 8 of the whole-system review, infrastructure MEDIUM (DR-137): Docker's name server answers only for
# containers that are up, and on a container with an ordinary network it asks the outside for any other
# name, so with its target down a sidecar's proxy target could resolve to a machine on the LAN. Each target
# has a fixed address on the network it shares with its sidecar, and the sidecar holds the name to it.
SIDECARS = [("compose.page-tailnet.yaml", "page-sidecar", "page-serve.json", "page", "page"),
            ("compose.funnel.yaml", "connector-sidecar", "funnel-serve.json", "connector", "connector")]


def _defaults(text: str) -> str:
    return _interpolate(str(text), {})


def _proxy_target(serve: str) -> tuple[str, int]:
    import json
    from urllib.parse import urlsplit

    found = json.loads((DEPLOY / serve).read_text(encoding="utf-8"))
    proxies = [h["Proxy"] for site in found["Web"].values() for h in site["Handlers"].values()]
    assert len(proxies) == 1, serve
    url = urlsplit(proxies[0])
    return url.hostname, url.port


@pytest.mark.parametrize("file, sidecar, serve, network, target", SIDECARS, ids=[s[1] for s in SIDECARS])
def test_each_sidecars_proxy_target_is_its_targets_fixed_address(file, sidecar, serve, network, target):
    import ipaddress

    every = _all_compose()
    data = every[file]
    name, _ = _proxy_target(serve)
    side = data["services"][sidecar]
    held = dict(entry.split(":", 1) for entry in side["extra_hosts"])
    assert set(held) == {name}, "the target's name alone, and nothing else, held in /etc/hosts"
    address = ipaddress.ip_address(_defaults(held[name]))
    # The target's own fixed address on the network it shares with the sidecar, in the same file.
    on = data["services"][target]["networks"][network]
    assert ipaddress.ip_address(_defaults(on["ipv4_address"])) == address
    assert network in side["networks"]
    # The name is the target's on that network (its service name or an alias there, in any file).
    names = {target} | {a for d in every.values() for n, s in (d.get("services") or {}).items() if n == target
                        and isinstance((s or {}).get("networks"), dict)
                        for a in ((s["networks"].get(network) or {}).get("aliases") or [])}
    assert name in names
    # Inside the network's subnet, outside the range Docker hands out there, never the network's own,
    # its broadcast or its gateway (the first host).
    ipam = data["networks"][network]["ipam"]["config"]
    assert len(ipam) == 1
    net, given = ipaddress.ip_network(_defaults(ipam[0]["subnet"])), ipaddress.ip_network(_defaults(ipam[0]["ip_range"]))
    assert address in net and address not in given and given.subnet_of(net)
    assert address not in (net.network_address, net.broadcast_address, next(net.hosts()))
    # No other container on that network takes it, in any compose file.
    takers = [(f, n) for f, d in every.items() for n, s in (d.get("services") or {}).items()
              if isinstance((s or {}).get("networks"), dict) and network in s["networks"]
              and _defaults((s["networks"][network] or {}).get("ipv4_address", "")) == str(address)]
    assert takers == [(file, target)]


def test_the_sidecars_targets_addresses_come_from_the_settings_as_the_funnel_sidecars_does():
    """The addresses follow tunnel.connector_subnet and tunnel.page_subnet (deploy/.env), and their
    defaults are the example settings' (test_compose_defaults_are_the_example_settings checks the rest)."""
    env = settings.load(settings.EXAMPLE_FILE).compose_env()
    assert (env["PDA_CONNECTOR_ADDRESS"], env["PDA_FUNNEL_ADDRESS"]) == ("10.240.74.13", "10.240.74.14")
    assert (env["PDA_PAGE_SUBNET"], env["PDA_PAGE_IP_RANGE"], env["PDA_PAGE_ADDRESS"]) == (
        "10.240.75.0/28", "10.240.75.0/29", "10.240.75.13")
    assert "${PDA_CONNECTOR_ADDRESS:-10.240.74.13}" in FUNNEL["services"]["connector-sidecar"]["extra_hosts"][0]
    assert "${PDA_PAGE_ADDRESS:-10.240.75.13}" in TAILNET["services"]["page-sidecar"]["extra_hosts"][0]
    # The serve files are as they were: each proxies to its target by name.
    assert _proxy_target("page-serve.json") == ("page", 8080)
    assert _proxy_target("funnel-serve.json") == ("connector-for-funnel", 7440)


# Round 8 of the whole-system review, infrastructure LOW 1 (DR-138): no compose file bounded its logs, so
# Docker's default json-file driver kept every line a container wrote, a flood's included.
def _every_compose_file() -> dict[str, dict]:
    repo = DEPLOY.parent
    paths = sorted({p for p in repo.glob("**/*compose*.yaml") if ".venv" not in p.parts and "node_modules" not in p.parts})
    return {p.relative_to(repo).as_posix(): yaml.load(p.read_text(encoding="utf-8"), Loader=_AnyTag) or {}
            for p in paths}


def _bounded(logging: dict) -> bool:
    options = logging.get("options") or {}
    sizes = {"k": 1 / 1024, "m": 1, "g": 1024}
    size = options.get("max-size", "")
    if logging.get("driver") not in ("local", "json-file") or not re.fullmatch(r"\d+[kmg]", size):
        return False
    return int(size[:-1]) * sizes[size[-1]] * int(options.get("max-file", 0)) <= 100      # 100 MB a container at most


def test_every_service_has_bounded_logs():
    every = _every_compose_file()
    assert len([f for f in every if f.startswith("deploy/")]) >= 11
    logged = {n for f, d in every.items() if f.startswith("deploy/")
              for n, s in (d.get("services") or {}).items() if (s or {}).get("logging")}
    for file, data in every.items():
        for name, service in (data.get("services") or {}).items():
            service = service or {}
            if "logging" in service:
                assert _bounded(service["logging"]), (file, name)
                assert service["logging"] == {"driver": "local", "options": {"max-size": "10m", "max-file": "3"}}
            else:
                # An override of a service a deploy file defines, which keeps that definition's logging.
                assert name in logged, f"{file}: {name} has no bounded logging of its own and overrides none"
                if file.startswith("deploy/"):
                    assert "image" not in service and "build" not in service, (file, name)
    assert not _bounded({"driver": "json-file"}) and not _bounded({"driver": "local"})


# Round 8 of the whole-system review, infrastructure LOW 2 (DR-138): every long-running container has memory,
# CPU and process limits; Ollama's is the named exception (its model and the GPU set what it needs).
LIMITS_EXCEPTIONS = {"ollama"}


def test_every_long_running_service_has_memory_cpu_and_process_limits():
    seen = set()
    for file, data in _all_compose().items():
        for name, service in (data.get("services") or {}).items():
            if (service or {}).get("restart") != "unless-stopped" or name in LIMITS_EXCEPTIONS:
                continue
            seen.add(name)
            assert service.get("mem_limit") and service.get("cpus") and service.get("pids_limit"), (file, name)
            assert re.fullmatch(r"\d+[mg]", str(service["mem_limit"])) and 0 < float(service["cpus"]) <= 2, (file, name)
            assert 0 < int(service["pids_limit"]) <= 256, (file, name)
    assert {"assistant", "assistant-ask", "model-door"} <= seen
    s = ASSISTANT["services"]
    # The model's door needs little; Hermes more; Ollama none set.
    assert (s["model-door"]["mem_limit"], s["model-door"]["cpus"], s["model-door"]["pids_limit"]) == ("128m", 0.5, 64)
    for name in ("assistant", "assistant-ask"):
        assert (s[name]["mem_limit"], s[name]["cpus"], s[name]["pids_limit"]) == ("2g", 2.0, 256), name
    assert not {"mem_limit", "cpus", "pids_limit"} & set(s["ollama"])
