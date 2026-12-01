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
