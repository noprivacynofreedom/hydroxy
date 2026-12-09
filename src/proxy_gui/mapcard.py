"""The small info card on the 3D map: click a machine, then its "i" icon.

Privacy first: the card leads with how the traffic is protected going in and coming out of this step, and whether
this step can open it (the "hole"). Names, addresses and live values stay hidden until you press [REVEAL], and are
hidden again when you pick another step or leave the tab. Pure functions here; scene.py draws them.
"""
from __future__ import annotations

from .api import human_bytes

LOCK_WORDS = {"locked": "encrypted", "open": "CAN BE SEEN", "plain": "UNENCRYPTED NOW", "unknown": "not proven",
              "local": "stays on this PC", "": "-"}
ROLE = {"pc": "this computer", "core": "Doxy on this PC", "hop": "proxy server / hop", "net": "the internet",
        "vpn": "VPN server"}
CARD = {"stage": "#07070B", "body": "#141118", "header": "#181220", "line": "#3A1F4F", "accent": "#A855F7",
        "text": "#EEEEEE", "muted": "#AAAAAA", "ok": "#6FD1A6", "bad": "#EF4444", "warn": "#E0A552"}


def _first_line(text: str) -> str:
    return text.split("\n")[0].strip().lower() if text else ""


def side(link) -> str:
    if link is None:
        return "-"
    words = LOCK_WORDS.get(link.lock, link.lock or "-")
    tag = _first_line(link.tag)
    return f"{words}" + (f" ({tag})" if tag else "")


def seal(node, inbound, outbound) -> tuple[str, str]:
    """("ok" | "warn" | "bad", words) for whether this step keeps the traffic sealed."""
    if node.kind == "net":
        return "warn", "exit: past here only the site's own HTTPS protects you"
    if node.kind in ("pc", "core"):
        return "ok", "your own computer"
    locks = [link.lock for link in (inbound, outbound) if link is not None]
    if "plain" in locks:
        return "bad", "HOLE: unencrypted traffic passes this step"
    if "open" in locks:
        return "bad", "HOLE: traffic can be read on one side of this step"
    if inbound is not None and inbound.lock == "locked" and outbound is not None and outbound.lock == "locked":
        if node.kind == "hop":
            return "warn", "sealed on both sides, but a proxy server opens one layer to forward it"
        return "ok", "sealed in and out"
    return "warn", "not proven: nothing here can test this step"


def rows(key: str, nodes: list, links: list) -> tuple[str, str, list[tuple[str, str, bool, str]]]:
    """(header, badge colour level, rows). Each row: (label, value, secret, level)."""
    node = next((n for n in nodes if n.key == key), None)
    if node is None:
        return "", "warn", []
    def pick(found):
        main = [k for k in found if k.lane not in ("direct", "bypass")]
        return (main or found or [None])[0]
    inbound = pick([k for k in links if k.b == key])
    outbound = pick([k for k in links if k.a == key])
    level, sealed = seal(node, inbound, outbound)
    index = [n.key for n in nodes].index(key) + 1
    header = f"{index:02d} // {'LEAK' if level == 'bad' else 'HEALTH'}"
    traffic = "-"
    if inbound is not None:
        traffic = f"down {human_bytes(inbound.down)}/s  up {human_bytes(inbound.up)}/s  {inbound.count} open"
    out = [
        ("role", ROLE.get(node.kind, node.kind), False, ""),
        ("e2e", sealed, False, level),
        ("entry", side(inbound), False, "bad" if inbound and inbound.lock in ("open", "plain") else ""),
        ("exit", side(outbound), False, "bad" if outbound and outbound.lock in ("open", "plain") else ""),
        ("status", node.status, False, "bad" if node.status == "bad" else ""),
        ("traffic", traffic, False, ""),
        ("name", node.title, node.kind in ("hop", "vpn"), ""),
    ]
    if level == "bad":
        broken = [k for k in (inbound, outbound) if k is not None and k.lock in ("open", "plain")]
        where = "on the way in" if broken and broken[0] is inbound else "on the way out"
        out.insert(2, ("leak", f"the tunnel is not sealed {where}: " + (_first_line(broken[0].tag) or "who can read it is not known")
                       if broken else "see entry and exit", False, "bad"))
        out.insert(3, ("fix", "use an encrypted step here (WireGuard, Shadowsocks), or Chain mode > Nested", False, ""))
    if node.value:
        out.append(("live", node.value, node.kind in ("hop", "vpn", "net"), ""))
    if node.note:
        out.append(("note", node.note, True, ""))
    return header, level, out


def shown_value(value: str, secret: bool, revealed: bool) -> str:
    return value if revealed or not secret else "•••••• hidden"


def leak_nodes(nodes: list, links: list) -> list[str]:
    """Keys of the steps where the tunnel has a hole (drawn cracked and red on the map)."""
    return [n.key for n in nodes if rows(n.key, nodes, links)[1] == "bad"]


def cracks(key: str, size: float = 95.0) -> list[list[tuple[float, float]]]:
    """Branches that break out of a leaking step and end in nothing. Fixed per step, so they do not flicker.
    Points are offsets from the step's centre."""
    seed = sum(ord(ch) for ch in key) or 1
    out = []
    for i in range(6):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        angle = (i / 6.0) * 6.283 + (seed % 100) / 100.0 * 0.8
        x, y, path = 0.0, 0.0, [(0.0, 0.0)]
        import math
        for step in range(3):
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            turn = ((seed % 100) / 100.0 - 0.5) * 0.9
            length = size * (0.38 - step * 0.08)
            x += math.cos(angle + turn) * length
            y += math.sin(angle + turn) * length * 0.75
            path.append((round(x, 1), round(y, 1)))
        out.append(path)
    return out
