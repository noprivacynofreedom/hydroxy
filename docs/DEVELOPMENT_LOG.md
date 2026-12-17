# Development log

Hydroxy, 1 to 2 December 2026. No personal identifiers or addresses of the owner are recorded here.

## Starting point
Hydroxy: a stdlib-only Python tkinter app running the mihomo core, with a live map, route editor, VPN control and
diagnostics. Task given: harden the app (localhost only, per-run random token for actions, validate inputs, never log
secrets, no shell string building, least privilege). Rules: nothing changes Clash, Windows services or the Pi without
confirmation; no hiding from investigators; no plain-text router admin credentials.

## Decisions
- **TUN first**, then independence from Clash Verge, then traffic record and bypass watch.
- **Own TUN service, no world-reachable endpoint.** Chosen design: a native Rust LocalSystem service, because test 1
  showed an elevated .NET process loads user-chosen code (FAIL).
- **Blocking, not hoping.** Windows Filtering Platform rules in one atomic transaction, not persistent: a restart clears
  them. Tested on the owner's PC (test 4).
- **Turning TUN off and Direct need the Windows prompt.** Service rights give the owner only start and read.

## Work done
1. **Experiments** (`experiments/tun`): test 1 FAIL (elevated .NET), test 4 steps 1 to 5 PASS (block rules, no leak,
   unblock), trial PASS (TUN through the Pi tunnel). Restart check skipped.
2. **Settings and config:** fixed-field parsing, strict validation, config builder with no listening port, DNS only via
   the route, UDP refused.
3. **Service** (`tun/`): install, apply, stop, unblock, uninstall; LocalSystem service with limited service rights;
   status file the app reads (fresh within 3 s); core in a job object; rule re-verify every 5 s; backoff.
4. **Hydroxy side:** TUN button, problem-state dialogs, TUN map, exit address as IPv4, "blocked by TUN" label.
5. **Install on owner's PC and verified:** state On, 22 rules counted, route works with no system proxy, fake-IP DNS,
   direct sockets bound to the real adapter blocked, UDP DNS answered by the tunnel.
6. **Live connection numbers:** system-only controller pipe, counts and speeds only, nothing about sites.
7. **Code review of the pipe code and fixes:** bad chunked replies can no longer crash the service; random pipe name
   (128 bits); only our own core process may answer; fake servers cannot act as the system account; stuck reads clear.
8. **Tests:** 480 Python tests pass (9 skipped, by design); 13 Rust tests pass.
9. **Security audit (local, this PC):** see below.

## Audit notes (2 December 2026)
- Python tests: all pass.
- Repo scan: no usernames, emails, keys or public addresses in tracked files. Local-only files (`config.json`,
  `data/`) are git-ignored. Example addresses in tests are documentation ranges.
- Listening ports on the PC: Hydroxy's own ports are loopback only. Standard Windows ports (135, 445, 139 and others)
  are open on the network as normal for Windows. **One unexplained item:** UDP port 53 listens on all interfaces,
  owned by an unidentified process. A permission check blocked looking up which program, so the owner should check
  it in Task Manager (Details, by PID) before relying on "no entry points".
- Not audited yet: the Pi (needs the audit output from the owner), the router DNS leak, long runs, sleep and restart.

## Errors met and how they were fixed
- Windows error 1307 (owner SYSTEM) on install: use owner Administrators.
- Install waited for Enter in a non-interactive shell: pause only on a terminal.
- Locked installer file: new file name.
- Existing tests failed once the real service ran: tests now patch the state reader.
- Several permission-check denials: stopped and reported each time, never worked around.

## Not done
See [TASK_BOARD.md](TASK_BOARD.md).

## Pi audit, step 1 (2 December 2026, read-only)
Good: SSH key-only, root login off, no password auth, fail2ban and CrowdSec active, Wi-Fi down, WireGuard tools present.
Findings, most serious first:
- Remote desktop (VNC) listens on all interfaces. Needs authentication and encryption checked, or bound to localhost.
- Database server (MariaDB) listens on all interfaces. Bind to localhost unless a LAN program needs it.
- A public relay agent (playit) is enabled. It can publish services to the internet: list what it exposes.
- Several web and app ports on all interfaces (Pi-hole 80/443 are intended; two others are not yet explained).
- SSH: X11 forwarding on, six auth attempts allowed. Tighten to off and three.
- Many pending updates, including a browser six major versions behind, CrowdSec, WARP client and CUPS.
- Firewall (ufw) inactive; CrowdSec manages its own rules. A second firewall layer must be tested against it.
- Router DHCP is used, not the Pi's. Pi-hole's resolver (unbound) queries the internet in plain text: household DNS
  is readable at the router and the ISP.
- Shadowsocks server exists on loopback only (TCP and UDP). Not reachable from the LAN as configured.

## Pi audit, step 2 (2 December 2026, read-only)
- The database has a user that may connect from any address, plus one entry for a single outside address. The
  database listens on all interfaces. Together these suggest it is reachable from the internet (router port
  forward or a relay). Highest priority.
- The remote desktop service has no configuration file, so it very likely runs without a password or encryption,
  on all interfaces. Reachable by anything on the home network.
- The Pi's own firewall policy is accept-all. The firewall chains from ufw exist but ufw is off. CrowdSec and
  Tailscale add their own chains.
- The public relay agent passes its secret on its command line, where any local account can read it.
- A leftover persistent tunnel device exists (down, no service uses it).
- Shadowsocks listens on loopback only with a modern cipher. No failed SSH logins in the past week.

## Per-point tests (built 2 December 2026)
Addresses above each map device on request (60 s, never saved); tests from this PC and, over SSH with fixed
read-only commands, from the Pi; TCP/UDP counts under the map; a UDP/WebRTC leak test. A failed test turns the
exit leg of the map red ("LEAK FOUND") and adds a finding.
Checked on the real network: PC to Pi ping and TCP; DNS answered by the tunnel; no UDP answer from public STUN
servers with TUN on; from the Pi: gateway ping, DNS, and the Pi's uplink inside WARP (warp=on).
Checked in unit tests: a UDP answer with a foreign address is flagged; no answer with no internet is "inconclusive",
not "no leak"; a real UDP socket round trip against a local test server; unsafe targets never reach a command.
Not done: a capture viewer (needs a packet-capture driver and administrator rights).

## Hop chain manager (built 3 December 2026)
Built: `profiles.json` model (`hops.py`), the Route-tab card (`hopsui.py`), a per-node test (`hoptest.node_test`),
core integration (`routing.build_core_config(extra, active)`, `core._build_config`) and map integration
(`home._hops` follows detours). Presets: built-in Gaming: Direct and saved ones (names only).
Safety: keys sealed with Windows data protection, never in messages, the map or test output; the file is locked to the
current user with `icacls` and a save is refused if that fails; a hop name that clashes with `routing.json` is refused.
Tests: `test_hops.py` and `test_hops_ui.py`; the full suite passed (703) before presets, and the hop, editor, routing,
core and chain tests passed after them.
Errors met: the Setup screen did not redraw when only `profiles.json` changed (fixed with a change-time stamp);
a backslash in a shell heredoc was halved, writing a null byte into `hoptest.py` (fixed, and file edits now go
through script files).
Not done: see the Next list in the task board. Not run by hand in the live app: a real chain end to end.

## Release check (10 December 2026)
Task: make Hydroxy ready for friends and the public.
Checked: tracked files and full git history for keys, passwords, addresses, user names and personal paths; the build,
installer and release scripts; README, quickstart and licence (MIT).
Found: no secrets in tracked files; `data/` and `config.json` never committed. Older commits hold the owner's relay
and home addresses. The release zip stored the TUN service as `droxy-tun.release.exe`, but `tun/manage.ps1` looks for
`hydroxy-tun.release.exe`, so the TUN install from a download would fail. `release.ps1` and `update-all.ps1` still
used the Droxy names. `Update-Hydroxy.ps1` and the quickstart accepted Python 3.10; the app needs 3.12.
Fixed: the TUN file name in `make_release.py`, `release.ps1` and `update-all.ps1`; the release scan now blocks every public
address saved in `data/*.json`; Python 3.12 everywhere; quickstart rewritten for a download and for a source install.
Not done: history clean-up (owner decides), lab notes in `docs/`, a test install on a clean PC.
