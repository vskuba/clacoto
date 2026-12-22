# Frame uniqueness — perceptual hashes and feature points

> Code: `clacoto_tools/image_/image_unique.py`. CLI: `python3 -m clacoto_tools.image_.image_unique <before> [after]`.

Search: how distinguishable an edited frame is, perceptual hash and feature points, uniqueness cost, will the original be recognized

## 1. Purpose

Tell frames apart with perceptual hashes and feature points.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_unique before.png after.png
python3 -m clacoto_tools.image_.image_unique before.png   # hashes only
```

## 3. How it works

### 3.1 Why

A frame obtained by editing someone else's photo remains, for search, **the same file**:
a small part of the pixels changes, the rest came from the source. The question "will they
recognize the original in it" is decided not by eye but by measurement.

Two numbers, and both are mandatory, because they pull in different directions: the difference grows
together with the ruining of the frame, and without the second number the first can always be
pushed to the limit by nothing but noise.

### 3.2 What is measured

| What | How | Against what |
|-----|-----|-------------|
| `aHash` | 8×8 thumbnail, threshold by mean brightness | "head-on" duplicates |
| `dHash` | sign of the neighboring pixels' drop | recoloring, brightening |
| `pHash` | low DCT frequencies 32×32 | requantization, noise |
| points | share of matched ORB descriptors | search by fragment, crop |

The hashes are 64 bits each, compared by Hamming distance. **The threshold 10 of 64** is
the usual "different image" boundary in deduplication; below 5 — the same frame with
edits.

Points are needed separately: a hash looks at the frame as a whole and goes blind from a crop, while
descriptors hold onto corners and edges — they survive cropping and rotation and find the
frame where the hash has already given up.

### 3.3 ⚠ What exactly moves these numbers

A measurement on a real frame 2400×3527 (the result of a face swap):

| technique | hash shift | points matched |
|-------|-----------|---------------|
| noise 0.05 | **1.0** | 0.83 |
| brightness 1.06 | **0.0** | 0.95 |
| contrast 1.08 | **0.3** | 0.96 |
| sharpness | **0.0** | 0.87 |
| scale 0.92 | **0.0** | **0.52** |
| crop 7% | **14.7** | 0.28 |
| mirror | **31.0** | **0.08** |

The conclusion worth remembering: **noise and color correction do not change the perceptual hash
at all**. It takes low frequencies and normalizes by mean brightness — noise lives in the
high ones, and an exposure shift goes into the normalization. Geometry works.

The reverse is also true: scale does not move the hash by a single bit, but drops the share of points
twofold. The techniques do not replace each other.

### 3.4 The price: `image_unique_cost`

The difference by itself costs nothing. Next to it always go three numbers by which
you can see what it cost: grain (skin and sensor texture), sharpness and brightness.
Corridors — grain 0.8–1.4 of the original, sharpness not below 0.8: otherwise the frame is "smoother
than the original", and that is the first thing that gives away processing.

⚠ **The very same pixels are compared, not two whole frames.** A crop throws away
edges where sharp background details stand; comparing a cropped frame with the full one, you get
"sharpness ×0.61" not from processing, but from measuring different regions. Therefore
a cropped frame is first located in the original (`matchTemplate`), and then
only its region is compared.

If nothing is found (the frame was redrawn entirely, mirrored, rotated) — the frames are brought to a
common size: coarser, but better than a refusal.

### 3.5 ⚠ The honesty boundary

All of this is about search **by hashes**: deduplication, TinEye-like indexes. Search
**by content** (Google Lens, Yandex) computes deep scene features, recognizes the
frame after a crop, recoloring and requantization, and the numbers here say
nothing about it.

A large distance means "it will not be found by hash", and nothing more. Promising otherwise is
selling false confidence.

## 4. Known problems

* **a frame of pure noise as a fixture.** It has the sigma of a real storm, and
  added noise is invisible against it: the check "noise tears the texture" passes
  in vain (×1.12 instead of ×5.5 on a real frame). A test frame must look
  like a photograph: a smooth background, large shapes, weak grain.
* **an even fill as a fixture.** The opposite extreme: the hash will not diverge from any
  crop, there is nothing to compare.
* **tying a test to one value.** Sensitivity depends on what exactly
  is on the frame's edges: a crop of 10% gave 15.0 on a photograph and 9.3 on a synthetic
  figure. Check the growth and the ratio, not the number.
* **The first DCT coefficient holds the frame's overall brightness.** A median threshold over
  all coefficients shifts from any brightening; the threshold is taken without the first
  coefficient.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bb4cf67b
image_unique  fb37f9a7
-->
