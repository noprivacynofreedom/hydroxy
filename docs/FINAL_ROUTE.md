# The final route (the owner's chosen target)

Saved from the owner's diagram: [FINAL_ROUTE.svg](FINAL_ROUTE.svg), saved on 2 December 2026.

```
PC TUN (198.18.0.1)                  inner Mullvad WireGuard encryption, end to end to Mullvad
  > Local proxy / Pi (192.168.1.10)  local LAN forwarding
  > OpenWrt router (Shadowsocks)     wraps everything in AEAD Shadowsocks before leaving the house
  > Oracle VPS (middle relay)        strips Shadowsocks; sees only encrypted Mullvad WireGuard packets
  > Mullvad VPN (exit node)          decrypts the inner tunnel; exits to the Internet (sees only Oracle's address)
```

What this means for Hydroxy (the design the map and the teaching panel should lead toward):

- The inner layer is Mullvad WireGuard from the PC to the exit. The middle machines only carry it, so none of them sees
  a site name. The outer layer is Shadowsocks over the ISP, so the provider sees only an encrypted stream.
- Order on the map: This PC, Pi, router, Oracle relay, VPN exit, Internet. Each neighbour pair is its own line.

Status on 2 December 2026:

| Part | State |
|---|---|
| PC TUN service | built |
| Pi as the local proxy / Shadowsocks client | built (Shadowsocks on loopback) |
| Mullvad WireGuard exit | the app exists; **TUN and Mullvad cannot run together today** (Mullvad's firewall blocks the tunnel), so this nesting is not yet possible |
| OpenWrt router stage | not built, not on the map |
| Oracle VPS middle relay | not built, not on the map |

The open problem to solve first: Mullvad inside the tunnel while TUN is on (for example WireGuard run by the core itself,
with Mullvad's own firewall left out of the path).
