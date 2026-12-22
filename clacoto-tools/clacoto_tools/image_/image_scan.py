"""
Linear measures of a frame: solid-tone runs along a cut, text rows with a pitch,
glyph bounds in a window, a batch of control points, and a clone-vs-original check.

Search: linear measures of a frame, tone runs text rows glyph bounds, scan a frame for structure
Documentation: image_scan

"Where is the boundary" tools for comparing markup against a shot. Along a
single vertical/horizontal of the frame: where the white panel starts and ends
(`image_scan_runs` — the list of solid-tone runs with their ends), at what step
the text rows go and where their centers are (`image_scan_rows` — the profile
of dark rows, which also checks the menu pitch), how tall the glyphs actually
rendered in a window (`image_scan_glyph` — cap/ascender, which fits
`font-size` to a phone measure: "a 38 px cap is 4.81 vw"). A list of control
points is measured at once (`image_scan_windows`), and checking a clone frame
against an original shifted by a constant is `image_scan_windows_diff`. The
bounds of pixels of a given tone over the whole frame — `image_scan_bbox`:
where a test picture landed in a slot, whether erasing reached the background.

How these measures differ from `image_.image_measure`: that one answers "what
tone is in the window" (modal median), these answer "where the boundaries run
along a line". The measure window is still taken over a glyph-free zone, or
the mode will be text.

Pixel threshold measures are honest only on a static frame: a frame shot
midway through a CSS transition gives a translucent layer (a gray "white"
card at 233 instead of 255), and the runs burn out — shoot with a virtual
time budget (`web_/web_shot`).
"""
import argparse

import numpy as np
from PIL import Image

# The tone tolerance to pure white/black: JPEG and downsampling blur the edge,
# a "white" background on a phone shot is 250-254.
IMAGE_SCAN_TOL = 8

# The minimum run length, pixels: shorter — compression noise or a glyph dot.
IMAGE_SCAN_MIN_RUN = 20

# The "dark pixel" threshold (mean across channels) for text on light.
IMAGE_SCAN_THRESH = 120

# Gaps between dark rows merged into one row: antialiasing and inter-line
# ligatures tear the profile into 1-2 pixel slits.
IMAGE_SCAN_ROW_GAP = 2

# The residual tolerance in the window compare, px: a blurry phone shot and a
# clean render give an ink frame drifting 1-2 px apart on identical markup;
# more — a real discrepancy.
IMAGE_SCAN_DIFF_TOL = 2


def image_scan_runs(path, axis='y', pos=None, tone='white',
                    tol=IMAGE_SCAN_TOL, min_len=IMAGE_SCAN_MIN_RUN,
                    rect=None) -> dict:
    """
    Solid-tone runs along a vertical or horizontal cut of the frame.

    Search: solid tone runs along a cut, runs of one color along a line, tone runs of a frame cut

    This is how panel edges are found along one line: "the white sheet starts
    here, ends there, below is a slit, then a pill". `tone` — 'white',
    'black', 'chroma' or hex ("#EDEDED") with a `tol` tolerance per channel.

    Args:
        path: an image.
        axis: 'y' — a column cut (runs along y), 'x' — a row cut.
        pos: the cross coordinate of the cut (for 'y' — the column x);
            empty — the frame center (panel rounded corners lie near the edges).
        tone: 'white' | 'black' | 'chroma' (any colored) | '#rrggbb'.
        tol: the tolerance per channel, 0-255.
        min_len: the minimum run length, pixels.
        rect: (x0, y0, x1, y1) — limit the search zone along the cut axis.

    Returns:
        {'file', 'axis', 'pos', 'tone', 'runs': [(start, end)], 'count'};
        the ends are inclusive, in whole-frame coordinates.
    """
    if axis not in ('x', 'y'):
        raise ValueError("axis — 'y' (a column) or 'x' (a row)")
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    h, w = img.shape[:2]
    if axis == 'y':
        pos = w // 2 if pos is None else int(pos)
        # the window cuts the run along its axis: for 'y' it is y0..y1 = rect[1], rect[3]
        line, lo, hi = img[:, pos, :], *( (rect[1], rect[3]) if rect else (0, h))
    else:
        pos = h // 2 if pos is None else int(pos)
        # for 'x' — x0..x1 = rect[0], rect[2]
        line, lo, hi = img[pos, :, :], *( (rect[0], rect[2]) if rect else (0, w))
    lo, hi = int(lo), min(int(hi), line.shape[0])
    mask = _tone_mask(line, tone, tol)

    runs, start = [], None
    for i in range(lo, hi):
        if mask[i] and start is None:
            start = i
        elif not mask[i] and start is not None:
            if i - start >= min_len:
                runs.append((start, i - 1))
            start = None
    if start is not None and hi - start >= min_len:
        runs.append((start, hi - 1))
    return {'file': path, 'axis': axis, 'pos': pos, 'tone': tone,
            'runs': runs, 'count': len(runs)}


def image_scan_bbox(path, tone='chroma', tol=IMAGE_SCAN_TOL, rect=None,
                    alpha_thresh=0) -> dict:
    """
    The bounds of pixels of a given tone over the whole frame (or the `rect` window).

    Search: bounds of pixels of a given tone, bounding box of a color in the frame, where is this tone

    The answer to "where in the frame is something colored" when coordinates
    are unknown: flooded a slot with a test picture — bbox shows where it
    really landed; erased a baked object — the bbox of leftovers tells whether
    the background was reached. The default tone is 'chroma': card backgrounds
    are gray, gray has zero chroma, so exactly the content is found, not a fine
    variation of the backing. The window cuts off colored UI overlays (buttons,
    banners).

    The RGB conversion this function does leaves the buried RGB under fully
    transparent pixels: the 'black' tone on an RGBA icon counts even the
    invisible transparent corners as black. For icons and cutouts call with
    `alpha_thresh` — the tone mask crosses with the alpha. Take the threshold
    at the middle (128): antialiasing gives edges fractional alpha, and without
    a threshold the AA halo inflates the bounds by a percent — exactly the one
    icons are checked at.

    Args:
        path: an image.
        tone: 'white' | 'black' | 'chroma' | '#rrggbb' (see `_tone_mask`).
        tol: the tolerance per channel, 0-255.
        rect: (x0, y0, x1, y1) — the search zone in frame coordinates.
        alpha_thresh: 0 — ignore alpha (the old behavior); 1-255 — count as
            tonal only pixels with alpha strictly above the threshold.

    Returns:
        {'file', 'tone', 'box': (x0, y0, x1, y1)|None, 'count',
         'share_w', 'share_h'}; ends inclusive; box None if there are no tone
        pixels at all; share — the bounds' share of the canvas width and height
        (0 without box): it checks an icon — 'a 0.79 canvas plate'.
    """
    pil = Image.open(path)
    solid = None
    if alpha_thresh:
        rgba = np.asarray(pil.convert('RGBA'), dtype=np.int32)
        img = rgba[..., :3]
        solid = rgba[..., 3] > int(alpha_thresh)
    else:
        img = np.asarray(pil.convert('RGB'), dtype=np.int32)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in rect) if rect else (0, 0, w, h)
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w), min(y1, h)
    mask = _tone_mask(img[y0:y1, x0:x1], tone, tol)
    if solid is not None:
        mask &= solid[y0:y1, x0:x1]
    ys, xs = np.nonzero(mask)
    if ys.size == 0:
        return {'file': path, 'tone': tone, 'box': None, 'count': 0,
                'share_w': 0.0, 'share_h': 0.0}
    box = (x0 + int(xs.min()), y0 + int(ys.min()),
           x0 + int(xs.max()), y0 + int(ys.max()))
    return {'file': path, 'tone': tone, 'box': box, 'count': int(ys.size),
            'share_w': round((box[2] - box[0] + 1) / w, 4),
            'share_h': round((box[3] - box[1] + 1) / h, 4)}


def image_scan_rows(path, rect=None, thresh=IMAGE_SCAN_THRESH,
                    min_height=3) -> dict:
    """
    Text rows in a window: bands of dark runs, centers and the pitch (median).

    Search: text rows in a window with pitch, bands of dark runs and centers, find text row positions

    The pitch is the median of center differences: one lost or extra row does
    not spoil it (a menu may have a separator between rows, and the first row
    may carry a heading of another height).

    Args:
        path: an image.
        rect: (x0, y0, x1, y1) — a window strictly over a text column; otherwise
            dark pixels of the background/icons will gather too.
        thresh: the dark threshold (mean across channels).
        min_height: thinner rows are antialiasing, dropped.

    Returns:
        {'file', 'rows': [(y0, y1)], 'centers': [...], 'pitch': float|None}
        — the pitch in pixels, None if there are fewer than two rows.
    """
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    h, w = img.shape[:2]
    y0, y1 = (rect[1], rect[3]) if rect else (0, h)
    x0, x1 = (rect[0], rect[2]) if rect else (0, w)
    dark = (img[y0:y1, x0:x1].mean(axis=2) < thresh).sum(axis=1) > 0
    dark = _merge_gaps(dark, IMAGE_SCAN_ROW_GAP)

    rows, start = [], None
    for i, v in enumerate(dark):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if i - start >= min_height:
                rows.append((y0 + start, y0 + i - 1))
            start = None
    if start is not None and len(dark) - start >= min_height:
        rows.append((y0 + start, y0 + len(dark) - 1))
    centers = [round((a + b) / 2, 1) for a, b in rows]
    pitch = None
    if len(centers) >= 2:
        pitch = float(np.median(np.diff(centers)))
    return {'file': path, 'rows': rows, 'centers': centers, 'pitch': pitch}


def image_scan_glyph(path, rect, thresh=IMAGE_SCAN_THRESH - 10) -> dict:
    """
    The bounds of dark glyphs in a window — the actual height of drawn text.

    Search: bounds of dark glyphs in a window, actual height of drawn text, glyph bounding box

    It checks `font-size` against a phone cap measure: the font size is about
    1.4 times the cap height (Roboto ~0.71 em, headless-render fonts differ),
    so calibration runs on the drawn height, not on "44 px = cap" by eye.

    Args:
        path: an image.
        rect: (x0, y0, x1, y1) — a window containing only the wanted text;
            the dot over "і" and "д" tails enter the bounds — place the window
            over a row without ascenders when you need the cap.
        thresh: the dark threshold.

    Returns:
        {'file', 'x0', 'y0', 'x1', 'y1', 'w', 'h', 'count'}.

    Raises:
        ValueError: the window has no dark pixels (the window misses the text or
            the threshold is below the text tone).
    """
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    x0, y0, x1, y1 = (int(v) for v in rect)
    reg = img[y0:y1, x0:x1]
    ys, xs = np.where(reg.mean(axis=2) < thresh)
    if ys.size == 0:
        raise ValueError(f'the window {tuple(rect)} has no dark pixels at '
                         f'threshold {thresh} — the window misses the text or the threshold is small')
    gx0, gy0, gx1, gy1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
    return {'file': path, 'x0': x0 + gx0, 'y0': y0 + gy0,
            'x1': x0 + gx1, 'y1': y0 + gy1,
            'w': gx1 - gx0 + 1, 'h': gy1 - gy0 + 1, 'count': int(ys.size)}


def image_scan_windows(path, windows, thresh=IMAGE_SCAN_THRESH) -> dict:
    """
    A batch of dark-ink bounds over named windows — one pass over the frame.

    Search: batch of dark ink bounds over named windows, one pass over the frame windows, measure many windows

    Comparing markup with a shot always runs over a list of control points (a
    heading, a number, table rows), not one window: `image_scan_glyph` throws
    ValueError on an empty window, and a ten-window check shatters into ten
    calls with wrappers. Here an empty window is `None` in the answer: "no ink"
    is a check result, not an exception.

    Args:
        path: an image.
        windows: {name: (x0, y0, x1, y1)} — windows in frame coordinates.
        thresh: the dark threshold, as in `image_scan_glyph`.

    Returns:
        {'file', 'windows': {name: {'x0','y0','x1','y1','w','h','count'} | None}}
    """
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    out = {}
    for name, rect in windows.items():
        out[name] = _ink_bbox(img, rect, thresh)
    return {'file': path, 'windows': out}


def image_scan_windows_diff(path_a, path_b, windows, offset='auto',
                            thresh=IMAGE_SCAN_THRESH,
                            tol=IMAGE_SCAN_DIFF_TOL) -> dict:
    """
    A compare of two frames over named windows with a constant offset.

    Search: compare two frames over named windows, window diff with constant offset, compare windows across frames

    Frames of one screen often lie shifted (a phone screenshot with a status
    bar against a headless render, a frame before and after a markup edit):
    they compare not pixels but the ink frame of each control point after the
    constant is removed. The offset is taken as the median of top-left corner
    differences over windows with ink on both sides — the median is not spoiled
    by one slipped window; that same window shows in a large `resid` in the report.

    Args:
        path_a, path_b: images; b is the checked frame (a render against the original).
        windows: {name: (x0, y0, x1, y1)} — windows in frame a coordinates; for
            b the window shifts by offset.
        offset: 'auto' — the median offset (re-measured over the shifted window
            until it settles); None — treat as zero; (dx, dy) — given by hand
            (e.g. taken from a single measure).
        thresh: the dark threshold for both frames.
        tol: the allowed residual per axis, pixels.

    Returns:
        {'file_a', 'file_b', 'offset': (dx, dy) | None, 'tol',
         'ok': bool, 'bad': [names],
         'windows': {name: {'a', 'b',            # bounds or None
                           'delta': (dx, dy) | None,   # b − a as is
                           'resid': (dx, dy) | None,   # delta − offset
                           'ok': bool}}}
        An empty window on both sides is ok (a consistent absence); empty on one
        side — not ok, that is missing or extra content.
    """
    img_a = np.asarray(Image.open(path_a).convert('RGB'), dtype=np.int32)
    img_b = np.asarray(Image.open(path_b).convert('RGB'), dtype=np.int32)
    base = (0, 0) if offset in ('auto', None) else offset
    boxes = _pair_boxes(img_a, img_b, windows, thresh, base)
    if offset == 'auto':
        # Shifted content may end up cropped by the edge of the unshifted window
        # (the measure would show the window edge instead of the ink edge): the
        # median is recomputed over the shifted windows until it settles. It
        # settles in one or two passes.
        for _ in range(3):
            new = _median_offset(boxes) or (0, 0)
            if new == base:
                break
            base = new
            boxes = _pair_boxes(img_a, img_b, windows, thresh, base)
        offset = base

    result, bad = {}, []
    for name, (a, b) in boxes.items():
        if a is None or b is None:
            entry = {'a': a, 'b': b, 'delta': None, 'resid': None,
                     'ok': a is None and b is None}
        else:
            delta = (b['x0'] - a['x0'], b['y0'] - a['y0'])
            resid = (delta[0] - base[0], delta[1] - base[1])
            entry = {'a': a, 'b': b, 'delta': delta, 'resid': resid,
                     'ok': abs(resid[0]) <= tol and abs(resid[1]) <= tol}
        result[name] = entry
        if not entry['ok']:
            bad.append(name)
    return {'file_a': path_a, 'file_b': path_b,
            'offset': tuple(offset) if offset else None, 'tol': tol,
            'ok': not bad, 'bad': bad, 'windows': result}


def _tone_mask(line, tone, tol):
    """The "does the line hit the tone" boolean over all pixels of a row/column.

    'chroma' — "colored": the channel spread is larger than the tolerance. A
    gray frame background (a page, a card, a placeholder) gives zero chroma,
    so chroma finds exactly the colored content on it without binding to a
    concrete hex — the tone-on-tone measure exists precisely because the color
    is unknown upfront.

    Channel is the last axis, reductions go by axis=-1: the function is called
    both with a line (n, 3) and with a frame field (h, w, 3) — image_scan_bbox.
    """
    if tone == 'white':
        return line.min(axis=-1) >= 255 - tol
    if tone == 'black':
        return line.max(axis=-1) <= tol
    if tone == 'chroma':
        return line.max(axis=-1) - line.min(axis=-1) > tol
    if len(tone) == 7 and tone[0] == '#':
        rgb = np.array([int(tone[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.int32)
        return (np.abs(line - rgb) <= tol).all(axis=-1)
    raise ValueError(
        f"tone — 'white', 'black', 'chroma' or '#rrggbb', got {tone!r}")


def _merge_gaps(mask, gap):
    """Merge gaps shorter than gap: AA slits inside glyphs are not row borders."""
    out = mask.copy()
    start = None
    for i, v in enumerate(mask):
        if not v and start is None:
            start = i
        elif v and start is not None:
            if i - start <= gap:
                out[start:i] = True
            start = None
    return out


def _ink_bbox(img, rect, thresh):
    """The dark bounds in a window or None; the window is clamped to the frame
    in silence — in a shifted compare a window legitimately sticks out."""
    h, w = img.shape[:2]
    x0 = max(int(rect[0]), 0)
    y0 = max(int(rect[1]), 0)
    x1 = min(int(rect[2]), w)
    y1 = min(int(rect[3]), h)
    if x0 >= x1 or y0 >= y1:
        return None
    reg = img[y0:y1, x0:x1]
    ys, xs = np.where(reg.mean(axis=2) < thresh)
    if ys.size == 0:
        return None
    gx0, gy0 = x0 + int(xs.min()), y0 + int(ys.min())
    gx1, gy1 = x0 + int(xs.max()), y0 + int(ys.max())
    return {'x0': gx0, 'y0': gy0, 'x1': gx1, 'y1': gy1,
            'w': gx1 - gx0 + 1, 'h': gy1 - gy0 + 1, 'count': int(ys.size)}


def _shifted(rect, offset):
    dx, dy = (int(v) for v in offset)
    return (rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy)


def _median_offset(boxes):
    """The median of top-left corner differences over windows with ink on both sides."""
    deltas = [(b['x0'] - a['x0'], b['y0'] - a['y0'])
              for a, b in boxes.values() if a is not None and b is not None]
    if not deltas:
        return None
    return (int(np.median([d[0] for d in deltas])),
            int(np.median([d[1] for d in deltas])))


def _pair_boxes(img_a, img_b, windows, thresh, base):
    """Bounds pairs (a, b): the a window as given, the b window shifted by base."""
    return {name: (_ink_bbox(img_a, rect, thresh),
                   _ink_bbox(img_b, _shifted(rect, base), thresh))
            for name, rect in windows.items()}


def _rect(spec):
    return tuple(int(v) for v in spec.split(','))


def _windows(specs):
    """A list of `--window NAME=x0,y0,x1,y1` into a dict; names keep the order."""
    if not specs:
        raise SystemExit('need at least one --window NAME=x0,y0,x1,y1')
    out = {}
    for spec in specs:
        name, sep, box = spec.partition('=')
        # the box is exactly four numbers: 'a=0,0' would fall apart later at rect[3]
        if not sep or not name or len(box.split(',')) != 4:
            raise SystemExit(f'--window {spec!r}: expected NAME=x0,y0,x1,y1')
        out[name] = _rect(box)
    return out


def _offset(spec):
    if spec in ('auto', 'none'):
        return 'auto' if spec == 'auto' else None
    parts = spec.split(',')
    if len(parts) != 2:
        raise SystemExit('--offset: auto | none | dx,dy')
    return tuple(int(v) for v in parts)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description='Linear measures of a frame')
    ap.add_argument('command',
                    choices=['runs', 'bbox', 'rows', 'glyph', 'windows', 'diff'])
    ap.add_argument('path', nargs='+', help='an image (diff — two: a b)')
    ap.add_argument('--axis', default='y', choices=['x', 'y'], help='runs')
    ap.add_argument('--pos', type=int, help='the cut across; by center')
    ap.add_argument('--tone',
                    help="white|black|chroma|#hex (runs default to white, "
                         "bbox — chroma)")
    ap.add_argument('--tol', type=int, help='the tone tolerance (runs) / residual px (diff)')
    ap.add_argument('--min', type=int, default=IMAGE_SCAN_MIN_RUN, help='runs')
    ap.add_argument('--rect', help='x0,y0,x1,y1 the search zone')
    ap.add_argument('--thresh', type=int, default=IMAGE_SCAN_THRESH)
    ap.add_argument('--alpha-thresh', type=int, default=0,
                    help='bbox: count only pixels with alpha above the threshold '
                         '(128 — for RGBA icons)')
    ap.add_argument('--window', action='append', metavar='NAME=x0,y0,x1,y1',
                    help='a window for windows/diff, repeat per number of points')
    ap.add_argument('--offset', default='auto',
                    help="diff: auto — the median offset, none — without, or dx,dy")
    ns = ap.parse_args()
    try:
        rect = _rect(ns.rect) if ns.rect else None
        if ns.command == 'runs':
            tol = ns.tol if ns.tol is not None else IMAGE_SCAN_TOL
            r = image_scan_runs(ns.path[0], axis=ns.axis, pos=ns.pos,
                                tone=ns.tone or 'white',
                                tol=tol, min_len=ns.min, rect=rect)
            print(f"cut {ns.axis}={r['pos']}, tone {r['tone']}: {r['count']}")
            for a, b in r['runs']:
                print(f'  {a}..{b}  (len {b - a + 1})')
        elif ns.command == 'bbox':
            tol = ns.tol if ns.tol is not None else IMAGE_SCAN_TOL
            r = image_scan_bbox(ns.path[0], tone=ns.tone or 'chroma',
                                tol=tol, rect=rect, alpha_thresh=ns.alpha_thresh)
            if r['box'] is None:
                print(f"tone {r['tone']}: clean, 0 pixels")
            else:
                x0, y0, x1, y1 = r['box']
                print(f"bounds {x0},{y0} — {x1},{y1} "
                      f"(tone {r['tone']}, {r['count']} pixels, canvas share "
                      f"w {r['share_w']:.3f} h {r['share_h']:.3f})")
        elif ns.command == 'rows':
            r = image_scan_rows(ns.path[0], rect=rect, thresh=ns.thresh)
            print(f"{len(r['rows'])} rows, pitch {r['pitch']}")
            for (a, b), c in zip(r['rows'], r['centers']):
                print(f'  {a}..{b}  center {c}')
        elif ns.command == 'glyph':
            if not rect:
                raise SystemExit('glyph needs --rect x0,y0,x1,y1')
            r = image_scan_glyph(ns.path[0], rect, thresh=ns.thresh)
            print(f"bounds {r['x0']},{r['y0']} — {r['x1']},{r['y1']} "
                  f"(w {r['w']} h {r['h']}, {r['count']} pixels)")
        elif ns.command == 'windows':
            r = image_scan_windows(ns.path[0], _windows(ns.window),
                                   thresh=ns.thresh)
            for name, box in r['windows'].items():
                if box is None:
                    print(f'{name}\tempty')
                else:
                    print(f"{name}\t{box['x0']},{box['y0']} — {box['x1']},{box['y1']}"
                          f"  (w {box['w']} h {box['h']}, {box['count']} pixels)")
        else:
            if len(ns.path) != 2:
                raise SystemExit('diff needs two images: a and b')
            tol = ns.tol if ns.tol is not None else IMAGE_SCAN_DIFF_TOL
            r = image_scan_windows_diff(ns.path[0], ns.path[1], _windows(ns.window),
                                        offset=_offset(ns.offset),
                                        thresh=ns.thresh, tol=tol)
            off = 'not found' if r['offset'] is None else tuple(r['offset'])
            verdict = ('settles' if r['ok']
                       else 'diverges — ' + ', '.join(r['bad']))
            print(f"offset {off}, tolerance {r['tol']} px, verdict: {verdict}")
            for name, e in r['windows'].items():
                resid = '—' if e['resid'] is None else tuple(e['resid'])
                print(f"{name}\tresidual {resid}\t{'ok' if e['ok'] else 'HURTS'}")
    except (ValueError, FileNotFoundError) as err:
        raise SystemExit(f'error: {err}')
