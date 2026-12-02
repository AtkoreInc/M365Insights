<#
.SYNOPSIS
    Deploy a new portal build to production without touching collected data.

.DESCRIPTION
    Run from the extracted package folder, on the production server, with the
    app STOPPED in iVistaar:

        cd C:\temp-portal\m365-insights-portal
        .\scripts\deploy_production.ps1

    What it does, in order:
      1. Backs up the live database and checks the backup is the same size.
         Stops if the backup fails - nothing is deployed without one.
      2. Copies the new code into the iVistaar source folder. Never copies a
         data folder, a database or a .env, and never deletes anything in
         the destination (robocopy /E, not /MIR).
      3. Adds any missing settings to the .env files (backing each up first).
         Existing lines are never changed.

    What it never does: write to, move or replace the database.

    Afterwards: deploy / start the app in iVistaar as usual and check the
    Copilot Adoption trend still shows its history.
#>
[CmdletBinding()]
param(
    [string]$Target = 'D:\Projects\CoPilotInsights',
    [string]$LiveApp = 'D:\iVistaar\apps\m365insights',
    [string]$BackupDir = 'D:\M365InsightsBackup'
)

$ErrorActionPreference = 'Stop'
$package = Split-Path -Parent $PSScriptRoot
$stamp = Get-Date -Format 'yyyyMMdd-HHmm'

if (-not (Test-Path -LiteralPath (Join-Path $package 'm365insights'))) {
    throw "Run this from the extracted package. Expected the m365insights folder under $package"
}

# --- 1. Back up the live database ----------------------------------------

$database = Join-Path $LiveApp 'data\m365insights.db'
$envFile = Join-Path $LiveApp '.env'
if (Test-Path -LiteralPath $envFile) {
    $configured = Select-String -LiteralPath $envFile -Pattern '^\s*DATABASE_PATH\s*=\s*(.+)$' |
        Select-Object -First 1
    if ($configured) {
        $value = $configured.Matches[0].Groups[1].Value.Trim().Trim('"')
        if ([System.IO.Path]::IsPathRooted($value)) { $database = $value }
    }
}

if (-not (Test-Path -LiteralPath $database)) {
    throw "Live database not found at $database. Nothing was changed. Check -LiveApp."
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
$backup = Join-Path $BackupDir "m365insights-$stamp.db"
Copy-Item -LiteralPath $database -Destination $backup
foreach ($suffix in '-wal', '-shm') {
    if (Test-Path -LiteralPath "$database$suffix") {
        Copy-Item -LiteralPath "$database$suffix" -Destination "$backup$suffix"
    }
}
$original = (Get-Item -LiteralPath $database).Length
$copied = (Get-Item -LiteralPath $backup).Length
if ($original -ne $copied) {
    throw "Backup size $copied does not match the database ($original). Nothing was deployed."
}
Write-Host "1. Database backed up: $backup ($copied bytes)" -ForegroundColor Green

# --- 2. Copy the code ----------------------------------------------------

robocopy $package $Target /E /XD .venv venv data .git __pycache__ .pytest_cache /XF .env *.db *.db-wal *.db-shm /NFL /NDL /NJH /NP | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "Copy failed (robocopy exit $LASTEXITCODE). The database was not touched; the backup is $backup"
}
Write-Host "2. Code copied to $Target (data and settings untouched)" -ForegroundColor Green

# --- 3. Add missing settings ---------------------------------------------

$required = [ordered]@{
    'CALL_QUEUE_EXPORT_PATH'   = 'D:\M365InsightsData\call_queues.json'
    'CALL_QUEUE_MAX_AGE_HOURS' = '192'
}
foreach ($file in @((Join-Path $Target '.env'), $envFile) | Select-Object -Unique) {
    if (-not (Test-Path -LiteralPath $file)) { continue }
    $text = Get-Content -LiteralPath $file -Raw
    $missing = @($required.Keys | Where-Object { $text -notmatch "(?m)^\s*$_\s*=" })
    if ($missing.Count -eq 0) {
        Write-Host "3. $file already has the call queue settings"
        continue
    }
    Copy-Item -LiteralPath $file -Destination "$file.bak-$stamp"
    $lines = @('', '# Teams Voice: call queue health (added by deploy_production.ps1)')
    $lines += $missing | ForEach-Object { "$_=$($required[$_])" }
    Add-Content -LiteralPath $file -Value $lines
    Write-Host "3. Added $($missing -join ', ') to $file" -ForegroundColor Green
}
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $required['CALL_QUEUE_EXPORT_PATH']) | Out-Null

Write-Host ''
Write-Host 'Done. Now deploy / start the app in iVistaar as usual and check the'
Write-Host 'Copilot Adoption trend still shows its history.'
Write-Host ''
Write-Host 'Only if something is wrong - stop the app, then:'
Write-Host "  Copy-Item '$backup' '$database' -Force"
