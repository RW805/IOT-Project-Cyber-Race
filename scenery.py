"""
Scenery: the cyber "world" around each track -- server racks with blinking
lights, chips, data towers and radar dishes, linked by circuit traces with data
pulses running along them, plus a start gantry over the line whose lights
follow the 3-2-1-GO.

* Fixed per track: the layout comes from a random generator seeded with the
  track's id, so every player on every machine sees exactly the same scenery.
* Never in the way: objects are only placed where there's free space -- clear of
  the road, grass and walls (and of the HUD in the top corners).
* Cheap: everything that doesn't move is drawn once onto the track picture.
  Only the lights and pulses are drawn each frame (a few dozen small shapes).
* Accessibility: dimmer in high contrast, and nothing blinks or moves when
  "reduce flashing & effects" is on.

Run `python3 scenery.py` to check every track's scenery stays clear of the road.
"""
import math
import random

import pygame

import theme
from theme import P
from track import WALL_THICKNESS, HUD_AREA

CLEARANCE = 14            # px between scenery and the outside edge of the wall
SPACING = 12              # px between scenery objects
BOOST_PANEL = (940, 0, 1280, 115)   # top-right corner where the BOOST panel appears
MAX_OBJECTS = 40

# kind -> footprint (w, h) options
KINDS = {
    "rack": [(30, 56), (56, 30)],
    "tower": [(48, 48), (40, 56)],
    "chip": [(52, 52), (40, 40)],
    "dish": [(40, 40)],
}
KIND_WEIGHTS = [("rack", 4), ("chip", 3), ("tower", 3), ("dish", 1)]


def _k():
    """Brightness for scenery: dimmer in high contrast so the road stays clearest."""
    return 0.5 if theme.S.mode == "high_contrast" else 1.0


def _c(colour, amount):
    return theme.scale(colour, amount * _k())


class Scenery:
    def __init__(self, track, screen_size=(theme.WIDTH, theme.HEIGHT)):
        self.track = track
        self.w, self.h = screen_size
        self.objects = []      # (kind, pygame.Rect)
        self.leds = []         # (x, y, phase, rate, colour name)
        self.dishes = []       # (x, y, phase)
        self.traces = []       # list of points, an L-shaped path between two objects
        self.packets = []      # (trace index, phase, speed px/s)
        self.gantry = None
        rng = random.Random(track.track_id)      # same scenery every time for this track
        blocked = self._blocked_mask()
        self._place_objects(rng, blocked)
        self._link_objects(rng)
        self._make_gantry()

    # -- where things may go --------------------------------------------------------
    def _blocked_mask(self):
        """A mask of everywhere scenery must NOT go: road, grass, walls (+ clearance),
        the HUD corners and the screen edge."""
        surf = pygame.Surface((self.w, self.h))
        surf.fill((0, 0, 0))
        reach = self.track.wall_dist + WALL_THICKNESS + CLEARANCE
        for x, y in self.track.samples[::2]:
            pygame.draw.circle(surf, (255, 255, 255), (x, y), reach)
        for x0, y0, x1, y1 in (HUD_AREA, BOOST_PANEL):
            pygame.draw.rect(surf, (255, 255, 255), (x0, y0, x1 - x0, y1 - y0))
        pygame.draw.rect(surf, (255, 255, 255), (0, 0, self.w, self.h), 18)
        return pygame.mask.from_threshold(surf, (255, 255, 255), (1, 1, 1, 255))

    @staticmethod
    def _fits(blocked, rect):
        foot = pygame.mask.Mask((rect.w + 2 * SPACING, rect.h + 2 * SPACING), fill=True)
        return blocked.overlap(foot, (rect.x - SPACING, rect.y - SPACING)) is None

    @staticmethod
    def _claim(blocked, rect):
        foot = pygame.mask.Mask((rect.w + 2 * SPACING, rect.h + 2 * SPACING), fill=True)
        blocked.draw(foot, (rect.x - SPACING, rect.y - SPACING))

    def _place_objects(self, rng, blocked):
        spots = [(x + rng.randint(-8, 8), y + rng.randint(-8, 8))
                 for x in range(30, self.w - 60, 26) for y in range(30, self.h - 60, 26)]
        rng.shuffle(spots)
        names = [k for k, w in KIND_WEIGHTS for _ in range(w)]
        for x, y in spots:
            if len(self.objects) >= MAX_OBJECTS:
                break
            kind = rng.choice(names)
            for w, h in rng.sample(KINDS[kind], len(KINDS[kind])):
                rect = pygame.Rect(x, y, w, h)
                if self._fits(blocked, rect):
                    self._claim(blocked, rect)
                    self.objects.append((kind, rect))
                    self._add_lights(rng, kind, rect)
                    break

    def _add_lights(self, rng, kind, r):
        if kind == "rack":
            vertical = r.h > r.w
            n = 5 if vertical else 3
            for i in range(n):
                if vertical:
                    x, y = r.x + r.w - 7, r.y + 8 + i * (r.h - 14) // n
                else:
                    x, y = r.x + 8 + i * (r.w - 14) // n, r.y + r.h - 7
                self.leds.append((x, y, rng.uniform(0, 6.3), rng.uniform(1.5, 4.5), rng.choice(("GREEN", "CYAN"))))
        elif kind == "tower":
            self.leds.append((r.centerx, r.y + 5, rng.uniform(0, 6.3), 1.2, "RED"))
        elif kind == "dish":
            self.dishes.append((r.centerx, r.centery, rng.uniform(0, 2.0)))
        elif kind == "chip":
            self.leds.append((r.x + 9, r.y + 9, rng.uniform(0, 6.3), 0.8, "CAR_BOOST"))

    def _link_objects(self, rng):
        """Circuit traces between nearby objects: an L-shape (across then down),
        kept only if it doesn't cross the track."""
        free = self._blocked_mask()       # traces may run between objects, just not onto the track
        centres = [r.center for _, r in self.objects]
        for i, a in enumerate(centres):
            near = sorted((math.dist(a, b), j) for j, b in enumerate(centres) if j > i)
            for d, j in near[:2]:
                if d > 240:
                    break
                b = centres[j]
                corner = (b[0], a[1]) if rng.random() < 0.5 else (a[0], b[1])
                path = [a, corner, b]
                if all(self._segment_clear(free, p, q) for p, q in zip(path, path[1:])):
                    self.traces.append(path)
                    for _ in range(rng.randint(1, 2)):
                        self.packets.append((len(self.traces) - 1, rng.uniform(0, 1), rng.uniform(40, 90)))

    @staticmethod
    def _segment_clear(blocked, p, q):
        x0, x1 = sorted((int(p[0]), int(q[0])))
        y0, y1 = sorted((int(p[1]), int(q[1])))
        foot = pygame.mask.Mask((x1 - x0 + 3, y1 - y0 + 3), fill=True)
        return blocked.overlap(foot, (x0 - 1, y0 - 1)) is None

    def _make_gantry(self):
        """Two pylons on the walls either side of the start line, and a beam over the road."""
        t = self.track
        tx, ty = t.tangents[0]
        nx, ny = t.normals[0]
        x, y = t.samples[0]
        back = 16                          # just before the line, so the chequers stay visible
        bx, by = x - tx * back, y - ty * back
        reach = t.wall_dist + 3
        self.gantry = {
            "a": (bx + nx * reach, by + ny * reach),
            "b": (bx - nx * reach, by - ny * reach),
            "n": (nx, ny), "t": (tx, ty), "centre": (bx, by),
        }

    # -- drawing --------------------------------------------------------------------
    def draw_static(self, surface):
        """Everything that doesn't move. Drawn once onto the track picture."""
        for path in self.traces:
            pygame.draw.lines(surface, _c(P.CYAN, 0.28), False, path, 2)
            for p in (path[0], path[-1]):
                pygame.draw.circle(surface, _c(P.CYAN, 0.4), p, 4, 1)
        for kind, r in self.objects:
            getattr(self, f"_draw_{kind}")(surface, r)

    def _draw_rack(self, s, r):
        pygame.draw.rect(s, theme.lerp(P.PANEL, P.CYAN, 0.08 * _k()), r)
        pygame.draw.rect(s, _c(P.CYAN, 0.55), r, 2)
        if r.h > r.w:
            for y in range(r.y + 6, r.bottom - 4, 7):
                pygame.draw.line(s, _c(P.CYAN, 0.22), (r.x + 4, y), (r.right - 12, y), 2)
        else:
            for x in range(r.x + 6, r.right - 4, 7):
                pygame.draw.line(s, _c(P.CYAN, 0.22), (x, r.y + 4), (x, r.bottom - 12), 2)

    def _draw_tower(self, s, r):
        depth = 8
        shadow = r.move(depth, depth)
        pygame.draw.rect(s, theme.lerp(P.BG, P.PANEL, 0.6), shadow)
        pygame.draw.polygon(s, theme.lerp(P.PANEL, P.MAGENTA, 0.10 * _k()),
                            [r.topright, (r.right + depth, r.y + depth), shadow.bottomright, r.bottomright])
        pygame.draw.rect(s, theme.lerp(P.PANEL, P.MAGENTA, 0.06 * _k()), r)
        pygame.draw.rect(s, _c(P.MAGENTA, 0.6), r, 2)
        rng = random.Random(r.x * 31 + r.y)
        for wx in range(r.x + 6, r.right - 6, 8):
            for wy in range(r.y + 12, r.bottom - 4, 8):
                lit = rng.random() < 0.35
                pygame.draw.rect(s, _c(P.YELLOW, 0.55) if lit else _c(P.MAGENTA, 0.18), (wx, wy, 4, 4))

    def _draw_chip(self, s, r):
        pin = 5
        body = r.inflate(-2 * pin, -2 * pin)
        for i in range(body.x + 5, body.right - 3, 7):
            pygame.draw.line(s, _c(P.DIM, 0.8), (i, r.y), (i, body.y), 2)
            pygame.draw.line(s, _c(P.DIM, 0.8), (i, body.bottom), (i, r.bottom), 2)
        for i in range(body.y + 5, body.bottom - 3, 7):
            pygame.draw.line(s, _c(P.DIM, 0.8), (r.x, i), (body.x, i), 2)
            pygame.draw.line(s, _c(P.DIM, 0.8), (body.right, i), (r.right, i), 2)
        pygame.draw.rect(s, theme.lerp(P.PANEL, P.BG, 0.3), body)
        pygame.draw.rect(s, _c(P.CYAN, 0.6), body, 2)
        die = body.inflate(-body.w // 2, -body.h // 2)
        pygame.draw.rect(s, _c(P.CYAN, 0.35), die, 1)
        pygame.draw.line(s, _c(P.CYAN, 0.35), die.topleft, die.bottomright, 1)

    def _draw_dish(self, s, r):
        c = r.center
        pygame.draw.circle(s, theme.lerp(P.PANEL, P.GREEN, 0.06 * _k()), c, r.w // 2 - 2)
        pygame.draw.circle(s, _c(P.GREEN, 0.55), c, r.w // 2 - 2, 2)
        pygame.draw.circle(s, _c(P.GREEN, 0.35), c, r.w // 4, 1)
        pygame.draw.line(s, _c(P.GREEN, 0.55), c, (c[0] + r.w // 3, c[1] - r.h // 3), 2)
        pygame.draw.circle(s, _c(P.GREEN, 0.8), (c[0] + r.w // 3, c[1] - r.h // 3), 3)

    def draw_animated(self, surface, t):
        """Blinking lights, radar pings and data pulses. Called every frame (under the car).
        Steady and still when effects are reduced."""
        still = theme.S.reduce_effects
        for x, y, phase, rate, name in self.leds:
            colour = getattr(P, name, P.GREEN)
            on = True if still else math.sin(t * rate + phase) > -0.2
            pygame.draw.circle(surface, _c(colour, 0.95 if on else 0.25), (x, y), 2)
        if still:
            return
        for x, y, phase in self.dishes:
            k = ((t + phase) % 2.0) / 2.0               # 0 -> 1 every 2 seconds
            pygame.draw.circle(surface, _c(P.GREEN, 0.6 * (1 - k)), (x, y), int(20 + 26 * k), 1)
        for i, phase, speed in self.packets:
            path = self.traces[i]
            length = sum(math.dist(p, q) for p, q in zip(path, path[1:]))
            d = (phase * length + t * speed) % length
            for p, q in zip(path, path[1:]):
                seg = math.dist(p, q)
                if d <= seg and seg > 0:
                    f = d / seg
                    pos = (int(p[0] + (q[0] - p[0]) * f), int(p[1] + (q[1] - p[1]) * f))
                    if not any(r.collidepoint(pos) for _, r in self.objects):   # hidden under objects
                        pygame.draw.circle(surface, _c(P.CYAN, 1.0), pos, 3)
                    break
                d -= seg

    def draw_gantry(self, surface, countdown=None):
        """The start gantry, drawn over the car so you drive under it. Its three
        lights follow the start: red one by one, then green at GO, then off."""
        g = self.gantry
        (ax, ay), (bx, by) = g["a"], g["b"]
        tx, ty = g["t"]
        half = 5
        beam = [(ax - tx * half, ay - ty * half), (bx - tx * half, by - ty * half),
                (bx + tx * half, by + ty * half), (ax + tx * half, ay + ty * half)]
        pygame.draw.polygon(surface, theme.lerp(P.PANEL, P.BG, 0.2), beam)
        pygame.draw.polygon(surface, _c(P.DIM, 0.9), beam, 1)
        for px, py in (g["a"], g["b"]):
            pygame.draw.rect(surface, theme.lerp(P.PANEL, P.CYAN, 0.15), (px - 7, py - 7, 14, 14))
            pygame.draw.rect(surface, _c(P.CYAN, 0.8), (px - 7, py - 7, 14, 14), 2)
        # three lights in the middle of the beam
        from effects import COUNTDOWN_SECS, GO_SECS
        if countdown is None or countdown <= -GO_SECS:
            lit, colour = 0, P.RED
        elif countdown <= 0:
            lit, colour = 3, P.GREEN
        else:
            lit, colour = min(3, int(COUNTDOWN_SECS - countdown) + 1), P.RED
        cx, cy = g["centre"]
        nx, ny = g["n"]
        for i in (-1, 0, 1):
            lx, ly = cx + nx * i * 14, cy + ny * i * 14
            on = (i + 1) < lit
            pygame.draw.circle(surface, theme.scale(colour, 1.0 if on else 0.2), (int(lx), int(ly)), 4)


if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((theme.WIDTH, theme.HEIGHT))
    from track import TRACKS

    for t in TRACKS:
        sc = Scenery(t)
        again = Scenery(t)
        assert [r for _, r in sc.objects] == [r for _, r in again.objects], "same scenery every time"
        assert len(sc.objects) >= 8, f"{t.name}: only {len(sc.objects)} objects placed"
        limit = t.wall_dist + WALL_THICKNESS
        for kind, r in sc.objects:
            for px in range(r.x, r.right + 1, 4):
                for py in range(r.y, r.bottom + 1, 4):
                    assert t.nearest(px, py)[1] > limit, f"{t.name}: {kind} at {r} touches the track"
            assert 0 <= r.x and r.right <= theme.WIDTH and 0 <= r.y and r.bottom <= theme.HEIGHT
            assert not r.colliderect(pygame.Rect(HUD_AREA[0], HUD_AREA[1], HUD_AREA[2], HUD_AREA[3])), "under the HUD"
        for path in sc.traces:
            for p, q in zip(path, path[1:]):
                for f in (0.0, 0.25, 0.5, 0.75, 1.0):
                    x, y = p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
                    assert t.nearest(x, y)[1] > limit, f"{t.name}: a trace crosses the track"
        rects = [r for _, r in sc.objects]
        assert not any(a.colliderect(b) for i, a in enumerate(rects) for b in rects[i + 1:]), "objects overlap"
        sc.draw_static(screen)
        for tt in (0.0, 0.7, 1.9):
            sc.draw_animated(screen, tt)
        for cd in (2.5, 0.5, -0.2, -5):
            sc.draw_gantry(screen, cd)
        kinds = {}
        for k, _ in sc.objects:
            kinds[k] = kinds.get(k, 0) + 1
        print(f"  {t.name:13s} {len(sc.objects):2d} objects {kinds}, {len(sc.traces)} traces, "
              f"{len(sc.leds)} lights, {len(sc.packets)} data pulses")
    print("OK: scenery is the same every time, never touches the road, grass, walls or HUD, and draws.")
