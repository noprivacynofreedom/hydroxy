# Hydroxy user guide

Written 2 December 2026. Plain words. Technical detail is in [DOCUMENTATION.md](DOCUMENTATION.md).

To install a new build, follow [QUICKSTART.md](../QUICKSTART.md) in the repo root.

## What Hydroxy is, and what it gets you

Hydroxy is your own private proxy app for Windows. It runs a proxy engine (the mihomo core), sends your traffic through
your own gateway (a Raspberry Pi or a small server), and shows you where everything goes.

What it achieves:

- **Your traffic leaves through your own route** (gateway direct, or gateway through WARP), not straight from your PC.
- **Proof, not hope:** website tests, exit address, and a live map that only claims what it has proven.
- **TUN mode:** one switch that captures *all* programs, not only the ones set to use a proxy. While it is on,
  anything that tries to go around the tunnel is blocked, not leaked.
- **No open door:** nothing listens for the outside world (see "Security" below).

## First time

1. Install Python 3.12 with tkinter. Nothing else to install.
2. Open Hydroxy from the Desktop shortcut. It starts the core if one is not running.
3. The header shows **Tunnel: on** when the SSH tunnel to the gateway is up. If it says **Start tunnel**, press it.
4. Press **Run full check**. Green means traffic got through.

> Screenshot: Overview screen with the map (add yours here)

## Everyday use

| You want | Do this |
|---|---|
| Use Hydroxy | Open it. Leave **Turn the Windows proxy on when Hydroxy starts** ticked. |
| See where traffic goes | Overview map. Lines are green only when proven. |
| Check you are not leaking | Press **Run full check**. The exit address should be your route's, not your home's. |
| Hide the window | Press **X**. It goes to the tray. Right-click the tray icon, **Exit**, to quit. |
| Capture every program | Press the **TUN** button (see below). |
| Change route | Route screen, pick a server, **Apply**. |

> Screenshot: Route screen (add yours here)

## Look closer: addresses and tests from each point

On Overview, under the map, the **Look closer** row has four controls.

| Control | What it does |
|---|---|
| **Show addresses** | Adds an address under every device on the map, in any layout. It switches itself off after a minute, is never saved or logged, and says "address not known" where it has none. |
| **Test from this PC** | Ping and TCP connect to the gateway, a DNS lookup, and a trace to the gateway. |
| **Test from the gateway** | Runs fixed read-only commands on the gateway over SSH: ping to its router and to the internet, DNS, and a check that the gateway's own link toward its router is inside WARP. Nothing is installed or changed. Needs `"gateway_user": "<login name>"` in `config.json`. |
| **UDP / WebRTC leak test** | Sends a STUN request by UDP straight from this PC, the way a browser's WebRTC does. A reply showing an address other than your route's exit is a leak. With TUN on, UDP is refused, so no reply is the correct result. |

The line under the map shows how many TCP and UDP connections are open now.

**What reaches the map.** A failed test turns the exit leg red with "LEAK FOUND" and the test's name, and adds a
finding. Unencrypted connections already show red as "UNENCRYPTED TRAFFIC". A passing test adds nothing red.

**Limits.** ICMP ping cannot cross a proxy, so beyond the gateway the tests use TCP and HTTP. "No UDP reply" only counts
as safe if the PC has internet at that moment; otherwise the test says inconclusive. Traceroute is not installed on
the gateway by default, so that single test is skipped there. The gateway's own ordinary traffic (updates, DNS lookups) is not
inside WARP by design; the test shows this as information, not as a failure.

### Router check, kill switch and timed leak test

- **Check router exposure** (Look closer): asks the router over UPnP which ports it forwards in from the internet. It is read-only, uses no password and only contacts private addresses. A forward you have not accepted is shown as a failure. **Accept router as normal** stores the current forwards as the ones you set up yourself, so later new ones are flagged. UPnP cannot show the firewall level or the DMZ switch; check those in the router pages.
- **Kill switch on the map:** with TUN on the link reads "KILL SWITCH ON". If the service gives no fresh answer it reads "KILL SWITCH UNSURE".
- **Timed leak test:** every five minutes, while a route with a known exit is in use and you are not in game mode, Hydroxy runs the UDP / WebRTC test quietly. A failure turns the exit link red until a later run passes.

### The map and the switches

- **One map:** This PC > Hydroxy > Gateway > Cloudflare WARP > VPN > Internet, always in that order. What carries traffic is lit and animated; everything else is grey and says disconnected. A chain of servers shows one stop each, and a multihop VPN reads "multihop" (click the eye for the server names).
- **Switches:** TUN, System proxy, VPN, Animations, Auto ping and Show addresses are switches. A switch shows only what the backend reports. After a click it shows STARTING or STOPPING with a spinner until the backend confirms; if the change does not arrive it says DID NOT START or DID NOT STOP for 15 seconds. The Windows administrator prompt for TUN opens in front of Hydroxy.
- **Envelopes:** each envelope is one request Hydroxy made. A red envelope at the start of the route means Hydroxy sent a request and got no reply (it cannot tell where it stopped). Envelopes appear only while Hydroxy is carrying traffic.
- **What TUN blocks and carries:** the button under Look closer lists what the service blocks (direct internet, DNS outside the tunnel, UDP, IPv6), what it allows, and which programs hold internet connections now.

## TUN mode

TUN is a separate Windows service called `hydroxy-tun`. It is a program Hydroxy installs once, with your approval.

**Install (once).** In a normal PowerShell:

```powershell
& ".\tun\manage.ps1"
```

Windows asks for administrator approval. The installer prints its own SHA-256 code and the core's code. Compare the
codes with the ones Claude gave you, then type the confirmation it asks for.

**Use.** On the Overview screen press **TUN**. The state shows:

| Word | Meaning |
|---|---|
| Off | Not running. Normal internet. |
| Starting | Adapter coming up. Nothing is proven yet. |
| On | Adapter up, core alive, blocking rules counted, route answers. Only then. |
| Route down | The gateway route is not answering. **Everything is blocked, not leaked.** |
| Core down / Problem / Unknown | See "When something breaks". |

Turning TUN **off** needs the Windows administrator prompt again. That is on purpose.

**What the map shows.** With TUN on the map reads: All programs → TUN adapter → Hydroxy TUN → your route → Internet.
After the next service update it also shows how many connections are open and the download and upload speed. Until
then it says "no live numbers". It never invents numbers.

**The Windows proxy switch.** Overview shows **On** and **Off** side by side, with the real Windows setting lit
and a sentence beside it: Hydroxy, off, or another proxy (then neither is lit and the address is shown). Pressing the
state already set does nothing. **TUN and the proxy:** TUN already captures every program, and programs that follow the
Windows proxy would reach Hydroxy's own core, whose direct route TUN blocks (this is why Steam failed). So turning TUN
on turns the Windows proxy off if Hydroxy had it on, tells you first, and turns it back on when TUN is off. If you press
the proxy switch yourself in between, your choice wins and nothing is restored.

**Direct is blocked under TUN.** If you pick the DIRECT route while TUN is on, Hydroxy shows "blocked by TUN". That is
correct: the whole point is that nothing goes around the tunnel.

> Screenshot: TUN on, with the map (add yours here)

### Program exceptions

Overview, "Program exceptions": **Add program...** picks an .exe (full path only), **Remove selected** drops it, **Apply to TUN (Windows prompt)** hands the list to the TUN service. Nothing changes in the tunnel until you answer the Windows administrator prompt, read the difference it shows and type the confirmation. Listed programs then leave unencrypted through your internet provider (UDP allowed). A triangle marks a program in a folder ordinary programs can write to: whatever replaces that file would skip the tunnel too. The map note on All programs reads "N SKIP TUNNEL: name".

## TUN service: install, update, remove

The service runs as LocalSystem. Every elevated step is performed by the operator, never by Hydroxy or an assistant.
Each step is gated by an integrity check and a typed confirmation.

**Prerequisites**
- Windows 11, Administrator rights available through the UAC prompt.
- A built service binary at `tun\dist\hydroxy-tun.release.exe` (from `cargo build --release --offline` in `tun\`).
- An approved route in `tun\settings.proposal.json` (server, port, home ranges, direct programs).
- Clash Verge installed at `C:\Program Files\Clash Verge`: the installer copies its `verge-mihomo.exe` as the core until Hydroxy has its own.
- No other proxy or TUN software holding port 7897 or the adapter name.

**Install**
1. Record the SHA-256 of the binary: `Get-FileHash .\tun\dist\hydroxy-tun.release.exe`. Current build:
   `7aa2bee1b76b3e11ad5316895acdaf9428e619c70b44f2676cb4c77100375680`.
2. Run `& ".\tun\manage.ps1"` from an ordinary PowerShell (the script refuses to run from an elevated one). It starts the binary elevated through UAC.
3. The elevated binary prints its own SHA-256, the SHA-256 of the proxy core it will copy, the owner SID, and any
   approved programs located outside Program Files or Windows. Compare the first two against the values recorded in
   step 1 and the release notes. **Stop if either differs.**
4. Review the settings summary (route, home ranges, direct programs) and type the confirmation.
5. The installer creates `C:\Program Files\Hydroxy` and `C:\ProgramData\Hydroxy`, sets Administrators as owner with
   protected ACLs, registers the `hydroxy-tun` service with a restricted security descriptor (the operator may start
   and read it, not stop, reconfigure or delete it), and refuses to run if the data folder already exists.
6. Verify: Hydroxy's TUN button reads **Not set up** before and **Off** after. Start it; the state must reach **On**
   (adapter up, core alive, blocking rules counted, route answering).

**Update everything in one step.** Exit Hydroxy from the tray, then run in an ordinary PowerShell:

```powershell
& ".\tools\update-all.ps1"
```

It applies the app update, then compares the new service build with the installed one. If they differ it runs
uninstall and install through the usual administrator prompts. It prints the build's SHA-256; the installer window
must show the same code. `apply-update.ps1` alone updates only the app, never the service.

**Update (replace the binary)**
1. Turn TUN off in Hydroxy (UAC prompt) or run `& ".\tun\manage.ps1" -Action stop`.
2. `& ".\tun\manage.ps1" -Action uninstall`, then repeat the install steps with the new binary and compare the new hash.
3. Rebuilding Hydroxy itself does not require this; only changes under `tun\` do.

**Apply a settings change without reinstalling:** `& ".\tun\manage.ps1" -Action apply` (UAC prompt, summary, confirmation).

**Emergency release:** `& ".\tun\manage.ps1" -Action unblock` removes the blocking rules without removing the service. Blocking
rules are not persistent, so a Windows restart also clears them.

**Remove:** `& ".\tun\manage.ps1" -Action uninstall`. The data folder, service and rules are removed; failures are collected
and reported rather than hidden.

**Verification after any install or update**
- `C:\ProgramData\Hydroxy\snapshot.json` is rewritten at least every 3 seconds while the service runs.
- With TUN on and the system proxy off, the exit address matches the route, not the ISP.
- A socket bound to the physical adapter fails to connect (the blocking rules hold).
- DNS queries resolve to the tunnel's fake-IP range and are not visible on the physical adapter.

## Hop chain manager (Route tab)

The Route tab has a card called **Hop chain (nodes)**. It lets you build the route one machine at a time, without
editing files. Open **Setup** (the Route tab), press **Create my setup** once if you have not, then use the card.

1. Press **Add hop**. Give it a name, pick the protocol (Shadowsocks, WireGuard, SOCKS5 or SSH), then the server,
   the port and the MTU. Leave the MTU at 1280 for tunnels inside tunnels.
2. Fill the fields that appear for that protocol:
   - Shadowsocks: cipher, key, and the UDP relay switch.
   - WireGuard: your private key, the peer's public key, your tunnel IP and the DNS address.
   - SOCKS5: a user name and password only if the proxy asks for them, and the remote DNS switch.
   - SSH: user name and password.
3. **Chain through (detour)** says which other hop this one is reached through. For your target route set Shadowsocks
   to nothing, and set the Mullvad WireGuard hop to go through the Shadowsocks hop: your traffic is then wrapped in
   Shadowsocks on its way out, with the Mullvad tunnel inside it. Hydroxy refuses loops and refuses to remove or
   switch off a hop that another hop goes through.
4. Each row has an **ON | OFF** box, **▲ ▼** to reorder, **Edit**, **Remove**, **Use** (make this node the route in
   use) and **Ping / Handshake**.
5. Press **Apply and restart core**. Hydroxy builds the core's setup from your hops. The map on the Overview tab is
   drawn from the same hops, in order, from this PC outward.

**Presets.** At the top of the hop card, pick a preset and press **Use preset**. It switches the hops ON or OFF and
sets the route in one step, then offers to restart the core, so the core and the Overview map change together.
**Gaming: Direct** is built in: every hop OFF and traffic goes straight out. To make your own, set the hops the way you
want, press **Save current as preset** and name it (for example "Full lab chain"). A preset stores names only, never a
key. Hydroxy refuses a preset that would leave a hop on while the hop it goes through is off.

**The map follows your hops.** A hop shown as a plain stop is drawn once. For the Mullvad WireGuard hop, switch **Draw as a
VPN (entry + exit stops)** ON and type an exit location label (for example the server name). The Overview map then
shows "Mullvad entry" and "Mullvad exit" stops after the other hops, with their places hidden until you click the eye.
No key ever reaches the map. **Import WireGuard file** on the hop card turns a `.conf` into a hop with its keys sealed.

What the test button proves: SOCKS5 gets a real handshake and SSH shows its banner. Shadowsocks proves only that the
TCP port is open (not the UDP relay). WireGuard is pinged, and its real handshake shows only when the route is on. A
hop that is reached through another hop cannot be tested from this PC, and the test says so.

Keys and passwords: they are saved encrypted for your Windows account, shown as dots while you type, and a saved key
is never shown again (leave the box empty when you edit to keep it). They never go into the log, the map or the test
results. The file is `data/profiles.json`. Hydroxy makes it readable only by your Windows user, and refuses to save if
Windows will not do that. The core's own temporary config holds the keys while it runs and is wiped after start.

## When something breaks

**Start here: press Run full check, then read the red lines.**

| Symptom | Do this |
|---|---|
| **No internet at all, TUN shows Route down** | The gateway route is down. Check the gateway is on, then the header **Tunnel** button. Rules stay on by design. |
| **No internet at all, TUN says Unknown or Core down** | Open an ordinary (not administrator) PowerShell and run `& ".\tun\manage.ps1" -Action unblock`; the script asks for administrator rights itself and refuses to run from an elevated window. If that fails, restart Windows: blocking rules do not survive a restart. |
| **TUN button does nothing** | Service not installed (button says "Not set up"). Run the install above. |
| **Windows says access denied on start** | The install may be incomplete. Run `& ".\tun\manage.ps1" -Action uninstall`, then install again. |
| **Header says Start tunnel** | The SSH link to the gateway is down. Press it. If it fails, check the gateway. |
| **Exit address shows your home address** | The proxy is not in use. Check the system proxy switch on Overview, or turn TUN on. |
| **Map says "NOT PROVEN"** | Nothing is wrong yet; Hydroxy just has not proven it. Press **Run full check**. |
| **Port 7897 already used** | Another proxy app (for example Clash Verge) is running. Exit it. |
| **Window freezes briefly** | Starting the core can pause it for a moment. Wait. |
| **A site loads without the tunnel** | Report it. With TUN on, it should be impossible. |

**Remove TUN completely:** `& ".\tun\manage.ps1" -Action uninstall` (administrator prompt).

## Security: what Hydroxy does and does not do

- **Local only.** The proxy listens on 127.0.0.1. The core's control pipe is system-only. No port is open to the
  network.
- **Random secret per run.** Any action needs a per-run random token. Inputs are validated. Secrets are never logged.
- **TUN service protections:** settings and files are admin-owned; the service cannot be stopped or changed by your
  normal account; turning TUN off needs the Windows prompt; no shell strings are built from input.
- **Hydroxy does not change** Clash Verge, Windows services or your gateway without you confirming.

**Not guaranteed:** no software can promise "no leaks, no entry points". What Hydroxy gives you is tests that you can
repeat. Known gaps are listed in the task board.

> Where to run the leak checks: Diagnostics screen, leak tests and open ports.

## Updating Hydroxy

```powershell
cd .\src; python build.py
```

Exit Hydroxy from the tray, then:

```powershell
& ".\tools\apply-update.ps1"
```

Updating the TUN service itself is separate: `& ".\tun\manage.ps1" -Action uninstall`, then `& ".\tun\manage.ps1"`, then check the
program code it prints.

## Privacy notes

- `data/core.log` lists programs and sites that used Hydroxy and is not trimmed. Keep it private. It is not committed
  to git.
- `config.json` and `data/` are local only and git-ignored.
