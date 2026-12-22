"""
Face points as data: five reference ones, box, ellipse — in one call.

Search: face points as data, five reference points and contour, face pose and zones in one call
Documentation: ai_face

The detector's five points (eyes, nose, mouth) were picked out of insightface three times
in these evenings by one-off scripts and carried as numbers into heredocs.
The module asks the frame for the face once and gives the data: `kps`/`bbox` for
measurements and the mask, an ellipse by the same — without copying the inner geometry
of ai_face_paste into every script.

The model is the same as on the farm (antelopev2 via ai_face._face_app): the points
of measurements and the points of generation are the same eyes.
"""
import argparse
import json

AI_LANDMARK_DET = (320, 320)   # detailed detection: at 640 large faces fragment
# Forehead above the dense points: the upper boundary of the 106-point grid runs along the eyebrows,
# the model does not mark hair. The fraction of face height (eyebrows→chin)
# by which the oval is grown upward.
AI_LANDMARK_FOREHEAD = 0.45


def ai_landmark(path, anchor='', det_size=AI_LANDMARK_DET):
    """{'kps','bbox'} of the frame's own face; with `anchor` — the nearest to the anchor.

    Search: five face points and the box, landmarks of the face in a frame, eyes nose mouth corners coordinates

    The keys are the same names ai_face_paste/ai_look_fit read: kps — five
    points [[x,y]×5] in absolute frame coordinates, bbox — the face box.
    """
    from clacoto_tools.ai_.ai_face import _face_app
    import cv2
    cv2, app = _face_app('antelopev2', tuple(det_size))
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f'frame not read: {path}')
    faces = app.get(img)
    if not faces:
        raise ValueError(f'face not found: {path}')
    if anchor:
        from clacoto_tools.ai_.ai_face import _anchor_embedding
        emb = _anchor_embedding(anchor, cv2, app)
        f = (max(faces, key=lambda x: float(x.normed_embedding @ emb))
             if emb is not None else None) or max(
            faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
    else:
        f = max(faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
    return {'kps': [[round(float(a), 1), round(float(b), 1)] for a, b in f.kps],
            'bbox': [int(v) for v in f.bbox]}


def ai_landmark_dense(path, anchor='', det_size=AI_LANDMARK_DET):
    """{'kps','bbox','points','contour','pose'} — 106 face points and its contour.

    Search: 106 face points and contour, dense face mesh of a frame, face contour and pose points

    Five points say only where the eyes and mouth are: from them the oval has to be
    guessed by fractions, and it cuts the face at the cheekbones or drags background (round measurement:
    ellipse by kps 0.305 against rectangle 0.689 — both wrong, just
    differently). antelopev2's pack contains 2d106det, and the face can outline itself:
    `points` — 106 points, `contour` — their convex hull,
    grown upward for the forehead (the grid ends at the eyebrows), `pose` — head angles
    (yaw/pitch/roll) from the model itself, without computing by kps.

    The contour is a polygon of absolute frame coordinates: it also goes into the stitching
    mask (`ai_face_mask`), so measurement and stitching cover one area.
    """
    import numpy as np
    from clacoto_tools.ai_.ai_face import _face_app, _anchor_embedding
    cv2, app = _face_app('antelopev2', tuple(det_size))
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f'frame not read: {path}')
    faces = app.get(img)
    if not faces:
        raise ValueError(f'face not found: {path}')
    emb = _anchor_embedding(anchor, cv2, app) if anchor else None
    f = (max(faces, key=lambda x: float(x.normed_embedding @ emb)) if emb is not None
         else max(faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1])))
    pts = np.asarray(f.get('landmark_2d_106'), 'float32')
    if pts is None or not len(pts):
        raise ValueError(f'no 2d106det in the pack — there will be no dense points: {path}')
    return {'kps': [[round(float(a), 1), round(float(b), 1)] for a, b in f.kps],
            'bbox': [int(v) for v in f.bbox],
            'points': [[round(float(a), 1), round(float(b), 1)] for a, b in pts],
            'contour': _landmark_contour(pts),
            'pose': [round(float(v), 1) for v in f.get('pose', [0, 0, 0])]}


def ai_landmark_pose(kps, bbox):
    """Pose by five points: (tilt°, turn, lift).

    Search: head pose tilt turn lift, angles of the head from points, is the face turned or tilted

    Tilt — the eye line angle; turn — how far the nose moved from the eye middle (in
    profile the line compresses, the nose crawls to the edge); lift — where the eye line stands in
    the face box. The same three numbers by which `ai_look_anchor` picks a patch
    for the frame pose, and by which the dataset score counts angle coverage.

    ⚠⚠ **Turn is measured ACROSS THE FACE AXIS, not by the screen.** The previous
    edition took the nose shift along the screen horizontal and divided by the screen
    WIDTH of the eye line — and both quantities broke from head tilt. A head tilted
    sideways at zero turn gave `yaw` up to 4.9: the eye line stands
    almost vertical, its width degenerates to zero, and the nose moves aside simply
    because the face is turned in the frame plane.

    The price was exacted: 45% of eight persons' shots changed pose class,
    among frames with tilt from 12° — 72%, and a frontal portrait with the head on
    the shoulder counted as a deep profile. On this stood material selection by
    sides and the "profile −15%" threshold discount.

    The fix is removing a term equal to zero at zero tilt: at tilt
    up to 3° the divergence from the old formula is no higher than 0.034, that is, the callers'
    thresholds (0.15 and 0.45) keep their former meaning. Along the way the very
    "degeneration into profile" disappears: the |turn| ceiling falls from 4.93 to 1.34.
    """
    import math
    (lx, ly), (rx, ry) = kps[0][:2], kps[1][:2]
    angle = math.atan2(float(ry - ly), float(rx - lx))
    ex, ey = (lx + rx) / 2, (ly + ry) / 2
    # across the face axis — the projection of the nose shift onto the eye line itself; the line length
    # is taken real (the hypotenuse), not its shadow on the horizontal
    across = (float(kps[2][0]) - ex) * math.cos(angle) + (float(kps[2][1]) - ey) * math.sin(angle)
    yaw = across / max(1.0, math.hypot(float(rx - lx), float(ry - ly)))
    pitch = (float(ly + ry) / 2 - float(bbox[1])) / max(1.0, float(bbox[3] - bbox[1]))
    return round(math.degrees(angle), 1), round(yaw, 3), round(pitch, 3)


# Face zones in its OWN coordinate system: origin — the eye middle, x axis
# along the eye line toward the visible half, y axis perpendicular down, toward
# the mouth. Numbers: (x in fractions of the interocular distance, y in fractions of "eyes→mouth", window
# radius in fractions of interocular). In fractions, not pixels — so the zone depends
# neither on face size nor on head tilt.
# ⚠ The chin is deliberately ABSENT here. The vertical measure is "eyes→mouth", and it
# compresses when the head is raised: on a selfie with a lifted chin the measurement gives
# 0.96 interocular against 1.13 for a straight frame, and the zone drifts onto the jaw.
# Below the mouth there are no five points, nothing to prop the guess — checked by drawing on
# two faces. Four zones are more honest than five, one of which lies.
AI_LANDMARK_ZONES = {
    'cheek': (0.45, 0.55, 0.22),        # clean skin: neither eyebrows, nor lips, nor nostril
    'forehead': (0.00, -0.75, 0.26),
    'nasolabial': (0.28, 0.72, 0.13),   # the fold from the nose wing to the mouth corner
    'eye_corner': (1.00, 0.10, 0.15),   # "crow's feet" OUTSIDE the eye
}


def ai_landmark_zones(kps, bbox=None):
    """Windows of anatomical face zones: cheek, forehead, nasolabial, eye corner.

    Search: windows of face zones, cheek forehead nasolabial regions, where is the nasolabial fold on the face

    Answers "where on this face to measure skin" — and answers so that
    the answer survives head tilt. Returns `{zone: [x0, y0, x1, y1]}` in
    absolute frame coordinates; keys — `AI_LANDMARK_ZONES`.

    Pure geometry by five points: a caller who already has `kps`
    (`ai_face_centroid`, `ai_landmark`, `ai_face_crop`) does not pay for a second
    detector pass. `bbox` is not needed for the computation and is accepted only for
    uniformity with `ai_landmark_pose`/`ai_landmark_ellipse`.

    ⚠⚠ **Fractions of the face BOX are unfit for this, though tempting.**
    The box does not rotate its axes, and on a tilted head the point "0.25 width,
    0.62 height" drifts from cheek to eye — eyelashes go into the texture measurement,
    the white of the eye into the colour reference. The skew comes out systematic, not noise: selfies
    almost always have tilt, generations almost always straight, and an eyelash
    is compared with a cheek. Here the axes are built by the eye line, so the zone tracks
    the tilt itself.

    ⚠ The side taken is the VISIBLE one — whose eye is farther from the nose. In profile the far
    cheek goes beyond the face edge, and a window on it would catch background.

    ⚠ Five points in a deep profile converge, and the interocular distance there
    degenerates — the windows come out small and unreliable. Sign: `yaw` from
    `ai_landmark_pose` greater than 0.45.
    """
    (lx, ly), (rx, ry) = [float(v) for v in kps[0][:2]], [float(v) for v in kps[1][:2]]
    nx, ny = (float(v) for v in kps[2][:2])
    lm, rm = [float(v) for v in kps[3][:2]], [float(v) for v in kps[4][:2]]
    ex, ey = (lx + rx) / 2, (ly + ry) / 2
    mx, my = (lm[0] + rm[0]) / 2, (lm[1] + rm[1]) / 2
    span = max(1.0, ((rx - lx) ** 2 + (ry - ly) ** 2) ** 0.5)
    # x axis — along the eye line, NOSE OUTWARD: toward the eye farther from the nose
    sign = 1.0 if abs(lx - nx) >= abs(rx - nx) else -1.0
    ux, uy = sign * (lx - rx) / span, sign * (ly - ry) / span
    # y axis — perpendicular to it, turned toward the mouth
    px, py = -uy, ux
    if px * (mx - ex) + py * (my - ey) < 0:
        px, py = uy, -ux
    drop = max(1.0, ((mx - ex) ** 2 + (my - ey) ** 2) ** 0.5)
    out = {}
    for name, (ax, ay, ar) in AI_LANDMARK_ZONES.items():
        cx = ex + ux * ax * span + px * ay * drop
        cy = ey + uy * ax * span + py * ay * drop
        r = max(4, int(ar * span))
        out[name] = [max(0, int(cx - r)), max(0, int(cy - r)),
                     int(cx + r), int(cy + r)]
    return out


def ai_landmark_ellipse(bbox, kps, mode='face'):
    """Ellipse box by kps: the same oval the mask cuts in ai_face_paste.

    Search: ellipse box around the face, the oval the paste mask cuts, face ellipse from landmarks

    The geometry is hidden inside ai_face_paste; here it is out by the same number —
    sheets and measurements cover exactly the area later stitched. `mode`:
    'face' — oval by points (cheekbones-chin-forehead), 'face_hair'/'head_neck'
    — widen by AI_FACE_MODES (hair/neck inside).
    """
    from clacoto_tools.ai_.ai_face import AI_FACE_MODES
    k = [(float(a), float(b)) for a, b in kps]
    x0, y0, x1, y1 = [int(v) for v in bbox]
    if mode == 'face':
        ex0 = min(k[0][0], k[2][0], k[3][0]) - abs(k[1][0] - k[0][0]) * 0.4
        ex1 = max(k[1][0], k[2][0]) + abs(k[1][0] - k[0][0]) * 0.4
        ey = min(k[0][1], k[1][1]) - (k[4][1] - k[0][1]) * 0.35
        eyb = k[4][1] + (k[4][1] - (k[0][1] + k[1][1]) / 2) * 0.15
        return [int(max(0, ex0)), int(max(0, ey)), int(ex1), int(eyb)]
    fw, fh = x1 - x0, y1 - y0
    dt, db, ds = AI_FACE_MODES[mode]
    return [x0 - int(fw * ds), y0 - int(fh * dt), x1 + int(fw * ds),
            y1 + int(fh * db)]


def _landmark_contour(pts):
    """Convex hull of 106 points, grown upward for the forehead; a list of [x,y].

    The index semantics of 2d106 are not promised and change between packs, so
    the contour is taken as the hull over ALL points: the outer points of the grid are the face
    oval, whatever the order. The grid ends at the eyebrows — the upper points
    of the hull are raised by AI_LANDMARK_FOREHEAD of face height, the more the
    higher the point stands (the chin stays in place): an oval with a forehead results,
    not a box with hair.
    """
    import cv2
    import numpy as np
    hull = cv2.convexHull(np.asarray(pts, 'float32')).reshape(-1, 2)
    top, bottom = float(hull[:, 1].min()), float(hull[:, 1].max())
    mid = (top + bottom) / 2
    up = (bottom - top) * AI_LANDMARK_FOREHEAD
    out = []
    for x, y in hull:
        # raise fraction: 0 at the face middle and below, 1 at the very top point
        k = max(0.0, (mid - float(y)) / max(1.0, mid - top))
        out.append([round(float(x), 1), round(float(y) - up * k, 1)])
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='ai_landmark',
                                 description='frame face points/box/ellipse')
    ap.add_argument('path')
    ap.add_argument('--anchor', default='')
    ap.add_argument('--det', default='320,320')
    ap.add_argument('--dense', action='store_true',
                    help='106 points, face contour and head angles')
    ns = ap.parse_args()
    dx, dy = (int(v) for v in ns.det.split(','))
    fn = ai_landmark_dense if ns.dense else ai_landmark
    print(json.dumps(fn(ns.path, anchor=ns.anchor, det_size=(dx, dy)),
                     ensure_ascii=False))
