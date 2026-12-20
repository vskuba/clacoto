"""A film from frames: dHash comparison and GIF assembly.

What is checked here is what you can touch without a browser and without a
disk: perceptual frame equality, bringing frames to a shared height, captions,
the title card, and durations in the file. Frames are PNG bytes in memory, the
film file is written only into `tmp_path`.
"""

import io
import pathlib
import sys

import pytest
from PIL import Image, ImageDraw

from clacoto_tools.image_.image_film import (
    IMAGE_FILM_BADGE_PART,
    IMAGE_FILM_DARK,
    IMAGE_FILM_COLORS,
    IMAGE_FILM_FRAME_MS,
    IMAGE_FILM_LAST_MS,
    IMAGE_FILM_TITLE,
    IMAGE_FILM_TITLE_MS,
    IMAGE_FILM_TITLE_Y_MAX,
    _film_align,
    _film_badge,
    _film_fit,
    _film_hash,
    _film_label,
    _film_palette,
    _film_title,
    _hamming,
    _pillow,
    image_film_gif,
    image_film_same,
)

RED = (200, 30, 30)
BLUE = (30, 30, 200)


# ── image_film_same ──────────────────────────────────────────────────────────

def test_film_same_identical_bytes_are_same():
    """The same frame — "nothing changed": the film drops such a frame."""
    assert image_film_same(_png(), _png()) is True


def test_film_same_different_picture_is_change():
    """Another luma layout — a change: the frame must stay in the film."""
    assert image_film_same(_png_of(_stripes(RED)), _png_of(_blocks(RED))) is False


def test_film_same_ignores_jpeg_noise():
    """The same frame by another JPEG — not a change: otherwise every shot would be new."""
    raw = _png_of(_stripes(RED))
    assert image_film_same(raw, _jpeg(raw, quality=40)) is True
    assert image_film_same(raw, _jpeg(raw, quality=60)) is True


def test_film_same_structural_change_is_not_noise():
    """A mirrored frame — the same colors in other places: that is a repaint, not noise."""
    raw = _png_of(_stripes(RED))
    assert image_film_same(raw, _flip(raw, Image.FLIP_LEFT_RIGHT)) is False


def test_film_same_tolerance_moves_threshold():
    """The threshold in bits: the same difference is "equal" at a large tolerance, "no" at zero."""
    raw = _png_of(_stripes(RED))
    other = _flip(raw, Image.FLIP_LEFT_RIGHT)
    apart = _hamming(_film_hash(raw), _film_hash(other))
    assert apart > 0
    assert image_film_same(raw, other, tolerance=0) is False
    assert image_film_same(raw, other, tolerance=apart) is True


def test_film_same_empty_frame_is_not_same():
    """An empty frame is not "identical": a lost shot must not eat a film frame."""
    raw = _png()
    assert image_film_same(b'', raw) is False
    assert image_film_same(raw, b'') is False
    assert image_film_same(b'', b'') is False


def test_film_same_broken_frame_does_not_raise():
    """An unreadable frame — the answer `False`, not an exception: a run does not fall over a frame."""
    assert image_film_same(_png(), b'not an image at all') is False
    assert image_film_same(b'garbage', b'more garbage') is False


def test_film_hash_is_stable_and_hamming_counts_bits():
    """The hash is deterministic, `distance` counts the differing bits."""
    raw = _png()
    assert _film_hash(raw) == _film_hash(raw)
    assert _hamming(0, 0) == 0
    assert _hamming(0b1011, 0b0001) == 2


def test_film_pillow_missing_reports_words(tmp_path, monkeypatch):
    """No Pillow — a worded refusal, not `ImportError`: the CLI output is readable."""
    monkeypatch.setitem(sys.modules, 'PIL', None)
    with pytest.raises(RuntimeError, match='Pillow'):
        _pillow()


# ── bringing frames to a shared size ─────────────────────────────────────

def test_film_align_levels_heights_to_median():
    """All frames one height — the median — and a shared width: GIF lays frame on frame."""
    shots = _film_align([Image.new('RGB', (60, 40), RED),
                         Image.new('RGB', (60, 300), BLUE),
                         Image.new('RGB', (60, 50), (10, 10, 10))])
    assert [one.size for one in shots] == [(60, 50)] * 3
    assert all(one.mode == 'RGB' for one in shots)


def test_film_align_pads_short_frame_below():
    """A short frame is extended with white BELOW: content stays in its places."""
    short, tall = Image.new('RGB', (30, 10), RED), Image.new('RGB', (30, 30), BLUE)
    first = _film_align([short, tall, Image.new('RGB', (30, 20), BLUE)])[0]
    assert first.size == (30, 20)
    assert first.getpixel((15, 5)) == RED
    assert first.getpixel((15, 19)) == (255, 255, 255)


def test_film_align_shrinks_tall_frame_whole():
    """A tall frame shrinks WHOLE, not crops: the frame bottom is buttons and results."""
    shots = _film_align([Image.new('RGB', (10, 20), RED),
                         Image.new('RGB', (10, 60), BLUE),
                         Image.new('RGB', (10, 30), BLUE)])
    assert [one.size for one in shots] == [(10, 30)] * 3
    assert shots[1].getpixel((5, 2)) == BLUE


def test_film_fit_scales_by_width_and_keeps_height():
    """A frame shrinks to the film width, the height is kept: `height=0` — do not cut."""
    assert _film_fit(Image.new('RGB', (1200, 900), RED), 600, 0).size == (600, 450)
    assert _film_fit(Image.new('RGB', (1200, 900), RED), 600, 100).size == (600, 100)


def test_film_fit_leaves_narrow_frame():
    """A frame already of the asked width is not stretched: quality is not jumped up."""
    assert _film_fit(Image.new('RGB', (120, 80), RED), 600, 0).size == (120, 80)


# ── captions, title card, palette ────────────────────────────────────────

def test_film_label_prefers_given_number():
    """A passed step number outweighs our own count; an empty caption gets the fallback."""
    assert _film_label(None, 2) == 'Step 3'
    assert _film_label(['a'], 1) == 'Step 2'
    assert _film_label(['  ', 'X'], 0) == 'Step 1'
    assert _film_label(['  Step 3 '], 0) == 'Step 3'


def test_film_badge_overlays_strip_on_top():
    """The caption band is OVERLAID on top and grows from the frame width, the bottom untouched."""
    for wide in (300, 600):
        shot = Image.new('RGB', (wide, 100), (255, 255, 255))
        _film_badge(shot, 'Step 3')
        high = max(14, round(wide * IMAGE_FILM_BADGE_PART))
        dark_rows = [y for y in range(100) if shot.getpixel((0, y)) == IMAGE_FILM_DARK]
        assert dark_rows == list(range(high + 1))
        assert shot.getpixel((wide // 2, 99)) == (255, 255, 255)


def test_film_title_dark_frame_with_text_centered():
    """The title card — a dark frame of the same size, text by center, never below `Y_MAX`."""
    small = _film_title((200, 200), IMAGE_FILM_TITLE)
    assert small.size == (200, 200) and small.mode == 'RGB'
    assert small.getpixel((0, 0)) == IMAGE_FILM_DARK
    rows = [y for y in range(200) if any(small.getpixel((x, y)) != IMAGE_FILM_DARK
                                         for x in range(200))]
    assert abs((rows[0] + rows[-1]) / 2 - 100) <= 6

    tall = _film_title((200, 2000), IMAGE_FILM_TITLE)
    lines = [y for y in range(2000) if any(tall.getpixel((x, y)) != IMAGE_FILM_DARK
                                           for x in range(200))]
    center = (lines[0] + lines[-1]) / 2
    assert abs(center - IMAGE_FILM_TITLE_Y_MAX) <= 12


def test_film_palette_reduces_colors_for_gif():
    """Frames go into the GIF palette with the module header's color ceiling."""
    source = Image.new('RGB', (64, 64))
    pixels = [((x * 4) % 256, (y * 4) % 256, (x * y) % 256)
              for y in range(64) for x in range(64)]
    assert len(set(pixels)) > IMAGE_FILM_COLORS
    source.putdata(pixels)
    frame = _film_palette([source])[0]
    assert frame.mode == 'P'
    assert len(frame.getpalette()) // 3 <= IMAGE_FILM_COLORS


# ── image_film_gif ───────────────────────────────────────────────────────────

def test_film_gif_writes_file_and_reports_it(tmp_path):
    """The film is written, `bytes` — the real file size, `path` — where the frames landed."""
    out = tmp_path / 'film.gif'
    got = image_film_gif([_png(RED), _png(BLUE), _png((10, 200, 10))], str(out))
    assert got['error'] == '' and got['frames'] == 3
    assert got['path'] == str(out) and got['bytes'] == out.stat().st_size > 0
    assert Image.open(got['path']).n_frames == got['frames'] + 1  # + title card


def test_film_gif_durations_step_by_step(tmp_path):
    """Durations: the title, regular frames, a long last one."""
    got = image_film_gif([_png(RED), _png(BLUE), _png((10, 200, 10))],
                         str(tmp_path / 'd.gif'))
    gif = Image.open(got['path'])
    durations = []
    for at in range(gif.n_frames):
        gif.seek(at)
        durations.append(gif.info['duration'])
    assert durations == [IMAGE_FILM_TITLE_MS, IMAGE_FILM_FRAME_MS,
                         IMAGE_FILM_FRAME_MS, IMAGE_FILM_LAST_MS]


def test_film_gif_without_title_has_no_extra_frame(tmp_path):
    """An empty `title` — without the title card: the file holds exactly as many frames as shot."""
    got = image_film_gif([_png(RED), _png(BLUE)], str(tmp_path / 't.gif'), title='')
    assert Image.open(got['path']).n_frames == 2


def test_film_gif_frames_count_shots_not_pictures(tmp_path):
    """`frames` — the number of shot frames, not pictures in the file: the run cross-check."""
    got = image_film_gif([_png(RED), _png(BLUE)], str(tmp_path / 'c.gif'))
    assert got['frames'] == 2 and Image.open(got['path']).n_frames == 3


def test_film_gif_single_frame_writes_nothing(tmp_path):
    """One frame — no file at all: a film of one frame is just a frame."""
    out = tmp_path / 'one.gif'
    got = image_film_gif([_png()], str(out))
    assert got['error'] == 'fewer than two frames — no film will come out'
    assert got['frames'] == 1 and got['bytes'] == 0 and got['path'] == ''
    assert not out.exists()


def test_film_gif_broken_frame_is_skipped(tmp_path):
    """A broken frame drops out, the rest assemble: a run is not about one frame."""
    got = image_film_gif([_png(RED), b'zzz', _png(BLUE)], str(tmp_path / 'b.gif'))
    assert got['error'] == '' and got['frames'] == 2
    assert pathlib.Path(got['path']).exists()


def test_film_gif_all_frames_broken_reports_words(tmp_path):
    """Not a single readable frame — a worded refusal, no file is written."""
    out = tmp_path / 'bad.gif'
    got = image_film_gif([b'x', b'y'], str(out))
    assert got['error'] == 'fewer than two readable frames' and not out.exists()


def test_film_gif_creates_missing_folder(tmp_path):
    """The film directory is created: an `out` in a nonexistent path is not an error."""
    out = tmp_path / 'runs' / 'first' / 'film.gif'
    got = image_film_gif([_png(RED), _png(BLUE)], str(out))
    assert out.exists() and got['path'] == str(out)


def test_film_gif_frames_share_one_size(tmp_path):
    """Frames of different heights in files of one size: a short one shows without a tail."""
    got = image_film_gif([_png(RED, 120, 80), _png(BLUE, 120, 400)],
                         str(tmp_path / 's.gif'))
    gif = Image.open(got['path'])
    assert gif.size == (120, 400) and gif.n_frames == 3


def _png_of(shot):
    """PNG bytes of a ready frame."""
    field = io.BytesIO()
    shot.save(field, 'PNG')
    return field.getvalue()


def _png(color=RED, wide=120, tall=80):
    """PNG bytes — a solid-tone frame of a given size."""
    field = io.BytesIO()
    Image.new('RGB', (wide, tall), color).save(field, 'PNG')
    return field.getvalue()


def _stripes(color=RED, wide=120, tall=80):
    """Frames with bands: for a solid-tone picture the hash tells colors apart not at all."""
    shot = Image.new('RGB', (wide, tall), (255, 255, 255))
    draw = ImageDraw.Draw(shot)
    for x in range(0, wide, 30):
        draw.rectangle((x, 10, x + 15, tall - 10), fill=color)
    return shot


def _blocks(color=RED, wide=120, tall=80):
    """Another luma layout: a dark square in the top left corner."""
    shot = Image.new('RGB', (wide, tall), (255, 255, 255))
    ImageDraw.Draw(shot).rectangle((0, 0, wide // 2, tall // 2), fill=color)
    return shot


def _flip(raw, which):
    """The same frame flipped the same way: the luma layout is different."""
    out = io.BytesIO()
    Image.open(io.BytesIO(raw)).transpose(which).save(out, 'PNG')
    return out.getvalue()


def _jpeg(raw, quality=40):
    """The same frame re-read through JPEG: compression noise without a picture change."""
    shot = Image.open(io.BytesIO(raw))
    out = io.BytesIO()
    shot.save(out, 'JPEG', quality=quality)
    return out.getvalue()
