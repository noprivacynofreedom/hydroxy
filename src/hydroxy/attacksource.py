"""Attack source: which identity and path this PC's pentest traffic goes out with.

One setting, not several switches to keep in sync by hand. Four modes:
- "home": the host PC itself, whatever its current NIC/proxy choice already is. No VM involved.
- "vm": the Kali VM, mirroring the host's own route (vm_route.turn_on()) - same chain the host
  uses, nothing special wired about identity.
- "vm_proxy_chain": the VM, with the host's NIC/Everywhere full tunnel confirmed already on. This
  mode refuses rather than silently starting NIC itself: NIC's own setup needs a one-time Windows
  elevation only a person can click through (see nic.py); this module never does that for you.
- "vm_proxy_chain_spoofed": vm_proxy_chain, plus a named persona applied inside the VM through
  Parrhesia's own pentest tool server (tools/redteam/persona.py) - MAC, hostname, timezone, locale
  and browser User-Agent, all at once, the same values every time that persona's name is used.

This module only talks to Parrhesia over its local HTTP API (127.0.0.1:8888 by default). It does
not import, duplicate, or change anything in tools/redteam - Parrhesia's own tools, registry and
jobs stay exactly as they are; this is an outside caller of their existing /atlas/persona* routes.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import nic, vm_route

MODES = ("home", "vm", "vm_proxy_chain", "vm_proxy_chain_spoofed")
DEFAULT_REDTEAM_URL = "http://127.0.0.1:8888"


class AttackSourceError(RuntimeError):
    pass


def _get(url: str, path: str, timeout: float = 10) -> dict:
    try:
        with urllib.request.urlopen(url.rstrip("/") + path, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, ValueError, OSError) as exc:
        raise AttackSourceError(f"Could not reach Parrhesia's pentest server at {url}: {exc}") from exc


def _post(url: str, path: str, payload: dict, timeout: float = 30) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + path, data=data, method="POST",
                                  headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except (urllib.error.URLError, ValueError, OSError) as exc:
        raise AttackSourceError(f"Could not reach Parrhesia's pentest server at {url}: {exc}") from exc


def personas(redteam_url: str = DEFAULT_REDTEAM_URL) -> list[str]:
    """The named, reproducible identity sets Parrhesia's own persona.PERSONAS offers right now."""
    return sorted(_get(redteam_url, "/atlas/persona").get("personas", []))


def current() -> str:
    """Best-guess of which mode is already in effect, from what can be read without changing
    anything. Cannot tell "vm" apart from "vm_proxy_chain[_spoofed]" without asking Parrhesia
    which persona (if any) it last applied - that's a job-history question, not a state one."""
    return "vm" if vm_route.status() == "on" else "home"


def set_mode(mode: str, *, persona: str | None = None, redteam_url: str = DEFAULT_REDTEAM_URL) -> dict:
    """Switch the attack source. Raises AttackSourceError for anything this module cannot safely
    do on its own (NIC needs the person's own Windows elevation; it is never started here)."""
    if mode not in MODES:
        raise AttackSourceError(f"Unknown attack source {mode!r}. Known: {', '.join(MODES)}")
    if mode == "home":
        if vm_route.status() == "on":
            vm_route.turn_off()
        return {"mode": mode, "vm": "off"}
    if mode == "vm":
        vm_route.turn_on()
        return {"mode": mode, "vm": vm_route.status()}
    # vm_proxy_chain and vm_proxy_chain_spoofed both need NIC confirmed on first
    if not nic.available():
        raise AttackSourceError(
            "NIC/Everywhere isn't available on this PC, so there is no full proxy chain to put the "
            "VM behind. Set up NIC first (Overview tab)."
        )
    state = nic.state()
    if state != "on":
        raise AttackSourceError(
            f"NIC/Everywhere is {state!r}, not on. Turn NIC on yourself first (it needs a one-time "
            "Windows elevation this module never does on its own), then pick this mode again."
        )
    vm_route.turn_on()
    result = {"mode": mode, "vm": vm_route.status(), "nic": state}
    if mode == "vm_proxy_chain_spoofed":
        if not persona:
            raise AttackSourceError("vm_proxy_chain_spoofed needs a persona name - see personas().")
        result["persona"] = _post(redteam_url, "/atlas/persona/apply", {"name": persona, "operator": "hydroxy"})
    return result
