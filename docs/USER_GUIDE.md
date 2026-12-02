# Droxy user guide

Written 2 December 2026. Plain words. Technical detail is in [DOCUMENTATION.md](DOCUMENTATION.md).

## What Droxy is, and what it gets you

Droxy is your own private proxy app for Windows. It runs a proxy engine (the mihomo core), sends your traffic through
your own Raspberry Pi, and shows you where everything goes.

What it achieves:

- **Your traffic leaves through your own route** (Pi direct, or Pi through WARP), not straight from your PC.
- **Proof, not hope:** website tests, exit address, and a live map that only claims what it has proven.
- **TUN mode:** one switch that captures *all* programs, not only the ones set to use a proxy. While it is on,
  anything that tries to go around the tunnel is blocked, not leaked.
- **No open door:** nothing listens for the outside world (see "Security" below).

## First time

1. Install Python 3.12 with tkinter. Nothing else to install.
2. Open Droxy from the Desktop shortcut. It starts the core if one is not running.
3. The header shows **Tunnel: on** when the SSH tunnel to the Pi is up. If it says **Start tunnel**, press it.
4. Press **Run full check**. Green means traffic got through.

> Screenshot: Overview screen with the map (add yours here)

## Everyday use

| You want | Do this |
|---|---|
| Use Droxy | Open it. Leave **Turn the Windows proxy on when Droxy starts** ticked. |
| See where traffic goes | Overview map. Lines are green only when proven. |
| Check you are not leaking | Press **Run full check**. The exit address should be your route's, not your home's. |
| Hide the window | Press **X**. It goes to the tray. Right-click the tray icon, **Exit**, to quit. |
| Capture every program | Press the **TUN** button (see below). |
| Change route | Route screen, pick a server, **Apply**. |

> Screenshot: Route screen (add yours here)

## TUN mode

TUN is a separate Windows service called `droxy-tun`. It is a program Droxy installs once, with your approval.

**Install (once).** In a normal PowerShell:

```powershell
cd REDACTED\tun
.\manage.ps1
```

Windows asks for administrator approval. The installer prints its own SHA-256 code and the core's code. Compare the
codes with the ones Claude gave you, then type the confirmation it asks for.

**Use.** On the Overview screen press **TUN**. The state shows:

| Word | Meaning |
|---|---|
| Off | Not running. Normal internet. |
| Starting | Adapter coming up. Nothing is proven yet. |
| On | Adapter up, core alive, blocking rules counted, route answers. Only then. |
| Route down | The Pi route is not answering. **Everything is blocked, not leaked.** |
| Core down / Problem / Unknown | See "When something breaks". |

Turning TUN **off** needs the Windows administrator prompt again. That is on purpose.

**What the map shows.** With TUN on the map reads: All programs → TUN adapter → Droxy TUN → your route → Internet.
After the next service update it also shows how many connections are open and the download and upload speed. Until
then it says "no live numbers". It never invents numbers.

**Direct is blocked under TUN.** If you pick the DIRECT route while TUN is on, Droxy shows "blocked by TUN". That is
correct: the whole point is that nothing goes around the tunnel.

> Screenshot: TUN on, with the map (add yours here)

## When something breaks

**Start here: press Run full check, then read the red lines.**

| Symptom | Do this |
|---|---|
| **No internet at all, TUN shows Route down** | The Pi route is down. Check the Pi is on, then the header **Tunnel** button. Rules stay on by design. |
| **No internet at all, TUN says Unknown or Core down** | Open an *administrator* PowerShell: `cd REDACTED\tun; .\manage.ps1 -Action unblock`. If that fails, restart Windows: blocking rules do not survive a restart. |
| **TUN button does nothing** | Service not installed (button says "Not set up"). Run the install above. |
| **Windows says access denied on start** | Run `.\manage.ps1 -Action install` again. |
| **Header says Start tunnel** | The SSH link to the Pi is down. Press it. If it fails, check the Pi. |
| **Exit address shows your home address** | The proxy is not in use. Check the system proxy switch on Overview, or turn TUN on. |
| **Map says "NOT PROVEN"** | Nothing is wrong yet; Droxy just has not proven it. Press **Run full check**. |
| **Port 7897 already used** | Another proxy app (for example Clash Verge) is running. Exit it. |
| **Window freezes briefly** | Starting the core can pause it for a moment. Wait. |
| **A site loads without the tunnel** | Report it. With TUN on, it should be impossible. |

**Remove TUN completely:** `.\manage.ps1 -Action uninstall` (administrator prompt).

## Security: what Droxy does and does not do

- **Local only.** The proxy listens on 127.0.0.1. The core's control pipe is system-only. No port is open to the
  network.
- **Random secret per run.** Any action needs a per-run random token. Inputs are validated. Secrets are never logged.
- **TUN service protections:** settings and files are admin-owned; the service cannot be stopped or changed by your
  normal account; turning TUN off needs the Windows prompt; no shell strings are built from input.
- **Droxy does not change** Clash Verge, Windows services or your Pi without you confirming.

**Not guaranteed:** no software can promise "no leaks, no entry points". What Droxy gives you is tests that you can
repeat. Known gaps are listed in the task board.

> Where to run the leak checks: Diagnostics screen, leak tests and open ports.

## Updating Droxy

```powershell
cd REDACTED\src; python build.py
```

Exit Droxy from the tray, then:

```powershell
& "REDACTED\tools\apply-update.ps1"
```

Updating the TUN service itself is separate: `.\manage.ps1 -Action uninstall`, then `.\manage.ps1`, then check the
program code it prints.

## Privacy notes

- `data/core.log` lists programs and sites that used Droxy and is not trimmed. Keep it private. It is not committed
  to git.
- `config.json` and `data/` are local only and git-ignored.
