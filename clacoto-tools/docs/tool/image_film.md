# image_film — a film from frames: what changed and a GIF in order

> A film keeps only the frames that changed: the same test filters idle screenshots, a GIF shows the rest in order.

Search: make a gif from screenshots, compare frames perceptually, filter unchanged frames, film from a browser scenario

A scenario in a browser makes dozens of steps, and half of them change nothing on screen
— pauses, reads, computations. A shot after each gives a reel where
identical frames run in batches: watching it is useless, storing is expensive.

```python
from clacoto_tools.image_.image_film import image_film_same, image_film_gif

if not image_film_same(previous, shot):      # something changed
    film.append(shot)

image_film_gif(film, 'run.gif', ms=900)
```

A live measurement: a checkout scenario — **39 steps, 12 frames** in the film.
The other 27 changed nothing.

## 1. Purpose

Keep only changed frames and turn them into an ordered GIF.

## 2. Commands

```python
from clacoto_tools.image_.image_film import image_film_same, image_film_gif
```

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.image_film frame1.png frame2.png --out run.gif --ms 900
```

The CLI drops identical consecutive frames unless `--all` is given, and exits 1 when fewer
than two frames remain.

## 3. How it works

A scenario in a browser makes dozens of steps, and half of them change nothing on screen
— pauses, reads, computations. A shot after each gives a reel where
identical frames run in batches: watching it is useless, storing is expensive.
```python
from clacoto_tools.image_.image_film import image_film_same, image_film_gif
if not image_film_same(previous, shot):      # something changed
    film.append(shot)
image_film_gif(film, 'run.gif', ms=900)
```
A live measurement: a checkout scenario — **39 steps, 12 frames** in the film.
The other 27 changed nothing.

### 3.1 ⚠⚠ The comparison is perceptual, not byte-wise

Two shots of a motionless page are **not equal by bytes**: JPEG is reassembled
each time, and into the frame get a blinking cursor, a loaded-later font, an
animation shifted by a pixel. A byte comparison will declare every frame a change, and
the film will stop differing from a "shoot everything" reel.

What is compared is the **dHash** of downscaled frames: the sign of the brightness
drop between neighboring points. It does not notice an overall brightening and compression
noise, but catches any repaint — an appeared block, a filled field, an expanded step.

⚠ The `IMAGE_FILM_TOLERANCE` threshold is in bits. Zero would catch font
trembling, a large value would eat real changes like one filled
line.

### 3.2 ⚠⚠ Pillow, not OpenCV

`image_unique` counts the same hashes more precisely and in three ways, but drags `cv2` —
tens of megabytes into the image for one question "are two frames equal". Here
Pillow suffices, which is in the layer anyway.

### 3.3 The film's size

| What | Value | Why |
|-----|----------|--------|
| frame width | 600 | the original 1280 give a GIF of tens of megabytes |
| height ceiling | 0 — **do not cut** | a cropped frame answers half the question |
| colors in the palette | 128 | 878 KB against 3505 with an indistinguishable picture |
| a frame holds | 900 ms | this is analysis, not cinema: each frame is read |
| the last frame | 2500 ms | it holds the outcome, and the film must not run off to the start |

#### 3.3.1 ⚠⚠ The height is not cut — it is leveled

Cropping by height twice seemed reasonable ("a full page in three screens is unreadable")
and twice turned out wrong: the film is watched **to figure the work
out**, and on a cropped frame the shapes are visible and the buttons, the outcomes and
what it all ended with are not. Readability is cured by width — the frame shrinks
whole, and the page's proportions are kept.

But frames of one run are **of different heights**: a block expanded — the page grew,
and a product card is twice longer than the checkout form. GIF lays frames of different sizes
over each other, and the short one shows with a tail of the previous. Therefore all
frames are brought to a common canvas:

- the canvas is by the **median** of heights, not by the maximum. By the maximum a single
  long frame stretches the film, and the rest's half is white field
  (measured: 2376 against 1100);
- a frame **taller** than the canvas shrinks whole and centers — it is not cropped;
- a frame **shorter** is extended with a white field from below: that is where the page's footer
  is, and the field reads as its continuation.

⚠ The palette is computed AFTER leveling. Otherwise the frames have different color sets, and
Pillow applies the first frame's palette to the film — the rest drift.

### 3.4 The splash and the step number

A looped GIF reads wrongly: the frames run in a circle, and a person almost always
lands in the middle — sees a filled form, takes it for the start of the work, and takes
the first steps for its continuation. Therefore the first frame is a **splash**:
a dark frame of the same size with "Start…" in the middle. The circle is broken,
the start place is visible without squinting.

Over each frame — **a thin dark band across the full width** with the step
number in white centered (`labels`). The band's height is 4% of the frame's width, the type
size — 72% of its height: the text fills the band almost wholly, but descenders ("g", "p")
are not cut.

| What | Value | Why |
|-----|----------|--------|
| the splash holds | 1500 ms | it is read, not skimmed |
| the splash text's y position | at most 360 points from the top | otherwise it will not land in the list's thumbnail |
| the band's height | 4% of width | in shares: the film is assembled both at 600 and at 1280 |
| the caption's size | 72% of the band | flush — descenders would be cut |

⚠⚠ The band **overlays** the frame, not is added on top. An added one
would change the height, and it is common to all frames and already computed by the median:
one would have to recount, and the splash would diverge from the frames by the band's
thickness. We give up the top couple dozen points — there is the site header there, identical on all
frames.

⚠⚠ The splash text does not drop below `IMAGE_FILM_TITLE_Y_MAX`. A frame of a full
page is sometimes two to three thousand points, and "in the center" — that is twelve hundred
from the top; in a list the film is shown by a thumbnail cropped at the top, and text in
the geometric center does not land in it at all. A short frame gets an honest
middle.

⚠ **The step number is not the frame number.** A frame is taken only when a step
changed something: the third frame is usually the seventh step. The captions come as a list from
the one who shot (`labels`); without them the frames are captioned by their own order
("Step 3"). In a segmented run only the driver knows the numbers — the container
was given one step, and at its place it is always the first.

⚠ The splash **does not count as a frame**: `frames` in the answer — how many were shot, not
how many pictures are in the file. Otherwise the frame count of the film and of the run would
diverge by one.

⚠ The font is picked by `image_font_pick` (`tool/image_font_pick.md`). No Cyrillic-capable one — the splash
is written in Latin, the band is not drawn at all: a row of empty rectangles
looks like a breakage, not a caption.

## 4. Known problems

1. **Byte comparison** — every frame "changed", the film is useless
2. **The frames' original size** — the GIF opens neither in a carousel nor in an email
3. **A film of one frame** — that is just a frame; the function honestly refuses
4. **Cropping by height** — shapes are visible, buttons and outcomes are not (see above)
5. **A canvas by the maximum** — half the film is white field because of one long frame
6. **A viewport shot instead of `full_page`** — a second crop, already at the one who
   shoots: in `browser_scenario_run` the frame is taken with `full_page=True`, and fixing
   one crop while leaving the second means fixing nothing
7. **Captioning by frame number instead of step number** — "Step 3" on the twenty-third
   step; the numbers are brought by the one who shot
8. **Splash text at the geometric center of a long frame** — in the list's thumbnail
   it is not visible, the tile looks empty
9. **A band added on top of the frame** — the height slides off, the splash diverges
   from the frames; it is overlaid
10. **Text on a picture with Pillow's built-in font** — the Cyrillic line turns into
    tofu boxes; the finished frame is the first place that shows it

<!-- docs_lint:synced — written by docs_lint, do not edit
page          705c1f30
image_film    0c563677
-->
