"""Colours, fonts and the two widget helpers shared by the window and its editor."""
import tkinter as tk

BG = "#0D0D0D"
CARD = "#121212"
HOVER = "#1A1A1A"
FG = "#EEEEEE"
MUTED = "#AAAAAA"
OK = "#6FD1A6"
BAD = "#EF4444"
WAIT = "#5b6270"
ACCENT = "#9333EA"
FONT = ("Segoe UI", 10)
BOLD = ("Segoe UI Semibold", 10)
SMALL = ("Segoe UI", 9)
TITLE = ("Segoe UI Semibold", 15)
WARN = "#E0A552"
LINE = "#292929"
STAGE = "#07070B"


def label(parent, text="", fg=FG, font=FONT, bg=CARD, **kw):
    return tk.Label(parent, text=text, fg=fg, bg=bg, font=font, anchor="w", justify="left", **kw)


def button(parent, text, command, primary=False, bg=None):
    btn = tk.Button(
        parent, text=text, command=command, font=BOLD if primary else FONT,
        fg="#ffffff" if primary else FG, bg=ACCENT if primary else (bg or HOVER),
        activebackground="#A855F7" if primary else "#2A1A3D", activeforeground="#ffffff",
        relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
    )
    return btn


class Switch(tk.Canvas):
    """An on/off switch that shows what the backend really reports. States: off, on, starting, stopping, bad.
    While starting or stopping it shows a spinner and ignores clicks. set() only changes what is drawn."""

    W, H = 46, 24
    COLOURS = {"off": WAIT, "on": OK, "starting": WARN, "stopping": WARN, "bad": BAD}

    def __init__(self, parent, command, bg=CARD, label_w=104):
        super().__init__(parent, width=self.W + label_w, height=self.H + 6, bg=bg, highlightthickness=0, cursor="hand2")
        self._command = command
        self.state, self.words, self._spin, self._job = "off", "", 0, None
        self.bind("<Button-1>", self._clicked)
        self._draw()

    def _clicked(self, _event=None):
        if self.state not in ("starting", "stopping"):
            self._command()

    def set(self, state: str, words: str = "") -> None:
        if (state, words) == (self.state, self.words):
            return
        self.state, self.words = state, words
        self._draw()
        busy = state in ("starting", "stopping")
        if busy and self._job is None:
            self._job = self.after(90, self._tick)
        elif not busy and self._job is not None:
            self.after_cancel(self._job)
            self._job = None

    def _tick(self) -> None:
        self._job = None
        if self.state in ("starting", "stopping") and self.winfo_exists():
            self._spin = (self._spin + 30) % 360
            self._draw()
            self._job = self.after(90, self._tick)

    def _draw(self) -> None:
        self.delete("all")
        colour = self.COLOURS.get(self.state, BAD)
        x0, y0, x1, y1 = 2, 3, self.W + 2, self.H + 3
        self.create_oval(x0, y0, y0 + self.H, y1, fill=colour, outline=colour)
        self.create_oval(x1 - self.H, y0, x1, y1, fill=colour, outline=colour)
        self.create_rectangle(x0 + self.H / 2, y0, x1 - self.H / 2, y1, fill=colour, outline=colour)
        on = self.state in ("on", "starting")                  # the knob leans the way it is going
        kx = x1 - self.H + 3 if on else x0 + 3
        self.create_oval(kx, y0 + 3, kx + self.H - 6, y1 - 3, fill="#0D0D0D" if self.state == "off" else FG, outline="")
        if self.state in ("starting", "stopping"):
            cx, cy = x1 + 16, (y0 + y1) / 2
            self.create_arc(cx - 8, cy - 8, cx + 8, cy + 8, start=self._spin, extent=110, style="arc", outline=WARN, width=3)
            self.create_arc(cx - 8, cy - 8, cx + 8, cy + 8, start=self._spin + 180, extent=110, style="arc", outline=WARN, width=3)
            tx = cx + 14
        else:
            tx = x1 + 10
        self.create_text(tx, (y0 + y1) / 2, text=self.words, anchor="w", fill=colour if self.state != "off" else MUTED, font=BOLD)

    def invoke(self):
        self._clicked()

    def cget(self, key):                                        # tests and callers read the words the way they read a label
        return self.words if key == "text" else super().cget(key)
