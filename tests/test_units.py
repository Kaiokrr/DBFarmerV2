"""Small checks that need no screen.   python tests/test_units.py"""

import glob
import hashlib
import json
import logging
import os
import sys
import tempfile

import cv2
import numpy as np

from fake_game import RAW, background
import common
from common import APP_DIR, DEFAULT_CONFIG
from digits import SURE, read_number
from vision import Detector, Frame, pick_window

logging.getLogger("DBFarmer").setLevel(logging.CRITICAL)


class Win:
    def __init__(self, title, w=1000, h=800):
        self.title, self.width, self.height = title, w, h


def test_window_choice():
    wanted = "BlueStacks App Player"
    real = Win("Bluestacks App Player")
    others = [Win("BlueStacks App Player - YouTube - Google Chrome", 1920, 1080), Win("BlueStacks X", 1920, 1080),
              Win("BlueStacks Multi Instance Manager"), Win("Notes")]
    assert pick_window(others + [real], wanted) is real
    assert pick_window([Win("Notes"), Win("BlueStacks X")], wanted) is None
    second = Win("BlueStacks App Player 2")
    assert pick_window([second, Win("Notes")], wanted) is second


def config_from(text):
    with tempfile.TemporaryDirectory() as folder:
        common.CONFIG_PATH = os.path.join(folder, "config.json")
        if text is not None:
            with open(common.CONFIG_PATH, "w", encoding="utf-8") as f:
                f.write(text)
        config = common.load_config()
        with open(common.CONFIG_PATH, encoding="utf-8") as f:
            return config, f.read()


def test_config():
    assert config_from(None)[0] == DEFAULT_CONFIG
    broken = '{"confidence": 0.8,,}'
    config, after = config_from(broken)
    assert config == DEFAULT_CONFIG and after == broken, "a file with a typo must be left untouched"
    config, _ = config_from(json.dumps({"confidence": "high", "team_slots": [{"x": 1, "y": 2}]}))
    assert config["confidence"] == 0.75
    assert config["team_anchor"] is None, "slots measured by hand must not be moved"


def test_lookalikes():
    detector = Detector(os.path.join(APP_DIR, "images"))
    assert not detector.missing, detector.missing
    for group in (("YesButton", "OkBattleButton", "ReadyButton"), ("NoButton", "QuitBattleButton", "RematchButton"),
                  ("DemoCheckmark", "DemoChecked"), ("SkipButton", "StorySlide")):
        for shown in group:
            for dim in (1.0, 0.4):
                game = background(1080, 864, 7)
                h, w = RAW[shown].shape[:2]
                game[500:500 + h, 300:300 + w] = RAW[shown]
                frame = Frame((game * dim).astype("uint8"))
                seen = [k for k in group if detector.find(k, frame)]
                hidden = dim < 1 and shown not in ("DemoCheckmark", "DemoChecked", "SkipButton", "StorySlide")
                assert seen == ([] if hidden else [shown]), (shown, dim, seen)


def counter(text, x=14, width=170):
    img = np.full((40 * 4, width * 4, 3), 225, np.uint8)
    for color, thick in (((255, 255, 255), 26), ((0, 0, 0), 12)):
        cv2.putText(img, text, (x * 4, 30 * 4), cv2.FONT_HERSHEY_DUPLEX, 3.4, color, thick, cv2.LINE_AA)
    return cv2.resize(img, (width, 40), interpolation=cv2.INTER_AREA)


def test_numbers():
    for text in ("7", "45", "980", "1,234", "12,340", "67,890", "105,999", "30000"):
        read = read_number(counter(text))
        assert read.value == int(text.replace(",", "")) and read.sure >= SURE, (text, read)
    # Nothing to read, or a number cut by the edge: the bot must not be sure
    for picture in (counter(""), counter("Kaio"), counter("12,340", x=-7), counter("12,340", width=90), counter("", width=9)):
        assert read_number(picture).sure < SURE, read_number(picture)


def shipped_images():
    return {os.path.basename(p): hashlib.sha256(open(p, "rb").read()).hexdigest()
            for p in sorted(glob.glob(os.path.join(APP_DIR, "images", "*.png")))}


SHIPPED = os.path.join(APP_DIR, "images", "shipped.json")


def test_files_that_go_together():
    """The updater relies on these two to know what the user changed."""
    with open(SHIPPED, encoding="utf-8") as f:
        assert json.load(f) == shipped_images(), "images changed: run  python tests/test_units.py manifest"
    with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
        assert json.load(f) == DEFAULT_CONFIG, "config.json and DEFAULT_CONFIG in common.py must be the same"


if __name__ == "__main__":
    if sys.argv[1:] == ["manifest"]:
        with open(SHIPPED, "w", encoding="utf-8", newline="\n") as f:
            json.dump(shipped_images(), f, indent=2)
            f.write("\n")
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok  ", name)
    sys.exit(0)
