# The VM scripts' tests (test_scripts.py): read the scripts' syntax tree, and run one in a dry run
# with every command it names (but a few that only print, join paths or read JSON, and its own
# functions) replaced by a guard that says its name and stops the run. Nothing of Hyper-V, the
# network, the firewall or the disk can run under it, whatever the script does.
param(
    [Parameter(Mandatory = $true)][string]$Mode,       # 'tree' or 'run'
    [Parameter(Mandatory = $true)][string]$Scripts,    # every script the run may load, joined by '|'
    [string]$Target = '',
    [string]$TargetArgs = ''                           # the target's arguments, joined by '|'
)
$ErrorActionPreference = 'Stop'
# The tests' own ProgramData (J3's fourth review, L5): under this guard the scripts' Get-ArkProgramData answers
# it, never this machine's. The tests' conftest.py names it (PDA_TEST_PROGRAM_DATA); without it, nothing runs.
if (-not $env:PDA_TEST_PROGRAM_DATA) { Write-Output 'GUARD:no-program-data'; exit 96 }
$global:ArkTestGuard = @{ ProgramData = $env:PDA_TEST_PROGRAM_DATA }
$ScriptList = @($Scripts.Split('|'))
$ArgList = @($TargetArgs.Split('|') | Where-Object { $_ -ne '' })
$safe = @('Write-Host', 'Write-Output', 'Join-Path', 'Resolve-Path', 'Test-Path', 'ConvertFrom-Json', 'ConvertTo-Json',
          'Where-Object', 'Select-Object', 'Push-Location', 'Pop-Location', 'ForEach-Object', 'Out-Null')
$own = @()
$found = @()
$trees = @()
foreach ($s in $ScriptList) {
    $tokens = $null
    $errors = $null
    $ast = [Management.Automation.Language.Parser]::ParseFile($s, [ref]$tokens, [ref]$errors)
    if ($errors.Count) { Write-Output "PARSE:$($s):$($errors[0].Message)"; exit 3 }
    $trees += $ast
    $own += @($ast.FindAll({ $args[0] -is [Management.Automation.Language.FunctionDefinitionAst] }, $true) | ForEach-Object { $_.Name })
    $found += @($ast.FindAll({ $args[0] -is [Management.Automation.Language.CommandAst] }, $true))
}

if ($Mode -eq 'tree') {
    # Each command call, with the wrapper it runs inside (Invoke-Change, Read-State or none) and
    # whether it sits under `if (-not $script:Plan)`; and each script's parameters.
    foreach ($c in $found) {
        $name = $c.GetCommandName()
        if (-not $name) { continue }
        $wrap = 'none'
        $dryGuarded = $false
        $p = $c.Parent
        while ($p) {
            if ($p -is [Management.Automation.Language.ScriptBlockExpressionAst] -and $p.Parent -is [Management.Automation.Language.CommandAst]) {
                $outer = $p.Parent.GetCommandName()
                if ($outer -in @('Invoke-Change', 'Read-State') -and $wrap -eq 'none') { $wrap = $outer }
            }
            if ($p -is [Management.Automation.Language.IfStatementAst]) {
                foreach ($clause in $p.Clauses) {
                    if ($clause.Item1.Extent.Text -match '^\(?-not \$script:Plan') { $dryGuarded = $true }
                }
            }
            $p = $p.Parent
        }
        Write-Output ("CALL:{0}:{1}:{2}:{3}" -f [IO.Path]::GetFileName($c.Extent.File), $name, $wrap, $dryGuarded)
    }
    foreach ($t in $trees) {
        if ($t.ParamBlock) {
            foreach ($q in $t.ParamBlock.Parameters) {
                $set = @($q.Attributes | Where-Object { $_.TypeName.Name -eq 'ValidateSet' } | ForEach-Object { $_.PositionalArguments.Value }) -join ','
                Write-Output ("PARAM:{0}:{1}:{2}:{3}" -f [IO.Path]::GetFileName($t.Extent.File), $q.Name.VariablePath.UserPath, $q.StaticType.Name, $set)
            }
        }
    }
    exit 0
}

$guards = @($found | ForEach-Object { $_.GetCommandName() } | Where-Object { $_ -and $_ -notin $safe -and $_ -notin $own } | Sort-Object -Unique)
foreach ($n in $guards) {
    Set-Item -Path "function:global:$n" -Value ([scriptblock]::Create("[Console]::Out.WriteLine('GUARD:$n'); exit 97"))
}
Write-Output ("GUARDED:" + ($guards -join ','))
$hash = @{}
for ($i = 0; $i -lt $ArgList.Count; $i += 2) {
    $key = $ArgList[$i].TrimStart('-')
    $value = $ArgList[$i + 1]
    if ($value -eq '$true') { $hash[$key] = $true } else { $hash[$key] = $value }
}
& $Target @hash
exit $LASTEXITCODE
