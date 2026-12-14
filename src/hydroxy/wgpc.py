"""The WireGuard tunnel ("Everywhere" mode): every connection on this computer through your WireGuard gateway.

What state it is in, and turning it on or off. The work is done by tools/pc/hydroxy-wg.ps1 (Windows, through the
administrator prompt with no window) or tools/pc/hydroxy-wg.sh (Linux, through pkexec). Both refuse a config that
is not a full tunnel, keep DNS and IPv6 inside it, and block traffic rather than leak it if the gateway stops.
Reading needs no rights. "On" is only claimed when the tunnel runs and the gateway answers through it.
"""
from __future__ import annotations

import ctypes
import ipaddress
import json
import os
import pkgutil
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from .config import APP_DIR
from .system import CREATE_NO_WINDOW

WINDOWS = sys.platform == "win32"
NAME = "hydroxy"                                   # the tunnel's name (Windows service / Linux interface)
LEGACY = ("doxy-homerelay",)                              # names used before the rename; still recognised
SERVICE = f"WireGuardTunnel${NAME}"
SERVICES = (SERVICE, *(f"WireGuardTunnel${n}" for n in LEGACY))
DEFAULT_GATEWAY = "10.10.0.1"                      # tools/homerelay/setup-wireguard.sh's address for the gateway
GATEWAY = DEFAULT_GATEWAY                          # set from the settings by configure()
LOG = (Path(os.environ.get("USERPROFILE", str(Path.home()))) / "hydroxy-wg.log" if WINDOWS
       else Path("/var/log/hydroxy/hydroxy-wg.log"))
SCRIPT = "hydroxy-wg.ps1" if WINDOWS else "hydroxy-wg.sh"
ROOT_SCRIPT = Path("/usr/libexec/hydroxy/hydroxy-wg.sh")
_NO_SERVICE = 1060
WAIT_S = 150.0          # the script's checks can take over a minute
MEMORY = "homerelay_tunnel.json"


def configure(gateway: str) -> None:
    """The gateway's address inside the tunnel, from the settings. A wrong value keeps the default."""
    global GATEWAY
    try:
        GATEWAY = str(ipaddress.IPv4Address(gateway)) if gateway else DEFAULT_GATEWAY
    except ValueError:
        GATEWAY = DEFAULT_GATEWAY


def root_owned(path: Path, st: os.stat_result) -> bool:
    return stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_uid == 0 and not st.st_mode & 0o022


def script_path(app_dir: Path = APP_DIR) -> Path | None:
    """tools/pc beside the app (or one level up when running from src/); the packed app carries its own copy."""
    if not WINDOWS:
        try:
            if root_owned(ROOT_SCRIPT, ROOT_SCRIPT.stat()):
                return ROOT_SCRIPT
        except OSError:
            pass
    for base in (app_dir, app_dir.parent):
        path = base / "tools" / "pc" / SCRIPT
        if path.is_file():
            return path
    try:
        data = pkgutil.get_data(__package__, SCRIPT)
    except OSError:
        data = None
    if not data:
        return None
    target = app_dir / "data" / "scripts" / SCRIPT
    try:
        if not target.is_file() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if not WINDOWS:
                target.chmod(0o755)
    except OSError:
        return None
    return target


def read(run=subprocess.run, linux: bool | None = None) -> dict:
    """{"state": "on" | "off" | "stopped" | "starting" | "stopping" | "no-homerelay" | "unknown"}. "off" means not installed;
    "stopped" means installed but not running, so nothing is blocked. "no-homerelay": the gateway does not answer.
    Slow (up to 2 s)."""
    linux = (not WINDOWS) if linux is None else linux

    def ask(args: list[str]):
        return run(args, capture_output=True, text=True, timeout=10, creationflags=CREATE_NO_WINDOW)

    try:
        if linux:
            if ask(["ip", "-o", "link", "show", NAME]).returncode != 0:
                return {"state": "off"}
            answered = ask(["ping", "-c", "1", "-W", "2", GATEWAY]).returncode == 0
            return {"state": "on" if answered else "no-homerelay"}
        service = None
        for name in SERVICES:
            service = ask(["sc.exe", "query", name])
            if service.returncode != _NO_SERVICE:
                break
        if service.returncode == _NO_SERVICE:
            return {"state": "off"}
        code = next((line.split(":", 1)[1].split()[0] for line in service.stdout.splitlines()
                     if line.strip().startswith("STATE")), "")
        state = {"1": "stopped", "2": "starting", "3": "stopping", "4": "on"}.get(code, "unknown")
        if service.returncode != 0:
            state = "unknown"
        if state == "on" and "TTL=" not in ask(["ping.exe", "-n", "1", "-w", "1500", GATEWAY]).stdout:
            state = "no-homerelay"
    except (OSError, subprocess.SubprocessError, IndexError):
        state = "unknown"
    return {"state": state}


def launch(command: str, script: Path | None, shell=None, hwnd=None, popen=subprocess.Popen) -> tuple[bool, str]:
    """command: "up" or "down". Windows: one administrator prompt, no window. Linux: pkexec asks for the password."""
    if script is None:
        return False, f"The tunnel script ({SCRIPT}) is missing."
    if script.suffix == ".sh":
        if shutil.which("pkexec") is None and popen is subprocess.Popen:
            return False, "pkexec is not installed, so Hydroxy cannot ask for the administrator password."
        try:
            popen(["pkexec", str(script), command, GATEWAY, str(LOG)], stdin=subprocess.DEVNULL,
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            return False, f"Could not start the tunnel script: {exc}"
        return True, "Type your password when asked. The switch shows the result."
    shell = shell or ctypes.windll.shell32.ShellExecuteW
    params = f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}" {command} -Gateway {GATEWAY} -Elevated'
    if int(shell(hwnd, "runas", "powershell.exe", params, None, 0)) > 32:
        return True, "Answer the Windows prompt. The switch shows the result."
    return False, "Windows did not open the administrator prompt."


def outcome(since: float, log: Path = LOG) -> str:
    """How the script's run that wrote the log after `since` ended: "up", its FAIL line, or "" (not finished)."""
    try:
        if log.stat().st_mtime < since:
            return ""
        lines = log.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ""
    start = max((i for i, line in enumerate(lines) if "start: cmd=" in line), default=0)
    for line in lines[start:]:
        text = line.split(" ", 1)[-1]
        if "FAIL" in text:
            return text
        if text.startswith("UP."):
            return "up"
    return ""


class Tunnel:
    """The switch's memory, owned by the App (screens are thrown away and rebuilt) and saved, so a restart of
    Hydroxy or Windows still knows what it asked for and what it took down."""

    def __init__(self, data_dir, clock=time.time):
        self.path = Path(data_dir) / MEMORY
        self.clock = clock
        self.state: str | None = None       # not read yet
        self.want: str | None = None        # "on" | "off": asked and not yet seen
        self.since = 0.0
        self.took: set[str] = set()         # "vpn", "proxy": to put back once the tunnel is gone
        self.failed_until = 0.0
        self.failed = ""
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.want = saved["want"] if saved["want"] in ("on", "off") else None
            self.since = float(saved["since"])
            self.took = {x for x in saved["took"] if x in ("vpn", "proxy")}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps({"want": self.want, "since": self.since, "took": sorted(self.took)}),
                                 encoding="utf-8")
        except OSError:
            pass

    def ask(self, want: str) -> None:
        self.want, self.since, self.failed_until = want, self.clock(), 0.0
        self.save()

    def busy(self) -> bool:
        """The tunnel is up, on its way, or installed: nothing else may take over the PC's traffic."""
        return self.want == "on" or self.state in ("on", "no-homerelay", "stopped", "starting", "stopping")

    def update(self, state: str, log: Path = LOG) -> str:
        """Take in a fresh reading. Returns a failure to show, or ""."""
        self.state, failure = state, ""
        if self.want == "on":
            # ON only once the script finished its own test: until then it may still remove the tunnel
            result = outcome(self.since - 2.0, log)
            if result == "up" and state in ("on", "no-homerelay"):      # the script is done; a silent gateway shows as such
                self.want = None
            elif (result not in ("", "up") and state in ("off", "stopped")) or self.clock() - self.since > WAIT_S:
                failure = result if result not in ("", "up") else "The WireGuard tunnel did not start."
                self.want, self.failed = None, "DID NOT START"
        elif self.want == "off":
            if state == "off":
                self.want = None
            elif self.clock() - self.since > WAIT_S:
                failure, self.want, self.failed = "The WireGuard tunnel did not stop.", None, "DID NOT STOP"
        if failure:
            self.failed_until = self.clock() + 15.0
        self.save()
        return failure

    def words(self) -> tuple[str, str]:
        """(switch state, words beside it)."""
        if self.want:
            return ("starting", "STARTING") if self.want == "on" else ("stopping", "STOPPING")
        if self.clock() < self.failed_until:
            return "bad", self.failed
        if self.state is None:
            return "starting", "READING..."
        return {"on": ("on", "ON"), "off": ("off", "OFF"), "starting": ("starting", "STARTING"),
                "stopping": ("stopping", "STOPPING"), "no-homerelay": ("bad", "GATEWAY NOT ANSWERING"),
                "stopped": ("bad", "NOT PROTECTED")}.get(self.state, ("bad", "PROBLEM"))
