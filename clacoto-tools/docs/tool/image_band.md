# Band locators — where the needed color is in a long frame

> A page frame three screens tall is searched by eye blindly; a colored
> patch (a table header, a divider band) is a ready anchor. A width scan at
> a step finds all rows of this color and glues them into bands — cropping a
> band replaces ten minutes of fussing with crop.

Search: find a color band in a tall frame, locator band in a screenshot, crop a color band, rows of a wanted color

## 1. Purpose

Find the rows of a needed color in a long frame and glue them into bands.

## 2. Commands

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.image_band frame.png f0ead8 --tol 8,8,12 --out /tmp/t8
```

## 3. How it works

### 3.1 How

```python
from clacoto_tools.image_.image_band import image_band_find, image_band_crop

bands = image_band_find('frame.png', (240, 234, 216), tol=(8, 8, 12))
# [(17093, 17126), (17196, 17324)] — the y-ranges of the beige headers, top down
res = image_band_crop('frame.png', '/tmp/t8', color=(240, 234, 216), pad=20)
# /tmp/t8_01.png … — one file per band
```

`ratio` — the share of a row's matched pixels (0.75: the noise of text inside the patch does not
break the band), `pad` — the margin above/below so the block's border lands in the crop.

```bash
PYTHONPATH=. python3 -m clacoto_tools.image_.image_band frame.png f0ead8 --tol 8,8,12 --out /tmp/t8
```

## 4. Known problems

1. **A band is a color, not a meaning**: the same patch at someone else's block returns
   an extra pair of coordinates; a band's purpose is confirmed by viewing the crop.
2. **A gradient patch is no peer of the scan** — at a `tol` below the gradient's
   span the band tears into two; raise `tol` or take the reference from the patch's
   middle.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c0164ace
image_band    f54c6769
-->
