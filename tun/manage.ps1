# Installs or removes Droxy's TUN service. Run in an ORDINARY PowerShell window; Windows asks for administrator
# rights for the program itself, which shows what it will do and waits for a typed word.
#   manage.ps1                install (default)
#   manage.ps1 -Action apply  save changed settings (settings.proposal.json) after showing the difference
#   manage.ps1 -Action stop   TUN off (also: NIC OFF in Hydroxy)
#   manage.ps1 -Action unblock   remove only Hydroxy's blocking rules (the way back if you are offline)
#   manage.ps1 -Action uninstall remove everything
param([ValidateSet('install', 'apply', 'stop', 'unblock', 'uninstall')][string]$Action = 'install')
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
if (-not $core -and $Action -eq 'install') { throw 'The mihomo core is missing: put mihomo.exe in Hydroxy''s core folder first.' }
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if (-not (Test-Path -LiteralPath $exe)) { throw "Build it first: $exe is missing." }

$arguments = switch ($Action) {
    'install' { "install --owner-sid $sid --core `"$core`" --settings `"$proposal`"" }
    'apply'   { "apply --file `"$proposal`"" }
    default   { $Action }
}
# The installed copy handles stop, unblock and apply. Uninstall runs from here, so it can delete the installed folder.
$installed = Join-Path $env:ProgramFiles 'Hydroxy\hydroxy-tun.exe'
$run = if ($Action -in 'stop', 'unblock', 'apply' -and (Test-Path -LiteralPath $installed)) { $installed } else { $exe }
'Opening the administrator window. Answer the Windows prompt, then follow that window.'
Start-Process -FilePath $run -ArgumentList $arguments -Verb RunAs -Wait
