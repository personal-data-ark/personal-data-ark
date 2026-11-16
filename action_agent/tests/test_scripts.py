"""The VM's PowerShell scripts (DR-50, DR-55), without Hyper-V and without an administrator: their
parameters; every command that changes or reads Hyper-V, the network, the firewall or the disk sits
inside Invoke-Change or Read-State (so a dry run runs none); a dry run, under guards that stop the
run if any such command were called, prints each change with the settings applied; the subnet
helpers. On a machine without Windows PowerShell only the plain-text checks run."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from action_agent import config

HERE = Path(__file__).resolve().parent
VM = HERE.parent / "vm"
SCRIPTS = [VM / "common.ps1", VM / "build.ps1", VM / "vm.ps1"]
GUARD = HERE / "guard.ps1"
POWERSHELL = shutil.which("powershell.exe") if sys.platform == "win32" else None
needs_powershell = pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
# Commands that change or read Hyper-V, the network, the firewall, the disk or the web.
TOUCHES = re.compile(r"(-VM|VMSwitch|VMNetwork|VMDvd|VMHardDisk|VMFirmware|VMMemory|VMProcessor|-Net[A-Z]|Acl$|"
                     r"^Invoke-WebRequest$|^(New|Remove|Move|Set|Copy)-Item$|^Add-LocalGroupMember$|^Get-FileHash$|^(Set|Get)-Content$)")


def powershell(*args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(GUARD),
                           *args], capture_output=True, text=True, timeout=timeout, env=os.environ.copy())


def test_the_scripts_are_plain_ascii_with_lf_endings():
    for path in [*SCRIPTS, GUARD, VM / "user-data.tmpl", VM / "netcheck.py", VM / "vm_agent.py"]:
        data = path.read_bytes()
        assert data.isascii(), path.name                  # Windows PowerShell reads a file without a BOM as ANSI
        assert b"\r" not in data, path.name


def test_no_script_names_a_machine_or_a_folder_of_its_own():
    for path in SCRIPTS:
        text = path.read_text(encoding="ascii")
        assert not re.search(r"[A-Za-z]:\\(?!ProgramData)[A-Za-z]", text.replace("action_agent\\vm", "")), path.name
        assert not re.search(r"\b10\.\d+\.\d+\.\d+\b|\b192\.168\.", text), path.name    # addresses come from the settings


@needs_powershell
def test_the_parameters():
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    assert found.returncode == 0, found.stdout + found.stderr
    params = {tuple(line.split(":")[1:]) for line in found.stdout.splitlines() if line.startswith("PARAM:")}
    assert params == {("build.ps1", "DryRun", "SwitchParameter", ""), ("build.ps1", "Remove", "SwitchParameter", ""),
                      ("build.ps1", "Python", "String", ""), ("vm.ps1", "Action", "String", "State,Start,Stop,Rebuild"),
                      ("vm.ps1", "DryRun", "SwitchParameter", ""), ("vm.ps1", "Python", "String", "")}


@needs_powershell
def test_every_change_and_every_read_of_the_machine_is_wrapped():
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    calls = [line.split(":")[1:] for line in found.stdout.splitlines() if line.startswith("CALL:")]
    touching = [(f, n, w, g) for f, n, w, g in calls if TOUCHES.search(n)]
    assert {n for _, n, _, _ in touching} >= {"New-VM", "New-VMSwitch", "Add-VMNetworkAdapterExtendedAcl", "Start-VM",
                                              "New-NetFirewallRule", "New-NetIPAddress", "Invoke-WebRequest", "Remove-VM",
                                              "Disable-VMIntegrationService", "Set-Acl", "Get-FileHash", "Set-Content"}
    loose = [(f, n) for f, n, w, g in touching if w == "none" and g != "True"]
    assert loose == []


def dry_run(target: str, *args: str) -> subprocess.CompletedProcess:
    return powershell("-Mode", "run", "-Scripts", "|".join(map(str, SCRIPTS)), "-Target", str(VM / target),
                      "-TargetArgs", "|".join(["-DryRun", "$true", "-Python", sys.executable, *args]), timeout=180)


@needs_powershell
def test_the_build_s_dry_run_prints_each_change_and_runs_none(made_up):
    _, c = made_up
    done = dry_run("build.ps1")
    out = done.stdout
    assert done.returncode == 0, out + done.stderr
    assert "GUARD:" not in out and "GUARDED:" in out and "New-VM" in out.split("GUARDED:")[1].splitlines()[0]
    for line in ("New-VMSwitch -Name $C.switch_name -SwitchType Internal", "New-NetFirewallRule @a",
                 "New-NetIPAddress -InterfaceAlias $C.adapter", "Disable-NetAdapterBinding", "New-VM -Name $C.vm_name",
                 "Add-VMNetworkAdapterExtendedAcl @a", "Start-VM -Name $C.vm_name", "Invoke-WebRequest",
                 "New-VMSwitch -Name $C.switch_name -SwitchType Internal -Notes $C.marker", "-Notes $C.marker",
                 "Disable-VMIntegrationService", "$acl.SetAccessRuleProtection($true, $false)",
                 "Set-Content -LiteralPath $C.boot_iso_hash", "seed $C.stage --key $C.agent_key"):
        assert line in out, line
    for value in ("made-up-agent-vm", "made-up-agent-switch", "10.231.9.9", "10.231.9.10", "5 GB", "3 vCPU", "40 GB",
                  "vEthernet (made-up-agent-switch)", "D:\\made-up\\vms\\agent", "the 6 port ACLs", "the 7 inbound firewall rules",
                  "group pda-action-agent made-up-agent-vm", "no program named", "IPv4 protocols 252 by number",
                  "Guest Service Interface and Key-Value Pair Exchange", "inheriting nothing"):
        assert value in out, value
    assert "-Program" not in out
    assert not Path(c.vm_dir).exists()


@needs_powershell
@pytest.mark.parametrize("action,expect", [("Rebuild", ["Remove-VM -Name $C.vm_name -Force", "New-VM -Name $C.vm_name",
                                                         "Add-VMNetworkAdapterExtendedAcl @a", "Start-VM"]),
                                            ("Start", ["turn made-up-agent-vm off if it runs, then put the 6 port ACLs",
                                                       "Start-VM -Name $C.vm_name"]),
                                            ("Stop", ["Stop-VM -Name $C.vm_name -Force"]),
                                            ("State", [])])
def test_the_vm_scripts_dry_run(made_up, action, expect):
    done = dry_run("vm.ps1", "-Action", action)
    out = done.stdout
    assert done.returncode == 0, out + done.stderr
    assert "GUARD:" not in out
    for line in expect:
        assert line in out, line
    assert out.strip().splitlines()[-1] == '{"state":"Missing"}'      # a dry run reads nothing


@needs_powershell
def test_the_build_removes_in_a_dry_run_too(made_up):
    done = dry_run("build.ps1", "-Remove", "$true")
    assert done.returncode == 0 and "GUARD:" not in done.stdout
    assert "Remove-VMSwitch -Name $C.switch_name -Force" in done.stdout and "New-VM" not in done.stdout.split("GUARDED:")[1].split("\n", 1)[1]


@needs_powershell
def test_the_subnet_helpers():
    script = (f". '{VM / 'common.ps1'}'; "
              "(Test-InSubnet '10.231.9.10' '10.231.9.8/29'), (Test-InSubnet '10.231.9.16' '10.231.9.8/29'), "
              "(Test-InSubnet 'fe80::1' '10.231.9.8/29'), (Test-Overlap '10.231.0.0/16' '10.231.9.8/29'), "
              "(Test-Overlap '10.231.9.16/29' '10.231.9.8/29'), (Test-Overlap 'fe80::/64' '10.231.9.8/29')")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                          timeout=60)
    assert done.stdout.split() == ["True", "False", "False", "True", "False", "False"], done.stderr


def test_the_dry_runs_settings_are_the_made_up_ones(made_up):
    _, c = made_up
    assert c.vm_name == "made-up-agent-vm" and config.load().vm_name == "made-up-agent-vm"


# --- the review: static checks of what the dry run cannot show (L5, L7, L4, L1) ----------------------


def _blocks(text: str, start: str) -> list[str]:
    """Each Invoke-Change (or function) block of a script beginning with `start`, to its closing brace."""
    out = []
    for piece in text.split(start)[1:]:
        depth, seen, end = 0, False, len(piece)
        for i, ch in enumerate(piece):
            if ch == "{":
                depth, seen = depth + 1, True
            elif ch == "}":
                depth -= 1
                if seen and depth == 0:
                    end = i
                    break
        out.append(piece[:end])
    return out


def test_nothing_removes_a_vm_or_a_switch_without_its_marker():
    """(L5) Every block that removes a VM or a switch reads its Notes first; each script refuses a VM
    of the settings' name that lacks the marker before it does anything else to it."""
    for path in (VM / "build.ps1", VM / "vm.ps1"):
        text = path.read_text(encoding="ascii")
        removing = [b for b in _blocks(text, "Invoke-Change ") if "Remove-VM " in b or "Remove-VMSwitch " in b]
        assert removing, path.name
        for block in removing:
            assert "Test-ArkOwned" in block, (path.name, block[:80])
    build = (VM / "build.ps1").read_text(encoding="ascii")
    assert "-not (Test-ArkOwned $switch $C)" in build and "-not (Test-ArkOwned $vm $C)" in build
    assert build.index("Test-ArkOwned $vm $C") < build.index("Set-ArkFolder $C")      # refused before any change
    vm = (VM / "vm.ps1").read_text(encoding="ascii")
    assert "$Action -ne 'State' -and $found -and -not (Test-ArkOwned $found $C)" in vm
    assert "'NotOurs'" in vm
    common = (VM / "common.ps1").read_text(encoding="ascii")
    assert '"$($Thing.Notes)".Trim() -eq $C.marker' in common
    assert "-Notes $C.marker" in common and "-Notes $C.marker" in build


def test_port_acls_are_compared_rule_by_rule_and_never_changed_on_a_running_vm():
    """(L7) Start and the build compare the rules themselves, not their count; a change turns the VM
    off before the old rules go."""
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (setter,) = _blocks(common, "function Set-ArkPortAcls")
    assert "Test-ArkPortAcls $C" in setter
    off = setter.index("Stop-VM -Name $C.vm_name -TurnOff -Force")
    assert off < setter.index("Remove-VMNetworkAdapterExtendedAcl") < setter.index("Add-VMNetworkAdapterExtendedAcl")
    (tester,) = _blocks(common, "function Test-ArkPortAcls")
    assert "Get-AclKey" in tester and "-notcontains" in tester
    vm = (VM / "vm.ps1").read_text(encoding="ascii")
    assert ".Count -ne @($C.port_acls).Count" not in vm and "Set-ArkPortAcls $C" in vm


def test_the_folder_and_the_unattended_iso_are_checked():
    """(L4) The folder inherits nothing and grants SYSTEM, the Administrators and the builder alone;
    the unattended ISO's SHA-256 is kept at the build and checked before every rebuild."""
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (folder,) = _blocks(common, "function Set-ArkFolder")
    assert "SetAccessRuleProtection($true, $false)" in folder
    assert "'S-1-5-18'" in folder and "'S-1-5-32-544'" in folder and "GetCurrent().User" in folder
    # Nothing of ProgramData's carried over: the ACL is made new; Get-Acl only reads an owner.
    assert "New-Object Security.AccessControl.DirectorySecurity" in folder
    assert folder.count("Get-Acl") == folder.count("(Get-Acl -LiteralPath $dir).GetOwner(")
    # A folder already there is refused when it is a link or another account owns it, and the
    # Administrators own the folder made (a junction or a pre-made folder of another account).
    assert "ReparsePoint" in folder and "belongs to another account" in folder and "SetOwner($admins)" in folder
    assert folder.index("ReparsePoint") < folder.index("Set-Acl")
    vm = (VM / "vm.ps1").read_text(encoding="ascii")
    rebuild = vm[vm.index("'Rebuild' {"):]
    assert rebuild.index("Test-BootIso $C") < rebuild.index("Remove-VM ") < rebuild.index("New-ArkVm $C $C.boot_iso")
    build = (VM / "build.ps1").read_text(encoding="ascii")
    assert "-not (Test-BootIso $C)" in build and "Set-Content -LiteralPath $C.boot_iso_hash" in build


def test_the_vm_has_no_file_copy_or_key_value_exchange_with_this_machine():
    """(L1) Both integration services are turned off, by id, whenever the VM is made or kept."""
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (newvm,) = _blocks(common, "function New-ArkVm")
    assert "Disable-ArkIntegration $C" in common[common.index("function New-ArkVm"):]
    assert "Disable-ArkIntegration $C" in (VM / "build.ps1").read_text(encoding="ascii")
    ids = {s["id"] for s in config.INTEGRATION_OFF}
    assert ids == {"6C09BB55-D683-4DA0-8931-C9BF705F6480", "2A34B1C2-FD73-4043-8A5B-DD2159BC743F"}
