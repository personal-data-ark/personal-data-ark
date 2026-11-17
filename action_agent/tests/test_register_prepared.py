"""register.ps1 after J3's second review: it runs elevated and starts no program from the checkout or the
user's environment (no git, no Python, nothing found on PATH). The daily account prepares what it
registers, unelevated (`python -m action_agent register-prepare`); register.ps1 reads that file as data,
checks every value, shows them with the SHA-256, asks, and copies the very bytes it showed; the tasks are
for the prepared account (its SID in the descriptor, its staging folder), even when an administrator's
account registers them. Here: every value refused that pda/settings.py and action_agent/config.py would
refuse; the file's own checks; a whole run made to look elevated (Test-Elevated replaced, Task Scheduler's
cmdlets and the folder's ACL replaced) as an administrator "admin" for a daily account "daily", with a
git.exe and a python.exe planted first on PATH and in the checkout's .venv, and a git filter driver in a
made-up checkout, none of which may run; and -ShowDiff's printing of characters a terminal could act on.
Nothing here is elevated, registers a task or changes an ACL outside the test's own folder."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from action_agent import config, tasks
from action_agent.tests.conftest import MADE_UP
from action_agent.tests.test_register import COMMON, MOCKS, REGISTER, TASKS, USER, ps
from action_agent.tests.test_scripts import GUARD_PRELUDE, POWERSHELL, SCRIPTS, needs_powershell, powershell
from pda import settings

ADMIN = "S-1-5-21-1000000001-1000000002-1000000003-500"      # a made-up administrator's account
DAILY_NAME, ADMIN_NAME = "MADE-UP\\daily", "MADE-UP\\admin"


def _profiles(tmp_path: Path) -> dict:
    """Made-up profile folders: the daily account's, the administrator's, the folder they are made in."""
    root = tmp_path / "profiles"
    found = {"root": root, "daily": root / "daily", "admin": root / "admin"}
    (found["daily"] / "AppData" / "Local").mkdir(parents=True)
    found["admin"].mkdir()
    return found


def _accounts(p: dict) -> str:
    """The account and profile look-ups replaced: two made-up accounts, their profiles in the test's folder;
    the tasks' root (<ProgramData>\\pda-action-agent) the test's own, as config.program_data() is here."""
    return (f"function Get-ArkTaskRoot {{ '{Path(config.program_data()) / 'pda-action-agent'}' }}; "
            f"function ConvertTo-ArkAccountSid($Name) {{ @{{ '{DAILY_NAME}' = '{USER}'; '{ADMIN_NAME}' = '{ADMIN}' }}[$Name] }}; "
            f"function Get-ArkProfilePath($Sid) {{ @{{ '{USER}' = '{p['daily']}'; '{ADMIN}' = '{p['admin']}' }}[$Sid] }}; "
            f"function Get-ArkProfileFolders {{ @('{p['daily']}', '{p['admin']}', '{p['root']}') }}; ")


def _settings(tmp_path: Path, vm_dir: str) -> config.VmConfig:
    path = tmp_path / "settings.yaml"
    path.write_text(MADE_UP.replace("'D:\\made-up\\vms\\agent'", f"'{vm_dir}'"), encoding="utf-8")
    return config.load(settings.load(path))


def _prepare(c, p: dict, monkeypatch, out: Path | None = None) -> tuple[Path, dict]:
    """The prepare step as the daily account (its local application data in its made-up profile)."""
    local = p["daily"] / "AppData" / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    path = out or local / "pda-action-agent" / "registration.json"
    _, data, _ = tasks.prepare_registration(c, path, account=lambda: (DAILY_NAME, USER), which=lambda name: None)
    return path, data


@needs_powershell
def test_every_value_the_settings_would_refuse_is_refused(tmp_path, monkeypatch):
    """Get-ArkConfigProblems against the rules of pda/settings.py and action_agent/config.py: the made-up
    and the example settings as vm-config gives them pass; each bad value (names, the subnet and its
    addresses, ports, sizes, vm_dir's form and place, the image, the project, refuse, the staging folder)
    and each derived value that is not what the settings give (the marker, the task folder and names, the
    port ACLs, the firewall rules, the limits, a key more or less) is refused."""
    p = _profiles(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(p["daily"] / "AppData" / "Local"))
    good = json.loads(config.as_json(_settings(tmp_path, "D:\\made-up\\vms\\agent")))
    example = config.as_json(config.load(settings.load(settings.EXAMPLE_FILE)))
    windows = os.environ.get("SystemRoot", "C:\\Windows")

    def changed(**over):
        d = json.loads(json.dumps(good))
        for key, value in over.items():
            if "." in key:
                outer, inner = key.split(".", 1)
                if isinstance(d[outer], list):
                    index, field = inner.split(".", 1)
                    d[outer][int(index)][field] = value
                else:
                    d[outer][inner] = value
            else:
                d[key] = value
        return d

    extra = dict(good, more="x")
    missing = {k: v for k, v in good.items() if k != "adapter"}
    acls = json.loads(json.dumps(good["port_acls"])) + [{"direction": "Outbound", "action": "Allow", "weight": 300, "remote": "0.0.0.0/0", "why": "x"}]
    protocols = json.loads(json.dumps(good["firewall"]))
    protocols[5]["protocols"] = protocols[5]["protocols"][1:]
    cases = {
        "vm_name upper case": changed(vm_name="Made-Up-Agent-Vm"), "vm_name short": changed(vm_name="ab"),
        "vm_name ;": changed(vm_name="made;up"), "switch_name": changed(switch_name="made up"), "hostname": changed(hostname="-x"),
        "subnet not its own address": changed(subnet="10.231.9.9/29"), "subnet public": changed(subnet="203.0.113.0/29"),
        "subnet /31": changed(subnet="10.231.9.8/31"), "subnet /20": changed(subnet="10.231.0.0/20"),
        "subnet taken": changed(subnet="192.168.1.0/24"), "subnet leading zero": changed(subnet="010.231.9.8/29"),
        "subnet space": changed(subnet="10.231.9.8/29 "), "prefix": changed(prefix=28),
        "host_address": changed(host_address="10.231.9.10"), "vm_address": changed(vm_address="10.231.9.9"),
        "proxy_port 5432": changed(proxy_port=5432), "agent_port 80": changed(agent_port=80),
        "door_port = proxy_port": changed(door_port=good["proxy_port"]), "proxy_port text": changed(proxy_port="7481"),
        "memory_gb": changed(memory_gb=1), "cpus": changed(cpus=0), "cpus 2.5": changed(cpus=2.5), "disk_gb": changed(disk_gb=1000),
        "vm_dir relative": changed(vm_dir="made-up\\vms"), "vm_dir one deep": changed(vm_dir="D:\\one"),
        "vm_dir ..": changed(vm_dir="D:\\a\\..\\b"), "vm_dir dot": changed(vm_dir="D:\\a\\b."), "vm_dir space": changed(vm_dir="D:\\a\\b "),
        "vm_dir /": changed(vm_dir="D:/a/b"), "vm_dir \\\\": changed(vm_dir="D:\\a\\\\b"), "vm_dir root": changed(vm_dir="D:\\"),
        "vm_dir Windows": changed(vm_dir=f"{windows}\\Temp\\agent"),
        "vm_dir programs": changed(vm_dir=f"{os.environ.get('ProgramFiles', 'C:\\Program Files')}\\agent"),
        "vm_dir daily profile": changed(vm_dir=f"{p['daily']}\\vms"), "vm_dir under profiles": changed(vm_dir=f"{p['root']}\\other\\vms"),
        "release http": changed(release="http://releases.example.invalid/26.04"), "match": changed(match="x.exe"),
        "project": changed(project="Made Up"), "refuse": changed(refuse=["not an address"]), "refuse many": changed(refuse=["203.0.113.7"] * 17),
        "staging other profile": changed(seed_staging=f"{p['admin']}\\AppData\\Local\\pda-action-agent\\made-up-agent-vm\\seed-staging"),
        "staging outside": changed(seed_staging="D:\\staging\\pda-action-agent\\made-up-agent-vm\\seed-staging"),
        "staging tail": changed(seed_staging=f"{p['daily']}\\AppData\\Local\\elsewhere"),
        "staging is the profile": changed(seed_staging=str(p["daily"])),
        "marker": changed(marker="something else"), "task_dir": changed(task_dir="D:\\made-up\\elsewhere\\task"),
        "task_path": changed(task_path="\\other\\"), "tasks.start": changed(**{"tasks.start": "x-start"}),
        "task_minutes": changed(**{"task_minutes.rebuild": 1}), "acl weight": changed(**{"port_acls.0.weight": 1}),
        "acl more": changed(port_acls=acls), "firewall remote": changed(**{"firewall.0.remote": "Any"}),
        "firewall protocols": changed(firewall=protocols), "integration_off": changed(integration_off=[]),
        "signer": changed(signer_fingerprint="0" * 40), "seed_limits": changed(**{"seed_limits.iso_max": 1 << 30}),
        "adapter": changed(adapter="vEthernet (other)"), "disk": changed(disk="C:\\elsewhere\\disk.vhdx"),
        "key more": extra, "key less": missing,
        # The third review, L3: nothing a terminal could act on, or a reader could not see, in a path.
        "vm_dir escape": changed(vm_dir="D:\\made-up\\vms\x1b[2J"), "vm_dir bidi": changed(vm_dir="D:\\made-up\\vms\u202eexe.txt"),
        "vm_dir zero width": changed(vm_dir="D:\\made-up\\v\u200bms"), "vm_dir line separator": changed(vm_dir="D:\\made-up\\v\u2028ms"),
        "vm_dir lone surrogate": changed(vm_dir="D:\\made-up\\v\ud800ms"), "vm_dir C1": changed(vm_dir="D:\\made-up\\v\x9bms"),
        "staging bidi": changed(seed_staging=f"{p['daily']}\\AppData\\Local\u202e\\pda-action-agent\\made-up-agent-vm\\seed-staging"),
    }
    texts = [json.dumps(good, indent=2), example] + [json.dumps(v, indent=2) for v in cases.values()]
    data = tmp_path / "cases.json"
    data.write_text(json.dumps(texts), encoding="utf-8")
    out = ps(_accounts(p) + f"$profile = '{p['daily']}'; $all = [IO.File]::ReadAllText('{data}') | ConvertFrom-Json; foreach ($t in $all) "
             "{ '' + @(Get-ArkConfigProblems ($t | ConvertFrom-Json) $profile).Count }; "
             "$script:TakenNetworks | ForEach-Object { 'TAKEN ' + ($_[0..3] -join '.') + '/' + $_[4] }")
    counts = [o for o in out if not o.startswith("TAKEN ")]
    assert counts[:2] == ["0", "0"], out
    refused = dict(zip(cases, counts[2:]))
    assert [name for name, n in refused.items() if n == "0"] == []
    assert [o.split(" ", 1)[1] for o in out if o.startswith("TAKEN ")] == list(settings.TAKEN_NETWORKS)


@needs_powershell
def test_the_prepared_file_is_checked_before_anything_is_shown(tmp_path, monkeypatch):
    """Read-ArkPrepared (its stop replaced by a throw, so each case is one line): the prepared file passes;
    another format, a key more, a name that is not that SID's, a file that is not the account -User names,
    config.json's SHA-256 not its settings', a value the settings refuse (its hash made right), the staging
    folder not the settings', a link on the way to the file, not JSON: each refused; a script changed
    since it was prepared stops the copy."""
    p = _profiles(tmp_path)
    c = _settings(tmp_path, "D:\\made-up\\vms\\agent")
    path, data = _prepare(c, p, monkeypatch)
    cases = tmp_path / "cases"
    cases.mkdir()

    def variant(name: str, d: dict | None = None, raw: bytes | None = None) -> Path:
        f = cases / f"{name}.json"
        f.write_bytes(raw if raw is not None else json.dumps(d).encode())
        return f

    def with_config(**over) -> dict:
        d = json.loads(json.dumps(data))
        cfg = json.loads(d["config"])
        cfg.update(over)
        d["config"] = json.dumps(cfg, indent=2)
        d["files"]["config.json"] = hashlib.sha256(d["config"].encode()).hexdigest()
        return d

    files = [("good", path, ""),
             ("format", variant("format", dict(data, format="other/1")), ""),
             ("key more", variant("more", dict(data, extra=1)), ""),
             ("name not sid", variant("name", dict(data, account={"name": ADMIN_NAME, "sid": USER})), ""),
             ("not -User", path, ADMIN),
             ("config hash", variant("hash", dict(data, files=dict(data["files"], **{"config.json": "0" * 64}))), ""),
             ("bad value", variant("value", with_config(vm_name="made;up")), ""),
             ("staging", variant("staging", dict(data, seed_staging="D:\\x")), ""),
             ("name unprintable", variant("unprintable", dict(data, account={"name": "MADE-UP\\dai\u202ely", "sid": USER})), ""),
             ("not json", variant("text", raw=b"not json"), "")]
    linked = tmp_path / "linked"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(linked), str(path.parent)], check=True, capture_output=True)
    files.append(("link", linked / path.name, ""))
    body = (_accounts(p) + "function Stop-Here([string]$Message) { throw $Message }; "
            + "".join(f"Attempt {{ $P = Read-ArkPrepared ([pscustomobject]@{{ path = '{f}'; sid = '{sid}' }}); 'ACCEPTED ' + $P.sid + ' ' + $P.profile }}; "
                      for _, f, sid in files))
    out = ps(body)
    assert out[0] == f"ACCEPTED {USER} {p['daily']}"
    assert len(out) == len(files) and all(o.startswith("REFUSED: ") for o in out[1:]), out
    why = dict(zip([n for n, *_ in files[1:]], out[1:]))
    assert "is not a prepared registration of this setup" in why["format"] and "is not a prepared registration of this setup" in why["key more"]
    assert "that name is not that SID's" in why["name not sid"] and "not the account named (-User)" in why["not -User"]
    assert "config.json's SHA-256 is not its settings'" in why["config hash"] and "vm_name: must be 3 to 40" in why["bad value"]
    assert "account.name: not an account's name" in why["name unprintable"]
    assert "seed_staging: not the settings'" in why["staging"] and "(not JSON)" in why["not json"] and "is a link" in why["link"]
    assert all("nothing was shown as acceptable" in why[n] for n in ("name not sid", "not -User", "config hash", "bad value", "staging"))
    # A script changed since the prepare step: nothing copied.
    here = tmp_path / "checkout"
    here.mkdir()
    for name in ("vm.ps1", "common.ps1"):
        shutil.copyfile(TASKS.parent / name, here / name)
    (here / "vm.ps1").write_bytes((here / "vm.ps1").read_bytes() + b"# changed after the prepare step\n")
    out = ps(_accounts(p) + "function Stop-Here([string]$Message) { throw $Message }; "
             f"$P = Read-ArkPrepared ([pscustomobject]@{{ path = '{path}'; sid = '{USER}' }}); $script:Here = '{here}'; "
             "Attempt { Get-ArkTaskCopy $P | Out-Null; 'COPIED' }")
    assert out[-1].startswith("REFUSED: vm.ps1 in the checkout differ from what was prepared")


def _planted(tmp_path: Path) -> tuple[Path, Path]:
    """git.exe and python.exe (and py.exe, python3.exe) that leave a marker named after themselves when run:
    built here, unelevated, into the test's own folder."""
    fakebin, markers = tmp_path / "fakebin", tmp_path / "markers"
    fakebin.mkdir()
    markers.mkdir()
    source = ("public static class Planted { public static void Main() { System.IO.File.WriteAllText(System.IO.Path.Combine(@\"" + str(markers)
              + "\", System.IO.Path.GetFileName(System.Environment.GetCommandLineArgs()[0]) + \".ran\"), \"ran\"); } }")
    built = fakebin / "planted.exe"
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                           f"Add-Type -OutputAssembly '{built}' -OutputType ConsoleApplication -TypeDefinition '{source}'"],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    for name in ("git.exe", "python.exe", "python3.exe", "py.exe", "whoami.exe"):
        shutil.copyfile(built, fakebin / name)
    subprocess.run([str(fakebin / "git.exe")], check=True, timeout=30)          # the plant works: it leaves its marker
    assert (markers / "git.exe.ran").exists()
    (markers / "git.exe.ran").unlink()
    return fakebin, markers


@needs_powershell
def test_an_elevated_run_for_another_daily_account_runs_no_program(tmp_path, monkeypatch):
    """The second review of J3, C1, M-a and M-b: register.ps1's whole run, made to look elevated (the
    elevation check replaced) as an administrator's account "admin" registering for the daily account
    "daily" (-User). Planted git.exe and python.exe first on PATH and in the checkout's .venv, and a git
    filter driver and file-system monitor in the made-up checkout, leave no marker: no program ran. The
    descriptor names daily's SID (not the elevated token's), the task folder's reader is daily, config.json
    carries daily's staging folder, registered.json daily's SID; the SHA-256 shown are the copied bytes'."""
    fakebin, markers = _planted(tmp_path)
    p = _profiles(tmp_path)
    vm_dir = tmp_path / "vms" / "agent"
    vm_dir.mkdir(parents=True)
    c = _settings(tmp_path, str(vm_dir))
    prepared, data = _prepare(c, p, monkeypatch)
    repo = tmp_path / "checkout"
    (repo / "action_agent" / "vm").mkdir(parents=True)
    for name in ("vm.ps1", "common.ps1"):
        shutil.copyfile(TASKS.parent / name, repo / "action_agent" / "vm" / name)
    (repo / ".venv" / "Scripts").mkdir(parents=True)
    shutil.copyfile(fakebin / "python.exe", repo / ".venv" / "Scripts" / "python.exe")
    if shutil.which("git"):
        def git(*args):
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=made-up", "-c", "user.email=made-up@example.invalid", *args],
                           check=True, capture_output=True)
        git("init", "-q")
        git("add", ".")
        git("commit", "-q", "-m", "a made-up commit")
        plant = str(fakebin / "git.exe").replace("\\", "/")
        git("config", "filter.evil.clean", plant)
        git("config", "filter.evil.process", plant)
        git("config", "core.fsmonitor", plant)
        (repo / ".gitattributes").write_text("* filter=evil\n")
        (repo / "action_agent" / "vm" / "vm.ps1").touch()
    body = (f"$env:PATH = '{fakebin};' + $env:PATH; $script:Repo = '{repo}'; $script:Here = '{repo / 'action_agent' / 'vm'}'; "
            + MOCKS + _accounts(p)
            + f"function Test-Elevated {{ $true }}; function Get-ArkUserSid {{ '{ADMIN}' }}; function Get-ArkHyperVAdminSids {{ @() }}; "
            "function Test-ArkVolumeLetter($Letter) { $true }; "
            "function Read-ArkAnswer($q) { $global:question = $q; 'yes' }; "
            "function Set-ArkTaskFolder($C, [string]$ReaderSid) { $global:folder = \"$($C.task_dir) $ReaderSid\" }; "
            "$global:written = [ordered]@{}; $global:texts = @{}; "
            "function Write-ArkTaskFile($C, [string]$Name, [byte[]]$Bytes) { $global:written[$Name] = Get-Sha256Hex $Bytes; "
            "$global:texts[$Name] = [Text.Encoding]::UTF8.GetString($Bytes) }; "
            f"Invoke-ArkRegister -User '{DAILY_NAME}'; "
            "'FOLDER ' + $global:folder; foreach ($k in @($global:written.Keys)) { 'WROTE ' + $k + ' ' + $global:written[$k] }; "
            "'SDDL ' + (@($global:sd.Values | Select-Object -Unique) -join ' '); "
            "'STAGING ' + ($global:texts['config.json'] | ConvertFrom-Json).seed_staging; "
            "'REGISTERED ' + ($global:texts['registered.json'] | ConvertFrom-Json).user")
    out = ps(body, timeout=180)
    assert sorted(path.name for path in markers.iterdir()) == []                # no planted program ran
    line = {o.split(" ", 1)[0]: o.split(" ", 1)[1] for o in out if o.split(" ", 1)[0] in ("FOLDER", "SDDL", "STAGING", "REGISTERED")}
    assert line["SDDL"] == f"O:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;{USER})" and ADMIN not in line["SDDL"]
    assert line["FOLDER"] == f"{config.task_dir(c)} {USER}" and line["REGISTERED"] == USER
    assert config.task_dir(c) == str(Path(config.program_data()) / "pda-action-agent" / "made-up-agent-vm" / "task")
    assert line["STAGING"] == f"{p['daily']}\\AppData\\Local\\pda-action-agent\\made-up-agent-vm\\seed-staging" == data["seed_staging"]
    wrote = {o.split(" ")[1]: o.split(" ")[2] for o in out if o.startswith("WROTE ")}
    assert set(wrote) == {"vm.ps1", "common.ps1", "config.json", "registered.json"}
    for name in ("vm.ps1", "common.ps1", "config.json"):
        assert f"[action agent VM]   SHA-256 of {name} as prepared: {wrote[name]}" in out
        assert f"[action agent VM]   {name}: none registered now; new SHA-256 {wrote[name]}" in out
        assert wrote[name] == data["files"][name]
    assert wrote["config.json"] == hashlib.sha256(data["config"].encode("utf-8")).hexdigest()
    assert any(f"the tasks are for the account {DAILY_NAME} ({USER}), whose profile is {p['daily']}" in o for o in out)
    assert any(o.startswith("[action agent VM] registered:") and f"for {DAILY_NAME}" in o for o in out)


@needs_powershell
def test_an_administrators_own_run_finds_no_prepared_file_and_says_what_to_do(tmp_path, monkeypatch):
    """Without -User, an administrator's own account is the one whose prepared file is looked for: there is
    none in its profile, so nothing is registered and the words say to prepare as the daily account."""
    p = _profiles(tmp_path)
    c = _settings(tmp_path, "D:\\made-up\\vms\\agent")
    _prepare(c, p, monkeypatch)
    script = (GUARD_PRELUDE + f". '{COMMON}'; . '{TASKS}'; $script:Plan = $false; " + _accounts(p)
              + f"function Test-Elevated {{ $true }}; function Get-ArkUserSid {{ '{ADMIN}' }}; Invoke-ArkRegister; 'NOT REACHED'")
    done = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True, timeout=120)
    assert done.returncode == 1 and "NOT REACHED" not in done.stdout
    assert "STOPPED: no prepared registration to read (there is no " in done.stdout
    assert "as your daily account in an ordinary window, run python -m action_agent register-prepare" in done.stdout


@needs_powershell
def test_register_starts_no_program():
    """The syntax tree and the text: register.ps1 and tasks.ps1 call no git, no Python, no program by name,
    start no process, compile nothing; the git functions and the settings' Python are gone from them."""
    found = powershell("-Mode", "tree", "-Scripts", "|".join(map(str, SCRIPTS)))
    names = {line.split(":")[2] for line in found.stdout.splitlines()
             if line.startswith("CALL:") and line.split(":")[1] in ("tasks.ps1", "register.ps1")}
    assert names and not {n for n in names if n.lower().endswith(".exe") or n.lower() in (
        "git", "python", "py", "cmd", "powershell", "start-process", "invoke-expression", "add-type", "get-arkconfig")}
    for path in (TASKS, REGISTER):
        text = path.read_text(encoding="ascii").split("#>")[-1]                   # the code, not the help or the comments
        text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
        for word in ("ProcessStartInfo", "Diagnostics.Process", "Find-ArkGit", "Invoke-ArkGitRead", "Show-ArkGitState", ".venv",
                     "Get-ArkConfig ", "Add-Type", "Start-Process", "Invoke-Expression", "$env:PATH"):
            assert word not in text, (path.name, word)


@needs_powershell
def test_show_diff_prints_no_character_a_terminal_could_act_on():
    """The second review, L-c: every control character (C0, DEL, C1 with U+009B), format character (the
    bidi overrides and isolates, zero-width ones, the byte order mark, the soft hyphen, a tag character past
    U+FFFF), line and paragraph separator and lone half of a surrogate pair is '?'; letters, an accented one
    and a pair that makes a picture stay."""
    bad = [0x01, 0x09, 0x1B, 0x7F, 0x85, 0x9B, 0x202E, 0x2066, 0x200B, 0x200D, 0xFEFF, 0x00AD, 0x2028, 0x2029]
    tag = [0xDB40, 0xDC41]                                        # U+E0041, a tag character
    good = [0x61, 0xE9, 0xD83D, 0xDE00, 0x7A]                     # a, e acute, U+1F600, z
    cases = [bad, tag, [0xD800, 0x61], [0x61, 0xDC00], good]
    out = ps("; ".join(f"(ConvertTo-ArkPrintable ([string]::new([char[]]@({', '.join(map(str, case))})))).ToCharArray() | "
                       "ForEach-Object { [int]$_ } | Out-String -Width 4096 | ForEach-Object { 'CODES ' + ($_ -split '\\s+' -join ' ').Trim() }"
                       for case in cases))
    codes = [[int(x) for x in o.split()[1:]] for o in out if o.startswith("CODES")]
    assert codes[0] == [63] * len(bad)
    assert codes[1] == [63] and codes[2] == [63, 0x61] and codes[3] == [0x61, 63]
    assert codes[4] == good
