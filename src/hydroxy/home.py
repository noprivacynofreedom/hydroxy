"""The Home dashboard and the Connections list.

Both are built once and then updated in place, so buttons never disappear under
the pointer. Live numbers come from Hydroxy's core once a second. Website, ping and
IP tests run only when you press a button.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlsplit
import tkinter as tk
from collections import deque
from tkinter import messagebox, ttk

from .system import IS_WINDOWS, OS
from . import advice, allowpc, autoroute, autoui, chainmode, exitpick, livechain, mapcard, hops, routes, switchstate, actions, activity, addresses, api, exceptions, exposure, hoptest, layouts, routercheck, modes, routing, scene, tunservice, vpn, vpnview, wgpc
from .ui import ACCENT, BAD, BG, BOLD, CARD, FG, HOVER, MONO, MONO_BOLD, MUTED, NYX_ACCENT, OK, SMALL, WAIT, WARN, Switch, button, card_title, label, mono_family

DOWN_COLOUR, UP_COLOUR = scene.DOWN_COLOUR, scene.UP_COLOUR
SETUP_COLOUR, TRIP_COLOUR = "#6D28D9", "#F0F0FF"   # opening a connection / one round trip
GRID = "#292929"
BIG = ("Segoe UI Semibold", 17)
SLOW_MS = 800
AUTO_PING_S = 5


MODE_TIPS = {
    "rule": "My rules: sites and programs on your direct list go the normal way; everything else uses your route.",
    "global": "All via route: everything sent to Hydroxy uses your route. Your direct list is ignored.",
    "direct": "Skip route: Hydroxy passes traffic straight out. Your route is not used; nothing is hidden.",
}


def mode_label(mode: str, route: str) -> str:
    """The button text. "global" and "rule" are the core's names; these say where traffic goes."""
    if mode == "global":
        # never "All via DIRECT"; a very long chain name would push the other controls off the row
        return f"All via {route}" if route and route != "DIRECT" and len(route) <= 16 else "All via route"
    return {"rule": "My rules", "direct": "Skip route"}[mode]


def mode_text(mode: str, route: str) -> str:
    """What the selected mode does, in plain words."""
    if route == "DIRECT" and mode in ("rule", "global"):
        return "Your chosen route is DIRECT, so traffic goes straight to the internet."
    via = route or "your chosen route"
    return {
        "rule": f"My rules: items on your direct list skip {via}. Items with their own route use it. "
                f"Everything else goes through {via}.",
        "global": f"Everything Hydroxy receives goes through {via}. Your direct list and route rules are ignored.",
        "direct": "Everything Hydroxy receives goes straight to the internet. "
                  + ("No route is used." if route in ("", "DIRECT") else f"{route} is not used."),
    }.get(mode, "")


SPARK_N, SPARK_W = 24, 144      # delay bars at the end of each route row
BAR_W = 360                     # the route's delay bar: half the old length
PING_WORDS = ("Ping = the full route to a website and back (every hop, not just the first one). Measure delay "
              "splits it for the route in use, through Hydroxy, using a Cloudflare page.")


def ping_icon(parent, command) -> tk.Canvas:
    """The ping button: a small drawn icon (a line bouncing off a surface to a dot), lit on hover."""
    w, h = 34, 26
    c = tk.Canvas(parent, width=w, height=h, bg=CARD, highlightthickness=0, cursor="hand2")   # no box: just the icon
    k, ox, oy = 0.075, 5, 2         # drawn from a 300 x 300 sketch

    def at(x, y):
        return ox + x * k, oy + y * k
    parts = [c.create_line(*at(40, 95), *at(148, 205), width=2, capstyle="round", fill=FG),
             c.create_line(*at(148, 205), *at(242, 108), width=2, capstyle="round", fill=FG),
             c.create_line(*at(60, 215), *at(240, 215), width=2, capstyle="round", fill=FG)]
    x, y = at(245, 102)
    dot = c.create_oval(x - 2.6, y - 2.6, x + 2.6, y + 2.6, fill=FG, width=0)

    def paint(colour):
        for item in parts:
            c.itemconfigure(item, fill=colour)
        c.itemconfigure(dot, fill=colour)
    c.bind("<Enter>", lambda _e: paint(ACCENT))
    c.bind("<Leave>", lambda _e: paint(FG))
    c.bind("<Button-1>", lambda _e: command())
    return c


class LiveState:
    """Results that must survive leaving the Home tab."""

    def __init__(self):
        self.meter = api.TrafficMeter()
        self.mode = ""
        self.proxies: dict = {}
        self.connections: list = []
        self.updated: float | None = None
        self.pings: dict[str, int | None] = {}
        self.sites: dict[str, dict] = {}
        self.compared: dict[str, dict] = {}
        self.timings: dict[str, dict] = {}
        self.delays: dict[str, deque] = {}   # route -> recent ping results
        self.auto_ping = False               # off unless you switch it on
        self.auto_at = 0.0
        self.ip: dict | None = None
        self.ip_shown = False
        self.activity = activity.Activity()   # the requests Hydroxy itself is sending

    def note_delay(self, name: str, ms: int | None) -> None:
        self.delays.setdefault(name, deque(maxlen=60)).append(ms)

    def forget(self) -> None:
        """The core stopped or restarted: old results no longer describe anything."""
        auto_ping = self.auto_ping   # a switch you set, not a result
        self.__init__()
        self.auto_ping = auto_ping

    @property
    def group(self) -> str:
        if "ROUTE" in self.proxies:
            return "ROUTE"
        return next((n for n, p in self.proxies.items() if p.get("type") == "Selector" and n != "GLOBAL"), "")

    @property
    def chosen(self) -> str:
        """What is selected in the core: a route, or Auto."""
        return self.proxies.get(self.group, {}).get("now", "")

    @property
    def route(self) -> str:
        """The route traffic takes. With Auto selected, the one Auto is using now."""
        chosen = self.chosen
        if chosen == autoroute.NAME:
            return self.proxies.get(chosen, {}).get("now") or chosen
        return chosen

    @property
    def options(self) -> list[str]:
        return list(self.proxies.get(self.group, {}).get("all", []))


def poll(app) -> None:
    """Called once a second while Home or Connections is on screen."""
    controller = app.core.controller
    if not (controller and app.core.running):
        return

    def read():
        try:
            return controller.snapshot()
        except (OSError, ValueError, KeyError):
            return None  # the core is still starting; try again next second

    app._run("live", read, lambda snap: apply_snapshot(app, snap))


def apply_snapshot(app, snap: dict | None) -> None:
    if not snap:
        return
    live = app.live
    live.meter.update(snap["connections"])
    live.connections = snap["connections"].get("connections") or []
    live.mode, live.proxies, live.updated = snap["mode"], snap["proxies"], time.monotonic()
    app.render()


def ms_text(ms: int | None, blocked: bool = False) -> tuple[str, str]:
    if ms is None:
        return ("blocked by rules (TUN)", BAD) if blocked else ("failed", BAD)
    return f"{ms} ms", OK if ms < SLOW_MS else WARN


def rolling(samples) -> tuple[int | None, int] | None:
    """(middle delay, percent lost) over the recent pings. None until there are two."""
    if len(samples) < 2:
        return None
    got = sorted(ms for ms in samples if ms)
    return (got[len(got) // 2] if got else None), round(100 * (len(samples) - len(got)) / len(samples))


def probe_names(options: list[str], current: str, setup: dict | None, hop_data: dict) -> list[str]:
    """Routes auto ping tries: the one in use, plus every other that is safe to try every few seconds.

    Others never include DIRECT (it shows this PC's own address) or WireGuard (a Mullvad key can only talk to one
    server from one place at a time, and the relay may be using it)."""
    setup = setup or {}
    wireguard = {s["name"] for s in setup.get("servers", []) if s.get("type") == "wireguard"}
    wireguard |= {h["name"] for h in hop_data.get("hops", []) if h.get("protocol") == "wireguard"}
    wireguard |= {c["name"] for c in setup.get("chains", []) if wireguard & set(c.get("hops", []))}
    return [n for n in options if n == current or (n not in ("DIRECT", autoroute.NAME) and n not in wireguard)]


GATEWAY_ROUTES = tuple(layouts.ROUTE_PARTS)     # the SSH proxy link routes to the gateway


def row_is_red(ping, blocked: bool) -> bool:
    """A proxy row goes red when its ping failed or the rules block it. Not tested yet is not red."""
    return ping is None or blocked


def auto_words(live: LiveState) -> dict:
    """The line under the route list saying what Auto is doing."""
    members = live.proxies.get(autoroute.NAME, {}).get("all") or []
    if not members:
        return {"text": "Auto is not set up. Press Auto backup to pick a fallback route.", "fg": MUTED}
    if live.chosen != autoroute.NAME:
        return {"text": f"Auto is ready ({' then '.join(members)}). Press Use on Auto to switch it on.", "fg": MUTED}
    if live.route == members[0]:
        return {"text": f"Auto: using {live.route}, your 1st choice.", "fg": OK}
    return {"text": f"Auto: {members[0]} is down, using {live.route}.", "fg": WARN}


def verdict(running: bool, live: LiveState, nic_on: bool = False) -> tuple[str, str, str]:
    """(headline, detail, colour). Says 'working' only after a real test got through.
    With NIC on, the website tests go out through the WireGuard tunnel, not through the core's route."""
    if not running:
        return "Not connected", "The core is stopped. Press Start core.", WAIT
    if live.updated is None:
        return "Starting", "Waiting for the core to answer.", WARN
    reached = sum(1 for r in live.sites.values() if r["ok"])
    ping = live.pings.get(live.route, "untested")
    if live.sites:
        if nic_on:
            detail = f"{reached} of {len(live.sites)} websites reached through the WireGuard tunnel (NIC)."
            if live.route and live.route in live.pings and live.pings[live.route] is None:
                detail += f" The core's route {live.route} does not answer."
        else:
            detail = f"{reached} of {len(live.sites)} websites reached through Hydroxy. Route: {live.route or 'unknown'}."
        if reached == len(live.sites):
            return "Working end to end", detail, OK
        return ("Partly working", detail, WARN) if reached else ("Not getting through", detail, BAD)
    if ping == "untested":
        return "Core is up, not yet tested", "Press Run full check to prove traffic gets through.", WARN
    if ping is None:
        # Only the PI-* routes ride the SSH proxy link; a WireGuard or other hop has none to check.
        advice = ("Check the SSH proxy link." if live.route.startswith("PI-")
                  else "Check that the machine it connects to is on, then press Run full check.")
        return "Route ping failed", f"{live.route} did not answer. {advice}", BAD
    return "Route answers", f"{live.route} replied in {ping} ms. Run full check to test websites.", OK


ACTIVITY_ROWS = 4


def nic_gateway_name(app) -> str:
    """The name of your gateway's WireGuard hop, for the map while NIC is on."""
    from . import nic
    try:
        hop = nic.gateway_hop(hops.load(hops.path_of(app.cfg)), app.cfg.gateway_host)
    except (OSError, ValueError, KeyError, TypeError):
        hop = None
    return hop["name"] if hop else "Gateway"


class HomeView:
    def __init__(self, app):
        self.app = app
        self._signature: dict[str, str] = {}
        self.hover_x: int | None = None
        self._direct_seen = float("-inf")
        self._restore_proxy = False   # TUN turned the Windows proxy off, so TUN off turns it back on
        self._pending: dict = {}      # switch name -> (target state, deadline): a click waiting to be confirmed
        self._failed: dict = {}       # switch name -> (words, until, target): a change that did not arrive
        self._restore_vpn = False     # TUN disconnected the VPN, so TUN off connects it again
        self._droxy_seen = float("-inf")
        self._status_core(app.inner)      # the 3 answers: am I safe, where do I come out, what next
        self._routes(app.inner)           # the proxy in use comes next
        self._path()
        hidden = tk.Frame(self.app.inner, bg=CARD)   # never packed: keeps the numbers the map and tests read
        self._traffic(hidden)
        self._delay_card(hidden)
        self.refresh()

    # ----- 00 // STATUS_CORE: the first thing to read -----
    def _status_core(self, parent):
        """STATUS_CORE and its next step: in the window's header, top right, opposite the name."""
        slot = self.app.header_slot
        for child in slot.winfo_children():
            child.destroy()
        self._status_sites = tk.Frame(parent, bg=BG)       # the site checks: their own box at the top
        self._status_sites.pack(fill="x")
        # under the name: the title with its next-step button beside it, then its lines, names and answers in columns
        block = tk.Frame(slot, bg=BG)
        block.pack(anchor="w")
        title_row = tk.Frame(block, bg=BG)
        title_row.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        card_title(title_row, "00 // STATUS_CORE", "LIVE", bg=BG).pack(side="left")
        next_line = tk.Frame(title_row, bg=BG)
        next_line.pack(side="left", padx=(14, 0))
        self.core_rows = {}
        for index, (key, name) in enumerate((("safe", "Safe end to end?"), ("exit", "Comes out at")), start=1):
            line = tk.Frame(block, bg=BG)
            line.grid(row=index, column=0, sticky="w")
            tk.Label(line, text="> ", fg=OK, bg=BG, font=MONO).pack(side="left")
            label(line, name, MUTED, SMALL, bg=BG).pack(side="left", padx=(0, 14))
            value = label(block, "-", FG, BOLD, wraplength=900, bg=BG)
            value.grid(row=index, column=1, sticky="w")
            self.core_rows[key] = (line, value)
        self.core_rows["next"] = (next_line, label(next_line, "", FG, BOLD, bg=BG))   # the button says it
        self.next_btn = button(next_line, "", lambda: None, primary=True)   # the next step: beside the title
        self.next_btn.configure(font=SMALL, padx=10, pady=1)
        self._status_core_refresh()

    def _status_core_refresh(self):
        """Real data only: until the live chain has reported, the answer is "not known yet", never "safe"."""
        if not hasattr(self, "core_rows"):
            return
        # Only a chain check that is already running is read: opening the Overview starts no connection.
        mon = getattr(self.app, "_live_chain_monitor", None)
        if mon is None:
            level, text = "warn", "not known yet: the chain has not been checked since Hydroxy started"
        else:
            level, text = livechain.verdict(mon)
        tun = getattr(self, "_tun", None) or {}
        if tun.get("state") == "on" and self.app.pi.state not in ("on", "no-pi", "starting"):
            level, text = "bad", (f"NOT ON YOUR CHAIN: TUN (proxy route) sends everything over "
                                  f"{tun.get('route') or 'its own route'}, not the WireGuard tunnel. Switch NIC on")
        colour = {"ok": OK, "warn": WARN, "bad": BAD}[level]
        self.core_rows["safe"][1].configure(text=text, fg=colour)
        self.core_rows["exit"][1].configure(text=chainmode.exit_label(self.app.cfg).replace("ROUTE EXIT : ", ""))
        if mon is None:
            words, action = "Check the chain now", self._start_chain_check
        elif mon.tunnel != "on":
            words, action = "Switch NIC on", self.toggle_pi
        elif mon is not None and mon.mode == "separate":
            words, action = "Switch to Nested (Chain mode)", lambda: chainmode.open_window(self.app)
        else:
            words, action = "Run full check", self.app.run_full_check
        self.core_rows["next"][1].configure(text="")
        self.next_btn.configure(text=words, command=action)
        self.next_btn.pack(side="left")

    def _start_chain_check(self):
        livechain.shared_monitor(self.app)     # the same read-only check the Live chain view uses
        self.app.after(1500, self._status_core_refresh)

    # ----- layout -----
    def _columns(self):
        """Two columns on a wide window, one otherwise."""
        if not self.app.wide():
            return self.app.inner, self.app.inner
        grid = tk.Frame(self.app.inner, bg=BG)
        grid.pack(fill="x")
        columns = []
        for index in range(2):
            grid.columnconfigure(index, weight=1, uniform="half")
            column = tk.Frame(grid, bg=BG)
            column.grid(row=0, column=index, sticky="new")
            columns.append(column)
        return columns[0], columns[1]

    def _delay_card(self, parent):
        card = tk.Frame(parent, bg=CARD)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(card, "One bar per ping (new connection and first reply). Taller is slower; ✕ is a failure.",
              MUTED, SMALL).pack(anchor="w", pady=(2, 4))
        self.delay_canvas = tk.Canvas(card, height=60, bg=CARD, highlightthickness=0)
        self.delay_canvas.pack(fill="x")
        self.delay_canvas.bind("<Configure>", lambda e: self._draw_delays(force=True))

    def toggle_auto_ping(self):
        self.app.live.auto_ping = not self.app.live.auto_ping
        self.app.live.auto_at = 0.0
        self.refresh()

    def _auto_ping(self):
        live = self.app.live
        if (live.auto_ping and self.app.core.running and live.route
                and time.monotonic() - live.auto_at >= AUTO_PING_S):
            live.auto_at = time.monotonic()
            for name in probe_names(live.options, live.route, self._saved_setup(), self._saved_hops()) or [live.route]:
                if not self._blocked_by_tun(name):
                    self.ping(name)

    def _draw_sparks(self) -> None:
        """Small square bars at the end of each route row: the last pings, newest on the right."""
        live = self.app.live
        for name, c in getattr(self, "route_sparks", {}).items():
            values = list(live.delays.get(name, []))[-SPARK_N:]
            c.delete("all")
            if not values:
                continue
            peak = max([ms for ms in values if ms] + [100])
            cell = SPARK_W / SPARK_N
            for i, ms in enumerate(values):
                x = cell * i                  # from the left, so they sit right by the ping icon
                if ms is None:
                    c.create_rectangle(x + 1, 13, x + cell - 1, 17, fill=BAD, width=0)
                    continue
                blocks = max(1, round(4 * ms / peak))
                for b in range(blocks):        # stacked squares; the top one brighter
                    y = 17 - b * 4
                    c.create_rectangle(x + 1, y - 3, x + cell - 1, y, width=0,
                                       fill=scene.VIOLET if b == blocks - 1 else scene.PURPLE)

    def _draw_delays(self, force: bool = False):
        self._draw_sparks()
        live = self.app.live
        names = [n for n in (live.options or list(live.delays)) if n in live.delays]
        width = max(self.delay_canvas.winfo_width(), 300)
        signature = repr(([(n, list(live.delays[n])) for n in names], width))
        if not force and self._signature.get("delays") == signature:
            return
        self._signature["delays"] = signature
        c, tall = self.delay_canvas, 46
        c.delete("all")
        c.configure(height=max(50, tall * len(names)))
        if not names:
            c.create_text(0, 24, anchor="w", fill=MUTED, font=SMALL,
                          text="No pings yet. Press Ping all, or switch Auto ping on.")
            return
        peak = max([ms for n in names for ms in live.delays[n] if ms] + [100])
        for row, name in enumerate(names):
            base = tall * row + tall - 6
            values = list(live.delays[name])
            c.create_line(110, base, width - 70, base, fill=GRID)
            c.create_text(0, base - 12, text=name, anchor="w", fill=FG, font=SMALL)
            step = (width - 180) / 60
            for i, ms in enumerate(values):
                x = 110 + step * (60 - len(values) + i)
                if ms is None:
                    c.create_text(x + step / 2, base - 7, text="✕", fill=BAD, font=SMALL)
                else:
                    c.create_rectangle(x, base - max(2, 34 * ms / peak), x + max(2, step - 2), base,
                                       fill=scene.VIOLET, width=0)
            last = values[-1]
            c.create_text(width - 4, base - 12, anchor="e", font=scene.VALUE,
                          text=ms_text(last, self._blocked_by_tun(name))[0] if last is None else f"{last} ms",
                          fill=(WARN if self._blocked_by_tun(name) else BAD) if last is None else FG)

    def _path(self):
        card = self.app._card()
        from .app import Tip
        from .ui import PillPair
        bar = tk.Frame(card, bg=CARD, pady=2)
        bar.pack(fill="x")
        self._bar = bar
        # under the bar: the controls on the left, the site checks beside them on the right
        upper = tk.Frame(card, bg=CARD)
        upper.pack(fill="x")
        controls = self._controls_box = tk.Frame(upper, bg=CARD)
        controls.pack(side="left", fill="both", expand=True, anchor="n")
        sites = self._sites_box = self._status_sites    # their own box, at the top of the page
        self._controls(controls)
        self._view_picker(controls)
        self._sites(sites, compact=True)
        self.map_slot = tk.Frame(card, bg=CARD)
        self.map_slot.pack(fill="x", pady=(8, 0))
        head = tk.Frame(self.map_slot, bg=scene.STAGE, padx=12, pady=6)   # inside the map: same background
        head.pack(fill="x")
        tab = card_title(head, "02 // CHAIN_MAP", "LIVE", bg=scene.STAGE)
        tab.pack(side="left")
        # leaks, weak spots and open ports: inside the map under its name, shown with the eye
        self._leaks_head = head
        self._leaks_box = tk.Frame(self.map_slot, bg=scene.STAGE, padx=12, pady=2)
        self._leaks_open = False
        self.leak_eye = button(head, "\U0001f441  leaks & ports", self.toggle_leaks)
        self.leak_eye.configure(font=("Segoe UI Symbol", 9), padx=6, pady=0)
        self.leak_eye.pack(side="left", padx=(14, 22))
        # the map's own switches sit in its top row too
        def opt(name: str, left: str, right: str, command, tip: str, on_side: str = "left"):
            title = label(head, name, NYX_ACCENT, MONO_BOLD, bg=scene.STAGE)
            title.pack(side="left", padx=(0, 6))
            pill = PillPair(head, left, right, command, on_side=on_side)
            pill.pack(side="left", padx=(0, 18))
            for widget in (title, pill):
                Tip(widget, tip)
            return pill

        self.map_view = opt("VIEW", "MAP", "CHAIN", self.toggle_map_view,
                            "MAP: the 3D map. CHAIN: the flat live chain with each hop's numbers.", on_side="right")
        self.map_view.set("off", "VIEW: 3D MAP")
        self.editing = False
        self.edit_sw = opt("EDIT MAP", "ON", "OFF", self.toggle_editing,
                           "ON: click a machine on the map to put it on your route or take it off.")
        self.edit_sw.set("off", "EDIT ROUTE ON MAP")
        self.grey_sw = opt("UNUSED", "SHOW", "HIDE", self.toggle_grey,
                           "SHOW: stops your route does not use are drawn grey. HIDE: they are left out.")
        self.grey_sw.set("on" if self.app.map_grey else "off", "UNUSED STOPS GREY" if self.app.map_grey else "UNUSED STOPS HIDDEN")
        self.motion_btn = opt("LIVE", "ON", "OFF", self.toggle_motion,
                              "ON: moving traffic, lightning and sparks. OFF: one still frame (saves a little CPU).")
        # IP info on the same line, at the other end: one line, an eye to reveal it and a refresh to check again
        from .app import Tip
        icon = ("Segoe UI Symbol", 11)
        self.ip_check_icon = button(head, "\u21bb", self.check_ip)
        self.ip_check_icon.configure(font=icon, padx=6, pady=0)
        self.ip_check_icon.pack(side="right")
        Tip(self.ip_check_icon, "Check: ask Cloudflare, through Hydroxy, which address it sees.")
        self.ip_eye = button(head, "\U0001f441", self.toggle_ip)
        self.ip_eye.configure(font=icon, padx=6, pady=0)
        self.ip_eye.pack(side="right", padx=(0, 4))
        Tip(self.ip_eye, "Show or hide the address for this screen. It is never saved.")
        self.ip_line = label(head, "", MUTED, FONT_MONO, bg=scene.STAGE)
        self.ip_line.pack(side="right", padx=(0, 10))
        self.scene = scene.SceneView(self.map_slot)
        self.scene.set_caption(self._map_caption)
        self.scene.pack(fill="x", pady=(0, 4))
        self.chain_view = None
        self.scene.set_animated(self.app.map_animate)
        self._show_motion_state()
        self._ip(tk.Frame(card, bg=CARD))      # never packed: the words are drawn inside the map
        # the tests: right under the map, on the right, below its traffic line
        # the tests and program exceptions: above the map, left of the site checks (bottom up: exceptions, tests)
        self._ex_box = tk.Frame(card, bg=CARD)      # program exceptions: below the map, above What Hydroxy is sending
        # (packed just before the activity panel below)
        self._tests_box = tk.Frame(self._controls_box, bg=CARD)
        self._tests_box.pack(side="bottom", fill="x", pady=(6, 0))
        box = self._leaks_box
        self.chain_steps = label(box, "", MUTED, SMALL, bg=scene.STAGE)
        self.chain_steps.pack(anchor="w")
        self.advice_text = label(box, "", WARN, SMALL, wraplength=1100, bg=scene.STAGE)   # weak spots and fixes
        self.advice_text.pack(anchor="w", pady=(4, 0))
        self.proto_text = label(box, "", MUTED, SMALL, bg=scene.STAGE)
        self.proto_text.pack(anchor="w", pady=(4, 0))
        self._test_panel(card)
        self._exceptions_panel(self._ex_box)
        if not IS_WINDOWS:                     # exceptions are part of TUN
            self._ex_box.pack_forget()
        if IS_WINDOWS:
            self._ex_box.pack(fill="x", pady=(8, 0))
        self._activity_panel(card)   # right under the map, where it can be seen with it
        foot = tk.Frame(card, bg=CARD)
        foot.pack(fill="x", pady=(6, 0))
        self.lane_text = label(foot, "", MUTED, SMALL)
        self.lane_text.pack(anchor="w")
        self.legend = tk.Canvas(foot, height=18, bg=CARD, highlightthickness=0)
        self.legend.pack(anchor="w")
        self._draw_key(self.legend)

    def toggle_leaks(self) -> None:
        """Show or hide the encryption steps, weak spots and open ports inside the map, under its name."""
        self._leaks_open = not self._leaks_open
        if self._leaks_open:
            self._leaks_box.pack(fill="x", after=self._leaks_head)
        else:
            self._leaks_box.pack_forget()
        self.leak_eye.configure(fg=ACCENT if self._leaks_open else FG)

    def toggle_map_view(self):
        """Switch the map card between the 3D route map and the flat Live chain (gateway > relay > Mullvad)."""
        if self.chain_view is None:
            self.scene.pack_forget()
            self.chain_view = tk.Frame(self.map_slot, bg=livechain.NYX["stage"], padx=10, pady=8)
            self.chain_view.pack(fill="x", pady=(8, 4))
            livechain.build(self.chain_view, self.app, events=False)
            self.map_view.set("on", "VIEW: LIVE CHAIN")
        else:
            self.chain_view.destroy()
            self.chain_view = None
            self.scene.pack(fill="x", pady=(0, 4))
            self.map_view.set("off", "VIEW: 3D MAP")

    def _view_picker(self, card):
        """Which layout the map draws. Picking one only changes the picture, never the connection."""
        self.view_btns = {}
        path = "This PC > Hydroxy > Gateway > your hops" if self.app.cfg.has_gateway else "This PC > Hydroxy > your route"
        self._map_caption = (f"{path} > VPN exit > Internet. What carries traffic is lit; the rest is grey and "
                             "says disconnected.")
        self.preview_note = label(card, "", WARN, SMALL)
        self.preview_note.pack(anchor="w")

    def _test_panel(self, card):
        """Addresses on the map, and tests run from each point on the route."""
        row = tk.Frame(self._tests_box, bg=CARD)
        row.pack(anchor="w", pady=(4, 0))
        closer = tk.Frame(self._leaks_head, bg=scene.STAGE)     # Look closer: in the map's top row
        closer.pack(side="left")
        closer_label = label(closer, "LOOK CLOSER", NYX_ACCENT, MONO_BOLD, bg=scene.STAGE)
        closer_label.pack(side="left", padx=(0, 8))
        self.addr_btn = Switch(closer, self.toggle_addresses, label_w=12, quiet=True, bg=scene.STAGE)
        self.addr_btn.pack(side="left")
        from .app import Tip
        for widget in (closer_label, self.addr_btn):
            Tip(widget, "ON: the map shows each stop's address and the tests below can be run from it.")
        for text, fn in (("Test from this PC", self.test_from_pc), ("Test from the gateway", self.test_from_pi),
                         ("UDP / WebRTC leak test", self.test_udp), ("MTU check", self.test_mtu), ("What TUN blocks and carries", self.tun_details),
                         ("Check router exposure", self.check_router),
                         ("Accept router as normal", self.accept_router)):
            if fn == self.test_from_pi and not self.app.cfg.has_gateway:
                continue
            button(row, text, fn).pack(side="left", padx=1)
        self.hop_text = label(self._tests_box, "Addresses show for a minute, only on this screen, and are never saved. "
                              + ("Tests: this PC, and the gateway over SSH with read-only commands."
                                 if self.app.cfg.has_gateway else "Tests run from this computer only."), MUTED, SMALL)
        self.hop_text.configure(justify="left", anchor="w")
        self.hop_text.pack(anchor="w", pady=(4, 4), before=row)    # results above the buttons, not against the map

    def _exceptions_panel(self, card):
        """Programs that may skip the tunnel. Listed here, made real only by the service's own Windows step."""
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        label(row, "PROGRAM EXCEPTIONS", NYX_ACCENT, MONO_BOLD).pack(side="left", padx=(0, 10))
        button(row, "Add program...", self.add_exception).pack(side="left", padx=1)
        button(row, "Remove selected", self.remove_exception).pack(side="left", padx=1)
        button(row, "Apply to TUN (Windows prompt)", self.apply_exceptions).pack(side="left", padx=1)
        self.exception_list = tk.Listbox(card, height=3, bg=HOVER, fg=FG, selectbackground=ACCENT, borderwidth=0,
                                         highlightthickness=0, activestyle="none", exportselection=False)
        self.exception_list.pack(fill="x", pady=(4, 0))
        self.exception_note = label(card, "", MUTED, SMALL)
        self.exception_note.configure(justify="left", anchor="w", wraplength=840)
        self.exception_note.pack(anchor="w")
        self._draw_exceptions()

    def _draw_exceptions(self) -> None:
        box = self.exception_list
        box.delete(0, "end")
        for path in self.app.exceptions:
            box.insert("end", ("▲ " if exceptions.risky(path) else "") + path)
        box.configure(height=max(1, min(5, len(self.app.exceptions))))
        self.exception_note.configure(text=(
            "Listed programs skip the tunnel once you apply: their traffic then leaves unencrypted through your "
            "internet provider, with UDP allowed. ▲ marks a program in a folder ordinary programs can write to. "
            "Nothing here changes the tunnel until the Windows step is done."
            if self.app.exceptions else "No exceptions: every program goes through the tunnel."))

    def add_exception(self, chosen: str | None = None) -> None:
        if chosen is None:
            from tkinter import filedialog
            chosen = filedialog.askopenfilename(title="Choose the program that may skip the tunnel",
                                                filetypes=[("Programs", "*.exe")] if IS_WINDOWS else [("Programs", "*")])
        if not chosen:
            return
        items, problem = exceptions.add(self.app.exceptions, chosen)
        if problem:
            messagebox.showinfo("Program exceptions", problem)
            return
        self.app.exceptions = items
        exceptions.save(self.app.cfg.data_dir, items)
        self._draw_exceptions()
        self.app.render()

    def remove_exception(self) -> None:
        picked = self.exception_list.curselection()
        if not picked:
            return
        path = self.app.exceptions[picked[0]]
        self.app.exceptions = exceptions.remove(self.app.exceptions, path)
        exceptions.save(self.app.cfg.data_dir, self.app.exceptions)
        self._draw_exceptions()
        self.app.render()

    def apply_exceptions(self) -> None:
        """Write a proposal and hand it to the service's own apply step. Hydroxy changes nothing by itself."""
        import json
        from .config import APP_DIR
        try:
            found = next(p for p in (APP_DIR / "tun" / "settings.proposal.json",
                                     APP_DIR.parent / "tun" / "settings.proposal.json") if p.is_file())
            base = json.loads(found.read_text(encoding="utf-8"))
        except (StopIteration, OSError, ValueError):
            messagebox.showerror("Program exceptions", "The approved base settings (tun/settings.proposal.json) cannot be read.")
            return
        risky = [p for p in self.app.exceptions if exceptions.risky(p)]
        if not messagebox.askyesno("Apply program exceptions?", (
                f"{len(self.app.exceptions)} program(s) will skip the tunnel. Their traffic will leave unencrypted "
                "through your internet provider.\n\nWindows asks for administrator rights, shows what changes, and "
                "waits for you to type a confirmation. Nothing changes before that." + (
                    "\n\nWarning: " + ", ".join(exceptions.short(p) for p in risky) + " sits in a folder that ordinary "
                    "programs can write to. Anything that replaces it would skip the tunnel too." if risky else ""))):
            return
        target = Path(self.app.cfg.data_dir) / "tun-proposal.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(exceptions.proposal(base, self.app.exceptions), indent=2), encoding="utf-8")
        done, text = tunservice.apply_elevated(target, hwnd=self._hwnd())
        (messagebox.showinfo if done else messagebox.showerror)("Program exceptions", text)

    def _show_results(self, title: str, results: list) -> None:
        app = self.app
        app.hop_results = hoptest.merge(app.hop_results, list(results))
        app.hop_leaks = hoptest.leak_facts(app.hop_results)
        mark = {"ok": "✓", "fail": "✕", "info": "·", "skip": "-"}
        lines = [f"{title}"] + [f"  {mark[r.status]} {r.title}: {r.detail}" for r in results]
        self.hop_text.configure(text="\n".join(lines), fg=BAD if any(r.status == "fail" for r in results) else FG)
        app.render()

    def _busy_text(self, text: str) -> None:
        self.hop_text.configure(text=text, fg=MUTED)

    def test_from_pc(self):
        cfg = self.app.cfg
        first = (self._address_map().get("hop0") or "").rpartition(":")
        self._busy_text("Testing from this PC...")

        def work():
            out = [hoptest.ping_pc(cfg.gateway_host), hoptest.tcp_pc(cfg.gateway_host, 22)] if cfg.has_gateway else []
            if first[0] and first[2].isdigit():
                out.append(hoptest.tcp_pc(first[0], int(first[2])))
            out += [hoptest.dns_pc("example.com"), hoptest.trace_pc(cfg.gateway_host or "1.1.1.1")]
            return out
        self.app._run("hoptest-pc", work, lambda r: self._show_results("From this PC", r))

    def _warp_in_use(self) -> bool:
        from . import services
        return bool(self.app.cfg.warp_on_gateway or services.ssh_and_warp_in_use(self.app.cfg)[1])

    def test_from_pi(self):
        cfg = self.app.cfg
        login = hoptest.pi_target(cfg.gateway_user, cfg.gateway_host)
        if not login:
            self._busy_text("To test from the gateway, add \"gateway_user\": \"<login name>\" to config.json, then restart Hydroxy. "
                            "Only read-only commands are run, over key login, and nothing is changed on the gateway.")
            return
        self._busy_text("Testing from the gateway over SSH (read-only commands)...")
        self.app._run("hoptest-pi", lambda: hoptest.from_pi(login, ["1.1.1.1"], warp=self._warp_in_use()),
                      lambda r: self._show_results("From the gateway", r))

    def tun_details(self):
        """Exactly what the TUN service blocks and allows, and which programs are using it right now."""
        tun = getattr(self, "_tun", None) or tunservice.read()
        on = tun.get("state") in ("on", "route-down")
        lines = ["TUN is " + tunservice.WORDS.get(tun.get("state"), "unknown") + (f", route {tun['route']}" if tun.get("route") else "")]
        lines.append("  Blocked: every program's direct internet, DNS sent outside the tunnel, all UDP, IPv6, "
                     "everything not listed below." if on else "  Nothing is blocked while TUN is off.")
        lines.append("  Allowed: the Hydroxy core, the tunnel adapter, your home network ranges, DHCP"
                     + (f", and {len(self.app.exceptions)} program(s) you listed as exceptions once applied." if self.app.exceptions else "."))
        counted = "tcp" in tun
        lines.append(f"  Carried now: {tun['tcp']} TCP and {tun['udp']} UDP connection(s), {tun.get('active', 0)} open in all."
                     if counted else "  Carried now: no live numbers from the service.")
        progs = self.app.tun_programs
        lines.append("  Programs with internet connections: " + (", ".join(f"{n} ({c})" for n, c in progs) if progs else "none seen yet")
                     + ". (Counted from this PC's own connection list; the service itself keeps counts only, by design.)")
        self.hop_text.configure(text="\n".join(lines), fg=FG)

    def check_router(self):
        """Ask the router which ports it forwards in (UPnP, read-only) and compare with what the owner accepted."""
        self._busy_text("Asking the router over UPnP which ports it forwards (read-only, no password)...")
        folder = self.app.cfg.data_dir

        def work():
            entries, reason = routercheck.read_mappings()
            self._router_seen = entries
            return routercheck.judge(entries, reason, routercheck.load(folder))
        self.app._run("hoptest-router", work, lambda r: self._show_results("The router", r))

    def accept_router(self):
        """Remember the forwards the router shows now as the normal ones. Later new ones are flagged."""
        entries = getattr(self, "_router_seen", None)
        if entries is None:
            self._busy_text("Run Check router exposure first. Nothing is accepted until the router has answered.")
            return
        if not messagebox.askyesno("Accept the router's forwards?", f"{len(entries)} forwarded port(s) will count as "
                                   "normal. Only accept ones you set up yourself."):
            return
        routercheck.save(self.app.cfg.data_dir, entries)
        self._show_results("The router", routercheck.judge(entries, "", routercheck.load(self.app.cfg.data_dir)))

    def test_mtu(self):
        """A packet that may not be split, as big as the inner tunnel allows: proves the nested tunnels fit."""
        host = self.app.cfg.gateway_host or "1.1.1.1"
        self._busy_text("Sending a packet that may not be split...")
        self.app._run("hoptest-mtu", lambda: [hoptest.mtu_pc(host)], lambda r: self._show_results("MTU", r))

    def test_udp(self):
        exit_ip = (self.app.live.ip or {}).get("ip", "")
        self._busy_text("Sending a UDP request the way a browser's WebRTC does...")
        nic_on = self.app.pi.state == "on"
        self.app._run("hoptest-udp", lambda: [hoptest.udp_leak(exit_ip, nic_on=nic_on)],
                      lambda r: self._show_results("UDP / WebRTC", r))

    def _draw_key(self, c):
        """The legend is drawn with the same marks the map uses."""
        x = 2
        for text, status, colour in (("works", "ok", ""), ("not tested", "unknown", ""), ("failed", "bad", ""),
                                     ("off or unused", "off", ""), ("download", "", DOWN_COLOUR),
                                     ("upload", "", UP_COLOUR)):
            if text.endswith("load"):
                c.create_rectangle(x + 6, 6, x + 12, 12, fill=colour, outline="")
            else:   # the same line and slash the map draws
                colour, slash = scene.line_look(status)
                c.create_line(x, 9, x + 18, 9, fill=colour, width=2)
                if slash:
                    c.create_line(x + 6, 14, x + 12, 4, fill=slash, width=2, capstyle="round")
            item = c.create_text(x + 21, 9, text=text, anchor="w", fill=MUTED, font=SMALL)
            x = c.bbox(item)[2] + 14
        c.configure(width=x)

    def toggle_editing(self):
        """The topology view: every machine is drawn, grey or lit, and a click on the gateway, Cloudflare WARP or the VPN sets the route."""
        self.editing = not self.editing
        self.edit_sw.set("on" if self.editing else "off", "EDITING: CLICK A MACHINE" if self.editing else "EDIT ROUTE ON MAP")
        self.refresh()

    def _route_for(self, key: str) -> str:
        """The route a click on this machine asks for, from what the route uses now."""
        pi, warp = layouts.ROUTE_PARTS.get((self.app.live.route or "").upper(), (False, False))
        if key == "pi":
            return "DIRECT" if pi else "PI-DIRECT"
        return "PI-DIRECT" if warp else "PI-WARP"       # WARP lives on the gateway, so turning it on brings the gateway

    def map_click(self, key) -> None:
        if not self.editing or not key:
            return
        if key == "vpn":
            self.toggle_mullvad()
            return
        if key in ("pi", "warp"):
            live = self.app.live
            wanted = self._route_for(key)
            if wanted not in live.proxies.get(live.group, {}).get("all", []):
                messagebox.showinfo("Hydroxy", f"There is no route named {wanted} in this setup yet.")
                return
            self.choose(wanted)

    def toggle_grey(self):
        """One map in one fixed order. On: stops that are not connected stay drawn, greyed out. Off: they are left out."""
        self.app.set_map_option("grey", not self.app.map_grey)
        on = self.app.map_grey
        self.grey_sw.set("on" if on else "off", "UNUSED STOPS GREY" if on else "UNUSED STOPS HIDDEN")
        self.refresh()

    def toggle_motion(self):
        self.app.set_map_option("animate", not self.app.map_animate)
        self.scene.set_animated(self.app.map_animate)
        self._show_motion_state()

    def _show_motion_state(self):
        on = self.app.map_animate
        self.motion_btn.set("on" if on else "off", "ANIMATIONS ON" if on else "ANIMATIONS OFF")

    def _exposure(self, card=None):
        card = card if card is not None else self.app._card()
        label(card, "Who can see", FG, BOLD).pack(anchor="w")
        label(card, "For traffic going through Hydroxy on this route. ✓ hidden   ▲ can see   ✕ can read   ? not proven",
              MUTED, SMALL).pack(anchor="w", pady=(2, 6))
        self.grid_canvas = tk.Canvas(card, height=30, bg=CARD, highlightthickness=0)
        self.grid_canvas.pack(fill="x")
        self.grid_canvas.bind("<Configure>", lambda e: self._draw_exposure(force=True))
        label(card, "Weak spots", FG, BOLD).pack(anchor="w", pady=(12, 2))
        self.finding_rows = tk.Frame(card, bg=CARD)
        self.finding_rows.pack(fill="x")

    def _facts(self) -> exposure.Facts:
        app, live = self.app, self.app.live
        direct = live.mode == "direct" or live.route == "DIRECT"
        first = self._hops()[0] if self._hops() else ""
        host, port = "", 0
        known = {"PI-DIRECT": app.cfg.socks_port, "PI-WARP": app.cfg.warp_forward_port}
        if first in known:
            host, port = "127.0.0.1", known[first]
        data = self._saved_setup()
        for server in (data or {}).get("servers", []):
            if server["name"] == first:
                host, port = server["server"], server["port"]
        wireguard_leg = any(s["name"] == first and s["type"] == "wireguard" for s in (data or {}).get("servers", []))
        plain_proxy = plain_direct = 0
        for item in live.connections:
            if api.encryption_guess(item.get("metadata", {}).get("destinationPort", "")).startswith("NO"):
                if (item.get("chains") or [""])[0] == "DIRECT":
                    plain_direct += 1
                else:
                    plain_proxy += 1
        compared = live.compared.get(live.route)
        unstable = ""
        if compared and (compared["failed"] or (compared["spread"] or 0) > 150):
            unstable = (f"{compared['failed']} of {compared['tries']} pings failed, "
                        f"and replies varied by {compared['spread'] or 0} ms.")
        leaks = tuple((t["title"], t["status"], t["reason"]) for t in (app.net or {}).get("leaks", [])) + app.hop_leaks
        return exposure.Facts(
            running=app.core.running and live.updated is not None, direct=direct,
            ssh_leg=host == "127.0.0.1" and port in app.data.get("ssh_ports", []),
            warp={"on": "on", "plus": "on", "off": "off"}.get((live.ip or {}).get("warp", ""), ""),
            plain_proxy=plain_proxy, plain_direct=plain_direct, system_proxy=self._proxy_is_ours(),
            route_failed=scene.path_status(app.core.running, live) == "bad", unstable=unstable, leaks=leaks,
            block_on=bool(data and data.get("block_plain_http")),
            wireguard_leg=wireguard_leg,
            route_ok=scene.path_status(app.core.running, live) == "ok",
            mullvad=app.data.get("mullvad") == "connected",
            mullvad_blocks_lan=app.data.get("mullvad_lan") == "block")

    def _draw_exposure(self, force: bool = False):
        facts = self._facts()
        rows, notes = exposure.matrix(facts), exposure.findings(facts)
        width = max(self.grid_canvas.winfo_width(), 600)
        signature = repr((rows, notes, width))
        if not force and self._signature.get("exposure") == signature:
            return
        self._signature["exposure"] = signature
        c = self.grid_canvas
        c.delete("all")
        if not rows:
            c.configure(height=26)
            c.create_text(0, 13, text="Start the core to see this.", anchor="w", fill=MUTED, font=SMALL)
        else:
            name_width, tall = 160, 40
            column = (width - name_width) / len(exposure.COLUMNS)
            c.configure(height=22 + tall * len(rows))
            for i, title in enumerate(exposure.COLUMNS):
                c.create_text(name_width + column * i + column / 2, 9, text=title.upper(), fill=MUTED,
                              font=scene.VALUE)
            for r, row in enumerate(rows):
                top = 22 + tall * r
                c.create_text(0, top + tall / 2, text=row.observer, anchor="w", fill=FG, font=SMALL)
                for i, (state, note) in enumerate(row.cells):
                    left = name_width + column * i
                    symbol, word = exposure.STATES[state]
                    colour = scene.TAG_COLOUR.get(state, "#46464E")
                    fill = scene._shade(colour, 0.16) if state != "na" else CARD
                    c.create_rectangle(left + 3, top + 3, left + column - 3, top + tall - 3, fill=fill,
                                       outline=colour if state != "na" else GRID,
                                       dash=(3, 3) if state == "unknown" else (), tags=("cell", state))
                    c.create_text(left + 14, top + tall / 2, text=f"{symbol}  {word}", anchor="w",
                                  fill=colour if state != "na" else MUTED, font=scene.LABEL)
                    if note:
                        c.create_text(left + column - 12, top + tall / 2, text=note, anchor="e",
                                      fill=MUTED, font=SMALL)
        for child in self.finding_rows.winfo_children():
            child.destroy()
        for finding in notes:
            line = tk.Frame(self.finding_rows, bg=CARD)
            line.pack(fill="x", pady=2)
            colour = scene.TAG_COLOUR[finding.level]
            tk.Label(line, text=exposure.STATES[finding.level][0], fg=colour, bg=CARD, font=BOLD,
                     width=2).pack(side="left", anchor="n")
            label(line, finding.title, FG, SMALL, width=40).pack(side="left", anchor="n")
            label(line, finding.detail, MUTED, SMALL, wraplength=520).pack(side="left", fill="x")

    def _controls(self, card):
        self.connection_btns = {}
        self.connection_help = None
        top = tk.Frame(self._bar, bg=CARD)          # the ON / OFF switches: in the top bar, beside MODE
        top.pack(side="left")
        # NIC: the WireGuard network adapter. Every connection on this computer is captured by it and encrypted
        # with WireGuard to the gateway (wgpc.py). One ON | OFF switch, like System proxy below.
        from .app import Tip
        self.primary_btns = {}
        nic_label = label(top, "NIC", NYX_ACCENT, MONO_BOLD)
        nic_label.pack(side="left", padx=(0, 8))
        self.pi_sw = Switch(top, self.toggle_nic, label_w=12, quiet=True)
        self.pi_sw.pack(side="left")
        self.nic_words = label(top, "", WARN, SMALL)      # only when there is more to say than ON / OFF
        self.nic_words.pack(side="left", padx=(6, 0))
        for widget in (nic_label, self.pi_sw):
            Tip(widget, modes.NIC_TIP)
        from . import nic
        if wgpc.script_path() is None and not nic.available():   # nothing to switch: no switch to offer
            nic_label.pack_forget()
            self.pi_sw.pack_forget()
        # VM: rides whatever route is current above (NIC/Everywhere on or off) - it picks nothing of
        # its own. Hidden the same way NIC is hidden above: no VM found means no switch to offer.
        from . import vm_route
        self.vm_label = label(top, "VM", NYX_ACCENT, MONO_BOLD)
        self.vm_label.pack(side="left", padx=(16, 8))
        self.vm_sw = Switch(top, self.toggle_vm, label_w=12, quiet=True)
        self.vm_sw.pack(side="left")
        Tip(self.vm_label, modes.VM_ROUTE_TIP)
        Tip(self.vm_sw, modes.VM_ROUTE_TIP)
        if not vm_route.available():
            self.vm_label.pack_forget()
            self.vm_sw.pack_forget()
        self.more_btn = button(self._bar, "Advanced modes", self.toggle_more)
        self.more_btn.pack(side="right")
        Tip(self.more_btn, "Other ways to connect: TUN (proxy route), Strict mode, and the VPN app's modes.")
        self._top_row = top
        second = tk.Frame(card, bg=CARD)
        second.pack(fill="x", pady=(6, 0))
        self._second_row = second
        self.primary_help = label(card, "", MUTED, SMALL, wraplength=840)   # not shown: NIC explains itself on hover
        # Advanced modes: hidden until asked for.
        self.adv = tk.Frame(card, bg=CARD)
        grid = tk.Frame(self.adv, bg=CARD)
        grid.pack(anchor="w", pady=(8, 0))

        def adv_row(row: int, name: str, control, hint: str, tip: str):
            title = label(grid, name.upper(), NYX_ACCENT, MONO_BOLD)
            title.grid(row=row, column=0, sticky="w", padx=(0, 10), pady=2)
            control.grid(row=row, column=1, sticky="w", pady=2)
            label(grid, hint, MUTED, SMALL).grid(row=row, column=2, sticky="w", padx=(12, 0))
            for widget in (title, control):
                Tip(widget, tip)

        row = 0
        self.adv_grid = grid
        if IS_WINDOWS and tunservice.installed():
            self.tun_sw = Switch(grid, self.toggle_tun, label_w=120)
            self.tun_only_btn = label(grid, "", FG, SMALL)
            adv_row(row, "TUN (proxy route)", self.tun_sw, "every program into Hydroxy's core and its route",
                    modes.APP_TUN_TIP)
            self.strict_sw = Switch(grid, self.toggle_strict, label_w=70)
            adv_row(row + 1, "Strict mode", self.strict_sw, "TUN with no program exceptions",
                    modes.STRICT_TIP)
            row += 2
        else:
            self.tun_sw = Switch(grid, self.toggle_tun, label_w=120)       # kept for refresh(), never shown
            self.strict_sw = Switch(grid, self.toggle_strict, label_w=70)
            self.tun_only_btn = label(grid, "", FG, SMALL)
        self._vpn_modes = None
        if self.app.cfg.mullvad_enabled:          # the VPN app's modes: in Advanced modes
            for key, hint in (("vpn", "the VPN app alone, no route"),
                              ("both", "System proxy route, then the VPN app")):
                b = button(grid, modes.MODES[key], lambda k=key: self.app.set_connection_mode(k))
                self.connection_btns[key] = b
                adv_row(row, "", b, hint, modes.ABOUT[key])
                row += 1
        self._strict_test = False
        self._tun: dict = {}
        if getattr(self.app, "show_more_modes", False):
            self.adv.pack(fill="x", before=self._second_row)

        # System proxy and its Mode, on the same line as NIC (hidden together while NIC is on)
        row = tk.Frame(top, bg=CARD)
        row.pack(side="left", padx=(16, 0))
        self.proxy_row = row
        proxy_label = label(row, "SYS PRX", NYX_ACCENT, MONO_BOLD)
        proxy_label.pack(side="left")
        # a switch: it shows only what Windows reports, and a spinner while a change is on its way
        self.proxy_sw = Switch(row, self.flip_proxy, label_w=12, quiet=True)
        self.proxy_sw.pack(side="left", padx=(8, 4))
        self._proxy_tip = Tip(proxy_label, "")
        Tip(self.proxy_sw, "Split routing: apps that follow the system proxy go through Hydroxy and your route. "
                           "Apps that ignore it, and UDP, are not covered (NIC covers everything).")
        self.proxy_text = label(row, "", MUTED, SMALL)          # kept for its words; shown on hover only
        self._proxy_shown = False          # the address is hidden until the owner reveals it; never saved
        self.proxy_eye = button(row, "show", self.toggle_proxy_address)
        self.proxy_eye.pack(side="left")
        Tip(self.proxy_eye, "Show the address the system proxy points at for 60 s.")
        mode_box = tk.Frame(self._bar, bg=CARD)          # MODE: in the top bar, just inside Advanced modes
        mode_box.pack(side="right", padx=(0, 12), after=self.more_btn)
        self.mode_box = mode_box
        mode_label_w = label(mode_box, "MODE", NYX_ACCENT, MONO_BOLD)
        mode_label_w.pack(side="left", padx=(0, 6))
        self.mode_btns = {}
        for mode in api.MODES:
            b = button(mode_box, mode_label(mode, ""), lambda m=mode: self.set_mode(m))
            Tip(b, MODE_TIPS.get(mode, ""))
            b.pack(side="left", padx=1)
            self.mode_btns[mode] = b
        self.vpn_sw = None
        if self.app.cfg.mullvad_enabled:
            box = tk.Frame(self._top_row, bg=CARD)   # VPN EXIT: with the other ON / OFF switches
            box.pack(side="left", padx=(16, 0))
            self.vpn_box = box
            self.vpn_label = label(box, "VPN EXIT", NYX_ACCENT, MONO_BOLD)
            self.vpn_label.pack(side="left", padx=(0, 8))
            self.vpn_sw = Switch(box, self.toggle_mullvad, label_w=12, quiet=True)
            self.vpn_sw.pack(side="left")
            for widget in (self.vpn_sw, self.vpn_label):
                Tip(widget, "The VPN app on this computer: ON connects it, OFF disconnects it. Not needed when your "
                            "chain already ends in a VPN on the gateway or relay.")
            # the entry server (multihop) sits with the other advanced choices
            self.vpn_entry_sw = Switch(self.adv_grid, self.toggle_entry, label_w=60)
            self.vpn_entry_label = label(self.adv_grid, "VPN ENTRY (MULTIHOP)", NYX_ACCENT, MONO_BOLD)
            self.vpn_entry_label.grid(row=10, column=0, sticky="w", padx=(0, 10), pady=2)
            self.vpn_entry_sw.grid(row=10, column=1, sticky="w", pady=2)
            label(self.adv_grid, "the VPN app adds a first server in front of its exit", MUTED, SMALL).grid(
                row=10, column=2, sticky="w", padx=(12, 0))
            for widget in (self.vpn_entry_sw, self.vpn_entry_label):
                Tip(widget, "Multihop in the VPN app: traffic enters at one VPN server and leaves at another.")
            self.vpn_where = label(box, "", MUTED, SMALL)   # where the VPN exits: hidden until clicked
            self.vpn_where.configure(cursor="hand2")
            self.vpn_where.bind("<Button-1>", lambda _e: self._toggle_map_eye())
            self.vpn_where.pack(side="left", padx=10)
            self._vpn_asked = False
            self._vpn_ours = False      # True once this window connected it; False means it was already up
        self.mode_help = label(card, "", MUTED, SMALL)          # not shown: the Mode words are on hover
        self._mode_tip = Tip(mode_label_w, "")
        self.nic_note = label(card, "NIC is on: System proxy, Mode and TUN (proxy route) are hidden until it is off.",
                              MUTED, SMALL)
        self._nic_hidden = False

    def toggle_more(self):
        self.app.show_more_modes = not getattr(self.app, "show_more_modes", False)
        if self.app.show_more_modes:
            self.adv.pack(fill="x", before=self._second_row)
        else:
            self.adv.pack_forget()
        self.refresh()

    def primary_mode(self) -> str:
        """Which everyday mode is in effect: "everywhere", "split", "off", or "" (an advanced mode is on)."""
        pi = self.app.pi
        if pi.want == "on" or pi.state in ("on", "no-pi", "starting", "stopped"):
            return "everywhere"
        if self._tun.get("state") not in (None, "off", "not-installed"):
            return ""
        if self.app.cfg.mullvad_enabled and self.app.data.get("mullvad") in ("connected", "connecting"):
            return ""
        return "split" if self._proxy_is_ours() and self.app.core.running else "off"

    def set_primary(self, key: str):
        now = self.primary_mode()
        if key == now:
            self.app.footer.configure(text=f"Already {modes.PRIMARY[key]}.")
            return
        pi = self.app.pi
        if key == "everywhere":
            if wgpc.script_path() is None:
                messagebox.showinfo("Everywhere", "The WireGuard tunnel script is missing from this copy of Hydroxy.")
                return
            if not self.app.cfg.has_gateway:
                messagebox.showinfo("Everywhere", "Set up your WireGuard gateway first: Advanced, then Setup.")
                return
            if self._tun.get("state") not in (None, "off", "not-installed"):
                messagebox.showinfo("Everywhere", "TUN (proxy route) is on. Turn it off under Advanced modes first.")
                return
            self.toggle_pi()
            return
        target = "proxy" if key == "split" else "off"
        if pi.busy():
            if not messagebox.askokcancel(modes.PRIMARY[key], "Everywhere is on. Hydroxy will take the WireGuard "
                                          "tunnel down first, then switch.\n\n" + modes.PRIMARY_ABOUT[key]):
                return
            done, text = wgpc.launch("down", wgpc.script_path(), hwnd=self._hwnd())
            if not done:
                messagebox.showerror("WireGuard tunnel", text)
                return
            pi.ask("off")
            pi.took.discard("proxy")          # the new mode decides the proxy, not the old hand-over
            pi.save()
            self.app.after_pi_off = target
            self.app.footer.configure(text=text)
            self.refresh()
            return
        self.app.set_connection_mode(target)
    def tun_only(self):
        """TUN alone: the proxy and the VPN come off, every program goes through the tunnel."""
        if self._tun.get("state") == "on" and not self._proxy_is_ours():
            self.app.footer.configure(text="Already TUN only.")
            return
        if self._tun.get("state") != "on":
            self.toggle_tun()      # asks first; also takes the proxy and the VPN down, which TUN cannot share

    def _is_strict(self) -> bool:
        return self._tun.get("state") == "on" and not self._proxy_is_ours() and not self.app.exceptions

    def toggle_strict(self):
        """Strict mode: TUN on, proxy off, no program exceptions, then the leak test runs by itself."""
        if self._is_strict():
            self.toggle_tun()      # turning it off is turning TUN off
            return
        if self._pi_blocks("Strict mode"):
            return
        listed = len(self.app.exceptions)
        if not messagebox.askyesno("Strict mode", "Hydroxy will:\n1. Remove all " + (f"{listed} " if listed else "") +
                                   f"program exceptions, so nothing skips the tunnel\n2. Turn the {OS} proxy off\n"
                                   "3. Turn TUN on (every program through the route; the VPN disconnects, because it "
                                   "cannot share the tunnel)\n4. Run the UDP / WebRTC leak test\n\n"
                                   "Games and anything that needs UDP will not work while this is on."):
            return
        if listed:
            self.app.exceptions = []
            exceptions.save(self.app.cfg.data_dir, [])
            self._draw_exceptions()
        self._want("strict", "on", 90.0)
        self._strict_test = True
        if self._tun.get("state") != "on":
            self.toggle_tun()
        elif listed:
            self.apply_exceptions()     # TUN is already on with the old list: send the empty one to it

    def toggle_mullvad(self):
        """The switch is the owner's yes: no extra question. It shows STARTING / STOPPING until the VPN itself reports."""
        connected = self.app.data.get("mullvad") in ("connected", "connecting")
        if not connected and self._pi_blocks("The VPN app"):
            return
        action = "mullvad_disconnect" if connected else "mullvad_connect"
        target = "off" if connected else "on"
        self._want("vpn", target, 45.0)
        self._vpn_ours = target == "on"

        def done(result: dict) -> None:
            if not result.get("ok"):                          # the command itself was refused: say so, do not spin
                self._pending.pop("vpn", None)
                self._failed["vpn"] = ("DID NOT START" if target == "on" else "DID NOT STOP", time.monotonic() + 15.0, target)
                self.refresh()
            else:
                self._read_vpn()

        self.app._run("vpn_action", lambda: actions.run_action(action, action, self.app.cfg), done)

    def toggle_entry(self):
        """VPN ENTRY: the multihop entry server, on or off on its own. Shows STARTING / STOPPING until the VPN reports it."""
        info = self.app.extra.get("vpn") or {}
        target = "off" if info.get("multihop") == "on" else "on"
        self._want("vpn_entry", target, 30.0)

        def work() -> tuple:
            ok, text = vpn.run(vpn.command("multihop", target))
            return ok, vpn.read_state(relays=info.get("countries")) if ok else {}

        def done(result: tuple) -> None:
            ok, state = result
            if not ok:
                self._pending.pop("vpn_entry", None)
                self._failed["vpn_entry"] = ("DID NOT START" if target == "on" else "DID NOT STOP",
                                             time.monotonic() + 15.0, target)
            else:
                self.app.extra["vpn"] = state
            self.refresh()

        self.app._run("vpn_entry", work, done)

    def _read_vpn(self) -> None:
        """Ask the VPN app itself what it is doing now; keeps asking every two seconds while a click is waiting."""
        def work() -> str:
            return routes.parse_mullvad_status(self.app.facts.mullvad_status_text())

        def got(state: str) -> None:
            self.app.data["mullvad"] = state
            self.refresh()
            if "vpn" in self._pending:
                self.app.after(2000, self._read_vpn)

        self.app._run("vpn_state", work, got)

    # ----- switches: what is drawn is only what the backend reports, plus a visible wait after a click -----
    def _want(self, name: str, target: str, wait_s: float) -> None:
        self._pending[name] = switchstate.command(target, time.monotonic(), wait_s)
        self._failed.pop(name, None)
        self.refresh()

    def _drive(self, name: str, switch, real: str) -> None:
        now = time.monotonic()
        failed = self._failed.get(name)
        if failed and now < failed[1] and real != failed[2]:
            switch.set("bad", failed[0])
            return
        self._failed.pop(name, None)
        pending = self._pending.get(name)
        state, words, pending = switchstate.display(real, pending, now)
        if pending is None:
            had = self._pending.pop(name, None)
            if state == "bad" and words.startswith("DID NOT") and had:
                self._failed[name] = (words, now + 15.0, had[0])
        else:
            self._pending[name] = pending
        switch.set(state, words)

    def flip_proxy(self):
        want_on = not self._proxy_is_ours()
        self.set_system_proxy(want_on)
        self._want("proxy", "on" if want_on else "off", 6.0)

    def _hwnd(self) -> int:
        try:
            return int(self.app.wm_frame(), 16)
        except (ValueError, tk.TclError):
            return 0

    def _traffic(self, parent):
        card = tk.Frame(parent, bg=CARD)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        card_title(head, "03 // LIVE_TRAFFIC", "LIVE").pack(side="left")
        self.pulse = label(head, "", MUTED, SMALL)
        self.pulse.pack(side="right")
        tiles = tk.Frame(card, bg=CARD)
        tiles.pack(fill="x", pady=(6, 4))
        self.stats = {}
        for column, (key, title, colour) in enumerate([
                ("down", "Download", DOWN_COLOUR), ("up", "Upload", UP_COLOUR),
                ("active", "Active connections", None), ("total", "Used since start", None),
                ("memory", "Core memory", None)]):
            tiles.columnconfigure(column, weight=1, uniform="tile")
            cell = tk.Frame(tiles, bg=CARD)
            cell.grid(row=0, column=column, sticky="w")
            name = tk.Frame(cell, bg=CARD)
            name.pack(anchor="w")
            if colour:  # the swatch is the legend for the graph below
                tk.Frame(name, bg=colour, width=10, height=3).pack(side="left", padx=(0, 5))
            label(name, title, MUTED, SMALL).pack(side="left")
            self.stats[key] = label(cell, "-", FG, BIG)
            self.stats[key].pack(anchor="w")
        self.graph = tk.Canvas(card, height=130, bg=CARD, highlightthickness=0)
        self.graph.pack(fill="x")
        self.graph.bind("<Configure>", lambda e: self._draw_graph())
        self.graph.bind("<Motion>", lambda e: (setattr(self, "hover_x", e.x), self._draw_graph()))
        self.graph.bind("<Leave>", lambda e: (setattr(self, "hover_x", None), self._draw_graph()))

    def _routes(self, parent):
        card = self.app._card(parent)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        card_title(head, "01 // CURRENT_PROXY", "").pack(side="left")
        from .app import Tip
        button(head, "Ping all", self.ping_all).pack(side="right")
        button(head, "Compare (5 pings each)", self.compare_all).pack(side="right", padx=(8, 0))
        button(head, "Measure delay", self.measure_delay, primary=True).pack(side="right", padx=(8, 0))
        key = tk.Frame(card, bg=CARD)
        key.pack(fill="x", pady=(8, 0))
        for colour, text in ((SETUP_COLOUR, "opening a new connection (paid once per connection)"),
                             (TRIP_COLOUR, "one round trip after it is open")):
            tk.Frame(key, bg=colour, width=14, height=10).pack(side="left", padx=(0, 6))
            label(key, text, MUTED, SMALL).pack(side="left", padx=(0, 18))
        Tip(head.winfo_children()[0], PING_WORDS)           # the card's name explains Ping on hover
        self._auto_spare = tk.Frame(card, bg=CARD)          # never packed: the switch when no route is listed
        self.auto_btn = self._auto_switch(self._auto_spare)[1]
        self._auto_btns = [self.auto_btn]
        button(head, "Daisy chains and servers", lambda: self.app.show_tab("setup")).pack(side="right", padx=8)
        button(head, "Auto backup", lambda: autoui.open_window(self.app)).pack(side="right")
        if any(h.get("protocol") == "shadowsocks" for h in self._saved_hops().get("hops", [])):   # a relay to point
            button(head, chainmode.exit_label(self.app.cfg), lambda: exitpick.open_window(self.app)).pack(side="right", padx=(0, 8))
            button(head, "Chain mode", lambda: chainmode.open_window(self.app)).pack(side="right", padx=(0, 8))
            button(head, "Live chain", lambda: livechain.open_window(self.app)).pack(side="right", padx=(0, 8))
        self.auto_note = label(card, "", MUTED, SMALL)
        self.auto_note.pack(anchor="w", pady=(4, 0))
        from .ui import LINE
        border = tk.Frame(card, bg=LINE, padx=1, pady=1)
        border.pack(fill="x", pady=(4, 0))
        self.route_rows = tk.Frame(border, bg=CARD, padx=6, pady=2)
        self.route_rows.pack(fill="x")
        self._routes_open = False
        self._route_rows: dict[str, tuple] = {}
        self._routes_shown = None
        self.route_widgets: dict[str, tuple] = {}
        self.route_sparks: dict[str, tk.Canvas] = {}

    def _auto_switch(self, parent):
        """AUTO PING: a small label and switch, for the route row."""
        from .app import Tip
        box = tk.Frame(parent, bg=CARD)
        name = label(box, "AUTO PING", NYX_ACCENT, MONO_BOLD)
        name.pack(side="left", padx=(0, 6))
        switch = Switch(box, self.toggle_auto_ping, label_w=12, quiet=True)
        switch.pack(side="left")
        for widget in (name, switch):
            Tip(widget, f"AUTO PING ON: every route is pinged every {AUTO_PING_S} s. Its delay blocks sit beside the ping icon: one bar per ping, taller is slower, a red square is a failure.")
        return box, switch

    def toggle_routes(self) -> None:
        """Open or close the route list. Closed, only the route in use shows; open, every route does."""
        self._routes_open = not self._routes_open
        self._show_route_rows(self.app.live.chosen)

    def choose_and_close(self, name: str) -> None:
        self.choose(name)
        self._routes_open = False
        self._show_route_rows(name)

    def _show_route_rows(self, chosen) -> None:
        if not self._route_rows:
            return
        key = (self._routes_open, chosen, tuple(self._route_rows))
        if key == self._routes_shown:
            return
        self._routes_shown = key
        in_list = chosen if chosen in self._route_rows else next(iter(self._route_rows))
        for name, (row, title, words, auto_box, ping) in self._route_rows.items():
            row.pack_forget()
            auto_box.pack_forget()
            if name == in_list:              # AUTO PING: on the route in use, just before its ping icon
                auto_box.pack(side="left", padx=(6, 8), before=ping)
            arrow = ("  ▴" if self._routes_open else "  ▾") if name == in_list else ""
            title.configure(text=words + arrow)
        order = [in_list] + ([n for n in self._route_rows if n != in_list] if self._routes_open else [])
        for name in order:
            self._route_rows[name][0].pack(fill="x", pady=2)

    def _sites(self, parent, compact: bool = False):
        card = self.app._card(parent)
        if compact:
            card.configure(padx=8, pady=6)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        card_title(head, "05 // SITE_CHECKS", "").pack(side="left")
        button(head, "Test all", self.test_sites).pack(side="right")
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill="x", pady=(6, 0))
        self.site_widgets = {}
        self.site_bars = {}
        for index, (name, url) in enumerate(api.SITES):
            grid.columnconfigure(index % 4, weight=1, uniform="site")
            tile = tk.Frame(grid, bg=HOVER, padx=6 if compact else 10, pady=3 if compact else 7, cursor="hand2")
            tile.grid(row=index // 4, column=index % 4, sticky="nsew", padx=2, pady=2)
            title = label(tile, name, FG, SMALL if compact else BOLD, bg=HOVER)
            title.pack(side="left" if compact else "top", anchor="w")
            result = label(tile, "—" if compact else "not tested", MUTED, SMALL, bg=HOVER)
            result.pack(side="right" if compact else "top", anchor="e" if compact else "w", padx=(6, 0) if compact else 0)
            speed = tk.Canvas(tile, height=2 if compact else 3, width=10, bg=HOVER, highlightthickness=0)
            speed.pack(side="bottom" if compact else "top", fill="x", pady=(2, 0) if compact else (4, 0))
            self.site_bars[name] = speed
            for widget in (tile, title, result):
                widget.bind("<Button-1>", lambda e, n=name, u=url: self.test_site(n, u))
            self.site_widgets[name] = result

    def _ip(self, parent):
        """One full-width row: title, the address details (masked until Reveal), and its buttons."""
        card = tk.Frame(parent, bg=HOVER, padx=10, pady=6)
        card.pack(fill="x", pady=(4, 6))
        card_title(card, "06 // IP_INFO", "", bg=HOVER).pack(side="left", anchor="n")
        button(card, "Check", self.check_ip).pack(side="right", anchor="n")
        self.reveal_btn = button(card, "Reveal", self.toggle_ip)
        self.reveal_btn.pack(side="right", anchor="n", padx=8)
        self.ip_text = label(card, "", MUTED, FONT_MONO, bg=HOVER, wraplength=1000)
        self.ip_text.pack(side="left", padx=(16, 0), fill="x", expand=True)

    # ----- actions -----
    def _controller(self):
        if self.app.core.controller and self.app.core.running:
            return self.app.core.controller
        self.app.footer.configure(text="Start the core first.")
        return None

    def full_check(self):
        if not self._controller():
            return
        self.app.live.sites.clear()
        self.ping_all()
        self.test_sites()
        self.check_ip()

    def test_site(self, name: str, url: str):
        if not self._controller():
            return
        # with NIC on, the test goes the way every app does: straight out, captured by NIC
        port = 0 if self.app.pi.state == "on" else self.app.cfg.clash_mixed_port
        self.site_widgets[name].configure(text="testing...", fg=MUTED)

        def done(result):
            self.app.live.sites[name] = result
            self.app.render()

        host = urlsplit(url).hostname or ""
        route, mapped = self._way_to(host)
        self._send(f"site:{name}", lambda: api.site_test(url, port), done,
                   lambda result, took: result["ms"] if result["ok"] else None,
                   kind="site", route=route, name=name, host=host, mapped=mapped)

    def _map_route(self) -> str:
        """The route whose path the map is drawing."""
        live = self.app.live
        return "DIRECT" if live.mode == "direct" else live.route

    def _way_to(self, host: str) -> tuple[str, bool]:
        """(route a page request through Hydroxy's port should take, whether the map draws that path).
        A website rule can send one host elsewhere in My rules mode."""
        live = self.app.live
        if live.mode == "rule":
            data = self._saved_setup() or {}
            rules = [(rule, "DIRECT") for rule in data.get("direct_rules", [])]
            rules += [(entry["match"], entry["via"]) for entry in data.get("route_rules", [])]
            for rule, via in rules:
                kind, _, value = rule.partition(",")
                value = value.split(",")[0].strip().lower()
                if kind == "DOMAIN-SUFFIX" and (host == value or host.endswith("." + value)):
                    return via, via == self._map_route()
        return self._map_route(), True

    def _send(self, key: str, fn, done, ms_of, **request):
        """Run one request in the background, recording when it really goes and what really came back."""
        log = self.app.live.activity

        def work():
            sent = log.sent(**request)
            try:
                result = fn()
            except Exception:
                log.answered(sent, None)
                raise
            log.answered(sent, ms_of(result, int((log.clock() - sent.sent_at) * 1000)))
            return result

        self.app._run(key, work, done)   # does nothing if the same request is still running
        self.app.after(80, self._draw_activity)

    def _on_map(self, request) -> bool:
        return request.mapped and request.route == self._map_route()

    def _flights(self) -> list:
        if self.preview_note.cget("text"):
            return []
        log = self.app.live.activity
        now = log.clock()
        found = (activity.flight(r, now) for r in log.recent() if self._on_map(r))
        return [f for f in found if f]

    def _activity_panel(self, card):
        pair = tk.Frame(card, bg=CARD)
        pair.pack(fill="x")
        box = self.activity_box = tk.Frame(pair, bg=CARD)
        box.pack(side="left", fill="both", expand=True)
        who = tk.Frame(pair, bg=CARD)
        who.pack(side="left", fill="both", expand=True, padx=(24, 0))
        self._exposure(who)
        label(box, "What Hydroxy is sending", FG, BOLD).pack(anchor="w")
        self.activity_note = label(box, "Requests Hydroxy made, not individual network packets.", MUTED, SMALL)
        self.activity_note.pack(anchor="w")
        from .app import Tip
        Tip(box.winfo_children()[0], "Each envelope on the map is one request Hydroxy made (not single network "
                                     "packets: each takes several). It is slowed down; where it is on the way is "
                                     "only an illustration.")
        self.activity_rows = []
        for _ in range(ACTIVITY_ROWS):
            title, detail = label(box, "", FG, SMALL), label(box, "", MUTED, SMALL)
            title.pack(anchor="w")
            detail.pack(anchor="w")
            self.activity_rows.append((title, detail))

    def _draw_activity(self):
        """Newest first. Only the words change; nothing is rebuilt."""
        rows = getattr(self, "activity_rows", None)
        if not rows or not rows[0][0].winfo_exists():
            return
        latest = self.app.live.activity.recent()[::-1][:len(rows)]
        for index, (title, detail) in enumerate(rows):
            if index < len(latest):
                words = activity.explain(latest[index], self._on_map(latest[index]))
            elif index == 0:
                words = ("Nothing yet. Press Ping, Compare, Measure delay or Test all to see what your PC sends.", "")
            else:
                words = ("", "")
            if (title.cget("text"), detail.cget("text")) != words:
                title.configure(text=words[0])
                detail.configure(text=words[1])

    def activity_text(self) -> str:
        parts = [self.activity_note] + [widget for row in self.activity_rows for widget in row]
        return "\n".join(widget.cget("text") for widget in parts)

    def test_sites(self):
        for name, url in api.SITES:
            self.test_site(name, url)

    def ping(self, name: str):
        controller = self._controller()
        if not controller:
            return

        def done(ms):
            self.app.live.compared.pop(name, None)
            self.app.live.pings[name] = ms
            self.app.live.note_delay(name, ms)
            self.app.render()

        self._send(f"ping:{name}", lambda: controller.delay(name), done, lambda ms, took: ms,
                   kind="ping", route=name)

    def ping_all(self):
        for name in self.app.live.options:
            self.ping(name)

    def measure_delay(self):
        if not self._controller():
            return
        live = self.app.live
        name = "DIRECT" if live.mode == "direct" else live.route
        port = self.app.cfg.clash_mixed_port
        self.app.footer.configure(text=f"Measuring {name}...")

        def done(result):
            if live.route != name and live.mode != "direct":
                self.app.footer.configure(text="The route changed while measuring. Press Measure delay again.")
                return
            if result is None:
                live.timings.pop(name, None)
                self.app.footer.configure(text=f"Could not measure {name}.")
            else:
                live.timings[name] = result
                self.app.footer.configure(
                    text=f"{name}: {result['trip']} ms per round trip (best {result['best']}), "
                         f"{result['first']} ms for a new connection and first page.")
            self.app.render()

        watch = live.activity.watcher("delay", name)
        self.app._run("timing", lambda: api.timing(port, watch=watch), done)
        self.app.after(80, self._draw_activity)

    def compare_all(self):
        controller = self._controller()
        if not controller:
            return
        for name in self.app.live.options:
            self.app.footer.configure(text="Comparing routes, 5 pings each...")

            def done(result, n=name):
                self.app.live.pings[n] = result["median"]
                self.app.live.note_delay(n, result["median"])
                self.app.live.compared[n] = result
                self.app.footer.configure(text="Compared. Lower is quicker; a small +/- is steadier.")
                self.app.render()

            watch = self.app.live.activity.watcher("compare", name)
            self.app._run(f"compare:{name}", lambda n=name, w=watch: controller.compare(n, watch=w), done)
        self.app.after(80, self._draw_activity)

    def check_ip(self):
        if not self._controller():
            return
        # with NIC on, ask the way every app goes: straight out, captured by NIC (the core's route may be unused)
        port = 0 if self.app.pi.state == "on" else self.app.cfg.clash_mixed_port

        def done(info):
            self.app.live.ip = info
            self.app.render()

        route, mapped = self._way_to(activity.KINDS["ip"][1])
        self._send("ip", lambda: api.ip_info(port), done, lambda info, took: took if info else None,
                   kind="ip", route=route, mapped=mapped)

    def toggle_ip(self):
        self.app.live.ip_shown = not self.app.live.ip_shown
        self.refresh()

    def choose(self, name: str):
        controller, live = self._controller(), self.app.live
        if not controller or not live.group:
            return
        group, mode = live.group, live.mode

        def work():
            controller.select(group, name)
            if mode == "global":
                controller.select("GLOBAL", name)
            return name

        def done(chosen):
            live.proxies.get(group, {})["now"] = chosen
            live.sites.clear()
            live.ip = None  # results from the old route say nothing about the new one
            self._remember_route(chosen)
            self.app.render()

        self.app._run("choose", work, done)

    def _remember_route(self, name: str):
        path = routing.setup_path(self.app.cfg)
        if not path.is_file():
            self.app.footer.configure(text=f"Now using {name}. This lasts until the core restarts.")
            return
        try:
            saved = self._saved_hops()
            autoroute.set_on(self.app.cfg, name == autoroute.NAME)
            if name == autoroute.NAME:
                pass                                             # auto.json holds it; the saved route stays
            elif name in {h["name"] for h in saved["hops"]}:     # a hop of the hop chain card
                hops.save(hops.path_of(self.app.cfg), hops.set_active(saved, name))
            else:
                routing.save(path, {**routing.load(path), "active": name})
                if saved["active"]:
                    hops.save(hops.path_of(self.app.cfg), hops.set_active(saved, ""))
            self.app.footer.configure(text=f"Now using {name}.")
        except (OSError, ValueError, KeyError, TypeError):
            self.app.footer.configure(text=f"Now using {name}, but it could not be saved.")

    def set_mode(self, mode: str):
        controller = self._controller()
        if not controller:
            return
        route = self.app.live.chosen

        def work():
            controller.set_mode(mode, route)
            return mode

        def done(new_mode):
            self.app.live.mode = new_mode
            self.app.live.sites.clear()
            self.app.live.ip = None
            self.app.render()

        self.app._run("mode", work, done)

    def _covered_by_nic(self, route: str) -> bool:
        """NIC is on and this route reaches the gateway over the home network, which NIC blocks by design."""
        if self.app.pi.state != "on":
            return False
        return route in GATEWAY_ROUTES or route == nic_gateway_name(self.app)

    def _blocked_by_tun(self, route: str) -> bool:
        """While TUN is on, going straight out is blocked by design: a failed DIRECT test is that, not a fault."""
        return route == "DIRECT" and getattr(self, "_tun", {}).get("state", "") in layouts.TUN_ACTIVE

    def set_system_proxy(self, want_on: bool):
        """On points Windows at Hydroxy; Off clears whatever Windows proxy is set. Already there: nothing to do."""
        enabled, _ = self.app.proxy_state
        if want_on and self._proxy_is_ours():
            return
        if not want_on and not enabled:
            return
        self._restore_proxy = False        # the owner chose; TUN will not undo that
        self.app.do_action("set_system_proxy_clash" if want_on else "clear_system_proxy")

    def toggle_proxy_address(self):
        self._proxy_shown = not self._proxy_shown
        self.proxy_eye.configure(text="hide" if self._proxy_shown else "show")
        self.refresh()

    def _masked(self, server: str) -> str:
        return server if self._proxy_shown else "*" * max(3, len(server) // 2)

    def proxy_words(self) -> tuple[str, str]:
        """(state, words) exactly as Windows has it now: "on" (Hydroxy), "off", or "other" (another proxy)."""
        enabled, server = self.app.proxy_state
        if self._proxy_is_ours():
            chosen = self.app.live.chosen if self.app.core.running else ""
            route = f" > {routing.display(chosen, self._route_kinds())}" if chosen else ""
            return "on", f"{OS} sends proxy-aware apps to Hydroxy{route} ({self._masked(server)})"
        if enabled:
            return "other", f"{OS} is set to another proxy ({self._masked(server) if server else 'address not shown'})"
        return "off", f"{OS} proxy is off: apps connect on their own"

    def explain_tun(self):
        if not messagebox.askyesno("TUN mode", "TUN is not installed yet.\n\n"
                                   "It captures every program's traffic through a virtual network adapter. Hydroxy's "
                                   "own service does this, so no program of yours runs with administrator rights. "
                                   "Windows asks for administrator rights once and the installer shows exactly what "
                                   "it will do first. No design can honestly be promised as 100% secure.\n\n"
                                   "Install it now?"):
            return
        self.app.footer.configure(text=tunservice.manage_in_console("install")[1])

    def offer_tun_update(self) -> None:
        """The installed TUN service is older than this Hydroxy: offer the update once per build."""
        build = tunservice.bundled()
        if build is None or not tunservice.needs_update(build=build):
            return
        marker = Path(self.app.cfg.data_dir) / "tun_update_declined"
        stamp = str(build.stat().st_mtime_ns)
        try:
            if marker.read_text(encoding="utf-8").strip() == stamp:
                return
        except OSError:
            pass
        if messagebox.askyesno("Update the TUN service", "The TUN service on this PC is older than this Hydroxy.\n\n"
                               "Update it now? Windows asks for administrator rights twice (remove the old one, "
                               "install the new one). After that, NIC or TUN asks for its settings once."):
            self.app.footer.configure(text=tunservice.manage_in_console("update", build)[1])
            return
        try:
            marker.write_text(stamp, encoding="utf-8")
        except OSError:
            pass

    def toggle_tun(self, via_nic: bool = False):
        tun = tunservice.read()
        state = tun["state"]
        if state == "not-installed":
            self.explain_tun()
            return
        from . import nic
        if not via_nic and state == "off" and nic.available() and nic.route_is_wireguard():
            messagebox.showinfo("TUN (proxy route)", "The TUN service is set up for NIC (WireGuard to your gateway). "
                                "Use the NIC switch for that. To use TUN with a proxy route instead, apply its "
                                "settings from the Program exceptions panel; NIC then sets WireGuard back the next "
                                "time you switch it on.")
            return
        if state == "off" and self._pi_blocks("TUN"):
            return
        way_back = ("\n\nIf you are ever left without internet: run tun/manage.ps1 -Action unblock in a "
                    "normal PowerShell window (Windows asks for administrator rights), or restart Windows.")
        if state == "off":
            what = "NIC" if via_nic else "TUN (proxy route)"
            how = (f"{tun['route']} (WireGuard to your gateway)" if via_nic else (tun['route'] or 'your route'))
            if not messagebox.askyesno(f"Are you sure you want ALL via {'NIC' if via_nic else 'TUN'}?",
                    f"Everything on this PC goes through {how}. Nothing else gets out.\n"
                    f"If the gateway is down, you have no internet until you turn {what} off.\n"
                    "Turning it off asks Windows for admin rights." + (
                        "\nSYS PRX goes off while it is on, and comes back after." if self._proxy_is_ours() else "")
                    + "\n\nStuck offline? Run tun/manage.ps1 -Action unblock, or restart Windows."):
                return
            vpn_on = self.app.data.get("mullvad") in ("connected", "connecting")
            target = "on"
            done, text = tunservice.start()
            self.app.tun_hand_over = set()   # on the App: this screen is rebuilt on every tab change
            if done and vpn_on:                   # the VPN's own firewall blocks the tunnel: they cannot both run
                self.app.tun_hand_over.add("vpn")
                text += "\nThe VPN disconnects once TUN is blocking, and reconnects when TUN is off."
            if done and self._proxy_is_ours():   # TUN already captures every program; the proxy only gets in the way
                self.app.tun_hand_over.add("proxy")
                text += f"\nThe {OS} proxy turns off once TUN is blocking, and comes back when TUN is off."
        elif state in tunservice.PROBLEMS or state == "starting":
            choice = allowpc.choose(self.app, tun["route"])     # red warning: what each choice does
            if choice is None:
                return
            if choice == "allow":
                target = "off"
                done, text = allowpc.allow_this_pc_only(self.app.cfg.data_dir, self.app, tun["route"], True,
                                                        hwnd=self._hwnd())
            elif choice == "off":
                target = "off"
                done, text = tunservice.stop_elevated(hwnd=self._hwnd())
            else:
                target = "on"
                done, text = tunservice.start()
        else:
            if not messagebox.askyesno("Turn TUN off?", "This asks Windows for administrator rights, removes the "
                    "blocking rules and stops the tunnel. Traffic goes back to how it was before." + way_back):
                return
            target = "off"
            done, text = tunservice.stop_elevated(hwnd=self._hwnd())
        if done and target == "off":
            self.app.tun_hand_over = set()
        if done:     # no pop-up here: it would take the focus from the Windows prompt. The switch shows the wait.
            self._want("tun", target, 60.0)
            self.app.footer.configure(text=text)
        else:
            messagebox.showerror("TUN", text)

    # ----- the WireGuard tunnel, Everywhere (its memory and polling live on the App: this screen is rebuilt often) -----
    def _pi_blocks(self, what: str) -> bool:
        return self.app.pi_blocks(what)

    def _lockdown_in_the_way(self) -> bool:
        """With lockdown on, disconnecting the VPN blocks everything, so the tunnel could never start."""
        if not self.app.cfg.mullvad_enabled:
            return False
        ok, text = vpn.run([vpn.TOOL, "lockdown-mode", "get"])
        if not ok:
            return self.app.data.get("mullvad") in ("connected", "connecting")
        return text.strip().lower().endswith("on")

    def _with_delays(self, nodes: list) -> list:
        """Delay from this PC under each stop's little line: Hydroxy's core is on this PC (0 ms); the gateway, the
        VPN exit (gateway + its VPN leg) and the internet come from the live chain when it has measured them. The
        internet falls back to the last ping of the route in use. A stop without a measurement says nothing."""
        import dataclasses
        mon = getattr(self.app, "_live_chain_monitor", None)
        hops = getattr(mon, "hops", {}) if mon is not None else {}

        def ms(name):
            hop = hops.get(name)
            return getattr(hop, "latency_ms", None) if hop is not None else None
        gateway, exit_leg, site = ms("pc"), ms("mullvad"), ms("internet")
        live = self.app.live
        if site is None and self.app.core.running and live.chosen:
            last = [v for v in live.delays.get(live.chosen, []) if v]
            site = last[-1] if last else None
        first_hop = next((n.key for n in nodes if n.kind == "hop"), None)
        out = []
        for n in nodes:
            text = ""
            if n.kind == "core" and n.status != "off":
                text = "0 ms"
            elif n.key == first_hop and gateway is not None:
                text = f"{gateway:.0f} ms"
            elif n.kind == "vpn" and gateway is not None and exit_leg is not None:
                text = f"{gateway + exit_leg:.0f} ms"
            elif n.kind == "net" and site is not None:
                text = f"{site:.0f} ms"
            out.append(dataclasses.replace(n, ms=text) if text else n)
        return out

    def _hide_for_nic(self, nic_on: bool) -> None:
        """While NIC is on, the controls that cannot work beside it are hidden; they come back when it is off."""
        if nic_on == self._nic_hidden:
            return
        self._nic_hidden = nic_on
        if nic_on:
            self.proxy_row.pack_forget()
            self.mode_box.pack_forget()
            self.nic_note.pack(anchor="w", pady=(6, 0), before=self._second_row)
            self.adv_grid.pack_forget()
        else:
            self.nic_note.pack_forget()
            self.proxy_row.pack(side="left", padx=(16, 0), after=self.nic_words)
            self.mode_box.pack(side="right", padx=(0, 12), after=self.more_btn)
            self.adv_grid.pack(anchor="w", pady=(8, 0))

    def _nic_takes_the_proxy(self) -> None:
        """While NIC is on, the System proxy would send apps into the proxy core, whose own WireGuard link cannot
        work inside NIC. So NIC turns it off, and puts it back when NIC goes off."""
        on = self.app.pi.state == "on"
        if on and self._proxy_is_ours():
            self.app._proxy_off()
            self._restore_proxy = True
            self.app.footer.configure(text="NIC is on, so the System proxy is off. It comes back when NIC is off.")
        elif not on and self.app.pi.state == "off" and getattr(self, "_restore_proxy", False) \
                and tunservice.read()["state"] in ("off", "not-installed"):
            self._restore_proxy = False
            if self.app.core.running and not self.app.proxy_state[0]:
                actions.run_action("set_system_proxy_clash", "set_system_proxy_clash", self.app.cfg)
                self.app._read_proxy()

    def _route_kinds(self) -> dict:
        """{hop name: protocol} for your own hops, so a route says what it really is."""
        try:
            data = hops.load(hops.path_of(self.app.cfg))
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        return {h["name"]: hops.LABELS.get(h.get("protocol", ""), "") for h in data.get("hops", [])}

    def _forget_key_copies(self, proposal, said: str = "") -> None:
        from . import nic
        left = nic.forget(proposal)
        if left:
            said = (f"Hydroxy could not remove the copies of the WireGuard key in {proposal.parent}. "
                    "Delete that folder yourself.")
        if said:
            self.app.footer.configure(text=said)

    def toggle_nic(self):
        """NIC ON | OFF. With Hydroxy's TUN service: the service's adapter, sending everything through the core's
        WireGuard to the gateway (per-app rules keep working). Without it: the plain WireGuard adapter."""
        from . import nic
        plain_up = self.app.pi.state not in (None, "off") and tunservice.read()["state"] in ("off", "not-installed")
        if not nic.available() or plain_up:
            self.toggle_pi()                  # the plain WireGuard adapter (or it is the one that is up now)
            return
        tun = tunservice.read()
        if tun["state"] not in ("off", "not-installed") or getattr(self.app, "_nic_wait", None):
            self.toggle_tun(via_nic=True)                 # on, starting or a problem: the TUN switch's own handling
            return
        data = hops.load(hops.path_of(self.app.cfg))
        hop = nic.gateway_hop(data, self.app.cfg.gateway_host)
        if hop is None:
            messagebox.showinfo("NIC", "NIC needs your gateway's WireGuard connection. Add it first: Route tab, "
                                       "Import WireGuard file (the file your gateway setup gave you).")
            return
        try:
            blocks = routing.load(routing.setup_path(self.app.cfg)).get("block_rules", [])
        except (OSError, ValueError, KeyError, TypeError):
            blocks = []
        wanted = nic.tun_settings(hop, blocks)
        if nic.in_place(wanted):
            self.toggle_tun(via_nic=True)                 # asks first, then starts; nothing to change in the settings
            return
        if not messagebox.askokcancel("Set up NIC", f"NIC will send every connection on this computer through "
                f"{hop['name']} (WireGuard to your gateway), with no exceptions. The TUN service's settings change "
                "for that.\n\nWindows asks for administrator rights, shows the change and waits for you to type "
                "APPLY. The WireGuard key goes into the service's protected folder; it is never shown.\n\nOnce "
                "it is saved, Hydroxy asks you to turn NIC on."):
            return
        try:
            proposal, keys = nic.write_proposal(hop, Path(self.app.cfg.data_dir) / "nic", block_rules=blocks)
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("NIC", f"Could not prepare the settings: {exc}")
            return
        done, text = tunservice.apply_elevated(proposal, hwnd=self._hwnd(), keys=keys)
        if not done:
            self._forget_key_copies(proposal)
            messagebox.showerror("NIC", text)
            return
        self.app.footer.configure(text=text)
        self.app._nic_wait = (proposal, wanted, time.time())
        self._nic_poll()

    def _nic_poll(self):
        """Wait for the typed confirmation, then remove the key copies and offer to turn NIC on."""
        from . import nic
        waiting = getattr(self.app, "_nic_wait", None)
        if not waiting:
            return
        proposal, wanted, since = waiting
        if nic.in_place(wanted):
            self.app._nic_wait = None
            self._forget_key_copies(proposal)
            self.toggle_tun(via_nic=True)
            return
        if time.time() - since > 300:
            self.app._nic_wait = None
            self._forget_key_copies(proposal, "NIC settings were not saved. Nothing changed.")
            return
        self.app.after(2000, self._nic_poll)

    def toggle_vm(self):
        """VM: KaliVM's own NAT cable, on or off. No elevation, no new adapter - see vm_route.py."""
        from . import vm_route
        current = vm_route.status()
        if current == "unavailable":
            return
        try:
            (vm_route.turn_off if current == "on" else vm_route.turn_on)()
        except vm_route.VmRouteError as exc:
            messagebox.showerror("VM", str(exc))
        self.refresh()

    def toggle_pi(self):
        pi = self.app.pi
        if pi.state is None or pi.want:
            return                     # not read yet, or a change is already on its way
        turning_on = pi.state == "off"
        if turning_on:
            if tunservice.read()["state"] not in ("off", "not-installed"):
                messagebox.showinfo("Everywhere", "Everywhere cannot run beside TUN (proxy route). Turn TUN off first.")
                return
            if self._lockdown_in_the_way():
                messagebox.showinfo("Everywhere", "The VPN app's kill switch (lockdown mode) is on, or could not be "
                        "read. It blocks the WireGuard tunnel. Turn it off on the VPN tab first.")
                return
            if not messagebox.askyesno("Switch to Everywhere?", "Every connection on this computer (every app, DNS "
                    "and IPv6) goes through your WireGuard gateway and the whole route. Once on, if the gateway stops "
                    "answering there is no internet until it is back or you switch this off.\n\n"
                    "While it starts (up to a minute) traffic goes out normally: if the VPN app is connected it is "
                    "disconnected first, so close anything that must not be seen.\n\nThe VPN app and the system "
                    f"proxy stay off meanwhile and come back afterwards. {OS} asks for administrator rights."):
                return
        done, text = wgpc.launch("up" if turning_on else "down", wgpc.script_path(), hwnd=self._hwnd())
        if not done:
            messagebox.showerror("WireGuard tunnel", text)
            return
        pi.ask("on" if turning_on else "off")
        if turning_on and self.app.data.get("mullvad") in ("connected", "connecting"):
            actions.run_action("mullvad_disconnect", "mullvad_disconnect", self.app.cfg)
            pi.took.add("vpn")
            pi.save()
        self.app.footer.configure(text=text)
        self.refresh()

    def _proxy_is_ours(self) -> bool:
        enabled, server = self.app.proxy_state
        return enabled and server == f"127.0.0.1:{self.app.cfg.clash_mixed_port}"

    def _maybe_hand_over(self, tun: dict) -> None:
        """Only these states mean TUN's blocking rules are in place. Before that, switching off the VPN or the proxy
        would let traffic out unprotected (for example when the route is down and TUN never starts)."""
        if tun["state"] not in ("on", "route-down", "core-down"):
            return
        todo, self.app.tun_hand_over = self.app.tun_hand_over, set()
        if "vpn" in todo:
            self.app.do_action("mullvad_disconnect")
            self._restore_vpn = True
        if "proxy" in todo and self._proxy_is_ours():
            self.app._proxy_off()
            self._restore_proxy = True

    def _maybe_restore_proxy(self, tun: dict) -> None:
        """TUN turned the Windows proxy off for the owner: put it back once TUN is really off, if Hydroxy runs."""
        if self._pending.get("tun", ("", 0.0))[0] == "on":
            return                     # TUN is still starting: nothing is handed back yet
        if self._restore_vpn and tun["state"] == "off":
            self._restore_vpn = False
            self.app.do_action("mullvad_connect")
        if not self._restore_proxy or tun["state"] != "off":
            return
        self._restore_proxy = False
        if self.app.core.running and not self.app.proxy_state[0]:
            actions.run_action("set_system_proxy_clash", "set_system_proxy_clash", self.app.cfg)
            self.app._read_proxy()

# ----- drawing -----
    def refresh(self):
        app, live = self.app, self.app.live
        running = app.core.running
        app.update_header()
        self._status_core_refresh()
        tun = self._tun = tunservice.read()
        self._nic_takes_the_proxy()
        self._drive("strict", self.strict_sw, "on" if self._is_strict() else "off")
        if self._strict_test and tun["state"] == "on":       # strict is up: prove it, once
            self._strict_test = False
            self.after(6000, self.test_udp)
        from . import nic
        nic_route = nic.available() and nic.route_is_wireguard()
        tun_shown = "off" if nic_route and tun["state"] not in ("off", "not-installed") else tun["state"]
        self._drive("tun", self.tun_sw, {"on": "on", "off": "off", "not-installed": "off", "starting": "starting",
                                         "stopping": "stopping"}.get(tun_shown, "bad"))
        self._hide_for_nic(self.app.pi.state in ("on", "no-pi", "starting") or self.app.pi.want == "on")
        state, words = self.app.pi.words()[:2]
        # the switch already shows ON / OFF; only say more when there is more to say
        extra = "" if words.strip().upper() in ("ON", "OFF") else words
        self.pi_sw.set(state, extra)
        self.nic_words.configure(text=extra)
        if hasattr(self, "vm_sw"):
            from . import vm_route
            vm_state = vm_route.status()
            if vm_state != "unavailable":
                self.vm_sw.set(vm_state, "")
        for switch in self._auto_btns:
            switch.set("on" if live.auto_ping else "off",
                       f"AUTO PING EVERY {AUTO_PING_S}s" if live.auto_ping else "AUTO PING OFF")
        self._auto_ping()
        self.addr_btn.set("on" if self._addresses_on() else "off",
                          "ADDRESSES SHOWN (60 s)" if self._addresses_on() else "SHOW ADDRESSES")
        self._draw_delays()
        primary = self.primary_mode()
        for key, b in self.primary_btns.items():
            b.configure(bg=ACCENT if key == primary else HOVER)
        self.primary_help.configure(text=modes.NIC_SHORT + ("" if primary else "  " + modes.ADVANCED_ON))
        self.more_btn.configure(text="Advanced modes" if primary else "Advanced modes (one is on)")
        self.more_btn.configure(bg=ACCENT if getattr(app, "show_more_modes", False) else HOVER)
        now = app.connection_mode()
        for key, b in self.connection_btns.items():
            b.configure(bg=ACCENT if key == now and tun["state"] != "on" else HOVER)
        if self.vpn_sw is not None:
            state = app.data.get("mullvad")
            self._place_vpn(tun["state"] != "on")        # hidden while TUN is on
            if state is None:                                 # not read yet: ask now, and say so instead of guessing OFF
                self.vpn_sw.set("starting", "READING VPN...")
                if not self._vpn_asked:
                    self._vpn_asked = True
                    self._read_vpn()
            else:
                self._drive("vpn", self.vpn_sw, {"connected": "on", "connecting": "starting", "disconnecting": "stopping",
                                                 "disconnected": "off", "unknown": "bad"}.get(state, "bad"))
                if state == "unknown" and "vpn" not in self._pending:
                    self.vpn_sw.set("bad", "VPN STATE UNKNOWN")
                self._show_vpn_where(state)
            known = self.app.extra.get("vpn")
            if known is None:
                self.vpn_entry_sw.set("starting", "READING...")
                self.app._load_extra("vpn")
            else:
                self._drive("vpn_entry", self.vpn_entry_sw, "on" if known.get("multihop") == "on" else "off")
        ours = self._proxy_is_ours()
        which, words = self.proxy_words()
        self._drive("proxy", self.proxy_sw, "on" if which == "on" else "off")
        if which == "other" and "proxy" not in self._pending:
            self.proxy_sw.set("off", "OTHER PROXY")
        self.proxy_text.configure(text=words, fg=WARN if which == "other" else MUTED)
        self._proxy_tip.text = words
        self._maybe_hand_over(tun)
        self._maybe_restore_proxy(tun)
        for mode, b in self.mode_btns.items():
            b.configure(text=mode_label(mode, live.route if running else ""),
                        bg=ACCENT if running and live.mode == mode else HOVER)
        does = mode_text(live.mode, live.route) if running else "Hydroxy's core is stopped, so nothing goes through it."
        # second line, always shown: which apps any of this applies to
        covers = (f"Which apps: those that follow the {OS} proxy. Warning: apps that ignore it, like many games, "
                  "are not covered." if ours else
                  f"Which apps: {OS} proxy is not set to Hydroxy, so only apps you set up yourself "
                  f"(127.0.0.1:{app.cfg.clash_mixed_port}) use it.")
        self.mode_help.configure(text="Hover a Mode button for what it does." if running else does)
        self._mode_tip.text = f"{does}\n{covers}"
        meter = live.meter
        fresh = running and live.updated is not None and time.monotonic() - live.updated < 4
        self.pulse.configure(text="● live" if fresh else "waiting for the core", fg=OK if fresh else MUTED)
        values = {"down": f"{api.human_bytes(meter.down)}/s", "up": f"{api.human_bytes(meter.up)}/s",
                  "active": str(meter.active), "total": api.human_bytes(meter.total_down + meter.total_up),
                  "memory": api.human_bytes(meter.memory) if meter.memory else "n/a"}
        for key, widget in self.stats.items():
            widget.configure(text=values[key] if fresh else "-")
        self._draw_graph()
        self.scene.set_traffic(list(meter.history) if fresh else [],
                               (f"↓ {values['down']}   ↑ {values['up']}   {values['active']} connections   "
                                f"{values['total']} used   core {values['memory']}") if fresh else "")
        self._draw_scene()
        self._draw_exposure()
        self._refresh_routes(running)
        for name, widget in self.site_widgets.items():
            result = live.sites.get(name)
            bar = self.site_bars[name]
            bar.delete("all")
            if result and result["ok"]:   # a full width bar means one second or more
                bar.create_rectangle(0, 0, max(3, bar.winfo_width() * min(1.0, result["ms"] / 1000)), 3,
                                     fill=scene.VIOLET, width=0)
            if result:
                text = f"✓ {result['ms']} ms · {result['detail']}" if result["ok"] else f"✕ failed · {result['detail']}"
                widget.configure(text=text, fg=OK if result["ok"] else BAD)
            elif f"site:{name}" not in app.busy:
                widget.configure(text="not tested", fg=MUTED)
        self._refresh_ip()

    def _refresh_ip(self):
        live = self.app.live
        self.reveal_btn.configure(text="Hide" if live.ip_shown else "Reveal")
        hidden = lambda value: value if live.ip_shown else "••••"
        if live.ip is None:
            text, line = "Not checked. Check asks Cloudflare through Hydroxy which address it sees.", "IP not checked"
        elif not live.ip:
            text, line = "The check failed: nothing came back through Hydroxy.", "IP check failed"
        else:
            warp = live.ip.get("warp", "unknown")
            warp = "on" if warp in ("on", "plus") else warp
            ip, loc, colo = (hidden(live.ip.get(k, "unknown")) for k in ("ip", "loc", "colo"))
            text = f"Exit IP   {ip}\nCountry   {loc}\nData centre   {colo}\nWARP   {warp}"
            line = f"IP {ip} · {loc} · {colo} · WARP {warp}"
        self.ip_text.configure(text=text)
        self.ip_line.configure(text=line)
        self.ip_eye.configure(fg=ACCENT if live.ip_shown else FG)

    def _refresh_routes(self, running: bool):
        live = self.app.live
        names = live.options if running else []
        if tuple(names) != tuple(self.route_widgets):
            for child in self.route_rows.winfo_children():
                child.destroy()
            self.route_widgets = {}
            self.route_sparks = {}
            self._auto_btns = [self.auto_btn]
            self._route_rows = {}
            self._routes_shown = None
            self._signature.pop("delays", None)
            for name in names:
                row = tk.Frame(self.route_rows, bg=CARD)
                row.pack(fill="x", pady=2)
                use = button(row, "Use", lambda n=name: self.choose_and_close(n))
                use.configure(width=7, pady=2)
                use.pack(side="left")
                title = label(row, routing.display(name, self._route_kinds()), FG, FONT_ROW)   # its own width: the ping icon follows the name closely
                title.pack(side="left", padx=8)
                title.configure(cursor="hand2")
                title.bind("<Button-1>", lambda _e: self.toggle_routes())
                spark = tk.Canvas(row, width=SPARK_W, height=18, bg=CARD, highlightthickness=0)
                self.route_sparks[name] = spark
                ping = ping_icon(row, lambda n=name: self.ping(n))
                from .app import Tip
                Tip(ping, "Ping this route. " + PING_WORDS)
                # right after the name: AUTO PING (route in use only), the ping icon and the delay blocks;
                # then the bar takes the free space, and the numbers sit at the right end
                ping.pack(side="left", padx=(4, 6))
                spark.pack(side="left", padx=(0, 14))
                value = label(row, "", MUTED, SMALL, width=22)
                value.pack(side="right", padx=(8, 0))
                bar = tk.Canvas(row, height=8, bg=HOVER, highlightthickness=0)
                bar.pack(side="left", fill="x", expand=True)
                auto_box, auto_sw = self._auto_switch(row)
                self._auto_btns.append(auto_sw)
                bar.configure(cursor="hand2")
                for widget in (row, bar, value, spark):
                    widget.bind("<Button-1>", lambda _e: self.toggle_routes())
                self.route_widgets[name] = (use, value, bar)
                self._route_rows[name] = (row, title, routing.display(name, self._route_kinds()), auto_box, ping)
            if not names:
                self.route_widgets = {}
                label(self.route_rows, "Start the core to see and switch proxies.", MUTED, SMALL).pack(anchor="w")
        self._show_route_rows(live.chosen)
        self.auto_note.configure(**auto_words(live) if running else {"text": "", "fg": MUTED})
        slowest = max([ms for ms in live.pings.values() if ms]
                      + [t['first'] for t in live.timings.values()] + [250])
        for name, (use, value, bar) in self.route_widgets.items():
            active = name == live.chosen
            use.configure(text="In use" if active else "Use", bg=ACCENT if active else HOVER)
            bar.delete("all")
            split = live.timings.get(name)
            if split:  # two parts: the connection being opened, then one round trip
                unit = bar.winfo_width() / slowest
                opened = split["setup"] * unit
                bar.create_rectangle(0, 0, opened, 8, fill=SETUP_COLOUR, width=0, tags="setup")
                bar.create_rectangle(opened + 2, 0, opened + 2 + max(3, split["trip"] * unit), 8,
                                     fill=TRIP_COLOUR, width=0, tags="trip")
                value.configure(text=f"open {split['setup']} + trip {split['trip']} ms", fg=FG)
                continue
            if name in live.pings and not live.pings[name] and self._covered_by_nic(name):
                # NIC blocks this PC's home network, and these routes dial the gateway there: not a fault
                value.configure(text="not needed: NIC carries this", fg=MUTED)
                continue
            if name in live.pings:
                ms = live.pings[name]
                text, colour = ms_text(ms, self._blocked_by_tun(name))
                if ms:
                    text = f"full route {text}"
                extra = live.compared.get(name)
                if extra and ms:
                    text += f"  (varied {extra['spread']} ms"
                    text += f", {extra['failed']} failed)" if extra["failed"] else ")"
                trend = rolling(live.delays.get(name, ()))
                if trend and not self._blocked_by_tun(name):
                    middle, lost = trend
                    text = f"full route {middle} ms · {lost}% lost" if ms else f"failed · {lost}% lost"
                    colour = WARN if ms and lost else colour
                value.configure(text=text, fg=colour)
                if ms:  # shorter bar means a quicker reply
                    bar.create_rectangle(0, 0, max(4, bar.winfo_width() * ms / slowest), 8, fill=DOWN_COLOUR, width=0)
                elif row_is_red(ms, self._blocked_by_tun(name)):   # failed or blocked: a full red bar
                    bar.create_rectangle(0, 0, bar.winfo_width(), 8, fill=BAD, width=0)
            else:
                value.configure(text="-", fg=MUTED)

    def _saved_setup(self) -> dict | None:
        """routing.json, read again only when the file changes. Asked for every second."""
        path = routing.setup_path(self.app.cfg)
        try:
            stamp = path.stat().st_mtime_ns
            if getattr(self, "_setup_stamp", None) != stamp:
                self._setup_data, self._setup_stamp = routing.load(path), stamp
            return self._setup_data
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _saved_hops(self) -> dict:
        """profiles.json, read again only when the file changes."""
        path = hops.path_of(self.app.cfg)
        try:
            stamp = path.stat().st_mtime_ns
            if getattr(self, "_hops_stamp", None) != stamp:
                self._hops_data, self._hops_stamp = hops.load(path), stamp
            return self._hops_data
        except (OSError, ValueError, KeyError, TypeError):
            return hops.empty()

    def _hops(self) -> list[str]:
        live = self.app.live
        setup, saved = self._saved_setup(), self._saved_hops()
        route = hops.route_in_use(live.route, saved, setup)
        if live.mode == "direct" or route == "DIRECT":
            return []
        for chain in (setup or {}).get("chains", []):
            if chain["name"] == route:
                return list(chain["hops"])
        if hops.chain_names(saved, route):       # the hop manager's nodes, PC outward (VPN hops are drawn apart)
            return hops.map_names(saved, route)
        return [route] if route else ["proxy"]

    def _show_scene(self, nodes, links):
        """Every layout draws through here: addresses are added only while the toggle is on."""
        if self._addresses_on():
            found = self._address_map()
            found["pi"] = found.pop("hop0", "")
            found["warp"] = "Cloudflare network"
            nodes = addresses.apply(nodes, {k: v for k, v in found.items() if v})
        self.scene.show(nodes, links)

    def _addresses_on(self) -> bool:
        return time.monotonic() < self.app.addr_until

    def _address_map(self) -> dict:
        saved = {s["name"]: s for s in (self._saved_setup() or {}).get("servers", [])}
        hops = []
        for name in self._hops():
            server = saved.get(name)
            if server:
                local = server["server"] == "127.0.0.1" and server["port"] in (self.app.cfg.socks_port, self.app.cfg.warp_forward_port)
                hops.append((server["server"], str(server["port"]), self.app.cfg.gateway_host if local else ""))
            else:
                hops.append(("", ""))
        return addresses.address_map(pc=addresses.local_ip(), core_port=self.app.cfg.clash_mixed_port, hops=hops,
                                     exit_ip=(self.app.live.ip or {}).get("ip", ""))

    def toggle_addresses(self):
        app = self.app
        app.addr_until = 0.0 if self._addresses_on() else time.monotonic() + addresses.SHOW_FOR_S
        self.refresh()

    def _mix(self) -> tuple:
        """Which kinds of traffic are open now, for the shapes of the dots: tcp, udp, dns (port 53)."""
        tun = getattr(self, "_tun", None) or {}
        if tun.get("state") == "on" and "tcp" in tun:
            return tuple(kv for kv in (("tcp", tun["tcp"]), ("udp", tun["udp"])) if kv[1])
        counts: dict = {}
        for item in self.app.live.connections:
            meta = item.get("metadata", {})
            kind = "dns" if str(meta.get("destinationPort", "")) == "53" else str(meta.get("network", "")).lower()
            if kind:
                counts[kind] = counts.get(kind, 0) + 1
        return tuple(sorted(counts.items()))

    def _protocols(self) -> str:
        tcp = udp = 0
        for item in self.app.live.connections:
            kind = str(item.get("metadata", {}).get("network", "")).lower()
            tcp += kind == "tcp"
            udp += kind == "udp"
        tun = getattr(self, "_tun", None) or {}
        if tun.get("state") == "on" and "tcp" in tun:
            tcp, udp = tun["tcp"], tun["udp"]
        return f"Open now: TCP {tcp} · UDP {udp}." + ("" if udp else " No UDP is open (TUN refuses it).")

    def _draw_scene(self):
        running = self.app.core.running
        self.proto_text.configure(text=self._protocols() if running or self._tun.get("state") == "on" else "")
        route_hops = self._hops() if running else ["Proxy"]
        hops_list = route_hops
        live = self.app.live
        if running and live.meter.lanes.get("direct", (0, 0, 0))[2]:
            self._direct_seen = time.monotonic()
        self.scene.on_eye = self._toggle_map_eye
        self.scene.flights = self._flights
        self._draw_activity()
        tun = getattr(self, "_tun", None) or tunservice.read()
        if self.app.pi.state in ("on", "no-pi") and tun.get("state") in ("off", "not-installed"):
            # NIC on the plain WireGuard adapter: every connection goes straight to the gateway, past the core
            gateway = nic_gateway_name(self.app)
            tun = {"state": "on" if self.app.pi.state == "on" else "route-down", "route": gateway}
            route_hops = hops_list = [gateway]
        lane = live.meter.lanes.get("proxy", (0.0, 0.0, 0)) if running else (0.0, 0.0, 0)
        tags = exposure.link_tags(self._facts())
        nodes, links = layouts.unified(
            pi=self.app.cfg.has_gateway,
            running=running, proxy_ours=self._proxy_is_ours(), tun=tun, hops=route_hops if running else [], vpn=self._vpn_shields(), route_vpn=self._route_vpn() if running else None,
            tags=tags, flow=tuple(lane), skipping=exceptions.words(self.app.exceptions),
            wireguard_first=bool(hops_list) and hops.kind_of(self._saved_hops(), hops_list[0]) == "WireGuard",
            programs=self.app.tun_programs, eye="shown" if "map" in self.app.vpn_shown else "hidden",
            show_all=self.editing or self.app.map_grey, mix=self._mix())
        if running:      # a hop the core has tested says so, instead of "not proven"
            import dataclasses
            checked = []
            for n in nodes:
                result = hops.node_check(live.pings.get(n.title)) if n.kind == "hop" and n.title in live.pings else None
                checked.append(dataclasses.replace(n, value=result[0], status=result[1]) if result else n)
            nodes = checked
        nodes = self._with_delays(nodes)
        self.scene.on_node = self.map_click
        self.scene.is_editing = lambda: bool(self.editing)
        stops = "the gateway or Cloudflare WARP to put it on or off your route; click " if self.app.cfg.has_gateway else ""
        self.preview_note.configure(text=f"Click {stops}the VPN to connect or disconnect it." if self.editing else "")
        self._show_scene(nodes, links)
        self.advice_text.configure(text=advice.text(advice.lessons(nodes, links, bool(self._vpn_shields()) or bool(self._route_vpn()))))
        steps = "\n".join(tags[k][0].replace("\n", " - ") for k in ("first", "exit") if k in tags)
        if mapcard.sealed_chain(nodes, links):
            steps = "LOCKED DOWN: every step is encrypted, sealed end to end.\n" + steps
        elif mapcard.leak_nodes(nodes, links):
            steps = "LEAK: the red lightning marks where the tunnel opens. Click it, then its i icon.\n" + steps
        self.chain_steps.configure(text=steps)
        self.lane_text.configure(text=self.scene.summary() if running or tun.get("state") == "on"
                                 else "Start the core to bring the map to life.")

    def _route_vpn(self) -> list:
        """The route's own VPN stops (entry and exit) from the hop list. Locations stay hidden until the eye is clicked."""
        live = self.app.live
        saved = self._saved_hops()
        route = hops.route_in_use(live.route, saved, self._saved_setup())    # the core may not have named it yet
        if live.mode == "direct" or route == "DIRECT" or not route:
            return []
        shown = "map" in self.app.vpn_shown
        return [(title, text if shown else vpnview.HIDDEN)
                for title, text in hops.vpn_stops(saved, route)]

    def _vpn_shields(self):
        """False unless the VPN is connected now; otherwise its servers, entry first.

        Names and addresses stay hidden until the eye on the map is clicked.
        """
        if self.app.data.get("mullvad") != "connected":
            return False
        state = self.app.extra.get("vpn") or {}
        servers = vpn.hops(state) if state.get("status") == "connected" else []
        if not servers:
            return True
        titles = ["VPN entry", "VPN exit"] if len(servers) > 1 else ["VPN"]
        shown = "map" in self.app.vpn_shown
        return [(title, vpnview.HIDDEN if not shown else
                 (f"{name}\n{address or 'address not listed'}" if name else "server not reported"))
                for title, (name, address) in zip(titles, servers)]

    def _place_vpn(self, visible: bool) -> None:
        """The Windows VPN switch is hidden while TUN is on: the VPN cannot share the tunnel (and in the final route
        WireGuard lives on the gateway, not on this PC)."""
        shown = bool(self.vpn_box.winfo_manager())
        if visible == shown:
            return
        if visible:
            self.vpn_box.pack(side="left", padx=(16, 0))
        else:
            self.vpn_box.pack_forget()

    def _show_vpn_where(self, state: str) -> None:
        if state != "connected":
            self.vpn_where.configure(text="")
            return
        info = self.app.extra.get("vpn")
        if info is None:
            self.app._load_extra("vpn")                        # the location is read once, then kept
        where = (info or {}).get("where", "") or "location not reported"
        if "map" in self.app.vpn_shown:
            self.vpn_where.configure(text=("UP @ " if self._vpn_ours else "ALREADY UP @ ") + where)
        else:
            self.vpn_where.configure(text="@ ******* click to reveal")

    def _toggle_map_eye(self):
        self.app.vpn_shown.symmetric_difference_update({"map"})
        self.app.render()

    def _draw_graph(self):
        c, history = self.graph, list(self.app.live.meter.history)
        width, height = max(c.winfo_width(), 300), int(c.cget("height"))
        c.delete("all")
        left, top, bottom = 4, 16, height - 6
        peak = max([max(pair) for pair in history] + [10 * 1024])
        for fraction in (0.0, 0.5, 1.0):
            y = bottom - (bottom - top) * fraction
            c.create_line(left, y, width, y, fill=GRID)
            if fraction:
                c.create_text(width - 4, y - 7, text=f"{api.human_bytes(peak * fraction)}/s", anchor="e", fill=MUTED, font=SMALL)
        if len(history) < 2:
            c.create_text(width / 2, (top + bottom) / 2, text="The graph fills while the core runs.", fill=MUTED, font=SMALL)
            return
        step = (width - left) / (self.app.live.meter.history.maxlen - 1)
        start = width - step * (len(history) - 1)
        for series, colour in ((0, DOWN_COLOUR), (1, UP_COLOUR)):
            points = []
            for i, pair in enumerate(history):
                points += [start + i * step, bottom - (bottom - top) * pair[series] / peak]
            c.create_line(*points, fill=colour, width=2, joinstyle="round", capstyle="round", smooth=True)
        if self.hover_x is not None:
            i = min(len(history) - 1, max(0, round((self.hover_x - start) / step)))
            x = start + i * step
            c.create_line(x, top, x, bottom, fill=MUTED, dash=(2, 2))
            ago = len(history) - 1 - i
            c.create_text(left + 4, 7, anchor="w", fill=FG, font=SMALL,
                          text=f"{ago}s ago   Download {api.human_bytes(history[i][0])}/s   "
                               f"Upload {api.human_bytes(history[i][1])}/s")


FONT_MONO = (mono_family(), 10)
FONT_ROW = ("Segoe UI", 10)

COLUMNS = [("program", "Program", 150), ("host", "Destination", 260), ("path", "Route taken", 170),
           ("rule", "Matched rule", 150), ("down", "Down", 80), ("up", "Up", 80), ("secure", "Encrypted?", 90)]


def connection_row(item: dict) -> tuple:
    meta = item.get("metadata", {})
    process = meta.get("process") or meta.get("processPath", "").rsplit("\\", 1)[-1] or "unknown"
    host = meta.get("host") or meta.get("destinationIP") or "?"
    rule = f"{item.get('rule', '')} {item.get('rulePayload', '')}".strip()
    return (process, f"{host}:{meta.get('destinationPort', '')}", " > ".join(reversed(item.get("chains", []))),
            rule, api.human_bytes(item.get("download", 0)), api.human_bytes(item.get("upload", 0)),
            api.encryption_guess(meta.get("destinationPort", "")))


class ConnectionsView:
    def close_selected(self):
        controller = self.app.core.controller
        chosen = list(self.table.selection())
        if not (controller and self.app.core.running and chosen):
            self.app.footer.configure(text="Select a connection first.")
            return

        def work():
            for key in chosen:
                controller.close_connection(key)
            return len(chosen)

        self.app._run("close", work, lambda n: self.app.footer.configure(
            text=f"Closed {n} connection(s). The program may open a new one."))

    def __init__(self, app):
        self.app = app
        tools = tk.Frame(app.inner, bg=BG)
        tools.pack(fill="x", padx=4, pady=(2, 6))
        button(tools, "Close selected", self.close_selected).pack(side="right")
        self.search = tk.Entry(tools, width=26, bg=HOVER, fg=FG, insertbackground=FG, relief="flat")
        self.search.pack(side="right", padx=10, ipady=4)
        self.search.bind("<KeyRelease>", lambda e: self.refresh())
        label(tools, "Filter", MUTED, SMALL, bg=BG).pack(side="right")
        self.summary = label(tools, "", MUTED, SMALL, bg=BG)
        self.summary.pack(side="left")
        label(app.inner, '"Encrypted?" is a guess from the port number. Hydroxy does not look inside your traffic.',
              MUTED, SMALL, bg=BG).pack(anchor="w", padx=6, pady=(0, 6))
        style = ttk.Style(app)
        style.theme_use("clam")
        style.configure("Hydroxy.Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                        borderwidth=0, rowheight=24, font=SMALL)
        style.configure("Hydroxy.Treeview.Heading", background=HOVER, foreground=MUTED, relief="flat", font=SMALL)
        self.table = ttk.Treeview(app.inner, columns=[c[0] for c in COLUMNS], show="headings",
                                  height=20, style="Hydroxy.Treeview")
        for key, title, width in COLUMNS:
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w", stretch=key in ("host", "path"))
        self.table.tag_configure("plain", foreground=BAD)  # also says "NO (plain)" in words
        self.table.pack(fill="x", padx=2)
        self.refresh()

    def refresh(self):
        live = self.app.live
        items = live.connections if self.app.core.running else []
        rows = {str(item.get("id")): connection_row(item) for item in items}
        plain = sum(1 for values in rows.values() if values[-1].startswith("NO"))
        self.summary.configure(
            text=f"{len(rows)} active, {plain} on a plain (unencrypted) port. Updated every second."
            if self.app.core.running else "Start the core to see connections.",
            fg=WARN if plain else MUTED)
        needle = self.search.get().strip().lower()
        shown = [(k, v) for k, v in rows.items() if not needle or needle in " ".join(v).lower()]
        wanted = dict(shown[:300])
        for row in self.table.get_children():
            if row not in wanted:
                self.table.delete(row)
        for key, values in wanted.items():
            mark = ("plain",) if values[-1].startswith("NO") else ()
            if self.table.exists(key):
                self.table.item(key, values=values, tags=mark)
            else:
                self.table.insert("", "end", iid=key, values=values, tags=mark)
