"""
Frame face: embedding and matching, patch pattern and reverse stitching.

Search: face in a frame embedding and matching, compare a face to an anchor, crop and stitch a face patch
Documentation: ai_face

A person batch is fit only if all frames are about one face. Fifty frames cannot be
matched by eye, hence the metric: cosine of the frame face embedding against
the anchor face embedding. The model is the same as on the farm (antelopev2) — the check
and generation look with the same eyes; it downloads itself into root (~/.insightface).

A frame may have several faces (a showcase, a crowd): the one nearest
to the anchor is taken — the frame is about her, even if she is not alone in it.

No face found at all — 0.0: a faceless frame does not pass the threshold silently, scenes
with face_on=false require exactly this.

The second window — a foreign ready photo and OUR face: `ai_face_crop` cuts from
the frame a patch around the face (the mode decides what enters: face only, with hair
or head with neck), the farm generates only the patch (appetite times smaller than a whole
frame), `ai_face_paste` stitches the ready patch back with a rounded feather:
beyond the pattern boundaries the frame remains byte-for-byte the original.
"""
import argparse
import json
from pathlib import Path

# The same face model as stands on the farm — matching and generation look
# with the same eyes. The name is overridden by the call, as everywhere in `ai/`.
AI_FACE_MODEL = 'antelopev2'

# Pattern modes: how much to widen the face box from the sides (box fraction):
# (top — up for hair, bottom — down for neck, sides).
AI_FACE_MODES = {
    'face': (0.35, 0.15, 0.25),   # face only: chin-eyebrows + a bit
    'face_hair': (0.9, 0.25, 0.5),  # the hairdo will become ours too
    'head_neck': (0.5, 0.9, 0.45),  # whole head + neck
}
AI_FACE_FEATHER = 0.08   # stitching feather radius as a fraction of the pattern's smaller side
AI_FACE_DET = (640, 640)  # default detection size; extreme pose/small
                          # face is caught at a smaller det_size — another call calls

_apps = {}       # name -> (cv2, FaceAnalysis): the heavy stack loads lazily, once
_anchor_cache = {}


def ai_face_score(path, anchor_path, name=AI_FACE_MODEL, det_size=AI_FACE_DET):
    """Cosine of the frame face against the anchor; 0.0 if no face found anywhere.

    Search: how much this face matches the anchor, face similarity cosine of two photos, is this the same person in the frame

    Several faces in the frame — the maximum over normalized embeddings is computed.
    Extreme pose/small face — call with the same `det_size` you cropped with.
    `anchor_path` — an anchor file or a ready embedding (a list of numbers from
    `ai_face_centroid`): the batch centroid judges truer than one frame.
    """
    import numpy as np
    cv2, app = _face_app(name, det_size, modules=('detection', 'recognition'))
    faces = app.get(cv2.imread(str(path)))
    if not faces:
        return 0.0
    if isinstance(anchor_path, (list, tuple)):
        anchor = np.asarray(anchor_path, 'float32')
    else:
        anchor = _anchor_embedding(anchor_path, cv2, app)
    if anchor is None:
        return 0.0
    return round(max(float(f.normed_embedding @ anchor) for f in faces), 3)


def ai_face_centroid(paths, name=AI_FACE_MODEL, det_size=AI_FACE_DET):
    """Batch embedding centroid; {'embedding','n','coherence'}.

    Search: average face embedding of a batch, centroid embedding and coherence, one face vector from many photos

    One anchor is a poor judge: its cosine carries not only "is this the woman",
    but also the pose, light and quality of the anchor itself. The batch centroid is free
    of pose, and next to it there is a ceiling — `coherence`, the median cosine of the
    patches themselves to it: no result jumps above it, because REAL photographs
    of this person give as much (measurement on one persona: 0.78 over 79
    patches, while a foreign frame face gives −0.14 — that is the whole scale).

    Computing anew each time is expensive (a face is detected in every file), so
    the caller usually computes the centroid once per person and carries it.

    `faces` — line by line per file: box, five points, detector confidence,
    the embedding itself and the cosine TO THE CENTROID. It is computed in the same pass: the dataset score needs
    both, and a second detection of a hundred files costs minutes for nothing.
    """
    import numpy as np
    # detection and embedding only: points, pose and gender-age are not needed by the centroid,
    # and on a batch of two hundred patches their run is almost all the time
    cv2, app = _face_app(name, det_size, modules=('detection', 'recognition'))
    embs, rows = [], []
    for p in map(Path, paths):
        img = cv2.imread(str(p))
        if img is None:
            continue
        faces = app.get(img)
        if not faces:
            continue
        f = max(faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
        embs.append(f.normed_embedding)
        rows.append({'file': p.name, 'bbox': [int(v) for v in f.bbox],
                     'emb': [round(float(v), 5) for v in f.normed_embedding],
                     'kps': [[round(float(a), 1), round(float(b), 1)] for a, b in f.kps],
                     'det': round(float(f.det_score), 3), 'faces': len(faces),
                     'size': [int(img.shape[1]), int(img.shape[0])]})
    if not embs:
        raise ValueError('no face found on any batch file')
    c = np.mean(embs, axis=0)
    c = c / np.linalg.norm(c)
    for row, e in zip(rows, embs):
        row['cos'] = round(float(e @ c), 3)
    return {'embedding': [round(float(v), 6) for v in c], 'n': len(embs),
            'coherence': round(float(np.median([e @ c for e in embs])), 3),
            'faces': rows}


def ai_face_crop(path, out, mode='face', det_size=AI_FACE_DET, anchor=''):
    """Crop the face from the frame into a patch file; return {'box','mode','out'}.

    Search: crop the face out of a frame, save a face patch file, cut the face from the photo

    Several faces — with an anchor the nearest to it is taken (the frame is about her, even
    if she is not alone: a foreign face nearby must not ride into the patch),
    without an anchor — the largest. The face box is widened by mode `mode`
    (an AI_FACE_MODES key) and trimmed at the frame edges; the patch is exactly
    these pixels, without resize: the generator pays only for them.

    An extreme pose or small face is not caught at any det_size: at a large one
    the detector fragments the face into unserious pixels and does not take it — the caller
    passes a smaller `det_size`.
    """
    cv2, app = _face_app(AI_FACE_MODEL, det_size,
                        modules=('detection', 'recognition'))
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f'frame not read: {path}')
    faces = app.get(img)
    if not faces:
        raise ValueError(f'face not found: {path}')
    emb = _anchor_embedding(anchor, cv2, app) if anchor and len(faces) > 1 else None
    if emb is not None:
        f = max(faces, key=lambda x: float(x.normed_embedding @ emb))
    else:
        f = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
    x0, y0, x1, y1 = (int(v) for v in f.bbox)
    dt, db, ds = AI_FACE_MODES[mode]
    fw, fh = x1 - x0, y1 - y0
    h, w = img.shape[:2]
    box = (max(0, x0 - int(fw * ds)), max(0, y0 - int(fh * dt)),
           min(w, x1 + int(fw * ds)), min(h, y1 + int(fh * db)))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img[box[1]:box[3], box[0]:box[2]])
    # 'face' — the box of the face ITSELF, before mode widening and before trimming at
    # the frame edges. It cannot be restored from 'box': for a face near the edge the widening
    # is cut, and reverse computation by AI_FACE_MODES gives a wrong width.
    return {'box': list(box), 'mode': mode, 'out': str(out),
            'face': [x0, y0, x1, y1],
            'kps': [[round(float(a), 1), round(float(b), 1)] for a, b in f.kps]}


AI_FACE_VIEW_WIDTH = 900   # show width: enough for pores to be visible to the eye


def ai_face_view(path, out, width=AI_FACE_VIEW_WIDTH, mode='face_hair',
                 det_size=AI_FACE_DET, anchor=''):
    """Crop the face AND BRING TO SHOW width — to look by eye.

    Search: face crop scaled to show width, look at the face by eye, preview of a cropped face

    Separate from `ai_face_crop` on purpose: that one's contract is "exactly these pixels,
    without resize — the generator pays only for them", and adding resize there
    means breaking it. Here the goal is opposite: a human needs the same
    size on screen whatever the source, otherwise two frames are compared
    not by skin but by scale.

    Returns `{'out', 'box', 'face_px', 'scale', 'small'}`. `face_px` —
    the face box width IN THE SOURCE: by it one sees what is even talked about — a face
    of 200 px stretched to 900 will show interpolation, not pores. Such
    a case is marked `small`.

    ⚠ Judging TEXTURE by this picture is impossible if `small`: stretching
    draws its own. The texture measurement takes pixels as is (`image_grain_measure`),
    while showing is the eye's business.
    """
    import cv2
    got = ai_face_crop(path, out, mode=mode, det_size=det_size, anchor=anchor)
    fx0, _, fx1, _ = got['face']
    face_px = int(fx1 - fx0)
    img = cv2.imread(str(out))
    if img is None:
        raise ValueError(f'pattern not read: {out}')
    k = float(width) / max(1, img.shape[1])
    if abs(k - 1.0) > 0.01:
        img = cv2.resize(img, None, fx=k, fy=k,
                         interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
        cv2.imwrite(str(out), img)
    return {'out': str(out), 'box': got['box'], 'face_px': face_px,
            'scale': round(k, 3), 'small': bool(k > 1.0)}


def ai_face_paste(base, patch, out, box, feather=AI_FACE_FEATHER, kps=None,
                  hf=0, mask=''):
    """Stitch the patch into the frame with a feather by face shape; return {'out','box'}.

    Search: stitch the face patch into the frame, paste with feather by face shape, put the face back into the photo

    `mask` — a ready grey frame mask (`ai_mask_face`: contour by 106 points
    minus strands and fingers over the face). It already has a feather in pixels, so
    `feather` is not applied to it, and no one guesses the shape by fractions. This is
    the main path; the branches below are for calls without a mask.

    Without `mask`: an ellipse by the detector's five points (cheekbones, chin, forehead), not
    the pattern rectangle: outside the ellipse the frame is untouched at all (hairdo and background
    remain original), the feather edge is blurred by feather*minus-side.
    Stitching via a Laplacian pyramid (3 levels): the colour stretch goes over
    the whole feather, not one edge — the seam jump is measured by ai_look_integrity.
    `hf` > 0 — frequency stitching: `hf` finest pyramid levels take
    the frame texture (pores, eyelashes, grain — byte for byte original), from the patch
    only low-frequency geometry remains; hf=0 — the patch at all levels,
    as before. For a foreign frame hf by measurements harms (measurement 2026-09-14: 0.537
    against 0.363 at hf=1): a foreign face's fine texture is foreign too. Without
    `kps` (absolute coordinates of the pattern's eyes/mouth) — a rounded rectangle
    by the box.
    """
    import cv2
    import numpy as np
    base_img = cv2.imread(str(base))
    if base_img is None:
        raise ValueError(f'frame not read: {base}')
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    ph = cv2.resize(cv2.imread(str(patch)), (bw, bh),
                    interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
    roi = base_img[y0:y1, x0:x1].astype(np.float32)
    m = np.zeros((bh, bw), np.float32)
    if mask:
        mm = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE)
        if mm is None:
            raise ValueError(f'mask not read: {mask}')
        # frame mask — cut by the box; a mask the size of the patch — as is
        if mm.shape[:2] == base_img.shape[:2]:
            mm = mm[y0:y1, x0:x1]
        m = cv2.resize(mm, (bw, bh)).astype(np.float32) / 255
    elif kps is not None:
        k = np.asarray(kps, np.float32) - np.float32([x0, y0])
        ey, my = (k[0][1] + k[1][1]) / 2, (k[3][1] + k[4][1]) / 2   # eyes, mouth
        top, bot = ey - (my - ey) * 0.8, my + (my - ey) * 1.15      # forehead, chin
        cv2.ellipse(m, (int((k[0][0] + k[1][0]) / 2), int((top + bot) / 2)),
                    (int(abs(k[1][0] - k[0][0]) * 1.15), int((bot - top) / 2)),
                    0, 0, 360, 1.0, -1)
    else:
        r = min(bw, bh) // 4
        cv2.rectangle(m, (r, 0), (bw - 1 - r, bh - 1), 1.0, -1)
        cv2.rectangle(m, (0, r), (bw - 1, bh - 1 - r), 1.0, -1)
        for cx, cy in ((r, r), (bw - 1 - r, r),
                       (r, bh - 1 - r), (bw - 1 - r, bh - 1 - r)):
            cv2.circle(m, (int(cx), int(cy)), r, 1.0, -1)
    if not mask:   # a ready mask comes with a feather in pixels — do not blur
        m = cv2.GaussianBlur(m, (0, 0), max(1.0, min(bw, bh) * feather))
    gb, gp, gm, lb = [roi], [ph], [m], []

    def fit(x, shape):
        # odd side: pyrUp returns one pixel more — cut by the fine level
        return x[:shape[0], :shape[1]] if x.shape[:2] != tuple(shape) else x

    for _ in range(3):
        b, p = cv2.pyrDown(gb[-1]), cv2.pyrDown(gp[-1])
        lb.append((gb[-1] - fit(cv2.pyrUp(b), gb[-1].shape),
                   gp[-1] - fit(cv2.pyrUp(p), gp[-1].shape)))
        gb.append(b)
        gp.append(p)
        gm.append(cv2.pyrDown(gm[-1]))
    lb.append((gb[-1], gp[-1]))
    r = lb[-1][1] * gm[-1][..., None] + lb[-1][0] * (1 - gm[-1][..., None])
    for lvl in range(len(lb) - 2, -1, -1):
        bb, pp = lb[lvl]
        # hf finest levels — without a mask: their residue is given by the frame itself (HF);
        # the patch reaches only the coarse levels (LF — geometry and colour).
        g = np.zeros_like(gm[lvl][..., None]) if lvl < hf else gm[lvl][..., None]
        r = fit(cv2.pyrUp(r), bb.shape) + pp * g + bb * (1 - g)
    # CLIP is mandatory: the Laplacian pyramid gives an overshoot beyond bounds on a sharp
    # drop (light skin against dark hair), and assigning float32 into
    # a numpy uint8 array wraps modulo — 260 becomes 4. On the face
    # contour this looked like a clean blue rim: R and G went to zero, B remained
    # (measurement istockphoto-653141840).
    base_img[y0:y1, x0:x1] = np.clip(r, 0, 255).astype(base_img.dtype)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), base_img)
    return {'out': str(out), 'box': [x0, y0, x1, y1]}


def _face_app(name, det=AI_FACE_DET, modules=None):
    """FaceAnalysis by (name, det_size, composition): the model is heavy, loads once.

    `modules` — which pack models to raise (insightface `allowed_modules`).
    By default the whole pack: detection, 2d106 and 3d68 points, gender-age, embedding —
    five runs per frame. For one who needs only the cosine, four of them are extra,
    and on a batch of two hundred patches this is minutes (`ai_face_centroid`).
    """
    key = (name, tuple(det), tuple(modules) if modules else None)
    if key not in _apps:
        import cv2  # vision half: the heavy stack only on demand
        from insightface.app import FaceAnalysis
        app = FaceAnalysis(name=name, root=str(Path.home() / '.insightface'),
                           allowed_modules=list(modules) if modules else None)
        app.prepare(ctx_id=-1, det_size=tuple(det))
        _apps[key] = (cv2, app)
    return _apps[key]


def _anchor_embedding(anchor_path, cv2, app):
    """The anchor embedding is computed once per path — the batch is the same one."""
    key = str(anchor_path)
    if key not in _anchor_cache:
        faces = app.get(cv2.imread(key))
        _anchor_cache[key] = faces[0].normed_embedding if faces else None
    return _anchor_cache[key]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Match a frame against the anchor; crop a face patch / stitch a ready one.')
    parser.add_argument('command', choices=['score', 'check', 'crop', 'paste'])
    parser.add_argument('path', help='file (score/check/crop/paste base)')
    parser.add_argument('patch', nargs='?', default='', help='paste: patch file')
    parser.add_argument('--anchor', default='',
                        help='anchor face for score/check/crop (the frame face — nearest to it)')
    parser.add_argument('--min', type=float, default=0.5,
                        help='cosine threshold for pass (check)')
    parser.add_argument('--out', default='', help='where: score file, check does not touch')
    parser.add_argument('--mode', default='face', choices=list(AI_FACE_MODES),
                        help='crop: what enters the pattern')
    parser.add_argument('--det', default='',
                        help='detection "W,H" (e.g. 320,320) for score/check/crop; '
                             'default AI_FACE_DET')
    parser.add_argument('--box', default='', help='paste: "x0,y0,x1,y1" from crop')
    parser.add_argument('--hf', type=int, default=0,
                        help='paste: how many fine pyramid levels take the frame '
                             'texture (frequency stitching LF(patch)+HF(frame); 0 — none)')
    parser.add_argument('--mask', default='',
                        help='paste: ready grey mask (ai_mask): face contour '
                             'minus strands and fingers over it')
    ns = parser.parse_args()
    det = tuple(int(v) for v in ns.det.split(',')) if ns.det else AI_FACE_DET
    try:
        if ns.command == 'score':
            print(ai_face_score(ns.path, ns.anchor, det_size=det))
        elif ns.command == 'check':
            d = Path(ns.path)
            man = d / 'manifest.json'
            rows = json.loads(man.read_text())
            for r in rows:
                # patch manifest: measure the patch; frame one — the frame itself
                target = d / r.get('patch', r['file'])
                try:
                    r['score'] = ai_face_score(target, ns.anchor, det_size=det)
                    r['pass'] = r['score'] >= ns.min
                except Exception as e:
                    r['score'] = None
                    print(f'skipped {target.name}: {e}')
                    continue
                print(f"{target.name} {r.get('scene', '')} {r['score']} "
                      f"{'ok' if r['pass'] else 'REJECT'}".rstrip())
            man.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + '\n')
        elif ns.command == 'crop':
            if not ns.out:
                raise SystemExit('crop requires --out (patch file or directory)')
            if Path(ns.path).is_dir():
                # batch: all directory frames into patches, lines — into out/manifest.json
                d, od = Path(ns.path), Path(ns.out)
                od.mkdir(parents=True, exist_ok=True)
                mp = od / 'manifest.json'
                man = json.loads(mp.read_text()) if mp.exists() else []
                done = {r['file'] for r in man}
                for src in sorted(p for p in d.iterdir()
                                  if p.suffix.lower() in ('.jpg', '.jpeg', '.png')
                                  and p.stem != 'manifest'):
                    if src.name in done:
                        continue
                    try:
                        r = ai_face_crop(src, od / (src.stem + '.png'), mode=ns.mode,
                                         det_size=det, anchor=ns.anchor)
                    except ValueError as e:
                        print(f'skipped {src.name}: {e}')
                        continue
                    r['patch'] = Path(r.pop('out')).name
                    r['file'] = src.name
                    man.append(r)
                    print(src.name, r['box'])
                mp.write_text(json.dumps(man, ensure_ascii=False, indent=1) + '\n')
            else:
                r = ai_face_crop(ns.path, ns.out, mode=ns.mode, det_size=det,
                                 anchor=ns.anchor)
                print(json.dumps(r, ensure_ascii=False))
        else:
            if not (ns.patch and ns.out and ns.box):
                raise SystemExit('paste requires a patch, --out and --box from crop')
            r = ai_face_paste(ns.path, ns.patch, ns.out,
                              [int(v) for v in ns.box.split(',')], hf=ns.hf,
                              mask=ns.mask)
            print(json.dumps(r, ensure_ascii=False))
    except (ValueError, KeyError, FileNotFoundError) as err:
        raise SystemExit(f'error: {err}')
