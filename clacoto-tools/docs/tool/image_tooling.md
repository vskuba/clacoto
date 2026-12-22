# Picture tone — measure background brightness and level a pack by a reference

> A picture's underlay brightness is measured by the color mode in a window (`image_measure`) and
> fitted to a reference with piecewise-linear levels (`image_match`). The tool is
> `clacoto_tools/image_` (Pillow), CLI `python3 -m clacoto_tools.image_.image_`.

Search: measure background brightness of a frame, match tone to a reference, audit a measurement window, seam check on a live screen, transfer tone between frames, hotspots in frame shares

## 1. Purpose

Measure the background of a frame, fit a pack to a reference tone, and check the measurement and
the seam without relying on the eye. The page covers the arithmetic and the silent failures of
those measurements.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_ measure page.png --box 0.55,0.015,0.95,0.06
python3 -m clacoto_tools.image_.image_ match a.png b.jpg --target ref.jpg --backup orig/ --box 0.55,0.015,0.95,0.06
python3 -m clacoto_tools.image_.image_ seam shot.png --pos 908 --best
python3 -m clacoto_tools.image_.image_ audit card.png
```

`--target` is a reference file (its background brightness is taken) or a number 0–255; `--out` is a
directory, otherwise the file is edited in place. The output is per line:
`was → became (target, written|already within tolerance) → file`.

## 3. How it works

### 3.1 Measurement: the background is a mode, not a mean

`image_measure(path, box)` returns the color mode (the most frequent paint), its Rec.601 brightness
and the mean over the window. The mean lies: white cards and dark text drag it away from the
underlay. The mode looks for the underlay honestly, but the window by frame shares
(`box=(x0, y0, x1, y1)`) must lie on clean background; a strip at the top edge of the right half
(`(0.55, 0.015, 0.95, 0.06)`) is knowingly letter-free.

Two silent rakes:

1. **Look for the mode over the whole 0–255 range.** A floor of 128 missed a background whose true
   mode was 108 and slid the frame to 186 instead of 212.
2. **Compare shots only within one device and Android version:** the same page on a phone and an
   emulator lies on a frame of a different height (`tool/adb_emulator.md`, §3).

`image_measure` also returns `spread`, the p95−p5 spread of brightness: units on clean background,
a large spread means a foreign object was captured. With `top=N` (`--top`) comes a list of the N
most frequent paints with counts, showing a second cluster the mode does not show.

### 3.2 The edit: levels with anchors, not "add brightness"

`image_match(path, target)` builds a piecewise-linear curve with three anchors: `0 → 0`,
`background → target`, `255 → 255`. Black is pinned so text does not merge with the background;
white is pinned so highlights are not clipped. `brightness` and `gamma` shift everything, including
text.

1. **`Image.point` on RGB requires exactly 768 entries** (256 repeated three times); on 256
   Pillow throws `wrong number of lut entries`.
2. **JPEG defaults to quality 75.** Full-screen graphics around text get moire; `image_match`
   uses `IMAGE_JPEG_QUALITY = 95`.
3. **Transparency is preserved, but not everywhere.** Levels touch only RGB channels, an RGBA
   file's alpha passes untouched. JPEG has no alpha and drops it on save; indexed pictures with
   transparency (`P` + `tRNS`) are flattened into RGB.

### 3.3 Idempotence: always edit from the original

The levels profile applied a second time adds up with the first: "a bit brighter still" turns into
a blown-out underlay. `image_match(..., backup='directory')` remembers the first encountered file
untouched and always edits from it: a repeated run repeats the first, not winds it up. A run over
already fixed files without `backup` is a sure way to ruin everything; `changed: False` (already
within tolerance ±1) points at it too.

### 3.4 Audit: whether the measurement window is representative

`image_audit(path)` checks the frame's background before anything is fitted by it: nine zones of a
3×3 grid, four narrow strips along the edges (3% thick, inset 2% along the other axis so as not to
capture the rounded corners) and a verdict — brightness groups over all regions (clusters with a
difference up to `IMAGE_AUDIT_FLAG`). More than one cluster is a warning: the background is not
single, and the measurement window must be taken inside the region being fitted, not "at the top
near the edge".

The classic miss this catches: the page's background is brighter than the card's, the measurement
"at the top edge" returns the page's brightness, and the card is fitted to someone else's tone — a
light spot with a visible edge appears on screen. A median over zones accepts one of the two
backgrounds and looks plausible, so the verdict is a grouping.

### 3.5 The seam: whether the patch is visible as an edge on a live screen

`image_seam(path, pos)` looks at the brightness profile across the assumed border: the median
brightness of rectangular one-pixel-wide cuts, `span` cells on each side. The verdict is decided by
the brightness step near the border itself (±`IMAGE_SEAM_WINDOW`); the difference of the halves'
medians is `delta`. The step is looked for only near the border, because letters on the patch and
around it also make large steps but are not a seam; they stay in `profile_max` and `profile` for
debugging.

The band (`at`) is chosen where there are no glyphs, and the check is done several times at
different `at`: a real step does not run away, while a textual one freezes. `best=True` (`--best`)
iterates `at` itself: the positions go across the axis with a step no smaller than its thickness
(`IMAGE_SEAM_SCAN` probes), the verdict is the calmest position, and `agree`/`scanned` show how
many probes agree. On text the step is inflated; `--best` removes the manual choice. Coordinates
come from the same screenshot; for a DOM edge, `adb_cdp_element_rect` gives the screen rectangles
(`tool/adb_control.md`, §8).

`image_rect_seams(path, rect)` runs each side as `seam --best`, looking for the band inside the
rectangle with an indent from the corners. A side lying exactly on the frame's edge is marked
`skip`; the verdict is `ok: True` when no edge reads as an edge.

### 3.6 A pair of frames: `image_diff_zones`

`image_diff_zones(path_a, path_b)` walks the grid (frame shares, as in the audit) on two frames at
once and gives per zone the modes' brightness and the verdict "not like in the reference" (the
same step, `IMAGE_AUDIT_FLAG`). The windows are shares of each frame, so a different frame height
does not throw off the coordinate; the warning names the zones where the frames differ, so the
measurement window is taken inside your own region.

### 3.7 An inventory of markup colors: `image_literals`

`image_literals(path)` reads HTML/CSS as text and gives every unique color (hex 3/4/6/8 digits
without alpha, `rgb()`/`rgba()` reduced to them) with Rec.601 brightness and the number of
occurrences. Next to `image_measure` on a frame it answers "what is declared in CSS and has the
tone not left" in one glance.

### 3.8 The outline: where the frame is, how many pixels and what color — `image_stroke`

`image_stroke(path, rect)` measures the stroke over all four sides of the rectangle: the core's
center position and the shift from the given side, the core's width, the color (the median across
the core), the brightness, and the hint in CSS by viewport-width shares (`--rect`, the `screen` record from
`adb_cdp_element_rect`; without it, the frame along the frame's edge).

- **Each section's brightness profile is a median across the band** (`IMAGE_STROKE_BAND`): a glyph
  in the section is one or two pixels and the median throws it out; a mean would drift to it.
- **The line is looked for by deviation from the local background, not "darker"**
  (`IMAGE_STROKE_CONTRAST`): a frame can also be light.
- **The center's shift is legal up to half the stroke's width:** PIL and CSS `border` draw inward
  from the nominal edge, so a 2 px core on side 100 lies at 100–101 with center 100.5.
- **The corner radius fits arc points onto a circle, not the maximum departure:** the arc's center
  lives at `(r, r)` from the corner; scanning `r` up to `pad` minimizes the residual. The ceiling is
  `pad`: a radius eaten by the field is not visible at all.

### 3.9 Transferring tone between frames: `image_expose`

`image_match` matches a frame's background to the reference. The reverse question arises when the tone has
already left for its own reason: "this hex from CSS — what will it become on a tinted frame?".
`image_expose(path_a, path_b, pairs)` builds the transfer by reference windows (the same shares in
both frames): per channel a piecewise-linear curve with anchors 0 and 255; the colors to transfer
(`colors=`) are run through it. `gains` is counted by the darkest reference; `residual` is the
maximum deviation of the prediction from the fact at the references. References indistinguishable
by brightness and an unclear channel are raised as errors.

### 3.10 The markup's tone contract: `image_contract`

Every hex literal of handwritten markup is copied from a picture, and a comment nearby names the
file and the measurement window. `image_contract(path)` checks them mechanically: for each literal
it finds the nearest comment (within `IMAGE_CONTRACT_GAP` characters) with a picture name and a
window in frame shares, loads the picture (next to the markup, in `public/images/`, `public/`,
`images/`) and compares with the window's mode. Statuses: `ok`, `drifted` (a channel difference
larger than `IMAGE_CONTRACT_TOL`), `unattributed` (no file, no window) and `missing` (the picture
is not in place). Literals inside comments are quotes, not declarations, and are not counted.

### 3.11 Hotspots: pixels ↔ frame shares — `image_frac`

`image_frac(path, rect=…|box=…, crop=…)` converts both ways: `rect` (x, y, w, h in pixels of the
whole frame, the same `screen` record) into shares, `box` (shares) into pixels. `crop` is a PIL box
of the cropped window of the whole frame (`0,91,1080,2277`), not indents from the sides. It returns
`px_cropped`, `frac` (to 4 digits), `vw` (percentages of the cropped frame's width for x, y, w and
h; `vw.x` is `px.x / width × 100`, not `frac.x0`) and `px` (for box, in whole frame pixels).

### 3.12 The caption font on a picture: `image_font`

Pillow's built-in font has no Cyrillic and draws squares. `image_font(size)` picks DejaVu (or
Liberation Sans) from the system, otherwise gives the built-in one. In a thin container there may be no font at all: the sign
is that the object has no `path` attribute. It is cured by `fonts-dejavu-core`; until then, write
captions in Latin. The same pick lives privately in `clacoto_tools/adb_/adb_rec.py:_label_font`;
collapse it at the next edit of that file.

## 4. Known problems

1. **The mean over a frame lies.** Cards and text move it away from the underlay; measure the mode.
2. **A floor on the LUT range** missed a background whose true mode was 108.
3. **`Image.point` on RGB needs 768 entries**, not 256.
4. **JPEG defaults to quality 75**; `image_match` uses 95 to avoid moire.
5. **Editing already fixed files without `backup`** adds the levels again and blows out the underlay.
6. **A seam `at` on text inflates the step**; use `--best` or choose a letter-free band.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d94c2de6
image         75decc2c
-->
