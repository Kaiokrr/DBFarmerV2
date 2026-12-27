"""
DBFarmer - capture tool: records the buttons of your game, checks that the bot sees them,
and measures the click positions.
https://github.com/Kaiokrr/DBFarmerV2

Run: python capture.py
"""

import subprocess
import sys

try:
    import cv2
    import mss                  # noqa: F401
    import numpy                # noqa: F401
    import tkinter as tk
    from tkinter import messagebox
    from PIL import Image, ImageTk
except ImportError as e:
    sys.exit(f"\n  A library is missing ({e.name or e}).\n  Run start.bat, option 1 (Install), then try again.\n")

import json
import os

import common
import updater
from common import AUTHOR, BUTTONS, CONFIG_PATH, DEFAULT_CONFIG, PROJECT_URL, REF_H, REF_W
from ui import (Background, EDGE, GREEN, INK, LINE, MUTED, ORANGE, PANEL, PICKED, TEXT, WELL, Theme, app_icon, bolt_image,
                button, link, to_photo)
from digits import SURE, read_number
from vision import (Detector, Frame, GameWindow, Rect, ScreenGrabber, clip, crop_counter, game_area, load_meta, mark_counter,
                    read_image, save_meta, write_image)

POSITIONS = {
    "slots": ("Team slots", "The six characters the bot selects before a battle. Open the team screen, then click them "
                            "in order: first row, then second row."),
    "skip":  ("Skip button", "Where the bot clicks to skip a cutscene when it does not recognise the button. "
                             "Open a cutscene, then click on Skip."),
    "crystals": ("Crystal counter", "Your number of Chrono Crystals on the game's home screen. The bot reads it before and after "
                                    "a session to tell you how many you earned."),
}
COUNTER_PICTURE = "crystals.png"


def percent(score: float) -> str:
    return f"{int(score * 100)}%"        # rounded down: 74.6% must not look like the 75% it misses


# ─────────────────────────────────────────────────────────────
#  PICKING ON A FROZEN SCREEN
# ─────────────────────────────────────────────────────────────

class Picker:
    """
    Shows a still picture of the screen, darkened, to select an area or click points on it.
    The picture is taken first: nothing moves, and the saved image is never tinted.
    """

    def __init__(self, app, shot, monitor, text: str, done, points: int = 0):
        self.t, self.shot, self.done, self.points = app.t, shot, done, points
        self.start, self.clicked = None, []

        self.win = win = tk.Toplevel(app.root)
        win.overrideredirect(True)
        win.geometry(f"{monitor.width}x{monitor.height}+{monitor.left}+{monitor.top}")
        win.attributes("-topmost", True)

        rgb = cv2.cvtColor(shot, cv2.COLOR_BGR2RGB)
        self.bright = Image.fromarray(rgb)
        shade = 1.0 if points else 0.45
        self.photo = ImageTk.PhotoImage(Image.fromarray((rgb * shade).astype("uint8")))
        self.canvas = c = tk.Canvas(win, cursor="crosshair", highlightthickness=0, bg=INK)
        c.pack(fill="both", expand=True)
        c.create_image(0, 0, anchor="nw", image=self.photo)

        self.message = c.create_text(monitor.width // 2, self.t.px(34), text=text, fill=TEXT, font=self.t.head(18))
        x0, y0, x1, y1 = c.bbox(self.message)
        self.plate = c.create_rectangle(x0 - self.t.px(18), y0 - self.t.px(10), x1 + self.t.px(18), y1 + self.t.px(10),
                                        fill=PANEL, outline=EDGE)
        c.tag_raise(self.message)
        self.box = self.zone = self.size = None

        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        for w in (win, c):
            w.bind("<Escape>", lambda e: self._end(None))
            w.bind("<Button-3>", lambda e: self._end(None))
        win.update()
        win.focus_force()
        c.focus_set()
        try:
            win.grab_set()
        except tk.TclError:
            pass

    def _press(self, e):
        if self.points:
            self.clicked.append((e.x, e.y))
            r = self.t.px(13)
            self.canvas.create_oval(e.x - r, e.y - r, e.x + r, e.y + r, fill=ORANGE, outline=INK, width=2)
            self.canvas.create_text(e.x, e.y, text=str(len(self.clicked)), fill=INK, font=self.t.head(15))
            if len(self.clicked) == self.points:
                self.win.after(250, self._end, self.clicked)
            return
        self.start = (e.x, e.y)

    def _area(self, e):
        h, w = self.shot.shape[:2]
        xs = sorted((max(0, min(w, self.start[0])), max(0, min(w, e.x))))
        ys = sorted((max(0, min(h, self.start[1])), max(0, min(h, e.y))))
        return xs[0], ys[0], xs[1], ys[1]

    def _drag(self, e):
        if self.points or not self.start:
            return
        x0, y0, x1, y1 = self._area(e)
        for item in (self.box, self.zone, self.size):
            if item:
                self.canvas.delete(item)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return
        self.lit = ImageTk.PhotoImage(self.bright.crop((x0, y0, x1, y1)))
        self.zone = self.canvas.create_image(x0, y0, anchor="nw", image=self.lit)
        self.box = self.canvas.create_rectangle(x0 - 1, y0 - 1, x1, y1, outline=ORANGE, width=2)
        self.size = self.canvas.create_text(x0, y1 + self.t.px(8), anchor="nw", fill=TEXT, font=self.t.body(13, True),
                                            text=f"{x1 - x0} × {y1 - y0}")

    def _release(self, e):
        if self.points or not self.start:
            return
        area = self._area(e)
        self.start = None
        if area[2] - area[0] < 8 or area[3] - area[1] < 8:
            return                       # a slip of the mouse: let the user try again
        self._end(area)

    def _end(self, result):
        self.win.destroy()
        self.done(result if not self.points or (result and len(result) == self.points) else None)


# ─────────────────────────────────────────────────────────────
#  MAIN WINDOW
# ─────────────────────────────────────────────────────────────

class CaptureApp:

    WIDTH, HEIGHT = 1000, 680

    def __init__(self):
        self.config = common.load_config()
        self.folder = common.image_folder(self.config)
        os.makedirs(self.folder, exist_ok=True)
        self.window  = GameWindow(self.config["window_name"])
        self.grabber = ScreenGrabber()
        self.detector = Detector(self.folder, self.config["confidence"])
        self.results = {}            # key -> (score, reason) of the last test
        self.selected = next(iter(BUTTONS))
        self.launch = self.updated = False
        self.release = None
        self.picture = None
        self.crystals_missing = False       # the last test did not find the home screen

        self.root = root = tk.Tk()
        self.t = Theme(root)
        self.work = Background(root)
        root.title("DBFarmer capture tool")
        root.configure(bg=INK)
        self._icon = app_icon()
        root.iconphoto(True, self._icon)
        w = min(self.t.px(self.WIDTH), root.winfo_screenwidth() - 40)
        h = min(self.t.px(self.HEIGHT), root.winfo_screenheight() - 100)
        root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{max(0, (root.winfo_screenheight() - h) // 2 - 30)}")
        root.minsize(self.t.px(820), self.t.px(520))
        self._build()
        self._select(next((k for k in BUTTONS if k in self.detector.missing), self.selected))

    # ── Building ───────────────────────────────────────────────

    def _build(self):
        t, root = self.t, self.root
        bar = tk.Frame(root, bg=PANEL, height=t.px(60))
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self._bolt = bolt_image(t.px(22), PANEL)
        tk.Label(bar, image=self._bolt, bg=PANEL).pack(side="left", padx=(t.px(20), t.px(10)))
        tk.Label(bar, text="DBFarmer capture tool", fg=TEXT, bg=PANEL, font=t.head(20)).pack(side="left")
        self.progress = tk.Label(bar, fg=MUTED, bg=PANEL, font=t.body(14))
        self.progress.pack(side="right", padx=t.px(20))

        foot = tk.Frame(root, bg=PANEL, height=t.px(64))
        foot.pack(side="bottom", fill="x")
        foot.pack_propagate(False)
        tk.Label(foot, text=f"Made by {AUTHOR}", fg=MUTED, bg=PANEL, font=t.body(13)).pack(side="left", padx=(t.px(20), t.px(12)))
        link(foot, t, PROJECT_URL.replace("https://", ""), PROJECT_URL, 13).pack(side="left")
        self.update_button = button(foot, t, "Check for updates", self._update_clicked, "flat", 14, side="left", padx=t.px(6))
        button(foot, t, "Launch the bot", self._launch, "go", side="right", padx=(t.px(10), t.px(20)))
        button(foot, t, "Test all images", self._test_all, "line", side="right")

        side = tk.Frame(root, bg=INK, width=t.px(330))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(root, bg=LINE, width=1).pack(side="left", fill="y")
        self._build_list(side)

        self.pane = tk.Frame(root, bg=INK)
        self.pane.pack(side="left", fill="both", expand=True, padx=t.px(28), pady=t.px(22))
        self._build_pane()

    def _build_list(self, side):
        t = self.t
        self.scroll = canvas = tk.Canvas(side, bg=INK, highlightthickness=0, takefocus=1)
        rail = tk.Scrollbar(side, command=canvas.yview, bg=LINE, troughcolor=INK, activebackground=EDGE,
                            relief="flat", bd=0, elementborderwidth=0, highlightthickness=0, width=t.px(10))
        rail.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        canvas.config(yscrollcommand=rail.set)
        inner = tk.Frame(canvas, bg=INK)
        window = canvas.create_window(0, 0, anchor="nw", window=inner)
        inner.bind("<Configure>", lambda e: canvas.config(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(window, width=e.width))

        self.rows, group = {}, None
        items = [(key, spec[1], spec[2]) for key, spec in BUTTONS.items()]
        items += [(key, spec[0], "Session summary" if key == "crystals" else "Click positions") for key, spec in POSITIONS.items()]
        for key, label, section in items:
            if section != group:
                group = section
                tk.Label(inner, text=section, fg=MUTED, bg=INK, font=t.body(12, True), anchor="w").pack(
                    fill="x", padx=t.px(20), pady=(t.px(12), t.px(3)))
            row = tk.Frame(inner, bg=INK, cursor="hand2")
            row.pack(fill="x")
            name = tk.Label(row, text=label, fg=TEXT, bg=INK, font=t.body(14), anchor="w")
            name.pack(side="left", padx=(t.px(20), 0), pady=t.px(4))
            state = tk.Label(row, bg=INK, font=t.body(13), anchor="e")
            state.pack(side="right", padx=(0, t.px(16)))
            self.rows[key] = (row, name, state)
            for w in (row, name, state):
                w.bind("<Button-1>", lambda e, k=key: (canvas.focus_set(), self._select(k)))
        tk.Frame(inner, bg=INK, height=t.px(14)).pack()

        def wheel(e):
            canvas.yview_scroll(-1 if e.delta > 0 or e.num == 4 else 1, "units")
        canvas.config(yscrollincrement=t.px(30))
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind(event, wheel)
        self.root.bind("<Up>", lambda e: self._step(-1))
        self.root.bind("<Down>", lambda e: self._step(1))

    def _build_pane(self):
        t, p = self.t, self.pane
        self.name = tk.Label(p, fg=TEXT, bg=INK, font=t.head(26), anchor="w")
        self.name.pack(fill="x")
        self.about = tk.Label(p, fg=MUTED, bg=INK, font=t.body(14), anchor="nw", justify="left")
        self.about.pack(fill="x", pady=(t.px(2), t.px(14)))
        p.bind("<Configure>", lambda e: self.about.config(wraplength=max(200, e.width - 4)))

        self.actions = tk.Frame(p, bg=INK)
        self.actions.pack(side="bottom", fill="x")
        self.verdict = tk.Frame(p, bg=INK)
        self.verdict.pack(side="bottom", fill="x", pady=t.px(16))
        self.score = tk.Label(self.verdict, bg=INK, font=t.head(30))
        self.words = words = tk.Frame(self.verdict, bg=INK)
        words.pack(side="left", fill="x", expand=True)
        self.says = tk.Label(words, fg=TEXT, bg=INK, font=t.body(14, True), anchor="w")
        self.says.pack(fill="x")
        self.hint = tk.Label(words, fg=MUTED, bg=INK, font=t.body(13), anchor="w", justify="left")
        self.hint.pack(fill="x")
        words.bind("<Configure>", lambda e: self.hint.config(wraplength=max(200, e.width - 4)))
        tk.Frame(p, bg=LINE, height=1).pack(side="bottom", fill="x")
        facts = tk.Frame(p, bg=INK)
        facts.pack(side="bottom", fill="x", pady=(t.px(8), t.px(12)))
        self.fact_left = tk.Label(facts, fg=MUTED, bg=INK, font=t.body(13))
        self.fact_left.pack(side="left")
        self.fact_right = tk.Label(facts, fg=MUTED, bg=INK, font=t.body(13))
        self.fact_right.pack(side="right")

        well = tk.Frame(p, bg=LINE)
        well.pack(fill="both", expand=True)
        self.well = tk.Canvas(well, bg=WELL, highlightthickness=0, height=t.px(120))
        self.well.pack(fill="both", expand=True, padx=1, pady=1)
        self.well.bind("<Configure>", lambda e: self._draw_well())

        self.capture_button = button(self.actions, t, "Capture", self._capture, "main", side="left")
        self.test_button = button(self.actions, t, "Test on screen", self._test_one, "line", side="left", padx=t.px(10))
        self.remove_button = button(self.actions, t, "Delete", self._remove, "danger", side="left")

    # ── State shown ────────────────────────────────────────────

    def _user_config(self) -> dict:
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _is_default(self, key: str) -> bool:
        name = {"slots": "team_slots", "skip": "skip_position", "crystals": "crystal_counter"}[key]
        return self.config.get(name) == DEFAULT_CONFIG[name]

    def _row_state(self, key: str):
        if key == "crystals":
            return ("Not marked", MUTED) if self._is_default(key) else ("Marked", GREEN)
        if key in POSITIONS:
            return ("Default", MUTED) if self._is_default(key) else ("Measured", GREEN)
        if key in self.detector.missing:
            return "Missing", ORANGE
        if key in self.results:
            score, reason = self.results[key]
            return (f"Found {percent(score)}", GREEN) if reason == "found" else ("Not on screen", MUTED)
        return "Saved", GREEN

    def _refresh(self):
        for key, (row, name, state) in self.rows.items():
            bg = PICKED if key == self.selected else INK
            text, color = self._row_state(key)
            row.config(bg=bg)
            name.config(bg=bg, font=self.t.body(14, key == self.selected))
            state.config(bg=bg, text=text, fg=color)
        self.progress.config(text=f"{len(self.detector.images)} of {len(BUTTONS)} images ready")

    def _step(self, by: int):
        keys = list(self.rows)
        self._select(keys[(keys.index(self.selected) + by) % len(keys)])

    def _select(self, key: str):
        self.selected = key
        self._refresh()
        self._show_row(key)
        is_button = key in BUTTONS
        saved = is_button and key not in self.detector.missing
        label, about = (BUTTONS[key][1], BUTTONS[key][3]) if is_button else POSITIONS[key]
        self.name.config(text=label)
        self.about.config(text=about)
        self.capture_button.config(text=("Capture again" if saved else "Capture") if is_button else "Measure on screen")
        self.test_button.config(text="Test on screen", state="normal" if saved or not is_button else "disabled")
        self.test_button.box.pack_forget()
        self.remove_button.box.pack_forget()
        if key == "crystals":
            return self._select_crystals()
        if is_button:
            self.test_button.box.pack(side="left", padx=self.t.px(10))
        if saved or (not is_button and not self._is_default(key)):
            self.remove_button.config(text="Delete" if is_button else "Back to default")
            self.remove_button.box.pack(side="left", padx=0 if is_button else self.t.px(10))

        self.picture = read_image(os.path.join(self.folder, BUTTONS[key][0])) if saved else None
        left = right = ""
        if saved and self.picture is not None:
            h, w = self.picture.shape[:2]
            left = f"{BUTTONS[key][0]}, {w} × {h} px"
            captured = load_meta(self.folder).get(BUTTONS[key][0])
            right = f"Captured on a {captured}p screen" if captured else ""
        elif not is_button:
            value = self.config.get("team_slots" if key == "slots" else "skip_position")
            spots = value if isinstance(value, list) else [value]
            left = "   ".join(f"{p['x']:.0f}, {p['y']:.0f}" for p in spots if "x" in p)
            right = "On a 1920 × 1080 scale"
        self.fact_left.config(text=left)
        self.fact_right.config(text=right)
        self._draw_well()
        self._say_result(key)

    def _select_crystals(self):
        marked = not self._is_default("crystals")
        self.capture_button.config(text="Mark again" if marked else "Mark on screen")
        self.picture = read_image(os.path.join(self.folder, COUNTER_PICTURE)) if marked else None
        if marked:
            self.test_button.box.pack(side="left", padx=self.t.px(10))
            self.remove_button.config(text="Delete")
            self.remove_button.box.pack(side="left")
        self.fact_left.config(text="Last picture of the counter" if self.picture is not None else "")
        self.fact_right.config(text="")
        self._draw_well()
        if not marked:
            self._say(title="Optional", hint="Open the game's home screen, click Mark on screen, then drag a box around the number.")
        elif self.crystals_missing:
            self._say(title="The home screen was not found", hint="Open the game's home screen, where the Story button is, then test again.")
        else:
            read = read_number(self.picture)
            if read.value is not None and read.sure >= SURE:
                self._say(f"{read.value:,}", GREEN, "This is what the bot reads",
                          "If it is not your number, mark it again: leave out the crystal icon and leave a little room around the digits.")
            else:
                self._say(title="The bot cannot read this number for sure",
                          hint="Mark it again: leave out the crystal icon and leave a little room around the digits. "
                               "If it still fails, the summary shows the two pictures instead of a number.")

    def _show_row(self, key):
        self.root.update_idletasks()
        row, canvas = self.rows[key][0], self.scroll
        total = max(1, canvas.bbox("all")[3])
        top, bottom, view = row.winfo_y(), row.winfo_y() + row.winfo_height(), canvas.winfo_height()
        first = canvas.canvasy(0)
        if view > 1 and top < first:
            canvas.yview_moveto(max(0, top - self.t.px(30)) / total)
        elif view > 1 and bottom > first + view:
            canvas.yview_moveto((bottom - view + self.t.px(30)) / total)

    def _draw_well(self):
        c = self.well
        c.delete("all")
        w, h, key = c.winfo_width(), c.winfo_height(), self.selected
        if w < 20:
            return
        if key in POSITIONS and key != "crystals":
            self._draw_positions(c, w, h, key)
        elif self.picture is not None:
            self.shown = to_photo(self.picture, w - self.t.px(40), h - self.t.px(30), 2.5 if key == "crystals" else 1.6)
            c.create_image(w // 2, h // 2, image=self.shown)
        else:
            c.create_text(w // 2, h // 2, text="Not marked yet" if key == "crystals" else "No image yet", fill=MUTED, font=self.t.body(15))

    def _draw_positions(self, c, w, h, key):
        """The clicks, placed on an outline of the game."""
        t = self.t
        gh = h - t.px(20)
        k = gh / REF_H
        gw = REF_H * 9 / 16 * k
        x0, y0 = (w - gw) / 2, t.px(10)
        c.create_rectangle(x0, y0, x0 + gw, y0 + gh, outline=EDGE, fill=PANEL)
        value = self.config.get("team_slots" if key == "slots" else "skip_position")
        spots = value if isinstance(value, list) else [value]
        r = max(t.px(5), 34 * k)
        for i, p in enumerate(spots):
            if "x" not in p:
                continue
            x, y = w / 2 + (p["x"] - REF_W / 2) * k, y0 + p["y"] * k
            c.create_oval(x - r, y - r, x + r, y + r, fill=ORANGE, outline="")
            if len(spots) > 1:
                c.create_text(x, y, text=str(i + 1), fill=INK, font=t.head(max(9, round(r / t.k * 1.2))))

    def _say(self, big="", color=MUTED, title="", hint=""):
        self.score.pack_forget()
        if big:
            self.score.config(text=big, fg=color)
            self.score.pack(side="left", padx=(0, self.t.px(14)), before=self.words)
        self.says.config(text=title)
        self.hint.config(text=hint)

    def _say_result(self, key):
        if key in POSITIONS:
            self._say(title="Default position" if self._is_default(key) else "Measured on your screen",
                      hint="Measure it again only if the bot clicks next to it.")
            return
        need = f"{self.detector.threshold_of(key):.0%}"
        if key in self.detector.missing:
            self._say(title="This image is missing", hint="Show the button in the game, then click Capture.")
        elif key not in self.results:
            self._say(title="Not tested yet", hint="Show the button in the game, then click Test on screen.")
        else:
            score, reason = self.results[key]
            big = percent(score)
            if reason == "found":
                self._say(big, GREEN, "Found on screen", f"The bot needs {need} to click it.")
            elif reason == "not on screen":
                self._say(big, MUTED, "Not found on screen",
                          f"The bot needs {need}. If the button is visible right now, capture it again.")
            else:
                self._say(big, ORANGE, "Refused: " + reason, "Something looks like this button, but it is not the same one.")

    # ── Seeing the screen ──────────────────────────────────────

    def _with_screen(self, action):
        """Hides this window, takes a picture of the monitor that shows BlueStacks, calls action(shot, monitor, rect)."""
        self.window.find()
        rect = self.window.rect()
        if rect is None:
            self.window.bring_up()
            rect = self.window.rect()
        self.root.withdraw()
        self.root.update()

        def shoot():
            try:
                monitor = self.grabber.monitor_of(rect)
                shot = self.grabber.grab(monitor)
            except Exception as e:
                common.logger.debug(f"Capture failed: {e}")
                shot = None
            if shot is None:
                self.root.deiconify()
                messagebox.showerror("DBFarmer", "The screen could not be captured. Try again.")
                return
            action(shot, monitor, rect)
        self.root.after(350, shoot)      # time for Windows to finish the closing animation

    def _frame(self, shot, monitor, rect):
        area = game_area(clip(rect, monitor), self.config.get("search_area", "center")) if rect else monitor
        x, y = area.left - monitor.left, area.top - monitor.top
        return Frame(shot[y:y + area.height, x:x + area.width].copy(), area.left, area.top, monitor.height)

    def _capture(self):
        key = self.selected
        if key == "crystals":
            return self._mark_crystals()
        if key in POSITIONS:
            return self._measure(key)

        def show(shot, monitor, rect):
            def done(area):
                self.root.deiconify()
                if area is None:
                    return
                x0, y0, x1, y1 = area
                if write_image(os.path.join(self.folder, BUTTONS[key][0]), shot[y0:y1, x0:x1]):
                    meta = load_meta(self.folder)
                    meta[BUTTONS[key][0]] = monitor.height
                    save_meta(self.folder, meta)
                    self.detector.load()
                    self.results.pop(key, None)
                    if key == "LegendsPointer":     # the slots are placed around this image
                        k = monitor.height / REF_H
                        self._write_config({"team_anchor": {
                            "x": round(REF_W / 2 + ((x0 + x1) / 2 - monitor.width / 2) / k),
                            "y": round((y0 + y1) / 2 / k), "image_size": [x1 - x0, y1 - y0]}})
                    self._test_with(shot, monitor, rect, [key])
                else:
                    messagebox.showerror("DBFarmer", "The image could not be saved. Windows may be protecting this folder: "
                                                     "move DBFarmer out of Documents or Desktop.")
                self._select(key)
            Picker(self, shot, monitor, f"Drag a box around: {BUTTONS[key][1]}. Esc to cancel.", done)
        self._with_screen(show)

    def _measure(self, key):
        def show(shot, monitor, rect):
            def done(spots):
                self.root.deiconify()
                if spots is None:
                    return
                k = monitor.height / REF_H
                base = [{"x": round(REF_W / 2 + (x - monitor.width / 2) / k), "y": round(y / k)} for x, y in spots]
                changes = {}
                if key == "skip":
                    changes["skip_position"] = {"mode": "absolute", **base[0]}
                else:
                    changes["team_slots"] = base
                    # Remember where the marker was: the slots then follow the game window
                    marker = self.detector.find("LegendsPointer", self._frame(shot, monitor, rect))
                    changes["team_anchor"] = None
                    if marker:
                        h, w = self.detector.images["LegendsPointer"].shape[:2]
                        changes["team_anchor"] = {
                            "x": round(REF_W / 2 + (marker.x - monitor.left - monitor.width / 2) / k),
                            "y": round((marker.y - monitor.top) / k), "image_size": [w, h]}
                self._write_config(changes)
                self._select(key)
            text = "Click the six characters in order. Esc to cancel." if key == "slots" else "Click on Skip. Esc to cancel."
            Picker(self, shot, monitor, text, done, points=6 if key == "slots" else 1)
        self._with_screen(show)

    def _mark_crystals(self):
        def show(shot, monitor, rect):
            frame = self._frame(shot, monitor, rect)
            story = self.detector.find("StoryButton", frame)
            if story is None:
                self.root.deiconify()
                messagebox.showinfo("DBFarmer", "The Story button was not found. Open the game's home screen, then try again.")
                return

            def done(area):
                self.root.deiconify()
                if area is None:
                    return
                x0, y0, x1, y1 = area
                h, w = self.detector.images["StoryButton"].shape[:2]
                place = Rect(monitor.left + x0, monitor.top + y0, x1 - x0, y1 - y0)
                self._write_config({"crystal_counter": mark_counter(place, story, frame, [w, h])})
                write_image(os.path.join(self.folder, COUNTER_PICTURE), shot[y0:y1, x0:x1])
                self.crystals_missing = False
                self._select("crystals")
            Picker(self, shot, monitor, "Drag a box around your number of Chrono Crystals, without the icon. Esc to cancel.", done)
        self._with_screen(show)

    def _test_crystals(self):
        def run(shot, monitor, rect):
            frame = self._frame(shot, monitor, rect)
            story = self.detector.find("StoryButton", frame)
            crop = None
            if story:
                h, w = self.detector.images["StoryButton"].shape[:2]
                crop = crop_counter(self.config["crystal_counter"], story, frame, [w, h])
            self.crystals_missing = crop is None
            if crop is not None:
                write_image(os.path.join(self.folder, COUNTER_PICTURE), crop)
            self.root.deiconify()
            self._select("crystals")
        self._with_screen(run)

    def _write_config(self, changes: dict):
        data = self._user_config() or dict(self.config)
        data.update(changes)
        self.config.update(changes)
        if not common.save_config(data):
            messagebox.showerror("DBFarmer", "config.json could not be saved. Windows may be protecting this folder: "
                                             "move DBFarmer out of Documents or Desktop.")

    def _test_with(self, shot, monitor, rect, keys):
        frame = self._frame(shot, monitor, rect)
        for key in keys:
            if key in self.detector.images:
                _, score, reason = self.detector.probe(key, frame)
                self.results[key] = (score, reason)

    def _test(self, keys):
        def run(shot, monitor, rect):
            self._test_with(shot, monitor, rect, keys)
            self.root.deiconify()
            self._select(self.selected)
            if rect is None:
                self.hint.config(text="BlueStacks was not found, so the whole screen was searched.")
        self._with_screen(run)

    def _test_one(self):
        if self.selected == "crystals":
            return self._test_crystals()
        self._test([self.selected])

    def _test_all(self):
        self.results.clear()
        self._test(list(BUTTONS))

    # ── Updates ────────────────────────────────────────────────

    def _update_clicked(self):
        if self.release:
            return self._propose()
        self.update_button.config(text="Checking…", state="disabled")
        self.work.run(lambda say: updater.check(), self._checked)

    def _checked(self, release, error, quiet: bool = False):
        self.release = release
        if release:
            self.update_button.config(text=f"Update to {release.version}", state="normal", fg=ORANGE, activeforeground=ORANGE)
            if not quiet:
                self._propose()
        elif not quiet:
            self.update_button.config(text="No connection" if error else "Up to date", state="normal")
            self.root.after(4000, lambda: self.release or self.update_button.config(text="Check for updates"))

    def _propose(self):
        notes = "\n".join(self.release.notes[:8])
        if not messagebox.askyesno("DBFarmer", f"Version {self.release.version} is available. You have {common.VERSION}.\n\n"
                                               f"{notes}\n\nYour settings and your own images are kept. Update now?"):
            return
        self.update_button.config(state="disabled", disabledforeground=MUTED)
        self.work.run(lambda say: updater.update(self.release, say), self._installed,
                      lambda text: self.update_button.config(text=text))

    def _installed(self, kept, error):
        if error is None:
            self.updated = True
            self.root.destroy()
            return
        reason = str(error) if isinstance(error, updater.UpdateError) else "Unexpected error, see the log"
        messagebox.showerror("DBFarmer", f"{reason}.\n\nNothing was changed.")
        self.update_button.config(text=f"Update to {self.release.version}", state="normal")

    # ── Other actions ──────────────────────────────────────────

    def _remove(self):
        key = self.selected
        if key == "crystals":
            self._write_config({"crystal_counter": None})
            try:
                os.remove(os.path.join(self.folder, COUNTER_PICTURE))
            except OSError:
                pass
        elif key in POSITIONS:
            names = ("team_slots", "team_anchor") if key == "slots" else ("skip_position",)
            self._write_config({n: DEFAULT_CONFIG[n] for n in names})
        else:
            file = BUTTONS[key][0]
            if not messagebox.askyesno("DBFarmer", f"Delete the image of {BUTTONS[key][1]}? The bot needs it to work."):
                return
            try:
                os.remove(os.path.join(self.folder, file))
            except OSError as e:
                messagebox.showerror("DBFarmer", f"{file} could not be deleted: {e}")
                return
            meta = load_meta(self.folder)
            meta.pop(file, None)
            save_meta(self.folder, meta)
            self.results.pop(key, None)
            self.detector.load()
        self._select(key)

    def _launch(self):
        missing = [BUTTONS[k][1] for k in self.detector.missing]
        if missing and not messagebox.askyesno(
                "DBFarmer", f"Images still missing: {', '.join(missing)}.\n\nThe bot can get stuck without them. Launch it anyway?"):
            return
        self.launch = True
        self.root.destroy()

    def run(self):
        if self.config["check_updates"] and not updater.just_updated_from():
            self.work.run(lambda say: updater.check(), lambda release, error: self._checked(release, error, quiet=True))
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        if self.updated:
            sys.exit(updater.restart("capture.py"))
        if self.launch:
            # Waits for the bot: two programs must not share the console of start.bat
            sys.exit(subprocess.call([sys.executable, os.path.join(common.APP_DIR, "main.py")]))


if __name__ == "__main__":
    common.enable_dpi_awareness()
    common.setup_logging("WARNING")
    CaptureApp().run()
