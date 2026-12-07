"""
Race effects: start lights, sparks, boost flames, grass spray, skid marks,
screen shake and the FINAL LAP banner.

Everything here is drawn with plain circles and lines, so it stays fast on a
Raspberry Pi. Colours come from the current colour mode (theme.P), and screen
shake is switched off by the "reduce flashing & effects" setting.
"""
import math
import random

import pygame

import theme
from theme import P

MAX_PARTICLES = 400            # cap, so a long slide along a wall can't slow the game down
COUNTDOWN_SECS = 3.0           # 3, 2, 1 ...
GO_SECS = 0.7                  # ... then GO! stays up this long while you drive off


class Particles:
    """Short-lived dots: sparks, flames and grass. Each is
    [x, y, vx, vy, life left, life at start, colour, size, drag]."""

    def __init__(self, rng=None):
        self.items = []
        self.rng = rng or random.Random()

    def _add(self, x, y, vx, vy, life, colour, size, drag=3.0):
        if len(self.items) < MAX_PARTICLES:
            self.items.append([x, y, vx, vy, life, life, colour, size, drag])

    def sparks(self, x, y, nx, ny, count=16, speed=320):
        """A burst flying off a wall. (nx, ny) points from the wall into the track."""
        r = self.rng
        base = math.atan2(ny, nx)
        for _ in range(count):
            a = base + r.uniform(-1.1, 1.1)
            s = speed * r.uniform(0.4, 1.2)
            colour = r.choice((P.CAR_BOOST, P.WHITE, P.WHITE, P.MAGENTA))
            self._add(x, y, math.cos(a) * s, math.sin(a) * s, r.uniform(0.25, 0.55), colour, r.uniform(2.0, 3.5), 3.0)

    def flame(self, car):
        """Boost exhaust out of the back of the car."""
        r = self.rng
        c, s = math.cos(car.heading), math.sin(car.heading)
        for side in (-4, -4, 4, 4):           # two flames out of each side of the back
            x = car.x - c * 16 - s * side
            y = car.y - s * 16 + c * side
            a = car.heading + math.pi + r.uniform(-0.3, 0.3)
            v = r.uniform(90, 200)
            colour = r.choice((P.CAR_BOOST, P.CAR_BOOST, P.WHITE, P.MAGENTA))
            self._add(x, y, math.cos(a) * v, math.sin(a) * v, r.uniform(0.15, 0.32), colour, r.uniform(3.0, 5.5), 2.0)

    def grass(self, car):
        """Green flecks thrown up when driving on the grass."""
        if abs(car.speed) < 40:
            return
        r = self.rng
        c, s = math.cos(car.heading), math.sin(car.heading)
        for side in (-7, 7):
            x = car.x - c * 12 - s * side
            y = car.y - s * 12 + c * side
            a = car.heading + math.pi + r.uniform(-0.9, 0.9)
            v = r.uniform(30, 90)
            colour = theme.lerp(P.VERGE_GRID, P.WHITE, r.uniform(0.0, 0.3))
            self._add(x, y, math.cos(a) * v, math.sin(a) * v, r.uniform(0.2, 0.4), colour, r.uniform(1.5, 2.5), 3.0)

    def confetti(self, x, y, count=60):
        """A party popper for 1st place."""
        r = self.rng
        for _ in range(count):
            a = r.uniform(-math.pi, 0)                 # upwards fan
            v = r.uniform(150, 420)
            colour = r.choice((P.CYAN, P.MAGENTA, P.YELLOW, P.GREEN, P.WHITE))
            self._add(x, y, math.cos(a) * v, math.sin(a) * v, r.uniform(0.9, 1.8), colour, r.uniform(2.5, 4.5), 1.6)

    def ring(self, x, y, colour, count=36, speed=380):
        """A ring of dots bursting outwards (EMP blast, pickups)."""
        for k in range(count):
            a = 2 * math.pi * k / count
            self._add(x, y, math.cos(a) * speed, math.sin(a) * speed, 0.45, colour, 3.0, 2.5)

    def streak(self, car):
        """Air rushing past in a slipstream."""
        r = self.rng
        c, s = math.cos(car.heading), math.sin(car.heading)
        side = r.choice((-1, 1)) * r.uniform(9, 16)
        x, y = car.x + c * 14 - s * side, car.y + s * 14 + c * side
        v = -max(120.0, abs(car.speed))
        self._add(x, y, c * v, s * v, 0.18, theme.lerp(P.GREEN, P.WHITE, 0.4), 1.6, 0.0)

    def update(self, dt):
        keep = []
        for p in self.items:
            p[4] -= dt
            if p[4] <= 0:
                continue
            k = max(0.0, 1.0 - p[8] * dt)       # drag slows each particle down
            p[2] *= k
            p[3] *= k
            p[0] += p[2] * dt
            p[1] += p[3] * dt
            keep.append(p)
        self.items = keep

    def draw(self, surface):
        for x, y, _, _, life, life0, colour, size, _ in self.items:
            t = life / life0                     # 1 when born, 0 when gone
            pygame.draw.circle(surface, theme.scale(colour, 0.35 + 0.65 * t), (int(x), int(y)), max(1, int(size * t + 0.5)))


class SkidMarks:
    """Marks left on the road when the car slides: drawn straight onto this
    race's copy of the track, so they stay for the rest of the race at no extra
    cost per frame."""
    WHEEL_BACK, WHEEL_SIDE = 11, 6

    def __init__(self, surface):
        self.surface = surface
        self.last = None                         # rear wheel positions last frame, while sliding

    def _wheels(self, car):
        c, s = math.cos(car.heading), math.sin(car.heading)
        bx, by = car.x - c * self.WHEEL_BACK, car.y - s * self.WHEEL_BACK
        return [(bx - s * side, by + c * side) for side in (-self.WHEEL_SIDE, self.WHEEL_SIDE)]

    @staticmethod
    def sliding(car, throttle, steer):
        """Hard cornering or hard braking at speed, on the road."""
        if not car.on_track:
            return False
        fast = abs(car.speed)
        return (abs(steer) > 0.7 and fast > 170) or (throttle < -0.5 and fast > 120)

    def update(self, car, throttle, steer):
        if not self.sliding(car, throttle, steer):
            self.last = None
            return
        now = self._wheels(car)
        if self.last is not None:
            colour = theme.lerp(P.ROAD, P.CYAN, 0.16)
            for a, b in zip(self.last, now):
                pygame.draw.line(self.surface, colour, a, b, 3)
        self.last = now


class Shake:
    """A short screen shake on a hard wall hit (off when effects are reduced)."""

    def __init__(self, rng=None):
        self.left = 0.0
        self.strength = 0.0
        self.rng = rng or random.Random()

    def kick(self, strength=6.0, secs=0.25):
        if theme.S.reduce_effects:
            return
        self.left, self.strength = secs, strength

    def offset(self, dt):
        if self.left <= 0:
            return 0, 0
        self.left -= dt
        k = self.strength * max(0.0, self.left) / 0.25
        return int(self.rng.uniform(-k, k)), int(self.rng.uniform(-k, k))


def draw_start_lights(surface, font_huge, font_label, left):
    """The 3-2-1-GO lights. `left` counts down from COUNTDOWN_SECS to -GO_SECS:
    a light comes on each second; all three turn green at GO."""
    cx, cy = theme.WIDTH // 2, theme.HEIGHT // 2 - 40
    go = left <= 0
    lit = 3 if go else min(3, int(COUNTDOWN_SECS - left) + 1)
    w, h = 330, 150
    theme.panel(surface, (cx - w // 2, cy - h // 2, w, h), P.GREEN if go else P.RED, alpha=235)
    for i in range(3):
        x = cx - 95 + i * 95
        on = i < lit
        colour = P.GREEN if go else P.RED
        pygame.draw.circle(surface, theme.scale(colour, 1.0 if on else 0.18), (x, cy - 10), 30)
        pygame.draw.circle(surface, theme.scale(colour, 0.6), (x, cy - 10), 30, 3)
    label = "GO!" if go else str(max(1, math.ceil(left)))
    img = font_huge.render(label, True, P.GREEN if go else P.WHITE)
    surface.blit(img, img.get_rect(center=(cx, cy + h // 2 + 50)))
    if not go:
        img = font_label.render("GET READY", True, P.DIM)
        surface.blit(img, img.get_rect(center=(cx, cy + h // 2 - 22)))


def draw_banner(surface, font, text, colour, t_left, t_total):
    """Big text in the middle of the screen that fades out (e.g. FINAL LAP)."""
    k = max(0.0, min(1.0, t_left / (t_total * 0.5)))
    img = font.render(text, True, theme.scale(colour, 0.25 + 0.75 * k))
    surface.blit(img, img.get_rect(center=(theme.WIDTH // 2, theme.HEIGHT // 2 - 120)))


if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((theme.WIDTH, theme.HEIGHT))

    class FakeCar:
        x, y, heading, speed, on_track = 400.0, 300.0, 0.0, 250.0, True

    # particles move, fade and are capped
    p = Particles(random.Random(1))
    p.sparks(100, 100, 0, -1, count=10)
    first = [(q[0], q[1]) for q in p.items]
    p.update(0.05)
    assert all((q[0], q[1]) != f for q, f in zip(p.items, first)), "sparks should move"
    for _ in range(100):
        p.update(0.05)
    assert p.items == [], "sparks should die out"
    for _ in range(200):
        p.sparks(0, 0, 1, 0, count=20)
    assert len(p.items) == MAX_PARTICLES, "particle cap"
    p.draw(screen)

    # skid marks only when sliding, and they stay on the race surface
    surf = pygame.Surface((theme.WIDTH, theme.HEIGHT))
    surf.fill(P.ROAD)
    sk = SkidMarks(surf)
    car = FakeCar()
    sk.update(car, 1.0, 0.0)
    assert sk.last is None, "no skid when driving straight"
    for i in range(10):
        car.x += 4
        sk.update(car, 1.0, 1.0)
    assert surf.get_at((int(car.x) - 20, int(car.y) - 6))[:3] != P.ROAD, "skid mark left on the road"

    # shake: off when effects are reduced
    s = Shake(random.Random(2))
    s.kick()
    assert s.offset(0.016) != (0, 0) or s.offset(0.016) != (0, 0)
    theme.S.reduce_effects = True
    s2 = Shake()
    s2.kick()
    assert s2.offset(0.016) == (0, 0), "no shake with reduced effects"
    theme.S.reduce_effects = False

    big = pygame.font.SysFont(None, 60)
    for left in (2.5, 1.5, 0.5, -0.3):
        draw_start_lights(screen, big, big, left)
    draw_banner(screen, big, "FINAL LAP", P.YELLOW, 1.0, 2.5)
    print("OK: sparks move and fade, particle cap holds, skid marks stay, no shake with reduced effects, "
          "start lights and banner draw.")
