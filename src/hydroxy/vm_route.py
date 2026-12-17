"""VM route: let z's pentest VM (KaliVM, VirtualBox) ride whatever route Hydroxy's host is on.

One switch, mirrors the host's own NIC/Everywhere on-off state - it does not pick its own route, and
it needs no elevation, no new network interface and no change to the installed TUN service.

Why this is enough, from Hydroxy's own documentation (modes.py NIC_TIP): "it captures every
connection on this computer: every app, VMs on NAT, DNS and IPv6" and "bridged VMs are cut off while
it is on." KaliVM's nic1 is already plain NAT - while NIC/Everywhere is on, its traffic is already
inside the same kill-switched tunnel as everything else on this computer, by a mechanism this project
already builds, tests and trusts. Nothing here duplicates that.

So "VM on" is simply: nic1's cable plugged in (`cableconnected1`), kept on plain NAT - captured by
whatever the host's route already is. "VM off" is the cable unplugged: the VM has no network at all,
which is the one setting that can never leak regardless of what the host is doing. There is no
"half-off" state where the VM has its own, unprotected route.

Toggling is `controlvm setlinkstate1` on a running VM and `modifyvm --cableconnected1` on a stopped one; no VM
restart and no admin rights.
"""
from __future__ import annotations

import subprocess

VM_NAME = "KaliVM"
_VBOX_CANDIDATES = (
    "VBoxManage",
    r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe",
)


class VmRouteError(RuntimeError):
    pass


def _vbox_path() -> str:
    import os
    import shutil
    for candidate in _VBOX_CANDIDATES:
        found = shutil.which(candidate) if candidate == "VBoxManage" else candidate
        if found and (os.path.basename(candidate) == candidate or os.path.isfile(found)):
            return found
    raise VmRouteError("VirtualBox (VBoxManage) was not found.")


def _run(args: list[str], timeout: int = 30) -> str:
    exe = _vbox_path()
    try:
        # pythonw has no console; without the flag each call opens a window.
        proc = subprocess.run([exe] + args, capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise VmRouteError(f"VBoxManage timed out: {' '.join(args)}") from exc
    except OSError as exc:
        raise VmRouteError(f"Could not start VBoxManage: {exc}") from exc
    if proc.returncode != 0:
        raise VmRouteError((proc.stderr or proc.stdout or f"VBoxManage exited {proc.returncode}").strip())
    return proc.stdout


def available() -> bool:
    """False hides the switch entirely (same pattern as nic.available() at home.py:934). Also false
    if nic1 is not plain NAT: this module only ever toggles a NAT link, never a bridged or host-only
    one, so a VM set up some other way is left alone rather than guessed at.
    """
    try:
        info = _run(["showvminfo", VM_NAME, "--machinereadable"])
    except VmRouteError:
        return False
    fields = dict(line.split("=", 1) for line in info.splitlines() if "=" in line)
    return fields.get("nic1", "").strip('"') == "nat"


def status() -> str:
    """'on' | 'off' | 'unavailable'."""
    try:
        info = _run(["showvminfo", VM_NAME, "--machinereadable"])
    except VmRouteError:
        return "unavailable"
    fields = dict(line.split("=", 1) for line in info.splitlines() if "=" in line)
    if fields.get("nic1", "").strip('"') != "nat":
        return "unavailable"
    return "on" if fields.get("cableconnected1", "").strip('"') == "on" else "off"


def _set_link(state: str) -> None:
    """controlvm only works on a running VM; a stopped one needs modifyvm."""
    info = _run(["showvminfo", VM_NAME, "--machinereadable"])
    vm_state = next((l.split("=", 1)[1].strip('"') for l in info.splitlines() if l.startswith("VMState=")), "")
    if vm_state in ("running", "paused"):
        _run(["controlvm", VM_NAME, "setlinkstate1", state])
    else:
        _run(["modifyvm", VM_NAME, "--cableconnected1", state])


def turn_on() -> None:
    if available():
        _set_link("on")


def turn_off() -> None:
    if available():
        _set_link("off")
