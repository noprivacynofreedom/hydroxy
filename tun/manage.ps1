# Installs or removes Hydroxy's TUN service. Run in an ORDINARY PowerShell window; Windows asks for administrator
# rights for the program itself, which shows what it will do and waits for a typed word.
#   manage.ps1                install (default)
#   manage.ps1 -Action apply  save changed settings (settings.proposal.json) after showing the difference
#   manage.ps1 -Action stop   TUN off (also: NIC OFF in Hydroxy)
#   manage.ps1 -Action unblock   remove only Hydroxy's blocking rules (the way back if you are offline)
#   manage.ps1 -Action uninstall remove everything
#   manage.ps1 -Action update    an installed service older than this build: uninstall, then install this build
param([ValidateSet('install', 'apply', 'stop', 'unblock', 'uninstall', 'update')][string]$Action = 'install')
$ErrorActionPreference = 'Stop'

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if ($me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an ordinary PowerShell window. It asks for administrator rights itself.'
}
$exe = Join-Path $PSScriptRoot 'dist\hydroxy-tun.release.exe'
$proposal = Join-Path $PSScriptRoot 'settings.proposal.json'
# the mihomo core: Hydroxy's own core folder first, then Clash Verge's copy
$core = @((Join-Path $PSScriptRoot '..\core\mihomo.exe'), (Join-Path $env:ProgramFiles 'Clash Verge\verge-mihomo.exe')) |
    Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $core -and $Action -in 'install', 'update') { throw 'The mihomo core is missing: put mihomo.exe in Hydroxy''s core folder first.' }
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if (-not (Test-Path -LiteralPath $exe)) { throw "Build it first: $exe is missing." }

$arguments = switch ($Action) {
    'install' { "install --owner-sid $sid --core `"$core`" --settings `"$proposal`"" }
    'apply'   { "apply --file `"$proposal`"" }
    default   { $Action }
}
# Already installed: say so plainly instead of opening a window that only answers "already exists".
$installedExe = Join-Path $env:ProgramFiles 'Hydroxy\hydroxy-tun.exe'
if ($Action -eq 'update') {
    $present = Get-Service -Name 'hydroxy-tun' -ErrorAction SilentlyContinue
    if ($present -and (Test-Path -LiteralPath $installedExe) -and
        ((Get-FileHash -LiteralPath $installedExe).Hash -eq (Get-FileHash -LiteralPath $exe).Hash)) {
        'The TUN service is already up to date. Nothing to do.'; exit 0
    }
    if ($present) {
        'Step 1 of 2: removing the old TUN service. Answer the Windows prompt, then follow that window.'
        Start-Process -FilePath $exe -ArgumentList 'uninstall' -Verb RunAs -Wait
        if (Get-Service -Name 'hydroxy-tun' -ErrorAction SilentlyContinue) { 'The old service is still there. Nothing more was changed.'; exit 1 }
    }
    'Step 2 of 2: installing this build. Answer the Windows prompt, then follow that window.'
    Start-Process -FilePath $exe -ArgumentList "install --owner-sid $sid --core `"$core`" --settings `"$proposal`"" -Verb RunAs -Wait
    'Done. In Hydroxy, switch NIC or TUN on again: it asks for its settings once.'
    exit 0
}
if ($Action -eq 'install' -and (Get-Service -Name 'hydroxy-tun' -ErrorAction SilentlyContinue)) {
    $same = (Test-Path -LiteralPath $installedExe) -and
        ((Get-FileHash -LiteralPath $installedExe).Hash -eq (Get-FileHash -LiteralPath $exe).Hash)
    if ($same) { 'The TUN service is already installed and up to date. Nothing to do.'; exit 0 }
    'The TUN service is installed but older than this build. To update it: run'
    '  manage.ps1 -Action uninstall   then   manage.ps1'
    'Your settings and the WireGuard key are kept in Hydroxy''s data folder; NIC asks for them again after.'
    exit 1
}
# The installed copy handles stop, unblock and apply. Uninstall runs from here, so it can delete the installed folder.
$installed = Join-Path $env:ProgramFiles 'Hydroxy\hydroxy-tun.exe'
$run = if ($Action -in 'stop', 'unblock', 'apply' -and (Test-Path -LiteralPath $installed)) { $installed } else { $exe }
'Opening the administrator window. Answer the Windows prompt, then follow that window.'
Start-Process -FilePath $run -ArgumentList $arguments -Verb RunAs -Wait
