"""Hydroxy: native Windows window for the proxy status. Standard library only (tkinter).

Speed and quiet rules:
- The window never waits on a system command or a network probe. Every job runs in a
  background thread; results come back through a queue, so the UI stays responsive.
- Local checks refresh every 30 seconds and send nothing outside this PC.
- Network tests run only when you press the button, and all probes run in parallel.
- Router and port details load only when their tab is opened.
"""
from __future__ import annotations

import ctypes
import dataclasses
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

from . import VERSION
from . import actions, attacksource, editor, exceptions, home, hoptest, livechain, modes, routing, services, shutdown, startup, state, tray, tunservice, vpn, vpnview, wgpc
from .audit import build_report
from .config import Config, load_config
from .core import CoreManager
from .install import chosen_icon, choose_icon, icon_file, install
from .router import router_overview
from .system import system_facts, OS
from .ui import ACCENT, BAD, BG, BOLD, CARD, FG, FONT, HOVER, MUTED, NYX_LINE, OK, SMALL, TITLE, WAIT, WARN
from .ui import button as _button, label as _label, mono_family, use_desktop_scale

try:
    from .build_info import BUILD  # written by build.py into the packed app
except ImportError:
    BUILD = "from source"

REFRESH_MS = 30_000
AUTO_LEAK_MS = 300_000    # quiet leak test every five minutes
SUPERVISE_MS = 5_000  # core health and restart checks: local port test only

POLL_MS = 50
LITE_POLL_MS = 250    # in the tray: only watch for the tray icon and finished jobs
SETTLE_MS = 150  # a resize counts as finished after this long without a new size
RESTORE_MS = 500      # at launch: look again this often until the core is healthy
RESTORE_TRIES = 120   # a minute, then give up and change nothing
PI_MS = 3_000         # the WireGuard tunnel switch: one service query, and a ping when it is up
LIVE_MS = 1_000       # dashboard numbers: asks only Hydroxy's own core, on this PC
LIVE_TABS = ("home", "connections")

# Four pages, as in Nyx: what you need daily up front, everything else under Advanced.
MAIN_TABS = [("home", "Overview"), ("setup", "Route"), ("connections", "Connections")]
WIDE_PX = 1220        # from here the Overview uses two columns
DETAIL_TABS = [("vpn", "VPN"), ("status", "Checks"), ("route", "Hop test"), ("leaks", "Leaks"), ("apps", "Apps"),
               ("control", "Control"), ("history", "History"), ("ports", "Ports"), ("core", "Logs"),
               ("settings", "Settings")]
TABS = MAIN_TABS + DETAIL_TABS
DETAIL_KEYS = tuple(key for key, _ in DETAIL_TABS)
PROXY_LEFT_ON = "proxy_left_on"


def _open_folder(folder) -> None:
    """Open a folder in the file manager: a fixed program and one path, no shell."""
    if sys.platform == "win32":
        os.startfile(str(folder))  # noqa: S606 - a folder path, opened by Explorer
    else:
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, str(folder)])


def _tunnel_down(read=None, sleep=time.sleep, clock=time.monotonic, timeout: float = wgpc.WAIT_S) -> bool:
    read = read or wgpc.read
    end = clock() + timeout
    while read()["state"] != "off":
        if clock() >= end:
            return False
        sleep(1.0)
    return True


def _exit_on_signal(window) -> None:
    window.exit_requested = True


def _watch_exit_signals(window, install=signal.signal) -> None:
    def asked(*_args):
        _exit_on_signal(window)
    for name in ("SIGTERM", "SIGINT", "SIGHUP"):
        number = getattr(signal, name, None)
        if number is not None:
            install(number, asked)


class Tip:
    """Small hover tooltip."""

    def __init__(self, widget: tk.Widget, text: str, below: bool = False):
        self.widget, self.text, self.win, self.below = widget, text, None, below
        widget.bind("<Enter>", self.show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def show(self, _event=None):
        if self.win or not self.text:
            return
        # beside the widget, not under it: a tip never covers the row below (unless asked: a button at the far right)
        if self.below:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() - 330
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        else:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() + 8
            y = self.widget.winfo_rooty()
        self.win = tk.Toplevel(self.widget)
        self.win.wm_overrideredirect(True)
        self.win.wm_geometry(f"+{x}+{y}")
        tk.Label(self.win, text=self.text, bg="#262b35", fg=FG, font=SMALL,
                 padx=8, pady=5, wraplength=320, justify="left").pack()

    def hide(self, _event=None):
        if self.win:
            self.win.destroy()
            self.win = None


class App(tk.Tk):
    def __init__(self, cfg: Config, facts=None):
        super().__init__()
        use_desktop_scale(self)
        self.cfg = cfg
        self.facts = facts or system_facts()
        self.fns = services.NetFns.for_config(cfg)
        self.monitor = services.Monitor(cfg.data_dir)
        self.core = CoreManager(cfg, self.facts)
        self.data: dict = {}          # local snapshot
        self.net: dict | None = None  # last network snapshot
        self.extra: dict = {}         # lazily loaded: router, ports
        self.tab = "home"
        self.live = home.LiveState()
        self.view = None  # the Home or Connections view, updated in place
        self.tray: tray.Tray | None = None
        self.tray_events: queue.Queue = queue.Queue()
        self.told_about_tray = False
        self.lite = False  # in the tray: nothing is drawn and nothing is polled for the screen
        self.map_animate = not (Path(cfg.data_dir) / "map_animate_off").exists()
        self.map_grey = not (Path(cfg.data_dir) / "map_grey_off").exists()      # grey out what is not connected
        self.proxy_state: tuple[bool, str] = (False, "")
        wgpc.configure(cfg.gateway_tunnel_ip)
        self.pi = wgpc.Tunnel(cfg.data_dir)   # the WireGuard tunnel (Everywhere); outlives every screen
        self.tun_hand_over: set[str] = set()  # VPN and proxy to switch off once TUN is blocking
        self.after_pi_off = ""              # the mode to switch to once the WireGuard tunnel is down
        self.show_more_modes = False         # the Advanced modes row on the Overview
        self._settle: str | None = None  # waiting for a resize to finish
        self._page_fitted, self._page_width, self._fitted_width = False, 1, 0
        self.saved = state.load(cfg.data_dir)   # how Hydroxy was left
        self.map_view = self.saved["map_view"]  # which map layout is picked
        self.tab_restored = self.saved["tab"]
        # True once launch has put things back (or there is nothing to put back): only then is the
        # connection in use saved over the one from last time
        self._restored = False
        self._restore_tries = 0
        self.vpn_shown: set[str] = set()  # which VPN locations are revealed; nothing is until asked
        self.addr_until = 0.0             # addresses on the map show until this time (monotonic); never saved
        self.tun_programs: list = []      # (program, open connections) seen on this PC, for the TUN map
        self._progs_at = 0.0
        self.exceptions: list = exceptions.load(cfg.data_dir)   # programs the owner lists as skipping the tunnel
        self.hop_results: list = []       # the last per-point test results, this window only
        self.hop_leaks: tuple = ()        # failed tests, as the exposure rules read them
        self.jobs: queue.Queue = queue.Queue()
        self.busy: set[str] = set()
        self.shown: str | None = None  # what is on screen; redraw only when it changes
        self.core_log: tk.Text | None = None
        self.say_checked = False

        self.title(f"Hydroxy {VERSION}")
        self.apply_icon()  # replaces the default feather in the title bar and taskbar
        self.configure(bg=BG)
        self.icon_var = tk.StringVar(self, value=chosen_icon(cfg.data_dir))
        self.route_var = tk.StringVar(self)  # one for the window's life, never freed mid-run
        self.geometry("1060x800")
        self.minsize(940, 560)
        self._build_chrome()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(60, self._poll)
        self.refresh_local()
        self.after(REFRESH_MS, self._tick)
        self.after(SUPERVISE_MS, self._supervise_tick)
        self.after(60_000, self._auto_leak_tick)
        self._read_proxy()
        self.render()
        self.after(LIVE_MS, self._live_tick)
        self.after(100, self._pi_tick)
        self.bind("<Configure>", self._window_changed, add="+")

    # ---------- built-in core ----------
    def _core_toggle(self) -> None:
        if self.core.running or self.core.want_running:
            if not messagebox.askokcancel("Stop the core",
                    "Stop the core that Hydroxy started? Only that process will be stopped."):
                return
            self.footer.configure(text=self.core.stop())
            self.live.forget()
            if self._proxy_points_here() and messagebox.askokcancel(f"{OS} proxy",
                    f"The {OS} system proxy still points at the stopped core, so apps using it have "
                    f"no internet. Turn the {OS} proxy off?"):
                self._proxy_off()
            self.refresh_local()
        else:
            if self._core_start_pending():
                return
            if not messagebox.askokcancel("Start the core",
                    "Start Hydroxy's core as your normal user, listening only on 127.0.0.1:"
                    f"{self.cfg.clash_mixed_port}. No admin rights, no service, no TUN. "
                    "The profile is copied into Hydroxy's folder and tested first."):
                return
            self._start_core(self._core_started)
        self.render()

    def _core_start_pending(self) -> bool:
        if "core" in self.busy:
            self.footer.configure(text="The core's settings are still being tested. Try again in a moment.")
            return True
        return False

    def _start_core(self, started) -> None:
        self.core.request_start()
        self.live.forget()
        self.footer.configure(text="Testing the core's settings...")
        self.render()
        self._run("core", self.core.prepare, lambda prepared: self._core_prepared(prepared, started))

    def _core_prepared(self, prepared, started) -> None:
        if self.quitting or not self.core.want_running:
            self.core.scrub()
            return
        message = self.core.launch(prepared)
        if not self.core.running:
            self.core.want_running = False
        started(message)

    def _core_started(self, message: str, warn: bool = True) -> None:
        self.footer.configure(text=message)
        if warn and not self.core.running:
            messagebox.showwarning("Core not started", message)
        self.refresh_local()
        self.render()

    def _programs_tick(self) -> None:
        """Every five seconds, while the TUN picture is on screen: which programs hold internet connections."""
        tun = getattr(getattr(self, "view", None), "_tun", None) or {}
        if tun.get("state") != "on":
            return
        now = time.monotonic()
        if now - self._progs_at < 5.0 or "tun-programs" in self.busy:
            return
        self._progs_at = now
        from . import perapp

        def work():
            conns, names = self.facts.established()
            return perapp.programs_summary(conns, names)
        self._run("tun-programs", work, self._set_programs)

    def _set_programs(self, found: list) -> None:
        self.tun_programs = found

    def _live_tick(self) -> None:
        if not self.lite and self.state() not in ("withdrawn", "iconic"):
            if self.tab == "home":
                self._programs_tick()
            self._read_proxy()  # a registry read; the screen must follow the switch, even if changed elsewhere
            home.poll(self)
            self.render()
        self.after(LIVE_MS, self._live_tick)

    def _read_proxy(self) -> None:
        try:
            self.proxy_state = self.facts.system_proxy()
        except OSError:
            self.proxy_state = (False, "")

    def _proxy_points_here(self) -> bool:
        self._read_proxy()
        enabled, server = self.proxy_state
        return enabled and server == f"127.0.0.1:{self.cfg.clash_mixed_port}"

    def _proxy_off(self) -> None:
        actions.run_action("clear_system_proxy", "clear_system_proxy", self.cfg)
        self._read_proxy()

    def apply_icon(self) -> None:
        icon = icon_file(choice=chosen_icon(self.cfg.data_dir))
        if icon:
            try:
                self.iconbitmap(default=str(icon))
            except tk.TclError:
                pass  # a missing icon must never stop the app

    def set_icon(self, name: str) -> None:
        """Remember the colour, change this window now and update the Desktop shortcut."""
        choose_icon(self.cfg.data_dir, name)
        self.icon_var.set(name)
        self.apply_icon()
        icon = icon_file(choice=name)
        if self.tray is not None and icon:
            self.tray.set_icon(icon)
        self.footer.configure(text="Updating the shortcut...")
        self._run("icon", lambda: install(name), lambda message: self.footer.configure(
            text="Icon changed. Desktop shortcut updated." if message == "Desktop shortcut created."
            else "Icon changed. Menu entry updated." if message == "Added to your applications menu."
            else f"Window icon changed. Shortcut: {message}"))

    def set_map_option(self, name: str, on: bool) -> None:
        """Remember a map switch ("animate"). A marker file means off."""
        setattr(self, f"map_{name}", on)
        marker = Path(self.cfg.data_dir) / f"map_{name}_off"
        try:
            if on:
                marker.unlink(missing_ok=True)
            else:
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.touch()
        except OSError:
            self.footer.configure(text="That setting could not be saved.")

    # ---------- one switch: proxy, VPN, both or neither ----------
    def connection_mode(self) -> str:
        return modes.current(self.core.running, self._proxy_points_here_cached(), self._vpn_status())

    def _vpn_status(self) -> str | None:
        """The VPN app's state; without the VPN app in use it counts as disconnected."""
        status = self.data.get("mullvad")
        return status if self.cfg.mullvad_enabled or status is not None else "disconnected"

    def _proxy_points_here_cached(self) -> bool:
        enabled, server = self.proxy_state
        return enabled and server == f"127.0.0.1:{self.cfg.clash_mixed_port}"

    # ---------- the WireGuard tunnel ----------
    def _pi_tick(self) -> None:
        self.after(PI_MS, self._pi_tick)
        if self.lite and not (self.pi.want or self.pi.took):    # nothing to wait for: stay quiet while you play
            return
        self.read_pi()

    def read_pi(self) -> None:
        from . import nic
        if nic.available():                   # NIC = the TUN service over the core's WireGuard (keeps per-app rules)
            self._run("pi_state", lambda: {"state": nic.state()}, lambda result: self._on_pi(result["state"]))
        elif wgpc.script_path() is not None:
            self._run("pi_state", wgpc.read, lambda result: self._on_pi(result["state"]))

    def _on_pi(self, found: str) -> None:
        if self.quitting:
            return      # Quit is taking the tunnel down: nothing may be handed back on the way out
        wanted = self.pi.want
        before = self.pi.state
        failure = self.pi.update(found)
        if failure:
            self.footer.configure(text=failure)
        if before is not None and self.pi.state != before:
            self._nic_changed()
        if wanted == "on" and not self.pi.want and not failure and self._proxy_points_here():
            self._proxy_off()               # only now: until the tunnel is proven the proxy keeps working
            self.pi.took.add("proxy")
            self.pi.save()
        if found == "off" and not self.pi.want and self.pi.took:
            self._give_back_after_pi()
        if found == "off" and not self.pi.want and self.after_pi_off:
            mode, self.after_pi_off = self.after_pi_off, ""
            self.set_connection_mode(mode)         # Split or Off, chosen while Everywhere was on
        if isinstance(self.view, home.HomeView) and not self.lite:
            self.view.refresh()

    def _give_back_after_pi(self) -> None:
        took, self.pi.took = self.pi.took, set()
        self.pi.save()
        if "vpn" in took:
            actions.run_action("mullvad_connect", "mullvad_connect", self.cfg)
        if "proxy" in took and self.core.running:
            self._read_proxy()
            if not self.proxy_state[0]:
                actions.run_action("set_system_proxy_clash", "set_system_proxy_clash", self.cfg)
                self._read_proxy()

    def pi_blocks(self, what: str, quiet: bool = False) -> bool:
        """True while the WireGuard tunnel (Everywhere) holds the traffic: the VPN, proxy and TUN cannot share it."""
        if self.pi.state is None and wgpc.script_path() is not None:
            self.pi.state = wgpc.read()["state"]      # asked before the first reading arrived
        if not self.pi.busy():
            return False
        if not quiet:
            messagebox.showinfo(what, f"{what} cannot run beside Everywhere (the WireGuard tunnel). Switch Everywhere off first.")
        return True

    def set_connection_mode(self, mode: str) -> None:
        if mode in ("vpn", "both") and not self.cfg.mullvad_enabled:
            self.footer.configure(text="The VPN app is not set up, so this mode is not available.")
            return
        self._read_proxy()
        status = self._vpn_status()
        if status is None:
            self.footer.configure(text="The VPN state is not known yet. Try again in a moment.")
            return
        steps = modes.plan(mode, self.core.running, self._proxy_points_here_cached(), status)
        if not steps:
            self.footer.configure(text=f"Already set to {modes.MODES[mode]}.")
            return
        if {"proxy_on", "vpn_connect"} & set(steps) and self.pi_blocks(modes.MODES[mode]):
            return
        if "core_start" in steps and self._core_start_pending():
            return
        text = (modes.ABOUT[mode] + "\n\nHydroxy will:\n"
                + "\n".join(f"{n}. {modes.STEP_WORDS[s]}" for n, s in enumerate(steps, 1)))
        if "vpn_disconnect" in steps:
            text += "\n\nIf the VPN's kill switch (lockdown mode) is on, disconnecting blocks all internet."
        if not messagebox.askokcancel(f"Switch to {modes.MODES[mode]}", text):
            return
        if "core_start" in steps:
            self._start_core(lambda message: self._mode_core_started(mode, steps, message))
            return
        self.footer.configure(text=f"Switching to {modes.MODES[mode]}...")
        self._run("connection", lambda: modes.run(steps, self._mode_step),
                  lambda result: self._mode_done(mode, result))

    def _mode_core_started(self, mode: str, steps: list, message: str) -> None:
        if not self.core.running:
            self.footer.configure(text=message)
            messagebox.showwarning("Core not started", message + "\n\nNothing else was changed.")
            return
        self.footer.configure(text=f"Switching to {modes.MODES[mode]}...")
        self._run("connection", lambda: modes.run([s for s in steps if s != "core_start"], self._mode_step),
                  lambda result: self._mode_done(mode, result))

    def _mode_step(self, step: str) -> tuple[bool, str]:
        """One step, off the window's thread. The VPN steps check that the VPN really got there."""
        if step in ("proxy_on", "proxy_off"):
            action = "set_system_proxy_clash" if step == "proxy_on" else "clear_system_proxy"
            result = actions.run_action(action, action, self.cfg)
            return bool(result.get("ok")), result.get("message", "")
        verb = "connect" if step == "vpn_connect" else "disconnect"
        ok, text = vpn.run(vpn.command(verb))
        if not ok:
            return False, text.strip()[:140]
        wanted = "connected" if verb == "connect" else "disconnected"
        for _ in range(40):
            _, status = vpn.run([vpn.TOOL, "status"])
            if status.strip().lower().startswith(wanted):
                return True, ""
            time.sleep(0.5)
        return False, f"the VPN did not report {wanted} within 20 seconds"

    def _mode_done(self, mode: str, result: tuple[bool, str]) -> None:
        ok, message = result
        self._read_proxy()
        self.live.sites.clear()
        self.live.ip = None
        self.extra.pop("vpn", None)
        self.footer.configure(text=f"Now: {modes.MODES[mode]}." if ok else message)
        if not ok:
            messagebox.showwarning("Not switched", message)
        self.refresh_local()
        self.render()

    def run_startup(self) -> None:
        """Close an older Hydroxy and its core, then make sure a core is running."""
        core_name = Path(self.cfg.core_path).name
        cfg_file = self.core.work_dir.resolve() / "config.yaml"
        self.footer.configure(text="Starting...")

        def work():
            try:
                return startup.clean_up(core_name, cfg_file)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                # the check failing must not stop the core from starting
                return startup.Cleanup(f"Could not check for an older Hydroxy ({type(exc).__name__}).", False)

        self._run("startup", work, self._on_startup)

    def _on_startup(self, result: startup.Cleanup) -> None:
        text = result.message
        warning = self._proxy_left_on_last_time()
        if warning:
            text = f"{warning} {text}".strip()
        self._offer_tunnel_start()
        if not self.core.running:
            self._start_core(lambda message: self._core_started(f"{text} {message}".strip(), warn=False))
        else:
            self.footer.configure(text=text)
        self.refresh_local()
        self.render()
        self.after(RESTORE_MS, self._restore_tick)
        if sys.platform == "win32":     # the TUN service that came with this Hydroxy is newer than the installed one
            self.after(4000, lambda: getattr(self.view, "offer_tun_update", lambda: None)())

    # ---------- coming back as it was left ----------
    def restore_window(self) -> None:
        """Window size and place, and the page that was open. Called once, before the window is shown."""
        found = self.saved["geometry"]
        if found:
            size, _, place = found.partition("+")
            x, _, y = place.partition("+")
            on_screen = x.isdigit() and y.isdigit() and int(x) < self.winfo_screenwidth() - 100 \
                and int(y) < self.winfo_screenheight() - 100
            self.geometry(found if on_screen else size.split("-")[0])   # never come back off screen
        if self.saved["zoomed"]:
            if sys.platform == "win32":
                self.state("zoomed")
            else:
                self.attributes("-zoomed", True)
        self.live.auto_ping = self.saved["auto_ping"]
        if self.saved["tab"] != self.tab:
            self.show_tab(self.saved["tab"])

    def remember(self) -> None:
        """Save how things are now, when something changed."""
        now = dict(self.saved)
        if self.state() == "normal":
            now["geometry"] = self.geometry()
        if self.state() in ("normal", "zoomed"):
            now["zoomed"] = self.state() == "zoomed"
        now.update(tab=self.tab if self.tab in state.TABS else now["tab"], map_view=self.map_view,
                   auto_ping=self.live.auto_ping)
        if self._restored:
            if self.core.running and self.live.mode in ("rule", "global", "direct"):
                now["mode"] = self.live.mode
            now["connection"] = self.connection_mode() or now["connection"]
        if now != self.saved or not (Path(self.cfg.data_dir) / state.FILE).exists():
            self.saved = now
            self._write_state()

    def _write_state(self) -> None:
        try:
            state.save(self.cfg.data_dir, self.saved)
        except OSError:
            self.footer.configure(text="Hydroxy could not save how it was left.")

    def set_proxy_on_start(self, on: bool) -> None:
        self.saved["proxy_on_start"] = on
        self._write_state()
        self.shown = None
        self.render()

    def _restore_tick(self) -> None:
        if self._restored or self._restore_tries >= RESTORE_TRIES:
            self._restored = True
            return
        self._restore_tries += 1
        self.restore_last_state()
        if not self._restored:
            self.after(RESTORE_MS, self._restore_tick)

    def restore_last_state(self) -> None:
        """Once per launch, and only after Hydroxy's own core is healthy, so Windows is never pointed at
        something that cannot carry it. The proxy follows the owner's "turn on at start" switch; the VPN is
        only reconnected after a yes, and nothing is ever disconnected to match the past."""
        if self._restored or not self.core.health_ok():
            return
        vpn_state = self.data.get("mullvad")
        if self.cfg.mullvad_enabled and vpn_state not in ("connected", "disconnected"):
            return   # the VPN's state is not known yet
        if self.link_declined:
            # Cancel or X on "Start the gateway connection?": nothing is brought back, not the mode, the proxy,
            # the connection mode or the VPN. The owner switches on what they want.
            self._restored = True
            self.footer.configure(text="Nothing was switched back on: the SSH proxy link stays off and your internet "
                                       "goes out directly.")
            return
        view = self.view if isinstance(self.view, home.HomeView) else None
        wanted_mode = self.saved["mode"]
        if wanted_mode and self.live.mode and wanted_mode != self.live.mode:
            if view:
                view.set_mode(wanted_mode)
            else:
                self._restore_mode(wanted_mode)
        self._restored = True
        if self.pi_blocks("Restoring last time", quiet=True):
            return      # the tunnel outlived the restart: leave the proxy and the VPN as it left them
        last = self.saved["connection"]
        self._read_proxy()
        enabled, server = self.proxy_state
        if self.saved["proxy_on_start"]:
            if enabled and server != f"127.0.0.1:{self.cfg.clash_mixed_port}":
                self.footer.configure(text=f"{OS} is set to another proxy, so Hydroxy left it as it is.")
            elif not enabled:
                result = actions.run_action("set_system_proxy_clash", "set_system_proxy_clash", self.cfg)
                self._read_proxy()
                self.footer.configure(text=f"{OS} proxy turned on at start (you can switch this off in Settings)."
                                      if result.get("ok") else f"The proxy was not turned on: {result.get('message')}")
        elif last in ("proxy", "both") and not enabled:
            self.set_connection_mode("proxy" if last == "proxy" else "both")   # it asks before changing anything
            return
        if last in ("vpn", "both") and vpn_state == "disconnected" and messagebox.askokcancel(
                "Reconnect the VPN?", "The VPN was connected when you last used Hydroxy. Connect it now?"):
            self._run("vpn-change", lambda: vpn.run(vpn.command("connect")), lambda _result: self.refresh_local())
        self.render()

    def _restore_mode(self, mode: str) -> None:
        """The saved routing mode, when the Overview page is not the one open."""
        controller, route = self.core.controller, self.live.chosen
        if controller:
            self._run("mode", lambda: controller.set_mode(mode, route), lambda _: None)

    # ---------- tray, closing and exiting ----------
    def enable_tray(self) -> bool:
        icon = icon_file(choice=chosen_icon(self.cfg.data_dir))
        if not icon:
            return False
        icon_tray = tray.Tray(icon, self.tray_events, on_session_end=self._session_end)
        if not icon_tray.start_and_wait():
            return False
        self.tray = icon_tray
        return True

    def destroy(self) -> None:
        self.closed = True
        if self.tray is not None:
            self.tray.stop()  # removes the tray icon
            self.tray = None
        for timer in self.tk.splitlist(self.tk.call("after", "info")):
            self.tk.call("after", "cancel", timer)  # no timer may fire into a closed window
        super().destroy()

    def close(self) -> None:
        """The X button. Hydroxy and its core keep running; only the window is hidden."""
        self.remember()
        if self.tray is None or not self.tray.ok:
            # Without a tray icon a hidden window could never be reached again.
            if messagebox.askokcancel("Close Hydroxy", "The tray icon is not available. Quit Hydroxy?"
                                      if sys.platform == "win32" else "Quit Hydroxy? The core stops too."):
                self.quit_app()
            return
        self.withdraw()
        self.enter_lite()
        if not self.told_about_tray:
            self.told_about_tray = True
            self.tray.notice("Hydroxy is still running",
                             "The X button only hides it. To stop everything press Quit, or right-click this icon.")

    def enter_lite(self) -> None:
        """Throw the screen away. The core keeps running; Hydroxy only waits for the tray."""
        self.lite = True
        self.vpn_shown.clear()
        for widget in self.inner.winfo_children():
            widget.destroy()
        self.view = None
        self.core_log = None
        self.shown = None

    def leave_lite(self) -> None:
        if self.lite:
            self.lite = False
            self.render()

    def show_window(self) -> None:
        self.leave_lite()
        self.deiconify()
        self.lift()
        self.focus_force()
        self.refresh_local()

    link_declined = False   # at launch the owner said no (Cancel or X) to switching the SSH proxy link back on
    quitting = False        # Quit accepted: nothing may be switched back on from here
    asking = False          # the Quit question is open
    closed = False
    exit_requested = False

    _offering = False        # the gateway-start dialog is open; never stack a second one

    def _offer_tunnel_start(self) -> None:
        """The last Quit switched the SSH proxy link off: switch it on again, which needs the administrator prompt."""
        if self._offering or self.link_declined:
            return
        if not shutdown.must_start_again(self.cfg):
            return
        self._offering = True
        try:
            answer = messagebox.askokcancel("Start the gateway connection?", "Quit switched off the SSH proxy link to your "
                                            "gateway. Start it again? Windows asks for permission once.")
        finally:
            self._offering = False
        if not answer:
            # Cancel or X: nothing is started. And since the link stays off, nothing may point Windows at a route
            # that needs it, or the internet would break. Drop the marker so this is a one-time offer, not a nag on
            # every launch (an unanswered marker made the dialog reappear each start, which read as an endless loop).
            self.link_declined = True
            shutdown.clear_marker(self.cfg.data_dir)
            self._leave_internet_working()
            self.footer.configure(text="The SSH proxy link stays off, so the system proxy stays off and your internet "
                                       "goes out directly. Turn it back on from Hydroxy when you want it.")
            return
        if not shutdown.launch(shutdown.start_params(self.cfg), hwnd=self.winfo_id()):
            self.footer.configure(text="Windows did not give permission. The SSH proxy link stays off.")
            return
        self._run("tunnel-start", lambda: shutdown.started_again(self.cfg),
                  lambda said: self.footer.configure(text=said))

    def _route_needs_link(self) -> bool:
        from . import services
        try:
            return services.ssh_and_warp_in_use(self.cfg)[0]
        except Exception:
            return True             # not known: assume it does, so the internet is never left pointing at it

    def _leave_internet_working(self) -> None:
        """The SSH proxy link is off: a system proxy that points at Hydroxy, with a route over that link, carries
        nothing. Switch it off so apps go out directly."""
        try:
            if self._route_needs_link() and self._proxy_points_here():
                self._proxy_off()
        except Exception:
            pass

    def quit_app(self) -> None:
        """Quit: stop everything (one administrator prompt when TUN or a tunnel is running), then exit."""
        if self.quitting or self.asking:
            return
        self.asking = True
        try:
            self._quit()
        finally:
            self.asking = False

    def _quit(self) -> None:
        if self.pi.want == "on":    # its script is still working and would bring the tunnel up after Hydroxy is gone
            self.show_window()
            messagebox.showwarning("Not quit", "The WireGuard tunnel is still starting. Wait until it says ON or OFF, "
                                               "then press Quit.")
            return
        found = shutdown.find(self.cfg)
        if not shutdown.needs_admin(found):
            self.exit_app()
            return
        if sys.platform != "win32":
            self._quit_linux(found)
            return
        self.show_window()
        lines = "\n".join(f"- {line}" for line in shutdown.words(found) + [f"Hydroxy's core and the {OS} proxy"])
        verge = "\n\nClash Verge is open and uses the same SSH proxy link. It will lose it." if found["verge"] else ""
        if not messagebox.askokcancel("Quit Hydroxy", f"Quitting stops:\n{lines}\n\nWindows asks for permission once. "
                                      f"After that your internet goes out directly, not protected. The SSH proxy link stays off "
                                      f"until you open Hydroxy again.{verge}"):
            return
        script = wgpc.script_path()
        if not shutdown.launch(shutdown.admin_params(found, self.cfg, script), hwnd=self.winfo_id()):
            messagebox.showwarning("Not quit", "Windows did not give permission, so nothing was stopped. "
                                               "Hydroxy stays open.")
            return
        self.quitting = True
        if found["tunnel"]:
            shutdown.mark_stopped(self.cfg.data_dir)    # now: the tasks are switched off even if something else fails
        if isinstance(self.view, home.HomeView):        # TUN going off must not bring the proxy or VPN back
            self.view._restore_proxy = self.view._restore_vpn = False
        self.tun_hand_over = set()
        self.footer.configure(text="Quitting: stopping TUN and the tunnels...")

        def wait():
            try:
                return shutdown.wait_gone(self.cfg, switched_off=found["tunnel"])
            except Exception:
                return found        # unknown: say it may still be running
        self._run("quit", wait, self._on_quit)

    def _quit_linux(self, found: dict) -> None:
        if not found["pi"]:
            self.exit_app()
            return
        self.show_window()
        if not messagebox.askokcancel("Quit Hydroxy", f"Quitting stops:\n- The WireGuard tunnel\n- Hydroxy's core and the "
                                      f"{OS} proxy\n\n{OS} asks for your administrator password once. The tunnel script "
                                      "runs through pkexec. After that your internet goes out directly, not protected."):
            return
        done, text = wgpc.launch("down", wgpc.script_path(), popen=subprocess.Popen)
        if not done:
            messagebox.showwarning("Not quit", f"{text} Hydroxy stays open.")
            return
        self.quitting = True
        self.footer.configure(text="Quitting: taking the WireGuard tunnel down. Type your password when asked.")

        def wait():
            try:
                return _tunnel_down()
            except Exception:
                return False
        self._run("quit", wait, self._on_tunnel_down)

    def _on_tunnel_down(self, gone: bool) -> None:
        if not gone:
            self.quitting = False
            self.footer.configure(text="The WireGuard tunnel did not stop. Hydroxy stays open.")
            return
        self.exit_app()

    def _on_quit(self, left: dict) -> None:
        self.quitting = False
        if shutdown.needs_admin(left):
            still = "\n".join(f"- {line}" for line in shutdown.words(left))
            if not messagebox.askyesno("Still running", f"These did not stop:\n{still}\n\n"
                                       "Everything else is already stopped. Close Hydroxy anyway?"):
                self.footer.configure(text=f"Not everything stopped. Hydroxy stays open. The {OS} proxy and VPN were "
                                           "not switched back, so check them.")
                self._offer_tunnel_start()      # what did stop may be what Hydroxy still needs
                return
        self.exit_app()

    def exit_app(self) -> None:
        """A real exit: stop the core Hydroxy started, and never leave Windows pointing at it."""
        # Each step is allowed to fail: an exit that stops half way leaves the window open and the tray dead.
        if self.hard_exit_after:            # whatever hangs below, the process still ends (Windows ends the core with it)
            timer = threading.Timer(self.hard_exit_after, self._hard_exit)
            timer.daemon = True
            timer.start()
        try:
            self.remember()   # before the proxy is turned off, so next time knows it was on
        except Exception:
            pass
        try:
            ours = self._proxy_points_here()
        except Exception:
            ours = False
        try:
            self.core.stop()
        except Exception:
            try:
                self.core.force_stop()      # the core must not outlive Hydroxy
            except Exception:
                pass
        if ours:
            try:
                self._proxy_off()
            except Exception:
                self._mark_proxy_left_on()
        self.closed = True
        try:
            self.destroy()
        except Exception:
            self.quit()

    def _mark_proxy_left_on(self) -> None:
        try:
            (Path(self.cfg.data_dir) / PROXY_LEFT_ON).touch()
        except OSError:
            pass

    def _proxy_left_on_last_time(self) -> str:
        marker = Path(self.cfg.data_dir) / PROXY_LEFT_ON
        try:
            if not marker.is_file():
                return ""
            marker.unlink()
        except OSError:
            return ""
        return (f"Hydroxy could not switch the {OS} proxy off when it last quit. "
                "If apps have no internet, switch the system proxy off by hand.")

    hard_exit_after: float | None = None    # set by main(): seconds after Exit before the process is ended outright

    @staticmethod
    def _hard_exit() -> None:
        import os
        os._exit(0)

    def _session_end(self) -> None:
        """Windows is signing out or shutting down. Runs on the tray thread: no window calls."""
        enabled, server = self.proxy_state
        self.core.stop()
        if enabled and server == f"127.0.0.1:{self.cfg.clash_mixed_port}":
            actions.run_action("clear_system_proxy", "clear_system_proxy", self.cfg)

    def _read_tray(self) -> bool:
        """Handle clicks on the tray icon. False once the app has exited."""
        while not self.tray_events.empty():
            event = self.tray_events.get_nowait()
            if event == "exit":
                self.quit_app()
                if self.closed:
                    return False
                continue
            self.show_window()
        return True

    def _supervise_tick(self) -> None:
        self.remember()
        msg = self.core.supervise(restart=self._restart_core)
        if msg:
            self.footer.configure(text=msg)
        if self.tab == "core":
            self.render()
        self.after(SUPERVISE_MS, self._supervise_tick)

    def _restart_core(self) -> None:
        self._start_core(self._core_restarted)

    def _core_restarted(self, message: str) -> None:
        self.footer.configure(text=message)
        if self.tab == "core":
            self.render()

    def _view_core(self) -> None:
        card = self._card()
        state = "running" if self.core.health_ok() else ("starting" if self.core.running else "stopped")
        color = OK if state == "running" else (WAIT if state == "starting" else MUTED)
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x")
        tk.Label(row, text="●", fg=color, bg=CARD, font=("Segoe UI", 12)).pack(side="left", padx=(0, 10))
        _label(row, f"Core: {state}", FG, BOLD).pack(side="left")
        if self.core.pid:
            _label(row, f"process {self.core.pid}", MUTED, SMALL).pack(side="right")
        _label(card, f"Listens on 127.0.0.1:{self.cfg.clash_mixed_port} only. {self.core.message}", MUTED, SMALL).pack(fill="x", pady=(6, 8))
        btns = tk.Frame(card, bg=CARD)
        btns.pack(anchor="w")
        running = self.core.running or self.core.want_running
        _button(btns, "Stop core" if running else "Start core", self._core_toggle, primary=not running).pack(side="left")
        from . import logkeep
        keep = logkeep.keep(self.cfg.data_dir)
        logs = tk.Frame(card, bg=CARD)
        logs.pack(anchor="w", pady=(10, 0))
        _label(logs, "Keep logs between sessions", FG, SMALL).pack(side="left", padx=(0, 6))
        keep_btn = _button(logs, "ON" if keep else "OFF", lambda: (logkeep.set_keep(self.cfg.data_dir, not keep), self.render()))
        keep_btn.configure(bg=ACCENT if keep else HOVER)
        keep_btn.pack(side="left", padx=(0, 16))
        Tip(keep_btn, "OFF: the log starts empty each time the core starts. ON: it is kept, up to 10 MB plus one older "
                      "copy. Keys and passwords are never written; the sites you visit are, so keep it off unless you "
                      "need it.")
        _button(logs, "Open log folder", lambda: _open_folder(self.cfg.data_dir)).pack(side="left", padx=(0, 8))
        _button(logs, "Clear logs", lambda: (logkeep.clear(self.core.log_file), self.render())).pack(side="left")
        self.core_log = tk.Text(self.inner, height=16, bg="#0c0e12", fg="#b9c0cc", font=(mono_family(), 9),
                                relief="flat", bd=0, wrap="none", padx=10, pady=8)
        self.core_log.pack(fill="x", padx=2, pady=(6, 0))
        self._fill_log()

    def _fill_log(self) -> None:
        """Update the log text in place so the buttons above it are not rebuilt."""
        log = self.core_log
        text = "\n".join(self.core.log_lines()) or "No log yet. Secrets are hidden before they reach this view or the log file."
        old = log.get("1.0", "end-1c")
        if old == text:
            return
        follow = not old or log.yview()[1] >= 0.99
        log.configure(state="normal")
        log.delete("1.0", "end")
        log.insert("1.0", text)
        log.configure(state="disabled")
        if follow:
            log.see("end")

    # ---------- layout ----------
    def _build_chrome(self) -> None:
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=20, pady=(16, 8))
        self.heading = _label(top, "Hydroxy", FG, ("Segoe UI Semibold", 24), bg=BG)
        self.heading.pack(side="left")
        # the version; a click shows which build is running, and hides it again
        version = _label(top, f"v{VERSION}", MUTED, SMALL, bg=BG)
        version.pack(side="left", padx=(10, 0), pady=(10, 0))
        version.configure(cursor="hand2")
        version.bind("<Button-1>", lambda _e: version.configure(
            text=f"v{VERSION}" if "build" in version.cget("text") else f"v{VERSION} · build {BUILD}"))
        Tip(version, "Click to show or hide the build time.")

        self.summary = _label(top, "", MUTED, SMALL, bg=BG)      # beside the name, where the status used to be
        self.summary.pack(side="left", padx=(16, 0), pady=(10, 0))

        self.header_slot = tk.Frame(self, bg=BG)    # under the name: the Overview puts STATUS_CORE here
        self.header_slot.pack(fill="x", padx=20)
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=16, pady=(10, 4))
        self.sub_bar = tk.Frame(self, bg=BG)
        self.tab_buttons: dict[str, tk.Button] = {}
        for key, text in MAIN_TABS:
            self.tab_buttons[key] = self._tab_button(bar, key, text, FONT)
        self.diag_button = self._tab_button(bar, "status", "Advanced", FONT)
        for key, text in DETAIL_TABS:
            self.tab_buttons[key] = self._tab_button(self.sub_bar, key, text, SMALL)
        self.net_btn = _button(self.sub_bar, "Network tests", self.refresh_network)
        self.net_btn.pack(side="right", padx=(8, 0))
        Tip(self.net_btn, "Sends requests through your own proxy route to a Cloudflare trace page to check the exit IP, WARP and leaks. Only runs when you press it.")
        self.refresh_btn = _button(self.sub_bar, "Refresh", self.manual_refresh)
        self.refresh_btn.pack(side="right")
        self.bar = bar
        # the main buttons: on the tab row, at the far right, on every tab
        self.quit_btn = _button(bar, "Quit", self.quit_app)
        self.quit_btn.pack(side="right", padx=(8, 0))
        Tip(self.quit_btn, "Stops Hydroxy and everything it uses: TUN, the WireGuard tunnel, the SSH proxy link and the core. "
                           "The X button only hides the window.")
        self.check_btn = _button(bar, "Run full check", self.run_full_check, primary=True)
        self.check_btn.pack(side="right")
        self.core_btn = _button(bar, "Start core", self._core_toggle)
        self.core_btn.pack(side="right", padx=8)
        self.tunnel_btn = _button(bar, "SSH proxy link: checking", lambda: self.do_action("start_ssh_tunnel"))
        self.tunnel_btn.configure(state="disabled")
        if sys.platform == "win32" and self.cfg.tunnel_task:    # only with a tunnel task of your own
            self.tunnel_btn.pack(side="right")
        Tip(self.tunnel_btn, "An encrypted SSH connection to your gateway that carries proxy apps only (not the whole "
                            "computer: that is NIC). The SSH proxy routes need it.")
        # the connection's status: on the tab row too, just left of the main buttons
        self.status_dot = tk.Label(bar, text="●", bg=BG, fg=MUTED, font=("Segoe UI", 18))   # right of the words
        self.status_dot.pack(side="right", padx=(8, 16))
        words = tk.Frame(bar, bg=BG)
        words.pack(side="right")
        self.status_title = _label(words, "", FG, BOLD, bg=BG)
        self.status_title.pack(anchor="e")
        self.status_detail = _label(words, "", MUTED, SMALL, bg=BG)
        self.status_detail.pack(anchor="e")

        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=16)
        self.canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._resized)
        self.bind_all("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-e.delta / 120), "units"))
        self.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-1, "units"))   # the wheel on Linux
        self.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(1, "units"))

        self.footer = _label(self, "Hydroxy sends nothing to the internet until you press a test, ping or check button.", MUTED, SMALL, bg=BG)
        self.footer.pack(fill="x", padx=20, pady=(6, 12))

    def _resized(self, event) -> None:
        # Fitting the page repositions every control on it, far too slow to do at each step of a drag.
        # The page keeps its layout until the size stops changing. Only the very first size fits at once.
        self._page_width = event.width
        if not self._page_fitted:
            self._fit_page()
        if self._settle is not None:
            self.after_cancel(self._settle)
        self._settle = self.after(SETTLE_MS, self._settled)

    def _settled(self) -> None:
        self._settle = None
        self._fit_page()
        self.update_idletasks()   # so the column check below sees the new width
        if self.tab == "home" and self.shown != self._view_state():
            self.render()  # crossed between one and two columns: rebuild once, not at every step

    def _fit_page(self) -> None:
        self._page_fitted, self._fitted_width = True, self._page_width
        self.canvas.itemconfigure(self.window_id, width=self._page_width)

    def _window_changed(self, event) -> None:
        """The window itself moved or changed size. Events from things inside it also arrive here."""
        map_view = getattr(self.view, "scene", None)
        if event.widget is self and map_view is not None:
            map_view.hold_until = time.perf_counter() + SETTLE_MS / 1000

    def wide(self) -> bool:
        # the width the page was last fitted to, so the layout never changes in the middle of a drag
        return (self._fitted_width or self.canvas.winfo_width()) >= WIDE_PX

    def update_header(self) -> None:
        running = self.core.running
        nic_on = self.pi.state == "on"         # NIC carries every app, so the system proxy does not matter
        headline, detail, colour = home.verdict(running, self.live, nic_on)
        if headline == "Working end to end" and not nic_on and not self._proxy_points_here_cached():
            headline, colour = "Hydroxy works, but your PC isn't using it", WARN
            detail += f" {OS} proxy is not set to Hydroxy."
        if not self.proxy_state[0] and self.data.get("mullvad") == "connected":
            # Proxy off with the VPN up is a way of working, not a fault. The VPN tool reports "connected".
            tests = ""
            if running and self.live.sites:
                reached = sum(1 for r in self.live.sites.values() if r["ok"])
                tests = f" Hydroxy's own tests: {reached} of {len(self.live.sites)} websites reached."
            headline, colour = "Your PC is using the VPN", OK
            detail = f"{OS} proxy is off, so Hydroxy's route is not used." + tests
        self.status_dot.configure(fg=colour)
        self.status_title.configure(text=headline)
        self.status_detail.configure(text=detail)
        self.core_btn.configure(text="Stop core" if running or self.core.want_running else "Start core")
        ports = self.data.get("ssh_ports")
        if ports is not None:   # None: not looked yet
            up = {self.cfg.socks_port, self.cfg.warp_forward_port} <= set(ports)
            self.tunnel_btn.configure(text="SSH proxy link: on" if up else "Start SSH proxy link",
                                      state="disabled" if up else "normal")
        # The SSH proxy link only matters to a route that uses it (split routing over the gateway's SSH link).
        # WireGuard is NIC's job, so without such a route the button is hidden.
        if sys.platform == "win32" and self.cfg.tunnel_task:
            wanted = self._route_needs_link()
            if wanted != bool(self.tunnel_btn.winfo_manager()):
                if wanted:
                    self.tunnel_btn.pack(side="right", after=self.core_btn)
                else:
                    self.tunnel_btn.pack_forget()

    def run_full_check(self) -> None:
        if self.tab != "home":
            self.show_tab("home")
        self.view.full_check()

    def _tab_button(self, parent, key: str, text: str, font) -> tk.Button:
        b = tk.Button(parent, text=text, command=lambda: self.show_tab(key), font=font,
                      relief="flat", bd=0, padx=14, pady=5, cursor="hand2", bg=BG, fg=MUTED,
                      activebackground=HOVER, activeforeground=FG)
        b.pack(side="left", padx=2)
        return b

    def _place_chrome(self) -> None:
        """Diagnostics tabs and the two test buttons appear only where they apply."""
        detail = self.tab in DETAIL_KEYS
        self.diag_button.configure(bg=HOVER if detail else BG, fg=FG if detail else MUTED)
        if detail:
            self.sub_bar.pack(fill="x", padx=16, pady=(0, 4), after=self.bar)
        else:
            self.sub_bar.pack_forget()

    # ---------- background jobs ----------
    def _run(self, key: str, fn, on_done) -> None:
        if key in self.busy:
            return
        self.busy.add(key)

        def worker():
            try:
                self.jobs.put((key, on_done, fn(), None))
            except Exception as exc:  # shown in the footer; details never logged
                self.jobs.put((key, on_done, None, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        if not self._read_tray():
            return
        if self.exit_requested:
            self.exit_app()
            if self.closed:
                return
        try:
            while True:
                key, on_done, result, error = self.jobs.get_nowait()
                self.busy.discard(key)
                if error is not None:
                    self.footer.configure(text=f"Could not finish {key}: {type(error).__name__}. Try Refresh.")
                    if key == "net":
                        self._net_button(busy=False)
                else:
                    try:
                        on_done(result)
                    except Exception as exc:    # one late or broken result must not stop every later one
                        self.footer.configure(text=f"Could not finish {key}: {type(exc).__name__}. Try Refresh.")
                if self.closed:
                    return          # that job was Quit: there is no window left
        except queue.Empty:
            pass
        self.after(LITE_POLL_MS if self.lite else POLL_MS, self._poll)

    def _udp_guarded(self) -> bool:
        """NIC or TUN is on, so UDP should not leave this PC outside the route."""
        tun = getattr(getattr(self, "view", None), "_tun", None) or {}
        return self.pi.state == "on" or tun.get("state") == "on"

    def _auto_leak_tick(self) -> None:
        """The UDP / WebRTC test, run quietly, only to prove NIC or TUN still holds UDP in.

        Without NIC or TUN, UDP goes straight out by design, so each quiet run would show this PC's real address
        to a STUN server for nothing. After a leak is found it stays red, and it is not asked again until the
        owner presses UDP / WebRTC leak test."""
        self.after(AUTO_LEAK_MS, self._auto_leak_tick)
        exit_ip = (self.live.ip or {}).get("ip", "")
        if self.lite or not exit_ip:          # not while playing, and not without a known exit to compare with
            return
        if not self._udp_guarded() or any(title == "UDP / WebRTC leak" for title, *_ in self.hop_leaks):
            return
        nic_on = self.pi.state == "on"
        self._run("hoptest-auto", lambda: [hoptest.udp_leak(exit_ip, nic_on=nic_on)], self.merge_hop_results)

    def _nic_changed(self) -> None:
        """NIC came up or went down: an older UDP result and exit address say nothing about the new path."""
        self.hop_results = [r for r in self.hop_results if r.title != "UDP / WebRTC leak"]
        self.hop_leaks = hoptest.leak_facts(self.hop_results)
        self.live.ip = None
        text = getattr(getattr(self, "view", None), "hop_text", None)
        if text is not None and "UDP / WebRTC" in str(text.cget("text")):
            text.configure(text="NIC changed: run the UDP / WebRTC leak test again.", fg=MUTED)

    def merge_hop_results(self, results: list) -> None:
        self.hop_results = hoptest.merge(self.hop_results, results)
        self.hop_leaks = hoptest.leak_facts(self.hop_results)
        self.render()

    def _tick(self) -> None:
        if not self.lite:  # these checks run Windows commands; not while you are playing
            self.refresh_local()
        self.after(REFRESH_MS, self._tick)

    # ---------- data ----------
    def refresh_local(self) -> None:
        self._run("local", lambda: services.local_snapshot(self.cfg, self.facts), self._on_local)

    def manual_refresh(self) -> None:
        self.footer.configure(text="Checking this PC...")
        self.say_checked = True
        self.extra.clear()
        self._load_for_tab(self.tab)
        self.refresh_local()

    def _net_button(self, busy: bool) -> None:
        self.net_btn.configure(text="Testing..." if busy else "Network tests",
                               state="disabled" if busy else "normal")

    def _on_local(self, data: dict) -> None:
        self.data = data
        self.monitor.observe_checks(data["checks"])
        self._read_proxy()
        if data.get("mullvad") == "connected" and self.tab == "home" and not self.lite:
            vpnview.reload(self)   # read-only: which servers, for the shields on the map
        if self.say_checked:
            self.say_checked = False
            self.footer.configure(text=f"Checked this PC at {time.strftime('%H:%M:%S')}.")
        self.render()

    def refresh_network(self) -> None:
        self.footer.configure(text="Running network tests through your own routes...")
        self._net_button(busy=True)
        self._run("net", lambda: services.network_snapshot(self.cfg, self.facts, self.fns), self._on_net)

    def _on_net(self, snap: dict) -> None:
        self.net = snap
        self._net_button(busy=False)
        if self.tab not in ("status", "route", "leaks"):
            self.tab = "route"  # show the results instead of leaving the screen unchanged
        self.monitor.observe_chain(snap["route"]["chain_ok"], self.data.get("killswitch", {}).get("enabled", False))
        self.footer.configure(text="Network tests done. Nothing is kept beyond this window.")
        self.render()

    def _load_extra(self, key: str) -> None:
        if key == "router":
            fn = lambda: router_overview(self.cfg, self.facts.tcp_open, self.facts.dns_servers())
        elif key == "vpn":      # was falling through to the port report, which broke the VPN tab (no "available" key)
            fn = lambda: vpn.read_state(relays=(self.extra.get("vpn") or {}).get("countries"))
        else:
            fn = lambda: build_report(self.facts.listeners())
        self._run(key, fn, lambda r, k=key: (self.extra.__setitem__(k, r), self.render()))

    # ---------- actions ----------
    def do_action(self, action_id: str) -> None:
        if self.quitting:
            return
        act = actions.ACTIONS[action_id]
        if act.kind == "guide":
            messagebox.showinfo(act.title, "\n".join(f"{i}. {s}" for i, s in enumerate(act.steps, 1)))
            return
        if action_id in ("set_system_proxy_clash", "mullvad_connect") and self.pi_blocks(act.title):
            return
        quiet = action_id in ("set_system_proxy_clash", "clear_system_proxy")   # the switch is the owner's yes
        if not quiet and not messagebox.askokcancel(act.title, act.confirm_text):
            return
        self._run("action", lambda: actions.run_action(action_id, action_id, self.cfg),
                  self._on_action_quiet if quiet else self._on_action)

    def _on_action_quiet(self, result: dict) -> None:
        """Same as _on_action but no pop-up on success: the switch itself shows the new state."""
        if not result.get("ok"):
            messagebox.showwarning("Not changed", result.get("message", "Nothing was changed."))
        self._read_proxy()
        self.refresh_local()

    def _on_action(self, result: dict) -> None:
        if result.get("ok"):
            messagebox.showinfo("Done", result.get("message", "Done."))
            self.after(4000, self.refresh_local)   # show the new state without waiting for the next tick
        else:
            messagebox.showwarning("Not changed", result.get("message", "Nothing was changed."))
        self._read_proxy()
        self.refresh_local()

    # ---------- views ----------
    def show_tab(self, key: str) -> None:
        if key != self.tab:
            self.vpn_shown.clear()   # revealed locations are hidden again once you leave
        self.tab = key
        self._load_for_tab(key)
        self.render()

    def _load_for_tab(self, tab: str) -> None:
        key = {"control": "router", "ports": "ports"}.get(tab)
        if key and key not in self.extra:
            self._load_extra(key)

    def _view_state(self) -> str:
        """Everything the current tab draws, so an unchanged screen is left alone."""
        if self.tab == "home":
            return repr((self.tab, self.wide()))  # built once, then refreshed in place
        if self.tab == "connections":
            return repr((self.tab,))
        d = self.data
        if self.tab == "core":
            parts = (self.core.running, self.core.health_ok(), self.core.want_running,
                     self.core.pid, self.core.message)
        else:
            parts = {
                "status": (d.get("checks"), self.net),
                "route": (self.net,),
                "leaks": (self.net,),
                "apps": (d.get("apps"),),
                "control": (d.get("killswitch"), d.get("mullvad"), self.extra.get("router")),
                "history": (d.get("history"),),
                "setup": (editor.stored_text(self), self.core.running),
                "settings": (editor.settings_state(self),),
                "vpn": (repr({k: v for k, v in (self.extra.get("vpn") or {}).items() if k != "countries"}),
                        self.connection_mode(), sorted(self.vpn_shown)),
                "ports": (self.extra.get("ports"),),
            }.get(self.tab, ())
        return repr((self.tab, bool(d), parts))

    def render(self) -> None:
        if self.lite:
            return
        for key, btn in self.tab_buttons.items():
            active = key == self.tab
            btn.configure(bg=HOVER if active else BG, fg=FG if active else MUTED)
        self._place_chrome()
        self.update_header()
        now = self.connection_mode()
        if now and self.footer.cget("text").startswith("Now: "):   # never leave an old mode on screen
            self.footer.configure(text=f"Now: {modes.MODES[now]}.")
        # The Windows proxy being switched off is a choice, not a fault. Pointing elsewhere still counts.
        problems = sum(1 for c in self.data.get("checks", []) if c["ok"] is False
                       and not (c["id"] == "system_proxy" and not self.proxy_state[0]))
        self.summary.configure(
            text="Everything local looks fine." if self.data and problems == 0
            else (f"{problems} local problem(s) to look at." if self.data else "Checking this PC..."),
            fg=OK if self.data and problems == 0 else (BAD if problems else MUTED))
        state = self._view_state()
        if state == self.shown:
            if self.tab == "core":
                self._fill_log()
            elif self.view is not None:
                self.view.refresh()
            return
        new_tab = self.shown is None or not self.shown.startswith(f"({self.tab!r},")
        self.shown = state
        self.view = None
        for w in self.inner.winfo_children():
            w.destroy()
        for w in self.header_slot.winfo_children():   # the Overview's status lives here; other tabs leave it empty
            w.destroy()
        self.header_slot.configure(height=1)           # an emptied frame keeps its old size unless told
        getattr(self, f"_view_{self.tab}")()
        if new_tab:
            self.canvas.yview_moveto(0)

    def _card(self, parent=None) -> tk.Frame:
        # a thin outline round every panel, to match the wireframe map
        f = tk.Frame(parent or self.inner, bg=CARD, padx=16, pady=12, highlightthickness=1,
                     highlightbackground=NYX_LINE, highlightcolor=NYX_LINE)
        f.pack(fill="x", pady=5, padx=2)
        return f

    def _empty(self, text: str) -> None:
        _label(self.inner, text, MUTED, FONT, bg=BG).pack(anchor="w", pady=20, padx=6)

    def _view_status(self) -> None:
        if not self.data:
            return self._empty("Checking this PC...")
        for c in self.data["checks"]:
            if c["id"] == "warp_route" and self.net:
                c = self.net["warp"]
            card = self._card()
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            color = OK if c["ok"] else (BAD if c["ok"] is False else WAIT)
            tk.Label(row, text="●", fg=color, bg=CARD, font=("Segoe UI", 12)).pack(side="left", padx=(0, 10))
            _label(row, c["title"], FG, BOLD).pack(side="left")
            if c["ok"] is False and c.get("action") in actions.ACTIONS:
                btn = _button(row, "Fix", lambda a=c["action"]: self.do_action(a))
                btn.pack(side="right")
                Tip(btn, actions.ACTIONS[c["action"]].tooltip)
            _label(card, c["detail"], MUTED, SMALL).pack(fill="x", pady=(4, 0))
            if c["ok"] is False and c.get("explanation"):
                _label(card, c["explanation"], FG, FONT).pack(fill="x", pady=(6, 0))

    def _view_route(self) -> None:
        if not self.net:
            return self._empty("Press Network tests to see each hop and its exit IP.")
        route = self.net["route"]
        _label(self.inner, "Chain is working." if route["chain_ok"] else "Chain is not working.",
               OK if route["chain_ok"] else BAD, BOLD, bg=BG).pack(anchor="w", padx=6, pady=(4, 2))
        for hop in route["hops"]:
            card = self._card()
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            color = {"up": OK, "down": BAD}.get(hop["status"], WAIT)
            tk.Label(row, text="●", fg=color, bg=CARD, font=("Segoe UI", 12)).pack(side="left", padx=(0, 10))
            _label(row, hop["title"], FG, BOLD).pack(side="left")
            _label(row, hop["exit_ip"] or "no exit IP", MUTED, SMALL).pack(side="right")
            _label(card, hop["detail"], MUTED, SMALL).pack(fill="x", pady=(4, 0))

    def _view_leaks(self) -> None:
        if not self.net:
            return self._empty("Press Network tests to run the leak checks.")
        colors = {"pass": OK, "fail": BAD, "not_tested": WAIT}
        names = {"pass": "PASS", "fail": "FAIL", "not_tested": "NOT TESTED"}
        for t in self.net["leaks"]:
            card = self._card()
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            _label(row, t["title"], FG, BOLD).pack(side="left")
            _label(row, names[t["status"]], colors[t["status"]], BOLD).pack(side="right")
            _label(card, t["reason"], MUTED, SMALL).pack(fill="x", pady=(4, 0))

    def _view_apps(self) -> None:
        if not self.data:
            return self._empty("Checking this PC...")
        _label(self.inner, "Read-only. Games and Steam are kept direct on purpose.", MUTED, SMALL, bg=BG).pack(anchor="w", padx=6, pady=(4, 6))
        colors = {"via proxy": ACCENT, "direct": OK, "direct or other": MUTED}
        for a in self.data["apps"]:
            card = self._card()
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            _label(row, a["app"], FG, BOLD).pack(side="left")
            _label(row, a["route"], colors.get(a["route"], MUTED), SMALL).pack(side="right")
            _label(card, a["why"], MUTED, SMALL).pack(fill="x", pady=(4, 0))

    def _view_control(self) -> None:
        ks = self.data.get("killswitch", {}) if self.data else {}
        card = self._card()
        _label(card, "Kill switch", FG, BOLD).pack(anchor="w")
        state = "ON" if ks.get("enabled") else "OFF"
        blocked = ks.get("would_block", [])
        _label(card, f"Setting: {state}. Recording only, it blocks nothing by itself.", MUTED, SMALL).pack(anchor="w", pady=(2, 6))
        _label(card, ("If the route drops, these would be blocked: " + ", ".join(blocked)) if blocked
               else "No app is using the proxy right now, so none would be blocked.", MUTED, SMALL).pack(anchor="w")
        btns = tk.Frame(card, bg=CARD)
        btns.pack(anchor="w", pady=(8, 0))
        _button(btns, "Turn off" if ks.get("enabled") else "Turn on",
                lambda: self.do_action("kill_switch_off" if ks.get("enabled") else "kill_switch_on"),
                primary=True).pack(side="left")
        _button(btns, "Admin steps", lambda: self.do_action("guide_kill_switch_firewall")).pack(side="left", padx=8)

        if self.cfg.mullvad_enabled:
            card = self._card()
            _label(card, "Mullvad", FG, BOLD).pack(anchor="w")
            _label(card, f"Status: {self.data.get('mullvad') or 'unknown'}", MUTED, SMALL).pack(anchor="w", pady=(2, 6))
            btns = tk.Frame(card, bg=CARD)
            btns.pack(anchor="w")
            _button(btns, "Connect", lambda: self.do_action("mullvad_connect"), primary=True).pack(side="left")
            _button(btns, "Disconnect", lambda: self.do_action("mullvad_disconnect")).pack(side="left", padx=8)

        card = self._card()
        _label(card, "Router and DNS", FG, BOLD).pack(anchor="w")
        r = self.extra.get("router")
        if r is None:
            _label(card, "Reading...", MUTED, SMALL).pack(anchor="w", pady=(2, 0))
        else:
            _label(card, f"Router {r['router_ip']}: admin page {'reachable' if r['router_admin_reachable'] else 'not reachable'}. "
                         + (f"Gateway DNS {'answers' if r['pi_dns_reachable'] else 'does not answer'}. " if r["gateway_host"] else "") +
                         f"{OS} DNS: {', '.join(r['windows_dns_servers']) or 'none'}.", MUTED, SMALL).pack(anchor="w", pady=(2, 6))
        btns = tk.Frame(card, bg=CARD)
        btns.pack(anchor="w")
        _button(btns, "Open router page", lambda: self.do_action("open_router_admin"), primary=True).pack(side="left")
        _button(btns, "DNS steps", lambda: self.do_action("guide_router_dns")).pack(side="left", padx=8)

        card = self._card()
        _label(card, "Attack source", FG, BOLD).pack(anchor="w")
        _label(card, "Which identity and path Parrhesia's pentest tools run from. Home PC = your own "
                     "IP; VM = the Kali VM mirrors the host's current route; VM + Proxy Chain needs NIC "
                     "already on (this never turns NIC on for you); VM + Proxy Chain + Persona also "
                     "applies a named identity inside the VM through Parrhesia's own tool server.",
               MUTED, SMALL, wraplength=640).pack(anchor="w", pady=(2, 6))
        now = attacksource.current()
        _label(card, f"Current: {now}", MUTED, SMALL).pack(anchor="w", pady=(0, 6))
        btns = tk.Frame(card, bg=CARD)
        btns.pack(anchor="w")
        _button(btns, "Home PC", lambda: self._set_attack_source("home"), primary=now == "home").pack(side="left")
        _button(btns, "VM", lambda: self._set_attack_source("vm"), primary=now == "vm").pack(side="left", padx=8)
        _button(btns, "VM + Proxy Chain", lambda: self._set_attack_source("vm_proxy_chain")).pack(side="left", padx=8)
        _button(btns, "VM + Proxy Chain + Persona...", self._pick_persona_and_apply).pack(side="left", padx=8)

    def _set_attack_source(self, mode: str, persona: str | None = None) -> None:
        if "attack_source" in self.busy:
            return

        def go():
            try:
                return {"ok": True, **attacksource.set_mode(mode, persona=persona)}
            except attacksource.AttackSourceError as exc:
                return {"ok": False, "message": str(exc)}
        self._run("attack_source", go, self._on_attack_source)

    def _on_attack_source(self, result: dict) -> None:
        if result.get("ok"):
            messagebox.showinfo("Attack source", f"Now: {result['mode']}")
        else:
            messagebox.showwarning("Attack source", result.get("message", "Nothing was changed."))
        self.refresh_local()

    def _pick_persona_and_apply(self) -> None:
        if "attack_source_personas" in self.busy:
            return

        def go():
            try:
                return {"ok": True, "personas": attacksource.personas()}
            except attacksource.AttackSourceError as exc:
                return {"ok": False, "message": str(exc)}

        def show(result: dict) -> None:
            if not result.get("ok"):
                messagebox.showwarning("Attack source", result.get("message", "Could not list personas."))
                return
            names = result["personas"]
            if not names:
                messagebox.showinfo("Attack source", "Parrhesia has no personas defined yet.")
                return
            win = tk.Toplevel(self)
            win.title("Pick a persona")
            win.configure(bg=BG)
            _label(win, "Apply which persona inside the VM?", FG, BOLD).pack(anchor="w", padx=12, pady=(12, 6))
            for name in names:
                _button(win, name, lambda n=name: (win.destroy(), self._set_attack_source(
                        "vm_proxy_chain_spoofed", n))).pack(fill="x", padx=12, pady=4)
        self._run("attack_source_personas", go, show)

    def _view_home(self) -> None:
        self.view = home.HomeView(self)

    def _view_connections(self) -> None:
        self.view = home.ConnectionsView(self)

    def _view_setup(self) -> None:
        live = tk.Frame(self.inner, bg=livechain.NYX["stage"], padx=12, pady=10, highlightthickness=1,
                        highlightbackground=livechain.NYX["line"])
        live.pack(fill="x", pady=5, padx=2)
        livechain.build(live, self, events=False)
        self.view = editor.RouteTab(self)

    def _view_vpn(self) -> None:
        vpnview.view(self)

    def _view_settings(self) -> None:
        editor.settings_view(self)

    def restart_core(self) -> None:
        """Apply the saved setup: stop Hydroxy's core (if running) and start it again."""
        if self._core_start_pending():
            return
        if not messagebox.askokcancel("Apply setup",
                "Restart the core with this setup? Connections through port "
                f"{self.cfg.clash_mixed_port} drop for a moment."):
            return
        if self.core.running or self.core.want_running:
            self.core.stop()
        self._start_core(self._core_started)

    def _view_history(self) -> None:
        events = self.data.get("history", []) if self.data else []
        if not events:
            return self._empty("No events yet. Failures, recoveries and actions appear here with UTC times.")
        for e in events:
            card = self._card()
            _label(card, f"{e['ts']}   {e['event']}", FG if "failed" not in e["event"] and "down" not in e["event"] else BAD, BOLD).pack(anchor="w")
            _label(card, e["detail"], MUTED, SMALL).pack(anchor="w", pady=(2, 0))

    def _view_ports(self) -> None:
        """Open ports grouped by program, each with what it is for and whether it is worth limiting."""
        from . import portinfo
        rows = self.extra.get("ports")
        if rows is None:
            return self._empty("Reading this PC's listening ports...")
        groups = portinfo.grouped(rows)
        limited = set(self._port_limits())
        wide = [g for g in groups if g.open_wide]
        head = self._card()
        _label(head, f"{len(rows)} open ports from {len(groups)} programs. {sum(len(g.open_wide) for g in groups)} "
                     "can be reached from beyond this PC.", FG, BOLD).pack(anchor="w")
        _label(head, "Behind a home router, \"beyond this PC\" usually means your home network only. A port is reachable "
                     "from the internet only if the router forwards it. Blocking from the internet keeps casting, "
                     "printers and file sharing working at home.", MUTED, SMALL, wraplength=900).pack(anchor="w", pady=(4, 6))
        bar = tk.Frame(head, bg=CARD)
        bar.pack(anchor="w")
        worth = [g for g in wide if g.verdict in (portinfo.LIMIT, portinfo.CLOSE) and g.program not in limited]
        _button(bar, f"Block all {len(worth)} from the internet...", lambda: self._limit_ports(worth),
                primary=True).pack(side="left")
        _button(bar, "Undo all Hydroxy port blocks...", self._unlimit_ports).pack(side="left", padx=8)
        colour = {portinfo.NORMAL: OK, portinfo.LIMIT: WARN, portinfo.CLOSE: BAD, portinfo.UNKNOWN: MUTED}
        for g in groups:
            card = self._card()
            row = tk.Frame(card, bg=CARD)
            row.pack(fill="x")
            _label(row, g.program, colour[g.verdict], BOLD).pack(side="left")
            _label(row, f"  {g.what}", FG, SMALL).pack(side="left")
            if g.open_wide and g.program not in limited and g.verdict != portinfo.NORMAL:
                _button(row, "Block from the internet...", lambda g=g: self._limit_ports([g])).pack(side="right")
            elif g.program in limited:
                _label(row, "blocked from the internet by Hydroxy", OK, SMALL).pack(side="right")
            def named(port, proto, program=g.program):
                word = portinfo.short(program, port)
                return f"{port} {proto}" + (f" ({word})" if word else "")
            ports = ", ".join(named(port, proto) for port, proto in g.ports[:12]) + (" ..." if len(g.ports) > 12 else "")
            reach = (f"{len(g.open_wide)} reachable beyond this PC" if g.open_wide else "this PC only")
            _label(card, f"{portinfo.VERDICT_WORDS[g.verdict]}   Ports: {ports}   ({reach})", MUTED, SMALL,
                   wraplength=1100).pack(anchor="w", pady=(3, 0))

    def _port_limits_file(self) -> Path:
        return Path(self.cfg.data_dir) / "port_limits.json"

    def _port_limits(self) -> list[str]:
        try:
            return list(json.loads(self._port_limits_file().read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return []

    def _run_firewall(self, title: str, lines: list[str]) -> bool:
        if sys.platform != "win32":
            messagebox.showinfo(title, "Port blocks use Windows Firewall and are available on Windows only.")
            return False
        shown = "\n".join(lines[:12]) + (f"\n... and {len(lines) - 12} more like these" if len(lines) > 12 else "")
        if not messagebox.askokcancel(title, f"Hydroxy will run these Windows Firewall commands:\n\n{shown}\n\n"
                                             "Windows asks for administrator rights once. You can undo them all later "
                                             "with \"Undo all Hydroxy port blocks\"."):
            return False
        script = Path(self.cfg.data_dir) / "port_limits.ps1"
        script.write_text("$ErrorActionPreference = 'Continue'\n" + "\n".join(lines) + "\n", encoding="utf-8")
        tunservice._foreground(self.winfo_id())
        ok = int(ctypes.windll.shell32.ShellExecuteW(
            self.winfo_id(), "runas", "powershell.exe",
            f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{script}"', None, 0)) > 32
        if not ok:
            messagebox.showwarning(title, "Windows did not give permission, so nothing was changed.")
        return ok

    def _limit_ports(self, groups: list) -> None:
        from . import portinfo
        lines = portinfo.limit_script(groups)
        if not lines:
            messagebox.showinfo("Nothing to block", "None of these ports can be reached from beyond this PC.")
            return
        if self._run_firewall("Block from the internet", lines):
            done = sorted(set(self._port_limits()) | {g.program for g in groups})
            self._port_limits_file().write_text(json.dumps(done), encoding="utf-8")
            self.footer.configure(text=f"Blocked {len(lines)} ports from the internet. Your home network still reaches them.")
            self.shown = None
            self.render()

    def _unlimit_ports(self) -> None:
        from . import portinfo
        if self._run_firewall("Undo all Hydroxy port blocks", portinfo.undo_script()):
            self._port_limits_file().unlink(missing_ok=True)
            self.footer.configure(text="Hydroxy's port blocks were removed.")
            self.shown = None
            self.render()


def _ask_to_set_config_aside() -> bool:
    return bool(messagebox.askokcancel(
        "Hydroxy cannot read config.json",
        "Hydroxy cannot read its settings file config.json.\n\n"
        "Rename it to config.json.broken and start over with the default settings?\n\n"
        "Cancel keeps the file as it is. Hydroxy then does not start."))


def _load_config_or_start_over(load, ask, rename) -> Config | None:
    try:
        return load()
    except (OSError, ValueError):
        if not ask():
            return None
        rename()
        return load()


def main() -> int:
    if sys.platform != "win32":
        os.umask(0o077)   # files Hydroxy and its core write (keys among them) are this user's alone
    if sys.platform == "win32":  # its own taskbar button and icon, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Hydroxy")
    from . import firstrun
    config = firstrun.config_path()
    try:
        cfg = _load_config_or_start_over(load_config, _ask_to_set_config_aside,
                                         lambda: os.replace(config, config.with_name(config.name + ".broken")))
    except OSError as exc:
        messagebox.showerror("Hydroxy cannot read config.json",
                             f"config.json could not be renamed to config.json.broken ({exc}). "
                             "Hydroxy does not start.")
        return 1
    if cfg is None:
        return 1
    if not cfg.mullvad_enabled and shutil.which("mullvad"):
        cfg = dataclasses.replace(cfg, mullvad_enabled=True)  # installed, so show its controls
    window = App(cfg)
    window.hard_exit_after = 6.0
    if sys.platform != "win32":
        _watch_exit_signals(window)
    window.enable_tray()
    window.restore_window()
    window.run_startup()
    if firstrun.needed():              # first start: ask for the gateway and the WireGuard file
        window.after(800, lambda: firstrun.open_window(window))
    try:
        window.mainloop()
    finally:
        window.core.stop()  # however the window ends, Hydroxy's core does not outlive it
    return 0
