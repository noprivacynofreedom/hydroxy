# Hydroxy: repo map

Read this first. Full explanation: [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md). User guide: [README.md](README.md).

Windows desktop app. Python 3.12, standard library only (tkinter). No packages to install.

**Direction:** the owner's own private proxy app; end goal is Hydroxy only, with Clash Verge uninstalled (today
`core_path` still points into its folder). **Order (changed 2 December): C TUN first**, then independence from
Clash Verge, then A traffic record + B bypass watch, then Clash Verge / mihomo parity. A, B and C are not built.
Approved design for A + B (needs an update for Hydroxy's TUN):
[docs/superpowers/specs/2026-12-02-traffic-record-design.md](docs/superpowers/specs/2026-12-02-traffic-record-design.md).
First tests plan (3 and a timed tunnel trial passed, 4 steps 1-5 passed, 1 failed, 2 incomplete; one-command
scripts `experiments/tun/run-tests.ps1` and `tunnel-trial.ps1`; see `experiments/tun/RESULTS.md`):
[docs/superpowers/plans/2026-12-02-tun-first-tests.md](docs/superpowers/plans/2026-12-02-tun-first-tests.md).
TUN design (approved, nothing built):
[docs/superpowers/specs/2026-12-02-tun-service-design.md](docs/superpowers/specs/2026-12-02-tun-service-design.md).
Build plan for the service: [docs/superpowers/plans/2026-12-02-tun-service-build.md](docs/superpowers/plans/2026-12-02-tun-service-build.md).
`tun/` is the Rust service (`src/settings.rs` settings checks and core config, `wfp.rs` blocking rules, `runner.rs`
core and snapshot, `service.rs` Windows service, `admin.rs` install/apply/stop/uninstall/unblock; `manage.ps1`
installer launcher; `settings.proposal.json`; build with `cargo build --release --offline`, copy to `tun/dist/hydroxy-tun.release.exe`).
Hydroxy side: `src/hydroxy/tunservice.py` (state from the snapshot, start, off through the Windows prompt).
Requirement: no loss of functionality before Clash Verge goes.
A + B build plan (on hold, not started):
[docs/superpowers/plans/2026-12-02-traffic-record-and-bypass-watch.md](docs/superpowers/plans/2026-12-02-traffic-record-and-bypass-watch.md).

## Folders

| Path | What it is | Safe to edit? |
|---|---|---|
| `Hydroxy.pyzw` | The packed app. The Desktop shortcut opens it. | No. Build and apply instead. |
| `config.json` | Machine paths and settings | Yes |
| `direct-rules.yaml` | Starting direct rules for **Create my setup** | Yes |
| `data/` | Runtime data: routes, logs, icons, core files. Private. | Use the app |
| `src/hydroxy/` | Source code | Yes |
| `src/tests/` | Unit tests (`unittest`) | Yes |
| `src/icons/` | The four `.ico` files, made by `make_icon.py` | Regenerate |
| `src/build.py` | Packs `src/` into `dist/Hydroxy.pyzw` and stamps the build time | Yes |
| `src/make_icon.py` | Draws the icons | Yes |
| `tools/apply-update.ps1` | Puts `dist/Hydroxy.pyzw` in place (Hydroxy must be exited) | Yes |
| `tools/pi/` | Pi scripts (run on the Pi with sudo): `setup-wireguard.sh` (PC to Pi tunnel `wg0`), `setup-ss-exit.sh` (Pi to Oracle over Shadowsocks tun `ss0`), `fix-ss-rule.sh`, `wg-selftest.sh` | Yes |
| `tools/oracle/` | Oracle VM scripts: `harden-oracle.sh` (SSH keys, firewall, relay), `mullvad-exit.sh` (relay exits through Mullvad, kill switch) | Yes |
| `tools/pc/doxy-wg.ps1` | PC side of the Pi tunnel: `up`, `down`, `status`, watchdog (fail-closed unless `-FailOpen`). Run by Hydroxy's Pi tunnel switch (`src/hydroxy/wgpc.py`), or by hand with Mullvad's app and Hydroxy TUN off. | Yes |
| `tools/diagnose_vpn.py` | Read-only check to run while the internet is broken; saves `data/vpn-check.txt` | Yes |
| `dist/` | Build output | Generated |
| `docs/` | Documentation | Yes |
| `_old/` | Files moved aside during the tidy-up. Nothing uses them. | Delete when you like |

## Commands

```powershell
cd F:\APP-DEV\projects\hydroxy\src; python -m unittest discover -s tests
```

```powershell
cd F:\APP-DEV\projects\hydroxy\src; python build.py
```

```powershell
& "F:\APP-DEV\projects\hydroxy\tools\apply-update.ps1"
```

## Where to change things

| To change | Open |
|---|---|
| Window header, tabs, timers, tray behaviour, mode switching | `app.py` |
| Overview cards, Connections table, tests and ping buttons | `home.py` |
| 3D map drawing (fixed view) | `scene.py` (frame timing: `pacing.py`) |
| Route tab editors and dialogs | `editor.py` |
| Route tab flow diagram | `routemap.py` |
| VPN tab | `vpnview.py` (commands and parsing: `vpn.py`) |
| Proxy only / VPN only / VPN + Proxy / Off | `modes.py` (rules), `app.py` (carries them out) |
| Saved routes, chains, rules, core config | `routing.py` |
| WireGuard import and key encryption | `wireguard.py` |
| Starting, stopping, logging, redaction | `core.py` |
| Live data from the core, website and delay tests | `api.py` |
| "Who can see what" and weak spots | `exposure.py` |
| Windows proxy, the tunnel button's action and other confirmed actions | `actions.py` (task name: `tunnel_task` in `config.py`) |
| Colours and shared widgets | `ui.py` |

## Modules (`src/hydroxy/`)

**Entry and window**
- `__main__.py`: `python -m hydroxy`. (The packed app has its own launcher, written by `build.py`.)
- `app.py`: the `App` window. Header, tabs, background jobs, timers, tray, exit, connection modes.
- `ui.py`: theme and widget helpers.

**Screens**
- `home.py`: `HomeView` (Overview), `ConnectionsView`, `LiveState` (results kept between screens), `verdict()`.
- `editor.py`: `RouteTab`, server / chain / rule dialogs, WireGuard import, Settings.
- `routemap.py`: flow diagram. `lanes()` is pure.
- `vpnview.py`: VPN tab.
- `scene.py`: 3D wireframe map. `build_state()`, `project()`, `fit()` are pure.
- `layouts.py`: which map layout to draw for each setup, and previews. Pure.
- `state.py`: how Hydroxy was left (`data/state.json`), including the proxy-on-start switch.
- `activity.py`: Hydroxy's own requests, for the map's envelopes and the list under it. `flight()`, `explain()` are pure.
- `pacing.py`: frame rate and Windows timer precision.

**Core and routing**
- `core.py`: `CoreManager`. Config build, config test, start, supervise, stop, redacted log.
- `routing.py`: `data/routing.json`. Validate, edit, `build_core_config()`.
- `wireguard.py`: `.conf` parser, Windows DPAPI encryption.
- `api.py`: `Controller` (core API), `TrafficMeter`, `site_test()`, `timing()`, `ip_info()`.
- `winjob.py`: Windows job object, so the core ends with Hydroxy.
- `startup.py`: closes an older Hydroxy and its leftover core.
- `shutdown.py`: Quit stops everything (TUN, Pi tunnel, SSH tunnel and its watchdog) behind one administrator prompt; the next start brings the SSH tunnel back. The X button only hides the window.
- `procs.py`: running programs and their command lines, read from Windows without starting any program.

**System and safety**
- `system.py`: read-only Windows facts (netstat, tasklist, sc, registry, VPN status).
- `actions.py`: allow-list of actions that change something.
- `exposure.py`: evidence-based exposure grid. Pure.
- `modes.py`: connection-mode plan. Pure.
- `vpn.py`: fixed VPN commands and parsers.
- `tray.py`: tray icon on its own thread (ctypes).
- `install.py`: icon files and Desktop shortcut.
- `config.py`: `Config`, `load_config()`.

**Diagnostics tabs (the first features built)**
`services.py`, `checks.py`, `probes.py`, `routes.py`, `leaks.py`, `perapp.py`, `router.py`, `audit.py`, `history.py`, `killswitch.py`.

## Tests (`src/tests/`)

`test_core` `test_routing` `test_wireguard` `test_vpn` `test_modes` `test_exposure` `test_home` `test_scene`
`test_smooth` `test_tray` `test_startup` `test_editor` `test_icon` `test_features` `test_features2`
`test_services` `test_checks` `test_audit` `test_tunnel`. Window tests create invisible windows.

## Rules to keep

1. Standard library only.
2. External commands are fixed argument lists. Never a shell, never text pasted into a command.
3. Anything that changes the system asks first. (Exceptions are listed in the documentation.)
4. The core listens on 127.0.0.1 only, never elevated, no service, no TUN. (Stage C may change the last
   three only through its own approved design.)
5. Hydroxy stops only its own processes.
6. Never log or show secrets. Never claim something is protected without evidence.
7. Never write into Clash Verge's folders.
8. UI work must not block the window; slow work goes through `App._run()`.

## The chain (3 December 2026)

This PC (WireGuard `doxy-pi`) > Raspberry Pi (`wg0`) > Shadowsocks-2022 (`ss0`) > Oracle VM `doxy-relay` > Mullvad
WireGuard (kill switch on the VM) > Internet. Setup guide: [docs/ORACLE_AND_PI_SETUP.md](docs/ORACLE_AND_PI_SETUP.md);
status and leak table: [docs/STATUS_2026-12-03.md](docs/STATUS_2026-12-03.md).
In Hydroxy: hop list in `src/hydroxy/hops.py` (+ `hopsui.py`, Route tab); the map is `layouts.unified` (one map, fixed
order This PC > Hydroxy > route > VPN > Internet; the "unused stops grey / hidden" switch is `home.toggle_grey`);
VPN tab `vpnview.py` + `vpn.py` (Mullvad CLI); modes in `modes.py` (Stacked = VPN and proxy route together);
VPN ENTRY (multihop) and EXIT (connect) switches: `home.toggle_entry`, `home.toggle_mullvad`.
Keys and passwords are never in the repo: hops are sealed with Windows data protection in `data/profiles.json`.
