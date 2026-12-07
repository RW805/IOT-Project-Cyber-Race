"""
Sound effects and music, all made by code -- no downloaded files, so nothing to
licence and nothing to go missing.

The sounds are synthesised (sine/square/saw waves, noise, envelopes) and saved
as .wav files in the sounds/ folder. They come with the game; if any are missing
they're made again the first time the game starts (takes a few seconds on a Pi).

    python3 sound.py            check every sound is made and the right length
    python3 sound.py --rebuild  make every .wav again (after changing a sound)
    python3 sound.py --play     listen to every sound (needs speakers)

In the game:  sound.init(settings) once after pygame.init(), then
    sound.play("correct")        a one-off effect
    sound.music("race")          start a looping track ("menu", "race" or None)
    sound.engine(speed, boost)   every frame while racing (speed 0..1)
The accessibility menu's SOUND setting picks: music + effects, effects only, or
off. With no speakers or audio device the game simply runs silently.
"""
import math
import os
import random
import struct
import sys
import wave
from array import array

RATE = 22050
SOUND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")

ENGINE_LOOP = 0.5                       # seconds; every engine pitch fits whole cycles in this
ENGINE_PITCHES = [46, 64, 86, 112]      # Hz (even numbers, so they loop without a click)


# --- Building blocks -------------------------------------------------------------
def _n(secs):
    return int(secs * RATE)


def _note(semitones_from_a4):
    return 440.0 * 2 ** (semitones_from_a4 / 12)


def _saw(phase):
    return 2.0 * (phase % 1.0) - 1.0


def _square(phase, duty=0.5):
    return 1.0 if (phase % 1.0) < duty else -1.0


def _tri(phase):
    p = phase % 1.0
    return 4 * p - 1 if p < 0.5 else 3 - 4 * p


def _env(i, n, attack=0.005, release=0.05):
    """Attack-release envelope for sample i of n."""
    t, total = i / RATE, n / RATE
    if t < attack:
        return t / attack
    if t > total - release:
        return max(0.0, (total - t) / release)
    return 1.0


def _mix(buf, start, samples, gain=1.0, wrap=False):
    """Add samples into buf at start. wrap=True carries anything past the end round
    to the beginning (for seamless music loops)."""
    n = len(buf)
    for k, v in enumerate(samples):
        j = start + k
        if j >= n:
            if not wrap:
                break
            j %= n
        buf[j] += v * gain


def _lowpass(samples, cutoff):
    a = 1 - math.exp(-2 * math.pi * cutoff / RATE)
    out, y = [], 0.0
    for s in samples:
        y += a * (s - y)
        out.append(y)
    return out


def _tone(freq, secs, wave_fn=math.sin, decay=None, attack=0.005, release=0.05, slide=0.0):
    """One note. `slide` = how much the pitch moves (x freq) by the end; `decay` = an
    exponential fade rate."""
    n = _n(secs)
    out, phase = [], 0.0
    for i in range(n):
        f = freq * (1 + slide * i / n)
        phase += f / RATE
        v = wave_fn(2 * math.pi * phase) if wave_fn is math.sin else wave_fn(phase)
        e = _env(i, n, attack, release)
        if decay:
            e *= math.exp(-decay * i / RATE)
        out.append(v * e)
    return out


def _noise(secs, decay=20.0, rng=None, attack=0.001):
    rng = rng or random.Random(1)
    n = _n(secs)
    return [(rng.random() * 2 - 1) * math.exp(-decay * i / RATE) * min(1.0, i / max(1, _n(attack)))
            for i in range(n)]


def _seq(parts):
    out = []
    for p in parts:
        out += p
    return out


def _normalise(samples, peak=0.85):
    top = max(1e-9, max(abs(s) for s in samples))
    return [s * peak / top for s in samples]


# --- Sound effects ---------------------------------------------------------------
def _beep():
    return _normalise(_tone(660, 0.16, _square, release=0.04), 0.5)


def _go():
    a = _tone(990, 0.45, _square, decay=3, release=0.15)
    b = _tone(1485, 0.45, math.sin, decay=3, release=0.15)
    return _normalise([x + 0.5 * y for x, y in zip(a, b)], 0.6)


def _correct():
    notes = [0, 4, 7, 12]                       # a bright major arpeggio, going up
    parts = [_tone(_note(3 + s), 0.09 if k < 3 else 0.32, _square, decay=4 if k == 3 else 0, release=0.03)
             for k, s in enumerate(notes)]
    return _normalise(_seq(parts), 0.55)


def _wrong():
    a = _tone(150, 0.45, _saw, slide=-0.35, release=0.1)
    b = _tone(157, 0.45, _saw, slide=-0.35, release=0.1)
    return _normalise(_lowpass([x + y for x, y in zip(a, b)], 1400), 0.6)


def _boost():
    n = _n(0.9)
    rng = random.Random(3)
    out, y = [], 0.0
    for i in range(n):
        t = i / n
        cut = 300 + 4200 * t                    # a whoosh that opens up
        a = 1 - math.exp(-2 * math.pi * cut / RATE)
        y += a * ((rng.random() * 2 - 1) - y)
        out.append(y * math.sin(math.pi * t) ** 0.7)
    rise = _tone(220, 0.9, _saw, slide=1.5, attack=0.05, release=0.3)
    return _normalise([x + 0.25 * r for x, r in zip(out, _lowpass(rise, 2500))], 0.7)


def _wall():
    thud = _tone(70, 0.22, math.sin, decay=14, slide=-0.4)
    crunch = _lowpass(_noise(0.22, decay=22, rng=random.Random(5)), 2200)
    return _normalise([a + 0.8 * b for a, b in zip(thud, crunch)], 0.75)


def _pickup():
    parts = [_tone(_note(s), 0.06, _tri, release=0.02) for s in (12, 16, 19, 24, 28)]
    return _normalise(_seq(parts) + _tone(_note(31), 0.25, _tri, decay=8), 0.5)


def _shield():
    n = _n(0.8)
    out, p1, p2 = [], 0.0, 0.0
    for i in range(n):
        t = i / RATE
        p1 += (520 + 60 * math.sin(t * 30)) / RATE
        p2 += 783 / RATE
        e = min(1.0, t / 0.05) * math.exp(-3 * t)
        out.append((math.sin(2 * math.pi * p1) + 0.6 * math.sin(2 * math.pi * p2)) * e)
    return _normalise(out, 0.5)


def _emp():
    zap = _tone(1800, 0.55, _square, slide=-0.93, release=0.12)
    buzz = _lowpass(_noise(0.55, decay=5, rng=random.Random(9)), 3000)
    return _normalise([a * 0.6 + b for a, b in zip(zap, buzz)], 0.7)


def _overtake():
    return _normalise(_tone(523, 0.07, _square, release=0.02) + _tone(784, 0.14, _square, decay=10), 0.4)


def _question():
    return _normalise(_tone(880, 0.08, math.sin) + _tone(1175, 0.18, math.sin, decay=8), 0.5)


def _taunt():
    """A little robot chirp for when a rival talks."""
    rng = random.Random(11)
    parts = [_tone(rng.choice([600, 760, 900, 1100]), 0.045, _square, release=0.01) for _ in range(6)]
    return _normalise(_lowpass(_seq(parts), 3000), 0.32)


def _finish():
    tune = [(0, 0.12), (4, 0.12), (7, 0.12), (12, 0.24), (7, 0.12), (12, 0.5)]
    return _normalise(_seq([_tone(_note(3 + s), d, _square, decay=2, release=0.04) for s, d in tune]), 0.55)


def _menu():
    return _normalise(_tone(1320, 0.05, _tri, release=0.02), 0.3)


def _engine(freq):
    """One seamless engine loop: a buzzy saw with a lumpy rumble."""
    n = _n(ENGINE_LOOP)
    out = []
    for i in range(n):
        t = i / RATE
        ph = freq * t
        v = _saw(ph) * 0.6 + _square(ph * 0.5, 0.3) * 0.35 + math.sin(2 * math.pi * ph * 2) * 0.15
        v *= 0.75 + 0.25 * math.sin(2 * math.pi * (freq / 2) * t)
        out.append(v)
    # low-pass round the loop twice so the filter has settled by the seam
    out = _lowpass(out + out, 900)[n:]
    return _normalise(out, 0.5)


# --- Music -----------------------------------------------------------------------
# A minor synthwave loop: Am - F - C - G, two bars each.
CHORDS = [(0, [0, 3, 7]), (-4, [0, 4, 7]), (3, [0, 4, 7]), (-2, [0, 4, 7])]    # root (from A), shape


def _music(bpm, drums, bars=8):
    step = 60 / bpm / 4                     # one sixteenth note
    total = _n(step * 16 * bars)
    buf = [0.0] * total
    rng = random.Random(21)
    for bar in range(bars):
        root, shape = CHORDS[(bar // 2) % len(CHORDS)]
        bar_start = bar * 16
        # pad: the chord held for the bar, soft detuned saws
        pad_secs = step * 16 + 0.4          # rings on into the next bar, so there's no gap
        pad = [0.0] * _n(pad_secs)
        for s in shape:
            for detune in (0.997, 1.003):
                tone = _tone(_note(root + s - 12) * detune, pad_secs, _saw, attack=0.08, release=0.45)
                for k, v in enumerate(tone):
                    pad[k] += v
        _mix(buf, _n(bar_start * step), _lowpass(pad, 700), 0.05, wrap=True)
        for k in range(16):
            at = _n((bar_start + k) * step)
            # bass: eighth notes, octave jumps
            if k % 2 == 0:
                semis = root - 24 + (12 if k % 4 == 2 else 0)
                _mix(buf, at, _lowpass(_tone(_note(semis), step * 1.8, _saw, decay=5, release=0.03), 600), 0.32,
                     wrap=True)
            # arpeggio: sixteenths up and down the chord
            pattern = [0, 1, 2, 3, 2, 1, 0, 1]
            idx = pattern[k % len(pattern)]
            semis = root + (shape + [12])[idx]
            _mix(buf, at, _tone(_note(semis), step * 0.9, _square, decay=14, release=0.02), 0.06 if drums else 0.05)
            if drums:
                if k % 4 == 0:              # kick on every beat
                    _mix(buf, at, _tone(110, 0.2, math.sin, decay=18, slide=-0.65), 0.55)
                if k % 8 == 4:              # clap on 2 and 4
                    _mix(buf, at, _lowpass(_noise(0.14, decay=26, rng=rng), 2500), 0.22)
                if k % 2 == 1:              # hi-hat on the off-beats
                    hat = _noise(0.04, decay=90, rng=rng)
                    hat = [a - b for a, b in zip(hat, _lowpass(hat, 4000))]
                    _mix(buf, at, hat, 0.14)
    return _normalise(buf, 0.8)


EFFECTS = {
    "beep": _beep, "go": _go, "correct": _correct, "wrong": _wrong, "boost": _boost,
    "wall": _wall, "pickup": _pickup, "shield": _shield, "emp": _emp, "overtake": _overtake,
    "question": _question, "taunt": _taunt, "finish": _finish, "menu": _menu,
}
for _k, _f in enumerate(ENGINE_PITCHES):
    EFFECTS[f"engine{_k}"] = (lambda f=_f: _engine(f))
MUSIC = {
    "music_race": lambda: _music(118, drums=True),
    "music_menu": lambda: _music(92, drums=False),
}


# --- Saving ----------------------------------------------------------------------
def _path(name):
    return os.path.join(SOUND_DIR, name + ".wav")


def _save(name, samples):
    os.makedirs(SOUND_DIR, exist_ok=True)
    data = array("h", (max(-32767, min(32767, int(s * 32767))) for s in samples))
    if sys.byteorder != "little":
        data.byteswap()
    with wave.open(_path(name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())


def build(rebuild=False, verbose=False):
    """Make any missing .wav files (or all of them). Returns how many were made."""
    made = 0
    for name, fn in list(EFFECTS.items()) + list(MUSIC.items()):
        if rebuild or not os.path.exists(_path(name)):
            if verbose:
                print(f"  making {name}.wav")
            try:
                _save(name, fn())
                made += 1
            except OSError as e:
                print(f"sound: couldn't save {name}.wav ({e})")
    return made


# --- Playing ---------------------------------------------------------------------
class _Audio:
    """Everything is a no-op until init() works, so there's never a crash for
    want of speakers."""

    def __init__(self):
        self.ok = False
        self.mode = "all"
        self.sounds = {}
        self.engine_channels = []
        self.current_music = None
        self.music_volume = 0.45
        self.engine_on = False

    def init(self, settings=None):
        import pygame
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(RATE, -16, 1, 512)
            if build(verbose=False):
                print("sound: made the missing sound files")
            pygame.mixer.set_num_channels(16)
            pygame.mixer.set_reserved(len(ENGINE_PITCHES))
            for name in EFFECTS:
                self.sounds[name] = pygame.mixer.Sound(_path(name))
            self.engine_channels = [pygame.mixer.Channel(k) for k in range(len(ENGINE_PITCHES))]
            self.ok = True
        except Exception as e:          # no audio device, no mixer, missing SDL_mixer...
            print(f"sound: off ({e})")
            self.ok = False
        self.set_mode((settings or {}).get("audio", "all"))

    def set_mode(self, mode):
        self.mode = mode
        if not self.ok:
            return
        import pygame
        if mode != "all":
            pygame.mixer.music.stop()
        elif self.current_music:
            name, self.current_music = self.current_music, None
            self.music(name)
        if mode == "off":
            self.engine_stop()

    def play(self, name, volume=1.0):
        if not self.ok or self.mode == "off" or name not in self.sounds:
            return
        snd = self.sounds[name]
        snd.set_volume(volume)
        snd.play()

    def music(self, name, volume=None):
        """Loop 'menu' or 'race' music; None stops it. Keeps playing if it's already on."""
        if volume is not None:
            self.music_volume = volume
        if not self.ok:
            self.current_music = name
            return
        import pygame
        if name == self.current_music and pygame.mixer.music.get_busy():
            pygame.mixer.music.set_volume(self.music_volume)
            return
        self.current_music = name
        pygame.mixer.music.stop()
        if name and self.mode == "all":
            try:
                pygame.mixer.music.load(_path("music_" + name))
                pygame.mixer.music.set_volume(self.music_volume)
                pygame.mixer.music.play(-1, fade_ms=600)
            except Exception as e:
                print(f"sound: no music ({e})")

    def duck(self, ducked):
        """Quieter music while a question is on screen."""
        if self.ok and self.mode == "all":
            import pygame
            pygame.mixer.music.set_volume(self.music_volume * (0.35 if ducked else 1.0))

    def engine(self, speed, boosting=False):
        """speed 0..1 (over 1 when boosting). Fades between the pitched loops so
        the engine note rises with speed."""
        if not self.ok or self.mode == "off":
            return
        if not self.engine_on:
            for ch, k in zip(self.engine_channels, range(len(ENGINE_PITCHES))):
                ch.play(self.sounds[f"engine{k}"], loops=-1)
                ch.set_volume(0.0)
            self.engine_on = True
        pos = max(0.0, min(len(ENGINE_PITCHES) - 1.0, speed * (len(ENGINE_PITCHES) - 1.4) + 0.2))
        loud = 0.16 + 0.16 * min(1.0, speed) + (0.08 if boosting else 0.0)
        for k, ch in enumerate(self.engine_channels):
            weight = max(0.0, 1.0 - abs(pos - k))
            ch.set_volume(weight * loud)

    def engine_stop(self):
        if self.engine_on:
            for ch in self.engine_channels:
                ch.stop()
        self.engine_on = False


_audio = _Audio()
init = _audio.init
set_mode = _audio.set_mode
play = _audio.play
music = _audio.music
duck = _audio.duck
engine = _audio.engine
engine_stop = _audio.engine_stop


def pre_init():
    """Call before pygame.init(): a small buffer keeps the sounds in time with the game."""
    import pygame
    try:
        pygame.mixer.pre_init(RATE, -16, 1, 512)
    except Exception:
        pass


if __name__ == "__main__":
    if "--rebuild" in sys.argv:
        print(f"made {build(rebuild=True, verbose=True)} sound files in {SOUND_DIR}")
    else:
        build(verbose=True)
    for name in list(EFFECTS) + list(MUSIC):
        with wave.open(_path(name)) as w:
            secs = w.getnframes() / w.getframerate()
            assert w.getframerate() == RATE and w.getnchannels() == 1 and secs > 0.03, name
            frames = w.readframes(w.getnframes())
            peak = max(abs(v) for v in struct.unpack(f"<{w.getnframes()}h", frames))
            assert 2000 < peak <= 32767, f"{name}: too quiet or clipped ({peak})"
    with wave.open(_path("engine0")) as w:
        assert abs(w.getnframes() / RATE - ENGINE_LOOP) < 0.001
    with wave.open(_path("music_race")) as w:
        race_secs = w.getnframes() / RATE
    assert 15 < race_secs < 20, race_secs
    if "--play" in sys.argv:
        import pygame
        import time
        pygame.mixer.init(RATE, -16, 1, 512)
        for name in EFFECTS:
            print("playing", name)
            pygame.mixer.Sound(_path(name)).play()
            time.sleep(0.9)
    print(f"OK: {len(EFFECTS)} sound effects and {len(MUSIC)} music loops made, right length, not silent"
          f" or clipped (race music loop {race_secs:.1f}s).")
