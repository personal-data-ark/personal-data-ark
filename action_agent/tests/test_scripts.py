"""The VM's PowerShell scripts (DR-50, DR-55), without Hyper-V and without an administrator: their
parameters; every command that changes or reads Hyper-V, the network, the firewall or the disk sits
inside Invoke-Change or Read-State (so a dry run runs none); a dry run, under guards that stop the
run if any such command were called, prints each change with the settings applied; the subnet
helpers. On a machine without Windows PowerShell only the plain-text checks run."""

from __future__ import annotations

import json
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
SCRIPTS = [VM / "common.ps1", VM / "build.ps1", VM / "vm.ps1", VM / "tasks.ps1", VM / "register.ps1", VM / "seed.ps1"]
GUARD = HERE / "guard.ps1"
POWERSHELL = shutil.which("powershell.exe") if sys.platform == "win32" else None
needs_powershell = pytest.mark.skipif(POWERSHELL is None, reason="Windows PowerShell is not here")
# Every PowerShell a test starts with the scripts loaded runs under the tests' guard (J3's fourth review, L5):
# the scripts' Get-ArkProgramData then answers the test's own ProgramData (PDA_TEST_PROGRAM_DATA, which the root
# conftest.py sets for every test), never this machine's. guard.ps1 sets it itself.
GUARD_PRELUDE = "$global:ArkTestGuard = @{ ProgramData = $env:PDA_TEST_PROGRAM_DATA }; "
# Commands that change or read Hyper-V, the network, the firewall, the disk or the web.
TOUCHES = re.compile(r"(-VM|VMSwitch|VMNetwork|VMDvd|VMHardDisk|VMFirmware|VMMemory|VMProcessor|-Net[A-Z]|Acl$|ScheduledTask$|"
                     r"^Invoke-WebRequest$|^(New|Remove|Move|Set|Copy)-Item$|LocalGroupMember$|^Get-FileHash$|^(Set|Get)-Content$)")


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
                      ("build.ps1", "Python", "String", ""), ("build.ps1", "Yes", "SwitchParameter", ""),
                      ("build.ps1", "User", "String", ""), ("build.ps1", "Prepared", "String", ""),
                      ("vm.ps1", "Action", "String", "State,Start,Stop,Rebuild"),
                      ("vm.ps1", "DryRun", "SwitchParameter", ""), ("vm.ps1", "Python", "String", ""),
                      ("vm.ps1", "User", "String", ""), ("vm.ps1", "Prepared", "String", ""),
                      ("vm.ps1", "Task", "SwitchParameter", ""), ("register.ps1", "WhatIf", "SwitchParameter", ""),
                      ("register.ps1", "Remove", "SwitchParameter", ""), ("register.ps1", "All", "SwitchParameter", ""),
                      ("register.ps1", "User", "String", ""), ("register.ps1", "Prepared", "String", ""),
                      ("register.ps1", "Yes", "SwitchParameter", ""), ("register.ps1", "ShowDiff", "SwitchParameter", ""),
                      ("seed.ps1", "Folder", "String", ""), ("seed.ps1", "Iso", "String", "")}


@needs_powershell
def test_every_change_and_every_read_of_the_machine_is_wrapped():
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    calls = [line.split(":")[1:] for line in found.stdout.splitlines() if line.startswith("CALL:")]
    touching = [(f, n, w, g) for f, n, w, g in calls if TOUCHES.search(n)]
    assert {n for _, n, _, _ in touching} >= {"New-VM", "New-VMSwitch", "Add-VMNetworkAdapterExtendedAcl", "Start-VM",
                                              "New-NetFirewallRule", "New-NetIPAddress", "Invoke-WebRequest", "Remove-VM",
                                              "Disable-VMIntegrationService", "Set-Acl", "Get-FileHash", "Set-Content",
                                              "Register-ScheduledTask", "Unregister-ScheduledTask", "Get-ScheduledTask"}
    loose = [(f, n) for f, n, w, g in touching if w == "none" and g != "True"]
    assert loose == []


def dry_run(target: str, *args: str) -> subprocess.CompletedProcess:
    return powershell("-Mode", "run", "-Scripts", "|".join(map(str, SCRIPTS)), "-Target", str(VM / target),
                      "-TargetArgs", "|".join(["-DryRun", "$true", "-Python", sys.executable, *args]), timeout=180)


def build_dry_run(c, tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    """build.ps1's dry run on a registration prepared from the made-up settings (J3's third review: the build
    takes its settings and its reader from the prepared file, as register.ps1 does)."""
    from action_agent import tasks

    prepared = tmp_path / "registration.json"
    tasks.prepare_registration(c, prepared, which=lambda name: None)
    return dry_run("build.ps1", "-Prepared", str(prepared), *args)


@needs_powershell
def test_the_build_s_dry_run_prints_each_change_and_runs_none(made_up, tmp_path):
    _, c = made_up
    done = build_dry_run(c, tmp_path)
    out = done.stdout
    assert done.returncode == 0, out + done.stderr
    assert "GUARD:" not in out and "GUARDED:" in out and "New-VM" in out.split("GUARDED:")[1].splitlines()[0]
    for line in ("New-VMSwitch -Name $C.switch_name -SwitchType Internal", "New-NetFirewallRule @a",
                 "New-NetIPAddress -InterfaceAlias $C.adapter", "Disable-NetAdapterBinding", "New-VM -Name $C.vm_name",
                 "Add-VMNetworkAdapterExtendedAcl @a", "Start-VM -Name $C.vm_name", "Invoke-WebRequest",
                 "New-VMSwitch -Name $C.switch_name -SwitchType Internal -Notes $C.marker", "-Notes $C.marker",
                 "Disable-VMIntegrationService", "$acl = New-ArkFolderAcl", "Set-Acl -LiteralPath $dir -AclObject $acl",
                 "Set-Content -LiteralPath $C.boot_iso_hash", "seed $C.stage --key $C.agent_key",
                 "& $Python -I -c $script:ArkPythonBoot $script:Repo check-sums", "--config $settings",
                 "& $Python -I -c $script:ArkPythonBoot $script:Repo boot-iso", "-I -c \"import runpy, sys; sys.path.append(sys.argv.pop(1)); ",
                 "write the checked settings into D:\\made-up\\vms\\agent\\build-settings.json", "dry run: nothing asked"):
        assert line in out, line
    # The third review, M3: the VM's folder (agent.key among it) is for the prepared daily account to read.
    from action_agent import tasks

    name, sid = tasks.current_account()
    assert f"read by the account {name} ({sid})" in out and f"the account {name} ({sid}) only reads it (agent.key among it)" in out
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
def test_the_build_removes_in_a_dry_run_too(made_up, tmp_path):
    _, c = made_up
    done = build_dry_run(c, tmp_path, "-Remove", "$true")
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
    """(L4; Part J2's second review, A) The folder inherits nothing: SYSTEM and the Administrators may
    change it, the builder only read it; the unattended ISO's SHA-256 is kept at the build and
    checked before every rebuild, which runs elevated."""
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (folder,) = _blocks(common, "function Set-ArkFolder")
    (rules,) = _blocks(common, "function New-ArkFolderAcl")
    assert "SetAccessRuleProtection($true, $false)" in rules
    assert "'S-1-5-18'" in rules and "'S-1-5-32-544'" in rules and "GetCurrent().User" in rules
    # Three rules alone: SYSTEM and the Administrators in full, the builder reading.
    assert rules.count("AddAccessRule(") == 2 and rules.count("'FullControl'") == 1
    assert "FileSystemAccessRule($me, 'ReadAndExecute', $inherit, 'None', 'Allow')" in rules
    assert re.findall(r"FileSystemAccessRule\(\$me, '(\w+)'", rules) == ["ReadAndExecute"]
    # Nothing of ProgramData's carried over: the ACL is made new.
    assert "New-Object Security.AccessControl.DirectorySecurity" in rules and "Get-Acl" not in folder
    # A folder already there is refused when it is a link or another account owns it (-Before), and
    # once locked it must pass in full (no account but SYSTEM and the Administrators may change it);
    # the Administrators own the folder made.
    (check,) = _blocks(common, "function Assert-ArkFolder")
    assert check.count("Get-Acl") == 1 and "Get-ArkUntrusted $acl (Get-ArkTrusted) -Vm:$Vm" in check
    assert "ReparsePoint" in check and "belongs to another account" in check and "SetOwner($admins)" in folder
    # A missing folder is made with its permissions already set (J3's fourth review, L1); one there is locked again.
    assert (folder.index("Assert-ArkFolder $dir -Before") < folder.index("$acl = New-ArkFolderAcl") < folder.index("Set-Acl")
            < folder.index("New-ArkLockedFolder $dir $acl") < folder.index("Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir)"))
    assert "New-Item" not in folder
    (trusted,) = _blocks(common, "function Get-ArkTrusted")
    assert "@('S-1-5-18', 'S-1-5-32-544')" in trusted and "if (-not (Test-Elevated))" in trusted
    # The delete helper asks every folder it passes through, and every folder inside.
    (helper,) = _blocks(common, "function Remove-ArkPath")
    assert "if ($at.PSIsContainer) { Assert-ArkFolder $step -Vm:(Test-ArkVmFolder $C $step) }" in helper
    assert "Assert-ArkFolder $it.FullName -Vm:(Test-ArkVmFolder $C $it.FullName)" in helper
    vm = (VM / "vm.ps1").read_text(encoding="ascii")
    rebuild = vm[vm.index("'Rebuild' {"):]
    assert rebuild.index("Test-Elevated") < rebuild.index("Get-ArkSwitch")
    assert rebuild.index("Test-BootIso $C") < rebuild.index("Remove-VM ") < rebuild.index("New-ArkVm $C $C.boot_iso")
    assert "Test-Elevated" not in vm[:vm.index("'Rebuild' {")]                 # state, start, stop: no administrator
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


def test_only_not_found_reads_as_missing():
    """(Part J's second review, b) Read-State turns only "not found" into nothing and stops on any
    other error; a VM or a switch is found by listing and matching its name (so missing is an empty
    list, never an error), two of one name stop the script; only the rule and ISO checks, whose
    "no" leads to the safe step, read any error as no."""
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (reader,) = _blocks(common, "function Read-State")
    assert "catch { return $null }" not in reader
    assert "Test-NotFound $_" in reader and "Stop-Here" in reader
    (found,) = _blocks(common, "function Test-NotFound")
    assert "'ObjectNotFound'" in found and "ItemNotFoundException" in found
    for name, cmd in (("Get-ArkVm", "Get-VM -ErrorAction Stop | Where-Object { $_.Name -eq $C.vm_name }"),
                      ("Get-ArkSwitch", "Get-VMSwitch -ErrorAction Stop | Where-Object { $_.Name -eq $C.switch_name }")):
        (block,) = _blocks(common, f"function {name}")
        assert cmd in block and "Count -gt 1" in block and "Stop-Here" in block
    assert common.count("Read-State -AnyError") == 2
    for path in (VM / "build.ps1", VM / "vm.ps1"):
        text = path.read_text(encoding="ascii")
        assert not re.search(r"\$(vm|sw|switch|found) = .*Get-VM(Switch)? -Name", text), path.name


def test_remove_and_a_failed_attempt_leave_nothing_behind(made_up):
    """(Part J's second review, c) The seed's stage (the agent key inside user-data) goes once the
    disc is made and on -Remove; -Remove and a rebuild clear the VM's own folder too; a disk or VM
    folder left by a failed attempt goes before New-VM, and a VM made by a failing attempt is removed
    by its object, never by name."""
    _, c = made_up
    data = json.loads(config.as_json(c))
    assert data["vm_files"] == os.path.join(data["vm_dir"], data["vm_name"])      # where New-VM -Path puts its files
    assert data["stage"] == os.path.join(data["vm_dir"], "seed")
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (seed,) = _blocks(common, "function New-SeedIso")
    assert seed.index("Save-CidataIso $C.stage $C.seed_iso") < seed.rindex("Remove-ArkPath $C $C.stage -Only $script:SeedFiles")
    (newvm,) = _blocks(common, "function New-ArkVm")
    assert newvm.index("Remove-ArkPath $C $C.disk -File") < newvm.index("Remove-ArkVmFiles $C\n") < newvm.index("$made = New-VM")
    assert "Remove-VM -VM $made" in newvm and "Remove-VM -Name" not in newvm
    assert newvm.index('$where = "$($made.ConfigurationLocation)"') < newvm.index("Remove-VM -VM $made")
    assert "Remove-ArkVmFiles $C $where" in newvm
    assert newvm.index("$made = New-VM") < newvm.index("Set-VM -VM $made -Notes $C.marker") < newvm.index("Set-VMMemory")
    build = (VM / "build.ps1").read_text(encoding="ascii")
    assert "@($C.disk, $C.seed_iso, $C.agent_key)) { Remove-ArkPath $C $f -File }" in build
    vm = (VM / "vm.ps1").read_text(encoding="ascii")
    assert "@($C.disk, $C.seed_iso)) { Remove-ArkPath $C $f -File }" in vm
    for text in (build, vm):
        assert "Remove-ArkPath $C $C.stage -Only $script:SeedFiles" in text and "Remove-ArkVmFiles $C $where" in text


def test_the_firewall_rules_are_read_back_on_the_arks_adapter_alone():
    """(Part J's second review, d; Part J2's review, 2) After the rules are made, each one's interface
    filter must be the Ark's adapter alone and their number the rule list's; otherwise the allow rule
    and any rule read back wider go, the block rules stay, the VM is turned off, and the build stops."""
    build = (VM / "build.ps1").read_text(encoding="ascii")
    (block,) = [b for b in _blocks(build, "Invoke-Change ") if "New-NetFirewallRule" in b]
    assert block.index("New-NetFirewallRule") < block.index("Get-NetFirewallInterfaceFilter")
    assert '$on.Count -ne 1 -or "$($on[0])" -ne $C.adapter' in block and "$made.Count -ne $want" in block
    # (Part J2's second review, C) The group is never emptied first: the earlier rules are read, the
    # new ones made (the block rules before the allow rule), read back, and only then the earlier
    # ones go, by name; the whole of it in a try whose catch removes the allow rules and any rule
    # wider than the adapter alone, keeps the blocks, turns the marked VM off and stops.
    assert "Remove-NetFirewallRule -Group" not in block
    assert "$ordered = @(@($C.firewall | Where-Object { $_.action -ne 'Allow' }) + @($C.firewall | Where-Object { $_.action -eq 'Allow' }))" in block
    assert "foreach ($r in $ordered)" in block and "foreach ($r in $C.firewall) {\n            $a" not in block
    tried, caught = block.split("} catch {\n        $failed", 1)
    assert tried.index("$earlier = @(Get-NetFirewallRule -Group") < tried.index("try {\n        foreach ($r in $ordered)")
    assert (tried.index("New-NetFirewallRule @a") < tried.index("Get-NetFirewallInterfaceFilter")
            < tried.index("throw \"they did not read back") < tried.index("foreach ($name in $earlier) { if ($new -notcontains $name) { Remove-NetFirewallRule -Name $name"))
    assert "\"$($rule.Action)\" -eq 'Allow' -or $on.Count -ne 1 -or \"$($on[0])\" -ne $C.adapter" in caught
    assert "Remove-NetFirewallRule -Group" not in caught and "Block" not in caught    # the block rules are kept
    assert caught.index("Remove-NetFirewallRule -Name $rule.Name") < caught.index("Stop-VM -VM $there -TurnOff") < caught.index("throw")
    assert "(Test-ArkOwned $there $C)" in caught


# --- Part J2's review, 1: every delete through one guarded helper -----------------------------------

_DELETERS = {"Remove-Item", "ri", "rm", "rmdir", "rd", "del", "erase"}


@needs_powershell
def test_every_delete_goes_through_the_guarded_helper():
    """No script calls Remove-Item (or an alias of it) at all, so no recursive delete is left that
    could carry through a link; the helper deletes one item at a time, a folder only when empty
    ([IO.Directory]::Delete(..., $false)); and every call of it sits inside Invoke-Change or a
    dry-run guard."""
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    calls = [line.split(":")[1:] for line in found.stdout.splitlines() if line.startswith("CALL:")]
    assert calls and not [c for c in calls if c[1] in _DELETERS]
    helpers = [(f, n, w, g) for f, n, w, g in calls if n in ("Remove-ArkPath", "Remove-ArkVmFiles")]
    assert {f for f, *_ in helpers} == {"common.ps1", "build.ps1", "vm.ps1", "tasks.ps1"}
    assert [h for h in helpers if h[2] == "none" and h[3] != "True"] == []
    common = (VM / "common.ps1").read_text(encoding="ascii")
    (helper,) = _blocks(common, "function Remove-ArkPath")
    assert "Assert-ArkFolder $dir" in helper and "ReparsePoint" in helper and "StartsWith(\"$root\\\"" in helper
    assert helper.index("ReparsePoint") < helper.index("[IO.Directory]::Delete(")
    for text in [p.read_text(encoding="ascii") for p in SCRIPTS]:
        assert "-Recurse" not in text
        assert re.findall(r"\[IO\.Directory\]::Delete\(([^)]*)\)", text) in ([], ["$it.FullName, $false"])
    # The VM's own files: Hyper-V's ConfigurationLocation, read before Remove-VM; else the files it makes.
    for path in (VM / "build.ps1", VM / "vm.ps1"):
        text = path.read_text(encoding="ascii")
        assert text.index('$where = "$($vm.ConfigurationLocation)"') < text.index("Remove-VM -Name $C.vm_name")
        assert "Remove-ArkVmFiles $C $where" in text and "$C.vm_files" not in text
    (files,) = _blocks(common, "function Remove-ArkVmFiles")
    assert "Remove-ArkPath $C $C.vm_files -Only $script:HyperVFiles" in files


def _helper(vm_dir: Path, body: str) -> list[str]:
    script = (GUARD_PRELUDE + f". '{VM / 'common.ps1'}'; $C = [pscustomobject]@{{ vm_dir = '{vm_dir}'; vm_files = '{vm_dir / 'agent'}' }}; "
              "function Attempt([scriptblock]$Do) { try { & $Do; 'REMOVED' } catch { 'REFUSED: ' + $_.Exception.Message } }; " + body)
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip().splitlines()


def _junction(link: Path, target: Path) -> None:
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@needs_powershell
def test_the_helper_follows_no_link_and_stays_inside_the_folder(tmp_path):
    """Run on a made-up folder in the test's own temporary folder (no VM, nothing of this machine's):
    a junction inside the tree, at the path or as the folder itself stops the delete before anything
    goes, and its target keeps every file; a path outside the folder, or a file this setup does not
    make (with -Only), is refused; a plain tree goes."""
    vm_dir = tmp_path / "vms"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("someone else's")
    vms = vm_dir / "agent" / "Virtual Machines"
    vms.mkdir(parents=True)
    vm_id = "0F5B6E2A-1C3D-4E5F-8A9B-0C1D2E3F4A5B"
    (vms / f"{vm_id}.vmcx").write_text("x")
    _junction(vms / vm_id, elsewhere)                              # a link deep inside the VM's folder
    (vm_dir / "seed").mkdir()
    _junction(vm_dir / "linked-seed", elsewhere)
    (vm_dir / "plain" / "inner").mkdir(parents=True)
    (vm_dir / "plain" / "inner" / "a.txt").write_text("a")
    (vm_dir / "disk.vhdx").write_text("d")
    out = _helper(vm_dir, "Attempt { Remove-ArkPath $C $C.vm_files }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'linked-seed') }; "
                          f"Attempt {{ Remove-ArkPath $C '{elsewhere}' }}; "
                          "Attempt { Remove-ArkPath $C $C.vm_dir }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'plain') -File }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'plain') -Only $script:SeedFiles }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'plain') }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'disk.vhdx') -File }; "
                          "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'missing') }")
    assert out[0].startswith("REFUSED:") and "is a link" in out[0]
    assert out[1].startswith("REFUSED:") and "is a link" in out[1]
    assert out[2].startswith("REFUSED:") and "is not inside" in out[2]
    assert out[3].startswith("REFUSED:") and "is not inside" in out[3]          # the folder itself: strictly inside only
    assert out[4].startswith("REFUSED:") and "is a folder" in out[4]
    assert out[5].startswith("REFUSED:") and "does not make" in out[5]
    assert out[6:] == ["REMOVED", "REMOVED", "REMOVED"]
    assert (elsewhere / "keep.txt").read_text() == "someone else's"
    assert (vms / f"{vm_id}.vmcx").exists()                                      # refused before anything went
    assert not (vm_dir / "plain").exists() and not (vm_dir / "disk.vhdx").exists()
    # The folder itself a junction: refused, whatever is asked inside it.
    linked = tmp_path / "linked-vms"
    _junction(linked, vm_dir)
    out = _helper(linked, "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'seed') }")
    assert out[0].startswith("REFUSED:") and "is a link" in out[0] and (vm_dir / "seed").exists()


@needs_powershell
def test_the_vm_files_go_whole_only_where_hyper_v_said_else_only_its_own(tmp_path):
    vm_dir = tmp_path / "vms"
    vm_id = "0F5B6E2A-1C3D-4E5F-8A9B-0C1D2E3F4A5B"

    def lay_out(extra: bool) -> None:
        vms = vm_dir / "agent" / "Virtual Machines"
        (vms / vm_id).mkdir(parents=True, exist_ok=True)
        for ext in ("vmcx", "vmgs", "VMRS"):
            (vms / f"{vm_id}.{ext}").write_text("x")
        (vm_dir / "agent" / "Snapshots").mkdir(exist_ok=True)
        if extra:
            (vm_dir / "agent" / "notes.txt").write_text("not Hyper-V's")

    lay_out(extra=True)
    out = _helper(vm_dir, "Attempt { Remove-ArkVmFiles $C }")                       # no VM: Hyper-V's own files alone
    assert out[0].startswith("REFUSED:") and "notes.txt" in out[0] and (vm_dir / "agent" / "notes.txt").exists()
    out = _helper(vm_dir, "Attempt { Remove-ArkVmFiles $C $C.vm_files }")           # where the marked VM kept them: whole
    assert out == ["REMOVED"] and not (vm_dir / "agent").exists()
    lay_out(extra=False)
    out = _helper(vm_dir, "Attempt { Remove-ArkVmFiles $C }")
    assert out == ["REMOVED"] and not (vm_dir / "agent").exists()
    lay_out(extra=True)
    out = _helper(vm_dir, f"Attempt {{ Remove-ArkVmFiles $C '{tmp_path / 'other'}' }}")   # outside vm_dir: left there
    assert "outside" in out[0] and out[-1].startswith("REFUSED:") and (vm_dir / "agent").exists()


# --- Part J2's second review, A and B: the folder's ACL, and hard links -----------------------------


@needs_powershell
def test_the_acl_rule_itself(tmp_path):
    """(A) Get-ArkUntrusted on ACLs made in memory, judged as an elevated run judges (SYSTEM and the
    Administrators trusted, not the user): the locked folder passes; any other account that owns it or
    may write, append, delete, change attributes, permissions or owner is refused; a read, a deny, an
    entry only for what the folder will hold, and OWNER RIGHTS under a trusted owner are not. Hyper-V's
    per-VM account passes on the VM's own folders alone (-Vm: J3's fourth review, L6)."""
    me = "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
    body = (
        "$elevated = @('S-1-5-18', 'S-1-5-32-544'); "
        "function Rule($sid, $rights, $type = 'Allow', $prop = 'None') { New-Object Security.AccessControl.FileSystemAccessRule("
        "(New-Object Security.Principal.SecurityIdentifier($sid)), [Security.AccessControl.FileSystemRights]$rights, "
        "[Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit', $prop, $type) }; "
        "function Judge($owner, $extra) { $a = New-ArkFolderAcl; $a.SetOwner((New-Object Security.Principal.SecurityIdentifier($owner))); "
        "foreach ($r in @($extra)) { if ($r) { $a.AddAccessRule($r) } }; '' + @(Get-ArkUntrusted $a $elevated -Vm:$global:vm).Count }; "
        "function Sddl($text) { $a = New-Object Security.AccessControl.DirectorySecurity; $a.SetSecurityDescriptorSddlForm($text); "
        "'' + @(Get-ArkUntrusted $a $elevated).Count }; "
        f"$me = {me}; $ba = 'S-1-5-32-544'; "
        "Judge $ba $null; "                                                   # 0: the lock itself
        "Judge $ba (Rule $me 'FullControl'); "                                # 1
        "Judge $ba (Rule 'S-1-1-0' 'Modify'); "                               # 1: Everyone
        "Judge $ba (Rule 'S-1-5-32-545' 'CreateDirectories'); "               # 1: Users may make a folder (a junction)
        "Judge $ba (Rule 'S-1-5-11' 'ChangePermissions'); "                   # 1
        "Judge $ba (Rule $me 'Delete'); "                                     # 1
        "Judge $ba (Rule $me 'DeleteSubdirectoriesAndFiles'); "               # 1
        "Judge $ba (Rule $me 'TakeOwnership'); "                              # 1
        "Judge $ba (Rule $me 'WriteAttributes'); "                            # 1
        "Judge $ba (Rule 'S-1-5-32-578' 'Modify'); "                          # 1: Hyper-V Administrators
        "Judge $ba (Rule 'S-1-1-0' 'ReadAndExecute'); "                       # 0: reading
        "Judge $ba (Rule $me 'Write' 'Deny'); "                               # 0: a deny
        "Judge $ba (Rule $me 'FullControl' 'Allow' 'InheritOnly'); "          # 0: for what it will hold
        "Judge $ba (Rule 'S-1-5-83-1-111-222-333-444' 'FullControl'); "       # 1: Hyper-V's account for a VM, not the VM's folder
        "$global:vm = $true; Judge $ba (Rule 'S-1-5-83-1-111-222-333-444' 'FullControl'); $global:vm = $false; "   # 0: on the VM's folder
        "Judge $ba (Rule 'S-1-3-4' 'FullControl'); "                          # 0: OWNER RIGHTS, the owner trusted
        "Judge $me $null; "                                                   # 1: the user owns it
        "Judge $me (Rule 'S-1-3-4' 'FullControl'); "                          # 2: and OWNER RIGHTS is the user
        "Sddl 'O:BAD:P(A;;GW;;;WD)'; "                                        # 1: GENERIC_WRITE, as a raw entry
        "Sddl 'O:BAD:P(A;;GA;;;BU)'; "                                        # 1: GENERIC_ALL
        "Sddl 'O:BAD:P(A;;GR;;;WD)(A;;FA;;;SY)'; "                            # 0
        "((Get-ArkTrusted) -contains $me) -eq (-not (Test-Elevated))")       # the user, only when not elevated
    out = _helper(tmp_path, body)
    assert out == ["0", "1", "1", "1", "1", "1", "1", "1", "1", "1", "0", "0", "0", "1", "0", "0", "1", "2", "1", "1", "0", "True"]


def _elevated() -> bool:
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                           "([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent())"
                           ".IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)"],
                          capture_output=True, text=True, timeout=60)
    return done.stdout.strip() == "True"


@needs_powershell
def test_a_locked_folder_cannot_be_swapped_for_a_link(tmp_path):
    """(A) The race the review proved, on a made-up folder in the test's own temporary folder: an
    ordinary process of the user tries to swap a folder inside the VM's folder for a junction to a
    folder outside it, between the delete helper's walk and its delete. Under the build's ACL
    (New-ArkFolderAcl: the user reads only) it cannot rename the folder, make a junction or make a
    file there, the helper stops, and the file outside stays. (The test's process owns the folder, as
    the build's Administrators would, so it can put its own rights back to clean up.)"""
    if _elevated():
        pytest.skip("an elevated run holds the Administrators' rights: the probe is an ordinary process")
    vm_dir, victim = tmp_path / "vms", tmp_path / "victim"
    (vm_dir / "agent" / "sub").mkdir(parents=True)
    victim.mkdir()
    (vm_dir / "agent" / "sub" / "precious.txt").write_text("planted copy")
    (victim / "precious.txt").write_text("outside the VM's folder")
    unlock = ("$a = New-Object Security.AccessControl.DirectorySecurity; $a.SetAccessRuleProtection($true, $false); "
              "$a.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule("
              "[Security.Principal.WindowsIdentity]::GetCurrent().User, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'))); "
              f"[IO.Directory]::SetAccessControl('{vm_dir}', $a)")
    body = (
        f"Set-Acl -LiteralPath '{vm_dir}' -AclObject (New-ArkFolderAcl); "
        f"$sub = '{vm_dir / 'agent' / 'sub'}'; "
        "Attempt { Rename-Item -LiteralPath $sub 'sub-moved' -ErrorAction Stop }; "
        f"cmd /c ('mklink /J \"{vm_dir / 'agent' / 'sub2'}\" \"{victim}\" >nul 2>nul'); 'junction exit ' + $LASTEXITCODE; "
        f"Attempt {{ New-Item -ItemType File -Path '{vm_dir / 'agent' / 'new.txt'}' -ErrorAction Stop | Out-Null }}; "
        # The probe's swap, between the helper's walk and its deletes (its sort of what it found).
        "function Sort-Object { param([Parameter(ValueFromPipeline)]$InputObject, [Parameter(Position=0)]$Property, [switch]$Descending) "
        "begin { $items = @() } process { $items += $InputObject } end { "
        "Rename-Item -LiteralPath $sub 'sub-moved' -ErrorAction Stop; "
        f"cmd /c ('mklink /J \"' + $sub + '\" \"{victim}\" >nul 2>nul'); "
        "$items | Microsoft.PowerShell.Utility\\Sort-Object -Property $Property -Descending:$Descending } }; "
        "Attempt { Remove-ArkPath $C $C.vm_files }; "
        f"{unlock}")
    try:
        out = _helper(vm_dir, body)
    finally:
        subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", unlock], capture_output=True, timeout=60)
    assert out[0].startswith("REFUSED:") and "denied" in out[0].lower(), out
    assert out[1] != "junction exit 0", out
    assert out[2].startswith("REFUSED:"), out
    assert out[3].startswith("REFUSED:"), out
    assert (victim / "precious.txt").read_text() == "outside the VM's folder"
    assert (vm_dir / "agent" / "sub" / "precious.txt").exists() and not (vm_dir / "agent" / "sub2").exists()


@needs_powershell
def test_a_folder_others_may_change_is_refused_before_anything_goes(tmp_path):
    """(A) With real ACLs: the VM's folder, or any folder inside it, that another account (here
    Everyone) may change stops the delete before anything goes."""
    vm_dir = tmp_path / "vms"
    snaps = vm_dir / "agent" / "Snapshots"
    snaps.mkdir(parents=True)
    (vm_dir / "disk.vhdx").write_text("d")
    (vm_dir / "seed.iso").write_text("s")
    grant = ("$a = Get-Acl -LiteralPath '{0}'; $a.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule("
             "(New-Object Security.Principal.SecurityIdentifier('S-1-1-0')), 'Modify', 'ContainerInherit, ObjectInherit', 'None', 'Allow'))); "
             "Set-Acl -LiteralPath '{0}' -AclObject $a; ")
    out = _helper(vm_dir, grant.format(snaps) + "Attempt { Remove-ArkVmFiles $C $C.vm_files }; "
                  "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'disk.vhdx') -File }; "
                  + grant.format(vm_dir) + "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'seed.iso') -File }")
    assert out[0].startswith("REFUSED:") and "S-1-1-0" in out[0] and snaps.exists()
    assert out[1] == "REMOVED" and not (vm_dir / "disk.vhdx").exists()           # the rest of the folder is not open
    assert out[2].startswith("REFUSED:") and "S-1-1-0" in out[2] and (vm_dir / "seed.iso").exists()


@needs_powershell
def test_a_hard_links_attributes_are_left_alone(tmp_path):
    """(B) A read-only file inside the VM's folder that is a hard link of a file outside it: refused,
    and the file outside keeps its attributes; a hard link that is not read-only goes (the other name
    stays as it was); a read-only file with one name goes."""
    vm_dir, out_dir = tmp_path / "vms", tmp_path / "out"
    (vm_dir / "agent").mkdir(parents=True)
    out_dir.mkdir()
    (out_dir / "ro.txt").write_text("read-only outside")
    (out_dir / "rw.txt").write_text("writable outside")
    os.link(out_dir / "ro.txt", vm_dir / "agent" / "ro.txt")
    os.link(out_dir / "rw.txt", vm_dir / "rw.txt")
    subprocess.run(["attrib", "+r", "+h", str(out_dir / "ro.txt")], check=True, capture_output=True)
    (vm_dir / "alone.txt").write_text("one name")
    subprocess.run(["attrib", "+r", str(vm_dir / "alone.txt")], check=True, capture_output=True)
    attrs = "[string][IO.File]::GetAttributes('{}')"
    found = _helper(vm_dir, "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'agent\\ro.txt') -File }; "
                            "Attempt { Remove-ArkPath $C $C.vm_files }; "
                            "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'rw.txt') -File }; "
                            "Attempt { Remove-ArkPath $C (Join-Path $C.vm_dir 'alone.txt') -File }; "
                            + attrs.format(out_dir / "ro.txt") + "; " + attrs.format(out_dir / "rw.txt"))
    try:
        assert found[0].startswith("REFUSED:") and "hard link" in found[0]
        assert found[1].startswith("REFUSED:") and "hard link" in found[1]
        assert found[2:4] == ["REMOVED", "REMOVED"]
        assert {"ReadOnly", "Hidden"} <= set(found[4].split(", "))
        assert "ReadOnly" not in found[5]
        assert (vm_dir / "agent" / "ro.txt").exists() and (out_dir / "ro.txt").read_text() == "read-only outside"
        assert not (vm_dir / "rw.txt").exists() and (out_dir / "rw.txt").read_text() == "writable outside"
        assert not (vm_dir / "alone.txt").exists()
    finally:
        subprocess.run(["attrib", "-r", "-h", str(out_dir / "ro.txt")], capture_output=True)
