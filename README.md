# CyberRace

A top-down arcade racer with **true/false cybersecurity questions**. Every time
you cross the start/finish line a question pops up (the race clock pauses while
it's on screen):

- **Right answer:** a 5-second speed boost. The car goes about 35% faster
  (260 -> ~350 px/s) and turns sharper to match, so it handles the same.
  It turns yellow and a countdown bar shows how much boost is left.
- **Wrong answer:** 3 seconds added to your race time.

Every level is a **1v1 race against a different rival agent**, each a cyber
threat, and they get harder: NEON CIRCUIT vs **SPAM BOT**, DATA DRIFT vs
**TROJAN**, and FIREWALL vs **ZERO-DAY**, the final boss. **Beat the rival to
unlock the next track.** Your time *plus penalties* is compared with its time,
so wrong answers can lose you the race. Lose and you're **knocked out**. It's
meant to be fairly hard: to win the later levels you need to drive well *and*
get most questions right.

Each level is 3 laps, so 3 questions per level and 9 per go, with no repeats
(the last question on each level, at the finish, can only cost you time). The
**lowest total time over all three levels** (driving + penalties) wins. When
your run ends, by finishing level 3 or by being knocked out, your name and
totals are sent to a **MySQL database** so a separate display can show the
scoreboard on a big screen for everyone to see. If you were knocked out, each
level you didn't reach counts as **that level's rival's time + 50%**, so a full
run always ranks above one that was knocked out.

On the track there's more to play with: **pickups** (BOOST, SHIELD and EMP) to
drive over, a **slipstream** that gives you extra speed tucked in behind a
rival, and rivals with their **own cars and personalities** who talk back as you
race them. Everything has **sound effects and a synthwave soundtrack**, all made
by code, and the start screen is animated.

Players drive by **tilting a gyro controller** (an MPU-6050 sensor wired to the
Raspberry Pi): tilt left/right to steer, forward to accelerate, back to brake,
and tilt-and-hold to answer questions. Without a sensor, the keyboard works
instead, so it can be developed and tested on any laptop.

---

## 1. Stack, and why

| Piece | Choice | Why |
|---|---|---|
| Game engine | **Python 3 + pygame** | Runs identically on a laptop and a Raspberry Pi. |
| Controller | **MPU-6050** gyro + accelerometer over I2C, read with **smbus2** | Cheap, common and well documented for the Pi; tilting is a physical, intuitive way to drive for players aged 8-18. smbus2 is pure Python, so it installs with no compiling. |
| Physics/logic | Plain Python (`car.py`, `track.py`, `questions.py`) | No pygame dependency in the logic itself, so it's fast to unit test and easy to reason about. |
| Scoreboard | **MySQL**, via **PyMySQL** (`scoreboard.py`) | The scoreboard is shown on a big external screen, so scores go to one central database that the display reads. PyMySQL is pure Python, so it installs on a Raspberry Pi with no compiling. The game keeps no database of its own, so scores are never shown in two places. |

## 2. Project layout

```
cyberrace/
├── main.py               # game loop: menu -> 3 levels -> run summary, and all the screens
├── theme.py              # the look: colour modes, fonts, glow / panel / scanline effects
├── settings.py           # accessibility settings (colour mode, text size, effects), saved to settings.json
├── cvd.py                # colour-blindness simulation, used to check the colour modes
├── fonts/                # Orbitron + Share Tech Mono (free, SIL Open Font License)
├── car.py                # car physics (accel, steering, friction, 5s boost, grass, wall collisions)
├── track.py              # the three levels, grass verge and walls, nearest-road lookup, lap counter, check_track()
├── controls.py           # gyro tilt controls (MPU-6050), keyboard fallback, `--live` readout
├── effects.py            # race effects: start lights, sparks, boost flames, grass spray, skid marks, shake
├── scenery.py            # the cyber world round each track: racks, chips, towers, dishes, data traces, start gantry
├── agents.py             # the rivals (SPAM BOT, TROJAN, ZERO-DAY): driving, grid, standings, taunts, tips, estimates
├── pickups.py            # BOOST / SHIELD / EMP pickups on the track
├── devmode.py            # hidden developer mode (CTRL+SHIFT+D): cheats, kept off the scoreboard
├── sprites.py            # the car designs (yours and each rival's), headlights, shield bubble
├── sound.py              # sound effects + music, synthesised by code; makes the files in sounds/
├── sounds/               # the generated .wav files (made again automatically if missing)
├── questions.py          # cybersecurity true/false question bank
├── scoreboard.py         # sends each finished score to the MySQL scoreboard (in the background, retries if offline)
├── scoreboard_config.json # MySQL connection details -- fill this in (keep it private: it holds the password)
├── test_game_logic.py    # AI driver + real physics + lap counter (no pygame needed)
├── test_race_loop.py     # runs main.run_race() with a stand-in for pygame
├── test_accessibility.py # colour modes vs colour blindness, every setting draws, menu works + saves
└── requirements.txt
```

## 3. How to run it

```bash
pip install -r requirements.txt --break-system-packages   # or use a venv
python3 main.py              # fullscreen
python3 main.py --windowed   # in a window, handy for testing
```

The game runs **fullscreen**, scaled to fit any screen (thin black bars on a
widescreen TV keep the shape right). **F11** switches between fullscreen and a
window at any time (on the Pi this needs the desktop running; without it, use
`--windowed`); **ESC** quits. The mouse pointer is hidden while racing.

**With the gyro:** hold the controller level when the game starts (it uses that
as "level"; press **F2** on the start screen to re-level). Then:

| Do this | To |
| --- | --- |
| Tilt left / right | Steer |
| Tilt forward / back | Accelerate / brake |
| Level it, then tilt **left** and hold | Answer **TRUE** (a bar fills while you hold) |
| Level it, then tilt **right** and hold | Answer **FALSE** |
| Tilt forward and hold | Carry on from the level intro, finish and results screens |

Players have to level the controller before an answer counts, and hold it for
0.8s, so leaning into a corner as a question appears, or a quick wobble, never
answers by accident.

**After answering**, a short GET READY pause (clock still paused) waits until the
controller is level again: at least 0.6s, at most 1.5s. Steering then fades back
in over half a second, as it does at GO. So a player still tilted from answering
isn't slammed into a wall. Change `RESUME_MIN`, `RESUME_MAX` and `STEER_FADE` at
the top of `main.py` to adjust it. Typing a name still needs a keyboard.

**No gyro?** It still runs: steer with **arrow keys / WASD**, throttle with
**up/down / W/S**, **T** or **F** to answer, **ENTER** to carry on, **ESC** to quit. Press **TAB** (or click the button in the top-right
of the start screen) for the accessibility settings.

Everything except the actual drawing can be tested on any machine, no display or
gyro needed:
```bash
python3 track.py             # circuit fits the screen, doesn't overlap, corners drivable, laps count
python3 car.py               # physics, grass slowdown, walls stop the car all round
python3 controls.py          # gyro maths with a pretend MPU-6050: tilt, filter, level-then-hold answers
python3 effects.py           # sparks, flames, skid marks, no shake with reduced effects
python3 scenery.py           # scenery: same every time, never on the road, grass, walls or HUD
python3 agents.py            # each level's rival finishes without hitting a wall (prints its time), estimates, EMPs
python3 devmode.py           # only CTRL+SHIFT+D opens it; a cheated run is never sent to the scoreboard
python3 pickups.py           # pickups are on the road, the same for everyone, collect once and come back
python3 sprites.py           # draws every car design in every colour mode (saves sprite_sheet.png)
python3 sound.py             # every sound is made, the right length, not silent or clipped (--play to listen)
python3 test_game_logic.py   # an AI driver completes 3 laps of every level; boosted car still holds the road
python3 test_race_loop.py    # the real race loop: questions, boost, penalty, no slam, rivals, knock-outs, pickups
python3 settings.py          # settings save/load, and survive a missing or corrupt file
python3 test_accessibility.py # colour modes checked against colour blindness, all 24 setting combos, the menu
python3 questions.py         # 30 questions: short enough, balanced True/False
python3 scoreboard.py        # scoreboard sending (with a pretend MySQL), then checks your real connection
```

## 3a. The look

A neon "cyber" style: a dark circuit-board grid, cyan glowing road edges, a green
data-grid verge (the grass), magenta glowing walls, scanlines, and a glowing car
with a light trail (cyan normally, yellow while boosted). Questions appear as a
"SECURITY CHALLENGE" terminal; answers show **ACCESS GRANTED** or **ACCESS DENIED**.

- All colours are at the top of `theme.py` -- change them there to re-skin the game.
- The two fonts are bundled in `fonts/` so it looks the same on a Pi as on a
  laptop. Both are free to use and share (SIL Open Font License, files included).
  If they're missing, a system monospace font is used instead.
- **Cars** (`sprites.py`): you drive a single-seater racer; SPAM BOT is a boxy
  bot with an envelope on the roof, TROJAN is a "free gift" box with a ribbon and
  bow, and ZERO-DAY is a dart-shaped stealth car. All have headlight beams. Each
  is drawn once at double size and smoothly shrunk as it turns, and the turned
  copies are kept, so it costs almost nothing per frame.
- **HUD:** the panel top left turns see-through when a car drives under it, so
  you never lose your car. Top right, a stack of panels shows whatever is
  active: BOOST, SHIELD (with seconds left) and SLIPSTREAM.
- **Start screen:** a synthwave sun behind the title, a neon floor rushing
  towards you with all four cars racing across it, and a quick glitch on the
  title every few seconds. With "reduce flashing & effects" on it's all still.
- The expensive effects (glow, scanlines, background) are drawn once at start-up,
  so a frame is mostly simple blits -- well under 1 ms per frame on a laptop,
  comfortably inside 60 fps on a Raspberry Pi 4.

## 3c. Accessibility settings

Open them from the start screen: press **TAB**, click the **ACCESSIBILITY**
button in the top-right corner, or press DOWN to select it and ENTER. In the
menu: UP/DOWN to choose, LEFT/RIGHT (or ENTER, or a mouse click) to change,
ESC to go back. Changes show straight away, with a live preview of the colours,
and are saved to `settings.json` so they stick between games and reboots.

| Setting | Options | What it does |
|---|---|---|
| **Colour mode** | Standard, Red-green friendly, Blue-yellow friendly, High contrast | Swaps the whole palette. Red-green friendly makes right/wrong blue/orange and the walls amber; blue-yellow friendly makes right/wrong cyan/red and the boosted car white; high contrast uses plain black with white road edges and orange walls. |
| **Text size** | Normal, Large (120%), Extra large (140%) | Makes all reading text bigger -- questions, the HUD, menus, the run summary. Boxes resize to fit, and the answer banner stays up a little longer. |
| **Reduce flashing & effects** | Off / On | Turns off blinking prompts, the screen flash when you hit a wall, scanlines, glow, colour fringing, the title glitch, flickering, confetti and the moving start screen. Good for anyone sensitive to flashing or who finds the effects distracting. |
| **Sound** | Music + effects, Effects only, Off | Music and sound effects, just the effects, or silence. Every sound has something on screen too, so nothing is missed with the sound off. |

Right and wrong never rely on colour alone: answers always show a **tick** or
**cross** as well as the words ACCESS GRANTED / ACCESS DENIED.

**How the colour modes were checked:** `cvd.py` simulates the three main types
of colour blindness (Machado et al., 2009) and `test_accessibility.py` checks
that the colours that matter -- right vs wrong, road edge vs wall, car vs
boosted car, grass vs road -- stay clearly different (delta-E 20 or more) for
the people each mode is for. The standard neon palette scores only about 21 for
road edge vs wall with deuteranopia (the most common type), which is why the
red-green mode exists; in that mode the smallest difference is 45.

## 3d. Levels

Every player races the same three tracks in the same order. The tracks are fixed
data in `track.py` (the `LEVELS` list), not generated at random, so every player
on every machine gets exactly the same layouts.

| Level | Track | Road width | Lap length | What makes it harder |
|---|---|---|---|---|
| 1 | NEON CIRCUIT | 96 px | 3,978 px | The original track: wide road, flowing corners |
| 2 | DATA DRIFT | 88 px | 2,826 px | Narrower road, one tight hairpin |
| 3 | FIREWALL | 80 px | 3,360 px | Narrowest road, chicanes all the way round |

Before each level an intro screen shows the level number, the track, who you're
racing (YOU VS TROJAN, with its car and a taunt) and your time so far (tilt
forward and hold, or ENTER, to start; ESC to go back to the start screen). The
HUD shows LEVEL 2/3 and whether you're ahead, POS 1/2 or 2/2,
during the race. When the run ends, after level 3 or on a knock-out, the
player's totals are sent to the scoreboard (section 6). A player who quits with
ESC sends nothing.

## 3f. Racing the rivals (1v1)

| Level | Track | Rival | Its speed | Its time (no EMPs) | If not reached (+50%) |
|---|---|---|---|---|---|
| 1 | NEON CIRCUIT | SPAM BOT | 228 px/s | 48.1s | 72.2s |
| 2 | DATA DRIFT | TROJAN | 242 px/s | 31.6s | 47.5s |
| 3 | FIREWALL | ZERO-DAY | 240 px/s | 37.9s | 56.8s |

The rivals are **hard**. Your car's top speed is 260 px/s, so they're nearly as
fast as you, and:

- **They get boosts too:** every lap, a rival gets the same 5-second boost you
  get for a right answer (it "answers its question right").
- **They push back:** while you're ahead, the rival drives up to 6% faster,
  so you can't relax once you're in front.
- **EMPs are weaker:** 2 seconds at 70% speed.
- **They take pickups too** (see 3g): boosts, shields that block your EMP, and
  EMPs that slow *you* down. ZERO-DAY is a little slower than the others'
  pattern would suggest (240 px/s) because with pickups it was unbeatable.

**How hard is it?** Simulated players (AI test drivers that follow the racing
line perfectly, at a capped speed, with a slightly wobbly hand), with all 3, 2
or 1 questions right:

| Player (speed cap) | Level 1 vs SPAM BOT | Level 2 vs TROJAN | Level 3 vs ZERO-DAY |
|---|---|---|---|
| Casual (160 px/s) | loses | loses | loses |
| Decent (190 px/s) | loses | loses | loses |
| Good (215 px/s) | loses | loses | loses |
| Expert (245 px/s) | wins with 2/3 | wins with 2/3 (by 0.3s) | wins only with 3/3 (by 2.8s) |

So it's **very hard**: you need to drive close to flat out, cleanly, use the
pickups (and get to them before the rival does), and on the final level answer
every question right. A wrong answer costs 3 seconds.

**Make it easier or harder** with one number, `DIFFICULTY` at the top of
`agents.py`: 1.0 is as above, 0.9 is noticeably easier, 0.8 is much easier.
You can also turn off `LAP_BOOST` or set `CATCH_UP = 0`, or
change each rival's speed in `RIVALS` (10 px/s is roughly 2 to 3 seconds a race).
Run `python3 agents.py` afterwards to see the new rival times.

- **The grid:** you and the rival start side by side on the front row. The
  3-2-1-GO lights start you together.
- **How they drive:** the same car physics as you. The rival steers towards a
  point a little way ahead on the track, near the middle of the road, with a
  slight speed wobble so it doesn't look robotic. In testing none of them ever
  hit a wall.
- **Data ghosts:** the rival passes through you, so there are no unfair
  crashes for young players.
- **Questions:** everything, rivals included, freezes while a question is on
  screen and during the GET READY pause after it.
- **The result:** you win if your time *plus penalties* is lower than the
  rival's (a tie goes to you). The finish screen says YOU WIN!, KNOCKED OUT, or
  DEFEATED on the last level, with both times. If you finish first, the rival's
  time is worked out instantly by fast-forwarding it to the line.
- **Knocked out:** lose on level 1 or 2 and the run ends. Each level you didn't
  reach is estimated as that level's rival's time + 50% (see the table), so a
  full run always ranks higher. The RUN COMPLETE / KNOCKED OUT screen shows WON
  or LOST for each level, and EST. for the estimates.
- **Personalities:** each rival has its own car (see 3a) and things to say in a
  speech bubble: a taunt at GO, when you overtake it, when it overtakes you,
  when an EMP hits it, when it hits you with an EMP, and when your shield
  blocks it. SPAM BOT sounds like a spam email ("YOU HAVE WON A FREE
  RACE! CLICK HERE!"), TROJAN pretends to be harmless ("I'm just a harmless free
  game..."), ZERO-DAY brags that nothing can stop it. Only one talks at a time.
- **Real-life tips:** the finish screen gives a tip for beating that rival's
  real threat (e.g. "Beat trojans for real: only download apps from official
  app stores.").
- The rival times in the table are without EMPs or catching up; an EMP costs
  the rival about half a second. Estimates for levels not reached never include EMPs, so
  they're the same for everyone.
- **Tuning:** `RIVALS` (names, colours, speeds, one per level, in order),
  `DIFFICULTY`, `LAP_BOOST`, `CATCH_UP`, `TAUNTS`, `TIPS` and `ESTIMATE_FACTOR`
  are at the top of `agents.py`. Run
  `python3 agents.py` after changing them: it prints each rival's time.

**Adding or changing a track:** edit `LEVELS` in `track.py`, then run
`python3 track.py`. It checks every level fits on screen, doesn't overlap
itself, has room for grass and walls, has drivable corners, starts on a
straight and counts laps correctly, and tells you which level failed and why.
If you change a track, scores on the scoreboard from before the change were set
on the old layout, so consider clearing the table.

## 3g. Pickups and slipstream

| Pickup | Icon | What it does |
|---|---|---|
| **BOOST** | yellow double arrow | A 2-second speed boost (never cuts short a longer boost from a right answer). |
| **SHIELD** | cyan shield | For 8 seconds a bubble surrounds your car and scraping a wall keeps 98% of your speed instead of 80%. No screen shake or impact flash. It also **blocks the next EMP** fired at you (and is used up). |
| **EMP** | magenta lightning bolt | Your opponent is slowed to 70% speed for 2 seconds. It flickers, sparks and complains. |

**The rival collects them too**, whenever it drives over one, and uses them on
you:

- **Its BOOST:** it gets the same 2-second burst of speed.
- **Its SHIELD:** a bubble appears round it, and it blocks your next EMP ("BLOCKED!").
- **Its EMP:** *you* are slowed to 70% speed for 2 seconds. Your car flickers
  and sparks, an **EMP HIT** panel counts down top right, and the rival gloats
  (TROJAN: "Payload delivered!"). If your shield is up, it blocks it instead
  ("EMP BLOCKED!").
- Whoever gets to a pickup first takes it, and it's gone for the other one until
  it comes back 6 seconds later. So racing for the pickups matters.

- Drive over a pickup to use it straight away (no button, so it works by tilt).
  It comes back 6 seconds later.
- There are four on each track, in the **same places for every player**, so it
  stays fair. `python3 pickups.py` checks they're on the road and clear of the
  start line and the HUD.
- **Slipstream:** tuck in close behind a rival (within about 95 px, lined up
  behind it) and a SLIPSTREAM bar fills up. While it's full you get **+10% top
  speed**, with wind streaks past your car. It's how you catch up with a faster
  rival, then pull out and pass.
- Overtaking the rival pops up **YOU LEAD!** with a sound.
- Win and confetti bursts over the results.

## 3h. Sound and music

All sound is **made by code** in `sound.py`: sine, square and saw waves, noise,
envelopes and simple filters, saved as .wav files in `sounds/`. So there's
nothing downloaded to licence and nothing to go missing. If a file is deleted,
it's made again the next time the game starts.

- **Effects:** countdown beeps and GO, an engine whose note rises with your
  speed (four looped pitches faded between), boost whoosh, wall thud, access
  granted / denied chimes, question ping, pickup sparkle, shield shimmer, EMP
  zap, overtake blip, rival chirps when they talk, a finishing fanfare, and
  menu clicks.
- **Music:** a synthwave loop in A minor (Am-F-C-G) at 118 BPM with drums for
  racing, and a calmer 92 BPM version without drums for the menus. It goes
  quieter while a question is on screen.
- The **Sound** accessibility setting picks music + effects, effects only, or off.
- No speakers or audio device? The game prints "sound: off" and runs silently.
- On a Pi: plug speakers into the 3.5 mm jack or use HDMI audio
  (`sudo raspi-config` -> System Options -> Audio to choose).
- To change a sound, edit its function in `sound.py`, then run
  `python3 sound.py --rebuild`, and `python3 sound.py --play` to listen.

## 3i. Developer mode (hidden)

Press **CTRL + SHIFT + D** on any screen, even mid-race, to open the hidden
developer menu. Nothing on screen tells players it exists. The race pauses while
it's open. UP/DOWN to choose, ENTER (or LEFT/RIGHT) to switch a cheat on or off,
ESC or CTRL + SHIFT + D again to close.

| Cheat | What it does |
|---|---|
| **Ghost car** | Drive straight through walls (you still stay on the screen), and no slowing down on the grass. |
| **Infinite boost** | Permanent speed boost. |
| **Super speed** | Top speed x1.5, on top of any boost. |
| **Freeze rival** | The rival stays parked on the grid. |
| **Show answers** | The right answer is shown under every question. |
| **No penalties** | Wrong answers add no time. |
| **Never knocked out** | Go on to the next level even if you lose. |
| **Debug info** | FPS, position, speed, heading, track sample, boost/shield/slipstream, and the gap to the rival. |

- A **DEV MODE** badge at the bottom of the race screen lists the cheats that are on.
- **A run that used any cheat is never sent to the scoreboard**, even if the
  cheat was switched off again. The results screen says "DEV MODE -- NOT SENT
  TO THE SCOREBOARD" instead. The next player starts clean.
- Cheats are never saved: they all switch off when the game restarts.
- On the kiosk the players only have the tilt controller, so only someone with
  the keyboard can open it. The cheats are in `devmode.py`; the menu is
  `dev_menu()` in `main.py`.

## 3e. Race effects

Each level starts with **3-2-1-GO lights**; the car waits on the grid and the
clock starts at GO. During the race:

- **Sparks** fly off the wall where the car hits it, with a short **screen
  shake** on the first hit, and smaller sparks while it scrapes along.
- **Boost flames** stream out of the back of the car while it's boosted.
- **Grass spray** flies up when driving on the grass.
- **Skid marks** are left on the road when cornering or braking hard, and stay
  for the rest of the race.
- A **FINAL LAP** banner appears when the last lap starts.

The "reduce flashing & effects" setting turns off the screen shake and the
impact flash. Particles are capped at 400 so the game stays smooth on a Pi.

**Scenery.** The empty space round each track is filled with a cyber world:
server racks with blinking status lights, chips, data towers with lit windows
and radar dishes that ping, linked by circuit traces with data pulses running
along them. A **start gantry** spans the start line, and its three lights follow
the 3-2-1-GO.

- The layout is generated from the track's id, so it's **the same for every
  player** on every machine, and it changes only if the track does.
- Objects are only placed in free space, never on the road, grass or walls, or
  under the HUD. `python3 scenery.py` checks this for every level.
- Static parts are drawn once onto the track picture; only the lights and pulses
  are drawn each frame. In high contrast the scenery is dimmer, and with
  "reduce flashing & effects" on nothing blinks or moves.

## 3b. The track, walls and lap counting

**The circuit** is a closed spline through the `CONTROL_POINTS` list in `track.py`:
a long start/finish straight along the bottom, a fast sweeper, a chicane, a climb,
a hairpin at the top right, a dip along the top, an S-bend, and a big left-hander back
onto the straight. About 4,000px per lap, 96px wide.
Run `python3 track.py` after editing the points -- it fails if the road overlaps
itself, leaves the screen, or has a corner so tight the inside edge pinches shut.

**Grass and walls** go all the way round. Each side of the tarmac has a strip of
grass `GRASS_WIDTH` px wide (20px by default). It's drivable but slow. Behind the
grass is a hard wall: the car can't get past it, slides along it, loses some speed,
and "WALL!" flashes. Where two parts of the circuit run side by side, the grass
strips meet and a single wall runs between them, so you can't cut across. There's
also a wall round the edge of the screen as a backstop. To change how much grass
there is, edit `GRASS_WIDTH` in `track.py`. Then run `python3 track.py`, which
checks there's still room for grass and a wall between close sections and at the
screen edges.

**Laps** are counted with 16 ordered checkpoint gates around the circuit. A lap only
counts when the car crosses every gate in order and then the start line, so reversing
over the line, shunting back and forth on it, or cutting across the infield can't add
laps. Driving the wrong way round gives no laps either.

---

## 4. Hardware and software needed

- **An MPU-6050 gyro/accelerometer board** (MPU-6500 and MPU-9250 work the same
  way), mounted flat in something easy to hold, such as a small box or a
  steering-wheel-shaped handle, with 4 jumper wires to the Pi:

  | MPU-6050 pin | Raspberry Pi pin |
  | --- | --- |
  | VCC | 3.3V (pin 1) |
  | GND | GND (pin 6) |
  | SDA | GPIO2 / SDA (pin 3) |
  | SCL | GPIO3 / SCL (pin 5) |

  Use long enough wires (or a flexible cable) for players to tilt it freely.
- **A keyboard** for typing player names.
- **Speakers** (optional): any powered speakers on the 3.5 mm jack, or a TV's
  own speakers over HDMI. The game runs silently without them.
- **Raspberry Pi** (3B+ or newer recommended; a 4 handles the display more
  comfortably) running **Raspberry Pi OS**, with a monitor/TV attached (HDMI).
- Python 3.9+ and the packages in `requirements.txt`.

## 5. How the Raspberry Pi is used

The Pi is the whole game console here:
- It runs `main.py` directly — the Pi's own CPU/GPU renders the track, car,
  and question overlay via pygame/SDL, so there's no separate server or PC involved.
- The gyro talks to the Pi over **I2C** on GPIO pins 3 and 5. The game reads it
  60 times a second and turns the tilt into steering and throttle.
- When a player finishes, the Pi sends their score over the network (Wi-Fi or
  Ethernet) to the MySQL scoreboard database. It needs to be able to reach the
  MySQL server on its port (usually 3306).
- For a "kiosk" setup (e.g. at a school open day), you'd typically set
  `main.py` to auto-launch on boot (a systemd service or a line in
  `~/.config/lxsession/LXDE-pi/autostart`) so it's ready the moment the Pi
  powers on.

**Setting up the gyro:**
1. Turn on I2C: `sudo raspi-config` -> Interface Options -> I2C -> Yes, then reboot.
2. Check the Pi can see the sensor: `i2cdetect -y 1` should show `68`.
3. `pip install smbus2` (it's in `requirements.txt`).
4. Run `python3 controls.py --live` and tilt the controller. It shows the tilt in
   degrees and the steering and throttle it gives.
5. If steering or throttle goes the wrong way, or follows the wrong tilt for how
   the board is mounted, change the MOUNTING settings at the top of `controls.py`:
   swap `STEER_AXIS` / `THROTTLE_AXIS` between `"roll"` and `"pitch"`, or flip a
   `_SIGN` from `1` to `-1`. The FEEL settings below them set how far to tilt for
   full lock, the dead zone, and how long to hold an answer.

**How the tilt is worked out:** the accelerometer knows which way is down, so it
gives the true tilt, but it jitters with every knock. The gyro measures how fast
the board is turning, which is smooth but slowly drifts. A **complementary
filter** mixes them, 96% gyro and 4% accelerometer each reading, so the
steering is both smooth and steady.

---

## 6. The digital scoreboard (MySQL)

The scoreboard is shown on a **large external screen** for everyone to see, so
finished scores are sent to a MySQL database that the display reads. The game
itself keeps **no database**: there is no in-game leaderboard, so scores never
appear in two places.

**What's sent:** one row per player, when their run ends: after finishing
**all three levels**, or when they're **knocked out** by losing to a level's
rival. A knocked-out player's `time` includes an estimate for each level they
didn't reach (that level's rival's time + 50%), in the same format, so a full run
always ranks above them. A player who quits part-way (ESC) sends nothing.

| Column | Type | What the game puts in it | Example |
|---|---|---|---|
| `id` | auto increment | set by MySQL | 42 |
| `username` | VARCHAR(99) | the player's name (max 16 characters, cleaned) | `Reece` |
| `time` | VARCHAR(99) | total time over all three levels, as text | `174.52s` |
| `penalty` | VARCHAR(99) | total penalty seconds, as text | `+30s` |
| `correct` | TEXT | questions right / questions asked | `7/9` |
| `isshown` | INT | always `1` | `1` |

`time` and `penalty` are stored as **text**, formatted exactly as the game
shows them. To sort the scoreboard fastest-first, order by the number inside
the text, e.g. `ORDER BY CAST(REPLACE(time, 's', '') AS DECIMAL(10,2))`,
because sorting the text itself puts `99.00s` after `174.52s`.

**Setting it up:**
1. `pip install pymysql` (already in `requirements.txt`).
2. Fill in `scoreboard_config.json`: `host`, `port`, `user`, `password` and
   `table`. `database` can be left blank: the game then finds the database this
   user can see that holds the scoreboard table, and the check in step 3 prints
   its name (copy it in to skip the search). Set `"ssl": true` if your host
   requires encrypted connections.
3. Run `python3 scoreboard.py`. It connects, checks the table has every column
   and says how many rows it has. It sends nothing, so no test row appears on
   the big screen.

**After the last level** a RUN COMPLETE screen shows each level's result, the
TOTAL row exactly as sent, and whether it got there: SENDING..., ON THE
SCOREBOARD, SCOREBOARD OFFLINE -- WILL RETRY (with the reason), or SCOREBOARD
NOT SET UP.

**If the database can't be reached** (Wi-Fi down, wrong password), the game
carries on. Sending happens in the background, so the game never freezes, and
the score is kept in memory and sent again when the next player starts or
finishes. Scores still waiting are lost if the game is closed before the
connection comes back.

**Security:** the password lives only in `scoreboard_config.json`, never in the
code, so don't share or upload that file. Give the game its own MySQL user that
can only `INSERT` into the scoreboard table. Player names are sent as query
parameters, never pasted into the SQL, so nothing typed as a name can change the
query (SQL injection).

## 7. Cybersecurity questions (true/false)

30 questions live in `questions.py`, written for players **aged 8-18**: short
statements in plain language (no jargon), on things young people actually come
across online -- passwords, scams and fake messages, strangers and oversharing,
downloads and viruses, and telling a trusted adult when something's wrong.
There are 15 True and 15 False, so just pressing the same button every time
doesn't pay off.

Each question has a one-line explanation, shown under the ACCESS GRANTED /
ACCESS DENIED message after answering, so players learn something even when
they get it wrong. `QuestionDeck` shuffles through the whole pool before
repeating any question.

To add more, append to the `QUESTIONS` list and run `python3 questions.py` --
it checks each question is short enough (72 characters max), the explanation
fits (80 max), and the True/False mix stays balanced.

## 8. Data: what's collected, how it's processed, stored, and shared

**Collected**, once per player whose run ends (level 3 finished, or knocked out):
- Player name (typed in at the start; capped at 16 characters, non-printable
  characters stripped)
- Total time over the three levels (driving plus penalties, with an estimate
  for any level not reached)
- Total penalty seconds (3s per wrong answer)
- Questions answered correctly / total asked (e.g. `7/9`)

**Processed:** on the device, in memory, while the race is running. Lap count,
timer and penalties are computed locally frame by frame. Nothing is sent
during play.

**Stored:** in the **MySQL scoreboard database** only, as one row per finished
player (section 6). The game keeps no database or file of results on the
device. The accessibility settings are saved separately in `settings.json`:
just the three choices, nothing personal.

**Shared:** the name and score are sent over the network to the MySQL server,
and shown on the big-screen scoreboard to everyone in the room. Players should
know that before they type their name.

**Privacy note (players aged 8-18):** names leave the device and are shown in
public, so ask players to use a first name or nickname, and sign-post this at
the kiosk. Use `isshown = 0` to hide a row from the display (e.g. an
inappropriate name) without deleting it, and clear the table after a public
event. Under UK GDPR, a name tied to a score is personal data: keep it only as
long as the event needs it.

---

## 9. What I'd extend first

Roughly in order of "most bang for the least effort":

1. **Difficulty scaling / question categories.** Split the question bank into
   easy/medium/hard, and get harder as laps progress, or let the player pick a
   category (passwords, phishing, malware, network basics) at the name-entry screen.
2. **A ghost car** replaying the day's fastest run, as an extra opponent.
3. **A tilt-to-type name picker**, so the kiosk needs no keyboard at all.
4. **Keep unsent scores across restarts** -- write the scoreboard's waiting
   queue to a small file, so a score survives the game being closed while the
   network is down.
5. **More pickups** -- e.g. a FIREWALL that blocks an EMP, with rivals that use
   pickups too.
