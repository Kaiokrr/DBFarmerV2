"""
DBFarmer - look and feel, and the overlay shown while the bot runs.
Tk only accepts calls from the main thread, so the bot runs in its own thread and the
overlay reads its status ten times a second.
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import ctypes
import logging
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser

import cv2
from PIL import Image, ImageDraw, ImageTk

from bot import STEPS, fmt_time, plural
import updater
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


def to_photo(bgr, max_w: int, max_h: int, grow: float = 1.6) -> ImageTk.PhotoImage:
    """A screenshot, resized to fit."""
    h, w = bgr.shape[:2]
    k = min(max_w / w, max_h / h, grow)
    size = (max(1, round(w * k)), max(1, round(h * k)))
    out = cv2.resize(bgr, size, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
    return ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB)))


def shorten(text: str, font, width: int) -> str:
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text.rstrip() + "…"


# ─────────────────────────────────────────────────────────────
#  BACKGROUND WORK
# ─────────────────────────────────────────────────────────────

class Background:
    """Runs slow work (network, files) in a thread and gives the result back to Tk."""

    def __init__(self, root: tk.Misc):
        self._root, self._queue = root, queue.Queue()
        self._poll()

    def run(self, work, done, progress=None):
        """work(say) runs in a thread, then done(result, error) and progress(text) run in Tk."""
        def job():
            try:
                result, error = work(lambda text: progress and self._queue.put((progress, (text,)))), None
            except Exception as e:
                if not isinstance(e, updater.UpdateError):
                    logger.exception("Update error")
                result, error = None, e
            self._queue.put((done, (result, error)))
        threading.Thread(target=job, daemon=True).start()

    def _poll(self):
        while True:
            try:
                call, values = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                call(*values)
            except tk.TclError:
                return                      # the window is closing
        self._root.after(80, self._poll)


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
    CHECK_FOR  = 6       # seconds the bot waits for GitHub before it starts
    ANSWER_FOR = 30      # seconds to answer before it starts without updating

    # Shown until the bot starts
    IDLE = {"state": "starting", "title": "Starting", "detail": "", "step": None, "battles": 0, "cutscenes": 0,
            "recoveries": 0, "per_hour": None, "in_step": 0, "active": 0, "events": []}

    def __init__(self, make_bot, pause_key: str = "F8", check_updates: bool = True):
        self._make_bot = make_bot
        self._check_updates = check_updates
        self._release = None            # newer version found on GitHub
        self._checking = self._offering = self._paused_for_offer = False
        self._deadline = None           # when to start without an answer
        self._farm_after = True         # False when the user had stopped the bot before updating
        self.updated = False            # True: main.py restarts the new version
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
        self.work = Background(root)
        self._build_full()
        self._build_summary()
        self._build_offer()
        self._build_mini()
        self._summary_shown = False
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
        self.update_button = button(bar, t, "", self._update_clicked, "flat", side="right", fill="y")
        self.update_button.config(font=t.body(12), pady=0, padx=t.px(6))
        self._label_update()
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

    def _build_summary(self):
        """Shown when a session ends, between the title bar and the footer."""
        t = self.t
        pad = t.px(16)
        f = self.sum = tk.Frame(self.full, bg=INK)
        tk.Label(f, text="Session summary", fg=TEXT, bg=INK, font=t.head(23), anchor="w").pack(fill="x", padx=pad, pady=(t.px(16), 0))
        self.sum_when = tk.Label(f, fg=MUTED, bg=INK, font=t.body(13), anchor="w")
        self.sum_when.pack(fill="x", padx=pad, pady=(t.px(2), t.px(12)))
        tk.Frame(f, bg=LINE, height=1).pack(fill="x", padx=pad)

        top = tk.Frame(f, bg=INK)
        top.pack(fill="x", padx=pad, pady=t.px(8))
        self.sum_stages = tk.Label(top, fg=ORANGE, bg=INK, font=t.head(52), padx=0, pady=0)
        self.sum_stages.pack(side="left", padx=(0, t.px(12)))
        words = tk.Frame(top, bg=INK)
        words.pack(side="left", fill="x")
        self.sum_word = tk.Label(words, fg=TEXT, bg=INK, font=t.head(17), anchor="w", pady=0)
        self.sum_word.pack(fill="x")
        self.sum_split = tk.Label(words, fg=MUTED, bg=INK, font=t.body(13), anchor="w", justify="left", pady=0)
        self.sum_split.pack(fill="x")
        tk.Frame(f, bg=LINE, height=1).pack(fill="x", padx=pad)

        table = tk.Frame(f, bg=INK)
        table.pack(fill="x", padx=pad, pady=(t.px(10), 0))
        table.columnconfigure(1, weight=1)
        tk.Label(table, text="Chrono Crystals", fg=TEXT, bg=INK, font=t.body(13), anchor="w", padx=0).grid(row=0, column=0, sticky="w")
        self.sum_crystals = tk.Label(table, bg=INK, anchor="e", padx=0)
        self.sum_crystals.grid(row=0, column=1, sticky="e")
        self.sum_crystal_note = tk.Label(table, fg=MUTED, bg=INK, font=t.body(12), anchor="w", justify="left",
                                         wraplength=t.px(326), padx=0)
        self.sum_crystal_note.grid(row=1, column=0, columnspan=2, sticky="w")
        self.sum_pictures = tk.Frame(table, bg=INK)
        self.sum_pictures.grid(row=2, column=0, columnspan=2, sticky="w")
        self.sum_values = {}
        for i, (key, label) in enumerate((("per_hour", "Stages per hour"), ("average", "Average battle"),
                                          ("defeats", "Defeats"), ("recoveries", "Recoveries"))):
            gap = (t.px(8) if i == 0 else t.px(2), t.px(1))
            tk.Label(table, text=label, fg=TEXT, bg=INK, font=t.body(13), padx=0).grid(row=3 + i, column=0, sticky="w", pady=gap)
            value = tk.Label(table, fg=TEXT, bg=INK, font=t.head(16), padx=0)
            value.grid(row=3 + i, column=1, sticky="e", pady=gap)
            self.sum_values[key] = value

        actions = tk.Frame(f, bg=INK)
        actions.pack(side="bottom", fill="x", padx=pad, pady=(0, t.px(12)))
        actions.columnconfigure(0, weight=2, uniform="a")
        actions.columnconfigure(1, weight=1, uniform="a")
        actions.rowconfigure(1, minsize=t.px(42))
        self.count_button = button(actions, t, "Count crystals", self._count_crystals, "line")
        self.again_button = button(actions, t, "Start again", self.start, "main")
        self.again_button.box.grid(row=1, column=0, sticky="nsew", padx=(0, t.px(8)))
        button(actions, t, "Close", self.close, "line").box.grid(row=1, column=1, sticky="nsew")

    def _build_offer(self):
        """The update page. It covers everything between the title bar and the footer."""
        t = self.t
        pad = t.px(16)
        f = self.offer = tk.Frame(self.full, bg=INK)
        self.offer_title = tk.Label(f, fg=TEXT, bg=INK, font=t.head(23), anchor="w")
        self.offer_title.pack(fill="x", padx=pad, pady=(t.px(16), 0))
        self.offer_text = tk.Label(f, fg=MUTED, bg=INK, font=t.body(13), anchor="w", justify="left", wraplength=t.px(328))
        self.offer_text.pack(fill="x", padx=pad, pady=(t.px(2), t.px(12)))
        tk.Frame(f, bg=LINE, height=1).pack(fill="x", padx=pad)

        actions = tk.Frame(f, bg=INK)
        actions.pack(side="bottom", fill="x", padx=pad, pady=(0, t.px(12)))
        actions.columnconfigure(0, weight=1, uniform="a")
        actions.columnconfigure(1, weight=1, uniform="a")
        actions.rowconfigure(0, minsize=t.px(42))
        self.yes_button = button(actions, t, "Update now", self._accept, "main")
        self.yes_button.box.grid(row=0, column=0, sticky="nsew", padx=(0, t.px(8)))
        self.later_button = button(actions, t, "Not now", self._decline, "line")
        self.later_button.box.grid(row=0, column=1, sticky="nsew")
        for b in (self.yes_button, self.later_button):
            b.config(disabledforeground=MUTED)
        self.offer_note = tk.Label(f, fg=MUTED, bg=INK, font=t.body(12), anchor="w", justify="left", wraplength=t.px(328))
        self.offer_note.pack(side="bottom", fill="x", padx=pad, pady=(t.px(8), t.px(10)))
        self.offer_link = tk.Label(f, text="Read the notes on GitHub", fg=LINK, bg=INK, font=t.body(12, bold=True),
                                   cursor="hand2", anchor="w")
        self.offer_link.bind("<Button-1>", self._read_notes)
        self.offer_link.pack(side="bottom", anchor="w", padx=pad)
        self.offer_lines = tk.Frame(f, bg=INK)
        self.offer_lines.pack_propagate(False)
        self.offer_lines.pack(fill="both", expand=True, padx=pad, pady=(t.px(10), 0))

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

    # ── Summary ────────────────────────────────────────────────

    def _show_summary(self, on: bool):
        if on == self._summary_shown:
            return
        self._summary_shown = on
        if not on:
            self.sum.place_forget()
            return
        s, t, note = self.bot.summary(), self.t, self.bot.snapshot()["detail"]
        self.sum_when.config(text=f"{s['from']} to {s['to']}, ran for {fmt_time(s['active'])}")
        self.sum_stages.config(text=str(s["stages"]))
        self.sum_word.config(text="story stage done" if s["stages"] == 1 else "story stages done")
        self.sum_split.config(text=f"{plural(s['battles'], 'battle')} won, {plural(s['cutscenes'], 'cutscene')}")
        self.sum_values["per_hour"].config(text=str(s["per_hour"] or "–"))
        self.sum_values["average"].config(text=fmt_time(s["average"]) if s["average"] else "–")
        self.sum_values["defeats"].config(text=str(s["defeats"]))
        self.sum_values["recoveries"].config(text=str(s["recoveries"]))

        state, start, end = s["crystals"], s["start"], s["end"]
        value, color, font, text = "Not counted", MUTED, t.body(13), ""
        if state == "done":
            value, color, font = f"{s['gain']:+,}", GREEN if s["gain"] > 0 else TEXT, t.head(24)
            text = f"{start['value']:,} before, {end['value']:,} now" + (f". Counted from {start['time']}" if start.get("late") else "")
        elif state == "pending":
            text = note or "Count crystals goes to the home screen to read them"
        elif state == "unsure":
            value, text = "Not readable", "The number was not clear enough. Before and now:"
        elif state == "no_start":
            text = "Start the bot from the game's home screen to count them"
        else:
            text = ("The counter was not found. Test Crystal + button in the capture tool" if state == "not_found"
                    else "The image of the + button is missing. Capture it in the capture tool")
        self.sum_crystals.config(text=value, fg=color, font=font)
        self.sum_crystal_note.config(text=text)
        for old in self.sum_pictures.winfo_children():
            old.destroy()
        self._sum_photos = []
        if state == "unsure":
            for one in (start, end):
                self._sum_photos.append(to_photo(one["picture"], t.px(150), t.px(34)))
                tk.Label(self.sum_pictures, image=self._sum_photos[-1], bg=INK, bd=0).pack(side="left", padx=(0, t.px(12)), pady=(t.px(4), 0))
        else:                                       # a frame does not shrink by itself once it is empty
            self.sum_pictures.config(height=1, width=1)

        if state == "pending":
            self.count_button.box.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, t.px(8)))
        else:
            self.count_button.box.grid_forget()
        self.sum.place(x=0, y=t.px(40), relwidth=1, relheight=1, height=-t.px(40 + 34))
        self.sum.lift()
        if self._offering:
            self.offer.lift()

    def _count_crystals(self):
        if not self._finished():
            return
        self._thread = threading.Thread(target=self.bot.count_crystals, name="count", daemon=True)
        self._thread.start()

    # ── Updates ────────────────────────────────────────────────

    def _label_update(self, text: str = None, again_in: float = None):
        """Text of the button in the title bar. again_in: seconds before the normal text comes back."""
        found = self._release is not None
        color = ORANGE if found else MUTED
        normal = f"Update to {self._release.version}" if found else "Check for updates"
        self.update_button.config(text=text or normal, fg=color, activeforeground=color)
        if again_in:
            self.root.after(int(again_in * 1000), self._label_update)

    def _look_for_update(self, at_start: bool):
        if self._checking:
            return
        self._checking = True
        self._label_update("Checking…")
        self.work.run(lambda say: updater.check(), lambda release, error: self._checked(release, error, at_start))

    def _checked(self, release, error, at_start: bool):
        self._checking = False
        if self._closing:
            return
        waiting = at_start and self.bot is None     # the user or the time limit may have started the bot
        self._release = release or self._release
        if release and (waiting or not at_start):
            self._label_update()
            self._show_offer()
            return
        if release:                         # the bot is already working: do not interrupt it
            self._label_update()
            self.bot.event(f"Version {release.version} is available")
        elif at_start:
            self._label_update()
        else:
            self._label_update("No connection" if error else "Up to date", again_in=4)
        if waiting:
            self.start()

    def _update_clicked(self):
        if self._offering:
            return
        if self._release:
            self._show_offer()
        else:
            self._look_for_update(at_start=False)

    def _show_offer(self):
        release, t = self._release, self.t
        if self._compact:
            self.toggle_compact()
        self._offering = True
        if self.bot and not self._finished() and not self.bot.is_paused:
            self.bot.pause("Paused for the update")
            self._paused_for_offer = True
        if self.bot is None:
            self._deadline = time.monotonic() + self.ANSWER_FOR
        self.offer_title.config(text=f"Version {release.version} is available")
        self.offer_text.config(text=f"You have version {VERSION}. Your settings and your own images are kept.")
        for old in self.offer_lines.winfo_children():
            old.destroy()
        for line in release.notes[:12]:             # what does not fit is on GitHub
            tk.Label(self.offer_lines, text=line, fg=TEXT, bg=INK, font=t.body(13), anchor="w", justify="left",
                     wraplength=t.px(326), padx=0, pady=0).pack(fill="x", pady=(0, t.px(5)))
        self.offer_note.config(text="")
        self._offer_buttons(True)
        self.offer.place(x=0, y=t.px(40), relwidth=1, relheight=1, height=-t.px(40 + 34))
        self.offer.lift()

    def _read_notes(self, _event):
        self._deadline = None           # reading: do not start farming under the user's hands
        self.offer_note.config(text="")
        webbrowser.open(self._release.url)

    def _offer_buttons(self, on: bool, yes: str = "Update now", later: str = "Not now"):
        for b, text in ((self.yes_button, yes), (self.later_button, later)):
            b.config(text=text, state="normal" if on else "disabled")
        self.yes_button.config(bg=ORANGE if on else LINE)
        self.yes_button.box.config(bg=ORANGE if on else LINE)

    def _decline(self):
        self._offering, self._deadline = False, None
        self.offer.place_forget()
        if self.bot is None and self._farm_after:
            self.start()
        elif self.bot and self._paused_for_offer:
            self.bot.resume()
        self._paused_for_offer = False

    def _accept(self):
        self._deadline = None
        self._offer_buttons(False, yes="Updating…")
        self._farm_after = self._farm_after if self.bot is None else not self._finished()
        self.offer_note.config(text="Stopping the bot", fg=MUTED)
        if self.bot:
            self.bot.stop()
        self._install_when_stopped()

    def _install_when_stopped(self):
        if self.bot and not self._finished():
            self.root.after(100, self._install_when_stopped)
            return
        release = self._release
        self.work.run(lambda say: updater.update(release, say), self._installed,
                      lambda text: self.offer_note.config(text=text))

    def _installed(self, kept, error):
        if error is None:
            self.updated = True
            self.root.destroy()
            return
        reason = str(error) if isinstance(error, updater.UpdateError) else "Unexpected error, see the log"
        self.offer_note.config(text=f"{reason}. Nothing was changed.", fg=RED)
        self._offer_buttons(True, yes="Try again", later="Continue")
        self._idle = dict(self.IDLE, title="Stopped", state="stopped")
        self.bot, self._paused_for_offer = None, False      # "Continue" starts a fresh bot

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
        if self._deadline is not None:
            left = self._deadline - time.monotonic()
            if left <= 0:
                self._decline()
            else:
                self.offer_note.config(text=f"Without an answer, farming starts in {left:.0f} s.", fg=MUTED)
        d, t = self.bot.snapshot() if self.bot else self._idle, self.t
        finished = self.bot is not None and self._finished()
        self._show_summary(finished)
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
        words = "Start now" if not self.bot else "Start again" if finished else ("Resume" if paused else "Pause") + key
        self.main_button.config(text=words)
        self.mini_button.config(text="Start" if finished or not self.bot else "Resume" if paused else "Pause")
        self.stop_button.config(text="Close" if finished or not self.bot else "Stop")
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

    def _start_anyway(self):
        """GitHub is slow to answer: farm now, the update can wait."""
        if self.bot is None and not self._offering and not self._closing:
            self.start()

    def run(self):
        self._idle = dict(self.IDLE, title="Checking for updates", detail="The bot starts right after")
        before = updater.just_updated_from()
        if before:
            self.start()
            self.bot.event(f"Updated from {before} to {VERSION}")
        elif self._check_updates:
            self._look_for_update(at_start=True)
            self.root.after(self.CHECK_FOR * 1000, self._start_anyway)
        else:
            self.start()
        self._tick()
        self._poll_key()
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            if self.bot:
                self.bot.stop()
                self._thread.join(3)
