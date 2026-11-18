<#
.SYNOPSIS
The action agent's VM: its state, start, stop, rebuild (stage J, DR-55). A rebuild needs an administrator.

.DESCRIPTION
Run for the page by its SYSTEM tasks (Part J3, DR-64): register.ps1 copies this script and common.ps1
into the task folder (<ProgramData>\pda-action-agent\<vm_name>\task on the system drive, which only
SYSTEM and the Administrators may change) and registers
one task per action, each running that copy as `vm.ps1 -Action <A> -Task`. A task's run reads its
settings from config.json beside the copy (no Python, nothing of the repository or of the user's
environment), writes its result to last-<action>.json there (the controller reads it), and a rebuild
takes its seed from the user's staging folder only once checked (Test-StagedSeed). Run by hand, from
the repository: state, start and stop as a user in the "Hyper-V Administrators" group (the fallback
without tasks), not elevated, with the checkout's settings:

    powershell.exe -NoProfile -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action State
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Start
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Stop

Elevated it runs only from the administrator's copy (J3's third review, H1: action_agent/README.md
step 5), with the registration the daily account prepared; a rebuild writes into the VM's folder (the
seed, the key, the disk), which only SYSTEM and the Administrators may change (Part J2's second review,
A), so by hand it runs elevated, in Windows PowerShell opened as administrator:

    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\vm.ps1 -Action Rebuild -User <daily account> [-DryRun]

It acts on the VM the settings name (action_agent.vm_name) alone, and only while that VM's Notes
carry the marker build.ps1 wrote (a VM of that name made otherwise is never started, stopped or
removed: its state reads "NotOurs"). Its last line is the VM's state as JSON ({"state": "Running"},
or "Missing"). Start first checks the VM's port ACLs rule by rule, and puts them on again (the VM
off) if they differ. Rebuild checks the unattended ISO against the SHA-256 build.ps1 kept, turns the
VM off, removes it with its disk, renders a fresh seed (with a new door-to-agent key), makes the VM
again from that ISO, with its marker and its port ACLs, and starts it: it installs with nobody at the
keyboard. The switch, its address and the firewall rules are build.ps1's (they need an
administrator) and are not touched here.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('State', 'Start', 'Stop', 'Rebuild')][string]$Action,
    [switch]$DryRun,
    [string]$Python = '',
    [switch]$Task,
    [string]$User = '',
    [string]$Prepared = ''
)

# --- The administrator's copy (J3's third review, H1 and L1) ------------------------------------------------
# The same block in register.ps1, build.ps1 and vm.ps1, run before anything else is loaded. An elevated run
# executes only code from a folder that no account but SYSTEM, the Administrators and TrustedInstaller may
# change: the administrator's copy, made as action_agent/README.md step 5 says. This script's own folder
# and every folder up to the copy's root, the files it loads and (build.ps1, a rebuild by hand) the Python it
# runs must pass; a copy that fails is refused before any of it runs. Whoever can edit this script can take
# the check out: it is here so that the documented way is the only one that works, and an administrator is
# never led to run the checkout's code. The modules come from Windows' own folders alone (L1).
function Test-ArkAdminOnly($Security, [switch]$Above) {
    # Whether a file's or a folder's security lets no account but SYSTEM, the Administrators and
    # TrustedInstaller own it, or change it or what it holds (Part J2's Assert-ArkFolder rules: write,
    # append, delete, attributes, permissions, owner). An entry passed on only to what a folder holds counts
    # too (what it holds is not each looked at), but for CREATOR OWNER and CREATOR GROUP, which only an
    # account already able to write there brings in. Hyper-V's per-VM accounts (S-1-5-83-...) are no
    # exception here (J3's fourth review, L6): they pass on the VM's own folders alone (Get-ArkUntrusted -Vm).
    # -Above: a folder above the Python a run starts, up to the drive's root (L2), each looked at itself:
    # what would let another account replace what it holds counts (its owner; delete, delete what it holds,
    # permissions, owner, full or generic write), not making a new file or folder beside it or an entry
    # passed on only to what it will hold (the drive's root and ProgramData let every user make folders).
    $trusted = @('S-1-5-18', 'S-1-5-32-544', 'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
    $mask = if ($Above) { 0x500D0040 } else { 0x500D0156 }
    $owner = $Security.GetOwner([Security.Principal.SecurityIdentifier])
    if ($null -eq $owner -or $trusted -notcontains $owner.Value) { return $false }
    foreach ($r in $Security.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ("$($r.AccessControlType)" -ne 'Allow') { continue }
        $sid = $r.IdentityReference.Value
        $inheritOnly = [bool]($r.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly)
        if ($inheritOnly -and ($Above -or $sid -in @('S-1-3-0', 'S-1-3-1'))) { continue }
        if ($sid -eq 'S-1-3-4') { $sid = $owner.Value }
        if ($trusted -notcontains $sid -and ([int64]$r.FileSystemRights -band $mask)) { return $false }
    }
    return $true
}

function Get-ArkSecurity([string]$Path, [bool]$Folder) {
    # A file's or a folder's owner and access list, read by .NET (no module).
    $sections = [Security.AccessControl.AccessControlSections]'Owner, Access'
    if ($Folder) { return [Security.AccessControl.DirectorySecurity]::new($Path, $sections) }
    return [Security.AccessControl.FileSecurity]::new($Path, $sections)
}

function Get-ArkFullPath([string]$Path) {
    # A full path without its last backslash, but a drive's root (C:\), which stays one.
    $full = [IO.Path]::GetFullPath($Path)
    if ($full.Length -gt 3) { $full = $full.TrimEnd('\') }
    return $full
}

function Get-ArkPythonItems([string]$Python) {
    # What running $Python executes beside the copy's files: its folder, its own file, and for a virtual
    # environment (pyvenv.cfg beside its Scripts folder) the environment's folder, pyvenv.cfg, and the
    # Python it was made from (its home: one installed for all users, never one in a profile). And (J3's
    # fourth review, L2) every folder above its folder and above that home, up to the drive's root, for
    # Test-ArkAdminOnly -Above.
    $folders = @([IO.Path]::GetDirectoryName($Python)); $files = @($Python)
    $venv = [IO.Path]::GetDirectoryName([IO.Path]::GetDirectoryName($Python))
    $cfg = [IO.Path]::Combine($venv, 'pyvenv.cfg')
    $bases = @([IO.Path]::GetDirectoryName($Python))
    if ([IO.File]::Exists($cfg)) {
        $folders += $venv; $files += $cfg
        foreach ($line in [IO.File]::ReadAllLines($cfg)) {
            if ($line -match '^\s*home\s*=\s*(.+?)\s*$') {
                $folders += $Matches[1]; $files += [IO.Path]::Combine($Matches[1], 'python.exe'); $bases += $Matches[1]
            }
        }
    }
    $above = @()
    foreach ($b in $bases) {
        $at = [IO.Path]::GetDirectoryName((Get-ArkFullPath $b))
        while ($at) {
            if (-not ($folders -contains $at -or $above -contains $at)) { $above += $at }
            $at = [IO.Path]::GetDirectoryName($at)
        }
    }
    return [pscustomobject]@{ folders = $folders; files = $files; above = $above }
}

function Get-ArkSitePackagesProblems([string]$Python, [string]$Root) {
    # What the copy's Python finds among its packages beyond the standard library (round 2 review, infrastructure
    # M2; DR-91): only what the copy's requirements-admin.lock names (each pin's NAME-VERSION.dist-info and the
    # top-level names its top_level.txt lists: PyYAML's yaml and _yaml) and pip, which installed it. A .pth file
    # (run at every start of that Python), any other package (an action_agent or pda there would be imported in
    # place of the copy's, whose root comes after the packages on the path), a .venv that also sees the system's
    # packages, or a lock that cannot be read is refused. The problems, as words.
    $out = @()
    $venv = [IO.Path]::GetDirectoryName([IO.Path]::GetDirectoryName($Python))
    $cfg = [IO.Path]::Combine($venv, 'pyvenv.cfg')
    $site = [IO.Path]::Combine([IO.Path]::GetDirectoryName($Python), 'Lib', 'site-packages')
    if ([IO.File]::Exists($cfg)) {
        $site = [IO.Path]::Combine($venv, 'Lib', 'site-packages')
        foreach ($line in [IO.File]::ReadAllLines($cfg)) {
            if ($line -match '^\s*include-system-site-packages\s*=\s*(.*?)\s*$' -and $Matches[1] -ne 'false') {
                $out += "$cfg lets its Python import the system's packages too (include-system-site-packages = $($Matches[1]))"
            }
        }
    }
    $lock = [IO.Path]::Combine($Root, 'requirements-admin.lock')
    try { $pins = [IO.File]::ReadAllLines($lock) } catch { return @($out) + "$lock could not be read ($($_.Exception.Message))" }
    $allowed = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($line in $pins) {
        if ($line -match '^([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9._+!-]+)') {
            $dist = ($Matches[1] -replace '[-_.]+', '_') + '-' + $Matches[2] + '.dist-info'
            [void]$allowed.Add($dist)
            $top = [IO.Path]::Combine($site, $dist, 'top_level.txt')
            if ([IO.File]::Exists($top)) {
                foreach ($t in [IO.File]::ReadAllLines($top)) { if ($t -match '^[A-Za-z_][A-Za-z0-9_]*$') { [void]$allowed.Add($t) } }
            }
        }
    }
    if (-not [IO.Directory]::Exists($site)) { return $out }
    foreach ($entry in [IO.Directory]::GetFileSystemEntries($site)) {
        $name = [IO.Path]::GetFileName($entry)
        if ($allowed.Contains($name) -or $name -ceq 'pip' -or $name -cmatch '^pip-[0-9][0-9A-Za-z.]*\.dist-info$') { continue }
        $out += ("$entry is among its Python's packages but requirements-admin.lock does not name it (a .pth file runs at " +
                 "every start; another package may be imported in place of the copy's): make the copy's virtual environment again as " +
                 "action_agent/README.md step 5 says")
    }
    return $out
}

function Get-ArkAdminCopyProblems([string]$Here, [string[]]$Files = @(), [string[]]$Folders = @(), [scriptblock]$Read = $null,
                                  [string[]]$Above = @(), [string[]]$Packages = @()) {
    # Each folder from $Here up to the copy's root (two above it: the repository's root in a copy of it, or
    # <ProgramData>\pda-action-agent for the tasks' copy), every file and folder directly in that root, each
    # of $Packages (the packages the elevated Python imports from the copy, folders of its root) with every
    # file and folder under it (J3's fourth review, M1: nothing there an account but SYSTEM and the
    # Administrators put in, such as a module of a name Python looks for), each of $Folders and each of $Files:
    # there, not a link, and admin-only (Test-ArkAdminOnly); each of $Above (the folders above the Python a
    # run starts, L2) by Test-ArkAdminOnly -Above. The problems, as words; none: the copy may run elevated.
    if (-not $Read) { $Read = { param($Path, $Folder) Get-ArkSecurity $Path $Folder } }
    $at = Get-ArkFullPath $Here
    $root = Get-ArkFullPath ([IO.Path]::Combine($at, '..', '..'))
    $items = [Collections.Generic.List[object]]::new()
    $out = @()
    while ($at) { $items.Add(@($at, $true, $false)); if ($at -ieq $root) { break }; $at = [IO.Path]::GetDirectoryName($at) }
    # What the root holds, and every file and folder under each package (never through a link: a link is refused).
    $lists = [Collections.Generic.List[object]]::new()
    $lists.Add(@($root, $false))
    foreach ($p in $Packages) { $lists.Add(@([IO.Path]::Combine($root, $p), $true)) }
    foreach ($list in $lists) {
        $todo = [Collections.Generic.Stack[string]]::new()
        if ($list[1]) {
            $items.Add(@($list[0], $true, $false))
            if (-not [IO.Directory]::Exists($list[0]) -or ([IO.File]::GetAttributes($list[0]) -band [IO.FileAttributes]::ReparsePoint)) { continue }
        }
        $todo.Push($list[0])
        while ($todo.Count) {
            $dir = $todo.Pop()
            try {
                foreach ($entry in [IO.Directory]::GetFileSystemEntries($dir)) {
                    $isDir = [IO.Directory]::Exists($entry)
                    $items.Add(@($entry, $isDir, $false))
                    if ($list[1] -and $isDir -and -not ([IO.File]::GetAttributes($entry) -band [IO.FileAttributes]::ReparsePoint)) { $todo.Push($entry) }
                }
            } catch { $out += "$dir could not be listed ($($_.Exception.Message))" }
        }
    }
    foreach ($f in $Folders) { $items.Add(@((Get-ArkFullPath $f), $true, $false)) }
    foreach ($f in $Files) { $items.Add(@([IO.Path]::GetFullPath($f), $false, $false)) }
    foreach ($f in $Above) { $items.Add(@((Get-ArkFullPath $f), $true, $true)) }
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($item in $items) {
        $path = $item[0]; $folder = $item[1]
        if (-not $seen.Add($path)) { continue }
        try {
            $there = if ($folder) { [IO.Directory]::Exists($path) } else { [IO.File]::Exists($path) }
            if (-not $there) { $out += "$path is not there"; continue }
            if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { $out += "$path is a link"; continue }
            if (-not (Test-ArkAdminOnly (& $Read $path $folder) -Above:$item[2])) { $out += "$path may be changed by an account other than SYSTEM and the Administrators" }
        } catch { $out += "$path could not be checked ($($_.Exception.Message))" }
    }
    return , [string[]]$out
}

function Set-ArkModulePath {
    # This process's module path (L1): the machine's, read from the registry (its %ProgramFiles%,
    # %SystemRoot% and %windir% filled in from Windows' own folders; any other variable's entry left out),
    # and this PowerShell's own; never a user's Documents folder, where a module of a cmdlet's name would
    # be loaded first.
    $raw = ''
    try {
        $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SYSTEM\CurrentControlSet\Control\Session Manager\Environment')
        try { $raw = "$($key.GetValue('PSModulePath', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames))" } finally { $key.Close() }
    } catch { }
    $known = @{ '%ProgramFiles%' = [Environment]::GetFolderPath('ProgramFiles'); '%SystemRoot%' = [Environment]::GetFolderPath('Windows')
                '%windir%' = [Environment]::GetFolderPath('Windows') }
    $paths = [Collections.Generic.List[string]]::new()
    foreach ($p in @($raw.Split(';')) + @([IO.Path]::Combine($PSHOME, 'Modules'))) {
        foreach ($k in $known.Keys) { $p = [regex]::Replace($p, [regex]::Escape($k), $known[$k].Replace('$', '$$'), 'IgnoreCase') }
        if ($p -and $p -notmatch '%' -and -not $paths.Contains($p)) { $paths.Add($p) }
    }
    $env:PSModulePath = [string]::Join(';', $paths)
}

function Import-ArkSystemModules([string[]]$Names) {
    # The modules this script uses, each by its full path in this PowerShell's own folder or Windows' (L1).
    # One that is not on this machine (Hyper-V before it is turned on) is left for the script to say so.
    foreach ($name in $Names) {
        foreach ($dir in @([IO.Path]::Combine($PSHOME, 'Modules', $name), [IO.Path]::Combine([Environment]::GetFolderPath('System'), 'WindowsPowerShell\v1.0\Modules', $name))) {
            if ([IO.Directory]::Exists($dir)) { Import-Module -Name $dir -ErrorAction Stop; break }
        }
    }
}

function Stop-ArkNotAdminCopy([string]$Script, [string[]]$Problems) {
    # The refusal, before anything is loaded: what failed (control characters shown as '?'), and what to do.
    $why = [regex]::Replace(($Problems -join '; '), '[\p{Cc}\p{Cf}\p{Zl}\p{Zp}\p{Cs}]', '?')
    Write-Host ''
    Write-Host ("[action agent VM] STOPPED: run elevated, $Script runs only from the administrator's copy, a folder only SYSTEM and " +
                "the Administrators may change (action_agent/README.md, step 5), never from a checkout your daily account can " +
                "write: $why. Nothing of it was loaded or run.")
    exit 1
}
# --- end of the administrator's copy's block -----------------------------------------------------------------
Set-ArkModulePath
$ArkElevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($ArkElevated) {
    # Elevated (a task's run as SYSTEM, or by hand as administrator): from an admin-only copy alone, the
    # tasks' (<ProgramData>\pda-action-agent\<vm_name>\task) or the administrator's (with its .venv for a
    # rebuild's seed). Not elevated (the group's fallback, a dry run) it may run from the checkout.
    $files = @($PSCommandPath, [IO.Path]::Combine($PSScriptRoot, 'common.ps1')); $folders = @(); $above = @(); $packages = @()
    if (-not $Task) {
        $files += [IO.Path]::Combine($PSScriptRoot, 'tasks.ps1')
        if ($Action -eq 'Rebuild') {
            if (-not $Python) { $Python = [IO.Path]::Combine($PSScriptRoot, '..', '..', '.venv', 'Scripts', 'python.exe') }
            $py = Get-ArkPythonItems ([IO.Path]::GetFullPath($Python))
            $files += $py.files; $folders += $py.folders; $above = $py.above
            $packages = @('action_agent', 'pda')     # the packages its Python imports from the copy (J3's fourth review, M1)
        }
    }
    $bad = Get-ArkAdminCopyProblems $PSScriptRoot $files $folders -Above $above -Packages $packages
    if ($packages.Count) { $bad = @($bad) + @(Get-ArkSitePackagesProblems ([IO.Path]::GetFullPath($Python)) ([IO.Path]::GetFullPath([IO.Path]::Combine($PSScriptRoot, '..', '..')))) }
    if ($bad.Count) { Stop-ArkNotAdminCopy 'vm.ps1' $bad }
    Import-ArkSystemModules @('Microsoft.PowerShell.Security', 'Hyper-V')
}

. (Join-Path $PSScriptRoot 'common.ps1')
if ($ArkElevated -and -not $Task) { . (Join-Path $PSScriptRoot 'tasks.ps1') }
$script:Plan = [bool]$DryRun
trap {
    # In a task's run, an error nothing here foresaw is written as its result too (then the run ends).
    if ($script:ResultFile) { Write-ArkTaskResult 'failed' 'error' "$($_.Exception.Message)"; exit 1 }
    break
}
if ($Task) {
    # A SYSTEM task's run of the copy in the task folder: the settings register.ps1 left there, the
    # result written beside them; any error the script does not foresee is written as one too.
    if ($script:Plan) { Stop-Here 'a task run is never a dry run' }
    $script:TaskAction = $Action
    $C = Get-ArkTaskConfig
    $script:ResultFile = Join-Path $script:Here "last-$($Action.ToLower()).json"
    # One run at a time, whichever action (the review of J3, L5): held until this run ends.
    $script:RunLock = Enter-ArkRunLock $script:Here
    if (-not $script:RunLock) { Stop-Here 'another of the VM''s tasks is under way: nothing done' 'busy' }
    Write-ArkTaskResult 'running'
} else {
    if (-not $Python) { $Python = Join-Path $script:Repo '.venv\Scripts\python.exe' }
    $P = $null
    if ($ArkElevated) {
        # By hand as administrator, from the administrator's copy (J3's third review, H1): the settings the
        # daily account prepared (register-prepare), read as data and checked as register.ps1 does, never
        # the checkout's Python or settings.yaml.
        $P = Read-ArkPrepared (Find-ArkPrepared $User $Prepared)
        $C = $P.config
        Show-ArkPrepared $P
    } else {
        $C = Get-ArkConfig $Python
    }
}

function Write-State([switch]$Done) {
    $vm = Get-ArkVm $C
    $state = if (-not $vm) { 'Missing' } elseif (Test-ArkOwned $vm $C) { "$($vm.State)" } else { 'NotOurs' }
    if ($Done) { Write-ArkTaskResult 'done' '' '' $state }
    Write-Output (@{ state = $state } | ConvertTo-Json -Compress)
}

$found = Get-ArkVm $C
if ($Action -ne 'State' -and $found -and -not (Test-ArkOwned $found $C)) {
    Write-State
    Stop-Here "the VM $($C.vm_name) was not made by build.ps1 for these settings (its Notes lack the marker): nothing done" 'not-ours'
}

switch ($Action) {
    'State' { }
    'Start' {
        if (-not $found -and -not $script:Plan) { Write-State; Stop-Here "no VM named $($C.vm_name): build it first (build.ps1)" 'not-built' }
        if (-not (Set-ArkPortAcls $C)) { Write-State; exit 1 }
        Invoke-Change "start $($C.vm_name)" { Start-VM -Name $C.vm_name }
    }
    'Stop' {
        Invoke-Change "shut $($C.vm_name) down (turned off if it does not within the shutdown's time)" {
            try { Stop-VM -Name $C.vm_name -Force } catch { Stop-VM -Name $C.vm_name -TurnOff -Force }
        }
    }
    'Rebuild' {
        if (-not $script:Plan -and -not (Test-Elevated)) {
            Write-State
            Stop-Here ("a rebuild writes into $($C.vm_dir), which only SYSTEM and the Administrators may change: run the rebuild task, " +
                       "or, from an elevated window, the administrator's copy (action_agent/README.md, step 5): powershell.exe -NoProfile " +
                       "-ExecutionPolicy Bypass -File <the copy>\action_agent\vm\vm.ps1 -Action Rebuild -User <daily account>")
        }
        $switch = Get-ArkSwitch $C
        if (-not $script:Plan -and -not $switch) { Write-State; Stop-Here "no switch $($C.switch_name): run build.ps1 first (as administrator)" 'not-built' }
        if (-not $script:Plan -and -not (Test-ArkOwned $switch $C)) {
            Write-State; Stop-Here "the switch $($C.switch_name) was not made by build.ps1 for these settings: nothing done" 'not-ours'
        }
        if (-not $script:Plan -and -not (Test-Path -LiteralPath $C.boot_iso)) {
            Write-State; Stop-Here "no unattended ISO in $($C.vm_dir): run build.ps1 first" 'not-built'
        }
        if (-not $script:Plan -and -not (Test-BootIso $C)) {
            Write-State; Stop-Here "the unattended ISO in $($C.vm_dir) is not the one build.ps1 made (its SHA-256 differs): run build.ps1 again" 'boot-iso-changed'
        }
        $seed = $null
        if ($Task) {
            # The seed the user's side staged, read and checked before anything of the VM goes: a seed
            # refused leaves the VM as it was; the result says which check failed in a fixed word, nothing more.
            try { $seed = Test-StagedSeed $C } catch { $word = Get-SeedWhy $_; Write-State; Stop-Here "the staged seed was refused ($word)" 'seed-refused' }
        }
        Invoke-Change "turn $($C.vm_name) off and remove it, with its disk and its seed" {
            $vm = Get-ArkVm $C
            if ($vm -and -not (Test-ArkOwned $vm $C)) { throw "the VM $($C.vm_name) is not this setup's" }
            $where = ''
            if ($vm) {
                $where = "$($vm.ConfigurationLocation)"      # where Hyper-V keeps its files, read before it goes
                Stop-VM -Name $C.vm_name -TurnOff -Force -ErrorAction SilentlyContinue
                Remove-VM -Name $C.vm_name -Force
            }
            foreach ($f in @($C.disk, $C.seed_iso)) { Remove-ArkPath $C $f -File }
            Remove-ArkPath $C $C.stage -Only $script:SeedFiles
            Remove-ArkVmFiles $C $where
        }
        if ($Task) { Install-StagedSeed $C $seed }
        else {
            # By hand: the seed rendered by the copy's Python from the settings checked here, its key read by the
            # prepared daily account (M3).
            $text = if ($P) { $P.bytes } else { [Text.UTF8Encoding]::new($false).GetBytes("$script:ConfigText") }
            $settings = Save-ArkBuildSettings $C $text
            New-SeedIso $C $Python $settings $(if ($P) { $P.sid } else { '' })
        }
        New-ArkVm $C $C.boot_iso
        Invoke-Change "start $($C.vm_name): it installs with nobody at the keyboard" { Start-VM -Name $C.vm_name }
    }
}
Write-State -Done
