# SPEC-004: Eye expressions and the shape model

Status: implemented
Verified: 2026-08-26 — every expression of the time set over serial, drawn, and echoed back
Depends on: 003

## Intent

The eyes carry the owl's whole emotional bandwidth. They are two 160 px round
panels behind small openings in a hand-built head, viewed from a metre or two
away. The design has to survive that.

## Requirements

* **R-004.1** Two colours only: black on white.
* **R-004.2** Every mood from the reference sheet is expressible, plus the states
  the owl needs that the sheet does not cover.
* **R-004.3** Adding or retuning a mood must not mean writing a drawing routine.
* **R-004.4** Expression names, shapes and the enum cannot drift apart silently.
* **R-004.6** The Orange Pi's copy of the name list is derived from the firmware's, not
  maintained alongside it. Any hand-kept mirror is a defect.
* **R-004.5** Asymmetric shapes must mirror between the eyes, so the pair leans
  toward the beak rather than both leaning the same way.

## Decisions

**Two colours, on purpose.** An earlier version had an iris colour, a specular
highlight and grey eyelids. At this size and distance that detail turned to
mush. `COLOR_BG` / `COLOR_INK` in `include/common.h` are the whole palette.
Do not reintroduce gradients or sparkles — this was a considered removal, not an
omission.

**One parametric renderer, not 21 drawing routines.** `Eyes::drawBlob()` renders
any mood from a row of the `SHAPES[]` table. The base form is a superellipse
(`|x/halfW|^n + |y/halfH|^n = 1`, `n = roundness/10`; 2.0 is a plain ellipse,
~2.6 gives the reference sheet's softly-squared blob) plus four modifiers:

| field | effect | used by |
|---|---|---|
| `topSag` | pushes the top edge down in the middle | annoyed, skeptic, unimpressed |
| `botRise` | pushes the bottom edge up in the middle → crescent | happy, glee, squint, focused |
| `slantIn` | drops the top edge toward the **inner** corner | angry, furious |
| `slantOut` | drops the top edge toward the **outer** corner | sad_down |
| `yOff` | shifts the shape vertically | blink high / low |
| `asymH` | shortens the right eye only | skeptic (deliberately lopsided) |

Retuning a mood means editing numbers in a table. That is the point.

**Rendering is column-wise.** For each x, the top and bottom edge are computed
independently and the span between them is filled. This is what makes crescents
and dome-down shapes fall out for free; a row-by-row rasteriser could not
express independent edge profiles.

**The slant convention is emotional-standard**: angry lowers the *inner* brow,
worried and sad lower the *outer* one. `drawBlob()` mirrors it via its
`mirrored` argument.

**Names come from one table.** `NAMES[]` backs both `Eyes::nameOf()` (telemetry's
`eye` field) and `Eyes::parseName()` (the `expression` command). `SHAPES[]`,
`NAMES[]` and `EyeExpression` are size-checked against `_COUNT` with
`static_assert`, so a mismatch is a build error rather than a wrong eye.

**The Orange Pi's list is generated, not mirrored** (R-004.6).
`orangepi-brain/tools/gen_expressions.py` parses `NAMES[]` out of `Eyes.cpp` and
writes `orangepi-brain/brain/expressions.py`, following the precedent of
`tools/preview_eyes.py`, which parses `SHAPES[]` from the same file so the
preview sheet cannot drift. The generated file is committed, so a deployed Pi
never needs the firmware tree; `tests/test_expressions.py` re-derives the list
independently and fails if the two diverge.

`SELECTABLE` (what the web UI offers) is every name minus `update` and `error`:
those two are driven by the firmware's own state machine, bypass the shape table
entirely, and are not moods anyone should pick from a palette.

**Three expressions bypass the table** because they are not eyes: `UPDATE` (a
rotating spinner), `ERROR` (a cross), `SLEEPING` (a single closed bar).
`SEARCHING` and `DETECTING` are aliases of `SUSPICIOUS` and `FOCUSED`.

**Blinks are background-coloured bars** closing in from top and bottom, so a
blink eats into whatever shape is underneath. Auto-blink gap is a random
2.5–6.5 s (`BLINK_GAP_MIN_MS` 2500 + `random(BLINK_GAP_JITTER_MS)` 4000, both in
`lib/Eyes/Eyes.cpp`) — irregular on purpose, because a regular blink reads as a
machine idling. This spec said "0.7–2.5 s" until 2026-08-30; that was the
original cadence, widened by `f79c96a` because it read as nervous.
The lids close around the **visible shape** (`halfH` + 2 px, centred on the
shape incl. `yOff` and vertical gaze), not around the panel radius, and the
fully closed moment is **guaranteed to reach the display once** per blink: if a
slow frame would skip it, `render()` holds the blink's time base there until it
has been drawn. See Falsified.

**INTERACTING is two beats, not one held face** — a ~1 s `HAPPY` burst on entry
(`INTERACT_GREET_MS`), then `AWE` for as long as the owl keeps tracking.

Sustained `HAPPY` was the original choice and read as strange on hardware, for a
reason that is in the shape table rather than in taste. `HAPPY` carries
`botRise 62`, the deepest crescent of all 26 rows — next is `SQUINT` at 52, then
`GLEE` at 28 — and a deep crescent renders as a **closed** eye. INTERACTING is
precisely the state in which the owl follows a face, so the expression said "my
eyes are squeezed shut" while the behaviour said "I am watching you". Held flat
at peak amplitude for the whole state, it also stopped reading as an emotion at
all: affect is legible through *change*, and a constant maximum is a mask.

`AWE` is the sustained face because it is the only unused row that is fully
open — no `botRise`, no `topSag`, no slant.

**Its row was widened on 2026-08-30, because as drawn it was not a visible
change.** At `35×41` it covered only **+12 % more area than `NEUTRAL`** — a
difference you can find side by side and not across a room, which is the only
comparison that matters when someone is standing in front of the owl. It is now
`{42, 42, 32}`: **+40 % area**, and *round* where every other mood is a taller
oval, so it differs in shape as well as size. Roundness 3.2 is the boxiest
exponent in the table.

The size is bounded by the panel, not by taste. The farthest outline point of a
superellipse is its diagonal corner at `2^(-1/n)` of each half-axis, and the
gaze can push the whole blob `hypot(18, 12) = 21.6 px` off centre, so what has
to fit is *corner + deflection*. `NEUTRAL` reaches 61.6 px of the 80 px disc and
the shipped `SURPRISED` already reaches 68.9 px. The new `AWE` reaches **69.5 px**
— inside the envelope an owner-approved mood already occupies. Do not read the
"usable radius 65" note in `Eyes.cpp` as a hard limit; `SURPRISED` has always
exceeded it.

The burst is armed in `transitionTo()`, **not** in the INTERACTING branch of
`updateState()`. The branch runs every loop iteration (~60 Hz), so arming it
there would restart the flash forever and reproduce exactly the frozen grin it
replaces. `transitionTo()` returns early when the state is unchanged, so the
flash fires once per genuine entry.

Keeping `HAPPY` off the sustained face also keeps it **earnable**: it stays
available for the Orange Pi to send when speech recognises someone or the owl is
tapped. Spending peak joy on mere presence leaves nothing in reserve for when
something good actually happens.

**Mood review with the owner, 2026-11-03 (nothing implemented yet).** Every mood was
shown live on the owl for ~60 s, eyes only (`POST /api/expression` with
`{"gesture": false}`), and judged one by one. Result, to be built in this order of
the BACKLOG's *Emotion rework* item:

* **Kept as is:** neutral, happy, annoyed, squint, awe.
* **Removed:** `sad_up`, `bored`, and `worried` (sad_down and scared already cover it).
  `blink_high`/`blink_low` are lid animation frames, not moods, and were not reviewed.
* **Eye shape changes:** `surprised` much larger, nearly screen-filling; `skeptic`:
  the larger eye larger still, the small one unchanged; `scared`: much smaller eyes,
  pinched pupils; `unimpressed`: eyes lower in the panel; `angry`: eyes angrier;
  `glee` becomes beaming -- wide-open round eyes with a hollow lower lid (the first idea,
  closed arches ^ ^, is exactly `happy`'s shape and was dropped when rendered); `furious` becomes very narrow slanted slits with a slight
  tremble so it no longer resembles `angry`.
* **New drawings** (non-eye bitmaps, like spinner and cross): a comic "zZz" in the eyes
  for `sleepy`, and a crosshair for the SEARCHING state. SEARCHING is shown only during
  BOOT and NAVIGATING -- it is *not* the face-following state (that is DETECTING, then
  INTERACTING) -- and the old suspicious look there was misleading. `suspicious` stays,
  as a mood only.
* **Body pose per mood (ears, wings, head tilt)** replaces the four fixed gestures as the
  source of body language (built 2026-11-03 in `src/motion.cpp`: `react(name)` shows a mood's eyes
  and its pose or gesture together; `happy` now shows the `happy` eyes, not `glee`'s as the old
  gesture did). Owner's poses: `sad_down` ears fully down; `focused` ears fully
  up; `unimpressed` ears down; `sleepy` ears fully down; `angry` ears fully up and wings
  fully raised; `scared` ears fully down and wings fully open; `skeptic` asymmetric, one ear
  up on the side of the larger eye and the other down.

**Idle gaze: the eyes wander and lead the head (2026-12-01, owner asked for a "more alive"
owl).** Until then the gaze in IDLE sat dead centre for as long as nobody was there -- even
while the head glanced aside, so the owl turned its head with its eyes locked forward, which
reads as a machine. Now `lib/ServoMotion/OwlChoreo` produces the idle gaze along with the idle
body (`ChoreoOut.eyeX/eyeY/eyeValid/blink`, applied by `behavior.cpp` in IDLE only, below any
supervisor gaze override):

* a small saccade every 1.2-4 s (`EYE_WANDER_X/Y`, ~7 / ~3.6 px), about a third of them back
  to the centre -- *jumps*, not drifts, because that is how eyes move;
* on a head glance the eyes jump first (`EYE_GLANCE`, ~16 px of the 18 available) and the
  head follows `HEAD_GLANCE_LEAD_MS` (150) later; once the head has arrived the eyes ease back
  to a third, the head having done the work; on the way back the eyes return first again;
* half the glances blink with the jump, and a triggered blink pushes the next auto-blink out
  by `BLINK_GAP_MIN_MS` so the two do not fire back to back;
* glances are at least 40 % of `HEAD_GLANCE_MAX_DEG`: eyes jumping wide ahead of a head that
  then barely moves looked like a fault.

The eye direction for a head angle is taken from tracking, not derived: there the head turns
by `HEAD_TRACK_SIGN * gaze_x` while the eyes show `gaze_x`, and that pairing was confirmed on
hardware (2026-10-31). Only the motion image has this; without it the idle gaze stays centred.
The native test (`tests/servomotion`) was seen to fail against five mutations (no lead, wrong
direction, no blink, no re-centre on re-entering IDLE, overshoot). Not yet judged live.

**Drowsiness: time alone shows (2026-12-01, same request).** Until then IDLE after an hour
looked exactly like IDLE after a minute. `OwlChoreo` now derives `drowsy` (0..1) from the time
since the last contact -- any mode change, gesture, pose or manual command -- starting after
`DROWSY_AFTER_MS` (5 min) and full after a further `DROWSY_RAMP_MS` (15 min):

* the upper lid droops (`Eyes::setDroop()`, up to `EYE_DROOP_MAX` of the upper half -- a
  straight lid edge, *upper lid only*, so it reads as heavy lids and not as a blink), quantised
  to tenths so a 15-minute ramp costs ten redraws, not one per loop;
* auto-blinks slow from speed 3 to 5; saccades, glances, twitches and ruffles grow rarer and
  the saccades smaller; the ears sink from 50 to 20;
* from 0.3 on, a stretch every 3-6 min: ears up, wings half open, `squint` eyes (2.5 s);
* pulled out of IDLE while drowsy (> 0.3), the owl visibly wakes: lids open at once with a
  fast blink, ears up and one wing beat (0.9 s). Not into SLEEPING.

A supervisor expression in IDLE is contact and is never shown half-shut. The brain's
`auto_sleep` is a different thing (it sends `sleep`) and is off by default; the two do not
interact. Native tests seen to fail against seven mutations. Not yet judged live -- the 5 / 15
minutes make that slow, so shorten the two constants for a bench session, never for a release.

**Looking after a lost face (2026-12-01, same request).** Until then, losing a face froze the
head for `INTERACT_TIMEOUT_MS` and then snapped everything to the centre. Now, after
`LOST_LOOK_AFTER_MS` (1.2 s) without a face that was last seen clearly to one side
(`|gaze_x| >= 0.2`), the head turns `LOST_LOOK_DEG` (15°) further that way -- once, not a
drift -- and that side's ear goes up; a face back cancels and re-arms it. Returning to IDLE the
eyes centre at once and the head follows `HEAD_GLANCE_LEAD_MS` later, the same "eyes first" as a
glance. The direction is tracking's (`HEAD_TRACK_SIGN * gaze_x`), so the turn usually brings a
face that slipped out of frame back into it. The eyes are untouched in INTERACTING: they already
hold the last face position. Native tests seen to fail against seven mutations; one survivor
showed the re-arm was untested, now covered.

## Verified facts

* Every expression of the time was set over serial, rendered, and echoed back in
  telemetry's `eye` field.
* Design confirmed by the owner against the reference sheet via a preview sheet
  generated by `tools/preview_eyes.py`, which parses `SHAPES[]` out of the C++
  and re-implements the identical maths — so the preview cannot drift from the
  firmware.
* An expression override lasts `EXPRESSION_OVERRIDE_MS` (3 s) before the state
  machine reclaims the eyes. Holding a mood means re-sending faster than that.
* **The mirrors had drifted, measured 2026-08-27**: firmware `NAMES[]` 26 names,
  `web_ui.EXPRESSIONS` 23, `config.yaml expressions:` 24. `sleeping` was present
  in one mirror and absent from the other with no stated reason. Nothing failed,
  because an unknown name renders as `neutral` and a *missing* one simply never
  appears in the UI.
* `config.yaml`'s 36-line `expressions:` block was read by **no code at all** —
  verified by grepping for every form of the key. It was pure duplication of the
  vocabulary, and it was one of the two copies that had drifted. Deleted; the
  only expression names that are genuinely configurable are those inside
  `speech.reactions`, which the test suite now validates against the firmware
  list.

## Falsified

* **The eyes never tracked a face, for three independent reasons at once**
  (all found and fixed 2026-08-29, each hidden by the others):
  1. **`gaze_x`/`gaze_y` overflowed to 2³².** `fb->width` is `size_t`, so
     `cx - fb->width / 2` was evaluated UNSIGNED and wrapped whenever the face
     sat left of centre. `setGaze()` clamped the result to +1.0, so the eyes
     snapped hard right instead of following. Present since the port. The tell
     was `gaze_y / gaze_x` being exactly 4/3 — the frame's aspect ratio — with a
     shared numerator of 4294967296.
  2. **The direction was inverted.** A camera records the person opposite
     mirrored: step right, appear left. Whether the camera in the head is *also*
     physically mirrored was never established, because `CAM_VFLIP`/`CAM_HMIRROR`
     were chosen for UPRIGHT faces and a left-right mirror does not show up in
     that test. Now `EYE_GAZE_SIGN_X`, determined on hardware, not derived.
  3. **The travel was two pixels.** `gaze_x` is normalised so that ±1 means "face
     at the very edge of frame" — where nobody stands. Measured with someone
     directly in front: ±0.34. Against 8 px of travel on a 160 px panel that is
     invisible. Now gain 2.5 and 18 px travel.

  Each of these alone would have looked like "tracking is broken"; together they
  masked each other. Fixing only the overflow still gave a 2 px twitch in the
  wrong direction.

* **`setExpression()`/`setGaze()` marking the frame dirty unconditionally**
  defeated the skip in `render()` entirely. `updateState()` calls both every loop
  iteration, almost always with an unchanged value, so every single iteration
  rebuilt both 160×160 frames — measured 2026-08-28 at 3 redraws per 3
  iterations while idle, pinning the loop at 4.4 Hz. Gating on a real change is
  safe because `render()` re-checks the visible state itself.

* **`fillCircle()` was drawing a quarter of every circle.** It walked one
  Bresenham octant and filled only the columns between `cx±r` and `cx±r/√2`, so
  every circle rendered as two crescents flanking a one-pixel centre line. This
  shipped unnoticed because the eyes had never actually been visible before.
  Replaced with a plain scanline fill — at r ≤ 80 the cost of doing it the
  obvious way is irrelevant.
* **`SLEEPY` was squashed twice**, once by its shape row and again by a
  hard-coded lid override in `currentOpenness()`. The override is gone.
* **`main.cpp` kept a second, hand-maintained name array** (`exprNames[]`)
  indexed by the enum. Every new expression would have shifted it and made
  telemetry report the wrong name. This is why names now come from one table.
* **"One source of truth in the firmware is enough."** Removing `exprNames[]`
  fixed the firmware and left two *more* copies on the Orange Pi, which then drifted
  in exactly the way the firmware fix had prevented. The lesson generalises: a
  vocabulary shared across a process boundary needs generation or a test, and
  "it is documented as a mirror" is not either of those. `NAMES[]` even carried
  a comment saying the Orange Pi mirrors lived in `web_ui.py` and `config.yaml` — the
  duplication was known, written down, and still drifted.
* **`Eyes::markDirty()` was public API nobody called.** Documented in
  `AGENTS.md` as the way to force a redraw "when state changes by some other
  route"; no such route existed. Removed 2026-08-27.
* **"The blink is time-based, so it looks the same at any frame rate."** It
  had the right duration and was still barely visible (owner, 2026-11-10: no
  auto-blink seen; "not every click gives a full blink"). Two reasons, both
  arithmetic from the code: the lids closed over `EYE_R` (65 px) while the
  neutral eye is 40 px high, so they touched it only below ~60 % openness —
  more than half of every blink drew nothing visible; and "fully closed" lasted
  exactly one `BLINK_TICK_MS` (25 ms), so any frame slower than that jumped from
  nearly-closed straight to reopening. Fixed in `lib/Eyes` the same day; the
  visual result is the owner's to judge, there is no measurement of it.

## Acceptance

1. `python3 tools/preview_eyes.py && open /tmp/eyes.html` — the shapes render and
   match the reference sheet.
2. Send each name from `NAMES[]` as an `expression` command; telemetry's `eye`
   field echoes the same name back.
3. A build with a deliberately mismatched table fails at compile time
   (`static_assert` against `EyeExpression::_COUNT`).
4. `cd orangepi-brain && python3 tools/gen_expressions.py --check` exits 0. Adding a
   name to `NAMES[]` without regenerating must fail this and two tests in
   `tests/test_expressions.py` — verified by doing exactly that.

## Open

* Blink smoothness was bounded by frame time, and the "~61 ms per eye" figure
  quoted here was arithmetic, not a measurement — it is 149.9 ms for both eyes.
  **Both suggested fixes have since been tested**: redrawing only the changed
  rows is implemented and works (SPEC-003); raising `LCD_SPI_FREQ` does nothing
  at all and must not be tried again.

* **Blink cadence is now 2.5–6.5 s** (`BLINK_GAP_MIN_MS`/`_JITTER_MS`), up from
  0.7–2.5 s. The old rate was roughly twice a human's and read as nervous on the
  assembled head. It is also the main driver of redraws, so it is a rendering
  cost as much as an aesthetic choice.

* **Idle gaze, drowsiness and the lost-face look are unjudged live** (decisions above):
  saccade sizes, the 150 ms lead, the blink share, the 5 / 15 min drowsiness timing, the droop
  depth and the 15° look are first guesses.

* **Gaze is unsmoothed.** The eyes follow the raw per-frame face position with no
  deadband and no filtering. That was harmless while detection was sporadic; at
  the 100 % hit rate now achieved (SPEC-009) it is likely to look twitchy.
  Adafruit's MEMENTO shoulder robot — a working face-tracking robot — uses a
  centre deadzone, a 2 px hysteresis and a proportional step of 0.4 rather than
  jumping to the target. Worth copying for both the eyes and the head servo.
