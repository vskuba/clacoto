"""
Hotspots by eye: rectangles over the screenshot and ready `<a>` markup.

Search: hotspots by eye over a screenshot, rectangles and ready anchor markup, place hotspots on an image
Documentation: image_arrow

The fraction arithmetic already lives in `image_.image_` (command `frac`,
`image_frac`): pixels to fractions and vw minus the crop. What it lacks and
why this module exists:

- overlay: numbers are right, but the eye trusts the picture — bordered
  captions right on the screenshot answer "is the window in place" before the
  hotspot travels into the layout and the lie surfaces on the phone;
- markup: from a rectangle straight to `<a href=... style="position:absolute;
  left:..%">` with frame percentages minus the crop (status bar), an
  `aria-label` caption and a class; the "compute − paste − typo" copy-paste
  disappears.

Input rectangle coordinates are whole-frame pixels (as they arrive from a
screenshot), the crop is a PIL-box `(x0, y0, x1, y1)`, the same notation as
`image_frac` and `.crop(...)`.

"""
import argparse
import json
import os

from PIL import Image, ImageDraw

from clacoto_tools.image_.image_ import image_font


def image_hotspot_overlay(path: str, rects: list, out: str = '',
                          crop: tuple = None, color: str = 'red',
                          width: int = 6, labels: list = None,
                          points: list = None, boxes: list = None,
                          point_color: str = 'deepskyblue') -> dict:
    """
    Draw hotspot rectangles over the screenshot — the "is it in place" check.

    Search: draw hotspot rectangles over the screenshot, is the hotspot in place check, overlay hotspot boxes

    Args:
        path: the screenshot (physical pixels of the whole frame).
        rects: rectangles `(x, y, w, h)` in whole-frame pixels.
        out: where to put the PNG; empty — next to the original as `<stem>-hotspots.png`.
        crop: a PIL-box of the whole frame's cropped-out window; coordinates are
            drawn as is (they are of the whole frame), the crop is only needed
            to report what the page sees.
        color: the border color (a PIL name or hex).
        width: the border thickness, pixels.
        labels: captions in order (each rect gets its own).
        points: guide points `[(x, y), …]` — drawn as circles over the borders.
            Needed when the check is not "did the rectangle land" but "what it
            is built from": a measure window on a face is built off detector
            points, and without them the picture says "the window is here" but
            not why.
        boxes: rectangles in `(x0, y0, x1, y1)` notation — the same PIL notation
            as `crop`, `image_grain_measure(box=…)` and `ai_landmark_zones`.
            Drawn together with `rects`; keeping a `(x, y, w, h)` conversion on
            every side means someday confusing width with the right edge.
        point_color: the points' color; contrasty to the red borders by default.

    Returns:
        {'file', 'out', 'drawn', 'dots', 'crop'} — coordinates are not
        recomputed in 'out': the border is drawn by the input's pixels.

    ⚠ Captions follow the common order: `rects` first, then `boxes`.
    """
    img = Image.open(path).convert('RGB')
    draw = ImageDraw.Draw(img)
    labels = labels or []
    drawn = []
    for rect in (rects or []):
        x, y, w, h = (int(v) for v in rect)
        drawn.append((x, y, x + w, y + h))
    for box in (boxes or []):
        drawn.append(tuple(int(v) for v in box))
    font = image_font(max(14, img.width // 60)) if labels else None
    for i, (x0, y0, x1, y1) in enumerate(drawn):
        draw.rectangle([x0, y0, x1, y1], outline=color, width=width)
        if i < len(labels) and labels[i]:
            draw.text((x0 + width + 2, max(0, y0 - 2)), str(labels[i]),
                      font=font, fill=color)
    dots = [(int(a), int(b)) for a, b in (points or [])]
    r = max(3, width)
    for x, y in dots:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=point_color,
                     outline=point_color)
    out = out or (os.path.splitext(path)[0] + '-hotspots.png')
    img.save(out)
    return {'file': path, 'out': out, 'drawn': len(drawn), 'dots': len(dots),
            'crop': tuple(crop) if crop else None}


def image_hotspot_markup(rects: list, hrefs: list = None, labels: list = None,
                         crop: tuple = None, path: str = '', cls: str = '') -> dict:
    """
    Generate `<a>` markup from hotspots: frame percentages minus the crop.

    Search: generate anchor markup from hotspots, frame percentages minus the crop, hotspot html links

    Args:
        rects: rectangles `(x, y, w, h)` in whole-frame pixels.
        hrefs: links in order; empty — `#`.
        labels: `aria-label`s in order.
        crop: a PIL-box of the cropped window (what the page sees); percentages
            are counted from it. Empty — from the whole frame (`path` required).
        path: the whole-frame screenshot — needed only when crop is unset (to
            take the frame size).
        cls: each link's class (e.g. `zone`).

    Returns:
        {'links': [str], 'frame': the counting {'w','h'}, 'crop'} — the strings
        are ready for a `<div class="zones">` with a `position:absolute` parent.
    """
    if crop:
        cx0, cy0, cx1, cy1 = (int(v) for v in crop)
        cw, ch = cx1 - cx0, cy1 - cy0
    else:
        if not path:
            raise ValueError('without crop a path is needed — the frame size comes from nowhere else')
        with Image.open(path) as img:
            cw, ch = img.size
        cx0 = cy0 = 0
    links = []
    for i, rect in enumerate(rects):
        x, y, w, h = (int(v) for v in rect)
        style = 'position:absolute;' + ';'.join(
            f'{k}:{round(v * 100, 4)}%' for k, v in
            (('left', (x - cx0) / cw), ('top', (y - cy0) / ch),
             ('width', w / cw), ('height', h / ch))) + ';'
        attrs = [f'href="{(hrefs or [])[i] if hrefs and i < len(hrefs) else "#"}"']
        if cls:
            attrs.append(f'class="{cls}"')
        if labels and i < len(labels) and labels[i]:
            attrs.append(f'aria-label="{labels[i]}"')
        links.append('<a ' + ' '.join(attrs) + f' style="{style}"></a>')
    return {'links': links, 'frame': {'w': cw, 'h': ch},
            'crop': tuple(crop) if crop else None}


def _rects(specs: list) -> tuple:
    """Specs `x,y,w,h[:caption]` → (rects, labels); the same notation as `--rect` in `image_`."""
    rects, labels = [], []
    for spec in specs:
        rect, _, label = spec.partition(':')
        parts = [int(v) for v in rect.split(',')]
        if len(parts) != 4:
            raise ValueError(f'rectangle {spec!r}: expected x,y,w,h[:caption]')
        rects.append(tuple(parts))
        labels.append(label)
    return rects, labels


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Hotspots: borders over the screenshot and <a> markup in percentages.')
    ap.add_argument('command', choices=['overlay', 'markup'])
    ap.add_argument('shot', help='the whole-frame screenshot')
    ap.add_argument('--rect', action='append', default=[],
                    help='x,y,w,h[:caption], repeatable — one per hotspot')
    ap.add_argument('--crop', default='', help='PIL-box x0,y0,x1,y1 of the page window')
    ap.add_argument('--out', default='', help='overlay PNG')
    ap.add_argument('--color', default='red', help='border color (overlay)')
    ap.add_argument('--href', action='append', default=[], help='links in order (markup)')
    ap.add_argument('--class', dest='cls', default='', help='links class (markup)')
    ns = ap.parse_args()
    try:
        rects, labels = _rects(ns.rect)
        crop = tuple(int(v) for v in ns.crop.split(',')) if ns.crop else None
        if ns.command == 'overlay':
            res = image_hotspot_overlay(ns.shot, rects, out=ns.out, crop=crop,
                                        color=ns.color, labels=labels)
            print(f"{res['out']} ({res['drawn']} borders)")
        else:
            res = image_hotspot_markup(rects, hrefs=ns.href, labels=labels,
                                       crop=crop, path=ns.shot, cls=ns.cls)
            print('\n'.join(res['links']))
    except (RuntimeError, FileNotFoundError, ValueError) as err:
        raise SystemExit(f'error: {err}')
