# Chain layout and machine icons (short design)

Owner, 2 December 2026: "need a proxy chain template and a RDP proxy icon too"; RDP means **a server in my
chain**. Approaches: a longer single row (words and shapes collide from three servers up); a plain list (loses
the map); **chosen:** numbered steps on the map, full words listed under it, a second row for long chains.

## Machine icons
- Each server may say what machine it is, **for the picture only**: Not set, Raspberry Pi, Windows PC (Remote
  Desktop), Server, Cloud. Saved as `icon` in `routing.json`; never sent to the core.
- Droxy cannot detect the machine, so it never guesses. Remote Desktop itself carries no proxy traffic: that
  Windows PC must run a supported proxy (SOCKS5, HTTP, or WireGuard), and the caption under it says which.
- Caption under each server: machine, then connection type and whether UDP gets that far. UDP is "yes" only
  when every server up to it is WireGuard (Droxy's SOCKS5 and HTTP entries do not carry UDP).

## Chain layout
- Auto uses it when the route in use has three or more servers. "Chain" in the picker shows it for any route
  with two or more; otherwise it is a grey preview of the first saved chain (or an example).
- It draws This PC → Droxy → servers → Internet. Six or more shapes (three servers) wrap to a second row, joined
  by a line that goes round the sides so it never crosses words.
- Each step: "STEP n" and one short status, with the usual padlock, from the same evidence as other views. A
  step nothing proves is "not proven". The full words are listed under the map.
- It does not draw straight-out traffic or the VPN; a line under the map says so and whether the VPN is on.

Not covered: new connection types (SSH, Shadowsocks, VMess and the others are not offered by the app yet).
