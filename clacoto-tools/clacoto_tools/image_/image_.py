"""
Images: background measurement, tone matching against a reference, window audit, seam checking.

Search: image background measurement and tone matching, window audit and seam checking, measure and match frame tone
Documentation: image_tooling

It answers the questions used to compare a batch of images with each other and an
image with what is drawn over it (CSS backdrops, baked-text caps): "how bright
did the background turn out" (`image_measure`), "make it look like the
reference" (`image_match`), "is the measure window misleading — is the background
the same across the frame" (`image_audit`) and "is the joint visible at the
border of two regions" (`image_seam`). The background is the mode — the window's
most frequent color: text is always scarcer in the window than the backdrop, and
the frame-wide mean drifts away among the white cards.

Thin lines and markup have their own questions: "where is the border, how many
pixels of which color, what corners" (`image_stroke`), "what will this color be
on the toned frame" (`image_expose`), "is the tone contract of the markup's hex
literals intact" (`image_contract`) and "what share of the frame is this, minus
the crops" (`image_frac`).

The edit is piecewise-linear levels: the background point moves to the target
luma, black is pinned at zero, white at 255. The dark-text-on-background
contrast is preserved; only the backdrop's "exposure" changes. The profile is
idempotent only against the original, so `image_match` with `backup` always
edits from the untouched copy: a rerun repeats the first pass instead of adding
brightness twice. Measurement rakes — `clacoto-tools/docs/tool/image_tooling.md`.
"""
import re
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

# Pillow writes JPEG at quality 75 by default — on full-screen graphics that
# means visible artifacts around text; 95 is plenty for background edits.
IMAGE_JPEG_QUALITY = 95

# The zone-vs-median luma gap past which a zone counts as "unlike the rest":
# the eye notices neighbouring background regions at ~6 Rec.601 steps.
IMAGE_AUDIT_FLAG = 6

# Thin frame edges for the audit: they check whether the border matches the
# background — the measure window is usually taken near an edge. The 2% inset
# avoids the cards' rounded corners.
IMAGE_AUDIT_EDGES = {
    'top': (0.02, 0.005, 0.98, 0.035),
    'bottom': (0.02, 0.965, 0.98, 0.995),
    'left': (0.005, 0.02, 0.035, 0.98),
    'right': (0.965, 0.02, 0.995, 0.98),
}

# The luma jump between neighbouring profile pixels from which the eye reads a
# region border as an edge (a step), not as a smooth transition.
IMAGE_SEAM_STEP = 6

# The window around the border within which the verdict step is sought: a seam
# is a jump at the border, and letters caught in the long profile must not
# count as an edge (profiles with them are shown for debugging only).
IMAGE_SEAM_WINDOW = 3

# How many band positions across the axis the quiet-spot search (`best`)
# tries: the band is sought without glyphs, because text inflates the step and
# the verdict would lie. The stride is at least the band thickness — otherwise
# neighbouring probes would measure the same thing and count "quiet" thrice.
IMAGE_SEAM_SCAN = 96

# Markup color literals: hex (#rgb/#rgba/#rrggbb/#rrggbbaa) and rgb()/rgba();
# hex alpha is dropped, functional forms reduce to the same '#rrggbb'.
# Named colors and fractional values are deliberately absent: the tone
# contract stands on hex literals taken off an image.
_LITERAL_RE = re.compile(r'#([0-9a-fA-F]{3,8})\b|rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)', re.IGNORECASE)

# The pixel's luma deviation from the local background at which it belongs to
# a thin line: the eye holds a 3-px stroke by contrast of tens of steps; the
# AA transition is weaker — it is not part of the stroke's core.
IMAGE_STROKE_CONTRAST = 12

# How many pixels around a rectangle's side to look for the line. Also the
# ceiling of a still-visible radius: an arc past pad is unreadable on screen,
# and a radius estimate above pad is not guaranteed.
IMAGE_STROKE_PAD = 24

# The thickness of the profiling band along the side: the line's cross-section
# is the median across the band — lone text or noise pixels must not shift the center.
IMAGE_STROKE_BAND = 4

# The literal channel deviation from the measured mode within which the tone
# counts as matched: batch JPEG noise must not declare drift out of thin air.
IMAGE_CONTRACT_TOL = 3

# The maximum gap (in characters) between a literal and its attributing
# comment: attribution accepts the nearest comment, not the file's first —
# otherwise one note at the CSS top would excuse every literal in the markup.
IMAGE_CONTRACT_GAP = 300

# The tone contract's attribution in a comment: the source image and the
# measure window (`card_front.jpg (0.05,0.30,0.95,0.62)`). Without a window
# there is no attribution: "from the image" without one cannot be re-checked.
_ATTR_FILE_RE = re.compile(r'[\w.\-]*[\w\-]\.(?:png|jpe?g|webp)\b', re.IGNORECASE)
_ATTR_BOX_RE = re.compile(r'\(\s*(\d*\.?\d+)\s*,\s*(\d*\.?\d+)\s*,\s*(\d*\.?\d+)\s*,\s*(\d*\.?\d+)\s*\)')


# Where to look for a font with Cyrillic. Ordered by how commonly it is placed.
IMAGE_FONT_PATHS = ('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
                    '/usr/share/fonts/dejavu/DejaVuSans.ttf',
                    '/usr/share/fonts/TTF/DejaVuSans.ttf',
                    '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf')


def image_font(size: int = 15):
    """The caption font ON THE IMAGE with Cyrillic; without one, the built-in bitmap.

    Search: caption font on the image with cyrillic, font for drawing text on a picture, built in bitmap fallback font

    Pillow's built-in font has no Cyrillic and draws empty boxes instead: a
    "its screenshot" caption turns into static, and the montage — assembled so
    a human would read it — becomes unreadable.

    ⚠ Returns a font object, not a path: the caller passes it to
    `ImageDraw.text(font=…)`.

    ⚠⚠ **A thin container may ship no font at all** — the built-in comes back
    and Cyrillic turns into boxes again. Tell: the object lacks a `path`
    attribute. It is cured by one line in the image (`fonts-dejavu-core`), not
    here; until cured, write captions in Latin. Verified: DejaVu is found on
    the host, in `app_photo_gen` — not.

    ⚠ The same pick also sits privately in `adb_/adb_rec.py:_label_font` — it
    was the first one. Collapse them into one call at that file's next edit;
    a third copy is forbidden.
    """
    import os
    from PIL import ImageFont
    for path in IMAGE_FONT_PATHS:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)      # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def image_measure(path: str, box: tuple = None, top: int = 0) -> dict:
    """
    Measure the image background: the color mode and its luma.

    Search: measure the image background, color mode and luma of the background, what is the background tone

    Args:
        path: the image file.
        box: the measure window `(x0, y0, x1, y1)` in frame fractions, so it
            does not depend on size; empty — the whole frame. A strip near the
            top edge (e.g. `(0.55, 0.015, 0.95, 0.06)`) takes a band where the
            heading text is known to be absent. Before editing by a window,
            check its representativeness with `image_audit` — see
            `clacoto-tools/docs/tool/image_tooling.md`.
        top: how many of the window's top colors to return under 'top'
            (0 — do not compute); answers "what fills this region at all".

    Returns:
        {'mode': (r,g,b) of the most frequent color, 'luma': its luma 0-255,
         'mean_luma': the window mean, 'spread': p95-p5 of window luma
         (spread: single digits for a uniform window), 'samples': the number
         of measured pixels}; with top>0, 'top': [(color, count)] is added.
    """
    pixels = _window(_load(path), box)
    result = _stats(pixels)
    if top > 0:
        result['top'] = _counts(pixels)[:top]
    return result


def image_audit(path: str, grid: tuple = (3, 3)) -> dict:
    """
    Audit the background across frame zones: is it the same everywhere, and does
    the measure window lie.

    Search: audit background across frame zones, is the background the same everywhere, zone background audit

    The historical rake: the "no text near the top edge" strip is the background
    on some images but lands on a light header on others — and matching to it
    drags the rest of the frame to another luma (on card_front the "Резерв+"
    header turned out 10 steps lighter than the face). A frame third is too
    coarse for a header — the zone mode ignores it — so besides the zones the
    audit also checks thin edges along all four frame borders: the measure
    window is almost always taken near some edge, and the edge answers whether
    it matches the frame background.

    Args:
        path: the image file.
        grid: the `(columns, rows)` split; 3x3 by default — "thirds", as in the
            compositional rule of thirds.

    Returns:
        {'zones': [{'box': (x0,y0,x1,y1) in fractions, 'luma', 'mean_luma',
                    'spread'}] — by zones, left-to-right top-to-bottom,
         'edges': {'top'/'bottom'/'left'/'right': {'box', 'luma', 'spread'}},
         'tones': [[luma, [where found]]] — the frame's backgrounds grouped,
         most frequent first,
         'warnings': [] when the frame has one background, otherwise how many
         there are and where each lives: match with a window inside the region
         you compare against.
    """
    img = _load(path)
    cols, rows = grid
    # Without the check a zero grid would not fail but silently return an audit
    # without zones: range(0) never iterates and the verdict would rest on edges alone.
    if cols < 1 or rows < 1:
        raise ValueError(f'grid: expected at least 1x1, got {cols}x{rows}')
    zones = []
    for r in range(rows):
        for c in range(cols):
            box = (c / cols, r / rows, (c + 1) / cols, (r + 1) / rows)
            got = _stats(_window(img, box))
            zones.append({'box': tuple(round(v, 3) for v in box),
                          'luma': got['luma'], 'mean_luma': got['mean_luma'],
                          'spread': got['spread']})
    edges = {}
    for name, box in IMAGE_AUDIT_EDGES.items():
        got = _stats(_window(img, box))
        edges[name] = {'box': tuple(round(v, 3) for v in box),
                       'luma': got['luma'], 'spread': got['spread']}
    samples = ([ (z['luma'], f'zone {i + 1}') for i, z in enumerate(zones) ] +
               [ (e['luma'], _EDGE_NAMES[name]) for name, e in edges.items() ])
    tones = _tones(samples)
    warnings = []
    if len(tones) > 1:
        detail = '; '.join(f"L={t[0]} — {len(t[1])}: {', '.join(t[1])}" for t in tones)
        warnings.append(f'the frame background is not unified ({detail}) — '
                        f'take the measure window inside the region you are matching to, not "top by the edge"')
    return {'zones': zones, 'edges': edges, 'tones': tones, 'warnings': warnings}


def image_diff_zones(path_a: str, path_b: str, grid: tuple = (3, 3),
                     tol: int = IMAGE_AUDIT_FLAG) -> dict:
    """
    Compare two frames zone-to-zone: is the tone the same where the measure
    window sits.

    Search: difference between screenshots; how two frames differ.

    The historical rake: "we fixed the contrast" is measured with two
    `image_measure` calls and the numbers subtracted in one's head — it is just
    as easy to subtract the wrong window, or the wrong way. The tool walks the
    grid on both frames at once and returns ready verdicts. Windows are frame
    fractions, so a frame of another height (its own status bar, another
    Android) neither trips the coordinate nor skews the match: fractions carry
    each frame's own arithmetic.

    Args:
        path_a: the first frame (e.g. the reference screenshot).
        path_b: the second frame (e.g. an emulator capture after the edit).
        grid: the `(columns, rows)` split; 3x3 by default, as in `image_audit`.
        tol: the luma difference at which a zone counts as "unlike the
            reference" (the same perception step, `IMAGE_AUDIT_FLAG`).

    Returns:
        {'zones': [{'box': (x0,y0,x1,y1) in fractions, 'a', 'b': zone-mode lumas,
                    'delta': a−b, 'edge': abs(delta) ≥ tol}],
         'warnings': [] when the frames share one tone, otherwise which zones
         differ; windows are each frame's fractions, no vw→px arithmetic needed.
    """
    img_a, img_b = _load(path_a), _load(path_b)
    cols, rows = grid
    if cols < 1 or rows < 1:
        raise ValueError(f'grid: expected at least 1x1, got {cols}x{rows}')
    zones = []
    for r in range(rows):
        for c in range(cols):
            box = (c / cols, r / rows, (c + 1) / cols, (r + 1) / rows)
            la = _luma(_mode(_window(img_a, box)))
            lb = _luma(_mode(_window(img_b, box)))
            zones.append({'box': tuple(round(v, 3) for v in box),
                          'a': la, 'b': lb, 'delta': la - lb,
                          'edge': abs(la - lb) >= tol})
    warnings = []
    diff = [i + 1 for i, z in enumerate(zones) if z['edge']]
    if diff:
        warnings.append(f'the frames differ in {len(diff)} zones: '
                        f'{", ".join(str(i) for i in diff)} — '
                        f'take the measure window inside the region you are matching to')
    return {'a': path_a, 'b': path_b, 'zones': zones, 'warnings': warnings}


def image_match(path: str, target, out: str = '', backup: str = '',
                box: tuple = None) -> dict:
    """
    Match the image background's luma to a reference with piecewise-linear levels.

    Search: match background luma to a reference, piecewise linear tone matching, bring the tone to the reference

    The background point moves onto the reference's luma; black and white are
    pinned, so text does not merge into the background and highlights do not
    clip. The RGBA alpha channel is kept as is — levels run over RGB only; JPEG
    has no alpha, and saving to JPEG drops it (as palette P images with tRNS
    lose their transparency — like before, they reduce to RGB).

    Args:
        path: the image to fix.
        target: the reference — an image path (its background's luma becomes
            the goal) or a ready luma 0-255 as a number.
        out: where to write; empty — over `path`.
        backup: a directory of untouched originals; the edit runs from them,
            not from the file's current state. A missing copy is created first
            thing; the second pass then repeats the first instead of doubling
            the luma.
        box: the background measure window, as in `image_measure`.

    Returns:
        {'file': where it was written, 'before': background luma before,
         'after': after (recomputed from the written file), 'target': the
         target luma, 'changed': whether a file was written}.
    """
    src = Path(path)
    if backup:
        src = Path(backup) / Path(path).name
        if not src.exists():
            Path(backup).mkdir(parents=True, exist_ok=True)
            src.write_bytes(Path(path).read_bytes())
    dst = Path(out) if out else Path(path)

    want = target if isinstance(target, int) else image_measure(str(target), box=box)['luma']
    got = image_measure(str(src), box=box)['luma']
    if abs(got - want) <= 1 or not 0 < got < 255:
        return {'file': str(dst), 'before': got, 'after': got,
                'target': want, 'changed': False}

    image, alpha = _split_alpha(Image.open(src))
    image = image.point(_levels_lut(got, want))
    if alpha is not None and dst.suffix.lower() not in ('.jpg', '.jpeg'):
        image = Image.merge('RGBA', (*image.split(), alpha))
    if dst.suffix.lower() in ('.jpg', '.jpeg'):
        image.convert('RGB').save(dst, quality=IMAGE_JPEG_QUALITY)
    else:
        image.save(dst)
    after = image_measure(str(dst), box=box)
    return {'file': str(dst), 'before': got, 'after': after['luma'],
            'target': want, 'changed': True}


def image_seam(path: str, pos: int, at: int = None, axis: str = 'x',
               span: int = 24, band: int = 6, best: bool = False) -> dict:
    """
    Check a seam: is it one background on both sides of border `pos`, or is an
    edge visible.

    Search: check a seam at a border position, is it one background on both sides, seam check at a line

    It is needed where a flat layer is overlaid on the image/screenshot (a CSS
    backdrop, a baked-text cap): the eye reads a difference of ~6 steps as a
    blot already, and "inside/outside" is not measured by hand per pixel — the
    profile does that here. The profile is the median luma of a thin
    perpendicular band running through the border; median so one dark letter
    does not shout "seam".

    Args:
        path: an image or a screenshot (physical pixels).
        pos: the border coordinate along the axis (`x` — a vertical line, `y`
            — a horizontal one), frame pixels.
        at: the perpendicular coordinate where to measure the band; empty —
            the frame center. The band must not cross captions or borders:
            their steps stay in the profile, but the verdict looks only near
            the border (IMAGE_SEAM_WINDOW).
        axis: 'x' or 'y'.
        span: the length of each compared band along the axis.
        band: the profile band's thickness across the axis; pick a spot without text.
        best: do not trust a single `at`; sweep the band along its whole length
            (striding, ignoring `at`) and decide by the calmest position: on
            glyphs the step inflates, and one unlucky `at` would declare a seam
            where there is none.

    Returns:
        {'a': band luma before the border, 'b': after, 'delta': a−b,
         'max_step': the largest jump between neighbouring pixels near the
         border — it decides the verdict, 'edge': True if it is
         >= IMAGE_SEAM_STEP; for debugging — 'profile_max' over the whole
         profile and the 'profile' itself (lumas from pos−span to pos+span);
         with best, 'at' — the chosen position — and 'agree'/'scanned' — how
         many probes gave the same verdict (durability: a letter's step
         goes away, a real one does not).
    """
    img = _load(path)
    if axis not in ('x', 'y'):
        raise ValueError(f"axis: expected 'x' or 'y', got {axis!r}")
    pos = int(pos)
    along, across = (img.size if axis == 'x' else (img.size[1], img.size[0]))
    if not 0 < pos < along:
        raise ValueError(f'pos={pos} outside the frame along axis {axis} (0..{along})')
    if not best:
        mid = min(max(0, int(at) if at is not None else across // 2), across - 1)
        return _seam_measure(img, pos, mid, axis, span, band)
    return _seam_scan(img, pos, axis, span, band)


def image_rect_seams(path: str, rect, tol: int = IMAGE_SEAM_STEP,
                     span: int = 24, band: int = 6) -> dict:
    """
    Check a whole rectangle's seams: all four of its edges in one call.

    Search: check all four edges of a rectangle, rectangle seam check in one call, seams around a rect

    A flat CSS layer (a backdrop, a baked-text cap) is invisible only when the
    joint reads from no side; a seam on one edge is already a blot with a
    visible edge. The rectangle comes from `adb_cdp_element_rect` (the `screen`
    record): it knows the element's screen coordinates corrected for the status
    bar, no vw→px arithmetic of its own lives here. Each side's band is sought
    calm, like `best` in `image_seam`: on glyphs the step inflates and would
    declare a side a seam for nothing.

    Args:
        path: an image or a screenshot (physical pixels).
        rect: the rectangle — a {'x','y','w','h'} dict (the `screen` record
            from `adb_cdp_element_rect`) or a tuple (x, y, w, h).
        tol: the luma step at which the eye reads an edge as an edge
            (`IMAGE_SEAM_STEP` by default).
        span: the length of the compared bands along the side.
        band: the profile band's thickness across the side.

    Returns:
        {'file': path, 'rect': normalized {'x','y','w','h'},
         'ok': True if no edge reads as an edge,
         'sides': {'left'/'right'/'top'/'bottom': {'at', 'a', 'b',
         'max_step', 'edge', 'agree'} — or {'skip': ...} if the side
         sits exactly on the frame border: there is nothing to compare there}.
    """
    img = _load(path)
    w, h = img.size
    if isinstance(rect, dict):
        x, y = int(rect['x']), int(rect['y'])
        rw, rh = int(rect['w']), int(rect['h'])
    else:
        x, y, rw, rh = (int(v) for v in rect)
    if rw <= 0 or rh <= 0:
        raise ValueError(f'rectangle size {rw}×{rh}: nothing to measure')
    sides = {}
    for name, (pos, axis, span0, span1) in {
            'left': (x, 'x', y, y + rh), 'right': (x + rw, 'x', y, y + rh),
            'top': (y, 'y', x, x + rw), 'bottom': (y + rh, 'y', x, x + rw)}.items():
        along = w if axis == 'x' else h
        if not 0 < pos < along:
            sides[name] = {'skip': 'side sits exactly on the frame border — nothing to compare'}
            continue
        across = h if axis == 'x' else w
        # the band is sought inside the rectangle (2 px inset from its corners):
        # beyond it measures not this layer but the neighbour.
        lo, hi = max(0, min(span0 + 2, across)), min(max(span1 - 2, 0), across)
        sides[name] = _seam_scan(img, pos, axis, span, band, lo, hi, tol=tol)
    return {'file': path, 'rect': {'x': x, 'y': y, 'w': rw, 'h': rh},
            'ok': all(not s.get('edge') for s in sides.values()), 'sides': sides}


def image_literals(path: str) -> dict:
    """
    Inventory of markup colors: every color literal in the text with its luma.

    Search: inventory of markup color literals, every color in the text with luma, list the colors in markup

    The tone contract obliges re-measuring all tone literals of the CSS after
    `image_match` — before that it was grep over the file and eyeballs: the
    inventory lists every unique color, its Rec.601 luma and how often it
    occurred, so "what the CSS declares and whether the tone drifted" is one sheet.

    Args:
        path: an HTML or CSS file.

    Returns:
        {'file': path, 'colors': [{'color': '#rrggbb', 'luma': 0-255,
         'count': how often}]} by descending occurrence; 4- and 8-digit
        literals come back without the alpha channel, `rgb()`/`rgba()` reduce
        to the same '#rrggbb' as hex.
    """
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    found = Counter()
    for match in _LITERAL_RE.finditer(text):
        body = _literal_hex(match)
        if body:
            found[body] += 1
    colors = [{'color': c,
               'luma': _luma((int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))),
               'count': n} for c, n in found.items()]
    colors.sort(key=lambda c: (-c['count'], c['luma'], c['color']))
    return {'file': path, 'colors': colors}


def image_stroke(path: str, rect=None, pad: int = IMAGE_STROKE_PAD,
                 contrast: int = IMAGE_STROKE_CONTRAST) -> dict:
    """
    Measure the thin stroke (border) along a rectangle's sides: position,
    core thickness, core color and the corner rounding radius.

    Search: measure a thin border stroke, stroke position along rectangle sides, measure the frame border

    This is the measuring half of the "draw the border back" task: seam answers
    "is the joint visible", this answers "where the line is, how many pixels of
    which color, what corners". The line's cross-section is sought around a
    given rectangle side (the `screen` record from `adb_cdp_element_rect` or a
    tuple `x,y,w,h`; empty — the whole frame): across the side a median luma
    profile, the core — consecutive pixels deviating from the local background
    by at least `contrast` around the strongest-deviation point. The AA
    transition is not in the core: the eye tells the stroke by its core, and
    the patch is fitted to the core.

    The corner radius follows the line's bend toward the corners: along each
    side the core's center is traced; in the arc the center retreats into the
    rectangle. The radius is not the maximum retreat (at the very corner the
    stroke stands vertically, there is no median cross-section there, and the
    maximum underestimates the radius twofold) but the fit of the arc points of
    both corner sides onto a circle (`_corner_radius`). Large radii hitting
    `pad` will not be seen — the estimate ceiling equals pad.

    Args:
        path: an image or a screenshot (physical pixels).
        rect: the rectangle — a {'x','y','w','h'} dict (the `screen` record),
            a tuple (x, y, w, h) or None (the whole frame).
        pad: how many pixels around the side to look for the line (and the radius ceiling).
        contrast: the luma deviation from the local background owned by the stroke.

    Returns:
        {'file': path, 'rect': normalized {'x','y','w','h'},
         'found': True if the line was found at all four sides,
         'sides': {'left'/'right'/'top'/'bottom':
            {'pos', 'offset' (pos − the given one; for borders drawn inward
            from the nominal edge — up to half the stroke width), 'width',
            'rgb', 'luma'} — or {'none': ...} if the side has no line},
         'radius': the rounding radius (int) or None, 'css':
            {'border_vw', 'radius_vw'} — thicknesses as frame-width fractions
            ×100, the very vw they are drawn with in CSS}.
    """
    img = _load(path)
    w, h = img.size
    if rect is None:
        x, y, rw, rh = 0, 0, w, h
    elif isinstance(rect, dict):
        x, y, rw, rh = int(rect['x']), int(rect['y']), int(rect['w']), int(rect['h'])
    else:
        x, y, rw, rh = (int(v) for v in rect)
    if rw <= 0 or rh <= 0:
        raise ValueError(f'rectangle size {rw}×{rh}: nothing to measure')
    sides, traces = {}, {}
    for name, (pos, axis, lo, hi) in {
            'left': (x, 'x', y, y + rh), 'right': (x + rw, 'x', y, y + rh),
            'top': (y, 'y', x, x + rw), 'bottom': (y + rh, 'y', x, x + rw)}.items():
        trace = []
        for mid in range(lo, max(lo + 1, hi), IMAGE_STROKE_BAND):
            got = _stroke_trace(img, pos, mid, axis, pad, contrast)
            if got:
                trace.append((mid, *got))
        sides[name], traces[name] = _stroke_side(pos, trace)
    found = all('none' not in s for s in sides.values())
    # inward — the core center's retreat into the rectangle within the arc; the
    # sign depends on which way the frame side faces.
    inward = {}
    for name in ('left', 'top'):
        inward[name] = [(mid, center - sides[name].get('pos', 0), width)
                        for mid, center, width, _ in traces[name]]
    for name in ('right', 'bottom'):
        inward[name] = [(mid, sides[name].get('pos', 0) - center, width)
                        for mid, center, width, _ in traces[name]]
    # the corner = fitting the arc points onto a circle centered at (r, r) from
    # the corner; merge spots with the neighbouring side are filtered out by core
    # width (there the arc is no longer an arc). lead — the side's half closer to
    # its left/top end of the span, trail — to the right/bottom one.
    ranges = {'left': (y, y + rh), 'right': (y, y + rh),
              'top': (x, x + rw), 'bottom': (x, x + rw)}
    radius = None
    if all('width' in s for s in sides.values()):
        limit = min(s['width'] for s in sides.values()) + 2

        def arc_pts(side, lead):
            """Arc points near the corner: (distance along the side from the corner, inward center retreat)."""
            lo, hi = ranges[side]
            mid_c = (lo + hi) / 2
            return [((mid - lo if lead else hi - mid), dev) if side in ('top', 'bottom')
                    else (dev, (mid - lo if lead else hi - mid))
                    for mid, dev, width in inward[side]
                    if width <= limit and 1 < dev <= pad and (lead == (mid < mid_c))]

        corner_r = [_corner_radius(arc_pts(side_a, a_lead) + arc_pts(side_b, b_lead), pad)
                    for side_a, a_lead, side_b, b_lead in (
                        ('top', True, 'left', True), ('top', False, 'right', True),
                        ('bottom', True, 'left', False),
                        ('bottom', False, 'right', False))]
        if corner_r:
            radius = round(_median_luma_profile(corner_r))
    css = None
    if found:
        css = {'border_vw': round(min(s['width'] for s in sides.values()) / w * 100, 2),
               'radius_vw': round(radius / w * 100, 2) if radius is not None else None}
    return {'file': path, 'rect': {'x': x, 'y': y, 'w': rw, 'h': rh},
            'found': found, 'sides': sides, 'radius': radius, 'css': css}


def image_expose(path_a: str, path_b: str, pairs: list, colors: list = None) -> dict:
    """
    Transfer a tone between two frames of one component under different
    "exposure": map a color from frame A to the same color in frame B.

    Search: transfer tone between two frames, exposure transfer of a component, match tone across exposures

    A raw screenshot and a toned page show the same detail differently (page
    170 vs 214): a CSS literal taken off the raw color gives a dark border on
    the matched page. `image_match` levels one file's background; this is a
    transfer of an arbitrary color between two: over reference windows (the
    same frame fractions in both) a piecewise-linear curve per channel is
    built with the anchor 0 → 0 — like `image_match` levels, only between two
    frames; anything asked is mapped through it.

    Args:
        path_a: the source frame (e.g. a raw screenshot).
        path_b: the target frame (e.g. a toned page).
        pairs: reference windows `(x0, y0, x1, y1)` in frame fractions, the
            same in both frames; their colors must differ in luma.
        colors: a list of (r,g,b) to transfer; empty — the sheet only.

    Returns:
        {'file_a', 'file_b', 'pairs': [{'box', 'a', 'b', 'a_luma', 'b_luma'}],
         'gains': (gr, gg, gb) — gain by the darkest pair,
         'residual': the pairs' maximum deviation from that slope (the
         transfer's nonlinearity), 'mapped': [{'from', 'to'}] for the asked colors}.

    Raises:
        ValueError: the windows are empty, the reference colors are
            indistinguishable, or a channel is non-monotonic (transfer undefined).
    """
    img_a, img_b = _load(path_a), _load(path_b)
    if not pairs:
        raise ValueError('without reference windows there is nothing to map onto')
    refs = []
    for box in pairs:
        a = _mode(_window(img_a, box))
        b = _mode(_window(img_b, box))
        refs.append({'box': tuple(box), 'a': a, 'b': b,
                     'a_luma': _luma(a), 'b_luma': _luma(b)})
    lumas = [r['a_luma'] for r in refs]
    if len(set(lumas)) != len(lumas):
        raise ValueError(f'reference colors {lumas} are indistinguishable by luma — '
                         'take windows of different colors')
    refs = sorted(refs, key=lambda r: r['a_luma'])
    luts = []
    for ch in range(3):
        xs = [0] + [r['a'][ch] for r in refs] + [255]
        ys = [0] + [r['b'][ch] for r in refs] + [255]
        for x, y in zip(xs, xs[1:]):
            if y <= x:
                raise ValueError(f'channel {ch}: the transfer is non-monotonic ({xs} → {ys})')
        luts.append((xs, ys))
    # the gain comes from the darkest pair: light multiplies, while brights
    # toward B's light hit the ceiling, and residual says so, not a skewed gain.
    base = refs[0]
    gains = tuple(round(base['b'][ch] / base['a'][ch], 3) if base['a'][ch] else 255.0
                  for ch in range(3))
    residual = max(abs(r['b'][ch] - round(gains[ch] * r['a'][ch]))
                   for r in refs for ch in range(3))
    mapped = [{'from': tuple(c),
               'to': tuple(_interp(*luts[ch], v) for ch, v in enumerate(c))}
              for c in (colors or [])]
    return {'file_a': path_a, 'file_b': path_b, 'pairs': refs,
            'gains': gains, 'residual': residual, 'mapped': mapped}


def image_contract(path: str, tol: int = IMAGE_CONTRACT_TOL,
                   gap: int = IMAGE_CONTRACT_GAP) -> dict:
    """
    Check the markup's tone contract: every color literal has a "image +
    measure window" attribution in the nearest comment, and the literal's tone
    matches what the window measures.

    Search: check the markup tone contract, every color literal has its image pair, tone contract of markup

    The contract ("the hex in CSS came from an image, and the file and the
    measure window are in a nearby comment") used to be checked with grep and
    eyes. The tool reads HTML/CSS as text and for each literal (hex and
    rgb()/rgba(), literals inside comments do not count) finds the nearest
    comment within `gap` characters naming an image with a window
    (`card_front.jpg (0.05,0.30,0.95,0.62)`), measures that window's mode and
    compares it to the literal. The image is looked for next to the markup,
    in `public/images/` and `public/` below it: hand-written pages keep their
    images there.

    Args:
        path: an HTML or CSS file.
        tol: the maximum channel deviation within which the tone counts matched.
        gap: the maximum gap between a literal and its attributing comment.

    Returns:
        {'file': path, 'tol': tol,
         'colors': [{'color', 'luma', 'line', 'status', 'file', 'box',
                     'measured', 'measured_luma'}] by markup line,
         'summary': {'ok': n, 'drifted': n, 'unattributed': n, 'missing': n},
         'ok': True if there is no drift, no unattributed and no missing}.
        status: 'ok' | 'drifted' (the tone moved — the image was edited) |
        'unattributed' (no comment naming an image and a window) | 'missing'
        (the attributed image was not found).
    """
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    here = Path(path).parent
    comments = []
    for match in re.finditer(r'/\*.*?\*/', text, re.S):
        file_m = _ATTR_FILE_RE.search(match.group())
        box_m = _ATTR_BOX_RE.search(match.group())
        box = None
        if box_m:
            vals = tuple(float(v) for v in box_m.groups())
            if all(0 <= v <= 1 for v in vals) and vals[0] < vals[2] and vals[1] < vals[3]:
                box = vals
        comments.append((match.start(), match.end(),
                         file_m.group() if file_m else None, box))
    entries = []
    for match in _LITERAL_RE.finditer(text):
        if any(start < match.start() < end for start, end, _, _ in comments):
            continue  # a literal inside a comment — a quote, not a claim
        color = _literal_hex(match)
        if not color:
            continue
        near = min(comments, default=None,
                   key=lambda c: (max(c[0] - match.end(), match.start() - c[1], 0),
                                  abs(c[0] - match.start())))
        dist = max(near[0] - match.end(), match.start() - near[1], 0) if near else gap + 1
        line = text[:match.start()].count('\n') + 1
        rgb = tuple(int(color[1 + i * 2:3 + i * 2], 16) for i in range(3))
        entry = {'color': color, 'luma': _luma(rgb), 'line': line,
                 'file': near[2] if dist <= gap else None,
                 'box': near[3] if dist <= gap else None}
        if dist > gap or not near[2] or not near[3]:
            entry['status'] = 'unattributed'
        else:
            found = next((c for c in (here / near[2], here / 'public' / 'images' / near[2],
                                      here / 'public' / near[2], here / 'images' / near[2])
                          if c.exists()), None)
            if not found:
                entry['status'] = 'missing'
            else:
                entry['file'] = str(found)
                mode = _mode(_window(_load(str(found)), near[3]))
                entry['measured'], entry['measured_luma'] = mode, _luma(mode)
                entry['status'] = 'ok' if all(abs(a - b) <= tol
                                              for a, b in zip(rgb, mode)) else 'drifted'
        entries.append(entry)
    summary = Counter(e['status'] for e in entries)
    summary = {s: summary.get(s, 0) for s in ('ok', 'drifted', 'unattributed', 'missing')}
    return {'file': path, 'tol': tol, 'colors': entries, 'summary': summary,
            'ok': not (summary['drifted'] or summary['unattributed'] or summary['missing'])}


def image_frac(path: str, rect: tuple = None, box: tuple = None,
               crop: tuple = None) -> dict:
    """
    Recompute hotspot coordinates: screenshot pixels ↔ frame fractions,
    subtracting the cropped-off margins (status bar, navigation panel).

    Search: recompute hotspot coordinates, screenshot pixels to frame fractions, convert hotspot coordinates

    The arithmetic repeats in every build and is recomputed by hand every time:
    `(y − 91) / 2186`, "a 66 px hotspot — what fraction is that?", "the window
    `(0.05,0.30,0.95,0.62)` — which pixels of the cropped frame?". The tool
    converts both ways: `rect` — a rectangle (x, y, w, h) in whole-frame
    pixels, `box` — `(x0, y0, x1, y1)` in cropped-frame fractions; `crop` — a
    PIL-box `(x0, y0, x1, y1)` of the cropped-out window of the whole frame,
    the very notation `.crop(...)` and the project's CLAUDE.md keep
    (`(0, 91, 1080, 2277)`).

    Args:
        path: an image or a screenshot (physical pixels).
        rect: a rectangle (x, y, w, h) in whole-frame pixels.
        box: a rectangle (x0, y0, x1, y1) in cropped-frame fractions.
        crop: a PIL-box of the whole frame's cropped-out window; empty — the whole frame.

    Returns:
        {'file', 'frame': {'w','h'} of the whole frame, 'crop', 'cropped': {'w','h'},
         for rect: 'px_cropped', 'frac' {'x0','y0','x1','y1'} and 'vw';
         for box: 'px' (in whole-frame ones), 'px_cropped' and 'vw'}.
         'vw' — the same coordinates in CSS units: percentages of the
         cropped frame's width, {x, y, w, h}; by mobile convention vw carries
         both top and height — the layout scales proportionally from it, not
         by width alone.

    Raises:
        ValueError: neither rect nor box; or the crop-box does not lie within the frame.
    """
    img = _load(path)
    w, h = img.size
    crop = tuple(int(v) for v in crop) if crop else (0, 0, w, h)
    cx0, cy0, cx1, cy1 = crop
    if not (0 <= cx0 < cx1 <= w and 0 <= cy0 < cy1 <= h):
        raise ValueError(f'crop {tuple(crop)} on frame {w}x{h}: the window does not lie '
                         'inside the frame (expected a PIL-box x0,y0,x1,y1)')
    cw, ch = cx1 - cx0, cy1 - cy0
    result = {'file': path, 'frame': {'w': w, 'h': h},
              'crop': tuple(crop), 'cropped': {'w': cw, 'h': ch}}
    if rect:
        x, y, rw, rh = (int(v) for v in rect)
        x, y = x - cx0, y - cy0
        result['px_cropped'] = {'x': x, 'y': y, 'w': rw, 'h': rh}
        result['frac'] = {'x0': round(x / cw, 4), 'y0': round(y / ch, 4),
                          'x1': round((x + rw) / cw, 4), 'y1': round((y + rh) / ch, 4)}
        result['vw'] = {'x': round(x / cw * 100, 4), 'y': round(y / cw * 100, 4),
                        'w': round(rw / cw * 100, 4), 'h': round(rh / cw * 100, 4)}
    elif box:
        x0, y0, x1, y1 = (float(v) for v in box)
        result['px'] = {'x': round(x0 * cw) + cx0, 'y': round(y0 * ch) + cy0,
                        'w': round((x1 - x0) * cw), 'h': round((y1 - y0) * ch)}
        result['px_cropped'] = {'x': round(x0 * cw), 'y': round(y0 * ch),
                                'w': round((x1 - x0) * cw), 'h': round((y1 - y0) * ch)}
        px = result['px_cropped']
        result['vw'] = {k: round(v / cw * 100, 4) for k, v in px.items()}
    else:
        raise ValueError('need rect (pixels) or box (frame fractions)')
    return result


def _seam_measure(img: Image.Image, pos: int, mid: int, axis: str, span: int,
                  band: int, tol: int = IMAGE_SEAM_STEP) -> dict:
    """The profile across the border and the verdict for a checked band position."""
    w, h = img.size
    along, across = (w, h) if axis == 'x' else (h, w)
    lo, hi = max(0, mid - band // 2), min(across, mid + band // 2 + 1)
    start, stop = max(0, pos - span), min(along, pos + span)
    profile = _band_profile(img, axis, lo, hi, start, stop)
    k = pos - start  # how many profile points before the border
    steps = [abs(y - x) for x, y in zip(profile, profile[1:])]
    near = [s for i, s in enumerate(steps)
            if pos - IMAGE_SEAM_WINDOW <= start + i < pos + IMAGE_SEAM_WINDOW]
    max_step = max(near, default=0)
    return {'at': mid, 'a': _median_luma_profile(profile[:k]),
            'b': _median_luma_profile(profile[k:]),
            'delta': _median_luma_profile(profile[:k]) - _median_luma_profile(profile[k:]),
            'max_step': max_step, 'profile_max': max(steps, default=0),
            'profile': profile, 'edge': max_step >= tol}


def _seam_scan(img: Image.Image, pos: int, axis: str, span: int, band: int,
               lo: int = None, hi: int = None, tol: int = IMAGE_SEAM_STEP) -> dict:
    """
    Find the band's calmest position and decide by it.

    Positions sweep across the axis within [lo, hi) (the whole frame by
    default), striding no smaller than the band's thickness; the calmest spot
    is picked by the step inside the verdict window, ties closer to the center.
    The share of probes with the same verdict is about durability: a letter's
    step goes away, a real one does not.
    """
    w, h = img.size
    across = h if axis == 'x' else w
    lo, hi = (band // 2, across - band // 2) if lo is None else (lo, hi)
    step = max(band, (hi - lo) // IMAGE_SEAM_SCAN or band)
    probes = [_seam_measure(img, pos, mid, axis, span, band, tol=tol)
              for mid in range(lo, max(lo + 1, hi), step)]
    center = (lo + hi) // 2
    best = min(probes, key=lambda p: (p['max_step'], abs(p['at'] - center)))
    best['agree'] = sum(1 for p in probes if p['edge'] == best['edge'])
    best['scanned'] = len(probes)
    return best


def _band_profile(img: Image.Image, axis: str, lo: int, hi: int,
                  start: int, stop: int) -> list:
    """
    A luma profile along the axis: the median across the band at each point.

    The band is cut and computed **in one piece**, not column by column:
    `_seam_scan` tries up to 96 band positions, and at each a crop-per-point
    would cost a separate Pillow call. The median is taken lower (the element
    `n//2` of the sorted one) — the same as `_median_luma_profile`'s,
    otherwise verdicts would drift apart on even-thickness bands.
    """
    if axis == 'x':
        crop = img.crop((start, lo, stop, hi))
        px = np.asarray(crop.convert('RGB'), dtype=np.uint8)   # (band, along, 3)
        lumas = np.round(0.299 * px[:, :, 0] + 0.587 * px[:, :, 1]
                         + 0.114 * px[:, :, 2])
        across_axis = 0
    else:
        crop = img.crop((lo, start, hi, stop))
        px = np.asarray(crop.convert('RGB'), dtype=np.uint8)   # (along, band, 3)
        lumas = np.round(0.299 * px[:, :, 0] + 0.587 * px[:, :, 1]
                         + 0.114 * px[:, :, 2])
        across_axis = 1
    if lumas.size == 0:
        return []
    ordered = np.sort(lumas, axis=across_axis)
    middle = ordered.shape[across_axis] // 2
    picked = (ordered[middle, :] if across_axis == 0 else ordered[:, middle])
    return [int(v) for v in picked]


def _load(path: str) -> Image.Image:
    """The image as RGB: mode P and alpha are not needed by measurements and land in the LUT crookedly."""
    return Image.open(path).convert('RGB')


def _split_alpha(image: Image.Image) -> tuple:
    """(RGB layers, the alpha channel or None): levels run over RGB, transparency bypasses them."""
    if 'A' in image.mode:
        image = image.convert('RGBA')
        r, g, b, a = image.split()
        return Image.merge('RGB', (r, g, b)), a
    return image.convert('RGB'), None


def _window(img: Image.Image, box: tuple = None):
    """
    The window's pixels (frame fractions) as a `(N, 3)` uint8 array.

    An array, not a list of tuples: measurement runs over the whole window at
    once, and on a phone frame (1080x2400 — 2.6M pixels) a tuple list costs
    0.67 s and 220 MB of objects against the array's 0.05 s and 60 MB. The
    neighbouring `image_` modules compute the same way — numpy is in the
    dependency core.

    A degenerate window is a refusal, not an empty array. An empty one travels
    down to `_mode` and comes back as `IndexError` — it shows neither the
    frame nor the window. That is how `image_audit` broke on a small image:
    the edge fractions (0.005-0.035) collapsed to zero pixels after `int()`.
    """
    if box:
        w, h = img.size
        x0, y0, x1, y1 = box
        crop = (int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))
        if crop[2] <= crop[0] or crop[3] <= crop[1]:
            raise ValueError(
                f'the window {tuple(round(v, 3) for v in box)} on frame {w}x{h} — '
                f'that is {crop[2] - crop[0]}x{crop[3] - crop[1]} px: nothing to measure')
        img = img.crop(crop)
    return np.asarray(img.convert('RGB'), dtype=np.uint8).reshape(-1, 3)


def _counts(px):
    """
    The window's colors by descending frequency: `[((r,g,b), count), …]`.

    The triple packs into one 24-bit number — `np.unique` counts frequencies
    in one pass instead of a million-key dict. On equal frequencies the order
    is by first appearance in the frame, like `Counter.most_common`: verdicts
    taken before the switch to arrays must match byte for byte.
    """
    packed = (px[:, 0].astype(np.uint32) << 16 | px[:, 1].astype(np.uint32) << 8
              | px[:, 2].astype(np.uint32))
    values, first, counts = np.unique(packed, return_index=True,
                                      return_counts=True)
    order = np.lexsort((first, -counts))
    return [((int(v) >> 16 & 255, int(v) >> 8 & 255, int(v) & 255), int(c))
            for v, c in zip(values[order], counts[order])]


def _mode(px) -> tuple:
    """The window's most frequent color — what is called the background here."""
    return _counts(px)[0][0]


def _lumas(px):
    """Rec.601 lumas of all window pixels, rounded per pixel — like `_luma`."""
    return np.round(0.299 * px[:, 0] + 0.587 * px[:, 1] + 0.114 * px[:, 2])


def _stats(px) -> dict:
    """
    The window measurement in one thing: the mode, its luma, the mean and the spread.

    Three places (`image_measure`, `image_audit`'s zones and edges) computed
    this as the same code — one pattern instead of three copies: once drifted
    apart, they would give three different answers to one question.
    """
    mode = _mode(px)
    lumas = np.sort(_lumas(px))
    last = len(lumas) - 1
    return {'mode': mode, 'luma': _luma(mode),
            'mean_luma': int(np.round(lumas.mean())),
            'spread': int(lumas[int(0.95 * last)] - lumas[int(0.05 * last)]),
            'samples': int(len(lumas))}


def _levels_lut(bg: int, target: int) -> tuple:
    """
    The levels LUT for `Image.point`: anchors 0 → 0, background → target,
    255 → 255, the same curve for every channel. `Image.point` on RGB demands
    exactly 768 entries — 256 repeated thrice, else "wrong number of lut
    entries".
    """
    low = [round(v * target / bg) for v in range(bg)]
    high = [round(target + (v - bg) * (255 - target) / (255 - bg)) for v in range(bg, 256)]
    return tuple((low + high) * 3)


def _luma(rgb: tuple) -> int:
    """Rec.601 luma — the same perception the eyes have."""
    r, g, b = rgb
    return round(0.299 * r + 0.587 * g + 0.114 * b)


def _median_luma(img: Image.Image) -> int:
    """The region's median luma: robust to lone text pixels."""
    return _median_luma_profile(_lumas(_window(img)).tolist())


def _median_luma_profile(lumas: list) -> int:
    """The median of already-computed lumas (an empty list — 0)."""
    if not lumas:
        return 0
    lumas = sorted(lumas)
    return lumas[len(lumas) // 2]


def _spread(pixels) -> int:
    """The window's luma spread: p95 - p5; single digits for a uniform region."""
    lumas = np.sort(_lumas(pixels))
    last = len(lumas) - 1
    return int(lumas[int(0.95 * last)] - lumas[int(0.05 * last)])


_EDGE_NAMES = {'top': 'top edge', 'bottom': 'bottom edge',
               'left': 'left edge', 'right': 'right edge'}


def _tones(samples: list) -> list:
    """
    Group probes (luma, name) by backgrounds: neighbours in luma (after
    sorting) within IMAGE_AUDIT_FLAG — one background. Returns
    [[luma, [names]], ...] from the most frequent background. The median on an
    image with two backgrounds (page and card) misleads, groups are honest:
    they show that the background is not one and which lies where.
    """
    groups = []
    for luma, name in sorted(samples):
        if groups and luma - groups[-1][-1][0] <= IMAGE_AUDIT_FLAG:
            groups[-1].append((luma, name))
        else:
            groups.append([(luma, name)])
    tones = [[round(sum(l for l, _ in g) / len(g)), [n for _, n in g]] for g in groups]
    tones.sort(key=lambda t: (-len(t[1]), t[0]))
    return tones


def _literal_hex(match):
    """
    The hex color '#rrggbb' from a `_LITERAL_RE` match; None if it is not a
    color ('#12345' — neither 3 nor 6 digits). 4- and 8-digit ones lose alpha:
    the tone contract holds per channel, alpha does not occur in hand-written
    pages.
    """
    if match.group(1):
        body = match.group(1).lower()
        if len(body) in (3, 4):
            body = ''.join(c * 2 for c in body[:3])
        elif len(body) in (6, 8):
            body = body[:6]
        else:
            return None
    else:
        body = '%02x%02x%02x' % tuple(int(g) for g in match.groups()[1:])
    return '#' + body


def _stroke_trace(img: Image.Image, pos: int, mid: int, axis: str,
                  pad: int, contrast: int):
    """
    The line's cross-section at one point along the side: (center, core width,
    core color) or None. Each column's luma is the median across the band, so
    one or two pixels of text or noise do not shift the center; the core —
    consecutive columns deviating from the local background by at least
    `contrast` around the strongest-deviation point. The line is sought both
    dark (a border on a card) and light (a border on a dark background) —
    hence deviation, not "darker than the background".
    """
    px = img.load()
    w, h = img.size
    along, across = (w, h) if axis == 'x' else (h, w)
    r_lo = max(0, mid - IMAGE_STROKE_BAND // 2)
    r_hi = min(across, mid + IMAGE_STROKE_BAND // 2 + 1)
    c_lo, c_hi = max(0, pos - pad), min(along, pos + pad + 1)
    cols = []
    for c in range(c_lo, c_hi):
        pix = ([px[c, r] for r in range(r_lo, r_hi)] if axis == 'x'
               else [px[r, c] for r in range(r_lo, r_hi)])
        cols.append((_median_luma_profile([_luma(p) for p in pix]), pix))
    if not cols:
        return None
    bg = _median_luma_profile([lum for lum, _ in cols])
    d = max(range(len(cols)), key=lambda i: abs(cols[i][0] - bg))
    if abs(cols[d][0] - bg) < contrast:
        return None
    left = right = d
    while left > 0 and abs(cols[left - 1][0] - bg) >= contrast:
        left -= 1
    while right < len(cols) - 1 and abs(cols[right + 1][0] - bg) >= contrast:
        right += 1
    core = [p for _, pix in cols[left:right + 1] for p in pix]
    rgb = tuple(_median_luma_profile(list(ch)) for ch in zip(*core))
    return c_lo + (left + right) / 2.0, right - left + 1, rgb


def _stroke_side(pos: int, trace: list):
    """
    The side's verdict from the trace: {'pos','offset','width','rgb','luma'}
    and the trace itself. The position — the median of centers: corner arcs
    take less than half of the side and do not shift the median; width and
    color come from the straight run (centers within a step of the median),
    otherwise merge spots with the neighbouring side would inflate the core.
    """
    if not trace:
        return {'none': 'no line with the given contrast within pad'}, []
    got = round(_median_luma_profile([t[1] for t in trace]))
    core = [t for t in trace if abs(t[1] - got) <= 1.0] or trace
    width = Counter(t[2] for t in core).most_common(1)[0][0]
    rgb = tuple(_median_luma_profile(list(ch)) for ch in zip(*(t[3] for t in core)))
    return {'pos': got, 'offset': got - pos, 'width': width, 'rgb': rgb,
            'luma': _luma(rgb)}, trace


def _corner_radius(pts: list, pad: int) -> float:
    """
    The arc radius from points (distance along the side from the corner,
    inward center retreat): a rounded corner's arc center lives at (r, r) from
    the corner, so r is the single degree of freedom; a sweep minimizes the
    points-to-circle distance residual. An arc of points a couple of pixels
    away is flat, but the anchors are stiff: get the center wrong and all
    points will agree only at the true r.
    """
    best_r, best_err = 0.0, None
    for step in range(int(pad * 4) + 1):
        r = step / 4
        err = sum((((x - r) ** 2 + (y - r) ** 2) ** 0.5 - r) ** 2 for x, y in pts)
        if best_err is None or err < best_err:
            best_r, best_err = r, err
    return best_r


def _interp(xs: list, ys: list, v: int) -> int:
    """Piecewise-linear interpolation over anchors xs (strictly increasing) → ys."""
    if v <= xs[0]:
        return ys[0]
    for hi in range(1, len(xs)):
        if v <= xs[hi]:
            lo = hi - 1
            return round(ys[lo] + (ys[hi] - ys[lo]) * (v - xs[lo]) / (xs[hi] - xs[lo]))
    return ys[-1]


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(
        description='Background luma measurement, tone matching to a reference, window '
                    'audit, seam checking, frame comparison, markup color inventory, '
                    'stroke measurement, tone transfer between frames, the markup '
                    'tone contract, hotspot coordinates.')
    parser.add_argument('command',
                        choices=['measure', 'match', 'audit', 'seam',
                                 'diff', 'rect-seams', 'literals',
                                 'stroke', 'expose', 'contract', 'frac'])
    parser.add_argument('files', nargs='+', help='images (one for seam/rect-seams, two for diff)')
    parser.add_argument('--target', default='', help='reference for match: a file or a luma 0-255')
    parser.add_argument('--out', default='', help='output directory for match; empty — in place')
    parser.add_argument('--backup', default='', help='directory of untouched originals (idempotence)')
    parser.add_argument('--box', default='', help='measure window x0,y0,x1,y1 in frame fractions')
    parser.add_argument('--top', type=int, default=0, help='measure: how many top colors to show')
    parser.add_argument('--pos', type=int, default=None, help='seam: border coordinate along the axis')
    parser.add_argument('--at', type=int, default=None, help='seam: band coordinate across the axis')
    parser.add_argument('--axis', default='x', choices=['x', 'y'], help='seam: the border axis')
    parser.add_argument('--span', type=int, default=24, help='seam: band length along the axis')
    parser.add_argument('--band', type=int, default=6, help='seam: profile thickness across the axis')
    parser.add_argument('--best', action='store_true',
                        help='seam: sweep the band and decide by its calmest spot (do not trust one --at)')
    parser.add_argument('--rect', default='',
                        help='rect-seams/stroke/frac: rectangle x,y,w,h (the screen record from adb_cdp element-rect)')
    parser.add_argument('--pad', type=int, default=IMAGE_STROKE_PAD,
                        help='stroke: how many pixels around the side to look for the line (and the radius ceiling)')
    parser.add_argument('--contrast', type=int, default=IMAGE_STROKE_CONTRAST,
                        help='stroke: the luma deviation from the local background owned by the stroke')
    parser.add_argument('--pair', action='append', default=[],
                        help='expose: reference window x0,y0,x1,y1 in frame fractions (repeatable, the same in both frames)')
    parser.add_argument('--color', action='append', default=[],
                        help='expose: a color r,g,b to transfer (repeatable)')
    parser.add_argument('--crop', default='',
                        help='frac: PIL-box x0,y0,x1,y1 of the whole frame cropped window, like `.crop((0, 91, 1080, 2277))` in the pipeline')
    parser.add_argument('--json', action='store_true',
                        help='machine output: measurement numbers go to the next step, '
                             'not read by eye')
    ns = parser.parse_args()
    box = tuple(float(v) for v in ns.box.split(',')) if ns.box else None

    # Human lines and the machine answer — the same work, different output:
    # `say` goes silent under --json, results accumulate in `result`. Otherwise
    # each command would need two branches kept from drifting apart.
    result = []

    def say(*parts, **kw):
        if not ns.json:
            print(*parts, **kw)

    try:
        if ns.command == 'measure':
            for f in ns.files:
                m = image_measure(f, box=box, top=ns.top)
                result.append({'file': f, **m})
                line = (f'{f}: bg {m["mode"]} L={m["luma"]} (mean {m["mean_luma"]}, '
                        f'spread {m["spread"]}, {m["samples"]} px)')
                if ns.top > 0:
                    line += '\n  ' + '; '.join(f'{c}×{n}' for c, n in m['top'])
                say(line)
        elif ns.command == 'audit':
            for f in ns.files:
                a = image_audit(f)
                result.append({'file': f, **a})
                say(f'{f}: ' + '; '.join(f'L={t[0]}×{len(t[1])}' for t in a['tones']))
                for i, z in enumerate(a['zones']):
                    say(f'  zone {i + 1} {z["box"]}: L={z["luma"]:>3} '
                        f'(mean {z["mean_luma"]}, spread {z["spread"]})')
                for name, e in a['edges'].items():
                    say(f'  {_EDGE_NAMES[name]}: L={e["luma"]:>3} (spread {e["spread"]})')
                for w in a['warnings']:
                    say(f'  WARNING: {w}')
        elif ns.command == 'seam':
            if ns.pos is None:
                raise SystemExit('need --pos: the border coordinate along which the seam is checked')
            for f in ns.files:
                s = image_seam(f, ns.pos, at=ns.at, axis=ns.axis, span=ns.span,
                               band=ns.band, best=ns.best)
                result.append({'file': f, **s})
                verdict = (f'edge visible: step {s["max_step"]}' if s['edge']
                           else 'no seam visible')
                if ns.best:
                    verdict += f' (agreed {s["agree"]}/{s["scanned"]} probes)'
                say(f'{f}: {ns.axis}={ns.pos} at={s["at"]} — before {s["a"]}, after {s["b"]} '
                    f'(Δ {s["delta"]}, max_step {s["max_step"]}) — {verdict}')
        elif ns.command == 'diff':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames: the reference and the checked one')
            d = image_diff_zones(ns.files[0], ns.files[1])
            result.append(d)
            say(f'{ns.files[0]} vs {ns.files[1]}:')
            for i, z in enumerate(d['zones']):
                say(f'  zone {i + 1} {z["box"]}: L {z["a"]:>3} vs {z["b"]:>3} '
                    f'(Δ {z["delta"]:>3}) {"≠" if z["edge"] else "="}')
            for w in d['warnings']:
                say(f'  WARNING: {w}')
        elif ns.command == 'rect-seams':
            if not ns.rect:
                raise SystemExit('need --rect: x,y,w,h (the screen record from adb_cdp element-rect)')
            rect = tuple(int(v) for v in ns.rect.split(','))
            if len(rect) != 4:
                raise SystemExit('--rect: expected x,y,w,h')
            for f in ns.files:
                r = image_rect_seams(f, rect)
                result.append({'file': f, **r})
                say(f'{f}: rect {r["rect"]} — ' + ('no seams' if r['ok'] else 'HAS A SEAM'))
                for name, s in r['sides'].items():
                    if 'skip' in s:
                        say(f'  {name}: {s["skip"]}')
                    else:
                        verdict = (f'edge visible: step {s["max_step"]}' if s['edge']
                                   else 'no seam visible')
                        say(f'  {name}: at={s["at"]} — before {s["a"]}, after {s["b"]} '
                            f'(max_step {s["max_step"]}, agreed {s["agree"]}/{s["scanned"]}) — {verdict}')
        elif ns.command == 'literals':
            for f in ns.files:
                lit = image_literals(f)
                result.append({'file': f, **lit})
                for c in lit['colors']:
                    say(f'{f}: {c["color"]} L={c["luma"]:>3} ×{c["count"]}')
        elif ns.command == 'stroke':
            rect = tuple(int(v) for v in ns.rect.split(',')) if ns.rect else None
            if rect is not None and len(rect) != 4:
                raise SystemExit('--rect: expected x,y,w,h')
            for f in ns.files:
                s = image_stroke(f, rect=rect, pad=ns.pad, contrast=ns.contrast)
                result.append({'file': f, **s})
                head = 'frame present' if s['found'] else 'no frame'
                say(f'{f}: rect {s["rect"]} — {head}'
                    + (f', radius {s["radius"]}' if s['radius'] is not None else ''))
                for name, side in s['sides'].items():
                    if 'none' in side:
                        say(f'  {name}: {side["none"]}')
                    else:
                        say(f'  {name}: pos={side["pos"]} (offset {side["offset"]:+d}), '
                            f'width {side["width"]} px, core {side["rgb"]} L={side["luma"]}')
                if s['css']:
                    say(f'  in CSS: border {s["css"]["border_vw"]}vw'
                        + (f', radius {s["css"]["radius_vw"]}vw'
                        if s['css']['radius_vw'] is not None else ''))
        elif ns.command == 'expose':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames: source and target')
            if not ns.pair:
                raise SystemExit('need at least one --pair: a reference window x0,y0,x1,y1')
            pairs = [tuple(float(v) for v in p.split(',')) for p in ns.pair]
            colors = [tuple(int(v) for v in c.split(',')) for c in ns.color] or None
            r = image_expose(ns.files[0], ns.files[1], pairs, colors=colors)
            result.append(r)
            say(f'{ns.files[0]} → {ns.files[1]}:')
            for ref in r['pairs']:
                say(f'  window {tuple(round(v, 3) for v in ref["box"])}: '
                    f'{ref["a"]} L={ref["a_luma"]} → {ref["b"]} L={ref["b_luma"]}')
            say(f'  gain {r["gains"]}, nonlinearity {r["residual"]}')
            for m in r['mapped']:
                say(f'  {m["from"]} → {m["to"]}')
        elif ns.command == 'contract':
            for f in ns.files:
                c = image_contract(f)
                result.append({'file': f, **c})
                say(f'{f}: ' + ', '.join(f'{k} {v}' for k, v in c['summary'].items())
                    + (' — contract intact' if c['ok'] else ' — BROKEN'))
                for e in c['colors']:
                    if e['status'] == 'ok':
                        continue
                    detail = f' ({e["file"]}' if e.get('file') else ''
                    if e.get('measured'):
                        detail += f', measured {e["measured"]} L={e["measured_luma"]}'
                    detail += ')' if e.get('file') else ''
                    say(f'  line {e["line"]}: {e["color"]} L={e["luma"]:>3} — '
                        f'{e["status"]}{detail}')
        elif ns.command == 'frac':
            crop = tuple(int(v) for v in ns.crop.split(',')) if ns.crop else None
            rect = tuple(int(v) for v in ns.rect.split(',')) if ns.rect else None
            for f in ns.files:
                r = image_frac(f, rect=rect, box=box, crop=crop)
                result.append({'file': f, **r})
                say(f'{f}: frame {r["frame"]} −{r["crop"]} → {r["cropped"]}')
                if 'frac' in r:
                    say(f'  rect {r["px_cropped"]} → fractions {r["frac"]} '
                        f'→ vw {r["vw"]}')
                else:
                    say(f'  box {box} → px {r["px"]} (in the crop frame '
                        f'{r["px_cropped"]}, vw {r["vw"]})')
        else:
            if not ns.target:
                raise SystemExit('need --target: a reference file or a luma number')
            target = int(ns.target) if ns.target.isdigit() else ns.target
            for f in ns.files:
                out = str(Path(ns.out) / Path(f).name) if ns.out else f
                r = image_match(f, target, out=out, backup=ns.backup, box=box)
                result.append({'file': f, **r})
                say(f'{f}: {r["before"]} → {r["after"]} (target {r["target"]}, '
                    f'{"written" if r["changed"] else "already within tolerance"}) → {r["file"]}')
        if ns.json:
            import json
            print(json.dumps(result if len(result) != 1 else result[0],
                             ensure_ascii=False, default=str))
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')
