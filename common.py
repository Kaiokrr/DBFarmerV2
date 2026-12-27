"""
DBFarmer - shared pieces: version, links, paths, settings, logging, button list.
https://github.com/Kaiokrr/DBFarmerV2
"""

from __future__ import annotations

import copy
import ctypes
import datetime
import glob
import json
import logging
import os
import sys
import tempfile

VERSION     = "2.1.0"
AUTHOR      = "Kaiokrr"
AUTHOR_URL  = "https://github.com/Kaiokrr"
PROJECT_URL = "https://github.com/Kaiokrr/DBFarmerV2"
UPSTREAM_URL = "https://github.com/LUXTACO/DBFarmer"

# Everything is resolved from this folder, never from the current directory:
# the bot also works from a shortcut or a "Run as administrator" prompt.
APP_DIR     = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

# Every coordinate in config.json is written for a 1920x1080 screen.
REF_W, REF_H = 1920, 1080

# ─────────────────────────────────────────────────────────────
#  SETTINGS
# ─────────────────────────────────────────────────────────────

DEFAULT_CONFIG = {
    "window_name": "BlueStacks App Player",
    "image_folder": "images",
    "confidence": 0.75,
    "loop_delay": 1.0,
    "click_delay": 0.5,
    "anti_stuck_delay": 60.0,
    "combat_timeout": 600,
    "max_rematches": 2,
    "search_area": "center",
    "overlay_enabled": True,
    "pause_key": "F8",
    "check_updates": True,
    "log_level": "INFO",
    "skip_position": {"mode": "absolute", "x": 1120, "y": 70},
    "team_slots": [
        {"x": 845,  "y": 631},
        {"x": 945,  "y": 631},
        {"x": 1045, "y": 631},
        {"x": 845,  "y": 731},
        {"x": 945,  "y": 731},
        {"x": 1045, "y": 731},
    ],
    # Where legendspointer.png sits when the slots above are right. The bot finds it
    # on screen and places the slots around it. image_size ties it to one capture.
    "team_anchor": {"x": 1145, "y": 541, "image_size": [81, 29]},
}

logger = logging.getLogger("DBFarmer")


def load_config() -> dict:
    """Reads config.json over the defaults. Never destroys a file it cannot read."""
    config = copy.deepcopy(DEFAULT_CONFIG)
    if not os.path.exists(CONFIG_PATH):
        save_config(config)
        return config
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            user = json.load(f)
        if not isinstance(user, dict):
            raise ValueError("config.json must contain a JSON object")
    except (OSError, ValueError) as e:
        logger.error(f"config.json cannot be read ({e}). Using default settings, your file is untouched.")
        return config

    config.update(user)

    # Slots measured by hand before 2.1 have no anchor: use them exactly as written.
    if "team_anchor" not in user and user.get("team_slots", DEFAULT_CONFIG["team_slots"]) != DEFAULT_CONFIG["team_slots"]:
        config["team_anchor"] = None

    for key in ("confidence", "loop_delay", "click_delay", "anti_stuck_delay", "combat_timeout", "max_rematches"):
        value = config[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            logger.warning(f"config.json: '{key}' = {value!r} is not valid, using {DEFAULT_CONFIG[key]}")
            config[key] = DEFAULT_CONFIG[key]
    config["confidence"] = min(0.95, max(0.50, config["confidence"]))
    return config


def save_config(config: dict) -> bool:
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=4)
        return True
    except OSError as e:
        logger.warning(f"config.json could not be saved: {e}")
        return False


def image_folder(config: dict) -> str:
    return os.path.join(APP_DIR, config["image_folder"])


# ─────────────────────────────────────────────────────────────
#  LOGGING
# ─────────────────────────────────────────────────────────────

KEEP_LOGS  = 20
KEEP_SHOTS = 10


def _writable_log_dir() -> str | None:
    """
    logs/ next to the bot, or a per-user folder if Windows blocks it.
    Windows ransomware protection refuses writes in Documents or Desktop with a
    misleading "No such file or directory", which used to crash the bot at startup.
    """
    local = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    for folder in (os.path.join(APP_DIR, "logs"), os.path.join(local, "DBFarmer", "logs")):
        try:
            os.makedirs(folder, exist_ok=True)
            probe = os.path.join(folder, ".write_test")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            return folder
        except OSError:
            continue
    return None


def _prune(folder: str, pattern: str, keep: int):
    for old in sorted(glob.glob(os.path.join(folder, pattern)))[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass


def setup_logging(console_level: str = "INFO", to_file: bool = True) -> str | None:
    """Detailed log to a file, readable log to the console. Returns the log file path."""
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    for stream in (sys.stdout, sys.stderr):
        try:  # an old Windows console cannot print every character: never crash on that
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(getattr(logging, str(console_level).upper(), logging.INFO))
    console.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))
    logger.addHandler(console)
    if not to_file:
        return None

    folder = _writable_log_dir()
    if folder is None:
        logger.warning("No folder is writable for logs, only the console will show them")
        return None
    path = os.path.join(folder, datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S.log"))
    file_handler = logging.FileHandler(path, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(file_handler)
    _prune(folder, "*.log", KEEP_LOGS)
    _prune(folder, "stuck_*.png", KEEP_SHOTS)
    _prune(folder, "defeat_*.png", KEEP_SHOTS)
    return path


def enable_dpi_awareness():
    """Real pixels everywhere, whatever the Windows display scaling. Call before any window."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


# ─────────────────────────────────────────────────────────────
#  BUTTONS
# ─────────────────────────────────────────────────────────────
#  key: (file name, short label, group in the capture tool, what to capture)

BUTTONS = {
    "StoryButton":       ("story.png",           "Story",                "Start",
                          "The Story button on the game's home screen."),
    "ContinueButton":    ("continue.png",        "Continue",             "Start",
                          "The Continue button that resumes your story progress."),

    "DemoCheckmark":     ("demo.png",            "Play Demo, unchecked", "Before the battle",
                          "The empty Play Demo checkbox with its text. Capture the whole line."),
    "DemoChecked":       ("demo_checked.png",    "Play Demo, checked",   "Before the battle",
                          "The ticked Play Demo checkbox with its text. Capture the same area as the unchecked one."),
    "StartBattleButton": ("startbattle.png",     "Start Battle",         "Before the battle",
                          "The Start Battle button."),
    "LegendsPointer":    ("legendspointer.png",  "Team screen marker",   "Before the battle",
                          "The Details button on the team screen. It tells the bot the screen is ready and where the slots are."),
    "ReadyButton":       ("ready.png",           "Ready",                "Before the battle",
                          "The Ready button on the team screen."),

    "InCombatIndicator": ("incombat.png",        "Auto ON",              "Battle and results",
                          "The AUTO ON button, visible only during a battle."),
    "FinishedPointer":   ("finishedpointer.png", "End of battle",        "Battle and results",
                          "The Character EXP banner shown when the battle ends."),
    "TapArrow":          ("tap.png",             "TAP, bottom center",   "Battle and results",
                          "The TAP bar at the bottom center after a battle."),
    "TapArrow2":         ("tap2.png",            "TAP, bottom right",    "Battle and results",
                          "The TAP icon in the bottom right corner."),
    "OkBattleButton":    ("okbattle.png",        "OK",                   "Battle and results",
                          "The OK button on the results screen."),
    "RematchButton":     ("rematch.png",         "Rematch",              "Battle and results",
                          "The Rematch button on the results screen."),

    "SkipButton":        ("skip.png",            "Skip",                 "Cutscenes",
                          "The Skip button during a cutscene."),
    "StorySlide":        ("storyslide.png",      "Log",                  "Cutscenes",
                          "The Log button during a cutscene. It tells the bot a cutscene is playing."),

    "YesButton":         ("yes.png",             "Yes",                  "Navigation",
                          "The Yes button in a confirmation window."),
    "NoButton":          ("no.png",              "No",                   "Navigation",
                          "The No button in a confirmation window."),
    "BackButton":        ("back.png",            "Back",                 "Navigation",
                          "The game's round back button."),
    "HomeButton":        ("home.png",            "Home",                 "Navigation",
                          "The game's HOME tab."),
    "QuitBattleButton":  ("quitbattle.png",      "Quit battle",          "Navigation",
                          "The Quit button that appears after pressing back during a battle."),

    "CrystalPlus":       ("crystalplus.png",     "Crystal + button",     "Session summary",
                          "The yellow + beside your Chrono Crystals, at the top right of the home screen. The bot reads the number next to it."),
}

LABELS = {key: spec[1] for key, spec in BUTTONS.items()}
