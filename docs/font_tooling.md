# Fonts — what to inspect with, what to compare with, what to check coverage with

> A font is looked at structurally (`font_info`: format, upem, glyphs, names) and
> pixel-wise (`font_text_diff`: one line with two fonts). The question "is it the
> same font?" is answered by `font_compare` — outlines normalized by
> unitsPerEm, because subsets get re-encoded and rescaled.
> The tool — `.clacoto/core/font_`, CLI: `python3 -m clacoto.font_.font_`;
> dependencies — `pip install -r .clacoto/core/requirements-doc.txt` (the module's import
> passes without them, the function call falls).

## 1. Anatomy: a passport via `font_info`

`font_info(path)` gives: format (`CFF` — PostScript contours, `TrueType` —
glyf), `upem` (units per em: 512, 1000, 2048 — all legitimate), glyph count,
`ascender`/`descender` from hhea, names, the subset marker (the
`ABCDEF+` prefix), the cmap symbol count.

The question order to an unfamiliar file:

1. **The name, not the file** — a file name means nothing, trust the
   `family`/`postscript` fields from the name table.
2. **Format and upem** — they determine which way it can be compared (§2).
3. **Coverage** — `font_coverage(path, text)` for all the text the
   font must serve; for multilingual lines — line by line.

The input is shared by all functions: a path, bytes, or a binary stream. A subset
extracted from a PDF (`pdf_fonts_extract`) arrives as bytes and is compared without
temporary files; a stream is read once — a second call needs a new
stream or bytes.

## 2. "Is it the same font?": three checks by rising cost

1. **`font_compare` — contours.** The glyph set (without `.notdef`) and the match
   of common glyphs' contours, normalized by each one's upem. It holds the main
   case: an engine-extracted embedded subset, where the contours are the same but
   rewritten (CFF→glyf) and rescaled together with the upem change. The `formats`
   field warns: different formats describe curves with different commands
   (quadratic versus cubic) — then the contour comparison is unreadable.
2. **`font_text_diff` — raster.** One line drawn by both fonts
   on a common baseline (`anchor="ls"`), plus difference statistics. Fractions
   of a percent — rasterizer rounding; per cents — the shapes diverged.
3. **`font_render_text` + eye** — put the PNGs side by side, look at kerning and
   specific glyphs.

## 3. A synthetic font for a test — FontBuilder in 15 lines

A test needs no real font: a minimal build of two glyphs
(`.notdef`, `A`) FontBuilder makes on the fly, the samples are alive. The important handles are
`upem` and the contour multiplier: exactly the axes along which a master and
a subset drift apart.

```python
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

def make_ttf(path, upem=1000, name="Probe", scale=1.0):
    pen = TTGlyphPen(None)
    pen.moveTo((100 * scale, 0)); pen.lineTo((900 * scale, 0))
    pen.lineTo((900 * scale, 800 * scale)); pen.closePath()
    fb = FontBuilder(upem, isTTF=True)
    fb.setupGlyphOrder([".notdef", "A"])
    fb.setupCharacterMap({65: "A"})            # the key — the symbol's code
    fb.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "A": pen.glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "A": (upem, 100 * scale)})
    fb.setupHorizontalHeader(ascent=int(0.8 * upem), descent=int(-0.2 * upem))
    fb.setupNameTable({"familyName": name, "styleName": "Regular"})
    fb.setupOS2(); fb.setupPost()
    fb.save(path)
```

The CFF variant — the same frame with `isTTF=False`, and instead of `setupGlyf` the contours
go through `T2CharStringPen` (fontTools has no `CFFCharstringPen` class):

```python
from fontTools.pens.t2CharStringPen import T2CharStringPen

def _charstring(upem, scale):
    p = T2CharStringPen(upem, ("latin",))
    p.moveTo((100 * scale, 0)); p.lineTo((900 * scale, 0))
    p.lineTo((900 * scale, 800 * scale)); p.closePath()
    return p.getCharString()

fb = FontBuilder(upem, isTTF=False)
fb.setupGlyphOrder([".notdef", "A"]); fb.setupCharacterMap({65: "A"})
fb.setupCFF(name, {"FullName": name},
            {".notdef": T2CharStringPen(upem, ("latin",)).getCharString(),
             "A": _charstring(upem, scale)}, {})
# further — as with TTF: metrics, hhea, name, OS/2, post, save
```

There is exactly one pitfall, and it is caught only by running:
**`setupHorizontalMetrics` keys by glyph name**, not by symbol code — unlike
the neighboring `setupCharacterMap`. A key `65` instead of `"A"` passes without objection
and drops `fb.save` with `KeyError: 'A'` in the `maxp` recompute, where
the link to the metrics is no longer visible.

`setupOS2()` is optional meanwhile: without it the font saves, `font_info` and
`font_coverage` read it as usual, and the rasters match bit for bit (verified).
It stands in the recipe because real fonts carry this table.

The check that the samples do what is claimed: `make_ttf(a, upem=1000)` against
`make_ttf(b, upem=2000, scale=2.0)` — that is one font, `font_compare` gives an
empty `outlines_differ`; TTF versus CFF of the same drawing gives `["A"]` and
a warning in `formats` (§2).

## 4. Typography in the browser: the baseline — `font_baseline_top`

Browser printing does not set text on the baseline: CSS positions a line by a
box, and for an SVG `<text>` to sit on the frame's line you need a top offset —
`baseline-top`. The function computes it from font metrics, not from a guessed
`line-height`:

```python
from font_ import font_baseline_top
y = font_baseline_top("www/public/fonts/card.ttf", 12.5)  # pt from the line's top to the base
```

It computes `size_pt · (1 + asc/upem + desc/upem)` — half the line height
by metrics above and below the baseline, plus the base itself: exactly what Chrome puts
above the first line's baseline. The multipliers are taken from hhea, but if OS/2 has
the USE_TYPO_METRICS flag set (fsSelection 0x80) — from the sTypo fields, because
Chrome does the same; one font gives 8.0 this way, its own version without
the flag — different numbers, and an "by eye" fit will drift when the file changes.

CLI: `python3 -m clacoto.font_.font_ baseline-top card.ttf 12.5`.

## 5. Font-against-master checklist

1. `font_info` of both: format, upem, names — remember the divergences.
2. `font_coverage` with the master file over the whole target text.
3. `font_compare(master, candidate)` — `only_a/only_b` (not the right set?),
   `outlines_differ` (are the contours the same).
4. Formats differ or the candidate is a PDF subset: `font_text_diff`
   with a long mnemonic line, `out-dir` for the eye check.
5. Threshold: `pct_pixels.pct` < ~2 — one drawing; above — look at diff.png.

## 6. The text's ink extents — `font_text_ink` and `font_fit_size`

Raster layout (SVG `<text>` over a frame, captions over a shot) needs not the
advance width but the real ink: how many pixels the word actually occupies.
Pillow's `getbbox()` gives the wireframe box — a fixture measurement: 'A' at
size 100 `getbbox` returns (0, −80, 100, 0) — all 100 of width, while the ink is
eighty pixels with an inset from the edge. That is why `font_text_ink` measures by raster: it draws the text on a canvas and cuts the ink's bounding frame:

```python
from font_ import font_text_ink, font_fit_size
ink = font_text_ink("www/public/fonts/card.ttf", "RESERVE", size=64)
# {'x0', 'y0', 'x1', 'y1', 'w', 'h', 'ascent', 'size'} — relative to the
# drawing point (the baseline, anchor="ls")
size = font_fit_size("card.ttf", "LONG-CAPTION-TEXT", target_w=700)
```

The coordinates — from the drawing point, in the same system SVG places
`<text>` in: `ascent` — the offset from the baseline up to the ink, `y0` is negative
above the base. Empty text and text without ink (spaces) — ValueError, not None:
the extents of emptiness would travel downstream as a "the layout slipped" mystery.

`font_fit_size` takes by binary search over the ink width the maximum size that
fits into `target_w` — a bare number in sizes, substituted into CSS
or SVG `font-size`. It measures ink, not wireframe: text fitted by
advance sticks out past the frame on side bearings and the trailing space.

CLI: `python3 -m clacoto.font_.font_ ink card.ttf RESERVE --size 64` (extents JSON),
`python3 -m clacoto.font_.font_ fit card.ttf "text" --target-w 700` (a bare number).

## Rakes

1. **A PDF subset is not the master**: the print engine re-encodes CFF into glyf
   and changes the upem (512 → 2048, coordinates ×4). Comparing tables/glyphs of
   the original files with the embedded subset lies — only normalized contours
   or raster (`font_compare` is exactly that).
2. **Metrics across upems are incomparable** — an ascender 514 at upem 512 and 2004
   at 2048 — the same font; divide by upem before comparing.
3. **The format decides the contours' language**: glyf — quadratic curves, CFF —
   cubic; between formats a per-symbol command comparison is meaningless,
   the raster argues.
4. **A raster comparison without a common baseline** gives a metrics difference
   instead of a drawing difference — draw with `anchor="ls"` and a canvas of fixed
   size.
5. **The file name lies** — "card.ttf" turned out to be a foreign name of an official
   font; conclude by `postscript`/`family` and contours, not by the name.
6. **The glyph count ≠ coverage**: a subset may have glyphs but no cmap
   (and vice versa); check `font_coverage` exactly over the target text.
7. **The same `BytesIO` does not read twice** — the second call gets an
   empty font; between calls — a new stream or bytes.
8. **Pillow's `getbbox()` is not ink**: it is the wireframe box, the trailing
   space and side bearings are in it, the real drawing is smaller; measure a caption's extents
   by raster only (`font_text_ink`).
9. **Size 1 is not "one pixel wide"**: the rasterizer draws a glyph at least as a dot, so an
   knowingly unreachable `target_w` (`font_fit_size`) must be zero or negative — otherwise "it
   fit" where there is nothing to fit.

## What to read nearby

| Question | File |
|--------|------|
| PDF: structural inspection, comparison with a standard, HTML printing | `pdf_tooling.md` |
| Phone, screen shots | `mobile_device.md` |