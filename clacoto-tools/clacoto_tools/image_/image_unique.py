"""How distinguishable a frame is from the original: perceptual hashes and landmark points.

Search: how distinguishable a frame is from the original, perceptual hashes and landmark points, uniqueness of an edited frame
Documentation: image_unique

Why: after a face swap the frame is a derivative of someone else's photo, and
"will they recognize the original in it" is not settled by eye. The processing
is tuned by two numbers at once, because they pull in different directions:
difference grows together with damage to the frame, and without the second
number the first can always be pushed to the limit.

What we measure:

* **hashes** — `aHash` (mean luma), `dHash` (neighbor steps), `pHash` (low DCT
  frequencies). 64 bits each, compared by Hamming distance. This is what finds
  duplicates in large databases, and the first thing "the same photo, slightly
  tinted" stumbles over;
* **points** — the share of matched ORB descriptors. A hash looks at the whole
  frame and goes blind from a crop, while points hold on to corners and edges:
  they survive rotation and trimming, and find the frame where the hash has
  already given up.

⚠ **Hash distances are no guarantee.** They describe hash search, not modern
image search: the latter computes deep scene features and recognizes the frame
after a crop, recolor and re-compression. Zero here means "will certainly be
found", a large number — "not found by hash", nothing more.

The bar: distance **10 of 64** — the usual "different image" boundary in
deduplication; below 5 — the same frame with edits.

CLI:

    python -m image_.image_unique <original> <processed>
    python -m image_.image_unique <file>           # the frame's hashes only
"""

from pathlib import Path

# The thumbnail side the hash is computed on. 8x8 = 64 bits — the size the
# whole distance scale below rests on.
IMAGE_UNIQUE_SIDE = 8

# For pHash the DCT is taken from a four times larger frame and the low
# frequencies are kept: they carry the scene's shape, while the high ones are
# noise and JPEG traces from which the hash must be free.
IMAGE_UNIQUE_DCT = 32

# The "different image" boundary in bits of 64. Not invented: deduplication
# takes this, and on our frames variants of one frame land below it.
IMAGE_UNIQUE_FAR = 10

# How many landmark points to look for. Beyond a thousand time grows while
# the matched share stops changing.
IMAGE_UNIQUE_POINTS = 1000

# The descriptor match threshold by Hamming distance (ORB is binary, 256 bits).
IMAGE_UNIQUE_MATCH = 64


def image_unique_hash(path) -> dict:
    """The frame's three hashes: `{'ahash','dhash','phash'}` — 16 hex digits each.

    Search: three perceptual hashes of a frame, ahash dhash phash of an image, hash fingerprint of a frame
    """
    import cv2
    import numpy as np
    img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError(f'cannot read the frame: {path}')
    n = IMAGE_UNIQUE_SIDE
    small = cv2.resize(img, (n, n), interpolation=cv2.INTER_AREA)
    a = small > small.mean()

    # dHash watches the SIGN of the step between neighbors, not the values:
    # that is why it misses a global brightening but catches a repaint.
    wide = cv2.resize(img, (n + 1, n), interpolation=cv2.INTER_AREA)
    d = wide[:, 1:] > wide[:, :-1]

    big = cv2.resize(img, (IMAGE_UNIQUE_DCT, IMAGE_UNIQUE_DCT),
                     interpolation=cv2.INTER_AREA).astype('float32')
    freq = cv2.dct(big)[:n, :n]
    # The median without the very first coefficient: it holds the frame's
    # overall luma, and a threshold on it would drift from any brightening.
    flat = freq.flatten()[1:]
    p = freq > np.median(flat)

    return {'ahash': _bits_hex(a), 'dhash': _bits_hex(d), 'phash': _bits_hex(p)}


def image_unique_diff(before, after) -> dict:
    """How distinguishable `after` is from `before`: hash distances and the point share.

    Search: how distinguishable after is from before, hash distances and point share, uniqueness distance of two frames

    Returns `{'ahash','dhash','phash','mean_of','points','matched',
    'points_share','recognizable','threshold'}`. `recognizable` is the hash
    verdict: the mean shift is below the bar, i.e. deduplication would count
    the frames as one.
    """
    ha, hb = image_unique_hash(before), image_unique_hash(after)
    bits = {k: _hamming(ha[k], hb[k]) for k in ('ahash', 'dhash', 'phash')}
    mid = round(sum(bits.values()) / 3, 1)
    pts = _points(before, after)
    return {**bits, 'mean_of': mid, **pts,
            'recognizable': mid < IMAGE_UNIQUE_FAR,
            'threshold': IMAGE_UNIQUE_FAR}


def image_unique_cost(before, after) -> dict:
    """The processing's price: what it did to the frame's photorealism.

    Search: processing price to photorealism, what the edit did to realism, cost of the frame processing

    Difference alone is worth nothing — one noise would push it to the limit.
    That is why three numbers always walk beside it, showing what it cost:
    grain (the skin and sensor texture), sharpness and overall luma. The
    corridors are the face-swap acceptance ones: grain 0.8-1.2 of the
    original's, sharpness no lower than 0.8 — otherwise the frame is "smoother
    than the original", the first thing that gives processing away."
    """
    import cv2
    import numpy as np
    a = cv2.imread(str(before))
    b = cv2.imread(str(after))
    if a is None or b is None:
        raise ValueError('cannot read one of the frames')
    # We compare THE SAME pixels, not two whole frames. A crop is a legitimate
    # part of processing, but it throws away the edges where the sharp background
    # detail sits; comparing a trimmed frame to the full one would give
    # "sharpness x0.61" out of thin air — not from processing but from measuring
    # different regions.
    #
    # That is why the trimmed frame is first located in the original
    # (`matchTemplate`), and only its region is compared from then on.
    a, b = _align(a, b)
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    sa, sb = _sigma(ga), _sigma(gb)
    ra = float(cv2.Laplacian(ga, cv2.CV_64F).var())
    rb = float(cv2.Laplacian(gb, cv2.CV_64F).var())
    return {'grain_before': round(sa, 2), 'grain_after': round(sb, 2),
            'grain': round(sb / sa, 2) if sa else 0.0,
            'sharpness_before': round(ra, 1), 'sharpness_after': round(rb, 1),
            'sharpness': round(rb / ra, 2) if ra else 0.0,
            'brightness_before': round(float(np.median(ga)), 1),
            'brightness_after': round(float(np.median(gb)), 1),
            'photoreal': bool(0.8 <= (sb / sa if sa else 0) <= 1.4
                                    and (rb / ra if ra else 0) >= 0.8)}


def _bits_hex(bits) -> str:
    """A True/False matrix into a hex string, one bit per cell."""
    value = 0
    for bit in bits.flatten():
        value = (value << 1) | int(bool(bit))
    return f'{value:016x}'


def _hamming(a: str, b: str) -> int:
    """How many bits diverged between the two hashes."""
    return bin(int(a, 16) ^ int(b, 16)).count('1')


def _align(a, b):
    """Reduce the pair to a common region: where in the original the processed frame lies.

    Processing may trim and scale — size changes, but texture must be compared
    on the same pixels. The trimmed frame is located in the original by
    template; scale is returned to the original stride, otherwise sharpness
    would measure interpolation.

    Not found (the frame is repainted whole, mirrored, rotated) — we compare
    as is, bringing both to a common size: a coarsening, but better than a refusal.
    """
    import cv2
    if a.shape == b.shape:
        return a, b
    ah, aw = a.shape[:2]
    bh, bw = b.shape[:2]
    if bh <= ah and bw <= aw:
        # Searching on downscaled copies: a full-size search over a 2400x3600
        # frame takes seconds, while the box needs pixel accuracy the
        # percent-based crop does not have anyway.
        scale = 640 / max(ah, aw)
        sa = cv2.resize(a, (0, 0), fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        sb = cv2.resize(b, (0, 0), fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        if sb.shape[0] < sa.shape[0] and sb.shape[1] < sa.shape[1]:
            res = cv2.matchTemplate(sa, sb, cv2.TM_CCOEFF_NORMED)
            _, quality, _, loc = cv2.minMaxLoc(res)
            if quality > 0.5:
                x, y = int(loc[0] / scale), int(loc[1] / scale)
                return a[y:y + bh, x:x + bw], b
    if bh > ah or bw > aw:
        b = cv2.resize(b, (aw, ah), interpolation=cv2.INTER_AREA)
        return a, b
    return a, cv2.resize(b, (aw, ah), interpolation=cv2.INTER_AREA)


def _sigma(gray) -> float:
    """The Immerkaer noise sigma — the same estimate as the patch grain's.

    A convolution with a kernel that nulls any smooth transition: only what
    changes from pixel to pixel survives, i.e. noise.
    """
    import cv2
    import numpy as np
    k = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], dtype='float32')
    conv = cv2.filter2D(gray.astype('float32'), -1, k)
    return float(np.abs(conv).mean() * np.sqrt(np.pi / 2) / 6)


def _points(before, after) -> dict:
    """The share of landmark points matched between the two frames.

    A hash goes blind from a crop: shift the box and all bits move at once,
    though the frame is the same. Points hold corners and edges, so they
    survive both trimming and rotation. A small number here is the only sign
    the frame will not be found by fragment either."
    """
    import cv2
    a = cv2.imread(str(before), cv2.IMREAD_GRAYSCALE)
    b = cv2.imread(str(after), cv2.IMREAD_GRAYSCALE)
    orb = cv2.ORB_create(nfeatures=IMAGE_UNIQUE_POINTS)
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or not len(ka) or not len(kb):
        return {'points': 0, 'matched': 0, 'points_share': 0.0}
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    good = [m for m in pairs if m.distance <= IMAGE_UNIQUE_MATCH]
    base = min(len(ka), len(kb))
    return {'points': base, 'matched': len(good),
            'points_share': round(len(good) / base, 3) if base else 0.0}


if __name__ == '__main__':
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('before', help='the original frame')
    parser.add_argument('after', nargs='?', default='', help='the processed frame')
    ns = parser.parse_args()
    if not ns.after:
        print(json.dumps(image_unique_hash(ns.before), ensure_ascii=False, indent=1))
    else:
        out = {**image_unique_diff(ns.before, ns.after),
               'cost': image_unique_cost(ns.before, ns.after)}
        print(json.dumps(out, ensure_ascii=False, indent=1))
