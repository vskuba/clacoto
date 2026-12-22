# Frame probe — zone medians, outside diff and patch seam in numbers

> Compare a composite with its source by named zones, check that nothing outside the paste area
> changed, and measure the jump at the patch border without opening an image editor.

Search: measure zones of a composite frame, what changed between source and composite, patch edge jump in numbers, zone medians of a face

## 1. Purpose

Rounds argue "the face is yellow" or "the square shows" by eye. `image_probe_diff` returns zone
medians of the composite and the original, their delta, the maximum difference outside the paste
box (must be 0) and the maximum jump in a 2 px band at the border. Zones are built from the same
geometry the face mask uses.

## 2. How to run

```bash
python3 -m clacoto_tools.image_.image_probe composite.png --source original.png \
    --box 100,100,400,500
python3 -m clacoto_tools.image_.image_probe composite.png --source original.png \
    --box 100,100,400,500 --kps '[[200,220],[260,220],[230,280],[205,340],[255,340]]'
```

```python
from clacoto_tools.image_.image_probe import image_probe_zones, image_probe_diff

zones = image_probe_zones((100, 100, 400, 500), kps)
report = image_probe_diff('composite.png', 'original.png', box=(100, 100, 400, 500), kps=kps)
```

## 3. How it works

`image_probe_zones(box, kps=None, body=0.45)` returns named rectangles: without points `top`,
`core`, `bottom`; with five face points `above_oval`, `forehead`, `cheeks`, `below_oval`,
`body_zone`. `image_probe_diff` takes the RGB median of each zone over the interquartile
brightness range, so a few dark glyphs do not move the value. `outside` is the max absolute
difference outside the box, `seam` the max difference in the first two rows inside its top border.

## 4. Known problems

1. **`outside` must be strictly 0** for a patch that promises "outside the mask the frame is byte
   identical"; any other value is a tool defect, not a tolerance.
2. **A large `seam`** means the mask cut through live content; the feather should smooth it.
3. **Zone rectangles depend on the face pose.** Draw them with `image_hotspot_overlay` before
   trusting a comparison; a tilted head moves the cheek window onto the eye.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          211b5ffd
image_probe   3ca6d068  unverified
-->
