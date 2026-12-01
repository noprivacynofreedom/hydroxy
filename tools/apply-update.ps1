# Puts the freshly built dist\Droxy.pyzw in place. Exit Droxy first (tray icon, Exit).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$new = Join-Path $root 'dist\Droxy.pyzw'
$app = Join-Path $root 'Droxy.pyzw'
if (-not (Test-Path -LiteralPath $new)) { Write-Host 'Nothing to apply: dist\Droxy.pyzw is missing.'; exit 1 }
$running = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' or Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*$app*" }
if ($running) { Write-Host 'Droxy is still running. Right-click its tray icon, choose Exit, then run this again.'; exit 1 }

New-Item -ItemType Directory -Force (Join-Path $root '_old\unused') | Out-Null
Copy-Item -LiteralPath $app -Destination (Join-Path $root '_old\Droxy.last.pyzw') -Force   # to go back, copy it over Droxy.pyzw
Copy-Item -LiteralPath $new -Destination $app -Force
if ((Get-FileHash $new).Hash -ne (Get-FileHash $app).Hash) { Write-Host 'The copy did not match.'; exit 1 }

# new Desktop shortcut, with its icon kept under data\icons
& python $app --install
$link = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Droxy.lnk'
$icon = (New-Object -ComObject WScript.Shell).CreateShortcut($link).IconLocation
if ($icon -like '*\data\icons\*') {
    # the old icon files at the top level are no longer used
    Get-ChildItem -LiteralPath $root -Filter 'droxy*.ico' -File |
        Move-Item -Destination (Join-Path $root '_old\unused') -Force
}
Write-Host 'Updated. Open Droxy from your shortcut.'
