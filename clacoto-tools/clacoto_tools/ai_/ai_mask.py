"""
Stitching mask: which area of the frame is ours, and which must remain the frame.

Search: stitching mask of the frame, which pixels are ours and which stay, occlusions out of the paste mask
Documentation: ai_mask

The face oval is not yet the answer to "where to put the patch". Across the face
lie hair strands, fingers approach the chin, a strap falls on the cheek: all
of this is closer to the viewer than the face, and the patch must go around them. A rectangle
erases them clean — and the frame becomes fake before the viewer manages
to look at the face itself.

Occlusions are sought not by semantics but by shape: a strand is a thin dark
structure on light (blackhat takes it under any overall shading, because it
measures a pixel against its own neighbourhood), a hair mass is simply much
darker than skin. Both signs are computed inside the oval, from the skin median of the frame
itself, so there are no "absolute unit" thresholds here.

The feather is in PIXELS, not fractions of the side: a face can be 100 px or 1000, and
the seam is visible to the eye by the absolute blur width.
"""
import argparse
import json

# Dark counts as an occlusion below this fraction of the oval skin median brightness.
AI_MASK_DARK = 0.62
# Thin dark structure threshold: how many blackhat sigmas to count as a strand.
AI_MASK_STRAND = 2.0
# The blackhat brush as a fraction of face height: a thinner strand — taken, a thicker braid — not.
AI_MASK_STRAND_K = 0.09
# What fraction of a dark piece must lie OUTSIDE the oval to count it
# as an occlusion, not a face feature: an eyebrow and lips wholly inside, a strand — not.
AI_MASK_OUTSIDE = 0.15
# Occlusions ate more than this fraction of the oval — the measurement failed (a shadow taken for
# hair); the mask rolls back to the pure oval, and the verdict says so.
AI_MASK_OCCLUDE_MAX = 0.55


def ai_mask_face(photo, contour, out='', feather=3.0, occlusion=True,
                 dark=AI_MASK_DARK, strand=AI_MASK_STRAND):
    """Frame face mask minus occlusions; {'out','box','cover','occluded','fallback'}.

    Search: mask of the face in the frame, face area minus occlusions, which pixels may change in the photo

    `contour` — a polygon from `ai_landmark_dense` (absolute coordinates).
    Inside it occlusions are sought (`occlusion`): thin dark structures
    (strands) and everything darker than `dark`×the skin median (hair mass, deep
    shadow under the chin). `feather` — edge blur radius in pixels.

    `cover` — the frame fraction under the mask, `occluded` — what fraction of the oval the
    occlusions took, `fallback` — true if the occlusions took more than
    AI_MASK_OCCLUDE_MAX of the oval and the mask rolled back to the pure oval: on a dark
    frame the skin median can drift, and then the face itself becomes an "occlusion".
    """
    import cv2
    import numpy as np
    from pathlib import Path
    img = cv2.imread(str(photo))
    if img is None:
        raise ValueError(f'frame not read: {photo}')
    h, w = img.shape[:2]
    poly = np.asarray([[int(round(x)), int(round(y))] for x, y in contour], np.int32)
    oval = np.zeros((h, w), np.uint8)
    cv2.fillPoly(oval, [poly], 255)
    inside = oval > 0
    if not inside.any():
        raise ValueError('contour empty: the mask has nothing to cover')
    m = oval.copy()
    occluded = 0.0
    fallback = False
    if occlusion:
        occ = ai_mask_occlusion(img, inside, dark=dark, strand=strand)
        occluded = float((occ & inside).sum()) / float(inside.sum())
        if occluded > AI_MASK_OCCLUDE_MAX:
            fallback = True   # the measurement drifted: the oval wholly "occluded" — do not trust
        else:
            m[occ] = 0
    if feather > 0:
        m = cv2.GaussianBlur(m, (0, 0), float(feather))
    x0, y0 = int(poly[:, 0].min()), int(poly[:, 1].min())
    x1, y1 = int(poly[:, 0].max()), int(poly[:, 1].max())
    box = [max(0, x0), max(0, y0), min(w, x1), min(h, y1)]
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(p), m)
    return {'out': str(out), 'box': box, 'cover': round(float(m.mean()) / 255, 4),
            'occluded': round(occluded, 3), 'fallback': fallback}


def ai_mask_occlusion(img, inside, dark=AI_MASK_DARK, strand=AI_MASK_STRAND):
    """Boolean map of frame occlusions: strands and dark mass inside the oval.

    Search: map of occlusions inside the oval, strands and dark mass on the face, where the face is covered

    `img` — a BGR frame, `inside` — a boolean map of the oval (what counts as face). Skin
    tone is taken as the brightness median inside the oval: strands and shadow are a minority
    of face pixels, they do not shift the median, while the mean they would.

    Dark inside the oval is not yet an occlusion: an eyebrow, an eyelash, a nostril and the lip
    line are dark too, and subtracting them means leaving foreign features in the patch.
    What distinguishes them is not brightness but CONNECTIVITY: a strand comes from the hairdo and stretches
    beyond the oval boundary, while an eyebrow lies wholly inside. So a dark piece
    counts as an occlusion only if a noticeable part of it is outside the oval
    (AI_MASK_OUTSIDE), and is dropped if it is wholly inside.
    """
    import cv2
    import numpy as np
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ys, _ = np.where(inside)
    face_h = max(8, int(ys.max() - ys.min()))
    skin = float(np.median(gray[inside]))
    k = max(3, int(face_h * AI_MASK_STRAND_K) | 1)   # odd brush side
    bh = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT,
                          cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    vals = bh[inside].astype('float32')
    thr = float(vals.mean() + strand * vals.std())
    raw = ((bh > max(6.0, thr)) | (gray < skin * dark)).astype('uint8')
    raw = (cv2.medianBlur(raw * 255, 3) > 0).astype('uint8')  # singles — noise
    n, lab, stats, _ = cv2.connectedComponentsWithStats(raw, connectivity=8)
    occ = np.zeros_like(raw, bool)
    for i in range(1, n):
        comp = lab == i
        in_n = int((comp & inside).sum())
        if not in_n:
            continue                      # does not touch the oval — not our business
        out_n = int(stats[i, cv2.CC_STAT_AREA]) - in_n
        if out_n >= max(8, AI_MASK_OUTSIDE * stats[i, cv2.CC_STAT_AREA]):
            occ |= comp                   # came from outside: a strand, a finger, a strap
    return cv2.dilate(occ.astype('uint8'), np.ones((3, 3), np.uint8)) > 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='ai_mask',
                                 description='frame face mask minus occlusions')
    ap.add_argument('photo')
    ap.add_argument('--out', required=True, help='mask png (grey)')
    ap.add_argument('--overlay', default='', help='frame with the mask over it — by eye')
    ap.add_argument('--feather', type=float, default=3.0, help='feather, PIXELS')
    ap.add_argument('--no-occlusion', action='store_true',
                    help='pure oval, without strand search')
    ap.add_argument('--dark', type=float, default=AI_MASK_DARK)
    ap.add_argument('--strand', type=float, default=AI_MASK_STRAND)
    ns = ap.parse_args()
    from clacoto_tools.ai_.ai_landmark import ai_landmark_dense
    lm = ai_landmark_dense(ns.photo)
    r = ai_mask_face(ns.photo, lm['contour'], ns.out, feather=ns.feather,
                     occlusion=not ns.no_occlusion, dark=ns.dark, strand=ns.strand)
    if ns.overlay:
        import cv2
        import numpy as np
        img = cv2.imread(ns.photo)
        m = cv2.imread(ns.out, cv2.IMREAD_GRAYSCALE).astype('float32') / 255
        tint = np.zeros_like(img, 'float32')
        tint[..., 2] = 255      # in red — what will be replaced
        cv2.imwrite(ns.overlay, (img * (1 - m[..., None] * 0.55) +
                                 tint * (m[..., None] * 0.55)).astype('uint8'))
        r['overlay'] = ns.overlay
    print(json.dumps(r, ensure_ascii=False))
