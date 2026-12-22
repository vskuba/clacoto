# image_grain — grain and focus: why the patch looks "painted"

> The tone is fitted, the geometry is right, the seam is invisible — and the eye says "painted".
> The reason is not in the face but in the texture: the generator gives a sterile pixel, and next to it
> lies real skin with sensor noise, JPEG traces and pores.

Search: grain and focus of a patch, why a patch looks painted, match texture to real skin, measure noise and sharpness

## 1. Purpose

Measure grain and focus so a generated patch stops looking painted.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.image_grain measure frame.jpg --box 347,229,499,435
PYTHONPATH=. python3 -m clacoto_tools.image_.image_grain match patch.png --out done.png \
```

## 3. How it works

### 3.1 What is measured

| Call | Returns |
|-------|--------|
| `image_grain_measure(path, box, mask, scale_to)` | `sigma` (noise per BGR channel, Immmerkaer's estimate), `sharp` (Laplacian variance), `luma`, `n`, **`box`** and **`scale`** — where and at what scale it was measured |
| `image_grain_ref(photo, box, skin)` | a window of REAL skin near the face: `box`, `skin_part`, `sharp`, `luma`, `face_luma` |
| `image_grain_match(patch, out, want, ref, ref_box, strength)` | `before` / `after` / `want`, `added` (where the grain came from), `blurred` |

Call order: find the window (`ref`) → measure it (`measure`) → pull the
patch up (`match`). The very same window is worth handing to the tone fitting too: the skin the
color levels by, and the skin the grain levels by, must be one and the same.

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.image_grain measure frame.jpg --box 347,229,499,435
PYTHONPATH=. python3 -m clacoto_tools.image_.image_grain match patch.png --out done.png \
    --ref frame.jpg --ref-box 270,226,338,277
```

### 3.2 ⚠⚠ Comparing measurements from frames of different resolution without `scale_to` is FORBIDDEN

Both `sigma` and `sharp` count frequency **in pixels**. The same skin on
a large frame is stretched over more pixels and lands in another frequency band —
the number changes from the scale, not from the skin. The measurement on which this was caught (one
face, one recipe, different birth resolutions):

| birth | `sharp` as is | `sharp` on a common yardstick |
|---|---:|---:|
| 1536 | 839 | **203** |
| 2048 | 941 | **160** |
| her real photo | 27.7 | 27.7 |

Raw numbers say "on 2048 there is more texture", the reduced ones — "less", and right
are the reduced ones: by eye on 2048 the skin is smoother. The conclusion from raw numbers would be
the opposite of the truth.

`scale_to` — the width to bring the window to BEFORE counting. Take it by the
smallest window of the batch: reduction only shrinks, a stretched window measures
interpolation (a window finer than the yardstick stays as is and is marked `small`).

⚠ **`box` and `scale` are returned deliberately.** A yardstick must say where and at
what scale it measured — otherwise the number cannot be checked by eye. Check it like this:
`image_hotspot_overlay(path, rects=[], boxes=[got['box']])`. The skin-measurement window
once stood for half a year not on a cheek but on an eye, and was caught only by drawing.

### 3.3 Grain is taken from the frame, not synthesized

The residue of real skin after a light blur carries the spectrum of this camera and this
compression. White noise lays down as even sand and reads just as fake as
smoothness does — it remains only as a fallback (`added: 'гаусс'`) when no skin nearby
was found, and the verdict tells about it.

## 4. Known problems

1. **A tile by repetition gives a line.** The reference window is 68 px, the patch 152 px — at
   the joint there is a break, and it lay across the face as an even vertical line exactly at x=68.
   The tile must be **mirrored**: a mirrored block's edges match themselves.
2. **Scaling grain by `std` is forbidden.** A frame's grain is correlated
   (demosaic, JPEG), its `std` exceeds the Immmerkaer sigma times over: the patch
   fell short twofold — 1.47 instead of the target 2.1. The scale is counted by THE SAME estimator
   as the target.
3. **Skin is not recognized by chroma alone.** Chestnut hair's chroma is almost
   like warm skin's: hair `[55,37,27]` passed the check and dragged the reference into the
   hairstyle. Only brightness divides them — the `IMAGE_GRAIN_SKIN_BAND` corridor around
   the skin's brightness.
4. **The face's brightness is the brightness of its SKIN, not the median of the pattern.** In the pattern
   half of the pixels are hair and shadow: the median gave 48 with skin at 79, and the search
   for "skin in the same light" went exactly into the hair.
5. **Grain is laid AFTER bringing to the frame's scale.** Grain laid before the resize
   is erased by the resize — the same smoothness comes back.
6. **Sharpness is brought only downward.** Unsharp upward draws halos along the contour,
   and they are as much a sign of a fake as smoothness.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0d719d55
image_grain   56704569  unverified
-->
