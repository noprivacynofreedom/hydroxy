<#
Hydroxy: the full WireGuard tunnel ("Everywhere" mode) from this PC to your WireGuard gateway, with failsafes.
  hydroxy-wg.ps1 up [-Gateway 10.10.0.1]   pre-flight, then route every connection on this PC through the tunnel
  hydroxy-wg.ps1 down                      remove the tunnel and the watchdog; the PC connects normally again
  hydroxy-wg.ps1 status                    is it up, last handshake, what address the internet sees
-Gateway is the gateway's address INSIDE the tunnel (setup-wireguard.sh uses 10.10.0.1). It is saved for the watchdog.
Failsafes:
  1. Pre-flight: a safe split tunnel (only the gateway's tunnel address) must handshake before the full tunnel is used.
  2. The config must be a full tunnel: AllowedIPs 0.0.0.0/0 and a DNS line. ::/0 is added when missing, so IPv6
     goes into the tunnel too (or is dropped there), never around it. WireGuard for Windows then blocks every
     connection, DNS included, that does not use the tunnel.
  3. After switching, the internet is tested THROUGH the tunnel. If it does not work, the script removes it.
  4. A watchdog (scheduled task, runs as SYSTEM, also after a reboot) pings the gateway every 5 seconds.
     By default the tunnel stays in place (fail closed): nothing leaves the PC until the gateway answers or you run down.
     Use  up -FailOpen  to have it removed after about 40 seconds of silence, so the PC goes direct again.
  5. Virtual machines: NAT VMs (VirtualBox NAT, VMware NAT, Hyper-V Default Switch, WSL2) leave through this
     computer, so they follow the tunnel and the kill switch. Bridged VMs would skip it, so while the tunnel is up
     the VirtualBox and VMware bridge drivers are switched off on the physical network adapters (put back on down),
     and a Hyper-V external (bridged) switch stops the tunnel from starting.
  6. Config lives in C:\ProgramData\HydroxyWG (SYSTEM + Administrators only), never in WireGuard's own folder
     (its manager deletes files placed there). Keys are never printed or logged.
Older installs (the "doxy-homerelay" tunnel, C:\ProgramData\DoxyWG, task DoxyWGWatchdog) are recognised and cleaned up.
#>
param(
    [Parameter(Position = 0)][ValidateSet('up', 'down', 'status', 'watchdog')][string]$Cmd = 'status',
    [ValidatePattern('^\d{1,3}(\.\d{1,3}){3}$')][string]$Gateway = '',
    [switch]$FailOpen,
    [switch]$Elevated          # set by the script itself on its one re-launch; stops any relaunch loop
)

$ErrorActionPreference = 'Continue'
$wgdir = 'C:\Program Files\WireGuard'
$dir = 'C:\ProgramData\HydroxyWG'
$olddir = 'C:\ProgramData\DoxyWG'                        # before the rename
$name = 'hydroxy'
$testname = 'hydroxytest'
$legacy = @('doxy-homerelay', 'doxytest')
$sources = @((Join-Path $env:USERPROFILE 'hydroxy-pc.conf'), (Join-Path $env:USERPROFILE 'doxy-pc.conf'))
$full = "$dir\$name.conf"
$test = "$dir\$testname.conf"
$flag = "$dir\failclosed.flag"
$gwfile = "$dir\gateway.txt"
$log = "$dir\hydroxy-wg.log"
$task = 'HydroxyWGWatchdog'
$oldtask = 'DoxyWGWatchdog'
$bridges = "$dir\bridges.txt"                         # bridge drivers switched off while the tunnel is up
$BridgeIds = @('exitrelay_VBoxNetLwf', 'VBoxNetLwf', 'vmware_bridge')     # VirtualBox (new and old), VMware

function Log($m) { "$(Get-Date -Format 's') $m" | Add-Content $log; Write-Host $m }

function Test-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-Gateway {
    if ($Gateway) { return $Gateway }
    if (Test-Path $gwfile) { $g = (Get-Content $gwfile -TotalCount 1).Trim(); if ($g -match '^\d{1,3}(\.\d{1,3}){3}$') { return $g } }
    return '10.10.0.1'
}

function Installed-Name {
    foreach ($n in @($name) + $legacy) {
        if (Get-Service "WireGuardTunnel`$$n" -ErrorAction SilentlyContinue) { return $n }
    }
    return ''
}

function Uninstall-Tunnels {
    foreach ($n in @($name, $testname) + $legacy) {
        & "$wgdir\wireguard.exe" /uninstalltunnelservice $n 2>&1 | Out-Null
    }
    Start-Sleep -Seconds 2
}

function Remove-Watchdogs {
    foreach ($t in $task, $oldtask) {
        Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue
    }
}

function Wait-Handshake($tunnel, $seconds) {
    for ($i = 0; $i -lt [math]::Ceiling($seconds / 2); $i++) {
        ping.exe -n 1 -w 1000 $GatewayIP | Out-Null
        $s = & "$wgdir\wg.exe" show $tunnel 2>&1 | Out-String
        if ($s -match 'latest handshake') { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}

# Hydroxy's optional TUN service (proxy-route TUN) cannot share the PC with this tunnel; it is put back on `down`.
function Restore-AppTun {
    foreach ($d in $dir, $olddir) {
        foreach ($svc in 'hydroxy-tun', 'droxy-tun') {
            if (-not (Test-Path "$d\$svc.stopped")) { continue }
            Start-Service $svc -ErrorAction SilentlyContinue
            Remove-Item "$d\$svc.stopped" -Force -ErrorAction SilentlyContinue
            Log 'put the Hydroxy TUN service back as it was'
        }
    }
}

# Bridged VMs talk to the network below this computer's IP stack, so no tunnel or firewall rule sees them.
function Disable-Bridges {
    $found = Get-NetAdapter -Physical -ErrorAction SilentlyContinue |
        Get-NetAdapterBinding -ComponentID $BridgeIds -ErrorAction SilentlyContinue | Where-Object { $_.Enabled }
    foreach ($b in $found) {
        "$($b.Name)|$($b.ComponentID)" | Add-Content $bridges
        Disable-NetAdapterBinding -Name $b.Name -ComponentID $b.ComponentID -ErrorAction SilentlyContinue
        Log "bridged VMs blocked: switched off $($b.ComponentID) on one network adapter"
    }
}

function Restore-Bridges {
    if (-not (Test-Path $bridges)) { return }
    foreach ($line in Get-Content $bridges) {
        $n, $c = $line -split '\|', 2
        if ($n -and $c) { Enable-NetAdapterBinding -Name $n -ComponentID $c -ErrorAction SilentlyContinue }
    }
    Remove-Item $bridges -Force -ErrorAction SilentlyContinue
    Log 'bridge drivers for VMs put back'
}

function External-Switch {
    # an external switch binds the Hyper-V switch protocol (vms_pp) to a physical adapter
    $bound = Get-NetAdapter -Physical -ErrorAction SilentlyContinue |
        Get-NetAdapterBinding -ComponentID 'vms_pp' -ErrorAction SilentlyContinue | Where-Object { $_.Enabled }
    return [bool]$bound
}

function Gateway-Answers { (ping.exe -n 1 -w 1500 $GatewayIP | Out-String) -match 'Reply from' }

if ($Cmd -ne 'watchdog' -and -not (Test-Admin)) {
    if ($Elevated) {
        # already the one re-launch and still not an administrator: stop here, never spawn another window
        "$(Get-Date -Format s) not an administrator after the re-launch; giving up" | Add-Content "$env:TEMP\hydroxy-wg-elevate.log"
        return
    }
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", $Cmd, '-Elevated')
    if ($Gateway) { $a += @('-Gateway', $Gateway) }
    if ($FailOpen) { $a += '-FailOpen' }
    Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList $a -Wait
    return
}

New-Item -ItemType Directory -Force $dir | Out-Null
icacls $dir /inheritance:r /grant:r 'SYSTEM:(OI)(CI)F' 'Administrators:(OI)(CI)F' | Out-Null
$GatewayIP = Get-Gateway
Log "start: cmd=$Cmd admin=$(Test-Admin) failopen=$FailOpen"

switch ($Cmd) {

    'up' {
        if (-not (Test-Path "$wgdir\wireguard.exe")) { Log 'FAIL: WireGuard for Windows is not installed (winget install WireGuard.WireGuard).'; break }
        foreach ($src in $sources) {
            if (Test-Path $src) {
                Copy-Item $src $full -Force
                Remove-Item $src -Force
                Log 'config moved from your user folder into the protected folder'
                break
            }
        }
        if (-not (Test-Path $full) -and (Test-Path "$olddir\doxy-homerelay.conf")) {
            Copy-Item "$olddir\doxy-homerelay.conf" $full -Force
            Log 'config taken over from the older install'
        }
        if (-not (Test-Path $full)) { Log "FAIL: no WireGuard config. Import one in Hydroxy's setup (or copy it to $($sources[0]))."; break }

        # Never remove a tunnel that is already there: a fail-closed one is what is blocking the direct route.
        if (Installed-Name) {
            Log 'FAIL: the tunnel is already installed. Run down first. Nothing was changed.'
            break
        }

        # Full tunnel only: every connection, DNS and IPv6 included, must go inside.
        $conf = Get-Content $full
        $allowed = ($conf | Where-Object { $_ -match '^\s*AllowedIPs\s*=' }) -join ','
        if ($allowed -notmatch '0\.0\.0\.0/0') { Log 'FAIL: this config is not a full tunnel (AllowedIPs has no 0.0.0.0/0). Nothing was changed.'; break }
        if (-not ($conf | Where-Object { $_ -match '^\s*DNS\s*=' })) { Log 'FAIL: this config has no DNS line, so lookups could go around the tunnel. Add one. Nothing was changed.'; break }
        if ($allowed -notmatch '::/0') {
            $conf = $conf | ForEach-Object { if ($_ -match '^\s*AllowedIPs\s*=' -and $_ -match '0\.0\.0\.0/0') { "$($_.TrimEnd()), ::/0" } else { $_ } }
            $conf | Set-Content $full -Encoding ascii
            Log 'added ::/0 so IPv6 cannot go around the tunnel'
        }
        if (External-Switch) { Log 'FAIL: a Hyper-V external (bridged) switch exists. VMs on it would skip the tunnel. Use the Default Switch or an internal switch with NAT, then try again. Nothing was changed.'; break }
        $GatewayIP | Set-Content $gwfile -Encoding ascii

        $dt = Get-Service 'hydroxy-tun', 'droxy-tun' -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Running' } | Select-Object -First 1
        if ($dt) {
            Stop-Service $dt.Name -Force -ErrorAction SilentlyContinue
            'stopped' | Set-Content "$dir\$($dt.Name).stopped"
            Log 'stopped the Hydroxy TUN service (it conflicts with this tunnel)'
            Start-Sleep -Seconds 3
        }
        Uninstall-Tunnels
        # 1. pre-flight on a split tunnel: only the gateway's tunnel address moves, internet untouched
        $conf | Where-Object { $_ -notmatch '^\s*DNS\s*=' } |
            ForEach-Object { if ($_ -match '^\s*AllowedIPs\s*=') { "AllowedIPs = $GatewayIP/32" } else { $_ } } |
            Set-Content $test -Encoding ascii
        & "$wgdir\wireguard.exe" /installtunnelservice $test
        $ok = Wait-Handshake $testname 30
        $pingOk = $ok -and (Gateway-Answers)
        & "$wgdir\wireguard.exe" /uninstalltunnelservice $testname 2>&1 | Out-Null
        Remove-Item $test -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
        if (-not $pingOk) { Restore-AppTun; Log 'PRE-FLIGHT FAILED: no handshake with the gateway. Nothing was changed; your internet is as it was.'; break }
        Log 'pre-flight passed (handshake and ping through the safe tunnel)'

        # 2. the real tunnel, tested before it is trusted
        & "$wgdir\wireguard.exe" /installtunnelservice $full
        $up = Wait-Handshake $name 25
        $web = $false
        if ($up) {
            $code = & curl.exe -s -m 10 -o NUL -w '%{http_code}' https://www.gstatic.com/generate_204 2>&1
            $web = ($code -eq '204')
        }
        if (-not ($up -and $web)) {
            Log 'TUNNEL TEST FAILED (no handshake or no internet through it). Removing it; internet restored.'
            Uninstall-Tunnels
            Restore-AppTun
            break
        }

        Disable-Bridges

        # 3. watchdog
        if (-not $FailOpen) { 'closed' | Set-Content $flag } else { Remove-Item $flag -Force -ErrorAction SilentlyContinue }
        Copy-Item $PSCommandPath "$dir\hydroxy-wg.ps1" -Force
        Remove-Watchdogs
        $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$dir\hydroxy-wg.ps1`" watchdog"
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        Start-ScheduledTask -TaskName $task
        $mode = if ($FailOpen) { 'fail OPEN (removes itself after about 40 s without the gateway)' } else { 'fail CLOSED (stays blocked if the gateway stops)' }
        Log "UP. Every connection on this PC goes through the tunnel. Watchdog on: $mode."
    }

    'down' {
        Remove-Watchdogs
        Uninstall-Tunnels
        Restore-Bridges
        Restore-AppTun
        Log 'DOWN. Tunnel and watchdog removed. The PC connects normally again.'
    }

    'status' {
        $n = Installed-Name
        Write-Host "tunnel service : $(if ($n) { (Get-Service "WireGuardTunnel`$$n").Status } else { 'not installed' })"
        if ($n) {
            $s = & "$wgdir\wg.exe" show $n 2>&1 | Out-String
            ($s -split "`n" | Where-Object { $_ -match 'latest handshake|transfer' }) | ForEach-Object { Write-Host $_.Trim() }
        }
        Write-Host "bridged VMs    : $(if (Test-Path $bridges) { 'blocked' } else { 'not changed' })"
        Write-Host "watchdog       : $((Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue).State)"
        Write-Host "gateway answers: $(Gateway-Answers)"
    }

    'watchdog' {
        $bad = 0
        Start-Sleep -Seconds 40                      # grace period after boot or start
        while ($true) {
            Start-Sleep -Seconds 5
            $n = Installed-Name
            if (-not $n) { $bad = 0; continue }
            $svc = Get-Service "WireGuardTunnel`$$n" -ErrorAction SilentlyContinue
            if ($svc.Status -ne 'Running') {         # a stopped tunnel blocks nothing: bring it back
                if (Test-Path $flag) { Start-Service $svc.Name -ErrorAction SilentlyContinue }
                $bad = 0; continue
            }
            if (Gateway-Answers) { $bad = 0; continue }
            $bad++
            if ($bad -ge 6) {                        # 6 misses x about 6.5 s = about 40 s
                if (Test-Path $flag) { "$(Get-Date -Format s) gateway silent; staying closed (fail-closed mode)" | Add-Content $log; $bad = 0; continue }
                & "$wgdir\wireguard.exe" /uninstalltunnelservice $n 2>&1 | Out-Null
                "$(Get-Date -Format s) gateway silent for 40 s: tunnel removed, PC is direct again" | Add-Content $log
                msg.exe * /time:60 'Hydroxy: the WireGuard gateway stopped answering, so the tunnel was removed and your internet is direct again.' 2>&1 | Out-Null
                $bad = 0
            }
        }
    }
}

# a readable copy of the log (it holds no keys) next to your files, since the real one sits in the protected folder
if (Test-Path $log) { Copy-Item $log (Join-Path $env:USERPROFILE 'hydroxy-wg.log') -Force -ErrorAction SilentlyContinue }
