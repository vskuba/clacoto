"""
Frame zone measurement: what changed and by how much, where the patch edge is — in numbers.

Search: frame zone measurement in numbers, what changed and where the patch edge is, measure zones of a frame
Documentation: image_probe

Rounds argued blind "the face is yellow / the square shows" until a heredoc
measurement was invented each time. Now it is one call: zone medians of the
composite against the original, Δ over them, the maximum outside the paste
area (must be 0 — outside the mask the frame is byte-identical) and the jump
right at the border (the feather smooths, a big jump means the mask cut the face).

Zones come from the points' geometry (forehead/cheeks/chin/body), not by eye:
the same fractions the ai_face_paste mask cuts by.
"""
import argparse
import json


def image_probe_zones(box, kps=None, body=0.45):
    """{'zone name': (x0,y0,x1,y1)} from the box and points — the mask's same fractions.

    Search: zone rectangles from box and points, named zones as coordinates, build zone boxes
    """
    x0, y0, x1, y1 = (int(v) for v in box)
    if not kps:
        return {'top': (x0, y0, x1, y0 + int((y1 - y0) * 0.3)),
                'core': (x0 + int((x1 - x0) * .25), y0 + int((y1 - y0) * .3),
                         x1 - int((x1 - x0) * .25), y0 + int((y1 - y0) * .85)),
                'bottom': (x0, y1 - int((y1 - y0) * .15), x1, y1)}
    ex, my = (kps[0][1] + kps[1][1]) / 2, (kps[3][1] + kps[4][1]) / 2
    fh = kps[4][1] - kps[0][1]
    return {'above_oval': (x0, y0, x1, int(ex - fh * 0.35)),
            'forehead': (x0 + 60, int(ex - fh * 0.35), x1 - 60, int(my - fh * 0.1)),
            'cheeks': (x0 + 60, int(my), x1 - 60, y1 - 40),
            'below_oval': (x0, int(my + fh * 0.6), x1, y1),
            'body_zone': (x0, y1, x1, int(y1 + (y1 - y0) * body))}


def image_probe_diff(composite, source, box=None, kps=None):
    """Composite zones against the original; {'zones','outside','seam'}.

    Search: composite zones against the original, zone diff with outside and seam, measure zone changes

    `zones[name]` = {'now','was','delta'} — the RGB medians (RGB, not BGR) of
    the composite's and the original's zone and their difference; `outside` —
    max |Δ| outside the box (0 = the frame beyond the paste is untouched);
    `seam` — max |Δ| on a 2 px band inside the box border (large — the mask cut
    the face, small — the feather works).
    """
    import cv2
    import numpy as np
    comp = cv2.imdecode(np.frombuffer(open(composite, 'rb').read(), np.uint8),
                        cv2.IMREAD_COLOR)
    src = cv2.imdecode(np.frombuffer(open(source, 'rb').read(), np.uint8),
                       cv2.IMREAD_COLOR)
    if comp is None or src is None:
        raise ValueError('the frame pair for probe is unreadable')
    box = box or [0, 0, comp.shape[1], comp.shape[0]]
    zones = image_probe_zones(box, kps)
    out = {'zones': {}, 'outside': 0, 'seam': 0}
    bx0, by0, bx1, by1 = (int(v) for v in box)
    for name, (a, b, c, d) in zones.items():
        h, w = comp.shape[:2]
        a, b, c, d = max(0, a), max(0, b), min(w, c), min(h, d)
        if c <= a or d <= b:
            continue
        now = np.median(_core(comp[b:d, a:c].reshape(-1, 3).astype('float32')),
                        0)[::-1]
        was = np.median(_core(src[b:d, a:c].reshape(-1, 3).astype('float32')),
                        0)[::-1]
        out['zones'][name] = {'now': [round(float(v), 1) for v in now],
                              'was': [round(float(v), 1) for v in was],
                              'delta': [round(float(x), 1)
                                        for x in (now - was)]}
    h, w = comp.shape[:2]
    bx0, by0, bx1, by1 = max(0, bx0), max(0, by0), min(w, bx1), min(h, by1)
    d = abs(comp.astype('int16') - src.astype('int16'))
    out['outside'] = int(max([0] + ([int(d[:by0].max())] if by0 else []) +
                             ([int(d[by1:].max())] if by1 < h else []) +
                             ([int(d[:, :bx0].max())] if bx0 else []) +
                             ([int(d[:, bx1:].max())] if bx1 < w else [])))
    band = (comp[by0:by0 + 2, bx0:bx1].astype('int16') -
            src[by0:by0 + 2, bx0:bx1].astype('int16')) if by1 > by0 else []
    out['seam'] = int(np.abs(band).max()) if len(band) else 0
    return out


def _core(px):
    import numpy as np
    y = px @ np.array([0.114, 0.587, 0.299], 'float32')
    lo, hi = np.percentile(y, [25, 75])
    return px[(y >= lo) & (y <= hi)] if len(px) >= 8 else px


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='image_probe',
                                 description='composite zone and seam measurement')
    ap.add_argument('composite')
    ap.add_argument('--source', default='')
    ap.add_argument('--box', default='')
    ap.add_argument('--kps', default='')
    ns = ap.parse_args()
    print(json.dumps(image_probe_diff(
        ns.composite, ns.source or ns.composite,
        [int(v) for v in ns.box.split(',')] if ns.box else None,
        json.loads(ns.kps) if ns.kps else None), ensure_ascii=False, indent=1))
