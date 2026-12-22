# Image Tone — the frame's per-row tint: profile and the "band" verdict

> Does the tone drift across the frame as a step or smoothly? `image_tone_rows` counts per
> row the median of the channel difference over bright pixels, `image_tone_band`
> answers with one number: where the step is and how big. Modes and window means smear the
> band — here the profile is per row. On a gradient page the delta is taken
> in one line (`image_tone_row_delta`), and the glass's translucency is decided
> by the contract `delta = a·(F − bg)` (`image_tone_glass_*`).

Search: per row tint of a frame, tone band verdict, measure channel profile rows, glass translucency delta

<!-- pattern_lint: allow cyrillic — the quoted app label is a literal product name -->

## 1. Purpose

Measure a frame's per-row tint and decide whether it forms a band.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_tone band slide.webp --rect 120,1550,970,1616 --min-luma 90
python3 -m clacoto_tools.image_.image_tone rows a.webp --rect 120,1620,970,1980   # profile for comparison
```

## 3. How it works

### 3.1 Interface

```python
image_tone_rows(path, rect=None, chan='g-b', min_luma=150, step=7)
# -> {'file', 'chan', 'rect', 'rows': [(y, median | None)], 'count'}

image_tone_band(path, rect=None, chan='g-b', min_luma=150, step=7, min_jump=6)
# -> {'band': bool, 'band_y': the first row of the new tone, 'jump': signed,
#     'before', 'after', 'max_jump'}

image_tone_row_delta(path, y, bg, card, height=1)
# -> {'file', 'y', 'height', 'bg', 'card', 'bg_rgb', 'card_rgb', 'delta'}

image_tone_edge(path, y, x, w=3, probe=None, height=1)
# -> {'file', 'y', 'x', 'w', 'before_rgb', 'edge_rgb', 'after_rgb', 'delta'}

image_tone_glass_contract(bg, fill, alpha)     # -> {'bg', 'fill', 'alpha', 'share', 'delta'}
image_tone_glass_solve(bg, delta, alpha)       # -> {'fill', 'clipped', 'delta_check'}
image_tone_glass_verify(path, y, bg, card, fill, alpha, tol=1.0, height=1)
# -> {'measured', 'expected', 'residual', 'ok'}
```

`chan` — a channel difference: `g-b` (yellowness/blueness), `r-b`, `r-g`. Into the median
of the row enter only pixels with `min(r,g,b) >= min_luma` — text, shadows and
outlines do not shift the background's tone; a row without bright pixels gives `None`.

```bash
python3 -m clacoto_tools.image_.image_tone band slide.webp --rect 120,1550,970,1616 --min-luma 90
python3 -m clacoto_tools.image_.image_tone rows a.webp --rect 120,1620,970,1980   # profile for comparison
python3 -m clacoto_tools.image_.image_tone delta shot.png --y 942 --bg 60,84 --card 120,160
python3 -m clacoto_tools.image_.image_tone edge shot.png --y 942 --x 86 --w 3 --probe 120,160
python3 -m clacoto_tools.image_.image_tone glass --bg 190,190,190 --fill 190,218,190,69      # contract
python3 -m clacoto_tools.image_.image_tone glass --bg 190,190,190 --fill 0,0,0,12 --delta=-7,-7,-7  # solve the inverse
python3 -m clacoto_tools.image_.image_tone glass shot.png --y 942 --bg 60,84 --card 120,160 --fill 190,218,190,69  # verification
```

### 3.2 The delta in one line and the glass contract

The mean "card minus background" taken over **different rows** lies by 5–10
units: the page's background is laid with a vertical gradient, and the windows fall on
different heights. `image_tone_row_delta` takes the background from the side and the card from one
row `y` (a band of `height` rows) — this is the only honest metric of
a glass card on a gradient page. `image_tone_edge` measures the contour the same
way: three zones of `w` pixels before/on/after the border `x`; with `probe`
the delta is counted against a remote field zone (the rim against its own panel), without
it — against "after".

The glass contract (`tool/image_glass.md`): a translucent fill `F` with alpha
`alpha` (0..255, as in webp) over a background `bg` gives
`delta = (alpha/255)·(F − bg)`. Hence three functions:

- `contract(bg, fill, alpha)` — the direct task: which delta will come out;
- `solve(bg, delta, alpha)` — the inverse: which fill to take for the measured
  delta; whether it fits — `clipped` will tell (`('r','g','b')` per channels that stepped
  past 0..255) and `delta_check` — the actual delta of the solved fill;
- `verify(path, y, bg, card, fill, alpha, tol)` — a live measurement of the clone: `bg` and
  `card` windows of one row, the expected delta is counted from the **measured**
  background of this very shot, `ok` — if the maximum `residual` is within `tol`
  (default 1.0; ±0.5 — a dense check of manual work).

Alpha calibration on live glass goes by a ladder: the darker the outline needed at a
small alpha, the larger the darkening — on the «Дії» pack the rim −29 came out at
α=70, −21 at α=40 and −7.2 at α=12 (2 px), and the choice of α is also a compromise
with the readability of the glyphs under it.

### 3.3 A band is a step; drift is measured by the profile

`band` finds the maximum jump between neighboring rows and is silent on a
slow drift — that is the intent: the wallpaper's gradient is normal. A yellow patch
that landed on one place gives a step and is called a band. If the tone
crawls away gradually (the profile goes −9, −5, 0, +4), the verdict "even" is honest, and
one must measure the profile's **level** and compare the frames with each other: two `rows` calls
on one window at "before" and "after" (or at two slides of one pack) read
row into row.

## 4. Known problems

1. **A screenshot from a phone is darker than the same frame baked into webp** —
   comparing absolute RGB is pointless, one compares the channel difference
   (`g-b`) and its profile: on tone this barely tells, on brightness — by
   tens of units.
2. **Transparency bakes as black** — `convert('RGB')` kills alpha to zero: on
   slides with a transparent underlay, behind the card is not to be entered for a card,
   measure only inside the card (or by a shot of the screen where the background is live).
3. **min_luma=150 does not see translucent glass** — the card's dark areas
   the threshold rejects entirely, rows give `None`; for glass zones the threshold
   is lowered (on the glass of the same pack the working order is 90).
4. **A single-row `band` does not fix what `rows` cures** — there is no step,
   there is drift; do not lower `min_jump` to noise, but compare the profiles of two frames.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          dd537023
image_tone    4014c5bd
-->
