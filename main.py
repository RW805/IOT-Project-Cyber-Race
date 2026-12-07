"""
CyberRace -- a top-down arcade racer with true/false cybersecurity questions.

Three levels, each a 1v1 race against a different rival agent (agents.py):
NEON CIRCUIT vs SPAM BOT, DATA DRIFT vs TROJAN, FIREWALL vs ZERO-DAY (the final
boss). Beat the rival (your time + penalties against its time) to unlock the next
track; lose and you're knocked out, and the levels you didn't reach count as
that level's rival's time + 50%. The overall winner has the lowest total time.
When a run ends, the total is sent to the MySQL scoreboard (scoreboard.py) for display
on a big screen; the game itself keeps no database. Every time you cross the
start/finish line a true/false question pops up (the race clock pauses while
it's on screen). Right answer: a 5-second speed boost.
Wrong answer: 3 seconds added to your race time. Fastest total time wins.

Run:  python3 main.py              (fullscreen; F11 switches to a window and back)
      python3 main.py --windowed   (start in a window, handy for testing)
Controls: tilt a gyro (MPU-6050, see controls.py) -- left/right steers, forward
accelerates, back brakes. Questions: level it, then tilt LEFT and hold for TRUE,
RIGHT and hold for FALSE. Tilt forward and hold to carry on from a screen.
No gyro? Arrow keys / WASD, T / F, ENTER. ESC to quit at any time.
TAB (or the button on the start screen) opens the accessibility settings.
CTRL + SHIFT + D opens the hidden developer menu (cheats; see devmode.py). Runs
that use a cheat are never sent to the scoreboard.

Extras: pickups on the track (pickups.py: BOOST, SHIELD, EMP), slipstream
behind a rival for extra speed, rivals with their own cars and things to say
(agents.py, sprites.py), sound effects and music made by code (sound.py), and
an animated title screen.

The look (colours, fonts, glow effects) lives in theme.py; accessibility
settings (colour mode, text size, reduced effects) in settings.py.
"""
import math
import random
import sys
import time
from collections import deque

import pygame

import settings as settings_mod
import theme
from theme import WIDTH, HEIGHT, P
from car import Car, MAX_SPEED, BOOST_DURATION, BOOST_MULTIPLIER
from controls import Controls
import effects
from scenery import Scenery
import agents
import devmode
import pickups as pickups_mod
import sound
import sprites
from scoreboard import Scoreboard, make_row, sanitise_name
from questions import QuestionDeck
from track import TRACK, TRACKS, LapCounter, WALL_THICKNESS, SCREEN_WALL

FPS = 60
TOTAL_LAPS = 3

# After answering a question the race waits until the controller is level (at
# least RESUME_MIN, at most RESUME_MAX seconds, clock paused), then steering fades
# back in over STEER_FADE seconds -- so a player still tilted from answering
# isn't slammed into a wall. The same fade-in happens at GO.
RESUME_MIN = 0.6
RESUME_MAX = 1.5
STEER_FADE = 0.5
LEVEL_STEER = 0.25
WRONG_ANSWER_PENALTY = 3.0   # seconds added to the race time for a wrong answer

_track_surfaces = {}     # track_id -> the circuit drawn once
_scenery = {}            # track_id -> its Scenery (layout only, so it survives a colour change)
_fonts = {}


def fonts():
    """All fonts, sized for the current text-size setting. Loaded after pygame.init()."""
    if not _fonts:
        _fonts.update(theme.load_fonts())
    return _fonts


def apply_settings(settings):
    """Switch to new accessibility settings: new palette, fonts and track drawing."""
    theme.apply_settings(settings)
    _fonts.clear()
    _track_surfaces.clear()
    sound.set_mode(settings.get("audio", "all"))


# --- Layout helpers ------------------------------------------------------------
def sz(v):
    """Scale a size by the text-size setting, so boxes grow with their text."""
    return int(round(v * theme.S.text_scale))


def lh(font):
    return int(font.get_linesize())


def tw(font, s):
    return int(font.size(s)[0])


def fit(font, s, max_width):
    """Trim `s` with '...' so it fits in max_width."""
    if tw(font, s) <= max_width:
        return s
    while s and tw(font, s + "...") > max_width:
        s = s[:-1]
    return s + "..."


def wrap_lines(font, s, max_width):
    words, lines, line = s.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if tw(font, trial) <= max_width or not line:
            line = trial
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


def draw_lines(surface, font, lines, center_x, top_y, color, line_gap=4):
    y = top_y
    for ln in lines:
        img = font.render(ln, True, color)
        surface.blit(img, img.get_rect(midtop=(center_x, y)))
        y += lh(font) + line_gap
    return y


def wrapped_text(surface, font, s, center_x, top_y, max_width, color=None, line_gap=4):
    """Draw `s` centred, word-wrapped to `max_width`. Returns the y below the last line."""
    return draw_lines(surface, font, wrap_lines(font, s, max_width), center_x, top_y,
                      color or P.WHITE, line_gap)


def text(surface, font, s, pos, color=None, center=False, right=False):
    img = font.render(s, True, color or P.WHITE)
    rect = img.get_rect()
    if center:
        rect.center = pos
    elif right:
        rect.topright = pos
    else:
        rect.topleft = pos
    surface.blit(img, rect)
    return rect


def neon_text(surface, font, s, pos, color, center=True):
    """Text with a faint magenta/cyan split behind it (plain when effects are reduced)."""
    if not theme.S.reduce_effects and theme.S.mode != "high_contrast":
        text(surface, font, s, (pos[0] - 2, pos[1]), theme.scale(P.MAGENTA, 0.7), center=center)
        text(surface, font, s, (pos[0] + 2, pos[1]), theme.scale(P.CYAN, 0.6), center=center)
    return text(surface, font, s, pos, color, center=center)


def blink(now, rate=2.0):
    """On/off for blinking prompts -- always on when flashing is turned off."""
    return theme.S.reduce_effects or int(now * rate) % 2 == 0


def answer_icon(surface, correct, center, size):
    if correct:
        theme.draw_tick(surface, center, size, P.GREEN, max(3, size // 7))
    else:
        theme.draw_cross(surface, center, size, P.RED, max(3, size // 7))


def global_keys(event):
    """Keys that work on every screen. F11 switches between fullscreen and a window;
    CTRL + SHIFT + D opens the hidden developer menu."""
    if devmode.is_combo(event, pygame):
        dev_menu(pygame.display.get_surface())
        devmode.mark_opened()
        return True
    if event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
        try:
            pygame.display.toggle_fullscreen()
        except pygame.error:
            # Some display drivers (e.g. a Pi running without the desktop) can't
            # switch while running: carry on as we are. Use --windowed instead.
            print("F11: this display can't switch to a window while running; start with --windowed")
        return True
    return False


DEV_ROWS = [(cid, name) for cid, name, _ in devmode.CHEATS] + [("all_off", "ALL CHEATS OFF"), ("close", "CLOSE")]


def dev_menu(screen):
    """The hidden developer menu (CTRL + SHIFT + D). Draws over whatever screen
    it was opened from, which waits until it's closed."""
    clock = pygame.time.Clock()
    behind = screen.copy()
    selected = 0
    while True:
        f = fonts()
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if devmode.is_combo(event, pygame):
                return
            if event.type != pygame.KEYDOWN:
                continue
            if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
                return
            if event.key in (pygame.K_UP, pygame.K_w):
                selected = (selected - 1) % len(DEV_ROWS)
            elif event.key in (pygame.K_DOWN, pygame.K_s):
                selected = (selected + 1) % len(DEV_ROWS)
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE, pygame.K_LEFT, pygame.K_RIGHT,
                               pygame.K_a, pygame.K_d):
                key = DEV_ROWS[selected][0]
                if key == "close":
                    return
                if key == "all_off":
                    devmode.all_off()
                else:
                    devmode.toggle(key)
                sound.play("menu")

        screen.blit(behind, (0, 0))
        screen.blit(theme.dim_overlay(210), (0, 0))
        row_h = lh(f["mid"]) + sz(10)
        pw = min(WIDTH - 60, sz(820))
        help_line = next((d for cid, _, d in devmode.CHEATS if cid == DEV_ROWS[selected][0]), "")
        ph = 30 + lh(f["head"]) + 16 + row_h * len(DEV_ROWS) + 16 + (lh(f["small"]) + 4) * 3 + 24
        px, py = WIDTH // 2 - pw // 2, max(10, HEIGHT // 2 - ph // 2)
        theme.panel(screen, (px, py, pw, ph), P.MAGENTA, alpha=240)
        text(screen, f["head"], "// DEV MODE", (px + 30, py + 26), P.MAGENTA)
        text(screen, f["label"], "CTRL+SHIFT+D OR ESC TO CLOSE", (px + pw - 30, py + 26 + lh(f["head"]) // 2
             - lh(f["label"]) // 2), P.DIM, right=True)
        y = py + 30 + lh(f["head"]) + 16
        for i, (key, name) in enumerate(DEV_ROWS):
            r = pygame.Rect(px + 20, y, pw - 40, row_h - 4)
            if i == selected:
                pygame.draw.rect(screen, theme.scale(P.MAGENTA, 0.2), r)
                pygame.draw.rect(screen, P.MAGENTA, r, 2)
            colour = P.YELLOW if key in ("all_off", "close") else P.WHITE
            img = f["mid"].render(name, True, colour)
            screen.blit(img, img.get_rect(midleft=(r.x + 20, r.centery)))
            if key not in ("all_off", "close"):
                on = devmode.is_on(key)
                img = f["mid"].render("ON" if on else "OFF", True, P.GREEN if on else P.DIM)
                screen.blit(img, img.get_rect(midright=(r.right - 20, r.centery)))
            y += row_h
        y += 10
        y = wrapped_text(screen, f["small"], help_line, WIDTH // 2, y, pw - 60, P.CYAN)
        text(screen, f["small"], "Any cheat = this run is NOT sent to the scoreboard.", (WIDTH // 2, y + 4
             + lh(f["small"]) // 2), P.YELLOW, center=True)
        pygame.display.flip()
        clock.tick(FPS)


def draw_dev_overlay(screen, car, rivals, track, laps, fps):
    """DEV badge at the top, and the debug readout if it's switched on."""
    f = fonts()
    if not devmode.any_on():
        return
    names = ", ".join(n for cid, n, _ in devmode.CHEATS if devmode.is_on(cid) and cid != "debug_info")
    badge = "DEV MODE" + (f": {names}" if names else "")
    badge = fit(f["label"], badge, WIDTH - 760)
    w = tw(f["label"], badge) + 30
    theme.panel(screen, (WIDTH // 2 - w // 2, HEIGHT - 40, w, lh(f["label"]) + 12), P.MAGENTA, cut=6)
    text(screen, f["label"], badge, (WIDTH // 2, HEIGHT - 40 + (lh(f["label"]) + 12) // 2), P.MAGENTA, center=True)
    if devmode.is_on("debug_info"):
        me = agents.progress(track, laps)
        lines = [f"FPS {fps:5.1f}", f"X {car.x:6.1f}  Y {car.y:6.1f}", f"SPEED {car.speed:6.1f} px/s",
                 f"HEADING {math.degrees(car.heading) % 360:5.1f}", f"SAMPLE {car.track_idx}/{track.n}",
                 f"ON ROAD {car.on_track}  BOOST {car.boost_timer:0.1f}  SHIELD {car.shield_timer:0.1f}",
                 f"DRAFT {car.draft:0.2f}"]
        for r in rivals:
            lines.append(f"{r.name}: gap {r.progress() - me:+d} samples, speed {r.car.speed:5.1f}")
        h = len(lines) * (lh(f["label"]) + 2) + 16
        y0 = HEIGHT - 50 - h
        theme.panel(screen, (14, y0, max(tw(f["label"], ln) for ln in lines) + 28, h), P.MAGENTA, alpha=220, cut=6)
        for k, ln in enumerate(lines):
            text(screen, f["label"], ln, (26, y0 + 8 + k * (lh(f["label"]) + 2)), P.WHITE)


def get_scenery(track):
    if track.track_id not in _scenery:
        _scenery[track.track_id] = Scenery(track)
    return _scenery[track.track_id]


def hold_bar(surface, center, width, progress, colour, height=8):
    """A bar that fills up while the player holds a tilt."""
    x, y = center[0] - width // 2, center[1] - height // 2
    pygame.draw.rect(surface, theme.scale(colour, 0.25), (x, y, width, height))
    if progress > 0:
        pygame.draw.rect(surface, colour, (x, y, int(width * min(1.0, progress)), height))


def tilt_arrow(surface, center, size, colour, left):
    """A solid triangle pointing left or right (the fonts have no arrow symbols)."""
    x, y = center
    d = -1 if left else 1
    pygame.draw.polygon(surface, colour, [(x + d * size, y), (x - d * size * 0.6, y - size * 0.8),
                                          (x - d * size * 0.6, y + size * 0.8)])


def continue_prompt(surface, controls, words, y, now, progress=0.0):
    """'TILT FORWARD & HOLD TO <words>' with a fill bar (or ENTER on a keyboard)."""
    f = fonts()
    gyro = controls is not None and getattr(controls, "has_gyro", False)
    line = f"TILT FORWARD & HOLD TO {words}" if gyro else f"PRESS ENTER TO {words}"
    text(surface, f["label"], line, (WIDTH // 2, y), P.CYAN if (progress > 0 or blink(now, 1.2)) else P.DIM,
         center=True)
    if gyro:
        hold_bar(surface, (WIDTH // 2, y + lh(f["label"]) // 2 + 12), sz(260), progress, P.CYAN, 6)


# --- Track -------------------------------------------------------------------
def build_track_surface(track):
    """Draw the whole circuit once so each frame is a single blit.

    Layered circles give the outline of the walls and road edges for free: a
    wall-coloured band at wall_dist..wall_dist+thickness, covered by the green
    verge within wall_dist of any part of the circuit, then the road edge and the
    road. Where two sections run close, their verges merge and one wall is left
    between them -- exactly where the collision code puts it. The neon lines are
    then drawn again on a separate layer, blurred, and added on top as a glow
    (skipped in high contrast or with effects reduced)."""
    W, H = WIDTH, HEIGHT
    hw, wd = track.half_width, track.wall_dist
    pts = track.samples[::2]
    plain = theme.S.reduce_effects or theme.S.mode == "high_contrast"

    surf = pygame.Surface((W, H))
    theme.draw_background(surf)
    get_scenery(track).draw_static(surf)     # racks, chips, towers... in the free space

    for x, y in pts:
        pygame.draw.circle(surf, P.MAGENTA, (x, y), wd + WALL_THICKNESS)
    for x, y in pts:
        pygame.draw.circle(surf, P.VERGE, (x, y), wd)

    # data-grid texture on the verge only (masked to the verge shape)
    if P.VERGE_GRID != P.VERGE:
        pattern = pygame.Surface((W, H), pygame.SRCALPHA)
        for gx in range(0, W, 12):
            pygame.draw.line(pattern, P.VERGE_GRID + (255,), (gx, 0), (gx, H))
        for gy in range(0, H, 12):
            pygame.draw.line(pattern, P.VERGE_GRID + (255,), (0, gy), (W, gy))
        mask = pygame.Surface((W, H), pygame.SRCALPHA)
        mask.fill((0, 0, 0, 0))
        for x, y in pts:
            pygame.draw.circle(mask, (255, 255, 255, 70), (x, y), wd - 1)
        pattern.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
        surf.blit(pattern, (0, 0))

    for x, y in pts:
        pygame.draw.circle(surf, P.CYAN, (x, y), hw + 3)
    for x, y in pts:
        pygame.draw.circle(surf, P.ROAD, (x, y), hw)

    # centre dashes
    for i in range(0, track.n - 4, 8):
        pygame.draw.line(surf, P.ROAD_LINE, track.samples[i], track.samples[i + 3], 2)

    # start/finish line: checks
    squares = 8
    left, right = track.edge_point(0, +1), track.edge_point(0, -1)
    tx, ty = track.tangents[0]
    for row in (0, 1):
        for k in range(squares):
            f0, f1 = k / squares, (k + 1) / squares
            p0 = (left[0] + (right[0] - left[0]) * f0, left[1] + (right[1] - left[1]) * f0)
            p1 = (left[0] + (right[0] - left[0]) * f1, left[1] + (right[1] - left[1]) * f1)
            ox, oy = tx * 7 * row, ty * 7 * row
            colour = P.WHITE if (k + row) % 2 == 0 else P.BG
            pygame.draw.polygon(surf, colour, [
                (p0[0] + ox, p0[1] + oy), (p1[0] + ox, p1[1] + oy),
                (p1[0] + ox + tx * 7, p1[1] + oy + ty * 7), (p0[0] + ox + tx * 7, p0[1] + oy + ty * 7)])

    # wall round the edge of the screen
    pygame.draw.rect(surf, P.MAGENTA, (0, 0, W, H), SCREEN_WALL)

    if not plain:
        # glow layer: just the neon lines, blurred and added on top
        glow = pygame.Surface((W, H))
        glow.fill((0, 0, 0))
        for x, y in pts:
            pygame.draw.circle(glow, P.MAGENTA, (x, y), wd + WALL_THICKNESS)
        for x, y in pts:
            pygame.draw.circle(glow, (0, 0, 0), (x, y), wd)
        for x, y in pts:
            pygame.draw.circle(glow, theme.scale(P.CYAN, 0.75), (x, y), hw + 3)
        for x, y in pts:
            pygame.draw.circle(glow, (0, 0, 0), (x, y), hw)
        pygame.draw.rect(glow, P.MAGENTA, (0, 0, W, H), SCREEN_WALL)
        pygame.draw.line(glow, P.WHITE, left, right, 6)
        glow = theme.blur(glow, (W, H), factor=3, passes=2)
        surf.blit(glow, (0, 0), special_flags=pygame.BLEND_ADD)
        surf.blit(theme.scanlines(), (0, 0))
    return surf


def draw_track(surface, track=TRACK):
    if track.track_id not in _track_surfaces:
        _track_surfaces[track.track_id] = build_track_surface(track)
    surface.blit(_track_surfaces[track.track_id], (0, 0))


# --- Car ---------------------------------------------------------------------
# Which design each car uses (sprites.py): you, then the rivals by name.
CAR_STYLES = {"SPAM BOT": "bot", "TROJAN": "gift", "ZERO-DAY": "stealth"}


def draw_trail(surface, trail, colour):
    """Light trail behind the car: fades from the car colour to the road colour."""
    n = len(trail)
    for i in range(1, n):
        t = i / n
        pygame.draw.line(surface, theme.lerp(P.ROAD, colour, t * 0.85), trail[i - 1], trail[i], max(1, int(8 * t)))


def draw_car(surface, car, color=None, trail=None, style="racer", lights=False):
    """A car (sprites.py), with a neon glow under it, an optional light trail
    behind and headlight beams in front."""
    color = color or P.CAR
    if trail:
        draw_trail(surface, trail, color)
    if theme.S.mode != "high_contrast":
        g = theme.glow_sprite(color, 40)
        surface.blit(g, (car.x - 40, car.y - 40), special_flags=pygame.BLEND_ADD)
        surface.blit(g, (car.x - 40, car.y - 40), special_flags=pygame.BLEND_ADD)
    if lights:
        sprites.draw_headlights(surface, car.x, car.y, car.heading)
    sprites.draw(surface, car.x, car.y, car.heading, style, color)


# --- Start screen --------------------------------------------------------------
HORIZON = 708          # where the neon floor starts on the title screen
_title_cache = {}


def _sun():
    """A striped synthwave sun, drawn once (it sits behind the title)."""
    key = ("sun", P.MAGENTA, P.YELLOW)
    if key not in _title_cache:
        r = 165
        sun = pygame.Surface((r * 2, r), pygame.SRCALPHA)
        for y in range(r):
            t = y / r
            c = theme.lerp(P.YELLOW, P.MAGENTA, t)
            half = math.sqrt(max(0.0, r * r - (r - y) ** 2))
            gap = t > 0.45 and int((y - r * 0.45) / (4 + 9 * (1 - t))) % 2 == 1   # stripes near the bottom
            if not gap:
                pygame.draw.line(sun, theme.scale(c, 0.32) + (255,), (r - half, y), (r + half, y))
        _title_cache[key] = sun
    return _title_cache[key]


def draw_title_background(screen, now):
    """The start screen's animated backdrop: circuit board, a synthwave sun behind
    the title, a neon floor rushing towards you, and the four cars racing across
    it. Still and plain when effects are reduced; plain black in high contrast."""
    theme.draw_menu_background(screen, now)
    if theme.S.mode == "high_contrast":
        return
    calm = theme.S.reduce_effects
    sun = _sun()
    screen.blit(sun, sun.get_rect(midbottom=(WIDTH // 2, 252)), special_flags=pygame.BLEND_ADD)

    # the floor: lines fanning out from the middle, and lines rushing down towards you
    floor = pygame.Rect(0, HORIZON, WIDTH, HEIGHT - HORIZON)
    pygame.draw.rect(screen, theme.lerp(P.BG, P.MAGENTA, 0.06), floor)
    line = theme.scale(P.MAGENTA, 0.55)
    for k in range(-12, 13):
        pygame.draw.line(screen, line, (WIDTH // 2 + k * 18, HORIZON), (WIDTH // 2 + k * 150, HEIGHT), 1)
    scroll = 0.0 if calm else (now * 0.9) % 1.0
    for k in range(7):
        t = (k + scroll) / 7
        y = HORIZON + (HEIGHT - HORIZON) * t * t
        pygame.draw.line(screen, line, (0, int(y)), (WIDTH, int(y)), 1)
    pygame.draw.line(screen, P.MAGENTA, (0, HORIZON), (WIDTH, HORIZON), 2)

    # the race: you, chased by the three rivals, overtaking each other as they go
    pack = (WIDTH // 2) if calm else ((now * 230) % (WIDTH + 700)) - 350
    cars = [("racer", P.CAR, 0)] + [(CAR_STYLES[n], getattr(P, c), k + 1) for k, (n, c, _) in
                                    enumerate(agents.RIVALS)]
    for style, colour, k in cars:
        wobble = 0.0 if calm else 70 * math.sin(now * 0.8 + k * 1.9)
        x = pack + 120 - k * 85 + wobble
        y = HORIZON + 18 + (k % 2) * 22
        for j in range(1, 12):           # light trail
            pygame.draw.line(screen, theme.lerp(P.BG, colour, 0.9 - j * 0.07),
                             (int(x - 14 - j * 9), y), (int(x - 14 - (j - 1) * 9), y), max(1, 7 - j // 2))
        sprites.draw(screen, x, y, 0.0, style, colour)


def draw_title(screen, font, now):
    """CYBERRACE, with a quick glitch every few seconds (not when effects are reduced)."""
    theme.draw_glow_title(screen, font, "CYBERRACE", P.CYAN, (WIDTH // 2, 170))
    if theme.S.reduce_effects or theme.S.mode == "high_contrast" or (now % 4.5) > 0.14:
        return
    rng = random.Random(int(now * 30))
    area = pygame.Rect(WIDTH // 2 - 360, 110, 720, 120)
    for _ in range(6):
        h = rng.randint(4, 16)
        y = rng.randint(area.top, area.bottom - h)
        strip = screen.subsurface((area.x, y, area.w, h)).copy()
        screen.blit(strip, (area.x + rng.randint(-24, 24), y))

def access_button_rect():
    f = fonts()
    w = tw(f["button"], "ACCESSIBILITY   [TAB]") + 70
    h = lh(f["button"]) + 30
    return pygame.Rect(WIDTH - 24 - w, 24, w, h)


def draw_access_button(screen, focused):
    f = fonts()
    r = access_button_rect()
    theme.panel(screen, (r.x, r.y, r.w, r.h), P.YELLOW, cut=10)
    if focused:
        pygame.draw.rect(screen, P.YELLOW, r.inflate(-6, -6), 2)
    # a little "person" accessibility icon
    cx, cy = r.x + 22, r.centery
    pygame.draw.circle(screen, P.YELLOW, (cx, cy - 8), 3)
    pygame.draw.line(screen, P.YELLOW, (cx - 7, cy - 3), (cx + 7, cy - 3), 2)
    pygame.draw.line(screen, P.YELLOW, (cx, cy - 3), (cx, cy + 4), 2)
    pygame.draw.line(screen, P.YELLOW, (cx, cy + 4), (cx - 5, cy + 11), 2)
    pygame.draw.line(screen, P.YELLOW, (cx, cy + 4), (cx + 5, cy + 11), 2)
    img =f["label"].render("ACCESSIBILITY   [TAB]", True, P.YELLOW if focused else P.WHITE)
    screen.blit(img, img.get_rect(midleft=(r.x + 40, r.centery)))
    return r


def get_player_name(screen, clock, font_big=None, font_small=None, settings=None, controls=None):
    """Start screen: type a callsign. Also opens the accessibility menu
    (TAB, the button in the corner, or UP/DOWN to select it and ENTER).
    F2 re-levels the gyro: whatever way it's held becomes 'level'."""
    if settings is None:
        settings = settings_mod.load()
    levelled_at = -10.0
    name = ""
    focus = "name"          # or "access"
    sound.music("menu", 0.4)
    start = time.time()
    while True:
        f = fonts()
        button = access_button_rect()
        open_menu = False
        for event in pygame.event.get():
            if global_keys(event):
                continue
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    pygame.quit(); sys.exit()
                elif event.key == pygame.K_TAB:
                    open_menu = True
                elif event.key == pygame.K_F2 and controls is not None and controls.has_gyro:
                    controls.recalibrate()
                    levelled_at = time.time() - start
                elif event.key in (pygame.K_UP, pygame.K_DOWN):
                    focus = "access" if focus == "name" else "name"
                elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if focus == "access":
                        open_menu = True
                    elif name.strip():
                        return sanitise_name(name)
                elif event.key == pygame.K_BACKSPACE:
                    focus = "name"
                    name = name[:-1]
                    sound.play("menu", 0.4)
                elif event.unicode and event.unicode.isprintable() and len(name) < 16:
                    focus = "name"
                    name += event.unicode
                    sound.play("menu", 0.4)
            elif event.type == pygame.MOUSEMOTION:
                if button.collidepoint(event.pos):
                    focus = "access"
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                if button.collidepoint(event.pos):
                    open_menu = True

        if open_menu:
            accessibility_menu(screen, clock, settings)
            focus = "name"
            continue

        now = time.time() - start
        draw_title_background(screen, now)
        draw_access_button(screen, focus == "access")
        draw_title(screen, f["title"], now)
        text(screen, f["label"], "//  ANSWER FAST.  DRIVE FASTER.  //", (WIDTH // 2, 235), P.MAGENTA, center=True)

        # callsign box
        bw = max(520, tw(f["big"], "> " + "W" * 16 + "_") + 80)
        bh = 22 + lh(f["label"]) + 10 + lh(f["big"]) + 8 + lh(f["label"]) + 18
        bx, by = WIDTH // 2 - bw // 2, 270
        theme.panel(screen, (bx, by, bw, bh), P.CYAN)
        if focus == "name":
            pygame.draw.rect(screen, theme.scale(P.CYAN, 0.6), (bx + 6, by + 6, bw - 12, bh - 12), 1)
        y = by + 22
        text(screen, f["label"], "ENTER CALLSIGN", (bx + 30, y), P.DIM)
        y += lh(f["label"]) + 10
        cursor = "_" if (blink(now, 2.5) and focus == "name") else " "
        text(screen, f["big"], f"> {name}{cursor}", (bx + 30, y), P.WHITE)
        y += lh(f["big"]) + 8
        text(screen, f["label"], "PRESS ENTER TO CONNECT", (bx + bw - 30, y),
             P.CYAN if blink(now, 1.2) else P.DIM, right=True)

        # how to play
        rows = [
            ("DRIVE", "Tilt left / right to steer, forward to go, back to brake", P.CYAN, None),
            ("QUESTIONS", "Every lap: level it, tilt & hold LEFT = True, RIGHT = False", P.CYAN, None),
            ("1V1", "A new cyber threat every level -- beat it to go on", P.CYAN, None),
            ("PICKUPS", "Drive over them: BOOST, SHIELD, or EMP to slow rivals", P.CYAN, None),
            ("CORRECT", f"{BOOST_DURATION:.0f} second speed boost", P.GREEN, True),
            ("WRONG", f"+{WRONG_ANSWER_PENALTY:.0f} seconds on your time", P.RED, False),
        ]
        label_w = max(tw(f["label"], r[0]) for r in rows) + 60
        rw = min(WIDTH - 40, label_w + max(tw(f["small"], r[1]) for r in rows) + 80)
        row_h = max(lh(f["small"]), lh(f["label"])) + sz(6)
        ry = by + bh + (22 if theme.S.text_scale <= 1.0 else 12)
        rh = 26 + row_h * len(rows) + 14
        rx = WIDTH // 2 - rw // 2
        theme.panel(screen, (rx, ry, rw, rh), P.MAGENTA)
        for k, (label, value, colour, icon) in enumerate(rows):
            y = ry + 22 + k * row_h
            lab = f["label"].render(label, True, colour)
            screen.blit(lab, lab.get_rect(midleft=(rx + 30, y + row_h // 2)))
            val = f["small"].render(value, True, P.WHITE)
            screen.blit(val, val.get_rect(midleft=(rx + 30 + label_w, y + row_h // 2)))
            if icon is not None:
                answer_icon(screen, icon, (rx + 30 + label_w - 24, y + row_h // 2), sz(16))

        # which controller is in use
        if controls is not None:
            if controls.has_gyro:
                msg, colour = "CONTROLLER: GYRO   |   HOLD IT LEVEL AND PRESS F2 TO RE-LEVEL", P.GREEN
                if now - levelled_at < 2.0:
                    msg = "CONTROLLER LEVELLED"
            else:
                msg, colour = "CONTROLLER: KEYBOARD (NO GYRO FOUND -- RUN python3 controls.py --live)", P.YELLOW
            m = f["label"].size(msg)
            theme.panel(screen, (WIDTH // 2 - m[0] // 2 - 20, HEIGHT - 24 - m[1] // 2 - 6, m[0] + 40, m[1] + 12),
                        colour, cut=6)
            text(screen, f["label"], msg, (WIDTH // 2, HEIGHT - 24), colour, center=True)
        pygame.display.flip()
        clock.tick(FPS)


# --- Accessibility menu ----------------------------------------------------------
MENU_ROWS = [
    ("colour_mode", "COLOUR MODE"),
    ("text_size", "TEXT SIZE"),
    ("reduce_effects", "REDUCE FLASHING & EFFECTS"),
    ("audio", "SOUND"),
    ("reset", "RESET TO DEFAULTS"),
    ("back", "BACK"),
]


def _menu_value(settings, key):
    if key == "colour_mode":
        return next(n for i, n, _ in settings_mod.COLOUR_MODES if i == settings[key])
    if key == "text_size":
        return next(n for i, n, _ in settings_mod.TEXT_SIZES if i == settings[key])
    if key == "reduce_effects":
        return "On" if settings[key] else "Off"
    if key == "audio":
        return next(n for i, n, _ in settings_mod.AUDIO_MODES if i == settings.get(key, "all"))
    return None


def _menu_help(settings, key):
    if key == "colour_mode":
        return next(d for i, _, d in settings_mod.COLOUR_MODES if i == settings[key])
    if key == "audio":
        return next(d for i, _, d in settings_mod.AUDIO_MODES if i == settings.get(key, "all")) + \
            " Turn it down if loud sounds bother you."
    return {
        "text_size": "Makes all the reading text bigger -- questions, the HUD and menus.",
        "reduce_effects": "Turns off blinking, screen flashes, scanlines and glow.",
        "reset": "Put every setting back to normal.",
        "back": "Save and go back to the start screen.",
    }[key]


def _preview(screen, x, y, w, h):
    """Little samples of every colour that matters, in the current mode."""
    f = fonts()
    theme.panel(screen, (x, y, w, h), P.DIM, cut=10)
    text(screen, f["label"], "PREVIEW", (x + 24, y + 14), P.DIM)
    chips = ["ROAD EDGE", "WALL", "GRASS", "CAR", "BOOSTED", "RIGHT", "WRONG"]
    cw = (w - 48) // len(chips)
    top = y + 14 + lh(f["label"]) + 10
    ch = sz(46)
    for i, label in enumerate(chips):
        cx = x + 24 + i * cw + cw // 2
        box = pygame.Rect(cx - cw // 2 + 8, top, cw - 16, ch)
        pygame.draw.rect(screen, P.ROAD, box)
        if label == "ROAD EDGE":
            pygame.draw.line(screen, P.CYAN, (box.x + 8, box.centery), (box.right - 8, box.centery), 4)
        elif label == "WALL":
            pygame.draw.line(screen, P.MAGENTA, (box.x + 8, box.centery), (box.right - 8, box.centery), 6)
        elif label == "GRASS":
            pygame.draw.rect(screen, P.VERGE, box.inflate(-10, -10))
            for gx in range(box.x + 5, box.right - 5, 8):
                pygame.draw.line(screen, theme.lerp(P.VERGE, P.VERGE_GRID, 0.3), (gx, box.y + 5), (gx, box.bottom - 6))
        elif label in ("CAR", "BOOSTED"):
            fake = type("C", (), {"x": box.centerx, "y": box.centery, "heading": 0.0})()
            draw_car(screen, fake, P.CAR_BOOST if label == "BOOSTED" else P.CAR)
        else:
            answer_icon(screen, label == "RIGHT", box.center, min(ch - 12, sz(28)))
        text(screen, f["label"], label, (cx, box.bottom + 6 + lh(f["label"]) // 2), P.WHITE, center=True)
    ty = top + ch + 12 + lh(f["label"]) + 10
    sample = fit(f["big"], "Is this text easy to read?", w - 48)
    if ty + lh(f["big"]) < y + h:
        text(screen, f["big"], sample, (x + w // 2, ty + lh(f["big"]) // 2), P.WHITE, center=True)


def accessibility_menu(screen, clock, settings):
    """Choose colour mode, text size and reduced effects. Changes show straight
    away and are saved when you leave. Keyboard: UP/DOWN pick, LEFT/RIGHT or
    ENTER change, ESC back. Mouse: click a setting to change it."""
    selected = 0
    start = time.time()
    while True:
        f = fonts()
        # layout (recomputed every frame: it changes when the text size does)
        px, pw = 90, WIDTH - 180
        py = 130
        row_h = max(lh(f["mid"]), lh(f["label"])) + sz(18)
        help_lines = wrap_lines(f["small"], _menu_help(settings, MENU_ROWS[selected][0]), pw - 80)
        ph = 20 + row_h * len(MENU_ROWS) + 14 + len(help_lines) * (lh(f["small"]) + 2) + 18
        row_rects = [pygame.Rect(px + 16, py + 20 + i * row_h, pw - 32, row_h - 6) for i in range(len(MENU_ROWS))]

        def change(i, step):
            nonlocal selected
            key = MENU_ROWS[i][0]
            if key == "back":
                return "back"
            if key == "reset":
                settings.clear()
                settings.update(settings_mod.DEFAULTS)
            else:
                settings_mod.cycle(settings, key, step)
            apply_settings(settings)
            sound.play("menu")
            settings_mod.save(settings)
            return None

        leave = False
        for event in pygame.event.get():
            if global_keys(event):
                continue
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE, pygame.K_TAB):
                    leave = True
                elif event.key in (pygame.K_UP, pygame.K_w):
                    selected = (selected - 1) % len(MENU_ROWS)
                    sound.play("menu", 0.5)
                elif event.key in (pygame.K_DOWN, pygame.K_s):
                    selected = (selected + 1) % len(MENU_ROWS)
                    sound.play("menu", 0.5)
                elif event.key in (pygame.K_LEFT, pygame.K_a):
                    if MENU_ROWS[selected][0] not in ("reset", "back"):
                        change(selected, -1)
                elif event.key in (pygame.K_RIGHT, pygame.K_d, pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    if change(selected, +1) == "back":
                        leave = True
            elif event.type == pygame.MOUSEMOTION:
                for i, r in enumerate(row_rects):
                    if r.collidepoint(event.pos):
                        selected = i
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for i, r in enumerate(row_rects):
                    if r.collidepoint(event.pos):
                        selected = i
                        # click the left half of the value to go back a step
                        step = -1 if event.pos[0] < r.right - (r.w // 4) else +1
                        if change(i, step) == "back":
                            leave = True
        if leave:
            settings_mod.save(settings)
            return

        now = time.time() - start
        f = fonts()   # may have changed size just now
        theme.draw_menu_background(screen, now)
        theme.draw_glow_title(screen, f["huge"], "ACCESSIBILITY", P.CYAN, (WIDTH // 2, 62))
        text(screen, fonts()["label"], "//  MAKE CYBERRACE WORK FOR YOU  //", (WIDTH // 2, 108), P.MAGENTA, center=True)

        theme.panel(screen, (px, py, pw, ph), P.CYAN)
        for i, (key, label) in enumerate(MENU_ROWS):
            r = row_rects[i]
            sel = i == selected
            if sel:
                pygame.draw.rect(screen, theme.scale(P.CYAN, 0.18), r)
                pygame.draw.rect(screen, P.CYAN, r, 2)
                text(screen, f["mid"], ">", (r.x + 12, r.centery - lh(f["mid"]) // 2), P.CYAN)
            colour = P.WHITE if key not in ("reset", "back") else (P.YELLOW if key == "back" else P.DIM)
            img = f["mid"].render(label, True, colour)
            screen.blit(img, img.get_rect(midleft=(r.x + 40, r.centery)))
            value = _menu_value(settings, key)
            if value is not None:
                v = f"<  {value}  >" if sel else value
                img = f["mid"].render(v, True, P.CYAN if sel else P.DIM)
                screen.blit(img, img.get_rect(midright=(r.right - 20, r.centery)))
        hy = py + 20 + row_h * len(MENU_ROWS) + 10
        draw_lines(screen, f["small"], help_lines, px + pw // 2, hy, P.DIM, line_gap=2)

        prev_y = py + ph + 14
        prev_h = HEIGHT - 52 - prev_y
        need = 14 + lh(f["label"]) + 10 + sz(46) + 6 + lh(f["label"]) + 12    # the colour chips and labels
        if prev_h >= need:
            _preview(screen, px, prev_y, pw, prev_h)

        text(screen, f["label"], "UP/DOWN  choose      LEFT/RIGHT  change      ESC  back",
             (WIDTH // 2, HEIGHT - 26), P.DIM, center=True)
        pygame.display.flip()
        clock.tick(FPS)


# --- In-race screens -------------------------------------------------------------
def question_overlay(screen, font_big, font_small, question, lap_done, now=0.0, answer=None, keyboard=False):
    """The question box. `answer` is controls.answer_input()'s latest dict: it lights
    up the side the player is leaning and fills the hold bar under it."""
    answer = answer or {"levelled": True, "side": None, "progress": 0.0}
    f = fonts()
    screen.blit(theme.dim_overlay(200), (0, 0))
    pw = 1000 if theme.S.text_scale <= 1.0 else 1180
    q_lines = wrap_lines(font_big, question["text"], pw - 120)
    btn_w, btn_h = sz(300), lh(f["head"]) + sz(30)
    head_h = 26 + lh(f["label"]) + 14
    pause_h = lh(f["label"]) + 18
    q_h = len(q_lines) * (lh(font_big) + 4)
    ph = head_h + pause_h + q_h + 34 + btn_h + 22 + 8 + 18 + lh(f["label"]) + 10 + lh(f["label"]) + 30
    px, py = WIDTH // 2 - pw // 2, max(10, HEIGHT // 2 - ph // 2)
    theme.panel(screen, (px, py, pw, ph), P.CYAN, alpha=235)

    text(screen, f["label"], "//  SECURITY CHALLENGE", (px + 36, py + 26), P.MAGENTA)
    status = "FINAL LAP COMPLETE" if lap_done >= TOTAL_LAPS else f"LAP {lap_done}/{TOTAL_LAPS} COMPLETE"
    text(screen, f["label"], status, (px + pw - 36, py + 26), P.CYAN, right=True)
    y = py + head_h
    pygame.draw.line(screen, theme.scale(P.CYAN, 0.4), (px + 36, y - 8), (px + pw - 36, y - 8), 1)
    if blink(now, 1.5):
        text(screen, f["label"], "[ CLOCK PAUSED ]", (WIDTH // 2, y + lh(f["label"]) // 2 + 4), P.YELLOW, center=True)
    y += pause_h

    y = draw_lines(screen, font_big, q_lines, WIDTH // 2, y, P.WHITE) + 34

    gap = sz(40)
    for k, (label, colour, correct) in enumerate([("TRUE", P.GREEN, True), ("FALSE", P.RED, False)]):
        bx = WIDTH // 2 - btn_w - gap // 2 + k * (btn_w + gap)
        leaning = answer["levelled"] and answer["side"] is correct
        theme.panel(screen, (bx, y, btn_w, btn_h), colour, alpha=235, cut=12)
        if leaning:
            pygame.draw.rect(screen, colour, (bx + 4, y + 4, btn_w - 8, btn_h - 8), 3)
        # arrow on the outside edge: TRUE points left, FALSE points right
        ax = bx + sz(26) if correct else bx + btn_w - sz(26)
        tilt_arrow(screen, (ax, y + btn_h // 2), sz(12), colour, left=correct)
        answer_icon(screen, correct, (bx + btn_w // 2 - tw(f["head"], label) // 2 - sz(20), y + btn_h // 2), sz(24))
        img = f["head"].render(label, True, colour)
        screen.blit(img, img.get_rect(center=(bx + btn_w // 2 + sz(12), y + btn_h // 2)))
        tip = "TILT LEFT" if correct else "TILT RIGHT"
        text(screen, f["label"], tip, (bx + btn_w // 2, y + btn_h + 14), colour if leaning else P.DIM, center=True)
        hold_bar(screen, (bx + btn_w // 2, y + btn_h + 30), btn_w - 40, answer["progress"] if leaning else 0.0, colour)
    y += btn_h + 22 + 8 + 18

    if not answer["levelled"]:
        prompt, colour = "LEVEL THE CONTROLLER, THEN TILT AND HOLD TO ANSWER", P.YELLOW
    elif answer["side"] is not None:
        prompt, colour = "KEEP HOLDING...", P.GREEN if answer["side"] else P.RED
    else:
        prompt, colour = "TILT LEFT FOR TRUE, RIGHT FOR FALSE, AND HOLD", P.CYAN
    if keyboard:
        prompt += "   (OR PRESS T / F)"
    text(screen, f["label"], prompt, (WIDTH // 2, y + lh(f["label"]) // 2), colour, center=True)
    y += lh(f["label"]) + 10

    if lap_done >= TOTAL_LAPS:
        stakes = f"WRONG = +{WRONG_ANSWER_PENALTY:.0f}s ON YOUR FINAL TIME"
    else:
        stakes = f"CORRECT = {BOOST_DURATION:.0f}s BOOST        WRONG = +{WRONG_ANSWER_PENALTY:.0f}s PENALTY"
    text(screen, f["label"], stakes, (WIDTH // 2, y + lh(f["label"]) // 2), P.DIM, center=True)


def hud_size():
    f = fonts()
    w = max(sz(300), 34 + tw(f["label"], "PENALTY") + 20 + tw(f["mid"], "W" * 9) + 20)
    row = max(lh(f["mid"]), lh(f["label"])) + 4
    h = 16 + row * 7 + 14
    return w, h, row


def _see_through(screen, rect, points):
    """If a car is under a HUD panel, return a copy of what's there (to lay back
    over the panel afterwards, so the panel turns see-through); else None."""
    r = pygame.Rect(rect).inflate(30, 30)
    if any(r.collidepoint(x, y) for x, y in points):
        return screen.subsurface(pygame.Rect(rect).clip(screen.get_rect())).copy()
    return None


def _lay_back(screen, rect, under, alpha=150):
    if under is not None:
        under.set_alpha(alpha)
        screen.blit(under, pygame.Rect(rect).clip(screen.get_rect()).topleft)


def status_panels(car):
    """What's active right now, for the stack of panels on the right:
    (title, colour, seconds left or None, fill 0..1, icon kind or None)."""
    items = []
    if car.boost_timer > 0:
        items.append(("BOOST", P.CAR_BOOST, car.boost_timer, min(1.0, car.boost_timer / BOOST_DURATION), "BOOST"))
    if getattr(car, "shield_timer", 0) > 0:
        items.append(("SHIELD", P.CYAN, car.shield_timer, car.shield_timer / pickups_mod.SHIELD_SECS, "SHIELD"))
    if getattr(car, "slow_timer", 0) > 0:
        items.append(("EMP HIT", P.RED, car.slow_timer, car.slow_timer / agents.EMP_SECS, "EMP"))
    if getattr(car, "draft", 0) > 0.05:
        items.append(("SLIPSTREAM", P.GREEN, None, car.draft, None))
    return items


def draw_hud(screen, font_small, player_name, lap, total_time, penalty_secs, car, level=(1, 1), position=None,
             cars_at=()):
    """The panel top left, and a stack of panels top right for anything active
    (boost, shield, slipstream). A panel turns see-through while a car is under
    it. `cars_at` = every car's (x, y)."""
    f = fonts()
    w, h, row = hud_size()
    under = _see_through(screen, (14, 14, w + 2, h + 2), cars_at)
    theme.panel(screen, (14, 14, w, h), P.CYAN)
    vx = 34 + tw(f["label"], "PENALTY") + 20
    rows = [("PILOT", fit(f["mid"], player_name, w - vx - 16), P.WHITE),
            ("LEVEL", f"{level[0]}/{level[1]}", P.WHITE),
            ("LAP", f"{lap}/{TOTAL_LAPS}", P.WHITE),
            ("TIME", f"{total_time:0.1f}s", P.WHITE),
            ("PENALTY", f"+{penalty_secs:0.0f}s", P.RED if penalty_secs else P.DIM),
            ("POS", f"{position[0]}/{position[1]}" if position else "-",
             P.YELLOW if position and position[0] == 1 else P.RED if position and position[0] == position[1]
             else P.WHITE)]
    for k, (label, value, colour) in enumerate(rows):
        cy = 14 + 16 + k * row + row // 2
        lab = f["label"].render(label, True, P.DIM)
        screen.blit(lab, lab.get_rect(midleft=(34, cy)))
        val = f["mid"].render(value, True, colour)
        screen.blit(val, val.get_rect(midleft=(vx, cy)))

    # speed: segmented bar, segments past normal top speed light up in the boost colour
    cy = 14 + 16 + 6 * row + row // 2
    lab = f["label"].render("SPEED", True, P.DIM)
    screen.blit(lab, lab.get_rect(midleft=(34, cy)))
    top = MAX_SPEED * BOOST_MULTIPLIER
    segs, normal_segs = 20, round(20 * MAX_SPEED / top)
    seg_w = max(5, (w - vx - 20) // segs)
    lit = round(segs * min(1.0, abs(car.speed) / top))
    seg_h = sz(14)
    for s in range(segs):
        colour = (P.CAR_BOOST if s >= normal_segs else P.CYAN) if s < lit else theme.scale(P.DIM, 0.3)
        pygame.draw.rect(screen, colour, (vx + s * seg_w, cy - seg_h // 2, seg_w - 2, seg_h))
    _lay_back(screen, (14, 14, w + 2, h + 2), under)

    # boost / shield / slipstream, stacked down the right-hand side
    bw = sz(300)
    bh = 12 + lh(f["mid"]) + 8 + sz(10) + 12
    by = 14
    for title, colour, secs, fill, icon in status_panels(car):
        bx = WIDTH - 14 - bw
        under = _see_through(screen, (bx, by, bw + 2, bh + 2), cars_at)
        theme.panel(screen, (bx, by, bw, bh), colour, cut=10)
        tx = bx + 22
        if icon:
            pickups_mod.draw_icon(screen, icon, (bx + 30, by + 12 + lh(f["mid"]) // 2), sz(9), colour)
            tx = bx + 50
        text(screen, f["mid"], title, (tx, by + 12), colour)
        if secs is not None:
            text(screen, f["mid"], f"{secs:0.1f}s", (bx + bw - 20, by + 12), P.WHITE, right=True)
        bar_y = by + 12 + lh(f["mid"]) + 6
        pygame.draw.rect(screen, theme.scale(colour, 0.2), (bx + 22, bar_y, bw - 44, sz(10)))
        pygame.draw.rect(screen, colour, (bx + 22, bar_y, int((bw - 44) * max(0.0, min(1.0, fill))), sz(10)))
        _lay_back(screen, (bx, by, bw + 2, bh + 2), under)
        by += bh + 8


def draw_feedback_banner(screen, feedback, font_small):
    """ACCESS GRANTED / DENIED banner after answering. Sits between the HUD and the
    boost panel if there's room, otherwise just below the HUD."""
    f = fonts()
    title, colour, lines, correct = feedback[0], feedback[1], feedback[2], feedback[4]
    hud_w, hud_h, _ = hud_size()
    room = WIDTH - 2 * (hud_w + 28)
    if room >= 600:
        w, y = min(room, sz(640)), 14
    else:
        w, y = min(WIDTH - 60, sz(760)), 14 + hud_h + 12
    wrapped = []
    for line, c in lines:
        wrapped += [(ln, c) for ln in wrap_lines(font_small, line, w - 60)]
    h = 18 + lh(f["head"]) + 8 + len(wrapped) * (lh(font_small) + 2) + 16
    x = WIDTH // 2 - w // 2
    theme.panel(screen, (x, y, w, h), colour, alpha=235)
    ty = y + 18 + lh(f["head"]) // 2
    r = neon_text(screen, f["head"], title, (WIDTH // 2 + sz(16), ty), colour)
    answer_icon(screen, correct, (WIDTH // 2 - tw(f["head"], title) // 2 - sz(12), ty), sz(26))
    ly = y + 18 + lh(f["head"]) + 8
    for ln, c in wrapped:
        img = font_small.render(ln, True, c)
        screen.blit(img, img.get_rect(midtop=(WIDTH // 2, ly)))
        ly += lh(font_small) + 2


def draw_bubble(screen, words, x, y, colour):
    """A rival's speech bubble above its car (kept on screen)."""
    f = fonts()
    font = f["small"]
    w, h = tw(font, words) + 28, lh(font) + 12
    bx = max(8, min(WIDTH - 8 - w, int(x) - w // 2))
    by = int(y) - 30 - h
    if by < 8:
        by = int(y) + 30                      # no room above: show it underneath
    theme.panel(screen, (bx, by, w, h), colour, alpha=235, cut=6)
    tip_y = by + h if by < y else by
    tip_x = max(bx + 12, min(bx + w - 12, int(x)))
    pygame.draw.polygon(screen, colour, [(tip_x - 6, tip_y), (tip_x + 6, tip_y),
                                         (tip_x, tip_y + (8 if by < y else -8))])
    text(screen, font, words, (bx + w // 2, by + h // 2), P.WHITE, center=True)


def draw_pops(screen, pops):
    """Floating words ('EMP BLAST!', 'P2!') that rise and fade."""
    f = fonts()
    for words, colour, x, y, life in pops:
        t = max(0.0, min(1.0, life / 1.2))
        rise = (1 - t) * 40
        half = tw(f["head"], words) // 2 + 8
        x = max(half, min(WIDTH - half, int(x)))          # keep it on screen
        y = max(lh(f["head"]), int(y - 40 - rise))
        neon_text(screen, f["head"], words, (x, y), theme.scale(colour, 0.4 + 0.6 * t))


PLACE_WORDS = {1: "1ST", 2: "2ND", 3: "3RD", 4: "4TH"}


def verdict(place, total, last_level, rival=None):
    """(big title, line under it, colour) for a finishing place."""
    if total == 2 and rival:                    # 1v1
        if place == 1:
            return "YOU WIN!", f"You beat {rival}." + ("" if last_level else " Next track unlocked!"), P.YELLOW
        if last_level:
            return "DEFEATED", f"{rival} beat you on the final track.", P.RED
        return "KNOCKED OUT", f"{rival} beat you. Beat it to unlock the next track.", P.RED
    if place == 1:
        return "1ST PLACE!", "You beat every rival.", P.YELLOW
    if place < total:
        beaten = total - place
        line = f"You beat {beaten} rival{'s' if beaten > 1 else ''}."
        if not last_level:
            line += " Next track unlocked!"
        return f"{PLACE_WORDS[place]} PLACE", line, P.GREEN
    if last_level:
        return "LAST PLACE", "Every rival beat you on this one.", P.RED
    return "KNOCKED OUT", "Beat at least one rival to unlock the next track.", P.RED


def draw_finish(screen, font_big, font_small, font_huge, player_name, total_time, finish_time,
                penalty_secs, questions_correct, questions_total, feedback, now,
                next_prompt="SEND TO THE SCOREBOARD", controls=None, progress=0.0,
                table=None, last_level=True, tip=None):
    """End of a level: your place, the race order (times include your penalties),
    the last question's explanation, and how to carry on. `table` is
    agents.standings(); without it, just your time is shown."""
    f = fonts()
    screen.blit(theme.dim_overlay(150), (0, 0))
    pw = 920 if theme.S.text_scale <= 1.0 else 1120
    summary = wrap_lines(font_small, f"driving {finish_time:0.2f}s  +  penalties {penalty_secs:0.0f}s   |   "
                                     f"questions right {questions_correct}/{questions_total}", pw - 80)
    extra = []
    if feedback:
        for line, c in feedback[2][1:]:
            extra += [(ln, c) for ln in wrap_lines(font_small, line, pw - 100)]
    tip_lines = wrap_lines(font_small, tip, pw - 100) if tip else []
    if table:
        me = next(row for row in table if row[3])
        title, subline, colour = verdict(me[0], len(table), last_level,
                                         next((row[1] for row in table if not row[3]), None))
    else:
        title, subline, colour = "FINISHED", None, P.GREEN
    row_h = lh(f["mid"]) + sz(6)
    body_h = (lh(font_small) + 8 + len(table) * row_h + 8) if table else (lh(f["label"]) + 4 + lh(font_big) + 12)
    ph = (26 + lh(f["label"]) + 20 + lh(font_huge) + 12 + body_h
          + len(summary) * (lh(font_small) + 2) + 18
          + (lh(f["label"]) + 8 + len(extra) * (lh(font_small) + 2) if feedback else 0)
          + (10 + len(tip_lines) * (lh(font_small) + 2) if tip_lines else 0)
          + 24 + lh(f["label"]) + 20 + 26)
    px, py = WIDTH // 2 - pw // 2, max(10, HEIGHT // 2 - ph // 2)
    theme.panel(screen, (px, py, pw, ph), colour, alpha=235)
    text(screen, f["label"], "//  RACE COMPLETE", (px + 36, py + 26), P.MAGENTA)
    text(screen, f["label"], fit(f["label"], f"PILOT: {player_name}", pw // 2 - 40), (px + pw - 36, py + 26),
         P.CYAN, right=True)
    y = py + 26 + lh(f["label"]) + 20
    neon_text(screen, font_huge, title, (WIDTH // 2, y + lh(font_huge) // 2), colour)
    y += lh(font_huge) + 12
    if table:
        text(screen, font_small, subline, (WIDTH // 2, y + lh(font_small) // 2), P.WHITE, center=True)
        y += lh(font_small) + 8
        cols = [px + int(pw * c) for c in (0.22, 0.32, 0.62)]
        for place, name, time_secs, mine in table:
            if mine:
                pygame.draw.rect(screen, theme.lerp(P.PANEL, P.CYAN, 0.18), (px + int(pw * 0.18), y, int(pw * 0.64), row_h - 2))
            c = P.YELLOW if mine else P.WHITE
            cy = y + (row_h - 2) // 2
            for k, val in enumerate([PLACE_WORDS[place], name if not mine else f"{name} (YOU)",
                                     f"{time_secs:0.2f}s"]):
                img = f["mid"].render(fit(f["mid"], val, int(pw * 0.27)) if k == 1 else val, True, c)
                screen.blit(img, img.get_rect(midleft=(cols[k], cy)))
            y += row_h
        y += 8
    else:
        text(screen, f["label"], "FINAL TIME", (WIDTH // 2, y + lh(f["label"]) // 2), P.DIM, center=True)
        y += lh(f["label"]) + 4
        neon_text(screen, font_big, f"{total_time:0.2f}s", (WIDTH // 2, y + lh(font_big) // 2), P.WHITE)
        y += lh(font_big) + 12
    y = draw_lines(screen, font_small, summary, WIDTH // 2, y, P.DIM, line_gap=2) + 16
    if feedback:
        ty = y + lh(f["label"]) // 2
        text(screen, f["label"], feedback[0], (WIDTH // 2 + sz(12), ty), feedback[1], center=True)
        answer_icon(screen, feedback[4], (WIDTH // 2 - tw(f["label"], feedback[0]) // 2 - sz(6), ty), sz(16))
        y += lh(f["label"]) + 8
        for ln, c in extra:
            img = font_small.render(ln, True, c)
            screen.blit(img, img.get_rect(midtop=(WIDTH // 2, y)))
            y += lh(font_small) + 2
    if tip_lines:
        y = draw_lines(screen, font_small, tip_lines, WIDTH // 2, y + 10, P.YELLOW, line_gap=2)
    continue_prompt(screen, controls, next_prompt, py + ph - 46 - lh(f["label"]) // 2, now, progress)


def level_intro(screen, clock, track, level, total_so_far=0.0, controls=None):
    """'LEVEL 2 / 3  DATA DRIFT' with a preview of the track. Tilt forward and hold
    (or ENTER) to start, ESC to give up and go back to the start screen (returns False)."""
    f = fonts()
    if controls is not None:
        controls.begin_confirm()
    draw_track(screen, track)                       # builds the cached drawing now, not mid-race
    preview = pygame.transform.smoothscale(_track_surfaces[track.track_id], (640, 400))
    sound.music("menu", 0.4)
    start = time.time()
    while True:
        for event in pygame.event.get():
            if global_keys(event):
                continue
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return False
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                    return True
        progress = 0.0
        if controls is not None:
            done, progress = controls.confirm_input()
            if done:
                return True
        now = time.time() - start
        theme.draw_menu_background(screen, now)
        text(screen, f["head"], f"LEVEL {level[0]} / {level[1]}", (WIDTH // 2, 70), P.MAGENTA, center=True)
        theme.draw_glow_title(screen, f["huge"], track.name, P.CYAN, (WIDTH // 2, 135))
        theme.panel(screen, (WIDTH // 2 - 330, 190, 660, 420), P.CYAN)
        screen.blit(preview, (WIDTH // 2 - 320, 200))
        # your opponent: its car, its name, and what it has to say
        name, cname, _ = agents.RIVALS[agents.rival_for(level[0] - 1)]
        colour = getattr(P, cname)
        label = f["small"].render("YOU  VS  ", True, P.WHITE)
        who = f["mid"].render(name, True, colour)
        quote = f["small"].render(f'"{agents.TAUNTS[name]["start"][0]}"', True, P.DIM)
        total_w = label.get_width() + 48 + who.get_width() + 24 + quote.get_width()
        x = WIDTH // 2 - total_w // 2
        screen.blit(label, label.get_rect(midleft=(x, 632)))
        x += label.get_width()
        sprites.draw(screen, x + 20, 632, 0.0, CAR_STYLES[name], colour)
        screen.blit(who, who.get_rect(midleft=(x + 48, 632)))
        x += 48 + who.get_width() + 24
        screen.blit(quote, quote.get_rect(midleft=(x, 632)))
        if total_so_far:
            text(screen, f["label"], f"YOUR TIME SO FAR  {total_so_far:0.2f}s", (WIDTH - 30, 30), P.CYAN, right=True)
        text(screen, f["label"], f"BEAT {name} TO UNLOCK THE NEXT TRACK" if level[0] < level[1]
             else f"FINAL BOSS -- BEAT {name} TO WIN THE RUN", (WIDTH // 2, 662), P.YELLOW, center=True)
        continue_prompt(screen, controls, "START", 700, now, progress)
        text(screen, f["label"], "ESC = BACK TO MENU", (WIDTH // 2, 760), P.DIM, center=True)
        pygame.display.flip()
        clock.tick(FPS)


def draw_resume(screen, elapsed, level):
    """The short pause after answering: 'GET READY' with a bar, and a reminder to
    level the controller if it's still tilted."""
    f = fonts()
    w, h = sz(420), lh(f["head"]) + lh(f["label"]) + sz(48)
    x, y = WIDTH // 2 - w // 2, HEIGHT // 2 - h // 2 + 40
    theme.panel(screen, (x, y, w, h), P.CYAN, alpha=230)
    text(screen, f["head"], "GET READY", (WIDTH // 2, y + 14 + lh(f["head"]) // 2), P.CYAN, center=True)
    msg, colour = ("LEVEL THE CONTROLLER", P.YELLOW) if not level else ("RESUMING", P.GREEN)
    ly = y + 14 + lh(f["head"]) + 6 + lh(f["label"]) // 2
    text(screen, f["label"], msg, (WIDTH // 2, ly), colour, center=True)
    hold_bar(screen, (WIDTH // 2, ly + lh(f["label"]) // 2 + 14), w - 60, elapsed / RESUME_MIN, colour, 6)


def run_race(screen, clock, controls, font_big, font_small, font_huge, player_name,
             track=TRACK, level=(1, 1), deck=None):
    """Race one level. `level` is (this level, how many levels); pass the same
    `deck` for every level so nobody sees the same question twice in one go."""
    f = fonts()
    # the starting grid: rivals in front, you at the back
    rivals = agents.make_rivals(track, level[0] - 1)
    start_x, start_y, start_heading, start_idx = agents.grid_pose(track, len(rivals))
    car = Car(start_x, start_y, start_heading, start_idx)
    laps = LapCounter(track)
    laps.update(car.track_idx)
    crash_flash_until = -1.0
    deck = deck or QuestionDeck()
    trail = deque(maxlen=22)

    # effects: this race gets its own copy of the track for skid marks to stay on
    draw_track(screen, track)
    race_surface = _track_surfaces[track.track_id].copy()
    particles = effects.Particles()
    skids = effects.SkidMarks(race_surface)
    shake = effects.Shake()
    countdown = effects.COUNTDOWN_SECS    # 3-2-1, then GO! (counts on below zero while GO! shows)
    on_wall = False
    final_lap_banner = None               # seconds left on the FINAL LAP banner
    answer_state = None
    keyboard = not getattr(controls, "has_gyro", False)
    scenery = get_scenery(track)
    table, place = None, None
    resume = None          # seconds into the pause after answering (None = not pausing)
    resume_level = False
    steer_ramp = 1.0       # 0 -> 1: steering fades back in after GO and after a question

    # gameplay extras: pickups, slipstream, rivals talking, overtakes
    items = pickups_mod.Pickups(track)
    pops = []              # floating words: [text, colour, x, y, seconds left]
    bubble = None          # a rival talking: [rival, words, seconds left]
    bubble_wait = 0.0      # quiet time before the next taunt
    ahead = {id(r): True for r in rivals}       # who's in front of you (you start at the back)
    tip = None
    last_beep = None
    sound.music("race", 0.42)

    def say(rival, event, force=False):
        nonlocal bubble, bubble_wait
        if (bubble_wait > 0 or bubble is not None) and not force:
            return
        bubble = [rival, random.choice(agents.TAUNTS[rival.name][event]), 2.8]
        bubble_wait = 4.5
        sound.play("taunt", 0.6)

    def pop(words, colour, x=None, y=None):
        pops.append([words, colour, car.x if x is None else x, car.y if y is None else y, 1.2])

    questions_correct = 0
    questions_total = 0
    penalty_secs = 0.0
    active_question = None
    question_lap = 0      # which lap the on-screen question was triggered by
    feedback = None       # (title, colour, lines [(text, colour)], expires_at, correct)
    race_secs = 0.0       # driving time; doesn't run while a question is on screen
    finish_time = None    # driving time when the final lap was completed
    finished = False      # True once the final question has been answered
    wall_start = time.time()

    running = True
    while running:
        dt = clock.tick(FPS) / 1000.0
        now = time.time() - wall_start   # real time, for on-screen messages only

        for event in pygame.event.get():

            if global_keys(event):

                continue
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                sound.engine_stop()
                return None  # bail out to menu without saving a result
        if devmode.take_opened():
            clock.tick(FPS)      # the dev menu was open: don't count that time
        devmode.note_frame()
        car.ghost = devmode.is_on("ghost")
        car.top_mult = devmode.SPEED_CHEAT if devmode.is_on("super_speed") else 1.0
        if devmode.is_on("infinite_boost") and finish_time is None:
            car.boost_timer = max(car.boost_timer, BOOST_DURATION)

        if countdown > 0:
            # 3-2-1: the car waits on the grid and the clock hasn't started
            countdown -= dt
            controls.get_drive_input()            # keeps the gyro's readings fresh
            sound.engine(0.0)
            if countdown <= 0:
                steer_ramp = 0.0
                sound.play("go")
                say(rivals[random.randrange(len(rivals))], "start", force=True)
            elif math.ceil(countdown) != last_beep:
                last_beep = math.ceil(countdown)  # a beep for 3, 2 and 1
                sound.play("beep")
        elif resume is not None:
            # just answered: wait (clock paused) for the controller to be level again
            resume += dt
            sound.engine(0.0)
            _, steer_now = controls.get_drive_input()
            resume_level = abs(steer_now) < LEVEL_STEER
            if (resume >= RESUME_MIN and resume_level) or resume >= RESUME_MAX:
                resume = None
                steer_ramp = 0.0
        elif active_question is None:
            if countdown > -effects.GO_SECS:
                countdown -= dt                   # GO! stays up for a moment as you drive off
            throttle, steer = controls.get_drive_input()
            if steer_ramp < 1.0:
                steer_ramp = min(1.0, steer_ramp + dt / STEER_FADE)
                steer *= steer_ramp
            if finish_time is not None:
                throttle, steer = 0.0, 0.0          # race over: let the car roll to a stop
            else:
                race_secs += dt

            # slipstream: tucked in close behind a rival gives a little extra top speed
            drafting = False
            if finish_time is None:
                for r in rivals:
                    hx, hy = math.cos(r.car.heading), math.sin(r.car.heading)
                    dx, dy = car.x - r.car.x, car.y - r.car.y
                    behind, side = -(dx * hx + dy * hy), abs(dx * hy - dy * hx)
                    if 16 < behind < 95 and side < 20 and r.car.speed > 60 and car.speed > 60:
                        drafting = True
            car.draft = min(1.0, car.draft + dt / 0.6) if drafting else max(0.0, car.draft - dt / 0.4)

            car.update(dt, throttle, steer, track)
            sound.engine(abs(car.speed) / MAX_SPEED, car.boost_timer > 0)
            trail.append((car.x, car.y))
            laps_before = laps.laps
            laps.update(car.track_idx)
            me_progress = agents.progress(track, laps) if finish_time is None else None
            for r in rivals:
                if devmode.is_on("freeze_rival") and not r.finished:
                    continue
                r.update(dt, race_secs, me_progress)
                if r.emp_timer > 0 and random.random() < 0.3:
                    particles.sparks(r.car.x, r.car.y, 0.0, -1.0, count=1, speed=90)
                # the rival grabs pickups too -- and uses them on you
                rp = items.take(r.car.x, r.car.y) if finish_time is None and not r.finished else None
                if rp is not None:
                    c = pickups_mod.colour(rp.kind)
                    rc = getattr(P, r.colour)
                    particles.ring(rp.x, rp.y, c, count=16, speed=180)
                    if rp.kind == "BOOST":
                        r.car.apply_boost(pickups_mod.MINI_BOOST)
                        sound.play("pickup", 0.5)
                        pop(f"{r.name} BOOST", rc, r.car.x, r.car.y)
                    elif rp.kind == "SHIELD":
                        r.car.shield_timer = pickups_mod.SHIELD_SECS
                        sound.play("shield", 0.5)
                        pop(f"{r.name} SHIELD", rc, r.car.x, r.car.y)
                    elif car.shield_timer > 0:
                        car.shield_timer = 0.0               # your shield takes the hit
                        sound.play("shield")
                        particles.ring(car.x, car.y, P.CYAN, count=30, speed=300)
                        pop("EMP BLOCKED!", P.CYAN)
                        say(r, "blocked", force=True)
                    else:
                        car.slow_timer = agents.EMP_SECS
                        car.slow_factor = agents.EMP_SLOW
                        sound.play("emp")
                        if not theme.S.reduce_effects:
                            particles.ring(r.car.x, r.car.y, c, count=48, speed=520)
                        shake.kick()
                        pop("EMP HIT!", P.RED)
                        say(r, "zap", force=True)
            if car.slow_timer > 0 and random.random() < 0.4:
                particles.sparks(car.x, car.y, 0.0, -1.0, count=1, speed=90)

            # pickups: drive over one to use it
            got = items.update(dt, car) if finish_time is None else None
            if got is not None:
                c = pickups_mod.colour(got.kind)
                particles.ring(got.x, got.y, c, count=20, speed=200)
                if got.kind == "BOOST":
                    car.apply_boost(pickups_mod.MINI_BOOST)
                    sound.play("boost", 0.8)
                    pop("BOOST!", c)
                elif got.kind == "SHIELD":
                    car.shield_timer = pickups_mod.SHIELD_SECS
                    sound.play("shield")
                    pop("SHIELD UP!", c)
                else:
                    sound.play("emp")
                    if not theme.S.reduce_effects:
                        particles.ring(car.x, car.y, c, count=48, speed=520)
                    pop("EMP BLAST!", c)
                    for r in rivals:
                        if r.finished:
                            continue
                        if r.hit_by_emp():
                            say(r, "emp", force=True)
                        else:                                # its shield blocked it
                            particles.ring(r.car.x, r.car.y, P.CYAN, count=24, speed=260)
                            pop("BLOCKED!", P.CYAN, r.car.x, r.car.y)
                            say(r, "passes", force=True)
            if car.draft > 0.3 and not theme.S.reduce_effects:
                particles.streak(car)

            # overtakes (a little slack, so it doesn't flicker when side by side)
            if finish_time is None and countdown <= 0:
                me = agents.progress(track, laps)
                for r in rivals:
                    gap = r.progress() - me
                    if r.finished:
                        gap = 10 ** 6
                    if ahead[id(r)] and gap < -3:
                        ahead[id(r)] = False
                        place_now = 1 + sum(ahead.values())
                        pop("YOU LEAD!" if place_now == 1 else f"P{place_now}!", P.YELLOW)
                        sound.play("overtake")
                        say(r, "passed")
                    elif not ahead[id(r)] and gap > 3:
                        ahead[id(r)] = True
                        say(r, "passes")
            if bubble is not None:
                bubble[2] -= dt
                if bubble[2] <= 0:
                    bubble = None
            bubble_wait = max(0.0, bubble_wait - dt)
            for p_ in pops:
                p_[4] -= dt
            pops[:] = [p_ for p_ in pops if p_[4] > 0]

            # effects
            skids.update(car, throttle, steer)
            if car.boost_timer > 0:
                particles.flame(car)
            if not car.on_track:
                particles.grass(car)
            if car.wall_hit:
                shielded = car.shield_timer > 0
                if not shielded:
                    crash_flash_until = now + 0.4
                sx, sy = track.samples[car.track_idx]
                d = math.hypot(car.x - sx, car.y - sy) or 1.0
                nx, ny = (car.x - sx) / d, (car.y - sy) / d          # from the centre line out to the wall
                cx, cy = car.x + nx * 10, car.y + ny * 10            # where the car touches the wall
                if not on_wall and shielded:
                    particles.ring(cx, cy, P.CYAN, count=14, speed=160)   # the shield takes it
                    sound.play("shield", 0.5)
                elif not on_wall:
                    particles.sparks(cx, cy, -nx, -ny, count=18)     # first hit: a burst and a shake
                    shake.kick()
                    sound.play("wall", min(1.0, 0.4 + abs(car.speed) / MAX_SPEED))
                else:
                    particles.sparks(cx, cy, -nx, -ny, count=2, speed=160)   # sliding along it
            on_wall = car.wall_hit
            particles.update(dt)

            # Crossed the start/finish line to complete a lap: pop up a question.
            if laps.laps > laps_before and finish_time is None:
                question_lap = laps.laps
                if laps.laps >= TOTAL_LAPS:
                    finish_time = race_secs
                    for r in rivals:                # rivals still racing: fast-forward them to the line
                        if not r.finished:
                            r.run_to_finish(race_secs)
                active_question = deck.next_question()
                controls.begin_question()
                answer_state = None
                sound.play("question")
                sound.duck(True)
                bubble = None
                if laps.laps == TOTAL_LAPS - 1:
                    final_lap_banner = 2.5          # shown once the question is answered
        else:
            correct = None
            sound.engine(0.0)
            answer_state = controls.answer_input()
            if answer_state["choice"] is not None:
                correct = active_question["answer"] is answer_state["choice"]

            if correct is not None:
                questions_total += 1
                sound.duck(False)
                sound.play("correct" if correct else "wrong")
                explain = active_question.get("explain", "")
                if correct:
                    questions_correct += 1
                    title, colour = "ACCESS GRANTED", P.GREEN
                    if question_lap < TOTAL_LAPS:
                        car.apply_boost()
                        sound.play("boost", 0.7)
                        lines = [(f"Correct -- {BOOST_DURATION:.0f}s speed boost!", P.GREEN)]
                    else:
                        lines = [("Correct -- no time penalty.", P.GREEN)]
                elif devmode.is_on("no_penalties"):
                    title, colour = "ACCESS DENIED", P.RED
                    lines = [("Wrong -- no penalty (dev mode).", P.RED)]
                else:
                    penalty_secs += WRONG_ANSWER_PENALTY
                    title, colour = "ACCESS DENIED", P.RED
                    lines = [(f"Wrong -- +{WRONG_ANSWER_PENALTY:.0f}s added to your time.", P.RED)]
                if explain:
                    lines.append((explain, P.WHITE))
                # bigger text takes longer to read, so it stays up a little longer
                feedback = (title, colour, lines, now + 4.0 * theme.S.text_scale, correct)
                active_question = None
                if question_lap >= TOTAL_LAPS:
                    finished = True
                    controls.begin_confirm()
                    table = agents.standings(player_name, finish_time + penalty_secs, rivals)
                    place = next(row[0] for row in table if row[3])
                    beaten = [row[1] for row in table if row[0] > place]
                    if beaten:
                        tip = agents.TIPS[beaten[0]]             # the fastest rival you beat
                    else:
                        tip = agents.TIPS[table[place - 2][1]]   # the one just ahead of you
                    if place < len(table):
                        sound.play("finish")
                    if place == 1 and not theme.S.reduce_effects:
                        for x in (WIDTH * 0.2, WIDTH * 0.5, WIDTH * 0.8):
                            particles.confetti(x, HEIGHT * 0.95)
                else:
                    resume, resume_level = 0.0, False

        # --- draw ---
        screen.blit(race_surface, (0, 0))
        scenery.draw_animated(screen, now)      # blinking lights, radar pings, data pulses
        items.draw(screen, now)                 # pickups
        for r in rivals:                        # rivals, with their names above them
            colour = getattr(P, r.colour)
            if r.emp_timer > 0 and not theme.S.reduce_effects and int(now * 12) % 2:
                colour = P.DIM                  # flickering: knocked out by an EMP
            draw_car(screen, r.car, colour, style=CAR_STYLES.get(r.name, "racer"), lights=True)
            if r.car.shield_timer > 0:
                sprites.draw_shield(screen, r.car.x, r.car.y, now, r.car.shield_timer)
            if bubble is None or bubble[0] is not r:
                text(screen, f["label"], r.name, (int(r.car.x), int(r.car.y) - 24), colour, center=True)
        boosting = car.boost_timer > 0
        body = P.CAR_BOOST if boosting else P.CAR
        if car.slow_timer > 0 and not theme.S.reduce_effects and int(now * 12) % 2:
            body = P.DIM                        # flickering: hit by the rival's EMP
        draw_car(screen, car, body, trail, lights=True)
        if car.shield_timer > 0:
            sprites.draw_shield(screen, car.x, car.y, now, car.shield_timer)
        particles.draw(screen)                  # on top, so sparks show over the car
        scenery.draw_gantry(screen, countdown)  # the start gantry: you drive under it
        dx, dy = shake.offset(dt)
        if dx or dy:
            screen.scroll(dx, dy)               # shake the world, not the HUD drawn next

        total_time = (finish_time if finish_time is not None else race_secs) + penalty_secs
        if place is not None:
            position = place
        else:
            me = agents.progress(track, laps)
            position = 1 + sum(1 for r in rivals if (r.finished and finish_time is None) or r.progress() > me)
        if bubble is not None and active_question is None and not finished:
            r = bubble[0]
            draw_bubble(screen, bubble[1], r.car.x, r.car.y, getattr(P, r.colour))
        if pops and active_question is None and not finished:
            draw_pops(screen, pops)
        draw_hud(screen, font_small, player_name, min(laps.laps + 1, TOTAL_LAPS), total_time, penalty_secs, car,
                 level, (position, len(rivals) + 1), [(car.x, car.y)] + [(r.car.x, r.car.y) for r in rivals])

        if now < crash_flash_until:
            if not theme.S.reduce_effects:
                pygame.draw.rect(screen, P.MAGENTA, (0, 0, WIDTH, HEIGHT), 10)
            neon_text(screen, f["head"], "!! IMPACT !!", (WIDTH // 2, HEIGHT - 30 - lh(f["head"]) // 2), P.MAGENTA)

        if feedback and now < feedback[3] and not finished:
            draw_feedback_banner(screen, feedback, font_small)

        if final_lap_banner is not None and active_question is None and not finished:
            effects.draw_banner(screen, font_huge, "FINAL LAP", P.YELLOW, final_lap_banner, 2.5)
            final_lap_banner -= dt
            if final_lap_banner <= 0:
                final_lap_banner = None

        if countdown > -effects.GO_SECS and active_question is None:
            effects.draw_start_lights(screen, font_huge, f["label"], countdown)

        if resume is not None and not finished:
            draw_resume(screen, resume, resume_level)

        if active_question is None and not finished:
            draw_dev_overlay(screen, car, rivals, track, laps, clock.get_fps() if hasattr(clock, "get_fps") else 0)

        if active_question is not None:
            question_overlay(screen, font_big, font_small, active_question, question_lap, now,
                             answer_state, keyboard)
            if devmode.is_on("show_answers"):
                ans = "TRUE" if active_question["answer"] else "FALSE"
                text(screen, f["head"], f"DEV: THE ANSWER IS {ans}", (WIDTH // 2, HEIGHT - 30),
                     P.MAGENTA, center=True)

        if finished:
            last = level[0] >= level[1]
            qualified = place < len(table)
            done, progress = controls.confirm_input()
            if last or not qualified:
                prompt = "SEE YOUR RESULTS"
            else:
                prompt = f"GO TO LEVEL {level[0] + 1}"
            draw_finish(screen, font_big, font_small, font_huge, player_name, total_time, finish_time,
                        penalty_secs, questions_correct, questions_total, feedback, now,
                        prompt, controls, progress, table, last, tip)
            if place == 1:
                particles.draw(screen)          # confetti over the results
            keys = pygame.key.get_pressed()
            if keys[pygame.K_RETURN] or done:
                running = False

        pygame.display.flip()

    sound.engine_stop()
    return {
        "time_secs": finish_time + penalty_secs,
        "race_secs": finish_time,
        "penalty_secs": penalty_secs,
        "questions_correct": questions_correct,
        "questions_total": questions_total,
        "place": place,
        "qualified": place < len(table),
        "standings": table,
        "dev": devmode.used_this_run(),      # a cheat was on: not for the scoreboard
    }


def run_totals(results, estimates):
    """What goes on the scoreboard: (total time, penalty, right, asked).
    Levels not reached add their estimated time, and no penalties or questions."""
    total = sum(r["time_secs"] for r in results) + sum(estimates)
    penalty = sum(r["penalty_secs"] for r in results)
    right = sum(r["questions_correct"] for r in results)
    asked = sum(r["questions_total"] for r in results)
    return total, penalty, right, asked


def run_summary(screen, clock, player_name, results, scoreboard, controls=None, estimates=(), dev=False):
    """After the run: each level's place and time (and estimates for levels not
    reached), the total that was sent to the scoreboard, and whether it got there.
    Tilt forward and hold (or ENTER) = next player."""
    if controls is not None:
        controls.begin_confirm()
    total, penalty, right, asked = run_totals(results, estimates)
    knocked_out = len(results) < len(TRACKS)
    start = time.time()
    while True:
        f = fonts()
        for event in pygame.event.get():
            if global_keys(event):
                continue
            if event.type == pygame.QUIT:
                pygame.quit(); sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    pygame.quit(); sys.exit()
                if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    return
        progress = 0.0
        if controls is not None:
            done, progress = controls.confirm_input()
            if done:
                return
        now = time.time() - start
        theme.draw_menu_background(screen, now)
        theme.draw_glow_title(screen, f["huge"], "KNOCKED OUT" if knocked_out else "RUN COMPLETE",
                              P.RED if knocked_out else P.CYAN, (WIDTH // 2, 70))
        sub = (f"//  PILOT: {player_name}  //  OUT ON LEVEL {len(results)}  //" if knocked_out
               else f"//  PILOT: {player_name}  //")
        text(screen, f["label"], fit(f["label"], sub, WIDTH - 80), (WIDTH // 2, 118), P.MAGENTA, center=True)

        # each level, then the total that goes to the scoreboard
        pw = min(WIDTH - 60, sz(980))
        px, py = WIDTH // 2 - pw // 2, 150
        row_h = lh(f["mid"]) + sz(12)
        ph = 18 + lh(f["label"]) + 20 + row_h * (len(TRACKS) + 1) + 24
        theme.panel(screen, (px, py, pw, ph), P.CYAN)
        col_x = [px + int(pw * c) for c in (0.04, 0.42, 0.56, 0.72, 0.87)]
        hy = py + 18 + lh(f["label"]) // 2
        for h, x in zip(["LEVEL", "RESULT", "TIME", "PENALTY", "CORRECT"], col_x):
            img = f["label"].render(h, True, P.DIM)
            screen.blit(img, img.get_rect(midleft=(x, hy)))
        line_y = py + 18 + lh(f["label"]) + 10
        pygame.draw.line(screen, theme.scale(P.CYAN, 0.4), (px + 30, line_y), (px + pw - 30, line_y), 1)
        for i, t in enumerate(TRACKS):
            y = line_y + 10 + i * row_h + (row_h - 4) // 2
            label = fit(f["mid"], f"{i + 1}  {t.name}", col_x[1] - col_x[0] - 10)
            if i < len(results):
                r = results[i]
                if len(r.get("standings") or ()) == 2:
                    result = "WON" if r.get("place") == 1 else "LOST"      # 1v1
                else:
                    result = PLACE_WORDS.get(r.get("place"), "-")
                vals = [label, result, f"{r['time_secs']:0.2f}s",
                        f"+{r['penalty_secs']:0.0f}s", f"{r['questions_correct']}/{r['questions_total']}"]
                colours = [P.WHITE, P.YELLOW if r.get("place") == 1 else P.RED, P.WHITE,
                           P.RED if r["penalty_secs"] else P.WHITE, P.WHITE]
            else:
                est = estimates[i - len(results)]
                vals = [label, "-", f"{est:0.2f}s", "EST.", "-"]
                colours = [P.DIM] * 5
            for val, x, c in zip(vals, col_x, colours):
                img = f["mid"].render(val, True, c)
                screen.blit(img, img.get_rect(midleft=(x, y)))
        y = line_y + 10 + len(TRACKS) * row_h
        pygame.draw.rect(screen, theme.lerp(P.PANEL, P.CYAN, 0.12), (px + 24, y, pw - 48, row_h - 4))
        sent = make_row(player_name, total, penalty, right, asked)
        for val, x in zip(["TOTAL", "", sent["time"], sent["penalty"], sent["correct"]], col_x):
            img = f["mid"].render(val, True, P.YELLOW)
            screen.blit(img, img.get_rect(midleft=(x, y + (row_h - 4) // 2)))
        note_y = py + ph + 16
        if knocked_out:
            wrapped_text(screen, f["small"], "EST. = a level you didn't reach: that level's rival's time + 50%.",
                         WIDTH // 2, note_y - lh(f["small"]) // 2, WIDTH - 120, P.DIM)

        # did it reach the scoreboard?
        status, message = scoreboard.status, scoreboard.message
        sy = note_y + 46
        if dev:
            status, message = "dev", None
            line, colour, icon = "DEV MODE -- NOT SENT TO THE SCOREBOARD", P.MAGENTA, False
        elif status == "sent":
            line, colour, icon = "ON THE SCOREBOARD", P.GREEN, True
        elif status == "sending":
            dots = "." * (1 + int(now * 3) % 3)
            line, colour, icon = f"SENDING TO THE SCOREBOARD{dots}", P.YELLOW, None
        elif status == "not_set_up":
            line, colour, icon = "SCOREBOARD NOT SET UP", P.RED, False
        else:
            line, colour, icon = "SCOREBOARD OFFLINE -- WILL RETRY", P.RED, False
        text(screen, f["head"], line, (WIDTH // 2 + (sz(18) if icon is not None else 0), sy), colour, center=True)
        if icon is not None:
            answer_icon(screen, icon, (WIDTH // 2 - tw(f["head"], line) // 2 - sz(8), sy), sz(26))
        if message and status in ("offline", "not_set_up"):
            wrapped_text(screen, f["small"], message, WIDTH // 2, sy + lh(f["head"]) // 2 + 12, WIDTH - 160, P.DIM)

        continue_prompt(screen, controls, "LET THE NEXT PLAYER GO", HEIGHT - 70, now, progress)
        text(screen, f["label"], "ESC = QUIT", (WIDTH // 2, HEIGHT - 26), P.DIM, center=True)
        pygame.display.flip()
        clock.tick(FPS)


def main():
    sound.pre_init()
    pygame.init()
    # Fullscreen, scaled to fit any screen (black bars keep the shape right).
    # F11 switches to a window and back; `python3 main.py --windowed` starts in a window.
    flags = pygame.SCALED if "--windowed" in sys.argv else pygame.FULLSCREEN | pygame.SCALED
    screen = pygame.display.set_mode((WIDTH, HEIGHT), flags)
    pygame.display.set_caption("CyberRace")
    clock = pygame.time.Clock()
    settings = settings_mod.load()
    sound.init(settings)                 # silent if there are no speakers
    apply_settings(settings)

    controls = Controls()                # finds the MPU-6050 and levels it, or falls back to the keyboard
    print(f"Controller: {controls.source}" + (f" ({controls.problem})" if controls.problem else ""))
    scoreboard = Scoreboard()        # sends finished scores to the MySQL scoreboard

    while True:
        scoreboard.retry()              # resend any score that couldn't get through last time
        player_name = get_player_name(screen, clock, settings=settings, controls=controls)
        devmode.start_run()
        f = fonts()     # the text size may have been changed on the start screen
        deck = QuestionDeck()           # shared, so no repeated questions in one go
        results = []
        knocked_out = False
        for n, track in enumerate(TRACKS, 1):
            level = (n, len(TRACKS))
            total_so_far = sum(r["time_secs"] for r in results)
            if not level_intro(screen, clock, track, level, total_so_far, controls):
                break                   # ESC: back to the start screen
            pygame.mouse.set_visible(False)      # no pointer over the track while racing
            result = run_race(screen, clock, controls, f["big"], f["small"], f["huge"], player_name,
                              track, level, deck)
            pygame.mouse.set_visible(True)
            if result is None:
                break                   # ESC during the race
            results.append(result)
            if not result["qualified"] and n < len(TRACKS) and not devmode.is_on("never_knocked_out"):
                knocked_out = True      # behind every rival: the run ends here
                break
        if len(results) == len(TRACKS) or knocked_out:
            # Send ONE row to the scoreboard: the totals. Levels not reached count
            # as that level's rival's time + 50%, so a full run always ranks higher.
            estimates = [agents.estimated_time(t, k) for k, t in enumerate(TRACKS) if k >= len(results)]
            dev = devmode.used_this_run()
            if not dev:                  # cheats were used: keep it off the scoreboard
                scoreboard.submit(make_row(player_name, *run_totals(results, estimates)))
            run_summary(screen, clock, player_name, results, scoreboard, controls, estimates, dev)


if __name__ == "__main__":
    main()
