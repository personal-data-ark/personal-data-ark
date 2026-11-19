<#
.SYNOPSIS
Build the action agent's VM (stage J, DR-50 to DR-53): once, as administrator.

.DESCRIPTION
Run elevated, from the administrator's copy of the repository (a folder only SYSTEM and the
Administrators may change, with its own .venv; action_agent/README.md step 5 makes it): this script
refuses to run elevated from anywhere else, a checkout your daily account (and any program it runs) can
write among them. First, as the daily account in an ordinary window, `python -m action_agent
register-prepare` in its checkout; then, signed in as the administrator (never "Run as different user"
from the daily account's session: action_agent/README.md step 5), in Windows PowerShell opened as
administrator (-NoProfile: the profile is a file the user may write):

    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\build.ps1 -User <daily account> -DryRun   # print every change, make none
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\build.ps1 -User <daily account>           # build (it asks first; -Yes does not)
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\action_agent\vm\build.ps1 -User <daily account> -Remove   # take it all away (keeps the ISO)

Every name, address, port, size and folder is a setting (settings.yaml, action_agent:), taken from the
registration the daily account prepared (as register.ps1 does: read as data, every value checked, shown)
and handed to the copy's Python as that very text. It changes, in this order, only what the settings name:

  1. a folder for the VM (action_agent.vm_dir, on a fixed local disk; by default
     <ProgramData>\pda-action-agent\<vm_name>), inheriting nothing: SYSTEM and the Administrators may
     change it, the prepared daily account may only read it (its host side reads the door-to-agent key
     there), so no other account and no ordinary process of the daily account can change what is in it;
     a rebuild therefore runs elevated (its task, or vm.ps1 from the administrator's copy);
  2. the Ubuntu Server ISO: Ubuntu's SHA256SUMS for the release is fetched, the ISO it lists is
     downloaded into that folder if missing (about 3 GB) and always checked against it; then a copy
     that installs unattended (python -m action_agent boot-iso), whose SHA-256 is kept beside it and
     checked before every rebuild;
  3. an internal Hyper-V switch, with no NAT (no route out of its own), its Notes marked as this
     setup's;
  4. on this machine's adapter for that switch: IPv6 off, and inbound firewall rules (group
     "pda-action-agent <vm_name>"): TCP from the VM's address to this machine's address at the
     proxy's port allowed (that port and those addresses, no program named), everything else blocked
     (every other TCP port, UDP, ICMP, every other IPv4 protocol by number, anything from another
     address, IPv6), the block rules made before the allow rule and the group's earlier rules taken
     away only once the new ones read back; then this machine's address on the switch (the first of
     the subnet);
  5. it waits for the proxy (python -m action_agent host, started by you in another window), since
     the installer reaches the web only through it;
  6. the VM, with its seed (and a new door-to-agent key), its Notes marked as this setup's, Hyper-V's
     Guest Service Interface and Key-Value Pair Exchange turned off, its port ACLs (the VM reaches
     the proxy's port alone; this machine reaches the agent's port alone), started: it installs with
     nobody at the keyboard (15 to 30 minutes).

It stops, changing nothing more, with a plain message, if: it is not elevated; Hyper-V is not on;
the switch's name is taken by a switch that is not internal or not marked as this setup's; a VM of
the settings' name is there and not marked as this setup's; another adapter holds an address in the
subnet; a NAT covers the subnet; the ISO does not match its checksum. Run it again at any time: what
is there is kept (an existing VM is not installed again: rebuild it from the page). -Remove takes
away only a VM and a switch marked as this setup's.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$Remove,
    [switch]$Yes,
    [string]$Python = '',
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
if (-not $Python) { $Python = [IO.Path]::Combine($PSScriptRoot, '..', '..', '.venv', 'Scripts', 'python.exe') }
$Python = [IO.Path]::GetFullPath($Python)
if ($ArkElevated -or -not $DryRun) {
    # An elevated run, or one that would change anything: from the administrator's copy alone, with its own
    # .venv made from a Python installed for all users. A dry run that is not elevated changes nothing.
    $py = Get-ArkPythonItems $Python
    # The packages its Python imports from the copy, every file and folder in them (J3's fourth review, M1).
    $bad = Get-ArkAdminCopyProblems $PSScriptRoot (@($PSCommandPath, [IO.Path]::Combine($PSScriptRoot, 'common.ps1'), [IO.Path]::Combine($PSScriptRoot, 'tasks.ps1')) + $py.files) $py.folders `
        -Above $py.above -Packages @('action_agent', 'pda')
    $bad = @($bad) + @(Get-ArkSitePackagesProblems $Python ([IO.Path]::GetFullPath([IO.Path]::Combine($PSScriptRoot, '..', '..'))))
    if ($bad.Count) { Stop-ArkNotAdminCopy 'build.ps1' $bad }
    Import-ArkSystemModules @('Microsoft.PowerShell.Security', 'Hyper-V', 'NetTCPIP', 'NetNat', 'NetSecurity', 'NetAdapter')
}

. (Join-Path $PSScriptRoot 'common.ps1')
. (Join-Path $PSScriptRoot 'tasks.ps1')
$script:Plan = [bool]$DryRun

if (-not $script:Plan) {
    if (-not (Test-Elevated)) { Stop-Here 'run it in Windows PowerShell opened as administrator (or add -DryRun to see what it would do)' }
    if (-not (Get-Command New-VM -ErrorAction SilentlyContinue)) {
        Stop-Here ('Hyper-V is not on. Turn it on (Windows 11 Pro), in this window: ' +
                   'Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All ; then restart and run this again')
    }
}

# The settings (J3's third review, H1 and M3): the registration the daily account prepared unelevated
# (python -m action_agent register-prepare), read as data and checked value by value as register.ps1 does,
# never the checkout's Python or settings.yaml; the VM's folder (agent.key among it) is for that account
# to read, never this elevated window's own account unless it is that one.
$P = Read-ArkPrepared (Find-ArkPrepared $User $Prepared)
$C = $P.config
Show-ArkPrepared $P
Say "the VM $($C.vm_name), its switch $($C.switch_name), $($C.subnet) (this machine $($C.host_address), the VM $($C.vm_address))"
Say "the VM's folder $(ConvertTo-ArkPrintable $C.vm_dir) and its agent.key: read by the account $(ConvertTo-ArkPrintable $P.name) ($($P.sid)), whose host side sends the key to the VM's agent"
Say ("Python, isolated (no PYTHON* variable, no user's packages, nothing of the folder it runs in), the copy after the standard " +
     "library: $(ConvertTo-ArkPrintable (Get-ArkPythonLine $Python)) <check-sums|boot-iso|seed> ...")
if (-not $Remove) {
    if (-not $script:Plan) {
        # The VM's folder on a fixed local volume (J3's third review, M2: the tasks check it at each run).
        $bad = @(Get-ArkVolumeProblems $C.vm_dir)
        if ($bad.Count) { Stop-Here "$(ConvertTo-ArkPrintable ($bad -join '; ')): give action_agent.vm_dir a folder on a fixed local disk" }
    }
    if (-not (Confirm-ArkGoOn "Build with these settings, the account $(ConvertTo-ArkPrintable $P.name) reading the VM's folder? Type yes to build" -Yes:$Yes)) {
        Stop-Here 'not confirmed: nothing built'
    }
}

# --- take it away ---------------------------------------------------------------------------------
if ($Remove) {
    # Only what carries this setup's marker (L5): a VM or a switch of the same name made otherwise stays.
    Invoke-Change "turn the VM $($C.vm_name) off and remove it, with its disk, seed (and its stage), key and VM folder, if it is this setup's" {
        $vm = Get-ArkVm $C
        if ($vm -and -not (Test-ArkOwned $vm $C)) {
            Say "the VM $($C.vm_name) is not marked as this setup's: left as it is"
        } else {
            # Every delete through Remove-ArkPath: inside a vm_dir that passes the folder's checks,
            # following no link; the VM's own folder where Hyper-V said it was, or else only the files
            # Hyper-V makes (Part J2's review, 1).
            $where = ''
            if ($vm) {
                $where = "$($vm.ConfigurationLocation)"
                Stop-VM -Name $C.vm_name -TurnOff -Force -ErrorAction SilentlyContinue
                Remove-VM -Name $C.vm_name -Force
            }
            foreach ($f in @($C.disk, $C.seed_iso, $C.agent_key)) { Remove-ArkPath $C $f -File }
            Remove-ArkPath $C $C.stage -Only $script:SeedFiles
            Remove-ArkVmFiles $C $where
        }
    }
    Invoke-Change "remove the firewall rules of the group $($C.firewall_group), and this machine's address on the switch and the switch $($C.switch_name) if it is this setup's" {
        Remove-NetFirewallRule -Group $C.firewall_group -ErrorAction SilentlyContinue
        $sw = Get-ArkSwitch $C
        if ($sw -and -not (Test-ArkOwned $sw $C)) {
            Say "the switch $($C.switch_name) is not marked as this setup's: left as it is"
        } elseif ($sw) {
            Remove-NetIPAddress -InterfaceAlias $C.adapter -IPAddress $C.host_address -Confirm:$false -ErrorAction SilentlyContinue
            Remove-VMSwitch -Name $C.switch_name -Force
        }
    }
    Say "removed (the ISO and its unattended copy stay in $($C.vm_dir))"
    exit 0
}

# --- checks: nothing changes before they pass ---------------------------------------------------------
$switch = Get-ArkSwitch $C
if ($switch -and ("$($switch.SwitchType)" -ne 'Internal' -or -not (Test-ArkOwned $switch $C))) {
    Stop-Here ("a switch named $($C.switch_name) is there and was not made by this build for these settings (not internal, " +
               "or its Notes lack the marker): give action_agent.switch_name another name in settings.yaml")
}
$vm = Get-ArkVm $C
if ($vm -and -not (Test-ArkOwned $vm $C)) {
    Stop-Here "a VM named $($C.vm_name) is there and was not made by this build (its Notes lack the marker): give action_agent.vm_name another name in settings.yaml"
}
$others = Read-State {
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | Where-Object {
        $_.InterfaceAlias -ne $C.adapter -and (Test-InSubnet $_.IPAddress $C.subnet)
    }
}
if ($others) { Stop-Here "another adapter ($(@($others)[0].InterfaceAlias)) holds an address in $($C.subnet): give action_agent.subnet a free network in settings.yaml" }
$nat = Read-State { Get-NetNat -ErrorAction Stop | Where-Object { $_.InternalIPInterfaceAddressPrefix -and (Test-Overlap $_.InternalIPInterfaceAddressPrefix $C.subnet) } }
if ($nat) { Stop-Here "a NAT ($(@($nat)[0].Name)) covers $($C.subnet): the VM would have a way out. Give action_agent.subnet another network" }

# --- 1. the folder ------------------------------------------------------------------------------------
Set-ArkFolder $C $P.sid $P.name
$settings = Save-ArkBuildSettings $C $P.bytes

# --- 2. the ISO, checked, and its unattended copy ------------------------------------------------------------
Invoke-Change "fetch $($C.release)/SHA256SUMS with its signature and Ubuntu's signing key (pinned $($C.signer_fingerprint)), check the signature, download the ISO ending $($C.match) into $($C.vm_dir) if missing, check it, and make its unattended copy (its SHA-256 kept)" {
    # The list is trusted only once its signature checks against the pinned key (DR-56).
    $sumsFile = Join-Path $C.vm_dir 'SHA256SUMS'
    $keyFile = Join-Path $C.vm_dir 'ubuntu-signing-key.asc'
    Invoke-WebRequest -UseBasicParsing -Uri "$($C.release)/SHA256SUMS" -OutFile $sumsFile
    Invoke-WebRequest -UseBasicParsing -Uri "$($C.release)/SHA256SUMS.gpg" -OutFile "$sumsFile.gpg"
    Invoke-WebRequest -UseBasicParsing -Uri $C.signer_key_url -OutFile $keyFile
    # check-sums reads the list once, checks its signature and prints the one ISO line of the settings'
    # release from those same bytes (its name carries the release's version, $($C.release_version)):
    # that line alone is used, never the file again (Part J2's review, 4 and 5).
    Push-Location $script:Repo
    try { $said = @(& $Python -I -c $script:ArkPythonBoot $script:Repo check-sums $sumsFile "$sumsFile.gpg" $keyFile --config $settings); $code = $LASTEXITCODE } finally { Pop-Location }
    $said | Where-Object { $_ -notmatch '^ISO ' } | ForEach-Object { Say $_ }
    if ($code -ne 0) { throw "SHA256SUMS is not shown to be signed by Ubuntu's CD image key ($($C.signer_fingerprint)) with one ISO of release $($C.release_version): nothing downloaded" }
    $line = "$(@($said)[-1])"
    if ($line -notmatch ('^ISO ([0-9a-f]{64}) (ubuntu-' + [regex]::Escape($C.release_version) + '[.-][A-Za-z0-9._-]*' + [regex]::Escape($C.match) + ')$')) {
        throw "check-sums named no ISO of release $($C.release_version) ending $($C.match)"
    }
    $want, $name = $Matches[1], $Matches[2]
    $iso = Join-Path $C.vm_dir $name
    if (-not (Test-Path -LiteralPath $iso) -or (Get-FileHash -LiteralPath $iso -Algorithm SHA256).Hash.ToLower() -ne $want) {
        Say "downloading $name (about 3 GB)"
        Invoke-WebRequest -UseBasicParsing -Uri "$($C.release)/$name" -OutFile "$iso.partial"
        Move-Item -LiteralPath "$iso.partial" -Destination $iso -Force
    }
    if ((Get-FileHash -LiteralPath $iso -Algorithm SHA256).Hash.ToLower() -ne $want) { throw "$name does not match Ubuntu's SHA256SUMS" }
    $copy = $C.boot_iso
    if (-not (Test-Path -LiteralPath $copy) -or (Get-Item -LiteralPath $copy).LastWriteTime -lt (Get-Item -LiteralPath $iso).LastWriteTime -or
        -not (Test-BootIso $C)) {
        Push-Location $script:Repo
        try { & $Python -I -c $script:ArkPythonBoot $script:Repo boot-iso $iso $copy } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw 'the unattended copy could not be made' }
        Set-Content -LiteralPath $C.boot_iso_hash -Value (Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash.ToLower() -Encoding Ascii
    }
}

# --- 3. the switch ------------------------------------------------------------------------------------------
if (-not $switch) {
    Invoke-Change "make the internal switch $($C.switch_name) (no NAT: no route out), marked as this setup's" {
        New-VMSwitch -Name $C.switch_name -SwitchType Internal -Notes $C.marker | Out-Null
    }
}

# --- 4. this machine's side of the switch: IPv6 off, the firewall, then its address --------------------------
Invoke-Change "turn IPv6 off on $($C.adapter)" {
    Disable-NetAdapterBinding -Name $C.adapter -ComponentID ms_tcpip6
}
if ($script:Plan) {
    foreach ($r in $C.firewall) {
        $proto = if ($r.protocols) { "IPv4 protocols $(@($r.protocols).Count) by number (all but ICMP, TCP, UDP)" } else { $r.protocol }
        Write-Host ("    rule: {0} {1} local port {2} from {3} to {4} ({5})" -f $r.action, $proto, $r.local_port, $r.remote, $r.local, $r.name)
    }
}
Invoke-Change "put the $(@($C.firewall).Count) inbound firewall rules of the group $($C.firewall_group) on $($C.adapter) (the proxy's port from the VM alone, no program named; the rest blocked), the block rules first, then take away the group's earlier rules" {
    # Never a moment with fewer rules (Part J2's second review, C): the rules already in the group stay
    # while the new ones are made, the block rules before the allow rule; the earlier ones go only
    # once the new ones read back as made. Any error in between, or a read-back that differs, takes
    # away the allow rules (and any rule read back wider than the Ark's adapter) alone, keeps every
    # block rule (taking them away would leave the adapter more open than before), turns the marked
    # VM off, and stops the build (Part J's second review, d; Part J2's review, 2).
    # The group's rules now (none is "not found"; any other error stops here, before any change).
    $earlier = @()
    try { $earlier = @(Get-NetFirewallRule -Group $C.firewall_group -ErrorAction Stop | ForEach-Object { $_.Name }) }
    catch { if (-not (Test-NotFound $_)) { throw } }
    $ordered = @(@($C.firewall | Where-Object { $_.action -ne 'Allow' }) + @($C.firewall | Where-Object { $_.action -eq 'Allow' }))
    $new = New-Object Collections.ArrayList
    try {
        foreach ($r in $ordered) {
            $a = @{ DisplayName = $r.name; Group = $C.firewall_group; Direction = 'Inbound'; Action = $r.action
                    InterfaceAlias = $C.adapter; Protocol = $r.protocol; RemoteAddress = ($r.remote -split ','); Profile = 'Any' }
            if ($r.local_port -ne 'Any') { $a.LocalPort = ($r.local_port -split ',') }
            if ($r.local -ne 'Any') { $a.LocalAddress = $r.local }
            if ($r.protocols) {
                # One rule takes one protocol: one block rule for each number.
                foreach ($n in $r.protocols) {
                    $a.Protocol = [string]$n; $a.DisplayName = "$($r.name) $n"
                    [void]$new.Add((New-NetFirewallRule @a -ErrorAction Stop).Name)
                }
            } else {
                [void]$new.Add((New-NetFirewallRule @a -ErrorAction Stop).Name)
            }
        }
        # Read back: every new rule there, each on the Ark's adapter alone (an alias Windows did not
        # match must never widen to every interface).
        $want = 0
        foreach ($r in $C.firewall) { if ($r.protocols) { $want += @($r.protocols).Count } else { $want += 1 } }
        $made = @(Get-NetFirewallRule -Group $C.firewall_group -ErrorAction Stop | Where-Object { $new -contains $_.Name })
        $wide = @(Get-NetFirewallRule -Group $C.firewall_group -ErrorAction Stop | Where-Object {
            $on = @(($_ | Get-NetFirewallInterfaceFilter -ErrorAction Stop).InterfaceAlias)
            $on.Count -ne 1 -or "$($on[0])" -ne $C.adapter })
        if ($made.Count -ne $want -or $new.Count -ne $want -or $wide.Count) {
            throw "they did not read back as made ($($made.Count) of $want, $($wide.Count) not on $($C.adapter) alone)"
        }
        # The new rules are in: the earlier ones go (by name, so none of the new ones).
        foreach ($name in $earlier) { if ($new -notcontains $name) { Remove-NetFirewallRule -Name $name -ErrorAction Stop } }
    } catch {
        $failed = $_.Exception.Message
        $wideNames = @()
        foreach ($rule in @(Get-NetFirewallRule -Group $C.firewall_group -ErrorAction SilentlyContinue)) {
            $on = @(($rule | Get-NetFirewallInterfaceFilter -ErrorAction SilentlyContinue).InterfaceAlias)
            if ("$($rule.Action)" -eq 'Allow' -or $on.Count -ne 1 -or "$($on[0])" -ne $C.adapter) {
                Remove-NetFirewallRule -Name $rule.Name -ErrorAction SilentlyContinue
                $wideNames += $rule.Name
            }
        }
        $there = Get-ArkVm $C
        if ($there -and (Test-ArkOwned $there $C)) { Stop-VM -VM $there -TurnOff -Force -ErrorAction SilentlyContinue }
        throw ("the firewall rules could not all be made and read back ($failed): the allow rule and any rule wider than " +
               "$($C.adapter) were removed ($($wideNames.Count)), the block rules kept, the VM (if any) turned off")
    }
}
$have = Read-State { Get-NetIPAddress -InterfaceAlias $C.adapter -IPAddress $C.host_address -ErrorAction Stop }
if (-not $have) {
    Invoke-Change "give this machine $($C.host_address)/$($C.prefix) on $($C.adapter)" {
        New-NetIPAddress -InterfaceAlias $C.adapter -IPAddress $C.host_address -PrefixLength $C.prefix | Out-Null
    }
}

# --- 5. the proxy -------------------------------------------------------------------------------------------
if (-not $script:Plan) {
    $up = $false
    for ($i = 0; $i -lt 60 -and -not $up; $i++) {
        try { $t = New-Object Net.Sockets.TcpClient; $t.Connect($C.host_address, [int]$C.proxy_port); $t.Close(); $up = $true }
        catch {
            if ($i -eq 0) {
                Say 'waiting for the proxy (the installer reaches the web only through it). In another, ordinary'
                Say 'PowerShell window, as your daily account, in the release copy (or the checkout, before the move; never this copy), start the host side and leave it running:'
                Say '    .venv\Scripts\python -m action_agent host'
            }
            Start-Sleep -Seconds 10
        }
    }
    if (-not $up) { Stop-Here "the proxy did not answer on $($C.host_address):$($C.proxy_port) within 10 minutes: start it (above), then run this again" }
} else {
    Write-Host "[dry run] wait up to 10 minutes for the proxy on $($C.host_address):$($C.proxy_port)"
}

# --- 6. the VM ------------------------------------------------------------------------------------------------
if ($vm) {
    Disable-ArkIntegration $C
    if (-not (Set-ArkPortAcls $C)) { Stop-Here 'the VM is off: its port ACLs could not all go on' }
    # A VM built before (J3's third review, M3): its key, read by the prepared daily account from now on.
    if (-not $script:Plan -and (Test-Path -LiteralPath $C.agent_key)) { Set-ArkKeyReader $C $P.sid }
    Say "the VM $($C.vm_name) is there: kept (its port ACLs checked). Rebuild it from the page for a fresh one."
} else {
    New-SeedIso $C $Python $settings $P.sid
    New-ArkVm $C $C.boot_iso
    Invoke-Change "start $($C.vm_name): it installs with nobody at the keyboard" { Start-VM -Name $C.vm_name }
}
Say 'done. The install takes 15 to 30 minutes (watch it if you like: vmconnect.exe localhost <the VM>).'
Say 'Then, as your daily account in the release copy (or the checkout, before the move), with the host side running: .venv\Scripts\python -m action_agent netcheck   (it must pass: only the proxy answers)'
