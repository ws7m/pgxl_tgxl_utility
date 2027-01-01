"""Canvas-drawn widgets: bar meters, relay dials, and flat colored buttons.

Native buttons on macOS ignore background colors, so the toggle buttons here
are drawn with tk.Label so they can show the grey/green/red state coloring.
"""

from __future__ import annotations

import math
import sys
import tkinter as tk

# Palette (dark, in the spirit of the 4O3A utilities)
BG = "#0a0a0a"
PANEL = "#151515"
BORDER = "#3a3a3a"
TEXT = "#e6e6e6"
DIM = "#8a8a8a"
GREY = "#5a5a5a"
GREEN = "#1f9d3a"
GREEN_DIM = "#173a20"
AMBER = "#d9a020"
AMBER_DIM = "#3d3115"
RED = "#d02a2a"
RED_DIM = "#3d1616"
BLUE = "#2e86de"
BLUE_DIM = "#0f2a3d"
KNOB = "#0e3f86"
YELLOW = "#d6c84a"
ORANGE = "#d27a2a"

# Native-looking families per platform; sizes are points at a fixed 96 DPI
# (see UI_SCALING), so text keeps the same size relative to the canvas widgets.
if sys.platform == "darwin":
    UI_FAMILY, MONO_FAMILY = "Helvetica", "Menlo"
elif sys.platform.startswith("win"):
    UI_FAMILY, MONO_FAMILY = "Segoe UI", "Consolas"
else:
    UI_FAMILY, MONO_FAMILY = "DejaVu Sans", "DejaVu Sans Mono"
UI_SCALING = 96 / 72  # Tk pixels per point; set on every platform at startup

FONT = (UI_FAMILY, 12)
FONT_SMALL = (UI_FAMILY, 9)
FONT_BOLD = (UI_FAMILY, 12, "bold")
FONT_SMALL_BOLD = (UI_FAMILY, 10, "bold")
FONT_BIG = (UI_FAMILY, 13, "bold")
FONT_VALUE = (MONO_FAMILY, 13, "bold")
FONT_MONO_SMALL = (MONO_FAMILY, 9)


class FlatButton(tk.Label):
    """A clickable label with explicit colors that work on every platform."""

    def __init__(self, master, text, command=None, width=8, fg=TEXT, bg="#262626",
                 font=FONT_BOLD, **kw):
        super().__init__(master, text=text, width=width, fg=fg, bg=bg, font=font,
                         relief="flat", bd=0, padx=4, pady=3, cursor="hand2",
                         highlightthickness=1, highlightbackground=BORDER, **kw)
        self.command = command
        self._enabled = True
        self._base = (fg, bg)
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._enabled and self.configure(highlightbackground=TEXT))
        self.bind("<Leave>", lambda e: self.configure(highlightbackground=self._border))
        self._border = BORDER

    def _click(self, _event):
        if self._enabled and self.command:
            self.command()

    def style(self, fg=None, bg=None, border=None, text=None):
        cfg = {}
        if fg:
            cfg["fg"] = fg
        if bg:
            cfg["bg"] = bg
        if border:
            self._border = border
            cfg["highlightbackground"] = border
        if text is not None:
            cfg["text"] = text
        self.configure(**cfg)

    def set_enabled(self, enabled: bool):
        self._enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")


class BarMeter(tk.Canvas):
    """Horizontal bar meter with colored zones, tick labels and a peak marker.

    zones: list of (upper_value, bright_color, dim_color) in ascending order.
    ticks: list of (value, label).
    """

    def __init__(self, master, vmin, vmax, ticks, zones, width=250, height=31, log=False):
        super().__init__(master, width=width, height=height, bg=PANEL, highlightthickness=0)
        self.vmin, self.vmax = vmin, vmax
        self.ticks, self.zones = ticks, zones
        self.w, self.h = width, height
        self.pad = 10
        self.bar_h = 13
        self.value = vmin
        self.peak = None
        self.bind("<Configure>", self._resize)
        self._draw()

    def _resize(self, event):
        self.w = event.width
        self._draw()

    def configure_scale(self, vmin, vmax, ticks, zones=None):
        self.vmin, self.vmax, self.ticks = vmin, vmax, ticks
        if zones:
            self.zones = zones
        self._draw()

    def _x(self, v):
        span = (self.vmax - self.vmin) or 1
        frac = min(1.0, max(0.0, (v - self.vmin) / span))
        return self.pad + frac * (self.w - 2 * self.pad)

    def set(self, value, peak=None):
        self.value, self.peak = value, peak
        self._draw()

    def _draw(self):
        self.delete("all")
        y0, y1 = 2, 2 + self.bar_h
        lo = self.vmin
        for hi, bright, dim in self.zones:
            x0, x1 = self._x(lo), self._x(min(hi, self.vmax))
            if x1 > x0:
                self.create_rectangle(x0, y0, x1, y1, fill=dim, width=0)
                fill_to = min(x1, self._x(self.value))
                if fill_to > x0:
                    self.create_rectangle(x0, y0, fill_to, y1, fill=bright, width=0)
            lo = hi
            if lo >= self.vmax:
                break
        if self.peak is not None and self.peak > self.vmin:
            px = self._x(self.peak)
            self.create_line(px, y0 - 2, px, y1 + 2, fill=TEXT, width=2)
        for value, label in self.ticks:
            x = self._x(value)
            self.create_line(x, y1, x, y1 + 2, fill=DIM)
            anchor = "n"
            if value <= self.vmin:
                anchor = "nw"
                x -= 2
            elif value >= self.vmax:
                anchor = "ne"
                x += 2
            self.create_text(x, y1 + 2, text=label, fill=TEXT, font=FONT_SMALL, anchor=anchor)


class RelayKnob(tk.Canvas):
    """Dial showing a relay bank position (0-255), like the TGXL C1/L/C2.

    Drag up/down on it to change the value (Shift for fine control), or use the
    scroll wheel for single steps. on_change(value) fires for each new value.
    """

    PX_PER_STEP = 2.0  # vertical pixels per step while dragging
    PX_PER_STEP_FINE = 8.0  # with Shift held

    def __init__(self, master, label, size=46, vmax=255, on_change=None):
        super().__init__(master, width=size + 8, height=size + 18, bg=PANEL, highlightthickness=0)
        self.label, self.size, self.vmax = label, size, vmax
        self.on_change = on_change
        self.value = 0
        self.enabled = False
        self.dragging = False
        self.hover = False
        self._y0 = 0
        self._v0 = 0
        self._fine = False
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<MouseWheel>", lambda e: e.delta and self._nudge(1 if e.delta > 0 else -1))
        self.bind("<Button-4>", lambda e: self._nudge(1))
        self.bind("<Button-5>", lambda e: self._nudge(-1))
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self._draw()

    def set(self, value):
        """Set from device status (ignored while the user is dragging)."""
        if not self.dragging and value != self.value:
            self.value = value
            self._draw()

    def set_enabled(self, enabled: bool):
        if enabled != self.enabled:
            self.enabled = enabled
            if not enabled:
                self.dragging = False
            self.configure(cursor="sb_v_double_arrow" if enabled else "arrow")
            self._draw()

    def _set_hover(self, hover):
        self.hover = hover
        self._draw()

    def _change(self, value):
        value = max(0, min(self.vmax, int(value)))
        if value != self.value:
            self.value = value
            self._draw()
            if self.on_change:
                self.on_change(value)

    def _press(self, event):
        if self.enabled:
            self.dragging = True
            self._y0, self._v0 = event.y, self.value
            self._fine = bool(event.state & 0x1)

    def _drag(self, event):
        if not (self.enabled and self.dragging):
            return
        fine = bool(event.state & 0x1)  # Shift
        if fine != self._fine:  # re-anchor so switching precision doesn't jump
            self._y0, self._v0, self._fine = event.y, self.value, fine
        per_step = self.PX_PER_STEP_FINE if fine else self.PX_PER_STEP
        self._change(self._v0 + int((self._y0 - event.y) / per_step))

    def _release(self, _event):
        self.dragging = False
        self._draw()

    def _nudge(self, steps):
        if self.enabled and not self.dragging:
            self._change(self.value + steps)

    def _draw(self):
        self.delete("all")
        s, o = self.size, 4
        cx, cy, r = o + s / 2, o + s / 2, s / 2
        active = self.enabled and (self.hover or self.dragging)
        outline = TEXT if self.dragging else ("#4d8fe6" if active else "#1a5bb5")
        self.create_oval(o, o, o + s, o + s, fill=KNOB, outline=outline, width=2)
        # 270-degree sweep from lower-left (min) to lower-right (max)
        frac = min(1.0, max(0.0, self.value / self.vmax))
        angle = math.radians(225 - 270 * frac)
        x = cx + (r - 6) * math.cos(angle)
        y = cy - (r - 6) * math.sin(angle)
        self.create_line(cx - (x - cx) * 0.25, cy - (y - cy) * 0.25, x, y,
                         fill="white", width=2, capstyle="round")
        self.create_text(cx, o + s + 8, text=f"{self.label}  {self.value}",
                         fill=TEXT if not self.dragging else "white", font=FONT_SMALL)


class StatusDot(tk.Canvas):
    def __init__(self, master, size=12):
        super().__init__(master, width=size, height=size, bg=master["bg"], highlightthickness=0)
        self._oval = self.create_oval(1, 1, size - 1, size - 1, fill=GREY, width=0)

    def set(self, color):
        self.itemconfigure(self._oval, fill=color)


def power_ticks(max_w: int):
    """Five evenly spaced tick labels like 0 / 500 / 1K / 1K5 / 2K."""
    def fmt(v):
        if v >= 1000:
            k, rem = divmod(int(v), 1000)
            return f"{k}K" + (f"{rem // 100}" if rem else "")
        return f"{int(v)}"
    return [(max_w * i / 4, fmt(max_w * i / 4)) for i in range(5)]


def power_zones(max_w: float):
    return [(max_w * 0.5, BLUE, BLUE_DIM), (max_w * 0.75, AMBER, AMBER_DIM), (max_w * 10, RED, RED_DIM)]


def swr_ticks(max_swr: float):
    steps = [1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
    return [(v, f"{v:.1f}") for v in steps if v <= max_swr + 1e-9]


def swr_zones():
    return [(1.5, GREEN, GREEN_DIM), (2.0, AMBER, AMBER_DIM), (99, RED, RED_DIM)]


TEMP_MIN_F, TEMP_MAX_F = 50, 225


def temp_ticks():
    return [(v, str(v)) for v in range(TEMP_MIN_F, TEMP_MAX_F + 1, 25)]


def temp_zones():
    """Amber where the PGXL fans reach maximum (75 °C), red where it shuts down (90 °C).

    Both figures come from a FlexRadio forum post, not from 4O3A documentation.
    """
    return [(167, GREEN, GREEN_DIM), (194, AMBER, AMBER_DIM), (999, RED, RED_DIM)]


class Slider(tk.Canvas):
    """Horizontal slider drawn to match the bar meters.

    Click or drag to set; scroll wheel or arrow keys step by 1 (Shift: 5).
    on_change(value) fires as the user moves it; on_commit(value) fires when a
    drag ends or after a key/wheel step, which is when the value should be sent.
    """

    def __init__(self, master, vmin=0, vmax=100, width=230, height=30, color=BLUE,
                 on_change=None, on_commit=None):
        super().__init__(master, width=width, height=height, bg=PANEL, highlightthickness=0,
                         takefocus=1, cursor="hand2")
        self.vmin, self.vmax = vmin, vmax
        self.w, self.h = width, height
        self.color = color
        self.on_change, self.on_commit = on_change, on_commit
        self.value = vmin
        self.enabled = True
        self.dragging = False
        self.pad = 10
        self.bind("<Configure>", self._resize)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<MouseWheel>", self._wheel)  # macOS and Windows
        self.bind("<Button-4>", lambda e: self.step(1))  # X11 (Linux) wheel up
        self.bind("<Button-5>", lambda e: self.step(-1))  # X11 wheel down
        for key, step in (("<Left>", -1), ("<Right>", 1), ("<Down>", -1), ("<Up>", 1),
                          ("<Shift-Left>", -5), ("<Shift-Right>", 5)):
            self.bind(key, lambda e, s=step: self.step(s))
        self._draw()

    def _resize(self, event):
        self.w = event.width
        self._draw()

    def _x(self, v):
        frac = (v - self.vmin) / ((self.vmax - self.vmin) or 1)
        return self.pad + max(0.0, min(1.0, frac)) * (self.w - 2 * self.pad)

    def _value_at(self, x):
        frac = (x - self.pad) / max(1, self.w - 2 * self.pad)
        return round(self.vmin + max(0.0, min(1.0, frac)) * (self.vmax - self.vmin))

    def set(self, value):
        """Set from device status (ignored while the user is dragging)."""
        if not self.dragging:
            self.value = max(self.vmin, min(self.vmax, int(value)))
            self._draw()

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def _update(self, value):
        value = max(self.vmin, min(self.vmax, int(value)))
        if value != self.value:
            self.value = value
            self._draw()
            if self.on_change:
                self.on_change(value)
        return value

    def _press(self, event):
        if not self.enabled:
            return
        self.focus_set()
        self.dragging = True
        self._update(self._value_at(event.x))

    def _drag(self, event):
        if self.enabled and self.dragging:
            self._update(self._value_at(event.x))

    def _release(self, _event):
        if self.enabled and self.dragging:
            self.dragging = False
            if self.on_commit:
                self.on_commit(self.value)

    def _wheel(self, event):
        if event.delta:
            self.step(1 if event.delta > 0 else -1)

    def step(self, amount):
        if self.enabled:
            self._update(self.value + amount)
            if self.on_commit:
                self.on_commit(self.value)

    def _draw(self):
        self.delete("all")
        cy = self.h / 2 - 3
        x0, x1 = self._x(self.vmin), self._x(self.vmax)
        fill = self.color if self.enabled else GREY
        self.create_rectangle(x0, cy - 4, x1, cy + 4, fill=BLUE_DIM, width=0)
        xv = self._x(self.value)
        self.create_rectangle(x0, cy - 4, xv, cy + 4, fill=fill, width=0)
        for i in range(5):
            v = self.vmin + (self.vmax - self.vmin) * i / 4
            x = self._x(v)
            self.create_text(x, cy + 7, text=f"{v:.0f}", fill=DIM, font=FONT_SMALL,
                             anchor="n" if 0 < i < 4 else ("nw" if i == 0 else "ne"))
        self.create_oval(xv - 7, cy - 7, xv + 7, cy + 7, fill=TEXT if self.enabled else DIM,
                         outline=fill, width=2)
