"""
Rival agents: a 1v1 race against a different cyber threat on every level.

    level 1  NEON CIRCUIT  vs  SPAM BOT   fast
    level 2  DATA DRIFT    vs  TROJAN     faster
    level 3  FIREWALL      vs  ZERO-DAY   the final boss -- nearly your top speed

Beat the rival to unlock the next track. You beat it if your time (driving +
penalties) is lower than its time, so wrong answers can lose you the race. Lose
and you're knocked out: each level you didn't reach counts as that level's
rival's time + 50%.

They're hard: they get a boost every lap (as if they answered right) and push
harder while you're ahead. To win you need a fast, clean drive AND every answer
right (each wrong answer is +3 seconds); the pickups and slipstream help.
DIFFICULTY below makes them all easier or harder at once.
They drive the same car physics as you, steering towards a point a little way
ahead on the track, with a slight speed wobble so they don't look robotic.
They're "data ghosts": they pass through you, so there are no unfair crashes.

Run `python3 agents.py` to check every rival finishes its level, and see its time.
"""
import math

from car import Car, BOOST_MULTIPLIER

TOTAL_LAPS = 3

# (name, palette colour name, target speed in px/s) -- one per level, in order.
# Your car's top speed is 260 px/s (350 boosted).
RIVALS = [
    ("SPAM BOT", "GREEN", 228),
    ("TROJAN", "MAGENTA", 242),
    ("ZERO-DAY", "RED", 240),
]
DIFFICULTY = 1.0          # one knob for all of them: 0.9 = easier, 1.05 = even harder
LAP_BOOST = True          # rivals get the same boost you get for a right answer, every lap
CATCH_UP = 0.06           # up to 6% faster while you're ahead of them...
CATCH_UP_GAP = 60         # ...by this many track samples (about 360 px) or more
# What each rival says (speech bubbles in the race), and how to beat the real
# threat -- shown on the finish screen. Kept short and friendly for ages 8-18.
TAUNTS = {
    "SPAM BOT": {
        "start": ["YOU HAVE WON A FREE RACE! CLICK HERE!", "Limited offer: losing, today only!"],
        "passed": ["Hey! Don't send me to junk!", "UNSUBSCRIBE?! Nooo!"],
        "passes": ["SPAM SPAM SPAM!", "Forward me to 10 friends!"],
        "emp": ["My inbox is full!", "ERROR: too many emails"],
        "zap": ["Mass email blast!", "You've got (junk) mail!"],
        "blocked": ["Blocked by a spam filter?!", "Filtered! Not fair!"],
    },
    "TROJAN": {
        "start": ["I'm just a harmless free game...", "Trust me, I'm a gift!"],
        "passed": ["You saw through my disguise!", "How did you spot me?"],
        "passes": ["Surprise! I was malware all along!", "Should've checked the download!"],
        "emp": ["My cover is blown!", "Antivirus! Run!"],
        "zap": ["Payload delivered!", "Surprise attack!"],
        "blocked": ["Quarantined?! Rude!", "Your shield saw through me!"],
    },
    "ZERO-DAY": {
        "start": ["No patch can stop me!", "Nobody has seen me coming. Yet."],
        "passed": ["What?! Someone patched me?!", "Impossible! You updated!"],
        "passes": ["Too fast to detect!", "Unknown bug coming through!"],
        "emp": ["System... rebooting...", "Exploit... failed..."],
        "zap": ["Exploit deployed!", "Zero warning, zero mercy!"],
        "blocked": ["Patched already?!", "Firewall up? Clever."],
    },
}
TIPS = {
    "SPAM BOT": "Beat spam for real: don't click links in messages you weren't expecting.",
    "TROJAN": "Beat trojans for real: only download apps from official app stores.",
    "ZERO-DAY": "Beat zero-days for real: install updates as soon as they come out.",
}
EMP_SECS = 2.0                        # an EMP pickup slows the rival...
EMP_SLOW = 0.7                        # ...to 70% of its speed

ESTIMATE_FACTOR = 1.5                 # knocked out: a level not reached = its rival's time x 1.5

LOOKAHEAD = 12                        # samples ahead to steer towards
LANES = [-14.0, 0.0, 14.0]            # px either side of the centre line
WOBBLE = 0.05                         # +/- 5% speed variation

# Starting grid: (samples behind the line, px to the side). The rival takes slot
# 0 and you take slot 1, side by side on the front row.
GRID = [(12, 16), (12, -16), (22, 16), (22, -16)]


def _wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def grid_pose(track, slot):
    """Position and heading for starting-grid slot 0-3."""
    behind, side = GRID[slot]
    i = (-behind) % track.n
    x, y = track.samples[i]
    nx, ny = track.normals[i]
    tx, ty = track.tangents[i]
    return x + nx * side, y + ny * side, math.atan2(ty, tx), i


def progress(track, laps):
    """How far round the race a car is, in samples (for the live positions)."""
    idx = laps._prev if laps._prev is not None else 0
    if not laps.started:
        return track.circ_delta(0, idx)       # still behind the line on the grid
    return laps.laps * track.n + idx


def rival_for(level_index):
    """Which rival you race on a level (0-based): SPAM BOT, TROJAN, ZERO-DAY."""
    return min(level_index, len(RIVALS) - 1)


class Rival:
    def __init__(self, track, number, slot=0):
        from track import LapCounter
        name, colour, speed = RIVALS[number]
        self.name, self.colour = name, colour
        self.track = track
        self.target = speed * DIFFICULTY
        self.lane = LANES[number] * 0.5          # races near the middle of the road
        self.phase = number * 2.1
        x, y, h, i = grid_pose(track, slot)
        self.car = Car(x, y, h, i)
        self.laps = LapCounter(track)
        self.laps.update(i)
        self.finish_time = None
        self.clock = 0.0
        self.emp_timer = 0.0              # hit by an EMP: slowed down, sparking

    def hit_by_emp(self):
        """Your EMP. Returns False if its shield blocked it (the shield is used up)."""
        if self.finished:
            return False
        if self.car.shield_timer > 0:
            self.car.shield_timer = 0.0
            return False
        self.emp_timer = EMP_SECS
        return True

    @property
    def finished(self):
        return self.finish_time is not None

    def update(self, dt, race_secs, player_progress=None):
        """Drive for dt seconds. race_secs is the race clock (for the finish time).
        player_progress (agents.progress for you) lets it push harder when you're ahead."""
        t, car = self.track, self.car
        self.clock += dt
        j = (car.track_idx + LOOKAHEAD) % t.n
        sx, sy = t.samples[j]
        nx, ny = t.normals[j]
        lane = self.lane * (0.6 + 0.4 * math.sin(self.clock * 0.35 + self.phase))   # drift across a little
        aim = math.atan2(sy + ny * lane - car.y, sx + nx * lane - car.x)
        steer = max(-1.0, min(1.0, _wrap(aim - car.heading) * 3.0))
        target = self.target * (1 + WOBBLE * math.sin(self.clock * 0.9 + self.phase))
        if player_progress is not None and not self.finished:
            behind = player_progress - self.progress()
            if behind > 0:
                target *= 1 + CATCH_UP * min(1.0, behind / CATCH_UP_GAP)
        if self.finished:
            target *= 0.6                                         # cool-down lap
        if self.emp_timer > 0:
            self.emp_timer = max(0.0, self.emp_timer - dt)
            target *= EMP_SLOW
        if car.boost_timer > 0:
            target *= BOOST_MULTIPLIER                            # same boost as yours
        throttle = 1.0 if car.speed < target else -0.2
        car.update(dt, throttle, steer, t)
        before = self.laps.laps
        self.laps.update(car.track_idx)
        if not self.finished and self.laps.laps > before:
            if self.laps.laps >= TOTAL_LAPS:
                self.finish_time = race_secs
            elif LAP_BOOST:
                car.apply_boost()                                 # it "answered" its question right

    def progress(self):
        return progress(self.track, self.laps)

    def run_to_finish(self, race_secs, dt=1 / 60, limit=900.0):
        """Fast-forward (no drawing) until this rival finishes. Returns its time."""
        t = race_secs
        while not self.finished and t < limit:
            t += dt
            self.update(dt, t)
        if not self.finished:
            self.finish_time = limit
        return self.finish_time


def make_rivals(track, level_index):
    """The rival for this level, in a list (so the race code works for any number)."""
    return [Rival(track, rival_for(level_index))]


def standings(player_name, player_time, rivals):
    """Final order: [(place, name, time, is_player)], fastest first. Your time
    includes your penalties. A tie goes to you."""
    rows = [(player_time, 0, player_name, True)] + [(r.finish_time, 1, r.name, False) for r in rivals]
    rows.sort(key=lambda row: (row[0], row[1]))
    return [(k + 1, name, time, me) for k, (time, _, name, me) in enumerate(rows)]


def estimated_time(track, level_index):
    """A level the player never reached: that level's rival's time x 1.5."""
    return Rival(track, rival_for(level_index)).run_to_finish(0.0) * ESTIMATE_FACTOR


if __name__ == "__main__":
    from track import TRACKS
    times = []
    for lv, t in enumerate(TRACKS):
        (r,) = make_rivals(t, lv)
        assert r.name == RIVALS[lv][0], "a different rival on every level"
        walls, tt = 0, 0.0
        while not r.finished:
            tt += 1 / 60
            r.update(1 / 60, tt)
            walls += r.car.wall_hit
            assert tt < 600, f"{t.name}: {r.name} didn't finish"
        times.append(r.finish_time)
        est = estimated_time(t, lv)
        assert abs(est - r.finish_time * ESTIMATE_FACTOR) < 1e-6 and estimated_time(t, lv) == est
        assert walls == 0, f"{r.name} hit the wall {walls} times on {t.name}"
        print(f"  level {lv + 1} {t.name:13s} vs {r.name:9s} {r.finish_time:5.1f}s"
              f"   (estimate if not reached: {est:5.1f}s)")
    # the same rival is quicker on the same track the faster it's set: ZERO-DAY beats SPAM BOT on level 1
    assert Rival(TRACKS[0], 2).run_to_finish(0.0) < Rival(TRACKS[0], 0).run_to_finish(0.0)
    # standings: penalties count, ties go to the player
    class R:
        def __init__(self, n, t): self.name, self.finish_time = n, t
    assert standings("ME", 60.0, [R("TROJAN", 70.0)])[0] == (1, "ME", 60.0, True)
    assert standings("ME", 80.0, [R("TROJAN", 70.0)])[1] == (2, "ME", 80.0, True)
    assert standings("ME", 70.0, [R("TROJAN", 70.0)])[0][1] == "ME", "a tie goes to the player"
    # an EMP costs a rival time
    plain = Rival(TRACKS[0], 1).run_to_finish(0.0)
    zapped = Rival(TRACKS[0], 1)
    for _ in range(600):
        zapped.update(1 / 60, 0.0)
    zapped.hit_by_emp()
    assert zapped.run_to_finish(10.0) > plain + 0.3, "an EMP should slow a rival down"
    guarded = Rival(TRACKS[0], 1)
    guarded.car.shield_timer = 5.0
    assert guarded.hit_by_emp() is False and guarded.emp_timer == 0 and guarded.car.shield_timer == 0, \
        "a shield blocks one EMP"
    for name in [r[0] for r in RIVALS]:
        assert name in TIPS and all(TAUNTS[name][k] for k in ("start", "passed", "passes", "emp", "zap", "blocked"))
        assert all(len(line) <= 40 for lines in TAUNTS[name].values() for line in lines), name
    print("OK: a different rival on each level, each finishes without touching a wall, estimates are its"
          " time + 50%, standings count penalties, EMPs slow rivals.")
