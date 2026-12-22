"""
A glass tile: a transparent webp with a translucent plate and a rim.

Search: glass tile as transparent webp, translucent plate with a rim, bake a glass panel image
Documentation: image_glass

For interface clones where glass lies over a live background: the card is
translucent and its color follows the wallpaper — an opaque baked image cannot
do that and shows as a blot on the dark phase. We print RGBA: fully
transparent outside the rounding, inside a fill of color F with alpha a, along
the contour an optional dark rim, masked as "outer contour minus inner". Over
the base, when a source is given (`ink`), we lay the dump's glyphs and text
masked by luma: the card background (the field's luma median) yields exactly
zero, darkening beyond offset grows to full opacity — otherwise a bright dump
stripe drags the tone of half the card.

The fill is chosen from the original's measured delta by the glass contract
`delta = a * (F - bg)` — `image_tone_glass_solve`; the clone is verified with a
live shot — `image_tone_glass_verify` (`clacoto-tools/docs/tool/image_tone.md`).

Rakes baked into the code:
- lossy WebP at low alpha gives dark fringe along the rounding — we save with
  lossless=True, exact=True;
- RGB under alpha=0 is painted with the fill color, not left black — insurance
  against premultiply interpretation;
- Pillow draws the rounding harshly while the live edge is soft (4-5 px): the
  mask is drawn at SS-fold supersampling and shrunk with BOX;
- compositing uses the module-level `Image.alpha_composite(base, over)`: the
  method `.alpha_composite` returns nothing and ruins the base in place; and
  after it the RGB under full transparency must be tinted again — compositing
  zeroes it, which is what `_fill_under_alpha` does.
"""
import os

import numpy as np
from PIL import Image, ImageDraw

IMAGE_GLASS_SS = 4            # mask supersampling: the edge stays soft after shrinking
IMAGE_GLASS_INK_OFFSET = 10   # darkening from the card background where glyphs start getting alpha
IMAGE_GLASS_INK_SLOPE = 30.0  # and this much darker than the background a glyph is fully opaque


def image_glass_rounded_mask(size, rects, radius, ss=IMAGE_GLASS_SS) -> np.ndarray:
    """
    A rounded-rectangle mask, float 0..1, antialiased at the edges.

    Search: rounded rectangle mask antialiased, float mask of a rounded rect, rounded corner mask

    Drawn at ss-fold resolution and shrunk with BOX: Pillow draws the radius
    as a hard arc while the live glass edge is soft, and a hard mask on a
    translucent plate reads as stairs along the rounding.

    Args:
        size: the canvas's (w, h).
        rects: [(x0, y0, x1, y1), …] — plates in canvas pixels.
        radius: corner rounding, px.
        ss: the mask's supersampling, `IMAGE_GLASS_SS`.

    Returns:
        np.ndarray (h, w) float 0..1; zeros outside the plates.

    Raises:
        ValueError: a rect does not lie in the canvas.
    """
    w, h = (int(v) for v in size)
    big = Image.new('L', (w * ss, h * ss), 0)
    draw = ImageDraw.Draw(big)
    r = int(radius) * ss
    for rect in rects:
        x0, y0, x1, y1 = (int(v) for v in rect)
        if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
            raise ValueError(f'rect {tuple(rect)} does not lie in the canvas {w}x{h}')
        draw.rounded_rectangle([x0 * ss, y0 * ss, x1 * ss, y1 * ss], radius=r, fill=255)
    return np.asarray(big.resize((w, h), Image.BOX), dtype=np.float64) / 255.0


def image_glass_rim_mask(size, rects, radius, rim_w=2, ss=IMAGE_GLASS_SS) -> np.ndarray:
    """
    A contour mask of width `rim_w`: the outer mask minus the inner one.

    Search: contour mask of a given rim width, outer minus inner mask, rim ring mask

    The inner rectangle is shifted rim_w toward the center and has radius
    radius - rim_w (rounded-inset arithmetic); where the radius is below twice
    the rim width the inner one takes zero radius, otherwise the arc would
    have eaten the rim at the corners.
    """
    outer = image_glass_rounded_mask(size, rects, radius, ss=ss)
    inner_rects = [(x0 + rim_w, y0 + rim_w, x1 - rim_w, y1 - rim_w)
                   for x0, y0, x1, y1 in rects]
    inner = image_glass_rounded_mask(size, inner_rects, max(radius - rim_w, 0), ss=ss)
    return np.clip(outer - inner, 0, 1)


def image_glass_plate(size, rects, fill, radius=0, rim=None, rim_w=2,
                      ss=IMAGE_GLASS_SS) -> Image.Image:
    """
    The RGBA glass base: translucent plates with a rim, a transparent background.

    Search: rgba glass base with translucent plates, glass plate with rim on transparent background, build the glass base

    Args:
        size: the canvas's (w, h).
        rects: [(x0, y0, x1, y1), …] — the plates.
        fill: (r, g, b, a) — the plate's color and alpha 0..255; without alpha — 255.
        radius: corner rounding, px.
        rim: (r, g, b, a) — the rim; None or zero alpha — no rim.
        rim_w: the rim's width, px.
        ss: the masks' supersampling.

    Returns:
        PIL RGBA; under full transparency RGB is the fill color (premultiply
        insurance), alpha outside the plates is exactly 0.

    Raises:
        ValueError: fill without channels or the plate's alpha outside 0..255.
    """
    f = _color(fill, 'fill')
    if not 0 <= f[3] <= 255:
        raise ValueError(f'fill alpha outside 0..255: {fill!r}')
    w, h = (int(v) for v in size)
    mask = image_glass_rounded_mask(size, rects, radius, ss=ss)
    base = np.zeros((h, w, 4), dtype=np.uint8)
    base[:, :, :3] = f[:3]                       # under alpha — the fill color, not black
    base[:, :, 3] = (mask * f[3]).astype(np.uint8)
    out = Image.fromarray(base, 'RGBA')
    if rim is not None:
        r = _color(rim, 'rim')
        if r[3] > 0 and rim_w > 0:
            rim_layer = np.zeros((h, w, 4), dtype=np.uint8)
            rim_layer[:, :, :3] = r[:3]
            rim_m = image_glass_rim_mask(size, rects, radius, rim_w=rim_w, ss=ss)
            rim_layer[:, :, 3] = (rim_m * r[3]).astype(np.uint8)
            out = Image.alpha_composite(out, Image.fromarray(rim_layer, 'RGBA'))
    return _fill_under_alpha(out, f)


def image_glass_bake(src, out, rects, fill, radius=0, rim=None, rim_w=2, ink=True,
                     ink_offset=IMAGE_GLASS_INK_OFFSET, ink_slope=IMAGE_GLASS_INK_SLOPE,
                     crop=None, ss=IMAGE_GLASS_SS) -> dict:
    """Bake the tile: the base plus (optionally) the dump's glyphs — and save webp.

    Search: bake the tile with optional glyphs and save webp, bake glass tile to webp, render and save the glass tile

    The source gives the canvas size, the crop and (with ink=True) the glyph
    layer: inside each plate, pixels darker than its background by
    `ink_offset` get alpha, reaching full at `ink_offset + ink_slope` below the
    plate's field luma median; the card background yields exactly zero and does
    not spoil the plate's tone. Layers are glued with `Image.alpha_composite`,
    always saved lossless+exact (see the module docstring's rakes).

    Args:
        src: a path to the source image (a screen dump, the wanted region's frame).
        out: the file to write webp into.
        rects, fill, radius, rim, rim_w, ss: as in `image_glass_plate`.
        ink: False — the base only, no glyphs lifted.
        ink_offset, ink_slope: the glyph mask by luma.
        crop: (x0, y0, x1, y1) — cropping the source before baking (e.g. to
            drop the dump's status bar).
        ss: the masks' supersampling.

    Returns:
        {'out', 'size', 'bytes', 'alpha_share' — the share of pixels with
         alpha > 0, 'rects'}; the share is a check that the plate is on the
         canvas at all.

    Raises:
        ValueError: a rect does not lie in the canvas; fill/rim are not colors.
    """
    img = Image.open(src)
    if crop is not None:
        img = img.crop(tuple(int(v) for v in crop))
    arr = np.asarray(img.convert('RGB'), dtype=np.float64)
    plate = image_glass_plate(img.size, rects, fill, radius=radius, rim=rim,
                              rim_w=rim_w, ss=ss)
    canvas = plate
    if ink:
        mask = image_glass_rounded_mask(img.size, rects, radius, ss=ss)
        layer = np.zeros((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
        for x0, y0, x1, y1 in rects:
            x0, y0, x1, y1 = int(x0), int(y0), int(x1), int(y1)
            crop_arr = arr[y0:y1, x0:x1]
            lum = crop_arr.mean(axis=2)
            field = float(np.median(lum))        # the field background: the luma mode inside the plate
            m = np.clip((field - lum - ink_offset) / float(ink_slope), 0, 1)
            m *= mask[y0:y1, x0:x1]              # glyphs stay inside the rounding
            blk = layer[y0:y1, x0:x1]
            blk[:, :, :3] = crop_arr.astype(np.uint8)
            blk[:, :, 3] = (m * 255).astype(np.uint8)
        canvas = Image.alpha_composite(canvas, Image.fromarray(layer, 'RGBA'))
    canvas = _fill_under_alpha(canvas, _color(fill, 'fill'))
    canvas.save(out, 'WEBP', lossless=True, exact=True)
    a = np.asarray(canvas.getchannel('A'), dtype=np.int64)
    return {'out': out, 'size': img.size, 'bytes': os.path.getsize(out),
            'alpha_share': round(float((a > 0).mean()), 4), 'rects': list(rects)}


def main() -> None:
    """CLI: `python -m image_.image_glass <src> <out> --rects --fill …` — no subcommands.

    Search: glass tile from the command line, bake a glass tile as cli, run glass baking in the shell
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='A glass tile: transparent webp with a translucent plate, '
                    'a rim and glyphs from the dump.')
    ap.add_argument('src', help='the source image (a screen dump)')
    ap.add_argument('out', help='the file to write webp into')
    ap.add_argument('--rects', required=True, help='plates: x0,y0,x1,y1 separated by ;')
    ap.add_argument('--fill', required=True, help='fill r,g,b,a (alpha 0..255)')
    ap.add_argument('--radius', type=int, default=0, help='corner rounding, px')
    ap.add_argument('--rim', default='', help='rim r,g,b,a; empty — no rim')
    ap.add_argument('--rim-w', type=int, default=2, help='the rim width, px')
    ap.add_argument('--no-ink', action='store_true', help='do not lift glyphs, the base only')
    ap.add_argument('--ink-offset', type=float, default=IMAGE_GLASS_INK_OFFSET,
                    help='darkening from the card background where alpha appears')
    ap.add_argument('--ink-slope', type=float, default=IMAGE_GLASS_INK_SLOPE,
                    help='this much darker still — the glyph is opaque')
    ap.add_argument('--crop', default='', help='source crop x0,y0,x1,y1')
    ap.add_argument('--ss', type=int, default=IMAGE_GLASS_SS, help='mask supersampling')
    ns = ap.parse_args()

    try:
        res = image_glass_bake(ns.src, ns.out, _rects(ns.rects),
                               tuple(int(v) for v in ns.fill.split(',')),
                               radius=ns.radius,
                               rim=tuple(int(v) for v in ns.rim.split(',')) if ns.rim else None,
                               rim_w=ns.rim_w, ink=not ns.no_ink,
                               ink_offset=ns.ink_offset, ink_slope=ns.ink_slope,
                               crop=tuple(int(v) for v in ns.crop.split(',')) if ns.crop else None,
                               ss=ns.ss)
        print(f'{res["out"]}: {res["size"][0]}×{res["size"][1]}, alpha>0 share '
              f'{res["alpha_share"]:.3f}, {res["bytes"]} B')
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')


def _fill_under_alpha(img: Image.Image, fill) -> Image.Image:
    """Under full transparency — the fill color, not black: premultiply insurance."""
    a = np.array(img.convert('RGBA'))  # not asarray: PIL's buffer is read-only, edits need a copy
    a[a[:, :, 3] == 0, :3] = _color(fill, 'fill')[:3]
    return Image.fromarray(a, 'RGBA')


def _color(value, name) -> tuple:
    """The color (r, g, b, a) from a triple or a quadruple; without alpha — 255."""
    parts = tuple(int(v) for v in value)
    if len(parts) not in (3, 4):
        raise ValueError(f'{name} — (r, g, b) or (r, g, b, a), got {value!r}')
    return parts if len(parts) == 4 else parts + (255,)


def _rects(raw) -> list:
    """The plate list from a string 'x0,y0,x1,y1;x0,y0,x1,y1' or from a list of tuples."""
    if isinstance(raw, str):
        raw = [tuple(int(v) for v in part.split(',')) for part in raw.split(';') if part.strip()]
    return [tuple(int(v) for v in rect) for rect in raw]


if __name__ == '__main__':
    main()
