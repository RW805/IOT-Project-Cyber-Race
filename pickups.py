"""
Power-up pickups on the track. Drive over one to use it straight away (there's
no button to press -- it all works by tilting).

    BOOST   a short 2-second speed boost
    SHIELD  for 8 seconds, scraping a wall barely slows you down, and it blocks
            the next EMP fired at you
    EMP     your opponent is slowed to 70% speed for 2 seconds

The rival collects them too, and uses them on you: its EMP slows YOU down, and
its shield blocks your EMP. Whoever gets there first takes it; it comes back
6 seconds later. They're in the same places on a track for every player.

Run `python3 pickups.py` to check they're all on the road, clear of the start
line and the HUD, and can be collected.
"""
import math

import pygame

import theme
from theme import P
from track import HUD_AREA

KINDS = ["BOOST", "SHIELD", "EMP"]
SPOTS = [0.2, 0.4, 0.6, 0.8]          # how far round the lap each pickup sits
LANE = 0.38                           # x half-width, alternating sides of the road
RESPAWN = 6.0
COLLECT_DIST = 24                     # px between the car's centre and the pickup's
MINI_BOOST = 2.0
SHIELD_SECS = 8.0

DESCRIBE = {"BOOST": "SPEED BOOST", "SHIELD": "SHIELD UP", "EMP": "EMP BLAST"}


def colour(kind):
    return {"BOOST": P.YELLOW, "SHIELD": P.CYAN, "EMP": P.MAGENTA}[kind]


class Pickup:
    def __init__(self, kind, idx, x, y):
        self.kind, self.idx, self.x, self.y = kind, idx, x, y
        self.wait = 0.0               # seconds until it's back (0 = there now)

    @property
    def ready(self):
        return self.wait <= 0


class Pickups:
    def __init__(self, track):
        self.track = track
        first = sum(ord(c) * (i + 1) for i, c in enumerate(track.track_id)) % len(KINDS)   # a different mix per track
        self.items = []
        for k, frac in enumerate(SPOTS):
            idx = int(frac * track.n)
            side = 1 if k % 2 == 0 else -1
            while True:
                cx, cy = track.samples[idx]
                nx, ny = track.normals[idx]
                x, y = cx + nx * side * LANE * track.half_width, cy + ny * side * LANE * track.half_width
                if not (HUD_AREA[0] - 30 <= x < HUD_AREA[2] + 30 and HUD_AREA[1] - 30 <= y < HUD_AREA[3] + 30):
                    break
                idx = (idx + 8) % track.n          # keep out from under the HUD
            self.items.append(Pickup(KINDS[(first + k) % len(KINDS)], idx, x, y))

    def update(self, dt, car):
        """Count down respawns; returns the kind collected this frame, or None."""
        got = None
        for p in self.items:
            if p.wait > 0:
                p.wait = max(0.0, p.wait - dt)
            elif got is None and math.hypot(car.x - p.x, car.y - p.y) < COLLECT_DIST:
                p.wait = RESPAWN
                got = p
        return got

    def take(self, x, y):
        """A rival driving through: returns the pickup it collects, or None.
        (Respawn timers are counted down by update(), once a frame.)"""
        for p in self.items:
            if p.ready and math.hypot(x - p.x, y - p.y) < COLLECT_DIST:
                p.wait = RESPAWN
                return p
        return None

    def draw(self, surface, now):
        calm = theme.S.reduce_effects
        for p in self.items:
            c = colour(p.kind)
            if not p.ready:
                # a faint outline where it will come back
                pygame.draw.circle(surface, theme.scale(c, 0.3), (int(p.x), int(p.y)), 13, 1)
                continue
            spin = 0 if calm else now * 1.6
            pulse = 1.0 if calm else 1.0 + 0.12 * math.sin(now * 5 + p.idx)
            r = 15 * pulse
            if theme.S.mode != "high_contrast":
                g = theme.glow_sprite(c, 30)
                surface.blit(g, (p.x - 30, p.y - 30), special_flags=pygame.BLEND_ADD)
            hexagon = [(p.x + r * math.cos(spin + k * math.pi / 3), p.y + r * math.sin(spin + k * math.pi / 3))
                       for k in range(6)]
            pygame.draw.polygon(surface, P.PANEL, hexagon)
            pygame.draw.polygon(surface, c, hexagon, 2)
            draw_icon(surface, p.kind, (p.x, p.y), 8, c)


def draw_icon(surface, kind, center, size, c):
    """BOOST: double chevron. SHIELD: a shield. EMP: a lightning bolt."""
    x, y = center
    s = size
    if kind == "BOOST":
        for dx in (-s * 0.45, s * 0.35):
            pygame.draw.lines(surface, c, False, [(x + dx - s * 0.35, y - s * 0.7), (x + dx + s * 0.35, y),
                                                  (x + dx - s * 0.35, y + s * 0.7)], 3)
    elif kind == "SHIELD":
        pts = [(x - s * 0.8, y - s * 0.75), (x + s * 0.8, y - s * 0.75), (x + s * 0.75, y + s * 0.1),
               (x, y + s * 0.95), (x - s * 0.75, y + s * 0.1)]
        pygame.draw.polygon(surface, c, pts, 2)
        pygame.draw.line(surface, c, (x, y - s * 0.5), (x, y + s * 0.6), 2)
    else:
        pts = [(x + s * 0.2, y - s), (x - s * 0.55, y + s * 0.15), (x - s * 0.05, y + s * 0.15),
               (x - s * 0.25, y + s), (x + s * 0.55, y - s * 0.15), (x + s * 0.05, y - s * 0.15)]
        pygame.draw.polygon(surface, c, pts)


if __name__ == "__main__":
    import types
    from track import TRACKS
    for t in TRACKS:
        ps = Pickups(t)
        kinds = sorted(p.kind for p in ps.items)
        assert set(kinds) == set(KINDS), f"{t.name}: every kind should appear ({kinds})"
        for p in ps.items:
            _, d = t.nearest(p.x, p.y, p.idx)
            assert d < t.half_width - 8, f"{t.name}: a pickup is off the road"
            assert min(p.idx, t.n - p.idx) > t.n * 0.1, f"{t.name}: too near the start line"
            assert not (HUD_AREA[0] <= p.x < HUD_AREA[2] and HUD_AREA[1] <= p.y < HUD_AREA[3]), "under the HUD"
        assert [(p.kind, p.x, p.y) for p in ps.items] == [(p.kind, p.x, p.y) for p in Pickups(t).items], \
            "pickups must be in the same place for every player"
        car = types.SimpleNamespace(x=ps.items[1].x + 5, y=ps.items[1].y)
        got = ps.update(1 / 60, car)
        assert got is ps.items[1] and not got.ready
        assert ps.update(1 / 60, car) is None, "can't collect it twice"
        for _ in range(int(RESPAWN * 60) + 2):
            ps.update(1 / 60, types.SimpleNamespace(x=0, y=0))
        assert ps.items[1].ready, "it should come back"
        assert ps.take(ps.items[2].x, ps.items[2].y) is ps.items[2], "a rival can collect one"
        assert ps.update(1 / 60, types.SimpleNamespace(x=ps.items[2].x, y=ps.items[2].y)) is None, \
            "...and then it's gone for you too"
        print(f"  {t.name:13s} " + ", ".join(f"{p.kind} at {p.idx / t.n:.0%}" for p in ps.items))
    print("OK: pickups are on the road, clear of the start and HUD, the same every time, collect once, respawn,"
          " and rivals can take them.")
