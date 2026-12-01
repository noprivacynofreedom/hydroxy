# One command for the tunnel trial. Run it in an ORDINARY PowerShell window.
# To delete the test folder afterwards: run-tests.ps1 -Remove
$ErrorActionPreference = 'Stop'

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an ordinary PowerShell window. It asks for administrator rights itself.'
}

$sources = 'e4\Wfp.cs', 'e4\Unblock.cs', 'e4\Block.cs', 'e4\Reach.cs', 'e5\trial.ps1', 'e5\trial.json' |
    ForEach-Object { Join-Path $PSScriptRoot $_ }

function Quote([string]$text) { "'" + $text.Replace("'", "''") + "'" }

# The administrator part is passed as a fixed command, so it cannot be edited after you approve it.
$admin = @'
$ErrorActionPreference = 'Stop'
$dst = 'C:\Program Files\DroxyTest'
try {
    New-Item -ItemType Directory -Force -Path $dst | Out-Null
    $names = foreach ($source in SOURCES) {
        Copy-Item -LiteralPath $source -Destination $dst -Force
        Split-Path $source -Leaf
    }
    Write-Host 'Copies that will be used with administrator rights (SHA-256, first 16):'
    foreach ($name in $names) { Write-Host ('  {0}  {1}' -f (Get-FileHash -LiteralPath "$dst\$name").Hash.Substring(0, 16), $name) }
    if ((Read-Host 'Compare with the list Claude gave you. Type YES if every line matches') -cne 'YES') { throw 'Stopped. Nothing was built.' }
    Copy-Item -LiteralPath "$env:ProgramFiles\Clash Verge\verge-mihomo.exe" -Destination "$dst\mihomo.exe" -Force
    $csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    function Build([string]$out, [string[]]$files) {
        $paths = $files | ForEach-Object { "$dst\$_" }
        & $csc /nologo /platform:x64 "/out:$dst\$out" $paths
        if ($LASTEXITCODE -ne 0) { throw "Building $out failed." }
    }
    Build 'Unblock.exe' 'Wfp.cs', 'Unblock.cs'
    Build 'Block.exe' 'Wfp.cs', 'Block.cs'
    Build 'Reach.exe' 'Reach.cs'
    & "$dst\Unblock.exe" --selftest
    if ($LASTEXITCODE -ne 0) { throw 'The removal tool failed its self-check. Nothing will be blocked.' }
    & "$dst\trial.ps1"
} catch { Write-Host $_.Exception.Message -ForegroundColor Red }
Read-Host 'Press Enter to close this window'
'@
$admin = $admin.Replace('SOURCES', (($sources | ForEach-Object { Quote $_ }) -join ', '))

'Opening the administrator window. Answer the Windows prompt, then follow that window.'
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($admin))
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-EncodedCommand', $encoded -Verb RunAs -Wait

$made = 'C:\Program Files\DroxyTest\result-trial.txt'
if (Test-Path -LiteralPath $made) {
    $results = Join-Path $PSScriptRoot 'results'
    New-Item -ItemType Directory -Force -Path $results | Out-Null
    Copy-Item -LiteralPath $made -Destination $results -Force
    "Trial result saved to $results"
}
