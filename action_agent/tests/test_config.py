"""The VM's settings (DR-50) and the wall's rules as data (DR-51): the port ACLs let the VM reach
the proxy's port alone, and this machine reach the agent's port alone; the firewall lets the VM's
address reach the proxy's port and blocks everything else on the switch's adapter."""

from __future__ import annotations

import ipaddress
import json
import os

import pytest

from action_agent import config
from pda import settings


def test_the_defaults_collide_with_nothing_usual():
    c = config.load(settings.load())
    net = ipaddress.ip_network(c.subnet)
    for usual in ("192.168.0.0/16", "172.16.0.0/12", "100.64.0.0/10", "10.0.0.0/24", "10.240.74.0/28"):
        assert not net.overlaps(ipaddress.ip_network(usual))
    assert (c.host_address, c.vm_address) == (str(net.network_address + 1), str(net.network_address + 2))
    ports = settings.load().get("ports")
    for port in (c.proxy_port, c.agent_port, c.door_port):
        assert 7400 <= port <= 7499 and port not in ports.values()
    assert (c.memory_gb, c.cpus, c.disk_gb) == (6, 4, 64)
    assert c.vm_name == c.switch_name == "pda-action-agent"
    assert c.vm_dir.endswith(os.path.join("pda-action-agent", "pda-action-agent"))      # <ProgramData>\<prefix>\<vm_name>
    assert c.refuse == ()


def test_the_settings_apply(made_up):
    _, c = made_up
    assert (c.vm_name, c.switch_name, c.hostname) == ("made-up-agent-vm", "made-up-agent-switch", "made-up-agent")
    assert (c.host_address, c.vm_address, c.prefix) == ("10.231.9.9", "10.231.9.10", 29)
    assert (c.proxy_port, c.agent_port, c.door_port, c.memory_gb, c.cpus, c.disk_gb) == (7481, 7482, 7483, 5, 3, 40)
    assert c.vm_dir == "D:\\made-up\\vms\\agent"
    assert c.adapter == "vEthernet (made-up-agent-switch)"


@pytest.mark.parametrize("text,key", [
    ("action_agent:\n  subnet: 192.168.1.0/24\n", "action_agent.subnet"),        # a home network
    ("action_agent:\n  subnet: 172.18.0.0/29\n", "action_agent.subnet"),         # Docker's
    ("action_agent:\n  subnet: 10.240.74.0/29\n", "action_agent.subnet"),        # the connector's own
    ("action_agent:\n  subnet: 100.64.9.0/29\n", "action_agent.subnet"),         # shared (a tailnet's)
    ("action_agent:\n  subnet: 10.231.0.0/16\n", "action_agent.subnet"),         # too wide
    ("action_agent:\n  proxy_port: 5432\n", "action_agent.proxy_port"),
    ("action_agent:\n  door_port: 11434\n", "action_agent.door_port"),
    ("action_agent:\n  agent_port: 7401\n", "action_agent.agent_port"),          # ports.store_dev
    ("action_agent:\n  agent_port: 7460\n", "action_agent"),                     # = proxy_port
    ("action_agent:\n  vm_name: Bad Name\n", "action_agent.vm_name"),
    ("action_agent:\n  memory_gb: 1\n", "action_agent.memory_gb"),
    ("action_agent:\n  vm_dir: relative\\\\folder\n", "action_agent.vm_dir"),
    # (Part J2's second review, E) vm_dir must be its own full path, two folders deep at least.
    ("action_agent:\n  vm_dir: 'D:\\'\n", "action_agent.vm_dir"),                         # a drive root
    ("action_agent:\n  vm_dir: 'D:\\vms'\n", "action_agent.vm_dir"),                      # one folder deep
    ("action_agent:\n  vm_dir: 'D:\\vms\\..\\other'\n", "action_agent.vm_dir"),
    ("action_agent:\n  vm_dir: 'D:\\vms\\.\\agent'\n", "action_agent.vm_dir"),
    ("action_agent:\n  vm_dir: 'D:\\vms.\\agent'\n", "action_agent.vm_dir"),              # a trailing dot
    ("action_agent:\n  vm_dir: 'D:\\vms\\agent '\n", "action_agent.vm_dir"),              # a trailing space
    ("action_agent:\n  vm_dir: 'D:\\vms\\\\agent'\n", "action_agent.vm_dir"),             # a doubled separator
    ("action_agent:\n  vm_dir: 'D:\\vms\\agent\\'\n", "action_agent.vm_dir"),             # a trailing separator
    ("action_agent:\n  vm_dir: 'D:\\vms/../other'\n", "action_agent.vm_dir"),
    ("action_agent:\n  vm_dir: 'D:\\vms\\a:b'\n", "action_agent.vm_dir"),                 # a stream
    ("action_agent:\n  vm_dir: '\\\\server\\share\\vms'\n", "action_agent.vm_dir"),
    ("action_agent:\n  vm_dir: 'D:vms\\agent'\n", "action_agent.vm_dir"),                 # relative to D:'s folder
    ("action_agent:\n  image: {release: 'http://releases.example/26.04', match: x.iso}\n", "action_agent.image.release"),
    ("action_agent:\n  image: {release: 'https://releases.example/noble', match: x.iso}\n", "action_agent.image.release"),
])
def test_a_bad_value_is_refused_naming_the_key(tmp_path, text, key):
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(settings.SettingsError, match=key.replace(".", r"\.")):
        settings.load(path)


@pytest.mark.parametrize("folder", ["D:\\vms\\agent", "E:\\Hyper-V\\pda agent\\one", "C:\\ProgramData\\pda-action-agent\\x"])
def test_a_plain_vm_dir_is_taken(tmp_path, folder):
    path = tmp_path / "settings.yaml"
    path.write_text(f"action_agent:\n  vm_dir: '{folder}'\n", encoding="utf-8")
    assert settings.load(path).get("action_agent")["vm_dir"] == folder


def test_the_port_acls_allow_the_proxys_port_alone(made_up):
    _, c = made_up
    rules = config.port_acls(c)
    allows = [r for r in rules if r["action"] == "Allow"]
    out = [r for r in allows if r["direction"] == "Outbound"]
    into = [r for r in allows if r["direction"] == "Inbound"]
    # Out: TCP to this machine's address, at the proxy's port, and nothing else.
    assert out == [{**out[0], "protocol": "TCP", "remote": "10.231.9.9/32", "remote_port": 7481, "stateful": True}]
    assert "local_port" not in out[0]
    # In: TCP from this machine's address to the agent's port (the host-side door), and nothing else.
    assert into == [{**into[0], "protocol": "TCP", "remote": "10.231.9.9/32", "local_port": 7482, "stateful": True}]
    assert "remote_port" not in into[0]
    # Everything else, either way, IPv4 and IPv6, dropped, below the allows' weight.
    denies = {(r["direction"], r["remote"]) for r in rules if r["action"] == "Deny"}
    assert denies == {(d, n) for d in ("Inbound", "Outbound") for n in ("0.0.0.0/0", "::/0")}
    assert all(r["weight"] < allows[0]["weight"] for r in rules if r["action"] == "Deny")
    assert len(rules) == 6


def test_the_firewall_lets_the_vm_reach_the_proxys_port_alone(made_up):
    _, c = made_up
    rules = config.firewall_rules(c)
    allows = [r for r in rules if r["action"] == "Allow"]
    assert allows == [{**allows[0], "protocol": "TCP", "local_port": "7481", "remote": "10.231.9.10/32",
                       "local": "10.231.9.9/32"}]
    assert "program" not in allows[0]                         # the port and the two addresses, no program (L6)
    blocks = {r["name"].split(" ", 2)[-1]: r for r in rules if r["action"] == "Block"}
    # Every TCP port but the proxy's is blocked, from anyone; anything at all from anyone but the VM.
    assert blocks["tcp blocked"]["local_port"] == "1-7480,7482-65535" and blocks["tcp blocked"]["remote"] == "Any"
    others = blocks["anything from others blocked"]
    assert others["protocol"] == "Any" and others["remote"] == "1.0.0.0-10.231.9.9,10.231.9.11-223.255.255.255"  # privacy-check: allow (an address-space boundary, no one's address)
    assert blocks["udp blocked"]["local_port"] == blocks["icmp blocked"]["local_port"] == "Any"
    assert blocks["ipv6 blocked"]["protocol"] == "Any" and blocks["ipv6 blocked"]["remote"] == "2000::/3,fc00::/7,fe80::/10,ff00::/8"  # privacy-check: allow (an address-space boundary, no one's address)
    # Every other IPv4 protocol, by number (GRE, ESP, IPv6-in-IPv4 among them): nothing but TCP gets through.
    numbers = blocks["protocol blocked"]["protocols"]
    assert set(numbers) | {1, 6, 17} == set(range(1, 256)) and not {1, 6, 17} & set(numbers)
    assert {41, 47, 50, 51, 132} <= set(numbers) and blocks["protocol blocked"]["remote"] == "Any"
    assert all(r["name"].startswith("pda-action-agent made-up-agent-vm ") for r in rules)


def test_vm_config_is_what_the_scripts_read(made_up):
    _, c = made_up
    data = json.loads(config.as_json(c))
    assert data["vm_name"] == "made-up-agent-vm" and data["adapter"] == "vEthernet (made-up-agent-switch)"
    assert data["port_acls"] == config.port_acls(c) and data["firewall"] == config.firewall_rules(c)
    assert data["disk"].startswith("D:\\made-up\\vms\\agent") and data["boot_iso"].endswith("ubuntu-autoinstall.iso")
    assert data["firewall_group"] == "pda-action-agent made-up-agent-vm"
    assert data["marker"].startswith("pda-action-agent (") and "made-up-agent-vm" in data["marker"]
    assert data["boot_iso_hash"] == data["boot_iso"] + ".sha256" and data["agent_key"].endswith("agent.key")
    assert data["agent_key"].startswith("D:\\made-up\\vms\\agent")
    assert [s["name"] for s in data["integration_off"]] == ["Guest Service Interface", "Key-Value Pair Exchange"]


def test_two_setups_on_one_machine_are_kept_apart(tmp_path):
    """(the review, M4) Two settings files differing in vm_name alone: their firewall groups, markers,
    rule names and default folders all differ, so one's build or -Remove never touches the other's."""
    made = []
    for name in ("pda-action-agent", "second-agent-vm"):
        path = tmp_path / f"{name}.yaml"
        path.write_text(f"action_agent:\n  vm_name: {name}\n", encoding="utf-8")
        made.append(config.load(settings.load(path)))
    one, two = made
    assert one.firewall_group != two.firewall_group and one.marker != two.marker and one.vm_dir != two.vm_dir
    assert not {r["name"] for r in config.firewall_rules(one)} & {r["name"] for r in config.firewall_rules(two)}
    assert one.vm_dir.endswith("pda-action-agent") and two.vm_dir.endswith("second-agent-vm")
    assert one.marker not in two.marker and two.marker not in one.marker


@pytest.mark.parametrize("value, ok", [
    ("[]", True), (f"['{81}.{2}.{69}.7']", True), (f"['{81}.{2}.{69}.0/24']", True), ("['203.0.113.0/24']", True),
    ("['192.168.1.1']", False), ("['10.0.0.0/8']", False), ("['127.0.0.1']", False), ("['0.0.0.0/0']", False),
    ("['not an address']", False), ("'203.0.113.7'", False), ("[" + ",".join(["'203.0.113.7'"] * 17) + "]", False),
])
def test_the_homes_public_addresses_setting(tmp_path, value, ok):
    path = tmp_path / "settings.yaml"
    path.write_text(f"action_agent:\n  refuse_addresses: {value}\n", encoding="utf-8")
    if ok:
        assert config.load(settings.load(path)).refuse == tuple(yaml_list(value))
    else:
        with pytest.raises(settings.SettingsError, match=r"action_agent\.refuse_addresses"):
            settings.load(path)


def yaml_list(text: str) -> list:
    import yaml

    return yaml.safe_load(text)


def test_every_firewall_address_is_of_a_form_windows_takes():
    """The first real build stopped at New-NetFirewallRule: "one or more of the address prefixes is
    invalid" (a range from 0.0.0.0). Every RemoteAddress and LocalAddress entry of every rule, for the
    default settings and for VM addresses at the edges of the unicast space, must be of a form it takes."""
    import dataclasses

    base = config.load(settings.load())
    for vm in (base.vm_address, "1.0.0.0", "223.255.255.255", "192.0.2.10"):  # privacy-check: allow (an address-space boundary, no one's address)
        c = dataclasses.replace(base, vm_address=vm)
        for rule in config.firewall_rules(c):
            for field in ("remote", "local"):
                for entry in rule[field].split(","):
                    assert config.firewall_address_ok(entry), (vm, rule["name"], field, entry)


def test_the_address_check_refuses_what_windows_refuses():
    firewall_address_ok = config.firewall_address_ok
    for bad in ("0.0.0.0-10.0.0.1", "10.0.0.3-255.255.255.255", "0.0.0.0/0", "::/0", "::-ffff::1", "10.0.0.5-10.0.0.1",
                "10.0.0.1-fe80::1", "10.0.0.0/33", "not an address", "10.0.0.1/24"):
        assert not firewall_address_ok(bad), bad
    for good in ("Any", "10.240.76.2/32", "1.0.0.0-10.240.76.1", "10.240.76.3-223.255.255.255", "2000::/3", "fe80::/10"):  # privacy-check: allow (an address-space boundary, no one's address)
        assert firewall_address_ok(good), good


def test_no_two_port_acls_share_a_direction_and_a_weight():
    """Hyper-V refuses a second extended port ACL of the same direction and weight (0x800700B7 on the
    first real build); the allows outweigh every deny."""
    rules = config.port_acls(config.load(settings.load()))
    keys = [(r["direction"], r["weight"]) for r in rules]
    assert len(keys) == len(set(keys)), keys
    for direction in ("Outbound", "Inbound"):
        allows = [r["weight"] for r in rules if r["direction"] == direction and r["action"] == "Allow"]
        denies = [r["weight"] for r in rules if r["direction"] == direction and r["action"] == "Deny"]
        assert allows and denies and min(allows) > max(denies)


@pytest.mark.parametrize("char", ["\x00", "\x1b", "\x7f", "\x85", "\x9b", "\u200b", "\u200d", "\u202e", "\u2066", "\ufeff", "\u00ad",
                                  "\U000e0041", "\u2028", "\u2029", "\ud800", "\udc00"])
def test_a_vm_dir_with_anything_unprintable_is_refused(char):
    """J3's third review, L3: no control or format character, line or paragraph separator, or lone half of a
    surrogate pair in a folder the scripts show and use (register.ps1's Test-ArkPlainFolder refuses the same)."""
    assert settings._plain_windows_folder("D:\\vms\\agent")
    assert not settings._plain_windows_folder(f"D:\\vms\\ag{char}ent")
    assert not settings.printable(f"a{char}b") and settings.printable("D:\\vms\\agent \u00e9\U0001f600")


def test_a_vm_dir_with_a_bidi_override_is_refused_naming_the_key(tmp_path):
    path = tmp_path / "settings.yaml"
    path.write_text('action_agent:\n  vm_dir: "D:\\\\vms\\\\ag\\u202eent"\n', encoding="utf-8")
    with pytest.raises(settings.SettingsError, match=r"action_agent\.vm_dir"):
        settings.load(path)


def test_the_prepared_settings_give_the_same_config(made_up, monkeypatch, tmp_path):
    """J3's third review, H1: the elevated run's Python takes the settings from the prepared text build.ps1
    checked (--config), never settings.yaml: the same VmConfig; the staging folder may be another account's;
    any other value that is not what the settings give is refused."""
    from action_agent.__main__ import _settings

    _, c = made_up
    text = config.as_json(c)
    assert config.from_prepared(text) == c
    other = json.loads(text)
    other["seed_staging"] = "D:\\made-up\\daily\\pda-action-agent\\made-up-agent-vm\\seed-staging"
    assert config.from_prepared(json.dumps(other)) == c
    for key, value in (("marker", "x"), ("task_dir", "D:\\elsewhere\\task"), ("firewall", []), ("vm_address", "10.231.9.11")):
        bad = dict(json.loads(text), **{key: value})
        with pytest.raises(ValueError):
            config.from_prepared(json.dumps(bad))
    with pytest.raises(ValueError):
        config.from_prepared("[]")
    file = tmp_path / "build-settings.json"
    file.write_text(text, encoding="utf-8")
    monkeypatch.setenv(settings.PATH_VARIABLE, str(tmp_path / "nothing-here.yaml"))      # settings.yaml is not read
    assert _settings(type("Args", (), {"config": str(file)})()) == c
