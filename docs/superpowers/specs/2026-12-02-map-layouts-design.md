# Map layouts (short design)

Approved in chat, 2 December 2026: automatic switching **and** a manual picker, plus a TUN layout.

**Why:** one drawing for every setup made it unclear which way traffic goes. Each setup now gets its own order.

**Approaches:** automatic only (can never mislead); manual only (can show a setup that is not in use);
**both, chosen**, with every non-current view marked as a preview.

| View | Order |
|---|---|
| VPN + Proxy (the master view, unchanged) | Droxy route in the row, VPN underneath |
| Proxy only | PC → Droxy → route → Internet; straight-out traffic underneath |
| VPN only | PC → VPN (entry → exit) → Internet |
| Off | PC → Internet |
| TUN (preview only) | All apps → TUN → Droxy → route → Internet |

- **Auto** (default) follows what Droxy detects: Windows proxy pointing at Droxy, and the VPN reporting
  connected. A proxy pointing at a stopped Droxy still counts as "proxy", drawn broken.
- In VPN only and Off, Droxy is shown (as before) while it has open connections or is sending its own
  requests, and for 6 s after.
- **Picker:** Auto, VPN + Proxy, Proxy only, VPN only, Off, TUN. Picking the setup that is current shows it
  live. Anything else is marked **PREVIEW ONLY**: grey lines, no padlocks, no traffic, no envelopes, no test
  results, no server names. The choice is saved with the rest of how Droxy was left; the preview note
  keeps it from being mistaken for the live picture.
- **TUN** is not built into Droxy and Droxy cannot detect another program's TUN, so it is always a preview of
  the approved TUN design.
- **Colours:** working lines are green, including VPN lines while the VPN reports connected (reported, not
  tested). Shields say it is the VPN. The step from This PC into Droxy gets a computer mark and "Stays on this
  PC" in blue: not a padlock, because it is neither encrypted by the proxy nor exposed on a network.
