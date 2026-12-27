"""Runs the whole bot against fake_game.py.   python tests/test_bot.py"""

import copy
import logging
import sys

from fake_game import COUNTER, Clock, Game
from common import DEFAULT_CONFIG
from vision import Rect, mark_counter
from bot import Farmer

logging.getLogger("DBFarmer").setLevel(logging.CRITICAL)


def play(levels, limit=2400, on_frame=None, on_sleep=None, config=None, **options):
    clock = Clock()
    game = Game(levels, clock=clock, **options)
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg.update(config or {})
    bot = Farmer(cfg, window=game, grabber=game, mouse=game, clock=clock, sleep=clock.sleep)
    start, original = clock.t, game.grab

    def grab(rect):
        if on_frame:
            on_frame(game, bot, clock.t - start)
        if game.state == "end" or clock.t - start > limit:
            bot.stop()
        return original(rect)
    game.grab = grab
    if on_sleep:
        bot._raw_sleep = lambda s: (clock.sleep(s), on_sleep(game, bot, clock.t))
    bot.run()
    return game, bot, clock.t - start


def check(name, levels, expect=None, allow_bad=0, **options):
    game, bot, took = play(levels, **options)
    ui = bot.snapshot()
    good = game.finished == len(levels) and len(game.bad) <= allow_bad
    if expect:
        good = good and all(ui[k] == v for k, v in expect.items())
    print(f"{'ok  ' if good else 'FAIL'} {name}: {game.finished}/{len(levels)} levels in {took / 60:.1f} min, "
          f"{ui['battles']} battles, {ui['cutscenes']} cutscenes, {ui['defeats']} defeats, "
          f"{ui['recoveries']} recoveries, {len(game.bad)} bad clicks {game.bad[:3]}")
    if not good:
        print("     ", game.history[-12:], game.clicks[-6:], ui["events"][-6:])
    return good


def counter_marked_at(height=1080):
    """The setting that the capture tool writes, for a screen of this height."""
    game = Game([], screen=(height * 16 // 9, height))
    bot = Farmer(copy.deepcopy(DEFAULT_CONFIG), window=game, grabber=game, mouse=game, clock=game.clock, sleep=game.clock.sleep)
    game.clock.sleep(5)
    frame = bot._look()
    game.draw()
    k = height / 1080
    area = Rect(*(round(v) for v in (game.ox + COUNTER[0] * k, COUNTER[1] * k, COUNTER[2] * k, COUNTER[3] * k)))
    return {"crystal_counter": mark_counter(area, bot._see("StoryButton", frame=frame), frame, bot._story_size())}


def check_crystals(name, levels, want, marked=1080, count=True, before=None, stop_when=None, **options):
    """Plays, then presses "Count crystals". want: (state, gain)."""
    def stop(game, bot, t):
        if stop_when and stop_when(game):
            bot.stop()
    game, bot, _ = play(levels, config=counter_marked_at(marked), on_frame=stop, **options)
    first = bot.summary()
    active = first["active"]
    if before:
        before(game, bot)
    if count:
        game.grab = type(game).grab.__get__(game)
        if game.state == "end":
            game.go("shop")
        bot.count_crystals()
    s = bot.summary()
    good = (s["crystals"], s["gain"]) == want and s["active"] == active and s["stages"] == game.finished
    print(f"{'ok  ' if good else 'FAIL'} {name}: {s['crystals']} {s['gain']}, {s['stages']} stages, before counting: {first['crystals']}")
    if not good:
        print("     ", game.history[-8:], bot.snapshot()["events"][-6:], s["active"], active)
    return good


def minimize_once(game, bot, t):
    if t > 60 and not getattr(game, "did", False):
        game.did = game.minimized = True


def corner_then_resume(game, bot, t):
    """Mouse in the corner during a battle: the bot must pause, then carry on when resumed."""
    if game.state == "fight" and not hasattr(game, "corner_at"):
        game.corner, game.corner_at, game.clicks_before = True, t, len(game.clicks)
    elif game.corner and t > game.corner_at + 200:
        if not bot.is_paused or len(game.clicks) != game.clicks_before:
            game.bad.append("the bot did not pause")
        game.corner = False
        bot.resume()


def popup_shop(game, bot, t):
    """The game jumps to an unknown screen."""
    if game.state == "prepare" and game.finished == 1 and not getattr(game, "did", False):
        game.did = True
        game.go("shop")


if __name__ == "__main__":
    mix = ["cutscene", "battle", "cutscene", "cutscene", "battle"]
    only = sys.argv[1:] or None
    results = []

    def run(name, *a, **k):
        if only is None or any(o in name for o in only):
            results.append(check(name, *a, **k))

    run("1080p", mix, expect={"battles": 2, "cutscenes": 3, "recoveries": 0})
    run("1440p", mix, screen=(2560, 1440), expect={"battles": 2, "cutscenes": 3, "recoveries": 0})
    run("4K", mix[:2], screen=(3840, 2160), expect={"recoveries": 0})
    run("ultrawide", mix[:2], screen=(3440, 1440), expect={"recoveries": 0})
    run("16:10", mix[:2], screen=(1920, 1200), expect={"recoveries": 0})
    run("maximized with taskbar", mix[:2], window=Rect(0, 0, 1920, 1040), expect={"recoveries": 0})
    run("small window off center", mix[:2], window=Rect(700, 150, 1000, 800), expect={"recoveries": 0})
    run("buttons 4% smaller", mix[:2], scale=0.96, expect={"recoveries": 0})
    run("25% of clicks lost", mix, lose_clicks=0.25, allow_bad=2)
    run("demo ticked", ["battle"], demo_on=True, expect={"recoveries": 0})
    run("many taps", ["battle", "battle"], taps=(3, 5), expect={"battles": 2, "recoveries": 0})
    run("no tap", ["battle", "battle"], taps=(0, 0), expect={"battles": 2, "recoveries": 0})
    run("defeat then rematch", ["defeat", "cutscene"], expect={"battles": 1, "defeats": 1, "recoveries": 0})
    run("frozen battle", ["freeze", "cutscene"])
    run("window minimized", mix[:3], on_frame=minimize_once)
    run("emergency corner", mix[:2], on_sleep=corner_then_resume)
    run("started on the team screen", mix[1:3], start="team")
    run("started during a battle", mix[1:3], start="fight")
    run("started in a cutscene", mix[:2], start="slide", expect={"recoveries": 0})
    run("unknown screen", mix[:3], on_frame=popup_shop)
    def crystals(name, *a, **k):
        if only is None or any(o in name for o in only):
            results.append(check_crystals(name, *a, **k))

    def in_battle(game, bot):
        game.levels, game.i, game.lost, game.thawed, game.fight_time = ["battle"], 0, False, False, 500
        game.go("fight")
        game.clock.sleep(5)

    def no_counter(game, bot):
        game.show_counter = False

    crystals("crystals 1080p", mix[:3], ("done", 60))
    crystals("crystals marked at 1080p, played at 1440p", mix[:2], ("done", 40), screen=(2560, 1440))
    crystals("crystals in a small window", mix[:1], ("done", 20), window=Rect(500, 20, 1200, 960))
    crystals("crystals stopped on the results", mix[1:3], ("done", 20),
             stop_when=lambda g: g.state == "results" and len(g.queue) == 1)
    crystals("crystals stopped after the results", mix[1:3], ("done", 20),
             stop_when=lambda g: g.state == "replay")
    crystals("crystals stopped on a cutscene", ["battle", "cutscene", "cutscene", "battle"], ("done", 60),
             stop_when=lambda g: g.state == "slide")
    crystals("crystals stopped in a battle", mix[1:3], ("pending", None), stop_when=lambda g: g.state == "fight")
    crystals("crystals not counted yet", mix[:1], ("pending", None), count=False)
    crystals("crystals started elsewhere", mix[:2], ("no_start", None), start="slide", count=False)
    crystals("crystals during a battle", mix[:1], ("pending", None), before=in_battle)
    crystals("crystals not readable", mix[:1], ("unsure", None), before=no_counter)
    print(f"{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)
