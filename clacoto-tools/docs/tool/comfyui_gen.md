# comfyui_gen — a batch of a person's frames through the ComfyUI API

> The driver executes someone else's graph: a workflow API-JSON with markers, a memory gate before
> sending, the finished file — into the project, nothing extra stays on the farm.

## 1. Contract

* the workflow — API-JSON sitting with the person; the markers `__PROMPT__` / `__ANCHOR__` / `__SEED__` /
  `__DENOISE__` / `__FACE__` / `__DETAIL__` are filled by the driver; `_mem` as a top-level key —
  the appetite in GiB, mandatory.
* The gate: memory is always cleared before sending via `comfyui_gen_free` (free is always
  there, a lower figure is held only by the ComfyUI model cache, not by neighbors; no `/free` handle — the tool
  itself restarts the container and waits for a live `system_stats`), and only then, if free
  `< _mem + COMFYUI_GEN_MEM_MARGIN (0.3)` — refusal, without sending. The GB10's
  unified memory: a task that just fit into memory brings down the whole farm along with other people's
  processes.
* `--base` is always explicit: the caller knows the farm's address, the module knows no hosts.
* The farm is production, the project is the warehouse: with `--farm-ssh/--farm-container` the finished
  result (the train's lora, the run's frames) is downloaded into `--out` and erased on the farm;
  without them it silently stays on the farm.

## 2. Frame size against memory — facts of runs

The training appetite — the frame's area × the number of latents in the batch, not "the model overall"
(free — after `comfyui_gen_free`, at the neighbors' current load):

| Task | Frame area | Free at the gate | Outcome |
|--------|---------------|-------------------|-------|
| train flux1-dev-fp8, patches @ 768×1024 (0.79 MP/frame, 0.36 GB/frame) | ~24 frames | 93.5 | `torch.OutOfMemoryError`, never reached SaveLoRA |
| train the same @ 384×384 (0.15 MP/frame) | the same patches | 92–94 | 300 steps reach SaveLoRA |
| run portrait 896×1152 (`_mem: 45`) | one frame | 47.6 | passed |

Flux is built on the native aspect (2D RoPE): the dataset loads whole via
LoadImageTextDataSetFromFolder into an input subfolder named after the person, each frame
is Vae-encoded by its own, and TrainLoraNode drives the whole list of latents of DIFFERENT shapes
(the node's multi-res; LatentBatch required the same size and crippled face proportions
until it failed to reach SaveLoRA). The driver only rounds the dimensions up to multiples of 16
(VAE stride 8 × flux patch 2) and would scale down proportionally beyond the area budget
`--budget` — inside the budget the frame goes at its native size (extra area — someone else's
GiB from someone else's neighborhood).

## 3. Swap: the pattern goes into the graph, the assembler reassembles back

Into the graph, via the `__ANCHOR__` node, goes **the face pattern**, not the whole frame: a whole photo
flattened to ~512² leaves the face ~150 px and sharpness 1.6 against 172 of the branch
(2026-09-15). The render goes **in the pattern's proportions** (`--render` — the long side,
a multiple of 16): flux is built on 2D RoPE and the native aspect, and an oval stretched into a
square and squeezed back comes back as a face of a different shape.

Reassembly back — four stages, and their order is rigid:

| Stage | By what | Why here |
|--------|-----|--------------|
| 1. into the frame's scale | Lanczos to the box size | grain laid down BEFORE compression is erased by compression |
| 2. tone | `ai_look_fit` to the frame's skin (`--fit`) | the face must match the neck and shoulders |
| 3. texture | `image_grain_match` | the generator returns a sterile pixel: sigma 0.37 against 2.1 of adjacent real skin (measurement 3095684) |
| 4. inlay | `ai_mask_face` + `ai_face_paste` | the 106-point contour minus occlusions; outside the mask the frame is byte for byte |

The tone-fit gate (`ai_look_fit` fixes only the excess beyond the core's spread)
guards likeness but leaves the face warmer than the adjacent skin — measurement 3095684:
minus 26 in blue against the real skin next to it. How much of the remainder to fix is
decided by `--fit` (0 — as it was, 1 — full shift): on a frame where face and body are in
one light, the difference is visible to the eye sooner than to the number.

Stages 2 and 3 aim at the same window of real skin next to the face
(`image_grain_ref`), not a band "under the chin": hair can be under it, and then
the face is fitted to the tone of the HAIR (measurement 3095684: the target came out [72,45,28] — that is
hair, the face went into an orange shadow). The window is searched by chromaticity AND luminance: chestnut
hair has chromaticity close to warm skin's, only luminance separates them.

The mask — a contour over 106 points (`ai_landmark_dense`) minus occlusions
(`ai_mask_occlusion`). The old dispute "an ellipse over kps or the box's rectangle"
(0.305 against 0.689) was a dispute of two wrong shapes: the rectangle erases strands lying
across the face, the ellipse cuts across the cheekbones. What tells occlusion from a facial
feature is not brightness but connectivity: a strand stretches beyond the oval's border, an eyebrow and lips lie
whole inside.

The verdicts — into the manifest: `probe`, `gen_score` (the graph before compositing) and `score` (after),
`score_set` (cosine to the batch centroid, `was`/`now`/`ceiling` — an honest scale:
−0.14 for a foreign face of the frame, 0.78 is the ceiling of the person's own photos), `fit`,
`grain` (was/became/target and where the grain came from), `mask` (cover/occluded/fallback),
`integrity`. The check's detection — the same `COMFYUI_GEN_QA_DET` (320): on the full frame
a detection larger than det_size drops score to 0 (measurement 2026-09-14: 0.0 at det 1024
against 0.671 at 320). The acceptance threshold — a `--qa-pass` parameter, not a constant: on
a hundred-pixel face a general 0.5 is physically unreachable, and a run would be resed
blindly.

⚠ The branch through FaceDetailer (graph `swap_pulid.json`, Impact-Pack + Impact-Subpack,
`bbox/face_yolov8m.pt` in `models/ultralytics/`) remains working: there the crop, the mask
and the inlay live inside the node. It is appropriate on a large face; on a hundred-pixel face
its `guide_size` 1024 asks a lora trained on 512 for details it never
saw.

## 4. The artifact from the farm: the name cannot be guessed from HTTP

SaveLoRA writes `{prefix-subfolder}/{stem}_{steps}_steps_{NNNNN}_.safetensors`, where
NNNNN is the global file counter in the outputs, not the seed; the train graph's history has
`outputs: {}` (SaveLoRA is not an output node), from `/view` the name is unknowable. So the artifact
fetch is `ls`/`cat`/`rm` inside the farm's container by the SaveLoRA node's `prefix`, not
http. Into the project the file goes under a clean name `{stem}.safetensors` — the step counter
in an asset's name is not needed.

## 5. Before every send — `comfyui_gen_free` (also `comfyui_.comfyui_gen free`)

1. Evict the model cache: `comfyui_gen_free()` sends `POST /free {unload_models,
   free_memory}`; free memory is always ~93 GiB, a lower figure only comes from past runs' cache. There is nothing to
   wait to "free by itself".
2. If this ComfyUI has no `/free` handle or it did not answer — the same tool
   restarts the container (`--farm-ssh/--farm-container`) and waits for `system_stats`=200.
3. The handle is useful by itself before `train`/`run` from a foreign environment: a fresh
   lora under the same path will not be reloaded without a cache eviction (LoraLoader keys by path).

## 5. Accepting a collection: the manifest is a journal, the demand is state

`comfyui_collection_status(person's directory)` stitches `scenes.dataset.json` (what should be)
with `collection/manifest.json` (what was generated) and answers in one line: how many scenes are
closed, which are failed with what best score (to finish off with seed+1000), which frames are
missing entirely. It cannot and must not rescore anything — the verdict is built on ready
`score/pass` from the rows; a scene without a face (`face_on=false`) needs no score, there any
row closes it.

## 3.1. Accepting a patch: what exactly is measured

A manifest row is not a journal but an acceptance form: by it a frame is accepted or
rejected without opening it. Six groups, and they answer different questions.

| Field | Question | Good when |
|------|--------|--------------|
| `integrity.outside` | is the frame touched outside the mask | **strictly 0**. Not a threshold but an invariant: any other value is a tool defect |
| `integrity.seam` | is the border visible | units; tens mean the mask cut through live content |
| `score_set` (`was` → `now`, `ceiling`) | **did the face change and into whose** | the share of the path `(now − was)/(ceiling − was)`; there is no absolute threshold — each person has their own ceiling |
| `score` | cosine to the chosen anchor | secondary: it also carries the anchor's camera angle |
| `fit.before` → `fit.after` | did the tone hit the frame's skin | per-channel difference — units; tens in blue read as "a face from another frame" |
| `grain.now` against `grain.want` | is the skin sterile | corridor 0.8–1.25 of the reference |
| `grain.skin_part`, `grain.from` | what was used as the benchmark | `skin_part ≥ 0.5` and `from: 'кадр'`; `'гаусс'` means no skin was found nearby |
| `mask.fallback`, `mask.occluded` | did the occlusions work | `fallback: false`; `occluded = 0` on a frame with a fringe — the threshold did not fire |

What the numbers do not catch and what is looked at by eye: **mimics and pose** (denoise changes them
along with the face), preservation of strands over the face, absence of a pattern or line on
the skin (grain-tile traces), the face's silhouette inside the original contour.

## 3.2. Where on the face to measure: zones from points, not shares of the box

`ai_landmark_zones(kps)` returns windows of four zones — `cheek`, `forehead`,
`nasolabial`, `eye_corner` — in the frame's absolute coordinates. Pure geometry
over five points: whoever already has `kps` (`ai_face_centroid`, `ai_face_crop`)
does not pay for a second detector pass.

⚠⚠ **These windows cannot be set as shares of the face's box, tempting as it is.**
The box does not rotate its axes, and on a tilted head the point "0.25 width, 0.62
height" leaves the cheek **onto the eye**: eyelashes go into the texture measurement, the
whites of the eye into the color reference. The error is systematic, not noise: selfies are almost always
tilted, generations almost always upright, and an eyelash gets compared with a cheek. That is how
the skin measurement lived for half a year in AnotherAi, and it was caught only by drawing the window
over the face.

⚠ There is deliberately no chin among the zones: the vertical measure "eyes→mouth" compresses
when the head is raised (0.96 of the inter-eye against 1.13 of an upright frame), and the zone
slides onto the jaw. Below the mouth there are no five points — there is nothing to prop the guess with.

**Check a window by drawing it, not by trusting it:**

```python
from image_.image_hotspot import image_hotspot_overlay
image_hotspot_overlay(path, rects=[], boxes=list(zones.values()),
                      labels=list(zones), points=face['kps'], out='check.png')
```

`boxes` takes the `(x0, y0, x1, y1)` tuple — the same one as in `crop`,
`image_grain_measure(box=…)` and the zones themselves; `points` draws the landmarks the
window was built from. One picture answers both "is the window in place" and
"why it is there".

## 3.3. Looking at a frame by eye: `ai_face_view`

`ai_face_crop` crops **without resizing** — its contract is "exactly these pixels,
the generator pays only for them". For the human eye the reverse contract is needed: the same size
on screen whatever the source, otherwise two frames are compared by scale, not by skin. That is
`ai_face_view(path, out, width=900)` → `{'out','box','face_px','scale','small'}`.

⚠ `face_px` is the face's width IN THE SOURCE, and `small: True` means the crop
had to be ENLARGED. Texture cannot be judged from such a picture: the enlargement
draws its own.

## The cost of a run: where the time actually goes

Measurement 2026-09-15 (swap of one 800×1200 frame, render 560×768): the sampling
itself — minutes, but standing next to it are two expense items dearer than it.

| Item | Was | Cured by |
|--------|------|-------------|
| anchor and centroid ranking: detection over 209 patches on CPU **every run** | 8–15 minutes | the `anchors.json` and `centroid.json` caches next to the batch (recompute only when the file count changes) |
| `FaceAnalysis` raises the whole pack — detection, 2d106, 3d68, gender-age, embedding | ×5 model runs per frame | `_face_app(..., modules=('detection','recognition'))` where only the cosine and the box are needed |
| evicting the model cache before EVERY send (`comfyui_gen_free`) | a flux reload (17 GB) per run | the deliberate price of the memory gate: the farm is shared. For a series of runs in a row over one graph — a candidate for revision (check `ram_free` before eviction) |

## Rakes

1. **The counter in the lora's name ≠ seed** — an old artifact differs from a fresh one only by
   names, silently download a blank; ls by stem only.
2. **The lora was updated, but there was no restart** — LoraLoader returns the cache by path, generation
   runs with the old face, the manifest does not see it.
3. **`_mem` without a measurement** — 768×1024 training fell OOM at 93.5 free: the gate
   is not assembled from thin air, the number is taken from actual runs (the table in §2).
4. **The intermediate was forgotten to be erased** — the farm clogs with pngs of past runs; what was
   downloaded into the project does not live on the farm.
5. **The manifest was read as state** — it is a journal, one row per frame: how many scenes are
   closed and which to finish off is output by `comfyui_collection_status`, not manual row parsing.
6. **Subpack/detector not installed** — in v8 FaceDetailer without ComfyUI-Impact-Subpack does not
   know `UltralyticsDetectorProvider`, and without `models/ultralytics/bbox/face_yolov8m.pt`
   the provider is silently empty — the swap graph does not start at all.

## Checking

```bash
PYTHONPATH=. python3 -m clacoto_tools.comfyui_.comfyui_gen train --help     # import+CLI, the heavy stack is lazy
PYTHONPATH=. python3 -m clacoto_tools.comfyui_.comfyui_collection <person's directory>   # the collection verdict
curl -s <farm>/system_stats | head -c 200                # the farm is alive and what is free
```