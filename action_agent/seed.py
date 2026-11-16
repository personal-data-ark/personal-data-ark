"""The VM's seed (stage J, DR-50): the autoinstall user-data and meta-data the build puts on a
`cidata` disc beside the installer, rendered from action_agent/vm/user-data.tmpl and the settings.

`{{NAME}}` is a value from the settings; `{{FILE:x}}` is a file of action_agent/vm/ placed inline,
each line indented to the template's block. A value that is not of its expected shape stops the
render, so nothing a setting holds can add YAML of its own.

One secret goes in, and one alone: `{{AGENT_KEY}}`, the door-to-agent key (the review, M5), made
fresh at each render (so a rebuild rotates it), written into the VM's folder for the door and into
the VM's /etc/pda/agent.key (the agent's user alone reads it). No password, no SSH key, no token of
the Ark's. The template and the repository never hold a key; nothing prints one.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from pathlib import Path

from action_agent.config import VmConfig

HERE = Path(__file__).resolve().parent / "vm"
TEMPLATE = HERE / "user-data.tmpl"
INLINE = ("netcheck.py", "vm_agent.py")
FILE_INDENT = " " * 10
_SAFE = re.compile(r"^[A-Za-z0-9.-]{1,64}$")
_KEY = re.compile(r"^[0-9a-f]{64}$")


def new_key() -> str:
    return secrets.token_hex(32)


def values(c: VmConfig, key: str) -> dict[str, str]:
    if not _KEY.fullmatch(key or ""):
        raise ValueError("seed: AGENT_KEY is not a key of its shape")
    found = {"AGENT_KEY": key, "VM_ADDRESS": c.vm_address, "HOST_ADDRESS": c.host_address, "PREFIX": str(c.prefix),
             "PROXY_PORT": str(c.proxy_port), "AGENT_PORT": str(c.agent_port), "DOOR_PORT": str(c.door_port),
             "HOSTNAME": c.hostname}
    for name, value in found.items():
        if not _SAFE.fullmatch(value):
            raise ValueError(f"seed: {name} is not a plain value")
    return found


def _inline(name: str) -> str:
    text = (HERE / name).read_text(encoding="utf-8")
    if "\t" in text or "\r" in text:
        raise ValueError(f"seed: {name} must hold no tab or carriage return")
    return "\n".join((FILE_INDENT + line) if line else "" for line in text.rstrip("\n").split("\n"))


def user_data(c: VmConfig, key: str, template: str | None = None) -> str:
    text = template if template is not None else TEMPLATE.read_text(encoding="utf-8")
    for name in INLINE:
        text = text.replace("{{FILE:" + name + "}}", _inline(name))
    for name, value in values(c, key).items():
        text = text.replace("{{" + name + "}}", value)
    left = re.findall(r"\{\{[^}]*\}\}", text)
    if left:
        raise ValueError(f"seed: the template names what the settings do not hold: {', '.join(sorted(set(left)))}")
    return text


def meta_data(c: VmConfig, user: str) -> str:
    """A new instance id for each different seed, so cloud-init runs it whole on a rebuild."""
    digest = hashlib.sha256(user.encode()).hexdigest()[:12]
    return f"instance-id: {c.vm_name}-{digest}\nlocal-hostname: {c.hostname}\n"


def write(c: VmConfig, folder: Path, key_file: Path) -> list[Path]:
    """The seed's two files in `folder`, with a new key, also written to `key_file` (for the door)."""
    folder.mkdir(parents=True, exist_ok=True)
    key = new_key()
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_bytes(key.encode("ascii") + b"\n")
    user = user_data(c, key)
    out = [folder / "user-data", folder / "meta-data"]
    out[0].write_bytes(user.encode("utf-8"))
    out[1].write_bytes(meta_data(c, user).encode("utf-8"))
    return out
