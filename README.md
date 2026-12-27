# DBFarmer

**Farms Dragon Ball Legends story mode for you, on BlueStacks 5.**
Made by [Kaiokrr](https://github.com/Kaiokrr).

It opens the story, skips cutscenes, starts battles, picks the team, collects rewards and moves on to the next level. If something unexpected happens, it looks at the screen and finds its way back.

<img src="docs/overlay.png" alt="DBFarmer overlay during a battle" width="360">

## Install

1. Install [Python](https://www.python.org/downloads/) 3.8 or newer. Tick **Add python.exe to PATH** on the first screen.
2. [Download the latest release](https://github.com/Kaiokrr/DBFarmerV2/releases/latest) and extract **the whole folder**. Avoid Documents and Desktop: Windows ransomware protection can block programs there.
3. Double-click `start.bat` and choose **1**.

## Run

1. Open BlueStacks 5 and the game, in English. Set up your team once in the game.
2. In `start.bat`, choose **3**.

You can start from any screen. The button images included in `images/` are resized to your screen automatically, so there is usually nothing to capture.

| To | Do this |
|---|---|
| Pause or resume | Press **F8**, or click Pause in the overlay |
| Take the mouse back immediately | Push it into the top-left corner of the screen: the bot pauses |
| Stop | Click Stop in the overlay |
| Make the overlay smaller | Click – |
| Look for an update | Click **Check for updates** in the overlay or the capture tool, or choose **4** in `start.bat` |

The bot uses your real mouse, so the computer is busy while it runs. Keep the BlueStacks window visible.

## Session summary

When you click Stop, the overlay shows what the session did: story stages done, battles won, cutscenes, stages per hour, average battle time and defeats. The console and the log get the same summary.

<img src="docs/summary.png" alt="Session summary of DBFarmer" width="360">

It can also tell you **how many Chrono Crystals you earned**. Show the bot where the counter is, once:

1. Open the game on its home screen, then the capture tool (**2** in `start.bat`).
2. Choose **Crystal counter** at the end of the list, click **Mark on screen** and drag a box around the number, without the icon.
3. Check that the tool reads your number.

Then start the bot from the home screen. After Stop, click **Count crystals**: the bot goes back to the home screen and compares. It skips the current cutscene if there is one, and never leaves a battle. If it cannot read a number for sure, it shows you both pictures instead of guessing.

## Updates

When it starts, the bot looks for a newer [release](https://github.com/Kaiokrr/DBFarmerV2/releases) and shows what is new. **Update now** installs it and restarts the program. **Not now** starts farming as usual, and so does no answer after 30 seconds. Nothing is ever installed without your click.

Your settings, the images you captured and your logs are kept. The replaced files are saved in `backup/`. If an update fails, everything is put back as it was.

## If a button is not recognised

Choose **2** in `start.bat` to open the capture tool.

<img src="docs/capture.png" alt="DBFarmer capture tool" width="760">

- **Test on screen** tells you whether the bot sees a button, and how well.
- **Capture** freezes the screen: drag a box around the button.
- **Team slots** and **Skip button**, at the end of the list, record where to click. Use them only if the bot clicks next to the right place.

## Settings

Everything is in `config.json`.

| Setting | Default | What it does |
|---|---|---|
| `window_name` | `BlueStacks App Player` | Title of the BlueStacks window |
| `confidence` | `0.75` | How sure the bot must be before it clicks, from 0.5 to 0.95 |
| `click_delay` | `0.5` | Pause after each click, in seconds. Raise it on a slow computer |
| `loop_delay` | `1.0` | Time between two looks at the screen during a battle, in seconds |
| `anti_stuck_delay` | `60` | Seconds without any movement in a battle before the bot steps in. `0` turns it off |
| `combat_timeout` | `600` | Longest battle, in seconds |
| `max_rematches` | `2` | Rematches after a defeat before leaving the battle |
| `search_area` | `center` | `center` looks only at the game in the middle of the window, `full` looks everywhere |
| `overlay_enabled` | `true` | Shows the overlay |
| `pause_key` | `F8` | Pause key, from `F1` to `F12` |
| `check_updates` | `true` | Looks for an update when the program starts |
| `log_level` | `INFO` | `DEBUG` prints every detection in the console |
| `skip_position`, `team_slots`, `team_anchor`, `crystal_counter` | | Places on the screen. The capture tool writes them for you |

## Problems

**The overlay says "Waiting for BlueStacks".** Open BlueStacks. If it is open, copy the exact title of its window into `window_name`.

**The bot keeps going back to the home screen.** Open the game on the screen where it gets stuck, then use **Test all images** in the capture tool. Capture again any button that is visible but not found.

**It clicks beside the characters.** Capture tool, Team slots, Measure on screen.

**Something else.** [Open an issue](https://github.com/Kaiokrr/DBFarmerV2/issues) and attach the latest file from `logs/`. When the bot is stuck it also saves a picture named `stuck_….png` there, which helps a lot. Both stay on your computer unless you send them.

## What is new in 2.1

- Recognises buttons at any size: 1440p, 4K, ultrawide and windowed.
- No longer confuses Yes, OK and Ready, nor No, Quit and Rematch.
- Ignores buttons hidden behind a popup.
- Checks that each click worked, and clicks again if the game missed it.
- Notices a frozen battle after 60 seconds instead of 10 minutes.
- Moving the mouse to the corner now really pauses the bot.
- Shows a summary after each session, with the Chrono Crystals you earned.
- Offers new versions when it starts, and installs them in one click.
- New overlay with Pause, Stop and F8, and a new capture tool that tests your images.
- Starts from any screen, survives a minimized or restarted BlueStacks, and no longer crashes when Windows blocks the `logs` folder.

<details>
<summary>For developers</summary>

| File | Role |
|---|---|
| `main.py` | Entry point |
| `bot.py` | Farming logic |
| `vision.py` | Window, screenshots, button recognition, movement |
| `ui.py` | Theme and overlay |
| `capture.py` | Capture tool |
| `common.py` | Settings, logs, list of buttons |
| `digits.py` | Reads the crystal counter. `digits.npz` is its model, made by `tools/train_digits.py` |
| `updater.py` | Updates from the GitHub releases |
| `menu.py` | Menu opened by `start.bat` |

`python tests/test_units.py` runs the quick checks. `python tests/test_bot.py` plays the whole bot against a pretend game drawn with the real button images, on several screen sizes and with missed clicks, defeats and freezes. `python tests/test_update.py` checks the updates.

To publish a version:

1. Change `VERSION` in `common.py`, for example to `2.1.1`.
2. If a file in `images/` changed, run `python tests/test_units.py manifest`.
3. Once it is on `main`, create a release on GitHub with the tag `v2.1.1`. The tag and `VERSION` must be the same number, or the update is refused.

A draft or a pre-release is not offered to users.
</details>

## Credits

DBFarmer 2 is made and maintained by **[Kaiokrr](https://github.com/Kaiokrr)**. It started as a fork of [DBFarmer](https://github.com/LUXTACO/DBFarmer) by **LUXTACO** and has been rewritten for BlueStacks 5. Distributed under the [Apache 2.0 license](LICENSE).

Not affiliated with Bandai Namco. Automation can go against a game's terms of service: use it at your own risk.
