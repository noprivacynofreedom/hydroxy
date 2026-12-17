# Hydroxy architectural roadmap (owner's plan, 2 December 2026)

Target route: see [FINAL_ROUTE.md](FINAL_ROUTE.md). `PC TUN > Pi > OpenWrt > Oracle > Mullvad`.
Onion design (draft, not built): [superpowers/specs/2026-12-04-onion-chain-design.md](superpowers/specs/2026-12-04-onion-chain-design.md).

## Status, 5 December 2026
- Done: chain proof for the Oracle relay step in Hop test (`13028eb`). Mullvad labels on the map show as "typed label, not verified".
- Done: `Update-Hydroxy.ps1` installer with 2 backups, Python and build checks, and a restore switch (`649c8fe`). Quickstart: [QUICKSTART.md](../QUICKSTART.md).
- Not done: the Oracle relay hop is off (`ORC_RELAY`), so its row says "Not tested". Next: switch it on after a test, set `relay_hop`.
- Not done: nested Mullvad WireGuard (unverified), obfuscating Oracle to Mullvad, the onion wrap for Pi to Oracle.

## Release status, 10 December 2026
Goal: a download for friends and the public. Audit done; results:
- Done: no keys, passwords or personal addresses in the tracked files. `data/` and `config.json` were never committed.
- Done: the release script now also blocks any public address saved in `data/*.json`, and puts the TUN service in the
  download under the name `tun/manage.ps1` expects (`hydroxy-tun.release.exe`).
- Done: `tools/release.ps1` and `tools/update-all.ps1` use the Hydroxy names (they still said Droxy).
- Done: one Python minimum everywhere: 3.12.
- **Open, owner decides:** git history holds the owner's relay and home addresses (older commits). Before the repo is
  made public: publish a fresh repo with one clean commit, or rewrite the history.
- **Open:** the lab notes in `docs/` (Pi, Oracle, Mullvad, status and task board) describe the owner's own network.
  Move them out of the public repo, or keep them as examples.
- Open: test a release download on a clean Windows 11 PC and a clean Linux PC.

## 1. Decouple transport from Windows
- Windows keeps only: the Layer 3 TUN (`198.18.0.1`), the firewall, and the leak monitor.
- Retire the TCP-only SSH `-D` tunnel (drops UDP, lets Windows DNS fall back). Replace PC to Pi with a UDP-capable
  transport: Shadowsocks with UDP relay, or local WireGuard, to the Pi at `192.168.1.10`.
- State today: SSH `-D` is still the PC to Pi transport (PI-DIRECT, PI-WARP). **Not started.** Needs Pi-side work (sudo).

## 2. Fix DNS and UDP leaks at the TUN layer
- TUN already uses fake-ip with `dns-hijack any:53` (tcp and udp), and the service's WFP rules already block DNS outside
  the tunnel (`block_dns`). State today: **built, not yet proven on this PC** (the map once showed a DNS test failure,
  which turned out to be a mislabelled "no answer", not a leak).
- To add: a Strict Mode WFP rule that blocks outbound UDP 53 and all non-tunnel traffic on the physical adapter while TUN
  is on, verified by the leak test. Strict Mode switch exists; the extra rule check is **open**.

## 3. Multi-hop pipeline
- Pi terminates the inner Mullvad WireGuard (MTU 1280); OpenWrt wraps the Pi's traffic in Shadowsocks to the Oracle relay.
- Map and diagnostics: custom multi-hop node definitions (PC TUN, Pi gateway, OpenWrt Shadowsocks, Oracle relay, Mullvad
  exit); **open**. The map already draws any number of stops from a list, so this is data, not new drawing.
- MTU check: `ping -f -l 1252` through the chain to prove the nested overhead fits. **Built** as a test button.
- Remove the Windows VPN toggle while TUN is on (WireGuard will live on the Pi): **built** (the toggle is hidden).

## Order I propose
1. Prove the DNS/UDP leak tests under TUN on this PC (read-only).
2. Shadowsocks UDP relay from the PC to the Pi (replaces `-D`); the Pi's side needs sudo.
3. Custom node definitions on the map and the Pi-side WireGuard to Mullvad.
4. OpenWrt and Oracle stages.

## 4. Proxy and hop chain manager in the Route tab (owner's request, 2 December 2026)
Edit hops in the GUI instead of config files:
- Per-hop card: add, edit, delete, enable/disable, reorder. Fields: name, protocol (Shadowsocks, WireGuard, SOCKS5, SSH),
  server, port, MTU (default 1280 for nested tunnels).
- Protocol-specific fields: Shadowsocks (cipher 2022-blake3-aes-256-gcm / aes-256-gcm / chacha20-ietf-poly1305, key,
  UDP relay switch); WireGuard (private key, peer public key, local tunnel IP, DNS); SOCKS5 (optional user/password,
  remote DNS switch, socks5h).
- "Chain through (detour)" on each node, so one tunnel nests inside another.
- Save to `profiles.json`; "Apply & Restart Core" compiles the core config from it; the Overview map is drawn from the
  same hops; a Ping / Handshake test button beside each node.
- Rules to keep: secrets (keys, passwords) never go in the log, the map, or a screenshot; the file is readable only by
  this Windows user; the existing route editor is reused, not replaced.
**Built 3 December 2026** (`hops.py`, `hopsui.py`, `hoptest.node_test`; user guide: Hop chain manager):
per-hop editor, four protocols (WireGuard with optional preshared key), detour, ON/OFF, reorder, `profiles.json`
(owner-only file, keys sealed with Windows data protection), Apply compiles hops into the core config, the Overview
map follows the chosen hop's detour chain, per-node Ping / Handshake, and the preset profiles of 4b (built-in
"Gaming: Direct" plus user-saved presets that store names only).
Still open: Strict Mode pre-flight (refuse to turn on while a node fails its TCP/UDP check); a true WireGuard
handshake test (today a ping, the handshake shows only with the route on); the rule that keeps the Pi's address
DIRECT under TUN (to add once the WireGuard tunnel to the Pi is confirmed working); a real end-to-end run of a
chain; presets also switching the routing.json route.

### 4b. Added by the owner the same day: presets and pre-flight checks
- **One-click preset profiles** in the GUI, for example "Gaming: Direct", "Daily privacy: PC > Pi WARP",
  "Full lab chain: PC > Pi > Oracle > Mullvad". A preset is one set of hops in `profiles.json`; choosing it rewrites the
  core config and the Overview map together, so the map can never disagree with what the TUN interface is doing.
- **Per-node diagnostic checks before Strict Mode:** each node's address is tested for a TCP and a UDP handshake. Strict
  Mode refuses to turn on (and says which node failed) while a node in the chain does not answer, so the owner is never
  left blocked behind a dead hop.
- Instant swapping: change an Oracle address or a Mullvad exit by typing it in the GUI and pressing Apply & Restart Core.

## 5. Latency and DPI/trace footprint (owner's request, 4 December 2026)
Goal: lower latency and a smaller DPI/traceroute footprint across the chain, with the part that measures and decides
(control) kept apart from the part that forwards and hides (data). The two goals pull against each other.

Source: a general blueprint the owner pasted (WireGuard/VXLAN mesh, BIRD/BGP with BFD, eBPF, obfuscation, MTU, damping,
node hardening). Below is that blueprint matched to this setup. It is a plan; nothing here is built unless it says so.

### Control plane (measure and decide)
- [Built] **Auto** backup route: fallback between ticked routes, 30 s health check, never DIRECT.
- [To do] Round-trip time and loss per route, passive by default (from local counters only). Active probes run only on demand, behind a red warning (design: `superpowers/specs/2026-12-05-live-chain-and-core-lockdown-design.md`, section E). The 5 s auto ping is to be removed.
- [To do] Switch on speed only with damping: another route must be more than 15 ms better for 30 s. Never switch to a
  route with a worse safety rating just because it is faster.
- [Not planned] BIRD/FRR BGP, BFD, eBPF/XDP: they choose between several of your own relay paths. Today there is one
  path (PC > Pi > Oracle > Mullvad). Look again if there are two or more relay nodes.

### Data plane (forward and hide)
- Seen by the internet provider today: the Pi's Shadowsocks to Oracle. PC to Pi stays inside the home network.
- WireGuard is encrypted but its handshake is easy to recognise: it does not by itself resist DPI. Obfuscation belongs
  on the leg that leaves home.
- [To decide] If Shadowsocks is ever blocked or throttled, try Xray REALITY on the Pi to Oracle leg. Needs Pi and
  Oracle changes.
- [To do] Measure the real packet size limit through the whole chain, then set MTU on each tunnel (default is 1280; the
  MTU check button covers one target). Add TCP MSS clamping on the Pi only if the measurement shows splitting.
- [Partly done] Node hardening: `tools/oracle/harden-oracle.sh` turns off forwarding and ICMP redirects. Check the Pi
  for the same (IPv6, redirects) and that its DNS leaves through the exit.
- [Low value here] Hiding traceroute hops (dropping ICMP time exceeded): a website only sees the Mullvad exit.

### Owner's decision (4 December 2026): everyday privacy
Privacy comes before speed. Order:
1. Prove there is no DNS, IPv6 or WebRTC leak on the live chain, including apps that ignore the Windows proxy.
2. Check the Pi's hardening (IPv6, ICMP redirects, where its DNS goes).
3. Measure the packet size limit through the chain and set the MTU.
4. Show rolling delay and loss per route. Speed-based switching is last, and never to a less safe route.
Obfuscation beyond Shadowsocks waits until something is actually blocked.

### Results, 4 December 2026
1. Leak check, TUN off: through Hydroxy's proxy, exit and DNS are Mullvad and there is no IPv6. Everything not using the
   proxy goes out from the home address (HTTP, DNS, UDP).
   TUN on (route PI-WARP): web, DNS and IPv6 leave through Cloudflare WARP (New Zealand), **not Mullvad**; UDP is
   rejected; sending from the home network card is blocked. Ping/traceroute were forwarded outside the tunnel:
   **fixed** with `disable-icmp-forwarding` (new service installed; pings to internet addresses are now answered on the
   PC, so the hop card's WireGuard ping test says "skip" while TUN is on. Pings to home addresses, such as the MTU check
   to the Pi, are still real). Still to do: a WebRTC test in the owner's own browser.
   Oracle relay: updated and restarted, unused `rpcbind` turned off; firewall and Mullvad exit checked after the restart.
   Pi: updates are waiting (needs sudo; do them after the power supply is replaced).
2. Pi: firewall drops by default (LAN only), SSH keys only, no root login. `tools/pi/harden-pi.sh` turns off ICMP
   redirects; the owner ran it on 4 December (checked: off). The Pi reports under-voltage (power supply). Its own DNS
   (Pi-hole to unbound) looks up from the home address.
3. Packet size: home line 1500, Oracle to Mullvad server 1500, inside Mullvad 1280, PC to Pi 1280. No change needed.
4. Delay and loss per route: **built as an auto ping every 5 s. Conflicts with the 2026-12-07 decision: passive by default.** The 5 s auto ping is to be removed; probes become on-demand with red warnings (design, section E). Speed-based switching: not built.
