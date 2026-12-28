"""Everything drawn on screen: pill, panel, tray icon, setup window.

Sizes are written for 100% display scale and multiplied by S.
"""
from __future__ import annotations

import ctypes
import time
import tkinter as tk
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont, ImageTk

import tracker_core as core
import tracker_insights as insights

KEY    = "#000002"          # painted where the pill window should be see-through
BG     = "#1f1e1d"
CARD   = "#2a2927"
TRACK  = "#45423e"
EDGE   = "#3b3936"
DIVIDER = "#6b675f"
FG     = "#f2f0ea"
FG2    = "#b5b1a8"          # secondary text, 7:1 on CARD
ACCENT = "#e08a6a"
GREEN  = "#6fcf97"
AMBER  = "#f2b84b"
RED    = "#f47c6c"

FONT  = "Segoe UI"
BOLD  = "Segoe UI Semibold"
ICONS = "Segoe MDL2 Assets"
I_REFRESH, I_MIN, I_CLOSE, I_RIGHT, I_LEFT = "\ue72c", "\ue921", "\ue8bb", "\ue76c", "\ue76b"

PANEL_W  = 316
DRAWER_W = 264
PILL_H   = 30
ROUND    = 18           # window corners
GAP      = 8            # between panel and drawer


@dataclass
class View:
    """What the pill and panel should show right now."""
    now: datetime
    state: str = "loading"              # loading | ok | login
    snap: core.Snapshot = field(default_factory=core.Snapshot)
    plans: list = field(default_factory=list)
    active: int = 0
    etas: dict = field(default_factory=dict)    # limit key -> time it fills up
    status: str = ""
    stale: bool = False
    pill: str = "auto"                  # limit on the pill: auto | session | week
    insights: insights.Insights | None = None       # only while the drawer is open


def level_color(pct: float, snap: core.Snapshot) -> str:
    return RED if pct >= snap.critical else AMBER if pct >= snap.warning else GREEN


# ── Windows helpers ──────────────────────────────────────────────────────────

user32 = ctypes.WinDLL("user32")
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
user32.MonitorFromPoint.restype = ctypes.c_void_p
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MonitorInfo)]


def enable_dpi_awareness():
    """Sharp text on scaled displays. Must run before the first window."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        user32.SetProcessDPIAware()


def work_area(x: int, y: int, nearest: bool = True):
    """(left, top, right, bottom) without the taskbar, or None if (x, y) is off screen."""
    mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2 if nearest else 0)
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return None
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def panel_position(pill, size, work) -> tuple:
    """Right-align the panel with the pill, above it if there is room, else below."""
    x, y, w, h = pill
    pw, ph = size
    left, top, right, bottom = work
    py = y + h - ph if y + h - ph >= top else y
    return (max(left, min(x + w - pw, right - pw)), max(top, min(py, bottom - ph)))


def wrapper(win) -> int:
    # winfo_id() is Tk's inner child window. Z-order and styles belong to its root.
    return user32.GetAncestor(win.winfo_id(), 2) or win.winfo_id()


def float_window(win):
    """Keep out of Alt+Tab and never steal focus."""
    hwnd = wrapper(win)
    user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) | 0x80 | 0x08000000)


def keep_on_top(win, below=None):
    """Above normal windows, and right under `below` if given."""
    user32.SetWindowPos(wrapper(win), wrapper(below) if below else -1, 0, 0, 0, 0, 0x0013)


def animations_enabled() -> bool:
    on = wintypes.BOOL(True)
    user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
    return bool(on.value)


# ── Drawing ──────────────────────────────────────────────────────────────────

class Paint:
    """A rounded window with smooth shapes: drawn 4x larger, then scaled down."""
    Q = 4

    def __init__(self, w: float, h: float, s: float, r: float):
        self.size = (round(w * s), round(h * s))
        self.k = s * self.Q
        big = (self.size[0] * self.Q, self.size[1] * self.Q)
        self.img = Image.new("RGB", big, EDGE)      # same color as the outline, so no dark fringe
        self.d = ImageDraw.Draw(self.img)
        self.rrect(0, 0, w, h, r, BG, EDGE)
        self.shape = Image.new("L", big)
        ImageDraw.Draw(self.shape).rounded_rectangle([0, 0, big[0] - 1, big[1] - 1], radius=r * self.k, fill=255)

    def rrect(self, x, y, w, h, r, fill, outline=None, corners=None):
        k = self.k
        self.d.rounded_rectangle([x * k, y * k, (x + w) * k - 1, (y + h) * k - 1], radius=r * k,
                                 fill=fill, outline=outline, width=round(k) if outline else 0, corners=corners)

    def bar(self, x, y, w, h, pct, color):
        self.rrect(x, y, w, h, h / 2, TRACK)
        if pct > 0:
            self.rrect(x, y, max(h, w * min(pct, 100) / 100), h, h / 2, color)

    def keyed(self) -> Image.Image:
        """Hard edge against the see-through color. A soft one leaves a dark fringe."""
        out = Image.new("RGB", self.size, KEY)
        out.paste(self.img.reduce(self.Q), mask=self.shape.reduce(self.Q).point(lambda a: 255 if a >= 128 else 0))
        return out


class _Window:
    def __init__(self, root, s: float):
        self.S = s
        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.wm_attributes("-topmost", True)
        self.win.wm_attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, bg=KEY, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self.photo = None
        self.w = self.h = 0

    def px(self, v) -> int:
        return round(v * self.S)

    def font(self, size, family=FONT):
        return (family, -self.px(size))

    def text(self, x, y, text, size=12, fill=FG, anchor="nw", family=FONT, **kw):
        return self.cv.create_text(self.px(x), self.px(y), text=text, fill=fill, anchor=anchor,
                                   font=self.font(size, family), **kw)

    def measure(self, text, size=11, family=FONT) -> float:
        # Not tkfont.Font: it rounds the size to whole points and measures a different font.
        return self.cv.tk.getint(self.cv.tk.call("font", "measure", self.font(size, family), text)) / self.S

    def runs(self, x, y, parts, size=11):
        """One line of (text, family, color) pieces."""
        for text, family, color in parts:
            self.text(x, y, text, size, color, family=family)
            x += self.measure(text, size, family)

    def backdrop(self, shapes, w, h):
        """The rounded window with its cards and bars, painted under the text."""
        p = Paint(w, h, self.S, ROUND)
        for kind, *a in shapes:
            if kind == "card":
                p.rrect(*a, 12, CARD)
            elif kind == "bar":
                p.bar(*a)
            else:                       # (x, y, w, h, radius, fill, outline, corners)
                p.rrect(*a)
        self.photo = ImageTk.PhotoImage(p.keyed(), master=self.win)
        bg = self.cv.create_image(0, 0, anchor="nw", image=self.photo)
        self.cv.tag_lower(bg)
        self.w, self.h = p.size
        return bg

    @property
    def visible(self) -> bool:
        return bool(self.win.winfo_viewable())

    def show(self):
        self.win.deiconify()
        float_window(self.win)
        keep_on_top(self.win)

    def hide(self):
        self.win.withdraw()

    def rect(self):
        return self.win.winfo_x(), self.win.winfo_y(), self.w, self.h


# ── Pill ─────────────────────────────────────────────────────────────────────

class Pill(_Window):
    BAR_X, BAR_W = 13, 50

    def __init__(self, root, s, on_open, on_hide, on_menu, on_moved):
        super().__init__(root, s)
        self.cv.configure(cursor="hand2")
        self.on_open, self.on_hide, self.on_moved = on_open, on_hide, on_moved
        self._press = None
        self._dragged = False
        self.right = self.top = None        # anchor: the pill grows to the left
        self.cv.bind("<ButtonPress-1>", self._down)
        self.cv.bind("<B1-Motion>", self._move)
        self.cv.bind("<ButtonRelease-1>", self._up)
        self.cv.bind("<Button-3>", on_menu)

    def place(self, right: int, top: int):
        self.right, self.top = right, top
        self.win.geometry(f"{self.w}x{self.h}+{right - self.w}+{top}")

    def render(self, v: View):
        if v.state == "ok":
            text, pct = core.pill_view(v.snap, v.now, v.pill)
        else:
            text, pct = ("Connect account" if v.state == "login" else v.status or "Loading\u2026"), 0.0
        color = level_color(pct, v.snap)
        text_w = self.measure(text, 12, BOLD)
        x = self.BAR_X + self.BAR_W + 9 if v.state == "ok" else 14
        w = x + text_w + 28
        p = Paint(w, PILL_H, self.S, PILL_H / 2)
        if v.state == "ok":
            p.bar(self.BAR_X, PILL_H / 2 - 3, self.BAR_W, 6, pct, color)
        self.photo = ImageTk.PhotoImage(p.keyed(), master=self.win)
        self.cv.delete("all")
        self.cv.create_image(0, 0, anchor="nw", image=self.photo)
        self.text(x, PILL_H / 2 - .5, text, 12, FG2 if v.stale else FG, "w", BOLD)
        close = self.text(w - 14, PILL_H / 2, I_CLOSE, 8, FG2, "center", ICONS)
        self.cv.tag_bind(close, "<Enter>", lambda e: self.cv.itemconfig(close, fill=FG))
        self.cv.tag_bind(close, "<Leave>", lambda e: self.cv.itemconfig(close, fill=FG2))
        self.w, self.h = p.size
        if self.right is not None and not self._dragged:
            self.place(self.right, self.top)

    def _down(self, e):
        self._press = (e.x_root, e.y_root, self.win.winfo_x(), self.win.winfo_y())
        self._dragged = False

    def _move(self, e):
        if not self._press:
            return
        dx, dy = e.x_root - self._press[0], e.y_root - self._press[1]
        if abs(dx) > 3 or abs(dy) > 3:
            self._dragged = True
        if self._dragged:
            self.win.geometry(f"+{self._press[2] + dx}+{self._press[3] + dy}")

    def _up(self, e):
        if not self._press:
            return
        self._press = None
        if self._dragged:
            self._dragged = False
            self.right, self.top = self.win.winfo_x() + self.w, self.win.winfo_y()
            self.on_moved(self.right, self.top)
        elif e.x > self.w - self.px(26):
            self.on_hide()
        else:
            self.on_open()


# ── Panel ────────────────────────────────────────────────────────────────────

class Panel(_Window):
    def __init__(self, root, s, actions: dict):
        """actions: refresh, minimize, hide, connect, open_usage, kofi, razorpay, insights, select(index)"""
        super().__init__(root, s)
        self.do = actions
        self.drawer = Drawer(root, s)
        self._status = ""
        self._status_id = None
        self._drag = None

    # Text placement is collected while the height is still unknown, then drawn.
    def render(self, v: View):
        self.cv.delete("all")
        W, M = PANEL_W, 10
        shapes, y = [], 44

        self.text(14, 13, "Claude Usage", 13, FG, family=BOLD)
        self._chips(v, shapes)
        self._button(W - 91, 22, I_REFRESH, "Refresh now", self.do["refresh"], 12)
        self._button(W - 67, 22, I_MIN, "Shrink to pill", self.do["minimize"], 10)
        self._button(W - 43, 22, I_CLOSE, "Hide to tray", self.do["hide"], 10)
        opened = self.drawer.opened
        self._button(W - 19, 22, I_LEFT if opened else I_RIGHT,
                     "Close insights" if opened else "Insights: pace, history, Claude Code", self.do["insights"], 11)

        if v.state == "login":
            y = self._connect_card(y, shapes)
        elif v.state == "loading":
            shapes.append(("card", M, y, W - 2 * M, 60))
            self.text(W / 2, y + 30, "Can't get your usage right now. Trying again." if v.stale else
                      "Loading your usage\u2026", 12, FG2, "center")
            y += 68
        else:
            limits = v.snap.limits()
            for lim in limits:
                y = self._limit_card(lim, v, y, shapes)
            if not limits:
                shapes.append(("card", M, y, W - 2 * M, 48))
                self.text(M + 12, y + 24, "No usage yet", 12, FG2, "w")
                y += 56
            y = self._credits_card(v, y, shapes)
            y = self._donate_card(y, shapes)

        self._status = v.status
        self._status_id = self.text(14, y + 10, v.status, 11, AMBER if v.stale else FG2, "w")
        link = self.text(W - 14, y + 10, "Usage page \u2197", 11, ACCENT, "e")
        self._clickable(link, "Open claude.ai usage settings", self.do["open_usage"], ACCENT)

        old_h = self.h
        bg = self.backdrop(shapes, W, y + 24)
        self.cv.tag_bind(bg, "<ButtonPress-1>", self._down)
        self.cv.tag_bind(bg, "<B1-Motion>", self._move)
        if self.visible and old_h != self.h:                # keep the bottom edge still
            self.move(self.win.winfo_x(), self.win.winfo_y() + old_h - self.h)
        self.drawer.render(v)
        self.drawer.follow(self.rect())

    def move(self, x: int, y: int):
        self.win.geometry(f"{self.w}x{self.h}+{x}+{y}")
        self.win.update_idletasks()
        self.drawer.follow((x, y, self.w, self.h))

    def hide(self):
        super().hide()
        self.drawer.hide()

    def show(self):
        super().show()
        if self.drawer.opened:
            self.drawer.appear(self)

    def on_top(self):
        # From the top down, so no window is ever covered for a moment: that flickers.
        tip = self.drawer.tip
        if tip.visible:
            keep_on_top(tip.win)
        keep_on_top(self.win, below=tip.win if tip.visible else None)
        if self.drawer.visible:
            keep_on_top(self.drawer.win, below=self.win)

    def _down(self, e):
        self._drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _move(self, e):
        if self._drag:
            self.drawer.shifted = 0             # it stays where the user puts it
            self.move(e.x_root - self._drag[0], e.y_root - self._drag[1])

    def _clickable(self, item, hint, command, color, hit=None):
        """`hit` is an invisible area that reacts instead of the text alone."""
        def enter(_):
            self.cv.itemconfig(item, fill=FG)
            self.cv.itemconfig(self._status_id, text=hint)
            self.cv.configure(cursor="hand2")

        def leave(_):
            self.cv.itemconfig(item, fill=color)
            self.cv.itemconfig(self._status_id, text=self._status)
            self.cv.configure(cursor="")
        target = hit or item
        self.cv.tag_bind(target, "<Enter>", enter)
        self.cv.tag_bind(target, "<Leave>", leave)
        self.cv.tag_bind(target, "<ButtonRelease-1>", lambda e: (self.cv.configure(cursor=""), command()))

    def _button(self, cx, cy, icon, hint, command, size):
        # An invisible square makes the target 24px, not just the glyph.
        tag = f"b{cx}"
        hit = self.cv.create_rectangle(*(self.px(v) for v in (cx - 12, cy - 12, cx + 12, cy + 12)),
                                       fill=BG, outline="", tags=tag)
        glyph = self.text(cx, cy, icon, size, FG2, "center", ICONS, tags=tag)

        def hover(on):
            self.cv.itemconfig(hit, fill=CARD if on else BG)
            self.cv.itemconfig(glyph, fill=FG if on else FG2)
            self.cv.itemconfig(self._status_id, text=hint if on else self._status)
            self.cv.configure(cursor="hand2" if on else "")
        self.cv.tag_bind(tag, "<Enter>", lambda e: hover(True))
        self.cv.tag_bind(tag, "<Leave>", lambda e: hover(False))
        self.cv.tag_bind(tag, "<ButtonRelease-1>", lambda e: (hover(False), command()))

    def _chips(self, v: View, shapes):
        x = 14 + self.measure("Claude Usage", 13, BOLD) + 9
        for i, name in enumerate(v.plans[:3]):
            w = self.measure(name, 11, BOLD) + 14
            if x + w > PANEL_W - 104:
                break
            on = i == v.active
            shapes.append(("box", x, 13, w, 18, 9, CARD if on else BG))
            item = self.text(x + w / 2, 21.5, name, 11, ACCENT if on else FG2, "center", BOLD)
            if len(v.plans) > 1 and not on:
                self._clickable(item, f"Show the {name} account", lambda i=i: self.do["select"](i), FG2)
            x += w + 4

    def _limit_card(self, lim, v: View, y, shapes) -> float:
        M, W = 10, PANEL_W
        x, right = M + 12, W - M - 12
        color = level_color(lim.pct, v.snap)
        top = y
        self.text(x, y + 9, lim.label, 12, FG2)
        self.text(right, y + 7, f"{lim.pct:.0f}%", 15, color if lim.pct >= v.snap.warning else FG, "ne", BOLD)
        shapes.append(("bar", x, y + 32, right - x, 6, lim.pct, color))
        y += 45
        if lim.resets_at:
            self.text(x, y, f"Resets in {core.time_until(lim.resets_at, v.now)}", 11, FG2)
            self.text(right, y, core.clock(lim.resets_at, v.now), 11, FG2, "ne")
        else:
            self.text(x, y, "Starts with your next message", 11, FG2)
        y += 17
        if lim.key in v.etas:
            self.runs(x, y, [("At this pace, you'll hit the limit by ", FONT, AMBER),
                             (core.clock(v.etas[lim.key], v.now), BOLD, AMBER)])
            y += 17
        if lim.key == "week" and v.snap.breakdown:
            y = self._breakdown(v.snap.breakdown, x, y + 1, right - x)
        y += 8
        shapes.insert(0, ("card", M, top, W - 2 * M, y - top))
        return y + 8

    def _breakdown(self, items, x, y, width) -> float:
        """Claude Code 51%  |  Chats 9%  |  Cowork 3%, spread over the whole line."""
        cells = [(f"{name} ", f"{pct:.0f}%") for name, pct in items]
        sizes = [self.measure(a) + self.measure(b, family=BOLD) for a, b in cells]
        per_row = next((n for n in range(len(cells), 1, -1) if all(
            sum(sizes[i:i + n]) + 14 * (len(sizes[i:i + n]) - 1) <= width for i in range(0, len(cells), n))), 1)
        for i in range(0, len(cells), per_row):
            row, w = cells[i:i + per_row], sizes[i:i + per_row]
            gap = (width - sum(w)) / (len(row) - 1) if len(row) > 1 else 0
            at = x
            for j, (name, pct) in enumerate(row):
                if j:
                    self.text(at - gap / 2, y, "|", 11, DIVIDER, "n")
                self.runs(at, y, [(name, FONT, FG2), (pct, BOLD, FG)])
                at += w[j] + gap
            y += 17
        return y

    def _credits_card(self, v: View, y, shapes) -> float:
        M, W, c = 10, PANEL_W, v.snap.credits
        x, right, top = M + 12, W - M - 12, y
        self.text(x, y + 9, "Extra credits", 12, FG2)
        if not c.enabled:
            self.text(right, y + 9, f"Off \u00b7 {c.balance} left" if c.balance else "Off", 12, FG2, "ne")
            y += 34
        else:
            value = c.used or "On"
            if c.limit:
                value += f" of {c.limit}"
            self.text(right, y + 8, value, 13, FG, "ne", BOLD)
            y += 34
            if c.pct is not None:
                shapes.append(("bar", x, y - 2, right - x, 6, c.pct, level_color(c.pct, v.snap)))
                y += 11
            note = "No spending cap" if c.used and not c.limit else ""
            if c.balance:
                note = f"Balance {c.balance}" + (f" \u00b7 {note.lower()}" if note else "")
            if note:
                self.text(x, y, note, 11, FG2)
                y += 17
            y += 6
        shapes.insert(0, ("card", M, top, W - 2 * M, y - top))
        return y + 8

    def _donate_card(self, y, shapes) -> float:
        M, W = 10, PANEL_W
        x, right = M + 12, W - M - 12
        shapes.append(("card", M, y, W - 2 * M, 42))
        self.runs(x, y + 13, [("Loved it? Show support ", FONT, FG2), ("\u2764", "Segoe UI Symbol", RED)])
        for name, hint, action in (("Ko-fi", "Donate on Ko-fi", "kofi"), ("Razorpay", "Donate with Razorpay", "razorpay")):
            w = self.measure(name, 11, BOLD) + 18
            left = right - w
            shapes.append(("box", left, y + 9, w, 24, 12, CARD, DIVIDER))       # outline only
            label = self.text(left + w / 2, y + 20.5, name, 11, ACCENT, "center", BOLD)
            hit = self.cv.create_rectangle(*(self.px(q) for q in (left, y + 9, right, y + 33)), fill="", outline="")
            self._clickable(label, hint, self.do[action], ACCENT, hit)
            right = left - 6
        return y + 50

    def _connect_card(self, y, shapes) -> float:
        M, W = 10, PANEL_W
        shapes.append(("card", M, y, W - 2 * M, 112))
        self.text(M + 12, y + 11, "Connect your Claude account", 13, FG, family=BOLD)
        self.text(M + 12, y + 32, "Open claude.ai in a browser that has the extension, "
                  "or set it up here.", 11, FG2, width=self.px(W - 2 * M - 24))
        bx, by, bw, bh = M + 12, y + 74, 92, 26
        shapes.append(("box", bx, by, bw, bh, bh / 2, ACCENT))
        self.cv.create_rectangle(*(self.px(q) for q in (bx + 10, by + 2, bx + bw - 10, by + bh - 2)),
                                 fill=ACCENT, outline="", tags="connect")
        self.text(bx + bw / 2, by + bh / 2, "Set up", 12, "#1f1e1d", "center", BOLD, tags="connect")
        self.cv.tag_bind("connect", "<Enter>", lambda e: self.cv.configure(cursor="hand2"))
        self.cv.tag_bind("connect", "<Leave>", lambda e: self.cv.configure(cursor=""))
        self.cv.tag_bind("connect", "<ButtonRelease-1>", lambda e: self.do["connect"]())
        return y + 120


# ── Insights drawer ──────────────────────────────────────────────────────────

class Tip(_Window):
    """Details of one bar, floating above its column so the mouse never touches it."""
    PAD = 11

    def __init__(self, root, s):
        super().__init__(root, s)
        self.bar = None             # the bar it belongs to

    def show_at(self, bar, title: str, rows: list, cx: int, top: int, bottom: int):
        """rows: (label, value). cx, top, bottom: the column of the bar on the screen."""
        self.bar = bar
        self.cv.delete("all")
        P, gap = self.PAD, 16
        w = 2 * P + max([self.measure(title, 12, BOLD)] + [
            self.measure(a) + (gap + self.measure(b, family=BOLD) if b else 0) for a, b in rows])
        self.text(P, 8, title, 12, FG, family=BOLD)
        y = 28
        for label, value in rows:
            self.text(P, y, label, 11, FG2)
            self.text(w - P, y, value, 11, FG, "ne", BOLD)
            y += 17
        p = Paint(w, y + 6, self.S, 10)
        p.rrect(0, 0, w, y + 6, 10, TRACK, DIVIDER)
        self.photo = ImageTk.PhotoImage(p.keyed(), master=self.win)
        self.cv.tag_lower(self.cv.create_image(0, 0, anchor="nw", image=self.photo))
        self.w, self.h = p.size
        left, area_top, right, _ = work_area(cx, top)
        x = max(left, min(cx - self.w // 2, right - self.w))
        above = top - self.h - self.px(6)
        self.win.geometry(f"{self.w}x{self.h}+{x}+{above if above >= area_top else bottom + self.px(6)}")
        if self.visible:
            self.win.update_idletasks()     # move and redraw in one go
        else:
            self.show()

    def leave(self):
        """Hide, unless the mouse moves straight on to another bar."""
        self.bar = None
        self.win.after(60, lambda: self.bar or self.hide())

    def hide(self):
        self.bar = None
        super().hide()


class Drawer(_Window):
    """Slides out of the panel's right side."""
    SECONDS = 0.18

    def __init__(self, root, s):
        super().__init__(root, s)
        self.tip = Tip(root, s)
        self.opened = False
        self.shifted = 0            # how far the panel moved left to make room
        self.moving = False

    # ── Position ─────────────────────────────────────────────────────────────

    def _place(self, panel: tuple, part: float = 1.0):
        """`part` of the drawer is out. Its right edge leads, like a real drawer."""
        x, y, w, h = panel
        area = work_area(x + w // 2, y + h // 2)
        width = max(1, round(self.w * part))
        top = y + h - self.h                                # bottoms line up
        if top < area[1]:
            top = max(area[1], min(y, area[3] - self.h))
        self.cv.place(x=width - self.w, y=0, width=self.w, height=self.h)
        self.win.geometry(f"{width}x{self.h}+{x + w + self.px(GAP)}+{top}")

    def hide(self):
        self.tip.hide()
        super().hide()

    def follow(self, panel: tuple):
        if self.visible and not self.moving:
            self._place(panel)

    def appear(self, panel: Panel):
        """Show it at once, without sliding."""
        x, y, w, h = panel.rect()
        self._make_room(panel, x)
        self._place(panel.rect())
        super().show()
        keep_on_top(self.win, below=panel.win)

    def _make_room(self, panel, x) -> int:
        left, _, right, _ = work_area(x + panel.w // 2, panel.win.winfo_y() + panel.h // 2)
        target = max(left, min(x, right - panel.w - self.px(GAP) - self.w))
        self.shifted = x - target
        panel.win.geometry(f"+{target}+{panel.win.winfo_y()}")
        panel.win.update_idletasks()
        return target

    def slide(self, panel: Panel):
        """Move to the state in `opened`. Draw both windows before: drawing takes longer than the slide."""
        self.tip.hide()
        x, y, w, h = panel.rect()
        if self.opened:
            left, _, right, _ = work_area(x + w // 2, y + h // 2)
            end = max(left, min(x, right - w - self.px(GAP) - self.w))
            self.shifted = x - end
        else:
            end, self.shifted = x + self.shifted, 0
        self._place((x, y, w, h), 0.0 if self.opened else 1.0)
        super().show()
        keep_on_top(self.win, below=panel.win)
        self.moving, began = True, time.perf_counter()
        length = self.SECONDS if animations_enabled() else 0

        def step():
            t = min(1.0, (time.perf_counter() - began) / length) if length else 1.0
            if not panel.visible:
                t = 1.0
            eased = 1 - (1 - t) ** 3
            at = round(x + (end - x) * eased)
            top = panel.win.winfo_y()
            panel.win.geometry(f"+{at}+{top}")
            self._place((at, top, panel.w, panel.h), eased if self.opened else 1 - eased)
            if t < 1:
                self.win.after(10, step)
                return
            self.moving = False
            if not self.opened:
                self.hide()
        step()

    # ── Content ──────────────────────────────────────────────────────────────

    def render(self, v: View):
        if v.insights is None or self.moving:
            return
        self.cv.delete("all")
        W, M, i = DRAWER_W, 10, v.insights
        shapes, y = [], 44
        self.text(14, 13, "Insights", 13, FG, family=BOLD)

        y = self._pace_card(i, v, y, shapes)
        known = [u for _, u in i.days if u is not None]
        average = sum(known) / len(known) if known else 0
        y = self._chart(y, shapes, "Weekly limit used per day", i.days, lambda u: f"{u:.0f}%",
                        f"Daily avg {average:.0f}%", lambda d, u: self._week_rows(u), "",
                        "" if any(known) else "Fills in while the widget runs")
        if i.code_days:
            y = self._chart(y, shapes, "Claude Code on this PC", i.code_days,
                            lambda n: insights.short_number(n) + " tokens",
                            f"Total {insights.short_number(sum(n for _, n in i.code_days))} tokens",
                            lambda d, n: self._code_rows(n, *i.code_detail.get(d, (0, []))), self._models(i.code_models))
        elif i.scanning:
            shapes.append(("card", M, y, W - 2 * M, 40))
            self.text(M + 12, y + 20, "Reading Claude Code logs\u2026", 11, FG2, "w")
            y += 48
        self.backdrop(shapes, W, y + 2)
        self.cv.place(x=0, y=0, width=self.w, height=self.h)

    @staticmethod
    def _models(models) -> list:
        total = sum(t for _, t in models)
        return [(name, f"{100 * t / total:.0f}%") for name, t in models[:3] if t / total >= .005]

    @staticmethod
    def _week_rows(used) -> list:
        if used is None:
            return [("Not recorded, the widget was not running", "")]
        return [("Of the weekly limit", f"{used:.0f}%")]

    @staticmethod
    def _code_rows(tokens, replies, models) -> list:
        if not tokens:
            return [("No Claude Code use", "")]
        rows = [("Tokens", insights.short_number(tokens)), ("Replies", f"{replies:,}")]
        for name, n in models[:4]:
            share = 100 * n / tokens
            rows.append((name, f"{insights.short_number(n)} \u00b7 " + (f"{share:.0f}%" if share >= 1 else "<1%")))
        return rows

    def _pace_card(self, i, v, y, shapes) -> float:
        M, W, top = 10, DRAWER_W, y
        x, right = M + 12, W - M - 12
        self.text(x, y + 9, "Weekly pace", 12, FG2)
        if i.week_pct is None or i.week_gone is None:
            self.text(x, y + 28, "Starts with your next message", 11, FG2)
            y += 50
        else:
            ahead = i.week_pct - i.week_gone
            word, color = ("On pace", GREEN) if abs(ahead) < 3 else \
                (f"{ahead:.0f}% over pace", AMBER) if ahead > 0 else (f"{-ahead:.0f}% under pace", GREEN)
            self.text(right, y + 8, word, 13, color, "ne", BOLD)
            shapes.append(("bar", x, y + 32, right - x, 6, i.week_pct, level_color(i.week_pct, v.snap)))
            mark = x + (right - x) * min(100, i.week_gone) / 100
            shapes.append(("box", mark - 2.5, y + 28, 5, 14, 2.5, CARD))        # a gap around the marker
            shapes.append(("box", mark - 1, y + 29, 2, 12, 1, FG))
            self.runs(x, y + 46, [(f"{i.week_pct:.0f}%", BOLD, FG), (" used, ", FONT, FG2),
                                  (f"{i.week_gone:.0f}%", BOLD, FG), (" of the week gone", FONT, FG2)])
            y += 63
        if i.session_rate is not None:
            self.runs(x, y, [("Session speed ", FONT, FG2), (f"{i.session_rate:.0f}%", BOLD, FG), (" per hour", FONT, FG2)])
            y += 17
        y += 8
        shapes.insert(0, ("card", M, top, W - 2 * M, y - top))
        return y + 8

    def _chart(self, y, shapes, title, days, fmt, summary, detail, notes, empty="") -> float:
        """Seven bars, with today on the left and `summary` on the right above them. Pointing at one shows detail(day, value) above it."""
        M, W, H, top = 10, DRAWER_W, 44, y
        x, right = M + 12, W - M - 12
        self.text(x, y + 9, title, 12, FG2)
        y += 32
        if empty:
            self.text(x, y - 3, empty, 11, FG2)
            y += 20
        else:
            today = "Today " + fmt(days[-1][1] or 0)
            if self.measure(today, 13, BOLD) + 10 + self.measure(summary) > right - x:
                today = today.removesuffix(" tokens")       # the summary says it too
            self.text(x, y - 5, today, 13, FG, family=BOLD)
            self.text(right, y - 3, summary, 11, FG2, "ne")
            y += 20
            peak = max((n or 0) for _, n in days) or 1
            step = (right - x) / len(days)
            for n, (day, value) in enumerate(days):
                left, h = x + n * step, max(2, H * (value or 0) / peak)
                shapes.append(("box", left + 4, y + H - h, step - 8, h, min(4, h / 2), ACCENT if value else TRACK,
                               None, (True, True, False, False)))        # flat on the baseline
                name = f"{day:%a}"
                color = FG if n == len(days) - 1 else FG2
                label = self.text(left + step / 2, y + H + 5, name, 10, color, "n")
                hit = self.cv.create_rectangle(*(self.px(q) for q in (left, y - 4, left + step, y + H + 20)),
                                               fill="", outline="")
                self._hover((title, day), hit, label, color, detail(day, value), left + step / 2, y - 4, y + H + 20)
            y += H + 24
            for name, share in notes:
                self.text(x, y, name, 11, FG2)
                self.text(right, y, share, 11, FG, "ne", BOLD)
                y += 17
            if notes:
                self.text(x, y, "Cached re-reads are not counted", 10, FG2)
                y += 15
        y += 6
        shapes.insert(0, ("card", M, top, W - 2 * M, y - top))
        return y + 8

    def _hover(self, bar, hit, label, color, rows, cx, top, bottom):
        def enter(_=None):
            if self.moving:
                return
            self.cv.itemconfig(label, fill=ACCENT)
            x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
            day = bar[1]
            self.tip.show_at(bar, f"{day:%A}, {day.day} {day:%b}", rows,
                             x + self.px(cx), y + self.px(top), y + self.px(bottom))

        def leave(_):
            self.cv.itemconfig(label, fill=color)
            self.tip.leave()
        self.cv.tag_bind(hit, "<Enter>", enter)
        self.cv.tag_bind(hit, "<Leave>", leave)
        if self.tip.bar == bar:             # redrawn with new numbers under the mouse
            enter()


# ── Tray icon ────────────────────────────────────────────────────────────────

def tray_image(pct: float | None, color: str) -> Image.Image:
    size, q = 64, 4
    img = Image.new("RGBA", (size * q, size * q), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box, width = [2 * q, 2 * q, (size - 2) * q, (size - 2) * q], 9 * q
    d.ellipse(box, fill=BG, outline=TRACK, width=width)
    if pct:
        d.arc(box, -90, -90 + 3.6 * min(pct, 100), fill=color, width=width)
    text = "\u2013" if pct is None else f"{pct:.0f}"
    try:
        fnt = ImageFont.truetype("segoeuib.ttf", (22 if len(text) > 2 else 30) * q)
        d.text((size * q / 2, size * q / 2), text, fill=FG, font=fnt, anchor="mm")
    except OSError:
        pass                                    # the ring alone still works
    return img.resize((size, size), Image.LANCZOS)


# ── Setup window ─────────────────────────────────────────────────────────────

def setup_dialog(root, s: float, org: str, on_store, on_claude, on_firefox, on_save):
    """on_firefox() and on_save(key, org) return an error message, or '' on success."""
    px = lambda v: round(v * s)
    fnt = lambda n, f=FONT: (f, -px(n))
    win = tk.Toplevel(root)
    win.title("Connect Claude account")
    win.configure(bg=BG, padx=px(20), pady=px(16))
    win.resizable(False, False)
    win.wm_attributes("-topmost", True)

    def label(text, size=12, color=FG2, family=FONT, pady=(0, 0)):
        w = tk.Label(win, text=text, bg=BG, fg=color, font=fnt(size, family), justify="left",
                     anchor="w", wraplength=px(380))
        w.pack(fill="x", pady=tuple(px(p) for p in pady))
        return w

    def button(parent, text, command, primary=False):
        b = tk.Button(parent, text=text, command=command, font=fnt(12, BOLD), relief="flat", bd=0,
                      padx=px(12), pady=px(5), cursor="hand2", bg=ACCENT if primary else CARD,
                      fg="#1f1e1d" if primary else FG, activebackground=TRACK, activeforeground=FG)
        b.pack(side="left", padx=(0, px(8)))
        return b

    def row(pady):
        f = tk.Frame(win, bg=BG)
        f.pack(fill="x", pady=tuple(px(p) for p in pady))
        return f

    label("Chrome, Edge or Brave", 14, FG, BOLD)
    label("Add the extension, then open claude.ai. The widget connects by itself.", pady=(2, 8))
    r = row((0, 14))
    button(r, "1. Get the extension", on_store, True)
    button(r, "2. Open claude.ai", on_claude)

    msg = tk.StringVar()

    def finish(error):
        if error:
            msg.set(error)
        else:
            win.destroy()

    label("Firefox", 14, FG, BOLD)
    label("Sign in to claude.ai in Firefox first.", pady=(2, 8))
    button(row((0, 14)), "Connect from Firefox", lambda: finish(on_firefox()))

    label("By hand", 14, FG, BOLD)
    label("On claude.ai press F12, then Application > Cookies.", pady=(2, 6))
    entries = []
    for name, value, show in (("lastActiveOrg", org, ""), ("sessionKey", "", "\u2022")):
        label(name, 11, pady=(4, 2))
        e = tk.Entry(win, bg=CARD, fg=FG, insertbackground=FG, relief="flat", font=fnt(12), show=show)
        e.insert(0, value)
        e.pack(fill="x", ipady=px(4))
        entries.append(e)
    button(row((10, 6)), "Save", lambda: finish(on_save(entries[1].get().strip(), entries[0].get().strip())))
    tk.Label(win, textvariable=msg, bg=BG, fg=AMBER, font=fnt(11), anchor="w", justify="left",
             wraplength=px(380)).pack(fill="x")
    win.update_idletasks()
    win.geometry(f"+{(win.winfo_screenwidth() - win.winfo_reqwidth()) // 2}"
                 f"+{(win.winfo_screenheight() - win.winfo_reqheight()) // 3}")
    win.lift()
    return win
