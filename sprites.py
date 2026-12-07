"""
Car designs, drawn once by code and then turned to face any direction.

    racer     you: a sleek single-seater with wings, wheels and a stripe
    bot       SPAM BOT: a boxy delivery bot with an envelope on the roof
    gift      TROJAN: a "free gift" -- a box with a ribbon and bow
    stealth   ZERO-DAY: a dart-shaped stealth car

Each design is drawn at double size and smoothly shrunk as it's turned, so the
edges stay crisp. Turned copies are kept (every 5 degrees), so the game isn't
redrawing them every frame. Headlight beams are made the same way.

Run `python3 sprites.py` to save a sheet of every car in every colour mode.
"""
import math

import pygame

import theme
from theme import P

STEPS = 72                       # turned copies: one every 5 degrees
_SCALE = 2                       # drawn at double size
_W, _H = 48, 32                  # canvas, in normal-size pixels (car points along +x)
_cache = {}


def _pts(points):
    """Car-space points (x forward, y right, centre 0,0) to double-size canvas pixels."""
    return [((_W / 2 + x) * _SCALE, (_H / 2 + y) * _SCALE) for x, y in points]


def _build(style, colour):
    s = pygame.Surface((_W * _SCALE, _H * _SCALE), pygame.SRCALPHA)
    dark = theme.lerp(P.PANEL, colour, 0.22)
    mid = theme.lerp(P.PANEL, colour, 0.55)
    tyre = (18, 18, 26)
    light = (255, 255, 235)
    tail = P.RED if colour != P.RED else P.MAGENTA
    o = 3                          # outline width at double size

    def poly(points, c, width=0):
        pygame.draw.polygon(s, c, _pts(points), width)

    if style == "racer":
        for x0, x1, y0, y1 in ((6, 12, 6.5, 10.5), (-13, -5, 7, 11.5)):          # wheels
            for side in (1, -1):
                poly([(x0, y0 * side), (x1, y0 * side), (x1, y1 * side), (x0, y1 * side)], tyre)
        poly([(13, -9.5), (16.5, -9.5), (16.5, 9.5), (13, 9.5)], mid)                # front wing
        poly([(13, -9.5), (16.5, -9.5), (16.5, 9.5), (13, 9.5)], colour, o)
        body = [(19, 0), (13, 3), (4, 5), (-4, 7.5), (-14, 6.5), (-14, -6.5), (-4, -7.5), (4, -5), (13, -3)]
        poly(body, dark)
        poly([(17, 0), (-13, 1.6), (-13, -1.6)], theme.lerp(colour, P.WHITE, 0.35))    # stripe
        poly(body, colour, o)
        pygame.draw.ellipse(s, mid, pygame.Rect(*_pts([(-7, -3.2)])[0], 10 * _SCALE, 6.4 * _SCALE))
        pygame.draw.ellipse(s, colour, pygame.Rect(*_pts([(-7, -3.2)])[0], 10 * _SCALE, 6.4 * _SCALE), o - 1)
        poly([(-18, -10.5), (-14, -10.5), (-14, 10.5), (-18, 10.5)], mid)            # rear wing
        poly([(-18, -10.5), (-14, -10.5), (-14, 10.5), (-18, 10.5)], colour, o)
        for side in (1, -1):
            poly([(-18, 7 * side), (-16.5, 7 * side), (-16.5, 9.5 * side), (-18, 9.5 * side)], tail)
            pygame.draw.circle(s, light, _pts([(17.5, 1.6 * side)])[0], 1.4 * _SCALE)
    elif style == "bot":
        for x in (-9, 7):                                                            # stubby wheels
            for side in (1, -1):
                poly([(x - 3, 8.5 * side), (x + 3, 8.5 * side), (x + 3, 11 * side), (x - 3, 11 * side)], tyre)
        body = [(15, -6), (15, 6), (12, 9), (-14, 9), (-15, 7), (-15, -7), (-14, -9), (12, -9)]
        poly(body, dark)
        poly(body, colour, o)
        poly([(-10, -5.5), (6, -5.5), (6, 5.5), (-10, 5.5)], mid)                    # envelope on the roof
        pygame.draw.lines(s, P.WHITE, False, _pts([(-10, -5.5), (-2, 0), (6, -5.5)]), 2)
        pygame.draw.lines(s, P.WHITE, False, _pts([(-10, 5.5), (-2, 0), (6, 5.5)]), 2)
        pygame.draw.line(s, colour, _pts([(10, 0)])[0], _pts([(10, -12)])[0], 2)     # antenna
        pygame.draw.circle(s, P.WHITE, _pts([(10, -12.5)])[0], 1.6 * _SCALE)
        for side in (1, -1):
            pygame.draw.circle(s, light, _pts([(14.5, 4 * side)])[0], 1.5 * _SCALE)
            poly([(-15.5, 5 * side), (-14, 5 * side), (-14, 8 * side), (-15.5, 8 * side)], tail)
    elif style == "gift":
        for x in (-8, 8):
            for side in (1, -1):
                poly([(x - 3.5, 9 * side), (x + 3.5, 9 * side), (x + 3.5, 12 * side), (x - 3.5, 12 * side)], tyre)
        body = [(16, -4), (16, 4), (12, 10), (-14, 10), (-14, -10), (12, -10)]
        poly(body, dark)
        poly([(-14, -2), (16, -2), (16, 2), (-14, 2)], colour)                     # ribbon
        poly([(0, -10), (4, -10), (4, 10), (0, 10)], colour)
        poly(body, colour, o)
        for side in (1, -1):                                                         # the bow
            poly([(2, 0), (-4, 5 * side), (-6, 1 * side)], theme.lerp(colour, P.WHITE, 0.4))
            poly([(2, 0), (8, 5 * side), (9, 1 * side)], theme.lerp(colour, P.WHITE, 0.4))
            pygame.draw.circle(s, light, _pts([(15.5, 2.6 * side)])[0], 1.4 * _SCALE)
            poly([(-14.5, 6 * side), (-13, 6 * side), (-13, 9 * side), (-14.5, 9 * side)], tail)
    else:   # stealth
        body = [(21, 0), (2, 5), (-12, 12), (-8, 3), (-8, -3), (-12, -12), (2, -5)]
        poly(body, dark)
        poly([(17, 0), (0, 3), (-6, 0), (0, -3)], mid)                               # canopy
        pygame.draw.line(s, colour, _pts([(2, 5)])[0], _pts([(-8, 3)])[0], 2)
        pygame.draw.line(s, colour, _pts([(2, -5)])[0], _pts([(-8, -3)])[0], 2)
        poly(body, colour, o)
        poly([(-9, -2.5), (-6.5, -2.5), (-6.5, 2.5), (-9, 2.5)], P.WHITE)            # engine glow
        for side in (1, -1):
            pygame.draw.circle(s, light, _pts([(12, 2.5 * side)])[0], 1.2 * _SCALE)
    return s


def _turned(key, base, heading):
    step = round(-math.degrees(heading) / (360 / STEPS)) % STEPS
    k = key + (step,)
    if k not in _cache:
        _cache[k] = pygame.transform.rotozoom(base, step * 360 / STEPS, 1 / _SCALE)
    return _cache[k]


def car_image(style, colour, heading):
    key = ("car", style, tuple(colour))
    if key not in _cache:
        _cache[key] = _build(style, colour)
    return _turned(key, _cache[key], heading)


def draw(surface, x, y, heading, style, colour):
    img = car_image(style, colour, heading)
    surface.blit(img, img.get_rect(center=(int(x), int(y))))


def _beam():
    """Two soft headlight cones pointing along +x, from the car's nose."""
    length, spread = 70, 24
    w, h = (length + 20) * _SCALE, (spread * 2 + 10) * _SCALE
    s = pygame.Surface((w * 2, h), pygame.SRCALPHA)      # centred on the car: beam to the right half
    cx, cy = w, h // 2
    for k in range(14, 0, -1):
        t = k / 14
        a = int(14 * (1 - t) + 3)
        pts = [(cx + 16 * _SCALE, cy - 3 * _SCALE), (cx + (16 + length * t) * _SCALE, cy - spread * t * _SCALE),
               (cx + (16 + length * t) * _SCALE, cy + spread * t * _SCALE), (cx + 16 * _SCALE, cy + 3 * _SCALE)]
        pygame.draw.polygon(s, (255, 250, 220, a), pts)
    return s


def draw_headlights(surface, x, y, heading):
    if theme.S.mode == "high_contrast":
        return
    key = ("beam",)
    if key not in _cache:
        _cache[key] = _beam()
    img = _turned(key, _cache[key], heading)
    surface.blit(img, img.get_rect(center=(int(x), int(y))))


def draw_shield(surface, x, y, now, secs_left):
    """A shimmering bubble round the car (it flickers when about to run out)."""
    if secs_left < 1.5 and not theme.S.reduce_effects and int(now * 10) % 2:
        return
    r = 22 + (0 if theme.S.reduce_effects else 1.5 * math.sin(now * 8))
    pygame.draw.circle(surface, P.CYAN, (int(x), int(y)), int(r), 2)
    if theme.S.mode != "high_contrast":
        ring = pygame.Surface((60, 60), pygame.SRCALPHA)
        pygame.draw.circle(ring, P.CYAN + (40,), (30, 30), int(r) - 2)
        surface.blit(ring, (x - 30, y - 30))


if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((10, 10))
    import settings as settings_mod
    styles = ["racer", "bot", "gift", "stealth"]
    sheet = pygame.Surface((640, 110 * 4))
    sheet.fill((5, 5, 12))
    for row, (mode, _, _) in enumerate(settings_mod.COLOUR_MODES):
        theme.apply_settings(dict(settings_mod.DEFAULTS, colour_mode=mode))
        colours = [P.CAR, P.GREEN, P.MAGENTA, P.RED]
        for k, (st, c) in enumerate(zip(styles, colours)):
            for j, h in enumerate((0.0, -math.pi / 4)):
                x, y = 40 + k * 150 + j * 70, 55 + row * 110
                draw_headlights(sheet, x, y, h)
                draw(sheet, x, y, h, st, c)
                img = car_image(st, c, h)
                assert img.get_width() <= _W + 10, "sprites should be roughly car-sized"
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sprite_sheet.png")
    pygame.image.save(sheet, out)
    print(f"OK: 4 car designs drawn in every colour mode (saved {out}).")
