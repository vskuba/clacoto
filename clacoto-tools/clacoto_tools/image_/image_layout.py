"""
Frame geometry: where the background is, where the content block's border
lies, where the indicator dots are, the rounded-rectangle cutout.

Search: frame geometry, background field content border dots and cutout, measure layout of a frame
Documentation: image_layout

It answers questions that do not reduce to tone and seams: half the screen is
covered by a card yet it is the background one must know — "what color is the
wallpaper under the content" (`image_layout_bgfield`: the background field is
completed from thin side bands and the edge zones' medians, where the frame
itself shows nothing). Knowing the field also shows the reverse — "where the
content ends": the border is sought by the steepest step of |frame − field|
(`image_layout_edge`), not by a threshold: bright trivia (dots, captions)
inflates the threshold band past the real border. For carousels — "how many
dots in the row and which is active" (`image_layout_dots`). For the "live
background + image layer" build — the rounded-rectangle alpha cutout
(`image_layout_alpha`, `image_layout_cutout`).

The threshold numbers here are defaults, not truth: a concrete screen usually
wants its own windows (taken with the same `edge`/`dots` on this frame).
Measure rakes — `clacoto-tools/docs/tool/image_layout.md`.
"""
import argparse
from pathlib import Path

import numpy as np
from PIL import Image

# The side bands the background field is completed from: a share of frame width.
# 4% is a compromise: narrower — it catches the cards' rounded corners and the
# shadow under the tab bar, wider — it eats content on narrow screens.
IMAGE_LAYOUT_LBAND_FRAC = 0.04

# The background field's vertical-correction anchor zones (height fractions):
# the median bands and the point the field is pulled to. The defaults were
# taken off a full-screen mobile-app frame: the top anchor band under the
# status bar, the bottom one above the tab bar, where content usually is not.
IMAGE_LAYOUT_TOP_ROWS = (0.03, 0.10)
IMAGE_LAYOUT_TOP_ANCHOR = 0.065
IMAGE_LAYOUT_BOT_ROWS = (0.79, 0.96)
IMAGE_LAYOUT_BOT_ANCHOR = 0.87

# The height below/above which the field reaches for the bottom/top zone;
# between them the side bands' horizontal interpolation works.
IMAGE_LAYOUT_BLEND_TOP = 0.25
IMAGE_LAYOUT_BLEND_BOT = 0.755

# Profile smoothing when searching for the border (rows/columns). Off by
# default: a moving average shifts the border by window/2 (verified: the card
# glass moved from 325 to 309), while the across-band median guards against
# single noise. Turn it on only on a band where noise otherwise drowns the
# step — and remember the shift.
IMAGE_LAYOUT_EDGE_SMOOTH = 0

# The default across-axis band for the profile: the frame's center, where
# photos are least; on a real screen the window is taken over a glyph-free
# zone (rakes).
IMAGE_LAYOUT_EDGE_BAND = (0.35, 0.65)

# A column's deviation from the background field (maximum over the band) from
# which it counts as an indicator dot: on a live carousel inactive dots give
# ~10, wallpaper — units, the active one — twice more than inactive.
IMAGE_LAYOUT_DOTS_TOL = 10

# The minimum dot-blob width: below it — a single noise pixel or a JPEG
# artifact; indicator dots get as small as ~10 px.
IMAGE_LAYOUT_DOTS_MIN_W = 6

# The cutout edge fade: JPEG re-encoding shifts the picture's edge by ±1 px
# and a hard border over a live background then reads as a pale thread; an
# 8 px transition hides that difference while the edge stays sharp to the eye.
IMAGE_LAYOUT_CUT_FEATHER = 8.0


def image_layout_bgfield(src, left=None, right=None, top_rows=None,
                         top_anchor=None, bot_rows=None, bot_anchor=None,
                         blend_top=None, blend_bot=None):
    """The frame's background field: float32 (h, w, 3) — "what color the background would be here".

    Search: background field of the frame, what color the background would be here, float background field

    The side bands (4% of width at the edges by default) are untouched by
    content, their per-row medians interpolate horizontally across the whole
    width; at the top and bottom the field is pulled to the anchor zones'
    medians (under the status bar and above the tab bar by default). That is
    how the smooth background is completed under a card taking half the
    screen: without the correction, horizontal interpolation drifts from the
    real background near the top/bottom edge.

    src — a path, a PIL image or an array; window borders in pixels (numbers),
    defaults as frame fractions.
    """
    a = _to_float(src)
    h, w = a.shape[:2]
    bl = _px(left, (0.0, IMAGE_LAYOUT_LBAND_FRAC), w)
    br = _px(right, (1.0 - IMAGE_LAYOUT_LBAND_FRAC, 1.0), w)
    l = np.median(a[:, bl[0]:bl[1], :], axis=1)  # (h, 3)
    r = np.median(a[:, br[0]:br[1], :], axis=1)  # (h, 3)
    xl = 0.5 * (bl[0] + bl[1] - 1)
    xr = 0.5 * (br[0] + br[1] - 1)
    t = ((np.arange(w, dtype=np.float32) - xl) / (xr - xl))[None, :, None]
    lr = l[:, None, :] * (1 - t) + r[:, None, :] * t
    tr = _px(top_rows, IMAGE_LAYOUT_TOP_ROWS, h)
    ba = _px(bot_rows, IMAGE_LAYOUT_BOT_ROWS, h)
    top = np.median(a[tr[0]:tr[1], :, :], axis=0)
    bot = np.median(a[ba[0]:ba[1], :, :], axis=0)
    y = np.arange(h, dtype=np.float32)[:, None, None]
    b_top = _px1(blend_top, IMAGE_LAYOUT_BLEND_TOP, h)
    b_bot = _px1(blend_bot, IMAGE_LAYOUT_BLEND_BOT, h)
    wt = np.clip((b_top - y) / (b_top - tr[1]), 0, 1)
    wb = np.clip((y - b_bot) / (ba[0] - b_bot), 0, 1)
    anchor_t = _px1(top_anchor, IMAGE_LAYOUT_TOP_ANCHOR, h)
    anchor_b = _px1(bot_anchor, IMAGE_LAYOUT_BOT_ANCHOR, h)
    corr = wt * (top - lr[anchor_t])[None] + wb * (bot - lr[anchor_b])[None]
    return lr + corr


def image_layout_edge(src, ref=None, band=None, axis='y', search=None,
                      smooth=IMAGE_LAYOUT_EDGE_SMOOTH):
    """The content block's border by the steepest step of |frame − field|.

    Search: content block border by steepest step, find the content edge, border of the content block

    Returns rise_at (content starts — the response's steep rise) and fall_at
    (content ends — the steep fall) along the axis. A threshold does not apply
    here: bright trivia (a dot row, a caption) holds |frame − field| above the
    bar and drags the border along, while the step stays at the content's
    place. ref — a ready background field (`image_layout_bgfield`), by default
    computed by it; band — the window across the axis (the center 30% of the
    frame by default; on a real screen take it over a glyph-free zone).
    """
    a = _to_float(src)
    field = _to_float(ref) if ref is not None else image_layout_bgfield(a)
    d = np.abs(a - field).mean(axis=2)
    if axis == 'y':
        x0, x1 = _px(band, IMAGE_LAYOUT_EDGE_BAND, a.shape[1])
        prof = np.median(d[:, x0:x1], axis=1)
    elif axis == 'x':
        y0, y1 = _px(band, IMAGE_LAYOUT_EDGE_BAND, a.shape[0])
        prof = np.median(d[y0:y1, :], axis=0)
    else:
        raise ValueError(f"axis: expected 'y' or 'x', got {axis!r}")
    p = _moving_avg(prof, smooth) if smooth > 1 else prof
    g = np.diff(p)
    lo, hi = _px(search, (0.05, 0.95), g.shape[0])
    g = g[lo:hi]
    # The border is a next-level row: g[i] = p[i+1] − p[i], so the transition
    # between i and i+1 belongs to row i+1 (verified on the card glass).
    rise = lo + int(np.argmax(g)) + 1
    fall = lo + int(np.argmin(g)) + 1
    return {'axis': axis,
            'rise_at': int(rise), 'rise_step': round(float(g[rise - lo - 1]), 1),
            'fall_at': int(fall), 'fall_step': round(float(g[fall - lo - 1]), 1)}


def image_layout_dots(src, band, ref=None, tol=IMAGE_LAYOUT_DOTS_TOL,
                      min_width=IMAGE_LAYOUT_DOTS_MIN_W):
    """The indicator-dot row: centers, widths, peaks and the active slot.

    Search: indicator dot row centers and active slot, find the pagination dots, dot row geometry

    band = (y0, y1) — the horizontal band the dots lie in. For each column
    the maximum |frame − field| over the band is taken: a dot is thin (20 px
    in a 2400 frame), averaging over the band smears it into wallpaper.
    Columns above tol gather into continuous spans (a gap ≤ 3 px does not
    break them — AA transitions). The dot with the largest peak counts as
    active: on a live carousel the active one is twice brighter than the
    field, inactive only a few steps above noise, so a verdict by mean luma
    (argmax luma) lied, while the deviation peak separates slots reliably.
    """
    a = _to_float(src)
    field = _to_float(ref) if ref is not None else image_layout_bgfield(a)
    y0, y1 = band
    dev = np.abs(a[y0:y1] - field[y0:y1]).mean(axis=2).max(axis=0)
    dots, run = [], None
    for x, hit in enumerate(dev > tol):
        if hit:
            if run is None:
                run = [x, x]
            elif x - run[1] <= 3:
                run[1] = x
            else:
                dots.append(run)
                run = [x, x]
    if run is not None:
        dots.append(run)
    out = [{'center': int((r0 + r1) // 2), 'width': int(r1 - r0 + 1),
            'peak': int(dev[r0:r1 + 1].max())}
           for r0, r1 in dots if r1 - r0 + 1 >= min_width]
    active = max(range(len(out)), key=lambda i: out[i]['peak']) if out else None
    pitch = None
    if len(out) > 1:
        steps = np.diff([dot['center'] for dot in out])
        pitch = int(np.median(steps))
    return {'dots': out, 'active': active, 'pitch': pitch}


def image_layout_alpha(h, w, rect, radius, feather=IMAGE_LAYOUT_CUT_FEATHER):
    """The alpha (uint8 h×w) of a rounded rectangle rect=(x0, y0, x1, y1).

    Search: alpha of a rounded rectangle, uint8 alpha mask of a rect, rounded rect alpha

    Signed distance to the rounded rectangle: 255 inside, 0 outside, the edge
    fades out over feather px — JPEG shifts the border by ±1 px and without
    the fade a thread shows over the live background under the cutout.
    """
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    hx, hy = (x1 - x0) / 2.0, (y1 - y0) / 2.0
    qx = np.abs(np.arange(w, dtype=np.float32) - cx) - (hx - radius)
    qy = np.abs(np.arange(h, dtype=np.float32) - cy) - (hy - radius)
    dx = np.maximum(qx, 0.0)[None, :]
    dy = np.maximum(qy, 0.0)[:, None]
    d = (np.minimum(np.maximum(qx[None, :], qy[:, None]), 0.0)
         + np.hypot(dx, dy) - radius)
    return np.clip(255.0 * (0.5 - d / feather), 0.0, 255.0).astype(np.uint8)


def image_layout_cutout(src, out, rect, radius,
                        feather=IMAGE_LAYOUT_CUT_FEATHER, quality=90,
                        zero_hidden=True):
    """The rounded-rectangle cutout: RGBA into out, the format by extension.

    Search: rounded rectangle cutout to rgba, cut out a rounded region, rounded cutout image

    A picture over a "live" CSS background: the cutout keeps only what must be
    opaque. zero_hidden zeroes RGB under full transparency — invisible pixels
    of a smooth gradient compress into WebP/PNG worse than zero (for width
    1080 the difference is about 2.8 MB against 150 KB).
    """
    rgb = _to_uint8(src)
    h, w = rgb.shape[:2]
    alpha = image_layout_alpha(h, w, rect, radius, feather)
    rgba = np.dstack([rgb, alpha])
    if zero_hidden:
        rgba[alpha == 0, :3] = 0
    suffix = Path(out).suffix.lower()
    fmt = {'.webp': 'WebP', '.png': 'PNG'}.get(suffix)
    if fmt is None:
        raise ValueError(f'extension {suffix}: expected .webp or .png (alpha is not for JPEG)')
    kwargs = {'quality': quality, 'method': 6} if fmt == 'WebP' else {'optimize': True}
    Image.fromarray(rgba).save(out, fmt, **kwargs)
    return {'file': str(out), 'size': (w, h), 'rect': tuple(rect),
            'opaque_pct': round(float((alpha > 0).mean()) * 100, 1),
            'bytes': Path(out).stat().st_size}


def main() -> None:
    """CLI: `python -m image_.image_layout bgfield|edge|dots|cutout …`.

    Search: layout tools from the command line, bgfield edge dots cutout as cli, run layout measurement in the shell
    """
    ap = argparse.ArgumentParser(description='Layout geometry in the frame')
    ap.add_argument('command', choices=['bgfield', 'edge', 'dots', 'cutout'])
    ap.add_argument('files', nargs='+')
    ap.add_argument('--xy', action='append',
                    help='bgfield: the x,y point where the field color is wanted (repeatable)')
    ap.add_argument('--band', help='edge: the window across the axis x0,x1|y0,y1; '
                                   'dots: rows y0,y1 (required)')
    ap.add_argument('--axis', default='y', help="edge: 'y' (rows) or 'x'")
    ap.add_argument('--search', help='edge: search range lo,hi in pixels')
    ap.add_argument('--tol', type=float, default=IMAGE_LAYOUT_DOTS_TOL)
    ap.add_argument('--rect', help='cutout: x0,y0,x1,y1 in pixels (required)')
    ap.add_argument('--out', help='cutout: the result file .webp|.png')
    ap.add_argument('--radius', type=float, default=48)
    ap.add_argument('--feather', type=float, default=IMAGE_LAYOUT_CUT_FEATHER)
    ns = ap.parse_args()
    try:
        if ns.command == 'bgfield':
            points = [tuple(int(v) for v in p.split(',')) for p in (ns.xy or [])]
            for f in ns.files:
                field = image_layout_bgfield(f)
                h, w = field.shape[:2]
                pts = points or [(w // 2, y) for y in
                                 (int(h * k) for k in (0.07, 0.25, 0.5, 0.75, 0.93))]
                for x, y in pts:
                    rgb = tuple(int(v) for v in np.round(field[y, x]))
                    print(f'{f}: background field at ({x},{y}) → rgb{rgb}')
        elif ns.command == 'edge':
            band = tuple(int(v) for v in ns.band.split(',')) if ns.band else None
            search = tuple(int(v) for v in ns.search.split(',')) if ns.search else None
            for f in ns.files:
                e = image_layout_edge(f, band=band, axis=ns.axis, search=search)
                print(f'{f}: {e["axis"]} — start {e["rise_at"]} '
                      f'(rise {e["rise_step"]}), end {e["fall_at"]} '
                      f'(fall {e["fall_step"]})')
        elif ns.command == 'dots':
            if not ns.band:
                raise SystemExit('need --band: the dots row y0,y1')
            band = tuple(int(v) for v in ns.band.split(','))
            for f in ns.files:
                r = image_layout_dots(f, band, tol=ns.tol)
                line = ' '.join(f'{d["center"]}({d["width"]}px peak {d["peak"]})'
                                for d in r['dots'])
                act = (r['active'] if r['active'] is None
                       else r['active'] + 1)
                print(f'{f}: dots {len(r["dots"])}, active slot {act}, '
                      f'pitch {r["pitch"]} — {line}')
        else:
            if not ns.rect or not ns.out:
                raise SystemExit('need --rect x0,y0,x1,y1 and --out file.webp|.png')
            rect = tuple(int(v) for v in ns.rect.split(','))
            r = image_layout_cutout(ns.files[0], ns.out, rect,
                                    ns.radius, feather=ns.feather)
            print(f'{ns.files[0]} → {r["file"]}: {r["size"][0]}×{r["size"][1]}, '
                  f'opaque {r["opaque_pct"]}%, {r["bytes"] // 1024} KB')
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')


def _to_float(src) -> np.ndarray:
    """The frame as float32 (h, w, 3): a path, a PIL image or an array."""
    if isinstance(src, np.ndarray):
        return src.astype(np.float32)
    if isinstance(src, Image.Image):
        return np.asarray(src.convert('RGB'), dtype=np.float32)
    return np.asarray(Image.open(src).convert('RGB'), dtype=np.float32)


def _to_uint8(src) -> np.ndarray:
    """The frame as uint8 (h, w, 3): a path, a PIL image or an array."""
    if isinstance(src, np.ndarray):
        return src.astype(np.uint8)
    if isinstance(src, Image.Image):
        return np.asarray(src.convert('RGB'), dtype=np.uint8)
    return np.asarray(Image.open(src).convert('RGB'), dtype=np.uint8)


def _px(value, frac_default, extent):
    """A parameter in pixels or fractions: value of two numbers; float ≤ 1 — a
    share of extent, else pixels. None — the fractional default."""
    if value is None:
        v0, v1 = frac_default
        return int(round(v0 * extent)), int(round(v1 * extent))
    out = []
    for v, d in zip(value, frac_default):
        v = d if v is None else v
        out.append(int(round(v * extent)) if v <= 1.0 else int(v))
    return tuple(out)


def _px1(value, frac_default, extent):
    """The same for a single number (anchor, blend-zone border)."""
    if value is None:
        value = frac_default
    return int(round(value * extent)) if value <= 1.0 else int(value)


def _moving_avg(p, k):
    """A moving average with constant edges (the window does not mix in
    neighboring profile regions at the borders)."""
    if k <= 1:
        return p
    kernel = np.ones(k, dtype=np.float32) / k
    pad = k // 2
    q = np.concatenate([np.full(pad, p[0], dtype=np.float32), p,
                        np.full(pad, p[-1], dtype=np.float32)])
    return np.convolve(q, kernel, mode='valid')[: p.shape[0]]


if __name__ == '__main__':
    main()
