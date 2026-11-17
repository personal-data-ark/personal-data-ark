"""register.ps1 and the tasks' side of vm.ps1 (Part J3, DR-64), without Task Scheduler, Hyper-V or an
administrator: the syntax tree (the principal SYSTEM, fixed arguments, the security descriptor letting
the user read and run alone, every task cmdlet inside Invoke-Change or Read-State); register.ps1 -WhatIf
under the guard (each step printed, none run); the registration with Task Scheduler's cmdlets replaced
by recording functions; the task folder's and the staged seed's checks, the result file and the seed's
writes on made-up folders in the test's own temporary folder. What only the user's elevated run proves
(Task Scheduler taking the tasks and their descriptor, the folder's owner and ACL, the user's right to
run them, a rebuild by SYSTEM) is in action_agent/README.md, step 8."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from action_agent import config, tasks
from action_agent.tests.test_scripts import GUARD_PRELUDE, POWERSHELL, SCRIPTS, VM, _blocks, _elevated, needs_powershell, powershell
from action_agent.tests.test_tasks import KEY, made_up_iso, manifest

COMMON, TASKS, VMPS, REGISTER = (VM / n for n in ("common.ps1", "tasks.ps1", "vm.ps1", "register.ps1"))
# Windows' own System folder, as Windows names it (the tasks' executable is in it: the third review, M1).
SYSTEM32 = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32").lower() if sys.platform != "win32" else ""
if sys.platform == "win32":
    import ctypes

    _found = ctypes.create_unicode_buffer(1024)
    ctypes.windll.shell32.SHGetFolderPathW(None, 0x25, None, 0, _found)              # CSIDL_SYSTEM
    SYSTEM32 = _found.value.lower()
USER = "S-1-5-21-1000000001-1000000002-1000000003-1001"       # a made-up account
PLAN_SDDL = f"O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;{USER})"


def ps(body: str, *, timeout: float = 120) -> list[str]:
    """`body` after common.ps1 and tasks.ps1, not elevated; its output lines."""
    script = (GUARD_PRELUDE + f". '{COMMON}'; . '{TASKS}'; "
              "function Attempt([scriptblock]$Do) { try { & $Do } catch { 'REFUSED: ' + $_.Exception.Message } }; " + body)
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                          timeout=timeout)
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip().splitlines()


def _config_file(tmp_path: Path, c) -> Path:
    path = tmp_path / "config.json"
    path.write_text(config.as_json(c), encoding="utf-8")
    return path


def _load(path: Path) -> str:
    return f"$C = [IO.File]::ReadAllText('{path}') | ConvertFrom-Json; "


def test_the_task_scripts_say_what_runs_as_whom():
    """The syntax as text: the principal SYSTEM as a service account at the highest level, one run at a
    time, no trigger, the descriptor's plan, a copy run with fixed arguments; a task's run of vm.ps1 reads
    its settings from the copy (never Python), checks the staged seed before anything of the VM goes, and
    installs it instead of rendering one."""
    t = TASKS.read_text(encoding="ascii")
    assert "New-ScheduledTaskPrincipal -UserId $script:SystemSid -LogonType ServiceAccount -RunLevel Highest" in t
    assert "$script:SystemSid = 'S-1-5-18'" in t and "-MultipleInstances IgnoreNew" in t
    assert 'sddl      = "O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;$UserSid)"' in t
    assert '-File `"$copy`" -Action $action -Task' in t and "$(Arg" not in t.replace("'\\$\\(Arg'", "")
    (register,) = _blocks(t, "function Register-ArkTasks")
    assert "-Trigger" not in register and "Set-ArkTaskSecurity $s" in register
    v = VMPS.read_text(encoding="ascii")
    task_branch = v[v.index("if ($Task) {"):v.index("} else {", v.index("if ($Task) {"))]
    assert "Get-ArkTaskConfig" in task_branch and "Python" not in task_branch
    assert v.index("$seed = Test-StagedSeed $C") < v.index('Invoke-Change "turn $($C.vm_name) off and remove it')
    assert "if ($Task) { Install-StagedSeed $C $seed }\n        else {" in v and "New-SeedIso $C $Python $settings" in v
    c = COMMON.read_text(encoding="ascii")
    for name in ("Get-ArkTaskConfig", "Test-StagedSeed", "Install-StagedSeed", "Write-ArkTaskResult", "Read-StagedFile"):
        (block,) = _blocks(c, f"function {name}")
        assert "Python" not in block and "$script:Repo" not in block, name


@needs_powershell
def test_every_task_cmdlet_is_wrapped():
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    calls = [line.split(":")[1:] for line in found.stdout.splitlines() if line.startswith("CALL:")]
    scheduled = [(f, n, w, g) for f, n, w, g in calls if "ScheduledTask" in n]
    assert {n for _, n, _, _ in scheduled} >= {"Register-ScheduledTask", "Unregister-ScheduledTask", "Get-ScheduledTask",
                                              "New-ScheduledTaskAction", "New-ScheduledTaskPrincipal"}
    assert {f for f, *_ in scheduled} == {"tasks.ps1"}
    assert [s for s in scheduled if s[2] == "none" and s[3] != "True"] == []
    assert not [c for c in calls if c[0] == "seed.ps1" and c[1] not in ("Join-Path", "Test-Path", "Stop-Here", "Save-CidataIso", "Say")]


def _prepared(c, path: Path) -> dict:
    """A prepared registration made by the prepare step itself, for this account (unelevated; git not asked)."""
    _, data, _ = tasks.prepare_registration(c, path, which=lambda name: None)
    return data


def _register_dry(prepared: Path, *args: str) -> subprocess.CompletedProcess:
    return powershell("-Mode", "run", "-Scripts", "|".join(map(str, SCRIPTS)), "-Target", str(REGISTER),
                      "-TargetArgs", "|".join(["-WhatIf", "$true", "-Prepared", str(prepared), *args]), timeout=180)


@needs_powershell
def test_register_whatif_prints_each_step_and_runs_none(made_up, tmp_path):
    _, c = made_up
    data = _prepared(c, tmp_path / "registration.json")
    done = _register_dry(tmp_path / "registration.json")
    out = done.stdout
    assert done.returncode == 0, out + done.stderr
    guarded = out.split("GUARDED:")[1].splitlines()[0].split(",")
    assert {"Register-ScheduledTask", "New-Object", "Set-Acl"} <= set(guarded) and "New-Item" not in guarded   # folders made locked (L1)
    assert "GUARD:" not in out
    task = f"{config.program_data()}\\pda-action-agent\\made-up-agent-vm\\task"     # the guard's own ProgramData, whatever vm_dir (M2, L5)
    assert config.task_dir(c) == task
    for action in ("State", "Start", "Stop", "Rebuild"):
        assert f"register the task \\pda-action-agent\\made-up-agent-vm-{action.lower()}: SYSTEM runs" in out
        assert f'-File "{task}\\vm.ps1" -Action {action} -Task (it takes no argument; one run at a time' in out
    for line in (f"make {task} and the folders above it: SYSTEM and the Administrators may change them, your daily account only reads them",
                 "your daily account may run it, not change it",
                 f"copy vm.ps1 and common.ps1 into {task}", "Register-ScheduledTask -TaskPath $s.path -TaskName $s.name",
                 "New-ScheduledTaskPrincipal -UserId $script:SystemSid -LogonType ServiceAccount -RunLevel Highest",
                 f"write {task}\\registered.json", "Set-ArkTaskSecurity $s"):
        assert line in out, line
    assert not Path(c.vm_dir).exists()
    # The review of J3, M1: what it would copy is shown against the copy registered now, and nothing is
    # asked (Read-Host would have met the guard). The second review: the prepared file's values and SHA-256
    # shown, the same SHA-256 as the copy's; no git state (git never runs here). The third: a dry run that
    # is not elevated reads nothing of the task folder (here the system's own <ProgramData>), and says so;
    # the executable SYSTEM runs is shown in full, from Windows' own System folder (M1).
    for name in ("vm.ps1", "common.ps1"):
        digest = hashlib.sha256((VM / name).read_bytes()).hexdigest()
        assert (f"  {name}: the copy registered now not read (a dry run not elevated); new SHA-256 {digest}" in out
                and f"SHA-256 of {name} as prepared: {digest}" in out)
    digest = hashlib.sha256(config.as_json(c).encode("utf-8")).hexdigest()
    assert (f"  config.json: the copy registered now not read (a dry run not elevated); new SHA-256 {digest}" in out
            and f"SHA-256 of config.json as prepared: {digest}" in out)
    shell = next(o for o in out.splitlines() if "each task: SYSTEM runs " in o).split("SYSTEM runs ", 1)[1]
    assert shell.lower().startswith(SYSTEM32 + "\\windowspowershell\\v1.0\\powershell.exe -noprofile")
    assert f'-File "{task}\\vm.ps1" -Action <State|Start|Stop|Rebuild> -Task' in shell
    assert f"the tasks are for the account {data['account']['name']} ({data['account']['sid']})" in out
    assert f"its folder {c.vm_dir}; the tasks' copy in {task}" in out and "git" not in out.split("GUARDED:")[1].split("\n", 1)[1]
    assert "dry run (-WhatIf): nothing asked" in out
    assert out.index("as prepared") < out.index("nothing asked") < out.index(f"[dry run] make {task}")


@needs_powershell
def test_register_remove_whatif(made_up, tmp_path):
    _, c = made_up
    _prepared(c, tmp_path / "registration.json")
    done = _register_dry(tmp_path / "registration.json", "-Remove", "$true")
    assert done.returncode == 0 and "GUARD:" not in done.stdout, done.stdout
    assert done.stdout.count("unregister the task \\pda-action-agent\\made-up-agent-vm-") == 4
    assert f"remove {config.program_data()}\\pda-action-agent\\made-up-agent-vm\\task" in done.stdout and "Register-ScheduledTask" not in done.stdout.split("GUARDED:")[1].split("\n", 1)[1]
    # The review of J3, L3: a dry run says what it would do, never that it removed anything.
    assert "removed:" not in done.stdout and "dry run (-WhatIf): nothing was unregistered or removed" in done.stdout
    assert ("it would also list any task in \\pda-action-agent\\ this setup made for another VM name, and leave them "
            "(-All unregisters them too, once you answer yes again)") in done.stdout


@needs_powershell
def test_the_four_tasks_as_data(made_up, tmp_path):
    """The tasks as data; the third review, M1: the executable is Windows PowerShell in Windows' own System
    folder, whatever %SystemRoot% and %windir% say in the window that registers (here a made-up folder)."""
    _, c = made_up
    cfg = _config_file(tmp_path, c)
    fake = tmp_path / "fake-windows"
    out = ps(_load(cfg) + f"$env:SystemRoot = '{fake}'; $env:windir = '{fake}'; @(Get-ArkTaskSpecs $C '{USER}') | ConvertTo-Json -Compress; "
             "Attempt { Get-ArkTaskSpecs $C 'S-1-5-18' }; Attempt { Get-ArkTaskSpecs $C 'S-1-5-32-545' }")
    specs = json.loads(out[0])
    assert [s["name"] for s in specs] == [f"made-up-agent-vm-{a}" for a in ("state", "start", "stop", "rebuild")]
    for s, action in zip(specs, ("State", "Start", "Stop", "Rebuild")):
        assert s["path"] == "\\pda-action-agent\\" and s["sddl"] == PLAN_SDDL
        assert s["execute"].lower() == SYSTEM32 + "\\windowspowershell\\v1.0\\powershell.exe" and str(fake).lower() not in s["execute"].lower()
        assert s["arguments"] == (f'-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "{config.task_dir(c)}\\vm.ps1" '
                                  f"-Action {action} -Task")
        assert s["minutes"] == config.TASK_MINUTES[s["action"]]
    assert out[1].startswith("REFUSED:") and out[2].startswith("REFUSED:")


@needs_powershell
def test_the_descriptor_read_back_is_judged():
    """The user may run a task and change nothing; no one but SYSTEM and the Administrators may change it."""
    cases = [PLAN_SDDL, f"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FRFX;;;{USER})",            # as Task Scheduler may spell it
             f"D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;{USER})", f"D:P(A;;FA;;;SY)(A;;GRGXGW;;;{USER})",
             f"D:P(A;;FA;;;SY)(A;;GRGXWD;;;{USER})", f"D:P(A;;FA;;;SY)(A;;GRGXSD;;;{USER})", f"D:P(A;;FA;;;SY)(A;;GR;;;{USER})",
             PLAN_SDDL + "(A;;GR;;;WD)", PLAN_SDDL + "(A;;GA;;;BU)", "D:NO_ACCESS_CONTROL", "not a descriptor",
             PLAN_SDDL.replace("O:BA", f"O:{USER}"), PLAN_SDDL.replace("O:BA", "O:SY"), PLAN_SDDL.replace("O:BA", "")]
    out = ps("; ".join(f"'' + @(Get-ArkTaskSdProblems '{s}' '{USER}').Count" for s in cases))
    # The review of J3, L5: owned by the user (who could then rewrite the access list) is refused; owned by
    # SYSTEM or the Administrators passes; no owner given back is not judged (Task Scheduler may not say).
    assert out == ["0", "0", "1", "1", "1", "1", "1", "1", "1", "1", "1", "1", "0", "0"]


MOCKS = r"""
$script:Plan = $false
$global:registered = @(); $global:others = @(); $global:calls = New-Object Collections.ArrayList; $global:sd = @{}
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory) [pscustomobject]@{ Execute = $Execute; Arguments = $Argument; WorkingDirectory = $WorkingDirectory } }
function New-ScheduledTaskPrincipal { param($UserId, $LogonType, $RunLevel) [pscustomobject]@{ UserId = $UserId; LogonType = $LogonType; RunLevel = $RunLevel } }
function New-ScheduledTaskSettingsSet { param($MultipleInstances, $ExecutionTimeLimit, [switch]$AllowStartIfOnBatteries, [switch]$DontStopIfGoingOnBatteries) [pscustomobject]@{ MultipleInstances = $MultipleInstances; Minutes = $ExecutionTimeLimit.TotalMinutes } }
function Register-ScheduledTask { param($TaskPath, $TaskName, $Action, $Principal, $Settings, $Description, [switch]$Force)
    $global:registered = @($global:registered | Where-Object { $_.TaskName -ne $TaskName }) + @([pscustomobject]@{ TaskPath = $TaskPath; TaskName = $TaskName; Actions = @($Action); Principal = $Principal; Settings = $Settings; Description = $Description; Triggers = @() })
    [void]$global:calls.Add("register $TaskName") }
function Get-ScheduledTask { @($global:registered) + @($global:others) }
function Unregister-ScheduledTask { param($TaskPath, $TaskName, $Confirm) [void]$global:calls.Add("unregister $TaskName") }
function Set-ArkTaskSecurity($Spec) { $global:sd[$Spec.name] = $Spec.sddl; [void]$global:calls.Add("descriptor $($Spec.name)") }
function Get-ArkTaskSecurity($Spec) { $global:sd[$Spec.name] }
"""


@needs_powershell
def test_the_registration_with_task_schedulers_cmdlets_replaced(made_up, tmp_path):
    _, c = made_up
    cfg = _config_file(tmp_path, c)
    body = (_load(cfg) + MOCKS + f"$specs = @(Get-ArkTaskSpecs $C '{USER}'); Register-ArkTasks $C $specs; "
            "'CALLS ' + ($global:calls -join ','); "
            "$global:registered | ForEach-Object { $_ | ConvertTo-Json -Compress -Depth 4 }; "
            f"'CLEAN ' + @(Test-ArkTasks $C $specs '{USER}').Count; "
            "$global:registered[1].Actions[0].Arguments += ' -DryRun'; $global:sd[$specs[2].name] = $specs[2].sddl + '(A;;GA;;;WD)'; "
            f"'CHANGED ' + (@(Test-ArkTasks $C $specs '{USER}') -join ' | '); "
            "$global:registered[3].Description = 'someone else''s'; $global:calls.Clear(); Unregister-ArkTasks $C $specs; "
            "'UNREGISTERED ' + ($global:calls -join ',')")
    out = ps(body)
    calls = next(line for line in out if line.startswith("CALLS ")).split(" ", 1)[1].split(",")
    names = [f"made-up-agent-vm-{a}" for a in ("state", "start", "stop", "rebuild")]
    assert calls == [x for n in names for x in (f"register {n}", f"descriptor {n}")]
    registered = [json.loads(line) for line in out if line.startswith("{")]
    assert [r["TaskName"] for r in registered] == names
    for r in registered:
        assert r["TaskPath"] == "\\pda-action-agent\\" and r["Description"] == c.marker
        assert r["Principal"] == {"UserId": "S-1-5-18", "LogonType": "ServiceAccount", "RunLevel": "Highest"}
        assert r["Settings"]["MultipleInstances"] == "IgnoreNew" and r["Actions"][0]["WorkingDirectory"] == config.task_dir(c)
        assert r["Actions"][0]["Arguments"].endswith(" -Task") and r["Triggers"] == []
    assert "CLEAN 0" in out
    changed = next(line for line in out if line.startswith("CHANGED "))
    assert "made-up-agent-vm-start: its command is not the one registered" in changed and "it grants S-1-1-0" in changed
    assert next(line for line in out if line.startswith("UNREGISTERED ")) == (
        "UNREGISTERED unregister made-up-agent-vm-state,unregister made-up-agent-vm-start,unregister made-up-agent-vm-stop")


@needs_powershell
def test_a_task_of_that_name_this_setup_did_not_make_stops_the_registration(made_up, tmp_path):
    _, c = made_up
    cfg = _config_file(tmp_path, c)
    body = (_load(cfg) + MOCKS + "$global:others = @([pscustomobject]@{ TaskPath = '\\pda-action-agent\\'; "
            "TaskName = 'made-up-agent-vm-start'; Description = 'a task of someone else' }); "
            f"$specs = @(Get-ArkTaskSpecs $C '{USER}'); Register-ArkTasks $C $specs; 'NOT REACHED'")
    script = GUARD_PRELUDE + f". '{COMMON}'; . '{TASKS}'; " + body
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                          timeout=120)
    assert done.returncode == 1 and "STOPPED: a task \\pda-action-agent\\made-up-agent-vm-start is there" in done.stdout
    assert "NOT REACHED" not in done.stdout and "register made-up-agent-vm-start" not in done.stdout


@needs_powershell
def test_remove_takes_the_prepared_vms_tasks_and_lists_the_others(made_up, tmp_path):
    r"""The second review of J3, L-d: -Remove unregisters the tasks of the VM the prepared settings name
    (their marker); tasks this setup made for another VM name (another Ark setup, or an earlier vm_name)
    are listed and left, unless -All, which asks again (yes takes them, anything else leaves them); a
    foreign task of the settings' own name is left; a copy outside these settings' task folder is named,
    not touched."""
    _, c = made_up
    cfg = _config_file(tmp_path, c)
    old = c.marker.replace(c.vm_name, "older-agent-vm").replace("'", "''")
    mine = c.marker.replace("'", "''")
    others = ("$global:others = @("
              f"[pscustomobject]@{{ TaskPath = '\\pda-action-agent\\'; TaskName = 'made-up-agent-vm-start'; Description = '{mine}'; Actions = @() }}, "
              f"[pscustomobject]@{{ TaskPath = '\\pda-action-agent\\'; TaskName = 'made-up-agent-vm-stop'; Description = '{mine}'; Actions = @() }}, "
              f"[pscustomobject]@{{ TaskPath = '\\pda-action-agent\\'; TaskName = 'older-agent-vm-start'; Description = '{old}'; "
              "Actions = @([pscustomobject]@{ Arguments = '-File \"D:\\elsewhere\\task\\vm.ps1\" -Action Start -Task' }) }, "
              f"[pscustomobject]@{{ TaskPath = '\\pda-action-agent\\'; TaskName = 'older-agent-vm-stop'; Description = '{old}'; Actions = @() }}, "
              f"[pscustomobject]@{{ TaskPath = '\\other\\'; TaskName = 'older-agent-vm-state'; Description = '{old}'; Actions = @() }}, "
              "[pscustomobject]@{ TaskPath = '\\pda-action-agent\\'; TaskName = 'made-up-agent-vm-rebuild'; Description = 'someone else''s'; Actions = @() }); ")
    body = (_load(cfg) + MOCKS + others + f"$specs = @(Get-ArkTaskSpecs $C '{USER}'); "
            "function Read-ArkAnswer($q) { $global:asked += 1; $global:answer }; $global:asked = 0; "
            "Unregister-ArkMarkedTasks $C $specs; 'CALLS ' + ($global:calls -join ','); 'ASKED ' + $global:asked; "
            "$global:calls.Clear(); $global:answer = 'no'; Unregister-ArkMarkedTasks $C $specs -All; 'CALLS ' + ($global:calls -join ','); 'ASKED ' + $global:asked; "
            "$global:calls.Clear(); $global:answer = 'yes'; Unregister-ArkMarkedTasks $C $specs -All; 'CALLS ' + ($global:calls -join ','); 'ASKED ' + $global:asked")
    out = ps(body)
    calls = [o for o in out if o.startswith("CALLS ") or o.startswith("ASKED ")]
    assert calls == ["CALLS unregister made-up-agent-vm-start,unregister made-up-agent-vm-stop", "ASKED 0",
                     "CALLS unregister made-up-agent-vm-start,unregister made-up-agent-vm-stop", "ASKED 1",
                     "CALLS unregister made-up-agent-vm-start,unregister made-up-agent-vm-stop,unregister older-agent-vm-start,"
                     "unregister older-agent-vm-stop", "ASKED 2"]
    assert "[action agent VM] found in \\pda-action-agent\\, for the VM made-up-agent-vm: made-up-agent-vm-start, made-up-agent-vm-stop" in out
    assert any("made by this setup for other VM names (another Ark setup, or settings changed since): older-agent-vm-start, "
               "older-agent-vm-stop" in o for o in out)
    assert any("left: -Remove takes away the tasks of the prepared settings' VM alone" in o for o in out)
    assert any("left: older-agent-vm-start, older-agent-vm-stop" in o for o in out)
    assert any("its copy in D:\\elsewhere\\task is not these settings' task folder, so it is left" in o for o in out)
    assert any("left the task \\pda-action-agent\\made-up-agent-vm-rebuild: register.ps1 did not make it" in o for o in out)


OPEN_RAW = ("Add-Type -Namespace Probe -Name Raw -MemberDefinition '[DllImport(\"kernel32.dll\", SetLastError=true, "
            "CharSet=CharSet.Unicode)] public static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFileW(string n, uint a, "
            "uint s, System.IntPtr sec, uint d, uint f, System.IntPtr t);'; ")
# In the test, run.lock's permissions name this account too (unelevated, it is neither SYSTEM nor an
# Administrator, which alone may open the real lock): a "run" here is this account's.
LOCK_FOR_ME = ("function New-ArkLockSecurity { $s = [Security.AccessControl.FileSecurity]::new(); $s.SetAccessRuleProtection($true, $false); "
               "foreach ($sid in @('S-1-5-18', 'S-1-5-32-544', [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)) { "
               "$s.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new($sid), 'FullControl', 'Allow')) }; $s }; ")


@needs_powershell
def test_one_task_run_at_a_time_whatever_its_action(tmp_path):
    """The review of J3, L5: a task's run holds run.lock in the task folder for the whole run; a second
    run (another action) finds it held and writes busy. The second review, L-a (its probe_lock.ps1): the
    file stays after a run (never deleted on close), so an attribute-only handle another account holds
    (which no sharing rule weighs) leaves nothing pending: the next run takes the lock while that handle is
    still open, never an error; a handle that reads the file (possible only before the lock's own
    permissions are set) gives busy, not an error, and the run goes once it is closed."""
    lock = tmp_path / "run.lock"
    lock.write_text("left by a power loss")
    out = ps(OPEN_RAW + LOCK_FOR_ME +
             f"$a = Enter-ArkRunLock '{tmp_path}'; 'LEFTOVER TAKEN ' + [bool]$a; $b = Enter-ArkRunLock '{tmp_path}'; 'SECOND BUSY ' + ($null -eq $b); "
             f"$attr = [Probe.Raw]::CreateFileW('{lock}', 0x80, 7, [IntPtr]::Zero, 3, 0, [IntPtr]::Zero); 'ATTR OPEN ' + (-not $attr.IsInvalid); "
             f"$a.Dispose(); 'STAYS ' + (Test-Path '{lock}'); "
             f"try {{ $c = Enter-ArkRunLock '{tmp_path}'; 'NEXT TAKEN ' + [bool]$c; $c.Dispose() }} catch {{ 'NEXT THREW ' + $_.Exception.GetType().Name }}; "
             "$attr.Dispose(); "
             f"$reader = [IO.File]::Open('{lock}', 'Open', 'Read', 'ReadWrite, Delete'); "
             f"try {{ $d = Enter-ArkRunLock '{tmp_path}'; 'READER BUSY ' + ($null -eq $d) }} catch {{ 'READER THREW ' + $_.Exception.GetType().Name }}; "
             f"$reader.Dispose(); $e = Enter-ArkRunLock '{tmp_path}'; 'AFTER READER TAKEN ' + [bool]$e; $e.Dispose()")
    assert out == ["LEFTOVER TAKEN True", "SECOND BUSY True", "ATTR OPEN True", "STAYS True", "NEXT TAKEN True",
                   "READER BUSY True", "AFTER READER TAKEN True"]
    v = VMPS.read_text(encoding="ascii")
    branch = v[v.index("if ($Task) {"):v.index("} else {", v.index("if ($Task) {"))]
    assert branch.index("Enter-ArkRunLock $script:Here") < branch.index("Write-ArkTaskResult 'running'")
    assert "if (-not $script:RunLock) { Stop-Here 'another of the VM''s tasks is under way: nothing done' 'busy' }" in branch
    assert "run\\.lock" in TASKS.read_text(encoding="ascii")
    (enter,) = _blocks(COMMON.read_text(encoding="ascii"), "function Enter-ArkRunLock")
    assert "DeleteOnClose" not in enter and "catch {" in enter and "catch [" not in enter


@needs_powershell
def test_the_run_lock_is_systems_and_the_administrators_alone(tmp_path):
    """run.lock as the task makes it: protected (nothing inherited from the folder the daily account may
    read), SYSTEM and the Administrators alone; this account (here not elevated, as the daily account
    is) cannot open it again, and that reads as busy, never an error."""
    out = ps(f"$a = Enter-ArkRunLock '{tmp_path}'; 'MADE ' + [bool]$a; $a.Dispose(); "
             f"$acl = Get-Acl -LiteralPath '{tmp_path / 'run.lock'}'; 'PROTECTED ' + $acl.AreAccessRulesProtected; "
             "'RULES ' + ((@($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object { $_.IdentityReference.Value }) | Sort-Object) -join ','); "
             f"try {{ $b = Enter-ArkRunLock '{tmp_path}'; 'AGAIN ' + ($null -eq $b) }} catch {{ 'THREW' }}")
    assert out[:3] == ["MADE True", "PROTECTED True", "RULES S-1-5-18,S-1-5-32-544"]
    if not _elevated():
        assert out[3] == "AGAIN True"


def _changes(tmp_path: Path, body: str) -> list[str]:
    task = tmp_path / "task"
    return ps(f"$C = [pscustomobject]@{{ task_dir = '{task}' }}; " + body)


@needs_powershell
def test_register_shows_what_changes_against_the_copy_registered_now(tmp_path):
    """The review of J3, M1: per file, the SHA-256 registered now and new, lines added and removed for a
    re-registration, the scripts' changed lines with -ShowDiff (control characters made harmless)."""
    task = tmp_path / "task"
    task.mkdir()
    (task / "vm.ps1").write_bytes(b"one\r\ntwo\r\nthree\r\nfour\r\n")
    (task / "common.ps1").write_bytes(b"same\n")
    new_vm = b"one\nTWO\nthree\nfour\nfive\x1b[2J\n"
    copy = ("$copy = [ordered]@{ 'vm.ps1' = [Text.Encoding]::UTF8.GetBytes(\"one`nTWO`nthree`nfour`nfive$([char]27)[2J`n\"); "
            "'common.ps1' = [Text.Encoding]::UTF8.GetBytes(\"same`n\"); 'config.json' = [Text.Encoding]::UTF8.GetBytes('{}') }; ")
    out = _changes(tmp_path, copy + "$changed = Show-ArkTaskChanges $C $copy; 'CHANGED ' + ($changed -join ','); "
                   "'---'; [void](Show-ArkTaskChanges $C $copy -ShowDiff)")
    old_hash = hashlib.sha256((task / "vm.ps1").read_bytes()).hexdigest()
    assert (f"[action agent VM]   vm.ps1: CHANGED, 2 lines added and 1 removed; SHA-256 registered now {old_hash}, "
            f"new {hashlib.sha256(new_vm).hexdigest()}") in out
    assert f"[action agent VM]   common.ps1: unchanged (SHA-256 {hashlib.sha256(b'same' + bytes([10])).hexdigest()})" in out
    assert f"[action agent VM]   config.json: none registered now; new SHA-256 {hashlib.sha256(b'{}').hexdigest()}" in out
    assert "CHANGED vm.ps1,config.json" in out
    shown = out[out.index("---"):]
    assert [line.strip() for line in shown if line.startswith("      ")] == ["-two", "+TWO", "+five?[2J"]
    assert not any("\x1b" in line for line in out)


@needs_powershell
def test_the_line_diff_is_in_order():
    out = ps("(Get-ArkLineDiff @('a','b','c','d','e') @('a','x','c','e','f')) -join '|'; "
             "$script:DiffCells = 1; (Get-ArkLineDiff @('a','b','c') @('a','x','y','c')) -join '|'")
    assert out == ["-b|+x|-d|+f", "-b|+x|+y"]


@needs_powershell
def test_register_asks_before_it_copies_and_takes_yes_alone():
    """The confirmation (the answer replaced): yes goes on, anything else or no answer stops; -Yes asks
    nothing; -WhatIf asks nothing. register.ps1 shows the change and asks before the task folder is made
    or anything copied, and copies the very bytes it showed."""
    body = ("$script:asked = 0; function Read-ArkAnswer($q) { $script:asked++; $script:question = $q; $script:answer }; "
            "foreach ($a in @('yes', 'YES ', 'y', 'no', '', 'sure')) { $script:answer = $a; 'ANSWER ' + $a.Trim() + ' ' + (Confirm-ArkRegistration @('vm.ps1')) }; "
            "'QUESTION ' + $script:question; "
            "function Read-ArkAnswer($q) { throw 'no window to ask in' }; 'NOWINDOW ' + (Confirm-ArkRegistration @()); "
            "$script:asked = 0; function Read-ArkAnswer($q) { $script:asked++; 'yes' }; "
            "'YES ' + (Confirm-ArkRegistration @('vm.ps1') -Yes) + ' ' + $script:asked; "
            "$script:Plan = $true; 'WHATIF ' + (Confirm-ArkRegistration @('vm.ps1')) + ' ' + $script:asked")
    out = ps(body)
    answers = [o for o in out if o.startswith("ANSWER ")]
    assert answers == ["ANSWER yes True", "ANSWER YES True", "ANSWER y True", "ANSWER no False", "ANSWER  False", "ANSWER sure False"]
    assert next(o for o in out if o.startswith("QUESTION ")).startswith("QUESTION vm.ps1 change. Are these the SHA-256 register-prepare showed you, from a change you pulled")
    assert "NOWINDOW False" in out and "YES True 0" in out and "WHATIF True 0" in out
    (r,) = _blocks(TASKS.read_text(encoding="ascii"), "function Invoke-ArkRegister")
    order = [r.index(x) for x in ("$P = Read-ArkPrepared (Find-ArkPrepared $User $Prepared)", "Show-ArkPrepared $P",
                                  "$copy = Get-ArkTaskCopy $P", "Show-ArkTaskChanges $C $copy",
                                  "Confirm-ArkRegistration $changed -Yes:$Yes", "Set-ArkTaskFolder $C $P.sid", "Copy-ArkTaskFiles $C $copy")]
    assert order == sorted(order)
    assert "Stop-Here 'not confirmed: nothing copied or registered" in r


@needs_powershell
def test_register_warns_when_the_account_is_still_in_the_groups_fallback():
    """The review of J3, M3: the membership read replaced; a warning naming the command to take the
    account out (never run here), and none when the account is not a member."""
    out = ps(f"function Get-ArkHyperVAdminSids {{ @('S-1-5-21-1-2-3-500', '{USER}') }}; 'WARNED ' + (Write-ArkGroupWarning '{USER}' 'MADE-UP\\daily'); "
             "function Get-ArkHyperVAdminSids { @('S-1-5-21-1-2-3-500') }; 'WARNED ' + (Write-ArkGroupWarning '" + USER + "' 'MADE-UP\\daily')")
    assert out[-1] == "WARNED False" and out[-2] == "WARNED True"
    warning = out[0]
    # The second review, M-b: the command names the daily account (which may not be this window's).
    assert 'WARNING: the account MADE-UP\\daily is in "Hyper-V Administrators"' in warning
    assert "Remove-LocalGroupMember -SID S-1-5-32-578 -Member 'MADE-UP\\daily'" in warning and "never changes the group" in warning
    (r,) = _blocks(TASKS.read_text(encoding="ascii"), "function Invoke-ArkRegister")
    assert r.count("Write-ArkGroupWarning $P.sid $P.name") == 2
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    names = {line.split(":")[2] for line in found.stdout.splitlines() if line.startswith("CALL:")}
    assert "Get-LocalGroupMember" in names and not names & {"Add-LocalGroupMember", "Remove-LocalGroupMember"}


def _junction(link: Path, target: Path) -> None:
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)


@needs_powershell
def test_anything_in_the_task_folder_an_administrator_did_not_put_there_is_named(tmp_path):
    """Unelevated, on a made-up folder: every file there is the user's (the test's), so even the copy's
    own names are refused as changeable by an account other than SYSTEM and the Administrators; a name
    this setup does not write, a folder and a link are named too. (That the folder an elevated run makes
    passes, owned by the Administrators, is the user's run to prove.)"""
    task = tmp_path / "task"
    (task / "sub").mkdir(parents=True)
    (task / "vm.ps1").write_text("planted")
    (task / "notes.txt").write_text("x")
    (tmp_path / "elsewhere").mkdir()
    _junction(task / "last-start.json", tmp_path / "elsewhere")
    out = ps(f"$C = [pscustomobject]@{{ task_dir = '{task}' }}; @(Get-ArkTaskItemProblems $C) | Sort-Object")
    assert len(out) == 4
    assert any("last-start.json is a link" in o for o in out) and any("sub is a folder" in o for o in out)
    assert any("notes.txt is not a file this setup writes" in o for o in out) and any(o.startswith("vm.ps1 may be changed by") for o in out)


def _stage(folder: Path, iso: bytes = None, key: bytes = KEY, text: bytes = None) -> None:
    iso = made_up_iso() if iso is None else iso
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "seed.iso").write_bytes(iso)
    (folder / "agent.key").write_bytes(key)
    (folder / "seed.json").write_bytes(manifest(iso, key) if text is None else text)


def _seed_c(staging: Path) -> str:
    return (f"$C = [pscustomobject]@{{ seed_staging = '{staging}'; vm_name = 'made-up-agent-vm'; seed_limits = [pscustomobject]@{{ "
            f"iso_min = {config.SEED_ISO_MIN}; iso_max = {config.SEED_ISO_MAX}; manifest_max = {config.SEED_MANIFEST_MAX}; "
            f"format = '{config.SEED_FORMAT}' }} }}; ")


@needs_powershell
def test_the_task_checks_the_staged_seed_as_the_controller_does(tmp_path):
    """The task's Test-StagedSeed and tasks.check_staged agree: the good seed passes; a wrong hash, a
    wrong size, a non-ISO, a key with another name (a hard link), a staging folder that is a link are
    refused before anything is written."""
    iso = made_up_iso()
    cases = {
        "good": {},
        "hash": {"text": manifest(iso, iso_sha256="0" * 64)},
        "size": {"text": manifest(iso, iso_bytes=len(iso) + 2048)},
        "not-iso": {"iso": b"MZ" + bytes(len(iso) - 2), "text": manifest(b"MZ" + bytes(len(iso) - 2))},
        "volume": {"iso": made_up_iso("OTHER"), "text": manifest(made_up_iso("OTHER"))},
        "key": {"key": b"0" * 70, "text": manifest(iso, b"0" * 70)},
    }
    body = ""
    for name, case in cases.items():
        _stage(tmp_path / name, **case)
        body += f"Attempt {{ {_seed_c(tmp_path / name)} $s = Test-StagedSeed $C; 'OK ' + $s.iso.Length + ' ' + $s.key.Length }}; "
    # A key with another name: a hard link to a file elsewhere.
    _stage(tmp_path / "hardlink")
    (tmp_path / "hardlink" / "agent.key").unlink()
    (tmp_path / "outside.key").write_bytes(KEY)
    subprocess.run(["cmd", "/c", "mklink", "/H", str(tmp_path / "hardlink" / "agent.key"), str(tmp_path / "outside.key")],
                   check=True, capture_output=True)
    body += f"Attempt {{ {_seed_c(tmp_path / 'hardlink')} Test-StagedSeed $C }}; "
    _junction(tmp_path / "linked", tmp_path / "good")
    body += f"Attempt {{ {_seed_c(tmp_path / 'linked')} Test-StagedSeed $C }}; "
    out = ps(body)
    assert out[0] == f"OK {len(iso)} 65"
    assert all(o.startswith("REFUSED: ") for o in out[1:]), out
    assert out[1:] == [f"REFUSED: seed-refused:{w}" for w in ("hash", "hash", "shape", "shape", "size", "link", "link")]
    for name, case in cases.items():           # the controller's own check says the same
        folder = tmp_path / name
        args = ((folder / "seed.iso").read_bytes(), (folder / "agent.key").read_bytes(), (folder / "seed.json").read_bytes())
        if name == "good":
            tasks.check_staged(*args, "made-up-agent-vm")
        else:
            with pytest.raises(tasks.SeedError):
                tasks.check_staged(*args, "made-up-agent-vm")


@needs_powershell
def test_a_link_anywhere_on_the_way_to_a_staged_file_is_refused_and_the_reason_tells_nothing_of_it(tmp_path):
    """The review of J3, L1: a junction at a folder above the staging folder (its probe 1: the <vm>
    folder), the staging folder itself a junction, a hard link, a file swapped in after the folders were
    looked at (a staged file read through a folder that became a junction: Read-StagedFile checks the
    path its open handle is really at), a file the user could not read put in its place: each refused,
    and the words the result file would carry are a fixed word with no size or content of the file."""
    real = tmp_path / "real"
    _stage(real / "seed-staging")
    (tmp_path / "base").mkdir()
    _junction(tmp_path / "base" / "vmlink", real)                       # the <vm> folder a junction
    parent = tmp_path / "base" / "vmlink" / "seed-staging"
    (tmp_path / "leafparent").mkdir()
    _junction(tmp_path / "leafparent" / "seed-staging", real / "seed-staging")     # the staging folder a junction
    swapped = tmp_path / "swapped"
    _stage(swapped / "seed-staging")
    (tmp_path / "secret.txt").write_text("nineteen bytes here")      # a file whose size must not come back
    other = tmp_path / "other" / "seed-staging"
    _stage(other)
    (other / "seed.iso").write_bytes((tmp_path / "secret.txt").read_bytes())
    body = (f"Attempt {{ {_seed_c(parent)} Test-StagedSeed $C | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ {_seed_c(tmp_path / 'leafparent' / 'seed-staging')} Test-StagedSeed $C | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ Test-StagedFolders '{swapped / 'seed-staging'}'; 'FOLDERS PASS' }}; "
            # Between the folders' look and the reads, the staging folder's parent becomes a junction.
            f"Move-Item -LiteralPath '{swapped}' -Destination '{tmp_path / 'moved'}'; "
            f"cmd /c mklink /J \"{swapped}\" \"{tmp_path / 'moved'}\" | Out-Null; "
            f"Attempt {{ Read-StagedFile '{swapped / 'seed-staging' / 'seed.json'}' 4096 | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ {_seed_c(other)} Test-StagedSeed $C | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ Read-StagedFile '{tmp_path / 'moved' / 'seed-staging' / 'seed.iso'}' 100 | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ Read-StagedFile '{tmp_path / 'moved' / 'seed-staging'}' 100 | Out-Null; 'ACCEPTED' }}; "
            f"Attempt {{ Read-StagedFile '{tmp_path / 'nothing-here.json'}' 100 | Out-Null; 'ACCEPTED' }}; "
            "try { throw 'C:\\Users\\someone\\secret.txt is 19 bytes' } catch { 'WORD ' + (Get-SeedWhy $_) }")
    out = ps(body)
    # The second review, L-b: whatever fails before the handle is known to be at its path (a file read
    # through a folder swapped for a junction, a folder where the file should be, no file at all) is one
    # word, so the words never tell whether a fixed-named file is in a folder the user cannot list.
    assert out == ["REFUSED: seed-refused:link", "REFUSED: seed-refused:link", "FOLDERS PASS", "REFUSED: seed-refused:link-or-missing",
                   "REFUSED: seed-refused:size", "REFUSED: seed-refused:size", "REFUSED: seed-refused:link-or-missing",
                   "REFUSED: seed-refused:link-or-missing", "WORD unreadable"], out
    assert not any(ch.isdigit() for line in out for ch in line)


@needs_powershell
def test_a_staged_file_that_is_a_symbolic_link_is_refused(tmp_path):
    staging = tmp_path / "seed-staging"
    _stage(staging)
    (tmp_path / "elsewhere.key").write_bytes(KEY)
    (staging / "agent.key").unlink()
    made = subprocess.run(["cmd", "/c", "mklink", str(staging / "agent.key"), str(tmp_path / "elsewhere.key")],
                          capture_output=True, text=True)
    if made.returncode != 0:
        pytest.skip("this account may not make a symbolic link (needs Developer Mode or the right)")
    assert ps(f"Attempt {{ {_seed_c(staging)} Test-StagedSeed $C | Out-Null; 'ACCEPTED' }}") == ["REFUSED: seed-refused:link"]


@needs_powershell
def test_the_result_file_is_whole_and_reads_back_in_fixed_words(tmp_path):
    result = tmp_path / "last-rebuild.json"
    ps(f"$script:ResultFile = '{result}'; $script:TaskAction = 'Rebuild'; Write-ArkTaskResult 'running'; "
       "Write-ArkTaskResult 'failed' 'seed-refused' 'the staged seed was refused: seed.iso is not the one recorded' 'Off'")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["last-rebuild.json"]     # no half-written file left
    found = tasks.read_result(result)
    assert found["action"] == "rebuild" and found["result"] == "failed" and found["why"] == "seed-refused"
    assert found["state"] == "off" and "message" not in found
    assert json.loads(result.read_text(encoding="utf-8"))["message"].startswith("the staged seed was refused")


@needs_powershell
def test_the_checked_seed_is_written_into_the_vms_folder_through_the_guarded_helper(tmp_path):
    vm_dir = tmp_path / "vm"
    vm_dir.mkdir()
    (vm_dir / "agent.key").write_bytes(b"the old key\n")
    c = (f"$C = [pscustomobject]@{{ vm_dir = '{vm_dir}'; vm_files = '{vm_dir / 'agent'}'; seed_iso = '{vm_dir / 'seed.iso'}'; "
         f"agent_key = '{vm_dir / 'agent.key'}' }}; ")
    iso = made_up_iso()
    out = ps(c + f"$seed = @{{ iso = [byte[]](1..{len(iso)} | ForEach-Object {{ 7 }}); key = [Text.Encoding]::ASCII.GetBytes('{KEY.decode().strip()}' + \"`n\") }}; "
             "Install-StagedSeed $C $seed; 'WRITTEN'; "
             f"Attempt {{ Write-ArkVmFile $C '{tmp_path / 'outside.iso'}' ([byte[]](1,2,3)) }}; "
             f"Attempt {{ Write-ArkVmFile $C '{vm_dir / 'agent' / 'deeper.iso'}' ([byte[]](1,2,3)) }}")
    assert out[-3] == "WRITTEN" and out[-2].startswith("REFUSED:") and out[-1].startswith("REFUSED:")
    assert (vm_dir / "agent.key").read_bytes() == KEY and (vm_dir / "seed.iso").read_bytes() == bytes([7]) * len(iso)
    assert not (tmp_path / "outside.iso").exists()


@needs_powershell
def test_a_task_run_by_an_ordinary_process_stops_before_anything(made_up):
    if _elevated():
        pytest.skip("an elevated run would go on to read the task folder")
    done = powershell("-Mode", "run", "-Scripts", "|".join(map(str, SCRIPTS)), "-Target", str(VMPS),
                      "-TargetArgs", "|".join(["-Action", "State", "-Task", "$true"]), timeout=120)
    assert done.returncode == 1 and "GUARD:" not in done.stdout
    assert "STOPPED: a task runs as SYSTEM; run by hand, it needs Windows PowerShell opened as administrator" in done.stdout


@needs_powershell
def test_the_seed_iso_windows_makes_has_the_shape_the_task_checks(tmp_path):
    """seed.ps1 as the controller runs it, as the user: Windows' own IMAPI2 makes the disc (no Hyper-V,
    nothing of this machine changed); both checks, the controller's and the task's, take it."""
    files = tmp_path / "files"
    files.mkdir()
    (files / "user-data").write_text("#cloud-config\n")
    (files / "meta-data").write_text("instance-id: made-up\n")
    iso = tmp_path / "seed.iso"
    done = subprocess.run([*tasks.POWERSHELL, str(tasks.SEED_SCRIPT), "-Folder", str(files), "-Iso", str(iso)],
                          capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stdout + done.stderr
    data = iso.read_bytes()
    assert tasks.iso_problem(data) is None
    limits = (f"([pscustomobject]@{{ iso_min = {config.SEED_ISO_MIN}; iso_max = {config.SEED_ISO_MAX}; manifest_max = 1; format = 'x' }})")
    out = ps(f"'[' + (Test-SeedIsoBytes ([IO.File]::ReadAllBytes('{iso}')) {limits}) + ']'")
    assert out == ["[]"]
    again = subprocess.run([*tasks.POWERSHELL, str(tasks.SEED_SCRIPT), "-Folder", str(files), "-Iso", str(iso)],
                           capture_output=True, text=True, timeout=180)
    assert again.returncode == 1 and "there already" in again.stdout and iso.read_bytes() == data
