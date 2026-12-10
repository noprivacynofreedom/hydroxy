# Hydroxy quickstart

For anyone installing or updating Hydroxy on Windows. Plain steps, in order.

## What you need
- Windows 10 or 11.
- **Python 3.10 or newer** from python.org. During setup, tick **Add python.exe to PATH**.
- The build folder (this repo) and its `dist\Hydroxy.pyzw`. Build it with `python tools\make_release.py` if it's missing.
- For a proxy route through your own server: that server set up first (see `docs\SERVER_SETUP.md`).

## 1. Install or update
Open PowerShell in the repo folder and run:

```powershell
cd "<the repo folder>"
.\Update-Hydroxy.ps1
```

The script shows six numbered steps, each with [OK] or [STOP]:
1. Checks the new build and Python are there.
2. Checks Hydroxy is closed. If it's open, close it and press Enter.
3. Backs up the current `Hydroxy.pyzw` and `config.json` to `_old\backups\<date-time>\`.
4. Keeps only the 2 newest backups.
5. Installs the new build and checks the copy matches it.
6. Lists the test steps below.

Your `config.json` and `data\` are never changed. If there is no `config.json` yet, Hydroxy starts with its built-in defaults.

## 2. Start Hydroxy
Start Hydroxy from its Desktop shortcut, or run `Hydroxy.pyzw` from the repo folder.

## 3. Test the connection
Do these in order. Stop and fix anything that fails before you rely on the connection.

1. Press **Run full check** (top right). Wait for it to finish.
2. **Diagnostics → Hop test**: each row is **up**, or says **Not tested** with a reason. Red rows need a fix. The Oracle row says "Not tested" until the Oracle relay hop is on.
3. **Diagnostics → Leaks**: no FAIL. Run the leak test again after any change.
4. **Home**: the exit address is the one you expect (not your home address, if you use a proxy route).
5. Open a website and check it loads through the route you picked.

## Go back to the previous build
Close Hydroxy, then run:

```powershell
cd "<the repo folder>"
.\Update-Hydroxy.ps1 -Restore
```

This puts back the newest backup. Then start Hydroxy again.

## Notes
- Don't delete `config.json` or the `data` folder. They hold your settings and routes.
- Keep your server keys private. Hydroxy never shows them on screen.
- Full guide: [docs/USER_GUIDE.md](docs/USER_GUIDE.md). Server setup: [docs/SERVER_SETUP.md](docs/SERVER_SETUP.md).
