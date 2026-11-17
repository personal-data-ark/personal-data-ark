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
$script:Here = $PSScriptRoot  # the folder this file is in: the repository's action_agent\vm, or the tasks' copy
$script:ResultFile = ''       # in a task's run (vm.ps1 -Task), where its result goes: Stop-Here writes it too
$script:TaskAction = ''
# How an elevated run starts the copy's Python (J3's fourth review, M1): isolated (-I: no PYTHON* variable, no
# user's packages, neither the folder it runs in nor a script's folder on the path), the copy's root (the
# argument after this code) appended after the standard library and the .venv's packages, then the
# action_agent package run as `python -m action_agent` runs it. A module of a standard library's name in the
# copy's root or in the folder it runs in is never imported in its place.
$script:ArkPythonBoot = "import runpy, sys; sys.path.append(sys.argv.pop(1)); runpy.run_module('action_agent', run_name='__main__', alter_sys=True)"

function Get-ArkPythonLine([string]$Python) {
    # The command an elevated run starts, as it shows it: the Python, the code and the copy's root.
    return "$Python -I -c `"$script:ArkPythonBoot`" $script:Repo"
}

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

function Stop-Here([string]$Message, [string]$Why = 'error') {
    # In a task's run the result file says so too, with a fixed word ($Why) for the page and the words
    # for whoever looks in the file.
    Write-Host ''
    Write-Host "[action agent VM] STOPPED: $Message"
    if ($script:ResultFile) { Write-ArkTaskResult 'failed' $Why $Message }
    exit 1
}

function Get-ArkConfig([string]$Python) {
    if (-not (Test-Path -LiteralPath $Python)) {
        Stop-Here "no Python at $($Python): make the repository's .venv first (README.md), or pass -Python"
    }
    Push-Location $script:Repo
    try { $text = (& $Python -m action_agent vm-config) -join "`n" } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Stop-Here 'the settings could not be read (python -m pda.settings check says why)' }
    $script:ConfigText = $text    # register.ps1 copies these very words for the tasks (config.json)
    return ($text | ConvertFrom-Json)
}

function Test-Elevated {
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    return $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function New-SeedIso($C, [string]$Python, [string]$Settings, [string]$Reader = '') {
    # The seed (user-data, meta-data, and a new door-to-agent key) rendered by Python, on a "cidata" disc made by Windows' own
    # IMAPI2 (ISO 9660 + Joliet, so the names keep their dash). Run elevated, from the administrator's copy (J3's third
    # review, H1): Python reads the prepared settings this run checked and wrote into the VM's folder ($Settings, never
    # the checkout's settings.yaml), isolated, the copy's root after the standard library (Get-ArkPythonLine: J3's fourth
    # review, M1); the key's reader is the daily account ($Reader, M3). The key file is made first, empty, with its final
    # permissions (Write-ArkVmFile -Reader: L3), and Python writes into it, which keeps them: it never carries the VM's
    # folder's own reader, not even for a moment.
    Invoke-Change "render the seed into $($C.stage) with a new door-to-agent key (kept in $($C.agent_key)), and make $($C.seed_iso) (label cidata): $(Get-ArkPythonLine $Python) seed ..." {
        Remove-ArkPath $C $C.stage -Only $script:SeedFiles      # a stage left by a failed attempt (never a link)
        if ($Reader) { Write-ArkVmFile $C $C.agent_key ([byte[]]@()) $Reader }
        Push-Location $script:Repo
        try { & $Python -I -c $script:ArkPythonBoot $script:Repo seed $C.stage --key $C.agent_key --config $Settings | Out-Null } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw 'the seed could not be rendered' }
        Save-CidataIso $C.stage $C.seed_iso
        # The stage holds the agent key inside user-data: once on the disc, it goes.
        Remove-ArkPath $C $C.stage -Only $script:SeedFiles
        Set-ArkKeyReader $C $Reader
    }
}

function Save-ArkBuildSettings($C, [byte[]]$Bytes) {
    # The prepared settings this run checked and showed, written into the VM's folder (SYSTEM's and the
    # Administrators' alone) for the elevated run's Python to read (J3's third review, H1): the very text,
    # so no user's process can change them between the check and the read. Returns its path.
    $path = [IO.Path]::Combine($C.vm_dir, 'build-settings.json')
    Invoke-Change "write the checked settings into $path, for the seed's and the checksums' Python" {
        Write-ArkVmFile $C $path $Bytes
    }
    return $path
}

function Save-CidataIso([string]$Folder, [string]$Path) {
    # What $Folder holds, on a disc labelled "cidata" (cloud-init's NoCloud seed), made by Windows' own
    # IMAPI2 (ISO 9660 + Joliet, so the names keep their dash), saved to $Path. No admin right needed:
    # vm/seed.ps1 runs it as the user for the tasks' rebuild (DR-64).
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
        $fs.Root.AddTree($Folder, $false)
        $image = $fs.CreateResultImage()
        [PdaSeedIso]::Save($image.ImageStream, $Path, $image.BlockSize, $image.TotalBlocks)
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

function Test-ArkVmFolder($C, [string]$Dir) {
    # Whether $Dir is the VM's folder or a folder in it where Hyper-V may give a VM's own account rights
    # (J3's fourth review, L6): never the tasks' copy (task_dir, which the default layout puts in the VM's
    # folder) or a folder in it, nor a folder above the VM's folder.
    if (-not "$($C.vm_dir)") { return $false }
    $d = Get-FullPath $Dir
    $vm = Get-FullPath $C.vm_dir
    if ($d -ine $vm -and -not $d.StartsWith("$vm", [StringComparison]::OrdinalIgnoreCase)) { return $false }
    if ("$($C.task_dir)") {
        $task = Get-FullPath $C.task_dir
        if ($d -ieq $task -or $d.StartsWith("$task", [StringComparison]::OrdinalIgnoreCase)) { return $false }
    }
    return $true
}

function New-ArkLockedFolder([string]$Path, $Security) {
    # A new folder made with its permissions (and owner) already set (J3's fourth review, L1): it never
    # carries what it would inherit (ProgramData lets every user make files and folders in what it holds),
    # so no account opens it in between. Windows PowerShell's .NET makes it with them; a newer one through
    # its access-control extensions. One that is there already is never taken: it throws.
    if ([IO.Directory]::Exists($Path) -or [IO.File]::Exists($Path)) { throw "$Path is there already: nothing made" }
    if ([IO.Directory].GetMethod('CreateDirectory', [type[]]@([string], [Security.AccessControl.DirectorySecurity]))) {
        [void][IO.Directory]::CreateDirectory($Path, $Security)
    } else {
        [void][IO.FileSystemAclExtensions]::Create([IO.DirectoryInfo]::new($Path), $Security)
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

function Get-ArkUntrusted($Acl, [string[]]$Trusted, [switch]$Vm) {
    # Each account but $Trusted that owns the folder or holds one of $script:WriteRights on it, as words;
    # none: the folder is locked. Hyper-V's per-VM accounts (S-1-5-83-...) pass only with -Vm, on the VM's
    # own folders (Test-ArkVmFolder), as Part J2 had them; never on the tasks' copy, the folders above the
    # VM's folder or the administrator's copy (J3's fourth review, L6: Test-ArkAdminOnly the same). A deny
    # entry is not weighed (an allow is refused whatever denies it); an entry that only passes to what the
    # folder will hold is not either (each folder the delete helper goes through is asked itself).
    $ok = { param($sid) ($Trusted -contains $sid) -or ($Vm -and "$sid" -like 'S-1-5-83-*') }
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

function Assert-ArkFolder([string]$Dir, [switch]$Before, [switch]$Vm) {
    # A folder that is there must be a plain folder (never a link) that no account but SYSTEM and the
    # Administrators owns or may change (Get-ArkUntrusted, with Get-ArkTrusted's accounts): another
    # account could have made it first (a junction would make this elevated script rewrite some other
    # folder's permissions, or delete what is in it; a folder it owns would let it grant itself back
    # in), or swap what is in it for a junction while it is deleted. Otherwise this throws.
    # Remove-ArkPath asks it of the VM's folders and of every folder it goes through.
    # -Before: Set-ArkFolder's look before it locks the folder; the folder may then still be the
    # user's (made by hand, or by an earlier build that let the user write), since the lock that
    # follows takes it over; Set-ArkFolder asks again, in full, once it is locked. -Vm: one of the VM's own
    # folders (Test-ArkVmFolder), where Hyper-V's per-VM accounts pass (L6).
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
        $bad = @(Get-ArkUntrusted $acl (Get-ArkTrusted) -Vm:$Vm)
        if ($bad.Count) {
            throw ("$Dir may be changed by an account other than SYSTEM and the Administrators ($($bad -join ', ')): " +
                   "nothing removed. Run build.ps1 again as administrator (it locks the VM's folder), or remove it by hand")
        }
    }
}

function New-ArkFolderAcl([string]$Reader = '') {
    # The VM's folders' permissions (Part J2's second review, A): SYSTEM and the Administrators change
    # them; the user who builds reads them (the host side reads agent.key, nothing more) and writes
    # nothing in them, so no ordinary process of the user can swap a folder in them for a link. Made
    # new, inheriting nothing; passed on to everything inside. $Reader: the account that reads them, when
    # it is not this run's (register.ps1's task folder: the prepared daily account, J3's second review M-b).
    $me = if ($Reader) { [Security.Principal.SecurityIdentifier]::new($Reader) } else { [Security.Principal.WindowsIdentity]::GetCurrent().User }
    $inherit = [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @((New-Object Security.Principal.SecurityIdentifier('S-1-5-18')), (New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')))) {
        $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', $inherit, 'None', 'Allow')))
    }
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($me, 'ReadAndExecute', $inherit, 'None', 'Allow')))
    return $acl
}

function Set-ArkFolder($C, [string]$Reader = '', [string]$ReaderName = '') {
    # The VM's folder, inheriting nothing (ProgramData lets every user make files; L4): SYSTEM and the
    # Administrators may change it, the daily account may only read it (New-ArkFolderAcl; $Reader, the
    # prepared registration's account, J3's third review M3: never the elevated window's own by default),
    # and the Administrators own it. No other account, and no ordinary process of the user's, can put a seed
    # or an ISO in it or swap a folder in it for a link (Part J2's second review, A). Hyper-V adds each
    # VM's own account to the files it attaches.
    # A folder that is already there must be a plain folder of SYSTEM, the Administrators or you
    # (Assert-ArkFolder -Before), and pass Assert-ArkFolder in full once locked. The default layout's
    # parent (ProgramData\pda-action-agent) is checked and locked the same way.
    $who = if ($Reader) { "the account $ReaderName ($Reader)" } else { 'you' }
    Invoke-Change "make $($C.vm_dir): SYSTEM and the Administrators may change it, $who only reads it (agent.key among it), inheriting nothing, refusing a link or a folder another account owns" {
        $admins = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
        foreach ($dir in (Get-ArkFolders $C)) {
            Assert-ArkFolder $dir -Before
            $acl = New-ArkFolderAcl $Reader
            $acl.SetOwner($admins)
            if (Test-Path -LiteralPath $dir) {
                Set-Acl -LiteralPath $dir -AclObject $acl                    # one there already: locked again
            } else {
                New-ArkLockedFolder $dir $acl                                 # a new one: made locked (L1)
            }
            Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir)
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
    # The tasks' copy (task_dir and what it holds, on the system drive whatever disk vm_dir is on) is
    # removed the same way from its <vm_name> folder, with the folders above it asked the same (J3's fourth
    # fix round: vm_dir is not always above it). Hyper-V's per-VM accounts pass on the VM's own folders
    # alone (Test-ArkVmFolder, L6).
    if (-not $script:Plan) {
        $full = Get-FullPath $Path
        $task = if ("$($C.task_dir)") { Get-FullPath $C.task_dir } else { '' }
        if ($task -and ($full -ieq $task -or $full.StartsWith("$task\", [StringComparison]::OrdinalIgnoreCase))) {
            $root = [IO.Path]::GetDirectoryName($task)
            $above = @([IO.Path]::GetDirectoryName($root), $root)
        } else {
            $root = Get-FullPath $C.vm_dir
            $above = @(Get-ArkFolders $C)
        }
        if (-not $full.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase)) {
            throw "$Path is not inside $($C.vm_dir): nothing removed"
        }
        foreach ($dir in $above) { Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir) }
        $step = $root
        foreach ($part in $full.Substring($root.Length + 1).Split('\')) {
            $step = Join-Path $step $part
            if (-not (Test-Path -LiteralPath $step)) { return }              # nothing there: nothing to remove
            $at = Get-Item -LiteralPath $step -Force
            if ($at.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "$step is a link (a junction or symbolic link): nothing removed"
            }
            if ($at.PSIsContainer) { Assert-ArkFolder $step -Vm:(Test-ArkVmFolder $C $step) }   # no one else may change it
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
                Assert-ArkFolder $it.FullName -Vm:(Test-ArkVmFolder $C $it.FullName)   # no one else may swap what it holds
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


# --- Part J3 (DR-64): the VM's actions as SYSTEM tasks --------------------------------------------------
# register.ps1 copies this file and vm.ps1 into the task folder (<ProgramData>\pda-action-agent\<vm_name>\task
# on the system drive: SYSTEM and the Administrators write it, the daily account reads it), with the
# settings as they were (config.json), and
# registers one task per action running that copy as SYSTEM: `vm.ps1 -Action <A> -Task`. What follows is
# what such a run needs: its settings from the copy (no Python), its result written for the controller,
# and a rebuild's seed taken from the user's staging folder only after it is checked.

function Get-ArkProgramData {
    # <ProgramData> as Windows names that folder (never as an environment variable says: J3's third review,
    # M2), the one place these scripts ask for it. Under the tests' guard alone (J3's fourth review, L5), the
    # guard's own folder: $global:ArkTestGuard, which only a test's PowerShell sets (a real run, started with
    # -NoProfile -File, has none). And a test's PowerShell that would get Windows' own (no guard set, while the
    # tests' variable PDA_TEST_PROGRAM_DATA says a test is running) stops: it never names this machine's. That
    # variable only ever stops a run; it never names a folder.
    if ($global:ArkTestGuard) {
        $dir = "$($global:ArkTestGuard.ProgramData)"
        if (-not $dir) { throw "the tests' guard names no ProgramData of its own: stopped" }
        return $dir
    }
    if ([Environment]::GetEnvironmentVariable('PDA_TEST_PROGRAM_DATA')) {
        throw "a test's PowerShell asked for this machine's ProgramData without the tests' guard: stopped"
    }
    return [Environment]::GetFolderPath('CommonApplicationData')
}

function Get-ArkTaskRoot {
    # Where the tasks' copy lives (J3's third review, M2): <ProgramData>\pda-action-agent on the system drive
    # (Get-ArkProgramData), whatever drive vm_dir is on; the copy is <this>\<vm_name>\task.
    return [IO.Path]::Combine((Get-ArkProgramData), 'pda-action-agent')
}

function Get-ArkDriveType([string]$Root) {
    # The kind of drive $Root (X:\) is, as Windows says it: Fixed, Removable, Network, CDRom, Ram, Unknown, NoRootDirectory.
    return "$(([IO.DriveInfo]::new($Root)).DriveType)"
}

function Test-ArkVolumeLetter([string]$Letter) {
    # Whether that drive letter is a volume's own, as the machine's mount manager keeps it
    # (HKLM\SYSTEM\MountedDevices, which SYSTEM and the Administrators read): a subst drive or a mapped
    # network drive is not there (both belong to one sign-in, and a subst drive says Fixed).
    try {
        $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey('SYSTEM\MountedDevices')
        if ($null -eq $key) { return $false }
        try { return ($null -ne $key.GetValue("\DosDevices\$($Letter.ToUpperInvariant()):")) } finally { $key.Close() }
    } catch { return $false }
}

function Get-ArkVolumeProblems([string]$Dir) {
    # vm_dir on a fixed local volume (J3's third review, M2), at registration and at each task's run: its
    # drive letter a volume's own (never a subst or a mapped drive), that volume a fixed disk (never
    # Removable, Network, CDRom, Ram, Unknown or a letter with nothing behind it), and no folder on the way
    # down a link or a mount point (another volume, perhaps a removable one, put in a folder). The problems,
    # as words; none: it is.
    if ($Dir -notmatch '^([A-Za-z]):\\') { return @('vm_dir: not on a drive letter') }
    $letter = $Matches[1]
    $type = Get-ArkDriveType "$($letter):\"
    if ($type -ne 'Fixed') { return @("vm_dir: on $($letter):, which is not a fixed local disk ($type)") }
    if (-not (Test-ArkVolumeLetter $letter)) { return @("vm_dir: $($letter): is not a volume's own drive letter (a subst or a mapped drive)") }
    $at = Get-FullPath $Dir
    while ($at -and $at.Length -gt 3) {
        if ([IO.Directory]::Exists($at) -and ([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint)) {
            return @("vm_dir: $at is a link or a mount point")
        }
        $at = [IO.Path]::GetDirectoryName($at)
    }
    return @()
}

function Get-ArkTaskConfig {
    # A task's settings: config.json beside this copy, which register.ps1 wrote. The run must be
    # elevated (SYSTEM, or an administrator trying it by hand), the copy must sit where it was
    # registered (the settings' task_dir), and its folder must pass Assert-ArkFolder (a plain folder no
    # account but SYSTEM and the Administrators owns or may change): otherwise nothing is done.
    # None of these writes a result file: the folder it would go in is the one not yet trusted (the
    # review of J3, L4), so the controller sees no result (task-silent) and the words are in Task
    # Scheduler's history and this run's own output alone.
    if (-not (Test-Elevated)) { Stop-Here 'a task runs as SYSTEM; run by hand, it needs Windows PowerShell opened as administrator' }
    try { Assert-ArkFolder $script:Here } catch { Stop-Here "$($_.Exception.Message)" }
    $file = Join-Path $script:Here 'config.json'
    if (-not (Test-Path -LiteralPath $file)) { Stop-Here "no config.json beside $($script:Here): register again (register.ps1)" }
    $C = [IO.File]::ReadAllText($file) | ConvertFrom-Json
    if ((Get-FullPath $C.task_dir) -ne (Get-FullPath $script:Here)) {
        Stop-Here "this copy is not in $($C.task_dir), where it was registered: register again (register.ps1)"
    }
    # The VM's folder on a fixed local volume, as at registration (J3's third review, M2): a drive taken
    # away or swapped since, a subst or mapped letter, a mount point on the way: nothing done.
    $bad = @(Get-ArkVolumeProblems $C.vm_dir)
    if ($bad.Count) { Stop-Here "$($bad -join '; '): nothing done" }
    # The daily account the tasks are for (registered.json, which register.ps1 wrote here last): it reads
    # the agent key a rebuild writes (M3).
    $script:TaskReader = ''
    try {
        $registered = [IO.File]::ReadAllText([IO.Path]::Combine($script:Here, 'registered.json')) | ConvertFrom-Json
        if ("$($registered.user)" -match '^S-1-(5-21|12-1)(-\d+){4}$') { $script:TaskReader = "$($registered.user)" }
    } catch { }
    return $C
}

function New-ArkLockSecurity {
    # run.lock's permissions: SYSTEM and the Administrators alone, inheriting nothing from the task folder
    # (where the daily account may read): no other account may open it for anything but its attributes
    # (which the folder's listing right gives, and which no sharing rule weighs, so they hold nothing).
    $security = [Security.AccessControl.FileSecurity]::new()
    $security.SetAccessRuleProtection($true, $false)
    foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
        $security.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new($sid), 'FullControl', 'Allow'))
    }
    return $security
}

function Test-ArkLockSecurity([string]$Path) {
    # Whether run.lock's permissions are New-ArkLockSecurity's: protected, an allow for its accounts alone
    # (SYSTEM and the Administrators). A lock an older copy left (the folder's permissions: the daily
    # account may open it) is not.
    try {
        $want = @((New-ArkLockSecurity).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]) | ForEach-Object { $_.IdentityReference.Value })
        $security = [Security.AccessControl.FileSecurity]::new($Path, [Security.AccessControl.AccessControlSections]::Access)
        if (-not $security.AreAccessRulesProtected) { return $false }
        foreach ($r in $security.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
            if ("$($r.AccessControlType)" -eq 'Allow' -and $r.IdentityReference.Value -notin $want) { return $false }
        }
        return $true
    } catch { return $false }
}

function Enter-ArkRunLock([string]$Folder) {
    # One task's run at a time, whatever its action (start, stop and rebuild are tasks of their own, and
    # Task Scheduler keeps only each one to one run): run.lock in the task folder, held open and shared
    # with no one for the whole run; Windows lets it go when the run ends, however it ends. The file stays
    # (never deleted on close, so no handle another account holds can leave its name pending deletion and
    # the next run locked out: J3's second review, L-a) and only SYSTEM and the Administrators may open it
    # (New-ArkLockSecurity, made so on creation and set again on every take, so a lock an older copy left
    # with the folder's permissions is closed to the user from then on). Any failure to take it, whatever
    # it is, reads as another run holding it: $null (the run writes busy, never error).
    $path = [IO.Path]::Combine($Folder, 'run.lock')
    $lock = $null
    try {
        # An older copy's run.lock (J3's third review, L4: the folder's permissions, so the daily account
        # could open it and hold it open) is never taken: moved aside under a fresh name (which frees the
        # name even while another handle that lets it be deleted is open) and deleted, so the lock taken
        # is a file made new with SYSTEM's and the Administrators' permissions alone. A handle that lets
        # nothing be deleted keeps the old one in place: the run says busy until it closes.
        if ([IO.File]::Exists($path) -and -not (Test-ArkLockSecurity $path)) {
            $aside = "$path." + [Guid]::NewGuid().ToString('n').Substring(0, 16)
            [IO.File]::Move($path, $aside)
            try { [IO.File]::Delete($aside) } catch { }
        }
        $security = New-ArkLockSecurity
        $lock = [IO.FileStream]::new($path, [IO.FileMode]::OpenOrCreate, [Security.AccessControl.FileSystemRights]::FullControl,
                                     [IO.FileShare]::None, 1, [IO.FileOptions]::None, $security)
        $lock.SetAccessControl($security)
        return $lock
    } catch {
        if ($lock) { $lock.Dispose() }
        return $null
    }
}

function Write-ArkTaskResult([string]$Result, [string]$Why = '', [string]$Message = '', [string]$State = '') {
    # The task's result for the controller: last-<action>.json in the task folder, which the user may
    # read: the action, its result (running, done, failed), the time (UTC), a fixed word on failure, the
    # words for a person, the VM's state. Written whole beside it, then moved over the old one, so a
    # reader finds the old file or the new, never half of one. A dry run writes nothing.
    if ($script:Plan -or -not $script:ResultFile) { return }
    $data = [ordered]@{ action = $script:TaskAction.ToLower(); result = $Result; at = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ') }
    if ($Why) { $data.why = $Why }
    if ($Message) { $data.message = $Message }
    if ($State) { $data.state = $State }
    $new = "$($script:ResultFile).new"
    [IO.File]::WriteAllText($new, ($data | ConvertTo-Json -Compress), (New-Object Text.UTF8Encoding $false))
    if ([IO.File]::Exists($script:ResultFile)) { [IO.File]::Replace($new, $script:ResultFile, [NullString]::Value) }
    else { [IO.File]::Move($new, $script:ResultFile) }
}

function Get-Sha256Hex([byte[]]$Data) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return (@($sha.ComputeHash($Data)) | ForEach-Object { $_.ToString('x2') }) -join '' } finally { $sha.Dispose() }
}

# Why a staged seed is refused, in fixed words alone (the review of J3, L1): the result file the user may
# read names which check failed and nothing of what the file holds (no size, no line of it), so a task
# pointed at a file the user cannot read tells them nothing about it.
$script:SeedWhy = @('missing', 'link', 'link-or-missing', 'not-a-file', 'unreadable', 'size', 'shape', 'manifest', 'vm', 'hash', 'key')

function Get-SeedWhy($Failure) {
    # The fixed word a refusal carries ("seed-refused:<word>"); any other error reads as "unreadable".
    if ("$($Failure.Exception.Message)" -match '^seed-refused:([a-z-]+)$' -and $Matches[1] -in $script:SeedWhy) { return $Matches[1] }
    return 'unreadable'
}

function Test-StagedFolders([string]$Dir) {
    # The staging folder and the two above it (<LocalAppData>\pda-action-agent\<vm>\seed-staging): each
    # a plain folder, never a link. Read-StagedFile checks the path each file is really at as well, so a
    # folder swapped for a link after this look is refused there.
    if (-not [IO.Directory]::Exists($Dir)) { throw 'seed-refused:missing' }
    $at = Get-FullPath $Dir
    for ($n = 0; $n -lt 3 -and $at; $n++) {
        if ([IO.Directory]::Exists($at) -and ([IO.File]::GetAttributes($at) -band [IO.FileAttributes]::ReparsePoint)) { throw 'seed-refused:link' }
        $at = [IO.Path]::GetDirectoryName($at)
    }
}

function Read-StagedFile([string]$Path, [int]$Max) {
    # One file of the user's staging folder, as SYSTEM, opened once (shared for reading alone, so no one
    # writes it while it is open; a link at the name itself is opened, not followed), and every check made
    # on that open handle: the path Windows says it is really at must be $Path (so no junction or link
    # anywhere along the way), it has one name (no hard link), it is a plain file, and no more than $Max
    # bytes are read from that same handle. The checks that follow are made on these bytes, and these bytes
    # alone are written into the VM's folder. A refusal throws "seed-refused:<word>".
    # Opened with SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION, so a name that turns out to be a pipe's
    # server cannot act as SYSTEM. Whatever fails before the handle is known to be at $Path (no file, no
    # right to read it, a folder, a link or junction on the way) is one word, link-or-missing: the words
    # never tell whether a file of that name is in a folder the user cannot list (J3's second review,
    # L-b). So a profile reached through a junction or a mount point is refused too (it fails closed).
    if (-not ('PdaStaged' -as [type])) {
        Add-Type -TypeDefinition @'
using System; using System.IO; using System.Text; using System.Runtime.InteropServices; using Microsoft.Win32.SafeHandles;
public static class PdaStaged {
    [StructLayout(LayoutKind.Sequential)]
    struct Info { public uint Attributes, C1, C2, A1, A2, W1, W2, Serial, SizeHigh, SizeLow, Links, IndexHigh, IndexLow; }
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafeFileHandle CreateFileW(string name, uint access, uint share, IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle file, out Info info);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern uint GetFinalPathNameByHandleW(SafeFileHandle file, StringBuilder path, uint size, uint flags);
    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern uint GetLongPathNameW(string shortPath, StringBuilder longPath, uint size);
    [DllImport("kernel32.dll")]
    static extern uint GetFileType(SafeFileHandle file);

    public static string Plain(string path) {
        if (path.StartsWith(@"\\?\UNC\", StringComparison.OrdinalIgnoreCase)) return @"\\" + path.Substring(8);
        if (path.StartsWith(@"\\?\")) return path.Substring(4);
        return path;
    }

    static string Long(string path) {
        StringBuilder b = new StringBuilder(32768);
        uint n = GetLongPathNameW(path, b, (uint)b.Capacity);
        return (n == 0 || n >= b.Capacity) ? path : b.ToString();
    }

    // The path the open handle is really at (every junction and link resolved), without \\?\.
    public static string FinalPath(SafeFileHandle h) {
        StringBuilder b = new StringBuilder(32768);
        uint n = GetFinalPathNameByHandleW(h, b, (uint)b.Capacity, 0);
        return (n == 0 || n >= b.Capacity) ? null : Plain(b.ToString());
    }

    public static byte[] Read(string path, int max, out string why) {
        why = null;
        // GENERIC_READ; shared for reading alone (no writer, no delete while open); OPEN_EXISTING; the name
        // itself, a reparse point opened rather than followed; SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION.
        using (SafeFileHandle h = CreateFileW(path, 0x80000000, 1, IntPtr.Zero, 3, 0x00200000 | 0x00110000, IntPtr.Zero)) {
            if (h.IsInvalid) { why = "link-or-missing"; return null; }
            string at = FinalPath(h);
            if (at == null || !string.Equals(at, Long(Path.GetFullPath(path)), StringComparison.OrdinalIgnoreCase)) { why = "link-or-missing"; return null; }
            Info info;
            if (!GetFileInformationByHandle(h, out info)) { why = "unreadable"; return null; }
            if ((info.Attributes & 0x400) != 0) { why = "link"; return null; }
            if ((info.Attributes & 0x10) != 0 || GetFileType(h) != 1) { why = "not-a-file"; return null; }
            if (info.Links != 1) { why = "link"; return null; }
            using (FileStream stream = new FileStream(h, FileAccess.Read)) {
                byte[] buffer = new byte[max + 1];
                int got = 0;
                while (got <= max) {
                    int k = stream.Read(buffer, got, buffer.Length - got);
                    if (k <= 0) break;
                    got += k;
                }
                if (got > max) { why = "size"; return null; }
                byte[] result = new byte[got];
                Array.Copy(buffer, result, got);
                return result;
            }
        }
    }
}
'@
    }
    $why = ''
    $bytes = [PdaStaged]::Read($Path, $Max, [ref]$why)
    if ($null -eq $bytes) { throw "seed-refused:$why" }
    return , $bytes
}

function Test-SeedIsoBytes([byte[]]$Data, $Limits) {
    # Why $Data is not a seed ISO ($null when it is one), as action_agent/tasks.py iso_problem, in a fixed
    # word: "size" (outside the limits, or not whole 2048-byte sectors), "shape" (no ISO 9660 primary
    # volume descriptor at sector 16 named CIDATA, or no set terminator among the next fifteen).
    if ($Data.Length -lt $Limits.iso_min -or $Data.Length -gt $Limits.iso_max) { return 'size' }
    if ($Data.Length % 2048) { return 'size' }
    $at = 16 * 2048
    if ($Data[$at] -ne 1 -or [Text.Encoding]::ASCII.GetString($Data, $at + 1, 5) -ne 'CD001' -or $Data[$at + 6] -ne 1) { return 'shape' }
    if ([Text.Encoding]::ASCII.GetString($Data, $at + 40, 32).Trim().ToUpper() -ne 'CIDATA') { return 'shape' }
    for ($n = 17; $n -lt 32 -and ($n + 1) * 2048 -le $Data.Length; $n++) {
        $kind = $Data[$n * 2048]
        $id = [Text.Encoding]::ASCII.GetString($Data, $n * 2048 + 1, 5)
        if ($id -ne 'CD001') { break }
        if ($kind -eq 255) { return $null }
    }
    return 'shape'
}

function Test-StagedSeed($C) {
    # A rebuild's seed, as the user's side staged it (tasks.py prepare_seed): seed.iso, agent.key and
    # seed.json (their SHA-256 and the ISO's size, recorded by the controller). The staging folder and
    # the two above it checked (Test-StagedFolders), each file read once (Read-StagedFile), then checked:
    # the manifest's format and VM, the ISO's shape and size, the key's form (64 hex digits and a line
    # end), both hashes. The hashes are in a file the user may write too: they make sure the task attaches
    # what the controller made, not something else put there between (a user who rewrites both gains
    # nothing a rebuild does not already give: DR-64). Returns the bytes to install; throws
    # "seed-refused:<word>" otherwise ($script:SeedWhy). It runs nothing it reads.
    $dir = $C.seed_staging
    Test-StagedFolders $dir
    $lim = $C.seed_limits
    $manifestBytes = Read-StagedFile ([IO.Path]::Combine($dir, 'seed.json')) $lim.manifest_max
    $iso = Read-StagedFile ([IO.Path]::Combine($dir, 'seed.iso')) $lim.iso_max
    $key = Read-StagedFile ([IO.Path]::Combine($dir, 'agent.key')) 65
    try { $m = [Text.Encoding]::UTF8.GetString($manifestBytes) | ConvertFrom-Json } catch { throw 'seed-refused:manifest' }
    $names = @($m.PSObject.Properties | ForEach-Object { $_.Name } | Sort-Object)
    if (($names -join ',') -ne 'format,iso_bytes,iso_sha256,key_sha256,made,vm' -or $m.format -ne $lim.format) { throw 'seed-refused:manifest' }
    if ($m.vm -ne $C.vm_name) { throw 'seed-refused:vm' }
    $problem = Test-SeedIsoBytes $iso $lim
    if ($problem) { throw "seed-refused:$problem" }
    if ([int64]$m.iso_bytes -ne $iso.Length -or "$($m.iso_sha256)" -cne (Get-Sha256Hex $iso)) { throw 'seed-refused:hash' }
    if ([Text.Encoding]::ASCII.GetString($key) -cnotmatch '^[0-9a-f]{64}\n$') { throw 'seed-refused:key' }
    if ("$($m.key_sha256)" -cne (Get-Sha256Hex $key)) { throw 'seed-refused:hash' }
    return @{ iso = $iso; key = $key }
}

function Write-ArkVmFile($C, [string]$Path, [byte[]]$Bytes, [string]$Reader = '') {
    # A file the rebuild writes into the VM's folder (the seed ISO, the agent key), as SYSTEM: directly in
    # vm_dir, which passes Assert-ArkFolder; what was there goes first through Remove-ArkPath. -Reader (the
    # agent key, J3's fourth review L3): the file is made new with its final permissions (New-ArkKeySecurity)
    # on the very handle its bytes go through, so it never carries the VM's folder's reader, not for a moment.
    if (-not $script:Plan) {
        if ((Get-FullPath (Split-Path -Parent $Path)) -ne (Get-FullPath $C.vm_dir)) { throw "$Path is not directly in $($C.vm_dir)" }
        foreach ($dir in (Get-ArkFolders $C)) { Assert-ArkFolder $dir -Vm:(Test-ArkVmFolder $C $dir) }
        Remove-ArkPath $C $Path -File
        if (-not $Reader) { [IO.File]::WriteAllBytes($Path, $Bytes); return }
        $stream = New-ArkFileWithSecurity $Path (New-ArkKeySecurity $Reader)
        try { $stream.Write($Bytes, 0, $Bytes.Length) } finally { $stream.Dispose() }
    }
}

function New-ArkFileWithSecurity([string]$Path, $Security) {
    # A new file (never one that is there: it throws), made with $Security as its permissions from the
    # start, open for writing and shared with no one (L3). Windows PowerShell's .NET makes it so; a newer
    # one through its access-control extensions.
    $rights = [Security.AccessControl.FileSystemRights]'Write, ReadPermissions'
    if ([IO.FileStream].GetConstructor([type[]]@([string], [IO.FileMode], [Security.AccessControl.FileSystemRights], [IO.FileShare], [int], [IO.FileOptions], [Security.AccessControl.FileSecurity]))) {
        return [IO.FileStream]::new($Path, [IO.FileMode]::CreateNew, $rights, [IO.FileShare]::None, 4096, [IO.FileOptions]::None, $Security)
    }
    return [IO.FileSystemAclExtensions]::Create([IO.FileInfo]::new($Path), [IO.FileMode]::CreateNew, $rights, [IO.FileShare]::None, 4096, [IO.FileOptions]::None, $Security)
}

function New-ArkKeySecurity([string]$Reader) {
    # agent.key's permissions (J3's third review, M3): SYSTEM and the Administrators change it, the daily
    # account the tasks are for ($Reader) reads it (the host side's door sends it to the agent), inheriting nothing.
    $security = [Security.AccessControl.FileSecurity]::new()
    $security.SetAccessRuleProtection($true, $false)
    foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
        $security.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new($sid), 'FullControl', 'Allow'))
    }
    $security.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.SecurityIdentifier]::new($Reader), 'ReadAndExecute', 'Allow'))
    return $security
}

function Set-ArkKeyReader($C, [string]$Reader) {
    # agent.key's permissions (New-ArkKeySecurity) set again on a key that is there: a build over an
    # existing VM's key, and after the build's seed, whose key was made with them. $Reader: the daily
    # account the tasks are for (the prepared registration's). Without a reader the key keeps the VM's
    # folder's permissions.
    if (-not $script:Plan -and $Reader) {
        Set-Acl -LiteralPath $C.agent_key -AclObject (New-ArkKeySecurity $Reader)
    }
}

function Install-StagedSeed($C, $Seed) {
    # The checked seed's bytes into the VM's folder: the seed ISO the VM boots with, the agent key the
    # host-side door reads (the VM's agent holds the same key, inside the seed), readable by the daily
    # account the tasks are for (registered.json's: M3), whoever built the VM's folder.
    Invoke-Change "write the checked seed into $($C.seed_iso) and its key into $($C.agent_key), which the daily account the tasks are for reads" {
        Write-ArkVmFile $C $C.seed_iso $Seed.iso
        Write-ArkVmFile $C $C.agent_key $Seed.key $script:TaskReader      # made with its permissions (L3)
    }
}
