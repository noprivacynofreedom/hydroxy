# Design: Droxy's own TUN service (revision 2)

2 December 2026. Status: **approved by the owner on 2 December 2026** (own service; turning TUN off needs a
prompt). Revised after a security review and the owner's new requirements; revision 2 has not been reviewed
again. Stage 2 first slice built, **not installed or run** ([build plan](../plans/2026-12-02-tun-service-build.md)); native Rust, because test 1 failed. [First tests plan](../plans/2026-12-02-tun-first-tests.md). Items marked **(test first)** are unproven; if a test fails, the design comes back to the owner.

## What the owner requires

- Their own service with no world-reachable endpoint.
- **No loss of functionality** compared with what they have today, in Droxy or through Clash Verge.
- V2Ray and Shadowsocks supported (they think the Pi may run them; not yet checked).
- Privacy and confidence in the connection.

Not in scope: anything meant to hide activity from investigators or get past legal process.

## Approaches

| | Trade-off |
|---|---|
| 1. Use Clash Verge's service | Least new code; keeps Clash Verge; private protocol; access checks not verified |
| 2. Own service (**chosen**) | Independent; new security-sensitive code |
| 3. Admin task with a fixed core forwarding to Droxy's normal core | A program holding the local port gets all traffic; program names lost |

## Parts

`droxy-tun` service (LocalSystem), its own copy of the mihomo core, and an approval tool, all in
`C:\Program Files\Droxy\`, writable only by administrators and the system. The Droxy window stays an ordinary
program. No Python runs with higher rights.

## No endpoint that user programs can connect to

| Direction | How |
|---|---|
| On, off, state | Windows service manager (standard service calls) |
| Switch route or mode, close all connections | One fixed control number each (128-255). Carries no data. The service checks every number; unknown ones do nothing |
| Close one connection | Droxy writes only the connection's ID into a request file and sends one control number. The service accepts only an exact ID of an open connection |
| Live connections, speeds, status | The service writes a read-only snapshot file once a second: readable by the owner, writable only by the system |

The service needs the core's controller for live switching and live data. It is a Windows named pipe that
**only the system account** can open, never a TCP port **(test first: the core must support restricting it;
if it cannot, stop and return to the owner)**. So routes switch **live**: no restart, adapter stays, open
connections behave as they do today.

The snapshot carries a time stamp, state, mode, route and connections. Older than 3 seconds means **state
unknown**. "On" is shown only while the snapshot is fresh, blocking is active and a route test passed recently;
the route is tested again every minute and on network change.

Service permissions: the owner may start, query and send controls, but **not stop** (decided below). The owner
never gets change, delete or permission rights, does not own the
service object, and other group entries are checked. Network sign-ins get nothing. "The owner" means **every
program in the owner's session**: any of them can send the allowed controls. All of those choose only between
approved routes and modes. **Direct mode** and any direct route are never allowed by control number; they need
the administrator prompt.

## Live traffic and animations (added by the owner)

"Realtime accuracy without being heavy or unoptimized, laggy, delayed or slow." This replaces the
once-a-second snapshot above while the window is visible. Proposed targets, to be measured on this PC:

- Window visible: connection data and the snapshot refresh **4 times a second**; a number on screen is at most
  500 ms behind the core. Droxy tells the service with a "fast" or "slow" control number, and fast ends by
  itself if not renewed. Hidden or in the tray: once a second, with no drawing.
- Speeds are computed from real byte counts and the real time between samples. Animation may move smoothly
  between samples but never invents traffic: no new bytes means no moving dots. Old data is marked as old.
- Animation aims for 60 frames a second with traffic, drops its rate before it makes the PC lag, and stops
  when not visible.
- Reading and parsing never run on the window's thread. Screens change only what changed.
- Budgets with 200 open connections, to be set from measurements and then not loosened silently: one frame
  under 8 ms; data update under 8 ms on the window's thread; service under 1% of one CPU core in fast mode;
  tray under 0.5%.
- Droxy today asks the core once a second; this change is not built.

## Blocking is in the first release

`strict-route` is not a kill switch: reviewed source suggests it blocks DNS port 53 and sometimes IPv6, not
other IPv4, so a program bound to the real network adapter could go direct while the screen says On.

So the service adds its own Windows Filtering Platform rules: outbound traffic is blocked unless it is the
core, uses the TUN adapter, or is an approved exception (home network ranges, DHCP, approved direct programs by
path). Rules stay if the core or service dies, and are removed only by turning TUN off. A restart of Windows
**clears** them (not boot-persistent in this release), so a restart is always a way back; the screen says
traffic is unprotected until TUN is on again, and an optional setting starts TUN with Windows. A separate
removal script, run as administrator, clears them with Droxy broken. **(test first, as a throwaway
experiment with the removal script written before the first block.)** Sleep, network changes and connections
already open when blocking starts are tested.

## Reaching the Pi without local ports

Today, if the SSH tunnel is down, any program could take over port 1080 or 1082 and receive routed traffic.
And a rule letting `ssh.exe` go direct would let any program use `ssh.exe` to get out.

Proposal: the protected core connects to the Pi itself with its SSH proxy type, with the Pi's host key pinned
and a **new key used only for this**, stored in the protected folder. `PI-DIRECT` is that link; `PI-WARP` is
the Pi's local port 1081 reached through it. No local port, no `ssh.exe` exception. Adding the key to the Pi
is a Pi change that the owner confirms and does. **(test first: speed, reconnect, host-key checking, both
routes.)** The existing tunnel is left alone.

**Rule from the core's source:** with no pinned host key the core accepts **any** server. The approval tool and
service must refuse an SSH server without one.

**Test 3 passed (2 December 2026,** `experiments/tun/RESULTS.md`**).** New rule from it: after a rejected SSH
handshake or sign-in, the service must not retry in a tight loop; it backs off and shows why. In the test, the
Pi then closed new SSH connections from this PC for a while, even with the right key.

If that test fails: keep the tunnel ports, have the service block the route unless `ssh.exe` owns them, allow
`ssh.exe` only by path **and** the Pi's address **and** port 22, and tell the owner the remaining risk.

## Servers, V2Ray, Shadowsocks, UDP

Allowed server types: SOCKS5, HTTP, SSH, Shadowsocks, VMess, VLESS, Trojan, WireGuard, plus chains and
groups, and obfs4 and meek through the separate client programs described below. Which ones the owner needs comes from checking the Pi and their profiles. Each type has a fixed list of
accepted fields. Passwords and keys are encrypted while in Droxy's folder, sent only through the approval tool,
and stored readable only by the system and administrators. They never appear in the snapshot or logs.

UDP follows the route's ability: a route that carries UDP carries it. Only when the chosen route cannot, UDP is
rejected, never sent direct. Approved direct programs keep UDP.

**Note (2 December 2026):** TUN adds no modes of its own; it uses Rule, **All via route** (Global) and Direct.
The core's built-in Global mode skips rules, so All via route must still enforce this UDP rule, for example with
a rule list holding only the safety rules. How the core handles UDP in Global mode is not tested.

## meek and obfsproxy (added by the owner)

These are "pluggable transports": they change how the link to a **remote** server looks, so networks that
block proxies are less able to recognise it. They are for getting through blocking. They do not by themselves
make anyone anonymous, and nothing here is for hiding from investigators.

- **From knowledge, to be confirmed:** the mihomo core does not run obfs4 or meek itself. Its Shadowsocks
  "obfs" plugin is a different thing. `obfsproxy` is the old tool; obfs4 (today shipped as `obfs4proxy` or
  `lyrebird`) replaced it. meek needs a front service that still allows it, and large providers have
  restricted that technique.
- Each needs a matching **server** at the other end, and a **client program** on this PC.
- The client program opens a local SOCKS port. That conflicts with "no endpoint for user programs": any local
  program could use it, and could take its port if it is down. The design: the service starts the client
  from the protected folder under a low-rights account (not as system), on a random port, checks that the
  port's owner is that process, and blocks the route otherwise. **The open local port itself remains, and the
  screen says so. (test first, and the owner accepts this exception before it is built.)**
- The client programs are new third-party software. Getting them is a download the owner approves, from the
  official source with its checksum recorded.
- On the home link from the PC to the Pi they add nothing: that link is already inside SSH and never crosses
  a network that blocks it. They are useful to a server beyond a network that does.

## WSVPN: VPN over WebSocket (added by the owner)

[Doridian/wsvpn](https://github.com/Doridian/wsvpn): a VPN server and client over WebSocket or WebTransport,
BSD-3-Clause. From its pages, read on 2 December 2026 (not installed or tested):
- The Windows client makes **its own network adapter** (TUN or TAP; TAP needs the OpenVPN TAP driver) and runs
  as administrator. **No SOCKS or local proxy mode was found**, so the mihomo core cannot use it as a server
  type as it stands.
- The **server can send routes** to the client (`add_route`). The client can run local up and down scripts.
- Sign-in by password file, client certificate, or both. TLS has an `insecure` setting. Encryption without TLS
  was not stated. A WebTransport mode is described as less stable. Upstream marks v5.43.0 as a potential
  security release; latest seen is v6.0.0.
- No client listening port or control endpoint was found in its example settings (not proven).

**How Droxy offers it:** as a separate VPN connection type next to the existing VPN, not as a server inside the
TUN core. Requirements: client and any driver are downloads the owner approves, with checksums recorded; kept in
the protected folder; started and stopped by the service with fixed settings approved by the owner; **no
scripts**; TLS required and certificate checking never off; routes the server sends must not widen what is
allowed, shown to the owner (**test first:** whether they can be refused or controlled); the block rules allow
only its program to its server's address and port, and its adapter. Whether it runs **alone or underneath
Droxy's TUN** (and in which order) is decided by a test; it is not claimed to stack until shown. It needs a
WSVPN server (on the Pi or elsewhere), which is a change the owner confirms. It gets its own design after
stage 3.

If the aim is only to carry a proxy **over WebSocket**, the core's VMess, VLESS or Trojan with WebSocket does
that with no second adapter (from knowledge, to be confirmed).

## Encryption status checks (added by the owner)

A SOCKS5 proxy **does not encrypt by itself**. The screen shows each leg of the route in use separately:

| Leg | "Encrypted: confirmed" needs | Otherwise |
|---|---|---|
| Program to local port | never claimed: not encrypted, but stays on this PC | "stays on this PC" |
| This PC to Pi | `ssh.exe` owns the route's port and is connected to the Pi's SSH port (with the core's own SSH link: the core reports it and the pinned host key matched) | "not proven" or "down" |
| Pi to Cloudflare | `warp=on` through that route in the last 10 minutes | "off" or "not checked" |
| To another server | the server type and its settings require encryption (Shadowsocks cipher not `none`; TLS or Reality on with certificate checking for VMess, VLESS, Trojan; WireGuard) | "NOT encrypted" or "not proven"; plain SOCKS5 and HTTP to a remote address are "NOT encrypted" |
| Exit to website | never from the route: only the site's own HTTPS | "only if the site uses HTTPS" |

Each row shows how and when it was checked, turns to "not proven" when the check is old, uses a word and a
symbol as well as colour, and has **Check now**. The first three rows can be built in Droxy before TUN.

## DNS and IPv6

The core's DNS capture does not catch requests to local-network resolvers on Windows, and this PC uses the Pi
and router. Design: DNS enabled in the core with **no listening port**; capture on the TUN; made-up addresses
(fake-ip) so names travel to the route; any real lookups go encrypted **through the route**; one stated
bootstrap exception for names of servers themselves. The block rules stop DNS on ports 53 and 853 outside the
TUN, including from other programs, and local name broadcasts (LLMNR, mDNS) are listed as allowed or blocked
on screen. The owner chooses whether home-network names must resolve. IPv6 is carried if the route can, and
blocked otherwise. Leak tests cover the core's **own** lookups too, UDP and TCP, IPv4 and IPv6.

## Settings and approval

Droxy writes a proposal; **Apply to TUN** raises a Windows prompt; the installed tool reads a fixed path once
(refusing links and oversized files), checks it against the allowed fields, shows **the full difference** from
what is installed (secrets hidden, unusual characters made visible), and writes atomically. It refuses rule
delimiters, over-broad direct ranges (including `/0` split into halves) and warns about direct programs in
folders normal programs can write to. A program-path rule trusts that program, including code injected into
it. Everyday switching between already approved routes and modes needs no approval.

## Hardening

- Core: TUN stack `gvisor` (other stacks open a listener) and **no listening port**, tested. No mixed port, TCP
  controller, web UI, providers downloaded by the core, geo-database updates, time sync or saved state.
  Rule lists and geo rules are downloaded by Droxy, then approved like settings.
- Core started with the protected folder as data, config and working directory, a clean environment, inside a
  job object that dies with the service. Service path quoted; links refused; permissions and core hash checked
  at every start. Adapter driver confirmed to load from inside the core.
- **(test first)** An elevated .NET program may load code named in user environment settings. If that is true
  on this PC, the approval tool and service must be native code instead (needs a compiler to be chosen).
- Install: reviewed sources are copied into an administrator-only folder first, checked there, then built with
  a clean environment and no profile. Built files from the built-in compiler differ on every build, so only
  sources can be compared. The core's hash is compared with the official release for its version.
- **Limit to state plainly:** if the owner's daily account is an administrator, a Windows prompt is not a
  strong wall against hostile programs running as them. A separate administrator account makes it stronger.

## Nothing is lost: the checklist

Clash Verge is uninstalled only after every row the owner needs passes. Draft, to be agreed with them:

TUN on/off; system proxy; Rule, Global, Direct; live route switching; groups with fastest, failover and load
balancing; delay tests; live connections with close one and close all; speeds and totals; logs; all server
types they use; WebSocket transports and WSVPN; obfs4 and meek; per-leg encryption status; chains; all rule types and rule lists; profiles, import and subscriptions; DNS, IPv6, LAN and
port settings; start with Windows; everything Droxy already has (map, exposure view, website tests, exit
address, VPN control, tray, tunnel button).

**This makes the project much bigger than TUN alone.** It is built in stages; Clash Verge stays until the
checklist passes. The traffic record (A + B) can use the snapshot and gets its design updated after this.

## Build order

1. Throwaway experiments: system-only controller pipe; blocking with removal script; SSH from the core; DNS;
   the .NET elevation question.
2. Service, approval tool, blocking, live data and switching, with today's routes.
3. Independent security review, then the owner installs.
4. Remaining checklist rows, each its own design where needed.
5. Uninstall Clash Verge.

## Done means (stages 2 and 3)

Normal-user attempts to write the folder, change the service, open the core pipe or send unapproved controls
fail; no listening port from service or core; a program bound to the real adapter is blocked; core and service
killed on purpose stay blocked; restart and removal script restore the internet; DNS, IPv6 and UDP leak tests;
state shows unknown or down truthfully; unit tests for settings checking and config building. Claude runs no
install or removal script. No screen or document calls it 100% secure.

## Decided: turning TUN off needs an administrator prompt

Chosen by the owner on 2 December 2026. A normal program cannot quietly turn protection off through the service.

- The owner's service permissions leave out **stop**. Droxy's **TUN off** raises the Windows prompt.
- **Direct mode, and any direct route,** need the same prompt, because they have the same effect. No control
  number the owner can send selects them. Switching between Rule, Global and approved routes needs no prompt.
- This is one accepted difference from today: TUN off and Direct take an extra approval.
- It is not a wall against everything: see the administrator-account limit above, and a restart of Windows
  still clears the blocks.

## Left to the builder

Internal names, file formats, wording.
