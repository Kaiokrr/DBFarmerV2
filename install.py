"""
DBFarmer - installs what the bot needs, then checks that it works.
https://github.com/Kaiokrr/DBFarmerV2

Run: python install.py
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODULES = {"cv2": "opencv-python", "numpy": "numpy", "PIL": "pillow", "mss": "mss",
           "pyautogui": "pyautogui", "pygetwindow": "pygetwindow", "tkinter": None}


def missing():
    """Modules that do not import, checked in a new Python so that a fresh install counts."""
    code = ("import importlib, sys\n"
            "for m in sys.argv[1:]:\n"
            "    try: importlib.import_module(m)\n"
            "    except Exception: print(m)\n")
    out = subprocess.run([sys.executable, "-c", code, *MODULES], capture_output=True, text=True)
    return out.stdout.split()


def main():
    print("=" * 58)
    print("  DBFarmer by Kaiokrr - installation")
    print("  https://github.com/Kaiokrr/DBFarmerV2")
    print("=" * 58)
    print(f"\n  Python {sys.version.split()[0]}")
    if sys.version_info < (3, 8):
        print("\n  DBFarmer needs Python 3.8 or newer: https://www.python.org/downloads/")
        return 1

    if missing():
        print("  Installing, this can take a minute...\n")
        pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
               "-r", os.path.join(HERE, "requirements.txt")]
        if subprocess.call(pip) != 0:
            print("\n  First try failed, trying again for this user only...\n")
            subprocess.call(pip + ["--user"])

    left = missing()
    print()
    if not left:
        print("  Everything is installed.")
        return 0
    for name in left:
        if name == "tkinter":
            print("  Tk is missing: reinstall Python from python.org and keep 'tcl/tk' ticked.")
        else:
            print(f"  Still missing: {MODULES[name]}")
    print("\n  Check your internet connection and try again.")
    print("  If it keeps failing, copy the text above in an issue:")
    print("  https://github.com/Kaiokrr/DBFarmerV2/issues")
    return 1


if __name__ == "__main__":
    sys.exit(main())
