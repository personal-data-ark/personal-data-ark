# The demo from a clean clone, in one command (stage L): Windows PowerShell 5.1 or PowerShell 7.
# scripts/demo.sh is the same for sh. Made-up life only: nothing of yours is read.
#
#   powershell -ExecutionPolicy Bypass -File scripts\demo.ps1              the data store, the made-up life,
#                                                    the page's server, the gateway and the connector (project ark-demo; refused unless the settings say made-up life alone)
#   ... -File scripts\demo.ps1 -PageLocal            and the page on http://127.0.0.1:7403
#   ... -File scripts\demo.ps1 -Assistant            and the assistant on the Ark's own Ollama: pulls the model
#                                                    once (about 6.6 GB); an NVIDIA GPU with 10-12 GB suits it. On
#                                                    less (8 GB) it warns and goes on, slower; settings.yaml's
#                                                    assistant.small_gpu makes it smaller (DR-143, DR-144)
#   ... -File scripts\demo.ps1 -Standin              the assistant on the stand-in model instead (no GPU, no
#                                                    download): scripted answers; the tests' project (ark-test)
#   ... -File scripts\demo.ps1 -Down                 take it down (every volume stays)
#   ... -File scripts\demo.ps1 -Down -Wipe           and remove the made-up life's own volumes (demo-life, demo-ca,
#                                                    demo-tls) alone, never the store's data or another volume of
#                                                    the Ark; refused when the settings say the Ark holds your own
#                                                    data. With -Standin: the tests' project, every volume of it
#
# What it does: checks Docker and Compose, makes .venv with the pinned requirements, builds the page (with
# Node.js here, or else in a Node.js container), checks the settings, and starts the containers. With -Assistant, before the start it
# says what the GPU has against what the settings' model wants (a warning, never a refusal), and after it
# makes one short timed call: the model's load time, the time to its first token, tokens a second. Going
# online (the tunnel, the page on your phone, Claude connected) is deploy/README.md's "The connector on the
# internet".
[CmdletBinding()]
param(
    [switch]$PageLocal,
    [switch]$Assistant,
    [switch]$Standin,
    [switch]$Down,
    [switch]$Wipe
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 3

$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "demo: '$Exe $($Arguments -join ' ')' failed (exit $LASTEXITCODE)" }
}

function Invoke-Quiet {
    # A command whose exit code alone is wanted: Windows PowerShell 5.1 makes a native command's redirected error
    # output an error record, which 'Stop' made fatal ("import yaml" in a fresh .venv stopped the script: DR-305).
    param([string]$Exe, [string[]]$Arguments)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Exe @Arguments *> $null } finally { $ErrorActionPreference = $saved }
}

if ($Assistant -and $Standin) { throw 'demo: -Assistant and -Standin are two ways to run the assistant: pick one' }
# The made-up life's own volumes in `ark-demo`: what -Down -Wipe removes there, and nothing else (the store's data,
# the page's approval key, the connector's state and the rest are the Ark's, whatever it holds).
$demoVolumes = @('demo-life', 'demo-ca', 'demo-tls')
$project = 'ark-demo'
$files = @('-f', 'deploy/compose.yaml', '-f', 'deploy/compose.connector.yaml')
if ($PageLocal) { $files += @('-f', 'deploy/compose.page-dev.yaml') }
if ($Assistant) { $files += @('-f', 'deploy/compose.assistant.yaml') }
if ($Standin) {
    $project = 'ark-test'
    $files += @('-f', 'deploy/compose.assistant.yaml', '-f', 'assistant/tests/standin.compose.yaml')
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'demo: Docker was not found: install Docker Desktop, then run this again'
}
Invoke-Quiet docker @('info')
if ($LASTEXITCODE -ne 0) { throw 'demo: Docker is not running: start Docker Desktop, then run this again' }

$py = Join-Path $root '.venv\Scripts\python.exe'
$base = $null
if (-not (Test-Path -LiteralPath $py)) {
    # Windows' "python" can be a shortcut that only opens the Microsoft Store: a candidate that does not run is
    # skipped, so a real Python later on PATH, or the "py" launcher, is found.
    $old = $null
    foreach ($candidate in @(Get-Command python, py -All -ErrorAction SilentlyContinue)) {
        Invoke-Quiet $candidate.Source @('-c', 'import sys')
        if ($LASTEXITCODE -ne 0) { continue }
        Invoke-Quiet $candidate.Source @('-c', 'import sys; sys.exit(sys.version_info < (3, 10))')
        if ($LASTEXITCODE -eq 0) { $base = $candidate; break }
        $saved = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        try { $old = & $candidate.Source -c 'import platform; print(platform.python_version())' 2>$null }
        finally { $ErrorActionPreference = $saved }
    }
    if (-not $base) {
        if ($old) { throw "demo: Python 3.10 or newer is needed (found $old)" }
        throw 'demo: Python 3.10 or newer was not found (python.org with "Add python.exe to PATH" ticked, or winget install Python.Python.3.12)'
    }
}

# A checkout while the live Ark runs from its release copy (DR-118): the Ark is the copy's alone, so the
# demo neither starts, recreates nor takes it down from here (DR-125); -Standin (the tests' project) still runs.
# Asked before anything is made here, a .venv included (the check needs no package: DR-134).
if ($project -eq 'ark-demo') {
    $checker = if ($base) { $base.Source } else { $py }
    & $checker -m pda.release check demo
    if ($LASTEXITCODE -ne 0) { throw 'demo: refused here: the live Ark runs from its release copy (above)' }
}

if ($base) {
    if ($Down) {
        $py = $base.Source    # taking it down makes no .venv: this Python reads the settings (PyYAML) or the wipe is refused
    } else {
        Invoke-Checked $base.Source @('-m', 'venv', '.venv')
    }
}

$envArgs = @()
$envFile = $null
if ($project -eq 'ark-test') {
    # The tests' project on its own store subnet (DR-63), as the conformance suite runs it.
    $envFile = Join-Path ([IO.Path]::GetTempPath()) ("ark-demo-" + [guid]::NewGuid().ToString('N') + '.env')
    $lines = & $py -m pda.settings env --test | Where-Object { $_ -match '^PDA_STORE_(SUBNET|GATEWAY)=' }
    [IO.File]::WriteAllLines($envFile, [string[]]$lines)
    $envArgs = @('--env-file', $envFile)
}

try {
    $compose = @('compose', '-p', $project) + $envArgs + $files + @('--profile', 'demo')
    if ($Down) {
        if (-not $Wipe) {
            Invoke-Checked docker ($compose + @('down', '--remove-orphans'))
        } elseif ($project -eq 'ark-test') {
            Invoke-Checked docker ($compose + @('down', '-v', '--remove-orphans'))   # the tests' own volumes
        } else {
            # Your own data in `ark-demo` is refused by the settings; were it there anyway, the made-up life's alone go.
            & $py -m pda.settings demo-only
            if ($LASTEXITCODE -ne 0) {
                throw ('demo: -Wipe refused: these settings say this Ark holds your own data (or could not be ' +
                       'read), so no volume is removed; -Down alone takes it down')
            }
            Invoke-Checked docker ($compose + @('down', '--remove-orphans'))
            foreach ($volume in $demoVolumes) {
                Invoke-Checked docker @('volume', 'rm', '--force', "${project}_$volume")
            }
            Write-Host ("demo: removed the made-up life's own volumes ($($demoVolumes -join ' ')); the store's data " +
                        'and every other volume stay')
        }
        return
    }

    # Windows: the pins (requirements.lock is resolved for the Linux images, without Windows' pywin32 and colorama).
    $install = @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '-r', 'requirements.txt')
    if ($project -eq 'ark-demo') {
        # `ark-demo` is the demo's project (round 2 review, infrastructure L1): on an Ark that holds your own
        # data the demo's start would recreate its services from deploy/.env with compose.yaml and the connector
        # alone (no tunnel, push or page sidecar), so it starts only where the settings serve the made-up life alone.
        Invoke-Quiet $py @('-c', 'import yaml')
        if ($LASTEXITCODE -ne 0) { Invoke-Checked $py $install }     # a fresh .venv: the settings' reader first
        & $py -m pda.settings demo-only
        if ($LASTEXITCODE -ne 0) {
            throw ('demo: refused: these settings say this Ark holds your own data (or could not be read), and the ' +
                   'demo starts in the compose project ark-demo, which would recreate your services without their tunnel, ' +
                   'push and page sidecars; start your Ark as deploy/README.md says (or -Standin, the tests'' project)')
        }
    }
    Invoke-Checked $py $install
    Invoke-Checked $py @('-m', 'pda.settings', 'check')
    # The folder the page mounts, made as you before compose starts the page (round 10): never Docker's own
    Invoke-Checked $py (@('-m', 'pda.settings', 'page-folder') + $envArgs)

    if (Get-Command npm -ErrorAction SilentlyContinue) {
        Push-Location web/app
        try {
            Invoke-Checked npm @('ci', '--no-audit', '--no-fund', '--ignore-scripts')   # the build needs no install script
            Invoke-Checked npm @('run', 'build')
        } finally { Pop-Location }
    } else {
        # no Node.js here: the same build in a throwaway Node.js container (DR-389), as the installer's start does
        & $py -m pda.install.page_build
        if ($LASTEXITCODE -ne 0) { Write-Host 'demo: the page is not built (above); the rest of the demo starts' }
    }

    if ($Assistant) {
        # The settings' model, window and cache type, handed to compose (DR-144): deploy/.env may be older or absent.
        foreach ($line in (& $py -m pda.gpu env)) {
            if ($line -match '^(PDA_ASSISTANT_[A-Z_]+)=(.+)$') { Set-Item -Path "env:$($Matches[1])" -Value $Matches[2] }
        }
        if ($LASTEXITCODE -ne 0) { throw 'demo: the assistant''s settings could not be read (above)' }
        # The GPU against the model (DR-143): a warning on a smaller card, never a refusal.
        & $py -m pda.gpu check
        Invoke-Checked docker @('compose', '-p', $project, '-f', 'deploy/compose.yaml', '-f', 'deploy/compose.assistant.yaml',
                                '--profile', 'model-pull', 'run', '--rm', 'ollama-pull')
        Invoke-Quiet docker @('network', 'rm', "${project}_model-pull-egress")
    }

    $services = @('gateway', 'connector', 'sources', 'page')
    if ($Assistant -or $Standin) { $services += @('assistant', 'assistant-ask') }
    Invoke-Checked docker ($compose + @('up', '-d', '--build', '--wait', '--wait-timeout', '600') + $services)
    Write-Host "demo: up (compose project $project): $($services -join ' ')"
    if ($Assistant) {
        # One short timed call through the model's door (DR-145): numbers alone, never the answer's words.
        Write-Host 'demo: timing one short call (the first loads the model) ...'
        & docker ($compose + @('exec', '-T', 'model-door', 'python', '/door/model_door.py', 'time'))
        if ($LASTEXITCODE -ne 0) { Write-Host 'demo: the timed call did not answer; the assistant may still be loading' }
    }
    if ($PageLocal) { Write-Host 'demo: the page is on http://127.0.0.1:7403' }
    Write-Host 'demo: next, deploy/README.md: the page on your phone, and the connector on the internet for Claude'
} finally {
    if ($envFile) { Remove-Item -LiteralPath $envFile -Force -ErrorAction SilentlyContinue }
}
