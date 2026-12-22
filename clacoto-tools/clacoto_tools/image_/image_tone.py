"""
Per-row hue of a frame: a per-channel profile and the "band" verdict.

Search: per row hue of a frame, channel profile and band verdict, measure tone rows of an image
Documentation: image_tone

It answers the question no window measure asks: "does the tone drift across
the frame smoothly or as a step". The eye sees a yellow band on a light
background before modes and window means can — those average an even field
with a blot and report "just slightly warmer". Here the profile is per row:
for each row the median of a channel difference (green minus blue by default)
over sufficiently bright pixels. Dark ones (text, shadows, outlines) do not
enter the median, so letters in a row do not shift the profile.

Two cuts: `image_tone_rows` — a plain `(y, value)` profile for a chart or
row-by-row compare of two frames; `image_tone_band` — a verdict in one
number: the largest jump between neighboring rows, its place and
neighborhoods. Only a step counts as a band (`band`); the slow background
gradient is the wallpaper norm and stays "even".

Where a page is flooded with a gradient, "card minus background" means taken
on different rows lie — glass and cards have a second cut:
`image_tone_row_delta` measures the delta within one row, `image_tone_edge`
— a profile across a tile boundary (background, rim, panel), and
`image_tone_glass_contract` / `image_tone_glass_solve` /
`image_tone_glass_verify` hold the glass contract `delta = a * (F - bg)`: the
fill of a translucent plate by the original's measure and the clone's check
with a live shot (baked in `image_glass`).

A phone screenshot is darker than the same frame baked into webp — comparisons
run on the channel difference and its profile, not on absolute RGB
(the rakes — `clacoto-tools/docs/tool/image_tooling.md`).
"""
import numpy as np
from PIL import Image

IMAGE_TONE_MIN_LUMA = 150   # the "bright" pixel threshold: below — text and shadows, not background
IMAGE_TONE_STEP = 7         # sampling decimation along x: the median has enough samples
IMAGE_TONE_MIN_JUMP = 6     # the jump between neighboring rows to call it a band
IMAGE_TONE_CHANS = {'r': 0, 'g': 1, 'b': 2}
IMAGE_TONE_GLASS_TOL = 1.0  # the glass contract check residual, per channel, RGB units


def image_tone_rows(path, rect=None, chan='g-b',
                    min_luma=IMAGE_TONE_MIN_LUMA, step=IMAGE_TONE_STEP) -> dict:
    """
    The channel-difference profile over rows: (y, median) for each row of the window.

    Search: channel difference profile over rows, per row median of a window, tone profile by row

    Args:
        path: an image or a screenshot.
        rect: (x0, y0, x1, y1) — the measure window; empty — the whole frame.
        chan: the channel difference: 'g-b', 'b-g', 'r-b', 'r-g' …
        min_luma: pixels darker (minimum across channels) do not enter the median.
        step: the sampling decimation along x, pixels.

    Returns:
        {'file', 'chan', 'rect', 'rows': [(y, median | None)], 'count'};
        the median is rounded to an integer; None — the row has no bright pixel at all.

    Raises:
        ValueError: an unknown chan; rect does not lie in the frame.
    """
    a, x0, y0, x1, y1 = _window(path, rect)
    c1, c2 = _chan_pair(chan)
    band = a[y0:y1, x0:x1:step, :]
    bright = band.min(axis=2) >= min_luma
    diff = band[:, :, c1].astype(np.int32) - band[:, :, c2].astype(np.int32)
    rows = []
    for i in range(band.shape[0]):
        vals = diff[i][bright[i]]
        rows.append((y0 + i, int(round(float(np.median(vals)))) if vals.size else None))
    return {'file': path, 'chan': chan, 'rect': (x0, y0, x1, y1),
            'rows': rows, 'count': sum(v is not None for _, v in rows)}


def image_tone_band(path, rect=None, chan='g-b',
                    min_luma=IMAGE_TONE_MIN_LUMA, step=IMAGE_TONE_STEP,
                    min_jump=IMAGE_TONE_MIN_JUMP) -> dict:
    """
    The "band" verdict from the profile: the largest jump between neighboring rows.

    Search: band verdict from the profile, largest jump between neighboring rows, is there a tone band

    A band is a step in one place (the background before and after differ in
    tone); the slow gradient typical of wallpapers and glass is not a band.
    Rows without bright pixels drop out of the sequence, neighbors are taken
    by the nearest measured ones.

    Args:
        path, rect, chan, min_luma, step: as in `image_tone_rows`.
        min_jump: the minimum absolute jump size, `IMAGE_TONE_MIN_JUMP`.

    Returns:
        {'file', 'chan', 'rect', 'band': bool, 'band_y', 'jump', 'before',
         'after', 'max_jump'}; `band_y` — the first row of the new tone, `jump` —
        signed (after minus before), None — there are no measured rows at all.
    """
    rows = [r for r in image_tone_rows(path, rect=rect, chan=chan,
                                       min_luma=min_luma, step=step)['rows']
            if r[1] is not None]
    if len(rows) < 2:
        return {'file': path, 'chan': chan, 'band': False, 'band_y': None,
                'jump': None, 'before': None, 'after': None, 'max_jump': None}
    best_i, best = 1, rows[1][1] - rows[0][1]
    for i in range(2, len(rows)):
        d = rows[i][1] - rows[i - 1][1]
        if abs(d) > abs(best):
            best_i, best = i, d
    return {'file': path, 'chan': chan, 'band': abs(best) >= min_jump,
            'band_y': rows[best_i][0], 'jump': best,
            'before': rows[best_i - 1][1], 'after': rows[best_i][1],
            'max_jump': max(abs(rows[i][1] - rows[i - 1][1])
                            for i in range(1, len(rows)))}


def image_tone_row_delta(path, y, bg, card, height=1) -> dict:
    """
    Card minus background on the same row: an honest delta on a gradient page.

    Search: card minus background on the same row, honest delta on a gradient page, row tone delta

    The "card minus gap" mean taken on different rows lies by 5-10 units: the
    page background has a vertical gradient, and the gap and the card fall on
    different heights. Here both windows are measured on one row `y` (a band
    of `height` rows): `bg` is the background beside the card, `card` inside
    it. Glyphs and text inside a window drag the mean toward dark, so windows
    are chosen where the field is clean.

    Args:
        path: an image or a screenshot.
        y: the top of the measure band, row.
        bg: (x0, x1) — the background window, outside the card.
        card: (x0, x1) — the card window.
        height: the band height, rows.

    Returns:
        {'file', 'y', 'height', 'bg', 'card', 'bg_rgb', 'card_rgb', 'delta'};
        rgb — the mean over the window and channel, rounded to an integer,
        `delta` — card_rgb minus bg_rgb, over the three channels.

    Raises:
        ValueError: the windows or the band do not lie in the frame.
    """
    img, _, _, w, h = _window(path, None)
    bx0, bx1 = (int(v) for v in bg)
    cx0, cx1 = (int(v) for v in card)
    height = int(height)
    if not (0 <= bx0 < bx1 <= w and 0 <= cx0 < cx1 <= w):
        raise ValueError(f'the windows bg {(bx0, bx1)} / card {(cx0, cx1)} do not lie in the width {w}')
    if not (height >= 1 and 0 <= y < h and y + height <= h):
        raise ValueError(f'the band y={y} height={height} does not lie in the height {h}')
    bg_rgb = _rgb_mean(img, y, height, bx0, bx1)
    card_rgb = _rgb_mean(img, y, height, cx0, cx1)
    return {'file': path, 'y': int(y), 'height': height, 'bg': (bx0, bx1),
            'card': (cx0, cx1), 'bg_rgb': bg_rgb, 'card_rgb': card_rgb,
            'delta': tuple(c - b for c, b in zip(card_rgb, bg_rgb))}


def image_tone_edge(path, y, x, w=3, probe=None, height=1) -> dict:
    """
    A profile across the tile boundary: background, rim, panel, and their delta.

    Search: profile across a tile boundary, background rim panel and delta, tone across an edge

    The dark rim of glass is checked by a number, not by eye: the mean of `w`
    columns before the boundary (background outside the glass), `w` columns
    starting at `x` (the rim itself) and `w` columns right after it (the panel
    at the glass). The panel is wide — its true color is taken from a deeper
    `probe` window (say, columns 300..800), and `delta` is counted by it: at
    the boundary itself the color is still tinted by the rim. The metric for
    calibrating the rim alpha in `image_glass`: alpha scales the "darkness"
    almost linearly (measure: 70/255 → −29, 40 → −21, 12 → −7 on a 2 px rim).
    It is measured with a live screen shot — a baked webp has no background,
    the same numbers would come out different.

    Args:
        path: a screenshot.
        y: row.
        x: the boundary — the first rim column.
        w: the width of each of the three zones, columns.
        probe: (x0, x1) — the deep panel window; empty — the delta over the zone after the boundary.
        height: the band height, rows.

    Returns:
        {'file', 'y', 'x', 'w', 'before_rgb', 'edge_rgb', 'after_rgb',
         'probe_rgb', 'delta'}; `probe_rgb` — None when the window is not given,
         `delta` — edge_rgb minus probe_rgb (or minus after_rgb without probe).

    Raises:
        ValueError: the zones do not lie in the frame.
    """
    img, _, _, w_img, h = _window(path, None)
    w, y, x, height = int(w), int(y), int(x), int(height)
    if w < 1 or height < 1:
        raise ValueError(f'w and height — integers >= 1; got w={w}, height={height}')
    if not (x - w >= 0 and x + 2 * w <= w_img):
        raise ValueError(f'the zones around x={x} of width {w} do not lie in the width {w_img}')
    if not (0 <= y < h and y + height <= h):
        raise ValueError(f'the band y={y} height={height} does not lie in the height {h}')
    before = _rgb_mean(img, y, height, x - w, x)
    edge = _rgb_mean(img, y, height, x, x + w)
    after = _rgb_mean(img, y, height, x + w, x + 2 * w)
    probe_rgb = None
    if probe is not None:
        p0, p1 = (int(v) for v in probe)
        if not (0 <= p0 < p1 <= w_img):
            raise ValueError(f'the probe window {(p0, p1)} does not lie in the width {w_img}')
        probe_rgb = _rgb_mean(img, y, height, p0, p1)
    ref = probe_rgb if probe_rgb is not None else after
    return {'file': path, 'y': y, 'x': x, 'w': w, 'before_rgb': before,
            'edge_rgb': edge, 'after_rgb': after, 'probe_rgb': probe_rgb,
            'delta': tuple(e - r for e, r in zip(edge, ref))}


def image_tone_glass_contract(bg, fill, alpha) -> dict:
    """
    The glass contract: delta = a * (F - bg).

    Search: glass contract delta equals alpha times fill minus background, glass tone contract, expected glass delta

    A translucent plate of color F with alpha `alpha` (0..255, as it lies in
    webp) over the background bg gives the delta `delta` on screen — by this
    formula the clone's fill is chosen from the measured delta of the original
    (`image_tone_glass_solve`) and the result is checked
    (`image_tone_glass_verify`). The formula works on both the light and the
    dark wallpaper phase: bg enters directly, the color difference sets the
    delta sign.

    Args:
        bg: (r, g, b) — the background: a live measure or the wallpaper color.
        fill: (r, g, b) — the plate fill color.
        alpha: the plate alpha, 0..255.

    Returns:
        {'bg', 'fill', 'alpha', 'share' — alpha/255, 'delta': (d0, d1, d2) —
         real, to hundredths}.

    Raises:
        ValueError: alpha outside (0, 255].
    """
    a = _glass_alpha(alpha)
    bg3, f3 = _rgb3(bg, 'bg'), _rgb3(fill, 'fill')
    return {'bg': bg3, 'fill': f3, 'alpha': int(alpha), 'share': round(a, 4),
            'delta': tuple(round(a * (f - b), 2) for f, b in zip(f3, bg3))}


def image_tone_glass_solve(bg, delta, alpha) -> dict:
    """
    The reverse contract: the fill F from the measured delta and alpha, F = bg + delta / a.

    Search: reverse contract fill from delta and alpha, solve the glass fill color, fill from measured delta

    Needed when the card delta is already known from the original and the
    clone's palette is written for it: measure the delta — get the plate color
    for the chosen alpha. Rounding to integers 0..255; a channel that went out
    of bounds is listed in 'clipped' — meaning the alpha is too small for such
    a delta, the color would go "past white".

    Args:
        bg: (r, g, b) — the background under the plate.
        delta: (d0, d1, d2) — the wanted card delta relative to the background.
        alpha: the plate alpha, 0..255.

    Returns:
        {'bg', 'delta', 'alpha', 'share', 'fill': (r, g, b) — integers 0..255,
         'clipped': the channels out of bounds, 'delta_check' — the contract
        recomputed with the fill (what survived the rounding)}.
    """
    a = _glass_alpha(alpha)
    bg3 = _rgb3(bg, 'bg')
    d3 = tuple(float(v) for v in delta)
    if len(d3) != 3:
        raise ValueError(f'delta — three numbers, got {delta!r}')
    raw = [b + d / a for b, d in zip(bg3, d3)]
    fill = tuple(min(255, max(0, int(round(v)))) for v in raw)
    clipped = tuple(name for name, v in zip('rgb', raw) if not 0 <= v <= 255)
    return {'bg': bg3, 'delta': d3, 'alpha': int(alpha), 'share': round(a, 4),
            'fill': fill, 'clipped': clipped,
            'delta_check': image_tone_glass_contract(bg3, fill, alpha)['delta']}


def image_tone_glass_verify(path, y, bg, card, fill, alpha,
                            tol=IMAGE_TONE_GLASS_TOL, height=1) -> dict:
    """
    Checking the clone with a live shot: the measured row delta — against the contract.

    Search: check the clone with a live shot, measured row delta against the contract, verify glass tone

    The expected is computed from the background of the same shot (the `bg`
    window), so the check does not stumble over the wallpaper gradient and
    does not require the on-screen background to match the reference color.
    `ok` — the largest residual across channels is at most `tol` units.

    Args:
        path, y, bg, card, height: as in `image_tone_row_delta`.
        fill: (r, g, b) — the plate fill it was baked with.
        alpha: its alpha, 0..255.
        tol: the residual tolerance per channel, `IMAGE_TONE_GLASS_TOL`.

    Returns:
        {'file', 'y', 'measured', 'expected', 'residual', 'ok',
         'bg_rgb', 'card_rgb'}; expected and residual — real numbers.
    """
    m = image_tone_row_delta(path, y, bg, card, height=height)
    a = _glass_alpha(alpha)
    f3 = _rgb3(fill, 'fill')
    expected = tuple(round(a * (f - b), 2) for f, b in zip(f3, m['bg_rgb']))
    residual = tuple(round(md - e, 2) for md, e in zip(m['delta'], expected))
    return {'file': path, 'y': m['y'], 'bg_rgb': m['bg_rgb'], 'card_rgb': m['card_rgb'],
            'measured': m['delta'], 'expected': expected, 'residual': residual,
            'alpha': int(alpha), 'ok': max(abs(r) for r in residual) <= tol}


def main() -> None:
    """CLI: `python -m image_.image_tone rows|band|delta|edge|glass …`.

    Search: tone tools from the command line, rows band delta edge glass as cli, run tone measurement in the shell
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Per-row hue of a frame: a channel-difference profile and '
                    'the "band or smooth gradient" verdict; the card and rim '
                    'delta within one row, the glass fill contract.')
    ap.add_argument('command', choices=['rows', 'band', 'delta', 'edge', 'glass'])
    ap.add_argument('path', nargs='?', default='',
                    help='an image or a screenshot (not needed for glass)')
    ap.add_argument('--rect', default='', help='the measure window x0,y0,x1,y1; empty — the whole frame')
    ap.add_argument('--chan', default='g-b', help="the channel difference: 'g-b', 'r-b' …")
    ap.add_argument('--min-luma', type=int, default=IMAGE_TONE_MIN_LUMA,
                    help='the bright pixel threshold, minimum across channels')
    ap.add_argument('--step', type=int, default=IMAGE_TONE_STEP,
                    help='the sampling decimation along x')
    ap.add_argument('--min-jump', type=int, default=IMAGE_TONE_MIN_JUMP,
                    help='band: which jump to call a band')
    ap.add_argument('--y', type=int, default=None, help='delta/edge: the measure row')
    ap.add_argument('--x', type=int, default=None, help='edge: the first rim column')
    ap.add_argument('--w', type=int, default=3, help='edge: the rim zone width, columns')
    ap.add_argument('--bg', default='', help='delta: the background window x0,x1; glass: the background color r,g,b')
    ap.add_argument('--card', default='', help='delta: the card window x0,x1')
    ap.add_argument('--probe', default='', help='edge: the deep panel window x0,x1')
    ap.add_argument('--height', type=int, default=1, help='delta/edge: the band height, rows')
    ap.add_argument('--fill', default='', help='glass: the fill r,g,b[,a]')
    ap.add_argument('--alpha', type=int, default=None, help='glass: alpha 0..255, by default from fill')
    ap.add_argument('--delta', default='',
                    help='glass: solve the reverse task — find the fill from the delta d0,d1,d2 '
                         '(negative ones — write with "=": --delta=-7,-7,-7)')
    ns = ap.parse_args()
    rect = tuple(int(v) for v in ns.rect.split(',')) if ns.rect else None

    def _need_path():
        if not ns.path:
            raise SystemExit(f'error: {ns.command}: need a screenshot or an image')

    def _win(raw, name, shape):
        parts = tuple(int(v) for v in raw.split(',')) if raw else None
        if parts is not None and len(parts) != len(shape.split(',')):
            raise SystemExit(f'error: {name}: expected {shape}, got {raw!r}')
        return parts

    try:
        if ns.command == 'rows':
            _need_path()
            res = image_tone_rows(ns.path, rect=rect, chan=ns.chan,
                                  min_luma=ns.min_luma, step=ns.step)
            stride = max(1, len(res['rows']) // 80)
            print(f'{ns.path}: profile {ns.chan}, window {res["rect"]}, '
                  f'rows {res["count"]}')
            for y, v in res['rows'][::stride]:
                print(f'  y={y:>5} ' + ('—' if v is None else f'{v:+d}'))
        elif ns.command == 'band':
            _need_path()
            res = image_tone_band(ns.path, rect=rect, chan=ns.chan,
                                  min_luma=ns.min_luma, step=ns.step,
                                  min_jump=ns.min_jump)
            if res['band_y'] is None:
                print(f'{ns.path}: {ns.chan} — nothing to measure (no bright pixels)')
            elif res['band']:
                print(f'{ns.path}: band y={res["band_y"]} — jump {res["jump"]:+d}, '
                      f'before {res["before"]:+d}, after {res["after"]:+d}')
            else:
                print(f'{ns.path}: even — the largest jump {res["max_jump"]:+d}')
        elif ns.command == 'delta':
            _need_path()
            if ns.y is None:
                raise SystemExit('error: delta: need --y')
            res = image_tone_row_delta(ns.path, ns.y,
                                       _win(ns.bg, '--bg', 'x0,x1'),
                                       _win(ns.card, '--card', 'x0,x1'),
                                       height=ns.height)
            print(f'{ns.path}: y={res["y"]} bg{res["bg"]}={res["bg_rgb"]} '
                  f'card{res["card"]}={res["card_rgb"]} delta {res["delta"]}')
        elif ns.command == 'edge':
            _need_path()
            if ns.y is None or ns.x is None:
                raise SystemExit('error: edge: need --y and --x')
            res = image_tone_edge(ns.path, ns.y, ns.x, w=ns.w,
                                  probe=_win(ns.probe, '--probe', 'x0,x1'),
                                  height=ns.height)
            ref = 'probe' if res['probe_rgb'] else 'after'
            print(f'{ns.path}: y={res["y"]} x={res["x"]} w={res["w"]} — '
                  f'before {res["before_rgb"]}, rim {res["edge_rgb"]}, '
                  f'after {res["after_rgb"]}; delta by {ref} {res["delta"]}')
        elif ns.command == 'glass':
            fill = tuple(int(v) for v in ns.fill.split(',')) if ns.fill else None
            if fill and len(fill) not in (3, 4):
                raise SystemExit(f'error: glass: need --fill r,g,b[,a], got {ns.fill!r}')
            alpha = ns.alpha if ns.alpha is not None else (fill[3] if fill and len(fill) == 4 else None)
            if ns.path and ns.card:  # verification with a live shot: bg/card — x0,x1 windows
                if ns.y is None:
                    raise SystemExit('error: glass (verify): need --y')
                if not fill or len(fill) < 3:
                    raise SystemExit('error: glass (verify): need --fill r,g,b[,a]')
                if alpha is None:
                    raise SystemExit('error: glass: alpha — fourth in --fill or via --alpha')
                res = image_tone_glass_verify(ns.path, ns.y,
                                              _win(ns.bg, '--bg', 'x0,x1'),
                                              _win(ns.card, '--card', 'x0,x1'),
                                              fill[:3], alpha, height=ns.height)
                print(f'{ns.path}: y={res["y"]} measured {res["measured"]}, '
                      f'expected {res["expected"]}, residual {res["residual"]} — '
                      f'{"OK" if res["ok"] else "NOT in tolerance"}')
            elif ns.delta:  # fill is not needed: solve computes it
                bg3 = _win(ns.bg, '--bg', 'r,g,b')
                if not bg3:
                    raise SystemExit('error: glass: need --bg r,g,b to solve')
                if alpha is None:
                    raise SystemExit('error: glass: need --alpha to solve')
                d3 = _win(ns.delta, '--delta', 'd0,d1,d2')
                res = image_tone_glass_solve(bg3, d3, alpha)
                print(f'glass: fill {res["fill"]} for the delta {d3} at alpha {alpha}/255 '
                      f'(share {res["share"]}); recheck {res["delta_check"]}'
                      + (f'; CHANNELS OUT OF BOUNDS: {res["clipped"]}' if res['clipped'] else ''))
            else:
                if not fill or len(fill) < 3:
                    raise SystemExit('error: glass: expected --fill r,g,b[,a]')
                if alpha is None:
                    raise SystemExit('error: glass: alpha — fourth in --fill or via --alpha')
                bg3 = _win(ns.bg, '--bg', 'r,g,b')
                if not bg3:
                    raise SystemExit('error: glass: expected --bg r,g,b (or --delta to solve)')
                res = image_tone_glass_contract(bg3, fill[:3], alpha)
                print(f'glass: bg {res["bg"]} fill {res["fill"]} alpha {alpha}/255 '
                      f'(share {res["share"]}) → delta {res["delta"]}')
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')


def _rgb_mean(img, y, height, x0, x1) -> tuple:
    """The mean color of the band [y, y+height) × [x0, x1), rounded to integers."""
    vals = img[y:y + height, x0:x1].mean(axis=(0, 1))
    return tuple(int(round(float(v))) for v in vals)


def _glass_alpha(alpha) -> float:
    """Alpha 0..255 into a share; never let it out of bounds — no time to divide by zero."""
    a = float(alpha)
    if not (0 < a <= 255):
        raise ValueError(f'alpha — an integer 1..255 (as it lies in webp), got {alpha!r}')
    return a / 255.0


def _rgb3(value, name) -> tuple:
    """Three integer channels from a color tuple (the alpha, if fourth, is dropped)."""
    parts = tuple(int(v) for v in value)
    if len(parts) not in (3, 4):
        raise ValueError(f'{name} — (r, g, b) or (r, g, b, a), got {value!r}')
    return parts[:3]


def _window(path, rect) -> tuple:
    """The frame as an int32 array and a checked window; empty rect — the whole frame."""
    img = np.asarray(Image.open(path).convert('RGB'), dtype=np.int32)
    h, w = img.shape[:2]
    if rect is None:
        return img, 0, 0, w, h
    x0, y0, x1, y1 = (int(v) for v in rect)
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f'rect {tuple(rect)} does not lie in the frame {w}x{h}')
    return img, x0, y0, x1, y1


def _chan_pair(chan) -> tuple:
    """Channel indices from a 'g-b' record."""
    parts = str(chan).split('-')
    if len(parts) != 2 or not all(p in IMAGE_TONE_CHANS for p in parts):
        raise ValueError(f"chan — a difference of form 'g-b' over r, g, b; got {chan!r}")
    return IMAGE_TONE_CHANS[parts[0]], IMAGE_TONE_CHANS[parts[1]]


if __name__ == '__main__':
    main()
