<#
.SYNOPSIS
The action agent's VM: its actions as narrow SYSTEM tasks the page may run (Part J3, DR-64). Run once, as administrator.

.DESCRIPTION
The page's start, stop and rebuild need Hyper-V, and a rebuild writes into the VM's folder, which only
SYSTEM and the Administrators may change. Rather than putting your daily account in "Hyper-V
Administrators" (which gives every program it runs the means to become an administrator), this
registers one task per action that runs the Ark's VM script as SYSTEM, with arguments fixed here, and
lets your daily account run those tasks and nothing more.

It is the second of two steps. First, as your daily account in an ordinary window (never elevated):

    .venv\Scripts\python -m action_agent register-prepare

which writes what is to be registered (the settings, your daily account's name and SID, its seed
staging folder, the SHA-256 of vm.ps1, common.ps1 and config.json) into registration.json in that
account's own folder, and prints those SHA-256 with the checkout's git state. Then this, elevated,
from the administrator's copy of the repository (a folder only SYSTEM and the Administrators may change,
made by the administrator at the commit the daily account pulled: action_agent/README.md, step 5); run
elevated from anywhere else (a checkout the daily account can write among them) it stops before it loads
anything. It starts no program (no git, no Python, nothing found on PATH), loads its modules from
Windows' own folders, and reads the prepared file as data: it checks every value (names, addresses, ports, folders: vm_dir outside
Windows', the programs' and every profile's folders, the staging folder inside the daily account's
own profile as the registry names it, every derived value as the settings give it), shows them all with
the SHA-256, and stops if vm.ps1 or common.ps1 differ from what was prepared:

  1. It shows, per file, the copy registered now against the new one (-ShowDiff prints the scripts'
     changed lines), and asks you to confirm (-Yes does not ask; -WhatIf shows it and asks nothing).
  2. It copies vm.ps1, common.ps1 and the prepared settings (config.json), the very bytes it showed,
     into the task folder, <ProgramData>\pda-action-agent\<vm_name>\task on the system drive: SYSTEM and
     the Administrators may change it, your daily account may only read it, inheriting nothing;
     anything there an administrator did not put there stops it. The VM's folder must be on a fixed
     local disk.
  3. It registers four tasks in Task Scheduler's \pda-action-agent\ folder, <vm_name>-state, -start,
     -stop and -rebuild, each running that copy as SYSTEM (`vm.ps1 -Action <A> -Task`), no trigger, one
     run at a time; their security descriptor lets the daily account (the prepared SID, not this
     window's) run them, not change them, and they take no argument.
  4. It reads each task back, unregisters them all if any differs, and last writes registered.json.

A change to the scripts or the settings reaches the tasks only when you prepare and run this again (the
page says "register again", naming the file that changed). Signed in as the administrator (never "Run as
different user" from the daily account's session: action_agent/README.md step 5), from Windows PowerShell
opened as administrator (an administrator's account may register for a standard daily account: -User names it),
started with -NoProfile (the profile is a file the user may write), the copy named by its full path:

    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\register.ps1 -User <daily account> -WhatIf
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\register.ps1 -User <daily account> [-ShowDiff] [-Yes]
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\register.ps1 -User <daily account> -Remove [-All]

-Prepared <file> reads a prepared registration written elsewhere (register-prepare --out). -Remove
unregisters the tasks of the VM the prepared settings name and removes its copy; tasks this setup made
for another VM name are listed and left, unless -All, which asks again.
#>
[CmdletBinding()]
param(
    [switch]$WhatIf,
    [switch]$Remove,
    [switch]$Yes,
    [switch]$ShowDiff,
    [switch]$All,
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
if ($ArkElevated -or -not $WhatIf) {
    # An elevated run, or one that would change anything: from the administrator's copy alone. A dry run
    # that is not elevated may read the checkout: it changes nothing and runs nothing.
    $bad = Get-ArkAdminCopyProblems $PSScriptRoot @($PSCommandPath, [IO.Path]::Combine($PSScriptRoot, 'common.ps1'), [IO.Path]::Combine($PSScriptRoot, 'tasks.ps1'))
    if ($bad.Count) { Stop-ArkNotAdminCopy 'register.ps1' $bad }
    Import-ArkSystemModules @('Microsoft.PowerShell.Security', 'Microsoft.PowerShell.LocalAccounts', 'ScheduledTasks')
}

. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'tasks.ps1')
$script:Plan = [bool]$WhatIf
Invoke-ArkRegister -Remove:$Remove -Yes:$Yes -ShowDiff:$ShowDiff -All:$All -User $User -Prepared $Prepared
