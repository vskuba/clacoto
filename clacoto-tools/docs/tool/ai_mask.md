# ai_mask — which part of the frame is ours and which must stay as-is

> A face oval is not yet an answer to "where to lay the patch". Strands lie
> across the face, fingers reach toward the chin, a strap falls on the cheek:
> all of these are closer to the viewer than the face, and the patch must
> go around them.

Search: face mask for a patch, which part of the frame is ours, occlusion mask for stitching, mask around a face contour

## 1. Purpose

Decide which part of the frame belongs to us and which must stay as it is, so a patch goes around hair, fingers and straps.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.ai_.ai_mask frame.jpg --out mask.png --overlay eyes.png
```

## 3. How it works

### 3.1 Calls

| Call | Returns |
|-------|--------|
| `ai_mask_face(photo, contour, out, feather, occlusion, dark, strand)` | gray mask to a file + `{'box','cover','occluded','fallback'}` |
| `ai_mask_occlusion(img, inside, dark, strand)` | boolean occlusion map inside the oval |

`contour` is a polygon from `ai_landmark_dense` (hull over 106 points plus
forehead). The mask goes into `ai_face_paste(..., mask=…)`: measurement and
blending cover exactly one region.

```bash
PYTHONPATH=. python3 -m clacoto_tools.ai_.ai_mask frame.jpg --out mask.png --overlay eyes.png
```

`--overlay` paints the future patch over the frame — this is the only way to
check the mask before a run, and it is cheaper than any run.

### 3.2 Occlusion vs facial feature is told apart by connectivity, not brightness

Brow, eyelash, nostril and lip line are dark too. Subtracting them from the
mask would leave FOREIGN features in the patch: the face would change while
the brows stayed the same.

Topology tells them apart: **a strand comes from the hairstyle and extends
beyond the oval boundary, while a brow lies entirely inside**. So a dark
piece counts as occlusion only if at least `AI_MASK_OUTSIDE` (15%) of its
area lies outside the oval.

Darkness itself is found by two cues:

* thin dark structure — `MORPH_BLACKHAT` with a kernel of `AI_MASK_STRAND_K` (9%)
  of face height: it measures a pixel against its neighborhood, so overall
  dimness of the frame does not disturb the threshold;
* everything darker than `AI_MASK_DARK` (0.62) of the oval's skin median — hair mass.

### 3.3 Guard: occlusions cannot eat the face

Occlusions took more than `AI_MASK_OCCLUDE_MAX` (55%) of the oval — the mask
falls back to the clean oval and says so (`fallback: true`). On a dark frame
the skin median drifts, and the face itself risks becoming an "occlusion";
silently returning an almost empty mask is worse than returning the oval and
telling the truth.

## 4. Known problems

1. **Feather as a fraction of the side.** `feather` here is PIXELS. The old
   fraction 0.2 of the shorter side on a 152 px thumbnail gave a 30 px feather
   — a third of the face. The seam is visible to the eye by absolute blur
   width, not by the frame fraction.
2. **Rectangle or ellipse from five points** — a dispute between two wrong
   shapes (scores 0.689 and 0.305): the rectangle erases strands, the ellipse
   cuts along the cheekbones, leaving a foreign face in the ring.
3. **Face segmentation does not replace this module.** `face_yolov8m-seg`
   gives a silhouette, but a strand lying ON the cheek gets included inside
   the segment — in its eyes that strand is part of the face.
4. **Check the mask by numbers.** `cover` is the frame share under the mask,
   `occluded` is how much the occlusions took. Zero occlusions on a frame with
   a fringe means the threshold did not fire, not that there are no strands.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          8f4e2406
ai_mask       4c1234fe  unverified
-->
