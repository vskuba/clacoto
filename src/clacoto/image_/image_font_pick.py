"""A font you can write this very text with: find one installed on the system.

Search: pick a system font for a caption, font that covers this text, check font coverage by raster, caption font for Pillow drawing.

There is nothing to caption a picture with: Pillow draws only with the font it
is given, and the built-in one (`ImageFont.load_default`) knows Latin and
nothing else. A Russian caption comes out a row of empty boxes — and this
shows not in code but in the finished frame, once it has already left to the
human.

```python
from image_.image_font_pick import image_font_pick, image_font_pick_covers

font = image_font_pick(28, 'Step 7')
draw.text((x, y), 'Step 7', font=font)
# for a non-Latin caption ask first: image_font_pick_covers(font, caption) —
# False means empty boxes, draw a Latin fallback instead
```

The picker is universal image-rendering groundwork, not font forensics: it
lived in `font_` as `font_pick` and moved here when the `patterns` domain
prepared to graduate (`docs/ecosystem.md` — the base never reads a domain).
The old address `font_.font_pick` re-exports these names for the callers that
have not migrated.

## ⚠⚠ Coverage is checked BY RASTER, not by the cmap table

`font_coverage` (the `font_` package) answers the same question better, but
it needs a file path and `fontTools` — and Pillow's built-in font has no file
at all. Here the drawing is compared: a symbol the font lacks draws with the
same ".notdef" as a knowingly absent sign from the private area. The trick
works for any font, the built-in included, and drags no dependency beyond Pillow.

## ⚠ A path list, not `fc-list`

`fontconfig` is not everywhere: in `python:*-slim`, which half of the
containers run on, there is neither it nor any fonts at all. Calling an
external command would error out where the answer "there is nothing" is
needed — and cost a process per caption.
"""

import pathlib

# Where to look for fonts. ⚠ The order is an order of preference: DejaVu
# first, it has the widest coverage among packaged ones (Cyrillic, Greek,
# signs). Then — what is met in images and on developers' machines.
IMAGE_FONT_PICK_PATHS = (
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
    '/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf',
    '/usr/share/fonts/truetype/freefont/FreeSans.ttf',
    '/usr/share/fonts/TTF/DejaVuSans.ttf',
    '/Library/Fonts/Arial Unicode.ttf',
    '/System/Library/Fonts/Supplemental/Arial.ttf',
    'C:/Windows/Fonts/arial.ttf',
)

# Directories we walk when no known path fit. ⚠ Walking is the second
# queue, not the first: it costs hundreds of disk calls, and the known paths
# cover nine cases out of ten.
IMAGE_FONT_PICK_DIRS = (
    '/usr/share/fonts',
    '/usr/local/share/fonts',
)

# How many files we look at while walking. ⚠ A limit is mandatory: a
# machine with an office suite has thousands of fonts, and scanning them all
# for a three-word caption is seconds per frame.
IMAGE_FONT_PICK_SCAN_MAX = 60

# A sign fonts never have: the Unicode private area. Its raster is the
# ".notdef" sample the checked symbols are compared against.
IMAGE_FONT_PICK_ABSENT = '\ue000'


def image_font_pick(size: int, text: str = ''):
    """A font of the needed size, able to write `text` where possible.

    Search: pick a font for a caption, system font by text coverage, Pillow font with a built-in fallback.

    Args:
        size: the size in points.
        text: what we mean to write; empty — any font will do.

    Returns:
        A Pillow font object. **Always** — if nothing fitting was found, the
        built-in one comes back: a Latin caption beats refusing to draw the frame.

    ⚠⚠ Check the result with `image_font_pick_covers` if the text is not Latin. The
    built-in font does not know Cyrillic and draws empty boxes — silently, and
    you will see it on the finished picture.

    Raises:
        RuntimeError: no Pillow.
    """
    font_mod = _pillow_font()

    for path in IMAGE_FONT_PICK_PATHS:
        font = _font_load(path, size)
        if font and (not text or image_font_pick_covers(font, text)):
            return font

    for path in _font_scan():
        font = _font_load(path, size)
        if font and (not text or image_font_pick_covers(font, text)):
            return font

    # ⚠ the built-in supports `size` since Pillow 10.1; on an old version a
    # tiny raster font comes back, and that beats a refusal.
    try:
        return font_mod.load_default(size=size)
    except TypeError:
        return font_mod.load_default()


def image_font_pick_covers(font, text: str) -> bool:
    """Whether the font can write this text; `False` — there will be boxes.

    Search: does the font cover this text, raster coverage check, empty boxes instead of letters.

    ⚠ A comparison of rasters, not of symbol tables: see the module header.
    Spaces and newlines are skipped — they have no visible glyph, and
    ".notdef" does not threaten them.

    ⚠ Does not throw on a strange font: answers `False`. The question is asked
    to pick a caption, not to get a refusal mid-drawing.
    """
    if not text:
        return True

    # ⚠ `bytes(...)`, not `.tobytes()`: `getmask` returns `ImagingCore`, which
    # has no such method — but has the buffer protocol. The error is quiet, the
    # `except` below catches it and answers "does not cover" for any font.
    try:
        absent = bytes(font.getmask(IMAGE_FONT_PICK_ABSENT))
        for one in set(text):
            if one.isspace():
                continue
            if bytes(font.getmask(one)) == absent:
                return False
    except Exception:  # noqa: BLE001 — a caption is not worth a run
        return False

    return True


# ── implementation details ─────────────────────────────────────────────────

def _pillow_font():
    """Pillow's `ImageFont` module; without it a worded refusal, not `ImportError`."""
    try:
        from PIL import ImageFont
    except ImportError as fault:
        raise RuntimeError('the caption needs Pillow: pip install Pillow') \
            from fault

    return ImageFont


def _font_load(path: str, size: int):
    """A font by path; no file or not a font — `None`, no refusal."""
    try:
        return _pillow_font().truetype(path, size)
    except Exception:  # noqa: BLE001 — we scan candidates, not crash
        return None


def _font_scan() -> list:
    """Fonts from system directories, no more than `IMAGE_FONT_PICK_SCAN_MAX`.

    ⚠ Sorting by name is needed not for beauty but for repeatability: without
    it the walking order depends on the file system, and the caption would
    change its typeface from machine to machine.
    """
    out = []
    for where in IMAGE_FONT_PICK_DIRS:
        root = pathlib.Path(where)
        if not root.is_dir():
            continue
        for one in sorted(root.rglob('*.tt[fc]')):
            out.append(str(one))
            if len(out) >= IMAGE_FONT_PICK_SCAN_MAX:
                return out

    return out
