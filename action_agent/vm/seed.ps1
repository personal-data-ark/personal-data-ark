<#
.SYNOPSIS
The seed ISO for a rebuild run by the VM's SYSTEM task (Part J3, DR-64): run as the user, never elevated.

.DESCRIPTION
The page's controller (action_agent/tasks.py, prepare_seed) renders the seed's user-data and meta-data
with a new door-to-agent key into the user's own staging folder, then runs this to put them on a disc
labelled "cidata" (Windows' own IMAPI2, as build.ps1 and a direct rebuild do), and records the ISO's and
the key's SHA-256 in seed.json. The rebuild task checks all three before it copies the ISO and the key
into the VM's folder. This touches nothing of Hyper-V, the network or the VM's folder, and needs no
administrator:

    powershell.exe -ExecutionPolicy Bypass -File action_agent\vm\seed.ps1 -Folder <staging>\files -Iso <staging>\seed.iso
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Folder,
    [Parameter(Mandatory = $true)][string]$Iso
)

. (Join-Path $PSScriptRoot 'common.ps1')
if (-not (Test-Path -LiteralPath $Folder -PathType Container)) { Stop-Here "no folder $Folder to put on the disc" }
if (Test-Path -LiteralPath $Iso) { Stop-Here "$Iso is there already: the controller clears the staging folder first" }
Save-CidataIso $Folder $Iso
Say "made $Iso (label cidata)"
