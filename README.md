# Doxy

*Renamed from Droxy on 2 December 2026. The window, app file (`Doxy.pyzw`), Desktop shortcut (`Doxy.lnk`), icons and docs use the new name. The TUN service keeps its old names for now (`C:\Program Files\Droxy`, `C:\ProgramData\Droxy`, service `droxy-tun`): renaming them means removing the working service with its old files first, so it is a planned step of its own, not part of the app update.*

Your own private Windows proxy app. It runs your proxy core, shows what your connection is doing, and controls
your VPN.

**Where it is heading:** first, a record of how much goes where and what that reveals, plus a warning for
connections going around Doxy. Then TUN. Later, the capabilities of Clash Verge and mihomo. **None of those
three is built yet.** See the [roadmap](docs/DOCUMENTATION.md#0-goal-and-roadmap).

It needs Python 3.12 with tkinter, and `verge-mihomo.exe` from Clash Verge. No other packages.

- Layout of this folder: [repo_map.md](repo_map.md)
- How it is built and wired: [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md)
- How to use it, what to do when it breaks: [docs/USER_GUIDE.md](docs/USER_GUIDE.md)
- What was done and what is next: [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md), [docs/TASK_BOARD.md](docs/TASK_BOARD.md)

## Everyday use

1. Open Doxy from the Desktop shortcut. It starts the core if one is not running.
2. PI-DIRECT and PI-WARP need the SSH tunnel. The header shows **Tunnel: on** when it is running. If it shows
   **Start tunnel**, press it. This runs the Windows task from your Pi-WARP scripts.
3. Press **Run full check** to prove traffic gets through.
4. **X** hides Doxy to the tray. Right-click the tray icon and choose **Exit** to quit and stop the core.

## Screens

- **Overview:** the route in use, a live 3D map that follows the Windows proxy switch, explains each line in
  use, shows padlocks per step, shows VPN shields (two for multihop) only while the VPN is connected, and
  has a layout for each setup (Auto, or pick one to preview, TUN included)
  (VPN locations on the VPN tab stay hidden until you click the eye), **Connect with** (Proxy only, VPN only, VPN + Proxy, Off),
  system proxy and My rules / All via (your route) / Skip route, each explained on screen, graphs, website tests, exit IP (hidden until Reveal), and who can
  see what.
- **Machine pictures:** when adding or editing a server you can mark it as a Raspberry Pi, Windows PC (Remote
  Desktop), Server or Cloud. This only changes the map. Routes with three or more servers get a numbered chain map.
- **Route:** a live map of rules and destinations, plus servers, WireGuard import, multihop chains, route rules,
  direct rules and the plain-web block. Press **Apply** to restart the core with rule changes.
- **VPN:** connect, disconnect, locations, multihop, protection settings and programs that skip the VPN.
- **Connections:** every open connection, with filter and close. "Encrypted?" is a guess from the port.
- **Logs:** the core's output.
- **Settings:** WARP and TUN notes, and the app icon colour.
- **Diagnostics:** local checks, hop test, leak tests, per-app view, kill switch record, history, open ports.

## Worth knowing

- **VPN + Proxy is split, not stacked:** what goes through your Pi leaves from the Pi without this PC's VPN.
- **System proxy off:** only programs set to use 127.0.0.1:7897 go through Doxy.
- **TUN (new, not yet confirmed on your PC):** Doxy's own Windows service lives in `tun/` (Rust, builds offline).
  Install it once with `tun\manage.ps1` (you answer the Windows prompt); the **TUN** button on Overview then
  turns it on, and turning it off needs the Windows prompt again. While it is on, everything outside the tunnel is
  blocked. If you are ever offline: `tun\manage.ps1 -Action unblock`, or restart Windows. See
  [the notes](docs/DOCUMENTATION.md#11-tun-not-built-in-droxy). To use Clash Verge's TUN meanwhile, see
  [the notes](docs/DOCUMENTATION.md#11-tun-not-built-in-droxy). Exit Doxy first: both use port 7897.
- **Doxy does not yet show everything.** It only measures traffic going through its core, and stops while it
  is minimised or in the tray.
- The kill switch under Diagnostics blocks nothing. The VPN tab's lockdown mode is the real one.
- `data/core.log` lists programs and sites that used Doxy, and is not trimmed. Keep it private.

## Updating after a change

```powershell
cd REDACTED\src; python build.py
```

Exit Doxy from the tray, then:

```powershell
& "REDACTED\tools\apply-update.ps1"
```
