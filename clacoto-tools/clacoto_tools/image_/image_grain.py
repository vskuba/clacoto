"""
Grain and focus: why a patch looks "drawn" even when the face is right.

Search: grain and focus of a patch, why a patch looks drawn, match texture to real skin
Documentation: image_grain

The generator hands over a sterile pixel. The tone is fitted, the geometry is
right, the seam is invisible — yet the eye still says "drawn", because next to
it lies real skin with sensor noise, JPEG traces and pores, while the patch is
smooth. The difference is measured by numbers: the sigma of the high-frequency
residual (the Immerkaer estimate — one convolution, robust to structure) and
the Laplacian variance as sharpness.

Grain is not synthesized from white noise but TAKEN FROM THE FRAME: the
residual of real skin near the face carries the spectrum of this camera and
this compression, while white noise lies as even sand and reads as fake as
smoothness. If no reference area is found — we fall back to gaussian noise
with weak correlation and say so in the verdict.

Sharpness is tuned only DOWNWARD (by blurring): unsharp upward draws halos
along the contour, and they are as much a forgery sign as smoothness.
"""
import argparse
import json

# The Immerkaer kernel: a one-convolution noise sigma estimate, insensitive to
# the smooth structure of the frame (face, light gradient) — reacts to pixel spread.
IMAGE_GRAIN_KERNEL = ((1, -2, 1), (-2, 4, -2), (1, -2, 1))
# How far the patch sigma may lag the reference before grain is added at all:
# below this the difference is invisible to the eye, and adding noise is harmful.
IMAGE_GRAIN_EPS = 0.15
# The blur radius when tuning sharpness downward, in pixels.
IMAGE_GRAIN_BLUR = 0.6
# How many luma units the reference may drift from the face before its rank
# halves: skin in other light is both another tone and another grain.
IMAGE_GRAIN_LUMA = 25.0
# The luma corridor of "still skin", in fractions of the face skin luma: hair is
# darker than the lower bound, blowout and background — above the upper one.
IMAGE_GRAIN_SKIN_BAND = (0.62, 1.7)
# The high-frequency cutoff radius when lifting grain from the frame: larger — and
# structure gets into the residual, which the tile replicates as a pattern.
IMAGE_GRAIN_HIGHPASS = 0.8
# How many robust sigmas of the residual count as grain: above — that is edge, not noise.
IMAGE_GRAIN_CLIP = 2.5
# The lower bound of the reference texture, in fractions of the face's own sigma: a
# smooth wall passes both chroma and luma (measure istockphoto-653141840: kitchen
# background sharp 2.8, sigma 0.22 vs 0.93 at the face), but has no grain — and
# "fitting" by it levels the face onto empty space.
IMAGE_GRAIN_REF_MIN = 0.45
# The synthesis kernel half-radius, px: grain correlation is short (demosaic and
# JPEG block); further on, frame structure gets into the kernel.
IMAGE_GRAIN_KERNEL_R = 6
# Grain is synthesized from a fixed seed: the same frame run twice must give the
# same file — otherwise there is nothing to compare across axes.
IMAGE_GRAIN_SEED = 20260915


def image_grain_measure(path, box=None, mask='', scale_to=0):
    """The texture measure of an area; {'sigma','sharp','luma','n','box','scale'}.

    Search: texture measure of an area, sigma sharp luma of a region, measure the grain of a patch

    `sigma` — the Immerkaer noise estimate (over BGR channels), `sharp` — the
    Laplacian variance of gray, `luma` — the median luma, `n` — how many pixels
    took part. `box` (x0,y0,x1,y1) cuts the area, `mask` — a gray-mask file:
    only pixels where the mask is lighter than half are counted (for example
    "real body skin next to the face", not the swapped oval itself).

    `box` and `scale` are returned on purpose: **a measure must say WHERE and
    at what scale it measured**. A number without that cannot be checked by
    eye, and it must be checked — once the measure window sat on an eye, not a
    cheek, for half a year, and was caught only by drawing (`image_hotspot_overlay(boxes=…)`).

    ⚠⚠ `scale_to` — bring the window to this width before counting. Without it
    you CANNOT compare measures from frames of different resolution: both
    `sigma` and `sharp` count frequency in pixels, and the same skin on a large
    frame gives another number simply because it is stretched over more pixels.
    The measure where this was caught: the same face gave 345 at birth 1024
    and 180 at 2048 — the difference is entirely from scale.

    ⚠ Bringing only SHRINKS. A stretched window measures interpolation, not
    skin: a 115 px face blown up to 512 gives `sharp` 10.2 — a number about
    nothing. A window smaller than `scale_to` stays as is and is marked `small`.
    """
    import cv2
    import numpy as np
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f'cannot read the frame: {path}')
    if box:
        x0, y0, x1, y1 = (int(v) for v in box)
        h, w = img.shape[:2]
        img = img[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
    if img.size == 0:
        raise ValueError(f'the area is empty: {box}')
    sel = None
    if mask:
        m = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE)
        if m is None:
            raise ValueError(f'cannot read the mask: {mask}')
        if box:
            x0, y0, x1, y1 = (int(v) for v in box)
            m = m[max(0, y0):y1, max(0, x0):x1]
        sel = m > 127
        if not sel.any():
            raise ValueError('no pixels under the mask to measure')
    # Bringing to a common measure — BEFORE counting and only down (see the docstring).
    # The mask travels by the same factor, otherwise the pixel pick diverges from the frame.
    small, k = False, 1.0
    if scale_to:
        k = float(scale_to) / max(1, img.shape[1])
        if k < 1.0:
            img = cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            if sel is not None:
                sel = cv2.resize(sel.astype('uint8'), (img.shape[1], img.shape[0]),
                                 interpolation=cv2.INTER_NEAREST) > 0
                if not sel.any():
                    raise ValueError('after bringing, no pixels are left under the mask')
        else:
            small, k = True, 1.0
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # Sharpness is also counted UNDER THE MASK: hair and edges inside the box give
    # a Laplacian times higher than skin, and without the mask the "face sharpness"
    # turns out to be the hairdo's sharpness (measure 3095684: 325 by box vs 130 by skin).
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    got = {'sigma': [round(_grain_sigma(img[..., c], sel), 2) for c in range(3)],
           'sharp': round(float((lap[sel] if sel is not None else lap).var()), 1),
           'luma': round(float(np.median(gray[sel] if sel is not None else gray)), 1),
           'n': int(sel.sum()) if sel is not None else int(gray.size),
           'box': [int(v) for v in box] if box else None,
           'scale': round(k, 3)}
    if small:
        got['small'] = True     # the window is smaller than the measure — nothing to compare with
    return got


def image_grain_match(patch, out, want, ref='', ref_box=None, strength=1.0):
    """Bring the patch texture up to the reference; {'before','after','added','blurred'}.

    Search: bring patch texture up to the reference, add grain to match real texture, match the grain of a patch

    `want` — the reference measure dict (`image_grain_measure` of the frame's
    real skin). If the patch is smoother, grain cut from `ref` (the frame) by
    `ref_box` is laid on it: the residual of that area after a light blur
    carries the spectrum of the camera and the compression. Without `ref` —
    gaussian noise with weak correlation, the verdict says `added: 'gauss'`.
    If the patch is SHARPER than the reference — a light blur (we do not tune
    upward: unsharp gives halos).

    `strength` — the grain multiplier: 1.0 exactly to the reference, less — more cautious.
    """
    import cv2
    import numpy as np
    from pathlib import Path
    img = cv2.imread(str(patch))
    if img is None:
        raise ValueError(f'cannot read the patch: {patch}')
    before = image_grain_measure(patch)
    h, w = img.shape[:2]
    f = img.astype('float32')
    blurred = False
    if want.get('sharp') and before['sharp'] > want['sharp'] * 1.25:
        f = cv2.GaussianBlur(f, (0, 0), IMAGE_GRAIN_BLUR)
        blurred = True
    added = ''
    noise = None
    for c in range(3):
        # clip before uint8: numpy wraps output past 255 by modulo, and one
        # blown-out pixel would give black — a false "sigma"
        have = _grain_sigma(np.clip(f[..., c], 0, 255).astype('uint8'))
        gap = float(want['sigma'][c]) - have
        if gap <= IMAGE_GRAIN_EPS:
            continue
        need = float(np.sqrt(max(0.0, want['sigma'][c] ** 2 - have ** 2))) * strength
        if noise is None:
            noise, added = _grain_source(ref, ref_box, h, w)
        n = noise[..., c]
        # the scale — by the SAME estimate as the target: frame grain is correlated
        # (neighboring pixels are tied by demosaic and JPEG), and its std exceeds
        # the Immerkaer sigma times over — by std the patch would fall short twofold.
        sd = _grain_sigma(n) or 1.0
        f[..., c] += n * (need / sd)
    img = np.clip(f, 0, 255).astype('uint8')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    after = image_grain_measure(out)
    return {'before': before, 'after': after, 'want': want,
            'added': added, 'blurred': blurred}


def image_grain_ref(photo, box, skin=None):
    """Find a window of REAL skin next to the face; {'box','skin_part','sharp'}.

    Search: find a window of real skin next to the face, reference skin window for grain, real skin near the face

    The grain reference cannot be taken at random: under the chin is hair, on
    the chest a chain, behind the shoulder water — the sigma there is about
    anything but skin. Windows are enumerated around the template (below —
    neck and chest, at the sides — cheek and shoulder), and the one is taken
    where more pixels resemble the face skin tone (`skin` — the BGR median;
    without it it is counted by the core of the template itself) and there is
    less structure.

    Returns the best window. `skin_part` — what share of its pixels resemble
    skin, `flat` — the window passed on color but has no texture (a smooth
    background), `own` — no skin was found nearby at all and the face core
    itself became the reference. The function does NOT raise an exception for
    missing skin: in a large portrait there is none around the face anyway,
    and it must not bring down the whole run.
    """
    import cv2
    import numpy as np
    img = cv2.imread(str(photo))
    if img is None:
        raise ValueError(f'cannot read the frame: {photo}')
    h, w = img.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if skin is None:
        core = img[y0 + int(bh * .3):y0 + int(bh * .85),
                   x0 + int(bw * .25):x1 - int(bw * .25)].reshape(-1, 3)
        skin = np.median(core.astype('float32'), axis=0) if core.size else np.zeros(3)
    skin = np.asarray(skin, 'float32')
    like = _grain_skin_like(img, skin)
    # The luma of the face SKIN, not of the template: half the template pixels are
    # hair and shadow, its median (48 at 3095684) is twice below skin (79) and
    # would lead the reference search straight into the hairdo.
    face_luma = float(np.asarray(skin, 'float32') @ np.float32([.114, .587, .299]))
    ww, wh = max(12, int(bw * .45)), max(12, int(bh * .25))
    step = max(4, min(ww, wh) // 2)
    # the search ring: around the template by its own width, the face itself excluded
    sx0, sy0 = max(0, x0 - bw), max(0, y0 - bh // 2)
    sx1, sy1 = min(w, x1 + bw), min(h, y1 + bh)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # How much noise the face itself has: a reference poorer than this is not skin but a smooth background
    face_sigma = _grain_sigma(gray[y0 + int(bh * .3):y0 + int(bh * .85),
                                   x0 + int(bw * .25):x1 - int(bw * .25)])
    floor = face_sigma * IMAGE_GRAIN_REF_MIN
    best, best_flat = None, None
    for b in range(sy0, sy1 - wh + 1, step):
        for a in range(sx0, sx1 - ww + 1, step):
            c, d = a + ww, b + wh
            if a < x1 and c > x0 and b < y1 and d > y0:
                continue                      # crosses the template — not a reference
            part = float(like[b:d, a:c].mean())
            if part < 0.5:
                continue
            sig = _grain_sigma(gray[b:d, a:c])
            sharp = float(cv2.Laplacian(gray[b:d, a:c], cv2.CV_64F).var())
            luma = float(np.median(gray[b:d, a:c]))
            # Three requirements for the reference, all three are rank divisors:
            # skin (part), no structure (hair, chain, edge — that is not grain)
            # and IN THE SAME LIGHT: a lit arm with the face in shade gives both
            # a foreign tone and foreign grain — shadows jitter with JPEG differently than highlights.
            rank = (part / (1 + sharp / 500)
                    / (1 + abs(luma - face_luma) / IMAGE_GRAIN_LUMA))
            got = (rank, [a, b, c, d], round(part, 3), round(sharp, 1),
                   round(luma, 1), round(sig, 2))
            if sig < floor:                   # smooth background: no skin here
                if best_flat is None or rank > best_flat[0]:
                    best_flat = got
                continue
            if best is None or rank > best[0]:
                best = got
    flat = best is None
    best = best or best_flat
    if best is None:
        # There is no skin nearby at all — a usual thing in a large portrait: around
        # the face there is only hair and background (measure: 18 frames of 31 in
        # the test set). This is not an accident: the grain source becomes THE CORE
        # OF THE FACE ITSELF — the same camera, the same compression, the same
        # detail density. High-frequency cutoff with tail clipping cleans structure out of it.
        core = [x0 + int(bw * .25), y0 + int(bh * .3),
                x1 - int(bw * .25), y0 + int(bh * .85)]
        return {'box': core, 'skin_part': 1.0, 'sharp': 0.0,
                'luma': round(face_luma, 1), 'sigma': round(face_sigma, 2),
                'flat': False, 'own': True,
                'face_sigma': round(face_sigma, 2), 'face_luma': round(face_luma, 1)}
    return {'box': best[1], 'skin_part': best[2], 'sharp': best[3],
            'luma': best[4], 'sigma': best[5], 'flat': flat, 'own': False,
            'face_sigma': round(face_sigma, 2), 'face_luma': round(face_luma, 1)}


def _grain_skin_like(img, skin):
    """A boolean map of "looks like skin": by CHROMA, not by luma.

    Hand skin in the sun and face skin in the shade differ in luma visibly,
    but their channel shares are close — therefore normalized r and b (the
    channel's share in the sum) are compared.

    Chroma alone is not enough: chestnut hair has ALMOST THE SAME chroma as
    warm skin — only luma separates them (measure 3095684: hair [55,37,27]
    passed the chroma check and dragged the reference into the hairdo).
    Therefore the pixel luma must lie in a corridor around the skin luma: hair
    is twice darker, a highlight twice lighter — both miss.
    """
    import numpy as np
    f = img.astype('float32')
    s = f.sum(axis=2) + 1e-6
    sk = np.asarray(skin, 'float32')
    ss = float(sk.sum()) + 1e-6
    d = (np.abs(f[..., 2] / s - sk[2] / ss) + np.abs(f[..., 0] / s - sk[0] / ss))
    w = np.float32([.114, .587, .299])
    luma, skin_luma = f @ w, max(1.0, float(sk @ w))
    return ((d < 0.045) & (luma > skin_luma * IMAGE_GRAIN_SKIN_BAND[0])
            & (luma < skin_luma * IMAGE_GRAIN_SKIN_BAND[1]))


def _grain_sigma(chan, sel=None):
    """The channel noise sigma by Immerkaer: |I ⊛ L| discounted by the modulus expectation."""
    import cv2
    import numpy as np
    k = np.asarray(IMAGE_GRAIN_KERNEL, 'float32')
    r = np.abs(cv2.filter2D(chan.astype('float32'), -1, k))
    if sel is not None:
        r = r[sel]
    if not r.size:
        return 0.0
    # sqrt(pi/2)/6 — kernel normalization to the white-noise sigma
    return float(np.sqrt(np.pi / 2) / 6 * r.mean())


def _grain_kernel(res):
    """A convolution kernel with the same amplitude spectrum as the reference residual.

    White noise is flat in spectrum; convolving it with such a kernel gives a
    process with the spectrum of real grain — that is, with its correlation
    length and the JPEG grid trace, but with a random phase. The kernel is
    taken as the central window (`IMAGE_GRAIN_KERNEL_R`): grain correlation is
    short, the kernel tails are already frame structure.
    """
    import numpy as np
    k = np.fft.fftshift(np.fft.irfft2(np.abs(np.fft.rfft2(res)), s=res.shape))
    cy, cx = k.shape[0] // 2, k.shape[1] // 2
    r = min(IMAGE_GRAIN_KERNEL_R, cy, cx)
    ker = k[cy - r:cy + r + 1, cx - r:cx + r + 1].astype('float32')
    return ker / (float(np.sqrt((ker ** 2).sum())) or 1.0)


def _grain_source(ref, ref_box, h, w):
    """A grain tile of size (h,w): the frame's real skin residual, or gauss."""
    import cv2
    import numpy as np
    if ref:
        img = cv2.imread(str(ref))
        if img is not None and ref_box:
            x0, y0, x1, y1 = (int(v) for v in ref_box)
            ih, iw = img.shape[:2]
            crop = img[max(0, y0):min(ih, y1), max(0, x0):min(iw, x1)]
            if crop.size and min(crop.shape[:2]) >= 8:
                res = crop.astype('float32') - cv2.GaussianBlur(
                    crop.astype('float32'), (0, 0), IMAGE_GRAIN_HIGHPASS)
                # STRUCTURE is cleaned out of the residual: a hair, an edge, a highlight
                # rim give rare large values, and the tile replicates them as a pattern
                # (measure 3095684: a rhombic grid on the cheek from a mirrored block).
                # Grain is the middle of the distribution, so tails past 2.5 robust sigmas
                # are cut off and the noise stays whole.
                sd = 1.4826 * np.median(np.abs(res - np.median(res))) or 1.0
                res = np.clip(res, -IMAGE_GRAIN_CLIP * sd, IMAGE_GRAIN_CLIP * sd)
                # Grain is not REPLICATED but SYNTHESIZED by the reference spectrum:
                # white noise is filtered by a kernel with the same amplitude
                # spectrum as the real residual. The spectrum is the character of
                # grain (correlation length, the JPEG block trace), and the phase is
                # random — hence no seams, no repeats. Both tile approaches failed
                # before on the measure: replication — a straight line at the seam
                # (x=68), mirrored — a kaleidoscope of rhombi on the cheek (symmetry
                # itself births a pattern).
                rng = np.random.default_rng(IMAGE_GRAIN_SEED)
                tile = np.empty((h, w, 3), 'float32')
                for c in range(3):
                    ker = _grain_kernel(res[..., c])
                    tile[..., c] = cv2.filter2D(
                        rng.normal(0, 1, (h, w)).astype('float32'), -1, ker)
                return tile, 'frame'
    rng = np.random.default_rng(12345)
    n = rng.normal(0, 1, (h, w, 3)).astype('float32')
    return cv2.GaussianBlur(n, (0, 0), 0.5), 'gauss'


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='image_grain',
                                 description='measure and fit grain/focus')
    ap.add_argument('command', choices=['measure', 'match'])
    ap.add_argument('path', help='the frame (measure) or the patch (match)')
    ap.add_argument('--out', default='', help='match: where to put the result')
    ap.add_argument('--box', default='', help='the measured area "x0,y0,x1,y1"')
    ap.add_argument('--mask', default='', help='measure: count under the mask')
    ap.add_argument('--ref', default='', help='match: the frame that sources the grain')
    ap.add_argument('--ref-box', default='', help='match: the skin area in the frame')
    ap.add_argument('--strength', type=float, default=1.0)
    ns = ap.parse_args()
    box = [int(v) for v in ns.box.split(',')] if ns.box else None
    try:
        if ns.command == 'measure':
            print(json.dumps(image_grain_measure(ns.path, box, ns.mask),
                             ensure_ascii=False))
        else:
            if not (ns.out and ns.ref_box):
                raise SystemExit('match needs --out and --ref-box (the skin reference)')
            rb = [int(v) for v in ns.ref_box.split(',')]
            want = image_grain_measure(ns.ref or ns.path, rb)
            print(json.dumps(image_grain_match(ns.path, ns.out, want, ns.ref, rb,
                                               ns.strength), ensure_ascii=False))
    except (ValueError, OSError) as err:
        raise SystemExit(f'error: {err}')
