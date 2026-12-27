"""
DBFarmer - Dragon Ball Legends story farmer for BlueStacks 5
Made by Kaiokrr   https://github.com/Kaiokrr/DBFarmerV2
Based on DBFarmer by LUXTACO   https://github.com/LUXTACO/DBFarmer

Run: python main.py
"""

import sys

if sys.version_info < (3, 8):
    sys.exit("DBFarmer needs Python 3.8 or newer: https://www.python.org/downloads/")

try:
    import cv2                  # noqa: F401
    import mss                  # noqa: F401
    import numpy                # noqa: F401
    import PIL                  # noqa: F401
    import pyautogui            # noqa: F401
    import pygetwindow          # noqa: F401
except (ImportError, NotImplementedError) as e:
    if isinstance(e, ImportError):
        sys.exit(f"\n  A library is missing ({e.name or e}).\n"
                 "  Run start.bat, option 1 (Install), then try again.\n")
    sys.exit("\n  DBFarmer runs on Windows only.\n")

import common
import updater


def banner(config: dict, log_path):
    line = "=" * 58
    print(f"""
{line}
  DBFarmer {common.VERSION}, story farmer for Dragon Ball Legends
  Made by {common.AUTHOR}   {common.AUTHOR_URL}
{line}
  Log         {log_path or 'console only'}
  Pause       {config['pause_key']}, or the overlay
  Emergency   put the mouse in the top-left corner
{line}
""")


def main():
    common.enable_dpi_awareness()
    common.setup_logging(to_file=False)
    config = common.load_config()
    log_path = common.setup_logging(config["log_level"])
    banner(config, log_path)

    from bot import Farmer

    if config["overlay_enabled"]:
        try:
            from ui import Overlay
            overlay = Overlay(lambda: Farmer(config), config["pause_key"], config["check_updates"])
        except Exception as e:      # no Tk on this Python: the bot itself does not need it
            common.logger.warning(f"The overlay cannot open ({e}). Running without it, Ctrl+C to stop.")
        else:
            overlay.run()
            if overlay.updated:
                sys.exit(updater.restart("main.py"))
            return

    if config["check_updates"]:
        try:
            release = updater.check()
            if release:
                common.logger.info(f"Version {release.version} is available: choose 4 in start.bat to install it")
        except updater.UpdateError:
            pass

    import threading
    farmer = Farmer(config)
    thread = threading.Thread(target=farmer.run, daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            thread.join(0.3)
    except KeyboardInterrupt:
        farmer.stop()
        thread.join(3)


if __name__ == "__main__":
    main()
