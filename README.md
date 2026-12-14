# Hydroxy

A small private proxy app for **Windows 11** and **Linux**. It runs the [mihomo](https://github.com/MetaCubeX/mihomo)
proxy core with servers you add yourself, and shows what your connection is really doing.

Written in Python with tkinter. No Python packages to install.

## Quick start

**Hydroxy comes with no server.** You need your own: follow **[Set up your own server](docs/SERVER_SETUP.md)**, or use a
link or WireGuard file from someone you trust (they can see where your traffic goes).

Get the download from the **Releases** page of the repository: the `windows.zip` or the `linux.tar.gz`.
Check it against `SHA256SUMS.txt` inside.

1. **Install Python 3.12 or newer**, with tkinter.
   - Windows: [python.org](https://www.python.org/downloads/), with "tcl/tk" ticked.
   - Debian, Ubuntu, Debian-based Linux: `sudo apt install python3 python3-tk`
2. **Install [Clash Verge Rev](https://github.com/clash-verge-rev/clash-verge-rev).** Hydroxy uses the mihomo core inside it.
3. **Unpack the Hydroxy download and install it.**
   - Windows: double-click `Install.cmd`
   - Linux: `sh install.sh`
4. **Open Hydroxy**, go to the **Route** tab, press **Create my setup**.
5. **Add your server**, in the **Hop chain** card:
   - V2Ray: **Paste V2Ray link** (`vmess://` or `vless://`)
   - WireGuard: **Import WireGuard file**
   - Shadowsocks, SOCKS5, SSH: **Add hop**
6. Press **Use** on your server, then **Apply and restart core**.
7. Turn **System proxy** on, then press **Run full check** on the **Overview** tab.

Until you pick a server the route is DIRECT, which hides nothing.

## What it does

- **Routes:** add servers (Shadowsocks, V2Ray VMess and VLESS, WireGuard, SOCKS5, SSH), paste a `vmess://` or `vless://` share link, chain one through another, pick which one is in use.
- **A live map** of the path your traffic takes. A step is only shown as safe when it has been checked.
- **Leak tests:** exit address, DNS, IPv6 and a UDP / WebRTC test.
- **System proxy switch**, route rules, direct rules and open-connection list.
- **Mullvad controls**, if the Mullvad app is installed.
- **NIC and Chain mode:** every program into WireGuard to your own gateway, then optionally a relay and Mullvad
  (pick any entry and exit, multihop included) nested inside a Shadowsocks or VLESS link. Each hop is your own and
  set in the app; see [QUICKSTART.md](QUICKSTART.md).
- **Updates on request:** Advanced > Settings > Updates checks GitHub only when pressed, and updates the TUN service.

## Windows and Linux

| | Windows 11 | Linux |
|---|---|---|
| Routes, hop chains, map, leak tests | yes | yes |
| System proxy switch | yes | GNOME, Cinnamon, Budgie, Unity. Elsewhere set `127.0.0.1:7897` by hand |
| Tray icon, per-program VPN exceptions | yes | no |
| Saved keys | encrypted for your Windows account (DPAPI) | protected by file permissions only |
| TUN mode (captures every program) | needs the separate service, built from `tun/` (not in the download) | no |

## Without Clash Verge Rev

Take [mihomo](https://github.com/MetaCubeX/mihomo/releases), rename it to `mihomo.exe` (Windows) or `mihomo` (Linux)
and put it in Hydroxy's folder after installing: `%LOCALAPPDATA%\Programs\Hydroxy` on Windows, `~/.local/share/hydroxy` on
Linux (then `chmod +x` it).

## Limits

- Without TUN mode, only programs that follow the system proxy use Hydroxy. Games and some apps do not.
- No app can promise there are no leaks. Run the tests, and check your browser at
  [browserleaks.com/webrtc](https://browserleaks.com/webrtc).
- The `data` folder holds your keys and logs (which list sites you visited). Never share or commit it.

## Settings

Optional `config.json` next to the app. Everything has a working default; unknown names are rejected.

| Name | Use |
|---|---|
| `core_path` | where the mihomo program is, if Hydroxy does not find it |
| `clash_mixed_port` | local proxy port (default 7897) |
| `allowed_dns` | DNS server addresses the DNS leak test accepts |
| `router_ip` | your router, for the router check |
| `gateway_host`, `gateway_user` | optional: a home relay device of your own reached over SSH |

## Build from source

```
python src/build.py              # dist/Hydroxy.pyzw
cd src && python -m unittest discover -s tests
python tools/make_release.py     # dist/release/ : the Windows zip and the Linux tar.gz
```

The release script stops if a download would contain addresses or names from the builder's own settings.

## More help

- [QUICKSTART.md](QUICKSTART.md): install, update and first checks, step by step.
- [docs/USER_GUIDE.md](docs/USER_GUIDE.md): every screen. [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md): your own server.
- Found a problem? Open an issue on the repository. Never paste your `data` folder, keys or share links in it.

## Not affiliated

Hydroxy is not affiliated with mihomo, Clash Verge, Mullvad or Cloudflare. None of them is bundled. Released under the
[GNU LGPL 2.1](LICENSE), without warranty.
