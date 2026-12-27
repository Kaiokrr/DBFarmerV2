"""
A pretend Dragon Ball Legends, drawn with the real button images, on a pretend clock.
It lets the whole bot run without BlueStacks. See test_bot.py.
"""

import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import APP_DIR, BUTTONS          # noqa: E402
from vision import Rect, read_image          # noqa: E402

RAW = {k: read_image(os.path.join(APP_DIR, "images", v[0])) for k, v in BUTTONS.items()}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += max(0.001, s)


def background(h, w, seed):
    r = np.random.default_rng(seed)
    small = r.integers(25, 230, (h // 45 + 1, w // 45 + 1, 3), np.uint8)
    img = cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC)
    for _ in range(40):
        p = [int(v) for v in r.integers(0, [w, h])]
        cv2.putText(img, "HP%d" % r.integers(999), p, 0, float(r.uniform(.4, 1.1)), [int(v) for v in r.integers(0, 255, 3)], 2)
    return img


class Game:
    """
    levels: list of "battle", "cutscene", "defeat" (lost once), "defeat!" (same, with
            Rematch as the only button), "freeze" (game stops moving)
    """

    def __init__(self, levels, screen=(1920, 1080), window=None, clock=None, scale=1.0, lose_clicks=0.0, taps=(1, 2),
                 demo_on=False, seed=0, start="home", banner=True):
        self.clock = clock or Clock()
        self.screen = Rect(0, 0, *screen)
        self.win = window or Rect(0, 0, *screen)
        self.k = self.win.height / 1080 * scale
        self.show_counter, self.banner = True, banner
        self.levels, self.i = list(levels), 0
        self.rng = np.random.default_rng(seed)
        self.lose_clicks, self.taps, self.demo_on = lose_clicks, taps, demo_on
        self.minimized = False
        self.corner = False
        self.clicks, self.bad, self.history = [], [], []
        self.finished = 0
        self.crystals = 9480
        self.fight_time, self.lost, self.thawed = 40, False, False
        self.go(start)

    # ── state machine ──

    def go(self, state, delay=0.7):
        """Next screen after a short black transition."""
        self.state, self.since, self.ready_at = state, self.clock(), self.clock() + delay
        self.history.append(state)
        if state == "team":
            self.selected = set()
        if state == "results":
            self.queue = [t for _ in range(2) for t in ["tap"] * int(self.rng.integers(self.taps[0], self.taps[1] + 1)) + ["ok"]]
        self.bg = background(self.win.height, int(self.win.height * 9 / 16), int(self.rng.integers(1 << 30)))

    def level(self):
        return self.levels[self.i] if self.i < len(self.levels) else "end"

    def next_level(self, won=True):
        if won:
            self.i += 1
            self.finished += 1
            self.crystals += 20 * (self.finished > 0)
        kind = self.level()
        self.go("end" if kind == "end" else "slide" if kind == "cutscene" else "prepare")

    def items(self):
        """Buttons on this screen: (key, x, y) in 1080p game coordinates. Game picture is 608 x 1080."""
        s, t = self.state, self.clock() - self.ready_at
        demo = ("DemoChecked" if self.demo_on else "DemoCheckmark", 180, 800)
        prepare = [demo, ("StartBattleButton", 425, 904), ("BackButton", 50, 1020)]
        return {
            "home":     [("StoryButton", 138, 792), ("HomeButton", 80, 1010)],
            "continue": [("ContinueButton", 460, 819), ("BackButton", 50, 1020)],
            "prepare":  prepare,
            "team":     [("LegendsPointer", 489, 541), ("ReadyButton", 287, 987), ("BackButton", 50, 1020)],
            "fight":    [("InCombatIndicator", 60, 60)],
            "banner":   [("FinishedPointer", 300, 300)],
            "defeat":   [("RematchButton", 160, 950), ("OkBattleButton", 440, 950)][:1 if self.level() == "defeat!" else 2],
            "results":  [("TapArrow", 304, 1000)] if getattr(self, "queue", None) and self.queue[0] == "tap" else
                        # The last screen of a victory offers a rematch too
                        [("RematchButton", 160, 950), ("OkBattleButton", 440, 950)] if len(getattr(self, "queue", [])) == 1
                        else [("OkBattleButton", 304, 950)],
            "replay":   prepare + [("NoButton", 170, 640), ("YesButton", 430, 640)],
            "slide":    [("SkipButton", 464, 70), ("StorySlide", 300, 70)],
            "skip?":    [("SkipButton", 464, 70), ("StorySlide", 300, 70), ("NoButton", 170, 640), ("YesButton", 430, 640)],
            "quit?":    [("NoButton", 170, 640), ("QuitBattleButton", 430, 640)],
            "shop":     [("BackButton", 50, 1020)],
            "end":      [],
        }[s] if t >= 0 else []

    def draw(self):
        W, H = self.win.width, self.win.height
        img = np.full((H, W, 3), 12, np.uint8)
        gw = self.bg.shape[1]
        self.ox = (W - gw) // 2
        game = self.bg.copy()
        now = self.clock()
        if now < self.ready_at:
            game[:] = 0
        items = self.items()
        if self.state == "home" and now >= self.ready_at and self.show_counter:
            self.draw_counter(game)
        popup = self.state in ("replay", "skip?", "quit?")
        if self.state == "fight":
            if self.level() != "freeze" or self.thawed:
                for j in range(5):
                    a = now * (1.3 + j) + j
                    cv2.circle(game, (int(gw * (.5 + .3 * np.sin(a))), int(H * (.5 + .2 * np.cos(a * 1.7)))), 50, (60 * j, 200, 255), -1)
        for n, (key, x, y) in enumerate(items):
            t = RAW[key]
            t = cv2.resize(t, None, fx=self.k, fy=self.k, interpolation=cv2.INTER_AREA if self.k < 1 else cv2.INTER_CUBIC)
            h, w = t.shape[:2]
            slide = max(0, 0.4 - (now - self.ready_at)) * 120 * self.k      # buttons slide in
            x0, y0 = int(x * H / 1080 - w / 2), int(y * H / 1080 - h / 2 + slide)
            x0, y0 = max(0, min(x0, gw - w)), max(0, min(y0, H - h))
            game[y0:y0 + h, x0:x0 + w] = t
            if popup and n == len(items) - 3:
                game = (game * 0.4).astype(np.uint8)
                cv2.rectangle(game, (int(gw * .05), int(H * .4)), (int(gw * .95), int(H * .65)), (235, 235, 235), -1)
        img[:, self.ox:self.ox + gw] = game
        return img

    def draw_counter(self, game):
        """The bar at the top of the home screen: black digits with a white edge, stuck to the +."""
        k = self.k
        x, y = 138 + 385.5, 792 - 723.5                 # as far from the Story button as in the game
        bar = np.s_[int((y - 19) * k):int((y + 19) * k), int((x - 505) * k) + 5:int((x + 27) * k)]
        game[bar] = game[bar] // 4 + 190
        for px in (x, x - 171):                         # the energy has the same button
            t = cv2.resize(RAW["CrystalPlus"], None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            x0, y0 = round(px * k - t.shape[1] / 2), round(y * k - t.shape[0] / 2)
            game[y0:y0 + t.shape[0], x0:x0 + t.shape[1]] = t
        text, big = f"{self.crystals:,}" if isinstance(self.crystals, int) else self.crystals, 6
        size = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, 0.6 * big, big)[0]
        pic = np.full((22 * big, size[0] + 4 * big, 3), 255, np.uint8)
        cv2.putText(pic, text, (2 * big, 18 * big), cv2.FONT_HERSHEY_DUPLEX, 0.6 * big, (0, 0, 0), 2 * big, cv2.LINE_AA)
        pic = cv2.resize(pic, None, fx=k / big, fy=k / big, interpolation=cv2.INTER_AREA)
        x0, y0 = round((x - 14) * k) - pic.shape[1], round((y - 11) * k)
        game[y0:y0 + pic.shape[0], x0:x0 + pic.shape[1]] = pic

    # ── clicks ──

    def hit(self, x, y):
        gx, gy = (x - self.win.left - self.ox) * 1080 / self.win.height, (y - self.win.top) * 1080 / self.win.height
        if self.state == "team":
            for n, (sx, sy) in enumerate([(189 + 100 * c, 631 + 100 * r) for r in range(2) for c in range(3)]):
                if abs(gx - sx) < 40 and abs(gy - sy) < 40:
                    return f"slot{n}"
        for key, bx, by in reversed(self.items()):
            h, w = RAW[key].shape[:2]
            if abs(gx - bx) < w / 2 and abs(gy - by) < h / 2 + 4:
                if self.state in ("replay", "skip?", "quit?") and key not in ("YesButton", "NoButton", "QuitBattleButton"):
                    return None
                return key
        return None

    def click(self, x, y):
        self.draw()
        key = self.hit(x, y)
        self.clicks.append((round(self.clock(), 1), self.state, key))
        if self.clock() < self.ready_at:
            return
        if self.rng.random() < self.lose_clicks:
            return
        s = self.state
        if key is None:
            if s not in ("slide", "skip?"):
                self.bad.append((s, int(x), int(y)))
            return
        if s == "home" and key == "StoryButton": self.go("continue")
        elif s == "continue" and key == "ContinueButton": self.i -= 1; self.finished -= 1; self.next_level()
        elif s == "prepare" and key in ("DemoChecked", "DemoCheckmark"): self.demo_on = not self.demo_on
        elif s == "prepare" and key == "StartBattleButton":
            if self.demo_on: self.bad.append(("started with demo on",))
            self.go("team", 1.5)
        elif s == "team" and key.startswith("slot"): self.selected ^= {key}
        elif s == "team" and key == "ReadyButton":
            if len(self.selected) != 6: self.bad.append(("ready with", len(self.selected)))
            self.fight_time = 45 + self.rng.random() * 40
            self.thawed = False
            self.lost = self.level() in ("defeat", "defeat!")
            self.go("fight", 2)
        elif s == "banner": self.go("defeat" if self.lost else "results", 1.5)
        elif s == "defeat" and key == "RematchButton":
            self.levels[self.i] = "battle"; self.lost = False; self.go("fight", 2)
        elif s == "defeat":
            self.bad.append("left after a defeat instead of a rematch")
            self.levels[self.i] = "battle"
            self.next_level(won=False)
        elif s == "results" and key == "RematchButton":
            self.bad.append("rematch after a victory")
            self.lost = False
            self.go("fight", 2)
        elif s == "results":
            self.queue.pop(0)
            self.ready_at = self.clock() + 0.8
            if not self.queue: self.go("replay")
        elif s == "replay" and key == "YesButton": self.next_level()
        elif s == "replay" and key == "NoButton":
            self.next_level()
            self.go("continue")
        elif s == "slide" and key == "SkipButton": self.go("skip?", 0.3)
        elif s == "skip?" and key == "YesButton": self.next_level()
        elif s == "skip?" and key == "NoButton": self.go("slide")
        elif s == "quit?" and key == "QuitBattleButton": self.go("home")
        elif s == "quit?": self.go("fight")
        elif key == "BackButton": self.go({"team": "prepare", "prepare": "continue", "continue": "home", "shop": "home"}.get(s, "home"))

    def tick(self):
        if self.state == "fight" and self.clock() > self.ready_at + self.fight_time and (self.level() != "freeze" or self.thawed):
            if self.banner:
                self.go("banner", 0.5)
            else:                       # everything went so fast that only the last screen is left
                self.go("results", 0.5)
                self.queue = ["ok"]

    def key(self, name):
        if self.state == "fight":
            self.levels[self.i] = "battle"      # it freezes only once
            self.go("quit?")

    # ── what the bot expects ──

    def in_corner(self):
        return self.corner

    def rect(self):
        return None if self.minimized else self.win

    def find(self):
        return self

    def bring_up(self, maximize=False):
        self.minimized = False
        return True

    def monitor_of(self, rect):
        return self.screen

    def grab(self, r):
        self.clock.sleep(0.03)
        self.tick()
        desk = np.full((self.screen.height, self.screen.width, 3), 90, np.uint8)
        w = self.win
        desk[w.top:w.top + w.height, w.left:w.left + w.width] = self.draw()
        x, y = r.left - self.screen.left, r.top - self.screen.top
        return desk[y:y + r.height, x:x + r.width].copy()
