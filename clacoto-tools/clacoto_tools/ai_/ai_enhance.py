"""
Face finishing to details: crop → upscale → sharpen to the frame → back with a feather.

Search: face finishing to details, upscale and sharpen the face patch, feather the face back into the frame
Documentation: ai_face

Generator pixels are softer than photo pixels: a face from the gene comes soapy, and the eye
sees it before the counter does. The module raises details where the farm's boost run
is already done or unavailable: face crop, Lanczos upscale (`scale`×), unsharp
to the sharpness of the same crop raised from the original (not sharper than the source), and
stitching back with an ellipse by points with a wide feather. If the face comes as a foreign
crop from the gene (`patch`) — tone fitting to the frame body's skin goes before stitching
(ai_look_fit), the same as in the swap dispatcher.

If the face itself needs to be REGENERATED with twisted sampling — that is
`comfyui_gen swap --denoise/--detail`; here local finishing without the farm.
"""
import argparse
import json

AI_ENHANCE_SCALE = 2      # how many times to raise the crop before the detail pass
AI_ENHANCE_FEATHER = 0.2  # wide stitching feather (measured: a narrow one gives a square)
AI_ENHANCE_STEPS = 3      # how many unsharp passes at most until pulled up


def ai_enhance_face(path, out, patch='', box=None, kps=None,
                    scale=AI_ENHANCE_SCALE, feather=AI_ENHANCE_FEATHER):
    """Twist out face details; return {'sharp_before','sharp_after','box','kps'}.

    Search: enhance the face with details, sharpen face crop and paste back, before and after sharpness of the face

    `patch` — a ready face (gene crop) instead of the frame's own face; without it
    the content is the crop of `path`. The crop is raised `scale`× (Lanczos), finished
    with unsharp to the sharpness of the original face, also raised `scale`× (the target —
    the frame's sharpness, not sharper than the source), and stitched with an ellipse by kps with feather
    `feather`: outside the mask the frame is byte for byte. A foreign patch first fits
    its tone to the frame body's skin (ai_look_fit), as in the swap dispatcher.
    """
    import cv2
    import numpy as np
    from pathlib import Path
    from clacoto_tools.ai_.ai_face import ai_face_paste
    from clacoto_tools.ai_.ai_look import ai_look_probe, ai_look_fit
    src = Path(path)
    if not box or kps is None:
        from clacoto_tools.ai_.ai_landmark import ai_landmark
        lm = ai_landmark(src)
        box = list(box or lm['bbox'])
        kps = list(kps or lm['kps'])
    x0, y0, x1, y1 = (int(v) for v in box)
    src_img = cv2.imread(str(src))
    if src_img is None:
        raise ValueError(f'frame not read: {src}')
    face = src_img[y0:y1, x0:x1] if not patch else cv2.imread(str(patch))
    if face is None:
        raise ValueError(f'patch not read: {patch}')
    big = lambda a: cv2.resize(a, ((x1 - x0) * scale, (y1 - y0) * scale),
                              interpolation=cv2.INTER_LANCZOS4)
    up = big(face)
    up_want = float(cv2.Laplacian(cv2.cvtColor(big(src_img[y0:y1, x0:x1]),
                                               cv2.COLOR_BGR2GRAY),
                                  cv2.CV_64F).var())
    gray = lambda a: cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    lap = lambda a: float(cv2.Laplacian(gray(a), cv2.CV_64F).var())
    before = round(lap(face), 1)
    now = round(lap(up), 1)
    step = 0
    while now < up_want * 0.95 and step < AI_ENHANCE_STEPS:
        candidate = np.clip(up.astype('float32') * 1.5 -
                            cv2.GaussianBlur(up, (3, 3), 0.8).astype('float32') * 0.5,
                            0, 255).astype('uint8')
        next_now = round(lap(candidate), 1)
        if next_now > up_want:
            break
        up, now = candidate, next_now
        step += 1
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix('.face.png')
    cv2.imwrite(str(tmp), up)
    if patch:  # foreign gene: tone to the frame body's skin — as in the swap dispatcher
        h_ = src_img.shape[0]
        strip = (x0, y1, x1, min(h_, y1 + int((y1 - y0) * 0.45)))
        ai_look_fit(tmp, ai_look_probe(src, strip), tmp)
    ai_face_paste(src, tmp, out, box, feather=feather, kps=kps, hf=0)
    tmp.unlink()
    return {'sharp_before': before, 'sharp_after': now, 'want': round(up_want, 1),
            'scale': scale, 'box': box, 'kps': kps}


if __name__ == '__main__':
    ap = argparse.ArgumentParser(prog='ai_enhance',
                                 description='face finishing to details')
    ap.add_argument('path', help='base frame')
    ap.add_argument('--out', required=True)
    ap.add_argument('--patch', default='', help='ready face (gene crop)')
    ap.add_argument('--box', default='')
    ap.add_argument('--kps', default='')
    ap.add_argument('--scale', type=int, default=AI_ENHANCE_SCALE)
    ap.add_argument('--feather', type=float, default=AI_ENHANCE_FEATHER)
    ns = ap.parse_args()
    print(json.dumps(ai_enhance_face(
        ns.path, ns.out, patch=ns.patch,
        box=[int(v) for v in ns.box.split(',')] if ns.box else None,
        kps=json.loads(ns.kps) if ns.kps else None,
        scale=ns.scale, feather=ns.feather), ensure_ascii=False, indent=1))
