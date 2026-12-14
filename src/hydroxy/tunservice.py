"""Hydroxy's own TUN service (tun/ in the repo): what state it is in, turning it on, and turning it off.

Nothing here changes the service's rights. State comes from a read-only snapshot file the service writes once a
second. "On" is only ever claimed while that file is fresh and says the tunnel adapter is up; an old file means
the state is unknown (the service may have stopped, and blocking may still be in place). Turning on asks the
service manager to start it (the owner is allowed to). Turning off needs the Windows administrator prompt.
"""
import ctypes
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from .config import APP_DIR

_NEW = ("hydroxy-tun", Path(r"C:\ProgramData\Hydroxy\snapshot.json"), Path(r"C:\Program Files\Hydroxy\hydroxy-tun.exe"))
_OLD = ("droxy-tun", Path(r"C:\ProgramData\Droxy\snapshot.json"), Path(r"C:\Program Files\Droxy\droxy-tun.exe"))
# The service from before the rename keeps working until the new one is installed (its install removes the old).
LEGACY = not _NEW[2].is_file() and _OLD[2].is_file()
SERVICE, SNAPSHOT, EXE = _OLD if LEGACY else _NEW
FRESH_S = 3.0
NO_WINDOW = 0x08000000

WORDS = {"not-installed": "Not set up", "off": "Off", "starting": "Starting", "on": "On", "core-down": "Core down",
         "error": "Problem", "unknown": "Unknown", "stopping": "Stopping", "route-down": "Route down"}
PROBLEMS = ("core-down", "route-down", "error", "unknown")
NUMBERS = ("active", "tcp", "udp", "down_total", "up_total", "down_rate", "up_rate")


def bundled(app_dir: Path = APP_DIR) -> Path | None:
    """The service build that came with this Hydroxy (tun/dist beside the app, or one level up from src/)."""
    for base in (app_dir, app_dir.parent):
        path = base / "tun" / "dist" / "hydroxy-tun.release.exe"
        if path.is_file():
            return path
    return None


def _sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def needs_update(exe: Path = EXE, build: Path | None = None) -> bool:
    """The installed service is older than the build that came with this Hydroxy."""
    build = build if build is not None else bundled()
    try:
        return build is not None and exe.is_file() and _sha256(exe) != _sha256(build)
    except OSError:
        return False


def manage_in_console(action: str, build: Path | None = None, popen=subprocess.Popen) -> tuple[bool, str]:
    """Run tun/manage.ps1 in its own PowerShell window. It asks for administrator rights itself and shows what it does."""
    if action not in ("install", "update"):
        raise ValueError(action)
    build = build if build is not None else bundled()
    if build is None:
        return False, "This copy of Hydroxy has no TUN service build (tun/dist/hydroxy-tun.release.exe)."
    script = build.parent.parent / "manage.ps1"
    if not script.is_file():
        return False, f"{script} is missing."
    try:
        popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-File", str(script),
               "-Action", action], creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
              cwd=os.environ.get("USERPROFILE"))
    except OSError as exc:
        return False, f"Could not open PowerShell: {exc}"
    return True, "A PowerShell window opened. Answer the Windows prompts there."


def installed(exe: Path = EXE) -> bool:
    return exe.is_file()


def read(now: float | None = None, path: Path = SNAPSHOT, exe: Path = EXE) -> dict:
    """{"state", "detail", "route", "age"}. state is one of WORDS' keys."""
    now = time.time() if now is None else now
    if not installed(exe):
        return {"state": "not-installed", "detail": "", "route": "", "age": 0.0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        age = now - float(data["time"])
        state, route, detail = str(data["state"]), str(data.get("route", "")), str(data.get("detail", ""))
    except FileNotFoundError:
        return {"state": "off", "detail": "", "route": "", "age": 0.0}      # installed, never started
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "unknown", "detail": "The service's status file cannot be read. It may be running and blocking.",
                "route": "", "age": 0.0}
    if age < -2.0:                                  # dated in the future: not a trustworthy answer
        return {"state": "unknown", "detail": "The service's status file has a wrong time.", "route": route, "age": age}
    age = max(0.0, age)
    if state not in WORDS:
        state = "unknown"
    if state == "off":
        return {"state": "off", "detail": detail, "route": route, "age": age}
    if age > FRESH_S:
        return {"state": "unknown", "age": age, "route": route,
                "detail": f"No fresh answer from the service (its last words: {WORDS[state]}"
                          + (f", {detail}" if detail else "") + "). It may have stopped; blocking may still be in place."}
    if state == "on" and not data.get("adapter_up"):
        state = "starting"
    result = {"state": state, "detail": detail, "route": route, "age": age}
    if data.get("controller") == "ok":              # numbers only when the core's own counters answered
        for key in NUMBERS:
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                result[key] = value
    return result


def start(run=subprocess.run) -> tuple[bool, str]:
    """Ask the service manager to start the service. A list of arguments: no shell is involved."""
    try:
        done = run(["sc.exe", "start", SERVICE], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"Could not ask Windows to start it: {error}"
    text = (done.stdout or "").strip().splitlines()
    if done.returncode == 0:
        return True, "Starting NIC. It shows ON once the adapter is up and the gateway answers."
    if done.returncode == 1056:
        return True, "It is already running."
    return False, next((line.strip() for line in text if line.strip()), f"Windows refused (code {done.returncode}).")


def _foreground(hwnd) -> None:
    """Bring Hydroxy to the front first, so the Windows administrator prompt opens in focus above it, not behind."""
    if hwnd:
        try:
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except (AttributeError, OSError):
            pass


def apply_elevated(proposal: Path, shell=None, hwnd=None, keys: dict | None = None) -> tuple[bool, str]:
    """Save new settings: the installed program, through the Windows administrator prompt. It shows the difference
    and waits for a typed confirmation. The path is quoted and may not contain a quote. `keys`: {name: file} of
    WireGuard key files for the service to store (never shown)."""
    paths = [str(proposal), *(str(p) for p in (keys or {}).values())]
    if any('"' in p for p in paths) or any(not re.fullmatch(r"[A-Za-z0-9._-]+", n) for n in (keys or {})):
        return False, "The proposal path has a character that is not allowed."
    shell = shell or ctypes.windll.shell32.ShellExecuteW
    _foreground(hwnd)
    extra = "".join(f' --key "{name}={path}"' for name, path in (keys or {}).items())
    result = shell(hwnd, "runas", str(EXE), f'apply --file "{proposal}"{extra}', None, 1)
    if int(result) > 32:
        return True, "Answer the Windows prompt, read the difference it shows, and type the confirmation."
    return False, "Windows did not open the administrator prompt."


def stop_elevated(shell=None, hwnd=None) -> tuple[bool, str]:
    """TUN off: the installed program, started through the Windows administrator prompt."""
    shell = shell or ctypes.windll.shell32.ShellExecuteW
    _foreground(hwnd)
    result = shell(hwnd, "runas", str(EXE), "stop", None, 1)
    if int(result) > 32:
        return True, "Answer the Windows prompt to turn TUN off."
    return False, "Windows did not open the administrator prompt."


def knows_allow_pc(exe: Path | None = None) -> bool:
    """An older service prints its usage line and closes, which would leave the PC blocked."""
    try:
        return b"allow-pc" in (exe or EXE).read_bytes()
    except OSError:
        return False


def allow_pc_elevated(shell=None, hwnd=None) -> tuple[bool, str]:
    """Allow this PC only: the installed program stops the service and removes Hydroxy's blocking rules, through the
    Windows administrator prompt. The tunnel settings are kept. Nothing else is run."""
    if not knows_allow_pc():
        return stop_elevated(shell, hwnd)
    shell = shell or ctypes.windll.shell32.ShellExecuteW
    _foreground(hwnd)
    result = shell(hwnd, "runas", str(EXE), "allow-pc", None, 1)
    if int(result) > 32:
        return True, "Answer the Windows prompt. The state shows whether the blocking rules are gone."
    return False, "Windows did not open the administrator prompt."
