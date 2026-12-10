"""First-run setup: the few things Hydroxy must know about your own network, written to config.json.

Nothing personal is built into Hydroxy. This window asks for it once (and again from Advanced > Settings):
- the gateway: the small server at home or a VPS that runs your WireGuard server (tools/pi/setup-wireguard.sh);
- its SSH login, only for setup and read-only checks;
- the gateway's address inside the WireGuard tunnel;
- the WireGuard config for this computer, moved to your home folder where the NIC switch picks it up
  (the tunnel script then moves it into a folder only administrators can read);
- whether the Mullvad app on this computer should be shown.
The pure parts (check, merge, import) are tested without a window.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from .config import APP_DIR, Config
from .ui import BG, BOLD, CARD, FG, MUTED, SMALL, button, label

HOME = Path(os.environ.get("USERPROFILE") or Path.home())
CONF_NAME = "hydroxy-pc.conf"
FIELDS = ("gateway_host", "gateway_user", "gateway_tunnel_ip")


def config_path() -> Path:
    return Path(os.environ.get("PROXY_GUI_CONFIG", APP_DIR / "config.json"))


def needed(path: Path | None = None) -> bool:
    """True when there is no config.json yet: the first start."""
    return not (path or config_path()).exists()


def merge(path: Path, values: dict) -> dict:
    """The saved settings with `values` on top. Raises ValueError (with a plain reason) for a wrong value."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"config.json cannot be read: {exc}") from exc
    data.update({k: v for k, v in values.items()})
    for old, new in (("pi_host", "gateway_host"), ("pi_user", "gateway_user")):
        if old in data and new in data:
            data.pop(old)
    host = data.get("gateway_host", "")
    if host:
        try:
            ipaddress.ip_address(host)
        except ValueError as exc:
            raise ValueError("The gateway address must be an IP address, for example 192.168.1.10.") from exc
    user = data.get("gateway_user", "")
    if user and not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", user):
        raise ValueError("The SSH login must be a plain user name (small letters, digits, - and _).")
    try:
        ipaddress.IPv4Address(data.get("gateway_tunnel_ip") or "10.10.0.1")
    except ValueError as exc:
        raise ValueError("The tunnel address must be an IPv4 address, for example 10.10.0.1.") from exc
    Config(**{k: v for k, v in data.items() if k in Config.__dataclass_fields__})   # same keys the app accepts
    return data


def save(path: Path, values: dict) -> dict:
    data = merge(path, values)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def check_wireguard(text: str) -> list[str]:
    """Problems with a WireGuard config for the NIC switch. Empty = fine. Never returns key material."""
    problems = []
    if "[Interface]" not in text or "[Peer]" not in text:
        problems.append("It is not a WireGuard config (no [Interface] or [Peer] section).")
    if not re.search(r"^\s*PrivateKey\s*=", text, re.M):
        problems.append("It has no PrivateKey line.")
    if not re.search(r"^\s*AllowedIPs\s*=.*0\.0\.0\.0/0", text, re.M):
        problems.append("It is not a full tunnel: AllowedIPs needs 0.0.0.0/0, so every connection goes inside.")
    if not re.search(r"^\s*DNS\s*=", text, re.M):
        problems.append("It has no DNS line, so name lookups could go around the tunnel.")
    if len(re.findall(r"^\s*\[Peer\]", text, re.M)) != 1:
        problems.append("It must have exactly one [Peer] (your gateway).")
    return problems


def import_wireguard(src: Path, home: Path = HOME) -> Path:
    """Copy the config to the home folder for the tunnel script. Raises ValueError with the reasons."""
    text = src.read_text(encoding="utf-8", errors="replace")
    problems = check_wireguard(text)
    if problems:
        raise ValueError("\n".join(problems))
    target = home / CONF_NAME
    shutil.copyfile(src, target)
    if os.name != "nt":
        target.chmod(0o600)
    return target


def open_window(app) -> None:
    """The setup window. Saving writes config.json; Hydroxy reads it on its next start."""
    path = config_path()
    try:
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        current = {}
    current.setdefault("gateway_host", current.get("pi_host", ""))
    current.setdefault("gateway_user", current.get("pi_user", ""))
    win = tk.Toplevel(app)
    win.title("Set up Hydroxy")
    win.configure(bg=BG)
    win.transient(app)
    body = tk.Frame(win, bg=CARD, padx=18, pady=14)
    body.pack(fill="both", expand=True, padx=10, pady=10)
    label(body, "Set up Hydroxy", FG, BOLD).pack(anchor="w")
    label(body, "Hydroxy needs a gateway you own: a small Linux box at home (for example a Raspberry Pi) or a VPS "
                "running WireGuard. tools/pi/setup-wireguard.sh sets one up and gives you this computer's WireGuard "
                "file. Leave a field empty to skip it. Nothing here leaves this computer.",
          MUTED, SMALL, wraplength=560).pack(anchor="w", pady=(2, 10))
    entries = {}
    for key, title, hint in (
            ("gateway_host", "Gateway address (home network)", "for example 192.168.1.10"),
            ("gateway_user", "Gateway SSH login (optional)", "only for setup and read-only checks"),
            ("gateway_tunnel_ip", "Gateway address inside the tunnel", "setup-wireguard.sh uses 10.10.0.1")):
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", pady=2)
        label(row, title, FG, SMALL, width=32).pack(side="left")
        box = tk.Entry(row, width=24, bg=BG, fg=FG, insertbackground=FG, relief="flat")
        box.insert(0, str(current.get(key) or ("10.10.0.1" if key == "gateway_tunnel_ip" else "")))
        box.pack(side="left")
        label(row, hint, MUTED, SMALL).pack(side="left", padx=8)
        entries[key] = box
    vpn = tk.BooleanVar(value=bool(current.get("mullvad_enabled", False)))
    tk.Checkbutton(body, text="Show the Mullvad app's controls (only if Mullvad is installed on this computer)",
                   variable=vpn, bg=CARD, fg=FG, selectcolor=BG, activebackground=CARD,
                   activeforeground=FG).pack(anchor="w", pady=(8, 0))
    status = label(body, "", MUTED, SMALL, wraplength=560)

    def pick_conf():
        name = filedialog.askopenfilename(parent=win, title="This computer's WireGuard file",
                                          filetypes=[("WireGuard config", "*.conf"), ("All files", "*.*")])
        if not name:
            return
        try:
            import_wireguard(Path(name))
        except (OSError, ValueError) as exc:
            messagebox.showerror("WireGuard file", str(exc), parent=win)
            return
        status.configure(text="WireGuard file ready. The NIC switch uses it the first time you turn it on.")

    def save_now():
        values = {k: e.get().strip() for k, e in entries.items()}
        values["mullvad_enabled"] = vpn.get()
        try:
            save(path, values)
        except (OSError, ValueError, TypeError) as exc:
            messagebox.showerror("Set up Hydroxy", str(exc), parent=win)
            return
        win.destroy()
        messagebox.showinfo("Set up Hydroxy", "Saved. Quit Hydroxy and open it again to use the new settings.")

    row = tk.Frame(body, bg=CARD)
    row.pack(fill="x", pady=(10, 0))
    button(row, "Choose WireGuard file...", pick_conf).pack(side="left")
    status.pack(anchor="w", pady=(6, 0))
    row = tk.Frame(body, bg=CARD)
    row.pack(fill="x", pady=(12, 0))
    button(row, "Save", save_now, primary=True).pack(side="left")
    button(row, "Later", win.destroy).pack(side="left", padx=8)
