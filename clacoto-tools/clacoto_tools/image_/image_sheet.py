"""
Contact sheets: pick by eye what to take as a base.

Search: contact sheets to pick a base by eye, grid of frames or crops, overview sheet of images
Documentation: image_sheet

Five times an evening the sheet was drawn by heredoc: a grid, number, time,
name — and then also "the same face from twenty frames side by side". The
module makes both sheets in one line: a grid of files with captions (№, mtime,
name) and a row of identical crops by box/points — choosing by eye becomes a
command, not composing PIL each time.
"""
import argparse
from datetime import datetime
from pathlib import Path

IMAGE_SHEET_THUMB = 300   # the preview side, px
IMAGE_SHEET_COLS = 7      # columns in the grid
IMAGE_SHEET_BAR = 30      # caption height under the frame, px


def image_sheet(files, out, cols=IMAGE_SHEET_COLS, thumb=IMAGE_SHEET_THUMB,
                label='mtime'):
    """A grid of frames by mtime; returns {'out','n'}.

    Search: grid of frames by mtime, contact sheet of frames, overview grid of screenshots, combine several images into one sheet, compare two screenshots next to each other

    The order is by time so the nightly-run branch reads left to right.
    `label`: 'mtime' | 'name' | '' — what to duplicate in the caption under the number.
    """
    return _grid(files, out, cols, thumb, label)


def image_sheet_crops(files, out, box=None, mode='raw', cols=IMAGE_SHEET_COLS,
                      thumb=IMAGE_SHEET_THUMB):
    """The same region from every frame in a row; returns {'out','n'}.

    Search: same region from every frame in a row, crop strip across frames, compare one region across frames

    Cuts by `box` (absolute frame coordinates) or by a face point
    (`mode`='face'/'face_hair'/'head_neck` — ai_landmark widens the bbox).
    Grudgingly: a frame smaller than the crop does not burst, it is cut by its actual pixels.
    """
    import cv2
    import numpy as np
    from clacoto_tools.ai_.ai_landmark import ai_landmark, ai_landmark_ellipse
    crops = []
    for f in map(Path, files):
        img = cv2.imread(str(f))
        if img is None:
            continue
        if box:
            x0, y0, x1, y1 = (int(v) for v in box)
        elif mode != 'raw':
            lm = ai_landmark(f)
            x0, y0, x1, y1 = ai_landmark_ellipse(lm['bbox'], lm['kps'], mode=mode)
        else:
            x0, y0, x1, y1 = 0, 0, img.shape[1], img.shape[0]
        crops.append((cv2.cvtColor(img[max(0, y0):min(img.shape[0], y1),
                                      max(0, x0):min(img.shape[1], x1)],
                                   cv2.COLOR_BGR2RGB), f))
    from PIL import Image
    tmp = [Path(out).with_name(f'{f.stem}-crop.png') for _, f in crops]
    for (c, _), t in zip(crops, tmp):
        Image.fromarray(c).save(t)
    got = _grid(tmp, out, cols, thumb, 'name')
    for t in tmp:
        t.unlink()
    return got


def _grid(files, out, cols, thumb, label):
    from PIL import Image, ImageDraw
    import os
    files = [Path(f) for f in files]
    files.sort(key=os.path.getmtime)
    rows = -(-len(files) // cols)
    sheet = Image.new('RGB', (cols * thumb, rows * (thumb + IMAGE_SHEET_BAR)),
                     'white')
    d = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        im = Image.open(f).convert('RGB')
        im.thumbnail((thumb, thumb))
        x, y = (i % cols) * thumb, (i // cols) * (thumb + IMAGE_SHEET_BAR)
        sheet.paste(im, (x, y + IMAGE_SHEET_BAR))
        d.rectangle([x, y, x + thumb, y + IMAGE_SHEET_BAR], fill=(240, 240, 240))
        t = datetime.fromtimestamp(os.path.getmtime(f)).strftime('%d.%d %H:%M')
        d.text((x + 6, y + 2), f'№{i:02d}  {t if label == "mtime" else f.name}',
               fill='red')
        d.text((x + 6, y + 16), f.name[:40], fill='black')
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return {'out': str(out), 'n': len(files)}


def _image_sheet_main(argv=None):
    """The CLI entry: a grid of frames, or crops by a box or a face mode."""
    ap = argparse.ArgumentParser(prog='image_sheet',
                                 description='contact sheets and numbered crops')
    ap.add_argument('files', nargs='+', help='files or globs')
    ap.add_argument('--out', required=True)
    ap.add_argument('--cols', type=int, default=IMAGE_SHEET_COLS)
    ap.add_argument('--thumb', type=int, default=IMAGE_SHEET_THUMB)
    ap.add_argument('--label', default='mtime')
    ap.add_argument('--box', default='', help='crop x0,y0,x1,y1; empty — the whole frame')
    ap.add_argument('--mode', default='raw')
    ns = ap.parse_args(argv)
    import glob as g
    files = [p for pat in ns.files for p in g.glob(pat)]
    if ns.box or ns.mode != 'raw':
        b = tuple(int(v) for v in ns.box.split(',')) if ns.box else None
        print(image_sheet_crops(files, ns.out, box=b, mode=ns.mode,
                                cols=ns.cols, thumb=ns.thumb))
    else:
        print(image_sheet(files, ns.out, cols=ns.cols, thumb=ns.thumb,
                          label=ns.label))


if __name__ == '__main__':
    _image_sheet_main()
