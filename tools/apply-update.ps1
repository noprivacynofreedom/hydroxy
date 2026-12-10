# Puts the freshly built dist\Hydroxy.pyzw in place and moves the old Droxy and Doxy names aside. Exit Hydroxy first (tray icon, Exit).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$new = Join-Path $root 'dist\Hydroxy.pyzw'
$app = Join-Path $root 'Hydroxy.pyzw'
$legacy = Join-Path $root 'Droxy.pyzw'        # the name before 2 December 2026
$legacy2 = Join-Path $root 'Doxy.pyzw'        # the name before 10 December 2026
if (-not (Test-Path -LiteralPath $new)) { Write-Host 'Nothing to apply: dist\Hydroxy.pyzw is missing.'; exit 1 }
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' or Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*$app*" -or $_.CommandLine -like "*$legacy*" -or $_.CommandLine -like "*$legacy2*" }
if ($running) { Write-Host 'Hydroxy is still running. Right-click its tray icon, choose Exit, then run this again.'; exit 1 }
New-Item -ItemType Directory -Force (Join-Path $root '_old\unused') | Out-Null
foreach ($old in $app, $legacy2, $legacy) {
    if (Test-Path -LiteralPath $old) {      # to go back, copy it over Hydroxy.pyzw
        Copy-Item -LiteralPath $old -Destination (Join-Path $root '_old\Hydroxy.last.pyzw') -Force
        break
    }
}
Copy-Item -LiteralPath $new -Destination $app -Force
if ((Get-FileHash $new).Hash -ne (Get-FileHash $app).Hash) { Write-Host 'The copy did not match.'; exit 1 }
if (Test-Path -LiteralPath $legacy) { Move-Item -LiteralPath $legacy -Destination (Join-Path $root '_old\unused\Droxy.pyzw') -Force }
if (Test-Path -LiteralPath $legacy2) { Move-Item -LiteralPath $legacy2 -Destination (Join-Path $root '_old\unused\Doxy.pyzw') -Force }
# new Desktop shortcut named Hydroxy, with its icon kept under data\icons; the old Droxy shortcut is removed
& python $app --install
$desktop = [Environment]::GetFolderPath('Desktop')
foreach ($name in 'Droxy.lnk', 'Doxy.lnk') {
    $old = Join-Path $desktop $name
    if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
}
$link = Join-Path $desktop 'Hydroxy.lnk'
$icon = (New-Object -ComObject WScript.Shell).CreateShortcut($link).IconLocation
if ($icon -like '*\data\icons\*') {
    # the old icon files at the top level are no longer used
    foreach ($pattern in 'droxy*.ico', 'doxy*.ico', 'hydroxy*.ico') {
        Get-ChildItem -LiteralPath $root -Filter $pattern -File |
            Move-Item -Destination (Join-Path $root '_old\unused') -Force
    }
}
Write-Host 'Updated. Open Hydroxy from your shortcut.'
