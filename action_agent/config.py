"""The action agent's VM as the settings make it (DR-50), and the wall's rules as data (DR-51).

Everything the PowerShell scripts do is decided here and handed to them as JSON
(`python -m action_agent vm-config`): the names, the addresses, the ports, the size, the folder, and
the rules they put on the VM's switch port (Hyper-V's port ACLs) and on this machine's adapter for the
switch (Windows Firewall). The scripts add no rule of their own, so a test reads exactly what the
wall will be.

The wall, in three layers, each enough alone to keep the VM from anything but its proxy:

1. **No route**: the switch is Hyper-V's *internal* kind with no NAT: a packet the VM sends reaches
   this machine's adapter on the switch and nothing else (Windows does not forward between adapters).
2. **The port ACLs**, held by Hyper-V on the VM's own switch port, outside the VM's reach (root in
   the VM cannot change them): out, TCP to this machine's address at the proxy's port alone; in, TCP
   from this machine's address to the agent's port alone (the host-side door's way in); every other
   IPv4 and IPv6 packet, either way, dropped.
3. **This machine's firewall** on its adapter for the switch: in, TCP from the VM's address to this
   machine's address at the proxy's port alone (bound to the port and the two addresses, not to a
   program: whatever holds that port on that address is what the VM reaches); every other inbound
   packet there blocked (block rules win over any allow rule another program has): every other TCP
   port, UDP, ICMP, every other IPv4 protocol number, anything from any other address, and IPv6.

Two setups on one machine are kept apart by their settings: the firewall rules' group, the VM's and
the switch's marker, and the default folder are all named after `vm_name` (the review, M4, L5).
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields

from pda import settings as settings_module

ACL_ALLOW_WEIGHT = 200          # Hyper-V: the higher weight wins
ACL_DENY_WEIGHT = 10
PREFIX = "pda-action-agent"     # the firewall group, the marker and the default folder start with this
# Ubuntu's CD image signing key (2012), which signs the releases' SHA256SUMS: pinned by its fingerprint
# (DR-56); the build fetches the key itself from Ubuntu's keyserver and takes it only if it matches.
UBUNTU_SIGNER_FINGERPRINT = "843938DF228D22F7B3742BC0D94AA3F0EFE21092"
UBUNTU_KEY_URL = f"https://keyserver.ubuntu.com/pks/lookup?op=get&options=mr&search=0x{UBUNTU_SIGNER_FINGERPRINT}"


@dataclass(frozen=True)
class VmConfig:
    vm_name: str
    switch_name: str
    hostname: str
    subnet: str
    prefix: int
    host_address: str           # this machine on the switch: the proxy binds it
    vm_address: str
    proxy_port: int
    agent_port: int
    door_port: int
    memory_gb: int
    cpus: int
    disk_gb: int
    vm_dir: str
    release: str
    match: str
    project: str                # the compose project the page's server runs in (the controller's link)

    refuse: tuple[str, ...] = ()  # public addresses or networks the proxy refuses too (this home's own: L3)

    @property
    def release_version(self) -> str:
        """The release's version, the last part of its address (26.04): the ISO's name must carry it, so
        an older release's validly signed list is never taken for this one (the settings check the form)."""
        return self.release.rstrip("/").rsplit("/", 1)[-1]

    @property
    def adapter(self) -> str:
        """The name Windows gives this machine's adapter on an internal switch."""
        return f"vEthernet ({self.switch_name})"

    @property
    def firewall_group(self) -> str:
        """Every firewall rule the build makes for this setup is in this group (one per vm_name)."""
        return f"{PREFIX} {self.vm_name}"

    @property
    def marker(self) -> str:
        """The Notes the build writes on its VM and its switch: the scripts adopt, change or remove
        nothing that does not carry it (the review, L5)."""
        return f"{PREFIX} (made by the Ark's build.ps1 for the settings' vm_name {self.vm_name}); do not edit"


def program_data() -> str:
    """<ProgramData> as Windows names it (the known folder, never the environment's %ProgramData%, which
    any program of the user could set: J3's third review, M2), as register.ps1 does
    (`[Environment]::GetFolderPath('CommonApplicationData')`); C:\\ProgramData off Windows."""
    if sys.platform == "win32":
        import ctypes

        found = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x23, None, 0, found) == 0 and found.value:  # CSIDL_COMMON_APPDATA
            return found.value
    return "C:\\ProgramData"


def default_vm_dir(vm_name: str) -> str:
    return os.path.join(program_data(), PREFIX, vm_name)


# The VM's actions as SYSTEM tasks (Part J3, DR-64): register.ps1 (once, as administrator) copies vm.ps1
# and common.ps1 into TASK_FOLDER, <ProgramData>\pda-action-agent\<vm_name>\task on the system drive
# whatever drive the VM's folder is on (J3's third review, M2; SYSTEM and the Administrators write it,
# the daily account reads it), and registers one task per action in Task Scheduler's TASK_PATH, each
# running that copy as SYSTEM with fixed arguments; the daily account may run them, not change them.
TASK_PATH = "\\" + PREFIX + "\\"
TASK_FOLDER = "task"
TASK_ACTIONS = ("state", "start", "stop", "rebuild")
TASK_MINUTES = {"state": 10, "start": 15, "stop": 15, "rebuild": 120}     # each task's own time limit
# The seed a rebuild attaches, rendered by the user's side into a folder of the user's (the VM's folder is
# read-only to the user), checked by the task before it copies anything (DR-64).
SEED_ISO_MIN = 19 * 2048        # the system area, the volume descriptors, a root folder: no smaller ISO is one
SEED_ISO_MAX = 8 * 1024 * 1024  # user-data with its scripts inlined is tens of KB
SEED_MANIFEST_MAX = 4096
SEED_FORMAT = "personal-data-ark/vm-seed/1"


def default_seed_staging(vm_name: str) -> str:
    """Where the user's side renders a rebuild's seed: the user's own local application data, never the
    VM's folder (which the user may only read since Part J2)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, PREFIX, vm_name, "seed-staging")


def task_names(c: "VmConfig") -> dict[str, str]:
    """Each action's task name, inside TASK_PATH."""
    return {action: f"{c.vm_name}-{action}" for action in TASK_ACTIONS}


def task_dir(c: "VmConfig") -> str:
    """The admin-only folder holding the tasks' copy of the scripts, their settings and their results: on
    the system drive, never in the VM's folder (which may be on another fixed disk: J3's third review, M2)."""
    return os.path.join(program_data(), PREFIX, c.vm_name, TASK_FOLDER)


def load(settings=None) -> VmConfig:
    s = settings or settings_module.load()
    a = s.get("action_agent")
    net, host, vm = settings_module.vm_subnet(a["subnet"])
    return VmConfig(
        vm_name=a["vm_name"], switch_name=a["switch_name"], hostname=a["hostname"], subnet=str(net),
        prefix=net.prefixlen, host_address=str(host), vm_address=str(vm), proxy_port=a["proxy_port"],
        agent_port=a["agent_port"], door_port=a["door_port"], memory_gb=a["memory_gb"], cpus=a["cpus"],
        disk_gb=a["disk_gb"], vm_dir=a["vm_dir"] or default_vm_dir(a["vm_name"]), release=a["image"]["release"].rstrip("/"),
        match=a["image"]["match"], project=s.get("compose.project"), refuse=tuple(a["refuse_addresses"]))


def port_acls(c: VmConfig) -> list[dict]:
    """Hyper-V's extended port ACLs on the VM's adapter (Add-VMNetworkAdapterExtendedAcl), in order.
    Stateful allows let the answers back; the denies catch every other IP packet (ARP is not IP, so
    the VM can still find this machine's address on the switch)."""
    host = f"{c.host_address}/32"
    rules = [
        {"direction": "Outbound", "action": "Allow", "weight": ACL_ALLOW_WEIGHT, "protocol": "TCP",
         "remote": host, "remote_port": c.proxy_port, "stateful": True, "why": "the VM to its proxy"},
        {"direction": "Inbound", "action": "Allow", "weight": ACL_ALLOW_WEIGHT, "protocol": "TCP",
         "remote": host, "local_port": c.agent_port, "stateful": True, "why": "the host-side door to the agent"},
    ]
    # Hyper-V takes one rule per direction and weight ("Cannot create a file when that file already
    # exists", 0x800700B7, on the first real build): each catch-all has a weight of its own, below the
    # allows'.
    for weight, remote in ((ACL_DENY_WEIGHT, "0.0.0.0/0"), (ACL_DENY_WEIGHT - 1, "::/0")):
        for direction in ("Outbound", "Inbound"):
            rules.append({"direction": direction, "action": "Deny", "weight": weight, "remote": remote,
                          "why": "anything else"})
    return rules


# IPv4 protocol numbers with a rule of their own (ICMP, TCP, UDP); every other one (1 to 255: 0 is
# reserved in IPv4) is blocked by number.
OTHER_PROTOCOLS = tuple(n for n in range(1, 256) if n not in (1, 6, 17))


def firewall_rules(c: VmConfig) -> list[dict]:
    """Inbound Windows Firewall rules on this machine's adapter for the switch (New-NetFirewallRule),
    all in the setup's group. A block rule wins over any allow, so the proxy's port is left out of
    the TCP block by its ranges rather than allowed over it, and the other protocols are blocked by
    number (a rule takes one protocol: the build makes one rule for each of `protocols`). The allow
    names no program: it holds for the proxy's port and the two addresses alone (the review, L6)."""
    below, above = f"1-{c.proxy_port - 1}", f"{c.proxy_port + 1}-65535"
    name = c.firewall_group
    return [
        {"name": f"{name} proxy", "action": "Allow", "protocol": "TCP", "local_port": str(c.proxy_port),
         "remote": f"{c.vm_address}/32", "local": f"{c.host_address}/32"},
        {"name": f"{name} tcp blocked", "action": "Block", "protocol": "TCP", "local_port": f"{below},{above}",
         "remote": "Any", "local": "Any"},
        {"name": f"{name} anything from others blocked", "action": "Block", "protocol": "Any",
         "local_port": "Any", "remote": f"{_others(c)}", "local": "Any"},
        {"name": f"{name} udp blocked", "action": "Block", "protocol": "UDP", "local_port": "Any",
         "remote": "Any", "local": "Any"},
        {"name": f"{name} icmp blocked", "action": "Block", "protocol": "ICMPv4", "local_port": "Any",
         "remote": "Any", "local": "Any"},
        {"name": f"{name} protocol blocked", "action": "Block", "protocol": "Numbers", "local_port": "Any",
         "remote": "Any", "local": "Any", "protocols": list(OTHER_PROTOCOLS)},
        {"name": f"{name} ipv6 blocked", "action": "Block", "protocol": "Any", "local_port": "Any",
         "remote": ",".join(IPV6_SOURCES), "local": "Any"},
    ]


# Hyper-V integration services turned off on the VM (the review, L1): the host's file copy into the
# guest, and the key-value exchange between them. Heartbeat, shutdown, time and backup stay.
INTEGRATION_OFF = ({"name": "Guest Service Interface", "id": "6C09BB55-D683-4DA0-8931-C9BF705F6480"},
                   {"name": "Key-Value Pair Exchange", "id": "2A34B1C2-FD73-4043-8A5B-DD2159BC743F"})


def agent_key_file(c: VmConfig) -> str:
    """The door-to-agent key (M5): made with each seed, kept in the VM's folder (its ACL: SYSTEM,
    Administrators and the user who built it), read by the door; never in the repository."""
    return os.path.join(c.vm_dir, "agent.key")


# Every address a packet can come from, as New-NetFirewallRule takes them. Windows refuses a range or
# subnet that starts at 0.0.0.0 ("one or more of the address prefixes is invalid", seen on the first
# real build) and is unsure ground with ::/0, so the IPv4 sources are the unicast space (1.0.0.0 to  # privacy-check: allow (an address-space boundary, no one's address)
# 223.255.255.255: 0/8 is "this network", 224/3 multicast and reserved, never a source) and the IPv6  # privacy-check: allow (an address-space boundary, no one's address)
# sources the four real blocks (global, unique local, link local, multicast).
UNICAST4 = ("1.0.0.0", "223.255.255.255")  # privacy-check: allow (an address-space boundary, no one's address)
IPV6_SOURCES = ("2000::/3", "fc00::/7", "fe80::/10", "ff00::/8")  # privacy-check: allow (an address-space boundary, no one's address)


def _others(c: VmConfig) -> str:
    """Every IPv4 source address but the VM's, as ranges Windows Firewall takes."""
    import ipaddress

    first, last = (int(ipaddress.IPv4Address(a)) for a in UNICAST4)
    vm = int(ipaddress.IPv4Address(c.vm_address))
    parts = []
    if vm > first:
        parts.append(f"{UNICAST4[0]}-{ipaddress.IPv4Address(vm - 1)}")
    if vm < last:
        parts.append(f"{ipaddress.IPv4Address(vm + 1)}-{UNICAST4[1]}")
    return ",".join(parts)


def firewall_address_ok(entry: str) -> bool:
    """Whether one RemoteAddress/LocalAddress entry is of a form New-NetFirewallRule takes: `Any`, an
    address, a subnet with a prefix above 0, or a range low-high of one family, low below high; never
    the unspecified address (0.0.0.0, ::) or the all-ones broadcast at either end."""
    import ipaddress

    entry = entry.strip()
    if entry == "Any":
        return True
    bad = {ipaddress.ip_address("0.0.0.0"), ipaddress.ip_address("255.255.255.255"), ipaddress.ip_address("::")}  # nosec B104  # a list of addresses refused, not a bind
    try:
        if "-" in entry:
            low, high = (ipaddress.ip_address(p.strip()) for p in entry.split("-", 1))
            return low.version == high.version and low < high and low not in bad and high not in bad
        if "/" in entry:
            net = ipaddress.ip_network(entry, strict=True)
            return net.prefixlen > 0 and net.network_address not in bad
        return ipaddress.ip_address(entry) not in bad
    except ValueError:
        return False


def from_prepared(text: str) -> VmConfig:
    """The settings from the text the daily account prepared (`register-prepare`'s config, `as_json`'s very
    words), which build.ps1 and a rebuild by hand checked value by value, showed, and wrote into the VM's
    folder (J3's third review, H1): the elevated run's Python reads that, never the checkout's
    settings.yaml. Refused unless `as_json` of what it makes gives the same text (the staging folder
    aside: it is the daily account's, and this runs as an administrator)."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("the prepared settings are not an object")
    values = {f.name: data.get(f.name) for f in fields(VmConfig)}
    values["refuse"] = tuple(values["refuse"] or ())
    c = VmConfig(**values)
    made = json.loads(as_json(c))
    made.pop("seed_staging")
    given = dict(data)
    given.pop("seed_staging", None)
    if made != given:
        raise ValueError("the prepared settings are not what these settings give (vm-config)")
    return c


def as_json(c: VmConfig) -> str:
    """What the PowerShell scripts read: the settings, the derived names and both rule lists."""
    data = asdict(c)
    data.update(adapter=c.adapter, release_version=c.release_version, port_acls=port_acls(c), firewall=firewall_rules(c), firewall_group=c.firewall_group,
                marker=c.marker, disk=os.path.join(c.vm_dir, "disk.vhdx"), seed_iso=os.path.join(c.vm_dir, "seed.iso"),
                stage=os.path.join(c.vm_dir, "seed"), vm_files=os.path.join(c.vm_dir, c.vm_name), boot_iso=os.path.join(c.vm_dir, "ubuntu-autoinstall.iso"),
                boot_iso_hash=os.path.join(c.vm_dir, "ubuntu-autoinstall.iso.sha256"),
                agent_key=agent_key_file(c), integration_off=list(INTEGRATION_OFF), signer_fingerprint=UBUNTU_SIGNER_FINGERPRINT,
                signer_key_url=UBUNTU_KEY_URL, task_dir=task_dir(c), task_path=TASK_PATH, tasks=task_names(c),
                task_minutes=TASK_MINUTES, seed_staging=default_seed_staging(c.vm_name),
                seed_limits={"iso_min": SEED_ISO_MIN, "iso_max": SEED_ISO_MAX, "manifest_max": SEED_MANIFEST_MAX,
                             "format": SEED_FORMAT})
    return json.dumps(data, indent=2)
