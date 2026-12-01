# TUN test 1: does an ELEVATED .NET program try to load code named in your USER settings?
# Run this in an ordinary (not administrator) PowerShell. "-Cleanup" only removes the test settings.
# It adds three settings to your user environment for a few seconds. They name a file that does
# not exist, so nothing can be loaded. A load ATTEMPT in the Windows event log is the evidence.
param([switch]$Cleanup)
$ErrorActionPreference = 'Stop'

$probe = 'C:\Program Files\DroxyTest\Probe.exe'
$missing = 'C:\droxy-test-does-not-exist\nothing.dll'
$names = 'COR_ENABLE_PROFILING', 'COR_PROFILER', 'COR_PROFILER_PATH'
$resultFile = Join-Path $PSScriptRoot 'result.txt'

function Remove-TestSettings {
    # Only removes the settings if they are ours.
    if ([Environment]::GetEnvironmentVariable('COR_PROFILER_PATH', 'User') -eq $missing) {
        foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $null, 'User') }
    }
}

function Test-Clean {
    -not ($names | Where-Object { $null -ne [Environment]::GetEnvironmentVariable($_, 'User') })
}

if ($Cleanup) {
    Remove-TestSettings
    if (Test-Clean) { 'Clean: no test settings are left.' }
    else { 'Some of these settings exist but are not from this test, so they were left alone.' }
    return
}

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an ordinary PowerShell window, not an administrator one.'
}
if (-not (Test-Path -LiteralPath $probe)) { throw "Build the test program first: $probe is missing." }
if (-not (Test-Clean)) { throw 'COR_ settings already exist in your user environment. Stopping, nothing changed.' }

$id = '{' + [guid]::NewGuid().ToString().ToUpper() + '}'

function Find-LoadAttempt([datetime]$since) {
    Start-Sleep -Seconds 4
    $events = Get-WinEvent -FilterHashtable @{ LogName = 'Application'; ProviderName = '.NET Runtime'; StartTime = $since } -ErrorAction SilentlyContinue
    @($events | Where-Object { $_.Message -and $_.Message.ToUpper().Contains($id) })
}

function Start-Probe([switch]$Elevated) {
    $since = (Get-Date).AddSeconds(-1)
    $options = @{ FilePath = $probe; ArgumentList = $id; PassThru = $true; Wait = $true }
    if ($Elevated) { $options.Verb = 'RunAs' }
    $p = Start-Process @options
    $code = $p.ExitCode
    # A process ID keeps the two runs apart in the log.
    $attempts = @(Find-LoadAttempt $since | Where-Object { $_.Message -match "Process ID \(decimal\): $($p.Id)\b" -or $_.Message -notmatch 'Process ID' })
    [pscustomobject]@{ Elevated = [bool](($code - 10) -band 1); Sees = [bool](($code - 10) -band 2); Code = $code; Attempts = $attempts.Count }
}

try {
    [Environment]::SetEnvironmentVariable('COR_PROFILER_PATH', $missing, 'User')
    [Environment]::SetEnvironmentVariable('COR_PROFILER', $id, 'User')
    [Environment]::SetEnvironmentVariable('COR_ENABLE_PROFILING', '1', 'User')
    $env:COR_PROFILER_PATH = $missing; $env:COR_PROFILER = $id; $env:COR_ENABLE_PROFILING = '1'

    'Run 1 of 2: ordinary rights (this proves the test can see a load attempt). Press Enter in its window.'
    $control = Start-Probe
    'Run 2 of 2: elevated. Say yes to the Windows prompt, read its window, then press Enter there.'
    $admin = Start-Probe -Elevated
}
finally {
    Remove-TestSettings
    foreach ($n in $names) { Remove-Item "Env:$n" -ErrorAction SilentlyContinue }
}

if ($control.Code -notin 10..13 -or $admin.Code -notin 10..13) { $verdict = 'NOT RUN (the test program did not finish normally)' }
elseif ($control.Elevated -or -not $control.Sees -or $control.Attempts -eq 0) { $verdict = 'NOT RUN (the ordinary-rights check did not show a load attempt)' }
elseif (-not $admin.Elevated) { $verdict = 'NOT RUN (the second run was not elevated)' }
elseif ($admin.Attempts -gt 0) { $verdict = 'FAIL (the elevated program tried to load the user-chosen code)' }
elseif ($admin.Sees) { $verdict = 'PASS (the elevated program saw the setting and made no load attempt)' }
else { $verdict = 'UNCLEAR (no load attempt, but the elevated program did not see the setting)' }

$lines = @(
    "Test 1 run: $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
    "Ordinary run: elevated=$($control.Elevated) sees=$($control.Sees) loadAttempts=$($control.Attempts) exit=$($control.Code)"
    "Elevated run: elevated=$($admin.Elevated) sees=$($admin.Sees) loadAttempts=$($admin.Attempts) exit=$($admin.Code)"
    "Settings removed afterwards: $(Test-Clean)"
    "Result: $verdict"
)
$lines | Set-Content -LiteralPath $resultFile -Encoding UTF8
$lines
