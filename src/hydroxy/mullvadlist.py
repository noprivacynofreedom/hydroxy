"""Mullvad's public WireGuard server list, and the endpoint for an entry and exit pick.

One Mullvad device key works on every Mullvad server, so changing servers only changes the server's PUBLIC key,
address and port. Multihop: connect to the ENTRY's address on the EXIT's multihop port with the EXIT's public key;
Mullvad forwards from entry to exit. The list is fetched only when the user asks for it.
"""
from __future__ import annotations

import ipaddress
import json
import re
import urllib.request
from typing import NamedTuple

LIST_URL = "https://api.mullvad.net/www/relays/wireguard/"
PORT = 51820
_KEY = re.compile(r"^[A-Za-z0-9+/]{43}=$")
_NAME = re.compile(r"^[a-z]{2}-[a-z]{3}-wg-[0-9]{3}$")


class Server(NamedTuple):
    hostname: str
    ip: str
    pubkey: str
    multihop_port: int
    provider: str
    owned: bool
    city: str
    country: str

    def label(self) -> str:
        return f"{self.hostname}  {self.city}, {self.country}  ({self.provider}{', Mullvad owned' if self.owned else ''})"


def parse(data) -> list[Server]:
    """The active servers with usable fields. Anything odd is left out, never guessed."""
    out = []
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict) or not r.get("active", True):
            continue
        name, ip, key, port = r.get("hostname"), r.get("ipv4_addr_in"), r.get("pubkey"), r.get("multihop_port")
        if not (isinstance(name, str) and _NAME.match(name) and isinstance(key, str) and _KEY.match(key)
                and isinstance(port, int) and 1 <= port <= 65535):
            continue
        try:
            if ipaddress.ip_address(ip).version != 4:
                continue
        except ValueError:
            continue
        out.append(Server(name, ip, key, port, str(r.get("provider", "")), bool(r.get("owned")),
                          str(r.get("city_name", "")), str(r.get("country_name", ""))))
    return sorted(out, key=lambda s: (s.country, s.city, s.hostname))


def fetch(opener=urllib.request.urlopen, timeout: float = 15.0) -> list[Server]:
    with opener(urllib.request.Request(LIST_URL, headers={"User-Agent": "hydroxy"}), timeout=timeout) as resp:
        return parse(json.loads(resp.read(4_000_000)))


def endpoint(exit_server: Server, entry: Server | None = None) -> tuple[str, str, int]:
    """(public key, address, port) for the gateway's Mullvad link. No entry, or the same server: one server."""
    if entry is None or entry.hostname == exit_server.hostname:
        return exit_server.pubkey, exit_server.ip, PORT
    return exit_server.pubkey, entry.ip, exit_server.multihop_port


def different_hosts(entry: Server | None, exit_server: Server) -> bool:
    """True when no single hosting company runs both ends (or there is only one server)."""
    return entry is None or entry.hostname == exit_server.hostname or entry.provider != exit_server.provider
