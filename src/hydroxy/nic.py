"""NIC on Windows with Hydroxy's TUN service: the TUN adapter captures every connection and the core sends all of it
through its own WireGuard connection to the gateway. The core stays in the path, so per-app view and block rules
keep working, and the service's firewall rules block everything that is not the tunnel (outbound and inbound).

Without the service (Linux, or Windows without it) NIC is the plain WireGuard adapter instead (wgpc.py).

This module only builds the service's settings from your WireGuard hop and writes the key files the service
stores; the service itself checks them again, shows the change and asks for a typed confirmation.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import tempfile
from pathlib import Path

from . import hops, tunservice, wireguard

SETTINGS = tunservice.EXE.parent / "settings.json"
KEY = "gateway.key"
PSK = "gateway.psk"


def _name(text: str) -> str:
    """A server name the service accepts (letters, digits, space, - _ .)."""
    clean = re.sub(r"[^A-Za-z0-9 ._-]", "-", text).strip() or "Gateway"
    return clean[:40]


def gateway_hop(data: dict, gateway_host: str = "") -> dict | None:
    """The WireGuard hop that is your gateway: the one at gateway_host, else the first WireGuard hop that is
    reached directly from this PC."""
    wg = [h for h in data.get("hops", []) if h.get("protocol") == "wireguard" and not h.get("detour")]
    for hop in wg:
        if gateway_host and hop.get("server") == gateway_host:
            return hop
    return wg[0] if wg else None


def tun_settings(hop: dict, block_rules: list[str] | None = None) -> dict:
    """The service's settings for NIC: one WireGuard server, no direct programs, no home-network exceptions, and
    your block list. Every connection goes through the tunnel, or is blocked."""
    ip = str(ipaddress.ip_interface(str(hop["ip"]).split(",")[0].strip()).ip)
    server = {"name": _name(hop["name"]), "type": "wireguard", "server": hop["server"], "port": int(hop["port"]),
              "ip": ip, "public_key": hop["public_key"], "private_key_file": KEY}
    if hop.get("preshared_key_protected"):
        server["preshared_key_file"] = PSK
    if hop.get("mtu"):
        server["mtu"] = max(1280, min(1500, int(hop["mtu"])))
    return {"version": 1, "route": server["name"], "servers": [server], "direct_programs": [], "home_cidrs": [],
            "block_rules": list(block_rules or [])}


def in_place(wanted: dict, path: Path = SETTINGS) -> bool:
    """True when the service already has these settings (then NIC only needs a start, no prompt)."""
    try:
        return json.loads(path.read_text(encoding="utf-8")) == wanted
    except (OSError, ValueError):
        return False


def write_proposal(hop: dict, folder: Path, unseal=None, block_rules: list[str] | None = None) -> tuple[Path, dict[str, Path]]:
    """The settings file and the key files for the service's apply step, in a private temporary folder.
    Returns (settings path, {key name: file}). Call forget() once the service has taken them."""
    unseal = unseal or wireguard.unprotect
    folder.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="nic-", dir=folder))
    proposal = work / "settings.json"
    proposal.write_text(json.dumps(tun_settings(hop, block_rules), indent=2), encoding="utf-8")
    keys = {KEY: work / KEY}
    keys[KEY].write_text(unseal(hop["private_key_protected"]) + "\n", encoding="utf-8")
    if hop.get("preshared_key_protected"):
        keys[PSK] = work / PSK
        keys[PSK].write_text(unseal(hop["preshared_key_protected"]) + "\n", encoding="utf-8")
    return proposal, keys


def forget(proposal: Path) -> list[Path]:
    """Remove the temporary settings and key files."""
    folder = proposal.parent
    left: list[Path] = []
    for item in folder.glob("*"):
        try:
            item.write_bytes(b"\0" * 64)
            item.unlink()
        except OSError:
            left.append(item)
    try:
        folder.rmdir()
    except OSError:
        pass
    return left


def available() -> bool:
    """The TUN service can carry NIC (the service from before the rename cannot: it has no WireGuard)."""
    return os.name == "nt" and tunservice.installed() and not tunservice.LEGACY


def route_is_wireguard(path: Path = SETTINGS) -> bool:
    """The service's route is a WireGuard server (so TUN on = NIC on)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return any(s.get("name") == data.get("route") and s.get("type") == "wireguard" for s in data["servers"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def state(read_tun=None, read_wg=None, path: Path = SETTINGS) -> str:
    """NIC's state in the WireGuard tunnel's words: "on" | "off" | "starting" | "stopping" | "no-homerelay" | "unknown"."""
    from . import wgpc
    if available() or read_tun is not None:
        # the plain WireGuard adapter may be the one that is up (switched on before the service existed)
        plain = (read_wg or (wgpc.read if wgpc.script_path() is not None else (lambda: {"state": "off"})))()["state"]
        if plain not in ("off", "unknown"):
            return plain
        tun = (read_tun or tunservice.read)()["state"]
        if tun in ("off", "not-installed"):
            return "off"
        if not route_is_wireguard(path):
            return "off"                     # TUN is on, but over another route: not NIC
        return {"on": "on", "starting": "starting", "stopping": "stopping",
                "route-down": "no-homerelay", "core-down": "no-homerelay"}.get(tun, "unknown")
    return (read_wg or wgpc.read)()["state"]
