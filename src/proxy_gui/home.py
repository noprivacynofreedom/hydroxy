"""The Home dashboard and the Connections list.

Both are built once and then updated in place, so buttons never disappear under
the pointer. Live numbers come from Droxy's core once a second. Website, ping and
IP tests run only when you press a button.
"""
from __future__ import annotations

import time
import tkinter as tk
from collections import deque
from tkinter import messagebox, ttk

from . import actions, api, exposure, modes, routing, scene
from .ui import ACCENT, BAD, BG, BOLD, CARD, FG, HOVER, MUTED, OK, SMALL, WAIT, WARN, button, label

DOWN_COLOUR, UP_COLOUR = scene.DOWN_COLOUR, scene.UP_COLOUR
SETUP_COLOUR, TRIP_COLOUR = "#6D28D9", "#F0F0FF"   # opening a connection / one round trip
GRID = "#292929"
BIG = ("Segoe UI Semibold", 17)
HERO = ("Segoe UI Semibold", 14)
SLOW_MS = 800
AUTO_PING_S = 10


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

    def note_delay(self, name: str, ms: int | None) -> None:
        self.delays.setdefault(name, deque(maxlen=60)).append(ms)

    def forget(self) -> None:
        """The core stopped or restarted: old results no longer describe anything."""
        self.__init__()

    @property
    def group(self) -> str:
        if "ROUTE" in self.proxies:
            return "ROUTE"
        return next((n for n, p in self.proxies.items() if p.get("type") == "Selector" and n != "GLOBAL"), "")

    @property
    def route(self) -> str:
        return self.proxies.get(self.group, {}).get("now", "")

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


def ms_text(ms: int | None) -> tuple[str, str]:
    if ms is None:
        return "failed", BAD
    return f"{ms} ms", OK if ms < SLOW_MS else WARN


def verdict(running: bool, live: LiveState) -> tuple[str, str, str]:
    """(headline, detail, colour). Says 'working' only after a real test got through."""
    if not running:
        return "Not connected", "The core is stopped. Press Start core.", WAIT
    if live.updated is None:
        return "Starting", "Waiting for the core to answer.", WARN
    reached = sum(1 for r in live.sites.values() if r["ok"])
    ping = live.pings.get(live.route, "untested")
    if live.sites:
        detail = f"{reached} of {len(live.sites)} websites reached through Droxy. Route: {live.route or 'unknown'}."
        if reached == len(live.sites):
            return "Working end to end", detail, OK
        return ("Partly working", detail, WARN) if reached else ("Not getting through", detail, BAD)
    if ping == "untested":
        return "Core is up, not yet tested", "Press Run full check to prove traffic gets through.", WARN
    if ping is None:
        return "Route ping failed", f"{live.route} did not answer. Check the SSH tunnel.", BAD
    return "Route answers", f"{live.route} replied in {ping} ms. Run full check to test websites.", OK


class HomeView:
    def __init__(self, app):
        self.app = app
        self._signature: dict[str, str] = {}
        self.hover_x: int | None = None
        self._routes(app.inner)           # the proxy in use comes first
        self._path()
        left, right = self._columns()
        self._traffic(left)
        self._delay_card(right)
        self._sites(left)
        self._ip(right)
        self._exposure()
        self.refresh()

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
        card = self.app._card(parent)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(head, "Delay over time", FG, BOLD).pack(side="left")
        self.auto_btn = button(head, "", self.toggle_auto_ping)
        self.auto_btn.configure(pady=2)
        self.auto_btn.pack(side="right")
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
            self.ping(live.route)

    def _draw_delays(self, force: bool = False):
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
                          text="failed" if last is None else f"{last} ms", fill=BAD if last is None else FG)

    def _path(self):
        card = self.app._card()
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(head, "Live map", FG, BOLD).pack(side="left")
        self.motion_btn = button(head, "", self.toggle_motion)
        self.motion_btn.configure(pady=2)
        self.motion_btn.pack(side="right")
        self.move_btn = button(head, "", self.toggle_move)
        self.move_btn.configure(pady=2)
        self.move_btn.pack(side="right", padx=(0, 8))
        small = {"font": SMALL, "relief": "flat", "bd": 0, "cursor": "hand2", "bg": CARD, "fg": MUTED,
                 "activebackground": CARD, "activeforeground": FG}
        self.reset_btn = tk.Button(head, text="Reset view", command=lambda: self.scene.reset_view(), **small)
        self.move_help = label(head, "", MUTED, SMALL)
        self.move_help.pack(side="right", padx=10)
        self._controls(card)
        self.scene = scene.SceneView(card)
        self.scene.pack(fill="x", pady=(8, 4))
        self.scene.on_view_change = self._show_move_state
        self.scene.set_move_enabled(self.app.map_move)
        self.scene.set_animated(self.app.map_animate)
        self._show_motion_state()
        foot = tk.Frame(card, bg=CARD)
        foot.pack(fill="x")
        self.lane_text = label(foot, "", MUTED, SMALL)
        self.lane_text.pack(side="left")
        key = tk.Canvas(foot, height=18, bg=CARD, highlightthickness=0)
        key.pack(side="right")
        self._draw_key(key)

    def _draw_key(self, c):
        """The legend is drawn with the same marks the map uses."""
        x = 2
        for text, colour, dash in (("works", scene.MAP_OK, ()), ("untested", scene.MAP_WAIT, (2, 4)),
                                   ("failed", scene.MAP_BAD, (8, 4)), ("download", DOWN_COLOUR, ()),
                                   ("upload", UP_COLOUR, ())):
            if text.endswith("load"):
                c.create_polygon(x + 4, 9, x + 8, 5, x + 12, 9, x + 8, 13, fill=colour, outline="")
            else:
                c.create_line(x, 9, x + 18, 9, fill=colour, width=2, dash=dash)
            item = c.create_text(x + 21, 9, text=text, anchor="w", fill=MUTED, font=SMALL)
            x = c.bbox(item)[2] + 14
        c.configure(width=x)

    def toggle_move(self):
        self.app.set_map_option("move", not self.app.map_move)
        self.scene.set_move_enabled(self.app.map_move)

    def _show_move_state(self):
        on = self.scene.move_enabled
        self.move_btn.configure(text=f"Move map: {'On' if on else 'Off'}", bg=ACCENT if on else HOVER)
        self.move_help.configure(text="Drag to turn. After dragging, the wheel zooms." if on else "")
        if on and (self.scene.moved or self.scene.engaged):
            self.reset_btn.pack(side="right", padx=(0, 14), after=self.move_btn)
        else:
            self.reset_btn.pack_forget()

    def toggle_motion(self):
        self.app.set_map_option("animate", not self.app.map_animate)
        self.scene.set_animated(self.app.map_animate)
        self._show_motion_state()

    def _show_motion_state(self):
        on = self.app.map_animate
        self.motion_btn.configure(text=f"Animations: {'On' if on else 'Off'}", bg=ACCENT if on else HOVER)

    def _exposure(self):
        card = self.app._card()
        label(card, "Who can see what", FG, BOLD).pack(anchor="w")
        label(card, "For traffic going through Droxy on this route. ✓ hidden   ▲ can see   ✕ can read   ? not proven",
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
        leaks = tuple((t["title"], t["status"], t["reason"]) for t in (app.net or {}).get("leaks", []))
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
        if self.app.cfg.mullvad_enabled:
            top = tk.Frame(card, bg=CARD)
            top.pack(fill="x", pady=(8, 0))
            label(top, "Connect with", FG, BOLD).pack(side="left", padx=(0, 10))
            for key, title in modes.MODES.items():
                b = button(top, title, lambda k=key: self.app.set_connection_mode(k))
                b.pack(side="left", padx=1)
                self.connection_btns[key] = b
            self.connection_help = label(top, "", MUTED, SMALL, wraplength=620)
            self.connection_help.pack(side="left", padx=12)
        row = tk.Frame(card, bg=CARD)
        row.pack(fill="x", pady=(8, 0))
        label(row, "System proxy", FG, BOLD).pack(side="left")
        self.proxy_btn = button(row, "Off", self.toggle_system_proxy)
        self.proxy_btn.pack(side="left", padx=(8, 22))
        label(row, "Mode", FG, BOLD).pack(side="left", padx=(0, 8))
        self.mode_btns = {}
        for mode in api.MODES:
            b = button(row, mode.capitalize(), lambda m=mode: self.set_mode(m))
            b.pack(side="left", padx=1)
            self.mode_btns[mode] = b
        label(row, "TUN", FG, BOLD).pack(side="left", padx=(22, 8))
        button(row, "Not set up", self.explain_tun).pack(side="left")
        self.vpn_btn = None
        if self.app.cfg.mullvad_enabled:
            self.vpn_btn = button(row, "Connect", self.toggle_mullvad)
            self.vpn_btn.pack(side="right")
            self.vpn_text = label(row, "", MUTED, SMALL)
            self.vpn_text.pack(side="right", padx=8)
            label(row, "VPN", FG, BOLD).pack(side="right")
        self.mode_help = label(card, "", MUTED, SMALL)
        self.mode_help.pack(anchor="w", pady=(4, 0))

    def toggle_mullvad(self):
        connected = self.app.data.get("mullvad") in ("connected", "connecting")
        self.app.do_action("mullvad_disconnect" if connected else "mullvad_connect")

    def _traffic(self, parent):
        card = self.app._card(parent)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(head, "Live traffic", FG, BOLD).pack(side="left")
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
        label(head, "Current proxy", FG, BOLD).pack(side="left")
        button(head, "Ping all", self.ping_all).pack(side="right")
        button(head, "Compare (5 pings each)", self.compare_all).pack(side="right", padx=(8, 0))
        button(head, "Measure delay", self.measure_delay, primary=True).pack(side="right", padx=(8, 0))
        key = tk.Frame(card, bg=CARD)
        key.pack(fill="x", pady=(8, 0))
        for colour, text in ((SETUP_COLOUR, "opening a new connection (paid once per connection)"),
                             (TRIP_COLOUR, "one round trip after it is open")):
            tk.Frame(key, bg=colour, width=14, height=10).pack(side="left", padx=(0, 6))
            label(key, text, MUTED, SMALL).pack(side="left", padx=(0, 18))
        label(card, "Ping is both together. Measure delay splits it for the route in use, "
                    "through Droxy, using a Cloudflare page.", MUTED, SMALL).pack(anchor="w", pady=(4, 0))
        button(head, "Daisy chains and servers", lambda: self.app.show_tab("setup")).pack(side="right", padx=8)
        self.route_rows = tk.Frame(card, bg=CARD)
        self.route_rows.pack(fill="x", pady=(4, 0))
        self.route_widgets: dict[str, tuple] = {}

    def _sites(self, parent):
        card = self.app._card(parent)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(head, "Website tests (through Droxy's port)", FG, BOLD).pack(side="left")
        button(head, "Test all", self.test_sites).pack(side="right")
        grid = tk.Frame(card, bg=CARD)
        grid.pack(fill="x", pady=(6, 0))
        self.site_widgets = {}
        self.site_bars = {}
        for index, (name, url) in enumerate(api.SITES):
            grid.columnconfigure(index % 4, weight=1, uniform="site")
            tile = tk.Frame(grid, bg=HOVER, padx=10, pady=7, cursor="hand2")
            tile.grid(row=index // 4, column=index % 4, sticky="nsew", padx=3, pady=3)
            title = label(tile, name, FG, BOLD, bg=HOVER)
            title.pack(anchor="w")
            result = label(tile, "not tested", MUTED, SMALL, bg=HOVER)
            result.pack(anchor="w")
            speed = tk.Canvas(tile, height=3, width=10, bg=HOVER, highlightthickness=0)
            speed.pack(fill="x", pady=(4, 0))
            self.site_bars[name] = speed
            for widget in (tile, title, result):
                widget.bind("<Button-1>", lambda e, n=name, u=url: self.test_site(n, u))
            self.site_widgets[name] = result

    def _ip(self, parent):
        card = self.app._card(parent)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x")
        label(head, "IP information", FG, BOLD).pack(side="left")
        button(head, "Check", self.check_ip).pack(side="right")
        self.reveal_btn = button(head, "Reveal", self.toggle_ip)
        self.reveal_btn.pack(side="right", padx=8)
        self.ip_text = label(card, "", MUTED, FONT_MONO)
        self.ip_text.pack(anchor="w", pady=(6, 0))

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
        port = self.app.cfg.clash_mixed_port
        self.site_widgets[name].configure(text="testing...", fg=MUTED)

        def done(result):
            self.app.live.sites[name] = result
            self.app.render()

        self.app._run(f"site:{name}", lambda: api.site_test(url, port), done)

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

        self.app._run(f"ping:{name}", lambda: controller.delay(name), done)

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

        self.app._run("timing", lambda: api.timing(port), done)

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

            self.app._run(f"compare:{name}", lambda n=name: controller.compare(n), done)

    def check_ip(self):
        if not self._controller():
            return
        port = self.app.cfg.clash_mixed_port

        def done(info):
            self.app.live.ip = info
            self.app.render()

        self.app._run("ip", lambda: api.ip_info(port), done)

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
            routing.save(path, {**routing.load(path), "active": name})
            self.app.footer.configure(text=f"Now using {name}.")
        except (OSError, ValueError, KeyError, TypeError):
            self.app.footer.configure(text=f"Now using {name}, but it could not be saved.")

    def set_mode(self, mode: str):
        controller = self._controller()
        if not controller:
            return
        route = self.app.live.route

        def work():
            controller.set_mode(mode, route)
            return mode

        def done(new_mode):
            self.app.live.mode = new_mode
            self.app.live.sites.clear()
            self.app.live.ip = None
            self.app.render()

        self.app._run("mode", work, done)

    def toggle_system_proxy(self):
        self.app.do_action("clear_system_proxy" if self._proxy_is_ours() else "set_system_proxy_clash")

    def explain_tun(self):
        messagebox.showinfo("TUN mode", "TUN is not built into Droxy yet.\n\n"
                            "It captures every program's traffic through a virtual network adapter, which Windows "
                            "only allows with administrator rights. Running the core as administrator needs extra "
                            "protection, so that other programs cannot use it to gain those rights. No design "
                            "can honestly be promised as 100% secure.\n\nUntil then, use System proxy or the VPN.")

    def _proxy_is_ours(self) -> bool:
        enabled, server = self.app.proxy_state
        return enabled and server == f"127.0.0.1:{self.app.cfg.clash_mixed_port}"

    # ----- drawing -----
    def refresh(self):
        app, live = self.app, self.app.live
        running = app.core.running
        app.update_header()
        self.auto_btn.configure(text=f"Auto ping every {AUTO_PING_S}s: {'On' if live.auto_ping else 'Off'}",
                                bg=ACCENT if live.auto_ping else HOVER)
        self._auto_ping()
        self._draw_delays()
        if self.connection_btns:
            now = app.connection_mode()
            for key, b in self.connection_btns.items():
                b.configure(bg=ACCENT if key == now else HOVER)
            self.connection_help.configure(text=modes.ABOUT.get(now, "Reading the VPN state..."))
        if self.vpn_btn is not None:
            state = app.data.get("mullvad") or "unknown"
            self.vpn_text.configure(text=state, fg=OK if state == "connected" else MUTED)
            self.vpn_btn.configure(text="Disconnect" if state in ("connected", "connecting") else "Connect")
        ours = self._proxy_is_ours()
        self.proxy_btn.configure(text="On" if ours else "Off", bg=ACCENT if ours else HOVER)
        for mode, b in self.mode_btns.items():
            b.configure(bg=ACCENT if running and live.mode == mode else HOVER)
        self.mode_help.configure(text={
            "rule": "Rule: your direct rules skip the proxy, everything else uses the current proxy.",
            "global": "Global: everything sent to Droxy uses the current proxy. Direct rules are ignored.",
            "direct": "Direct: nothing uses a proxy.",
        }.get(live.mode if running else "", "") + ("" if ours else "  System proxy is off, so only programs set to use "
                                                    f"127.0.0.1:{app.cfg.clash_mixed_port} go through Droxy."))
        meter = live.meter
        fresh = running and live.updated is not None and time.monotonic() - live.updated < 4
        self.pulse.configure(text="● live" if fresh else "waiting for the core", fg=OK if fresh else MUTED)
        values = {"down": f"{api.human_bytes(meter.down)}/s", "up": f"{api.human_bytes(meter.up)}/s",
                  "active": str(meter.active), "total": api.human_bytes(meter.total_down + meter.total_up),
                  "memory": api.human_bytes(meter.memory) if meter.memory else "n/a"}
        for key, widget in self.stats.items():
            widget.configure(text=values[key] if fresh else "-")
        self._draw_graph()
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
        if live.ip is None:
            text = "Not checked. Check asks Cloudflare through Droxy which address it sees."
        elif not live.ip:
            text = "The check failed: nothing came back through Droxy."
        else:
            hidden = lambda value: value if live.ip_shown else "••••••••"
            warp = live.ip.get("warp", "unknown")
            text = (f"Exit IP   {hidden(live.ip.get('ip', 'unknown'))}\n"
                    f"Country   {hidden(live.ip.get('loc', 'unknown'))}\n"
                    f"Data centre   {hidden(live.ip.get('colo', 'unknown'))}\n"
                    f"WARP   {'on' if warp in ('on', 'plus') else warp}")
        self.ip_text.configure(text=text)

    def _refresh_routes(self, running: bool):
        live = self.app.live
        names = live.options if running else []
        if tuple(names) != tuple(self.route_widgets):
            for child in self.route_rows.winfo_children():
                child.destroy()
            self.route_widgets = {}
            for name in names:
                row = tk.Frame(self.route_rows, bg=CARD)
                row.pack(fill="x", pady=2)
                use = button(row, "Use", lambda n=name: self.choose(n))
                use.configure(width=7, pady=2)
                use.pack(side="left")
                label(row, name, FG, FONT_ROW, width=18).pack(side="left", padx=8)
                ping = button(row, "Ping", lambda n=name: self.ping(n))
                ping.configure(pady=2)
                ping.pack(side="right")
                value = label(row, "", MUTED, SMALL, width=22)
                value.pack(side="right", padx=8)
                bar = tk.Canvas(row, height=8, bg=HOVER, highlightthickness=0)
                bar.pack(side="left", fill="x", expand=True)
                self.route_widgets[name] = (use, value, bar)
            if not names:
                self.route_widgets = {}
                label(self.route_rows, "Start the core to see and switch proxies.", MUTED, SMALL).pack(anchor="w")
        slowest = max([ms for ms in live.pings.values() if ms]
                      + [t['first'] for t in live.timings.values()] + [250])
        for name, (use, value, bar) in self.route_widgets.items():
            active = name == live.route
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
            if name in live.pings:
                ms = live.pings[name]
                text, colour = ms_text(ms)
                if ms:
                    text = f"ping {text}"
                extra = live.compared.get(name)
                if extra and ms:
                    text += f"  (varied {extra['spread']} ms"
                    text += f", {extra['failed']} failed)" if extra["failed"] else ")"
                value.configure(text=text, fg=colour)
                if ms:  # shorter bar means a quicker reply
                    bar.create_rectangle(0, 0, max(4, bar.winfo_width() * ms / slowest), 8, fill=DOWN_COLOUR, width=0)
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

    def _hops(self) -> list[str]:
        live = self.app.live
        if live.mode == "direct" or live.route == "DIRECT":
            return []
        for chain in (self._saved_setup() or {}).get("chains", []):
            if chain["name"] == live.route:
                return list(chain["hops"])
        return [live.route] if live.route else ["proxy"]

    def _draw_scene(self):
        running = self.app.core.running
        hops = self._hops() if running else ["Proxy"]
        self.scene.show(*scene.build_state(running, self.app.live, hops, exposure.link_tags(self._facts())))
        self.lane_text.configure(text=self.scene.summary() if running else "Start the core to bring the map to life.")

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
            c.create_line(*points, fill=colour, width=2, joinstyle="round", capstyle="round")
        if self.hover_x is not None:
            i = min(len(history) - 1, max(0, round((self.hover_x - start) / step)))
            x = start + i * step
            c.create_line(x, top, x, bottom, fill=MUTED, dash=(2, 2))
            ago = len(history) - 1 - i
            c.create_text(left + 4, 7, anchor="w", fill=FG, font=SMALL,
                          text=f"{ago}s ago   Download {api.human_bytes(history[i][0])}/s   "
                               f"Upload {api.human_bytes(history[i][1])}/s")


FONT_MONO = ("Consolas", 10)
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
        label(app.inner, '"Encrypted?" is a guess from the port number. Droxy does not look inside your traffic.',
              MUTED, SMALL, bg=BG).pack(anchor="w", padx=6, pady=(0, 6))
        style = ttk.Style(app)
        style.theme_use("clam")
        style.configure("Droxy.Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                        borderwidth=0, rowheight=24, font=SMALL)
        style.configure("Droxy.Treeview.Heading", background=HOVER, foreground=MUTED, relief="flat", font=SMALL)
        self.table = ttk.Treeview(app.inner, columns=[c[0] for c in COLUMNS], show="headings",
                                  height=20, style="Droxy.Treeview")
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
