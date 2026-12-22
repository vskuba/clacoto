# Contact sheets — pick a base by eye from many frames or crops

> A grid of files with number, time and name, or the same region from every frame in a row:
> choosing a base becomes one command instead of composing PIL by hand.

Search: contact sheet of frames, grid of images to pick a base, row of identical crops, overview sheet with captions

## 1. Purpose

`image_sheet` builds a grid of images ordered by mtime, with a number, time and name under each.
`image_sheet_crops` cuts the same region from every frame and lays the crops in a row, so the same
face or window is compared side by side.

## 2. How to run

```bash
python3 -m clacoto_tools.image_.image_sheet shots/*.png --out sheet.png --cols 7 --thumb 300
python3 -m clacoto_tools.image_.image_sheet shots/*.png --out faces.png --box 100,100,400,500
python3 -m clacoto_tools.image_.image_sheet shots/*.png --out faces.png --mode face_hair
```

```python
from clacoto_tools.image_.image_sheet import image_sheet, image_sheet_crops

image_sheet(['a.png', 'b.png'], 'sheet.png', cols=7, label='mtime')
image_sheet_crops(['a.png', 'b.png'], 'crops.png', box=(100, 100, 400, 500))
```

## 3. How it works

`image_sheet` sorts by mtime and places thumbnails in `cols` columns with a 30 px caption bar;
`label` chooses the first caption line under the number: `mtime` prints the time, anything else
(including empty) prints the name, which is always shown on the second line. `image_sheet_crops` takes a
box in absolute frame pixels, or with `mode='face'/'face_hair'/'head_neck'` asks `ai_landmark`
for the face box and widens it. A frame smaller than the crop is cut by its actual pixels instead
of failing.

## 4. Known problems

1. **The grid order is by mtime**, not by the argument order; a nightly run reads left to right.
2. **The face modes load the landmark stack** and are slower than a plain box.
3. **The CLI accepts globs** and expands them before calling the functions.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f9b5fe18
image_sheet   c845378e
-->
