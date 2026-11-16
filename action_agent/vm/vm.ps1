<#
.SYNOPSIS
The action agent's VM: its state, start, stop, rebuild (stage J, DR-55). A rebuild needs an administrator.

.DESCRIPTION
Run by the page's controller (python -m action_agent host), with one of four fixed argument lists,
as the user, who is in the "Hyper-V Administrators" group; or by hand. State, start and stop need no
administrator. A rebuild writes into the VM's folder (the seed, the key, the disk), which only SYSTEM
and the Administrators may change (Part J2's second review, A): it stops unless run elevated (in
Windows PowerShell opened as administrator; a SYSTEM task, stage J3, will run it for the page):

    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action State
    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Start
    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Stop
    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Rebuild [-DryRun]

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
    [string]$Python = ''
)

. (Join-Path $PSScriptRoot 'common.ps1')
$script:Plan = [bool]$DryRun
if (-not $Python) { $Python = Join-Path $script:Repo '.venv\Scripts\python.exe' }
$C = Get-ArkConfig $Python

function Write-State {
    $vm = Get-ArkVm $C
    $state = if (-not $vm) { 'Missing' } elseif (Test-ArkOwned $vm $C) { "$($vm.State)" } else { 'NotOurs' }
    Write-Output (@{ state = $state } | ConvertTo-Json -Compress)
}

$found = Get-ArkVm $C
if ($Action -ne 'State' -and $found -and -not (Test-ArkOwned $found $C)) {
    Write-State
    Stop-Here "the VM $($C.vm_name) was not made by build.ps1 for these settings (its Notes lack the marker): nothing done"
}

switch ($Action) {
    'State' { }
    'Start' {
        if (-not $found -and -not $script:Plan) { Write-State; Stop-Here "no VM named $($C.vm_name): build it first (build.ps1)" }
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
            Stop-Here ("a rebuild writes into $($C.vm_dir), which only SYSTEM and the Administrators may change: run it in " +
                       "Windows PowerShell opened as administrator (powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\vm.ps1 -Action Rebuild)")
        }
        $switch = Get-ArkSwitch $C
        if (-not $script:Plan -and -not $switch) { Write-State; Stop-Here "no switch $($C.switch_name): run build.ps1 first (as administrator)" }
        if (-not $script:Plan -and -not (Test-ArkOwned $switch $C)) {
            Write-State; Stop-Here "the switch $($C.switch_name) was not made by build.ps1 for these settings: nothing done"
        }
        if (-not $script:Plan -and -not (Test-Path -LiteralPath $C.boot_iso)) {
            Write-State; Stop-Here "no unattended ISO in $($C.vm_dir): run build.ps1 first"
        }
        if (-not $script:Plan -and -not (Test-BootIso $C)) {
            Write-State; Stop-Here "the unattended ISO in $($C.vm_dir) is not the one build.ps1 made (its SHA-256 differs): run build.ps1 again"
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
        New-SeedIso $C $Python
        New-ArkVm $C $C.boot_iso
        Invoke-Change "start $($C.vm_name): it installs with nobody at the keyboard" { Start-VM -Name $C.vm_name }
    }
}
Write-State
