"""
Frame measurements for a self-confident patch: skin, hair, light, sharpness, extras.

Search: frame measurements for a confident patch, skin hair light sharpness of the photo, pull the patch to the original look

The face was stretched — complaints about the frame are accepted by numbers, not eyes: skin not
the same, hair not the colour, shoulder cut, face soapy. To fix it ourselves,
we first ask the frame (probe): what skin tone the original has, what colour and
hair fraction in the pattern, what light, what sharpness. The graph prompt is assembled from
the measurements (prompt) — the model draws what is in the frame, not what it fancied.
After generation the patch is pulled to the measurements: colour (fit), sharpness (sharpen).
Composite integrity after stitching is integrity: outside the pattern the frame must
be byte-for-byte the original, and a seam jump — by the feather, not by the shoulder.

The heavy stack (cv2/numpy/PIL, vision model) — lazily inside functions.
"""

# The nearest tone is picked by these references — the names go into the graph prompt.
AI_LOOK_HAIR_COLORS = {
    'black': (24, 22, 24), 'dark brown': (62, 42, 34), 'brown': (112, 76, 54),
    'light brown': (152, 112, 76), 'blond': (206, 172, 124),
    'red': (156, 68, 46), 'auburn': (122, 58, 44), 'grey': (148, 144, 140),
}
AI_LOOK_HAIR_COVER = 0.2   # fraction of strip pixels resembling hair — to speak of the hairdo
# What the anchor face must not have: fingers at the chin climb into the patch together
# with the face — the anchor is taken without them.
AI_LOOK_ANCHOR_HANDS = ('hand', 'finger', 'nail')
# Pose mismatch scales: tilt ° / turn (nose shift) / lift (eyes in the box).
AI_LOOK_POSE = (30.0, 0.5, 0.5)
# Hybrid anchor rank: cosine fraction to the frame face / to the dataset centroid
# (a single cosine to the source picks a defective patch on frame asymmetry).
AI_LOOK_RANK = (0.7, 0.3)
# Channel affine multiplier corridor: on a flat patch std_gen≈0 does not wreck noise.
# Low 0.68, not 0.8: on a texture-dense patch the actual std_s/std_gen
# is 0.47–0.60 (the face core is denser than the body strip), clip 0.8 choked the supply and left
# foreign skin structure (measurement 2026-09-15: 0.711 against 0.695).
AI_LOOK_FIT_CLIP = (0.68, 1.25)
# Fit weight map smoothing: fraction of the patch's larger side (sigma).
AI_LOOK_FIT_BLUR = 0.02


def ai_look_probe(photo, box):
    """Take measurements from the original pattern: skin, hair, light, sharpness.

    Search: measure skin hair light sharpness, take measurements from the source photo, what does the original frame look like numerically

    `photo` — a file, `box` — the pattern [x0,y0,x1,y1] from ai_face_crop. Skin —
    the core tone (pattern centre: nose/cheeks), but not over all pixels, rather over
    the interquartile brightness range (25–75%): shadow, nose highlight and lipstick
    do not enter the true subcutaneous tone; hair — the same range over
    strip pixels above the eyebrows not resembling skin (few such — hair=None,
    we do not drag the hairdo into the prompt), light — the pattern brightness mode, sharpness —
    the Laplacian variance of the grey pattern (the reference to which the patch
    is later brought).
    """
    import cv2
    import numpy as np
    x0, y0, x1, y1 = (int(v) for v in box)
    img = cv2.imread(str(photo))
    if img is None:
        raise ValueError(f'frame not read: {photo}')
    crop = img[y0:y1, x0:x1]
    h, w = crop.shape[:2]
    core = _look_core(crop[int(h * 0.3):int(h * 0.85),
                            int(w * 0.25):int(w * 0.75)].reshape(-1, 3)
                      .astype('float32'))
    band = crop[0:int(h * 0.35), :].reshape(-1, 3).astype('float32')
    skin = np.median(core, axis=0)
    far = np.linalg.norm(band - skin, axis=1)
    hair_px = _look_core(band[far > 60]) if (far > 60).any() else band[:0]
    cover = float((far > 60).mean())
    hair = ([round(float(v), 1) for v in np.median(hair_px, axis=0)[::-1]]
            if cover >= AI_LOOK_HAIR_COVER and len(hair_px) else None)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return {'skin': [round(float(v), 1) for v in skin[::-1]],
            'skin_std': [round(float(v), 1) for v in core.std(0)[::-1]],
            'hair': hair, 'hair_cover': round(cover, 2),
            'light': float(np.median(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY))),
            'sharp': round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)}


def ai_look_prompt(probe):
    """Assemble a prompt from measurements: hairdo, light — as they are in the frame.

    Search: prompt assembled from measurements, describe the hair and light as in the frame, build a prompt matching the photo

    The person trigger is put by the caller on top; here — only the supplementing tail,
    entirely from probe numbers. Silent when there is nothing to measure.
    """
    bits = ['face close-up']
    if probe.get('hair'):
        name = _look_color_name(probe['hair'])
        long_ = probe.get('hair_cover', 0) >= 0.5
        bits.append(('long ' if long_ else '') + name + ' hair')
    l = probe.get('light', 128)
    bits.append('soft light' if l < 150 else 'bright light')
    if l < 70:
        bits.append('low light')
    return ', ' + ', '.join(bits)


def ai_look_fit(patch, probe, out, region=None, full=0.0, weighted=True):
    """Pull the patch colour to the original measurements; {'before','after','moved'}.

    Search: pull the patch colour to the frame, match colour and light of the source, how far did the colour move

    A clumping patch remembers the dataset colour: skin lighter, channels stretched not
    the same way (blue sinks). Channel affine New=(Gen−mean_gen)·std_src/std_gen+
    mean_src over the same interquartile core as probe: both shift and channel
    scale; the multiplier is fenced by clip [AI_LOOK_FIT_CLIP] — on a flat patch
    std_gen≈0 must not accelerate noise. Without probe['skin_std'] — shift, without
    scale (backward compatibility). `region` (x0,y0,x1,y1) — where to measure
    the patch channels (e.g. the body skin strip under the face); without it — the central
    core of the frame.

    `full` — how much of the REMAINING mismatch to correct beyond the gate: 0 —
    as before (excess only), 1 — full shift to the target. The gate guards similarity,
    but leaves the face warmer than the neighbouring skin (measurement 3095684: minus 26 in blue
    against the real skin nearby), and on a frame where face and body are in one light,
    this is visible to the eye before the number.

    The EXCESS of mismatch is corrected, not all of it: coef = max(D−d_lo, 0)/D,
    where D = |mu_s − mu_g| — the shift magnitude, d_lo = the core spread (face shadow and highlight
    are face too). While D ≤ d_lo the gene light is already in the target tone and the affine almost
    stays silent (the second-pass lora lays the light itself; measurement 2026-09-15: full
    shift pulled the finished face toward the body strip — 0.695 against 0.711 with the gate).

    `weighted` — whether to weight the correction by "faceness". The map is needed exactly when
    the target is taken from OTHER tissue (body skin under the face): it guards hair and
    background that got into the patch. If the target is the face's own skin, there is nothing to weight,
    and the map cuts the face into "close to mean" and "far" pixels and paints it
    in spots: shadows, lips and eyes are far from the mean by construction (measurement
    2026-09-16, frame 1306a4ca — yellow-green blotches with a correct shift).

    The affine is applied to a pixel PROPORTIONALLY to its "faceness", not as a carpet:
    w = clip((D − |x − mu_g|)/(D − d_lo)). The carpet was the cause of "blue squares"
    (measurement 2026-09-14: background outside the box [221,215,212] against shifted inside
    [214,221,250] — a B+38 step along the perimeter). Divisibility by 0 at D≈0: nothing
    to shift, no weight needed.
    """
    import cv2
    import numpy as np
    img = cv2.imread(str(patch))
    if img is None:
        raise ValueError(f'patch not read: {patch}')
    h, w = img.shape[:2]
    sub = (img[int(region[1]):int(region[3]), int(region[0]):int(region[2])]
           if region else
           img[int(h * 0.3):int(h * 0.85), int(w * 0.25):int(w * 0.75)])
    core = _look_core(sub.reshape(-1, 3).astype('float32'))
    before = [round(float(v), 1) for v in np.median(core, axis=0)[::-1]]
    mu_g, sd_g = core.mean(0), core.std(0)
    mu_s = np.array(probe['skin'][::-1], 'float32')
    if probe.get('skin_std'):
        sd_s = np.array(probe['skin_std'][::-1], 'float32')
        ratio = np.clip(np.divide(sd_s, sd_g, out=np.ones_like(sd_s),
                                 where=sd_g > 2),
                        AI_LOOK_FIT_CLIP[0], AI_LOOK_FIT_CLIP[1])
    else:
        ratio = np.ones(3, 'float32')
    f = img.astype('float32')
    shift = mu_s - mu_g
    D = float(np.linalg.norm(shift))
    d_lo = float(np.linalg.norm(sd_g))
    x = f - mu_g
    # Only the EXCESS of mismatch beyond the natural core spread is corrected.
    # When the gene already stands in the light (D ≤ d_lo — the gene face in the target tone), a full shift
    # pulled the finished face toward the body strip and spoiled the anchor cosine (measurement 2026-09-15:
    # D≈82 at d_lo≈72 — gate 0.711 against 0.695 of full shift; the second-pass
    # lora lays the light itself, the affine finishes what remains).
    coef = max(D - d_lo, 0.0) / max(D, 1e-9)
    coef = coef + (1.0 - coef) * max(0.0, min(1.0, full))
    if weighted and D > d_lo:
        # pixel weight: 1 on the face (d ≤ d_lo), 0 on hair and background.
        # ⚠⚠ The transition strip is NOT narrower than the core's own spread. Before it
        # was D − d_lo, and at D slightly above d_lo the map degenerated into a 0/1 step:
        # on frame nova №4810 (D 30.5, d_lo 30.2, strip 0.3) the correction
        # reached 10% of face pixels, 89% — none, and the face lay in yellow
        # islands of the original tone among corrected skin. The previous fix
        # (D ≤ d_lo → uniform) covered only the neighbouring case.
        # Smoothing — so a wide map does not tear the skin by pixels either.
        ramp = max(D - d_lo, d_lo, 1.0)
        blur = max(1.0, AI_LOOK_FIT_BLUR * max(h, w))
        d = np.linalg.norm(x, axis=2)
        w = np.clip((d_lo + ramp - d) / ramp, 0, 1)
        w = cv2.GaussianBlur(w, (0, 0), blur)[..., None]
    else:
        # Shift smaller than the core's own spread: there are simply no "far from face" pixels,
        # and the weight map degenerates into sharp 0/1 spots by the sign
        # "pixel almost exactly equals the mean". That is how the face was covered
        # with yellow-green blotches at D≈2 and d_lo≈40 (measurement 2026-09-16, frame
        # 1306a4ca). Then we correct uniformly — there is almost nothing to shift anyway.
        w = 1.0
    img = np.clip(f + (x * (coef * (ratio - 1)) + shift * coef) * w,
                  0, 255).astype('uint8')
    from pathlib import Path
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    return {'before': before, 'after': probe['skin'], 'coef': round(coef, 3),
            'moved': bool(np.abs(np.round(ratio - 1, 3)).max() > 0.02
                         or max(abs(mu_s - mu_g)) > 1)}


def ai_look_sharpen(patch, out, sharp):
    """Bring the patch sharpness to the original measurements; {'sharp','want','applied'}.

    Search: match the patch sharpness to the frame, bring sharpness to the measured level, sharpen the patch to original detail

    Generator pixels are softer than photo pixels: a patch accelerated to 512 and
    compressed back loses edge contrast. The patch Laplacian variance below
    `sharp` (from probe) — unsharp by mask, one iteration with fixed strength,
    until pulled up; we do not make it sharper than the original — the source is not sharpened.
    """
    import cv2
    import numpy as np
    from pathlib import Path
    img = cv2.imread(str(patch))
    if img is None:
        raise ValueError(f'patch not read: {patch}')
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    now = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    applied = now < sharp * 0.95
    if applied:
        blur = cv2.GaussianBlur(img, (3, 3), 0.8)
        img = np.clip(img.astype('float32') * 1.5 - blur.astype('float32') * 0.5,
                      0, 255).astype('uint8')
        now = float(cv2.Laplacian(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY),
                                  cv2.CV_64F).var())
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img)
    return {'sharp': round(now, 1), 'want': sharp, 'applied': applied}


def ai_look_integrity(composite, source, box):
    """Composite integrity: outside the pattern — byte for byte, at the seam — by the feather.

    Search: pixels outside the patch untouched, byte for byte outside the box, seam check of the composite

    A "cut" shoulder means: the pattern boundary repainted what must
    be untouched, and the seam jump is visible to the eye. The tool answers with numbers:
    max outside the box (must be 0 — outside the box the original is untouched) and the jump at
    the boundary itself (the feather smooths it, a big one — the box cut the body).
    """
    import cv2
    import numpy as np
    comp = cv2.imread(str(composite))
    src = cv2.imread(str(source))
    if comp is None or src is None:
        raise ValueError('frame pair not read for integrity')
    x0, y0, x1, y1 = (int(v) for v in box)
    d = np.abs(comp.astype('int16') - src.astype('int16'))
    outside = 0
    h, w = comp.shape[:2]
    if y0:
        outside = max(outside, int(d[:y0].max()))
    if y1 < h:
        outside = max(outside, int(d[y1:].max()))
    if x0:
        outside = max(outside, int(d[:, :x0].max()))
    if x1 < w:
        outside = max(outside, int(d[:, x1:].max()))
    seam = int(d[max(0, y0 - 2):y0, :].max()) if y0 else 0
    return {'outside': outside, 'seam': seam}


def ai_look_parts(path, box):
    """Not visible to the human eye, but vision will say: what is in the frame besides the face.

    Search: what else is in the frame besides the face, hidden parts a vision model will call out, background elements of the photo

    Fingers at the chin, a strap, a foreign hand — the pattern rectangle always
    touches something below the face; the list of these things decides for the caller (narrow
    the pattern, accept the repainting), not argue with the eyes.
    """
    from pathlib import Path
    from PIL import Image
    import io
    from clacoto.ai_.vision.ai_vision import ai_vision_describe_wait
    im = Image.open(path).convert('RGB')
    if box:
        im = im.crop(tuple(int(v) for v in box))
    buf = io.BytesIO()
    im.save(buf, 'JPEG')
    ans = ai_vision_describe_wait(
        buf.getvalue(),
        'What is in the frame besides the face: list body parts and clothing, one '
        'word each, as a comma-separated list; if there is nothing — answer "nothing".')
    return [w.strip(' .') for w in ans.lower().replace('\n', ',').split(',')
            if w.strip(' .') and w.strip(' .') != 'nothing']


def ai_look_anchor(patches, source, det_size=(320, 320), top=8, parts=True,
                   cache=''):
    """Pick a person face patch for a concrete source frame: HER face and in the frame pose.

    Search: pick the patch of her face in the right pose, choose anchor patches for a source frame, which patches match this face

    The rank is hybrid (AI_LOOK_RANK): the fraction to the cosine against the frame's own face —
    the patch must be nearest to it; the fraction to the centroid of all patches (the dataset may
    be not about one face) — a single cosine to the frame would pick a blurred/dirty
    patch where the source has asymmetry. More multipliers: pose similarity
    (_look_pose) and chromaticity (bw lower). From the rank leaders we ask
    ai_look_parts: the anchor — the first without hands (AI_LOOK_ANCHOR_HANDS); hands everywhere —
    we take the highest rank as is.

    `cache` — a file with batch measurements (embedding, points, box, chromaticity per
    file). Patch measurements do not depend on the frame, and detection of two hundred patches on CPU
    takes minutes — and EVERY swap run paid them, though the batch did not change.
    New files are appended to the cache, vanished ones simply not read.
    """
    import numpy as np
    from pathlib import Path
    from clacoto.ai_.ai_face import AI_FACE_MODEL, _face_app
    # the detector itself gives five points: 2d106, 3d68 and gender-age are extra here,
    # and on a batch of two hundred patches their run is all the ranking time
    cv2, app = _face_app(AI_FACE_MODEL, tuple(det_size),
                        modules=('detection', 'recognition'))
    big = lambda fs: max(fs, key=lambda x: (x.bbox[2] - x.bbox[0]) *
                         (x.bbox[3] - x.bbox[1]))
    import json
    known = {}
    if cache and Path(cache).exists():
        known = json.loads(Path(cache).read_text())
    found, fresh = [], False
    for p in map(Path, patches):
        got = known.get(p.name)
        if got is None:
            img = cv2.imread(str(p))
            if img is None:
                continue
            fs = app.get(img)
            if not fs:
                continue
            f = big(fs)
            x0, y0, x1, y1 = (int(v) for v in f.bbox)
            core = img[y0:y1, x0:x1].astype('int16')
            got = {'emb': [round(float(v), 5) for v in f.normed_embedding],
                   'kps': [[float(a), float(b)] for a, b in f.kps],
                   'bbox': [int(v) for v in f.bbox],
                   'sat': float(np.median(core.max(axis=2) - core.min(axis=2)))}
            known[p.name], fresh = got, True
        found.append((p, got))
    if not found:
        raise ValueError('no face found on any patch')
    if cache and fresh:
        Path(cache).write_text(json.dumps(known, ensure_ascii=False) + '\n')
    center = np.mean([np.asarray(g['emb'], 'float32') for _, g in found], axis=0)
    center = center / np.linalg.norm(center)
    sface = big(app.get(cv2.imread(str(source))))
    s_emb = sface.normed_embedding
    ps = _look_pose(sface.kps, sface.bbox)
    cand = [(round((AI_LOOK_RANK[0] * float(np.asarray(g['emb'], 'float32') @ s_emb) +
                    AI_LOOK_RANK[1] * float(np.asarray(g['emb'], 'float32') @ center)) *
                   max(0.2, 1 - _look_pose_dist(_look_pose(g['kps'], g['bbox']), ps)) *
                   min(1.0, g['sat'] / 40), 4), p, g['bbox'])
            for p, g in found]
    cand.sort(key=lambda c: c[0], reverse=True)
    if not parts:
        # without vision: the rank decides everything. Hands at the chin cannot be filtered, but
        # the run does not require a provider key — fit when the anchor is checked
        # by eye or taken from an already selected catalogue.
        rank, p, box = cand[0]
        return {'face': str(p), 'rank': rank, 'box': box, 'parts': []}
    best = None
    for rank, p, box in cand[:top]:
        got = ai_look_parts(p, box)
        if best is None:
            best = {'face': str(p), 'rank': rank, 'box': box, 'parts': got}
        if not any(any(k in w for k in AI_LOOK_ANCHOR_HANDS) for w in got):
            return {'face': str(p), 'rank': rank, 'box': box, 'parts': got}
    return best


def _look_color_name(rgb):
    """Hair tone name — the nearest AI_LOOK_HAIR_COLORS reference."""
    best, best_d = 'brown', 1e9
    for name, ref in AI_LOOK_HAIR_COLORS.items():
        d = sum((a - b) ** 2 for a, b in zip(rgb, ref))
        if d < best_d:
            best, best_d = name, d
    return best


def _look_pose(kps, box):
    """Face pose: the same formula as `ai_landmark_pose` — and it is the only one there."""
    from clacoto.ai_.ai_landmark import ai_landmark_pose
    return ai_landmark_pose(kps, box)


def _look_pose_dist(a, b):
    """Pose mismatch: terms normalized by AI_LOOK_POSE."""
    return min(1.0, abs(a[0] - b[0]) / AI_LOOK_POSE[0] +
               abs(a[1] - b[1]) / AI_LOOK_POSE[1] +
               abs(a[2] - b[2]) / AI_LOOK_POSE[2])


def _look_core(px):
    """Pixels in the interquartile brightness range (25–75%): shadow, highlight and lipstick
    do not enter the true tone; the same filter — in probe and ai_look_fit, so
    the affine is checked against one and the same core."""
    import numpy as np
    if len(px) < 8:
        return px
    y = px @ np.array([0.114, 0.587, 0.299], 'float32')
    lo, hi = np.percentile(y, [25, 75])
    return px[(y >= lo) & (y <= hi)]
