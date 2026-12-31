"""
A frame pair: where exactly they differ and how to splice a band from the second frame.

Search: frame pair diff and splice, where two frames differ and splice a band, compare and patch two frames
Documentation: image_pair

Two sides of one job with artifacts edited over by hand:

`image_pair_diff_rows` answers "how do these two frames differ, row by row":
grouped intervals of rows (or columns) whose maximum difference is above the
threshold, the pixel count and the islets' borders. Before an artifact is
overwritten by regeneration, this is where hand edits are found —
`image_diff_zones` with its 3x3 grid is too coarse for it: a 10-pixel edit
drowns in "the zone did not change".

`image_pair_splice` — patching without regeneration: when the artifact's top
must not be touched (hand edits) and the bottom's tone came out wrong, clean
rows from a new generation are spliced into the laid-out file from `pos` and
on along the axis. Format and mode are kept, webp is rewritten with the
pipeline's own parameters (quality/method).
"""
import numpy as np
from PIL import Image

IMAGE_PAIR_THRESH = 6      # the "row differs" bar, per channel; coding noise is lower
IMAGE_PAIR_WEBP_QUALITY = 90
IMAGE_PAIR_WEBP_METHOD = 6


def image_pair_diff_rows(path_a, path_b, thresh=IMAGE_PAIR_THRESH,
                         axis='y', rect=None) -> dict:
    """
    Row-wise (column-wise) comparison of two frames of the same size.

    Search: row wise comparison of two same size frames, column wise diff of frames, where do two frames differ,
    compare page screenshots before and after a change

    A row counts as differing if the maximum |difference| over all channels
    and all row pixels (in the window) exceeds `thresh`. Consecutive
    differing rows stick together into one interval.

    Args:
        path_a, path_b: the frames; sizes and modes must match.
        thresh: the per-channel threshold, 0-255.
        axis: 'y' — group rows, 'x' — columns.
        rect: (x0, y0, x1, y1) — the comparison window; empty — the whole frame.

    Returns:
        {'file_a', 'file_b', 'axis', 'thresh', 'pixels': how many window
         pixels differ, 'groups': [(start, end)] inclusive along the axis,
         'bbox': the islets' (x0, y0, x1, y1) or None, 'max': the maximum
         per-channel difference}.

    Raises:
        ValueError: the frames' sizes or modes differ; rect outside the frame.
    """
    if axis not in ('x', 'y'):
        raise ValueError("axis — 'y' (rows) or 'x' (columns)")
    ia, ib = Image.open(path_a), Image.open(path_b)
    if ia.size != ib.size or ia.mode != ib.mode:
        raise ValueError(f'the frames are not a pair: {ia.size} {ia.mode} vs {ib.size} {ib.mode}')
    a = np.asarray(ia.convert('RGB'), dtype=np.int32)
    b = np.asarray(ib.convert('RGB'), dtype=np.int32)
    h, w = a.shape[:2]
    x0, y0, x1, y1 = (int(v) for v in rect) if rect else (0, 0, w, h)
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h):
        raise ValueError(f'rect {tuple(rect)!r} does not lie in the frame {w}x{h}')
    diff = np.abs(a - b)[y0:y1, x0:x1, :].max(axis=2)
    differs = diff.max(axis=1 if axis == 'y' else 0) > thresh
    groups = _runs(differs, y0 if axis == 'y' else x0)
    ys, xs = np.where(diff > thresh)
    bbox = None
    if ys.size:
        bbox = (int(xs.min()) + x0, int(ys.min()) + y0,
                int(xs.max()) + 1 + x0, int(ys.max()) + 1 + y0)
    return {'file_a': path_a, 'file_b': path_b, 'axis': axis, 'thresh': thresh,
            'pixels': int((diff > thresh).sum()), 'groups': groups, 'bbox': bbox,
            'max': int(diff.max()) if diff.size else 0}


def image_pair_splice(base, patch, out, pos, axis='y',
                      quality=IMAGE_PAIR_WEBP_QUALITY,
                      method=IMAGE_PAIR_WEBP_METHOD) -> dict:
    """
    Splice: in `base` the part from `pos` to the axis end is replaced with `patch`'s.

    Search: splice a band from the second frame into the base, replace part of base with patch, splice two frames

    The frames are strictly a pair (size and mode), this is not compositing:
    that is how an artifact is rebuilt whose top is hand-edited and whose
    bottom just came off the pipeline. The output format follows `out`'s
    extension: webp is rewritten with `quality`/`method` (like the pipeline),
    jpg with `quality`, the rest as Pillow does by extension. Alpha moves as is.

    Args:
        base, patch: the frame pair (same size and mode).
        out: where to write; may equal base (edits in place).
        pos: the splice border coordinate along the axis, rows/columns from pos
            come from patch.
        axis: 'y' — a horizontal seam (rows), 'x' — a vertical one.
        quality, method: webp/jpeg parameters.

    Returns:
        {'base', 'patch', 'out', 'axis', 'pos', 'size': [w, h], 'mode'}.

    Raises:
        ValueError: the frames are not a pair; pos outside the axis.
    """
    if axis not in ('x', 'y'):
        raise ValueError("axis — 'y' (rows) or 'x' (columns)")
    ibase, ipatch = Image.open(base), Image.open(patch)
    if ibase.size != ipatch.size or ibase.mode != ipatch.mode:
        raise ValueError(f'base and patch are not a pair: {ibase.size} {ibase.mode} '
                         f'vs {ipatch.size} {ipatch.mode}')
    w, h = ibase.size
    along = h if axis == 'y' else w
    pos = int(pos)
    if not 0 <= pos <= along:
        raise ValueError(f'pos {pos} outside the axis {axis}={along}')
    comp = ibase.copy()
    if axis == 'y':
        comp.paste(ipatch.crop((0, pos, w, h)), (0, pos))
    else:
        comp.paste(ipatch.crop((pos, 0, w, h)), (pos, 0))
    suffix = str(out).lower().rsplit('.', 1)[-1]
    kwargs = {'quality': quality, 'method': method} if suffix == 'webp' \
        else {'quality': quality} if suffix in ('jpg', 'jpeg') else {}
    comp.save(out, **kwargs)
    return {'base': base, 'patch': patch, 'out': str(out), 'axis': axis,
            'pos': pos, 'size': [w, h], 'mode': comp.mode}


def main() -> None:
    """CLI: `python -m image_.image_pair diff-rows|splice …`.

    Search: frame pair tools from the command line, diff rows and splice as cli, run pair operations in the shell
    """
    import argparse

    ap = argparse.ArgumentParser(
        description='Row-wise frame-pair comparison and splicing a band from the second frame.')
    ap.add_argument('command', choices=['diff-rows', 'splice'])
    ap.add_argument('files', nargs='+',
                    help='diff-rows: a and b; splice: base and patch')
    ap.add_argument('--thresh', type=int, default=IMAGE_PAIR_THRESH,
                    help='diff-rows: the "row differs" bar, per channel')
    ap.add_argument('--axis', default='y', choices=['x', 'y'],
                    help='axis: y — rows, x — columns')
    ap.add_argument('--rect', default='', help='diff-rows: window x0,y0,x1,y1')
    ap.add_argument('--out', default='', help='splice: where to write')
    ap.add_argument('--pos', type=int, default=None,
                    help='splice: from which coordinate patch rows are taken')
    ap.add_argument('--quality', type=int, default=IMAGE_PAIR_WEBP_QUALITY,
                    help='splice: webp/jpeg quality')
    ap.add_argument('--method', type=int, default=IMAGE_PAIR_WEBP_METHOD,
                    help='splice: webp encoding method')
    ns = ap.parse_args()
    rect = tuple(int(v) for v in ns.rect.split(',')) if ns.rect else None

    try:
        if ns.command == 'diff-rows':
            if len(ns.files) != 2:
                raise SystemExit('need exactly two frames')
            d = image_pair_diff_rows(ns.files[0], ns.files[1], thresh=ns.thresh,
                                     axis=ns.axis, rect=rect)
            what = 'rows' if ns.axis == 'y' else 'columns'
            print(f'{ns.files[0]} vs {ns.files[1]}: pixels {d["pixels"]}, '
                  f'max {d["max"]}, groups {len(d["groups"])}')
            for g0, g1 in d['groups']:
                print(f'  {what} {g0}..{g1}')
            if d['bbox']:
                print(f'  islets: {d["bbox"]}')
        else:
            if len(ns.files) != 2 or not ns.out or ns.pos is None:
                raise SystemExit('splice: need base, patch, --out and --pos')
            r = image_pair_splice(ns.files[0], ns.files[1], ns.out, ns.pos,
                                  axis=ns.axis, quality=ns.quality, method=ns.method)
            print(f'{ns.files[0]} + {ns.files[1]} from pos {ns.pos} ({ns.axis}) '
                  f'→ {r["out"]} ({r["size"][0]}x{r["size"][1]} {r["mode"]})')
    except (OSError, ValueError) as err:
        raise SystemExit(f'error: {err}')


def _runs(flags, start: int) -> list:
    """Run-together Trues into intervals (inclusive, shifted by start)."""
    groups, s = [], None
    for i, f in enumerate(flags):
        if f and s is None:
            s = i
        elif not f and s is not None:
            groups.append((start + s, start + i - 1))
            s = None
    if s is not None:
        groups.append((start + s, start + len(flags) - 1))
    return groups


if __name__ == '__main__':
    main()
