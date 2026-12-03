"""Configuration with safe defaults. Optional overrides come from config.json next to the app.

Only loopback addresses are accepted for the GUI itself. The Pi and proxy
addresses are fixed by the user's setup and validated as IPv4 or hostnames.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
if APP_DIR.is_file():  # running from the single file Doxy.pyzw: keep data beside it
    APP_DIR = APP_DIR.parent


@dataclass
class Config:
    socks_port: int = 1080          # ssh.exe dynamic SOCKS5 on localhost
    warp_forward_port: int = 1082   # ssh.exe local forward to Pi WARP port
    clash_mixed_port: int = 7897    # Clash Verge mixed HTTP/SOCKS port
    pi_host: str = "192.168.1.69"
    pi_user: str = ""               # the Pi login name, only for the read-only tests from the Pi
    warp_probe_host: str = "www.cloudflare.com"
    warp_probe_path: str = "/cdn-cgi/trace"
    clash_service_names: list[str] = field(
        default_factory=lambda: ["clash_verge_service", "Clash Verge Service"]
    )
    clash_core_images: list[str] = field(
        default_factory=lambda: ["verge-mihomo.exe", "verge-mihomo-alpha.exe", "mihomo.exe", "clash-meta.exe"]
    )
    clash_gui_path: str = r"C:\Program Files\Clash Verge\Clash Verge.exe"
    # Windows scheduled task (set up by Pi-WARP-Integrated) that runs and reconnects the SSH tunnel.
    tunnel_task: str = "Pi-WARP-Proxy-Tunnel"
    tunnel_watchdog_task: str = "Pi-WARP-Watchdog"   # restarts the one above; Quit ends both

    router_ip: str = "192.168.1.254"
    allowed_dns: list[str] = field(default_factory=lambda: ["192.168.1.69", "192.168.1.254"])
    mullvad_enabled: bool = False   # set true if you use Mullvad as an optional last hop
    direct_apps: list[str] = field(
        default_factory=lambda: ["steam.exe", "steamwebhelper.exe", "steamservice.exe", "gameoverlayui.exe"]
    )
    # Where history.jsonl and killswitch.json are stored. Holds no secrets.
    data_dir: str = str(APP_DIR / "data")
    # Built-in core (run without the Clash Verge window). Empty profile_path = core off.
    core_path: str = r"C:\Program Files\Clash Verge\verge-mihomo.exe"
    profile_path: str = ""
    route_choice: str = ""   # proxy the core must start on, for example "PI-WARP"
    rules_path: str = ""     # optional Clash Verge merge file; its prepend-rules go first

    def validate(self) -> "Config":
        for ip in [self.router_ip, *self.allowed_dns]:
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
        if not self.core_path.lower().endswith(".exe"):
            raise ValueError("core_path must point to an .exe file")
        if self.profile_path and not self.profile_path.lower().endswith((".yaml", ".yml")):
            raise ValueError("profile_path must be a .yaml or .yml file")
        for name in ("socks_port", "warp_forward_port", "clash_mixed_port"):
            value = getattr(self, name)
            if not isinstance(value, int) or not (1 <= value <= 65535):
                raise ValueError(f"{name} must be an integer 1-65535")
        try:
            ipaddress.ip_address(self.pi_host)
        except ValueError as exc:
            raise ValueError("pi_host must be an IP address") from exc
        if self.pi_user and not (isinstance(self.pi_user, str) and re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", self.pi_user)):
            raise ValueError("pi_user must be a plain login name")
        # starts with a letter or digit, so it can never be read as an option or a path
        for name in ("tunnel_task", "tunnel_watchdog_task"):
            value = getattr(self, name)
            if not (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,80}", value)):
                raise ValueError(f"{name} must be a plain task name")
        if not self.clash_gui_path.lower().endswith(".exe"):
            raise ValueError("clash_gui_path must point to an .exe file")
        return self


def load_config(path: Path | None = None) -> Config:
    """Load config.json if present. Unknown keys are rejected."""
    path = path or Path(os.environ.get("PROXY_GUI_CONFIG", APP_DIR / "config.json"))
    cfg = Config()
    if not path.exists():
        return cfg.validate()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("config.json must contain a JSON object")
    allowed = set(Config.__dataclass_fields__)
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"unknown config keys: {sorted(unknown)}")
    return replace(cfg, **data).validate()
