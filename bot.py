"""
DBFarmer - the farming logic. One thread looks and clicks; the interface only reads
snapshot() and calls toggle_pause() / stop().
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import collections
import logging
import os
import threading
import time

from common import LABELS, REF_H, REF_W, image_folder
from digits import SURE, read_number
from vision import Detector, Frame, GameWindow, MotionMeter, ScreenGrabber, clip, game_area, write_image

logger = logging.getLogger("DBFarmer")

STEPS = ("Demo", "Start", "Team", "Ready", "Battle", "Results")

TAPS     = ("TapArrow", "TapArrow2")
CUTSCENE = ("StorySlide", "SkipButton")
LEVEL    = ("StartBattleButton",) + CUTSCENE
ELSEWHERE = ("InCombatIndicator", "FinishedPointer", "RematchButton", "OkBattleButton", "YesButton", "ReadyButton",
             "ContinueButton", "StoryButton")


class StopBot(Exception):
    """The user stopped the bot."""


class Resumed(Exception):
    """The user paused then resumed: the screen may have changed, look at it again."""


class EmergencyStop(Exception):
    """The mouse is in the top-left corner."""


class Mouse:
    """The only place that touches the user's mouse and keyboard."""

    def __init__(self):
        import pyautogui
        self._gui = pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.02

    def click(self, x: int, y: int):
        try:
            self._gui.moveTo(x, y)
            self._gui.mouseDown()
            time.sleep(0.06)            # an instant click can fall between two BlueStacks frames
            self._gui.mouseUp()
        except self._gui.FailSafeException:
            raise EmergencyStop() from None

    def key(self, name: str):
        try:
            self._gui.press(name)
        except self._gui.FailSafeException:
            raise EmergencyStop() from None

    def in_corner(self) -> bool:
        x, y = self._gui.position()
        return x == 0 and y == 0


class Farmer:

    def __init__(self, config: dict, window=None, grabber=None, mouse=None, clock=time.monotonic, sleep=time.sleep):
        self.config   = config
        self.window   = window  or GameWindow(config["window_name"])
        self.grabber  = grabber or ScreenGrabber()
        self.mouse    = mouse   or Mouse()
        self.detector = Detector(image_folder(config), config["confidence"])
        self.clock, self._raw_sleep = clock, sleep

        self._stop   = threading.Event()
        self._paused = threading.Event()
        self._lock   = threading.Lock()
        self._monitor, self._monitor_until = None, 0.0
        self._failures = 0              # recoveries in a row without finishing a level

        now = self.clock()
        self._started, self._paused_time = now, 0.0
        self._ui = {
            "state": "starting", "title": "Starting", "detail": "Looking for BlueStacks", "step": None,
            "battles": 0, "cutscenes": 0, "defeats": 0, "recoveries": 0, "resolution": "",
            "since": now, "finished": False,
        }
        self._ended = None                          # when the session stopped
        self._from_to = [time.strftime("%H:%M"), None]
        self._battle_times = []                     # seconds, victories only
        self._crystals = {"start": None, "end": None}
        self._open_battle = False                   # a battle was started and is not in the totals yet
        self._just_ended = False                    # the end of the battle was seen, its first screen comes next
        self._before_pause = None
        self._events = collections.deque(maxlen=60)

    # ── What the interface sees ────────────────────────────────

    def snapshot(self) -> dict:
        with self._lock:
            data = dict(self._ui)
            data["events"] = list(self._events)
        now = self.clock()
        active = max(0.0, (self._ended or now) - self._started - self._paused_time)
        levels = data["battles"] + data["cutscenes"]
        data["per_hour"] = round(levels * 3600 / active) if active > 120 and levels else None
        data["in_step"] = now - data["since"]
        data["active"] = active
        return data

    def summary(self) -> dict:
        """What the session did. See summary_lines() for the text version."""
        d = self.snapshot()
        with self._lock:
            times, start, end = list(self._battle_times), self._crystals["start"], self._crystals["end"]
        stages = d["battles"] + d["cutscenes"]
        if "CrystalPlus" not in self.detector.images:
            state = "off"
        elif start is None:
            state = "not_found" if self._crystals.get("lost") else "no_start"
        elif end is None or end["stages"] != stages:
            state = "pending"               # the bot has worked since the last count
        elif start["value"] is None or end["value"] is None:
            state = "unsure"
        else:
            state = "done"
        return {
            "stages": stages, "battles": d["battles"], "cutscenes": d["cutscenes"], "defeats": d["defeats"],
            "recoveries": d["recoveries"], "active": d["active"], "per_hour": d["per_hour"],
            "average": sum(times) / len(times) if times else None,
            "from": self._from_to[0], "to": self._from_to[1] or time.strftime("%H:%M"),
            "crystals": state, "start": start, "end": end,
            "gain": end["value"] - start["value"] if state == "done" else None,
        }

    def _show(self, title: str = None, detail: str = None, step=False, state: str = "running"):
        """Updates the status. step=False leaves the current step as it is."""
        with self._lock:
            ui = self._ui
            if title is not None and title != ui["title"]:
                ui["title"], ui["since"] = title, self.clock()
            if detail is not None:
                ui["detail"] = detail
            if step is not False:
                ui["step"] = step
            ui["state"] = state
        if detail:
            logger.debug(f"{title or ''} | {detail}")

    def _count(self, name: str):
        with self._lock:
            self._ui[name] += 1
            return self._ui[name]

    def event(self, text: str, level: int = logging.INFO):
        """A line for humans: shown in the overlay, the console and the log."""
        logger.log(level, text)
        with self._lock:
            self._events.append((time.strftime("%H:%M"), text))

    # ── Pause and stop (called from the interface) ─────────────

    def pause(self, reason: str = "Paused"):
        if self._paused.is_set() or self._stop.is_set():
            return
        with self._lock:
            self._before_pause = dict(self._ui)
        self._paused.set()
        self.event(reason)
        self._show("Paused", "Your mouse is free. Resume to continue farming.", state="paused")

    def resume(self):
        if self._paused.is_set():
            self._paused.clear()
            self.event("Resumed")

    def toggle_pause(self):
        self.resume() if self._paused.is_set() else self.pause()

    def stop(self):
        self._stop.set()
        self._paused.clear()

    @property
    def is_paused(self) -> bool:
        return self._paused.is_set()

    def _checkpoint(self):
        """Called between every action: this is where pause and stop take effect."""
        if self._stop.is_set():
            raise StopBot()
        if not self._paused.is_set() and self.mouse.in_corner():
            self.pause("Mouse in the corner, bot paused")
        if self._paused.is_set():
            began = self.clock()
            # pause() may have been overwritten by a status written at the same instant
            self._show("Paused", "Your mouse is free. Resume to continue farming.", state="paused")
            while self._paused.is_set() and not self._stop.is_set():
                self._raw_sleep(0.1)
            self._paused_time += self.clock() - began
            if self._stop.is_set():
                raise StopBot()
            raise Resumed()

    def _sleep(self, seconds: float):
        end = self.clock() + seconds
        while True:
            self._checkpoint()
            left = end - self.clock()
            if left <= 0:
                return
            self._raw_sleep(min(0.1, left))

    # ── Seeing ─────────────────────────────────────────────────

    def _look(self) -> Frame:
        """A picture of the game. Brings BlueStacks back if it was minimized or closed."""
        warned = False
        while True:
            self._checkpoint()
            rect = self.window.rect()
            if rect is not None:
                now = self.clock()
                if self._monitor is None or now > self._monitor_until:
                    self._monitor, self._monitor_until = self.grabber.monitor_of(rect), now + 5
                visible = clip(rect, self._monitor)
                area = game_area(visible, self.config.get("search_area", "center"))
                bgr = self.grabber.grab(area)
                if bgr is not None:
                    return Frame(bgr, area.left, area.top, self._monitor.height)
            elif not warned:
                warned = True
                self.event("BlueStacks is minimized or closed", logging.WARNING)
                self._show("Waiting for BlueStacks", "Open the BlueStacks window", state="trouble")
            if rect is None:
                self.window.bring_up()
            self._sleep(2)

    def _see(self, *keys, frame: Frame = None):
        """First of these buttons visible right now, in order of priority."""
        frame = frame or self._look()
        for key in keys:
            match = self.detector.find(key, frame)
            if match:
                return match
        return None

    def _wait(self, *keys, timeout: float, taps: bool = True):
        """
        Waits for the first of these buttons, in order of priority. A TAP screen that shows
        up meanwhile is cleared after 3 seconds. Returns the match, or None on timeout.
        """
        start, tapped = self.clock(), 0
        while True:
            frame = self._look()
            match = self._see(*keys, frame=frame)
            if match:
                return match
            waited = self.clock() - start
            if waited > timeout:
                logger.debug(f"Not seen after {timeout:.0f}s: {', '.join(LABELS.get(k, k) for k in keys)}")
                return None
            if taps and waited > 3 and tapped < 8:
                tap = self._see(*[t for t in TAPS if t not in keys], frame=frame)
                if tap:
                    tapped += 1
                    self._click(tap.x, tap.y)
                    continue
            self._sleep(0.3)

    def _wait_gone(self, *keys, timeout: float) -> bool:
        end = self.clock() + timeout
        while self._see(*keys):
            if self.clock() > end:
                return False
            self._sleep(0.3)
        return True

    def _settled(self, match):
        """Waits until a button stops sliding or growing, so the click lands on it. None if it left."""
        misses = 0
        for _ in range(10):
            self._sleep(0.12)
            again = self._see(match.key)
            if again is None:
                misses += 1
                if misses >= 3:
                    return None
                continue
            misses = 0
            if abs(again.x - match.x) <= 4 and abs(again.y - match.y) <= 4:
                return again
            match = again
        return match

    # ── Clicking ───────────────────────────────────────────────

    def _click(self, x: int, y: int):
        self._checkpoint()
        self.mouse.click(int(x), int(y))
        logger.debug(f"Click ({int(x)}, {int(y)})")
        self._sleep(self.config["click_delay"])

    def _press(self, match) -> bool:
        """
        Clicks a button and checks that it reacted, that is, that it left the screen.
        Clicks again if the game missed it. False if it never reacts.
        """
        match = self._settled(match)
        if match is None:
            return False                 # gone before the click: never click blindly
        for attempt in range(3):
            self._click(match.x, match.y)
            end = self.clock() + 1.8
            while True:
                again = self._see(match.key)
                if again is None:
                    return True
                if self.clock() > end:
                    break
                self._sleep(0.25)
            match = again
            logger.debug(f"[{match.key}] still there, click {attempt + 2}")
        logger.warning(f"{LABELS.get(match.key, match.key)} does not react to clicks")
        return False

    def _wait_and_press(self, key: str, timeout: float) -> bool:
        end = self.clock() + timeout
        for _ in range(3):
            match = self._wait(key, timeout=max(1.0, end - self.clock()))
            if match is None:
                return False
            if self._press(match):
                return True
        return False

    # ── Positions written in config.json ───────────────────────

    def _to_screen(self, x: float, y: float):
        """
        config.json (1920x1080) -> this screen. The game is centered and as tall as the
        screen, so height sets the size: right on 16:9 and on ultrawide or 16:10 too.
        """
        m = self._monitor
        k = m.height / REF_H
        return m.left + m.width / 2 + (x - REF_W / 2) * k, m.top + y * k

    def _slot_positions(self, marker) -> list:
        """The six team slots, placed around the marker when it is the image they were measured with."""
        slots = self.config.get("team_slots") or []
        absolute = [self._to_screen(s["x"], s["y"]) for s in slots]
        anchor = self.config.get("team_anchor")
        if not (marker and marker.key == "LegendsPointer" and isinstance(anchor, dict)):
            return absolute
        h, w = self.detector.images["LegendsPointer"].shape[:2]
        if list(anchor.get("image_size") or [w, h]) != [w, h]:
            return absolute         # another marker was captured since: its place means nothing here
        try:
            k = self._monitor.height / REF_H
            size = marker.scale / k  # 1 when maximized, smaller in a small window
            k *= 1.0 if abs(size - 1) < 0.07 else size
            placed = [(marker.x + (s["x"] - anchor["x"]) * k, marker.y + (s["y"] - anchor["y"]) * k) for s in slots]
        except (KeyError, TypeError):
            return absolute
        m = self._monitor
        inside = all(m.left < x < m.left + m.width and m.top < y < m.top + m.height for x, y in placed)
        return placed if inside else absolute

    def _click_skip(self):
        """Clicks Skip where it is seen, else at the position from config.json."""
        frame = self._look()
        pos = self.config["skip_position"]
        if pos.get("mode", "absolute") == "relative" or "x" not in pos:
            r = clip(self.window.rect() or self._monitor, self._monitor)
            x, y = r.left + r.width * pos.get("x_pct", 0.82), r.top + r.height * pos.get("y_pct", 0.06)
        else:
            x, y = self._to_screen(pos["x"], pos["y"])
        seen = self._see("SkipButton", frame=frame)
        if seen:
            near = 150 * self._monitor.height / REF_H
            if seen.score >= 0.85 or (abs(seen.x - x) < near and abs(seen.y - y) < near):
                x, y = seen.x, seen.y
        self._click(x, y)

    # ── Home screen to story ───────────────────────────────────

    def _open_story(self) -> bool:
        self._show("Opening story mode", "Waiting for the Story button", step=None)
        if not self._wait("StoryButton", timeout=60):
            return False
        self._read_crystals()
        if not self._wait_and_press("StoryButton", timeout=20):
            return False
        self._show(detail="Waiting for the Continue button")
        match = self._wait("ContinueButton", *LEVEL, timeout=60)
        if match is None:
            return False
        if match.key == "ContinueButton":
            if not self._press(match):
                return False
            match = self._wait("YesButton", *LEVEL, timeout=8)
            if match and match.key == "YesButton" and not self._press(match):
                return False
        self.event("Story mode opened")
        return True

    # ── Chrono Crystals ────────────────────────────────────────

    def _read_crystals(self):
        """
        Reads the counter of the home screen. Two pictures must give the same number. If they do
        not, the picture is kept without a number: never a wrong one.
        """
        if "CrystalPlus" not in self.detector.images:
            return
        last = value = picture = None
        for _ in range(6):
            frame = self._look()
            story = self._see("StoryButton", frame=frame)
            crop = self.detector.counter(frame, story)[0] if story else None
            if crop is not None:
                picture = crop
                read = read_number(crop)
                logger.debug(f"Crystals: {read.value} ({read.sure:.2f})")
                now = read.value if read.sure >= SURE else None
                if now is not None and now == last:
                    value = now
                    break
                last = now
            self._sleep(0.25)
        if picture is None:
            self._crystals["lost"] = True
            logger.info("The crystal counter was not found on the home screen")
            return
        with self._lock:
            stages = self._ui["battles"] + self._ui["cutscenes"]
            slot = "start" if self._crystals["start"] is None else "end"
            self._crystals[slot] = {"value": value, "picture": picture, "stages": stages, "time": time.strftime("%H:%M")}
            if slot == "start" and stages:          # first count late in the session: say from when
                self._crystals["start"]["late"] = True
        self.event(f"Chrono Crystals: {value:,}" if value is not None else "Chrono Crystals: number not readable")

    def count_crystals(self):
        """After the session: goes to the home screen to read the counter. Never leaves a battle."""
        self._stop.clear()
        with self._lock:
            self._ui["finished"] = False
        note = ""
        try:
            self._show("Counting crystals", "Going to the home screen", step=None)
            self.window.bring_up()
            self._sleep(0.5)
            if self._see("InCombatIndicator", "FinishedPointer"):
                note = "Finish the battle first, then count"
            elif self._leave_level() and self._reach_home(tries=10, leave_battle=False):
                self._read_crystals()
                if self.summary()["crystals"] == "pending":
                    note = "The crystal counter was not found"
            else:
                note = "Open the home screen yourself, then count"
        except (StopBot, Resumed, EmergencyStop):
            note = "Count cancelled"
            self._paused.clear()
        except Exception as e:
            logger.exception("Unexpected error")
            note = f"Unexpected error: {e}"
        if note:
            self.event(note)
        self._show("Stopped", note, step=None, state="stopped")
        self._stop.set()
        logger.info("\n" + "\n".join(summary_lines(self.summary())))
        with self._lock:
            self._ui["finished"] = True

    def _leave_level(self) -> bool:
        """Finishes the results screen or the cutscene where the session stopped, to be able to go home."""
        for _ in range(20):
            match = self._wait("StoryButton", "NoButton", "StartBattleButton", *TAPS, "OkBattleButton",
                               *CUTSCENE, timeout=4, taps=False)      # the screen is black between two levels
            if match is None or match.key in ("StoryButton", "NoButton", "StartBattleButton"):
                return True
            if match.key in CUTSCENE:
                if not self._cutscene():
                    return False
                self._show("Counting crystals", "Going to the home screen", step=None)
                continue
            if match.key == "OkBattleButton" and self._open_battle and not self._see("RematchButton"):
                self._won()
            self._click(match.x, match.y)
            self._sleep(0.8)
        return False

    # ── Cutscene level ─────────────────────────────────────────

    def _cutscene(self) -> bool:
        self._show("Cutscene", "Skipping it", step=None)
        for _ in range(4):
            self._click_skip()
            match = self._wait("YesButton", "StartBattleButton", timeout=4, taps=False)
            if match is None:
                continue                 # the first tap only wakes the buttons up
            if match.key == "YesButton" and not self._press(match):
                return False
            self._count("cutscenes")
            self.event("Cutscene skipped")
            self._wait_gone(*CUTSCENE, timeout=4)
            return True
        return False

    # ── Battle level ───────────────────────────────────────────

    def _uncheck_demo(self) -> bool:
        """Play Demo must be off, or the game plays the battle for show and gives nothing."""
        start = self.clock()
        while self.clock() - start < 20:
            frame = self._look()
            box = self._see("DemoCheckmark", "DemoChecked", frame=frame)
            if box and box.key == "DemoCheckmark":
                return True
            if box:
                self._click(box.x, box.y)
                self.event("Play Demo unchecked")
                self._sleep(0.8)
                continue
            if self.clock() - start > 8 and self._see("StartBattleButton", frame=frame):
                logger.info("No Play Demo box on this level, starting anyway")
                return True
            self._sleep(0.4)
        return False

    def _pick_team(self) -> bool:
        marker = self._wait("LegendsPointer", "ReadyButton", timeout=30)
        if marker is None:
            return False
        if marker.key == "ReadyButton":
            marker = self._wait("LegendsPointer", timeout=2.5, taps=False)
        else:
            marker = self._settled(marker)
        self._sleep(0.3)
        slots = self._slot_positions(marker)
        for i, (x, y) in enumerate(slots):
            self._show(detail=f"Slot {i + 1} of {len(slots)}")
            self._click(x, y)
            if i == 2:
                self._sleep(0.5)
        self._sleep(1.0)
        return True

    def _battle(self) -> bool:
        began = self.clock()
        self._show("Preparing the battle", "Checking Play Demo", step=0)
        if not self._uncheck_demo():
            return False
        self._show(detail="Starting the battle", step=1)
        if not self._wait_and_press("StartBattleButton", timeout=30):
            return False
        self._show(detail="Waiting for the team screen", step=2)
        if not self._pick_team():
            return False
        self._show(detail="Confirming the team", step=3)
        if not self._wait_and_press("ReadyButton", timeout=30):
            return False
        self._open_battle = True
        self.event("Battle started")
        return self._fight() and self._results(began)

    def _fight(self) -> bool:
        """Waits for the end of the battle. False if it lasts too long or the game freezes."""
        self._show("Battle in progress", "Waiting for the end of the battle", step=4)
        start, results_seen = self.clock(), 0
        motion = MotionMeter(self.clock)
        while self.clock() - start < self.config["combat_timeout"]:
            frame = self._look()
            end = self._see("FinishedPointer", frame=frame)
            if end:
                self._just_ended = True
                self._click(end.x, end.y)
                return True
            # The banner can be missed: the results screen, seen twice in a row, counts too
            if self.clock() - start > 8 and not self._see("InCombatIndicator", frame=frame) \
                    and self._see("OkBattleButton", "RematchButton", frame=frame):
                results_seen += 1
                if results_seen >= 2:
                    return True
            else:
                results_seen = 0
            still, limit = motion.update(frame), self.config["anti_stuck_delay"]
            if limit and still > max(20, limit):
                self.event(f"The game has not moved for {still:.0f} seconds", logging.WARNING)
                return False
            self._sleep(self.config["loop_delay"])
        self.event("The battle lasts too long", logging.WARNING)
        return False

    def _won(self, began: float = None):
        """Adds a victory to the totals."""
        took = ""
        if began is not None:
            seconds = self.clock() - began
            took = f" in {fmt_time(seconds)}"
            with self._lock:
                self._battle_times.append(seconds)
        self._open_battle = False
        self.event(f"Battle {self._count('battles')} finished{took}")

    def _results(self, began: float = None) -> bool:
        """From the end of the battle to the next level. A victory counts even if the bot is stopped here."""
        self._open_battle, self._victory = True, False
        try:
            return self._collect(began)
        except (StopBot, Resumed):
            if self._open_battle and self._victory:
                self._won(began)
            raise

    def _collect(self, began: float = None) -> bool:
        """
        The number of OK and TAP screens changes (level up, missions, rewards), so the bot reacts
        to what it sees instead of counting.

        Defeat or victory: Rematch on the very first screen after the battle is a defeat, and the bot
        plays it again. The last screen of a victory has a Rematch button too: from the second
        screen on, or if the end of the battle was missed, OK always goes first.
        """
        self._show("Results", "Collecting rewards", step=5)
        first_screen, self._just_ended = self._just_ended, False
        if first_screen:
            self._sleep(2.0)            # time for all the buttons to appear
        rematches = clicks = taps = 0
        lost = None                     # not known until the first screen
        last_seen, alone_since = self.clock(), None
        while clicks < 25:
            frame = self._look()
            keys = ("YesButton",) + (TAPS if taps < 12 else ()) + ("OkBattleButton",) + LEVEL + ("RematchButton",)
            match = self._see(*keys, frame=frame)
            if match is None:
                if self.clock() - last_seen > 25:
                    return False
                self._sleep(0.4)
                continue
            last_seen = self.clock()

            defeat = None
            if first_screen:
                first_screen = False
                defeat = match if match.key == "RematchButton" else self._see("RematchButton", frame=frame)
            if defeat and rematches < self.config["max_rematches"]:
                match = defeat
            elif match.key == "RematchButton":
                alone_since = alone_since or self.clock()
                if self.clock() - alone_since < 4:      # OK may still be on its way
                    self._sleep(0.4)
                    continue
                if rematches >= self.config["max_rematches"]:
                    self.event("Lost too many times: this team may be too weak for the level", logging.WARNING)
                    self._open_battle = False
                    return False

            if match.key == "RematchButton":
                rematches += 1
                self._count("defeats")
                self.event("Defeat, rematch")
                self._save_shot(frame, "defeat")
                if not (self._press(match) and self._fight()):
                    return False
                self._show("Results", "Collecting rewards", step=5)
                lost, last_seen, alone_since = None, self.clock(), None
                first_screen, self._just_ended = self._just_ended, False
                if first_screen:
                    self._sleep(2.0)
                continue
            alone_since = None

            if match.key in TAPS or match.key == "OkBattleButton":
                match = self._settled(match)
                if match is None:
                    continue
                if lost is None:        # Rematch on the very first screen: probably a defeat
                    lost = match.key == "OkBattleButton" and bool(self._see("RematchButton"))
                clicks += 1
                taps += match.key in TAPS
                self._victory |= match.key == "OkBattleButton" and not lost
                self._click(match.x, match.y)       # the next screen may show the same button
                self._sleep(0.4)
                continue

            if match.key == "YesButton":            # "go to the next level?": only after a victory
                lost = False
                if not self._press(match):
                    return False
            if lost:
                self._open_battle = False
                self._count("defeats")
                self.event("Defeat, trying the level again")
                return True
            self._won(began)
            return True
        return False

    # ── Recovery ───────────────────────────────────────────────

    def _recover(self) -> bool:
        """Looks at the screen and carries on from there. Goes back to the home screen as a last resort."""
        self._failures += 1
        self._count("recoveries")
        self._show("Finding its way back", "Looking at the screen", step=None)
        self._sleep(1.0)
        frame = self._look()

        if self._failures % 3 == 0:
            self._save_shot(frame)
        if self._failures >= 6:
            self._show("Needs your help", "Check the game, then leave it on the home screen", state="trouble")
            self.event("Still stuck, trying again in 30 seconds", logging.WARNING)
            self._sleep(30)
            frame = self._look()
        if self._failures >= 3:
            return self._to_home()

        match = self._see("InCombatIndicator", "FinishedPointer", "YesButton", "RematchButton", *TAPS,
                          "OkBattleButton", "ReadyButton", *LEVEL, "ContinueButton", "StoryButton", frame=frame)
        key = match.key if match else None
        logger.info(f"Recovery {self._failures}: {'sees ' + LABELS[key] if key else 'unknown screen'}")

        if key == "InCombatIndicator":
            return (self._fight() and self._results()) or self._to_home()
        if key == "FinishedPointer":
            self._just_ended = True
            self._click(match.x, match.y)
            return self._results() or self._to_home()
        if key in ("RematchButton", "OkBattleButton"):
            return self._results() or self._to_home()
        if key in TAPS:
            self._click(match.x, match.y)
            return True
        if key in ("YesButton", "ContinueButton"):
            return self._press(match) or self._to_home()
        if key == "ReadyButton":
            # Clicking the slots again would remove the characters: go back and start clean
            self._go_back()
            return bool(self._wait("StartBattleButton", timeout=6)) or self._to_home()
        if key in LEVEL:
            return True                  # the main loop handles it
        if key == "StoryButton":
            return self._open_story() or self._to_home()
        return self._to_home()

    def _go_back(self):
        back = self._see("BackButton")
        if back:
            self._click(back.x, back.y)
        else:
            self.window.bring_up()       # Escape goes to the window in front: make sure it is the game
            self.mouse.key("escape")
        self._sleep(1.2)

    def _to_home(self) -> bool:
        self._show("Going back home", "Looking for the home screen", step=None)
        self.event("Going back to the home screen", logging.WARNING)
        if self._reach_home():
            return self._open_story()
        self.event("Could not reach the home screen", logging.WARNING)
        return False

    def _reach_home(self, tries: int = 15, leave_battle: bool = True) -> bool:
        quit_battle = ("QuitBattleButton",) if leave_battle else ()
        for _ in range(tries):
            frame = self._look()
            match = self._see("StoryButton", *quit_battle, "NoButton", *TAPS, "HomeButton", frame=frame)
            if match is None:
                self._go_back()
                continue
            if match.key == "StoryButton":
                return True
            self._click(match.x, match.y)
            self._sleep(1.2)
        return False

    def _save_shot(self, frame: Frame, why: str = "stuck"):
        """Keeps a picture of the screen next to the log: useful in a bug report."""
        for handler in logger.handlers:
            path = getattr(handler, "baseFilename", None)
            if path:
                name = os.path.join(os.path.dirname(path), time.strftime(f"{why}_%Y-%m-%d_%H-%M-%S.png"))
                if write_image(name, frame.bgr):
                    logger.info(f"Screenshot saved: {name}")
                return

    # ── Main loop ──────────────────────────────────────────────

    def _connect(self):
        """Waits for BlueStacks, puts it in front, reports what the bot sees."""
        if self.detector.missing:
            names = ", ".join(LABELS[k] for k in self.detector.missing)
            self.event(f"Missing images: {names}", logging.WARNING)
        if self.window.find() is None:
            self._show("Waiting for BlueStacks", "Open BlueStacks and start the game", state="trouble")
            self.event("BlueStacks not found, waiting for it", logging.WARNING)
            titles = getattr(self.window, "open_titles", list)()
            logger.info(f"Looking for a window named '{self.config['window_name']}'. Open windows: {titles}")
            while self.window.find() is None:
                self._sleep(2)
        self.window.bring_up(maximize=True)
        self._sleep(0.5)
        frame = self._look()
        m = self._monitor
        with self._lock:
            self._ui["resolution"] = f"{m.width}x{m.height}"
        logger.info(f"BlueStacks found, screen {m.width}x{m.height}, game picture {frame.w}x{frame.h}")

    def _turn(self):
        """One level."""
        self._show("Looking for the next level", "Battle or cutscene", step=None)
        match = self._wait(*LEVEL, timeout=10) or self._wait(*LEVEL, *ELSEWHERE, timeout=35)
        if match is None or match.key not in LEVEL:
            done = False
        elif match.key == "StartBattleButton":
            done = self._battle()
        else:
            done = self._cutscene()
        if done:
            self._failures = 0
        else:
            self._recover()

    def run(self):
        """Runs until stop(). Never raises."""
        try:
            recheck, connected = True, False
            while True:
                try:
                    if not connected:
                        self._connect()
                        connected = True
                    if recheck:              # first start, or after a pause: start from any screen
                        recheck = False
                        self._show("Looking at the screen", "Start from anywhere in the game", step=None)
                        match = self._wait(*LEVEL, *ELSEWHERE, timeout=20)
                        if match and match.key == "StoryButton":
                            self._open_story()
                    self._turn()
                except Resumed:
                    self.window.bring_up()
                    self._failures, recheck = 0, True
                except EmergencyStop:
                    self.pause("Mouse in the corner, bot paused")
                except StopBot:
                    raise
                except Exception as e:
                    logger.exception("Unexpected error")
                    self.event(f"Unexpected error: {e}", logging.ERROR)
                    self._show("Unexpected error", "Trying again", state="trouble")
                    self._sleep_after_error()
        except StopBot:
            pass
        finally:
            self._ended = self.clock()
            self._from_to[1] = time.strftime("%H:%M")
            self._show("Stopped", "", step=None, state="stopped")
            logger.info("\n" + "\n".join(summary_lines(self.summary())))
            with self._lock:
                self._ui["finished"] = True

    def _sleep_after_error(self):
        try:
            self._sleep(3)
        except Resumed:
            pass


def fmt_time(seconds: float) -> str:
    seconds = int(max(0, seconds))
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def crystal_text(s: dict) -> str:
    """The crystal line of the summary."""
    if s["crystals"] == "done":
        since = f", since {s['start']['time']}" if s["start"].get("late") else ""
        return f"{s['gain']:+,} ({s['start']['value']:,} to {s['end']['value']:,}{since})"
    return {"off": "not counted, the image of the + button is missing",
            "not_found": "not counted, the counter was not found",
            "no_start": "not counted, start the bot from the home screen",
            "pending": "not counted yet",
            "unsure": "the number could not be read"}[s["crystals"]]


def summary_lines(s: dict) -> list:
    """The session summary, for the console and the log."""
    line = "=" * 58
    rows = [("Story stages", str(s["stages"])), ("  Battles won", str(s["battles"])), ("  Cutscenes", str(s["cutscenes"])),
            ("Chrono Crystals", crystal_text(s)),
            ("Stages per hour", str(s["per_hour"] or "-")),
            ("Average battle", fmt_time(s["average"]) if s["average"] else "-"),
            ("Defeats", str(s["defeats"])), ("Recoveries", str(s["recoveries"]))]
    return [line, f"  Session summary: {s['from']} to {s['to']}, ran for {fmt_time(s['active'])}", line,
            *(f"  {name:<18}{value}" for name, value in rows), line]
