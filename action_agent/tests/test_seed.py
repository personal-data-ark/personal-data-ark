"""The seed (DR-50): the autoinstall user-data rendered from the template and the settings, against
a golden file; nothing secret in it; the settings applied; the VM's two scripts inlined whole."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
import yaml

from action_agent import seed

GOLDEN = Path(__file__).resolve().parent / "golden" / "user-data.yaml"
KEY = "ab" * 32                             # a made-up door-to-agent key, of its shape


def folded(text: str) -> str:
    """The rendered text with each inlined script put back as its marker (they are checked apart)."""
    for name in seed.INLINE:
        text = text.replace(seed._inline(name), "{{FILE:" + name + "}}")
    return text.replace(KEY, "{{AGENT_KEY}}")


def test_the_user_data_is_the_golden_file(made_up):
    _, c = made_up
    got = folded(seed.user_data(c, KEY))
    if os.environ.get("PDA_WRITE_GOLDEN") == "1":
        GOLDEN.write_text(got, encoding="utf-8", newline="\n")
    assert got == GOLDEN.read_text(encoding="utf-8")


def test_the_settings_are_applied_and_the_scripts_inlined(made_up):
    _, c = made_up
    data = yaml.safe_load(seed.user_data(c, KEY))["autoinstall"]
    wall = data["network"]["ethernets"]["wall"]
    assert wall["addresses"] == ["10.231.9.10/29"] and "routes" not in wall and "nameservers" not in wall
    assert "gateway4" not in wall and wall["dhcp4"] is False and wall["dhcp6"] is False
    assert data["proxy"] == "http://10.231.9.9:7481"
    assert data["ssh"]["install-server"] is False
    user = data["user-data"]
    assert user["hostname"] == "made-up-agent"
    files = {f["path"]: f["content"] for f in user["write_files"]}
    for name in seed.INLINE:
        assert files[f"/opt/pda/{name}"] == (Path(seed.HERE) / name).read_text(encoding="utf-8")
    assert "--listen 10.231.9.10 --port 7482" in files["/etc/systemd/system/pda-vm-agent.service"]
    assert yaml.safe_load(files["/etc/pda/netcheck.json"]) == {"host": "10.231.9.9", "proxy_port": 7481, "door_port": 7483}
    assert any("http_proxy=http://10.231.9.9:7481" in cmd for cmd in data["late-commands"])


def test_no_secret_and_no_way_in_but_the_agents_port(made_up):
    _, c = made_up
    text = seed.user_data(c, KEY)
    data = yaml.safe_load(text)["autoinstall"]
    values = "\n".join(line for line in folded(text).splitlines() if not line.lstrip().startswith("#"))
    for word in ("passwd:", "password", "ssh_authorized_keys", "ssh-ed25519", "ssh-rsa", "BEGIN", "token", "secret"):
        assert word not in values.replace("lock_passwd", "").lower(), word
    assert "identity" not in data
    (account,) = data["user-data"]["users"]
    assert account["lock_passwd"] is True and account["shell"] == "/usr/sbin/nologin" and "sudo" not in account
    meta = seed.meta_data(c, text)
    assert meta.startswith("instance-id: made-up-agent-vm-") and "local-hostname: made-up-agent" in meta


def test_a_new_seed_is_a_new_instance(made_up):
    _, c = made_up
    assert seed.meta_data(c, "one") != seed.meta_data(c, "two")


def test_nothing_unfilled_and_nothing_unplain(made_up):
    _, c = made_up
    with pytest.raises(ValueError, match="UNKNOWN"):
        seed.user_data(c, KEY, "a: {{UNKNOWN}}\n")
    bad = c.__class__(**{**c.__dict__, "hostname": "x\n  evil: 1"})
    with pytest.raises(ValueError, match="HOSTNAME"):
        seed.user_data(bad, KEY)
    assert not re.search(r"\{\{", seed.user_data(c, KEY))


def test_write_puts_both_files_and_a_new_key_each_time(made_up, tmp_path):
    _, c = made_up
    written = seed.write(c, tmp_path / "seed", tmp_path / "vm" / "agent.key")
    assert [p.name for p in written] == ["user-data", "meta-data"]
    assert b"\r" not in written[0].read_bytes()
    key = (tmp_path / "vm" / "agent.key").read_text(encoding="ascii").strip()
    assert re.fullmatch(r"[0-9a-f]{64}", key) and key in written[0].read_text(encoding="utf-8")
    seed.write(c, tmp_path / "seed", tmp_path / "vm" / "agent.key")
    assert (tmp_path / "vm" / "agent.key").read_text(encoding="ascii").strip() != key    # a rebuild rotates it


def test_the_key_goes_to_the_agents_user_alone_and_nowhere_else(made_up):
    """(the review, M5) The one secret: in /etc/pda/agent.key (the agent's user, 0400), named on the
    agent's command line by its path, never by its value; a key not of its shape stops the render."""
    _, c = made_up
    text = seed.user_data(c, KEY)
    assert text.count(KEY) == 1 and "{{AGENT_KEY}}" in seed.TEMPLATE.read_text(encoding="utf-8")
    user = yaml.safe_load(text)["autoinstall"]["user-data"]
    (entry,) = [f for f in user["write_files"] if f["path"] == "/etc/pda/agent.key"]
    assert entry["content"].strip() == KEY and entry["permissions"] == "0400"
    assert entry["owner"] == "pda-agent:pda-agent" and entry["defer"] is True
    service = next(f for f in user["write_files"] if f["path"].endswith("pda-vm-agent.service"))["content"]
    assert "--key-file /etc/pda/agent.key" in service and KEY not in service
    assert any("chmod 0600" in " ".join(map(str, cmd)) for cmd in user["runcmd"])
    for bad in ("", "short", KEY.upper(), KEY + "\n  evil: 1"):
        with pytest.raises(ValueError, match="AGENT_KEY"):
            seed.user_data(c, bad)
