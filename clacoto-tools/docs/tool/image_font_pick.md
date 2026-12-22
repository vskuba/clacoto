# image_font_pick — the font you can write this exact text with

> There is nothing to caption an image with: Pillow draws only with the font you hand it, and the
> built-in one (`ImageFont.load_default`) knows Latin and nothing else. A Russian
> caption comes out as a row of empty rectangles — and this is visible neither in code, nor in
> a log, nor in a test, but on the finished frame, once it already left for a person.

Search: pick a system font for a caption, font that covers this text, check font coverage, pillow caption font

<!-- pattern_lint: allow cyrillic — glyph characters in the mask-size samples are font data -->

```python
from clacoto_tools.image_.image_font_pick import image_font_pick, image_font_pick_covers

caption = 'Step 7'
font = image_font_pick(28, caption)
draw.text((x, y), caption, font=font, fill='white', anchor='mm')
# for a non-Latin caption ask first: image_font_pick_covers(font, caption) —
# False means empty boxes, draw a Latin fallback instead
```

Two questions — two functions: `image_font_pick` answers "what to draw with", `image_font_pick_covers` —
"will it come out readable". The second is needed because the first **always** returns
a font: refusing to draw the frame is worse than a Latin caption.

⚠ The picker lived in `font_` as `font_pick` / `font_pick_covers`; it is universal
image-rendering groundwork, so it moved to `image_` before the font tools graduated into
an extension plugin (`docs/rule/ecosystem.md`). The base reads no font package from here; new code
imports `image_`.

## 1. Purpose

Pick a font that can write the exact text, including Cyrillic.

## 2. Commands

```python
from clacoto_tools.image_.image_font_pick import image_font_pick, image_font_pick_covers
```

## 3. How it works

```python
from clacoto_tools.image_.image_font_pick import image_font_pick, image_font_pick_covers
caption = 'Step 7'
font = image_font_pick(28, caption)
draw.text((x, y), caption, font=font, fill='white', anchor='mm')
# for a non-Latin caption ask first: image_font_pick_covers(font, caption) —
# False means empty boxes, draw a Latin fallback instead
```
Two questions — two functions: `image_font_pick` answers "what to draw with", `image_font_pick_covers` —
"will it come out readable". The second is needed because the first **always** returns
a font: refusing to draw the frame is worse than a Latin caption.
⚠ The picker lived in `font_` as `font_pick` / `font_pick_covers`; it is universal
image-rendering groundwork, so it moved to `image_` before the font tools graduated into
an extension plugin (`docs/rule/ecosystem.md`). The base reads no font package from here; new code
imports `image_`.

### 3.1 ⚠⚠ Coverage is checked by raster, not by the cmap table

`font_coverage` (the `font_` package) answers the same question more precisely, but it needs a path to
a file and `fontTools` — while Pillow's built-in font has no file at all. Here the
rendering is compared: a symbol absent from the font is drawn with the same
".notdef" as a knowingly absent sign from the private area (U+E000).

The trick works for any font and drags no dependencies beyond Pillow. Measurement on
DejaVu: the "Ш" mask — 600 bytes, "а" — 255, the ".notdef" sample — 425, no
matches. In the built-in font "Ш" and "а" match the sample byte for byte, "7" — does not.

⚠ `bytes(font.getmask(ch))`, not `.tobytes()`: `getmask` returns an `ImagingCore`,
which has no such method — but does have the buffer protocol. The error is quiet, an
`except` swallows it and answers "does not cover" for **any** font: the caption
silently disappears from all frames.

### 3.2 ⚠ A list of paths, not `fc-list`

`fontconfig` is not everywhere: in `python:*-slim`, which half the containers
run on, there is neither it nor any fonts at all. An external command call would give a refusal
where the answer "there is nothing" is needed — and would cost a process per caption.

The order of `IMAGE_FONT_PICK_PATHS` is the order of preference: DejaVu first, it has the widest
coverage of those installed as packages. If not one known font is found — the system
directories are walked, but no more than `IMAGE_FONT_PICK_SCAN_MAX` files: on a
machine with an office suite there are thousands of fonts, and walking them all for three words is
seconds per frame.

Measurement: the first call 100 ms (reading the file), the next ten — 2 ms. No cache is
needed.

### 3.3 No font in the image — and that is the ordinary case

`python:*-slim` arrives without a single font. A project that captions
images needs a line in the dockerfile:

```dockerfile
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
```

A megabyte and a half. Without it `image_font_pick` honestly returns the built-in font, and
`image_font_pick_covers` — `False` for non-Latin text, and the caller decides: write in Latin or not write
at all.

## 4. Known problems

1. **Drawing without asking `image_font_pick_covers`** — empty rectangles instead of
   the caption, visible only on the finished picture
2. **`.tobytes()` on the mask** — an `AttributeError` inside `try`, and the caption
   silently vanishes everywhere
3. **Hoping for `fc-list`** — the slim image has none
4. **Walking every system font** — seconds per frame where milliseconds
   are needed

<!-- docs_lint:synced — written by docs_lint, do not edit
page          88264c86
image_font_pick 687cde95
-->
