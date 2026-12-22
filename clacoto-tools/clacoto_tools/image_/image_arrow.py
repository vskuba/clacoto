"""
Arrows with captions on a screenshot: a border around the important spot and an arrow to it.

Search: arrows with captions on a screenshot, ring the important spot and point at it, annotate a screenshot
Documentation: image_arrow

Born on the task "show in the ticket where the thing is on the screenshot": a
cascade row, a transaction status, a payout number. A border without an arrow
gets lost in a dense table, an arrow without a border — unclear what it
points at; here both, plus a caption on the plate at the arrow's tail.

Coordinates are frame pixels `(x, y, w, h)`. Take them from the browser
(`locator.bounding_box()`) rather than by eye: `browser_login_shots --mark` does.

## Where the plate goes

First — **the nearest empty patch to the right at the border's height**: the
arrow comes out horizontally, the label stays at its own row. Only when the
right is taken or does not fit, 8 directions × 3 distances are tried around
the border, and each candidate's "busyness" is scored — the screenshot's luma
spread under the plate and along the arrow line (empty background — zero,
text and tables — a lot). Candidates overlapping already-drawn borders and
plates or sticking out of the frame are dropped. The arrow tip is always on
the border's edge, the line runs from the plate's nearest edge.

⚠ Right-first came after the case "two labels near the top of a long JSON
body": the scoring pass found the free space at the frame's bottom, both
plates moved there, the arrows crossed the whole body, and a label came off
its row. Now neighbouring rows step right at their own heights.

⚠ This was made after the first version "tail right, no room — left": on a
dense table the plate landed right on the values one must read ("1.00 USD",
"Payco"), and labels at one height were pushed apart together with their tips
— the arrow pointed into emptiness. All labels' borders are counted as busy
in advance, before the first plate.

⚠ A label on a whole table row is almost always worse than one on a cell; for
a form field "Caption: value" — label the whole row (`text=/Caption/ >> xpath=..`),
otherwise the border rings the caption only.

CLI:

    python -m image_.image_arrow shot.png out.png \\
        --mark '120,240,600,40=Payco in the cascade' --mark '300,500,80,30=Success'
"""
import argparse
import math

from PIL import Image, ImageDraw, ImageStat

from clacoto_tools.image_.image_ import image_font

ARROW_COLOR = '#e11d48'
ARROW_WIDTH = 5
ARROW_PAD = 6
ARROW_DISTANCES = (40, 110, 200)
ARROW_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
# the luma spread below which a patch counts as empty (flat background)
ARROW_FREE_BUSY = 28.0


def image_arrows(path: str, marks: list, out: str = '', color: str = ARROW_COLOR,
                 font_size: int = 18) -> str:
    """Ring the `(x, y, w, h)` spots with a border and point at them with a captioned arrow; return the path.

    Search: ring spots with a border and captioned arrow, annotate regions on a screenshot, draw arrows to hotspots

    The captioned plate goes to the emptiest place near the border (see the
    module docstring), the arrow tip sits on the border's edge.

    Args:
        marks: [{'box': (x, y, w, h), 'label': 'text'}] — frame pixels.
        out: where to save; empty — over `path`.
    """
    img = Image.open(path).convert('RGB')
    gray = img.convert('L')
    draw = ImageDraw.Draw(img)
    font = image_font(font_size)
    frames = [_frame([int(v) for v in m['box']]) for m in marks]
    taken = list(frames)
    for mark, frame in zip(marks, frames):
        draw.rounded_rectangle(frame, radius=8, outline=color, width=ARROW_WIDTH - 1)
        label = mark.get('label', '')
        if not label:
            continue
        size = (int(draw.textlength(label, font=font)) + 20, font_size + 12)
        plate = _place(gray, frame, size, taken)
        taken.append(plate)
        tail, tip = _ends(plate, frame)
        _arrow(draw, tail, tip, color)
        draw.rounded_rectangle(plate, radius=6, fill=color)
        draw.text((plate[0] + 10, plate[1] + 4), label, fill='white', font=font)
    target = out or path
    img.save(target)
    return target


def _frame(box: list) -> tuple:
    x, y, w, h = box
    return (x - ARROW_PAD, y - ARROW_PAD, x + w + ARROW_PAD, y + h + ARROW_PAD)


def _place(gray, frame: tuple, size: tuple, taken: list) -> tuple:
    """The best spot for the `size` plate near the border: empty under it and on the line, overlapping nothing."""
    plate = _slot_right(gray, frame, size, taken)
    if plate:
        return plate
    pw, ph = size
    cx, cy = (frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2
    best, best_score = None, None
    for dist in ARROW_DISTANCES:
        for dx, dy in ARROW_DIRECTIONS:
            px = (frame[2] + dist if dx > 0 else frame[0] - dist - pw if dx < 0 else cx - pw / 2)
            py = (frame[3] + dist if dy > 0 else frame[1] - dist - ph if dy < 0 else cy - ph / 2)
            plate = (int(px), int(py), int(px) + pw, int(py) + ph)
            if plate[0] < 0 or plate[1] < 0 or plate[2] > gray.width or plate[3] > gray.height:
                continue
            if any(_overlap(plate, t, 4) for t in taken):
                continue
            tail, tip = _ends(plate, frame)
            score = _busy(gray, plate) * 2 + _busy_line(gray, tail, tip) + dist * 0.05
            if best_score is None or score < best_score:
                best, best_score = plate, score
    if best is None:  # there is no room anywhere — under the border, as is
        best = (int(frame[0]), int(frame[3]) + 10, int(frame[0]) + pw, int(frame[3]) + 10 + ph)
    return best


def _slot_right(gray, frame: tuple, size: tuple, taken: list):
    """The nearest empty patch to the right at the border's height — a horizontal arrow, no crossings.

    That is how two labels on neighbouring rows of a long body (JSON) step
    right at their own heights instead of moving down, where the free space
    used to come first by the old score — the arrows do not cross and each
    label stays at its row."""
    pw, ph = size
    py = int((frame[1] + frame[3]) / 2 - ph / 2)
    for dist in (ARROW_PAD + 6,) + ARROW_DISTANCES:
        px = int(frame[2]) + dist
        plate = (px, py, px + pw, py + ph)
        if plate[0] < 0 or plate[1] < 0 or plate[2] > gray.width or plate[3] > gray.height:
            continue
        if any(_overlap(plate, t, 4) for t in taken):
            continue
        if _busy(gray, plate) <= ARROW_FREE_BUSY:
            return plate
    return None


def _ends(plate: tuple, frame: tuple) -> tuple:
    """The tail is the plate point nearest the border, the tip is the border point nearest the plate."""
    pcx, pcy = (plate[0] + plate[2]) / 2, (plate[1] + plate[3]) / 2
    tip = (min(max(pcx, frame[0]), frame[2]), min(max(pcy, frame[1]), frame[3]))
    tail = (min(max(tip[0], plate[0]), plate[2]), min(max(tip[1], plate[1]), plate[3]))
    return tail, tip


def _busy(gray, box: tuple) -> float:
    return ImageStat.Stat(gray.crop(box)).stddev[0]


def _busy_line(gray, a: tuple, b: tuple, steps: int = 24) -> float:
    vals = []
    for i in range(steps + 1):
        x = int(a[0] + (b[0] - a[0]) * i / steps)
        y = int(a[1] + (b[1] - a[1]) * i / steps)
        if 0 <= x < gray.width and 0 <= y < gray.height:
            vals.append(gray.getpixel((x, y)))
    if len(vals) < 2:
        return 0.0
    mean = sum(vals) / len(vals)
    return (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5


def _overlap(a: tuple, b: tuple, gap: int = 0) -> bool:
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])


def _arrow(draw, tail, tip, color):
    draw.line([tail, tip], fill=color, width=ARROW_WIDTH)
    ang = math.atan2(tip[1] - tail[1], tip[0] - tail[0])
    size = ARROW_WIDTH * 4
    left = (tip[0] - size * math.cos(ang - 0.45), tip[1] - size * math.sin(ang - 0.45))
    right = (tip[0] - size * math.cos(ang + 0.45), tip[1] - size * math.sin(ang + 0.45))
    draw.polygon([tip, left, right], fill=color)


def _cli(argv=None):
    ap = argparse.ArgumentParser(description='Arrows with captions on a screenshot.')
    ap.add_argument('src')
    ap.add_argument('out')
    ap.add_argument('--mark', action='append', required=True, metavar='X,Y,W,H=CAPTION')
    ap.add_argument('--color', default=ARROW_COLOR)
    a = ap.parse_args(argv)
    marks = []
    for item in a.mark:
        box, _, label = item.partition('=')
        marks.append({'box': tuple(int(v) for v in box.split(',')), 'label': label})
    print(image_arrows(a.src, marks, a.out, a.color))


if __name__ == '__main__':
    _cli()
