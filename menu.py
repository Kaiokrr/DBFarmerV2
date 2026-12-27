"""
DBFarmer - the menu opened by start.bat. Uses only what comes with Python, so it works
before anything is installed.
https://github.com/Kaiokrr/DBFarmerV2
"""

import os
import subprocess
import sys
import threading
import webbrowser

import common
import updater


def run(script: str) -> int:
    try:
        return subprocess.call([sys.executable, os.path.join(common.APP_DIR, script)])
    except KeyboardInterrupt:       # Ctrl+C was meant for the program, not for the menu
        return 0


def pause():
    try:
        input("\n  Press Enter to go back to the menu ")
    except (KeyboardInterrupt, EOFError):
        pass


class Latest:
    """Looks for an update in the background while the menu shows."""

    def __init__(self):
        self.version = None
        self._thread = threading.Thread(target=self._look, daemon=True)
        if common.load_config()["check_updates"]:
            self._thread.start()
            self._thread.join(2.5)

    def _look(self):
        try:
            release = updater.check(timeout=4)
            self.version = release.version if release else None
        except updater.UpdateError:
            pass


def main() -> int:
    latest = Latest()
    while True:
        os.system("cls" if os.name == "nt" else "clear")
        line = "  " + "=" * 42
        update = f"Update to {latest.version}   <-- new version" if latest.version else "Check for updates"
        print(f"""
{line}
   DBFarmer {common.VERSION}, for BlueStacks 5
   Made by {common.AUTHOR}
   {common.PROJECT_URL.replace('https://', '')}
{line}

   [1] Install
   [2] Capture and test the buttons
   [3] Launch the bot
   [4] {update}
   [5] Open the GitHub page
   [6] Quit
""")
        try:
            choice = input("  Choice (1-6): ").strip()
        except (KeyboardInterrupt, EOFError):
            return 0
        os.system("cls" if os.name == "nt" else "clear")
        if choice == "1":
            run("install.py")
            pause()
        elif choice == "2":
            if run("capture.py"):
                pause()
        elif choice == "3":
            run("main.py")
            pause()
        elif choice == "4":
            run("updater.py")
            pause()
        elif choice == "5":
            webbrowser.open(common.PROJECT_URL)
        elif choice == "6":
            return 0
        # Updated meanwhile: this menu is the old one, hand over to the new one
        if updater.version_in(common.APP_DIR) not in (common.VERSION, None):
            return run("menu.py")


if __name__ == "__main__":
    common.setup_logging("ERROR", to_file=False)
    sys.exit(main())
