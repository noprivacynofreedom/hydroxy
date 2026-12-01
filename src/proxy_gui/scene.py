"""A live 3D wireframe map of where traffic goes. Standard library only.

Drawn in the style of the Nyx visualizers: dark stage, glowing purple wireframes, floor grid,
cube packets and monospace labels.

What the picture means (nothing here is decoration pretending to be data):
- Shape: monitor = this PC, icosahedron = Droxy, octahedron = proxy hop, globe = internet.
- Purple shapes are live. Red means a test through them failed. Grey means stopped or untested.
- Link: solid green = a real test got through, dotted = not tested, red with a cross = failed.
- Cube packets move only on a lane that moved bytes in the last second. White packets travel
  towards this PC (download), violet away from it (upload). More bytes means more packets.
- The upper lane goes through the proxy. The lower lane goes straight out (direct rules).
- A test covers the whole proxy path, so all its links share one result.
"""
from __future__ import annotations

import math
import time
import tkinter as tk
from dataclasses import dataclass, replace

from . import pacing
from .api import human_bytes
from .ui import MUTED, STAGE

PURPLE, VIOLET = "#A855F7", "#C084FC"
DOWN_COLOUR, UP_COLOUR = "#F0F0FF", VIOLET   # told apart by brightness, not only by hue
IDLE = "#46464E"
GRID_COLOUR, GRID_STRENGTH = PURPLE, 0.17
MAP_OK, MAP_WARN, MAP_BAD, MAP_WAIT = "#6FD1A6", "#E0A552", "#EF4444", "#6A6A78"
STATUS_COLOUR = {"ok": MAP_OK, "warn": MAP_WARN, "bad": MAP_BAD, "unknown": MAP_WAIT, "off": IDLE}
TAG_COLOUR = {"hidden": MAP_OK, "seen": MAP_WARN, "readable": MAP_BAD, "unknown": "#9A9AA8"}
LABEL = ("Consolas", 10, "bold")
VALUE = ("Consolas", 9)
REST_MS = 250          # nothing to animate: just look again now and then
PITCH = math.radians(24)
CAMERA = 17.0
HEIGHT = 290
PACKETS = 48


# ---------- what to draw (pure, tested) ----------
@dataclass(frozen=True)
class Node:
    key: str
    kind: str      # pc, core, hop, net
    title: str
    value: str     # one short live number, or ""
    status: str


@dataclass(frozen=True)
class Link:
    a: str
    b: str
    lane: str      # proxy or direct
    status: str
    down: float = 0.0   # bytes per second
    up: float = 0.0
    count: int = 0      # open connections
    tag: str = ""       # who can see this leg, in a few words
    tag_state: str = ""


def path_status(running: bool, live) -> str:
    """Result of real tests for the proxy path. 'ok' is never assumed."""
    if not running:
        return "off"
    reached = [r["ok"] for r in live.sites.values()]
    if reached:
        if all(reached):
            return "ok"
        return "warn" if any(reached) else "bad"
    ping = live.pings.get(live.route, "untested")
    if ping == "untested":
        return "unknown"
    return "bad" if ping is None else "ok"


def build_state(running: bool, live, hops: list[str], tags: dict | None = None) -> tuple[list[Node], list[Link]]:
    status = path_status(running, live)
    meter = live.meter
    lanes = meter.lanes if running else {}
    proxy = lanes.get("proxy", (0.0, 0.0, 0))
    direct = lanes.get("direct", (0.0, 0.0, 0))
    ping = live.pings.get(live.route)
    split = live.timings.get(live.route)
    sites = live.sites
    delay = f"{split['trip']} ms trip · {split['first']} new" if split else (f"ping {ping} ms" if ping else "")
    nodes = [Node("pc", "pc", "This PC", "", "ok" if running else "off"),
             Node("core", "core", "Droxy", f"{meter.active} open" if running else "stopped",
                  "ok" if running else "off")]
    for index, name in enumerate(hops):
        last = index == len(hops) - 1
        nodes.append(Node(f"hop{index}", "hop", name, delay if running and last else "", status))
    reached = sum(1 for r in sites.values() if r["ok"])
    nodes.append(Node("net", "net", "Internet",
                      f"{reached}/{len(sites)} sites" if running and sites else "", status))
    keys = [n.key for n in nodes]
    links = [Link("pc", "core", "proxy", "ok" if running else "off",
                  proxy[0] + direct[0], proxy[1] + direct[1], proxy[2] + direct[2])]
    if hops:
        links += [Link(a, b, "proxy", status, *proxy) for a, b in zip(keys[1:-1], keys[2:])]
    # The straight-out lane: used by direct rules, or by everything in Direct mode.
    # No test covers this lane. It counts as working only while data is really coming back on it.
    direct_status = "off" if not running else ("ok" if direct[0] > 0 else "unknown")
    links.append(Link("core", "net", "direct", direct_status, *direct))
    tags = tags or {}
    marked = []
    for index, link in enumerate(links):
        which = "direct" if link.lane == "direct" else \
            ("first" if index == 1 else ("exit" if index == len(links) - 2 and index > 1 else ""))
        if which in tags:
            link = replace(link, tag=tags[which][0], tag_state=tags[which][1])
        marked.append(link)
    return nodes, marked


def dots_for(rate: float) -> int:
    """No bytes, no dots. Then one dot, growing slowly with the rate."""
    if rate < 200:
        return 0
    return min(4, 1 + int(math.log10(rate / 200)))


# ---------- shapes and projection (pure) ----------
def project(point, yaw: float, width: float, height: float, scale: float) -> tuple[float, float, float]:
    x, y, z = point
    x, z = x * math.cos(yaw) - z * math.sin(yaw), x * math.sin(yaw) + z * math.cos(yaw)
    # the camera looks down: things farther back sit higher on screen
    y, z = y * math.cos(PITCH) + z * math.sin(PITCH), z * math.cos(PITCH) - y * math.sin(PITCH)
    k = CAMERA / (CAMERA + z)  # farther things are smaller
    return width / 2 + x * scale * k, height * 0.43 - y * scale * k, z


def _box(w, h, d, dy=0.0):
    points = [(sx * w, sy * h + dy, sz * d) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    edges = [(a, b) for a in range(8) for b in range(a + 1, 8)
             if sum(points[a][i] != points[b][i] for i in range(3)) == 1]
    return points, edges


def shape(kind: str) -> tuple[list, list]:
    """Corner points and the pairs of points joined by a line."""
    if kind == "hop":
        return shape("relay")
    if kind == "pc":
        screen, edges = _box(0.75, 0.48, 0.08, 0.18)
        base = [(-0.35, -0.62, 0.25), (0.35, -0.62, 0.25), (0.35, -0.62, -0.25), (-0.35, -0.62, -0.25),
                (0.0, -0.30, 0.0), (0.0, -0.62, 0.0)]
        return screen + base, edges + [(8, 9), (9, 10), (10, 11), (11, 8), (12, 13)]
    if kind == "core":  # icosahedron, as at the centre of the Nyx connection scene
        phi = (1 + math.sqrt(5)) / 2
        raw = []
        for a in (-1.0, 1.0):
            for b in (-phi, phi):
                raw += [(0.0, a, b), (a, b, 0.0), (b, 0.0, a)]
        scale = 0.78 / math.sqrt(1 + phi * phi)
        edges = [(i, j) for i in range(12) for j in range(i + 1, 12)
                 if abs(sum((raw[i][k] - raw[j][k]) ** 2 for k in range(3)) - 4) < 1e-6]
        return [tuple(v * scale for v in p) for p in raw], edges
    if kind == "relay":
        points = [(0.62, 0, 0), (-0.62, 0, 0), (0, 0.72, 0), (0, -0.72, 0), (0, 0, 0.62), (0, 0, -0.62)]
        return points, [(a, b) for a in range(6) for b in range(a + 1, 6) if a // 2 != b // 2]
    points, edges, steps, radius = [], [], 20, 0.74
    for latitude in (-45, 0, 45):            # rings round the globe
        start = len(points)
        lat = math.radians(latitude)
        for i in range(steps):
            lon = 2 * math.pi * i / steps
            points.append((radius * math.cos(lat) * math.cos(lon), radius * math.sin(lat),
                           radius * math.cos(lat) * math.sin(lon)))
        edges += [(start + i, start + (i + 1) % steps) for i in range(steps)]
    for meridian in range(3):                # rings through the poles
        start = len(points)
        lon = math.pi * meridian / 3
        for i in range(steps):
            a = 2 * math.pi * i / steps
            points.append((radius * math.cos(a) * math.cos(lon), radius * math.sin(a),
                           radius * math.cos(a) * math.sin(lon)))
        edges += [(start + i, start + (i + 1) % steps) for i in range(steps)]
    return points, edges


def fit(width: float, height: float) -> tuple[float, float]:
    """(size of the shapes, how far to spread them). A wider window adds space, not bigger shapes."""
    across, down = width / 14.2, height / 4.1
    scale = min(across, down)
    return scale, across / scale


def positions(nodes: list[Node], stretch: float = 1.0) -> dict[str, tuple[float, float, float]]:
    span = 11.0 * stretch
    step = span / (len(nodes) - 1)
    return {n.key: (-span / 2 + i * step, 0.0, 0.0) for i, n in enumerate(nodes)}


def lane_path(link: Link, where: dict, samples: int = 24) -> list[tuple[float, float, float]]:
    ax, ay, az = where[link.a]
    bx, by, bz = where[link.b]
    if link.lane == "proxy":
        gap = 0.95 / max(0.001, abs(bx - ax))  # stop short of the shapes
        return [(ax + (bx - ax) * t, ay, az) for t in
                (gap + (1 - 2 * gap) * i / samples for i in range(samples + 1))]
    # direct lane: swings toward the viewer, so it reads as a separate road underneath
    out = []
    for i in range(samples + 1):
        t = i / samples
        bend = math.sin(math.pi * t)
        out.append((ax + (bx - ax) * t, -0.85 - 0.3 * bend, -1.9 * bend))
    return out


def _shade(colour: str, amount: float) -> str:
    """Blend toward the stage colour: far edges are dimmer, which gives depth. Also fakes glow."""
    a, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5)), (int(STAGE[i:i + 2], 16) for i in (1, 3, 5))
    return "#" + "".join(f"{int(x * amount + y * (1 - amount)):02x}" for x, y in zip(a, b))


class SceneView(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, height=HEIGHT, bg=STAGE, highlightthickness=0)
        self.nodes: list[Node] = []
        self.links: list[Link] = []
        self.clock = 0.0
        self.moving = True
        # Moving around is switched on by default but sleeps until you click and drag the map.
        self.move_enabled = True
        self.engaged = False           # True after a drag: only then does the wheel zoom
        self.dragging = False
        self.yaw, self.zoom, self.pan = 0.0, 1.0, (0.0, 0.0)
        self._redraw_due = False
        self.on_view_change = lambda: None
        self._drag = None
        self._signature = ""
        self._structure = None
        self._queue: list[str] = []    # drawing commands, sent to Tk in one go per frame
        self._shown_dots: dict[int, tuple] = {}
        self._last_frame: float | None = None
        self._cost = 0.0
        self._tick_even = False
        self._timer = pacing.FineTimer()
        self.bind("<Destroy>", lambda e: self._timer.set(False))
        self._edges: dict[str, list] = {}
        self._dots: list[int] = []
        self.bind("<ButtonPress-1>", lambda e: setattr(self, "_drag", (e.x, e.y)))
        self.bind("<B1-Motion>", self._drag_view)
        self.bind("<ButtonRelease-1>", self._release_view)
        self.bind("<MouseWheel>", self._zoom_view)
        self.bind("<Configure>", lambda e: self._rebuild())
        self.after(REST_MS, self._frame)

    def show(self, nodes: list[Node], links: list[Link]) -> None:
        structure = (tuple((n.key, n.kind) for n in nodes), tuple((k.a, k.b, k.lane) for k in links))
        looks = repr((nodes, [(k.status, bool(k.count), k.tag, k.tag_state) for k in links]))
        self.nodes, self.links = nodes, links
        if structure != self._structure:
            self._structure, self._signature = structure, looks
            self._rebuild()
        elif looks != self._signature:
            self._signature = looks
            self._restyle()

    @staticmethod
    def _link_look(link: Link) -> tuple[str, tuple]:
        colour = STATUS_COLOUR[link.status]
        dash = {"unknown": (2, 4), "off": (2, 6), "bad": (8, 4)}.get(link.status, ())
        if link.lane == "direct" and not link.count:
            colour, dash = IDLE, (2, 6)
        return colour, dash

    def _restyle(self) -> None:
        """New colours and words on the items that are already there."""
        if not self._edges:
            return
        for index, (_, strands, cross, tag) in enumerate(self._link_items):
            link = self.links[index]
            self._link_items[index] = (link, strands, cross, tag)
            colour, dash = self._link_look(link)
            glow, line = strands
            self.itemconfigure(glow, fill=_shade(colour, 0.22),
                               state="normal" if link.status in ("ok", "warn", "bad") else "hidden")
            self.itemconfigure(line, fill=colour, dash=dash)
            for item in cross:
                self.itemconfigure(item, state="normal" if link.status == "bad" else "hidden")
            self.itemconfigure(tag, text=("DIRECT  " if link.lane == "direct" else "") + link.tag,
                               fill=TAG_COLOUR.get(link.tag_state, MUTED))
        for node in self.nodes:
            entry = self._edges[node.key]
            entry[5] = node
            title, (mark, value) = entry[3], entry[4]
            self.itemconfigure(title, text=node.title.upper(), fill="#F0F0FF" if node.status != "off" else MUTED)
            self.itemconfigure(mark, fill=STATUS_COLOUR[node.status])
            self.itemconfigure(value, text=node.value)
        self._move()

    # ----- moving around: drag turns the scene in 3D -----
    def set_move_enabled(self, on: bool) -> None:
        self.move_enabled = on
        if not on:
            self.reset_view()
        self.on_view_change()          # both ways, so the button never shows a stale state

    def set_animated(self, on: bool) -> None:
        """Off holds the picture still and removes the moving packets. Colours stay live."""
        self.moving = on
        self._last_frame = None
        self._move()

    def reset_view(self) -> None:
        moved = self.moved
        self.engaged = self.dragging = False
        self.yaw, self.zoom, self.pan = 0.0, 1.0, (0.0, 0.0)
        self.configure(cursor="")
        if moved:
            self._view_key = None
            self._move()
        self.on_view_change()

    @property
    def moved(self) -> bool:
        return self.yaw != 0.0 or self.zoom != 1.0 or self.pan != (0.0, 0.0)

    def _drag_view(self, event):
        if not self.move_enabled or self._drag is None:
            return
        dx, dy = event.x - self._drag[0], event.y - self._drag[1]
        if not self.dragging:
            if abs(dx) + abs(dy) < 4:
                return                 # a plain click or a shaky hand does not wake it
            self.dragging = self.engaged = True
            self.itemconfigure("halo", state="hidden")   # the wide glow lines are the costly part to paint
            self.configure(cursor="fleur")
        self._drag = (event.x, event.y)
        self.yaw = max(-0.7, min(0.7, self.yaw + dx / 300))
        self._request_redraw()

    def _request_redraw(self) -> None:
        """The mouse reports far faster than the screen needs. Draw at most once per frame."""
        if not self._redraw_due:
            self._redraw_due = True
            self.after(pacing.FAST_MS, self._redraw_now)

    def _redraw_now(self) -> None:
        if self._redraw_due and self.winfo_exists():
            self._redraw_due = False
            self._move()

    def _set_glow(self) -> None:
        """Bring the glow back, only on links that have one."""
        self.itemconfigure("halo", state="normal")
        for link, strands, _, _ in getattr(self, "_link_items", []):
            if link.status not in ("ok", "warn", "bad"):
                self.itemconfigure(strands[0], state="hidden")

    def _release_view(self, _event=None):
        self._drag = None
        if self.dragging:
            self.dragging = False
            self.configure(cursor="")
            self._set_glow()
            self._redraw_now()
            self.on_view_change()

    def _zoom_view(self, event):
        if not (self.move_enabled and self.engaged):
            return None               # the wheel scrolls the page as usual
        wanted = max(1.0, min(3.0, self.zoom * (1.15 if event.delta > 0 else 1 / 1.15)))
        factor = wanted / self.zoom
        if factor != 1.0:
            width, height = self._size()[:2]
            centre = (width / 2, height / 2)
            # keep the spot under the pointer where it is
            self.pan = tuple(at - centre[i] - (at - centre[i] - self.pan[i]) * factor
                             for i, at in enumerate((event.x, event.y)))
            self.zoom = wanted
            if wanted == 1.0:
                self.pan = (0.0, 0.0)
            self._request_redraw()
            self.on_view_change()
        return "break"

    def _on_view(self, x: float, y: float) -> tuple[float, float]:
        """Apply the zoom and position to a point drawn for the normal view."""
        width, height = self._size()[:2]
        return ((x - width / 2) * self.zoom + width / 2 + self.pan[0],
                (y - height / 2) * self.zoom + height / 2 + self.pan[1])

    # ----- drawing: items are created once, then only moved -----
    def _size(self):
        width = max(self.winfo_width(), 600)
        height = int(self.cget("height"))
        return width, height, fit(width, height)[0]

    def _rebuild(self):
        if not self.nodes:
            return
        self.delete("all")
        self._edges = {}
        self._fills: dict[int, str] = {}
        self._view_key = None
        self._paths: dict = {}
        self._queue = []
        self._shown_dots = {}
        self._floor_lines = []
        step = 0.8
        for a in range(-9, 10):
            x = a * step
            for b in range(-3, 4):  # short pieces, so each can fade on its own
                z = b * step
                fade = GRID_STRENGTH * max(0.0, 1.0 - (abs(x) / 8.0) ** 2 - max(0.0, z) * 0.14)
                self._floor_lines.append((self.create_line(0, 0, 0, 0, fill=_shade(GRID_COLOUR, fade)),
                                          (x, -1.35, z), (x, -1.35, z + step)))
        for b in range(-3, 5):
            z = b * step
            for a in range(-9, 9):
                x = a * step
                fade = GRID_STRENGTH * max(0.0, 1.0 - ((x + step / 2) / 8.0) ** 2 - max(0.0, z) * 0.14)
                self._floor_lines.append((self.create_line(0, 0, 0, 0, fill=_shade(GRID_COLOUR, fade)),
                                          (x, -1.35, z), (x + step, -1.35, z)))
        self._link_items = []
        for link in self.links:
            colour, dash = self._link_look(link)
            glow = self.create_line(0, 0, 0, 0, fill=_shade(colour, 0.22), width=5, capstyle="round", tags="halo",
                                    state="normal" if link.status in ("ok", "warn", "bad") else "hidden")
            line = self.create_line(0, 0, 0, 0, fill=colour, width=1, dash=dash, smooth=False)
            shown = "normal" if link.status == "bad" else "hidden"
            cross = [self.create_oval(0, 0, 0, 0, fill=STAGE, outline=STAGE, state=shown),
                     self.create_line(0, 0, 0, 0, fill=MAP_BAD, width=2, capstyle="round", state=shown),
                     self.create_line(0, 0, 0, 0, fill=MAP_BAD, width=2, capstyle="round", state=shown)]
            words = ("DIRECT  " if link.lane == "direct" else "") + link.tag
            tag = self.create_text(0, 0, fill=TAG_COLOUR.get(link.tag_state, MUTED), font=VALUE, text=words)
            self._link_items.append((link, (glow, line), cross, tag))
        for node in self.nodes:
            points, edges = shape(node.kind)
            halos = [self.create_line(0, 0, 0, 0, width=4, capstyle="round", tags="halo") for _ in edges]
            lines = [self.create_line(0, 0, 0, 0, width=1, capstyle="round") for _ in edges]
            heart = []
            if node.kind == "core":  # solid octahedron inside the Droxy wireframe
                heart = [self.create_polygon(0, 0, 0, 0, 0, 0, outline="") for _ in range(8)]
            title = self.create_text(0, 0, text=node.title.upper(), font=LABEL,
                                     fill="#F0F0FF" if node.status != "off" else MUTED)
            mark = self.create_rectangle(0, 0, 0, 0, width=0, fill=STATUS_COLOUR[node.status])
            value = self.create_text(0, 0, text=node.value, font=VALUE, fill=MUTED)
            self._edges[node.key] = [points, edges, list(zip(halos, lines)), title, (mark, value), node, heart]
        # a packet is a small cube seen as a diamond, with a short fading tail
        self._dots = [(self.create_line(0, 0, 0, 0, width=1, capstyle="round", state="hidden"),
                       self.create_polygon(0, 0, 0, 0, 0, 0, state="hidden", width=3))
                      for _ in range(PACKETS)]
        self._move()

    def _place(self, item: int, *points: float) -> None:
        self._queue.append(f"{self._w} coords {item} " + " ".join(f"{v:.1f}" for v in points))

    def _paint(self, item: int, options: str) -> None:
        self._queue.append(f"{self._w} itemconfigure {item} {options}")

    def _flush(self) -> None:
        if self._queue:
            self.tk.eval("\n".join(self._queue))
            self._queue.clear()

    def _move(self, shapes: bool = True):
        if not self._edges:
            return
        width, height, scale = self._size()
        def see(point):
            x, y, depth = project(point, self.yaw, width, height, scale)
            return (*self._on_view(x, y), depth)

        stretch = fit(width, height)[1]
        where = positions(self.nodes, stretch)
        view_key = (width, height, self.yaw, self.zoom, self.pan)
        still = view_key == self._view_key  # nothing but the shapes and packets can have moved
        self._view_key = view_key
        for item, a, b in [] if still else self._floor_lines:
            (x1, y1, _), (x2, y2, _) = (see((p[0] * stretch, p[1], p[2])) for p in (a, b))
            self.coords(item, x1, y1, x2, y2)
        paths = self._paths if still else {}
        self._paths = paths
        for link, strands, cross, tag in [] if still else self._link_items:
            path = [see(p) for p in lane_path(link, where)]
            paths[(link.a, link.b, link.lane)] = path
            for strand in strands:
                self.coords(strand, *[value for p in path for value in p[:2]])
            mx, my, _ = path[len(path) // 2]
            if cross:
                self.coords(cross[0], mx - 9, my - 9, mx + 9, my + 9)
                self.coords(cross[1], mx - 4, my - 4, mx + 4, my + 4)
                self.coords(cross[2], mx - 4, my + 4, mx + 4, my - 4)
            self.coords(tag, mx, my + 13 if link.lane == "direct" else my - 22)
        for key, (points, edges, lines, title, (mark, value), node, heart) in \
                (self._edges.items() if shapes or not still else []):
            ox, oy, oz = where[key]
            turn = 0.55 + self.clock * {"core": 0.28, "hop": 0.18, "net": 0.12}.get(node.kind, 0.0)
            if node.kind == "pc":
                turn = 0.12
            if node.status == "off":
                turn = 0.12 if node.kind == "pc" else 0.6
            c, s = math.cos(turn), math.sin(turn)
            flat = [see((ox + x * c - z * s, oy + y, oz + x * s + z * c)) for x, y, z in points]
            colour = {"off": IDLE, "unknown": MAP_WAIT, "bad": MAP_BAD}.get(node.status, PURPLE)
            bright = {PURPLE: VIOLET}.get(colour, colour)
            shades = [bright, _shade(colour, 0.72), _shade(colour, 0.36)]
            halo = [_shade(colour, amount) for amount in (0.26, 0.15, 0.07)]
            middle = see((ox, oy, oz))[2]
            for (a, b), (under, item) in zip(edges, lines):
                depth = (flat[a][2] + flat[b][2]) / 2 - middle
                near = 0 if depth < -0.2 else (1 if depth < 0.25 else 2)
                for strand, shade in ((under, halo[near]), (item, shades[near])):
                    self._place(strand, flat[a][0], flat[a][1], flat[b][0], flat[b][1])
                    if self._fills.get(strand) != shade:  # recolour only when it changes
                        self._fills[strand] = shade
                        self._paint(strand, f"-fill {shade}")
            if heart:
                self._draw_heart(heart, see, (ox, oy, oz), -self.clock * 0.5, colour)
            if still:
                continue
            x = see((ox, oy, oz))[0]
            label_y = lambda y: self._on_view(0, y)[1]
            self.coords(title, x, label_y(22))  # every name on one straight line
            self.coords(value, x, label_y(40))
            self.coords(mark, x - 9, label_y(52), x + 9, label_y(54))
        self._move_dots(paths)
        self._flush()

    def _draw_heart(self, faces, see, centre, turn, colour):
        c, s = math.cos(turn), math.sin(turn)
        tips = [(0.26, 0, 0), (-0.26, 0, 0), (0, 0.3, 0), (0, -0.3, 0), (0, 0, 0.26), (0, 0, -0.26)]
        flat = [see((centre[0] + x * c - z * s, centre[1] + y, centre[2] + x * s + z * c)) for x, y, z in tips]
        triples = [(a, b, d) for a in (0, 1) for b in (2, 3) for d in (4, 5)]
        order = sorted(triples, key=lambda t: -sum(flat[i][2] for i in t))  # far faces first
        for rank, (item, face) in enumerate(zip(faces, order)):
            self._place(item, *[v for i in face for v in flat[i][:2]])
            shade = _shade(colour, 0.22 + 0.09 * rank)
            if self._fills.get(item) != shade:
                self._fills[item] = shade
                self._paint(item, f"-fill {shade}")

    @staticmethod
    def _along(path, t: float) -> tuple[float, float]:
        f = min(1.0, max(0.0, t)) * (len(path) - 1)
        i = min(int(f), len(path) - 2)
        return (path[i][0] + (path[i + 1][0] - path[i][0]) * (f - i),
                path[i][1] + (path[i + 1][1] - path[i][1]) * (f - i))

    def _move_dots(self, paths: dict):
        used = 0
        for link in self.links if self.moving else []:   # animations off: no packets at all
            path = paths.get((link.a, link.b, link.lane))
            if not path or link.status in ("off", "bad"):
                continue
            for rate, colour, towards_pc in ((link.down, DOWN_COLOUR, True), (link.up, UP_COLOUR, False)):
                count = dots_for(rate)
                shift = -5 if towards_pc else 5
                for n in range(count):
                    if used >= len(self._dots):
                        break
                    head = (self.clock * 0.40 + n / count + (0.0 if towards_pc else 0.5 / count)) % 1.0
                    if towards_pc:
                        head = 1.0 - head
                    x, y = self._along(path, head)
                    tx, ty = self._along(path, head + (0.07 if towards_pc else -0.07))
                    tail, cube = self._dots[used]
                    y += shift
                    self._place(tail, tx, ty + shift, x, y)
                    self._place(cube, x - 3.5, y, x, y - 3.5, x + 3.5, y, x, y + 3.5)
                    if self._shown_dots.get(used) != colour:
                        self._shown_dots[used] = colour
                        self._paint(tail, f"-fill {_shade(colour, 0.35)} -state normal")
                        self._paint(cube, f"-fill {colour} -outline {_shade(colour, 0.3)} -state normal")
                    used += 1
        for index in [i for i in self._shown_dots if i >= used]:
            del self._shown_dots[index]
            for item in self._dots[index]:
                self._paint(item, "-state hidden")

    def has_packets(self) -> bool:
        return any(link.status not in ("off", "bad") and (dots_for(link.down) or dots_for(link.up))
                   for link in self.links)

    def _on_screen(self) -> bool:
        """False when hidden, minimised or scrolled out of view."""
        if not self.winfo_viewable() or self.winfo_toplevel().state() in ("withdrawn", "iconic"):
            return False
        holder = self.master
        while holder is not None and holder.winfo_class() != "Canvas":
            holder = holder.master
        if holder is None:
            return True
        top, bottom = holder.winfo_rooty(), holder.winfo_rooty() + holder.winfo_height()
        return self.winfo_rooty() + self.winfo_height() > top and self.winfo_rooty() < bottom

    def _frame(self):
        if not self.winfo_exists():
            return
        running = any(n.key == "core" and n.status == "ok" for n in self.nodes)
        if not (self.moving and not self.dragging and running and self._on_screen()):  # a drag draws itself
            self._timer.set(False)
            self._last_frame = None
            self.after(REST_MS, self._frame)
            return
        started = time.perf_counter()
        front = pacing.in_front(self.winfo_id())
        self._timer.set(front)
        self.clock += pacing.step_seconds(started, self._last_frame)
        self._last_frame = started
        packets = self.has_packets()
        self._tick_even = not self._tick_even
        # while packets run at 60, the slowly turning shapes only need every second frame
        self._move(shapes=self._tick_even or not (packets and front))
        self.update_idletasks()   # paint now, so the cost below includes painting
        self._cost = 0.8 * self._cost + 0.2 * (time.perf_counter() - started) * 1000
        spent = (time.perf_counter() - started) * 1000
        self.after(max(1, int(pacing.interval_ms(front, packets, self._cost) - spent)), self._frame)

    def summary(self) -> str:
        """One line of plain numbers under the picture."""
        total = {"proxy": (0.0, 0.0, 0), "direct": (0.0, 0.0, 0)}
        for link in self.links:
            if link.a == "core":
                total[link.lane] = (link.down, link.up, link.count)
        return "     ".join(f"{name.capitalize()} lane: {c} open, ↓ {human_bytes(d)}/s ↑ {human_bytes(u)}/s"
                            for name, (d, u, c) in total.items())
