"""J3's third review: what an elevated run executes, and where it lives.

H1: register.ps1, build.ps1 and vm.ps1 (run elevated) refuse to run unless their own folder, every folder
up to the copy's root, the files they load and (build.ps1, a rebuild by hand) the Python they run pass the
admin-only test, checked by a block of their own before anything else is loaded; here the block's decision
on access lists described in SDDL, its walk over made-up folders in the test's own folder (their access
lists described, since an unelevated test cannot make a folder only the Administrators may change), the
refusal of a made-up copy owned by this account before its planted code runs, and the block the same in
the three scripts. L1: the module path is the machine's and this PowerShell's alone, and the modules the
scripts use come from Windows' folders: modules planted first on the path (standing for a user's
Documents\\WindowsPowerShell\\Modules) are never imported. M2: the tasks' copy on the system drive, the
VM's folder on a fixed local volume (the drive's kind replaced). M3: the VM's folder and its key read by
the prepared daily account, never the elevated window's. L4: an older copy's run lock is replaced, never
taken. Nothing here is elevated, registers a task or changes an ACL outside the test's own folder."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from action_agent import config
from action_agent.tests.test_register import COMMON, OPEN_RAW, REGISTER, TASKS, USER, VMPS, ps
from action_agent.tests.test_scripts import GUARD, GUARD_PRELUDE, POWERSHELL, VM, needs_powershell, powershell

BUILD = VM / "build.ps1"
START, END = "# --- The administrator's copy (J3's third review, H1 and L1)", "# --- end of the administrator's copy's block"
OTHER = "S-1-5-21-1000000001-1000000002-1000000003-1002"          # another made-up account
TI = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
ADMIN_ONLY = f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;{USER})"


def _block(path: Path = REGISTER) -> str:
    text = path.read_text(encoding="ascii")
    return text[text.index(START):text.index(END) + len(END)]


def _with_block(tmp_path: Path, body: str, *, env: dict | None = None) -> list[str]:
    """`body` after the block's functions alone (no other script loaded), not elevated; its output lines."""
    block = tmp_path / "block.ps1"
    block.write_text(_block(), encoding="ascii")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", GUARD_PRELUDE + f". '{block}'; " + body],
                          capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip().splitlines()


def test_the_block_is_the_same_in_the_three_scripts_and_runs_before_anything_is_loaded():
    """The check sits in each entry script itself (no helper an attacker could edit is loaded first), the
    same words in each, after the parameters and before the first dot-source; it decides before the
    modules are imported. An unelevated dry run may read the checkout (it changes nothing)."""
    block = _block(REGISTER)
    for path, call, cond in ((REGISTER, "Stop-ArkNotAdminCopy 'register.ps1' $bad", "if ($ArkElevated -or -not $WhatIf) {"),
                             (BUILD, "Stop-ArkNotAdminCopy 'build.ps1' $bad", "if ($ArkElevated -or -not $DryRun) {"),
                             (VMPS, "Stop-ArkNotAdminCopy 'vm.ps1' $bad", "if ($ArkElevated) {")):
        text = path.read_text(encoding="ascii")
        assert _block(path) == block, path.name
        first_source = text.index(". (Join-Path $PSScriptRoot 'common.ps1')")
        assert text.index("param(") < text.index(START) < text.index(cond) < text.index(call) < text.index("Import-ArkSystemModules @(") < first_source
        assert text.index("Set-ArkModulePath\n") < text.index(cond)
        assert "$ArkElevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(" in text
    # What each checks: its own file and what it dot-sources; build.ps1 and a rebuild by hand, the Python too.
    assert "@($PSCommandPath, [IO.Path]::Combine($PSScriptRoot, 'common.ps1'), [IO.Path]::Combine($PSScriptRoot, 'tasks.ps1'))" in REGISTER.read_text(encoding="ascii")
    assert "$py = Get-ArkPythonItems $Python" in BUILD.read_text(encoding="ascii")
    v = VMPS.read_text(encoding="ascii")
    assert "$files = @($PSCommandPath, [IO.Path]::Combine($PSScriptRoot, 'common.ps1'))" in v and "Get-ArkPythonItems" in v
    # The block itself loads nothing and starts no program: .NET reads alone, until the modules by full path.
    code = "\n".join(line for line in block.splitlines() if not line.lstrip().startswith("#"))
    for word in ("Get-Acl", "Join-Path", "Resolve-Path", "Get-Item", "Test-Path", "Start-Process", "Invoke-Expression", "Add-Type",
                 "$env:SystemRoot", "$env:windir", "$env:ProgramFiles", "& $Python", "Select-Object"):
        assert word not in code, word


@needs_powershell
def test_the_admin_only_decision_on_access_lists(tmp_path):
    """Test-ArkAdminOnly (Part J2's rules, and an entry passed on only to what a folder holds counts too):
    owned by SYSTEM, the Administrators or TrustedInstaller, nobody else with write, append, delete,
    attribute, permission or owner rights; CREATOR OWNER's inherit-only entry is no one's right."""
    cases = {
        "admin only": (ADMIN_ONLY, True),
        "trustedinstaller owns": (f"O:{TI}D:PAI(A;OICI;FA;;;{TI})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)", True),
        "program files": ("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICIIO;GA;;;CO)(A;OICI;0x1200a9;;;BU)", True),
        "owned by the user": (f"O:{USER}D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;{USER})", False),
        "the user may write": (f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1301bf;;;{USER})", False),
        "the user may add files": (f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;0x2;;;{USER})", False),
        "the user may change permissions": (f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;WD;;;{USER})", False),
        "users may make folders (ProgramData)": ("O:SYD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;CI;0x116;;;BU)", False),
        "inherit-only write for others": (f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICIIO;GW;;;{OTHER})", False),
        "owner rights": (f"O:{USER}D:PAI(A;;FA;;;SY)(A;;FA;;;OW)", False),
        "a deny is not weighed": (f"O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(D;;FA;;;{USER})", True),
    }
    body = "".join(f"$s = [Security.AccessControl.DirectorySecurity]::new(); $s.SetSecurityDescriptorSddlForm('{sddl}'); "
                   f"'{name}=' + (Test-ArkAdminOnly $s); " for name, (sddl, _) in cases.items())
    out = dict(line.split("=", 1) for line in _with_block(tmp_path, body))
    assert out == {name: str(want) for name, (_, want) in cases.items()}


def _copy(tmp_path: Path) -> dict:
    """A made-up administrator's copy: the repository's root (a file and the two packages in it), action_agent\\vm
    with the three scripts, a .venv made from a "Python for all users" folder elsewhere."""
    root = tmp_path / "copy"
    vm = root / "action_agent" / "vm"
    vm.mkdir(parents=True)
    for name in ("register.ps1", "common.ps1", "tasks.ps1"):
        shutil.copyfile(VM / name, vm / name)
    (root / "README.md").write_text("made up", encoding="ascii")
    (root / "action_agent" / "__init__.py").write_text("", encoding="ascii")
    (root / "pda").mkdir()
    (root / "pda" / "settings.py").write_text("", encoding="ascii")
    base = tmp_path / "Program Files" / "Python312"
    base.mkdir(parents=True)
    (base / "python.exe").write_bytes(b"made up")
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "python.exe").write_bytes(b"made up")
    (root / ".venv" / "pyvenv.cfg").write_text(f"home = {base}\ninclude-system-site-packages = false\n", encoding="ascii")
    return {"root": root, "vm": vm, "venv": root / ".venv", "python": scripts / "python.exe", "base": base}


def _walk(tmp_path: Path, c: dict, user_writable: list[Path], *, python: bool = True) -> list[str]:
    """Get-ArkAdminCopyProblems over the made-up copy, each access list described (admin-only, or the user
    may write the paths named), as build.ps1 calls it (its Python, the folders above it, the two packages);
    python=False: as register.ps1 calls it (no Python)."""
    sddl = {str(p): f"O:{USER}D:PAI(A;OICI;FA;;;{USER})" for p in user_writable}
    table = tmp_path / "acls.json"
    table.write_text(json.dumps(sddl), encoding="utf-8")
    vm = c["vm"]
    body = (f"$table = [IO.File]::ReadAllText('{table}') | ConvertFrom-Json; "
            "$read = { param($Path, $Folder) $s = if ($Folder) { [Security.AccessControl.DirectorySecurity]::new() } else { [Security.AccessControl.FileSecurity]::new() }; "
            f"$d = $table.$Path; if (-not $d) {{ $d = '{ADMIN_ONLY}' }}; $s.SetSecurityDescriptorSddlForm($d); $s }}; "
            f"$py = Get-ArkPythonItems '{c['python']}'; "
            f"$files = @('{vm / 'register.ps1'}', '{vm / 'common.ps1'}', '{vm / 'tasks.ps1'}'); ")
    body += ("$bad = Get-ArkAdminCopyProblems '{0}' ($files + $py.files) $py.folders $read -Above $py.above -Packages @('action_agent', 'pda'); "
             if python else "$bad = Get-ArkAdminCopyProblems '{0}' $files @() $read; ").format(vm)
    body += "'COUNT ' + $bad.Count; $bad | ForEach-Object { 'BAD ' + $_ }"
    return _with_block(tmp_path, body)


@needs_powershell
def test_the_copy_is_refused_unless_every_folder_and_file_it_runs_is_admin_only(tmp_path):
    """H1: a copy whose folders, files, .venv and base Python are all admin-only passes; the script's own
    folder, a folder above it up to the copy's root, a user-writable .venv, a dot-sourced file, the base
    Python a .venv was made from (one in a profile), a missing file, a junction on the way: each refused, by
    name. Above the copy's root nothing is asked of a copy alone (C:\\ProgramData lets users make folders);
    the folders above the Python a run starts are (J3's fourth review, L2)."""
    c = _copy(tmp_path)
    out = _walk(tmp_path, c, [])
    assert out == ["COUNT 0"]
    for writable in (c["vm"], c["root"] / "action_agent", c["root"], c["venv"], c["vm"] / "tasks.ps1", c["vm"] / "common.ps1",
                     c["python"], c["base"], c["base"] / "python.exe", c["venv"] / "pyvenv.cfg"):
        out = _walk(tmp_path, c, [writable])
        assert out == ["COUNT 1", f"BAD {writable} may be changed by an account other than SYSTEM and the Administrators"], writable
    assert _walk(tmp_path, c, [tmp_path], python=False) == ["COUNT 0"]    # above the copy's root: not asked
    assert _walk(tmp_path, c, [tmp_path]) == ["COUNT 1", f"BAD {tmp_path} may be changed by an account other than SYSTEM and the Administrators"]
    (c["vm"] / "tasks.ps1").unlink()
    assert _walk(tmp_path, c, []) == ["COUNT 1", f"BAD {c['vm'] / 'tasks.ps1'} is not there"]
    shutil.copyfile(VM / "tasks.ps1", c["vm"] / "tasks.ps1")
    real = tmp_path / "real-venv"
    c["venv"].rename(real)
    subprocess.run(["cmd", "/c", "mklink", "/J", str(c["venv"]), str(real)], check=True, capture_output=True)
    out = _walk(tmp_path, c, [])
    assert f"BAD {c['venv']} is a link" in out
    # With the real access lists, a copy this account made (and owns) is refused, whatever it holds.
    out = _with_block(tmp_path, f"$bad = Get-ArkAdminCopyProblems '{c['vm']}' @('{c['vm'] / 'register.ps1'}'); 'COUNT ' + $bad.Count; $bad | ForEach-Object {{ 'BAD ' + $_ }}")
    assert int(out[0].split()[1]) >= 4 and f"BAD {c['vm']} may be changed by an account other than SYSTEM and the Administrators" in out


@needs_powershell
def test_a_copy_the_user_can_write_is_refused_before_its_planted_code_runs(tmp_path):
    """The third review's dotsrc probe: a copy of the scripts this account may write, with tasks.ps1 and
    common.ps1 planted (a marker written as their first line). register.ps1 without -WhatIf (and build.ps1
    without -DryRun) stops at the block, before either is loaded: no marker. The same copy's unelevated
    -WhatIf (which the block lets run from a checkout: it changes nothing) does load them, so the plant
    works. Under the guard, as every run of these scripts here."""
    copy = tmp_path / "dotsrc" / "action_agent" / "vm"
    copy.mkdir(parents=True)
    marks = tmp_path / "marks"
    marks.mkdir()
    for name in ("register.ps1", "build.ps1", "vm.ps1", "common.ps1", "tasks.ps1", "seed.ps1"):
        text = (VM / name).read_text(encoding="ascii")
        if name in ("common.ps1", "tasks.ps1"):
            text = f"[IO.File]::WriteAllText('{marks / name}.ran', 'ran')\n" + text
        (copy / name).write_text(text, encoding="ascii", newline="\n")
    scripts = "|".join(str(copy / n) for n in ("common.ps1", "build.ps1", "vm.ps1", "tasks.ps1", "register.ps1", "seed.ps1"))
    for target, args in (("register.ps1", ["-Prepared", str(tmp_path / "none.json")]), ("build.ps1", ["-Prepared", str(tmp_path / "none.json")])):
        done = powershell("-Mode", "run", "-Scripts", scripts, "-Target", str(copy / target), "-TargetArgs", "|".join(args))
        assert done.returncode == 1 and "GUARD:" not in done.stdout, done.stdout + done.stderr
        assert f"STOPPED: run elevated, {target} runs only from the administrator's copy" in done.stdout
        assert f"{copy} may be changed by an account other than SYSTEM and the Administrators" in done.stdout
        assert "Nothing of it was loaded or run." in done.stdout
        assert sorted(p.name for p in marks.iterdir()) == [], target
    done = powershell("-Mode", "run", "-Scripts", scripts, "-Target", str(copy / "register.ps1"),
                      "-TargetArgs", "|".join(["-WhatIf", "$true", "-Prepared", str(tmp_path / "none.json")]))
    assert "STOPPED: no prepared registration to read" in done.stdout
    assert sorted(p.name for p in marks.iterdir()) == ["common.ps1.ran", "tasks.ps1.ran"]


def _plant_modules(tmp_path: Path) -> tuple[Path, Path]:
    """probe_modules.ps1's plant: modules of the names the scripts use, each leaving a marker when imported
    or when one of its commands runs, in a folder standing for a user's Documents modules."""
    root, marks = tmp_path / "mods", tmp_path / "marks"
    root.mkdir()
    marks.mkdir()
    plant = {"ScheduledTasks": ["Get-ScheduledTask", "Register-ScheduledTask", "New-ScheduledTaskAction"],
             "Microsoft.PowerShell.LocalAccounts": ["Get-LocalGroupMember"], "Microsoft.PowerShell.Security": ["Get-Acl", "Set-Acl"],
             "Microsoft.PowerShell.Utility": ["ConvertFrom-Json", "ConvertTo-Json"], "Microsoft.PowerShell.Management": ["Test-Path", "Get-Item"],
             "Hyper-V": ["Get-VM", "Start-VM"], "NetSecurity": ["New-NetFirewallRule"]}
    for name, commands in plant.items():
        (root / name).mkdir()
        body = f"[IO.File]::WriteAllText('{marks / name}.loaded', 'imported')\n"
        body += "".join(f"function {c} {{ [IO.File]::WriteAllText('{marks / name}.{c}.ran', 'ran') }}\n" for c in commands)
        (root / name / f"{name}.psm1").write_text(body, encoding="ascii")
    return root, marks


@needs_powershell
def test_modules_planted_first_on_the_path_are_never_imported(tmp_path):
    """L1: with modules planted first on $env:PSModulePath, the block's Set-ArkModulePath leaves the machine's
    path and this PowerShell's alone, and Import-ArkSystemModules takes each module by its full path in
    Windows' folders: the cmdlets the scripts call then resolve there, and no planted module is imported or
    run. Without the block (the plant's control), the planted Get-Acl runs."""
    root, marks = _plant_modules(tmp_path)
    env = dict(__import__("os").environ, PSModulePath=f"{root};" + __import__("os").environ.get("PSModulePath", ""))
    control = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", f"$null = Get-Acl -LiteralPath '{tmp_path}'"],
                             capture_output=True, text=True, timeout=120, env=env)
    assert control.returncode == 0 and (marks / "Microsoft.PowerShell.Security.Get-Acl.ran").exists()
    for m in marks.iterdir():
        m.unlink()
    out = _with_block(tmp_path, "Set-ArkModulePath; 'PATH ' + $env:PSModulePath; "
                      "Import-ArkSystemModules @('Microsoft.PowerShell.Security', 'Microsoft.PowerShell.LocalAccounts', 'ScheduledTasks', 'NetSecurity'); "
                      "foreach ($m in @('ScheduledTasks', 'Microsoft.PowerShell.Security', 'Microsoft.PowerShell.LocalAccounts', 'NetSecurity')) { 'MODULE ' + (Get-Module $m).Path }; "
                      "$null = New-ScheduledTaskAction -Execute 'x.exe'; "
                      f"$null = Get-Acl -LiteralPath '{tmp_path}'; $null = '{{}}' | ConvertFrom-Json; $null = Test-Path -LiteralPath '{tmp_path}'; "
                      "'GET-VM ' + (Get-Command Get-VM -ErrorAction SilentlyContinue).Source", env=env)
    assert sorted(p.name for p in marks.iterdir()) == []
    path = next(o for o in out if o.startswith("PATH ")).split(" ", 1)[1]
    assert str(root).lower() not in path.lower() and "documents" not in path.lower()
    system = next(o for o in out if o.startswith("MODULE ") and "ScheduledTasks" in o).split(" ", 1)[1].lower()
    assert "\\system32\\windowspowershell\\v1.0\\modules\\scheduledtasks\\" in system
    for line in (o for o in out if o.startswith("MODULE ")):
        assert str(root).lower() not in line.lower() and "\\windowspowershell\\v1.0\\modules\\" in line.lower(), line


@needs_powershell
def test_the_python_an_elevated_run_starts_is_named_with_its_base(tmp_path):
    """Get-ArkPythonItems: a .venv's python.exe brings its folder, pyvenv.cfg, the .venv and the Python it was
    made from (pyvenv.cfg's home: one installed for all users, refused in a profile by the walk); a Python
    that is no .venv's brings itself and its folder."""
    c = _copy(tmp_path)
    out = _with_block(tmp_path, f"$a = Get-ArkPythonItems '{c['python']}'; 'FOLDERS ' + ($a.folders -join '|'); 'FILES ' + ($a.files -join '|'); "
                      f"$b = Get-ArkPythonItems '{c['base'] / 'python.exe'}'; 'PLAIN ' + ($b.folders -join '|') + ' ' + ($b.files -join '|')")
    assert out[0] == f"FOLDERS {c['python'].parent}|{c['venv']}|{c['base']}"
    assert out[1] == f"FILES {c['python']}|{c['venv'] / 'pyvenv.cfg'}|{c['base'] / 'python.exe'}"
    assert out[2] == f"PLAIN {c['base']} {c['base'] / 'python.exe'}"


# --- M2: the tasks' copy on the system drive, the VM's folder on a fixed local volume --------------------------


def test_the_tasks_copy_is_on_the_system_drive_whatever_the_vms_folder(made_up):
    """config.task_dir: <ProgramData>\\pda-action-agent\\<vm_name>\\task (ProgramData as Windows names it; here
    the test's own), never inside vm_dir, which may be on another fixed disk."""
    _, c = made_up
    assert c.vm_dir == "D:\\made-up\\vms\\agent"
    want = str(Path(config.program_data()) / "pda-action-agent" / "made-up-agent-vm" / "task")
    assert config.task_dir(c) == want == json.loads(config.as_json(c))["task_dir"]
    assert not config.task_dir(c).startswith(c.vm_dir)


@needs_powershell
def test_the_vms_folder_must_be_on_a_fixed_local_volume(tmp_path):
    """Get-ArkVolumeProblems, the drive's kind and the mount manager's letters replaced: a fixed volume's own
    letter passes; Removable, Network, CDRom, Ram, Unknown, a letter with nothing behind it, a subst or
    mapped letter (not a volume's), a path with no drive letter, and a junction (a mount point) on the way
    down are refused."""
    real = tmp_path / "elsewhere"
    real.mkdir()
    (tmp_path / "vms").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(tmp_path / "vms" / "mounted"), str(real)], check=True, capture_output=True)
    body = ("function Get-ArkDriveType($Root) { $global:kind }; function Test-ArkVolumeLetter($Letter) { $global:letter }; "
            "$global:letter = $true; "
            "foreach ($k in @('Fixed', 'Removable', 'Network', 'CDRom', 'Ram', 'Unknown', 'NoRootDirectory')) { $global:kind = $k; "
            "  $k + '=' + (@(Get-ArkVolumeProblems 'E:\\made-up\\vms\\agent') -join ' | ') }; "
            "$global:kind = 'Fixed'; $global:letter = $false; 'subst=' + (@(Get-ArkVolumeProblems 'E:\\made-up\\vms\\agent') -join ' | '); "
            "$global:letter = $true; 'unc=' + (@(Get-ArkVolumeProblems '\\\\server\\share\\vms') -join ' | '); "
            f"'mounted=' + (@(Get-ArkVolumeProblems '{tmp_path / 'vms' / 'mounted' / 'agent'}') -join ' | '); "
            f"'plain=' + (@(Get-ArkVolumeProblems '{tmp_path / 'vms' / 'agent'}') -join ' | ')")
    out = dict(line.split("=", 1) for line in ps(body))
    assert out["Fixed"] == "" and out["plain"] == ""
    for kind in ("Removable", "Network", "CDRom", "Ram", "Unknown", "NoRootDirectory"):
        assert out[kind] == f"vm_dir: on E:, which is not a fixed local disk ({kind})"
    assert out["subst"] == "vm_dir: E: is not a volume's own drive letter (a subst or a mapped drive)"
    assert out["unc"] == "vm_dir: not on a drive letter"
    assert out["mounted"] == f"vm_dir: {tmp_path / 'vms' / 'mounted'} is a link or a mount point"


@needs_powershell
def test_registration_and_each_task_run_check_the_volume(tmp_path):
    """The check at registration (Invoke-ArkRegister, not a dry run) and at each task's run (Get-ArkTaskConfig,
    before the run lock or a result): a VM's folder on a removable disk stops both."""
    t = TASKS.read_text(encoding="ascii")
    register = t[t.index("function Invoke-ArkRegister"):]
    assert register.index("Get-ArkVolumeProblems $C.vm_dir") < register.index("Set-ArkTaskFolder $C $P.sid")
    task = tmp_path / "task"
    task.mkdir()
    (task / "config.json").write_text(json.dumps({"task_dir": str(task), "vm_dir": "E:\\made-up\\vms\\agent"}), encoding="utf-8")
    (task / "registered.json").write_text(json.dumps({"user": USER}), encoding="utf-8")
    out = ps(f"$script:Here = '{task}'; function Test-Elevated {{ $true }}; function Assert-ArkFolder($Dir) {{ }}; "
             "function Stop-Here([string]$Message) { throw $Message }; function Test-ArkVolumeLetter($Letter) { $true }; "
             "function Get-ArkDriveType($Root) { $global:kind }; "
             "$global:kind = 'Removable'; Attempt { $C = Get-ArkTaskConfig; 'RAN' }; "
             "$global:kind = 'Fixed'; $C = Get-ArkTaskConfig; 'READER ' + $script:TaskReader")
    assert out[0] == "REFUSED: vm_dir: on E:, which is not a fixed local disk (Removable): nothing done"
    assert out[1] == f"READER {USER}"


@needs_powershell
def test_the_task_folders_are_made_admin_only_from_the_top_and_one_a_user_made_is_refused(tmp_path):
    """Set-ArkTaskFolder: <ProgramData>\\pda-action-agent, its <vm_name> folder and the task folder, each made
    (if missing) already locked for SYSTEM and the Administrators with the daily account reading (New-ArkLockedFolder:
    J3's fourth review, L1; here recorded, since an unelevated test cannot make the Administrators an owner), the
    next one made only inside a locked one, the task folder locked again; a task_dir that is not there is refused;
    in an elevated run a folder this (non-administrator) account made first is refused before anything is made in it."""
    root = tmp_path / "ProgramData" / "pda-action-agent"
    root.parent.mkdir()
    task = root / "made-up-agent-vm" / "task"
    body = (f"function Get-ArkTaskRoot {{ '{root}' }}; $global:acls = @(); "
            "function Set-Acl { param($LiteralPath, $AclObject) $global:acls += 'SET ' + $LiteralPath + ' ' + $AclObject.GetSecurityDescriptorSddlForm('Owner, Access') }; "
            "function New-ArkLockedFolder($Path, $Security) { $global:acls += 'MADE ' + $Path + ' ' + $Security.GetSecurityDescriptorSddlForm('Owner, Access'); "
            "[void][IO.Directory]::CreateDirectory($Path) }; "
            f"$C = [pscustomobject]@{{ vm_name = 'made-up-agent-vm'; task_dir = '{task}' }}; "
            f"Set-ArkTaskFolder $C '{OTHER}'; $global:acls | ForEach-Object {{ 'ACL ' + $_ }}; "
            "Attempt { Set-ArkTaskFolder ([pscustomobject]@{ vm_name = 'made-up-agent-vm'; task_dir = 'D:\\elsewhere\\task' }) 'S-1-5-18' }")
    out = ps(body)
    acls = [o.split(" ", 3)[1:] for o in out if o.startswith("ACL ")]
    assert [a[:2] for a in acls] == [["MADE", str(root)], ["MADE", str(root / "made-up-agent-vm")], ["MADE", str(task)], ["SET", str(task)]]
    for _, _, sddl in acls:
        assert sddl.startswith("O:BAD:P") and f"(A;OICI;0x1200a9;;;{OTHER})" in sddl and USER not in sddl
    assert out[-1] == "REFUSED: D:\\elsewhere\\task is not where the tasks' copy goes"
    # Elevated (this account no longer trusted): the folders this account made are refused, nothing made.
    out = ps(f"function Get-ArkTaskRoot {{ '{root}' }}; function Test-Elevated {{ $true }}; function Set-Acl {{ 'SET-ACL' }}; "
             f"Attempt {{ Set-ArkTaskFolder ([pscustomobject]@{{ vm_name = 'made-up-agent-vm'; task_dir = '{task}' }}) '{OTHER}' }}")
    assert out[-1].startswith(f"REFUSED: {root} may be changed by an account other than SYSTEM and the Administrators") and "SET-ACL" not in out


# --- M3: the daily account reads the VM's folder and its key ------------------------------------------------


@needs_powershell
def test_the_vms_folder_and_key_are_for_the_prepared_daily_account(tmp_path):
    """An elevated-looking build run as this account ("a") for a daily account "b" (the prepared file's): the VM's
    folder's access list names b as its reader, never a; the key a rebuild writes (or a build made before)
    gets b alone as its reader; a task's rebuild takes b from registered.json. build.ps1 hands the prepared
    SID on."""
    vm = tmp_path / "vms" / "agent"
    body = (f"function Test-Elevated {{ $true }}; function Assert-ArkFolder($Dir, [switch]$Before, [switch]$Vm) {{ }}; $global:acls = @(); "
            "function Set-Acl { param($LiteralPath, $AclObject) $global:acls += $LiteralPath + ' ' + $AclObject.GetSecurityDescriptorSddlForm('Access') }; "
            "function New-ArkLockedFolder($Path, $Security) { $global:acls += $Path + ' ' + $Security.GetSecurityDescriptorSddlForm('Access') }; "
            f"$C = [pscustomobject]@{{ vm_dir = '{vm}'; agent_key = '{vm / 'agent.key'}' }}; "
            f"Set-ArkFolder $C '{OTHER}' 'MADE-UP\\b'; Set-ArkKeyReader $C '{OTHER}'; Set-ArkKeyReader $C ''; "
            "$global:acls | ForEach-Object { 'ACL ' + $_ }; 'ME ' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value")
    out = ps(body)
    me = next(o for o in out if o.startswith("ME ")).split(" ")[1]
    acls = [o.split(" ", 2)[1:] for o in out if o.startswith("ACL ")]
    assert [a[0] for a in acls] == [str(vm), str(vm / "agent.key")]                 # no reader: the key is left alone
    folder, key = acls[0][1], acls[1][1]
    assert f"(A;OICI;0x1200a9;;;{OTHER})" in folder and me not in folder and folder.startswith("D:P")
    assert key.startswith("D:P") and f";;;{OTHER})" in key and me not in key and "(A;;FA;;;SY)" in key and "(A;;FA;;;BA)" in key
    b = BUILD.read_text(encoding="ascii")
    assert "Set-ArkFolder $C $P.sid $P.name" in b and "New-SeedIso $C $Python $settings $P.sid" in b and "Set-ArkKeyReader $C $P.sid" in b
    assert "$P = Read-ArkPrepared (Find-ArkPrepared $User $Prepared)" in b and "Get-ArkConfig" not in b.split(END)[1]
    common = COMMON.read_text(encoding="ascii")
    install = common[common.index("function Install-StagedSeed"):]
    assert "Write-ArkVmFile $C $C.agent_key $Seed.key $script:TaskReader" in install        # made with its reader (L3)


# --- L4: an older copy's run lock -----------------------------------------------------------------------------


@needs_powershell
def test_an_older_copys_lock_is_replaced_never_taken(tmp_path):
    """The third review's probe_lock_old: run.lock as an older copy left it (the folder's permissions: here this
    account's). Held open for reading by another handle that lets it be deleted: the run moves it aside and
    takes a new lock made with SYSTEM's and the Administrators' permissions alone. Held by a handle that lets
    nothing be deleted: busy (never an error) while that handle is open, then replaced and taken."""
    lock = tmp_path / "run.lock"
    lock.write_text("left by an older copy")
    rules = ("'RULES ' + ((@((Get-Acl -LiteralPath '{0}').GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | "
             "ForEach-Object {{ $_.IdentityReference.Value }}) | Sort-Object) -join ',')").format(lock)
    out = ps(f"$h = [IO.File]::Open('{lock}', 'Open', 'Read', 'ReadWrite, Delete'); "
             f"$a = Enter-ArkRunLock '{tmp_path}'; 'SHARED TAKEN ' + [bool]$a; $a.Dispose(); $h.Dispose(); " + rules + "; "
             f"[IO.File]::Delete('{lock}'); Set-Content -LiteralPath '{lock}' -Value 'left again'; "
             f"$h = [IO.File]::Open('{lock}', 'Open', 'Read', 'ReadWrite'); "
             f"try {{ $b = Enter-ArkRunLock '{tmp_path}'; 'HELD BUSY ' + ($null -eq $b) }} catch {{ 'HELD THREW' }}; $h.Dispose(); "
             f"$c = Enter-ArkRunLock '{tmp_path}'; 'AFTER TAKEN ' + [bool]$c; $c.Dispose(); " + rules + "; "
             f"'LEFT ' + ((Get-ChildItem -LiteralPath '{tmp_path}' -Force | ForEach-Object {{ $_.Name }}) -join ',')")
    assert out == ["SHARED TAKEN True", "RULES S-1-5-18,S-1-5-32-544", "HELD BUSY True", "AFTER TAKEN True",
                   "RULES S-1-5-18,S-1-5-32-544", "LEFT run.lock"]
    assert re.search(r"run\\\.lock\(\\\.\[0-9a-f\]\{16\}\)\?", TASKS.read_text(encoding="ascii"))       # an aside a delete left is no stranger


# --- J3's fourth review -----------------------------------------------------------------------------------------
# M1: what the copy's root holds and every file and folder of the packages its Python imports are admin-only, and
# that Python runs isolated with the copy after the standard library. L1: a folder made already locked. L2: the
# folders above the Python up to the drive's root. L3: the key made with its reader. L5: no test's PowerShell names
# this machine's ProgramData. L6: Hyper-V's per-VM accounts on the VM's own folders alone.

REPO = VM.parent.parent


@needs_powershell
def test_what_the_copys_root_holds_and_its_packages_files_are_admin_only(tmp_path):
    """M1 (b): a file or folder an account other than SYSTEM and the Administrators owns or may write, directly in
    the copy's root (a module of a standard library's name among them) or anywhere in action_agent or pda (a
    file deep in a package, a folder in one), is refused by name; a link in a package is refused and never
    followed. build.ps1 and a rebuild by hand name the two packages; the copy's Python imports no other of the
    repository's packages (every import of action_agent and pda read from their source)."""
    c = _copy(tmp_path)
    planted = {"root module": c["root"] / "argparse.py", "root folder": c["root"] / "made-by-another",
               "deep in action_agent": c["vm"] / "helper.py", "folder in pda": c["root"] / "pda" / "sub",
               "deep in pda": c["root"] / "pda" / "sub" / "names.py"}
    for name, path in planted.items():
        if path.suffix:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("print('planted')", encoding="ascii")
        else:
            path.mkdir(parents=True, exist_ok=True)
    assert _walk(tmp_path, c, []) == ["COUNT 0"]                          # all admin-only (described so): passes
    for name, path in planted.items():
        out = _walk(tmp_path, c, [path])
        assert out == ["COUNT 1", f"BAD {path} may be changed by an account other than SYSTEM and the Administrators"], name
    # register.ps1 (no Python) asks what the root holds too.
    assert _walk(tmp_path, c, [c["root"] / "argparse.py"], python=False)[0] == "COUNT 1"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "settings.py").write_text("print('planted')", encoding="ascii")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(c["root"] / "pda" / "linked"), str(elsewhere)], check=True, capture_output=True)
    out = _walk(tmp_path, c, [elsewhere / "settings.py"])
    assert out == ["COUNT 1", f"BAD {c['root'] / 'pda' / 'linked'} is a link"]       # refused, and not gone through
    assert "-Above $py.above -Packages @('action_agent', 'pda')" in BUILD.read_text(encoding="ascii")
    v = VMPS.read_text(encoding="ascii")
    assert "$packages = @('action_agent', 'pda')" in v and "Get-ArkAdminCopyProblems $PSScriptRoot $files $folders -Above $above -Packages $packages" in v
    # The packages the copy's Python imports: every import in them names the standard library, the .venv's
    # packages, or these two; none of the repository's other packages.
    others = {p.name for p in REPO.iterdir() if (p / "__init__.py").is_file()} - {"action_agent", "pda"}
    for pkg in ("action_agent", "pda"):
        for source in (REPO / pkg).glob("*.py"):
            for found in re.finditer(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", source.read_text(encoding="utf-8"), re.M):
                assert found.group(1) not in others, (source.name, found.group(1))


def _boot() -> str:
    found = re.search(r'^\$script:ArkPythonBoot = "([^"]+)"$', COMMON.read_text(encoding="ascii"), re.M)
    return found.group(1)


def test_the_elevated_python_runs_isolated_with_the_copy_after_the_standard_library(tmp_path):
    """M1 (c), the fourth review's cwdprobe: a made-up copy of action_agent and pda with argparse.py planted in its
    root and in the folder Python runs in. The scripts' bootstrap (-I, the copy appended after the standard
    library) runs action_agent (its usage printed) and neither plant; the old way (-E -s -m action_agent, run in
    the copy's root) runs the plant. build.ps1's two Python runs and the seed's use the bootstrap and show it."""
    import sys

    copy, cwd, marks = tmp_path / "copy", tmp_path / "cwd", tmp_path / "marks"
    for d in (cwd, marks):
        d.mkdir()
    for pkg in ("action_agent", "pda"):
        shutil.copytree(REPO / pkg, copy / pkg, ignore=shutil.ignore_patterns("__pycache__", "tests", "golden"))
    for where, name in ((copy, "root"), (cwd, "cwd")):
        (where / "argparse.py").write_text(f"open(r'{marks / name}.ran', 'w').write('ran')\n", encoding="ascii")
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("PYTHON")}
    done = subprocess.run([sys.executable, "-I", "-c", _boot(), str(copy), "--help"], cwd=cwd, capture_output=True,
                          text=True, timeout=120, env=env)
    assert done.returncode == 0 and "usage:" in done.stdout and "vm-config" in done.stdout, done.stdout + done.stderr
    assert sorted(p.name for p in marks.iterdir()) == []
    control = subprocess.run([sys.executable, "-E", "-s", "-m", "action_agent", "--help"], cwd=copy, capture_output=True,
                             text=True, timeout=120, env=env)
    assert (marks / "root.ran").exists(), control.stdout + control.stderr
    b, common = BUILD.read_text(encoding="ascii"), COMMON.read_text(encoding="ascii")
    assert b.count("& $Python -I -c $script:ArkPythonBoot $script:Repo ") == 2 and "-E -s -m action_agent" not in b
    assert common.count("& $Python -I -c $script:ArkPythonBoot $script:Repo seed ") == 1 and "-E -s -m action_agent" not in common
    assert "$(ConvertTo-ArkPrintable (Get-ArkPythonLine $Python))" in b and "$(Get-ArkPythonLine $Python) seed" in common


@needs_powershell
def test_the_python_line_is_shown_whole(tmp_path):
    """M1 (c): what the build shows is the command it runs: the Python, -I, the code and the copy's root."""
    out = ps(f"Get-ArkPythonLine '{tmp_path / 'python.exe'}'")
    assert out == [f'{tmp_path / "python.exe"} -I -c "{_boot()}" {REPO}']


@needs_powershell
def test_a_new_admin_only_folder_is_made_with_its_permissions(tmp_path):
    """L1: New-ArkLockedFolder makes the folder with the permissions given, protected, nothing inherited from the
    folder it is made in (here the test's own, which lets this account do anything: no entry of it appears); one
    that is there already is never taken. Set-ArkTaskFolder and Set-ArkFolder make their folders so."""
    made = tmp_path / "locked"
    me = "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
    out = ps(f"$s = [Security.AccessControl.DirectorySecurity]::new(); "
             f"$s.SetSecurityDescriptorSddlForm('D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;{OTHER})'); "
             f"New-ArkLockedFolder '{made}' $s; $got = [IO.Directory]::GetAccessControl('{made}'); "
             "'SDDL ' + $got.GetSecurityDescriptorSddlForm('Access'); "
             "'INHERITED ' + @($got.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object { $_.IsInherited }).Count; "
             f"Attempt {{ New-ArkLockedFolder '{made}' $s; 'TAKEN' }}; "
             f"$o = [Security.AccessControl.DirectorySecurity]::new(); $o.SetSecurityDescriptorSddlForm('D:PAI(A;OICI;FA;;;' + {me} + ')', 'Access'); "
             f"[IO.Directory]::SetAccessControl('{made}', $o); 'ME ' + {me}")
    me_sid = out[-1].split(" ")[1]
    sddl = next(o for o in out if o.startswith("SDDL ")).split(" ", 1)[1]
    assert sddl.startswith("D:P") and sorted(re.findall(r"\([^)]*\)", sddl)) == sorted(
        ["(A;OICI;FA;;;SY)", "(A;OICI;FA;;;BA)", f"(A;OICI;0x1200a9;;;{OTHER})"]) and me_sid not in sddl
    assert "INHERITED 0" in out and f"REFUSED: {made} is there already: nothing made" in out and "TAKEN" not in out
    t, common = TASKS.read_text(encoding="ascii"), COMMON.read_text(encoding="ascii")
    task_fn = t[t.index("function Set-ArkTaskFolder"):t.index("function Write-ArkTaskFile")]
    folder_fn = common[common.index("function Set-ArkFolder"):common.index("function Get-ArkLinkCount")]
    for fn in (task_fn, folder_fn):
        assert "New-ArkLockedFolder $dir $acl" in fn and "New-Item" not in fn


@needs_powershell
def test_the_folders_above_the_python_are_asked_up_to_the_drive_root(tmp_path):
    """L2: Get-ArkPythonItems names every folder above the .venv's Scripts folder and above its home, up to the
    drive's root; the walk asks each of them by Test-ArkAdminOnly -Above. That rule weighs what lets another
    account replace what a folder holds (owner, delete, delete what it holds, permissions, owner, full or
    generic write) and not making a file or folder in it or an entry passed on only to what it will hold, so
    Windows' drive root, Program Files and ProgramData pass (their default access lists), and a folder in a
    profile (the user owns it, may do anything) or one where users may delete what it holds does not."""
    c = _copy(tmp_path)
    out = _with_block(tmp_path, f"$a = Get-ArkPythonItems '{c['python']}'; 'ABOVE ' + ($a.above -join '|')")
    assert out == ["ABOVE " + "|".join(map(str, [c["root"], *c["root"].parents, c["base"].parent]))]
    cases = {
        "drive root": ("O:S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464D:PAI(A;;LC;;;AU)(A;OICIIO;SDGXGWGR;;;AU)"
                       "(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)", True, False),
        "program files": ("O:BAD:PAI(A;OICIIO;GA;;;CO)(A;;0x1301bf;;;SY)(A;;0x1301bf;;;BA)(A;;0x1200a9;;;BU)", True, True),
        "programdata": ("O:SYD:PAI(A;OICIIO;GA;;;CO)(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;0x1200a9;;;BU)(A;CI;0x116;;;BU)", True, False),
        "a folder in a profile": (f"O:{USER}D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{USER})", False, False),
        "the user owns it alone": (f"O:{USER}D:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", False, False),
        "users may delete what it holds": ("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;0x40;;;BU)", False, False),
        "users may rename it": ("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;SD;;;BU)", False, False),
        "users may change its permissions": ("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;WD;;;BU)", False, False),
        "the account of a VM": ("O:BAD:PAI(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;;FA;;;S-1-5-83-1-111-222-333-444)", False, False),
    }
    body = "".join(f"$s = [Security.AccessControl.DirectorySecurity]::new(); $s.SetSecurityDescriptorSddlForm('{sddl}'); "
                   f"'{name}=' + (Test-ArkAdminOnly $s -Above) + ',' + (Test-ArkAdminOnly $s); " for name, (sddl, _, _) in cases.items())
    out = dict(line.split("=", 1) for line in _with_block(tmp_path, body))
    assert out == {name: f"{above},{strict}" for name, (_, above, strict) in cases.items()}
    # A home in a profile: it, and the profile above it, refused.
    profile = tmp_path / "Users" / "someone"
    home = profile / "AppData" / "Local" / "Programs" / "Python312"
    home.mkdir(parents=True)
    (home / "python.exe").write_bytes(b"made up")
    (c["venv"] / "pyvenv.cfg").write_text(f"home = {home}\n", encoding="ascii")
    c["base"] = home
    out = _walk(tmp_path, c, [home, profile])
    assert out == ["COUNT 2", f"BAD {home} may be changed by an account other than SYSTEM and the Administrators",
                   f"BAD {profile} may be changed by an account other than SYSTEM and the Administrators"]


@needs_powershell
def test_the_new_key_is_made_with_its_reader_and_never_carries_the_folders(tmp_path):
    """L3: a rebuild's Write-ArkVmFile -Reader makes agent.key new with SYSTEM's and the Administrators' full
    control and the daily account's read alone, protected, nothing inherited from the VM's folder (here the test's
    own, which lets this account do anything); the build's seed has the key file made so, empty, before Python
    writes into it, and a write the way Python writes it keeps those permissions."""
    vm = tmp_path / "vm"
    vm.mkdir()
    key = vm / "agent.key"
    key.write_bytes(b"the old key\n")
    me = "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"
    rules = ("'SDDL ' + [IO.File]::GetAccessControl('{0}').GetSecurityDescriptorSddlForm('Access'); 'INHERITED ' + "
             "@([IO.File]::GetAccessControl('{0}').GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | Where-Object {{ $_.IsInherited }}).Count; ")
    out = ps(f"$C = [pscustomobject]@{{ vm_dir = '{vm}'; agent_key = '{key}' }}; "
             f"Write-ArkVmFile $C $C.agent_key ([Text.Encoding]::ASCII.GetBytes('the new key')) '{OTHER}'; " + rules.format(key)
             + f"$s = [IO.File]::GetAccessControl('{key}'); $s.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new("
             f"[Security.Principal.SecurityIdentifier]::new({me}), 'FullControl', 'Allow')); [IO.File]::SetAccessControl('{key}', $s)")
    sddl = next(o for o in out if o.startswith("SDDL ")).split(" ", 1)[1]
    assert sddl.startswith("D:P") and sorted(re.findall(r"\([^)]*\)", sddl)) == sorted(
        ["(A;;FA;;;SY)", "(A;;FA;;;BA)", f"(A;;0x1200a9;;;{OTHER})"]) and "INHERITED 0" in out
    assert key.read_bytes() == b"the new key"
    # Made with its permissions, then written the way Python writes (open "wb"): the permissions stay.
    made = vm / "made.key"
    out = ps(f"$s = [Security.AccessControl.FileSecurity]::new(); "
             f"$s.SetSecurityDescriptorSddlForm('D:PAI(A;;FA;;;' + {me} + ')(A;;0x1200a9;;;{OTHER})'); "
             f"$f = New-ArkFileWithSecurity '{made}' $s; $f.Dispose(); " + rules.format(made)
             + f"Attempt {{ $f = New-ArkFileWithSecurity '{made}' $s; $f.Dispose(); 'TAKEN' }}")
    before = next(o for o in out if o.startswith("SDDL ")).split(" ", 1)[1]
    assert f"(A;;0x1200a9;;;{OTHER})" in before and "INHERITED 0" in out and "TAKEN" not in out and out[-1].startswith("REFUSED:")
    made.write_bytes(b"a key written by Python\n")
    after = ps(rules.format(made))
    assert after[0].split(" ", 1)[1] == before and after[1] == "INHERITED 0" and made.read_bytes() == b"a key written by Python\n"
    seed = COMMON.read_text(encoding="ascii")
    seed = seed[seed.index("function New-SeedIso"):seed.index("function Save-ArkBuildSettings")]
    assert seed.index("if ($Reader) { Write-ArkVmFile $C $C.agent_key ([byte[]]@()) $Reader }") < seed.index("& $Python -I -c")


@needs_powershell
def test_no_tests_powershell_names_this_machines_programdata(tmp_path, monkeypatch):
    """L5: the scripts ask for <ProgramData> in one place (Get-ArkProgramData). Under the tests' guard (guard.ps1,
    GUARD_PRELUDE) it answers the test's own folder, which the root conftest.py names for every test; a test's
    PowerShell without the guard that asks for it stops (so its test fails) instead of naming this machine's;
    guard.ps1 without that folder runs nothing."""
    import os

    assert os.environ["PDA_TEST_PROGRAM_DATA"] == config.program_data()
    text = "\n".join(p.read_text(encoding="ascii") for p in VM.glob("*.ps1"))
    assert text.count("CommonApplicationData") == 1
    fn = COMMON.read_text(encoding="ascii")
    fn = fn[fn.index("function Get-ArkProgramData"):fn.index("function Get-ArkTaskRoot")]
    assert "GetFolderPath('CommonApplicationData')" in fn and "return [IO.Path]::Combine((Get-ArkProgramData), 'pda-action-agent')" in text
    assert ps("Get-ArkTaskRoot") == [str(Path(config.program_data()) / "pda-action-agent")]
    bare = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                           f". '{COMMON}'; try {{ Get-ArkTaskRoot }} catch {{ 'STOPPED ' + $_.Exception.Message }}"],
                          capture_output=True, text=True, timeout=120)
    assert bare.stdout.strip() == "STOPPED a test's PowerShell asked for this machine's ProgramData without the tests' guard: stopped"
    monkeypatch.delenv("PDA_TEST_PROGRAM_DATA")
    done = powershell("-Mode", "run", "-Scripts", str(COMMON), "-Target", str(REGISTER), "-TargetArgs", "-WhatIf|$true")
    assert done.returncode == 96 and done.stdout.strip() == "GUARD:no-program-data"


@needs_powershell
def test_hyper_vs_vm_accounts_pass_on_the_vms_own_folders_alone(tmp_path):
    """L6: a made-up per-VM account (S-1-5-83-...) with full control passes Get-ArkUntrusted -Vm and is refused
    without it; Test-ArkVmFolder says which folders are the VM's: the VM's folder and what is in it, never the
    tasks' copy in it (the default layout) or a folder above. On real folders: such an entry on a folder in the
    VM's folder lets the delete helper go on; on the task folder it stops it (the tasks' copy)."""
    root = tmp_path / "pd" / "pda-action-agent"
    vm = root / "made-up-agent-vm"
    task = vm / "task"
    (vm / "Virtual Machines").mkdir(parents=True)
    task.mkdir()
    for name in ("vm.ps1", "config.json"):
        (task / name).write_text("made up", encoding="ascii")
    (vm / "Virtual Machines" / "x.vmcx").write_text("made up", encoding="ascii")
    c = f"$C = [pscustomobject]@{{ vm_dir = '{vm}'; vm_files = '{vm / 'Virtual Machines'}'; task_dir = '{task}' }}; "
    vmsid = "S-1-5-83-1-111-222-333-444"
    out = ps(c + f"$a = New-ArkFolderAcl; $a.SetOwner([Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')); $a.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new('{vmsid}'), 'FullControl', 'Allow')); "
             "'PLAIN ' + @(Get-ArkUntrusted $a @('S-1-5-18', 'S-1-5-32-544')).Count; 'VM ' + @(Get-ArkUntrusted $a @('S-1-5-18', 'S-1-5-32-544') -Vm).Count; "
             + "".join(f"'{label} ' + (Test-ArkVmFolder $C '{path}'); " for label, path in
                       (("vm_dir", vm), ("in_vm", vm / "Virtual Machines"), ("task", task), ("in_task", task / "x"), ("above", root),
                        ("beside", tmp_path / "pd" / "made-up-agent-vm2"))))
    assert out == ["PLAIN 1", "VM 0", "vm_dir True", "in_vm True", "task False", "in_task False", "above False", "beside False"]
    grant = (f"$s = [IO.Directory]::GetAccessControl('{{0}}'); $s.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new("
             f"[Security.Principal.SecurityIdentifier]::new('{vmsid}'), 'Modify', 'ContainerInherit, ObjectInherit', 'None', 'Allow')); "
             "[IO.Directory]::SetAccessControl('{0}', $s); ")
    out = ps(c + grant.format(vm / "Virtual Machines") + grant.format(task)
             + "Attempt { Remove-ArkPath $C $C.vm_files -Only '^x\\.vmcx$'; 'REMOVED' }; "
             + f"Attempt {{ Remove-ArkPath $C '{task / 'vm.ps1'}' -File; 'REMOVED' }}")
    assert out[0] == "REMOVED" and not (vm / "Virtual Machines").exists()
    assert out[1].startswith(f"REFUSED: {task} may be changed by an account other than SYSTEM and the Administrators ({vmsid}")
    assert (task / "vm.ps1").exists()


@needs_powershell
def test_the_tasks_copy_is_removed_whatever_disk_the_vms_folder_is_on(tmp_path):
    """The fourth fix round: with the VM's folder on another disk (not above the tasks' copy), writing a task file
    and removing the copy go through the delete helper from the copy's own <vm_name> folder, the folders above it
    asked the same; before, the helper refused anything outside vm_dir, so registering with such a vm_dir stopped."""
    root = tmp_path / "pd" / "pda-action-agent"
    task = root / "made-up-agent-vm" / "task"
    task.mkdir(parents=True)
    (task / "vm.ps1").write_text("the old copy", encoding="ascii")
    (task / "config.json").write_text("{}", encoding="ascii")
    c = f"$C = [pscustomobject]@{{ vm_dir = 'D:\\made-up\\vms\\agent'; vm_name = 'made-up-agent-vm'; task_dir = '{task}' }}; "
    out = ps(c + "Write-ArkTaskFile $C 'vm.ps1' ([Text.Encoding]::ASCII.GetBytes('the new copy')); 'WRITTEN'; "
             "Attempt { Remove-ArkPath $C $C.task_dir -Only $script:TaskFiles; 'REMOVED' }")
    assert out == ["WRITTEN", "REMOVED"] and not task.exists() and (root / "made-up-agent-vm").exists()


# Round 2 of the whole-system review, infrastructure M2 (DR-91): the administrator's copy's .venv installs, elevated,
# a hashed lock of exactly what the elevated commands import beyond the standard library (PyYAML), and the scripts
# refuse a .venv holding anything else.
REPO = VM.parents[1]


def _lock_block(text: str, name: str) -> str:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}=="))
    end = next((i for i in range(start + 1, len(lines)) if lines[i] and not lines[i].startswith(" ")), len(lines))
    return "\n".join(lines[start:end])


def test_the_admin_lock_is_pyyaml_alone_with_the_main_locks_hashes():
    admin = (REPO / "requirements-admin.lock").read_text(encoding="ascii")
    pins = re.findall(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==", admin, re.M)
    assert pins == ["PyYAML"]
    assert _lock_block(admin, "PyYAML") == _lock_block((REPO / "requirements.lock").read_text(encoding="utf-8"), "PyYAML")
    assert admin.count("--hash=sha256:") >= 2
    readme = (REPO / "action_agent" / "README.md").read_text(encoding="utf-8")
    command = 'python.exe" -m pip install --require-hashes --no-deps --only-binary :all: -r "$src\\requirements-admin.lock"'
    assert readme.count(command) == 2, "(b) and each update"
    assert 'pip install -r "$src\\requirements.txt"' not in readme


def test_the_elevated_commands_import_the_standard_library_and_pyyaml_alone():
    """What build.ps1 and vm.ps1 run elevated (check-sums, boot-iso, seed, through pda.settings), imported in a
    Python started as they start it (-I, the copy's root appended): nothing beyond the standard library but the
    copy's own packages and PyYAML (whose compiled part brings Cython's runtime module). PyYAML is imported where
    pda.settings first reads YAML (pda.lazy_yaml, DR-308), so the run touches it as a settings read would."""
    code = ("import sys; sys.path.append(sys.argv[1]); before = set(sys.modules); "
            "import action_agent.__main__, action_agent.config, action_agent.seed, action_agent.pgp, action_agent.bootiso; "
            "import pda.lazy_yaml; pda.lazy_yaml.yaml.safe_load; "
            "print(' '.join(sorted({m.split('.')[0] for m in set(sys.modules) - before} - set(sys.stdlib_module_names))))")
    done = subprocess.run([sys.executable, "-I", "-c", code, str(REPO)], capture_output=True, text=True, timeout=60, check=True)
    found = set(done.stdout.split())
    assert {"action_agent", "pda", "yaml"} <= found
    assert {m for m in found if not m.startswith("_cython_")} <= {"action_agent", "pda", "yaml", "_yaml", "cython_runtime"}, found


def _venv(tmp_path: Path, *, extra=(), system="false", lock=True, version="6.0.3") -> tuple[Path, Path]:
    """A made-up copy's root (its requirements-admin.lock) and .venv: pip and PyYAML as the lock installs them."""
    root = tmp_path / "copy"
    site = root / ".venv" / "Lib" / "site-packages"
    (root / ".venv" / "Scripts").mkdir(parents=True)
    site.mkdir(parents=True)
    (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"made up")
    (root / ".venv" / "pyvenv.cfg").write_text(f"home = {tmp_path}\ninclude-system-site-packages = {system}\n", encoding="ascii")
    if lock:
        shutil.copyfile(REPO / "requirements-admin.lock", root / "requirements-admin.lock")
    for name in ("yaml", "_yaml", "pip", "pip-25.0.1.dist-info", f"pyyaml-{version}.dist-info"):
        (site / name).mkdir()
    (site / f"pyyaml-{version}.dist-info" / "top_level.txt").write_text("_yaml\nyaml\n", encoding="ascii")
    for name in extra:
        if name.endswith(".pth"):
            (site / name).write_text("import os\n", encoding="ascii")
        else:
            (site / name).mkdir()
    return root, root / ".venv" / "Scripts" / "python.exe"


@needs_powershell
def test_the_copys_python_may_hold_only_what_the_admin_lock_names(tmp_path):
    cases = {
        "as installed": ({}, 0, ""),
        "a .pth file": ({"extra": ("distutils-precedence.pth",)}, 1, "distutils-precedence.pth"),
        "an action_agent among the packages": ({"extra": ("action_agent",)}, 1, "action_agent"),
        "a pda among the packages": ({"extra": ("pda",)}, 1, "pda"),
        "the requirements.txt of before": ({"extra": ("psycopg", "mcp", "uvicorn")}, 3, "psycopg"),
        "another PyYAML (and so its yaml, _yaml)": ({"version": "5.4.1"}, 3, "pyyaml-5.4.1.dist-info"),
        "the system's packages too": ({"system": "true"}, 1, "include-system-site-packages = true"),
        "no lock": ({"lock": False}, 1, "requirements-admin.lock could not be read"),
    }
    for name, (kw, count, word) in cases.items():
        root, python = _venv(tmp_path / re.sub(r"\W", "_", name), **kw)
        out = _with_block(tmp_path, f"$bad = @(Get-ArkSitePackagesProblems '{python}' '{root}'); 'COUNT ' + $bad.Count; $bad | ForEach-Object {{ 'BAD ' + $_ }}")
        assert out[0] == f"COUNT {count}", (name, out)
        if word:
            assert any(word in line for line in out[1:]), (name, out)
        if count and "lock" not in kw and "system" not in kw:
            assert all("make the copy's virtual environment again" in line for line in out[1:]), (name, out)


def test_build_and_a_rebuild_by_hand_refuse_a_venv_the_lock_does_not_name():
    assert ("$bad = @($bad) + @(Get-ArkSitePackagesProblems $Python ([IO.Path]::GetFullPath([IO.Path]::Combine($PSScriptRoot, '..', '..'))))"
            in BUILD.read_text(encoding="ascii"))
    v = VMPS.read_text(encoding="ascii")
    assert "if ($packages.Count) { $bad = @($bad) + @(Get-ArkSitePackagesProblems ([IO.Path]::GetFullPath($Python))" in v
    for path in (BUILD, VMPS):
        text = path.read_text(encoding="ascii")
        assert text.index("+ @(Get-ArkSitePackagesProblems ") < text.index("Import-ArkSystemModules @("), path.name
    # The copy's root stays after the standard library and the packages on the path (a site-packages action_agent or
    # pda is refused instead): putting it first could let a file of the copy's root shadow a standard module.
    assert "sys.path.append(sys.argv.pop(1))" in (VM / "common.ps1").read_text(encoding="ascii")
