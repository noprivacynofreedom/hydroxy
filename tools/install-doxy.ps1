# Installs Doxy for the current Windows user. No administrator needed (the optional TUN service asks for it itself).
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $env:LOCALAPPDATA 'Doxy'

# the files must match the codes that came with them
$sums = Join-Path $here 'SHA256SUMS.txt'
if (Test-Path -LiteralPath $sums) {
    foreach ($line in Get-Content -LiteralPath $sums) {
        $hash, $file = $line -split '\s+', 2
        $path = Join-Path $here $file.Trim()
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $hash) { throw "$file does not match its code. Do not install; get a fresh copy." }
    }
    Write-Host 'File codes match.'
}

# Python 3 with tkinter
$python = Get-Command pythonw.exe -ErrorAction SilentlyContinue
if (-not $python) {
    Write-Host 'Python is not installed. Installing Python 3.12 from the Microsoft Store source (winget)...'
    winget install --id Python.Python.3.12 --source winget --accept-package-agreements --accept-source-agreements
    Write-Host 'Python installed. Close this window and run install-doxy.ps1 again.'
    exit 0
}

New-Item -ItemType Directory -Force (Join-Path $target 'core') | Out-Null
Copy-Item (Join-Path $here 'Doxy.pyzw') $target -Force
$bundled = Join-Path $here 'core\mihomo.exe'      # the USB stick carries the core when the source PC had one
if (Test-Path -LiteralPath $bundled) { Copy-Item $bundled (Join-Path $target 'core\mihomo.exe') -Force }
& python (Join-Path $target 'Doxy.pyzw') --install      # makes the Desktop shortcut and its icon
Write-Host ''
Write-Host "Installed in $target"
if (-not (Test-Path (Join-Path $target 'core\mihomo.exe'))) {
    Write-Host 'One more step: put mihomo.exe in the core folder (see README.txt), then open Doxy from the Desktop.'
} else {
    Write-Host 'Open Doxy from the Desktop.'
}
