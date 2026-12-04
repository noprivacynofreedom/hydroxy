# Onion chain and chain verification: design (draft for approval)

Status: draft. Nothing on the owner's PC or servers has changed. Not committed.

## Intent
Every internet-crossing link is a WireGuard tunnel to its next hop, carried inside a Shadowsocks (or VMess/VLESS) proxy. The app must prove each step, not show labels.

## Current state (verified from repo and config)
- Active route: `DIRECT` in `data/routing.json` (this PC straight to the internet). Active hop: `P1 wireguard` (WireGuard to the Pi, 192.168.1.69), no detour.
- `ORC_RELAY` (Shadowsocks to Oracle, 137.23.3.135): **disabled**, detours through `P1 wireguard`.
- Oracle relay: `ssserver` in `tcp_and_udp` mode (`tools/oracle/harden-oracle.sh`).
- Oracle → Mullvad: plain WireGuard on Oracle, interface `mullvad`, policy routing so only the relay's outgoing traffic uses it, fail-closed kill switch (`tools/oracle/mullvad-exit.sh`). No obfuscation.
- Map labels `Mullvad entry/exit` on `P1 wireguard` are typed text (`profiles.json`), not tested.
- The app already supports `detour` for every protocol; `hops.py` writes mihomo `dialer-proxy`.
- TUN and the Mullvad desktop app cannot run together (`docs/FINAL_ROUTE.md`).

## Target chain
| Link | Protocol | Wrapper | Owner controls both ends? |
|---|---|---|---|
| This PC → Pi | WireGuard (LAN) | none (never leaves the house) | yes |
| Pi → Oracle | WireGuard to a new WG server on Oracle | Shadowsocks (UDP mode) | yes |
| Oracle → Mullvad (outer) | WireGuard (existing) | none; Mullvad's endpoint is not ours | no |
| PC → Mullvad (inner, optional) | WireGuard, end to end | carried by the chain above | no (Mullvad side) |

## What each party can see (exact)
**Oracle, today (no inner layer):** the Pi's public IP; connection start and end times; packet counts and sizes per connection; the destination IP, domain and port of each site (the relay decrypts Shadowsocks); DNS queries that reach the relay; the Mullvad endpoint it sends to; its own region.
**Oracle, with the inner layer:** the Pi's public IP; connection timing, packet counts and sizes; the Mullvad endpoint. Not the sites, not the content.
**Approximate location:** the Pi's public IP maps to a city and ISP.

## Mullvad's Shadowsocks option
It is an obfuscation setting in the Mullvad app on a device, for that device's link to Mullvad. It is not a proxy in the chain and does not apply to Oracle's config. Mullvad's own multihop runs inside Mullvad's network and is invisible to Oracle. The exit adds no proxy after it.

## Threat model (compromised node)
| Node | Sees if compromised | Does not see |
|---|---|---|
| Pi | home IP, timing, volume, use of Mullvad | sites, content (with inner layer) |
| Oracle | home IP, timing, volume, Mullvad endpoint; sites without inner layer | sites, content (with inner layer) |
| Mullvad | sites, content, exit address | home IP |

Controls: separate keys and accounts per hop; rotate keys on compromise; run only the tunnel and relay on Pi and Oracle; SSH keys only.

## Options
| Option | Effect | Time | Risk |
|---|---|---|---|
| A. Chain verification in Hop test + honest map | Proves Pi → Oracle → Mullvad exit IP; labels show "not verified" until proven | ~1–2 h | low; no traffic change |
| B. Enable `ORC_RELAY` and detour the Mullvad hop through it | Sends traffic through Oracle | ~1 h + testing | changes live traffic; needs your approval |
| C. WireGuard server on Oracle, wrapped in Shadowsocks | Pi → Oracle becomes an onion | ~4–6 h | new server, MTU, TCP-meltdown risk |
| D. Inner WireGuard to Mullvad through the chain | Oracle stops seeing sites | ~1 day | unverified: Mullvad may reject nested tunnels; unknown whether Mullvad allows it |
| E. Obfuscate Oracle → Mullvad | Hides WireGuard from ISPs on that link | ~2 h | depends on Mullvad's endpoint support; not in config today |

## Recommendation for today
**Option A.** It is modular (new check in `hoptest.py`, a state change in `layouts.py`), changes no traffic, and gives proof. Pass criteria for the Oracle → Mullvad step: the exit IP through the chain is not `137.23.3.135` and belongs to Mullvad. Next after A: B, then C, then D after a Mullvad feasibility test.

## Open questions and unknowns
- Whether Mullvad accepts a nested WireGuard tunnel (D). Must test before building.
- Whether Oracle's Mullvad link is currently up (the roadmap says it was checked on 4 Dec; not confirmed from here).
- MTU through two WireGuard layers plus Shadowsocks (target 1280).
- Latency per layer (measure, not assume).

## Not in scope today
TUN with the Mullvad desktop app. Changing the Discord route. Live traffic changes without approval.
