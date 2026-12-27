"""
DBFarmer - look and feel, and the overlay shown while the bot runs.
Tk only accepts calls from the main thread, so the bot runs in its own thread and the
overlay reads its status ten times a second.
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser

from PIL import Image, ImageDraw, ImageTk

from bot import STEPS, fmt_time
from common import AUTHOR, AUTHOR_URL, VERSION

logger = logging.getLogger("DBFarmer")

# ─────────────────────────────────────────────────────────────
#  THEME
# ─────────────────────────────────────────────────────────────

INK    = "#15121C"      # window
PANEL  = "#1E1A28"      # title bar, footer
WELL   = "#0E0C13"      # picture area
LINE   = "#322B42"
EDGE   = "#4A4060"
PICKED = "#2C2440"
TEXT   = "#F1EDF7"
MUTED  = "#A79DB8"
VIOLET = "#7C5BD6"
LINK   = "#B69BFF"
ORANGE = "#FFAE1F"      # same orange as the buttons the bot presses
ON_ORANGE = "#1B1408"
GREEN  = "#5FD39A"
RED    = "#FF8A8A"

STATE_COLOR = {"running": GREEN, "starting": MUTED, "paused": ORANGE, "trouble": RED, "stopped": MUTED}


class Theme:
    """Fonts and sizes, in real pixels at the Windows display scale."""

    HEAD = ("Bahnschrift", "Barlow Semi Condensed", "Segoe UI", "Roboto", "DejaVu Sans")
    BODY = ("Segoe UI", "Barlow", "Roboto", "DejaVu Sans")

    def __init__(self, root: tk.Misc):
        self.k = max(1.0, root.winfo_fpixels("1i") / 96)
        have = {f.lower() for f in tkfont.families(root)}
        self._head = next((f for f in self.HEAD if f.lower() in have), "TkDefaultFont")
        self._body = next((f for f in self.BODY if f.lower() in have), "TkDefaultFont")
        self._cache, self._root = {}, root

    def px(self, n: float) -> int:
        return round(n * self.k)

    def head(self, size: int):
        return self._font(self._head, size, "bold")

    def body(self, size: int = 13, bold: bool = False):
        return self._font(self._body, size, "bold" if bold else "normal")

    def _font(self, family, size, weight):
        slot = (family, size, weight)
        if slot not in self._cache:
            self._cache[slot] = tkfont.Font(self._root, family=family, size=-self.px(size), weight=weight)
        return self._cache[slot]


BOLT = ((8.5, 0), (0, 10.5), (5.5, 10.5), (4, 18), (14, 6.8), (8, 6.8))


def bolt_image(height: int, bg: str) -> ImageTk.PhotoImage:
    """The DBFarmer mark, drawn four times larger then reduced for smooth edges."""
    s = height * 4 / 18
    img = Image.new("RGB", (round(14 * s), height * 4), bg)
    ImageDraw.Draw(img).polygon([(x * s, y * s) for x, y in BOLT], fill=ORANGE)
    return ImageTk.PhotoImage(img.resize((max(1, img.width // 4), height), Image.LANCZOS))


def dot_image(size: int, color: str, bg: str) -> ImageTk.PhotoImage:
    img = Image.new("RGB", (size * 4, size * 4), bg)
    ImageDraw.Draw(img).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=color)
    return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))


def app_icon(size: int = 64) -> ImageTk.PhotoImage:
    img = Image.new("RGBA", (size * 4, size * 4), INK)
    s = size * 4 * 0.72 / 18
    dx, dy = (size * 4 - 14 * s) / 2, (size * 4 - 18 * s) / 2
    ImageDraw.Draw(img).polygon([(dx + x * s, dy + y * s) for x, y in BOLT], fill=ORANGE)
    return ImageTk.PhotoImage(img.resize((size, size), Image.LANCZOS))


def button(parent, theme: Theme, text: str, command, kind: str = "line", size: int = 16, **pack) -> tk.Button:
    """kind: main (orange), go (violet), line (outlined), flat, danger."""
    fill, ink, over = {
        "main":   (ORANGE, ON_ORANGE, "#FFC04F"),
        "go":     (VIOLET, "#FFFFFF", "#8E6FE3"),
        "line":   (parent["bg"], TEXT, PICKED),
        "flat":   (parent["bg"], MUTED, PICKED),
        "danger": (parent["bg"], RED, PICKED),
    }[kind]
    # Tk has no colored border for buttons: a frame one pixel larger draws it
    box = tk.Frame(parent, bg=EDGE if kind == "line" else fill)
    b = tk.Button(box, text=text, command=command, bg=fill, fg=ink, activebackground=over, activeforeground=ink,
                  disabledforeground=EDGE, font=theme.head(size), relief="flat", bd=0, cursor="hand2",
                  highlightthickness=1, highlightbackground=fill, highlightcolor=TEXT,
                  padx=theme.px(12), pady=theme.px(6))
    b.pack(fill="both", expand=True, padx=1 if kind == "line" else 0, pady=1 if kind == "line" else 0)
    b.bind("<Enter>", lambda e: b["state"] != "disabled" and b.config(bg=over))
    b.bind("<Leave>", lambda e: b.config(bg=fill))
    b.box = box
    if pack:
        box.pack(**pack)
    return b


def link(parent, theme: Theme, text: str, url: str, size: int = 12) -> tk.Label:
    label = tk.Label(parent, text=text, fg=LINK, bg=parent["bg"], font=theme.body(size, bold=True), cursor="hand2")
    label.bind("<Button-1>", lambda e: webbrowser.open(url))
    label.bind("<Enter>", lambda e: label.config(fg="#D3C3FF"))
    label.bind("<Leave>", lambda e: label.config(fg=LINK))
    return label


def shorten(text: str, font, width: int) -> str:
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


# ─────────────────────────────────────────────────────────────
#  PAUSE KEY  (works while BlueStacks has the focus)
# ─────────────────────────────────────────────────────────────

class HotKey:
    """Reads a function key through Windows, without installing anything."""

    def __init__(self, name: str):
        self.name, self._code, self._down = "", None, False
        name = str(name or "").strip().upper()
        if sys.platform == "win32" and name[:1] == "F" and name[1:].isdigit() and 1 <= int(name[1:]) <= 12:
            self.name, self._code = name, 0x6F + int(name[1:])

    def pressed(self) -> bool:
        """True once per key press."""
        if self._code is None:
            return False
        down = bool(ctypes.windll.user32.GetAsyncKeyState(self._code) & 0x8000)
        hit, self._down = down and not self._down, down
        return hit


# ─────────────────────────────────────────────────────────────
#  OVERLAY
# ─────────────────────────────────────────────────────────────

class Overlay:

    WIDTH, HEIGHT = 360, 540
    LINES = 8

    def __init__(self, make_bot, pause_key: str = "F8"):
        self._make_bot = make_bot
        self.bot = self._thread = None
        self._closing = False
        self.hotkey = HotKey(pause_key)

        self.root = root = tk.Tk()
        root.withdraw()
        root.title("DBFarmer")
        root.configure(bg=LINE)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        self.t = Theme(root)
        self._icon = app_icon()
        root.iconphoto(True, self._icon)

        self.full = tk.Frame(root, bg=INK)
        self.mini = tk.Frame(root, bg=PANEL)
        self._build_full()
        self._build_mini()
        self._compact = False
        self._layout()
        root.geometry(f"+{self.t.px(12)}+{self.t.px(12)}")
        root.deiconify()

    # ── Building ───────────────────────────────────────────────

    def _build_full(self):
        t, f = self.t, self.full
        pad = t.px(16)

        bar = tk.Frame(f, bg=PANEL, height=t.px(40))
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self._bolt = bolt_image(t.px(18), PANEL)
        mark = tk.Label(bar, image=self._bolt, bg=PANEL)
        mark.pack(side="left", padx=(t.px(14), t.px(8)))
        name = tk.Label(bar, text="DBFarmer", fg=TEXT, bg=PANEL, font=t.head(16))
        name.pack(side="left")
        ver = tk.Label(bar, text=VERSION, fg=MUTED, bg=PANEL, font=t.body(12))
        ver.pack(side="left", padx=t.px(8))
        for text, action in (("×", self.close), ("–", self.toggle_compact)):
            b = button(bar, t, text, action, "flat", 17, side="right", fill="y")
            b.config(padx=t.px(9), pady=0)
        for w in (bar, mark, name, ver):
            self._draggable(w)

        top = tk.Frame(f, bg=INK)
        top.pack(fill="x", padx=pad, pady=(t.px(16), 0))
        self._dots = {(state, bg): dot_image(t.px(10), color, bg) for state, color in STATE_COLOR.items() for bg in (INK, PANEL)}
        self.dot = tk.Label(top, bg=INK, bd=0)
        self.dot.pack(side="left", padx=(0, t.px(9)))
        self.timer = tk.Label(top, fg=ORANGE, bg=INK, font=t.head(20))
        self.timer.pack(side="right")
        self.title = tk.Label(top, fg=TEXT, bg=INK, font=t.head(23), anchor="w")
        self.title.pack(side="left", fill="x")
        self.detail = tk.Label(f, fg=MUTED, bg=INK, font=t.body(13), anchor="w")
        self.detail.pack(fill="x", padx=(pad + t.px(19), pad), pady=(t.px(2), 0))

        # The six steps of a battle, slanted like the game's buttons
        w, gap, slant, h = t.px(328), t.px(3), t.px(4), t.px(11)
        self.steps = tk.Canvas(f, width=w, height=h + t.px(22), bg=INK, highlightthickness=0)
        self.steps.pack(padx=pad, pady=(t.px(14), 0))
        cell, self.step_ids = w / len(STEPS), []
        for i, label in enumerate(STEPS):
            x0, x1 = i * cell, (i + 1) * cell - gap
            shape = self.steps.create_polygon(x0 + slant, 0, x1, 0, x1 - slant, h, x0, h, outline="")
            word = self.steps.create_text(x0, h + t.px(5), text=label, anchor="nw", font=t.body(11))
            self.step_ids.append((shape, word))

        tk.Frame(f, bg=LINE, height=1).pack(fill="x", padx=pad, pady=(t.px(12), 0))
        stats = tk.Frame(f, bg=INK)
        stats.pack(fill="x", padx=pad, pady=t.px(9))
        self.numbers = {}
        for i, (key, label) in enumerate((("battles", "Battles"), ("cutscenes", "Cutscenes"),
                                          ("per_hour", "Per hour"), ("recoveries", "Recoveries"))):
            stats.columnconfigure(i, weight=1, uniform="stats")
            number = tk.Label(stats, fg=TEXT, bg=INK, font=t.head(26), anchor="w", padx=0, pady=0)
            number.grid(row=0, column=i, sticky="ew")
            tk.Label(stats, text=label, fg=MUTED, bg=INK, font=t.body(12), anchor="w", padx=0).grid(row=1, column=i, sticky="ew")
            self.numbers[key] = number
        tk.Frame(f, bg=LINE, height=1).pack(fill="x", padx=pad)

        foot = tk.Frame(f, bg=PANEL, height=t.px(34))
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        tk.Label(foot, text=f"Made by {AUTHOR}", fg=MUTED, bg=PANEL, font=t.body(12)).pack(side="left", padx=(pad, 0))
        link(foot, t, AUTHOR_URL.replace("https://", ""), AUTHOR_URL).pack(side="right", padx=(0, pad))

        actions = tk.Frame(f, bg=INK)
        actions.pack(side="bottom", fill="x", padx=pad, pady=(0, t.px(12)))
        actions.columnconfigure(0, weight=2, uniform="a")
        actions.columnconfigure(1, weight=1, uniform="a")
        actions.rowconfigure(0, minsize=t.px(42))
        self.main_button = button(actions, t, "Pause", self._main_action, "main")
        self.main_button.box.grid(row=0, column=0, sticky="nsew", padx=(0, t.px(8)))
        self.stop_button = button(actions, t, "Stop", self._stop_action, "line")
        self.stop_button.box.grid(row=0, column=1, sticky="nsew")

        self.log = tk.Canvas(f, bg=INK, highlightthickness=0)
        self.log.pack(fill="both", expand=True, padx=pad, pady=(t.px(10), t.px(6)))

    def _build_mini(self):
        t, f = self.t, self.mini
        self.mini_dot = tk.Label(f, bg=PANEL, bd=0)
        self.mini_dot.pack(side="left", padx=(t.px(14), t.px(10)))
        for text, action, kind in (("Expand", self.toggle_compact, "flat"), ("Pause", self._main_action, "flat")):
            b = button(f, t, text, action, kind, 15, side="right", fill="y")
            if text == "Pause":
                b.config(fg=ORANGE, activeforeground=ORANGE)
                self.mini_button = b
        words = tk.Frame(f, bg=PANEL)
        words.pack(side="left", fill="x", expand=True)
        self.mini_title = tk.Label(words, fg=TEXT, bg=PANEL, font=t.head(16), anchor="w", pady=0)
        self.mini_title.pack(fill="x")
        self.mini_count = tk.Label(words, fg=MUTED, bg=PANEL, font=t.body(12), anchor="w", pady=0)
        self.mini_count.pack(fill="x")
        for w in (f, words, self.mini_title, self.mini_count, self.mini_dot):
            self._draggable(w)

    def _draggable(self, widget):
        def press(e):
            self._grab = (e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y())

        def move(e):
            self.root.geometry(f"+{e.x_root - self._grab[0]}+{e.y_root - self._grab[1]}")
        widget.bind("<ButtonPress-1>", press)
        widget.bind("<B1-Motion>", move)

    def _layout(self):
        shown, hidden = (self.mini, self.full) if self._compact else (self.full, self.mini)
        hidden.pack_forget()
        shown.pack(fill="both", expand=True, padx=1, pady=1)
        self.root.geometry(f"{self.t.px(self.WIDTH)}x{self.t.px(54 if self._compact else self.HEIGHT)}")

    # ── Actions ────────────────────────────────────────────────

    def toggle_compact(self):
        self._compact = not self._compact
        self._layout()

    def start(self):
        self.bot = self._make_bot()
        self._thread = threading.Thread(target=self.bot.run, name="bot", daemon=True)
        self._thread.start()

    def _finished(self) -> bool:
        return self.bot is None or not self._thread.is_alive()

    def _main_action(self):
        self.start() if self._finished() else self.bot.toggle_pause()

    def _stop_action(self):
        self.close() if self._finished() else self.bot.stop()

    def close(self):
        """Lets the bot finish its current click, then closes."""
        self._closing = True
        if self.bot:
            self.bot.stop()
        self._close_when_done(30)

    def _close_when_done(self, tries: int):
        if self._finished() or tries <= 0:
            self.root.destroy()
        else:
            self.root.after(100, self._close_when_done, tries - 1)

    # ── Refresh ────────────────────────────────────────────────

    def _poll_key(self):
        if self.hotkey.pressed() and not self._finished():
            self.bot.toggle_pause()
        self.root.after(40, self._poll_key)

    def refresh(self):
        if not self.bot:
            return
        d, t = self.bot.snapshot(), self.t
        finished = self._finished()
        state = "stopped" if finished else d["state"]
        paused = state == "paused"

        self.dot.config(image=self._dots[state, INK])
        self.mini_dot.config(image=self._dots[state, PANEL])
        timer = fmt_time(d["in_step"]) if state == "running" and d["in_step"] >= 1 else ""
        self.timer.config(text=timer)
        room = t.px(328 - 19) - (t.head(20).measure(timer) + t.px(10) if timer else 0)
        self.title.config(text=shorten(d["title"], t.head(23), room))
        detail = f"Ran for {fmt_time(d['active'])}" if finished else d["detail"]
        self.detail.config(text=shorten(detail, t.body(13), t.px(328 - 19)))

        for i, (shape, word) in enumerate(self.step_ids):
            now = d["step"]
            fill = LINE if now is None or i > now else (("#4B3A7D" if paused else VIOLET) if i < now
                                                        else ("#8A6426" if paused else ORANGE))
            self.steps.itemconfig(shape, fill=fill)
            self.steps.itemconfig(word, fill=ORANGE if i == now else MUTED)

        for key, label in self.numbers.items():
            label.config(text="–" if d[key] is None else str(d[key]))

        key = f" ({self.hotkey.name})" if self.hotkey.name else ""
        words = "Start again" if finished else ("Resume" if paused else "Pause") + key
        self.main_button.config(text=words)
        self.mini_button.config(text="Start" if finished else "Resume" if paused else "Pause")
        self.stop_button.config(text="Close" if finished else "Stop")
        self.mini_title.config(text=shorten(d["title"], t.head(16), t.px(160)))
        self.mini_count.config(text=f"{d['battles']} battles, {d['cutscenes']} cutscenes")

        self.log.delete("all")
        row, left, font = t.px(21), t.px(46), t.body(13)
        fits = max(1, self.log.winfo_height() // row)
        for i, (when, text) in enumerate(d["events"][-min(self.LINES, fits):]):
            self.log.create_text(0, i * row, text=when, anchor="nw", fill=MUTED, font=font)
            self.log.create_text(left, i * row, text=shorten(text, font, t.px(328) - left), anchor="nw", fill=TEXT, font=font)

    def _tick(self):
        try:
            self.refresh()
        except Exception:
            logger.exception("Overlay error")
        self.root.after(150, self._tick)

    def run(self):
        self.start()
        self._tick()
        self._poll_key()
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            if self.bot:
                self.bot.stop()
                self._thread.join(3)
