# Doxy architectural roadmap (owner's plan, 2 December 2026)

Target route: see [FINAL_ROUTE.md](FINAL_ROUTE.md). `PC TUN > Pi > OpenWrt > Oracle > Mullvad`.

## 1. Decouple transport from Windows
- Windows keeps only: the Layer 3 TUN (`198.18.0.1`), the firewall, and the leak monitor.
- Retire the TCP-only SSH `-D` tunnel (drops UDP, lets Windows DNS fall back). Replace PC to Pi with a UDP-capable
  transport: Shadowsocks with UDP relay, or local WireGuard, to the Pi at `192.168.1.69`.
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
