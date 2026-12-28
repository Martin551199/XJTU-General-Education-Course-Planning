param([string]$Fault, [string]$Directory)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Directory).Path
$tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
if ((Split-Path -Parent $root) -ne $tempRoot) { throw "Expected a disposable test directory" }
$updates = Join-Path $root 'updates'
$planFile = Join-Path $updates 'update-plan.json'
$settings = Get-Content -LiteralPath $planFile -Raw -Encoding UTF8 | ConvertFrom-Json
if ($settings.installDir -ne (Join-Path $root 'install') -or
    $settings.stageDir -ne (Join-Path $updates 'stage') -or
    $settings.payloadDir -ne $settings.stageDir -or $settings.zipPath) {
    throw "Unexpected test plan"
}

function Start-Process {
    if ($Fault -ne 'ready') { throw 'Simulated launch failure' }
    $ready = Join-Path $updates ('ready-' + $settings.sessionId)
    [IO.File]::WriteAllText($ready, 'ok')
    return [PSCustomObject]@{ HasExited = $false }
}
function Start-Sleep {}
function Get-Process { return $true }
function Copy-Item {
    if ($Fault -eq 'copy' -and $args -contains '-Recurse') { throw 'Simulated partial copy' }
    Microsoft.PowerShell.Management\Copy-Item @args
}
function Move-Item {
    if ($Fault -eq 'restore' -and $args[1] -like '*_update_backup_*') { throw 'Simulated file lock' }
    Microsoft.PowerShell.Management\Move-Item @args
}
& (Join-Path $updates 'apply_update.ps1') -PlanPath $planFile
exit $LASTEXITCODE
