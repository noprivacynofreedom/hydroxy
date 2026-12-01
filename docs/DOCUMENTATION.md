# Droxy: how it is built and wired

Companion to [repo_map.md](../repo_map.md). Written 2 December 2026, last updated the same day.

## 0. Goal and roadmap

Droxy is the owner's own private proxy app. Over time it should have the capabilities of Clash Verge and its
mihomo core, in its own design, so Clash Verge's window is not needed. mihomo stays as the engine.

What matters most to the owner: **privacy, confidence in the connection, seeing exactly how much goes exactly
where, and what metadata they leave behind.** That sets the order:

| Stage | What | State |
|---|---|---|
| A | Traffic record: amounts per program, destination and route, kept after connections close | Designed, not built |
| B | Bypass watch: connections going around Droxy, and who can learn what per destination | Designed, not built |
| C | TUN inside Droxy | After A + B, with its own design first. Not built |
| Later | Clash Verge parity (table below) | Not designed |

A + B and C: [design](superpowers/specs/2026-12-02-traffic-record-design.md), approved by the owner.
A + B: [build plan](superpowers/plans/2026-12-02-traffic-record-and-bypass-watch.md), not started.

**End goal: only Droxy, with Clash Verge uninstalled, as soon as possible** (the owner's priority). For now the owner accepts using Clash Verge's service;
it may later be replaced by a better one of Droxy's own. Droxy does not use that service today. Uninstalling
Clash Verge is expected to remove the service, so while Droxy relies on it, Clash Verge stays installed.

**The owner needs TUN, so Clash Verge stays as a compromise until Droxy has its own.** This affects the order
above: while Clash Verge's TUN is in use, Droxy's core is not running, so A would record nothing from that
traffic, and B stops judging under a proxy TUN.

**Decided 2 December 2026: TUN first.** The order is now: (1) design C, (2) build and test it, including DNS,
IPv6, UDP and crashes, (3) make Droxy independent, (4) uninstall Clash Verge once Droxy works without it (it
stays if its service is still used), (5) A + B, with their design updated for Droxy's TUN. The table above
lists the stages by letter, not by order.

**Before Clash Verge can be uninstalled:**
- Droxy needs its own copy of the mihomo core: `core_path` points inside Clash Verge's install folder. Where
  the copy comes from, how it is verified and updated, and which folder protects it need a decision.
- A saved Droxy setup (`routing.json`) must be in use, so `profile_path` into Clash Verge's data is not needed.
- If stage C used Clash Verge's service, Droxy needs its own protected replacement.
- Remove or change what expects Clash Verge: `clash_gui_path`, the "Open Clash Verge" action, and the
  Diagnostics checks for its service and processes.
- Then confirm Droxy works with Clash Verge closed and its paths unused, before uninstalling.

Main parity gaps, from a targeted look at the code, not a full feature comparison:

| Area | Droxy now | Missing |
|---|---|---|
| Servers | SOCKS5 and HTTP without passwords; WireGuard import | Shadowsocks, VMess, VLESS, Trojan, Hysteria2, TUIC and others; passwords |
| Groups | One group you switch by hand | Your own groups, fastest-server, failover, load balancing |
| Rules | The editor offers program, domain ending and IP range | Other rule types, rule lists |
| Profiles | One saved setup, or one copied Clash profile | Subscriptions, switching, a config editor |
| Network | System proxy | TUN, DNS settings, traffic sniffing, port, LAN and IPv6 settings |

## 1. What it is

Droxy is a Windows window that runs and watches a proxy core (`verge-mihomo.exe`, which ships with Clash Verge)
so the Clash Verge window is not needed. It also shows what is happening, edits routes, and controls the VPN
already installed on the PC.

```
 programs ──> 127.0.0.1:7897 (Droxy's core) ──┬── DIRECT ───────────────────────────> internet
                                              ├── PI-DIRECT  127.0.0.1:1080 ─┐
                                              │                              ├─ ssh ─> Pi ──> internet
                                              ├── PI-WARP    127.0.0.1:1082 ─┘          (WARP on the Pi)
                                              └── WireGuard server or multihop chain
```

- The SSH tunnel is **not** part of Droxy. Separate scripts (`Pi-WARP-Integrated`) run `ssh.exe`, which opens
  1080 (SOCKS) and 1082 (forwarded to port 1081 on the Pi). Droxy's header button only asks Windows to run the
  task named by `tunnel_task` (`schtasks /Run /TN ...`, after a confirmation). It shows "Tunnel: on" when
  `ssh.exe` listens on both ports. Droxy never stops the tunnel. Starting it from the button is not yet verified
  on the real PC.
- The VPN is a separate layer on this PC. Droxy controls it through its command-line tool. Traffic that goes
  through the Pi leaves from the Pi and is not covered by this PC's VPN.

## 2. How it was built

It grew in steps, each driven by trying it on the real PC:

1. A local status checker, first as a web page, then rebuilt as a native tkinter window.
2. Running the core directly: copy and rewrite a profile, test it, start it as a normal user.
3. A setup editor with its own file (`routing.json`), so no Clash profile is needed.
4. A live dashboard using the core's controller API.
5. A 3D wireframe map in the style of the owner's Nyx visualizers.
6. Tray mode, automatic core start, smoother and cheaper animation.
7. Per-site routes, a plain-web block, delay measurement and the exposure grid.
8. VPN tab, connection modes, route flow map, WireGuard import.
9. A header button for the SSH tunnel.

Choices that shape everything:

- **Standard library only.** Nothing to install beyond Python. The price: drawing uses the tkinter canvas on
  the CPU, and protocols (SOCKS5, the tray, key encryption) are written with `socket` and `ctypes`.
- **Pure logic apart from screens.** Config building, rule lanes, exposure, mode planning, parsers and
  projection are plain functions, so they can be tested without a window.
- **Evidence before claims.** "Working end to end" appears only after website tests pass. "Hidden" needs proof.

## 3. Running parts

| Part | Runs as | Notes |
|---|---|---|
| Window | `pythonw Droxy.pyzw` | One process, tkinter on the main thread |
| Core | `verge-mihomo.exe -d data/core -f data/core/config.yaml` | Child process, normal user |
| Tray | Thread inside the window process | Own hidden Win32 window and message loop |
| Jobs | Short daemon threads | Anything slow |
| Log reader | One thread per core run | Redacts, keeps 500 lines, appends to `core.log` |

### Threads and the job queue

Only the main thread touches widgets. `App._run(key, work, done)` starts `work` on a thread, ignores a second
job with the same key while one is busy, and puts the result on a queue. `App._poll` reads the queue every
50 ms (250 ms in the tray) and calls `done` on the main thread. The tray thread talks to the window the same
way: it only puts `"show"` or `"exit"` on a queue.

One exception: the core is started on the main thread (`CoreManager.start`), including its config test, so the
window can pause briefly while starting.

### Timers

| Timer | Every | Does | In the tray |
|---|---|---|---|
| `_poll` | 50 ms | Job results and tray clicks | 250 ms |
| `_live_tick` | 1 s | Asks the core for connections, mode, proxies; refreshes the screen | Off |
| `_tick` | 30 s | Local checks (runs Windows commands) | Off |
| `_supervise_tick` | 5 s | Restarts a crashed core, wipes key files | On |
| Map frames | adaptive | Animation | No map exists |

## 4. Start and stop

**Start** (`main` → `App.enable_tray` → `App.run_startup`):
1. `startup.clean_up` closes an older Droxy window, then a core started with **this folder's** config file.
   Other programs, including Clash Verge's core, never match.
2. If no core is running, start it.

**Core start** (`CoreManager.start`):
1. Refuse if Droxy runs as administrator.
2. Build the config. `data/routing.json` wins; otherwise the Clash profile in `config.json` is copied and
   rewritten.
3. Check that port 7897 is free. If not, name the owner and stop.
4. Add a controller on a random 127.0.0.1 port with a new random password.
5. Run the core's own test (`-t`). A failure stops here.
6. Launch, then add the process to a Windows job object so it ends if Droxy ends.

**Supervision:** after an unexpected exit it retries up to 5 times, waiting 1, 2, 4, 8 and 16 seconds. The count
resets after 60 seconds of healthy running.

**X** hides to the tray and enters *lite mode*: all screen widgets are destroyed. **Exit** on the tray stops the
core, turns the Windows proxy off if it points at Droxy, and quits. If the tray icon cannot be created, X asks
to exit instead of hiding a window that could never be reopened.

## 5. Routing

### `data/routing.json`

```json
{
  "servers": [{"name": "PI-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1082}],
  "chains": [{"name": "Double", "hops": ["A", "B"]}],
  "active": "PI-WARP",
  "direct_rules": ["PROCESS-NAME,steam.exe", "IP-CIDR,192.168.1.0/24"],
  "route_rules": [{"match": "DOMAIN-SUFFIX,example.com", "via": "PI-DIRECT"}],
  "block_plain_http": false
}
```

Every save is validated first and written in one replace step. Names, addresses, ports and rule text are
checked so a value cannot add extra fields to a rule. A server or chain in use cannot be removed; renaming
follows into chains, rules and the active route.

### Rule order in the core

1. This PC's own addresses (`127.0.0.0/8`) direct.
2. Direct rules.
3. Optional `DST-PORT,80,REJECT` (plain-web block).
4. Route rules, in your order.
5. Everything else goes to the selector group `ROUTE`, which can be switched live.

The block applies in Rule mode only. In Global mode, Droxy first points the core's `GLOBAL` group at your route,
because that group otherwise starts on `DIRECT`.

### Chains

The core's `dialer-proxy` setting links hops: each hop is dialled through the one before it. A later hop's
address is resolved from the previous hop, so `127.0.0.1` there means the previous server. WireGuard needs UDP,
which SSH tunnels and HTTP proxies do not carry. Both cases show a warning.

### Saved and running can differ

Rule changes are saved at once but need **Apply** (a core restart). The Route map says so when the running core
is behind. Picking the route in use switches live.

## 6. Live data

`api.Controller` calls the core on loopback with the password:

| Call | Used for |
|---|---|
| `GET /connections` | Speeds, totals, the table, per-lane traffic |
| `GET /configs`, `PATCH /configs` | Read and set Rule / Global / Direct |
| `GET /proxies`, `PUT /proxies/{group}` | Routes and live switching |
| `GET /proxies/{name}/delay` | Ping |
| `DELETE /connections/{id}` | Close one connection |

- **Ping** = opening a new connection plus the first reply. It is not one round trip.
- **Measure delay** (`api.timing`) sends several HTTPS requests on one connection through Droxy and splits the
  time into *opening* and *one round trip*. It reports nothing if the connection was reopened.
- **Website tests** go through port 7897. Any answer from the site, even HTTP 403, counts as reached.
- **IP information** asks Cloudflare through Droxy. It is hidden until you press Reveal.

Droxy sends nothing to the internet on its own. Tests, pings and checks run when you press them. **Auto ping**
is off until you switch it on.

**What this data does not cover yet:** the core lists only open connections. Droxy asks while its window is
open, on any tab, but not when minimised or in the tray, and keeps no record by destination after a connection
closes.
Traffic that skips the core is not measured. The traffic record design addresses this.

## 7. Screens

- **Header:** verdict, tunnel button, Stop / Start core, Run full check.
- **Overview:** current proxy, 3D map with connection controls, graphs (traffic, delay over time, website
  times), IP information, who can see what. Two columns from 1220 px.
- **Route:** flow map, then route in use, route rules, encryption guard, servers, chains, direct rules.
- **VPN, Connections, Logs, Settings, Diagnostics.**

Screens are rebuilt only when what they show changes (`App._view_state`). Overview and Connections are built
once and updated in place, so buttons never vanish under the pointer.

### 3D map

`scene.py` projects 3D points onto the canvas itself; there is no 3D library.

- Items are created once and then moved. A full rebuild happens only when the shapes or lanes change.
- Drawing commands for a frame are sent to Tk in one batch.
- Motion follows the real clock.
- Frame targets: about 60 per second in front with traffic, 30 idle, 15 behind another window, slower if
  drawing is slow. It stops when hidden, minimised or scrolled out of view.
- Dragging turns the scene. Mouse reports are combined into at most one redraw per frame, the glow is hidden
  while dragging, and the once-a-second refresh waits.
- Nothing is decoration pretending to be data: dots appear only when bytes move; a link is green only after a
  real test.

## 8. VPN and connection modes

`vpn.command()` is the only way to build a VPN command. It accepts a fixed set of actions with checked values.
Account, key-rotation and reset commands do not exist in it. Each change is confirmed, run, and read back.

| Mode | Core | Windows proxy | VPN |
|---|---|---|---|
| Proxy only | on | on | off |
| VPN only | unchanged | off | on |
| VPN + Proxy | on | on | on |
| Off | unchanged | off | off |

New protection comes up before old protection goes down, and the first failed step stops the rest. **VPN + Proxy
is split, not stacked.**

## 9. WireGuard

- One `[Interface]` and one `[Peer]` per file. `PostUp` and similar lines are reported and never run.
- Keys are encrypted with Windows DPAPI (your user account, no extra secret) before saving. This protects a
  copy of the file on its own. It does **not** protect against programs running as you, an administrator who
  can run code as you or capture your sign-in, or someone who has both your Windows key files and password.
- The core needs the plain key, so it is written to `data/core/config.yaml` at start, and wiped once the core is
  listening (checked every 5 s), or when a start fails or the core stops. If Droxy is force-killed in that short
  window, the key stays in the file until the next start rewrites it.
- The original `.conf` is not changed or deleted.

## 10. Security

| Area | What is done |
|---|---|
| Listening | Core and controller on 127.0.0.1 only |
| Controller | New random port and password every start |
| Privilege | Never elevated; refuses to start the core as administrator |
| Commands | Fixed argument lists, no shell |
| Logs | Passwords, tokens, keys and URL queries redacted |
| Processes | Stops only its own core and older copies of itself |
| Router | No router password stored |

**Changes without a confirmation:** starting the core when Droxy opens; replacing an older Droxy and its core;
stopping the core and turning off Droxy's own Windows proxy on tray Exit or Windows sign-out; switching the
route or the Rule / Global / Direct mode when you click it; closing a selected connection; and switches on the
Route tab such as the plain-web block button, which are saved at once but reach the core only after Apply.

**Private files:** `data/core.log` lists programs and sites that used Droxy and grows without limit.
`data/routing.json` lists your servers.

**What Droxy cannot do:** add end-to-end encryption, hide your browser fingerprint or signed-in accounts, or
prove the whole path is secure. "Encrypted?" in Connections is a guess from the port number. The kill switch
under Diagnostics only records a setting and blocks nothing; the VPN's own lockdown mode is the real one.

## 11. TUN (not built in Droxy)

TUN sends programs' traffic through a virtual network adapter and needs administrator rights. It is stage C.

**Meanwhile, in Clash Verge** (the owner sets this up; Droxy changes nothing there):
- Droxy's core cannot run at the same time: both use port 7897. Droxy's tunnel button still works.
- Use **Rule** mode with `ROUTE` set to `PI-WARP`. **Global** skips the rules.
- Direct rules (games, `ssh.exe`, home network) must be above `MATCH`.
- The Pi routes have `udp: false`. From knowledge of the core, not tested here: UDP that no rule's route can
  carry goes direct. A `NETWORK,UDP,REJECT` rule above `MATCH` blocks it, and also stops UDP-only apps that
  have no direct rule.
- Keep **Allow LAN** off. With it on, port 7897 was seen listening on `0.0.0.0`.
- DNS and IPv6 leaks have not been tested.

**Researched 2 December 2026** (public pages only; the installed service was not inspected, because the app's
permission check blocked that):
- Two published flaws: [CVE-2026-26422](https://nvd.nist.gov/vuln/detail/CVE-2026-26422)
  (`clash-verge-service-ipc` before 2.3.0, endpoint reachable by any local user) and
  [CVE-2025-50505](https://nvd.nist.gov/vuln/detail/CVE-2025-50505) (Clash Verge Rev up to 2.2.3, fixed in
  2.3.0). The versions installed on this PC are not confirmed.
- The [current service source](https://github.com/clash-verge-rev/clash-verge-service-ipc) uses the pipe
  `\\.\pipe\clash-verge-service` and has protocol version numbers. No compatibility promise was found. Its
  server and Windows security files could not be fetched, so **who may send commands and what is validated are
  unknown**.
- From the [mihomo TUN page](https://wiki.metacubex.one/en/config/inbound/tun/): `dns-hijack` cannot capture
  DNS sent to the local network on Windows. This PC's resolvers are on the local network. `strict-route` adds
  Windows firewall rules against DNS leaks. This must be tested.

**Owner's choice: Droxy's own service.** [TUN design, revision 2](superpowers/specs/2026-12-02-tun-service-design.md)
is **approved** and not built. Turning TUN off (and Direct) will need an administrator prompt. Next:
[first tests plan](superpowers/plans/2026-12-02-tun-first-tests.md), under way. The owner also requires **no
loss of functionality**, V2Ray and Shadowsocks support (whether the Pi runs them is not checked), obfs4
(replacing obfsproxy) and meek, WSVPN, and per-leg encryption status checks on screen. A security review of the first draft found,
among other things, that `strict-route` is not a kill switch (from a reading of upstream source, not tested
here), so blocking is part of the first release.

**First tests:** see `experiments/tun/RESULTS.md`. **Test 3 passed:** the core's own SSH link to the Pi works on
both routes, was not slower than today's tunnel, refused a wrong host key and reconnected within 1 s. After failed
SSH handshakes the Pi turned away new connections for a while, so Droxy must back off, not retry tightly. Seen on this PC's core (v1.19.33): its control **pipe**, if a
config turns one on, takes no password and by default lets local users in. Restricting it to the system account
is not yet proven. Clash Verge's current public source limits its core pipe to the owner, system and
administrators (installed version not matched); its service's own pipe also admits other signed-in accounts,
with further checks not read. Details in the results file. Droxy now removes every
`external-...` and extra listener key from a copied Clash profile (214 tests pass; apply the new build).

**Live display requirement:** realtime and accurate without lag or weight; targets are in the TUN design. Not
built.

Points a Droxy design must solve:

- Python here is installed in a user-writable folder, so running Droxy itself elevated would let any program
  running as the user change what runs as administrator.
- An elevated core reading a user-writable config, or accepting commands with a user-readable password, has a
  similar problem.
- A non-elevated Droxy cannot simply stop an elevated core.
- No design can honestly be called 100% secure.

## 12. Build, test, release

```
src/ --python build.py--> dist/Droxy.pyzw --tools/apply-update.ps1--> Droxy.pyzw
```

- `build.py` uses `zipapp`, adds the icons and writes the build time shown in the header.
- The apply script refuses to run while Droxy is open, keeps the previous app as `_old/Droxy.last.pyzw`,
  and refreshes the shortcut.
- To go back, exit Droxy and copy `_old/Droxy.last.pyzw` over `Droxy.pyzw`.
- Running from source (`cd src; python -m proxy_gui`) looks for `config.json` and `data/` inside `src/`.
- Git: the private repository `noprivacynofreedom/droxy`. The owner's rule: commit only once Droxy is confirmed
  working end to end. `.gitignore` keeps out `data/`, `config.json`, key and `.conf` files, old copies and builds.

## 13. What has been checked, and what has not

**End to end, 2 December 2026, build 02 Dec 03:52** (owner's screenshot): "Working end to end", 8 of 8 websites
reached through Droxy on PI-WARP, core running on port 7897, tunnel button showing "Tunnel: on". The system proxy
was off, so this does not cover a browser using Droxy. Not covered: the **Start tunnel** press (the tunnel was
already up), VPN, and the other routes' website tests. The app also showed "2 local problem(s) to look at", not yet
looked into.

**Seen working on this PC (older builds):** core start, the route through the Pi, all website tests, tray open,
close and exit, map dragging.

**Checked with the real core in throwaway runs:** the live controller, wrong-password refusal, local-only
listening, traffic counting, route switching, the plain-web block and per-site rules, and the config test for a
WireGuard server (not a connection).

**Read for real:** VPN status and settings.

**Unit tests:** 213 passed on 2 December 2026.

**Only unit tests (or less):** starting the tunnel from the header button, VPN changes, connection-mode switching, WireGuard connections, chains with real
traffic, the newest layout's appearance and how smooth it looks on screen.

## 14. Known limits

- Servers with passwords (other than WireGuard) are not supported; SOCKS5 and HTTP are unauthenticated.
- The Clash profile route (used only without `routing.json`) edits YAML line by line.
- Starting the core can pause the window for a moment.
- `home.py` and `app.py` are large and are the first candidates for splitting.
- The Diagnostics tabs overlap with newer screens.
- History records nothing while in the tray.
- The tunnel button can start the tunnel but not stop it.
- If the VPN and the internet fail together with the proxy on, the cause is not yet proven. Run
  `tools/diagnose_vpn.py` while it is broken.
