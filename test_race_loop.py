"""
Runs the real main.run_race() loop with pygame replaced by a stand-in (so it works
on any machine, with no display or gyro), an AI driver on the controls, a
fake clock, and scripted answers to the end-of-lap questions.

It checks the glue code in main.py: track drawing, lap counting hooked up to the
car, a question popping up every time a lap is completed, a correct answer giving
a boost, a wrong answer adding a 3s penalty, the clock pausing while a question
is on screen, finishing after 3 laps and returning a result.
It does NOT check how anything looks on screen -- run `python3 main.py` for that.

Run:  python3 test_race_loop.py
"""
import math
import sys
import types
from unittest.mock import MagicMock

pg = MagicMock(name="pygame")
pg.event.get.return_value = []
sys.modules["pygame"] = pg

import main  # noqa: E402  (must come after the stand-in is installed)
from track import TRACK, TRACKS  # noqa: E402
import agents  # noqa: E402
from car import BOOST_MULTIPLIER  # noqa: E402

FRAME = 1 / 60


class FakeClock:
    now = 0.0
    frames = 0

    def tick(self, fps):
        FakeClock.now += FRAME
        FakeClock.frames += 1
        if FakeClock.frames % 300 == 0:
            pg.reset_mock()          # the stand-in remembers every call: forget them now and then
        return FRAME * 1000


main.time = types.SimpleNamespace(time=lambda: FakeClock.now)


class OneQuestionDeck:
    """Every question's correct answer is True."""
    def next_question(self):
        return {"text": "Test statement", "answer": True, "explain": "Because."}


main.QuestionDeck = OneQuestionDeck

holder = {}
RealCar = main.Car


def capturing_car(*args, **kwargs):
    holder["car"] = RealCar(*args, **kwargs)
    return holder["car"]


main.Car = capturing_car


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


THINK_FRAMES = 180   # the AI "reads" each question for 3 seconds before answering


class AIControls:
    """Drives the racing line and answers the end-of-lap questions: right on
    lap 1 (boost), wrong on lap 2 (penalty), right on lap 3."""

    def __init__(self, answers=(True, False, True), speed=150):
        self.answers = list(answers)
        self.speed = speed
        self.questions_seen = 0
        self.waiting = 0
        self.max_speed = 0.0
        self.max_speed_after_lap1 = 0.0

    def get_drive_input(self):
        car = holder["car"]
        self.max_speed = max(self.max_speed, car.speed)
        if self.questions_seen == 1:
            self.max_speed_after_lap1 = max(self.max_speed_after_lap1, car.speed)
        t = holder.get("track", TRACK)
        tx, ty = t.samples[(car.track_idx + 12) % t.n]
        steer = max(-1.0, min(1.0, wrap(math.atan2(ty - car.y, tx - car.x) - car.heading) * 3.0))
        target = self.speed * (BOOST_MULTIPLIER if car.boost_timer > 0 else 1.0)
        return (1.0 if car.speed < target else -0.2), steer

    # Tilt controls: the game calls begin_question() when a question appears, then
    # answer_input() every frame until it returns a choice.
    has_gyro = True

    def begin_question(self):
        self.waiting = 0

    def answer_input(self):
        # "Reads" the question for THINK_FRAMES, then tilts and holds the scripted answer.
        self.waiting += 1
        side = self.answers[0]
        if self.waiting < THINK_FRAMES:
            return {"choice": None, "side": None, "progress": 0.0, "levelled": True}
        self.answers.pop(0)
        self.questions_seen += 1
        return {"choice": side, "side": side, "progress": 1.0, "levelled": True}

    def begin_confirm(self):
        pass

    def confirm_input(self):
        return True, 1.0           # tilt forward and hold: carry straight on


def test_full_race():
    font = MagicMock()
    font.size.side_effect = lambda txt: (12 * len(txt), 24)   # rough text width for word-wrapping
    font.render.return_value.get_rect.return_value.height = 24
    ai = AIControls()
    FakeClock.now = 0.0
    result = main.run_race(MagicMock(), FakeClock(), ai, font, font, font, "TESTER")
    assert result is not None, "race returned no result"
    assert ai.questions_seen == 3, f"expected a question at the end of each of the 3 laps, got {ai.questions_seen}"
    assert result["questions_total"] == 3 and result["questions_correct"] == 2, result
    assert result["penalty_secs"] == main.WRONG_ANSWER_PENALTY, result
    assert abs(result["time_secs"] - (result["race_secs"] + main.WRONG_ANSWER_PENALTY)) < 1e-6, result
    assert ai.max_speed_after_lap1 > 150 * 1.2, "correct answer on lap 1 should have boosted the car"
    # The AI spent 3 x 3s answering; that time must not be on the race clock.
    paused = 3 * THINK_FRAMES * FRAME
    assert FakeClock.now - result["race_secs"] >= paused - 0.5, "race clock kept running during questions"
    assert result["race_secs"] is not None and 30 < result["race_secs"] < 120, result
    print(f"  finished: driving={result['race_secs']:.1f}s + penalties={result['penalty_secs']:.0f}s "
          f"= {result['time_secs']:.1f}s, questions={result['questions_correct']}/{result['questions_total']}, "
          f"top speed while boosted={ai.max_speed_after_lap1:.0f}")


def test_all_levels_with_shared_deck():
    """The real race loop on every level in turn, the way main() runs them: one
    shared question deck, so nobody sees the same question twice in one go."""
    from questions import QuestionDeck as RealDeck
    seen = []

    class RecordingDeck(RealDeck):
        def next_question(self):
            q = super().next_question()
            seen.append(q["text"])
            return dict(q, answer=True)      # the scripted AI's answers expect True/False/True

    deck = RecordingDeck(seed=3)
    for n, t in enumerate(TRACKS, 1):
        # Mocks remember every call made on them, which adds up over several whole
        # races -- so start each level with a fresh font and a cleared pygame mock.
        pg.reset_mock()
        font = MagicMock()
        font.size.side_effect = lambda txt: (12 * len(txt), 24)
        holder["track"] = t
        FakeClock.now = 0.0
        result = main.run_race(MagicMock(), FakeClock(), AIControls(), font, font, font, "TESTER",
                               t, (n, len(TRACKS)), deck)
        assert result is not None and result["questions_total"] == 3, (t.name, result)
        print(f"  level {n} {t.name:13s} driving {result['race_secs']:.1f}s + {result['penalty_secs']:.0f}s penalties")
    holder.pop("track")
    assert len(seen) == 3 * len(TRACKS) and len(set(seen)) == len(seen), "a question repeated across levels"
    print(f"  {len(seen)} questions over {len(TRACKS)} levels, no repeats")


class HoldsTiltAfterAnswering(AIControls):
    """Answers TRUE by tilting hard left, then KEEPS holding left for 3 seconds --
    the situation that used to slam the car into a wall."""
    def __init__(self):
        super().__init__(answers=(True,))
        self.hold_left = 0
        self.log = []          # (phase, x, y, heading) every time the game reads the controls

    def answer_input(self):
        a = super().answer_input()
        if a["choice"] is not None:
            self.hold_left = 180
        return a

    def get_drive_input(self):
        car = holder["car"]
        if self.hold_left > 0:
            self.hold_left -= 1
            self.log.append(("held", car.x, car.y, car.heading))
            return 1.0, -1.0                      # full throttle, hard left
        self.log.append(("normal", car.x, car.y, car.heading))
        if self.questions_seen:
            raise _StopRace()
        return super().get_drive_input()


class _StopRace(Exception):
    pass


def test_no_slam_after_answering():
    font = MagicMock()
    font.size.side_effect = lambda txt: (12 * len(txt), 24)
    pg.reset_mock()
    ai = HoldsTiltAfterAnswering()
    FakeClock.now = 0.0
    try:
        main.run_race(MagicMock(), FakeClock(), ai, font, font, font, "TESTER")
    except _StopRace:
        pass
    held = [(x, y, h) for phase, x, y, h in ai.log if phase == "held"]
    # 1) while the controller is still tilted the car waits (clock paused) -- up to RESUME_MAX
    frozen = 1
    while frozen < len(held) and held[frozen][:2] == held[0][:2]:
        frozen += 1
    frozen_secs = frozen * FRAME
    assert main.RESUME_MAX - 0.1 <= frozen_secs <= main.RESUME_MAX + 0.15, frozen_secs
    # 2) then steering fades in: the first 0.25s turns much less than a later 0.25s at full lock
    moving = held[frozen - 1:]
    q = int(0.25 / FRAME)
    turn_first = abs(wrap(moving[q][2] - moving[0][2]))
    turn_later = abs(wrap(moving[3 * q][2] - moving[2 * q][2]))
    assert turn_first < 0.6 * turn_later, (turn_first, turn_later)
    print(f"  held hard left after answering: car waited {frozen_secs:.2f}s, then turned "
          f"{turn_first:.2f} rad in its first 0.25s vs {turn_later:.2f} rad at full lock")


def test_rivals_and_knock_out():
    """1v1: one rival per level. A fast player who answers everything right
    wins; a steady player with a wrong answer loses and is knocked out."""
    font = MagicMock()
    font.size.side_effect = lambda txt: (12 * len(txt), 24)

    for lv, name in enumerate(["SPAM BOT", "TROJAN", "ZERO-DAY"]):
        assert [r.name for r in agents.make_rivals(TRACKS[lv], lv)] == [name], "a different rival each level"

    pg.reset_mock()
    FakeClock.now = 0.0
    holder["track"] = TRACKS[0]
    good = main.run_race(MagicMock(), FakeClock(), AIControls((True, True, True), speed=230), font, font, font,
                         "TESTER", TRACKS[0], (1, 3))
    names = [row[1] for row in good["standings"]]
    assert names[0] == "TESTER" and names[1] == "SPAM BOT" and len(names) == 2, good["standings"]
    me = next(row for row in good["standings"] if row[3])
    assert abs(me[2] - good["time_secs"]) < 1e-6, "your time in the standings includes your penalties"
    assert good["place"] == 1 and good["qualified"]

    pg.reset_mock()
    FakeClock.now = 0.0
    bad = main.run_race(MagicMock(), FakeClock(), AIControls(speed=150), font, font, font, "STEADY", TRACKS[0], (1, 3))
    assert bad["place"] == 2 and not bad["qualified"], (bad["place"], bad["standings"])
    rival = bad["standings"][0]
    print(f"  fast, all right: won ({good['time_secs']:.1f}s vs {good['standings'][1][2]:.1f}s);"
          f" steady, one wrong: lost ({bad['time_secs']:.1f}s vs {rival[1]} {rival[2]:.1f}s) -> knocked out")

    # knocked out on level 1: levels 2 and 3 are estimated as that level's rival's time + 50%
    estimates = [agents.estimated_time(t, k) for k, t in enumerate(TRACKS) if k >= 1]
    theirs = [agents.Rival(t, agents.rival_for(k)).run_to_finish(0.0) for k, t in enumerate(TRACKS) if k >= 1]
    assert all(e == s * 1.5 for e, s in zip(estimates, theirs))
    total, penalty, right, asked = main.run_totals([bad], estimates)
    assert abs(total - (bad["time_secs"] + sum(estimates))) < 1e-6
    assert penalty == bad["penalty_secs"] and asked == 3 and right == 2
    row = main.make_row("STEADY", total, penalty, right, asked)
    assert set(row) == {"username", "time", "penalty", "correct"} and row["time"].endswith("s")
    assert row["correct"] == "2/3" and "est" not in row["time"], "same format as a full run"
    print(f"  knocked out on level 1 -> scoreboard row {row}")


def test_pickups_slipstream_and_taunts():
    """Pickups get collected and do their jobs, EMPs slow rivals, rivals talk."""
    import pickups as pickups_mod
    font = MagicMock()
    font.size.side_effect = lambda txt: (12 * len(txt), 24)
    got, zapped, said, drafted, taken = [], [], [], [], []
    real_update, real_emp, real_bubble = pickups_mod.Pickups.update, agents.Rival.hit_by_emp, main.draw_bubble
    real_take = pickups_mod.Pickups.take

    def spy_take(self, x, y):
        p = real_take(self, x, y)
        if p is not None:
            taken.append(p.kind)
        return p

    def spy_update(self, dt, car):
        p = real_update(self, dt, car)
        if p is not None:
            got.append(p.kind)
        if car.draft > 0.5:
            drafted.append(car.draft)
        return p

    def spy_emp(self):
        zapped.append(self.name)
        return real_emp(self)

    pickups_mod.Pickups.update = spy_update
    pickups_mod.Pickups.take = spy_take
    agents.Rival.hit_by_emp = spy_emp
    main.draw_bubble = lambda screen, words, x, y, colour: said.append(words)
    try:
        pg.reset_mock()
        FakeClock.now = 0.0
        result = main.run_race(MagicMock(), FakeClock(), AIControls(), font, font, font, "TESTER", TRACKS[0], (1, 3))
    finally:
        pickups_mod.Pickups.update, agents.Rival.hit_by_emp, main.draw_bubble = real_update, real_emp, real_bubble
        pickups_mod.Pickups.take = real_take
    assert result is not None
    assert {"BOOST", "SHIELD", "EMP"} <= set(got), f"should drive over every kind of pickup: {got}"
    assert zapped, "an EMP should hit the rivals"
    assert said, "rivals should say something"
    assert taken, "the rival should grab some pickups too"
    all_lines = {line for lines in agents.TAUNTS.values() for group in lines.values() for line in group}
    assert set(said) <= all_lines
    print(f"  collected {len(got)} pickups ({', '.join(sorted(set(got)))}), EMP hit {len(zapped)} rivals,"
          f" rivals spoke {len(set(said))} different lines, slipstream frames {len(drafted)};"
          f" the rival took {len(taken)} ({', '.join(sorted(set(taken)))})")


def test_dev_mode_cheats():
    """Hidden dev mode: cheats work, and the run is flagged so it's kept off the scoreboard."""
    import devmode
    font = MagicMock()
    font.size.side_effect = lambda txt: (12 * len(txt), 24)
    devmode.all_off()
    devmode.start_run()
    for cheat in ("ghost", "no_penalties", "freeze_rival", "show_answers"):
        devmode.toggle(cheat)
    try:
        pg.reset_mock()
        FakeClock.now = 0.0
        holder["track"] = TRACKS[2]
        r = main.run_race(MagicMock(), FakeClock(), AIControls((False, False, False), speed=150), font, font, font,
                          "DEV", TRACKS[2], (3, 3))
    finally:
        devmode.all_off()
    assert r["penalty_secs"] == 0 and r["questions_correct"] == 0, "no penalties for wrong answers"
    assert r["place"] == 1, "a frozen rival can't win"
    assert r["dev"] is True, "a cheated run must be flagged"
    assert holder["car"].ghost
    devmode.start_run()
    assert not devmode.used_this_run(), "the next player starts clean"
    print(f"  cheats on: 0/3 right, no penalty, rival frozen -> won in {r['time_secs']:.1f}s, run flagged as dev")


def test_track_surface_builds():
    for t in TRACKS:
        surf = main.build_track_surface(t)
        assert surf is not None
    print(f"  all {len(TRACKS)} track surfaces drawn without errors")


if __name__ == "__main__":
    for fn in (test_track_surface_builds, test_full_race, test_all_levels_with_shared_deck,
               test_no_slam_after_answering, test_rivals_and_knock_out, test_pickups_slipstream_and_taunts, test_dev_mode_cheats):
        print(fn.__name__)
        fn()
    print("\nOK: main.py race loop runs every level with end-of-lap questions, boosts, penalties, rivals,"
          " pickups and taunts.")
