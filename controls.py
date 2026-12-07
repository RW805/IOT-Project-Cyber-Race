"""
Tilt controls: a gyro/accelerometer (MPU-6050) on the Raspberry Pi.

Players hold the controller (the sensor board in a box or handle) and tilt it:

    Tilt left / right          -> steer
    Tilt forward / back        -> accelerate / brake
    When a question pops up    -> level the controller, then
                                  tilt LEFT and hold  = TRUE
                                  tilt RIGHT and hold = FALSE
    "Tilt forward" screens     -> tilt forward and hold to carry on

Holding for a moment (a bar fills up) means a wobble never answers by accident.

Wiring the MPU-6050 to the Pi (4 wires):
    VCC -> 3.3V  (pin 1)        SDA -> GPIO2 / SDA (pin 3)
    GND -> GND   (pin 6)        SCL -> GPIO3 / SCL (pin 5)
Then turn on I2C:  sudo raspi-config  ->  Interface Options  ->  I2C  ->  Yes
Check it's seen:   i2cdetect -y 1     (should show 68)
Install:           pip install smbus2

No sensor found (e.g. testing on a laptop)? The keyboard works instead:
arrow keys / WASD to drive; T / F answer straight away, or hold LEFT / RIGHT
to answer like tilting; ENTER carries on.

Run `python3 controls.py` to see live tilt readings. If steering or throttle go
the wrong way, or use the wrong tilt, for how your sensor is mounted, change
the MOUNTING settings below.
"""
import math
import time

import pygame

# --- Sensor -----------------------------------------------------------------------
I2C_BUS = 1               # the Pi's normal I2C bus (pins 3 and 5)
MPU_ADDRESS = 0x68        # 0x69 if the board's AD0 pin is wired high

# --- MOUNTING: which tilt does what ---------------------------------------------------
# "roll" = tipping left/right, "pitch" = tipping forward/back, as the board sees it.
# If the board is mounted turned 90 degrees, swap them; if a direction is backwards,
# flip its SIGN from 1 to -1.
STEER_AXIS = "roll"
STEER_SIGN = 1
THROTTLE_AXIS = "pitch"
THROTTLE_SIGN = 1

# --- FEEL --------------------------------------------------------------------------
MAX_STEER_DEG = 30        # tilt this far for full steering lock
MAX_THROTTLE_DEG = 25     # tilt this far forward for full throttle (back for full brake)
DEADZONE_DEG = 4          # tilts smaller than this count as level
FILTER_ALPHA = 0.96       # how much to trust the gyro vs the accelerometer (see TiltSensor)

ANSWER_TILT = 0.6         # tilt past 60% of full steering to pick TRUE / FALSE
LEVEL_TILT = 0.25         # "level" means within 25% of centre
HOLD_SECS = 0.8           # hold an answer this long to lock it in
CONFIRM_SECS = 1.0        # hold forward this long to carry on from a screen


# --- The MPU-6050 itself ---------------------------------------------------------------
class MPU6050:
    """Reads raw acceleration (g) and rotation (degrees/second) over I2C."""
    PWR_MGMT_1 = 0x6B
    CONFIG = 0x1A
    GYRO_CONFIG = 0x1B
    ACCEL_CONFIG = 0x1C
    DATA_START = 0x3B          # 14 bytes: accel x,y,z, temperature, gyro x,y,z
    ACCEL_PER_G = 16384.0      # at +/-2 g
    GYRO_PER_DPS = 131.0       # at +/-250 degrees/second

    def __init__(self, bus=None, address=MPU_ADDRESS):
        if bus is None:
            import smbus2      # only needed on the Pi
            bus = smbus2.SMBus(I2C_BUS)
        self.bus, self.address = bus, address
        self.bus.write_byte_data(address, self.PWR_MGMT_1, 0)     # wake up (it starts asleep)
        self.bus.write_byte_data(address, self.CONFIG, 3)         # smooth out jitter (~44 Hz filter)
        self.bus.write_byte_data(address, self.GYRO_CONFIG, 0)    # +/-250 degrees/second
        self.bus.write_byte_data(address, self.ACCEL_CONFIG, 0)   # +/-2 g

    @staticmethod
    def _word(hi, lo):
        v = (hi << 8) | lo
        return v - 65536 if v >= 32768 else v      # two's complement: a signed 16-bit number

    def read(self):
        d = self.bus.read_i2c_block_data(self.address, self.DATA_START, 14)
        w = [self._word(d[i], d[i + 1]) for i in range(0, 14, 2)]
        ax, ay, az = (v / self.ACCEL_PER_G for v in w[0:3])
        gx, gy, gz = (v / self.GYRO_PER_DPS for v in w[4:7])
        return (ax, ay, az), (gx, gy, gz)


class TiltSensor:
    """Turns raw readings into steady tilt angles (degrees) with a complementary filter.

    The accelerometer knows which way is down, so it gives the true tilt, but it
    jitters with every shake. The gyro measures how fast the board is turning,
    which is smooth, but adding it up slowly drifts. The filter mixes them: each
    reading it moves the angle by what the gyro says (96%) and nudges it towards
    what the accelerometer says (4%). Smooth and drift-free."""

    def __init__(self, device, clock=time.monotonic):
        self.device, self.clock = device, clock
        self.roll = self.pitch = 0.0
        self.roll0 = self.pitch0 = 0.0         # "level", set by calibrate()
        self._last = None
        self.update()

    @staticmethod
    def accel_angles(ax, ay, az):
        roll = math.degrees(math.atan2(ay, az))
        pitch = math.degrees(math.atan2(-ax, math.hypot(ay, az)))
        return roll, pitch

    def update(self):
        (ax, ay, az), (gx, gy, _) = self.device.read()
        a_roll, a_pitch = self.accel_angles(ax, ay, az)
        now = self.clock()
        if self._last is None:
            self.roll, self.pitch = a_roll, a_pitch
        else:
            dt = min(0.1, max(0.0, now - self._last))
            self.roll = FILTER_ALPHA * (self.roll + gx * dt) + (1 - FILTER_ALPHA) * a_roll
            self.pitch = FILTER_ALPHA * (self.pitch + gy * dt) + (1 - FILTER_ALPHA) * a_pitch
        self._last = now

    def calibrate(self, samples=40, pause=0.01):
        """Whatever way the controller is held right now becomes 'level'."""
        rolls, pitches = [], []
        for _ in range(samples):
            (ax, ay, az), _ = self.device.read()
            r, p = self.accel_angles(ax, ay, az)
            rolls.append(r)
            pitches.append(p)
            if pause:
                time.sleep(pause)
        self.roll0, self.pitch0 = sum(rolls) / samples, sum(pitches) / samples
        self.roll, self.pitch, self._last = self.roll0, self.pitch0, None

    def angles(self):
        """(roll, pitch) in degrees, relative to level."""
        return self.roll - self.roll0, self.pitch - self.pitch0


def _scale(deg, max_deg):
    """Degrees of tilt -> -1..1, with a dead zone in the middle."""
    if abs(deg) < DEADZONE_DEG:
        return 0.0
    v = (abs(deg) - DEADZONE_DEG) / (max_deg - DEADZONE_DEG)
    return math.copysign(min(1.0, v), deg)


# --- What the game uses ------------------------------------------------------------------
class Controls:
    def __init__(self, sensor=None, find_sensor=True, clock=time.monotonic):
        self.clock = clock
        self.sensor = sensor
        self.problem = ""
        if self.sensor is None and find_sensor:
            try:
                self.sensor = TiltSensor(MPU6050())
                self.sensor.calibrate()
            except Exception as e:    # no smbus2, I2C off, nothing wired, ... -> keyboard
                self.sensor = None
                self.problem = f"{type(e).__name__}: {e}"
        self._answer = {}
        self._confirm = {}
        self._keys_down = set()
        self.begin_question()
        self.begin_confirm()

    @property
    def has_gyro(self):
        return self.sensor is not None

    @property
    def source(self):
        return "gyro" if self.has_gyro else "keyboard"

    def recalibrate(self):
        if self.sensor is not None:
            self.sensor.calibrate()

    # -- raw tilt --
    def tilt(self):
        """(steer, throttle), each -1..1, from the sensor; (0, 0) without one."""
        if self.sensor is None:
            return 0.0, 0.0
        self.sensor.update()
        roll, pitch = self.sensor.angles()
        by_name = {"roll": roll, "pitch": pitch}
        steer = _scale(by_name[STEER_AXIS] * STEER_SIGN, MAX_STEER_DEG)
        throttle = _scale(by_name[THROTTLE_AXIS] * THROTTLE_SIGN, MAX_THROTTLE_DEG)
        return steer, throttle

    def _keys(self):
        return pygame.key.get_pressed()

    def get_drive_input(self):
        """(throttle, steer), each -1..1. The keyboard works too, for testing."""
        steer, throttle = self.tilt()
        keys = self._keys()
        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            steer = -1.0
        elif keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            steer = 1.0
        if keys[pygame.K_UP] or keys[pygame.K_w]:
            throttle = 1.0
        elif keys[pygame.K_DOWN] or keys[pygame.K_s]:
            throttle = -1.0
        return throttle, steer

    # -- answering a question by tilting --
    def begin_question(self):
        """Call when a question appears: the player must level the controller
        before an answer can count (they're probably mid-corner)."""
        self._answer = {"levelled": False, "side": None, "since": None}

    def _key_edge(self, *codes):
        keys = self._keys()
        down = any(keys[c] for c in codes)
        tag = codes[0]
        was = tag in self._keys_down
        if down:
            self._keys_down.add(tag)
        else:
            self._keys_down.discard(tag)
        return down and not was

    def answer_input(self):
        """Call every frame while a question is up. Returns a dict:
             choice   True / False once an answer is locked in, else None
             side     True (leaning left) / False (leaning right) / None
             progress 0..1, how far through the hold
             levelled False until the controller has been levelled
        """
        st = self._answer
        if self._key_edge(pygame.K_t):
            self.begin_question()
            return {"choice": True, "side": True, "progress": 1.0, "levelled": True}
        if self._key_edge(pygame.K_f):
            self.begin_question()
            return {"choice": False, "side": False, "progress": 1.0, "levelled": True}

        lean, _ = self.tilt()
        keys = self._keys()
        if keys[pygame.K_LEFT] or keys[pygame.K_a]:
            lean = -1.0
        elif keys[pygame.K_RIGHT] or keys[pygame.K_d]:
            lean = 1.0

        if not st["levelled"]:
            if abs(lean) <= LEVEL_TILT:
                st["levelled"] = True
            return {"choice": None, "side": None, "progress": 0.0, "levelled": st["levelled"]}

        side = True if lean <= -ANSWER_TILT else False if lean >= ANSWER_TILT else None
        now = self.clock()
        if side != st["side"]:
            st["side"], st["since"] = side, now
        progress = 0.0 if side is None else min(1.0, (now - st["since"]) / HOLD_SECS)
        if side is not None and progress >= 1.0:
            self.begin_question()
            return {"choice": side, "side": side, "progress": 1.0, "levelled": True}
        return {"choice": None, "side": side, "progress": progress, "levelled": True}

    # -- "tilt forward and hold to carry on" --
    def begin_confirm(self):
        """Call when a 'tilt forward to continue' screen appears. The player must
        let go of forward first, so finishing a race flat out doesn't skip it."""
        self._confirm = {"released": False, "since": None}

    def confirm_input(self):
        """(done, progress 0..1). Tilt forward (or hold UP) for CONFIRM_SECS."""
        st = self._confirm
        _, throttle = self.tilt()
        keys = self._keys()
        if keys[pygame.K_UP] or keys[pygame.K_w]:
            throttle = 1.0
        now = self.clock()
        if not st["released"]:
            if throttle <= LEVEL_TILT:
                st["released"] = True
            return False, 0.0
        if throttle >= ANSWER_TILT:
            if st["since"] is None:
                st["since"] = now
            progress = min(1.0, (now - st["since"]) / CONFIRM_SECS)
            if progress >= 1.0:
                self.begin_confirm()
                return True, 1.0
            return False, progress
        st["since"] = None
        return False, 0.0


# --- Self-test and live readout -------------------------------------------------------------
class _FakeBus:
    """Pretends to be the MPU-6050's I2C bus, holding still at a chosen tilt."""
    def __init__(self):
        self.writes, self.roll, self.pitch, self.gyro = [], 0.0, 0.0, (0.0, 0.0, 0.0)

    def write_byte_data(self, addr, reg, val):
        self.writes.append((addr, reg, val))

    def read_i2c_block_data(self, addr, reg, n):
        r, p = math.radians(self.roll), math.radians(self.pitch)
        ax, ay, az = -math.sin(p), math.sin(r) * math.cos(p), math.cos(r) * math.cos(p)
        words = [round(ax * 16384), round(ay * 16384), round(az * 16384), 0] + \
                [round(g * 131) for g in self.gyro]
        out = []
        for w in words:
            w = max(-32768, min(32767, w)) & 0xFFFF
            out += [w >> 8, w & 0xFF]
        return out


def _self_test():
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((10, 10))

    bus = _FakeBus()
    dev = MPU6050(bus)
    assert (MPU_ADDRESS, MPU6050.PWR_MGMT_1, 0) in bus.writes, "the sensor must be woken up"

    # raw bytes -> angles
    bus.roll, bus.pitch = 20, -10
    r, p = TiltSensor.accel_angles(*dev.read()[0])
    assert abs(r - 20) < 0.2 and abs(p + 10) < 0.2, (r, p)
    assert MPU6050._word(0xFF, 0xFF) == -1 and MPU6050._word(0x7F, 0xFF) == 32767

    t = [0.0]
    clock = lambda: t[0]
    bus.roll = bus.pitch = 0
    sensor = TiltSensor(dev, clock)
    # a controller that rests slightly tipped is "level" after calibrating
    bus.roll, bus.pitch = 5, 3
    sensor.calibrate(samples=5, pause=0)
    c = Controls(sensor=sensor, clock=clock)
    assert c.tilt() == (0.0, 0.0), c.tilt()

    def settle(roll, pitch, secs=1.5):
        bus.roll, bus.pitch = roll, pitch
        out = None
        for _ in range(int(secs * 60)):
            t[0] += 1 / 60
            out = c.tilt()
        return out

    # steering and throttle
    steer, throttle = settle(5 + 35, 3)
    assert steer == 1.0 and throttle == 0.0, (steer, throttle)
    steer, throttle = settle(5 - 17, 3)
    assert -0.6 < steer < -0.4, steer
    steer, throttle = settle(5, 3 + 30)
    assert throttle == 1.0, throttle
    steer, throttle = settle(5, 3 - 15)
    assert -0.6 < throttle < -0.35, throttle

    # the gyro smooths a sudden jolt
    settle(5, 3)
    bus.roll = 5 + 40                       # accelerometer jumps (a knock), gyro says nothing turned
    t[0] += 1 / 60
    assert c.tilt()[0] < 0.2, "one jolt must not swing the steering"

    # answering: must level first, then hold left for TRUE
    settle(5 - 30, 3)                       # mid-corner, leaning left, when the question appears
    c.begin_question()
    for _ in range(120):
        t[0] += 1 / 60
        a = c.answer_input()
        assert a["choice"] is None, "leaning when the question appears must not answer it"
    assert not a["levelled"]
    settle(5, 3, 0.5)
    t[0] += 1 / 60
    assert c.answer_input()["levelled"]
    bus.roll = 5 - 35                       # now tilt left and hold
    got, frames = None, 0
    while got is None and frames < 200:
        t[0] += 1 / 60
        frames += 1
        a = c.answer_input()
        got = a["choice"]
    assert got is True and 0.7 < frames / 60 < 1.6, (got, frames / 60)

    # a quick wobble right doesn't answer FALSE
    c.begin_question()
    settle(5, 3, 0.3)
    c.answer_input()
    bus.roll = 5 + 35
    for _ in range(int(0.4 * 60)):
        t[0] += 1 / 60
        assert c.answer_input()["choice"] is None
    bus.roll = 5
    for _ in range(30):
        t[0] += 1 / 60
        c.answer_input()
    bus.roll = 5 + 35
    got = None
    for _ in range(200):
        t[0] += 1 / 60
        got = c.answer_input()["choice"]
        if got is not None:
            break
    assert got is False

    # carry on: must let go of forward, then tilt forward and hold
    settle(5, 3 + 30)                       # finished the race flat out
    c.begin_confirm()
    for _ in range(120):
        t[0] += 1 / 60
        assert c.confirm_input() == (False, 0.0), "still flat out from the race must not skip the screen"
    settle(5, 3, 0.5)
    c.confirm_input()
    bus.pitch = 3 + 30
    done, frames = False, 0
    while not done and frames < 300:
        t[0] += 1 / 60
        frames += 1
        done, _ = c.confirm_input()
    assert done and 0.9 < frames / 60 < 2.2, frames / 60

    # no sensor -> keyboard
    k = Controls(find_sensor=False)
    assert k.source == "keyboard" and k.tilt() == (0.0, 0.0)
    print("OK: MPU-6050 readings -> tilt angles, filter, calibration, steering/throttle, "
          "level-then-hold answers, hold-forward to continue, keyboard fallback.")


def _live_readout():
    c = Controls()
    if not c.has_gyro:
        print("No MPU-6050 found, so the game will use the keyboard.")
        print(f"  ({c.problem})")
        print("Check: wired to pins 1, 3, 5, 6?  I2C turned on in raspi-config?")
        print("       `i2cdetect -y 1` shows 68?  `pip install smbus2` done?")
        return
    print("MPU-6050 found and calibrated: hold it level. Tilt it around -- Ctrl+C to stop.")
    try:
        while True:
            steer, throttle = c.tilt()
            roll, pitch = c.sensor.angles()
            print(f"\rroll {roll:6.1f} deg  pitch {pitch:6.1f} deg   ->  steer {steer:5.2f}  throttle {throttle:5.2f}   ",
                  end="", flush=True)
            time.sleep(1 / 30)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    import sys
    if "--live" in sys.argv:
        _live_readout()
    else:
        _self_test()
        print("\nRun `python3 controls.py --live` on the Pi to see live tilt readings.")
