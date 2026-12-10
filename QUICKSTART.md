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

## 3. Test the connection
Stop and fix anything that fails before you rely on the connection.
1. Press **Run full check** on the **Overview** tab and wait for it to finish.
2. **Diagnostics > Hop test**: each row is **up**, or says **Not tested** with a reason. Red rows need a fix.
3. **Diagnostics > Leaks**: no FAIL. Run it again after any change.
4. The exit address is your server's, not your home address.
5. Check WebRTC in your browser at [browserleaks.com/webrtc](https://browserleaks.com/webrtc).

## Keep private
- The `data` folder and `config.json` hold your keys, routes and logs. Never share or commit them.
- Hydroxy never shows keys on screen. Do not paste share links or keys in bug reports.
- Full guide: [docs/USER_GUIDE.md](docs/USER_GUIDE.md).
