"""What an open port on this PC is for, in plain words, and a safe way to limit it.

Each listening port is matched to a known service by program name and port. Ports are grouped by program, so a
hundred lines become a short list. Nothing here changes Windows by itself: limit_script() only builds the
firewall commands, which the app shows first and runs only after a yes, with one administrator prompt.

A "limit" here is a Windows Firewall rule that blocks the port from the internet but leaves it open to your own
home network, so things like casting and printers keep working. Every rule sits in one group, so one command
undoes them all.
"""
from __future__ import annotations

from dataclasses import dataclass

GROUP = "Hydroxy port limits"     # every rule Hydroxy adds is in this firewall group, so one undo removes them all

NORMAL, LIMIT, CLOSE, UNKNOWN = "normal", "limit", "close", "unknown"
VERDICT_WORDS = {
    NORMAL: "Normal: Windows or the app needs it. Safe to leave.",
    LIMIT: "Fine on your home network. Worth blocking from the internet.",
    CLOSE: "Only needed if you use it. Turn it off if you do not.",
    UNKNOWN: "Hydroxy does not know this one. Check what the program is before you change anything.",
}


@dataclass(frozen=True)
class Known:
    what: str
    verdict: str


# (program name, lower case, without .exe) -> what it is. A port of None matches any port of that program.
BY_PROGRAM: dict[tuple[str, int | None], Known] = {
    ("svchost", 135): Known("Windows RPC: lets Windows services talk to each other", NORMAL),
    ("svchost", 3702): Known("WS-Discovery: finds printers and other devices on your network", LIMIT),
    ("svchost", 5353): Known("mDNS: finds devices on your network by name (casting, printers)", LIMIT),
    ("svchost", 5355): Known("LLMNR: old way of finding devices by name on your network", LIMIT),
    ("svchost", 1900): Known("SSDP / UPnP: finds smart TVs, consoles and media devices", LIMIT),
    ("svchost", 5050): Known("Windows Connected Devices Platform: phone link and nearby sharing", LIMIT),
    ("svchost", 5040): Known("Windows Connected Devices Platform: phone link and nearby sharing", LIMIT),
    ("svchost", 7680): Known("Delivery Optimization: shares Windows updates with other PCs "
                             "(turn off in Settings > Windows Update > Delivery Optimization)", LIMIT),
    ("svchost", 3389): Known("Remote Desktop: lets other computers control this PC", CLOSE),
    ("svchost", 500): Known("IPsec key exchange: used by some VPNs", NORMAL),
    ("svchost", 4500): Known("IPsec NAT traversal: used by some VPNs", NORMAL),
    ("svchost", None): Known("a Windows service (svchost hosts many of them)", LIMIT),
    ("system", 445): Known("File and printer sharing (SMB)", CLOSE),
    ("system", 139): Known("Old NetBIOS file sharing", CLOSE),
    ("system", 137): Known("Old NetBIOS name service", CLOSE),
    ("system", 138): Known("Old NetBIOS datagram service", CLOSE),
    ("system", 5357): Known("Network discovery web service (WSD)", LIMIT),
    ("system", None): Known("part of Windows itself (drivers and file sharing)", LIMIT),
    ("lsass", None): Known("Windows sign-in and security service (RPC)", NORMAL),
    ("wininit", None): Known("Windows start-up service (RPC)", NORMAL),
    ("services", None): Known("Windows service manager (RPC)", NORMAL),
    ("spoolsv", None): Known("Print spooler (RPC): printing", NORMAL),
    ("vmms", 2179): Known("Hyper-V: connects to your virtual machines' screens", LIMIT),
    ("vmms", None): Known("Hyper-V virtual machine manager", LIMIT),
    ("vmcompute", None): Known("Hyper-V containers and WSL", LIMIT),
    ("wslhost", None): Known("WSL (Linux on Windows)", LIMIT),
    ("spotify", 5353): Known("Spotify: finds speakers and devices for Spotify Connect", LIMIT),
    ("spotify", 57621): Known("Spotify: Spotify Connect between your own devices", LIMIT),
    ("spotify", None): Known("Spotify: local playback and Spotify Connect", LIMIT),
    ("steam", 27036): Known("Steam: Remote Play and local game transfer", LIMIT),
    ("steam", 27040): Known("Steam: local game transfer", LIMIT),
    ("steam", None): Known("Steam: game networking and Remote Play", LIMIT),
    ("steamwebhelper", None): Known("Steam's built-in browser", LIMIT),
    ("discord", None): Known("Discord: voice and local app connections", LIMIT),
    ("chrome", 5353): Known("Chrome: finds Chromecasts and devices on your network", LIMIT),
    ("msedge", 5353): Known("Edge: finds casting devices on your network", LIMIT),
    ("firefox", None): Known("Firefox", LIMIT),
    ("mihomo", None): Known("Hydroxy's core: should listen on this PC only", LIMIT),
    ("verge-mihomo", None): Known("Clash Verge's core", LIMIT),
    ("tailscaled", None): Known("Tailscale: your private device network", NORMAL),
    ("mullvad-daemon", None): Known("Mullvad VPN service", NORMAL),
    ("sshd", None): Known("SSH server: lets other computers log in to this PC", CLOSE),
    ("virtualbox", None): Known("VirtualBox", LIMIT),
    ("vboxheadless", None): Known("VirtualBox virtual machine", LIMIT),
    ("nvcontainer", None): Known("NVIDIA services (GeForce Experience, streaming)", LIMIT),
    ("nvidia share", None): Known("NVIDIA Share / ShadowPlay", LIMIT),
    ("onedrive", None): Known("OneDrive sync", LIMIT),
    ("jhi_service", None): Known("Intel Dynamic Application Loader", NORMAL),
    ("python", None): Known("a Python program (a script you run, or a developer tool)", UNKNOWN),
    ("pythonw", None): Known("a Python program (Hydroxy itself, or another script)", UNKNOWN),
    ("node", None): Known("a Node.js program (a developer tool or local server)", UNKNOWN),
}


def _program(name: str) -> str:
    base = (name or "").strip().lower()
    return base[:-4] if base.endswith(".exe") else base


def describe(process: str, port: int) -> Known:
    program = _program(process)
    return BY_PROGRAM.get((program, port)) or BY_PROGRAM.get((program, None)) or Known(
        "a program Hydroxy does not know", UNKNOWN)


def short(process: str, port: int) -> str:
    """A port's own name in a word or two (mDNS, SMB...), or "" when only the program is known."""
    known = BY_PROGRAM.get((_program(process), port))
    if not known:
        return ""
    words = known.what.split(":")[0]
    return words if len(words) <= 32 else ""


@dataclass
class Group:
    program: str
    ports: list[tuple[int, str]]   # (port, protocol)
    open_wide: list[tuple[int, str]]   # the ones reachable beyond this PC
    what: str
    verdict: str


def grouped(rows: list[dict]) -> list[Group]:
    """One entry per program, the riskiest first, then by how many ports are open beyond this PC."""
    by: dict[str, Group] = {}
    rank = {CLOSE: 0, UNKNOWN: 1, LIMIT: 2, NORMAL: 3}
    for row in rows:
        name = row.get("process") or "unknown"
        info = describe(name, row["port"])
        g = by.setdefault(name, Group(name, [], [], info.what, info.verdict))
        g.ports.append((row["port"], row["proto"]))
        if row.get("flagged"):
            g.open_wide.append((row["port"], row["proto"]))
        if rank[info.verdict] < rank[g.verdict]:      # the program's worst port sets its verdict
            g.verdict = info.verdict
        if info.what != g.what:                      # ports that do different jobs: say what the program is
            general = BY_PROGRAM.get((_program(name), None))
            g.what = general.what if general else g.what
    out = list(by.values())
    for g in out:
        g.ports = sorted(set(g.ports))
        g.open_wide = sorted(set(g.open_wide))
    return sorted(out, key=lambda g: (not g.open_wide, rank[g.verdict], -len(g.open_wide), g.program.lower()))


def _rule(port: int, proto: str, program: str) -> str:
    name = f"Hydroxy: block {proto} {port} ({program}) from the internet"
    return (f"New-NetFirewallRule -DisplayName '{name}' -Group '{GROUP}' -Direction Inbound -Action Block "
            f"-Protocol {proto} -LocalPort {port} -RemoteAddress Internet | Out-Null")


def limit_script(groups: list[Group]) -> list[str]:
    """Firewall commands that block the given programs' wide-open ports from the internet. Home network still works."""
    lines = []
    for g in groups:
        for port, proto in g.open_wide:
            if proto in ("TCP", "UDP") and 0 < port < 65536:
                safe = "".join(ch for ch in g.program if ch.isalnum() or ch in " ._-")[:40]
                lines.append(_rule(port, proto, safe))
    return lines


def undo_script() -> list[str]:
    return [f"Remove-NetFirewallRule -Group '{GROUP}' -ErrorAction SilentlyContinue"]
