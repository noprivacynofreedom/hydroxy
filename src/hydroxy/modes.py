"""How this computer connects: Split (proxy), VPN only, Stacked (proxy + VPN), or Off.

"Proxy" means Hydroxy's core is running and the Windows system proxy points at it.
The plan and the current state are pure functions, so both can be tested.
"""
from __future__ import annotations

from .system import OS

MODES = {"proxy": "Split", "vpn": "VPN only", "both": "Split + VPN app", "off": "Off"}

# The three everyday modes on the Overview. Everywhere is the full WireGuard tunnel (wgpc.py); Split and Off are
# the "proxy" and "off" modes below.
PRIMARY = {"everywhere": "Everywhere", "split": "Split", "off": "Off"}
PRIMARY_ABOUT = {
    "everywhere": "Everywhere: routes every connection on this computer (every app, DNS and IPv6) through your "
                  "WireGuard tunnel and the whole route. If the tunnel drops, traffic is blocked, not leaked.",
    "split": f"Split: apps that use the {OS} system proxy go through your route; your rules send some sites "
             "the normal way. Apps that ignore the proxy use your normal connection.",
    "off": "Off: nothing is routed. This computer connects normally.",
}
NIC_ABOUT = ("NIC: a WireGuard network adapter. ON = every connection on this computer is encrypted with WireGuard "
             "to your gateway and goes on down your chain. If the gateway stops answering, traffic is blocked, "
             "not leaked.")
NIC_SHORT = "ON: every connection goes through WireGuard to your gateway, or is blocked. Hover NIC for details."
STRICT_TIP = ("Strict mode: TUN (proxy route) with no program exceptions and the System proxy off, so nothing skips "
              "the tunnel. When it comes on, Hydroxy runs the UDP leak test once by itself.")
NIC_TIP = ("NIC (network interface) = a virtual network adapter, the WireGuard tunnel itself.\n"
           "While it is ON it captures every connection on this computer: every app, VMs on NAT, DNS and IPv6, "
           "inbound and outbound. Each packet is encrypted with WireGuard and sent to your gateway; the gateway "
           "sends it on down your chain (relay, VPN exit). Nothing goes around it: a kill switch blocks anything "
           "that is not in the tunnel, and bridged VMs are cut off while it is on.\n"
           "A tunnel cannot stop an app sending data inside it (telemetry still goes, just through your chain).")
VM_ROUTE_TIP = ("VM: KaliVM's own network cable, plugged in or not. Nothing else - no new adapter, no new route.\n"
                "On: the VM's plain NAT link is live, so it rides whatever this computer's own route already is "
                "(if NIC/Everywhere is on, the VM is inside that same tunnel and kill switch, same as any other "
                "program on this computer; if NIC is off, the VM goes out same as everything else does).\n"
                "Off: the cable is unplugged. The VM has no network at all - never a route of its own, never a way "
                "to leak around whatever this computer is doing.")
APP_TUN_TIP = ("TUN (proxy route): Hydroxy's TUN service. Its virtual adapter captures every program and hands it to "
               "Hydroxy's core, which sends it over the route chosen in the TUN settings (SOCKS5, HTTP or SSH proxy "
               "links). It does not use WireGuard by itself. Use NIC for the WireGuard tunnel.")
ADVANCED_ON = "An advanced mode is on (see Advanced modes)."
ADVANCED_ABOUT = ("TUN (proxy route): Hydroxy's TUN service on another route (SOCKS5, HTTP or SSH proxy link), not "
                  "WireGuard; NIC uses the same service with WireGuard. Strict mode: TUN with no exceptions. With the "
                  "VPN app set up: VPN only (the VPN app alone) and Split + VPN app.")

ABOUT = {
    "proxy": f"Split: apps that use the {OS} proxy go through Hydroxy and your route; rules send some sites the normal way.",
    "vpn": f"The {OS} proxy is off, so this PC's traffic goes through the VPN. Hydroxy's route is not used.",
    "both": "Split + VPN app: the VPN and your proxy route run together as one line, This PC > your route > VPN "
            f"> internet. Apps that use the {OS} proxy follow that line; the PC's VPN covers everything else.",
    "off": "Neither. This PC connects normally.",
}

STEP_WORDS = {
    "core_start": "Start Hydroxy's core",
    "proxy_on": f"Turn the {OS} system proxy on (pointing at Hydroxy)",
    "proxy_off": f"Turn the {OS} system proxy off",
    "vpn_connect": "Connect the VPN",
    "vpn_disconnect": "Disconnect the VPN",
}


def current(core_running: bool, proxy_ours: bool, vpn_status: str | None) -> str:
    """The mode really in effect now. "" while it cannot be told."""
    if vpn_status not in ("connected", "disconnected"):
        return ""
    proxied = core_running and proxy_ours
    if vpn_status == "connected":
        return "both" if proxied else "vpn"
    return "proxy" if proxied else "off"


def plan(mode: str, core_running: bool, proxy_ours: bool, vpn_status: str | None) -> list[str]:
    """Steps to reach `mode`. Each new protection comes up before an old one is taken away."""
    if mode not in MODES:
        raise ValueError(f"unknown mode: {mode}")
    wants_proxy = mode in ("proxy", "both")
    wants_vpn = mode in ("vpn", "both")
    connected = vpn_status == "connected"
    steps = []
    if wants_proxy and not core_running:
        steps.append("core_start")
    if wants_vpn and not connected:
        steps.append("vpn_connect")
    if wants_proxy and not proxy_ours:
        steps.append("proxy_on")
    if not wants_proxy and proxy_ours:
        steps.append("proxy_off")
    if not wants_vpn and vpn_status != "disconnected":
        steps.append("vpn_disconnect")
    return steps


def run(steps: list[str], do) -> tuple[bool, str]:
    """Run the steps in order. `do(step)` returns (ok, message). Stops at the first failure."""
    done = []
    for step in steps:
        ok, message = do(step)
        if not ok:
            said = f" Done before that: {', '.join(done)}." if done else " Nothing else was changed."
            return False, f"Stopped at '{STEP_WORDS[step]}': {message}{said}"
        done.append(STEP_WORDS[step])
    return True, ""
