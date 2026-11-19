# Move the live stack to a tag (DR-118, DR-125, DR-126, DR-131): Windows PowerShell 5.1 or PowerShell 7.
# scripts/upgrade-live.sh is the same for sh. Run from the development checkout, in an ordinary window,
# never an elevated one (it refuses: DR-129); it changes the release copy alone.
#
#   powershell -ExecutionPolicy Bypass -File scripts\upgrade-live.ps1 v0.1.0 --prepare    the first move:
#                    make the release copy at the tag and stop (no build, migrate or restart); then move
#                    the live stack's private files into it (deploy/README.md, "The live copy")
#   powershell -ExecutionPolicy Bypass -File scripts\upgrade-live.ps1 v0.2.0    fetch (refusing a branch, a
#                    commit, a changed copy, one git cannot read, or one without its settings.yaml and
#                    deploy/.env), build the page and the images from a worktree of the copy at the tag,
#                    beside the running stack; then switch the copy to the tag, python -m store migrate,
#                    restart the live project from it and wait until it is healthy, print what changed; a
#                    failure before the switch changes nothing, after it puts the copy (and the old stack) back
#   ... -File scripts\upgrade-live.ps1 v0.2.0 --dry-run        say what it would do, run nothing
#   ... -File scripts\upgrade-live.ps1 v0.2.0 --release DIR    another release copy than the one recorded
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
