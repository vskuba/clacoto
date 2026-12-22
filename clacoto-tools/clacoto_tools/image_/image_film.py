"""A film from frames: what changed between them and a GIF in order.

Search: film from screenshots, GIF from frames, did the frame change, perceptual frame comparison.
Documentation: image_film

A browser scenario takes dozens of steps, and half of them change nothing on
screen — pauses, reading, computing. A shot after each gives a tape where
identical frames run in piles: useless to watch, expensive to keep.

The module answers two questions: **"did anything change"** and **"make a film
out of it"**. Together they give a record of work where every frame is a real
change, not a tick of the clock.

```python
from image_.image_film import image_film_same, image_film_gif

if not image_film_same(previous, shot):      # something changed
    film.append(shot)

image_film_gif(film, 'run.gif', ms=900)
```

## ⚠⚠ The comparison is perceptual, not byte-wise

Two shots of a still page are **not equal by bytes**: JPEG is rebuilt every
time, and the frame catches a blinking cursor, a loaded font, a one-pixel
animation shift. A byte-wise compare would declare every frame a change, and
the film would not differ from a "shoot everything" tape.

What is compared here is the **dHash** of downscaled frames: the sign of the
luma step between neighboring points. It ignores overall brightening and
compression noise but catches any repaint — an appeared block, a filled field,
a revealed step.

## ⚠ The threshold is in bits, and it is not "smaller is better"

`IMAGE_FILM_TOLERANCE` — how many hash bits frames we call identical may
differ. Zero would catch font jitter; a large value would eat real changes
like a single filled row.

## ⚠⚠ Pillow, not OpenCV

`image_unique` counts the same hashes better and in three ways, but drags
`cv2` — tens of megabytes into the image for one question, "are two frames
identical". Pillow, already in the layer, is enough here.
"""

import argparse
import io
import pathlib
import sys

# The downscaled frame side for the hash. ⚠ Eight by nine: dHash compares
# neighbors along x, so it needs one extra column.
IMAGE_FILM_SIDE = 8

# How many hash bits "identical" frames may differ by. See the header.
IMAGE_FILM_TOLERANCE = 2

# How many milliseconds to hold a frame in the GIF by default.
#
# ⚠ Almost a second, not the cinematic 40 ms: this is not cinema but a
# review — each frame is read, not watched. Faster, a person cannot catch
# what changed.
IMAGE_FILM_FRAME_MS = 900

# How long to hold the LAST frame. ⚠ Longer than the rest: it carries the
# result, and without a pause the GIF loops back exactly when eyes reach it.
IMAGE_FILM_LAST_MS = 2500

# The frame width in the film. ⚠⚠ Not the original: a page frame is 1280
# points and a hundred kilobytes, and a GIF of forty such weighs tens of
# megabytes and does not open at all. Six hundred points read on screen and
# weigh tenfold less.
IMAGE_FILM_WIDTH = 600

# The frame height ceiling in the film.
#
# ⚠⚠ Zero — NOT TO CUT AT ALL, and that is the default. Cropping by height
# twice seemed sensible ("a long page is unreadable") and twice proved
# wrong: a film is watched to review the work, and a cropped frame answers
# half the question — the shapes are visible, the buttons and results are not.
#
# ⚠ Readability is fixed by width, not scissors: the frame shrinks whole and
# the page proportions are kept.
IMAGE_FILM_HEIGHT = 0

# How many colors to keep in the frame palette.
#
# ⚠⚠ One hundred twenty eight, not the full 256: a measure on a live film (9
# frames of a shop page) gave 878 KB against 3505 — fourfold lighter with a
# picture indistinguishable by eye. A page is text, borders, and a couple of
# photos; it needs no two hundred shades, and GIF pays for each with the
# whole file size.
#
# ⚠ Going lower is pointless: 64 colors gave the same 872 KB — the saving
# ends, and product photos start to band.
IMAGE_FILM_COLORS = 128

# The title card as the first frame: it shows where the film begins.
#
# ⚠⚠ Without it a looped GIF is read wrong. Frames run in a circle and a
# person almost always lands in the middle: they see a filled form and take
# it for the start of the work, taking the first steps for a continuation. A
# dark frame with one word breaks the circle — the start place is visible
# without looking.
IMAGE_FILM_TITLE = 'Start…'

# The title in Latin — for systems with no Cyrillic font at all
# (`image_font_pick` returns the built-in one, which knows only Latin). ⚠ Better
# than a row of empty boxes: those look like breakage, not a caption.
IMAGE_FILM_TITLE_LATIN = 'Start...'

# How long to hold the title card. ⚠ Longer than a regular frame: it is read,
# not scanned, and a caption flashing by in 900 ms is no use.
IMAGE_FILM_TITLE_MS = 1500

# Below this mark the title caption never goes, even on a longer frame.
#
# ⚠⚠ A full-page frame is often two or three thousand points tall, and "by
# center" on it is twelve hundred from the top. Film lists show a preview
# cropped at the top: a caption in the geometric center misses it entirely,
# and the title looks like an empty dark tile. A short frame still gets an
# honest middle — the ceiling only kicks in on long ones.
IMAGE_FILM_TITLE_Y_MAX = 360

# How a frame is captioned when the step number was not sent. ⚠ The same word
# 'step' as in a real caption: two different numberings on one film would
# read as an error. How this caption is worse than a real one — in `_film_label`.
IMAGE_FILM_LABEL = 'Step {no}'

# Colors of the title and the step-number band: dark background, white text.
IMAGE_FILM_DARK = (30, 41, 59)
IMAGE_FILM_LIGHT = (255, 255, 255)

# The height of the step-number band, in shares of the frame width. ⚠ In
# shares, not points: films are built at both 600 and 1280 — a 24-point band
# on a wide frame looks like a thread.
IMAGE_FILM_BADGE_PART = 0.04

# How much smaller the caption type size is than the band. ⚠ Not flush: letters
# have ascenders and descenders («Ц», «р»), and text at the band's full height
# is cropped by them.
IMAGE_FILM_BADGE_FIT = 0.72


def image_film_same(before: bytes, after: bytes,
                    tolerance: int = IMAGE_FILM_TOLERANCE) -> bool:
    """Whether two frames look identical; `True` — nothing changed.

    Search: whether two frames look identical, did anything change between frames, frame equality check

    Args:
        before: the frame before the step, PNG or JPEG bytes.
        after: the frame after.
        tolerance: how many hash bits we forgive (see the header).

    Returns:
        `True` if the frames are indistinguishable by eye. Either one empty —
        `False`: "nothing to compare" is not "identical", and a frame must not
        be lost to a shot failure.

    ⚠ Does not throw on an unreadable frame: it answers `False`. A shot is
    evidence, and trouble with one frame must not ruin assembling the rest.

    >>> image_film_same(b'', b'')
    False
    """
    if not before or not after:
        return False

    try:
        return _hamming(_film_hash(before), _film_hash(after)) <= tolerance
    except Exception:  # noqa: BLE001 — a frame is not worth the run
        return False


def image_film_gif(frames: list, out: str, ms: int = IMAGE_FILM_FRAME_MS,
                   width: int = IMAGE_FILM_WIDTH,
                   height: int = IMAGE_FILM_HEIGHT,
                   labels: list | None = None,
                   title: str = IMAGE_FILM_TITLE) -> dict:
    """Make a GIF from frames in order; return what came out.

    Search: make a gif from frames in order, assemble frames into an animation, frames to gif

    Args:
        frames: frames as bytes, in shooting order.
        out: where to write the `.gif`.
        ms: how long to hold a frame.
        width: to what width to shrink.
        height: the height ceiling; `0` — do not cut (the default, see the
            header).
        labels: each frame's caption — usually the step number. Shorter than
            the frame list or empty — the missing ones are captioned "frame N".
        title: the title card as the first frame; an empty string — without it.

    Returns:
        `{'frames', 'bytes', 'path', 'error'}`. Fewer than two frames — no file
        is written at all and `error` comes back: a "film" of one frame is just
        a frame, and a separate file for it only confuses.

    Raises:
        RuntimeError: no Pillow.

    ⚠ The last frame is held longer (`IMAGE_FILM_LAST_MS`): it carries the
    result, and without a pause the film loops back exactly when eyes reach it.

    ⚠⚠ The title card is NOT counted into frames: `frames` in the answer is how
    many were shot, not how many pictures are in the file. Otherwise the frame
    count of the film and of the run would differ by one, and there would be
    nothing left to check them by.
    """
    if len(frames or []) < 2:
        return {'frames': len(frames or []), 'bytes': 0, 'path': '',
                'error': 'fewer than two frames — no film will come out'}

    image = _pillow()
    shots = []
    for raw in frames:
        try:
            shots.append(_film_fit(image.open(io.BytesIO(raw)), width, height))
        except Exception:  # noqa: BLE001 — we skip a broken frame
            continue

    if len(shots) < 2:
        return {'frames': len(shots), 'bytes': 0, 'path': '',
                'error': 'fewer than two readable frames'}

    # ⚠⚠ All frames one height: GIF lays different ones ONTO EACH OTHER, and a
    # short one shows with the previous one's tail. How exactly we align — in `_film_align`.
    shots = _film_align(shots)
    taken = len(shots)

    # ⚠ The caption is drawn AFTER alignment and BEFORE the palette: after, so the
    # band fits the shared width; before, so its colors enter the frame's
    # palette instead of being swapped for the nearest ones.
    for at, shot in enumerate(shots):
        _film_badge(shot, _film_label(labels, at))

    if title:
        shots.insert(0, _film_title(shots[0].size, title))

    shots = _film_palette(shots)

    # ⚠ Durations as a list, not a number: the title and the last frame are held
    # longer than the rest — the first is read, the second carries the result.
    hold = ([IMAGE_FILM_TITLE_MS] if title else []) \
        + [ms] * (taken - 1) + [IMAGE_FILM_LAST_MS]

    path = pathlib.Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    shots[0].save(path, save_all=True, append_images=shots[1:],
                  duration=hold, loop=0, optimize=True)

    return {'frames': taken, 'bytes': path.stat().st_size,
            'path': str(path), 'error': ''}


# ── implementation details ─────────────────────────────────────────────────

def _pillow():
    """The Pillow `Image` module; without it — a worded refusal, not `ImportError`."""
    try:
        from PIL import Image
    except ImportError as fault:
        raise RuntimeError('the film needs Pillow: pip install Pillow') \
            from fault

    return Image


def _film_hash(raw: bytes) -> int:
    """The frame dHash as a number: the sign of the luma step between neighbors.

    ⚠ Exactly the step, not the values themselves: that way the hash ignores
    overall brightening and compression noise but catches a repaint — that is
    why it was taken.
    """
    image = _pillow()
    small = image.open(io.BytesIO(raw)).convert('L').resize(
        (IMAGE_FILM_SIDE + 1, IMAGE_FILM_SIDE))
    dots = list(small.getdata())

    bits = 0
    for row in range(IMAGE_FILM_SIDE):
        line = row * (IMAGE_FILM_SIDE + 1)
        for col in range(IMAGE_FILM_SIDE):
            bits <<= 1
            if dots[line + col] > dots[line + col + 1]:
                bits |= 1

    return bits


def _hamming(one: int, two: int) -> int:
    """How many bits two hashes differ by."""
    return bin(one ^ two).count('1')


def _film_align(shots: list) -> list:
    """Bring frames to a shared height; color stays full (RGB).

    ⚠⚠ Without a shared height GIF shows tails: frames of different sizes it
    lays ONTO EACH OTHER, and after a tall one a short one keeps a foreign
    picture at the bottom.

    ⚠⚠ The canvas is by the MEDIAN, not by the tallest frame. Pages of one run
    differ in length: a product card is twice the length of an order form. By
    the maximum the canvas stretches under the single long frame, and for the
    rest half the film is white field. Measure: 2376 against 1100.

    ⚠ A frame taller than the canvas shrinks WHOLE and centers, not crops:
    cropping would answer half the question — exactly what we were leaving
    behind. A shorter frame is extended with white field below: that is the
    page footer, and the field reads as its continuation.

    ⚠ NOT converted to a palette here: the step-number band is still drawn
    over the frame, and its colors must enter the palette along with
    everything else (`_film_palette`).
    """
    image = _pillow()
    heights = sorted(one.height for one in shots)
    tall = heights[len(heights) // 2]
    wide = max(one.width for one in shots)

    out = []
    for one in shots:
        if one.height > tall:
            thin = max(1, round(one.width * tall / one.height))
            one = one.resize((thin, tall), image.LANCZOS)

        if (one.width, one.height) != (wide, tall):
            field = image.new('RGB', (wide, tall), 'white')
            field.paste(one, ((wide - one.width) // 2, 0))
            one = field

        out.append(one if one.mode == 'RGB' else one.convert('RGB'))

    return out


def _film_palette(shots: list) -> list:
    """Frames into the GIF palette — as the last action, when everything is drawn.

    ⚠⚠ Computed AFTER alignment and captions: otherwise frames differ in their
    color sets, Pillow applies the first frame's palette to the film, and the
    rest drift.
    """
    image = _pillow()

    return [one.convert('P', palette=image.ADAPTIVE,
                        colors=IMAGE_FILM_COLORS) for one in shots]


def _film_label(labels, at: int) -> str:
    """The frame caption: whatever was passed or our own ordinal number.

    ⚠⚠ The fallback caption says "step", just like a passed one. The word on
    the picture is one, and two phrasings ("Step 7" on some frames, "frame 3"
    on others) would read as two different numberings of one film.

    ⚠ The fallback is imprecise, and one should know it: a frame is shot only
    when a step changed something — the third frame is usually the seventh
    step. The real numbers are known by whoever shot them and passed as a
    list; our own count is needed only where they were not sent.
    """
    given = labels[at] if labels and at < len(labels) else ''

    return str(given).strip() or IMAGE_FILM_LABEL.format(no=at + 1)


def _film_badge(shot, text: str) -> None:
    """Draw a thin dark caption band over the frame; edits in place.

    ⚠⚠ The band is OVERLAID on the frame, not added on top. Added, it would
    change the height, which is shared by all frames and already computed by
    the median — we would recount, and the title would part from the frames
    by the band's thickness. We sacrifice the top couple of dozen points:
    that is the site header, and it repeats in every frame.

    ⚠ The refusal is silent: a caption is a convenience, and a frame without
    one is still a frame. Film assembly must not fall over a missing font.
    """
    try:
        from PIL import ImageDraw

        from clacoto_tools.image_.image_font_pick import image_font_pick_covers, image_font_pick
    except ImportError:
        return

    high = max(14, round(shot.width * IMAGE_FILM_BADGE_PART))
    font = image_font_pick(max(9, round(high * IMAGE_FILM_BADGE_FIT)), text)
    if not image_font_pick_covers(font, text):
        return

    draw = ImageDraw.Draw(shot)
    draw.rectangle((0, 0, shot.width, high), fill=IMAGE_FILM_DARK)
    draw.text((shot.width // 2, high // 2), text, font=font,
              fill=IMAGE_FILM_LIGHT, anchor='mm')


def _film_title(size: tuple, text: str):
    """The title card: a dark frame of the same size with text in the middle.

    ⚠⚠ The size IS TAKEN FROM THE FRAMES, not given. GIF lays a frame of
    another size onto the previous one without erasing it: a half-screen title
    would leave pieces of the first page around itself.

    ⚠⚠ The caption never goes below `IMAGE_FILM_TITLE_Y_MAX`: on a
    two-thousand-point frame the geometric center misses the list preview,
    and the title looks like an empty dark tile. On a short frame the center
    is honest.

    ⚠ No Cyrillic font — we write in Latin (`IMAGE_FILM_TITLE_LATIN`): a row
    of empty boxes looks like breakage, not a caption.
    """
    image = _pillow()
    wide, tall = size
    field = image.new('RGB', (wide, tall), IMAGE_FILM_DARK)

    try:
        from PIL import ImageDraw

        from clacoto_tools.image_.image_font_pick import image_font_pick_covers, image_font_pick
    except ImportError:
        return field

    say = str(text)
    font = image_font_pick(max(16, wide // 10), say)
    if not image_font_pick_covers(font, say):
        say = IMAGE_FILM_TITLE_LATIN
        font = image_font_pick(max(16, wide // 10), say)

    ImageDraw.Draw(field).text(
        (wide // 2, min(tall // 2, IMAGE_FILM_TITLE_Y_MAX)), say, font=font,
        fill=IMAGE_FILM_LIGHT, anchor='mm')

    return field


def _film_fit(shot, width: int, height: int):
    """A frame downscaled by width, in GIF mode. Height — whole.

    ⚠⚠ The page is NOT cropped: a film is used to review the work, and a frame
    without buttons and results answers half the question. Readability is
    fixed by width.

    ⚠ `height` is kept as a parameter but defaults to `0` — "do not cut". The
    one who owns needs it for a forty-screen page (an endless feed): there
    cropping is the lesser evil against a frame that never opens.

    ⚠⚠ Frames in a GIF must be of ONE size: of different heights Pillow lays
    them onto the previous one, and a short frame shows with a tall one's
    tail. So all are extended to the tallest — with white field below.

    ⚠ The palette conversion happens here, not at write time: otherwise
    Pillow computes it for the first frame and applies it to all, and the
    others' colors drift.
    """
    image = _pillow()
    if shot.width > width:
        tall = max(1, round(shot.height * width / shot.width))
        shot = shot.resize((width, tall), image.LANCZOS)
    if height and shot.height > height:
        shot = shot.crop((0, 0, shot.width, height))

    return shot.convert('RGB')


def _main() -> int:
    parser = argparse.ArgumentParser(
        prog='python -m image_.image_film',
        description='A film from frames: a GIF in order, without repeats.')
    parser.add_argument('shots', nargs='+', help='the frames in order')
    parser.add_argument('--out', default='film.gif', help='where to write')
    parser.add_argument('--ms', type=int, default=IMAGE_FILM_FRAME_MS,
                        help='how long to hold a frame')
    parser.add_argument('--all', action='store_true',
                        help='do not drop identical consecutive frames')
    args = parser.parse_args()

    film, last = [], b''
    for name in args.shots:
        raw = pathlib.Path(name).read_bytes()
        if args.all or not image_film_same(last, raw):
            film.append(raw)
            last = raw

    got = image_film_gif(film, args.out, args.ms)
    if got['error']:
        print(f'error: {got["error"]}', file=sys.stderr)

        return 1

    print(f'{got["path"]}: {got["frames"]} frames, '
          f'{got["bytes"] // 1024} KB (of {len(args.shots)} taken)')

    return 0


if __name__ == '__main__':
    raise SystemExit(_main())
