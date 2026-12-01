# One command for the TUN tests. Run it in an ORDINARY PowerShell window.
#   run-tests.ps1                 test 4 (blocking and recovery), then test 1
#   run-tests.ps1 -Restart        test 4's restart check (you restart Windows when it says)
#   run-tests.ps1 -AfterRestart   run after that restart
#   run-tests.ps1 -Remove         remove any test rules and delete C:\Program Files\DroxyTest
#   -SkipTest1                    leave out test 1
param([switch]$Restart, [switch]$AfterRestart, [switch]$Remove, [switch]$SkipTest1)
$ErrorActionPreference = 'Stop'

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an ordinary PowerShell window. It asks for administrator rights itself.'
}

$sources = 'e1\Probe.cs', 'e4\Wfp.cs', 'e4\Unblock.cs', 'e4\Block.cs', 'e4\Reach.cs', 'e4\test4.ps1' |
    ForEach-Object { Join-Path $PSScriptRoot $_ }

function Quote([string]$text) { "'" + $text.Replace("'", "''") + "'" }

# The administrator part is passed as a fixed command, so it cannot be edited after you approve it.
$admin = @'
$ErrorActionPreference = 'Stop'
$dst = 'C:\Program Files\DroxyTest'
try {
    if (MODE_REMOVE) {
        if (Test-Path "$dst\Unblock.exe") { & "$dst\Unblock.exe"; if ($LASTEXITCODE -ne 0) { throw 'Rules were not removed, so the folder is kept.' } }
        Remove-Item -LiteralPath $dst -Recurse -Force -ErrorAction SilentlyContinue
        Write-Host 'Removed.'
    } else {
        New-Item -ItemType Directory -Force -Path $dst | Out-Null
        $names = foreach ($source in SOURCES) {
            Copy-Item -LiteralPath $source -Destination $dst -Force
            Split-Path $source -Leaf
        }
        Write-Host 'Copies that will be built and run with administrator rights (SHA-256, first 16):'
        foreach ($name in $names) { '  {0}  {1}' -f (Get-FileHash -LiteralPath "$dst\$name").Hash.Substring(0, 16), $name | Write-Host }
        if ((Read-Host 'Compare with the list Claude gave you. Type YES if every line matches') -cne 'YES') { throw 'Stopped. Nothing was built.' }
        $csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
        function Build([string]$out, [string[]]$files) {
            $paths = $files | ForEach-Object { "$dst\$_" }
            & $csc /nologo /platform:x64 "/out:$dst\$out" $paths
            if ($LASTEXITCODE -ne 0) { throw "Building $out failed." }
        }
        Build 'Unblock.exe' 'Wfp.cs', 'Unblock.cs'
        Build 'Block.exe' 'Wfp.cs', 'Block.cs'
        Build 'Reach.exe' 'Reach.cs'
        Build 'Probe.exe' 'Probe.cs'
        Copy-Item "$dst\Reach.exe" "$dst\Allowed.exe" -Force
        & "$dst\Unblock.exe" --selftest
        if ($LASTEXITCODE -ne 0) { throw 'The removal tool failed its self-check. Nothing will be blocked.' }
        & "$dst\test4.ps1" TEST_ARGS
    }
} catch { Write-Host $_.Exception.Message -ForegroundColor Red }
Read-Host 'Press Enter to close this window'
'@

$testArgs = ''
if ($Restart) { $testArgs = '-Restart' } elseif ($AfterRestart) { $testArgs = '-AfterRestart' }
$admin = $admin.Replace('MODE_REMOVE', $(if ($Remove) { '$true' } else { '$false' }))
$admin = $admin.Replace('SOURCES', (($sources | ForEach-Object { Quote $_ }) -join ', '))
$admin = $admin.Replace('TEST_ARGS', $testArgs)

'Opening the administrator window. Answer the Windows prompt, then follow that window.'
$encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($admin))
Start-Process -FilePath 'powershell.exe' -ArgumentList '-NoProfile', '-EncodedCommand', $encoded -Verb RunAs -Wait

# Bring the result next to the code so it can be read. (Copied with your ordinary rights.)
$results = Join-Path $PSScriptRoot 'results'
$made = 'C:\Program Files\DroxyTest\result-test4.txt'
if (Test-Path -LiteralPath $made) {
    New-Item -ItemType Directory -Force -Path $results | Out-Null
    Copy-Item -LiteralPath $made -Destination $results -Force
    "Test 4 result saved to $results"
}

if (-not ($SkipTest1 -or $Restart -or $AfterRestart -or $Remove)) {
    'Now test 1.'
    & (Join-Path $PSScriptRoot 'e1\run.ps1')
}
