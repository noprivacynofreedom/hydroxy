# Doxy

A small private proxy app for **Windows 11** and **Linux**. It runs the [mihomo](https://github.com/MetaCubeX/mihomo)
proxy core with servers you add yourself, and shows what your connection is really doing.

Written in Python with tkinter. No Python packages to install.

## What it does

- **Routes:** add servers (Shadowsocks, WireGuard, SOCKS5, SSH), chain one through another, pick which one is in use.
- **A live map** of the path your traffic takes. A step is only shown as safe when it has been checked.
- **Leak tests:** exit address, DNS, IPv6 and a UDP / WebRTC test.
- **System proxy switch**, route rules, direct rules and open-connection list.
- **Mullvad controls**, if the Mullvad app is installed.

## Windows and Linux

| | Windows 11 | Linux |
|---|---|---|
| Routes, hop chains, map, leak tests | yes | yes |
| System proxy switch | yes | GNOME, Cinnamon, Budgie, Unity. Elsewhere set `127.0.0.1:7897` by hand |
| Tray icon, per-program VPN exceptions | yes | no |
| Saved keys | encrypted for your Windows account (DPAPI) | protected by file permissions only |
| TUN mode (captures every program) | needs the separate service, built from `tun/` (not in the download) | no |

## Install

1. Get **Python 3.12 or newer** with tkinter.
   - Windows: [python.org](https://www.python.org/downloads/), with "tcl/tk" ticked.
   - Debian, Ubuntu, Raspberry Pi OS: `sudo apt install python3 python3-tk`
2. Get the **mihomo core**: install [Clash Verge Rev](https://github.com/clash-verge-rev/clash-verge-rev), or take
   [mihomo](https://github.com/MetaCubeX/mihomo/releases) and rename it to `mihomo.exe` (Windows) or `mihomo` (Linux).
3. Unpack the download and run the installer:
   - Windows: double-click `Install.cmd`
   - Linux: `sh install.sh`
4. If you downloaded mihomo yourself, put it in Doxy's folder: `%LOCALAPPDATA%\Programs\Doxy` on Windows,
   `~/.local/share/doxy` on Linux (and `chmod +x` it).

## First start

1. Open Doxy, go to the Route tab, press **Create my setup**.
2. Add your server or import a WireGuard `.conf`, pick it as the route, press Apply.
3. Turn the system proxy on, press **Run full check**.

Until you pick a server the route is DIRECT, which hides nothing.

## Limits

- Without TUN mode, only programs that follow the system proxy use Doxy. Games and some apps do not.
- No app can promise there are no leaks. Run the tests, and check your browser at
  [browserleaks.com/webrtc](https://browserleaks.com/webrtc).
- The `data` folder holds your keys and logs (which list sites you visited). Never share or commit it.

## Settings

Optional `config.json` next to the app. Everything has a working default; unknown names are rejected.

| Name | Use |
|---|---|
| `core_path` | where the mihomo program is, if Doxy does not find it |
| `clash_mixed_port` | local proxy port (default 7897) |
| `allowed_dns` | DNS server addresses the DNS leak test accepts |
| `router_ip` | your router, for the router check |
| `pi_host`, `pi_user` | optional: a Raspberry Pi of your own reached over SSH |

## Build from source

```
python src/build.py              # dist/Doxy.pyzw
cd src && python -m unittest discover -s tests
python tools/make_release.py     # dist/release/ : the Windows zip and the Linux tar.gz
```

The release script stops if a download would contain addresses or names from the builder's own settings.

## Not affiliated

Doxy is not affiliated with mihomo, Clash Verge, Mullvad or Cloudflare. None of them is bundled. No licence has been
chosen yet, so treat this as shared between friends, without warranty.
