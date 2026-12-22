# Screenshot annotation — arrows with captions and hotspots with markup

> A dense screenshot loses the important spot; `image_arrow` draws a rounded border around it,
> an arrow to the border and a caption on the plate, while `image_hotspot` shows rectangles by eye
> and turns them into ready `<a>` markup in frame percentages.

Search: arrows with captions on a screenshot, ring a spot and point at it, annotate a screenshot for a ticket, hotspots by eye with anchor markup

## 1. Purpose

Two small jobs around a screenshot and one coordinate system: pixels of the whole frame.
`image_arrows` marks a place for a ticket; `image_hotspot_overlay` checks a window before it goes
into the layout; `image_hotspot_markup` emits the anchor lines. Coordinates come from the browser
(`locator.bounding_box()`) rather than by eye.

## 2. How to run

```bash
python3 -m clacoto_tools.image_.image_arrow shot.png out.png \
    --mark '120,240,600,40=Payco in the cascade' --mark '300,500,80,30=Success'

python3 -m clacoto_tools.image_.image_hotspot overlay shot.png --rect 66,290,949,1542 \
    --crop 0,91,1080,2277 --out check.png
python3 -m clacoto_tools.image_.image_hotspot markup shot.png --rect 66,290,949,1542 \
    --crop 0,91,1080,2277 --href /pay --class zone
```

```python
from clacoto_tools.image_.image_arrow import image_arrows
from clacoto_tools.image_.image_hotspot import image_hotspot_overlay, image_hotspot_markup

image_arrows('shot.png', [{'box': (120, 240, 600, 40), 'label': 'Payco'}], 'out.png')
image_hotspot_overlay('shot.png', rects=[(66, 290, 949, 1542)], crop=(0, 91, 1080, 2277),
                      out='check.png')
markup = image_hotspot_markup([(66, 290, 949, 1542)], hrefs=['/pay'], crop=(0, 91, 1080, 2277))
links = markup['links']  # one '<a ...>' string per rectangle
```

## 3. How it works

- `image_arrows` puts the plate at the nearest empty patch to the right of the border at its own
  height. Only when the right is taken does it try 8 directions × 3 distances and score the
  brightness spread under the plate and along the arrow. Borders and plates of earlier labels count
  as busy.
- `image_hotspot_overlay` draws frame-pixel rectangles, optional `boxes`, `labels` and `points`;
  `crop` is a PIL-box of the visible window, the same notation as `image_frac`.
- `image_hotspot_markup` converts whole-frame rectangles into percentages of the cropped window
  (the status bar is subtracted) and emits `position:absolute; left:..%` anchors.

## 4. Known problems

1. **Right-first is deliberate.** A scoring pass over the whole frame moves labels away from their
   rows and makes arrows cross the body.
2. **Label a cell, not a whole table row**, unless the field is "Caption: value"; otherwise the
   border rings only the caption.
3. **The crop is a PIL-box**, not an indent from the sides; a wrong crop shifts every percentage.
4. **Check a measurement window by drawing it** with `boxes` and `points` before trusting a number.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          cabbf882
image_arrow   22ab9e98
image_hotspot b4d7a570
-->
