"""First-run setup: the few things Hydroxy must know about your own network, written to config.json.

Nothing personal is built into Hydroxy. This window asks for it once (and again from Advanced > Settings):
- the gateway: the small server at home or a VPS that runs your WireGuard server (tools/homerelay/setup-wireguard.sh);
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
import pkgutil
import re
import shutil
import socket
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from .config import APP_DIR, Config
from .ui import BAD, BG, BOLD, CARD, FG, MUTED, OK, SMALL, button, label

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
    for old, new in (("homerelay_host", "gateway_host"), ("homerelay_user", "gateway_user")):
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
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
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
    if re.search(r"^\s*(PreUp|PostUp|PreDown|PostDown)\s*=", text, re.I | re.M):
        problems.append("It has PreUp, PostUp, PreDown or PostDown lines, which run commands as administrator. "
                        "Remove them.")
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
    if os.name == "nt":
        shutil.copyfile(src, target)
    else:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            os.fchmod(fd, 0o600)
            out.write(src.read_bytes())
    return target


def gateway_script(app_dir: Path = APP_DIR) -> str | None:
    """tools/homerelay/setup-wireguard.sh beside the app, or the copy packed inside it."""
    for base in (app_dir, app_dir.parent):
        path = base / "tools" / "homerelay" / "setup-wireguard.sh"
        if path.is_file():
            return path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    try:
        data = pkgutil.get_data(__package__, "setup-wireguard.sh")
    except OSError:
        data = None
    return data.decode("utf-8").replace("\r\n", "\n") if data else None


def detect(host: str, tunnel_state: str, home: Path = HOME, connect=socket.create_connection) -> list[tuple[str, str, str]]:
    """What is already in place, hop by hop: (step, "ok" | "missing" | "unknown", words). No secret is read."""
    rows = []
    if not host:
        return [("Gateway", "missing", "not set: type its address above")]
    try:
        connect((host, 22), timeout=3).close()
        rows.append(("Gateway", "ok", "answers on SSH (port 22)"))
    except OSError:
        rows.append(("Gateway", "missing", "does not answer on SSH (port 22): is it on, and is the address right?"))
    have_file = (home / CONF_NAME).is_file()
    if tunnel_state in ("on", "no-homerelay", "stopped", "starting", "stopping"):
        rows.append(("WireGuard file", "ok", "in use by the WireGuard tunnel"))
    elif have_file:
        rows.append(("WireGuard file", "ok", "ready: the NIC switch picks it up"))
    else:
        rows.append(("WireGuard file", "unknown", "not in your home folder (fine if NIC was used before)"))
    rows.append(("WireGuard tunnel (NIC)", "ok" if tunnel_state == "on" else ("missing" if tunnel_state == "no-homerelay" else "unknown"),
                 {"on": "on, and the gateway answers inside it", "no-homerelay": "on, but the gateway does not answer",
                  "off": "off: switch NIC on to test it"}.get(tunnel_state, tunnel_state or "not read")))
    return rows


def setup_plan(login: str, script: str, home: Path = HOME, ssh: str = "ssh", scp: str = "scp") -> dict:
    """Set up the gateway end to end in a console: install the WireGuard server (the user types their own sudo
    password there), copy this computer's WireGuard file back, and delete the copy on the gateway."""
    from .chainmode import remote
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}@[0-9A-Fa-f.:]+", login):
        raise ValueError("Type the gateway login as name@address, for example admin@192.168.1.10")
    return {"steps": [
        {"title": "Gateway: install the WireGuard server (sudo on the gateway)", "argv": [ssh, "-t", login, remote(script)]},
        {"title": "Copy this computer's WireGuard file here", "argv": [scp, f"{login}:{CONF_NAME}", str(home / CONF_NAME)]},
        {"title": "Delete the copy on the gateway", "argv": [ssh, login, f"shred -u {CONF_NAME} || rm -f {CONF_NAME}"]},
    ]}


def open_window(app) -> None:
    """The setup window. Saving writes config.json; Hydroxy reads it on its next start."""
    path = config_path()
    try:
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        current = {}
    current.setdefault("gateway_host", current.get("homerelay_host", ""))
    current.setdefault("gateway_user", current.get("homerelay_user", ""))
    win = tk.Toplevel(app)
    win.title("Set up Hydroxy")
    win.configure(bg=BG)
    win.transient(app)
    body = tk.Frame(win, bg=CARD, padx=18, pady=14)
    body.pack(fill="both", expand=True, padx=10, pady=10)
    label(body, "Set up Hydroxy", FG, BOLD).pack(anchor="w")
    label(body, "Hydroxy needs a gateway you own: a small Linux box at home (for example a home relay device) or a VPS "
                "running WireGuard. tools/homerelay/setup-wireguard.sh sets one up and gives you this computer's WireGuard "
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
    found = tk.Frame(body, bg=CARD)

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

    def show_found():
        for child in found.winfo_children():
            child.destroy()
        state = getattr(getattr(app, "homerelay", None), "state", None) or ""
        for step, level, words in detect(entries["gateway_host"].get().strip(), state):
            mark = {"ok": "OK", "missing": "MISSING", "unknown": "?"}[level]
            colour = {"ok": OK, "missing": BAD, "unknown": MUTED}[level]
            line = tk.Frame(found, bg=CARD)
            line.pack(fill="x")
            label(line, f"{mark:8}", colour, SMALL, width=9).pack(side="left")
            label(line, f"{step}: {words}", FG, SMALL, wraplength=480).pack(side="left")

    def set_up_for_me():
        host, user = entries["gateway_host"].get().strip(), entries["gateway_user"].get().strip()
        script = gateway_script()
        if not (host and user):
            messagebox.showinfo("Set it up for me", "Type the gateway address and its SSH login first.", parent=win)
            return
        if script is None:
            messagebox.showerror("Set it up for me", "The gateway setup script is missing from this copy.", parent=win)
            return
        if not messagebox.askokcancel("Set it up for me", "A console window opens. It logs in to your gateway with "
                                      "SSH, installs the WireGuard server there (you type the gateway's sudo password "
                                      "in the console), then copies this computer's WireGuard file here and deletes "
                                      "the copy on the gateway.\n\nNothing on this computer's network changes until "
                                      "you switch NIC on.", parent=win):
            return
        from . import chainmode
        try:
            chainmode.run_in_console(setup_plan(f"{user}@{host}", script, ssh=shutil.which("ssh") or "ssh",
                                                scp=shutil.which("scp") or "scp"))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Set it up for me", str(exc), parent=win)
            return
        status.configure(text="Follow the console. Then press Detect again.")

    row = tk.Frame(body, bg=CARD)
    row.pack(fill="x", pady=(10, 0))
    button(row, "Choose WireGuard file...", pick_conf).pack(side="left")
    button(row, "Set it up for me", set_up_for_me).pack(side="left", padx=8)
    button(row, "Detect", show_found).pack(side="left")
    status.pack(anchor="w", pady=(6, 0))
    found.pack(fill="x", pady=(6, 0))
    show_found()
    row = tk.Frame(body, bg=CARD)
    row.pack(fill="x", pady=(12, 0))
    button(row, "Save", save_now, primary=True).pack(side="left")
    button(row, "Later", win.destroy).pack(side="left", padx=8)
