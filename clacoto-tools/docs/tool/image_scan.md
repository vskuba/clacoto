# Scanning a screenshot — background bands, text rows, glyph extent

> One column of pixels answers three assembly questions: where light areas begin and
> end (`image_scan_runs`), at what step rows
> run (`image_scan_rows`), and what size the glyphs themselves are (`image_scan_glyph`). And
> the extent of content of a given tone over the whole frame — `image_scan_bbox`.
> The tool is `clacoto_tools/image_` (module `image_scan`), CLI:
> `python3 -m clacoto_tools.image_.image_scan`. Tone and frame shares — `tool/image_tooling.md`.

Search: scan a screenshot for bands, text rows and glyph size, linear measures of a frame, compare page windows against original, tone extent of a frame

## 1. Purpose

Find background bands, text rows and glyph extent in a screenshot.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_scan`. Tone and frame shares — `tool/image_tooling.md`.
python3 -m clacoto_tools.adb_.adb_ capture /tmp/zpass/card.png
```

## 3. How it works

### 3.1 Runs: `image_scan_runs`

`image_scan_runs(path, axis, pos, tone, tol, min_len, rect)` goes along the cut
(`y` — a horizontal row of pixels at height `pos`, `x` — a vertical at
`pos`) and returns segments where the pixel matches the tone (`white`, `black`,
`chroma` — any colored one, `#rrggbb`) with tolerance `tol`; shorter than `min_len` — junk, discarded. The borders are inclusive, the coordinates — of the whole frame.

That is how one measures the borders of a white sheet on a tinted background, the height of a sheet popup,
the position of a separator (`tone '#ededed'` gives a 2–3 px band). Without `--pos`
the cut is at the frame's center — the content column's center is almost always there too.

- **A cut through text tears the white area into pieces** (glyphs are not white): either
  run the cut along a clean column (between text and edge), or read
  the union of runs with a gap of ≤ a couple of pixels.
- **The phone's rounded corners give fake edges** on horizontal cuts near the frame's top/bottom; `rect` cuts the frame
  off.

### 3.2 Rows: `image_scan_rows`

`image_scan_rows(path, rect, thresh, min_height)` — binarization by brightness and
a profile of dark rows: returns row intervals, their centers and the **step** (median of
the centers' differences; gaps ≤ 2 px — a row torn by glyphs, glued back).
The step of a row menu — by it one checks that the hotspots are placed along rows, not
"by eye": a measured pitch 154.75 px against points scattered over 150±9 is visible
at once.

`rect` is mandatory by meaning: without it dark captions of
the tab panel and the status bar get into the profile, the step's median slides.

### 3.3 Glyph extent: `image_scan_glyph`

`image_scan_glyph(path, rect, thresh)` — a frame around the window's dark pixels:
the height of the text caps (`h` ≈ 38 px in a menu row) versus the "row height" from
`rows` — these are different quantities, CSS is set by the first. The window must embrace one
row: two rows in the window give a doubled `h`. An empty window — `ValueError` with
a text about the threshold, not a silent zero.

### 3.4 A batch of windows: `image_scan_windows`

`image_scan_windows(path, windows)` — the ink's extent at once over a list of
named windows (`{name: (x0, y0, x1, y1)}`). A laid-out page's check always
goes by control points (the title, the number, the rows), and `image_scan_glyph`
on an empty window throws: in a batch an empty window is `None` in the answer, "no ink"
is a check result, not an exception.

### 3.5 Checking a clone against the original: `image_scan_windows_diff`

`image_scan_windows_diff(a, b, windows, offset='auto', tol=2)` answers the
question "did the clone match the original or not" with one verdict. Frames of one
screen lie shifted (a phone screenshot with a status bar against a
headless render — 20–25 px on measurement), so what is compared is not pixel to
pixel, but each point's ink frame after removing a **constant**
offset. `offset='auto'` takes the median of the top-left corners' differences over windows
with ink on both sides: one shifted block does not move the median, it
is visible as a large `resid` in the report. In window `b` one measures shifted by offset.

The verdict per window: the residual `resid = delta − offset` within the `tol` tolerance on both
axes; an empty window on both sides — `ok` (a consistent absence), empty
on one — a disappearance or extra content, always PAINFUL.

The whole clone-check cycle:

```bash
# 1. a frame of the original from the phone
python3 -m clacoto_tools.adb_.adb_ capture /tmp/zpass/card.png
# 2. the same screen from the laid-out page: the bus's seed through inject-js
python3 -m clacoto_tools.web_.web_shot www/documents.html --out /tmp/zpass/render.png \
    --size 1080x2276 --budget 4000 \
    --inject-js "localStorage.setItem('diaData', JSON.stringify({...}))"
# 3. comparing by control points
python3 -m clacoto_tools.image_.image_scan diff /tmp/zpass/card.png /tmp/zpass/render.png \
    --window title=591,150,1000,210 --window name=560,1410,1050,1600
```

### 3.6 The tone's extent over the whole frame: `image_scan_bbox`

`image_scan_bbox(path, tone='chroma', tol=8, rect=None, alpha_thresh=0)` answers
"where in the frame is content of a given tone" when the coordinates are unknown:
returns the bounding frame `(x0, y0, x1, y1)` of all pixels that fell into the tone,
their number (`box=None` if there are none) and the **canvas shares** `share_w`/`share_h` —
the frame's width and height as a part of the frame (0.0 on an empty answer). Unlike
`runs`/`glyph`, which need a cut and a window, `bbox` looks at the whole frame at once
and demands no window.

The default tone — `chroma` ("any colored": the channels' spread is larger than `tol`).
Cards' and pages' background is gray, gray's chromaticity is zero, — therefore `chroma`
catches exactly the content, not the underlay's variations, and there is no need to tie to a
specific hex. Practice: you filled a slot with a test picture — `bbox`
will show where it actually landed; you erased a baked object — the tone's residues
will give a frame, and an empty answer ("clean") is the verdict "pulled up to the background".
`rect` cuts off the interface's colored overlays (pills, banners), otherwise their
pixels will inflate the frame.

The canvas shares are no decoration: an icon's check is formulated relatively ("the plate
takes 0.79 of the canvas' side"), not in pixels, and then the same test
works for an icon of any size. The transparent canvas meanwhile counts into the total
in full — the shares are counted from the file's `w`/`h`, not from the "visible" part.

`alpha_thresh` (default 0 — off, behavior as before) is for RGBA pictures:
into the mask fall only pixels with alpha above the threshold. Without it, two troubles
cost nothing to inflate the frame: under full transparency the RGB channels are usually
black, and with `tone '#000000'` the invisible field counts as content (the extent —
the whole frame); and the semitranslucent halo of smoothing around a glyph has already "reached" the tone
and eats a percent (measured: 0.803 against the plate's true 0.792 share). For
"a figure on the alpha channel" one sets 128: the middle between "no" and "yes" at
8-bit alpha.

### 3.7 CLI

```bash
python3 -m clacoto_tools.image_.image_scan runs shot.png --axis y --pos 540 --tone white --min 40
python3 -m clacoto_tools.image_.image_scan runs shot.png --axis x --pos 900 --tone '#ededed'
python3 -m clacoto_tools.image_.image_scan bbox shot.png [--tone chroma] [--tol 8] [--rect x0,y0,x1,y1] \
    [--alpha-thresh 0]
python3 -m clacoto_tools.image_.image_scan rows shot.png --rect 242,1300,990,2010
python3 -m clacoto_tools.image_.image_scan glyph shot.png --rect 242,1330,900,1400
python3 -m clacoto_tools.image_.image_scan windows shot.png --window title=591,150,1000,210 \
    --window name=560,1410,1050,1600
python3 -m clacoto_tools.image_.image_scan diff orig.png render.png --window title=... \
    [--offset auto|none|dx,dy] [--tol 2]
```

## 4. Known problems

1. **A cut through text** — the white band tears at the glyphs; read a clean
   column or glue the gaps.
2. **Screen rounding** — fake "not white" pixels along the frame's edges;
   narrow `rect`.
3. **`rows` without `rect`** counts the step over junk (tabs, status bar) —
   the median misleads with a confident number.
4. **A shot not "after the transition"** — a layer mid-animation, semitranslucent, tone 233
   does not pass into `white` with a small `tol`: the source is `web_shot` with a budget or
   `screencap` at rest.
5. **`auto` offset over narrow windows** — shifted content is cut by the edge of
   the unshifted window and the median measures the window's edge (−20 instead of −25); the function
   recounts over shifted windows until convergence (3 passes), but if the window
   is flush to the content and the offset is larger than the window — convergence refuses, the window
   must be widened.
6. **The check does not catch a size change** — `resid` compares the top-left
   corners; a block that inflated 10 px down stays "within norm" until its
   top moves. For heights look at `h` in the `windows` extents.
7. **A transparent halo inflates `bbox` of an RGBA icon** — smoothing pixels with
   small alpha are almost invisible, but they have already "reached" the tone, and the glyph's
   frame grows by a percent or two. On an icon with an alpha channel set
   `alpha_thresh=128`; on flat RGB the parameter is unneeded and changes nothing.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          fdc82ff1
image_scan    79d53477  unverified
-->
