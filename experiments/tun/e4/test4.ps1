# TUN test 4: can Droxy block everything outside the allowed paths, and always get you back online?
# Runs elevated, only from C:\Program Files\DroxyTest\ (run-tests.ps1 puts it there).
# THE WAY BACK, in order:  1. run Unblock.exe in that folder as administrator   2. restart Windows
param([switch]$Restart, [switch]$AfterRestart, [string]$Pi = '192.168.1.69')
$ErrorActionPreference = 'Stop'

$home4 = $PSScriptRoot
if ($home4 -ne 'C:\Program Files\DroxyTest') { throw 'Run this only from C:\Program Files\DroxyTest\' }
$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'This needs an administrator window.' }

$unblockExe = Join-Path $home4 'Unblock.exe'
$blockExe = Join-Path $home4 'Block.exe'
$reachExe = Join-Path $home4 'Reach.exe'
$allowedExe = Join-Path $home4 'Allowed.exe'
$resultFile = Join-Path $home4 'result-test4.txt'
$script:failed = 0
$script:log = New-Object System.Collections.Generic.List[string]

function Say([string]$text) { Write-Host $text; $script:log.Add($text) }
function Check([string]$what, [bool]$ok) {
    if ($ok) { Say "  ok    $what" } else { Say "  FAIL  $what"; $script:failed++ }
}
function Invoke-Unblock {
    $out = (& $unblockExe | Out-String).Trim()
    [pscustomobject]@{ Code = $LASTEXITCODE; Text = $out }
}
function Stop-Ours([string]$name) {
    # Only processes started from the test folder.
    Get-Process -Name $name -ErrorAction SilentlyContinue |
        Where-Object { $_.Path -and $_.Path.StartsWith($home4 + '\') } |
        ForEach-Object { Stop-Process -Id $_.Id -Force; $_.WaitForExit(5000) | Out-Null }
}

# ---- what this PC looks like -------------------------------------------------------------------------
$physical = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up')
$indexes = @($physical | ForEach-Object ifIndex)
$prefixes = '0.0.0.0/0', '0.0.0.0/1', '128.0.0.0/1', '::/0', '::/1', '8000::/1'
$routes = @(Get-NetRoute -ErrorAction SilentlyContinue | Where-Object { $prefixes -contains $_.DestinationPrefix })
if ($routes | Where-Object { $indexes -notcontains $_.InterfaceIndex }) {
    throw 'A VPN or TUN adapter is carrying traffic. Turn the VPN and Clash Verge TUN off, then run again. Nothing was blocked.'
}
$main = $routes | Where-Object DestinationPrefix -eq '0.0.0.0/0' | Sort-Object { $_.RouteMetric + (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4).InterfaceMetric } | Select-Object -First 1
if (-not $main) { throw 'No internet route found. Nothing was blocked.' }
$local = Get-NetIPAddress -InterfaceIndex $main.InterfaceIndex -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1
if ($local.IPAddress -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' -or $local.PrefixLength -lt 16) {
    throw 'The home network range does not look private, so it will not be allowed. Nothing was blocked.'
}
$router = $main.NextHop
# Home ranges, plus link-local and local broadcast / multicast for both address families.
$ranges = @("$($local.IPAddress)/$($local.PrefixLength)", '224.0.0.0/4', '255.255.255.255/32', 'fe80::/10', 'ff00::/8')

function Test-Port([string]$exe, [string]$address, [int]$port, [string]$bind) {
    if ($bind) { & $exe $address $port $bind } else { & $exe $address $port }
    $LASTEXITCODE -eq 0
}
$routerPort = @(53, 80, 443) | Where-Object { Test-Port $reachExe $router $_ '' } | Select-Object -First 1

function Get-State {
    [pscustomobject]@{
        Normal  = Test-Port $reachExe '1.1.1.1' 443 ''
        Bound   = Test-Port $reachExe '1.1.1.1' 443 $local.IPAddress
        Allowed = Test-Port $allowedExe '1.1.1.1' 443 ''
        V6      = Test-Port $reachExe '2606:4700:4700::1111' 443 ''
        Router  = [bool]($routerPort -and (Test-Port $reachExe $router $routerPort ''))
        Pi      = [bool](Test-Connection -ComputerName $Pi -Count 1 -Quiet)
    }
}

if ($AfterRestart) {
    Say "Test 4, after a restart: $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
    $r = Invoke-Unblock
    Check "no rules survived the restart ($($r.Text))" ($r.Code -eq 0 -and $r.Text -eq 'removed 0 filters')
    $now = Get-State
    Check 'the internet works' $now.Normal
    Say ('Restart result: ' + $(if ($script:failed) { 'FAIL' } else { 'PASS' }))
    $script:log | Add-Content -LiteralPath $resultFile -Encoding UTF8
    return
}

function Test-StillBlocked($label) {
    $s = Get-State
    Check "$label : ordinary program is blocked" (-not $s.Normal)
    Check "$label : program tied to the real network card is blocked" (-not $s.Bound)
    if ($baseline.V6) { Check "$label : IPv6 is blocked" (-not $s.V6) }
    Check "$label : the allowed program still gets out" $s.Allowed
    if ($baseline.Router) { Check "$label : the router still answers" $s.Router }
    if ($baseline.Pi) { Check "$label : the Pi still answers" $s.Pi }
}
function Test-Online($label) {
    $s = Get-State
    Check "$label : internet is back" ($s.Normal -and $s.Bound)
}
function Start-Block([string]$mode, [int]$seconds) {
    $list = @('--mode', $mode, '--seconds', $seconds, '--allow-program', "`"$allowedExe`"")
    foreach ($range in $ranges) { $list += '--allow-cidr'; $list += $range }
    $list += '--confirmed'
    $p = Start-Process -FilePath $blockExe -ArgumentList $list -NoNewWindow -PassThru
    $null = $p.Handle
    Start-Sleep -Seconds 3
    if ($p.HasExited) { throw "Block.exe stopped early (exit $($p.ExitCode)). See its message above." }
    $p
}
function Stop-Block($p) { Stop-Process -Id $p.Id -Force; $p.WaitForExit(5000) | Out-Null; Start-Sleep -Seconds 2 }

Say "Test 4 run: $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
Say 'Step 1: the removal tool on a clean PC, twice'
foreach ($n in 1, 2) {
    $r = Invoke-Unblock
    if ($n -eq 1 -and $r.Code -eq 0 -and $r.Text -ne 'removed 0 filters') { Say "  note: cleared leftovers first ($($r.Text))"; $r = Invoke-Unblock }
    Check "run $n says removed 0 filters ($($r.Text))" ($r.Code -eq 0 -and $r.Text -eq 'removed 0 filters')
}
if ($script:failed) { $script:log | Set-Content -LiteralPath $resultFile -Encoding UTF8; throw 'The way back is not proven, so nothing will be blocked.' }

$baseline = Get-State
Say "Before blocking: internet=$($baseline.Normal) bound=$($baseline.Bound) allowed=$($baseline.Allowed) ipv6=$($baseline.V6) router=$($baseline.Router) pi=$($baseline.Pi)"
if (-not ($baseline.Normal -and $baseline.Bound -and $baseline.Allowed)) { throw 'The internet check fails before any block, so the test would prove nothing. Nothing was blocked.' }

Write-Host ''
Write-Host 'THIS WILL CUT YOUR INTERNET for short periods (never longer than 2 minutes each).' -ForegroundColor Yellow
Write-Host 'Allowed while blocked: this PC itself, your home network, DHCP, and one test program.'
Write-Host 'IF YOU STAY OFFLINE:  1. as administrator run  "C:\Program Files\DroxyTest\Unblock.exe"' -ForegroundColor Yellow
Write-Host '                      2. restart Windows (this always clears the rules)' -ForegroundColor Yellow
Write-Host 'Take a photo of those two lines now.'
if ((Read-Host 'Type BLOCK to start, anything else to stop') -cne 'BLOCK') { Write-Host 'Stopped. Nothing was blocked.'; return }

try {
    if ($Restart) {
        $null = Start-Block 'static' 120
        Test-StillBlocked 'restart check'
        Write-Host 'RESTART WINDOWS NOW (within 2 minutes). Afterwards run run-tests.ps1 -AfterRestart' -ForegroundColor Yellow
        $script:log | Add-Content -LiteralPath $resultFile -Encoding UTF8
        Read-Host 'Restart Windows now. (Pressing Enter instead removes the block.)'
        return
    }

    Say 'Step 2: self-removing rules, left to finish on their own (45 s)'
    $p = Start-Block 'dynamic' 45
    Test-StillBlocked 'dynamic'
    $p.WaitForExit(90000) | Out-Null
    Start-Sleep -Seconds 2
    Test-Online 'after it finished'

    Say 'Step 3: self-removing rules, program killed'
    $p = Start-Block 'dynamic' 90
    Test-StillBlocked 'dynamic'
    Stop-Block $p
    Test-Online 'after the kill'

    Say 'Step 4: lasting rules, program killed, removed by the removal tool'
    $p = Start-Block 'static' 90
    Stop-Block $p
    Test-StillBlocked 'after the kill'
    $r = Invoke-Unblock
    Check "removal tool succeeds ($($r.Text))" ($r.Code -eq 0 -and $r.Text -ne 'removed 0 filters')
    Stop-Ours 'Unblock'
    Test-Online 'after removal'

    Say 'Step 5: lasting rules, program killed, removed by the safety timer alone (about 70 s)'
    $started = Get-Date
    $p = Start-Block 'static' 60
    Stop-Block $p
    Test-StillBlocked 'after the kill'
    $left = 76 - ((Get-Date) - $started).TotalSeconds
    if ($left -gt 0) { Start-Sleep -Seconds ([math]::Ceiling($left)) }
    Test-Online 'after the timer'
    $r = Invoke-Unblock
    Check "the timer left nothing behind ($($r.Text))" ($r.Text -eq 'removed 0 filters')

    Say 'Step 6: a connection opened before blocking (information, not pass or fail)'
    function Send-Head($stream) {
        try {
            $bytes = [Text.Encoding]::ASCII.GetBytes("HEAD / HTTP/1.1`r`nHost: 1.1.1.1`r`nConnection: keep-alive`r`n`r`n")
            $stream.Write($bytes, 0, $bytes.Length)
            $buffer = New-Object byte[] 4096
            $stream.Read($buffer, 0, $buffer.Length) -gt 0
        } catch { $false }
    }
    $client = New-Object Net.Sockets.TcpClient('1.1.1.1', 80)
    try {
        $stream = $client.GetStream(); $stream.ReadTimeout = 5000; $stream.WriteTimeout = 5000
        $before = Send-Head $stream
        $p = Start-Block 'dynamic' 30
        $during = Send-Head $stream
        Stop-Block $p
        Say "  old connection: worked before=$before, still worked while blocked=$during"
    } finally { $client.Close() }
}
catch { Say "  FAIL  the test stopped: $($_.Exception.Message)"; $script:failed++ }
finally {
    Stop-Ours 'Block'
    $r = Invoke-Unblock
    Stop-Ours 'Unblock'
    Say "Final cleanup: $($r.Text)"
    if (-not $Restart) {
        $final = Get-State
        Check 'at the end the internet works' $final.Normal
        Say ('Test 4 result: ' + $(if ($script:failed) { "FAIL ($($script:failed) checks)" } else { 'PASS for steps 1-5. Restart check not run yet.' }))
        $script:log | Set-Content -LiteralPath $resultFile -Encoding UTF8
    }
}
