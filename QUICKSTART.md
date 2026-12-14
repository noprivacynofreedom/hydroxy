# Hydroxy quickstart

Plain steps, in order. Hydroxy runs on Windows 10 or 11 and on Linux.

## What you need
- **Python 3.12 or newer**, with tkinter. Windows: [python.org](https://www.python.org/downloads/), tick **tcl/tk**
  and **Add python.exe to PATH**. Debian, Ubuntu, Debian-based Linux: `sudo apt install python3 python3-tk`.
- **The mihomo core**: install [Clash Verge Rev](https://github.com/clash-verge-rev/clash-verge-rev), or put
  `mihomo.exe` in Hydroxy's folder (see the README).
- **A server of your own**, or a link from someone you trust. See [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md).
  Without a server the route is DIRECT, which hides nothing.

## 1. Install from the download
1. Unpack the zip (Windows) or tar.gz (Linux).
2. Optional: compare each file with `SHA256SUMS.txt` (Windows: `Get-FileHash <file> -Algorithm SHA256`).
3. Windows: double-click `Install.cmd`. Linux: `sh install.sh`.
4. Start Hydroxy from its shortcut.

To update, unpack the new download and run the installer again. Your settings and `data` folder stay.

## 1b. Install or update from source (Windows)
1. In the repo folder: `python tools\make_release.py` (builds `dist\Hydroxy.pyzw`).
2. Close Hydroxy, then run `.\Update-Hydroxy.ps1`. It checks the build and Python, backs up the current app and
   `config.json` to `_old\backups\<date-time>\` (2 newest kept), installs the build and checks the copy.
3. To go back: close Hydroxy and run `.\Update-Hydroxy.ps1 -Restore`.

## 2. First setup
1. **Route** tab: press **Create my setup**.
2. **Hop chain** card: add your server (**Paste V2Ray link**, **Import WireGuard file**, or **Add hop**).
3. Press **Use** on your server, then **Apply and restart core**.
4. Turn **System proxy** on.

## 2b. The full chain with NIC (optional, your own hops)
Every hop is yours and every hop past the gateway is optional. Nothing in Hydroxy points at anyone else's servers.
1. **Gateway**: a small Linux box at home or a VPS. `tools/homerelay/setup-wireguard.sh` sets it up and gives you this
   computer's WireGuard file. Hydroxy's first-start window asks for it.
2. **NIC** switch on the Overview tab: every program's traffic goes into that WireGuard tunnel.
3. **Chain mode** button on the Overview tab: type your gateway and relay logins, pick the link (Shadowsocks-2022
   or VLESS + Reality) and **Nested**, choose any Mullvad WireGuard file (it gives the gateway its own key), then
   **Load servers** and pick the **Entry** and **Exit**. Press **Switch**: one window does every step, asks for the
   sudo passwords, checks the exit and puts the old server back if a check fails. Passwords are never saved.
4. While NIC is on, routes that dial the gateway on your home network show "not needed: NIC carries this".

## 3. Test the connection
Stop and fix anything that fails before you rely on the connection.
1. Press **Run full check** on the **Overview** tab and wait for it to finish.
2. **Diagnostics > Hop test**: each row is **up**, or says **Not tested** with a reason. Red rows need a fix.
3. **Diagnostics > Leaks**: no FAIL. Run it again after any change.
4. The exit address is your server's, not your home address.
5. Check WebRTC in your browser at [browserleaks.com/webrtc](https://browserleaks.com/webrtc).

## 4. Updates
- **Advanced > Settings > Updates > Check for updates** asks github.com once, only when pressed. A newer version
  opens the download page after a yes; nothing is downloaded or installed by itself.
- **TUN service**: when the installed service is older than the one in your download, Hydroxy offers the update a
  few seconds after it starts, and **Advanced > Settings > Updates** has the button too. Windows asks twice; then
  NIC or TUN asks for its settings once.

## Keep private
- The `data` folder and `config.json` hold your keys, routes and logs. Never share or commit them.
- Hydroxy never shows keys on screen. Do not paste share links or keys in bug reports.
- Full guide: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).
