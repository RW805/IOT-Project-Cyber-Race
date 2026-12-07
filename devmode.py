"""
Developer mode: cheats for testing, hidden behind a key combination.

    CTRL + SHIFT + D     open / close the dev menu (on any screen, even mid-race)

Nothing tells players it's there. In the menu: UP/DOWN to choose, ENTER or
LEFT/RIGHT to switch a cheat on or off, ESC (or CTRL + SHIFT + D) to close.
Mid-race, the race pauses while the menu is open.

Cheats are never saved: they all switch off when the game restarts.
A run that used ANY cheat is NOT sent to the scoreboard, so nobody can cheat
their way onto it. The run summary says so, and a DEV badge shows in the race.

Run `python3 devmode.py` to check toggling and the scoreboard rule.
"""

# (id, name in the menu, what it does)
CHEATS = [
    ("ghost", "GHOST CAR", "Drive straight through walls, and no slowing down on the grass."),
    ("infinite_boost", "INFINITE BOOST", "Permanent speed boost."),
    ("super_speed", "SUPER SPEED", "Top speed x1.5 (on top of any boost)."),
    ("freeze_rival", "FREEZE RIVAL", "The rival stays parked on the grid."),
    ("show_answers", "SHOW ANSWERS", "The right answer is shown on every question."),
    ("no_penalties", "NO PENALTIES", "Wrong answers add no time."),
    ("never_knocked_out", "NEVER KNOCKED OUT", "Go on to the next level even if you lose."),
    ("debug_info", "DEBUG INFO", "FPS, position, speed, track sample and gap to the rival on screen."),
]
SPEED_CHEAT = 1.5

_on = {cid: False for cid, _, _ in CHEATS}
_used = False          # any cheat on at any point during the current run
_opened = False        # the menu was just open (so the race can discard the paused time)


def is_on(cheat):
    return _on[cheat]


def any_on():
    return any(_on.values())


def toggle(cheat):
    _on[cheat] = not _on[cheat]


def all_off():
    for k in _on:
        _on[k] = False


def start_run():
    """A new player's run: forget cheats used last time (but keep switched-on ones on)."""
    global _used
    _used = any_on()


def note_frame():
    """Called every race frame: remember if a cheat was used this run."""
    global _used
    if any_on():
        _used = True


def used_this_run():
    return _used


def is_combo(event, pygame):
    """CTRL + SHIFT + D."""
    if event.type != pygame.KEYDOWN or getattr(event, "key", None) != pygame.K_d:
        return False
    mod = getattr(event, "mod", 0)
    return bool(mod & pygame.KMOD_CTRL) and bool(mod & pygame.KMOD_SHIFT)


def mark_opened():
    global _opened
    _opened = True


def take_opened():
    """True once after the menu was opened (the race then resets its clock)."""
    global _opened
    was, _opened = _opened, False
    return was


if __name__ == "__main__":
    import types
    fake = types.SimpleNamespace(KEYDOWN=1, K_d=100, KMOD_CTRL=64, KMOD_SHIFT=1)
    assert is_combo(types.SimpleNamespace(type=1, key=100, mod=65), fake)
    assert not is_combo(types.SimpleNamespace(type=1, key=100, mod=64), fake), "CTRL+D alone isn't enough"
    assert not is_combo(types.SimpleNamespace(type=1, key=100, mod=0, unicode="d"), fake), "typing d isn't"
    assert not any_on()
    start_run()
    note_frame()
    assert not used_this_run(), "a clean run can go on the scoreboard"
    toggle("ghost")
    note_frame()
    toggle("ghost")
    assert not any_on() and used_this_run(), "switching a cheat off again doesn't clean the run"
    start_run()
    assert not used_this_run(), "the next player starts clean"
    mark_opened()
    assert take_opened() and not take_opened()
    print(f"OK: {len(CHEATS)} cheats; CTRL+SHIFT+D only; any cheat used keeps the run off the scoreboard.")
