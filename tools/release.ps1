# Makes a release zip that anyone on Windows 11 can unpack and install: dist\release\Doxy-<date>-win64.zip
# Run in an ordinary PowerShell window:   & .\tools\release.ps1
# What goes in the zip: the app, the TUN service build (if there is one), the installer, a short README and the SHA-256 codes.
# The mihomo core is NOT bundled (its licence and size); the README says where to get it.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$stamp = Get-Date -Format 'yyyy.MM.dd'
$name = "Doxy-$stamp-win64"
$out = Join-Path $root 'dist\release'
$stage = Join-Path $out $name

Write-Host 'Running the tests first...'
Push-Location (Join-Path $root 'src')
& python -B -m unittest discover -s tests 2>&1 | Select-Object -Last 4
if ($LASTEXITCODE -ne 0) { Pop-Location; throw 'Tests failed. No release made.' }
Write-Host 'Building the app...'
& python build.py
if ($LASTEXITCODE -ne 0) { Pop-Location; throw 'The build failed.' }
Pop-Location

if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item (Join-Path $root 'dist\Doxy.pyzw') $stage
$service = Join-Path $root 'tun\dist\droxy-tun.release.exe'
if (Test-Path -LiteralPath $service) { Copy-Item $service (Join-Path $stage 'droxy-tun.release.exe') }
Copy-Item (Join-Path $PSScriptRoot 'install-doxy.ps1') (Join-Path $stage 'install-doxy.ps1')
Copy-Item (Join-Path $root 'docs\USER_GUIDE.md') (Join-Path $stage 'USER_GUIDE.md') -ErrorAction SilentlyContinue

@"
DOXY  ($stamp)

1. Right-click install-doxy.ps1 and choose "Run with PowerShell".
   It checks for Python, puts Doxy in %LOCALAPPDATA%\Doxy and adds a Desktop shortcut.
2. Doxy needs the free mihomo core (mihomo.exe) to carry traffic.
   Download "mihomo-windows-amd64" from https://github.com/MetaCubeX/mihomo/releases,
   unzip it and put the file in %LOCALAPPDATA%\Doxy\core\mihomo.exe
3. Open Doxy from the Desktop. The map and switches work on their own;
   the VPN switch needs the Mullvad app, and the Pi checks need your own SSH key.

Check the files were not changed on the way: compare SHA256SUMS.txt with
  Get-FileHash <file> -Algorithm SHA256
"@ | Set-Content -LiteralPath (Join-Path $stage 'README.txt') -Encoding UTF8

Get-ChildItem -LiteralPath $stage -File | Where-Object Name -ne 'SHA256SUMS.txt' | ForEach-Object {
    "{0}  {1}" -f (Get-FileHash $_.FullName -Algorithm SHA256).Hash, $_.Name
} | Set-Content -LiteralPath (Join-Path $stage 'SHA256SUMS.txt') -Encoding ASCII

$zip = Join-Path $out "$name.zip"
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Compress-Archive -Path $stage -DestinationPath $zip
Write-Host ''
Write-Host "Release ready: $zip"
Write-Host ("Zip code (SHA-256): " + (Get-FileHash $zip -Algorithm SHA256).Hash)
