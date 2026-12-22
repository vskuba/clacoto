# Editing screenshot frames: erasing baked-in text, two-dimensional clearing with glass, filling a window, blurring PII windows, a stroke into alpha

> A screenshot that becomes the underlay of a clone must be cleanable: dark
> text is erased as a continuation of the background (`image_fix_erase`), a glass window
> is wiped with a two-dimensional continuation of all sides with grain
> (`image_fix_inpaint`), a window with a known tone is filled with a flat color with
> a corner arc (`image_fix_fill`), a PII window is hidden under frosted glass
> keeping the layout (`image_fix_blur`), a handwritten stroke is cut into a PNG
> with alpha (`image_fix_strokes`). The frame's alpha passes through any edit
> untouched.
> The tool is `clacoto_tools/image_` (module `image_fix`), CLI:
> `python3 -m clacoto_tools.image_.image_fix`. Measurements before and after the edit — `tool/image_scan.md`.

## 1. Erasing: `image_fix_erase`

`image_fix_erase(path, out, boxes, edge=6, axis='h', quality=92)` wipes
rectangles (PIL convention: `x1`, `y1` exclusive) with "continued
background" content. A window's line is filled with linear interpolation between the **medians**
of narrow edge bands on the left and right, with `axis='v'` — from above and below.

Why so, and not "paint over with the window's mean":

- **a flat patch is visible** — the background of pages and cards has a slow
  gradient, a patch of the mean tone darkens toward the window's light edge;
- **the median, not the mean** — a neighboring text's typo can get into the edge
  band (the window is placed flush), the mean would drag it into the dark,
  a six-pixel band's median will survive it;
- **the line's anchors are the bands' midpoints**, not the window's borders: the median answers for
  the level in the band's center, otherwise the value at the window's edge is shifted by `edge/2`
  px against the background and the seam reads.

`axis` is chosen by the direction of the background's own gradient and the window's shape:
a text line in a wide card — `h`, a tall narrow field (a table column,
the right edge) — `v`. A window at the frame's edge is wiped with the flat level of the single
donor band; a window without both bands (the whole frame) — `ValueError`, a continuation
of the background does not exist.

The save format is by `out`'s extension; for webp/jpeg `quality` applies
(92 — indistinguishable from the source of an interface screenshot).

**Alpha passes straight through.** Any mode with transparency — RGBA, LA, P with
`tRNS` — is preserved: the edit lives in RGB, the alpha comes back untouched, at
the output the frame becomes RGBA. Earlier the alpha splice knew only RGBA, and an LA/P
frame came out RGB with lost transparency — a darkened frosted underlay
where there was a gap.

## 2. Two-dimensional clearing with glass: `image_fix_inpaint`

`image_fix_inpaint(path, out, boxes, edge=6, sigma=2.8, quality=92)` wipes a window
not line by line but by a plane: from each of the four sides — a scalar level
(the median) from a donor band of `edge` width, the corners — from diagonal squares
of the same size; the interior is filled with Coons' patch — a bilinear blend of
the sides minus the corners (the sides already contain the corners, without subtraction the window's
corners are double). `erase` continues the background along the line, `inpaint` — across the whole
plane: a window taller than a line, a diagonal gradient, a glass card where
the background lightens both wider and taller.

- **scalar medians, not line-by-line interpolation** — on a gradient background
  the line-by-line variant would need bands per line, and neighboring text
  lines would poison them; the median of the whole band survives them;
- **grain σ** — an area cleared by interpolation is smoother than the screenshot's background
  (the latter carries lossy-coding noise), and a smoothed rectangle is read by the
  eye; Gaussian noise σ=2.8 (measured on glass cards of a government service app)
  makes the patch indistinguishable. The noise lands on RGB, the alpha — untouched;
- **the seed is hardcoded (0)** — the same input gives byte-identically the same output, a rebuild
  of the webp is reproducible;
- a side's donor at the frame's edge is absent — the mean of what is available is
  substituted; a window over the whole frame — `ValueError`, a continuation of the background does not exist.

The patch is exact in systematicity (verified on an oblique plane: the mean displacement
is zero), the maximum deviation — at the corners of a steep gradient; on gentle
glass underlays it does not read. The choice rule: one text line on a
flat or vertically-gradient background — `erase` (simpler, one dimension),
a window in the middle of a plane, glass, a diagonal gradient — `inpaint`.

## 3. Flat fill: `image_fix_fill`

`image_fix_fill(path, out, boxes, color, radius=0, feather=2.0, quality=92)`
paints windows with a solid measured `color` (`'#rrggbb'` or a 0-255 triple).
The mean between `erase` and "paint by eye": when the window's tone is known more precisely
than `erase`'s edge donors, interpolation only adds noise to the right color.
Typical cases — a photograph slot of the underlay's color, a form field's stub,
filling a freed window before laying a live element on top.

- **the radius is an arc, not a beauty argument**: a window on a rounded card without
  `radius` gives a white halo along the corners outward and a strip of color underneath; an arc
  taken from the window's measurement coincides with CSS `border-radius`;
- **the mask is a signed distance** to the rounded rectangle
  (`image_layout.image_layout_alpha` — one SDF implementation per package), the edge
  blurred by `feather` px: exactly enough to hide the ±1 px edge shift
  from lossy compression without spawning a noticeable stretch;
- the source's alpha passes the same way as in `erase`.

After filling the window is controlled by the same measurement that found it: `image_scan
windows` ("empty") or `image_scan bbox --tone '#rrggbb'` (the filled extent
matched the window).

## 4. Frosted glass: `image_fix_blur`

`image_fix_blur(path, out, boxes, radius=9, quality=92)` blurs windows with
a Gaussian. A screenshot of a back office is evidence, and evidence with
open emails and client cards facing outside is not handed over; a black plate
hides the very fact ("something was here"), a blot keeps the value's length and place:
it is visible that the header holds the operator's address, unreadable. Therefore
for frames going outside — `blur`, for removing content — `erase`/`fill`.

- **σ=9** digests 11-px email text into unreadable strokes at
  scale 1:1; for 6-px table font 6 suffices, for a large heading —
  more than 14;
- **the window is blurred together with neighboring pixels**: a belt of 3σ
  reaches the window under the hood (the edit does not go outside), a letter flush to the edge does not stay
  readable; a reserve of ~1.5σ remains cosmetic — without it a light halo
  is noticeable along the window's edge; the check is the same — `image_scan windows` must
  declare the window "empty";
- the source's alpha passes the same way as in `erase`.

## 5. A stroke into alpha: `image_fix_strokes`

`image_fix_strokes(path, out, box, hi=150, span=120, color=(0,0,0))` — a photo
of a pen signature/stamp on light paper → RGBA where

```
alpha = (hi − lum) · 255 / span, lum = (R+G+B)/3, clamps 0..255
```

Lighter than `hi` — fully transparent, `span` brightness units to black — the whole
alpha range. The edge's antialiasing turns into smooth alpha by the same
formula — no manual keying needed. The thresholds are fitted on a real signature:
a pen stroke lum 60–110 on paper lum 210+; at 150/120 the paper goes to zero,
the stroke — to 85–255.

CSS lays the resulting PNG over a clean underlay: the signature no longer carries
the gray frame of the cut-out rectangle.

## 6. The pair with `image_scan`: the edit cycle

An edit is always checked by the same measurement with which the defect was found:

```bash
python3 -m clacoto_tools.image_.image_fix erase card.png --out card_clean.webp \
    --box 591,150,1000,210 --box 560,1410,1050,1600
python3 -m clacoto_tools.image_.image_scan windows card_clean.webp \
    --window title=591,150,1000,210 --window name=560,1410,1050,1600
# both windows "empty" — the text is erased, the underlay intact
```

## CLI

```bash
python3 -m clacoto_tools.image_.image_fix erase shot.png --out clean.webp \
    --box 40,60,260,90 [--box ...] [--edge 6] [--axis h|v] [--quality 92]
python3 -m clacoto_tools.image_.image_fix inpaint card.webp --out clean.webp \
    --box 128,681,556,811 [--box ...] [--edge 6] [--sigma 2.8] [--quality 92]
python3 -m clacoto_tools.image_.image_fix fill shot.png --out slot.webp \
    --box 135,584,520,1104 --color '#f7f7f7' [--radius 36] [--feather 2]
python3 -m clacoto_tools.image_.image_fix blur shot.png --out shot.png \
    --box 1180,8,1420,26 [--box ...] [--blur-radius 9]
python3 -m clacoto_tools.image_.image_fix strokes photo.png --out sign.png \
    --box 40,60,260,90 [--hi 150] [--span 120]
```

## Rakes

1. **They erase on the live source** — edit a copy: `erase` always writes to
   `out`, but a caller with `out == path` loses the original without return.
2. **A window flush against other text** — the edge band grabs neighboring
   glyphs: the median holds, but with `edge` more slack the patch's tone will drift.
   Between the window and foreign text a gap ≥ `edge` must remain.
3. **`axis` against the gradient** — with `h` across a vertical gradient
   the window's lines get only their own band's level: the top and bottom of a tall
   window will drift apart in tone. A tall window — `v`.
4. **A dark background** — the stroke formula is designed for a light underlay: on a dark
   photo everything becomes opaque. The inverted case (a light stroke on
   dark) is not done by this function — there alpha grows with brightness.
5. **webp q92 after erase — already second-generation lossy** — if there are many
   edits, keep the master in PNG and convert to webp once at the finish.
6. **`fill` with a color "by eye" instead of a measurement** — a flat tone that took its tone from
   a neighboring pixel shows as a blot on a gradient underlay; take `color` from
   the same window by modal median (`image_measure`) as what you are filling. A radius
   off the corner's shape (`radius` not from the window but "by eye") gives either a cut
   or an invisible but readable step.
7. **σ by the background, not by default** — grain σ=2.8 is fitted for glass
   cards from a screenshot; on a vector-flat background (an interface PNG without
   lossy noise) the same grain reads as dirt — there `sigma=0`.
8. **`inpaint` does not fix the donors** — the patch continues what is in the bands along
   the window's edges: if foreign graphics (a frame, a
   shadow, a neighboring glyph) get into the donor band, its median will smear along the patch's edge; the gap to
   the foreign thing — the same `edge` as in `erase`.
9. **`blur` without neighboring pixels does not blur** — a Gaussian let over an
   isolated crop stretches its edge, and a solid window stays
   solid; therefore the window under the hood grows a belt of 3σ and is blurred with the
   background. A window "flush to letters" is now unreadable too; the control —
   `image_scan windows` declares the window "empty".