# TUN trial: Droxy's tunnel runs for under two minutes, with blocking, and takes itself down again.
# Runs elevated, only from C:\Program Files\DroxyTest\ (tunnel-trial.ps1 puts it there).
# THE WAY BACK, in order:  1. close this window   2. run Unblock.exe in that folder as administrator
#                          3. restart Windows
param([string]$Pi = '192.168.1.10')
$ErrorActionPreference = 'Stop'

$base = $PSScriptRoot
if ($base -ne 'C:\Program Files\DroxyTest') { throw 'Run this only from C:\Program Files\DroxyTest\' }
$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'This needs an administrator window.' }

$unblockExe = "$base\Unblock.exe"; $blockExe = "$base\Block.exe"; $reachExe = "$base\Reach.exe"
$coreExe = "$base\mihomo.exe"; $config = "$base\trial.json"; $coreDir = "$base\core"
$coreLog = "$base\core.log"; $coreErr = "$base\core-err.log"; $resultFile = "$base\result-trial.txt"
$script:failed = 0
$script:log = New-Object System.Collections.Generic.List[string]
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Say([string]$text) { Write-Host $text; $script:log.Add($text) }
function Check([string]$what, [bool]$ok) {
    if ($ok) { Say "  ok    $what" } else { Say "  FAIL  $what"; $script:failed++ }
}
function Test-Port([string]$address, [int]$port, [string]$bind) {
    if ($bind) { & $reachExe $address $port $bind } else { & $reachExe $address $port }
    $LASTEXITCODE -eq 0
}
# Only the WARP line is read from the answer. The rest holds your public address and is thrown away.
function Get-Warp {
    try {
        $request = [Net.HttpWebRequest]::Create('https://www.cloudflare.com/cdn-cgi/trace')
        $request.Proxy = $null            # go the normal network way, not through the Windows proxy
        $request.Timeout = 10000
        $request.KeepAlive = $false
        $response = $request.GetResponse()
        try { $text = (New-Object IO.StreamReader($response.GetResponseStream())).ReadToEnd() } finally { $response.Close() }
        if ($text -match '(?m)^warp=(\w+)') { $Matches[1] } else { 'unknown' }
    } catch { 'no answer' }
}
function Test-RouterDns {
    try { $null = Resolve-DnsName -Name 'example.com' -Type A -Server $router -DnsOnly -QuickTimeout -ErrorAction Stop; $true }
    catch { $false }
}
function Test-Udp {
    # A time request. It is UDP and not DNS.
    $udp = New-Object Net.Sockets.UdpClient
    try {
        $udp.Client.ReceiveTimeout = 4000
        $udp.Connect('162.159.200.1', 123)
        $packet = New-Object byte[] 48; $packet[0] = 0x1B
        $null = $udp.Send($packet, 48)
        $from = New-Object Net.IPEndPoint([Net.IPAddress]::Any, 0)
        $udp.Receive([ref]$from).Length -gt 0
    } catch { $false } finally { $udp.Close() }
}

# ---- before anything changes ---------------------------------------------------------------------------
$physical = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up')
$indexes = @($physical | ForEach-Object ifIndex)
$prefixes = '0.0.0.0/0', '0.0.0.0/1', '128.0.0.0/1', '::/0', '::/1', '8000::/1'
$routes = @(Get-NetRoute -ErrorAction SilentlyContinue | Where-Object { $prefixes -contains $_.DestinationPrefix })
if (($routes | Where-Object { $indexes -notcontains $_.InterfaceIndex }) -or (Get-NetAdapter -Name 'Droxy' -ErrorAction SilentlyContinue)) {
    throw 'A VPN or TUN adapter is already there. Turn the VPN and Clash Verge TUN off, then run again. Nothing changed.'
}
$main = $routes | Where-Object DestinationPrefix -eq '0.0.0.0/0' | Sort-Object { $_.RouteMetric + (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4).InterfaceMetric } | Select-Object -First 1
if (-not $main) { throw 'No internet route found. Nothing changed.' }
$local = Get-NetIPAddress -InterfaceIndex $main.InterfaceIndex -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1
if ($local.IPAddress -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' -or $local.PrefixLength -lt 16) {
    throw 'The home network range does not look private, so it will not be allowed. Nothing changed.'
}
$router = $main.NextHop
$ranges = @("$($local.IPAddress)/$($local.PrefixLength)", '224.0.0.0/4', '255.255.255.255/32', 'fe80::/10', 'ff00::/8')

$tunnel = Get-NetTCPConnection -State Listen -LocalPort 1082 -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $tunnel -or (Get-Process -Id $tunnel.OwningProcess).ProcessName -ne 'ssh') {
    throw 'The Pi tunnel is not running (nothing from ssh on port 1082). Press "Start tunnel" in Droxy first. Nothing changed.'
}

if (& $unblockExe | Select-String -NotMatch '^removed \d+ filters$') { throw 'The removal tool did not work, so nothing will be blocked.' }
New-Item -ItemType Directory -Force -Path $coreDir | Out-Null
& $coreExe -d $coreDir -f $config -t | Select-Object -Last 1 | Write-Host
if ($LASTEXITCODE -ne 0) { throw 'The core refused the settings. Nothing changed.' }

$before = [pscustomobject]@{
    Normal = Test-Port '1.1.1.1' 443 ''; Warp = Get-Warp; Dns = Test-RouterDns; Dns53 = Test-Port $router 53 ''
    Udp = Test-Udp; Pi = [bool](Test-Connection -ComputerName $Pi -Count 1 -Quiet)
}
Say "TUN trial: $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
Say "Before: internet=$($before.Normal) warp=$($before.Warp) routerDns=$($before.Dns) routerTcp53=$($before.Dns53) udp=$($before.Udp) pi=$($before.Pi)"
if (-not $before.Normal) { throw 'The internet does not work before the trial. Nothing changed.' }

Write-Host ''
Write-Host 'This turns on a real tunnel for UP TO 2 MINUTES: all internet traffic goes through your Pi and WARP,' -ForegroundColor Yellow
Write-Host 'everything else is blocked, then it takes itself down. UDP is refused. Downloads and calls will drop.'
Write-Host 'IF YOU STAY OFFLINE:  1. close this window' -ForegroundColor Yellow
Write-Host '                      2. as administrator run "C:\Program Files\DroxyTest\Unblock.exe"' -ForegroundColor Yellow
Write-Host '                      3. restart Windows' -ForegroundColor Yellow
if ((Read-Host 'Type TUNNEL to start, anything else to stop') -cne 'TUNNEL') { Write-Host 'Stopped. Nothing changed.'; return }

$core = $null; $block = $null
try {
    Say 'Step 1: start the tunnel'
    $core = Start-Process -FilePath $coreExe -ArgumentList '-d', "`"$coreDir`"", '-f', "`"$config`"" -NoNewWindow -PassThru -RedirectStandardOutput $coreLog -RedirectStandardError $coreErr
    $adapter = $null
    foreach ($i in 1..40) {
        Start-Sleep -Milliseconds 500
        if ($core.HasExited) { break }
        $adapter = Get-NetAdapter -Name 'Droxy' -ErrorAction SilentlyContinue
        if ($adapter -and $adapter.Status -eq 'Up') { break }
    }
    if ($core.HasExited -or -not $adapter -or $adapter.Status -ne 'Up') { throw 'The tunnel adapter did not come up.' }
    Check 'the Droxy tunnel adapter is up' $true

    $arguments = @('--mode', 'dynamic', '--seconds', '110', '--allow-program', "`"$coreExe`"",
        '--allow-interface', ([uint64]$adapter.NetLuid), '--block-dns')
    foreach ($range in $ranges) { $arguments += '--allow-cidr'; $arguments += $range }
    $arguments += '--confirmed'
    $block = Start-Process -FilePath $blockExe -ArgumentList $arguments -NoNewWindow -PassThru
    Start-Sleep -Seconds 4
    if ($block.HasExited) { throw 'The blocking did not start. See the message above.' }
    Clear-DnsClientCache

    Say 'Step 2: with the tunnel and blocking on'
    Check 'an ordinary program reaches the internet (through the tunnel)' (Test-Port '1.1.1.1' 443 '')
    $warp = Get-Warp
    Check "websites are reached through the Pi and WARP (warp=$warp)" ($warp -eq 'on')
    $answer = try { (Resolve-DnsName -Name "t$(Get-Random).example.com" -Type A -DnsOnly -ErrorAction Stop | Where-Object IPAddress | Select-Object -First 1).IPAddress } catch { $null }
    Check 'name lookups are answered by the tunnel' ([bool]($answer -match '^198\.1[89]\.'))
    if ($before.Dns) { Check 'a lookup sent to the router does not get through' ((-not (Test-RouterDns)) -and (-not (Test-Port $router 53 ''))) }
    Check 'a program tied to the real network card is blocked' (-not (Test-Port '1.1.1.1' 443 $local.IPAddress))
    if ($before.Udp) { Check 'UDP is refused, not sent around the tunnel' (-not (Test-Udp)) }
    if ($before.Pi) { Check 'the Pi still answers' ([bool](Test-Connection -ComputerName $Pi -Count 1 -Quiet)) }
    $listen = @(Get-NetTCPConnection -State Listen -OwningProcess $core.Id -ErrorAction SilentlyContinue | ForEach-Object { "tcp $($_.LocalAddress):$($_.LocalPort)" })
    $udpOpen = @(Get-NetUDPEndpoint -OwningProcess $core.Id -ErrorAction SilentlyContinue | ForEach-Object { "udp $($_.LocalAddress):$($_.LocalPort)" })
    Check "the core listens on no TCP port ($($listen -join ', '))" ($listen.Count -eq 0)
    Say "  note: UDP sockets held by the core: $(if ($udpOpen) { $udpOpen -join ', ' } else { 'none' })"

    Say 'Step 3: the tunnel dies on purpose; nothing may leak'
    Stop-Process -Id $core.Id -Force; $core.WaitForExit(5000) | Out-Null
    Start-Sleep -Seconds 3
    $open = Test-Port '1.1.1.1' 443 ''
    $bound = Test-Port '1.1.1.1' 443 $local.IPAddress
    $dns = if ($before.Dns) { Test-RouterDns } else { $false }
    if ($block.HasExited) { Check 'the block was still running during this step' $false }
    Check 'with the tunnel dead, an ordinary program stays blocked' (-not $open)
    Check 'with the tunnel dead, a program tied to the network card stays blocked' (-not $bound)
    if ($before.Dns) { Check 'with the tunnel dead, router lookups stay blocked' (-not $dns) }
}
catch { Say "  FAIL  the trial stopped: $($_.Exception.Message)"; $script:failed++ }
finally {
    Say 'Step 4: take everything down'
    foreach ($process in $block, $core) {
        if ($process -and -not $process.HasExited) { Stop-Process -Id $process.Id -Force; $process.WaitForExit(5000) | Out-Null }
    }
    Say "  $((& $unblockExe | Out-String).Trim())"
    Clear-DnsClientCache
    Start-Sleep -Seconds 4
    Check 'the tunnel adapter is gone' (-not (Get-NetAdapter -Name 'Droxy' -ErrorAction SilentlyContinue))
    Check 'the internet works normally again' (Test-Port '1.1.1.1' 443 '')
    if ($before.Dns) { Check 'normal lookups work again' (Test-RouterDns) }
    Say ('TUN trial result: ' + $(if ($script:failed) { "FAIL ($($script:failed) checks)" } else { 'PASS' }))
    $script:log | Set-Content -LiteralPath $resultFile -Encoding UTF8
    # The core's log names the sites programs reached. It stays here, and is deleted after a clean pass.
    if ($script:failed) {
        Write-Host "Core messages (also kept in $coreLog, which names sites you visited):"
        Get-Content -LiteralPath $coreLog, $coreErr -ErrorAction SilentlyContinue | Select-String 'level=(error|warning|fatal)' | Select-Object -Last 12 | ForEach-Object { Write-Host "  $($_.Line)" }
    } else { Remove-Item -LiteralPath $coreLog, $coreErr -ErrorAction SilentlyContinue }
}
