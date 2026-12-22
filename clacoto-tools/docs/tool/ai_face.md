# Face in a frame — match, points, pattern, look measurements and local finishing

> One face model (antelopev2) answers all of it: how close a frame face is to an anchor,
> where the eyes, nose and mouth are, how to cut and stitch a patch, what the original skin and
> hair look like, and how to sharpen the finished face back into the frame.

Search: compare a face to an anchor, face points and zones, crop and paste a face patch, measure skin hair light sharpness, sharpen a face patch and stitch it back

## 1. Purpose

`ai_face` matches a batch to one person, cuts a pattern around the face and stitches a generated
patch back. `ai_landmark` gives five points, a dense 106-point mesh and anatomical zones.
`ai_look` measures the source frame and fits a foreign patch to its skin, hair, light and
sharpness. `ai_enhance` adds local detail without the farm. The model is the same one the farm
uses, so measurement and generation look with the same eyes.

## 2. How to run

```bash
python3 -m clacoto_tools.ai_.ai_face score frame.png --anchor anchor.png
python3 -m clacoto_tools.ai_.ai_face crop frame.png --mode face_hair --out pattern.png
python3 -m clacoto_tools.ai_.ai_face paste frame.png patch.png --box 100,80,400,500 --out result.png
python3 -m clacoto_tools.ai_.ai_face check patches/ --anchor anchor.png --min 0.5

python3 -m clacoto_tools.ai_.ai_landmark frame.png --anchor anchor.png
python3 -m clacoto_tools.ai_.ai_landmark frame.png --dense
python3 -m clacoto_tools.ai_.ai_enhance frame.png --out finished.png --box 100,80,400,500
```

```python
from clacoto_tools.ai_.ai_face import ai_face_score, ai_face_centroid, ai_face_crop, ai_face_paste
from clacoto_tools.ai_.ai_landmark import ai_landmark, ai_landmark_dense, ai_landmark_zones
from clacoto_tools.ai_.ai_look import ai_look_probe, ai_look_fit, ai_look_integrity
from clacoto_tools.ai_.ai_enhance import ai_enhance_face

score = ai_face_score('frame.png', 'anchor.png')
centroid = ai_face_centroid(['a.png', 'b.png', 'c.png'])
lm = ai_landmark('frame.png')
zones = ai_landmark_zones(lm['kps'])
```

## 3. How it works

- **Matching.** `check` reads a directory's `manifest.json`, scores every row's `patch` or `file` against the anchor, adds `score` and `pass` to the row and writes the file back.
  `ai_face_score` returns the cosine of the frame face to the anchor; with several
  faces it takes the maximum. No face gives `0.0`. A batch centroid (`ai_face_centroid`) carries
  `coherence`, the median cosine of the patches to it: no result jumps above the ceiling real
  photos of this person reach.
- **Points.** `ai_landmark` returns `kps` and `bbox`; `ai_landmark_dense` adds 106 `points`, a
  `contour` grown upward for the forehead and `pose`. `ai_landmark_pose` returns tilt, turn and
  lift; turn is measured across the face axis, not by the screen, so a tilted head is not read as
  a profile.
- **Patterns.** `ai_face_crop` cuts without resizing; `mode` is `face`, `face_hair` or
  `head_neck`. `ai_face_paste` stitches with an ellipse and a feather; outside the mask the frame
  is byte-for-byte original.
- **Look.** `ai_look_probe(photo, box)` returns `skin`, `skin_std`, `hair`, `hair_cover`, `light`
  and `sharp`. `ai_look_fit` pulls a foreign patch to those measurements, and
  `ai_look_integrity` reports outside diff and seam. `ai_look_parts` and `ai_look_anchor` choose
  an anchor patch by pose and parts.
- **Zones.** `ai_landmark_zones(kps)` returns `cheek`, `forehead`, `nasolabial`, `eye_corner` in
  absolute coordinates. The axes follow the eye line, so tilt does not slide the cheek onto the
  eye. There is deliberately no chin zone: the eyes-to-mouth measure compresses when the head is
  raised.
- **View.** `ai_face_crop` keeps exactly the pixels; `ai_face_view(path, out, width=900)` gives
  the same screen size for any source and reports `face_px` and `small`. If `small` is true the
  crop was enlarged and texture cannot be judged from it.
- **Enhance.** `ai_enhance_face` upscales the face crop, sharpens to the original crop's
  sharpness (not sharper), and stitches back with a wide feather. A foreign `patch` first gets
  tone fitting with `ai_look_fit`.

## 4. Known problems

1. **The cheek window is not a share of the box.** On a tilted head a box fraction slides onto the
   eye and compares eyelashes with skin; use `ai_landmark_zones`.
2. **A deep profile degenerates the five points.** `yaw > 0.45` means the windows are small and
   unreliable; use the dense contour.
3. **Draw the window before trusting it.** `image_hotspot_overlay(..., boxes=list(zones.values()),
   labels=list(zones), points=lm['kps'], out='check.png')` shows whether the zone is in place.
4. **`face_px` is the width in the source**, and `small: True` means enlargement; do not judge
   texture from such a view.
5. **A faceless frame scores 0.0** on purpose; scenes with `face_on=false` require exactly that.
6. **`det_size` must match the crop call** for extreme pose or a small face, otherwise the same
   face is found differently.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          9ff489fc
ai_enhance    eb4e0082
ai_face       7d812da7
ai_landmark   c988e4c5
ai_look       dda0df3e
-->
