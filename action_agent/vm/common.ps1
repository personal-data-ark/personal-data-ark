# The action agent's VM: what build.ps1 and vm.ps1 share (stage J, DR-50, DR-51).
#
# Every value comes from the settings through `python -m action_agent vm-config` (names, addresses,
# ports, size, folder, and the wall's rules as data); nothing here is fixed to one machine. Every
# command that changes or reads Hyper-V, the network or the firewall goes through Invoke-Change or
# Read-State, so a dry run (-DryRun) prints each one and runs none: it reads nothing either, and plans
# as if nothing were there yet.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$script:Plan = $false        # a dry run: each script sets it from its -DryRun after loading this file
$script:Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

function Say([string]$Message) { Write-Host "[action agent VM] $Message" }

function Invoke-Change([string]$What, [scriptblock]$Do) {
    # A change to this machine: in a dry run, its description and its command, never run.
    if ($script:Plan) {
        Write-Host "[dry run] $What"
        foreach ($line in ($Do.ToString().Trim() -split "`n")) { Write-Host "    $($line.Trim())" }
        return $null
    }
    Say $What
    return (& $Do)
}

function Read-State([scriptblock]$Read, [switch]$AnyError) {
    # What Hyper-V or Windows holds now; in a dry run nothing is read and nothing is there.
    # Only "not found" reads as nothing: any other error stops the script, so a passing hiccup never
    # reads an existing VM, switch or address as missing (Hyper-V would accept a second of the same
    # name). -AnyError: the caller only asks "is it as wanted?", and an unreadable answer means no
    # (the safe step follows: rules put on again with the VM off, an ISO made again).
    if ($script:Plan) { return $null }
    try { return (& $Read) } catch {
        if ($AnyError -or (Test-NotFound $_)) { return $null }
        Stop-Here "this machine's state could not be read ($($_.Exception.Message)): nothing more was done; run it again"
    }
}

function Test-NotFound($Failure) {
    # A read that found nothing: a CIM query with no match (Get-NetIPAddress), a missing file.
    return ("$($Failure.CategoryInfo.Category)" -eq 'ObjectNotFound' -or
            $Failure.Exception -is [Management.Automation.ItemNotFoundException])
}

function Get-ArkVm($C) {
    # The VM of the settings' name, or $null: every VM listed and matched by name, so "none" is an
    # empty list, never an error (Get-VM -Name reports a missing VM as an invalid argument, like a
    # real failure). Two of that name: stop (Hyper-V allows it; which one is ours cannot be told).
    $found = @(Read-State { Get-VM -ErrorAction Stop | Where-Object { $_.Name -eq $C.vm_name } } | Where-Object { $null -ne $_ })
    if ($found.Count -gt 1) { Stop-Here "$($found.Count) VMs are named $($C.vm_name): remove the one that is not this setup's, then run this again" }
    if ($found.Count) { return $found[0] }
    return $null
}

function Get-ArkSwitch($C) {
    $found = @(Read-State { Get-VMSwitch -ErrorAction Stop | Where-Object { $_.Name -eq $C.switch_name } } | Where-Object { $null -ne $_ })
    if ($found.Count -gt 1) { Stop-Here "$($found.Count) switches are named $($C.switch_name): remove the one that is not this setup's, then run this again" }
    if ($found.Count) { return $found[0] }
    return $null
}

function Stop-Here([string]$Message) {
    Write-Host ''
    Write-Host "[action agent VM] STOPPED: $Message"
    exit 1
}

function Get-ArkConfig([string]$Python) {
    if (-not (Test-Path -LiteralPath $Python)) {
        Stop-Here "no Python at $($Python): make the repository's .venv first (README.md), or pass -Python"
    }
    Push-Location $script:Repo
    try { $text = (& $Python -m action_agent vm-config) -join "`n" } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Stop-Here 'the settings could not be read (python -m pda.settings check says why)' }
    return ($text | ConvertFrom-Json)
}

function Test-Elevated {
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    return $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function New-SeedIso($C, [string]$Python) {
    # The seed (user-data, meta-data, and a new door-to-agent key) rendered by Python, on a "cidata" disc made by Windows' own
    # IMAPI2 (ISO 9660 + Joliet, so the names keep their dash). No admin right is needed.
    Invoke-Change "render the seed into $($C.stage) with a new door-to-agent key (kept in $($C.agent_key)), and make $($C.seed_iso) (label cidata)" {
        Remove-ArkPath $C $C.stage -Only $script:SeedFiles      # a stage left by a failed attempt (never a link)
        Push-Location $script:Repo
        try { & $Python -m action_agent seed $C.stage --key $C.agent_key | Out-Null } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw 'the seed could not be rendered' }
        if (-not ('PdaSeedIso' -as [type])) {
            Add-Type -TypeDefinition @'
using System; using System.IO; using System.Runtime.InteropServices.ComTypes;
public static class PdaSeedIso {
    public static void Save(object image, string path, int blockSize, int blocks) {
        IStream source = (IStream)image; byte[] block = new byte[blockSize];
        using (FileStream target = File.Create(path)) {
            for (int i = 0; i < blocks; i++) { source.Read(block, blockSize, IntPtr.Zero); target.Write(block, 0, blockSize); }
        }
    }
}
'@
        }
        $fs = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
        $fs.FileSystemsToCreate = 3
        $fs.VolumeName = 'cidata'
        $fs.Root.AddTree($C.stage, $false)
        $image = $fs.CreateResultImage()
        [PdaSeedIso]::Save($image.ImageStream, $C.seed_iso, $image.BlockSize, $image.TotalBlocks)
        # The stage holds the agent key inside user-data: once on the disc, it goes.
        Remove-ArkPath $C $C.stage -Only $script:SeedFiles
    }
}

function Test-ArkOwned($Thing, $C) {
    # Whether a VM or a switch is this setup's own: its Notes carry the marker the build wrote (L5).
    return ($null -ne $Thing -and "$($Thing.Notes)".Trim() -eq $C.marker)
}

function Get-AclKey($Direction, $Action, $Weight, $Protocol, $Remote, $RemotePort, $LocalPort, $Stateful) {
    # One port ACL as plain words, the same whether read from Hyper-V or from vm-config.
    $p = "$Protocol".ToUpper()
    if ($p -eq '6') { $p = 'TCP' }
    if ($p -eq 'ANY') { $p = '' }
    $r = ("$Remote".ToLower() -replace '/32$', '') -replace '/128$', ''
    return ('{0}|{1}|{2}|{3}|{4}|{5}|{6}|{7}' -f "$Direction", "$Action", "$Weight", $p, $r, "$RemotePort", "$LocalPort",
            [bool]$Stateful).ToLower()
}

function Test-ArkPortAcls($C) {
    # Whether the VM carries exactly the settings' port ACLs, rule by rule (not by count: L7). Anything
    # unreadable, or read differently, counts as not: they are then put on again, the VM off first.
    $have = Read-State -AnyError { @(Get-VMNetworkAdapterExtendedAcl -VMName $C.vm_name -ErrorAction Stop) }
    if ($null -eq $have) { return $false }
    $want = @($C.port_acls | ForEach-Object { Get-AclKey $_.direction $_.action $_.weight $_.protocol $_.remote $_.remote_port $_.local_port $_.stateful })
    $got = @($have | ForEach-Object { Get-AclKey $_.Direction $_.Action $_.Weight $_.Protocol $_.RemoteIPAddress $_.RemotePort $_.LocalPort $_.Stateful })
    if ($want.Count -ne $got.Count) { return $false }
    foreach ($k in $want) { if ($got -notcontains $k) { return $false } }
    return $true
}

function Set-ArkPortAcls($C) {
    # The port ACLs, exactly as vm-config lists them (DR-51). Kept when the VM carries exactly these.
    # Otherwise the VM is turned off first, so it never runs with fewer (L7); whatever was there goes,
    # and they go on. A VM whose rules could not all go on is left off.
    if ($script:Plan) {
        foreach ($r in $C.port_acls) {
            Write-Host ("    rule: {0} {1} weight {2} {3} {4} remote port {5} local port {6} ({7})" -f $r.direction, $r.action,
                        $r.weight, $r.protocol, $r.remote, $r.remote_port, $r.local_port, $r.why)
        }
    } elseif (Test-ArkPortAcls $C) {
        Say "$($C.vm_name) carries its $(@($C.port_acls).Count) port ACLs, rule by rule: kept"
        return $true
    }
    $ok = Invoke-Change "turn $($C.vm_name) off if it runs, then put the $(@($C.port_acls).Count) port ACLs on its adapter (the VM reaches its proxy alone)" {
        try {
            $vm = Get-VM -Name $C.vm_name -ErrorAction Stop
            if ("$($vm.State)" -ne 'Off') { Stop-VM -Name $C.vm_name -TurnOff -Force }
            Get-VMNetworkAdapterExtendedAcl -VMName $C.vm_name | Remove-VMNetworkAdapterExtendedAcl
            foreach ($r in $C.port_acls) {
                $a = @{ VMName = $C.vm_name; Direction = $r.direction; Action = $r.action; Weight = $r.weight
                        RemoteIPAddress = $r.remote }
                if ($r.protocol) { $a.Protocol = $r.protocol }
                if ($r.remote_port) { $a.RemotePort = [string]$r.remote_port }
                if ($r.local_port) { $a.LocalPort = [string]$r.local_port }
                if ($r.stateful) { $a.Stateful = $true }
                Add-VMNetworkAdapterExtendedAcl @a
            }
            $n = @(Get-VMNetworkAdapterExtendedAcl -VMName $C.vm_name).Count
            if ($n -ne @($C.port_acls).Count) { throw "it carries $n port ACLs" }
            $true
        } catch {
            Stop-VM -Name $C.vm_name -TurnOff -Force -ErrorAction SilentlyContinue
            Write-Host "[action agent VM] NOT ok: the port ACLs could not all go on ($($_.Exception.Message)): the VM is off"
            $false
        }
    }
    return ($script:Plan -or $ok)
}

function Disable-ArkIntegration($C) {
    # Hyper-V's integration services the VM does not need (L1): the host's file copy into the guest
    # (Guest Service Interface) and the key-value exchange (KVP), found by their ids (the names are
    # translated on a Windows of another language), then read back.
    Invoke-Change "turn off $(($C.integration_off | ForEach-Object { $_.name }) -join ' and ') on $($C.vm_name)" {
        $ids = @($C.integration_off | ForEach-Object { $_.id.ToUpper() })
        $mine = { param($s) $ids -contains ("$($s.Id)" -split '\\')[-1].ToUpper() }
        foreach ($s in @(Get-VMIntegrationService -VMName $C.vm_name)) {
            if (& $mine $s) { Disable-VMIntegrationService -VMName $C.vm_name -Name $s.Name }
        }
        $left = @(Get-VMIntegrationService -VMName $C.vm_name | Where-Object { (& $mine $_) -and $_.Enabled })
        if ($left.Count) { throw "$($left[0].Name) is still on" }
    }
}

function Get-ArkFolders($C) {
    # The VM's folder, and the default layout's parent (ProgramData\pda-action-agent) with it.
    if (-not $script:Plan) {
        $parent = Split-Path -Parent $C.vm_dir
        if ((Split-Path -Leaf $parent) -eq 'pda-action-agent') { return @($parent, $C.vm_dir) }
        return @($C.vm_dir)
    }
}

# The rights that let an account change what a folder holds, or who may: make a file or a folder in
# it (a junction among them), delete it or what it holds, change its attributes, permissions or owner
# (GENERIC_ALL and GENERIC_WRITE, as a raw entry may carry them, too). Part J2's second review, A.
$script:WriteRights = 0x500D0156

function Get-ArkTrusted {
    # The accounts that may hold those rights on the VM's folders: SYSTEM and the Administrators
    # (Hyper-V's own account for each VM, NT VIRTUAL MACHINE\<id>, is taken apart: no user's process
    # holds it). The user who runs this is trusted only by a run that is not elevated: such a run holds
    # no right the user lacks, so a folder the user can change gives it nothing. An elevated run (the
    # build, a rebuild) or SYSTEM never trusts the user, whose ordinary processes could otherwise swap
    # a folder for a junction between the delete helper's look and its delete.
    $t = @('S-1-5-18', 'S-1-5-32-544')
    if (-not (Test-Elevated)) { $t += [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }
    return $t
}

function Get-ArkUntrusted($Acl, [string[]]$Trusted) {
    # Each account but $Trusted (and Hyper-V's per-VM accounts, S-1-5-83-...) that owns the folder or
    # holds one of $script:WriteRights on it, as words; none: the folder is locked. A deny entry is not
    # weighed (an allow is refused whatever denies it); an entry that only passes to what the folder
    # will hold is not either (each folder the delete helper goes through is asked itself).
    $ok = { param($sid) ($Trusted -contains $sid) -or ("$sid" -like 'S-1-5-83-*') }
    $out = @()
    $owner = $Acl.GetOwner([Security.Principal.SecurityIdentifier])
    if (-not $owner -or -not (& $ok $owner.Value)) { $out += "the owner $owner" }
    foreach ($r in $Acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ("$($r.AccessControlType)" -ne 'Allow') { continue }
        if ($r.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly) { continue }
        $sid = $r.IdentityReference.Value
        if ($sid -eq 'S-1-3-4') { $sid = "$($owner.Value)" }               # OWNER RIGHTS: whoever owns it
        if (-not (& $ok $sid) -and ([int64]$r.FileSystemRights -band $script:WriteRights)) { $out += "$sid ($($r.FileSystemRights))" }
    }
    return $out
}

function Assert-ArkFolder([string]$Dir, [switch]$Before) {
    # A folder that is there must be a plain folder (never a link) that no account but SYSTEM and the
    # Administrators owns or may change (Get-ArkUntrusted, with Get-ArkTrusted's accounts): another
    # account could have made it first (a junction would make this elevated script rewrite some other
    # folder's permissions, or delete what is in it; a folder it owns would let it grant itself back
    # in), or swap what is in it for a junction while it is deleted. Otherwise this throws.
    # Remove-ArkPath asks it of the VM's folders and of every folder it goes through.
    # -Before: Set-ArkFolder's look before it locks the folder; the folder may then still be the
    # user's (made by hand, or by an earlier build that let the user write), since the lock that
    # follows takes it over; Set-ArkFolder asks again, in full, once it is locked.
    if (-not $script:Plan) {
        if (-not (Test-Path -LiteralPath $Dir)) { return }
        $item = Get-Item -LiteralPath $Dir -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "$Dir is a link (a junction or symbolic link), not a folder: remove it, then build again"
        }
        if (-not $item.PSIsContainer) { throw "$Dir is a file, not a folder: remove it, then build again" }
        $acl = Get-Acl -LiteralPath $Dir
        if ($Before) {
            $trusted = @('S-1-5-18', 'S-1-5-32-544', [Security.Principal.WindowsIdentity]::GetCurrent().User.Value)
            $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
            if ($trusted -notcontains $owner) { throw "$Dir belongs to another account ($owner): remove it, then build again" }
            return
        }
        $bad = @(Get-ArkUntrusted $acl (Get-ArkTrusted))
        if ($bad.Count) {
            throw ("$Dir may be changed by an account other than SYSTEM and the Administrators ($($bad -join ', ')): " +
                   "nothing removed. Run build.ps1 again as administrator (it locks the VM's folder), or remove it by hand")
        }
    }
}

function New-ArkFolderAcl {
    # The VM's folders' permissions (Part J2's second review, A): SYSTEM and the Administrators change
    # them; the user who builds reads them (the host side reads agent.key, nothing more) and writes
    # nothing in them, so no ordinary process of the user can swap a folder in them for a link. Made
    # new, inheriting nothing; passed on to everything inside.
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $inherit = [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @((New-Object Security.Principal.SecurityIdentifier('S-1-5-18')), (New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')))) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', $inherit, 'None', 'Allow')))
    }
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($me, 'ReadAndExecute', $inherit, 'None', 'Allow')))
    return $acl
}

function Set-ArkFolder($C) {
    # The VM's folder, inheriting nothing (ProgramData lets every user make files; L4): SYSTEM and the
    # Administrators may change it, the user who runs this may only read it (New-ArkFolderAcl), and the
    # Administrators own it. No other account, and no ordinary process of the user's, can put a seed
    # or an ISO in it or swap a folder in it for a link (Part J2's second review, A). Hyper-V adds each
    # VM's own account to the files it attaches.
    # A folder that is already there must be a plain folder of SYSTEM, the Administrators or you
    # (Assert-ArkFolder -Before), and pass Assert-ArkFolder in full once locked. The default layout's
    # parent (ProgramData\pda-action-agent) is checked and locked the same way.
    Invoke-Change "make $($C.vm_dir): SYSTEM and the Administrators may change it, you ($env:USERNAME) only read it, inheriting nothing, refusing a link or a folder another account owns" {
        $admins = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
        foreach ($dir in (Get-ArkFolders $C)) {
            Assert-ArkFolder $dir -Before
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
            Assert-ArkFolder $dir -Before
            $acl = New-ArkFolderAcl
            $acl.SetOwner($admins)
            Set-Acl -LiteralPath $dir -AclObject $acl
            Assert-ArkFolder $dir
        }
    }
}

function Get-ArkLinkCount([string]$Path) {
    # How many names (hard links) the file has: Windows keeps one set of attributes for them all.
    if (-not ('PdaLinks' -as [type])) {
        Add-Type -TypeDefinition @'
using System; using System.ComponentModel; using System.Runtime.InteropServices; using Microsoft.Win32.SafeHandles;
public static class PdaLinks {
    [StructLayout(LayoutKind.Sequential)]
    struct Info { public uint Attributes, C1, C2, A1, A2, W1, W2, Serial, SizeHigh, SizeLow, Links, IndexHigh, IndexLow; }
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle file, out Info info);
    public static uint Count(string path) {
        // FILE_READ_ATTRIBUTES, shared every way, the file itself (never what a link names).
        using (SafeFileHandle h = CreateFileW(path, 0x80, 7, IntPtr.Zero, 3, 0x00200000 | 0x02000000, IntPtr.Zero)) {
            if (h.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
            Info info;
            if (!GetFileInformationByHandle(h, out info)) throw new Win32Exception(Marshal.GetLastWin32Error());
            return info.Links;
        }
    }
}
'@
    }
    return [PdaLinks]::Count($Path)
}

function Test-SharedReadOnly([string]$Path) {
    # A read-only file with another name too (a hard link): clearing its read-only attribute to delete
    # this name would change the other's (Part J2's second review, B), so such a file is refused.
    $attrs = [IO.File]::GetAttributes($Path)
    return [bool](($attrs -band [IO.FileAttributes]::ReadOnly) -and (Get-ArkLinkCount $Path) -ne 1)
}

# What may be inside the seed's stage, and inside the VM's own folder when Hyper-V no longer says
# where the VM kept its files: the configuration, guest state and runtime state Hyper-V names by the
# VM's id, in its Virtual Machines and Snapshots folders. Paths relative to the folder, '\' between.
$script:SeedFiles = '^(user-data|meta-data)$'
$script:VmId = '[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}'
$script:HyperVFiles = '^(Virtual Machines|Snapshots)(\\' + $script:VmId + '(\.(vmcx|vmgs|vmrs|xml|bin|vsv))?){0,2}$'

function Get-FullPath([string]$Path) { return [IO.Path]::GetFullPath($Path).TrimEnd('\') }

function Remove-ArkPath($C, [string]$Path, [string]$Only = '', [switch]$File) {
    # The one way these scripts delete anything (Part J2's review, 1): a file, or a folder and all it
    # holds, strictly inside a vm_dir that passes Set-ArkFolder's checks (Assert-ArkFolder: a plain
    # folder no account but SYSTEM and the Administrators owns or may change; the default layout's
    # parent too). No link is followed: a junction or symbolic link at the path, on the way down to it
    # from vm_dir, or anywhere inside it stops the delete before anything goes; so does any folder
    # among them that another account may change (it could swap what it holds for a link between this
    # look and the delete: Part J2's second review, A), and a read-only file with another name (B).
    # Then each file and folder goes on its own, deepest first, a folder only once empty: never a
    # recursive delete, which Windows PowerShell 5.1 may carry through a link put there in between.
    # -Only: a pattern every path inside must match (relative to $Path), or nothing goes. -File: the
    # path must be a file.
    if (-not $script:Plan) {
        $root = Get-FullPath $C.vm_dir
        $full = Get-FullPath $Path
        if (-not $full.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase)) {
            throw "$Path is not inside $($C.vm_dir): nothing removed"
        }
        foreach ($dir in (Get-ArkFolders $C)) { Assert-ArkFolder $dir }
        $step = $root
        foreach ($part in $full.Substring($root.Length + 1).Split('\')) {
            $step = Join-Path $step $part
            if (-not (Test-Path -LiteralPath $step)) { return }              # nothing there: nothing to remove
            $at = Get-Item -LiteralPath $step -Force
            if ($at.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "$step is a link (a junction or symbolic link): nothing removed"
            }
            if ($at.PSIsContainer) { Assert-ArkFolder $step }                # no one else may change it
        }
        $top = Get-Item -LiteralPath $full -Force
        if ($File -and $top.PSIsContainer) { throw "$full is a folder, not the file this setup makes: nothing removed" }
        # Every item inside, read without following anything: a link anywhere, or (with -Only) a path
        # this setup does not make, and nothing goes.
        $all = New-Object Collections.ArrayList
        $todo = New-Object Collections.Stack
        $todo.Push($top)
        while ($todo.Count) {
            $it = $todo.Pop()
            if ($it.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "$($it.FullName) is a link (a junction or symbolic link): nothing removed"
            }
            $rel = ''
            if ($it.FullName.Length -gt $full.Length) { $rel = $it.FullName.Substring($full.Length + 1) }
            if ($Only -and $rel -and $rel -notmatch $Only) {
                throw "$full holds $rel, which this setup does not make: nothing removed (move it away, then run this again)"
            }
            if ($it -is [IO.DirectoryInfo]) {
                Assert-ArkFolder $it.FullName                                   # no one else may swap what it holds
            } elseif (Test-SharedReadOnly $it.FullName) {
                throw "$($it.FullName) is read-only and has another name (a hard link): nothing removed, its attributes left as they are"
            }
            [void]$all.Add($it)
            if ($it -is [IO.DirectoryInfo]) { foreach ($child in $it.GetFileSystemInfos()) { $todo.Push($child) } }
        }
        # Deepest first: a path inside a folder is always longer than the folder's.
        foreach ($it in @($all | Sort-Object { $_.FullName.Length } -Descending)) {
            $it.Refresh()
            if ($it.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "$($it.FullName) became a link while it was removed: stopped, nothing followed"
            }
            if ($it -is [IO.DirectoryInfo]) {
                [IO.Directory]::Delete($it.FullName, $false)                  # only an empty folder: never recursive
            } else {
                # Read-only: that attribute alone goes, and only from a file with no other name (B).
                $attrs = [IO.File]::GetAttributes($it.FullName)
                if ($attrs -band [IO.FileAttributes]::ReadOnly) {
                    if ((Get-ArkLinkCount $it.FullName) -ne 1) {
                        throw "$($it.FullName) became read-only with another name (a hard link): stopped, its attributes left as they are"
                    }
                    $left = [IO.FileAttributes]([int]$attrs -band -bnot [int][IO.FileAttributes]::ReadOnly)
                    if ([int]$left -eq 0) { $left = [IO.FileAttributes]::Normal }
                    [IO.File]::SetAttributes($it.FullName, $left)
                }
                [IO.File]::Delete($it.FullName)
            }
        }
    }
}

function Remove-ArkVmFiles($C, [string]$Where = '') {
    # The VM's own folder (New-VM -Path puts it at vm_dir\vm_name). $Where: where Hyper-V said the VM
    # keeps its files (its ConfigurationLocation, read before Remove-VM from a VM that was there and
    # marked as this setup's): that folder goes whole when it is inside vm_dir. Otherwise (no VM, or
    # it kept them elsewhere), only the files Hyper-V makes for a VM go from vm_dir\vm_name; anything
    # else there stops it (Remove-ArkPath -Only), and the folder stays.
    if (-not $script:Plan) {
        if ($Where) {
            $w = Get-FullPath $Where
            if ($w.StartsWith("$(Get-FullPath $C.vm_dir)\", [StringComparison]::OrdinalIgnoreCase)) {
                Remove-ArkPath $C $w
                if ($w -ieq (Get-FullPath $C.vm_files)) { return }
            } else {
                Say "Hyper-V kept the VM's files in $Where, outside $($C.vm_dir): left there"
            }
        }
        Remove-ArkPath $C $C.vm_files -Only $script:HyperVFiles
    }
}

function Test-BootIso($C) {
    # Whether the unattended ISO is the one the build made: its SHA-256 against the one it stored (L4).
    $ok = Read-State -AnyError {
        $want = (Get-Content -LiteralPath $C.boot_iso_hash -Raw -ErrorAction Stop).Trim().ToLower()
        $want -match '^[0-9a-f]{64}$' -and (Get-FileHash -LiteralPath $C.boot_iso -Algorithm SHA256).Hash.ToLower() -eq $want
    }
    return [bool]$ok
}

function New-ArkVm($C, [string]$BootIso) {
    # The VM: Gen 2, Secure Boot (the Microsoft UEFI CA template, which Ubuntu boots under), fixed
    # memory, no automatic checkpoints, not started with the machine; the installer ISO and the seed
    # as DVDs; the disk first in the boot order, so an empty disk boots the installer and the
    # installed system boots after. Its Notes carry the setup's marker (L5).
    # Called only when no VM of that name is there: a disk or a VM folder left by a failed attempt is
    # an orphan and goes first, and a VM this call made is removed again if a later step fails, so a
    # failed attempt never blocks the next run (Part J's second review, c).
    Invoke-Change "make the VM $($C.vm_name) in $($C.vm_dir): $($C.cpus) vCPU, $($C.memory_gb) GB fixed, a disk up to $($C.disk_gb) GB, on the switch $($C.switch_name)" {
        # No VM of this name is there: a disk and the VM files a failed attempt left are orphans.
        Remove-ArkPath $C $C.disk -File
        Remove-ArkVmFiles $C
        $made = $null
        try {
            $made = New-VM -Name $C.vm_name -Generation 2 -MemoryStartupBytes ([int64]$C.memory_gb * 1GB) -NewVHDPath $C.disk `
                -NewVHDSizeBytes ([int64]$C.disk_gb * 1GB) -SwitchName $C.switch_name -Path $C.vm_dir
            Set-VM -VM $made -Notes $C.marker
            Set-VMMemory -VMName $C.vm_name -DynamicMemoryEnabled $false -StartupBytes ([int64]$C.memory_gb * 1GB)
            Set-VMProcessor -VMName $C.vm_name -Count $C.cpus
            Set-VMFirmware -VMName $C.vm_name -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
            Set-VM -Name $C.vm_name -AutomaticCheckpointsEnabled $false -AutomaticStartAction Nothing -AutomaticStopAction ShutDown `
                -Notes $C.marker
            $dvd = Add-VMDvdDrive -VMName $C.vm_name -Path $BootIso -Passthru
            Add-VMDvdDrive -VMName $C.vm_name -Path $C.seed_iso
            $hdd = Get-VMHardDiskDrive -VMName $C.vm_name
            Set-VMFirmware -VMName $C.vm_name -BootOrder $hdd, $dvd
        } catch {
            $failed = $_
            $where = ''
            if ($made) {
                # The VM this call made (by its object, never by name), then what it left.
                $where = "$($made.ConfigurationLocation)"
                Stop-VM -VM $made -TurnOff -Force -ErrorAction SilentlyContinue
                Remove-VM -VM $made -Force -ErrorAction SilentlyContinue
            }
            try { Remove-ArkPath $C $C.disk -File; Remove-ArkVmFiles $C $where } catch { Say "left in place: $($_.Exception.Message)" }
            throw $failed
        }
    }
    Disable-ArkIntegration $C
    if (-not (Set-ArkPortAcls $C)) { Stop-Here 'the VM is off: its port ACLs could not all go on (above)' }
}

function ConvertTo-Number([string]$Ip) {
    $b = ([Net.IPAddress]::Parse($Ip)).GetAddressBytes()
    [Array]::Reverse($b)
    return [double][BitConverter]::ToUInt32($b, 0)
}

function Get-Range([string]$Cidr) {
    # The first and last address of an IPv4 network, as numbers.
    $ip, $len = $Cidr -split '/'
    $size = [math]::Pow(2, 32 - [int]$len)
    $low = [math]::Floor((ConvertTo-Number $ip) / $size) * $size
    return @($low, ($low + $size - 1))
}

function Test-InSubnet([string]$Ip, [string]$Cidr) {
    if ($Ip -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { return $false }
    $r = Get-Range $Cidr
    $n = ConvertTo-Number $Ip
    return ($n -ge $r[0] -and $n -le $r[1])
}

function Test-Overlap([string]$A, [string]$B) {
    if ($A -notmatch '^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$') { return $false }
    $x = Get-Range $A
    $y = Get-Range $B
    return ($x[0] -le $y[1] -and $y[0] -le $x[1])
}
