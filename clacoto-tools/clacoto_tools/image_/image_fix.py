"""
Screenshot-frame repair: erasing baked-in text, two-dimensional glass
clean-up (inpaint), flat window fill, PII-window blur, stroke-to-alpha.

Search: screenshot frame repair, erase baked text inpaint fill blur, clean up a screenshot frame
Documentation: image_fix

The operations needed every time a screenshot becomes a clone's backing:
text on the backing must not be edited — it must be erased and live text
laid over it (`image_fix_erase`), a slot window with a baked photo gets the
measured backing color (`image_fix_fill`), and a handwritten signature off a
light background must be torn into an alpha PNG so CSS can put it over the
live backing (`image_fix_strokes`).

Erasing is not "paint with the mean": page and card backgrounds carry a slow
gradient, and a flat patch on a wide window shows at the edge. A window row
is filled by linear interpolation between the medians of thin edge bands on
the left and right (top/bottom with `axis='v'`): the median does not pull
toward the dark from neighboring type inside the band, and the interpolation
continues the gradient. When the window's tone is known better than the
donors' (a photo slot of the backing color, a field placeholder) — a flat
fill is more honest than interpolation, that is `image_fix_fill`. When the
window's background changes along both axes (the slanted gradient of a glass
card), a one-dimensional continuation is not enough — `image_fix_inpaint`
continues it from all four sides (Coon patch) and adds gaussian grain: a
cleaned window must not look like frosted glass over the live noise of the
backing.

Alpha runs through any repair: erase and fill live in RGB, the frame's
transparency comes back untouched. Losing alpha silently means a blackened
matte backing on a live CSS background instead of transparent regions.

Window measures follow `image_scan` rules: a window must leave outside a band
of clean background at least `edge` wide, or there is nothing to interpolate.
"""
import argparse
import os

import numpy as np
from PIL import Image

from clacoto_tools.image_.image_layout import image_layout_alpha


# Width of the edge band the median is taken from: 4-8 px is enough for the
# background tone and already narrow enough not to catch neighboring text.
IMAGE_FIX_EDGE = 6

# Re-save quality for lossy formats: webp q92 is indistinguishable from an
# interface screenshot's original and does not sprinkle artifacts at the patch edge.
IMAGE_FIX_QUALITY = 92

# The alpha threshold and span for a stroke: alpha = (hi − lum) * 255 / span.
# Lighter than hi — transparent; the span of the stroke's luma down to black is
# the whole alpha range (for a ballpoint signature on white paper ~150/120).
IMAGE_FIX_STROKE_HI = 150
IMAGE_FIX_STROKE_SPAN = 120

# The fill's edge, px: the fill tone is continuous with the surroundings (the
# window is filled with the measured backing color), the fade only hides the
# ±1 px edge shift of lossy compression — a wider edge would itself become a
# visible band.
IMAGE_FIX_FILL_FEATHER = 2.0

# The patch grain, σ in the 0-255 channels: screenshot glass is not flat —
# lossy compression and sensor noise leave live grain in even zones; a flat
# patch over it looks like frosted glass. σ 2.8 was measured from the residual
# spread of even zones of a government service app's cards; 0 — no noise.
IMAGE_FIX_INPAINT_SIGMA = 2.8

# The gaussian sigma for PII blur, px: 9 chews 11-px email text into
# illegible strokes at 1:1 frame scale and keeps the layout around the window
# readable.
IMAGE_FIX_BLUR_RADIUS = 9


def image_fix_erase(path, out, boxes, edge=IMAGE_FIX_EDGE, axis='h',
                    quality=IMAGE_FIX_QUALITY) -> dict:
    """
    Erase rectangles, filling them with the background's continuation.

    Search: erase rectangles filling with background, remove baked in text from a frame, erase by background continuation

    Args:
        path: the source image.
        out: where to save (format by extension; quality for webp/jpeg).
        boxes: [(x0, y0, x1, y1)] — windows in the PIL convention (x1, y1 exclusive).
        edge: the donor edge-band width, px.
        axis: 'h' — interpolation along rows from the left/right bands, 'v' —
            along columns from the top/bottom ones. Chosen by the direction of
            the background's own gradient and the window shape (a tall narrow
            text window — 'v').
        quality: the lossy formats' quality.

    Returns:
        {'file', 'out', 'boxes': how many windows were erased}.

    Raises:
        ValueError: the window has no edge band at all (it covers the whole frame)
            — there is no background continuation, nothing to erase with.
    """
    img = Image.open(path)
    # Alpha lives apart from the repair and from any source mode (RGBA, LA,
    # P with transparency): erase touches only RGB. LA and P become RGBA on
    # output — otherwise Pillow silently returns RGB and the transparency burns
    # into a matte backing.
    has_alpha = 'A' in img.mode or (img.mode == 'P'
                                    and 'transparency' in img.info)
    alpha = np.asarray(img.convert('RGBA'))[:, :, 3] if has_alpha else None
    arr = np.asarray(img.convert('RGB'), dtype=np.int32)
    h, w = arr.shape[:2]
    for box in boxes:
        x0, y0 = max(int(box[0]), 0), max(int(box[1]), 0)
        x1, y1 = min(int(box[2]), w), min(int(box[3]), h)
        if x0 >= x1 or y0 >= y1:
            continue
        if axis == 'h':
            left = arr[y0:y1, max(x0 - edge, 0):x0]
            right = arr[y0:y1, x1:min(x1 + edge, w)]
            med_axis = 1   # the median across the band's width — its own number per row
            # the median answers for the level in the band's middle, so the line
            # runs "left center — right center": at the window edge you get the
            # background value, not one shifted by half a band
            lo = (max(x0 - edge, 0) + x0 - 1) / 2.0
            hi = (x1 + min(x1 + edge, w) - 1) / 2.0
            u = np.arange(x0, x1, dtype=np.float64)
            u = ((u - lo) / (hi - lo) if hi > lo else np.zeros_like(u)
                 ).reshape(1, x1 - x0, 1)
        else:
            left = arr[max(y0 - edge, 0):y0, x0:x1]
            right = arr[y1:min(y1 + edge, h), x0:x1]
            med_axis = 0   # along the band's height — its own number per column
            lo = (max(y0 - edge, 0) + y0 - 1) / 2.0
            hi = (y1 + min(y1 + edge, h) - 1) / 2.0
            u = np.arange(y0, y1, dtype=np.float64)
            u = ((u - lo) / (hi - lo) if hi > lo else np.zeros_like(u)
                 ).reshape(y1 - y0, 1, 1)
        l_a = np.median(left, axis=med_axis, keepdims=True) if left.size else None
        r_a = np.median(right, axis=med_axis, keepdims=True) if right.size else None
        if l_a is None and r_a is None:
            raise ValueError(f'the window {tuple(box)} covers the whole frame — '
                             f'no background edges, nothing to interpolate from')
        if l_a is None or r_a is None:
            # the donor is on one side only (the window at the frame edge): the
            # background continuation is its level; there is nothing to interpolate between
            arr[y0:y1, x0:x1] = np.round(
                l_a if l_a is not None else r_a).astype(np.int32)
            continue
        arr[y0:y1, x0:x1] = np.round(l_a + (r_a - l_a) * u).astype(np.int32)
    result = Image.fromarray(arr.astype('uint8'), 'RGB')
    if alpha is not None:
        result = Image.merge('RGBA', (*result.split(),
                                      Image.fromarray(alpha, 'L')))
    result.save(out, **_save_kwargs(out, quality))
    return {'file': path, 'out': out, 'boxes': len(boxes)}


def image_fix_inpaint(path, out, boxes, edge=IMAGE_FIX_EDGE,
                      sigma=IMAGE_FIX_INPAINT_SIGMA,
                      quality=IMAGE_FIX_QUALITY) -> dict:
    """
    Erase rectangles by two-dimensional background continuation (Coon patch) with grain.

    Search: erase by two dimensional background continuation, coon patch inpaint with grain, inpaint a rectangle

    When one-directional erase is unfair: the window's background changes along
    both axes (glass cards with a slanted gradient, ticker bands), and a patch
    interpolated along one axis combs the gradient. Here each of the window's
    four sides gives its own scalar median from the adjacent donor band of
    width `edge` (a scalar per channel: np.median over axis=-1 on RGBA would
    collapse the channels into one number, hence reshape to (-1, ch)), corners
    — from diagonal squares, the interior — bilinear Coon (corner terms remove
    the jump where the sides run into each other). The noise is gaussian σ over
    RGB channels, alpha is never touched: glass is not flat, a patch without
    grain looks like frosted glass. A side's donor is missing (window at the
    frame edge) — the side takes the mean of the available ones; not a single
    side — ValueError. The grain is deterministic (seed 0): the same picture
    and windows give the same byte-for-byte output.
    """
    img = Image.open(path)
    has_alpha = 'A' in img.mode or (img.mode == 'P'
                                    and 'transparency' in img.info)
    alpha = np.asarray(img.convert('RGBA'))[:, :, 3] if has_alpha else None
    arr = np.asarray(img.convert('RGB'), dtype=np.float64)
    h, w = arr.shape[:2]
    rng = np.random.default_rng(0)
    for box in boxes:
        x0, y0 = max(int(box[0]), 0), max(int(box[1]), 0)
        x1, y1 = min(int(box[2]), w), min(int(box[3]), h)
        if x0 >= x1 or y0 >= y1:
            continue
        sides = [arr[y0:y1, max(x0 - edge, 0):x0],      # left
                 arr[y0:y1, x1:min(x1 + edge, w)],      # right
                 arr[max(y0 - edge, 0):y0, x0:x1],      # top
                 arr[y1:min(y1 + edge, h), x0:x1]]      # bottom
        vals = [_med3(s) if s.size else None for s in sides]
        got = [v for v in vals if v is not None]
        if not got:
            raise ValueError(f'the window {tuple(box)} covers the whole frame — '
                             f'no background edges, nothing to continue with')
        base = np.mean(got, axis=0)
        l, r, t, b = (v if v is not None else base for v in vals)

        def _corner(region, a, c):
            # the corner comes from the diagonal square; at the frame edge there is none,
            # take the mean of the two adjacent sides (already substituted)
            reg = np.asarray(region)
            return _med3(reg) if reg.size else (a + c) / 2.0

        c_tl = _corner(arr[max(y0 - edge, 0):y0, max(x0 - edge, 0):x0], l, t)
        c_tr = _corner(arr[max(y0 - edge, 0):y0, x1:min(x1 + edge, w)], r, t)
        c_bl = _corner(arr[y1:min(y1 + edge, h), max(x0 - edge, 0):x0], l, b)
        c_br = _corner(arr[y1:min(y1 + edge, h), x1:min(x1 + edge, w)], r, b)
        bh, bw = y1 - y0, x1 - x0
        # pixel centers in 0..1: a side's level answers for its donor band's center,
        # but the sides here are scalars and the background continuation is linear,
        # the half-pixel shift on wide windows outweighs the accuracy saving
        u = ((np.arange(bw) + 0.5) / bw).reshape(1, bw, 1)
        v = ((np.arange(bh) + 0.5) / bh).reshape(bh, 1, 1)
        patch = ((1 - u) * l + u * r + (1 - v) * t + v * b
                 - ((1 - u) * (1 - v) * c_tl + (1 - u) * v * c_bl
                    + u * (1 - v) * c_tr + u * v * c_br))
        if sigma > 0:
            patch = patch + rng.normal(0.0, sigma, patch.shape)
        arr[y0:y1, x0:x1] = patch
    result = Image.fromarray(
        np.clip(np.round(arr), 0, 255).astype('uint8'), 'RGB')
    if alpha is not None:
        result = Image.merge('RGBA', (*result.split(),
                                      Image.fromarray(alpha, 'L')))
    result.save(out, **_save_kwargs(out, quality))
    return {'file': path, 'out': out, 'boxes': len(boxes), 'sigma': sigma}


def image_fix_fill(path, out, boxes, color, radius=0,
                   feather=IMAGE_FIX_FILL_FEATHER,
                   quality=IMAGE_FIX_QUALITY) -> dict:
    """
    Fill windows with a flat measured color; rounding by a `radius` arc.

    Search: fill windows with a flat measured color, flat fill with rounded corners, fill a region with color

    The middle ground between erase and painting "by eye", when the window's
    tone is known better than erase's donors: a photo slot of the backing
    color, a form-field placeholder. The mask is the signed distance to a
    rounded rectangle (`image_layout_alpha`): without the arc on a rounded
    window a flat patch gives away a white halo outside the corners and a
    color band under it. The source's alpha passes through as in erase.

    Args:
        path: the source image.
        out: where to save (format by extension; quality for webp/jpeg).
        boxes: [(x0, y0, x1, y1)] — windows in the PIL convention (x1, y1 exclusive).
        color: '#rrggbb' or (r, g, b) 0-255.
        radius: the window's corner radius, px; never more than half the short
            side — clamped.
        feather: the mask's soft-edge width, px.
        quality: the lossy formats' quality.

    Returns:
        {'file', 'out', 'boxes': how many windows were filled, 'color': (r, g, b)}.

    Raises:
        ValueError: the color is neither '#rrggbb' nor a triple of numbers.
    """
    img = Image.open(path)
    has_alpha = 'A' in img.mode or (img.mode == 'P'
                                    and 'transparency' in img.info)
    alpha = np.asarray(img.convert('RGBA'))[:, :, 3] if has_alpha else None
    rgb = np.asarray(img.convert('RGB'), dtype=np.float32)
    h, w = rgb.shape[:2]
    col = np.array(_fill_rgb(color), dtype=np.float32)
    for box in boxes:
        x0, y0 = max(int(box[0]), 0), max(int(box[1]), 0)
        x1, y1 = min(int(box[2]), w), min(int(box[3]), h)
        if x0 >= x1 or y0 >= y1:
            continue
        # a radius past the short side runs into a degenerate mask
        r = min(float(radius), (x1 - x0) / 2.0, (y1 - y0) / 2.0)
        m = image_layout_alpha(h, w, (x0, y0, x1, y1), r,
                               float(feather))[:, :, None] / 255.0
        rgb = rgb * (1 - m) + col * m
    result = Image.fromarray(
        np.clip(np.round(rgb), 0, 255).astype('uint8'), 'RGB')
    if alpha is not None:
        result = Image.merge('RGBA', (*result.split(),
                                      Image.fromarray(alpha, 'L')))
    result.save(out, **_save_kwargs(out, quality))
    return {'file': path, 'out': out, 'boxes': len(boxes),
            'color': tuple(int(v) for v in col)}


def image_fix_blur(path, out, boxes, radius=IMAGE_FIX_BLUR_RADIUS,
                   quality=IMAGE_FIX_QUALITY) -> dict:
    """
    Blur the frame's windows — PII behind frosted glass, layout stays readable.

    Search: blur windows to hide pii, frosted glass over private data, blur a region keeping layout

    A back-office screenshot is evidence, and evidence with clients' emails
    and cards open is not handed out. A black plate hides the fact ("something
    was here"), a gaussian blob keeps the value's length and place: you see
    the header holds an operator address, you cannot read it. Hence blur, not
    fill.

    Args:
        path: the source image.
        out: where to save (usually the same file — an in-place repair).
        boxes: [(x0, y0, x1, y1)] — windows in the PIL convention (x1, y1 exclusive).
            Each window is blurred together with its neighbors (under the hood a
            3σ band joins the window, the repair does not reach outside): a letter
            flush with the window edge does not stay readable even if the window
            was taken tight to the text.
        radius: the gaussian sigma, px. 9 — an 11-px email address becomes
            illegible when the 1:1 scale is kept.
        quality: the lossy formats' quality.

    Returns:
        {'file', 'out', 'boxes': how many windows were blurred, 'radius'}.
    """
    from PIL import ImageFilter

    img = Image.open(path)
    has_alpha = 'A' in img.mode or (img.mode == 'P' and 'transparency' in img.info)
    alpha = np.asarray(img.convert('RGBA'))[:, :, 3] if has_alpha else None
    rgb = img.convert('RGB')
    n = 0
    pad = 3 * radius  # the gaussian's footing ≈3σ: the window is blurred WITH ITS SURROUNDING —
    # without the margin the crop filters within itself, the pixel edge stretches,
    # and a letter at the window edge stays readable; a window "tight to the letters" is no excuse
    for box in boxes:
        x0, y0 = max(int(box[0]), 0), max(int(box[1]), 0)
        x1, y1 = min(int(box[2]), rgb.width), min(int(box[3]), rgb.height)
        if x0 >= x1 or y0 >= y1:
            continue
        px0, py0 = max(x0 - pad, 0), max(y0 - pad, 0)
        px1, py1 = min(x1 + pad, rgb.width), min(y1 + pad, rgb.height)
        region = rgb.crop((px0, py0, px1, py1)).filter(ImageFilter.GaussianBlur(radius))
        rgb.paste(region.crop((x0 - px0, y0 - py0, x1 - px0, y1 - py0)), (x0, y0))
        n += 1
    result = rgb
    if alpha is not None:
        result = Image.merge('RGBA', (*result.split(),
                                      Image.fromarray(alpha, 'L')))
    result.save(out, **_save_kwargs(out, quality))
    return {'file': path, 'out': out, 'boxes': n, 'radius': radius}


def image_fix_strokes(path, out, box, hi=IMAGE_FIX_STROKE_HI,
                      span=IMAGE_FIX_STROKE_SPAN, color=(0, 0, 0)) -> dict:
    """
    A dark stroke off a light background into RGBA: alpha is linear in the stroke's luma.

    Search: dark stroke off light background into rgba, stroke to alpha by luma, extract strokes as transparency

    A photo of a signature or a stamp on light paper: RGB((hi − lum)·255/span)
    goes into alpha, the stroke itself is painted `color`. The edge's
    antialiasing turns into smooth alpha automatically — the same formula as
    in manual keying.

    Args:
        path: the image.
        out: a PNG with alpha.
        box: (x0, y0, x1, y1) — the stroke window.
        hi: the luma lighter than which is transparent.
        span: the stroke's luma span down to fully opaque.
        color: the stroke's color in the result.

    Returns:
        {'file', 'out', 'box', 'alpha_max': int}.
    """
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    x0, y0, x1, y1 = (int(v) for v in box)
    reg = img[y0:y1, x0:x1]
    alpha = np.clip((hi - reg.mean(axis=2)) * 255 / span, 0, 255)
    alpha = np.round(alpha).astype('uint8')
    rgb = np.zeros((*alpha.shape, 3), dtype='uint8')
    for i, v in enumerate(color):
        rgb[:, :, i] = v
    out_img = Image.merge('RGBA', (*Image.fromarray(rgb, 'RGB').split(),
                                   Image.fromarray(alpha, 'L')))
    out_img.save(out)
    return {'file': path, 'out': out, 'box': tuple(int(v) for v in box),
            'alpha_max': int(alpha.max()) if alpha.size else 0}


def _med3(region):
    """The region's scalar median per channel: flatten to (-1, ch) per channel."""
    return np.median(region.reshape(-1, region.shape[-1]), axis=0)


def _fill_rgb(color) -> tuple:
    """The fill color as (r, g, b): '#rrggbb' / '#rgb' or a numeric triple 0-255."""
    if isinstance(color, str):
        t = color.strip().lstrip('#')
        if len(t) == 3:
            t = ''.join(c * 2 for c in t)
        if len(t) == 6:
            try:
                return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4))
            except ValueError:
                pass
        raise ValueError(f'color {color!r}: expected "#rrggbb" or a triple (r, g, b)')
    try:
        r, g, b = (int(v) for v in color)
    except (TypeError, ValueError):
        raise ValueError(f'color {color!r}: expected "#rrggbb" or a triple (r, g, b)') from None
    if not all(0 <= v <= 255 for v in (r, g, b)):
        raise ValueError(f'color {color!r}: channels outside 0-255')
    return (r, g, b)


def _save_kwargs(out, quality):
    ext = os.path.splitext(out)[1].lower()
    return {'quality': quality} if ext in {'.jpg', '.jpeg', '.webp'} else {}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Screenshot-frame repair')
    ap.add_argument('command', choices=['erase', 'inpaint', 'fill', 'blur', 'strokes'])
    ap.add_argument('path', help='the image')
    ap.add_argument('--out', required=True, help='where to save')
    ap.add_argument('--box', action='append', metavar='x0,y0,x1,y1',
                    help='a window, repeat per patch; strokes — one')
    ap.add_argument('--edge', type=int, default=IMAGE_FIX_EDGE,
                    help='erase/inpaint: the donor band width, px')
    ap.add_argument('--sigma', type=float, default=IMAGE_FIX_INPAINT_SIGMA,
                    help='inpaint: grain over RGB, 0 — no noise')
    ap.add_argument('--axis', default='h', choices=['h', 'v'], help='erase')
    ap.add_argument('--color', help='fill: "#rrggbb"')
    ap.add_argument('--radius', type=int, default=0, help='fill: corner rounding, px')
    ap.add_argument('--blur-radius', type=int, default=IMAGE_FIX_BLUR_RADIUS,
                    help='blur: the gaussian sigma, px')
    ap.add_argument('--feather', type=float, default=IMAGE_FIX_FILL_FEATHER,
                    help='fill: the mask soft-edge width, px')
    ap.add_argument('--quality', type=int, default=IMAGE_FIX_QUALITY)
    ap.add_argument('--hi', type=int, default=IMAGE_FIX_STROKE_HI, help='strokes')
    ap.add_argument('--span', type=int, default=IMAGE_FIX_STROKE_SPAN,
                    help='strokes')
    ns = ap.parse_args()
    try:
        if not ns.box:
            raise SystemExit('need at least one --box x0,y0,x1,y1')
        boxes = [tuple(int(v) for v in b.split(',')) for b in ns.box]
        if ns.command == 'erase':
            r = image_fix_erase(ns.path, ns.out, boxes, edge=ns.edge,
                                axis=ns.axis, quality=ns.quality)
            print(f"erased {r['boxes']} windows → {r['out']}")
        elif ns.command == 'inpaint':
            r = image_fix_inpaint(ns.path, ns.out, boxes, edge=ns.edge,
                                  sigma=ns.sigma, quality=ns.quality)
            print(f"cleaned {r['boxes']} windows (grain σ={r['sigma']}) "
                  f"→ {r['out']}")
        elif ns.command == 'fill':
            if not ns.color:
                raise SystemExit('fill needs --color "#rrggbb"')
            r = image_fix_fill(ns.path, ns.out, boxes, ns.color,
                               radius=ns.radius, feather=ns.feather,
                               quality=ns.quality)
            print(f"filled {r['boxes']} windows "
                  f"{'#%02x%02x%02x' % r['color']} → {r['out']}")
        elif ns.command == 'blur':
            r = image_fix_blur(ns.path, ns.out, boxes, radius=ns.blur_radius,
                               quality=ns.quality)
            print(f"blurred {r['boxes']} windows (σ={r['radius']}) → {r['out']}")
        else:
            r = image_fix_strokes(ns.path, ns.out, boxes[0], hi=ns.hi,
                                  span=ns.span)
            print(f"stroke {r['box']} → {r['out']} (alpha up to {r['alpha_max']})")
    except (ValueError, FileNotFoundError) as err:
        raise SystemExit(f'error: {err}')
