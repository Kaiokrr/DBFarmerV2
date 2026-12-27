"""
DBFarmer - eyes of the bot: finds the BlueStacks window, grabs it, recognises buttons,
measures movement. Nothing in this file clicks.
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import namedtuple

import cv2
import numpy as np

from common import BUTTONS, REF_H

logger = logging.getLogger("DBFarmer")

Match = namedtuple("Match", "key score x y w h scale")   # x, y = center, absolute screen pixels
Rect  = namedtuple("Rect", "left top width height")

META_FILE = "images.json"     # screen height each image was captured on


# ─────────────────────────────────────────────────────────────
#  FILES  (cv2.imread / imwrite fail on Windows paths with accents)
# ─────────────────────────────────────────────────────────────

def read_image(path: str):
    try:
        data = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except (OSError, cv2.error):
        return None


def write_image(path: str, bgr) -> bool:
    try:
        ok, data = cv2.imencode(".png", bgr)
        if ok:
            data.tofile(path)
        return bool(ok)
    except (OSError, cv2.error) as e:
        logger.warning(f"Could not write {os.path.basename(path)}: {e}")
        return False


def load_meta(folder: str) -> dict:
    try:
        with open(os.path.join(folder, META_FILE), "r", encoding="utf-8") as f:
            meta = json.load(f)
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def save_meta(folder: str, meta: dict):
    try:
        with open(os.path.join(folder, META_FILE), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, sort_keys=True)
    except OSError as e:
        logger.warning(f"Could not write {META_FILE}: {e}")


# ─────────────────────────────────────────────────────────────
#  WINDOW
# ─────────────────────────────────────────────────────────────

FALLBACK_NAMES = ("BlueStacks App Player", "BlueStacks")
NOT_THE_GAME   = ("bluestacks x", "multi instance", "multi-instance", "bluestacks services", "bluestacks store")


def pick_window(windows, wanted: str):
    """
    Best BlueStacks window in a list. A plain "contains" search also catches a browser
    tab or a folder with BlueStacks in its title, so exact titles win, then prefixes.
    """
    names = [wanted.strip().lower()] + [n.lower() for n in FALLBACK_NAMES]
    best, best_rank = None, None
    for win in windows:
        try:
            title = (win.title or "").strip().lower()
            area = max(0, win.width) * max(0, win.height)
        except Exception:
            continue
        if not title or any(title.startswith(bad) for bad in NOT_THE_GAME):
            continue
        for i, name in enumerate(names):
            if not name:
                continue
            if title == name:
                rank = (3, -i, area)
            elif title.startswith(name):
                rank = (2, -i, area)
            elif i == 0 and name in title and not title.endswith(BROWSERS):
                rank = (1, -i, area)
            else:
                continue
            if best_rank is None or rank > best_rank:
                best, best_rank = win, rank
            break
    return best


BROWSERS = ("google chrome", "mozilla firefox", "microsoft edge", "microsoft\u200b edge", "opera", "brave", "vivaldi",
            "file explorer", "explorateur de fichiers")


class GameWindow:
    """The BlueStacks window. Every method survives the window being closed or minimized."""

    def __init__(self, name: str):
        self.name = name
        self._win = None

    def find(self):
        import pygetwindow
        try:
            self._win = pick_window(pygetwindow.getAllWindows(), self.name)
        except Exception as e:
            logger.debug(f"Window search failed: {e}")
            self._win = None
        return self._win

    @staticmethod
    def open_titles() -> list:
        import pygetwindow
        try:
            return sorted({w.title.strip() for w in pygetwindow.getAllWindows() if w.title.strip()})
        except Exception:
            return []

    def rect(self) -> Rect | None:
        """Position on screen, or None if the window is closed or minimized."""
        for _ in range(2):
            win = self._win or self.find()
            if win is None:
                return None
            try:
                r = Rect(int(win.left), int(win.top), int(win.width), int(win.height))
                # Minimized windows sit at -32000,-32000 with a tiny size
                if r.left <= -30000 or r.width < 200 or r.height < 200:
                    return None
                return r
            except Exception:
                self._win = None      # handle is dead: BlueStacks was restarted
        return None

    def bring_up(self, maximize: bool = False) -> bool:
        """Restores the window if minimized and puts it in front. Each step is independent."""
        win = self.find()
        if win is None:
            return False
        steps = []
        try:
            if win.isMinimized:
                steps.append(win.restore)
        except Exception:
            pass
        if maximize:
            steps.append(win.maximize)
        steps.append(win.activate)
        for step in steps:
            try:
                step()
            except Exception as e:   # pygetwindow raises even on success ("Error code 0")
                logger.debug(f"Window step ignored: {e}")
            time.sleep(0.15)
        return self.rect() is not None


class ScreenGrabber:
    """Fast multi-monitor screenshots. One mss instance per thread, as Windows requires."""

    def __init__(self):
        self._local = threading.local()

    def _sct(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            import mss
            sct = self._local.sct = (getattr(mss, "MSS", None) or mss.mss)()
        return sct

    def monitors(self) -> list:
        return [Rect(m["left"], m["top"], m["width"], m["height"]) for m in self._sct().monitors[1:]]

    def monitor_of(self, rect: Rect | None) -> Rect:
        """The monitor that shows most of a window (the first one by default)."""
        monitors = self.monitors()
        if rect is None:
            return monitors[0]

        def overlap(m):
            w = min(m.left + m.width, rect.left + rect.width) - max(m.left, rect.left)
            h = min(m.top + m.height, rect.top + rect.height) - max(m.top, rect.top)
            return max(0, w) * max(0, h)
        return max(monitors, key=overlap)

    def grab(self, rect: Rect):
        """BGR image of an area, or None."""
        try:
            shot = self._sct().grab({"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height})
            return np.asarray(shot)[:, :, :3].copy()
        except Exception as e:
            logger.debug(f"Screenshot failed: {e}")
            self._local.sct = None    # screen locked, resolution changed...: start fresh next time
            return None


def clip(rect: Rect, inside: Rect) -> Rect:
    left, top = max(rect.left, inside.left), max(rect.top, inside.top)
    right  = min(rect.left + rect.width,  inside.left + inside.width)
    bottom = min(rect.top + rect.height, inside.top + inside.height)
    return Rect(left, top, max(1, right - left), max(1, bottom - top))


def game_area(rect: Rect, mode: str = "center") -> Rect:
    """
    The game is a portrait picture in the middle of a landscape window. Looking only there
    is twice as fast and ignores ads, the BlueStacks side bar and the overlay.
    """
    wide = int(rect.height * 0.80)
    if mode != "center" or rect.width <= wide:
        return rect
    return Rect(rect.left + (rect.width - wide) // 2, rect.top, wide, rect.height)


# ─────────────────────────────────────────────────────────────
#  FRAME
# ─────────────────────────────────────────────────────────────

class Frame:
    """One screenshot, with the smaller versions computed once and only if needed."""

    COARSE_H = 540

    def __init__(self, bgr, left: int = 0, top: int = 0, screen_h: int = 0):
        self.bgr, self.left, self.top = bgr, left, top
        self.h, self.w = bgr.shape[:2]
        self.screen_h = screen_h or self.h
        self.factor = min(1.0, self.COARSE_H / self.h)
        self._small = None

    @property
    def small(self):
        if self._small is None:
            gray = cv2.cvtColor(self.bgr, cv2.COLOR_BGR2GRAY)
            self._small = cv2.resize(gray, None, fx=self.factor, fy=self.factor, interpolation=cv2.INTER_AREA)
        return self._small


# ─────────────────────────────────────────────────────────────
#  MOVEMENT
# ─────────────────────────────────────────────────────────────

class MotionMeter:
    """
    Knows for how long the screen has been still. It compares every frame with the last one
    that moved, on a small blurred picture, and counts the share of pixels that changed:
    a blinking icon or video noise does not hide a frozen game any more.
    """

    SIZE      = (108, 192)
    PIXEL     = 14        # gray levels
    MIN_SHARE = 0.004     # 0.4% of the picture

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.reset()

    def reset(self):
        self._ref = None
        self._since = self._clock()
        self.share = 1.0

    def update(self, frame: Frame) -> float:
        """Feeds a frame, returns the number of seconds without movement."""
        tiny = cv2.GaussianBlur(cv2.resize(frame.small, self.SIZE, interpolation=cv2.INTER_AREA), (3, 3), 0)
        if self._ref is not None:
            self.share = float(np.mean(cv2.absdiff(tiny, self._ref) > self.PIXEL))
        if self._ref is None or self.share >= self.MIN_SHARE:
            self._ref = tiny
            self._since = self._clock()
        return self._clock() - self._since


# ─────────────────────────────────────────────────────────────
#  BUTTON RECOGNITION
# ─────────────────────────────────────────────────────────────

# Buttons that look alike (same shape and color, only the word changes). With a plain
# template match "Yes" scores 0.79 on an OK button and "Quit" 0.86 on a No button, both
# above the 0.75 threshold. For these, the part that differs decides.
WORD = (0.27, 0.18, 0.73, 0.82)      # x0, y0, x1, y1 as shares of the image
LOOKALIKES = (
    (WORD,                  ("YesButton", "OkBattleButton", "ReadyButton")),
    (WORD,                  ("NoButton", "QuitBattleButton", "RematchButton")),
    (WORD,                  ("SkipButton", "StorySlide")),
    ((0.0, 0.0, 0.28, 1.0), ("DemoCheckmark", "DemoChecked")),
)
GROUP_OF = {key: group for group in LOOKALIKES for key in group[1]}
MIN_WORD_SCORE = 0.60

# Opaque buttons: when a popup opens, the ones behind it are darkened. A normalized match
# does not see brightness, so the bot used to click buttons behind popups.
OPAQUE = {"StoryButton", "ContinueButton", "StartBattleButton", "LegendsPointer", "ReadyButton",
          "OkBattleButton", "RematchButton", "YesButton", "NoButton", "QuitBattleButton", "HomeButton"}
MIN_BRIGHTNESS = 0.62

# Buttons that are not rectangles, or see-through: the artwork around them changes, so only
# the part that never changes is compared. x0, y0, x1, y1 as shares of the image.
CENTER = {
    "StoryButton": (0.18, 0.26, 0.74, 0.92),
    "HomeButton":  (0.18, 0.12, 0.86, 0.88),
    "BackButton": (0.16, 0.16, 0.84, 0.84),
    "TapArrow":   (0.32, 0.00, 0.68, 1.00),
    "SkipButton": (0.20, 0.08, 0.80, 0.92),
    "StorySlide": (0.20, 0.08, 0.80, 0.92),
}

# Thresholds that differ from the "confidence" setting
#   AUTO ON is yellow on orange, with very little contrast
#   Back sits on changing artwork
#   Rematch must not be guessed: it tells a defeat from a victory
OWN_THRESHOLD = {"InCombatIndicator": 0.62, "BackButton": 0.62, "RematchButton": 0.80}

LADDER = (1.0, 0.94, 1.06, 0.88, 1.12)


# The crystal counter on the home screen, in pixels of a 1080p screen
STORY_TO_PLUS = (395, -738)          # from the Story button to the yellow + of the crystals
NUMBER = (-88, -1.5, 12)             # beside the +: left and right from its edge, half of the height


class Detector:

    def __init__(self, folder: str, confidence: float = 0.75):
        self.folder = folder
        self.confidence = confidence
        self.images, self.missing = {}, []
        self.meta = {}
        self._scale = {}        # key -> scale that worked last time
        self._resized = {}      # (key, scale) -> resized template
        self._last_h = None
        self.load()

    # ── Images ─────────────────────────────────────────────────

    def load(self):
        self.images, self.missing = {}, []
        self.meta = load_meta(self.folder)
        self._scale.clear()
        self._resized.clear()
        for key, spec in BUTTONS.items():
            img = read_image(os.path.join(self.folder, spec[0]))
            if img is None or min(img.shape[:2]) < 8:
                self.missing.append(key)
            else:
                if key in CENTER:
                    h, w = img.shape[:2]
                    x0, y0, x1, y1 = CENTER[key]
                    img = img[int(h * y0):int(np.ceil(h * y1)), int(w * x0):int(np.ceil(w * x1))].copy()
                self.images[key] = img

    def threshold_of(self, key: str) -> float:
        return OWN_THRESHOLD.get(key, self.confidence)

    def _template(self, key: str, scale: float, gray: bool = False):
        """Template at a given scale, cached. None if it becomes too small to mean anything."""
        slot = (key, round(scale, 3), gray)
        if slot not in self._resized:
            if len(self._resized) > 1500:
                self._resized.clear()
            img = self.images[key]
            h, w = img.shape[:2]
            size = (max(1, round(w * scale)), max(1, round(h * scale)))
            if min(size) < 7:
                return None
            out = img if size == (w, h) else cv2.resize(
                img, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
            self._resized[slot] = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY) if gray else out
        return self._resized[slot]

    def _base_scales(self, key: str, frame: Frame) -> list:
        """Plausible sizes of a button: window height, then screen height, then the image as it is."""
        captured_h = self.meta.get(BUTTONS[key][0])
        ref = captured_h if isinstance(captured_h, (int, float)) and captured_h > 0 else REF_H
        options = [frame.h / ref, frame.screen_h / ref]
        if not captured_h:
            options.append(1.0)      # recaptured with an older version, on an unknown screen
        bases = []
        for s in options:
            if all(abs(s / b - 1) > 0.05 for b in bases):
                bases.append(s)
        return bases

    # ── Matching ───────────────────────────────────────────────

    @staticmethod
    def _peak(image, template):
        """Best score and position of a template in an image."""
        if template is None or template.shape[0] > image.shape[0] or template.shape[1] > image.shape[1]:
            return -1.0, (0, 0)
        result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0))
        return (float(score), loc) if score <= 1.001 else (-1.0, (0, 0))

    def _refine(self, key, frame, scale, cx, cy, reach):
        """Full resolution, in color, around (cx, cy). Returns (score, scale, x, y, w, h)."""
        best = (-1.0, scale, 0, 0, 1, 1)

        def attempt(s):
            nonlocal best
            tpl = self._template(key, s)
            if tpl is None:
                return
            th, tw = tpl.shape[:2]
            x0 = int(max(0, cx - tw / 2 - reach)); y0 = int(max(0, cy - th / 2 - reach))
            x1 = int(min(frame.w, cx + tw / 2 + reach + 1)); y1 = int(min(frame.h, cy + th / 2 + reach + 1))
            score, (lx, ly) = self._peak(frame.bgr[y0:y1, x0:x1], tpl)
            if score > best[0]:
                best = (score, s, x0 + lx, y0 + ly, tw, th)

        for step in (1.0, 0.97, 1.03):
            attempt(scale * step)
        if best[0] > 0.45:
            around = best[1]
            for step in (0.985, 1.015):
                attempt(around * step)
        return best

    def _search(self, key: str, frame: Frame):
        """Best place for a button in the frame, whatever its score."""
        known = self._scale.get(key)
        if known:
            scales = [known, known * 0.95, known * 1.05]
        else:
            scales = [b * step for b in self._base_scales(key, frame) for step in LADDER]

        spots = []
        for s in scales:
            tpl = self._template(key, s * frame.factor, gray=True)
            if tpl is None:
                continue
            score, (x, y) = self._peak(frame.small, tpl)
            if score > 0.35:
                spots.append((score, s, (x + tpl.shape[1] / 2) / frame.factor, (y + tpl.shape[0] / 2) / frame.factor))
        spots.sort(reverse=True)

        best, seen = (-1.0, 1.0, 0, 0, 1, 1), []
        for _, s, cx, cy in spots:
            if any(abs(cx - ox) < 8 and abs(cy - oy) < 8 and abs(s / os_ - 1) < 0.04 for os_, ox, oy in seen):
                continue
            seen.append((s, cx, cy))
            found = self._refine(key, frame, s, cx, cy, reach=max(5, 3 / frame.factor))
            if found[0] > best[0]:
                best = found
            if best[0] > 0.93 or len(seen) >= 4:
                break
        return best

    # ── Checks after a match ───────────────────────────────────

    def _why_not(self, key: str, frame: Frame, found) -> str | None:
        """Reason to refuse a match that passed the threshold, or None if it is good."""
        _, scale, x, y, w, h = found
        patch = frame.bgr[y:y + h, x:x + w]
        tpl = self._template(key, scale)

        # A flat area can produce a perfect but meaningless score
        if float(patch.std()) < 0.35 * float(tpl.std()):
            return "flat area"

        if key in OPAQUE and float(patch.mean()) < MIN_BRIGHTNESS * float(tpl.mean()):
            return "darkened, behind a popup"

        group = GROUP_OF.get(key)
        if group:
            box, members = group
            own = self._word_score(key, scale, frame, x, y, w, h, box)
            if own < MIN_WORD_SCORE:
                return f"different text ({own:.2f})"
            own_base = self._base_scales(key, frame)[0]
            for other in members:
                if other == key or other not in self.images:
                    continue
                ratio = self._base_scales(other, frame)[0] / own_base
                if self._word_score(other, scale * ratio, frame, x, y, w, h, box) > own:
                    return f"it is {BUTTONS[other][1]}"
        return None

    def _word_score(self, key, scale, frame, x, y, w, h, box) -> float:
        """How well the part that differs (the word, the checkbox) matches at this place."""
        x0, y0, x1, y1 = box
        mx, my = w * 0.10, h * 0.22
        ax, ay = int(max(0, x + w * x0 - mx)), int(max(0, y + h * y0 - my))
        bx, by = int(min(frame.w, x + w * x1 + mx + 1)), int(min(frame.h, y + h * y1 + my + 1))
        area = frame.bgr[ay:by, ax:bx]
        best = -1.0
        for step in (1.0, 0.97, 1.03):
            tpl = self._template(key, scale * step)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            crop = tpl[int(th * y0):int(np.ceil(th * y1)), int(tw * x0):int(np.ceil(tw * x1))]
            best = max(best, self._peak(area, crop)[0])
        return best

    # ── Public ─────────────────────────────────────────────────

    def probe(self, key: str, frame: Frame, threshold: float | None = None):
        """(match or None, best score, reason). The capture tool shows the last two."""
        if key not in self.images:
            return None, 0.0, "no image"
        if frame.h != self._last_h:          # window resized: sizes learned before are wrong
            self._scale.clear()
            self._last_h = frame.h
        threshold = self.threshold_of(key) if threshold is None else threshold

        found = self._search(key, frame)
        if found[0] < threshold and key in self._scale:
            del self._scale[key]             # learned size may be wrong: try all of them again
            found = self._search(key, frame)
        score, scale, x, y, w, h = found
        if score < threshold:
            return None, max(0.0, score), "not on screen"
        reason = self._why_not(key, frame, found)
        if reason:
            logger.debug(f"[{key}] {score:.2f} refused: {reason}")
            return None, score, reason
        if score >= 0.82:
            self._scale[key] = scale
        match = Match(key, score, frame.left + x + w // 2, frame.top + y + h // 2, w, h, scale)
        logger.debug(f"[{key}] {score:.2f} at ({match.x},{match.y}) scale {scale:.2f}")
        return match, score, "found"

    def counter(self, frame: Frame, story: Match):
        """
        (picture of the number of Chrono Crystals or None, score of the + button). There is a
        second + for the energy: the Story button tells which one is right.
        """
        if "CrystalPlus" not in self.images:
            return None, 0.0
        k = story.scale * (self._captured_height("StoryButton") / REF_H)       # size of the game, 1 at 1080p
        size = k * REF_H / self._captured_height("CrystalPlus")
        cx = story.x - frame.left + STORY_TO_PLUS[0] * k
        cy = story.y - frame.top + STORY_TO_PLUS[1] * k
        found = max((self._refine("CrystalPlus", frame, size * step, cx, cy, reach=38 * k) for step in (0.95, 1.0, 1.05)),
                    key=lambda f: f[0])
        score, _, x, y, _, h = found
        if score < 0.75:
            return None, max(0.0, score)
        x0, x1, half = (v * k for v in NUMBER)
        x0, x1 = round(x + x0), round(x + x1)
        y0, y1 = round(y + h / 2 - half), round(y + h / 2 + half)
        if x0 < 0 or y0 < 0:
            return None, score
        picture = frame.bgr[y0:y1, x0:x1]
        # The + touches the number: some room is needed to see where the last digit ends
        return cv2.copyMakeBorder(picture, 0, 0, 0, max(1, (y1 - y0) // 2), cv2.BORDER_CONSTANT, value=(240, 240, 240)), score

    def _captured_height(self, key: str) -> float:
        height = self.meta.get(BUTTONS[key][0])
        return height if isinstance(height, (int, float)) and height > 0 else REF_H

    def find(self, key: str, frame: Frame, threshold: float | None = None) -> Match | None:
        return self.probe(key, frame, threshold)[0]
