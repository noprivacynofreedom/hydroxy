"""Configuration with safe defaults. Optional overrides come from config.json next to the app.

Nothing about a particular home network is built in. The gateway features (a small Linux box at home, such as a
gateway, that runs the WireGuard server) stay hidden until config.json sets gateway_host. The first-run setup
writes config.json; older key names (homerelay_host, homerelay_user, exitrelay_relay_hop) still load.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
if APP_DIR.is_file():  # running from the single file Hydroxy.pyzw: keep data beside it
    APP_DIR = APP_DIR.parent

WINDOWS = sys.platform == "win32"


def find_core(app_dir: Path = APP_DIR) -> str:
    """The mihomo core: beside the app first, then where Clash Verge or the system puts it."""
    if WINDOWS:
        found = [app_dir / "core" / "mihomo.exe", app_dir / "mihomo.exe", app_dir / "verge-mihomo.exe",
                 Path(r"C:\Program Files\Clash Verge\verge-mihomo.exe")]
    else:
        found = [app_dir / "core" / "mihomo", app_dir / "mihomo", *(Path(p) for p in map(shutil.which, ("mihomo", "verge-mihomo")) if p),
                 Path("/usr/bin/verge-mihomo")]
    return str(next((p for p in found if p.is_file()), found[-1 if WINDOWS else 0]))


@dataclass
class Config:
    socks_port: int = 1080          # ssh.exe dynamic SOCKS5 on localhost
    warp_forward_port: int = 1082   # ssh.exe local forward to the gateway's WARP port
    warp_on_gateway: bool = False   # optional extra hop: Cloudflare WARP running on the gateway
    clash_mixed_port: int = 7897    # the core's mixed HTTP/SOCKS port
    gateway_host: str = ""          # your gateway's address on your home network; empty = no gateway features
    gateway_user: str = ""          # the gateway's SSH login name, for setup and the read-only tests
    gateway_tunnel_ip: str = "10.10.0.1"   # the gateway's address inside the WireGuard tunnel
    warp_probe_host: str = "www.cloudflare.com"
    warp_probe_path: str = "/cdn-cgi/trace"
    clash_core_images: list[str] = field(
        default_factory=lambda: (["verge-mihomo.exe", "verge-mihomo-alpha.exe", "mihomo.exe", "clash-meta.exe"]
                                 if WINDOWS else ["verge-mihomo", "verge-mihomo-alpha", "mihomo", "clash-meta"])
    )
    # Windows only: your own scheduled task that runs and reconnects an SSH proxy link; empty = no tunnel button.
    tunnel_task: str = ""
    tunnel_watchdog_task: str = ""   # a task that restarts the one above; Quit ends both
    tunnel_scripts: list[str] = field(default_factory=list)   # script names those tasks run, so Quit can end them

    router_ip: str = ""             # empty = found from this computer's default route
    allowed_dns: list[str] = field(default_factory=list)   # DNS servers the leak test accepts
    mullvad_enabled: bool = False   # set true if you use Mullvad as an optional last hop
    relay_hop: str = ""      # name of the hop in profiles.json that is your relay server; empty = not set up
    direct_apps: list[str] = field(default_factory=list)   # programs that always use the normal connection
    # Where history.jsonl and killswitch.json are stored. Holds no secrets.
    data_dir: str = str(APP_DIR / "data")
    # Built-in core (run without the Clash Verge window). Empty profile_path = core off.
    core_path: str = field(default_factory=find_core)
    profile_path: str = ""
    route_choice: str = ""   # the route the core must start on
    rules_path: str = ""     # optional Clash Verge merge file; its prepend-rules go first

    @property
    def has_gateway(self) -> bool:
        return bool(self.gateway_host)

    def router(self) -> str:
        """The router's address: the setting, else this computer's default gateway, else ""."""
        return self.router_ip or detect_router()

    def validate(self) -> "Config":
        for ip in [*([self.router_ip] if self.router_ip else []), self.gateway_tunnel_ip, *self.allowed_dns]:
            try:
                ipaddress.ip_address(ip)
            except ValueError as exc:
                raise ValueError(f"not an IP address: {ip!r}") from exc
        if not isinstance(self.mullvad_enabled, bool):
            raise ValueError("mullvad_enabled must be true or false")
        if not all(isinstance(a, str) and a for a in self.direct_apps):
            raise ValueError("direct_apps must be a list of process names")
        if not self.data_dir:
            raise ValueError("data_dir must not be empty")
        if WINDOWS and not self.core_path.lower().endswith(".exe"):
            raise ValueError("core_path must point to an .exe file")
        if self.profile_path and not self.profile_path.lower().endswith((".yaml", ".yml")):
            raise ValueError("profile_path must be a .yaml or .yml file")
        for name in ("socks_port", "warp_forward_port", "clash_mixed_port"):
            value = getattr(self, name)
            if not isinstance(value, int) or not (1 <= value <= 65535):
                raise ValueError(f"{name} must be an integer 1-65535")
        try:
            if self.gateway_host:
                ipaddress.ip_address(self.gateway_host)
        except ValueError as exc:
            raise ValueError("gateway_host must be an IP address") from exc
        if self.gateway_user and not (isinstance(self.gateway_user, str) and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", self.gateway_user)):
            raise ValueError("gateway_user must be a plain login name")
        # starts with a letter or digit, so it can never be read as an option or a path
        for name in ("tunnel_task", "tunnel_watchdog_task"):
            value = getattr(self, name)
            if value != "" and not (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,80}", value)):
                raise ValueError(f"{name} must be a plain task name")
        if not all(isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", n) for n in self.tunnel_scripts):
            raise ValueError("tunnel_scripts must be plain script names")
        return self


def detect_router(run=subprocess.run) -> str:
    """This computer's default gateway (IPv4), read from the routing table. "" if it cannot be told."""
    try:
        if WINDOWS:
            out = run(["route", "print", "-4", "0.0.0.0"], capture_output=True, text=True, timeout=5,
                      creationflags=0x08000000).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                    return str(ipaddress.IPv4Address(parts[2]))
        else:
            out = run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True, timeout=5).stdout
            parts = out.split()
            if "via" in parts:
                return str(ipaddress.IPv4Address(parts[parts.index("via") + 1]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        pass
    return ""


# Keys from the Clash Verge days. Hydroxy runs its own core now, so old config files still load.
RETIRED_KEYS = frozenset({"clash_service_names", "clash_gui_path"})
# Keys renamed for the public release; an old config.json keeps working.
RENAMED_KEYS = {"homerelay_host": "gateway_host", "homerelay_user": "gateway_user", "exitrelay_relay_hop": "relay_hop"}


def load_config(path: Path | None = None) -> Config:
    """Load config.json if present. Retired keys are ignored, other unknown keys are rejected."""
    path = path or Path(os.environ.get("PROXY_GUI_CONFIG", APP_DIR / "config.json"))
    cfg = Config()
    if not path.exists():
        return cfg.validate()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("config.json must contain a JSON object")
    allowed = set(Config.__dataclass_fields__)
    data = {RENAMED_KEYS.get(k, k): v for k, v in data.items() if k not in RETIRED_KEYS}
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    return replace(cfg, **data).validate()
