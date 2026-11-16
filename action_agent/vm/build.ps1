<#
.SYNOPSIS
Build the action agent's VM (stage J, DR-50 to DR-53): once, as administrator.

.DESCRIPTION
In Windows PowerShell, as administrator (Start, type "Windows PowerShell", right-click, Run as
administrator), from the repository's folder:

    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\build.ps1 -DryRun   # print every change, make none
    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\build.ps1           # build
    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\build.ps1 -Remove   # take it all away (keeps the ISO)

Every name, address, port, size and folder is a setting (settings.yaml, action_agent:), read through
the repository's Python (.venv). It changes, in this order, only what the settings name:

  1. a folder for the VM (action_agent.vm_dir; by default <ProgramData>\pda-action-agent\<vm_name>),
     for SYSTEM, the Administrators and you (the user who runs this) alone, inheriting nothing, so
     no other user can change what is in it and the page's controller can rebuild the VM later
     without an administrator;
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
     address, IPv6); then this machine's address on the switch (the first of the subnet);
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
    [string]$Python = ''
)

. (Join-Path $PSScriptRoot 'common.ps1')
$script:Plan = [bool]$DryRun
if (-not $Python) { $Python = Join-Path $script:Repo '.venv\Scripts\python.exe' }

if (-not $script:Plan) {
    if (-not (Test-Elevated)) { Stop-Here 'run it in Windows PowerShell opened as administrator (or add -DryRun to see what it would do)' }
    if (-not (Get-Command New-VM -ErrorAction SilentlyContinue)) {
        Stop-Here ('Hyper-V is not on. Turn it on (Windows 11 Pro), in this window: ' +
                   'Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All ; then restart and run this again')
    }
}

$C = Get-ArkConfig $Python
Say "the VM $($C.vm_name), its switch $($C.switch_name), $($C.subnet) (this machine $($C.host_address), the VM $($C.vm_address))"

# --- take it away ---------------------------------------------------------------------------------
if ($Remove) {
    # Only what carries this setup's marker (L5): a VM or a switch of the same name made otherwise stays.
    Invoke-Change "turn the VM $($C.vm_name) off and remove it, with its disk, seed and key, if it is this setup's" {
        $vm = Get-VM -Name $C.vm_name -ErrorAction SilentlyContinue
        if ($vm -and -not (Test-ArkOwned $vm $C)) {
            Say "the VM $($C.vm_name) is not marked as this setup's: left as it is"
        } else {
            if ($vm) {
                Stop-VM -Name $C.vm_name -TurnOff -Force -ErrorAction SilentlyContinue
                Remove-VM -Name $C.vm_name -Force
            }
            foreach ($f in @($C.disk, $C.seed_iso, $C.agent_key)) { if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force } }
        }
    }
    Invoke-Change "remove the firewall rules of the group $($C.firewall_group), and this machine's address on the switch and the switch $($C.switch_name) if it is this setup's" {
        Remove-NetFirewallRule -Group $C.firewall_group -ErrorAction SilentlyContinue
        $sw = Get-VMSwitch -Name $C.switch_name -ErrorAction SilentlyContinue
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
$switch = Read-State { Get-VMSwitch -Name $C.switch_name -ErrorAction Stop }
if ($switch -and ("$($switch.SwitchType)" -ne 'Internal' -or -not (Test-ArkOwned $switch $C))) {
    Stop-Here ("a switch named $($C.switch_name) is there and was not made by this build for these settings (not internal, " +
               "or its Notes lack the marker): give action_agent.switch_name another name in settings.yaml")
}
$vm = Read-State { Get-VM -Name $C.vm_name -ErrorAction Stop }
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
Set-ArkFolder $C

# --- 2. the ISO, checked, and its unattended copy ------------------------------------------------------------
Invoke-Change "fetch $($C.release)/SHA256SUMS, download the ISO ending $($C.match) into $($C.vm_dir) if missing, check it, and make its unattended copy (its SHA-256 kept)" {
    $sums = (Invoke-WebRequest -UseBasicParsing -Uri "$($C.release)/SHA256SUMS").Content
    if ($sums -is [byte[]]) { $sums = [Text.Encoding]::ASCII.GetString($sums) }
    $line = @($sums -split "`n" | Where-Object { $_ -match ('^([0-9a-f]{64}) \*?(\S+' + [regex]::Escape($C.match) + ')\s*$') }) | Select-Object -Last 1
    if (-not $line -or $line -notmatch ('^([0-9a-f]{64}) \*?(\S+' + [regex]::Escape($C.match) + ')')) {
        throw "SHA256SUMS lists no ISO ending $($C.match)"
    }
    $want, $name = $Matches[1], $Matches[2]
    if ($name -notmatch '^[A-Za-z0-9._-]+$') { throw 'SHA256SUMS names an ISO this script will not write' }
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
        try { & $Python -m action_agent boot-iso $iso $copy } finally { Pop-Location }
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
Invoke-Change "put the $(@($C.firewall).Count) inbound firewall rules of the group $($C.firewall_group) on $($C.adapter) (the proxy's port from the VM alone, no program named; the rest blocked)" {
    Remove-NetFirewallRule -Group $C.firewall_group -ErrorAction SilentlyContinue
    foreach ($r in $C.firewall) {
        $a = @{ DisplayName = $r.name; Group = $C.firewall_group; Direction = 'Inbound'; Action = $r.action
                InterfaceAlias = $C.adapter; Protocol = $r.protocol; RemoteAddress = ($r.remote -split ','); Profile = 'Any' }
        if ($r.local_port -ne 'Any') { $a.LocalPort = ($r.local_port -split ',') }
        if ($r.local -ne 'Any') { $a.LocalAddress = $r.local }
        if ($r.protocols) {
            # One rule takes one protocol: one block rule for each number.
            foreach ($n in $r.protocols) { $a.Protocol = [string]$n; $a.DisplayName = "$($r.name) $n"; New-NetFirewallRule @a | Out-Null }
        } else {
            New-NetFirewallRule @a | Out-Null
        }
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
                Say "PowerShell window, in $($script:Repo), start the host side and leave it running:"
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
    Say "the VM $($C.vm_name) is there: kept (its port ACLs checked). Rebuild it from the page for a fresh one."
} else {
    New-SeedIso $C $Python
    New-ArkVm $C $C.boot_iso
    Invoke-Change "start $($C.vm_name): it installs with nobody at the keyboard" { Start-VM -Name $C.vm_name }
}
Say 'done. The install takes 15 to 30 minutes (watch it if you like: vmconnect.exe localhost <the VM>).'
Say 'Then, with the host side running: .venv\Scripts\python -m action_agent netcheck   (it must pass: only the proxy answers)'
