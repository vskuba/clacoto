"""
Scroll frames and animation: shift, canvas stitching, "does the frame move",
montage of crops for visual check.

Search: scroll frames and animation, shift stitch drift and montage, work with a series of screenshots

Answers the questions one works with when handling series of shots of one
screen: "by how many rows did the content move between frames"
(`image_frames_delta`: high-pass row profiles are compared, because the
background gradient is tied to the screen and differs between frames — a
direct comparison slides onto the gradient), "join the scroll series into one
canvas" (`image_frames_stitch`: appends only the delta, stretches the seam
with a diagonal alpha, contested rows may be taken from the later frame —
where the earlier one is covered by a toast), "is the background animated and
which way does it drift" (`image_frames_drift`: signed mean of the per-channel
shift over bands — unlike `image_.image_diff` this is not a "tone/not a tone"
verdict but direction and magnitude: "the background lightens toward yellow",
"the card stands still"), "by how much did the band move and at what speed"
(`image_frames_shift`: cross-correlation of the band across the whole search
window — a ticker, a carousel; unlike `delta` the shift is two-way and is
counted over the band's pixels, not a run of rows), "show ten crops at one
glance" (`image_frames_grid`: a montage of bands from different frames into
one picture — ten files cannot be compared by eye), and "after what period of
animation does the frame return to the first" (`image_frames_cycle`: the first
repeat of the first frame by per-channel means — wallpaper breathing, a
webp loop, the screen after a toast).

The series' rakes — `image_frames.md`.
"""
import argparse

import numpy as np
from PIL import Image, ImageDraw

# The high-pass window of the row profiles: longer than the densest text row,
# shorter than visible background swings; the profile edges are constant — the
# filter must not mix edges in.
IMAGE_FRAMES_HIGHPASS = 151

# The comparison band when searching the delta: starts at 1/6 of the frame
# height — above it lies the sticky header that does not travel with the
# content, and a window `window` rows long.
IMAGE_FRAMES_BAND_FRAC = 1 / 6
IMAGE_FRAMES_WINDOW = 400

# Diagonal-alpha rows at the seam: the content rows there match anyway, and the
# background-gradient step is spread over 12 rows instead of one.
IMAGE_FRAMES_BLEND = 12

# The half-window of shift search, pixels. Along x — with a margin for a band
# running up to ~90 px/s between shots ~4 s apart (a screencap shorter than
# ~1.5 s gives no honest Δt — the frame "hangs" and reports false stillness);
# along y — only for AA jitter, horizontal content does not travel vertically.
# The profile sweep is linear, a 400 window costs fractions of a second.
IMAGE_FRAMES_SHIFT_SEARCH = 400
IMAGE_FRAMES_SHIFT_SEARCH_Y = 4

# Bands across the frame in the drift-band grid; by default the frame is cut
# into 8 horizontal bands: the animated background's asymmetry along x is
# lower than along y.
IMAGE_FRAMES_DRIFT_ROWS = 8

# The tolerance of per-channel mean match when searching the cycle period, in
# channel units: looser than ±1 — repeated lossy requantization noise is not
# passed off as an animation step; tighter — even the same frame will not
# count as a "repeat".
IMAGE_FRAMES_CYCLE_TOL = 2.0


def image_frames_delta(a, b, max_delta=None, window=IMAGE_FRAMES_WINDOW):
    """By how many rows frame b moved deeper into the content relative to a.

    Search: how many rows frame b moved deeper, scroll shift between two frames, rows scrolled between frames

    Input — paths, PIL images, or arrays of the same width. Comparison runs on
    high-pass profiles: the backing gradient differs between frames, the
    content at the right delta is identical. The search is coarse with a step
    of 4, then refined row by row ±6 around the best. The delta is
    non-negative: b is a continuation of a.
    """
    pa = _highpass(_profile(a))
    pb = _highpass(_profile(b))
    h = pa.shape[0]
    band0 = max(h // 6, 300)
    cap = h - band0 - window - 1
    if max_delta is None:
        max_delta = cap
    max_delta = min(max_delta, cap)
    idx = np.arange(band0, band0 + window)
    best, best_dy = None, 0
    for dy in range(0, max_delta + 1, 4):
        err = float(np.abs(pb[idx] - pa[idx + dy]).mean())
        if best is None or err < best:
            best, best_dy = err, dy
    for dy in range(max(0, best_dy - 6), min(max_delta, best_dy + 6) + 1):
        err = float(np.abs(pb[idx] - pa[idx + dy]).mean())
        if err < best:
            best, best_dy = err, dy
    return int(best_dy)


def image_frames_stitch(paths, out, crop=None, start_row=0, quality=88,
                        blend=IMAGE_FRAMES_BLEND, prefer_last=False):
    """A canvas from a series of screenshots of one scroll; returns the height.

    Search: canvas from a series of scroll screenshots, stitch scroll frames into one tall image, join scroll shots

    Each frame is cut to the window [crop[0]:crop[1]] (status and tab panels do
    not enter the canvas), the delta is counted between neighboring frames,
    only the last dy rows of the next one are appended. blend rows before the
    seam cross-fade with a diagonal alpha. prefer_last takes the overlap from
    the later frame: a toast hangs over the content on the early frame, the
    later one shows the same rows clean — but only below start_row, the rows
    above it in the later frame are the sticky header itself, not moved content.
    """
    frames = []
    for p in paths:
        a = np.asarray(Image.open(p).convert('RGB'), dtype=np.float32)
        if crop:
            a = a[crop[0]:crop[1]]
        frames.append(a)
    tall = frames[0][start_row:].copy()
    for prev, nxt in zip(frames, frames[1:]):
        dy = image_frames_delta(prev, nxt)
        if dy <= 0:
            continue
        if prefer_last:
            tall[dy:] = nxt[start_row: nxt.shape[0] - dy]
        new_rows = nxt[len(nxt) - dy:]
        b = int(min(blend, tall.shape[0], nxt.shape[0] - dy))
        if b > 0:
            dup = nxt[len(nxt) - dy - b: len(nxt) - dy]
            alpha = np.linspace(1 / (b + 1), b / (b + 1), b,
                                dtype=np.float32)[:, None, None]
            tall[-b:] = tall[-b:] * (1 - alpha) + dup * alpha
        tall = np.concatenate([tall, new_rows], axis=0)
    height = int(tall.shape[0])
    Image.fromarray(np.clip(np.round(tall), 0, 255).astype(np.uint8)).save(
        out, quality=quality)
    return {'file': str(out), 'height': height, 'frames': len(frames)}


def image_frames_drift(a, b, bands=None, rows=IMAGE_FRAMES_DRIFT_ROWS):
    """How frame b differs from frame a per band: the shift of animation or rest.

    Search: how frame b differs per band, animation shift or rest per band, band drift between frames

    For each band (a named rect or an automatic grid of `rows` horizontal
    bands): the **signed** mean shift of each channel (b − a) and |Δ| mean/max.
    The sign is direction ("the bottom drifts toward blue" — B is positive),
    and it answers "what is animated at all": calm content has mean_abs ≈ 0
    under any tone drift around it. The frames must be shot of the same page
    state without a reload — navigation resets the animation phase.
    """
    fa = np.asarray(Image.open(a).convert('RGB'), dtype=np.float32)
    fb = np.asarray(Image.open(b).convert('RGB'), dtype=np.float32)
    if fa.shape != fb.shape:
        raise ValueError(f'frames of different sizes: {fa.shape} and {fb.shape}')
    h, w = fa.shape[:2]
    if bands is None:
        bands = [(f'row{i + 1}', (0, h * i // rows, w, h * (i + 1) // rows))
                 for i in range(rows)]
    out = []
    for name, (x0, y0, x1, y1) in bands:
        da = fb[y0:y1, x0:x1] - fa[y0:y1, x0:x1]
        out.append({'name': name, 'box': (x0, y0, x1, y1),
                    'shift': tuple(int(round(v)) for v in da.mean(axis=(0, 1))),
                    'mean_abs': round(float(np.abs(da).mean()), 1),
                    'max_abs': int(np.abs(da).max())})
    return {'bands': out}


def image_frames_shift(a, b, band=None, search=IMAGE_FRAMES_SHIFT_SEARCH,
                       search_y=IMAGE_FRAMES_SHIFT_SEARCH_Y, dt=None) -> dict:
    """By how many pixels frame b's band content moved relative to a.

    Comparison runs on **band profiles**, not pixels: text runs a row move by
    a subpixel, glyphs are redrawn each frame with new AA, and the pixel
    correlation of thin text over a colored gradient barely tells shifts apart
    (verified on a live ticker: 2D pixel correlation gave −34 px at corr 0.37
    where the column profile finds −175 px at corr 0.91; profile residual at
    the right shift is 6% vs ~30% around it). The column-darkness profile (the
    luma summed over the band's rows) is shift-invariant: the peak is sharp,
    identical frames give 1.00. The row profile is dy.

    Args:
        a, b: paths, PIL images, or arrays of one size; b is the later frame.
        band: rect (x0, y0, x1, y1) in frame coordinates — the motion band
            (a ticker line, a carousel). Without it — the middle third of the
            height: the sticky header and the tab panel do not travel and
            dilute the signal. The band must be WIDER than the motion step at
            least twofold, or the overlap is small and corr is blunt.
        search: the half-window of the search along x, px.
        search_y: the half-window of the search along y, px.
        dt: seconds between frames — then the answer carries a speed in px/s.

    Returns:
        {'band', 'dx', 'dy', 'corr', 'dt', 'px_per_s'} — dx > 0 means the
        content in b moved RIGHT by dx (a ticker gives dx < 0);
        'px_per_s': {'x', 'y'} with dt, else None; corr — the correlation of
        the column profiles at the best shift (< 0.7 — the peak is most likely
        aliasing, or the shift did not fit into --search, see the rakes).

    The honest Δt rakes: `screencap` "hangs" in short bursts — neighboring
    frames are byte-for-byte identical, corr=1.00 at dx=0 looks like "stands
    still" while it is actually the same frame; measure the speed by a chain
    of pairs with Δt ≥ ~1.5 s (the series is shot by `adb_.adb_burst`) and
    compute sum(dx)/sum(Δt) — a single pair at a long step gives aliasing, at
    a short one — a hang. If corr < 0.7 — the shift did not fit into the
    search window, raise search.
    """
    fa = np.asarray(_to_float(a), dtype=np.float64)
    fb = np.asarray(_to_float(b), dtype=np.float64)
    if fa.shape != fb.shape:
        raise ValueError(f'frames of different sizes: {fa.shape} and {fb.shape}')
    h, w = fa.shape[:2]
    if band is None:
        band = (0, h // 3, w, 2 * h // 3)
    x0, y0, x1, y1 = (int(v) for v in band)
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f'the band {tuple(band)} does not lie in the frame {w}x{h}')
    # Rec.601, not the channel mean: the ticker backing is colored (green→cyan),
    # equal weights drag the profile and corr falls from 0.99 to 0.89.
    luma_w = np.array([0.299, 0.587, 0.114])
    reg = fa[y0:y1, x0:x1] @ luma_w
    reg_b = fb[y0:y1, x0:x1] @ luma_w
    corr_x, s_x = _shift_1d(reg.mean(axis=0), reg_b.mean(axis=0), search)
    corr_y, s_y = _shift_1d(reg.mean(axis=1), reg_b.mean(axis=1), search_y)
    dx, dy = -int(s_x), -int(s_y)  # the profile matched shifted forward = the content moved left
    result = {'band': (x0, y0, x1, y1), 'dx': dx, 'dy': dy,
              'corr': round(corr_x, 4), 'dt': dt, 'px_per_s': None}
    if dt:
        result['px_per_s'] = {'x': round(dx / dt, 2), 'y': round(dy / dt, 2)}
    return result


def image_frames_grid(items, out, cols=3, scale=1.0, pad=12, labels=None,
                      tile_width=0):
    """A montage of crops from different frames into one picture for visual compare.

    Search: montage of crops from different frames, grid of frame crops for visual compare, crop montage

    items — a list of (path, box) or of paths; box = (x0, y0, x1, y1) — the
    band needed from that frame (without box — the whole frame). Tiles are
    scaled by `scale` and laid out in rows; the dark backing between them keeps
    the seam between different frames from looking like a continuation of the
    picture. Ten "slide bottoms" or "dot rows from all pages" in one read —
    that is the only way they get compared.

    `labels` — captions in tile order, over the top-left corner.

    ⚠⚠ `tile_width` — bring EACH tile to this width, each by its own factor.
    Needed when sources differ in resolution: a shared `scale` would then
    compare not the subject but the scale. The measure where this was caught:
    a 220 px cheek window from a 2048 frame covers a twofold smaller piece of
    the face than the same 220 px from a 1024 frame — and the skin "looks
    finer-grained" simply because it is closer. Take the same SHARE of the
    subject in box and even the width here — then the eye compares skin, not
    resolution.

    ⚠ `tile_width` outweighs `scale`: with both given, it works.
    """
    tiles = []
    for item in items:
        path, box = item if isinstance(item, (tuple, list)) else (item, None)
        im = Image.open(path).convert('RGB')
        if box:
            im = im.crop(tuple(int(v) for v in box))
        k = (float(tile_width) / max(1, im.width)) if tile_width else scale
        if abs(k - 1.0) > 1e-3:
            im = im.resize((max(1, int(im.width * k)),
                            max(1, int(im.height * k))), Image.LANCZOS)
        tiles.append(im)
    if not tiles:
        raise ValueError('empty tile list')
    if labels:
        from clacoto.image_.image_ import image_font
        font = image_font(max(12, tiles[0].width // 16))
        for i, text in enumerate(labels):
            if i < len(tiles) and text:
                ImageDraw.Draw(tiles[i]).text((5, 4), str(text), font=font,
                                              fill=(255, 64, 64))
    rows = [tiles[i:i + cols] for i in range(0, len(tiles), cols)]
    row_h = [max(t.height for t in r) for r in rows]
    width = max(sum(t.width for t in r) + pad * (len(r) - 1) for r in rows)
    canvas = Image.new('RGB', (width, sum(row_h) + pad * (len(rows) - 1)),
                       (32, 32, 32))
    y = 0
    for r, rh in zip(rows, row_h):
        x = 0
        for t in r:
            canvas.paste(t, (x, y))
            x += t.width + pad
        y += rh + pad
    canvas.save(out)
    return {'file': str(out), 'tiles': len(tiles),
            'size': (canvas.width, canvas.height)}


def image_frames_cycle(paths, interval=None, tol=IMAGE_FRAMES_CYCLE_TOL,
                       rect=None) -> dict:
    """
    The cycle period of an animation over a frame series — the first repeat of the first frame.

    Search: cycle period of an animation, first repeat of the first frame, animation loop length

    Frames are shot at an even step, the period is the first frame after the
    zeroth whose per-channel mean matched the zeroth's within `tol`:
    wallpaper "breathing", a webp loop, the screen returning after a toast.
    A window mean instead of pixel-wise compare is a deliberate compromise: a
    returned frame matches in the mean too, and the mean does not go mad over
    the compression noise of live screenshots. `period_frames` 1 — neighboring
    frames are already identical: rest, or a sampling step finer than the
    animation step. None is more honest than zero: over this series the repeat
    did not come, the period is longer than the series — not "there is no
    cycle". The `rect` window cuts out moving overlays (a clock, a counter)
    that spoil the mean and hide the background's return.

    Args:
        paths: the ordered frames of the series, at least two.
        interval: the shot step, seconds; with it comes `period_s`.
        tol: the tolerance of per-channel mean match, 0-255.
        rect: (x0, y0, x1, y1) — the frame window without moving overlays.

    Returns:
        {'frames', 'period_frames': int|None, 'period_s': float|None,
         'means': [(r, g, b)] — per-frame means, the run visible by eye}.

    Raises:
        ValueError: fewer than two frames — a period is not counted from one frame.
    """
    if len(paths) < 2:
        raise ValueError('need at least two frames of the series')
    means = []
    for p in paths:
        a = _to_float(p)
        if rect:
            a = a[int(rect[1]):int(rect[3]), int(rect[0]):int(rect[2])]
        means.append(a.mean(axis=(0, 1)))
    period = next((k for k in range(1, len(means))
                   if float(np.abs(means[k] - means[0]).max()) <= tol), None)
    return {'frames': len(means), 'period_frames': period,
            'period_s': (round(period * interval, 2)
                         if period is not None and interval else None),
            'means': [tuple(round(float(v), 2) for v in m) for m in means]}


def main() -> None:
    """CLI: `python -m image_.image_frames delta|stitch|drift|shift|grid|cycle …`.

    Search: frame tools from the command line, delta stitch drift grid cycle as cli, run frame operations in the shell
    """
    ap = argparse.ArgumentParser(description='Scroll frames and animation')
    ap.add_argument('command',
                    choices=['delta', 'stitch', 'drift', 'shift', 'grid', 'cycle'])
    ap.add_argument('files', nargs='+',
                    help='delta/drift/shift: two frames; stitch/cycle: a series; '
                         "grid: path or path@x0,y0,x1,y1 (repeatable)")
    ap.add_argument('--out', help='stitch/grid: the result file')
    ap.add_argument('--crop', help='stitch: the frame window top,bottom')
    ap.add_argument('--start-row', type=int, default=0)
    ap.add_argument('--blend', type=int, default=IMAGE_FRAMES_BLEND)
    ap.add_argument('--prefer-last', action='store_true')
    ap.add_argument('--band', action='append',
                    help='drift: name:x0,y0,x1,y1 (repeatable; without it — '
                         'a band grid); shift: one band x0,y0,x1,y1')
    ap.add_argument('--search', type=int, default=IMAGE_FRAMES_SHIFT_SEARCH,
                    help='shift: the half-window of the search along x, px')
    ap.add_argument('--search-y', type=int, default=IMAGE_FRAMES_SHIFT_SEARCH_Y,
                    help='shift: the half-window of the search along y, px')
    ap.add_argument('--dt', type=float,
                    help='shift: seconds between frames — for the speed in px/s')
    ap.add_argument('--rows', type=int, default=IMAGE_FRAMES_DRIFT_ROWS)
    ap.add_argument('--cols', type=int, default=3)
    ap.add_argument('--scale', type=float, default=1.0)
    ap.add_argument('--interval', type=float,
                    help='cycle: seconds between the shots — for the period in seconds')
    ap.add_argument('--tol', type=float, default=IMAGE_FRAMES_CYCLE_TOL,
                    help='cycle: the tolerance of per-channel mean match')
    ap.add_argument('--rect', help='cycle: x0,y0,x1,y1 the window without moving overlays')
    ns = ap.parse_args()
    try:
        if ns.command == 'delta':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames')
            print(f'delta {ns.files[0]} → {ns.files[1]}: '
                  f'{image_frames_delta(ns.files[0], ns.files[1])} rows')
        elif ns.command == 'stitch':
            if not ns.out:
                raise SystemExit('need --out the canvas file')
            crop = tuple(int(v) for v in ns.crop.split(',')) if ns.crop else None
            r = image_frames_stitch(ns.files, ns.out, crop=crop,
                                    start_row=ns.start_row, blend=ns.blend,
                                    prefer_last=ns.prefer_last)
            print(f'{r["file"]}: {r["height"]} rows from {r["frames"]} frames')
        elif ns.command == 'drift':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames of one screen')
            bands = None
            if ns.band:
                bands = []
                for spec in ns.band:
                    name, box = spec.split(':', 1)
                    bands.append((name, tuple(int(v) for v in box.split(','))))
            d = image_frames_drift(ns.files[0], ns.files[1], bands=bands,
                                   rows=ns.rows)
            for z in d['bands']:
                s = z['shift']
                print(f'{z["name"]:>6} {z["box"]}: shift ({s[0]:+d},{s[1]:+d},{s[2]:+d}) '
                      f'|Δ| mean {z["mean_abs"]:>5}, max {z["max_abs"]}')
        elif ns.command == 'shift':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames')
            band = None
            if ns.band:
                spec = ns.band[-1].rpartition(':')[2]
                band = tuple(int(v) for v in spec.split(','))
            r = image_frames_shift(ns.files[0], ns.files[1], band=band,
                                   search=ns.search, search_y=ns.search_y,
                                   dt=ns.dt)
            line = (f"shift of b relative to a: dx {r['dx']:+d} px, "
                    f"dy {r['dy']:+d} px, correlation {r['corr']}")
            if r['corr'] < 0.7:
                line += ' — low, possible aliasing or too little --search'
            if r['px_per_s']:
                line += (f"; speed {r['px_per_s']['x']:+g} px/s "
                         f"at dt {r['dt']:g} s")
            print(line)
        elif ns.command == 'cycle':
            rect = tuple(int(v) for v in ns.rect.split(',')) if ns.rect else None
            r = image_frames_cycle(ns.files, interval=ns.interval,
                                   tol=ns.tol, rect=rect)
            if r['period_frames'] is None:
                print(f"no cycle visible over the series of {r['frames']} frames")
            else:
                line = f"period {r['period_frames']} frames"
                if r['period_s'] is not None:
                    line += f" = {r['period_s']} s"
                print(line)
        else:
            if not ns.out:
                raise SystemExit('need --out the montage file')
            items = []
            for spec in ns.files:
                path, _, box = spec.partition('@')
                items.append((path, box.split(',') if box else None))
            r = image_frames_grid(items, ns.out, cols=ns.cols, scale=ns.scale)
            print(f'{r["file"]}: tiles {r["tiles"]}, frame {r["size"][0]}×{r["size"][1]}')
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')


def _profile(img) -> np.ndarray:
    """The luma profile of rows: the mean across the width, float32."""
    a = np.asarray(_to_float(img), dtype=np.float32)
    return a.reshape(a.shape[0], -1).mean(axis=1)


def _highpass(p, k=IMAGE_FRAMES_HIGHPASS) -> np.ndarray:
    """Minus a moving average: the screen's gradient backing subtracts out,
    the content rows stay. Edges — constant."""
    kernel = np.ones(k, dtype=np.float32) / k
    pad = k // 2
    q = np.concatenate([np.full(pad, p[0], dtype=np.float32), p,
                        np.full(pad, p[-1], dtype=np.float32)])
    return p - np.convolve(q, kernel, mode='valid')[: p.shape[0]]


def _to_float(img) -> np.ndarray:
    """A path or a PIL image → a float32 array; an array passes as is."""
    if isinstance(img, np.ndarray):
        return img
    if isinstance(img, Image.Image):
        return np.asarray(img.convert('RGB'), dtype=np.float32)
    return np.asarray(Image.open(img).convert('RGB'), dtype=np.float32)


def _shift_1d(pa: np.ndarray, pb: np.ndarray, search: int) -> tuple:
    """The best integer shift of profile pb relative to pa: (corr, s).

    A sweep −search…+search normalized OVER THE OVERLAP: normalizing by the
    whole profile would understate corr at the window edges exactly where the
    right large shift lies, and the peak would drift toward zero.
    """
    best = (-2.0, 0)
    n = pa.shape[0]
    for s in range(-search, search + 1):
        aa, bb = (pa[s:], pb[:n - s]) if s >= 0 else (pa[:n + s], pb[-s:])
        aa = aa - aa.mean()
        bb = bb - bb.mean()
        e = np.sqrt((aa ** 2).sum() * (bb ** 2).sum())
        c = float((aa * bb).sum() / e) if e else 0.0
        if c > best[0]:
            best = (c, s)
    return best


if __name__ == '__main__':
    main()
