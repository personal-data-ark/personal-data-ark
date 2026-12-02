"""The connector on the internet (stage I, DR-48): the Funnel sidecar's compose shape, read from
`docker compose config` (no auth key, nothing started), its serve configuration, the settings that
feed it, and the connector's refusal to serve an https address without a trusted proxy (DR-41).
Made-up values only."""

from __future__ import annotations

import ipaddress
import json
import re
import subprocess

import pytest

from connector.__main__ import check_proxies
from connector.guard import trusted_networks
from pda import settings
from store import testing

DEPLOY = testing.REPO / "deploy"
SECRET = "/run/secrets/connector_ts_authkey"
EXCEPTIONS = {"page-sidecar", "push", "connector-sidecar"}     # the overrides below that bring a way out


def _config(*names: str, env: dict | None = None) -> dict:
    command = ["docker", "compose", "-p", "ark-test"]
    for name in names:
        command += ["-f", str(DEPLOY / name)]
    found = subprocess.run([*command, "--profile", "demo", "config", "--format", "json"], capture_output=True,
                           text=True, timeout=60, cwd=testing.REPO,
                           env={**testing.TestStore().env, "PDA_PUSH_CONTACT": "mailto:a@example.org", **(env or {})})
    assert found.returncode == 0, found.stderr
    return json.loads(found.stdout)


FUNNEL = ("compose.yaml", "compose.connector.yaml", "compose.funnel.yaml")


def _held(service: dict) -> dict:
    """A service's extra_hosts as compose config gives them (a list of name:address or name=address, or
    a mapping), name to address."""
    found = service.get("extra_hosts") or {}
    if isinstance(found, dict):
        return {k: (v[0] if isinstance(v, list) else v) for k, v in found.items()}
    return dict(re.split(r"[:=]", entry, maxsplit=1) for entry in found)
EVERYTHING = ("compose.yaml", "compose.assistant.yaml", "compose.push.yaml", "compose.page-tailnet.yaml",
              "compose.connector.yaml", "compose.funnel.yaml")


@pytest.fixture(scope="module")
def funnel():
    return _config(*FUNNEL)


def test_the_sidecar_is_on_the_connector_network_at_its_fixed_address_and_its_own_way_out(funnel):
    sidecar = funnel["services"]["connector-sidecar"]
    assert set(sidecar["networks"]) == {"connector", "connector-egress"}
    assert sidecar["networks"]["connector"]["ipv4_address"] == "10.240.74.14"
    assert not sidecar.get("ports") and not sidecar.get("expose") and not sidecar.get("network_mode")
    networks = funnel["networks"]
    assert networks["connector"]["internal"] is True
    # No address of this machine on it (DR-49), with Funnel and without.
    inhibit = {"com.docker.network.bridge.inhibit_ipv4": "true"}
    assert networks["connector"]["driver_opts"] == inhibit
    assert _config("compose.yaml", "compose.connector.yaml")["networks"]["connector"]["driver_opts"] == inhibit
    assert networks["connector"]["ipam"]["config"] == [{"subnet": "10.240.74.0/28", "ip_range": "10.240.74.0/29"}]
    assert not networks["connector-egress"].get("internal")
    on_egress = {n for n, s in funnel["services"].items() if "connector-egress" in (s.get("networks") or {})}
    assert on_egress == {"connector-sidecar"}
    # The connector believes X-Forwarded-For from that address alone, and is still on `connector` alone.
    connector = funnel["services"]["connector"]
    assert connector["environment"]["PDA_CONNECTOR_TRUSTED_PROXIES"] == "10.240.74.14"
    assert set(connector["networks"]) == {"connector"} and not connector.get("ports")
    assert set(connector["networks"]["connector"]["aliases"]) >= {"connector-for-gateway", "connector-for-funnel"}
    # Round 8 review (DR-137): the connector at a fixed address, the sidecar's proxy target held to it.
    assert connector["networks"]["connector"]["ipv4_address"] == "10.240.74.13"
    assert _held(sidecar) == {"connector-for-funnel": "10.240.74.13"}


def test_the_sidecar_is_unprivileged_capped_and_holds_its_key_in_a_read_only_file(funnel):
    sidecar = funnel["services"]["connector-sidecar"]
    assert sidecar["image"].startswith("tailscale/tailscale:") and "@sha256:" in sidecar["image"]
    assert sidecar["cap_drop"] == ["ALL"] and not sidecar.get("cap_add") and not sidecar.get("privileged")
    assert not sidecar.get("devices"), "userspace networking: no /dev/net/tun"
    assert "no-new-privileges:true" in sidecar["security_opt"] and sidecar["read_only"] is True
    assert sidecar["mem_limit"] and sidecar["cpus"] and sidecar["pids_limit"]
    env = sidecar["environment"]
    assert env["TS_USERSPACE"] == "true" and env["TS_AUTH_ONCE"] == "true" and env["TS_HOSTNAME"] == "ark-connector"
    assert "TS_AUTHKEY" not in env and not any("tskey" in str(v).lower() for v in env.values())
    keys = [v for v in sidecar["volumes"] if v.get("target") == SECRET]
    assert len(keys) == 1 and keys[0]["type"] == "bind" and keys[0]["read_only"] is True
    assert keys[0]["source"].replace("\\", "/").endswith("secrets/connector_ts_authkey")
    assert keys[0]["bind"]["create_host_path"] is False
    # The key alone: a carriage return (a file saved on Windows) or a line feed is dropped.
    assert f"$(tr -d '\\r\\n' < {SECRET})" in " ".join(sidecar["entrypoint"])
    assert "cat " not in " ".join(sidecar["entrypoint"])
    serve = [v for v in sidecar["volumes"] if v.get("target") == "/config/serve.json"]
    assert serve and serve[0]["read_only"] is True and serve[0]["source"].replace("\\", "/").endswith("deploy/funnel-serve.json")
    assert any(v.get("target") == "/var/lib/tailscale" and v["type"] == "volume" for v in sidecar["volumes"])


def test_the_key_file_and_names_come_from_the_settings(tmp_path):
    found = _config(*FUNNEL, env={"PDA_CONNECTOR_AUTHKEY_FILE": "../secrets/elsewhere_key", "PDA_CONNECTOR_HOSTNAME":
                                  "ark-door", "PDA_CONNECTOR_SUBNET": "10.240.80.0/28",
                                  "PDA_FUNNEL_ADDRESS": "10.240.80.14", "PDA_CONNECTOR_IP_RANGE": "10.240.80.0/29",
                                  "PDA_CONNECTOR_ADDRESS": "10.240.80.13"})
    sidecar = found["services"]["connector-sidecar"]
    assert found["networks"]["connector"]["ipam"]["config"] == [{"subnet": "10.240.80.0/28",
                                                                 "ip_range": "10.240.80.0/29"}]
    assert sidecar["hostname"] == "ark-door" and sidecar["networks"]["connector"]["ipv4_address"] == "10.240.80.14"
    assert any(v["source"].replace("\\", "/").endswith("secrets/elsewhere_key") for v in sidecar["volumes"])
    assert found["services"]["connector"]["environment"]["PDA_CONNECTOR_TRUSTED_PROXIES"] == "10.240.80.14"
    assert found["services"]["connector"]["networks"]["connector"]["ipv4_address"] == "10.240.80.13"
    assert _held(sidecar) == {"connector-for-funnel": "10.240.80.13"}


def test_the_serve_config_proxies_to_the_connector_alone_with_funnel_on_that_one_address():
    serve = json.loads((DEPLOY / "funnel-serve.json").read_text(encoding="utf-8"))
    assert serve["TCP"] == {"443": {"HTTPS": True}}
    assert list(serve["Web"]) == ["${TS_CERT_DOMAIN}:443"]
    assert serve["Web"]["${TS_CERT_DOMAIN}:443"] == {"Handlers": {"/": {"Proxy": "http://connector-for-funnel:7440"}}}
    assert serve["AllowFunnel"] == {"${TS_CERT_DOMAIN}:443": True}
    assert set(serve) == {"TCP", "Web", "AllowFunnel"}
    # Funnel nowhere else: the page's sidecar keeps it off (the page is for your tailnet alone).
    page = json.loads((DEPLOY / "page-serve.json").read_text(encoding="utf-8"))
    assert set(page["AllowFunnel"].values()) == {False}
    for path in DEPLOY.glob("*.json"):
        if path.name != "funnel-serve.json":
            assert '"AllowFunnel"' not in path.read_text(encoding="utf-8") or path.name == "page-serve.json"


def test_with_every_override_the_sidecar_is_on_no_other_network_and_adds_no_other_way_out():
    everything = _config(*EVERYTHING)
    services, networks = everything["services"], everything["networks"]
    sidecar = services["connector-sidecar"]
    assert set(sidecar["networks"]) == {"connector", "connector-egress"}
    for name in ("store", "page", "gateway-page", "assistant", "model", "push", "sources"):
        on = {n for n, s in services.items() if name in (s.get("networks") or {})}
        assert "connector-sidecar" not in on, name
    on_connector = {n for n, s in services.items() if "connector" in (s.get("networks") or {})}
    assert on_connector == {"connector", "gateway", "connector-sidecar"}
    # The services with an ordinary network: the named exceptions alone (and the model's pull, the
    # assistant's setup step: exception 5).
    ordinary = {n for n, s in services.items()
                if any(not networks.get(net, {}).get("internal") for net in (s.get("networks") or {}))}
    assert ordinary - {"ollama-pull"} == EXCEPTIONS
    without = _config(*(n for n in EVERYTHING if n != "compose.funnel.yaml"))["services"]
    assert set(services) - set(without) == {"connector-sidecar"}


def test_the_public_address_is_derived_from_the_sidecars_name_and_the_tailnet(tmp_path):
    example = settings.load(settings.EXAMPLE_FILE)
    assert example.connector_public_url() is None
    env = example.compose_env()
    assert env["PDA_CONNECTOR_PUBLIC_URL"] == settings.NO_PUBLIC_URL
    assert (env["PDA_CONNECTOR_HOSTNAME"], env["PDA_CONNECTOR_SUBNET"], env["PDA_FUNNEL_ADDRESS"],
            env["PDA_CONNECTOR_IP_RANGE"]) == ("ark-connector", "10.240.74.0/28", "10.240.74.14", "10.240.74.0/29")
    assert env["PDA_CONNECTOR_AUTHKEY_FILE"] == "../secrets/connector_ts_authkey"
    mine = tmp_path / "settings.yaml"
    mine.write_text("tunnel:\n  tailnet: example-tailnet.ts.net\n  connector_subnet: 10.240.90.0/29\n", encoding="utf-8")
    s = settings.load(mine)
    assert s.connector_public_url() == "https://ark-connector.example-tailnet.ts.net"
    assert s.compose_env()["PDA_CONNECTOR_PUBLIC_URL"] == "https://ark-connector.example-tailnet.ts.net"
    assert s.compose_env()["PDA_FUNNEL_ADDRESS"] == "10.240.90.6"
    assert s.compose_env()["PDA_CONNECTOR_IP_RANGE"] == "10.240.90.0/30"
    assert s.compose_env()["PDA_CONNECTOR_ADDRESS"] == "10.240.90.5"


@pytest.mark.parametrize("subnet", ["10.240.74.0/28", "10.240.90.0/29", "192.168.230.0/24", "192.168.240.64/27"])
def test_the_sidecars_address_is_outside_the_range_docker_hands_out(tmp_path, subnet):
    """Part I's review: with the subnet alone, Docker could give the sidecar's fixed address (the
    trusted proxy) to another container started first. The range Docker hands out is the subnet's
    lower half; the sidecar's address is in the upper, and the range still holds the network's
    gateway and the connector and the gateway's containers."""
    mine = tmp_path / "settings.yaml"
    mine.write_text(f"tunnel:\n  connector_subnet: {subnet}\n", encoding="utf-8")
    env = settings.load(mine).compose_env()
    net, given = ipaddress.ip_network(env["PDA_CONNECTOR_SUBNET"]), ipaddress.ip_network(env["PDA_CONNECTOR_IP_RANGE"])
    sidecar = ipaddress.ip_address(env["PDA_FUNNEL_ADDRESS"])
    assert given.subnet_of(net) and sidecar in net and sidecar not in given
    # Docker skips the subnet's own first and last addresses and the network's gateway (its first host).
    free = [a for a in given if a not in (net.network_address, net.broadcast_address, next(net.hosts()))]
    assert len(free) >= 2                                                         # the gateway, one spare
    # Round 8 review (DR-137): the connector's own fixed address, the sidecar's proxy target, is in the
    # upper half too, and is neither the sidecar's nor the subnet's own or broadcast address.
    target = ipaddress.ip_address(env["PDA_CONNECTOR_ADDRESS"])
    assert target in net and target not in given and target != sidecar
    assert target not in (net.network_address, net.broadcast_address)


@pytest.mark.parametrize("subnet", ["10.240.75.0/28", "10.240.91.0/29", "192.168.231.0/24"])
def test_the_page_servers_address_is_in_its_subnet_outside_the_range_docker_hands_out(tmp_path, subnet):
    """Round 8 review (DR-137): the page's sidecar reaches the page's server at its fixed address on
    `page`, derived from tunnel.page_subnet as the Funnel sidecar's is from tunnel.connector_subnet."""
    mine = tmp_path / "settings.yaml"
    mine.write_text(f"tunnel:\n  page_subnet: {subnet}\n", encoding="utf-8")
    env = settings.load(mine).compose_env()
    net, given = ipaddress.ip_network(env["PDA_PAGE_SUBNET"]), ipaddress.ip_network(env["PDA_PAGE_IP_RANGE"])
    page = ipaddress.ip_address(env["PDA_PAGE_ADDRESS"])
    assert str(net) == subnet and given.subnet_of(net) and page in net and page not in given
    assert page not in (net.network_address, net.broadcast_address, next(net.hosts()))
    free = [a for a in given if a not in (net.network_address, net.broadcast_address, next(net.hosts()))]
    assert len(free) >= 2                                                         # the sidecar, one spare


@pytest.mark.parametrize("text", [
    "tunnel:\n  connector_hostname: ark-page\n",                       # the page sidecar's name
    "tunnel:\n  connector_hostname: connector\n",                      # the connector's own name
    "tunnel:\n  connector_hostname: connector-for-funnel\n",
    "tunnel:\n  tailnet: example.org\n",
    "tunnel:\n  tailnet: 'https://example-tailnet.ts.net'\n",
    "tunnel:\n  connector_authkey_file: ../outside/key\n",
    "tunnel:\n  connector_authkey_file: /etc/key\n",
    "tunnel:\n  connector_subnet: 100.64.0.0/28\n",
    "tunnel:\n  connector_subnet: 10.240.74.0/16\n",
    "tunnel:\n  connector_subnet: 10.240.74.5/28\n",
    "tunnel:\n  page_subnet: 100.64.0.0/28\n",                      # round 8 (DR-137): the page network's
    "tunnel:\n  page_subnet: 10.240.75.0/16\n",
    "tunnel:\n  page_subnet: 10.240.74.0/28\n",                     # the connector network's
    "tunnel:\n  page_subnet: 192.168.65.0/28\n",                    # round 9 (DR-164): Docker Desktop's
    "tunnel:\n  page_subnet: 172.17.0.0/28\n",                      # Docker's own bridge
    "tunnel:\n  page_subnet: 10.0.0.0/28\n",                        # a typical router's
    "tunnel:\n  connector_subnet: 192.168.65.0/28\n",
    "tunnel:\n  connector_subnet: 172.17.0.0/28\n",
    "tunnel:\n  connector_subnet: 10.0.0.0/28\n",
    "store:\n  subnet: 10.240.75.0/28\n",                           # the page network's, for the store
    "store:\n  test_subnet: 10.240.75.0/28\n",
    "action_agent:\n  subnet: 10.240.75.8/29\n",                    # and for the VM's switch
])
def test_settings_that_would_break_the_sidecar_are_refused(tmp_path, text):
    mine = tmp_path / "settings.yaml"
    mine.write_text(text, encoding="utf-8")
    with pytest.raises(settings.SettingsError):
        settings.load(mine)


def test_an_https_address_needs_a_trusted_proxy_and_the_placeholder_takes_none():
    """Stage I's step 0 (b), DR-41."""
    proxy = trusted_networks(["10.240.74.14"])
    with pytest.raises(SystemExit, match="trusted_proxies"):
        check_proxies("https://ark-connector.example-tailnet.ts.net", ())
    check_proxies("https://ark-connector.example-tailnet.ts.net", proxy)
    check_proxies("http://127.0.0.1:7405", ())                      # the local test override
    check_proxies("https://ark-connector.invalid", ())              # no one reaches the placeholder
    with pytest.raises(SystemExit, match="tailnet"):
        check_proxies("https://ark-connector.invalid", proxy)        # Funnel up, its address not set
