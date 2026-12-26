"""
A batch of the persona's frames: scene JSON -> ComfyUI-API -> file + manifest line.

Search: batch of persona frames through comfyui, scene json to workflow to file and manifest, generate many pictures on the farm
Documentation: comfyui_gen

The driver knows nothing about girls and scenes: it executes a workflow in API form
(it lies at the persona's next to scenes.json), substituting the markers — __PROMPT__
(the scene text), __ANCHOR__ (the uploaded anchor's name), __SEED__ (the run number).
Where the face's consistency comes from — PuLID in the workflow or a trained LoRA — is
the workflow's business, not the driver's.

The anchor reaches the farm by POST /upload/image — the driver knows neither hosts nor
ssh: the same code runs against any ComfyUI over http. The owner's home is the project:
if the farm is passed as farm_ssh/farm_container (the caller gives the values), the
finished result is pulled off the farm into --out and erased there — the farm does the
work, the project keeps it.

GB10 with unified memory: a task that just fit into memory drops the whole farm. So
the workflow carries `_mem` as a top key — the rough appetite in GB. Memory on the farm
is always free — what holds it is its past runs, not neighbors: the driver always cleans
it (`comfyui_gen_free`) before sending a task, and only when after the cleaning
`_mem` + margin falls short it refuses, without sending.

Frames come off the conveyor without EXIF (exiftool -all=) and with hash names, like
the site's files: sha256[:32].jpg. Every minute of failure means seed+1000, the caller
decides that, the driver only honestly runs the run and writes score/pass into the
manifest line by line — ai_face(check) edits them later.
"""
import argparse
import hashlib
import json
import math
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import httpx
from PIL import Image

# A heavy workflow's run (flux + loras) on the farm takes minutes; we wait unembarrassed.
COMFYUI_GEN_TIMEOUT = 900.0

# How long to wait for a live system_stats after the farm container's restart.
COMFYUI_GEN_FREE_WAIT = 180.0

# Markers in the workflow's API-JSON: the node values the driver substitutes.
COMFYUI_GEN_MARKERS = ('__PROMPT__', '__ANCHOR__', '__SEED__', '__DENOISE__',
                    '__FACE__', '__DETAIL__', '__WIDTH__', '__HEIGHT__',
                    '__STEPS__', '__LORA__')

# The margin over the workflow's `_mem`: other processes (the working chat model) are
# already counted in the farm's ram_free — the margin is only for the jump of the live
# remainder, not for neighbors. The margin is the actual gap a run leaves behind:
# training on 15 patches left 0.4 GiB (free 93.6→0.4) and the run lived; 4 GiB
# "by eye" leave no room for any task here (93.7 free at most).
COMFYUI_GEN_MEM_MARGIN = 0.3

# Training — the same steps x gradient accumulation of runs, it is slower than inference:
# a full run on 96 patches (900-1500 steps) goes over an hour — the old
# compass of 3600 s would not have lived to SaveLoRA.
COMFYUI_GEN_TRAIN_TIMEOUT = 7200.0
COMFYUI_GEN_TRAIN_BUDGET = (512, 512)  # the frame area budget: a patch beyond it would squeeze proportionally;
                                     # flux1-dev-fp8 at 768x1024 (0.79 MP/frame) does not fit into memory
                                     # and dies with torch.OutOfMemoryError — see clacoto-tools/docs/tool/comfyui_gen.md
COMFYUI_GEN_REMOTE = '/opt/ComfyUI/output'  # the finished-files directory inside the farm container
# Which batch files we count as the persona's frames. Not only png: materials come
# from a camera and lie as jpg, and a batch of patterns is png. The judge is
# obliged to see both.
COMFYUI_GEN_FACE_EXTS = ('.png', '.jpg', '.jpeg', '.webp')

COMFYUI_GEN_MODELS = '/opt/ComfyUI/models/loras'  # where the lora asset lands on the farm

# The pattern render's long side, px. The pattern goes into the graph IN ITS OWN
# PROPORTIONS: flattening into a square breaks the face geometry (flux on 2D RoPE
# computes by the native aspect), and an oval stretched into a square and squeezed
# back returns in someone else's shape. The 16 multiple is VAE stride 8 x flux patch 2.
COMFYUI_GEN_SWAP_RENDER = 768

# QA of a frame with a face: the cosine against the anchor no lower than the threshold — otherwise a run at seed+offset.
COMFYUI_GEN_QA_PASS = 0.5
COMFYUI_GEN_QA_RETRY_SEED = 1000
# The match's detection: a live frame's face is large, at det 640 the detector shatters
# it into unserious pixels and skips it (measurement: on a close-up 896x1152 detect 640 —
# 0 faces, 320 — a face with det_score 0.85). 320 takes both large and small faces.
COMFYUI_GEN_QA_DET = (320, 320)
# (measured 2026-09-14: the same swap frame at det 1024 gives score 0.0 — crop/embedding
# break when detection is above det_size; matching by the full frame goes with the same
# detector the patches measured with — 320.)


def comfyui_gen_batch(workflow, scene, out, *, base, persona='', anchor=None,
                    anchor_input='', seed=1, n=1, denoise=1.0, detail=0.22,
                    qa_anchor='', qa_pass=COMFYUI_GEN_QA_PASS,
                    width=0, height=0, steps=0, lora=1.0,
                    qa_det=COMFYUI_GEN_QA_DET, farm_ssh='', farm_container='',
                    remote=COMFYUI_GEN_REMOTE, face='', reuse=False):
    """Run the workflow over the scene n times; return the manifest lines per frame.

    Search: run the workflow n times over a scene, batch frames with manifest lines, generate a set of images from a scene

    Frames with a face (scene.face_on) are reconciled with the anchor face `qa_anchor`
    by the `qa_det` detection at the `qa_pass` threshold, otherwise the same run at
    seed+COMFYUI_GEN_QA_RETRY_SEED. The threshold is a parameter, not a constant: on a
    face of a hundred pixels the cosine to the anchor is physically lower than on a
    close-up, and a shared 0.5 would force every run to repeat blindly. `qa_pass=0` —
    never reseed.

    workflow — the path to the API-JSON; scene — a scenes.json record (id/prompt/nsfw/
    face_on); out — the directory to put frames into; base — the ComfyUI address
    ("http://host:port"); anchor — the anchor face file, uploaded into the farm's
    input, its new name substituted instead of __ANCHOR__ (a workflow without an
    anchor simply does not contain it); seed — the starting one, the i-th frame is
    seed+i; before sending, the farm's memory is cleared by `comfyui_gen_free` (the
    model cache holds the figure down) and only then `_mem` (GB) is compared with the
    free one — does not fit — refusal.
    """
    wf = json.loads(Path(workflow).read_text())
    need = float(wf.pop('_mem', 0))
    comfyui_gen_free(base, farm_ssh, farm_container, need, reuse=reuse)
    anchor_name = comfyui_gen_upload(anchor, base) if anchor else ''
    face_name = comfyui_gen_upload(face, base) if face else ''
    if anchor_input:
        _wf_set(wf, anchor_input, anchor_name or str(anchor))
    rows = []
    for i in range(n):
        body = lambda s: _wf_fill(json.loads(json.dumps(wf)),
                                  {'__PROMPT__': f'{persona}, {scene["prompt"]}'.strip(', '),
                                   '__ANCHOR__': anchor_name,
                                   '__FACE__': face_name,
                                   '__SEED__': str(s),
                                   '__DENOISE__': str(denoise),
                                   '__DETAIL__': str(detail),
                                   '__WIDTH__': str(width),
                                   '__HEIGHT__': str(height),
                                   '__STEPS__': str(steps),
                                   '__LORA__': str(lora)})
        got = _run_one(body(seed + i), scene, out, base, seed + i, need,
                       farm_ssh=farm_ssh, farm_container=farm_container)
        if qa_anchor and scene.get('face_on', True):
            _comfy_gen_qa(got, out, qa_anchor, qa_det, qa_pass)
            if qa_pass and not all(r['pass'] for r in got):
                got = _run_one(body(seed + i + COMFYUI_GEN_QA_RETRY_SEED), scene,
                               out, base, seed + i + COMFYUI_GEN_QA_RETRY_SEED, need,
                               farm_ssh=farm_ssh, farm_container=farm_container)
                _comfy_gen_qa(got, out, qa_anchor, qa_det, qa_pass)
        rows.extend(got)
    return rows


def comfyui_gen_train(workflow, files, *, base, caption, seed=1, budget=COMFYUI_GEN_TRAIN_BUDGET,
                    steps=0, out='', farm_ssh='', farm_container='',
                    remote=COMFYUI_GEN_REMOTE):
    """Train a LoRA on a batch of frames; return the local paths of the finished loras.

    Search: train a lora on a batch of frames, finished loras paths from frames, train persona model on generated set

    workflow — an API-JSON with LoadImageTextDataSetFromFolder/MakeTrainingDataset/
    TrainLoraNode/SaveLoRA; files — the dataset's local frames: each is loaded into
    the farm's input subfolder under the name caption. The dimensions are brought to
    a multiple of 16 (VAE stride 8 x flux patch 2), and beyond the area budget
    `budget` the patch would squeeze proportionally — otherwise only the native size:
    flux on 2D RoPE is built on the native aspect, and the node itself keeps a list
    of latents of different shapes (multi-res; LatentBatch demanded the same size and
    maimed face proportions). caption — the dataset's single caption (the persona id,
    not the scene's). `steps` — the step count through the `__STEPS__` marker, if the
    graph carries it: a short run (8-16 steps) measures the MEMORY PEAK without
    burning hours on a full training. Without the marker the step count stays what is
    written in the graph.

    The lora is the project's asset, the farm does not keep it: with farm_ssh/
    farm_container given, the fresh file is pulled off the farm into out (the name —
    from the SaveLoRA prefix without the step counter) and erased on the farm;
    without farm_* it silently stays on the farm (why would another install's asset
    lie here).
    """
    wf = json.loads(Path(workflow).read_text())
    need = float(wf.pop('_mem', 0))
    comfyui_gen_free(base, farm_ssh, farm_container, need)
    for n in wf.values():
        if n.get('class_type', n.get('_cls')) == 'LoadImageTextDataSetFromFolder':
            n['inputs']['folder'] = caption
    tmp_dir = Path(tempfile.mkdtemp())
    for f in map(Path, files):
        with Image.open(f) as im:
            w0, h0 = im.size
        scale = min(1.0, math.sqrt(budget[0] * budget[1] / (w0 * h0)))
        w, h = max(16, round(w0 * scale / 16) * 16), max(16, round(h0 * scale / 16) * 16)
        if (w, h) == (w0, h0):
            comfyui_gen_upload(f, base, subfolder=caption)
        else:
            q = tmp_dir / f.name
            with Image.open(f) as im:
                im.resize((w, h), Image.LANCZOS).save(q)
            comfyui_gen_upload(q, base, subfolder=caption)
    run = _wf_fill(json.loads(json.dumps(wf)),
                   {'__PROMPT__': caption, '__ANCHOR__': '', '__SEED__': str(seed),
                    '__DENOISE__': '1.0', '__STEPS__': str(steps)})
    _run_one(run, {'id': 'train', 'nsfw': False}, '', base, seed, need,
               timeout=COMFYUI_GEN_TRAIN_TIMEOUT)
    if not farm_ssh:
        return []
    prefix = next(n['inputs']['prefix'] for n in wf.values()
                  if n.get('class_type', n.get('_cls')) == 'SaveLoRA')
    sub, stem = str(Path(prefix).parent), Path(prefix).name
    got = []
    for name in (f for f in _farm_sh(farm_ssh, farm_container, f'ls {remote}/{sub}')
                 .split() if f.startswith(stem) and f.endswith('.safetensors')):
        got.append(_farm_pull(farm_ssh, farm_container, remote, f'{sub}/{name}',
                              Path(out) if out else Path('.'), stem + '.safetensors'))
    if got:
        # The run's passport next to the lora: without it "what trained it" is
        # unrestorable by anything — neither the file name nor the farm's history.
        # This exact hole turned up on diana_face.safetensors.
        from clacoto_tools.image_.image_manifest import image_manifest_save
        node = next((n['inputs'] for n in wf.values()
                     if n.get('class_type', n.get('_cls')) == 'TrainLoraNode'), {})
        image_manifest_save(got, Path(out) if out else Path('.'), batch='train',
                            caption=caption, seed=seed, budget=list(budget),
                            steps=steps or node.get('steps'),
                            workflow=Path(workflow).name, dataset=len(files),
                            sources=sorted(Path(f).name for f in files),
                            params={k: node.get(k) for k in
                                    ('rank', 'learning_rate', 'optimizer',
                                     'batch_size', 'grad_accumulation_steps',
                                     'training_dtype', 'lora_dtype')})
    return got


def comfyui_gen_swap(photos, workflow, out, *, base, persona='', mode='face',
                   denoise=0.8, detail=0.22, seed=1, qa_det=COMFYUI_GEN_QA_DET,
                   face='', hf=0, render=COMFYUI_GEN_SWAP_RENDER, steps=20,
                   lora=1.0, grain=1.0, feather=0.0, fit_full=0.0, parts_ask=True,
                   qa_pass=COMFYUI_GEN_QA_PASS, reuse=False,
                   farm_ssh='', farm_container=''):
    """Put the lora's face onto finished photos; return the manifest lines per photo.

    Search: put the lora face onto finished photos, face swap on ready pictures, swap faces with manifest lines

    The driver is only a dispatcher: the face pattern (`ai_face_crop` with `mode`) is
    loaded into the graph instead of the whole frame — the face fills the graph's
    resolution, and sampling pays for its pixels in full (a whole frame flattened to
    ~512^2 gives soap: a ~150 px face, sharpness 1.6 against 172 for the branch,
    measured 2026-09-15). The render goes IN THE PATTERN'S PROPORTIONS (`render` —
    the long side, a multiple of 16): a square stretches the oval and returns a face
    of someone else's shape.

    Here too: the persona's anchor for the frame's pose (ai_look_anchor), the frame's
    measurements (ai_look_probe), the seed and the acceptance by numbers. The assembly
    back goes in four stages, and their order is strict:

    1. the graph's output is squeezed to the frame's scale — BEFORE the tone and the
       grain, else the resize erases the laid grain and returns smoothness;
    2. `ai_look_fit` — channels to the interquartile skin tone of the frame's BODY
       (not the original's face: it is foreign and of its own tone);
    3. `image_grain_match` — grain and focus up to the real skin next to the face
       (`grain` — a multiplier, 1.0 exactly to the reference). Without this stage the
       patch stays sterile, and the eye reads the fake before it looks at features;
    4. `ai_mask_face` + `ai_face_paste` — the sew-in along the 106-point contour MINUS
       the occlusions: a strand across the cheek and fingers at the chin stay the
       frame's. Outside the mask the frame is whole byte for byte (`ai_look_integrity`).

    `hf` > 0 — frequency gluing over this: `hf` fine pyramid levels take the frame's
    own texture. For a foreign face the measurement rejected it (0.537 against 0.363
    at hf=1, 2026-09-14), and with the grain from stage 3 it is usually not needed;
    the axis is left for frames of the same persona.

    `parts_ask` — whether to ask a vision model what got into the pattern besides the
    face (a provider key is needed; without it — an empty list, the run proceeds).
    A QA check failure — the same run at seed+COMFYUI_GEN_QA_RETRY_SEED inside
    comfyui_gen_batch. The measurements, stages and verdicts — in the manifest line.
    """
    from PIL import Image
    from clacoto_tools.ai_.ai_face import ai_face_crop, ai_face_paste, ai_face_score
    from clacoto_tools.ai_.ai_landmark import ai_landmark_dense
    from clacoto_tools.ai_.ai_look import (ai_look_probe, ai_look_prompt, ai_look_parts,
                           ai_look_fit, ai_look_anchor, ai_look_integrity)
    from clacoto_tools.ai_.ai_mask import ai_mask_face
    from clacoto_tools.image_.image_grain import (image_grain_match, image_grain_measure,
                                   image_grain_ref)
    rows = []
    for p in map(Path, photos):
        with tempfile.TemporaryDirectory() as td:
            crop = Path(td) / (p.stem + '.png')
            cut = ai_face_crop(p, crop, mode=mode, det_size=tuple(qa_det))
            box = cut['box']
            lm = ai_landmark_dense(p, det_size=tuple(qa_det))
            f = Path(face) if face else None
            # The batch's centroid is the second judge, independent of pose: computed
            # over the patches directory next to the anchor (or next to the anchor file).
            pack = f if f and f.is_dir() else (f.parent if f else None)
            centroid = _swap_centroid(pack) if pack and pack.is_dir() else None
            if f and f.is_dir():  # the batch directory: the anchor is the cleanest for the frame's pose
                # ⚠ All the batch's frames, not only `*.png` — the same rake as the
                # centroid above. Materials come from a camera and lie as `.jpg`; on one
                # install the only pngs in the directory turned out to be three
                # FOREIGN faces, and those became the anchor.
                frames = sorted(x for x in f.iterdir()
                                if x.is_file() and x.suffix.lower() in COMFYUI_GEN_FACE_EXTS)
                f = Path(ai_look_anchor(frames, p, parts=parts_ask,
                                        cache=str(f / 'anchors.json'))['face'])
            probe = ai_look_probe(p, box)
            # The fit's target is not the original's face (it is foreign and of its own
            # tone) but the frame's real skin: the face must match the neck and
            # shoulders, else "yellow face" (measured 12677b19: face [199,140,118]
            # against body [204,169,152] — minus 34 in blue).
            # But taking skin by the "under the chin" strip is forbidden: below it there
            # can be hair, and then the face fits to the HAIR's tone (measured 3095684:
            # the target came out [72,45,28] — that is the hairstyle, the face went into
            # an orange shadow). The skin window is sought by the same tool as the grain
            # reference; if nothing similar is found, we fall back to the old strip, and
            # this shows in `skin_part` in the manifest.
            ref = image_grain_ref(p, box, skin=probe['skin'][::-1])
            # The mask is needed even before the run: the texture's TARGET is measured
            # by it — the original face's own skin (without hair and occlusions).
            # Neighboring clean skin does not do for this: an arm has neither pores nor
            # freckles of facial density (measured 3095684: the face 2.76 sigma against
            # 2.13 for the shoulder), and a patch pulled up to the shoulder stays
            # smoother than its frame neighbor — the face itself.
            mpath = Path(td) / (p.stem + '-mask.png')
            msk = ai_mask_face(p, lm['contour'], str(mpath),
                               feather=feather or max(2.0, (box[3] - box[1]) * 0.035))
            # `flat` — the window passed on color and brightness, but has no texture:
            # it is a smooth background, not skin (measured istockphoto-653141840: a
            # kitchen wall, sigma 0.16 against 0.86 for the face). The TONE must not be
            # leveled by it — the face was dragged to [208,164,101] and a blue rim ran
            # along the contour.
            if ref.get('own'):
                # No skin was found nearby (a large portrait is the usual case): the
                # tone's target becomes THE ORIGINAL FACE'S OWN SKIN. That is the right
                # target, and damping the fit is forbidden — generation drifts in color
                # hard (measured 2026-09-16: the blue channel 58 against the original's
                # 97, the face yellow-green). The blotches that used to be here came not
                # from the shift but from the weight map; its threshold is fixed in
                # ai_look_fit.
                target = probe
            elif ref['skin_part'] >= 0.5 and not ref.get('flat'):
                target = ai_look_probe(p, ref['box'])
            else:
                # no skin nearby — we level to the tone of THAT FACE we replace:
                # it is certainly in this frame's light, and the strip under the chin
                # can be hair or a collar
                target = probe
            parts = ai_look_parts(p, box) if parts_ask else []
            prompt = persona + ai_look_prompt(probe)
            w_r, h_r = _swap_render(box, render)
            got = comfyui_gen_batch(workflow, {'id': p.stem, 'prompt': prompt,
                                             'nsfw': False}, out, base=base,
                                  persona=persona, seed=seed, n=1,
                                  denoise=denoise, detail=detail,
                                  anchor=str(crop), face=f or '',
                                  width=w_r, height=h_r, steps=steps, lora=lora,
                                  qa_anchor=str(f or crop), qa_det=qa_det,
                                  qa_pass=qa_pass, reuse=reuse,
                                  farm_ssh=farm_ssh, farm_container=farm_container)
            mp = Path(out) / 'manifest.json'
            man = json.loads(mp.read_text()) if mp.exists() else []
            for r in got:
                gen = Path(out) / r['file']
                bw, bh = box[2] - box[0], box[3] - box[1]
                # The stage order is not cosmetics but a condition of photorealism:
                # 1) the graph's output (render w_r×h_r) is squeezed to the FRAME's scale,
                # 2) only then the tone and the grain — laying grain before the squeeze
                #    means compressing it together with the picture and getting smooth again.
                patch = Path(td) / (p.stem + '-patch.png')
                with Image.open(gen) as im:
                    im.resize((bw, bh), Image.LANCZOS).save(patch)
                # channels — to the tone of the frame's BODY skin (not the original's
                # face: it is foreign and of its own tone; measured 12677b19 — minus 34
                # in blue)
                # The target from the face itself (`own`) — we fix evenly: there is
                # nothing to weight by "faceness", and the map paints blotches then.
                fit = ai_look_fit(patch, target, patch, full=fit_full,
                                  weighted=not ref.get('own'))
                # grain: the generator returns a sterile pixel, while real skin with
                # sensor noise and JPEG traces lies nearby. The reference is the same
                # skin window that gave the tone's target: the grain is taken from there
                # (this camera's spectrum), not synthesized as white noise.
                # The TARGET is the original face's texture under the mask, the
                # spectrum's SOURCE — the clean skin window: the face has the right
                # detail density, the window — the camera's pure noise without structure
                # that must not be duplicated.
                want = image_grain_measure(p, box, mask=str(mpath))
                grain_r = image_grain_match(patch, patch, want, ref=str(p),
                                            ref_box=ref['box'], strength=grain)
                # the mask — the 106-point contour MINUS occlusions (computed above,
                # the texture's target was measured by it): strands across the face and
                # fingers at the chin are obliged to stay the frame's, else the swap
                # shows before the face itself (the "ellipse or rectangle" dispute was a
                # dispute of two wrong shapes: 0.305 and 0.689)
                ai_face_paste(p, patch, gen, box, hf=hf, mask=str(mpath))
                r['gen_score'] = r['score']  # what the graph gave before the dispatcher's gluing
                r['fit'] = {k: fit[k] for k in ('before', 'after', 'coef')}
                r['paste'] = {'hf': hf, 'render': [w_r, h_r],
                              'feather': round(feather or max(2.0, bh * 0.035), 1)}
                r['mask'] = {k: msk[k] for k in ('cover', 'occluded', 'fallback')}
                r['grain'] = {'want': want['sigma'], 'was': grain_r['before']['sigma'],
                              'now': grain_r['after']['sigma'],
                              'from': grain_r['added'], 'ref': ref['box'],
                              'skin_part': ref['skin_part']}
                r['integrity'] = ai_look_integrity(gen, p, box)
                r['score'] = ai_face_score(gen, f or crop, det_size=tuple(qa_det))
                if centroid:
                    # the scale is honest: −0.14 for the frame's foreign face, 0.78 is
                    # the ceiling of the persona's own photos (coherence). A single
                    # anchor will not say that much: its cosine also carries the
                    # anchor's own pose.
                    r['score_set'] = {
                        'now': ai_face_score(gen, centroid['embedding'],
                                             det_size=tuple(qa_det)),
                        'was': ai_face_score(p, centroid['embedding'],
                                             det_size=tuple(qa_det)),
                        'ceiling': centroid['coherence'], 'n': centroid['n']}
                r['pass'] = r['score'] >= qa_pass
                for m in man:
                    if m['file'] == r['file']:
                        m.update(r)
                        m.update({'mode': mode, 'denoise': denoise,
                                  'detail': detail, 'box': box,
                                  'pose': lm['pose'], 'lora': lora,
                                  'steps': steps,
                                  'prompt': prompt, 'parts': parts,
                                  'face': f.name if f else '',
                                  'probe': {k: probe[k] for k in
                                            ('skin', 'skin_std', 'hair',
                                             'light', 'sharp')}})
                        rows.append(dict(m))
                mp.write_text(json.dumps(man, ensure_ascii=False,
                                         indent=1) + '\n')
    return rows


def comfyui_gen_upload(path, base, subfolder=''):
    """Upload a file into the farm's input (into a subfolder if given) via /upload/image.

    Search: upload a file into the farm input, send file to comfyui via upload image, put image into farm subfolder
    """
    p = Path(path)
    r = httpx.post(f'{base}/upload/image',
                   files={'image': (p.name, p.read_bytes())},
                   data={'subfolder': subfolder, 'overwrite': 'true'}, timeout=60)
    r.raise_for_status()
    name = r.json()['name']
    return name


def comfyui_gen_free(base, farm_ssh='', farm_container='', need=0.0, reuse=False):
    """Before each task: free the farm's memory, return the free amount (GiB).

    Search: free the farm memory before the task, empty gpu memory report, how much memory freed on the farm

    `reuse` — do not unload if the free memory already covers `need`: for a batch
    of frames on one graph, a model reload (17 GB from disk) costs more than the
    rest of the whole run.

    Memory on GB10 is always free — the lower figure exists only because ComfyUI
    keeps models cached from past runs: POST /free unloads them down to `need`. If
    it unloaded not everything (the torch pool under-eats) or the handle is absent
    at all, the same tool restarts the container (farm_ssh/farm_container) and
    waits for a live system_stats; there is nothing to wait for "to free itself".
    """
    if reuse:
        # For a batch on one graph unloading costs more than it saves: the model
        # weighs 17 GB and is read from disk anew before EVERY frame. If the free
        # memory already suffices — we leave the cache alone. The check goes nowhere
        # meanwhile: not enough — we take the regular path and unload.
        try:
            free = _gen_alive(base)
            if free >= need + COMFYUI_GEN_MEM_MARGIN:
                return free
        except (httpx.HTTPError, TimeoutError):
            pass
    try:
        r = httpx.post(f'{base}/free', json={'unload_models': True,
                                             'free_memory': True}, timeout=30)
        ok = r.is_success
    except httpx.TransportError:
        ok = False
    if ok:
        free = _gen_alive(base)
        if free >= need + COMFYUI_GEN_MEM_MARGIN:
            return free
    if not farm_ssh:
        raise RuntimeError(f'the farm {base} did not unload the cache'
                           + (f': {free:.0f} GiB free' if ok else ' and did not answer')
                           + f', the task needs ≥{need + COMFYUI_GEN_MEM_MARGIN:.0f} — not sending')
    subprocess.run(['ssh', farm_ssh, f'docker restart {farm_container}'],
                   capture_output=True, check=True)
    return _gen_alive(base)


def comfyui_gen_model(files, base, farm_ssh, farm_container, dest=COMFYUI_GEN_MODELS):
    """Put the project's lora asset into the farm's models, restart the container and wait for it alive.

    Search: put the project lora into farm models, install lora asset and restart container, ship a lora to the farm

    LoraLoader keys by path: a fresh file under the same name without a restart
    silently generates with the old face (the graph is the same, the manifest sees
    no difference) — hence exactly the container restart, not just the file upload.
    """
    # ⚠ The farm address may carry flags (`-i key`, `-o …`): there is no own
    # ~/.ssh/config inside the container. We parse by spaces — the address is the
    # last word, the rest are options. The same trick as in
    # `comfyui_trainer_*._ssh`; without it `scp` got the whole string as one
    # argument and died.
    *opts, host = str(farm_ssh).split()
    for f in files:
        name = Path(f).name
        subprocess.run(['scp', *opts, str(f), f'{host}:/tmp/{name}'],
                       capture_output=True, check=True)
        subprocess.run(['ssh', *opts, host,
                        f'docker cp /tmp/{name} {farm_container}:'
                        f'{dest}/{name} && rm /tmp/{name}'],
                       capture_output=True, text=True, check=True)
    subprocess.run(['ssh', *opts, host, f'docker restart {farm_container}'],
                   capture_output=True, text=True, check=True)
    _gen_alive(base)
    return [Path(f).name for f in files]


def _swap_centroid(folder):
    """The centroid of the persona's patch batch with a cache nearby; {'embedding','n','coherence'}.

    The centroid is a likelier judge than a single anchor (ai_face_centroid), but it
    is computed by detection over all patches: two hundred files on CPU is minutes,
    and swap runs are called dozens of times. Hence the result lands in
    `centroid.json` next to the patches and is recomputed only when the batch
    changed (the file count).
    """
    from clacoto_tools.ai_.ai_face import ai_face_centroid
    # ⚠ We take ALL the batch's frames, not only `*.png`. While only pngs were taken,
    # whatever lay in the folder in that format became the judge: one persona had three
    # FOREIGN faces among a hundred of its own jpgs, and similarity was measured to
    # them. Measurement: the cosine between such a "judge" and the persona's real
    # centroid — 0.245, that is, they look into different directions, and all the runs'
    # grades had been about nothing.
    files = sorted(p for p in Path(folder).iterdir()
                   if p.is_file() and p.suffix.lower() in COMFYUI_GEN_FACE_EXTS)
    cache = Path(folder) / 'centroid.json'
    if cache.exists():
        got = json.loads(cache.read_text())
        if got.get('files') == len(files):
            return got
    got = ai_face_centroid(files)
    got['files'] = len(files)
    cache.write_text(json.dumps(got, ensure_ascii=False) + '\n')
    return got


def _swap_render(box, long_side):
    """The pattern's render size: its proportions, the long side `long_side`, /16.

    The 16 multiple is VAE stride 8 x flux patch 2; the aspect is kept because flux
    is built on 2D RoPE and a native aspect ratio, and an oval stretched into a
    square and squeezed back returns a face of another shape.
    """
    bw, bh = int(box[2]) - int(box[0]), int(box[3]) - int(box[1])
    k = long_side / max(bw, bh)
    w = max(16, int(round(bw * k / 16)) * 16)
    h = max(16, int(round(bh * k / 16)) * 16)
    return w, h


def _gen_alive(base):
    """Wait for the farm's app to be alive (system_stats answers) and return GiB free."""
    deadline = time.monotonic() + COMFYUI_GEN_FREE_WAIT
    while True:
        try:
            r = httpx.get(f'{base}/system_stats', timeout=10)
            if r.is_success:
                return r.json()['system']['ram_free'] / 2**30
        except httpx.TransportError:
            pass
        if time.monotonic() > deadline:
            raise TimeoutError(f'the farm {base} did not come alive within {COMFYUI_GEN_FREE_WAIT:.0f} s')
        time.sleep(2)


def _wf_fill(node, values):
    """Replace string marker values (and substrings inside) across the whole JSON."""

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, str):
            for m in COMFYUI_GEN_MARKERS:
                if m in x:
                    return values[m] if x == m else x.replace(m, str(values[m]))
        return x
    return walk(node)


def _wf_set(node, path, value):
    """Pointwise: node.input = value, a path like 'node_id.input' (for workflows
    without markers, where the input just needs rewriting)."""
    nid, field = path.rsplit('.', 1)
    node[nid]['inputs'][field] = value


def _run_one(wf, scene, out, base, seed, need=0.0, timeout=COMFYUI_GEN_TIMEOUT,
             farm_ssh='', farm_container='', remote=COMFYUI_GEN_REMOTE):
    """One /prompt -> /history -> /view run; frames to disk, manifest lines.

    need>0 — the GB the task will roughly eat: the memory is already unloaded
    (`comfyui_gen_free` higher up the stack) and this still does not fit together
    with the margin — refusal, without sending (GB10 unified memory, overflow
    drops the whole farm). The farm's app restarts mid-run and wipes its own
    queue/history — the graph is resent (_gen_await), the run reaches the end
    instead of dying with Connection refused."""
    if need:
        free = httpx.get(f'{base}/system_stats', timeout=30).json()['system']['ram_free'] / 2**30
        if free < need + COMFYUI_GEN_MEM_MARGIN:
            raise RuntimeError(f'the farm has {free:.0f} GB free, the task needs '
                               f'≥{need + COMFYUI_GEN_MEM_MARGIN:.0f} — not sending')
    for n in wf.values():  # API form: every node carries class_type
        if '_cls' in n:
            n.setdefault('class_type', n.pop('_cls'))
    done = _gen_await({'prompt': wf, 'client_id': str(uuid.uuid4())}, base,
                      time.monotonic() + timeout, timeout)
    rows = []
    for o in done.get('outputs', {}).values():
        for img in o.get('images', []):
            b = httpx.get(f'{base}/view', params={k: img[k] for k in
                             ('filename', 'subfolder', 'type')}, timeout=60)
            b.raise_for_status()
            rows.append(_save(b.content, Path(img['filename']).suffix or '.png',
                              out, scene, seed))
            if farm_ssh and img.get('type') == 'output':
                # the frame is already in the project — it no longer lies on the farm
                _farm_sh(farm_ssh, farm_container, 'rm -f '
                         + str(Path(remote) / img['subfolder'] / img['filename']))
    return rows


class _GenLost(RuntimeError):
    """The farm's app restarted and wiped the graph from its memory; we resend."""


def _gen_await(body, base, deadline, timeout):
    """Sends body to /prompt and waits for the pid in /history; survives connection
    breaks and app restarts: we spin in the gap, and if the graph vanished from a
    live farm (queue clean, absent in history) — we resend, until we hit the deadline."""
    while True:
        try:
            r = httpx.post(f'{base}/prompt', json=body, timeout=60)
            if r.status_code != 200:
                raise RuntimeError(f'/prompt {r.status_code}: {r.text[:500]}')
            pid = r.json()['prompt_id']
            while True:
                h = httpx.get(f'{base}/history/{pid}', timeout=30).json()
                if pid in h:
                    entry = h[pid]
                    st = entry.get('status', {})
                    if st.get('status_str') != 'success':
                        msgs = st.get('messages', [])
                        if any(m[0] == 'execution_interrupted' and
                               not m[1].get('exception_message') for m in msgs):
                            # taken off the queue by someone else's hand, no fault of ours — resend
                            raise _GenLost(f'the farm interrupted the run {pid[:8]}')
                        raise RuntimeError(f'workflow {pid}: '
                                           f'{json.dumps(st, ensure_ascii=False)[:400]}')
                    return entry
                q = httpx.get(f'{base}/queue', timeout=30).json()
                if pid not in [it[1] for it in q['queue_running'] + q['queue_pending']]:
                    raise _GenLost(f'the graph vanished from the farm (pid {pid[:8]})')
                if time.monotonic() > deadline:
                    raise TimeoutError(f'ComfyUI did not finish {pid} within {timeout} s')
                time.sleep(2)
        except (_GenLost, httpx.TransportError) as err:
            if time.monotonic() > deadline:
                raise TimeoutError(f'within {timeout} s the farm did not do the task: {err}') from err
            time.sleep(5)  # the farm's app is restarting — wait and resend


def _save(data, ext, out, scene, seed):
    """EXIF off, the name — the content's hash, the extension as the farm file's."""
    d = Path(out)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / ('_gen_raw' + ext)
    tmp.write_bytes(data)
    subprocess.run(['exiftool', '-all=', '-overwrite_original', str(tmp)],
                   check=True, capture_output=True)
    name = hashlib.sha256(tmp.read_bytes()).hexdigest()[:32] + ext
    tmp.rename(d / name)
    row = {'file': name, 'scene': scene['id'], 'seed': seed,
           'nsfw': scene['nsfw'], 'face_on': scene.get('face_on', True),
           'score': None, 'pass': None}
    mp = d / 'manifest.json'
    man = json.loads(mp.read_text()) if mp.exists() else []
    man.append(row)
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=1) + '\n')
    return row


def _comfy_gen_qa(rows, out, anchor, det=COMFYUI_GEN_QA_DET,
                  qa_pass=COMFYUI_GEN_QA_PASS):
    """Crop the frames with a face against the anchor: score/pass — into the lines and the manifest.

    It cuts the face by the crop and grades it with the same det it cut with — the same
    chain similarity was measured by by hand, else the driver and the person see different
    numbers.
    """
    import tempfile
    from clacoto_tools.ai_.ai_face import ai_face_crop, ai_face_score
    by_file = {}
    mp = Path(out) / 'manifest.json'
    if mp.exists():
        by_file = {r['file']: r for r in json.loads(mp.read_text())}
    with tempfile.TemporaryDirectory() as td:
        for r in rows:
            crop = Path(td) / (Path(r['file']).stem + '.png')
            try:
                ai_face_crop(Path(out) / r['file'], crop, det_size=tuple(det))
                s = ai_face_score(crop, anchor, det_size=tuple(det))
            except (ValueError, OSError):
                s = 0.0  # the face was not found — this is the frame's failure, not the batch's crash
            ok = s >= qa_pass
            r['score'], r['pass'] = s, ok
            if r['file'] in by_file:
                by_file[r['file']].update({'score': s, 'pass': ok})
    if by_file:
        mp.write_text(json.dumps(list(by_file.values()), ensure_ascii=False,
                                  indent=1) + '\n')


def _farm_sh(host, container, sh):
    """One command inside the farm container (ls/cat/rm of finished files); stdout."""
    return subprocess.run(['ssh', host, f'docker exec {container} sh -c "{sh}"'],
                          capture_output=True, text=True, check=True).stdout


def _farm_pull(host, container, remote, rel, out, name):
    """The farm's finished file — into the project and erase there: the farm is not a warehouse of finished goods."""
    p = Path(out) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(subprocess.run(
        ['ssh', host, f'docker exec {container} cat {Path(remote) / rel}'],
        capture_output=True, check=True).stdout)
    _farm_sh(host, container, f'rm -f {Path(remote) / rel}')
    return p


def _comfyui_gen_cli_run(ns):
    """The CLI `run` branch: the selected scenes through `comfyui_gen_batch`."""
    if not ns.out:
        raise SystemExit('error: run needs --out (a directory for the frames)')
    scenes = json.loads(Path(ns.scenes).read_text())
    if ns.scene:
        scenes = [s for s in scenes if s['id'] == ns.scene]
    qa_det = (tuple(int(v) for v in ns.qa_det.split(','))
              if ns.qa_det else COMFYUI_GEN_QA_DET)
    rows = []
    for s in scenes:
        rows.extend(comfyui_gen_batch(ns.workflow, s, ns.out, base=ns.base,
                                    persona=ns.persona, anchor=ns.anchor or None,
                                    anchor_input=ns.anchor_input,
                                    seed=ns.seed, n=ns.n, denoise=ns.denoise,
                                    qa_anchor=ns.qa_anchor, qa_det=qa_det,
                                    farm_ssh=ns.farm_ssh,
                                    farm_container=ns.farm_container,
                                    reuse=ns.reuse))
    return rows


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='run the workflow of a persona over a scene (or all scenes).')
    parser.add_argument('command', choices=['free', 'model', 'run', 'train', 'swap'],
                        help='free — unload the model cache of the farm; model — upload '
                             'the lora asset into the models of the farm and restart it; run — '
                             'run the scenes; train — train a lora on the files; '
                             'swap — put the face of the lora onto finished photos')
    parser.add_argument('--workflow', default='', help='API-JSON workflow')
    parser.add_argument('--scenes', default='',
                        help='scenes.json of the persona directory (a scene list)')
    parser.add_argument('--scene', default='', help='id of one scene; empty — all')
    parser.add_argument('--persona', default='', help='the prompt prefix (the name of the persona)')
    parser.add_argument('--files', nargs='*', default=[],
                        help='dataset frames for train; the lora asset for model; '
                             'photos for swap')
    parser.add_argument('--mode', default='face',
                        choices=('face', 'face_hair', 'head_neck'),
                        help='swap: how wide the pattern is (face only / '
                             'with hair / head with neck)')
    parser.add_argument('--anchor', default='', help='the anchor file, if the workflow asks')
    parser.add_argument('--face', default='',
                        help='swap: the face of the persona — a file or a patches directory '
                             '(for a directory the tool takes the cleanest for the '
                             'pose of the frame itself); the finished patch is graded against '
                             'it; empty — against the cut original face')
    parser.add_argument('--anchor-input', default='',
                        help='"node.input" for a workflow without the __ANCHOR__ marker')
    parser.add_argument('--qa-anchor', default='',
                        help='the anchor face for score/pass; a failure — the same run at seed+1000')
    parser.add_argument('--qa-det', default='',
                        help=f'detection "W,H" for score/pass (empty — '
                             f'{COMFYUI_GEN_QA_DET[0]},{COMFYUI_GEN_QA_DET[1]})')
    parser.add_argument('--base', default='http://127.0.0.1:8188', help='the ComfyUI address')
    parser.add_argument('--out', default='', help='the persona directory for frames (run)')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--n', type=int, default=1, help='frames per scene')
    parser.add_argument('--denoise', type=float, default=1.0,
                        help='the change strength of the base frame: for swap — the face stage '
                             '(the first FaceDetailer in the graph)')
    parser.add_argument('--detail', type=float, default=0.22,
                        help='swap: the strength of the second FaceDetailer stage (texture), '
                             'not changing geometry')
    parser.add_argument('--hf', type=int, default=0,
                        help='swap: how many finest pyramid levels take the texture '
                             'of the frame (0 — the patch at all levels)')
    parser.add_argument('--render', type=int, default=COMFYUI_GEN_SWAP_RENDER,
                        help='swap: the long side of the pattern render (its proportions '
                             'are kept, the size is a multiple of 16)')
    parser.add_argument('--steps', type=int, default=20, help='swap: sampler steps')
    parser.add_argument('--lora', type=float, default=1.0,
                        help='swap: the strength of the face lora in the graph')
    parser.add_argument('--grain', type=float, default=1.0,
                        help='swap: the grain multiplier (1.0 — exactly to the skin of the frame, '
                             '0 — do not lay)')
    parser.add_argument('--feather', type=float, default=0.0,
                        help='swap: the mask feather in PIXELS (0 — from the face height)')
    parser.add_argument('--no-parts', action='store_true',
                        help='swap: do not ask vision what is in the pattern besides the face')
    parser.add_argument('--fit', type=float, default=0.0,
                        help='swap: how much of the REMAINING tone mismatch to fix '
                             'beyond the threshold (0 — only the excess, '
                             '1 — the full shift to the skin of the frame)')
    parser.add_argument('--reuse', action='store_true',
                        help='do not unload the models of the farm if memory already '
                             'suffices: for a frame batch on one graph this saves '
                             'a 17 GB reload per frame')
    parser.add_argument('--qa-pass', type=float, default=COMFYUI_GEN_QA_PASS,
                        help='the acceptance cosine threshold; 0 — never reseed the run '
                             '(on a face of a hundred pixels a shared 0.5 is unreachable)')
    parser.add_argument('--budget', default='512x512',
                        help='train: the area budget "HxW": a patch beyond it would squeeze proportionally, '
                             'inside — the native size, a multiple of 16')
    parser.add_argument('--farm-ssh', default='',
                        help='the ssh host of the farm; with it the finished files (lora, frames) are pulled off the farm into --out and erased there')
    parser.add_argument('--farm-container', default='',
                        help='the name of the ComfyUI container on the farm')
    ns = parser.parse_args()
    try:
        if ns.command == 'model':
            for name in comfyui_gen_model(ns.files, ns.base, ns.farm_ssh,
                                        ns.farm_container):
                print(name)
            print('on the farm')
            raise SystemExit
        if ns.command == 'free':
            # A newline inside an f-string is 3.12+ syntax, and project images
            # stand on python:3.11-slim: there it is a `SyntaxError` when importing
            # the whole module. Compute the value in advance.
            free = comfyui_gen_free(ns.base, ns.farm_ssh, ns.farm_container)
            print(f'free {free:.1f} GiB')
            raise SystemExit
        if ns.command == 'train':
            w, h = (int(v) for v in ns.budget.lower().split('x'))
            got = comfyui_gen_train(ns.workflow, ns.files, base=ns.base,
                                  caption=ns.persona, seed=ns.seed, budget=(w, h),
                                  steps=ns.steps, out=ns.out, farm_ssh=ns.farm_ssh,
                                  farm_container=ns.farm_container)
            print(*(str(p) for p in got) or ['trained'])
            if got:
                print('trained')
            raise SystemExit
        if ns.command == 'swap':
            if not ns.out:
                raise SystemExit('error: swap needs --out (a directory for the photos)')
            det = (tuple(int(v) for v in ns.qa_det.split(','))
                   if ns.qa_det else COMFYUI_GEN_QA_DET)
            got = comfyui_gen_swap(ns.files, ns.workflow, ns.out, base=ns.base,
                                 persona=ns.persona, mode=ns.mode, face=ns.face,
                                 denoise=ns.denoise, detail=ns.detail,
                                 hf=ns.hf, render=ns.render, steps=ns.steps,
                                 lora=ns.lora, grain=ns.grain,
                                 feather=ns.feather, parts_ask=not ns.no_parts,
                                 qa_pass=ns.qa_pass, fit_full=ns.fit,
                                 reuse=ns.reuse,
                                 seed=ns.seed, qa_det=det,
                                 farm_ssh=ns.farm_ssh,
                                 farm_container=ns.farm_container)
            for r in got:
                print(r['file'], r['scene'], r['seed'], r['score'], r['pass'],
                      'grain', r['grain']['now'], 'mask', r['mask']['cover'])
            raise SystemExit
        rows = _comfyui_gen_cli_run(ns)
        for r in rows:
            print(r['file'], r['scene'], r['seed'], r['score'], r['pass'])
    except (ValueError, KeyError, OSError, RuntimeError,
            httpx.HTTPError) as err:
        raise SystemExit(f'error: {err}')
