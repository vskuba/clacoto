# Scroll frames and animation — delta, canvas, drift, shift, montage

> The shift between frames of one scroll is searched by high-pass profiles of rows
> (`image_frames_delta`), the canvas is glued with a crossfade and a choice
> of the later frame (`image_frames_stitch`), the fact of animation — by a signed shift over
> bands (`image_frames_drift`), the speed of a ticker — by correlation
> of the band's column profiles (`image_frames_shift`), a visual check of a dozen
> crops — by a montage (`image_frames_grid`).
> The tool is `clacoto_tools/image_` (module `image_frames`), CLI:
> `python3 -m clacoto_tools.image_.image_frames`. Driving the phone itself —
> `tool/adb_control.md`, a frame series with timestamps — `tool/adb_device.md`
> (`adb_burst`).

Search: stitch scrolling screenshots, compare frames of a scroll, detect animation in frames, shift between frames, montage of crops

<!-- pattern_lint: allow cyrillic — the quoted system toast label is a literal UI string -->

## 1. Purpose

Measure frame delta, stitch a canvas, detect drift and shift, and build a montage.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_frames`. Driving the phone itself —
python3 -m clacoto_tools.image_.image_frames delta shot1.png shot2.png
```

## 3. How it works

### 3.1 Scroll delta: high-pass, because the background is pinned to the screen

`image_frames_delta(a, b)` returns by how many rows frame `b`'s content
moved relative to `a`. Compared are the brightness profiles of rows minus their
moving average (window 151): the gradient background is glued to the screen and differs
between frames, while the content on the right delta coincides — a direct comparison
of profiles slides off onto the gradient.

- **The comparison band — from 1/6 of the height.** Above lies the sticking header:
  it does not travel with the content and drags the minimum toward a zero delta.
- **Search in two beats:** roughly with step 4, then one by one ±6 around the best —
  on a full-screen frame a full per-pixel sweep adds nothing,
  and costs hundreds of times more.

### 3.2 Canvas: append the delta, disputed parts — from the later frame

`image_frames_stitch(paths, out, crop, start_row, blend, prefer_last)` —
from a series of shots of one scroll into one canvas; from each frame a
`crop` window is cut off (status/tab panels do not enter the canvas), only the last `dy` rows
of the next frame are appended.

- **The seam — slanted alpha over `blend` rows** (default 12): the content's rows
  on the overlap coincide anyway, and the step of the background's gradient stretches
  from one row to twelve and leaves the screen.
- **Do not increase `blend` "for smoothness" when content reorganized
  between the frames.** An app may reshuffle its promo tiles between
  shots — a long crossfade on different tiles gives text doubling;
  a short seam lands in the gap between rows and stays a barely noticeable
  change of the wallpaper's tint.
- **`prefer_last` — against toasts.** A system toast ("Помилка з'єднання")
  hangs over the content and hides rows under itself; the next shot
  shows the same rows clean — the overlap is taken from the later frame.
  But only below `start_row`: rows above the sticking header in the later
  frame are the header itself, not content that moved away.

### 3.3 Drift: whether the frame animates and where it drifts

`image_frames_drift(a, b, bands)` returns per band a **signed**
mean channel displacement (b − a), the mean |Δ| and the maximum. This is not a verdict
"the tone matched" (`image_diff_zones` from `tool/image_tooling.md`) — this is direction and
magnitude: "the background goes blue, the card stands still".

- **Check a live background with two frames without a reload.** A shot through
  `adb_cdp capture` will navigate to the page and reset the CSS animation's
  phase — two "different" frames will turn out one state. The phase delta is caught with a bare
  `screencap` at an interval. The reference check: the wallpaper over 8 s — |Δ| ~30 with
  a sign per channel, the card's glass — exactly 0.0; any nonzero drift
  of a "static" layer means it moved together with the page.
- **Set bands by the markup's meaning**, do not take the whole frame: the mean over
  the whole frame averages "the top lightens" and "the bottom blues" almost to zero.

### 3.4 Shift: by how many pixels the band's content moved

`image_frames_shift(a, b, band, search, dt)` — the shift of a band's content
(a ticker, a carousel) by columns: `dx`/`dy` in pixels, correlation and, with
a passed `dt`, speed px/s. Counted by **profiles** (the sum of brightness of the band's
columns/rows), not by pixels: text moves subpixel and each
frame is redrawn with new AA — a pixel correlation of thin text over
a colored gradient on a live ticker did not distinguish shifts (correlation ~0.37 at
the correct 175 px), the profile's peak is sharp and does not lie (0.91–1.00).

- **The band — by the markup, not a third of the frame**: static content around
  dilutes the profile.
- **`dt` — from the frames' timestamps, not from "interval × number"**: `screencap` itself
  costs up to a second, serial timestamps are written by `adb_burst_capture`.
- **Speed — as a chain of pairs and `sum(dx)/sum(Δt)`**: a short pair
  lands in a hung `screencap` (the same byte buffer → honest `dx=0`,
  correlation 1.00 with content standing still — do not mistake for rest), a single pair
  at a long step gives aliasing. On a live ticker 11 pairs of ~1.9 s converged to
  a mean 83.7 px/s; the very first pair "by eye" from a hung series lied threefold.
- **Correlation < 0.7** — the shift did not fit into `--search` or it is an aliasing peak.

### 3.5 Montage: ten crops with one glance

`image_frames_grid(items, out, cols, scale, pad, labels, tile_width)` — tiles
(a frame or its box) into one picture with a dark underlay between them: the seam between
different frames must not look like a continuation of the picture. That is how dot
lines from all pages, slides' bottoms, rows of cards read — with the eyes ten separate
files cannot be compared, but one glance at a montage — it can.

`labels` — captions in the tiles' order, over the top-left corner.

⚠⚠ **`tile_width` — when the sources are of different resolution.** A common `scale`
then compares not the subject but the magnification: a 220 px window from a 2048 frame covers
a twice-smaller piece of a face than the same 220 px from a 1024 frame, and the skin "looks
finer-grained" simply because it is closer. `tile_width` levels EACH tile
with its own multiplier — take the same share of the subject in `box`, and then the eye
compares the subject, not the resolution. Given together with `scale` — overrides it.

⚠ Cyrillic captions require a font in the system (`image_font`, see
`tool/image_tooling.md`). In a thin container it may be absent — there Cyrillic
turns into squares, while Latin will read.

### 3.6 Cycle: within what period the frame returns to the first

`image_frames_cycle(paths, interval=None, tol=2.0, rect=None)` — a series of frames
shot at an equal step; the period — the first frame after the zero one whose mean over
channels matched the zero one within the `tol` tolerance: the wallpaper's "breathing", a webp loop, a
screen's return after a toast. Returns `period_frames` (and `period_s` if
the `interval` step is given) plus the series of per-frame means — it is visible by eye.

The mean over the whole window instead of pixel-by-pixel comparison — a deliberate compromise:
a frame returned to the start matches in the mean too, and the mean does not go
mad from the compression noise of live screenshots. Hence two honest edge cases:

- `period_frames == 1` — neighboring frames are already equal: the screen stands still or the sampling
  step is finer than the animation's move (between two shots the motion is not visible —
  the period is indistinguishable from the step);
- `period_frames is None` — within this series no repeat came, the period is longer
  than the series; this is not "there is no cycle". Increase the series or decrease `tol`.

`rect` cuts out moving overlays (the clock in the status bar, a counter, a loading
spinner) — they spoil the mean and hide the background's actual return; the window is taken
by a motionless zone of the content.

### 3.7 CLI

```bash
python3 -m clacoto_tools.image_.image_frames delta shot1.png shot2.png
python3 -m clacoto_tools.image_.image_frames stitch a.jpg b.jpg c.jpg --out tall.jpg \
    --crop 91,2077 --start-row 180 --prefer-last
python3 -m clacoto_tools.image_.image_frames drift t0.png t8.png \
    --band 'wallpaper:0,100,1080,330' --band 'glass:100,420,980,1620'
python3 -m clacoto_tools.image_.image_frames shift tick0.png tick3.png \
    --band 86,1297,992,1362 --dt 2.9          # speed: dx / dt
python3 -m clacoto_tools.image_.image_frames grid doc.jpg@0,2077,1080,2400 doc2.jpg@0,2077,1080,2400 \
    --out bottoms.png --cols 3 --scale 0.4
python3 -m clacoto_tools.image_.image_frames cycle f0.png f1.png f2.png f3.png f4.png \
    --interval 3.57 --rect 0,420,1080,1620     # the cycle's period over a series, seconds
```

## 4. Known problems

1. **The comparison is perceptual, not byte-wise.** A re-encoded frame still reads as the same.
2. **A pinned background hides scroll delta.** The high-pass is what separates the moving content.
3. **A canvas appends the delta**, but disputed parts come from the later frame.
4. **A cycle needs the first frame as the reference**; a later start gives another period.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          cd8f1e4d
image_frames  170954a7  unverified
-->
