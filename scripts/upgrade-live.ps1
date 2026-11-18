# Move the live stack to a tag (DR-118): Windows PowerShell 5.1 or PowerShell 7. scripts/upgrade-live.sh
# is the same for sh. Run from the development checkout; it changes the release copy alone.
#
#   powershell -ExecutionPolicy Bypass -File scripts\upgrade-live.ps1 v0.2.0    fetch, check out the tag in
#                    the release copy (refusing a branch, a commit or a changed copy), python -m store
#                    migrate, build and restart the live project from it, print what changed
#   ... -File scripts\upgrade-live.ps1 v0.2.0 --dry-run        say what it would do, run nothing
#   ... -File scripts\upgrade-live.ps1 v0.2.0 --release DIR    another release copy than <checkout>-live
#
# Every option: python -m pda.upgrade --help. deploy/README.md's "The live copy" says how to move a live
# stack that runs from a checkout onto its own copy, once.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = Join-Path $root '.venv/bin/python' }
if (-not (Test-Path $python)) {
    Write-Error "upgrade: no .venv in $root (scripts\demo.ps1 makes it)"
    exit 1
}
Push-Location $root
try {
    & $python -m pda.upgrade @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
