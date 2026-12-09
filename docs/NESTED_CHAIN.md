# Chain mode: separate or nested (9 December 2026)

Doxy: Home tab > Current proxy > **Chain mode**. Code: `src/proxy_gui/chainmode.py` (the Pi and relay scripts are inside it).

| Mode | Path | Oracle sees |
|---|---|---|
| Separate | PC > WG > Pi > Shadowsocks > Oracle (decrypts) > Oracle's own Mullvad WG > Internet | sites (names, IPs, ports) |
| Nested | PC > WG > Pi > **Pi's Mullvad WG (mv0)** inside Shadowsocks > Oracle (forwards only) > Mullvad > Internet | only Mullvad ciphertext, timing, size |

Nested details:
- Pi: `mv0` WireGuard, MTU 1280, its own Mullvad device key (a second device; the relay's key cannot be used twice).
  mv0's packets carry mark 0x6e and may leave only through `ss0` (the relay). The PC's traffic may leave only through mv0.
- DNS: every PC lookup (port 53) is redirected to Mullvad DNS 10.64.0.1 inside mv0.
- Kill switch: mv0 down or relay down = the PC has no internet. Rules survive a reboot (wg0 PostUp loads them).
- MTU: inner 1280, about 1390 bytes on the wire to Oracle. TCP MSS is clamped on mv0.
- Oracle: the relay user may send only UDP to the Pi's Mullvad server; the relay is unbound from Oracle's Mullvad tunnel.
- Not changed: SSH to the Pi or Oracle. Doxy routes that use ORC_RELAY directly stop working in nested mode (by design).
- Relay exit refuses to run in nested mode.

First switch to nested: in your Mullvad account make one more WireGuard config (any server, IPv4 endpoint), then pick it
as "Pi Mullvad file". Doxy copies it to the Pi, stores it, and shreds the copy.
Each switch ends with a leak test: Pi checks (handshake, Mullvad exit, kill switch, DNS rule, MTU) and PC checks
(am.i.mullvad.net, the resolver Google sees).
