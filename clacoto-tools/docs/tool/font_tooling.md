# Font tooling — anatomy, comparison, coverage and ink

> Inspects a font structurally, compares two fonts by normalized outlines and by raster, checks coverage,
> measures real ink extents and computes a browser baseline. A PDF subset is not the master; normalize by
> `unitsPerEm` before comparing.

Search: compare two fonts, font coverage check, extract font anatomy, measure text ink, fit text size by ink, baseline top for browser text, pdf subset font comparison

## 1. Purpose

The implementation lives in `clacoto-tools/clacoto_tools/font_/`. A font is looked at structurally (`font_info`: format, upem, glyphs, names) and pixel-wise
(`font_text_diff`: one line with two fonts). "Is it the same font?" is answered by `font_compare`,
which normalizes outlines by each font's `unitsPerEm` because subsets get re-encoded and rescaled.
The picker itself (`font_pick`) did not move: it stays as the compatibility address of the
picker that lives in this layer's `image_`; the main module is `font_.py`. Nearby: PDF inspection and printing —
`clacoto-tools/docs/tool/pdf_tooling.md`; phone screenshots —
`clacoto-tools/docs/tool/adb_device.md`.

## 2. Commands

```bash
python3 -m clacoto_tools.font_.font_ info card.ttf
python3 -m clacoto_tools.font_.font_ coverage card.ttf "RESERVE 2026"
python3 -m clacoto_tools.font_.font_ compare master.ttf card.ttf
python3 -m clacoto_tools.font_.font_ render card.ttf "RESERVE" out.png --size 64
python3 -m clacoto_tools.font_.font_ ink card.ttf "RESERVE" --size 64
python3 -m clacoto_tools.font_.font_ fit card.ttf "LONG-CAPTION-TEXT" --target-w 700
python3 -m clacoto_tools.font_.font_ textdiff master.ttf card.ttf "RESERVE" --out-dir /tmp/font
python3 -m clacoto_tools.font_.font_ baseline-top card.ttf 12.5
```

`font_info(path)` returns format (`CFF` or `TrueType`), `upem` (512, 1000 and 2048 are all
legitimate), glyph count, `ascender`/`descender`, names, a boolean `subset_prefix` marker (from the
`ABCDEF+` prefix) and the cmap symbol count. The input shared by all functions is a path, bytes or a
binary stream. Dependencies: the `tools` extra of `clacoto-tools` carries `fonttools` (see
`clacoto-tools/pyproject.toml`); the module imports without them, the function call fails. The raster commands (`render`, `ink`, `fit`,
`textdiff`) also need Pillow.

## 3. How it works

### 3.1 Anatomy and question order

To read an unfamiliar file: trust the `family`/`postscript` name-table fields, not the file name; check
format and upem because they decide how comparison works; then run `font_coverage(path, text)` over all
the text the font must serve, line by line for multilingual lines. The font may arrive as bytes extracted
from a PDF by `pdf_fonts_extract`, compared without temporary files. A stream is read once; a second
call needs new bytes or a new stream.

### 3.2 Comparison by rising cost

1. **`font_compare` — contours.** The glyph set (without `.notdef`) and the match of common glyphs'
   contours normalized by upem. It holds the common case of an engine-extracted embedded subset where
   contours are the same but rewritten (CFF→glyf) and rescaled with the upem change. The `formats` field
   lists each font's format; glyf is quadratic and CFF cubic, so different formats use different contour
   commands and the contour comparison is then not directly comparable.
2. **`font_text_diff` — raster.** One line drawn by both fonts on a common baseline (`anchor="ls"`),
   plus difference statistics. Fractions of a percent are rasterizer rounding; percents mean the shapes
   diverged.
3. **`font_render_text` + eye** — put the PNGs side by side and look at kerning and specific glyphs.

### 3.3 A synthetic font for a test

A test needs no real font: `FontBuilder` builds two glyphs (`.notdef`, `A`) on the fly. The important
handles are `upem` and the contour multiplier — exactly the axes along which a master and a subset drift.

```python
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

def make_ttf(path, upem=1000, name="Probe", scale=1.0):
    pen = TTGlyphPen(None)
    pen.moveTo((100 * scale, 0)); pen.lineTo((900 * scale, 0))
    pen.lineTo((900 * scale, 800 * scale)); pen.closePath()
    fb = FontBuilder(upem, isTTF=True)
    fb.setupGlyphOrder([".notdef", "A"])
    fb.setupCharacterMap({65: "A"})
    fb.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "A": pen.glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0), "A": (upem, 100 * scale)})
    fb.setupHorizontalHeader(ascent=int(0.8 * upem), descent=int(-0.2 * upem))
    fb.setupNameTable({"familyName": name, "styleName": "Regular"})
    fb.setupOS2(); fb.setupPost()
    fb.save(path)
```

The CFF variant uses `isTTF=False`, `T2CharStringPen` for the glyph programs (fontTools has no
`CFFCharstringPen` class) and `setupCFF(name, names, charstrings, extra)`; the rest is the same.
One pitfall: `setupHorizontalMetrics` keys by glyph name, not by symbol code; a key `65` instead of
`"A"` passes without objection until `fb.save` fails with `KeyError: 'A'` in the `maxp` recompute,
where the link to the metrics is no longer visible. `make_ttf(upem=1000)` against
`make_ttf(upem=2000, scale=2.0)` is one font; `font_compare` gives an empty `outlines_differ`, while
TTF versus CFF of the same drawing gives `["A"]` and `formats` listing both formats.

`setupOS2()` is optional: without it the font still saves, `font_info` and `font_coverage` read it as
usual, and the rasters match bit for bit. The recipe keeps it because real fonts carry the table.

### 3.4 Browser baseline, ink and fitting

`font_baseline_top(path, size_pt)` computes the distance from a line's top to the baseline:
`size_pt · (1 + asc/upem + desc/upem) / 2`, from font metrics, not from a guessed `line-height`. CSS
positions a line by its box, not by the baseline; an SVG `<text>` needs that top offset to sit on the
frame's line, and the formula is what Chrome puts above the first line's baseline. Metrics
come from `hhea`, or from `sTypo` when OS/2 has the USE_TYPO_METRICS flag (fsSelection 0x80), matching
Chrome; an eye-fit baseline drifts when the file changes.

Raster layout (an SVG `<text>` over a frame, captions over a shot) needs real ink, not advance width.
`font_text_ink(path, text, size=64)` draws the text on a canvas and cuts the ink's bounding frame,
returning `{'x0', 'y0', 'x1', 'y1', 'w', 'h', 'ascent', 'size'}` relative to the drawing point
(baseline, `anchor="ls"`); `ascent` is the offset from the baseline up to the ink, and `y0` is negative
above the base. Empty text or text without ink (spaces) raises `ValueError`, not `None`: an empty extent
would travel downstream as a layout mystery. Pillow's `getbbox()` is the wireframe box, not ink: `'A'`
at size 100 returns `(0, -80, 100, 0)` — all 100 wide — while the ink is about eighty pixels with an
inset.

`font_fit_size(path, text, target_w)` binary-searches the maximum size whose ink fits `target_w`. The
result is a bare number for CSS or SVG `font-size`. It measures ink, not advance width, so side bearings
and trailing spaces do not stick out.

### 3.5 Font-against-master checklist

1. `font_info` of both: format, upem, names — remember the divergences.
2. `font_coverage` with the master file over the whole target text.
3. `font_compare(master, candidate)` — `only_a/only_b` (is the glyph set right?),
   `outlines_differ` (are the contours the same?).
4. Formats differ or the candidate is a PDF subset: `font_text_diff` with a long mnemonic line,
   `--out-dir` for the eye check.
5. Threshold: `pct_pixels.pct` is the share of pixels differing above the built-in threshold (24);
   fractions of a percent are rasterizer rounding, percents and more mean the shapes diverged.

## 4. Known problems

1. **A PDF subset is not the master.** The print engine re-encodes CFF into glyf and changes upem; only
   normalized contours or raster comparison (`font_compare`) is honest.
2. **Metrics across upems are incomparable.** Divide by upem before comparing ascenders or descenders.
3. **The format decides the contour language.** glyf is quadratic, CFF cubic; between formats use the
   raster, not a per-symbol command comparison.
4. **A raster comparison needs a common baseline** (`anchor="ls"`) and a fixed canvas, otherwise it
   measures a metrics difference.
5. **The file name lies.** Conclude by `postscript`/`family` and contours, not by the file name.
6. **Glyph count is not coverage.** A subset may have glyphs but no cmap, and vice versa; check
   `font_coverage` over the exact target text.
7. **The same `BytesIO` does not read twice.** The second call gets an empty font; use new bytes between
   calls.
8. **Pillow's `getbbox()` is not ink.** It is the wireframe box: the trailing space and side bearings
   are in it and the real drawing is smaller. Measure caption extents by raster (`font_text_ink`).
9. **An unreachable target raises.** A `target_w` narrower than the ink at `min_size` (size 1 by
   default) makes `font_fit_size` raise `ValueError`, rather than return a size that does not fit.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          882aa0b7
font          c3970a16  unverified
-->
