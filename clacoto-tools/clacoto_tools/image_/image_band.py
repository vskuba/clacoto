"""Locator bands: where the wanted color lies in a long frame.

Search: locator bands in a long frame, where the wanted color fills the width, find color bands in a tall image
Documentation: image_band

A long-page frame — two and a half meters of vertical — is searched by eye:
"show the block's heading". A color plate (the beige table header, the gray
separator band) sets the border of the wanted zone, but finding it with a
pixel scan every time is the same line with range and step. Here: a width
scan with a stride, a matching-pixel share threshold, stitching of adjacent
rows into bands — and an immediate crop of each band to a file, to look
instead of guess.

## What is here

* `image_band_find` — horizontal bands of a given color: [(y0, y1)];
* `image_band_crop` — the same bands cropped to files (with an inset).

⚠ A band is a color, not a meaning: the same plate can belong to someone
else's block; the purpose is checked with the frame, not the coordinate.
"""
from PIL import Image


def image_band_find(src, color, *, tol=(6, 6, 6), ratio: float = 0.75,
                    x_step: int = 40, y_step: int = 1, pad: int = 0,
                    min_height: int = 2) -> list:
    """Horizontal row bands where the color fills the width.

    Search: horizontal row bands where a color fills the width, find color bands in a frame, locate bands by color

    Args:
        src: a path or a PIL.Image.
        color: the reference, (r, g, b) 0..255.
        tol: per-channel tolerance, (dr, dg, db).
        ratio: the row's point share (with x_step) needed for a "band".
        x_step, y_step: sampling stride, in pixels.
        pad: the band's up/down extension in the result.
        min_height: the band's minimum height, so noise is not caught.

    Returns:
        [(y0, y1)] — top to bottom, y1 inclusive minus pad.
    """
    im = src if hasattr(src, 'load') else Image.open(src)
    im = im.convert('RGB')
    w, h = im.size
    px = im.load()
    hits = []
    for y in range(0, h, y_step):
        good = total = 0
        for x in range(0, w, x_step):
            p = px[x, y]
            total += 1
            if all(abs(p[i] - color[i]) <= tol[i] for i in range(3)):
                good += 1
        if total and good / total >= ratio:
            hits.append(y)
    bands, start, prev = [], None, None
    for y in hits:
        if start is None:
            start = prev = y
        elif y - prev <= y_step * 2:
            prev = y
        else:
            bands.append((start, prev))
            start = prev = y
    if start is not None:
        bands.append((start, prev))
    return [(max(0, a - pad), min(h - 1, b + pad))
            for a, b in bands if b - a + 1 >= min_height]


def image_band_crop(src, out_prefix, *, fmt: str = 'png', ext: str = '',
                    **kw) -> dict:
    """Each band into a file `out_prefix_01.png`…; a path → the list of files.

    Search: each band into its own png file, crop the found bands to files, save bands as images

    Args:
        src: a path or a PIL.Image.
        out_prefix: where and how to crop (`/tmp/t8` → `/tmp/t8_01.png`).
        fmt: the PIL format.
        ext: the extension (by default from fmt).
        kw: what to pass to `image_band_find` (color, tol, ratio, pad…).

    Returns:
        {'ok': bool, 'bands': [(y0,y1)], 'files': [paths]}
    """
    im = src if hasattr(src, 'load') else Image.open(src)
    bands = image_band_find(im, **kw)
    files = []
    for n, (a, b) in enumerate(bands, 1):
        path = f'{out_prefix}_{n:02d}.{ext or fmt}'
        im.crop((0, a, im.width, b + 1)).save(path, format=fmt.upper())
        files.append(path)
    return {'ok': bool(files), 'bands': bands, 'files': files}


if __name__ == '__main__':
    import argparse
    _P = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    _P.add_argument('src')
    _P.add_argument('color', help='the reference hex, e.g. f0ead8')
    _P.add_argument('--tol', default='6,6,6')
    _P.add_argument('--ratio', type=float, default=0.75)
    _P.add_argument('--pad', type=int, default=0)
    _P.add_argument('--out', default='', help='a prefix for the crops')
    _a = _P.parse_args()
    col = tuple(int(_a.color[i:i + 2], 16) for i in (0, 2, 4))
    tol = tuple(int(v) for v in _a.tol.split(','))
    if _a.out:
        res = image_band_crop(_a.src, _a.out, color=col, tol=tol,
                              ratio=_a.ratio, pad=_a.pad)
        print(*res['files'], sep='\n')
    else:
        for a, b in image_band_find(_a.src, col, tol=tol, ratio=_a.ratio,
                                    pad=_a.pad):
            print(f'{a}-{b}')
