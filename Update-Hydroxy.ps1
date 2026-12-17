# Update Hydroxy: back up the current app, install the new build from dist\, and check each step.
#
# Run from the repo folder:
#   .\Update-Hydroxy.ps1            install the new build
#   .\Update-Hydroxy.ps1 -Restore   put back the newest backup
#
# Backups go to _old\backups\<date-time>\ and only the 2 newest are kept.
# config.json and data\ are never changed.

param([switch]$Restore)

$ErrorActionPreference = 'Stop'
$root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$app     = Join-Path $root 'Hydroxy.pyzw'
$config  = Join-Path $root 'config.json'
$new     = Join-Path $root 'dist\Hydroxy.pyzw'
$backups = Join-Path $root '_old\backups'
$keep    = 2

function Step($n, $total, $text) { Write-Host ''; Write-Host "[$n/$total] $text" -ForegroundColor Cyan }
function Ok($text)   { Write-Host "      [OK]   $text" -ForegroundColor Green }
function Stop-Now($text) { Write-Host "      [STOP] $text" -ForegroundColor Red; exit 1 }

function Hash($path) { (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash }

function Hydroxy-Running {
    $procs = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue
    return [bool]($procs | Where-Object { $_.CommandLine -like '*Hydroxy.pyzw*' -or $_.CommandLine -like '*hydroxy*' })
}

function Backups-Sorted {
    if (-not (Test-Path -LiteralPath $backups)) { return @() }
    return @(Get-ChildItem -LiteralPath $backups -Directory | Sort-Object Name -Descending)
}

# ---------- restore ----------
if ($Restore) {
    Write-Host 'Restore the newest backup' -ForegroundColor Yellow
    Step 1 3 'Find the newest backup'
    $latest = Backups-Sorted | Select-Object -First 1
    if (-not $latest) { Stop-Now 'No backup found in _old\backups. Nothing was changed.' }
    Ok "found $($latest.Name)"

    Step 2 3 'Check Hydroxy is closed'
    if (Hydroxy-Running) { Stop-Now 'Hydroxy is still running. Close it (window and tray), then run this again.' }
    Ok 'Hydroxy is closed'

    Step 3 3 'Put the backup back'
    Copy-Item -LiteralPath (Join-Path $latest.FullName 'Hydroxy.pyzw') -Destination $app -Force
    if ((Hash $app) -ne (Hash (Join-Path $latest.FullName 'Hydroxy.pyzw'))) { Stop-Now 'The copy does not match the backup. Check the file by hand.' }
    Ok 'restored and checked'
    Write-Host ''
    Write-Host 'Done. Start Hydroxy from its Desktop shortcut.' -ForegroundColor Green
    exit 0
}

# ---------- install ----------
Write-Host 'Update Hydroxy' -ForegroundColor Yellow

Step 1 6 'Check the new build and Python are here'
if (-not (Test-Path -LiteralPath $new)) { Stop-Now "No new build at dist\Hydroxy.pyzw. Build it first: python tools\make_release.py" }
Ok "found dist\Hydroxy.pyzw ($([math]::Round((Get-Item -LiteralPath $new).Length / 1KB)) KB)"
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { Stop-Now 'Python 3 is not on PATH. Install Python 3.12 from python.org and tick "Add python.exe to PATH", then run this again.' }
$ver = (& python --version) 2>&1
if ($ver -notmatch 'Python 3\.(\d+)' -or [int]$Matches[1] -lt 12) { Stop-Now "Python 3.12 or newer is needed; found: $ver" }
Ok "$ver on PATH"

Step 2 6 'Check Hydroxy is closed'
while (Hydroxy-Running) {
    Write-Host '      Hydroxy is running. Close it (window and tray), then press Enter here.' -ForegroundColor Yellow
    Read-Host | Out-Null
}
Ok 'Hydroxy is closed'

Step 3 6 'Back up the current app and config'
$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$dest = Join-Path $backups $stamp
New-Item -ItemType Directory -Force -Path $dest | Out-Null
if (Test-Path -LiteralPath $app) {
    Copy-Item -LiteralPath $app -Destination (Join-Path $dest 'Hydroxy.pyzw')
    if ((Hash $app) -ne (Hash (Join-Path $dest 'Hydroxy.pyzw'))) { Stop-Now 'The backup copy does not match. Nothing was installed.' }
    Ok "saved the current Hydroxy.pyzw to _old\backups\$stamp"
} else {
    Ok 'no current Hydroxy.pyzw to back up (first install)'
}
if (Test-Path -LiteralPath $config) {
    Copy-Item -LiteralPath $config -Destination (Join-Path $dest 'config.json')
    Ok 'saved config.json too'
}

Step 4 6 "Keep the $keep newest backups"
$all = Backups-Sorted
$old = @($all | Select-Object -Skip $keep)
foreach ($folder in $old) {
    # only folders inside _old\backups, never anything else
    if ($folder.FullName.StartsWith((Resolve-Path -LiteralPath $backups).Path)) {
        Remove-Item -LiteralPath $folder.FullName -Recurse -Force
        Ok "removed old backup $($folder.Name)"
    }
}
if ($old.Count -eq 0) { Ok "$($all.Count) backup(s) kept, nothing to remove" }
else { Ok "kept the $keep newest" }

Step 5 6 'Install the new build'
Copy-Item -LiteralPath $new -Destination $app -Force
if ((Hash $app) -ne (Hash $new)) { Stop-Now 'The installed file does not match dist\Hydroxy.pyzw. Run -Restore to go back.' }
Ok 'installed, and the file matches the build'

Step 6 6 'Finished'
Ok 'config.json and data\ were not changed'
Write-Host ''
Write-Host 'Test the connection:' -ForegroundColor Yellow
Write-Host '  1. Start Hydroxy from its Desktop shortcut.'
Write-Host '  2. Press Run full check (top right). Wait for it to finish.'
Write-Host '  3. Open Diagnostics > Hop test. Each row should be up, or say "Not tested" with a reason.'
Write-Host '  4. Open Diagnostics > Leaks. Any FAIL must be fixed before you rely on the connection.'
Write-Host '  5. Check the exit IP on Home is not your home IP (only if you use a proxy route).'
Write-Host ''
Write-Host 'Go back to the previous build at any time:  .\Update-Hydroxy.ps1 -Restore' -ForegroundColor Yellow
