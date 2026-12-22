# Image Pair — comparing a frame pair row by row and splicing a band in

> Two frames of one size: `image_pair_diff_rows` shows **which rows
> and where exactly** differ (the 3×3 grid of `image_diff_zones` is too
> coarse for this), `image_pair_splice` splices a band from the second frame into the artifact —
> when the top was hand-edited and regeneration is forbidden, and the bottom is being
> fixed.

Search: where two frames differ row by row, splice a band between frames, compare two screenshots, patch a frame band

## 1. Purpose

Compare two frames row by row and splice a band from one into the other.

## 2. Commands

```bash
python3 -m clacoto_tools.image_.image_pair diff-rows deployed.webp fresh.webp --thresh 8
python3 -m clacoto_tools.image_.image_pair splice deployed.webp fixed.webp --out deployed.webp --pos 1558
```

## 3. How it works

### 3.1 Comparison: where the manual edits lie

Before overwriting an artifact with regeneration, this is how one looks for what was edited
in it by hand — islets of difference show rows, not "a zone changed":

```bash
python3 -m clacoto_tools.image_.image_pair diff-rows deployed.webp fresh.webp --thresh 8
# -> N pixels, max M, K groups; "rows 1564..1623", "islets: (x0,y0,x1,y1)"
```

`thresh` — a per-channel threshold; consecutive differing rows coalesce into
an interval, `bbox` embraces all islets at once. The same `--axis x` counts by
columns. The threshold is below encoding noise (webp q90 — units), edits and fixes
are visible with a threshold 6–8; deltas below the threshold — "silence", and `pixels`
confirms it with a number.

### 3.2 Splicing: fix the bottom without touching the top

```bash
python3 -m clacoto_tools.image_.image_pair splice deployed.webp fixed.webp --out deployed.webp --pos 1558
```

In `base` the rows from `pos` and below are replaced with `patch`'s rows; above `pos` —
not a byte. The frames are strictly a pair (size and mode), the alpha moves as is,
the format — by `out`'s extension: webp with `quality 90 / method 6` (like the pipeline),
jpg with `quality`. The check of a done splice — the same `diff-rows` at the window's
border: below the seam the differences are exactly the fixed ones, above — zero.

## 4. Known problems

1. **Regeneration over manual edits** — the pipeline does not know that faces and
   numbers in the laid-out artifacts were edited on top; first `diff-rows`
   (the laid-out one against a fresh generation), islets above are manual edits, they
   are spliced back with `splice`, not handed to regeneration.
2. **Bytes ≠ pixels**: webp is rewritten with re-encoding — the top's bytes
   after splice may have shifted, compare pixel by pixel and by tone (`g-b`), not by
   hash.
3. **A pair is strictly a pair** — size and mode must match, an RGBA patch
   cannot be applied to an RGB base (an error, not "the alpha will blur").
4. **A comparison window in a transparency zone** — with frames on a transparent
   underlay, differences below the baked area's border are silently counted black
   on black; the `--rect` window is taken by the content, not by the whole frame.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          10effb3c
image_pair    49d0e95a  unverified
-->
