"""Startup cleanup: close an older Doxy window and a core that Doxy left running.

A process counts as Doxy's only if:
- window: it is python or pythonw running `-m proxy_gui` (and is not this process);
- core: it is the core program started with the config file in Doxy's own folder.
Clash Verge's core uses its own config file, so it never matches.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .system import CREATE_NO_WINDOW

_APP = re.compile(r'(\s-m\s+proxy_gui|[\\/ "](droxy|doxy)\.pyzw"?)(\s|$)', re.IGNORECASE)   # both names: an old copy may still be open
# Fixed command: nothing from the config or the user is placed inside it.
_LIST = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "Get-CimInstance Win32_Process | Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"]


@dataclass
class Cleanup:
    message: str
    core_was_running: bool


def list_processes(names: set[str]) -> list[dict]:
    result = subprocess.run(_LIST, capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=30, shell=False, creationflags=CREATE_NO_WINDOW)
    rows = json.loads(result.stdout or "[]")
    rows = rows if isinstance(rows, list) else [rows]
    return [{"pid": r["ProcessId"], "name": r["Name"], "cmd": r.get("CommandLine") or ""}
            for r in rows if str(r.get("Name", "")).lower() in names]


def find_leftovers(procs: list[dict], own_pids: set[int], core_name: str, cfg_file: Path) -> tuple[list[int], list[int]]:
    """Return (older Doxy window pids, leftover Doxy core pids). Pure function."""
    wanted = str(cfg_file).lower()
    apps, cores = [], []
    for p in procs:
        name, cmd = p["name"].lower(), p["cmd"]
        if p["pid"] in own_pids:
            continue
        if name in ("python.exe", "pythonw.exe") and _APP.search(cmd):
            apps.append(p["pid"])
        elif name == core_name.lower() and wanted in cmd.lower().replace('"', ""):
            cores.append(p["pid"])
    return apps, cores


def _kill(pid: int) -> None:
    os.kill(pid, signal.SIGTERM)  # on Windows this ends exactly this process id


def clean_up(core_name: str, cfg_file: Path, own_pids: set[int] | None = None,
             lister=list_processes, kill=_kill) -> Cleanup:
    own = own_pids if own_pids is not None else {os.getpid(), os.getppid()}
    procs = lister({"python.exe", "pythonw.exe", core_name.lower()})
    apps, cores = find_leftovers(procs, own, core_name, cfg_file)
    stopped, failed = [], []
    # Window first: an older window would restart its core if the core went first.
    targets = [("older Doxy window", p) for p in apps] + [("older Doxy core", p) for p in cores]
    for kind, pid in targets:
        try:
            kill(pid)
            stopped.append(f"{kind} (process {pid})")
        except OSError:
            failed.append(f"{kind} (process {pid})")
    if stopped:
        time.sleep(0.5)  # let Windows release the port
    parts = []
    if stopped:
        parts.append("Stopped " + ", ".join(stopped) + ".")
    if failed:
        parts.append("Could not stop " + ", ".join(failed) + ".")
    return Cleanup(" ".join(parts), bool(cores) and not failed)
