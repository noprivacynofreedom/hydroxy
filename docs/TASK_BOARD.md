# Task board

Updated 2 December 2026.

## Done
- [x] TUN design, experiments, and tests (test 1 FAIL, test 4 PASS, trial PASS)
- [x] Own TUN service in Rust: install, apply, stop, unblock, uninstall
- [x] Installed on the owner's PC and confirmed working
- [x] TUN map, TUN button, problem dialogs, "blocked by TUN" label
- [x] Exit address shown as IPv4
- [x] Live connection numbers (built, reviewed, fixes applied, tested)
- [x] Review findings fixed (crash on bad reply, pipe squatting, stuck reads)
- [x] User guide, development log, task board
- [x] Repo scan for personal identifiers (clean)
- [x] Hop chain manager in the Route tab, with presets (3 December; commit c42c0c7 and the presets commit after it)

## Next (in order)
- [ ] **Owner:** import `doxy-pc.conf` (done), press Apply, pick the WireGuard server with Use, confirm the Pi line
      lights up; then delete `doxy-pc.conf` on the Pi and the PC
- [ ] **After WireGuard is confirmed:** TUN rule keeping the Pi address DIRECT; Strict Mode pre-flight node checks;
      real WireGuard handshake test; presets that also set the routing.json route
- [x] Overview map drawn from the hop list: Pi, Oracle relay, VPN entry and exit stops (3 December)
- [ ] **Owner:** Oracle login (password refused; use an SSH key)
- [ ] **Owner:** reinstall the new service (`manage.ps1 -Action uninstall`, then `manage.ps1`, check code `F5B4E269...`),
      then check the map shows live numbers
- [ ] **Owner:** find which program owns UDP port 53 on all interfaces (Task Manager, Details, PID 4108 at audit
      time) and report back
- [ ] **Pi audit:** owner runs Step 1 audit commands and sends the output
- [ ] **Pi findings to fix (from audit step 1):** VNC on all interfaces; database on all interfaces; public relay agent
      (list its exposed services); two unexplained listeners; SSH X11 off and 3 attempts; pending updates; firewall
      layered with CrowdSec; household DNS upstream to encrypted (DoT) so the router and ISP cannot read it
- [ ] **Pi hardening:** SSH key-only, fail2ban, unattended upgrades, LAN-only firewall (with rollback timer)
- [ ] **WireGuard PC to Pi:** server key on the Pi; PC key made by the service; new `wg-droxy` interface; LAN-only
      port 51820; UDP then works; Shadowsocks as a second route
- [ ] **Pi egress encrypted end to end:** prove with a capture that the Pi's router-side traffic is unreadable
- [ ] Core's own SSH link or WireGuard link (no local port for other programs)
- [ ] Live route switching between approved routes
- [ ] IPv6 (this PC has none; blocked consistently)
- [ ] Router DNS leak test; long run; sleep and restart tests
- [ ] Independence from Clash Verge (own copy of the core), then uninstall Clash Verge after a checklist
- [x] **Per-point diagnostics, steps 1 to 3 and the leak test of step 4:** addresses on the map, tests from this PC
      and from the Pi, protocol counts, UDP/WebRTC leak test, failed tests turn the map red
- [ ] Capture viewer (needs a packet-capture driver and administrator rights; design first)
- [ ] **Pi, most urgent:** database reachable from any address; remote desktop without a password; no host
      firewall policy; relay agent secret on its command line; list the relay's public tunnels
- [x] **Program exceptions for TUN (built 2 December 2026; map shows N SKIP TUNNEL; amber line and recent-connections list still open) (requested 2 December 2026, plan agreed in chat):**
      (1) pick programs with a file picker, plus a list of recent ones from open connections, full paths only;
      (2) saved as requests in Hydroxy's data folder; (3) "Apply to TUN" writes a proposal and opens the service's own
      apply step (Windows prompt, shows the difference, typed confirmation), which turns them into approved direct
      programs; (4) the map draws a separate amber line from All programs to Internet, "N PROGRAMS SKIP THE TUNNEL",
      with the names and what the provider can see; (5) the old name-based direct rules become these entries.
      Open point: programs that follow the Windows proxy (Steam does) reach Hydroxy's own core, whose direct route is
      blocked under TUN. Test first: with TUN on, turn the system proxy off and see whether Steam connects through
      the tunnel. If it does, TUN on should offer to turn the system proxy off.
- [ ] **Finish the rename:** the TUN service's folders, data folder and service name still say Droxy. Plan: build the
      renamed service, keep a copy of the current one to uninstall the old install, then install the new one.
- [ ] Traffic record and bypass watch (designs approved)
- [ ] Free hosted exit server (e.g. a free cloud VM running WireGuard) and a paid VPN route later
- [ ] Wireshark capture viewer (design stage)
- [ ] Encryption status panel
- [ ] Screenshots in the user guide (owner adds)

- [x] Router exposure check (UPnP, read-only), kill switch wording on the map, timed UDP/WebRTC leak test every 5 minutes (built 2 December 2026).
- [ ] Pi host firewall: `tools/pi/pi-firewall.sh` is on the Pi, waiting for the owner to run `apply` with sudo, test, then `keep`.
- [ ] Encrypted DNS in front of the Pi-hole (unbound refused local queries; needs a sudo session to debug).
- [ ] Database certificate pinning: public certificate saved as data/pi-db.crt (not committed) for the CS2 plugin; enforce REQUIRE SSL after the plugin is confirmed.

- [x] One map (PC > Hydroxy > Pi > WARP > VPN > Internet), switches with STARTING/STOPPING states, red no-reply envelopes, UAC prompt in front (built 2 December 2026).
- [ ] Reorganise the Overview by function (connect, route, map, diagnose, exceptions) and set the route by clicking the map.
- [ ] Remaining yes/no controls on other tabs (Settings, Route, VPN) to switches; one get/read/update/display state path for every control.
