"""Builds the core settings for Droxy's tunnel.

Option names checked against the mihomo documentation (tun and dns pages), 2 December 2026.
`python -B tun_config.py` rewrites trial.json, the fixed file the tunnel trial uses.
"""
import ipaddress
import json
from pathlib import Path

TRIAL_CORE = r"C:\Program Files\DroxyTest\mihomo.exe"
TRIAL_ROUTE = {"name": "PI-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1082}
HOME = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "224.0.0.0/4", "255.255.255.255/32"]
UDP_TYPES = {"wireguard"}
ROUTE_TYPES = {"socks5", "http", "wireguard"}
LOOKUP = "https://1.1.1.1/dns-query"
_LOCAL = [ipaddress.ip_network(n) for n in HOME + ["fc00::/7", "fe80::/10", "ff00::/8"]]


def _plain(text):
    """A value that goes into a rule must not be able to add parts to it."""
    if not isinstance(text, str) or not text or any(c in ",#&\r\n" or ord(c) < 32 for c in text):
        raise ValueError(f"not allowed in a rule: {text!r}")
    return text


def _home_range(text):
    network = ipaddress.ip_network(text)
    if not any(network.version == n.version and network.subnet_of(n) for n in _LOCAL):
        raise ValueError(f"not a home network range: {text}")
    return text


def build(core_path, route, direct_programs, home_cidrs):
    name = _plain(route["name"])
    if route["type"] not in ROUTE_TYPES:
        raise ValueError(f"server type not supported yet: {route['type']}")
    ipaddress.ip_address(route["server"])      # a name here would need a lookup outside the route
    rules = [f"PROCESS-PATH,{_plain(path)},DIRECT" for path in [core_path, *direct_programs]]
    if route["type"] not in UDP_TYPES:
        rules.append("NETWORK,udp,REJECT")
    rules.append(f"MATCH,{name}")
    lookup = [f"{LOOKUP}#{name}"]
    return {
        "mode": "rule", "log-level": "info", "ipv6": False,
        "tun": {"enable": True, "stack": "gvisor", "device": "Droxy", "auto-route": True,
                "auto-detect-interface": True, "strict-route": True, "dns-hijack": ["any:53", "tcp://any:53"],
                "route-exclude-address": [_home_range(r) for r in home_cidrs]},
        # No "listen": names are only answered for traffic that enters the tunnel. All three server lists are
        # set, so the core has no built-in server to fall back on outside the route.
        "dns": {"enable": True, "ipv6": False, "enhanced-mode": "fake-ip", "fake-ip-range": "198.18.0.1/16",
                "default-nameserver": lookup, "nameserver": lookup, "proxy-server-nameserver": lookup},
        "proxies": [dict(route)],
        "rules": rules,
    }


def trial():
    return build(TRIAL_CORE, TRIAL_ROUTE, [], HOME)


if __name__ == "__main__":
    Path(__file__).with_name("trial.json").write_text(json.dumps(trial(), indent=2) + "\n", encoding="utf-8")
    print("wrote trial.json")
