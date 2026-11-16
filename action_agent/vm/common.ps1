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

function Read-State([scriptblock]$Read) {
    # What Hyper-V or Windows holds now; in a dry run nothing is read and nothing is there.
    if ($script:Plan) { return $null }
    try { return (& $Read) } catch { return $null }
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
    $have = Read-State { @(Get-VMNetworkAdapterExtendedAcl -VMName $C.vm_name -ErrorAction Stop) }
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

function Set-ArkFolder($C) {
    # The VM's folder, for SYSTEM, the Administrators and the user who runs this alone, inheriting
    # nothing (ProgramData lets every user make files; L4): no other user can put a seed or an ISO in
    # it. Hyper-V adds each VM's own account to the files it attaches.
    # A folder that is already there must be a plain folder owned by SYSTEM, the Administrators or
    # you: another account could have made it first (a junction would make this elevated script
    # rewrite some other folder's permissions; a folder it owns would let it grant itself back in).
    # The default layout's parent (ProgramData\pda-action-agent) is checked and locked the same way.
    Invoke-Change "make $($C.vm_dir), for SYSTEM, the Administrators and you ($env:USERNAME) alone, inheriting nothing, refusing a link or a folder another account owns" {
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $admins = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
        $trusted = @('S-1-5-18', 'S-1-5-32-544', $me.Value)
        $parent = Split-Path -Parent $C.vm_dir
        $dirs = @($C.vm_dir)
        if ((Split-Path -Leaf $parent) -eq 'pda-action-agent') { $dirs = @($parent, $C.vm_dir) }
        $inherit = [Security.AccessControl.InheritanceFlags]'ContainerInherit, ObjectInherit'
        foreach ($dir in $dirs) {
            foreach ($when in 'before', 'after') {
                if ($when -eq 'after') { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
                if (-not (Test-Path -LiteralPath $dir)) { continue }
                $item = Get-Item -LiteralPath $dir -Force
                if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    throw "$dir is a link (a junction or symbolic link), not a folder: remove it, then build again"
                }
                $owner = (Get-Acl -LiteralPath $dir).GetOwner([Security.Principal.SecurityIdentifier]).Value
                if ($trusted -notcontains $owner) {
                    throw "$dir belongs to another account ($owner): remove it, then build again"
                }
            }
            $acl = New-Object Security.AccessControl.DirectorySecurity
            $acl.SetAccessRuleProtection($true, $false)
            $acl.SetOwner($admins)
            foreach ($sid in @((New-Object Security.Principal.SecurityIdentifier('S-1-5-18')), $admins, $me)) {
                $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', $inherit, 'None', 'Allow')))
            }
            Set-Acl -LiteralPath $dir -AclObject $acl
        }
    }
}

function Test-BootIso($C) {
    # Whether the unattended ISO is the one the build made: its SHA-256 against the one it stored (L4).
    $ok = Read-State {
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
    Invoke-Change "make the VM $($C.vm_name) in $($C.vm_dir): $($C.cpus) vCPU, $($C.memory_gb) GB fixed, a disk up to $($C.disk_gb) GB, on the switch $($C.switch_name)" {
        New-VM -Name $C.vm_name -Generation 2 -MemoryStartupBytes ([int64]$C.memory_gb * 1GB) -NewVHDPath $C.disk `
            -NewVHDSizeBytes ([int64]$C.disk_gb * 1GB) -SwitchName $C.switch_name -Path $C.vm_dir | Out-Null
        Set-VMMemory -VMName $C.vm_name -DynamicMemoryEnabled $false -StartupBytes ([int64]$C.memory_gb * 1GB)
        Set-VMProcessor -VMName $C.vm_name -Count $C.cpus
        Set-VMFirmware -VMName $C.vm_name -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
        Set-VM -Name $C.vm_name -AutomaticCheckpointsEnabled $false -AutomaticStartAction Nothing -AutomaticStopAction ShutDown `
            -Notes $C.marker
        $dvd = Add-VMDvdDrive -VMName $C.vm_name -Path $BootIso -Passthru
        Add-VMDvdDrive -VMName $C.vm_name -Path $C.seed_iso
        $hdd = Get-VMHardDiskDrive -VMName $C.vm_name
        Set-VMFirmware -VMName $C.vm_name -BootOrder $hdd, $dvd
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
