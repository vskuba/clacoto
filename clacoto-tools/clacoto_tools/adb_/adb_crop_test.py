"""Tests for `adb_crop`: the natural-size cut, the area trim, the point recalculation — offline.

There is no phone: the frame is either placed as a file in `source` or arrives as PNG bytes
from the substituted `adb_capture`. The arithmetic is checked — the bounds, the trim down to the
screen, the scale of the seen size and the backward walk of the point to the screen; that the cut
is not shrunk is visible from the pixels.
"""
import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

import clacoto_tools.adb_.adb_crop as crop_mod
from clacoto_tools.adb_.adb_crop import ADB_CROP_PAD, adb_crop_box, adb_crop_on, adb_crop_part, adb_crop_point

REPO = Path(__file__).resolve().parents[2]

SCREEN = (200, 400)


# ————— the rectangle —————

def test_adb_crop_box_keeps_natural_pixels(tmp_path):
    """The cut in the original pixels: the pixel of the cut = the pixel of the screen with the same number."""
    screen = _screen_file(tmp_path)
    cut = adb_crop_box((10, 20, 110, 120), path=str(tmp_path / 'cut.png'), source=screen)
    assert cut['path'] == str(tmp_path / 'cut.png')
    assert (cut['box'], cut['size']) == ((10, 20, 110, 120), (100, 100))
    with Image.open(cut['path']) as image:
        assert image.size == (100, 100)
        assert [image.getpixel(xy) for xy in ((0, 0), (37, 91))] == \
            [_pixel(10, 20), _pixel(47, 111)]


def test_adb_crop_box_saved_as_jpeg_by_extension(tmp_path):
    """The path extension is not argued about: the format is taken from it, JPEG reads whole."""
    cut = adb_crop_box((0, 0, 200, 400), path=str(tmp_path / 'cut.jpg'),
                       source=_screen_file(tmp_path))
    with Image.open(cut['path']) as image:
        assert image.format == 'JPEG' and image.size == SCREEN


def test_adb_crop_box_clamped_to_screen(tmp_path):
    """Sticking out past the edge is trimmed to the screen, not drops the computation on an empty rect."""
    cut = adb_crop_box((-30, -40, 260, 480), path=str(tmp_path / 'c.png'),
                       source=_screen_file(tmp_path))
    assert cut['box'] == (0, 0, 200, 400) and cut['size'] == SCREEN


@pytest.mark.parametrize('box', [
    (600, 10, 700, 100),      # entirely past the right edge
    (10, 500, 100, 600),      # entirely below the screen
    (100, 10, 100, 60),       # zero width
])
def test_adb_crop_box_empty_area_is_error(box, tmp_path):
    """The area empty after the trim — a ValueError, not a zero-size file."""
    with pytest.raises(ValueError, match='empty'):
        adb_crop_box(box, path=str(tmp_path / 'c.png'), source=_screen_file(tmp_path))


def test_adb_crop_part_cuts_named_region(tmp_path):
    """The named area — fractions of the screen, counted by the actual frame size."""
    expected = {'top': (0, 0, 200, 200), 'bottom': (0, 200, 200, 400),
                'left': (0, 0, 100, 400), 'right': (100, 0, 200, 400),
                'center': (50, 100, 150, 300)}
    for name, box in expected.items():
        cut = adb_crop_part(name, path=str(tmp_path / f'{name}.png'), source=_screen_file(tmp_path))
        assert cut['box'] == box, name
        assert cut['size'] == (box[2] - box[0], box[3] - box[1]), name


def test_adb_crop_part_unknown_name_lists_choices(tmp_path):
    """A typo in the area name is named by the list of variants, not a silent `top`."""
    with pytest.raises(ValueError, match='top'):
        adb_crop_part('diagonal', source=_screen_file(tmp_path))


# ————— the element by the label —————

def test_adb_crop_on_pads_element_from_dump(tmp_path, monkeypatch):
    """The cut by the element takes the bounds from the dump with a `pad` margin around."""
    _fake_screen(monkeypatch)
    _fake_node(monkeypatch, {'text': 'Profile', 'bounds': (30, 40, 130, 80), 'tap': (80, 60)})
    cut = adb_crop_on('Profile', path=str(tmp_path / 'c.png'))
    assert cut['box'] == (30 - ADB_CROP_PAD, 40 - ADB_CROP_PAD,
                          130 + ADB_CROP_PAD, 80 + ADB_CROP_PAD)
    assert cut['size'] == (148, 88)


def test_adb_crop_on_clamps_pad_at_screen_edge(tmp_path, monkeypatch):
    """The margin at the very edge does not go past the screen: the bounds are trimmed to the frame."""
    _fake_screen(monkeypatch)
    _fake_node(monkeypatch, {'text': 'Bottom', 'bounds': (150, 360, 200, 399), 'tap': (175, 380)})
    cut = adb_crop_on('Bottom', path=str(tmp_path / 'c.png'))
    assert cut['box'] == (126, 336, 200, 400) and cut['size'] == (74, 64)


def test_adb_crop_on_asks_frame_at_full_scale(monkeypatch, tmp_path):
    """The frame for the cut is taken without shrinking — otherwise the sense of the cut is lost."""
    calls = []

    def capture(serial: str = '', max_side: int = 0) -> bytes:
        calls.append((serial, max_side))
        return _png_bytes()

    monkeypatch.setattr(crop_mod, 'adb_capture', capture)
    _fake_node(monkeypatch, {'text': 'X', 'bounds': (0, 0, 10, 10), 'tap': (5, 5)})
    adb_crop_on('X', serial='S7', path=str(tmp_path / 'c.png'))
    assert calls == [('S7', 0)]


def test_adb_crop_on_without_label_names_the_label(monkeypatch):
    """The label is not on the screen — it is named, not an abstract «dump error»."""
    _fake_screen(monkeypatch)
    _fake_node(monkeypatch, {})
    with pytest.raises(RuntimeError, match='Profile'):
        adb_crop_on('Profile')


def test_adb_crop_on_element_without_bounds_points_to_tap(monkeypatch):
    """A tab label without its own bounds — an error with the tap point, cut by the area."""
    _fake_screen(monkeypatch)
    _fake_node(monkeypatch, {'text': 'Diary', 'bounds': (), 'tap': (306, 261)})
    with pytest.raises(RuntimeError, match='306, 261'):
        adb_crop_on('Diary')


# ————— the point recalculation from the cut —————

@pytest.mark.parametrize('seen, expected', [
    ((), (160, 240)),           # the cut was not shrunk — only the shift
    ((400, 500), (160, 240)),  # the «seen» size equals the cut — the multiplier is unit
    ((200, 250), (220, 280)),  # a halved frame: each coordinate is doubled
])
def test_adb_crop_point_maps_back_to_screen(seen, expected):
    """The point from the cut — in the screen coordinates; the scale by `seen` only when it is needed."""
    cut = {'path': 'x', 'box': (100, 200, 500, 700), 'size': (400, 500)}
    assert adb_crop_point(cut, 60, 40, seen=seen) == expected


@pytest.mark.parametrize('broken', [(), [], (0, 0), (300,), 'abc', (0, 250)])
def test_adb_crop_point_ignores_useless_seen(broken):
    """`seen` without two real sizes does not set the multiplier — only the shift remains."""
    cut = {'path': 'x', 'box': (100, 200, 500, 700), 'size': (400, 500)}
    assert adb_crop_point(cut, 60, 40, seen=broken) == (160, 240)


def test_adb_crop_point_truncates_toward_crop_origin():
    """The fractional multiplier is rounded toward the start of the cut, not to its far edge."""
    cut = {'path': 'x', 'box': (10, 20, 110, 120), 'size': (100, 100)}
    assert adb_crop_point(cut, 60, 60, seen=(33, 33)) == (191, 201)


def test_adb_crop_point_of_own_crop_lands_inside_box(tmp_path):
    """The backward walk is closed: the point of its own cut comes back as the point of the source frame."""
    screen = _screen_file(tmp_path)
    cut = adb_crop_box((100, 200, 300, 380), path=str(tmp_path / 'c.png'), source=screen)
    x, y = adb_crop_point(cut, 37, 91)
    assert (x, y) == (137, 291)
    with Image.open(screen) as whole, Image.open(cut['path']) as piece:
        assert whole.getpixel((x, y)) == piece.getpixel((37, 91))


# ————— CLI —————

def test_adb_crop_cli_point_prints_screen_coordinates():
    """`point x y --box …` prints the screen coordinates — offline, without a device."""
    out = _cli('point', '60', '40', '--box', '100,200,500,700')
    assert out[0] == 0 and out[1].split() == ['160', '240']
    _rc, err = _cli('point', '60', '40')
    assert '--box' in err


def test_adb_crop_cli_point_scales_seen_pixels():
    """`--seen WxH` — the same recalculation with the multiplier that `adb_crop_point` makes."""
    out = _cli('point', '60', '40', '--box', '100,200,500,700', '--seen', '200x250')[1]
    assert out.split() == ['220', '280']


def test_adb_crop_cli_bad_part_exits_with_options():
    """The wrong area in the CLI — exit code 1 and the list of the allowed names."""
    code, err = _cli('part', 'diagonal')
    assert code == 1 and 'error in the arguments' in err and 'top' in err


# ————— stand-ins —————


def _pixel(x: int, y: int):
    return (x * 7 % 256, y * 11 % 256, (x + y) % 256)


_PATTERN = {}


def _pattern(size=SCREEN):
    """The frame with a pattern: the pixel depends on the coordinates, by it one sees where the cut was taken from."""
    if size not in _PATTERN:
        raw = bytes(value
                    for y in range(size[1])
                    for x in range(size[0])
                    for value in _pixel(x, y))
        _PATTERN[size] = Image.frombytes('RGB', size, raw)
    return _PATTERN[size]


def _screen_file(tmp_path, size=SCREEN) -> str:
    """The screen shot as a file in `tmp_path` — the input that `source` reads without adb."""
    path = tmp_path / 'screen.png'
    _pattern(size).save(path)
    return str(path)


def _png_bytes(size=SCREEN) -> bytes:
    """The same frame as PNG bytes — the answer of the substituted `adb_capture`."""
    buffer = io.BytesIO()
    _pattern(size).save(buffer, 'PNG')
    return buffer.getvalue()


def _fake_screen(monkeypatch, size=SCREEN):
    """The device screen — bytes from memory; `adb` is not called."""
    monkeypatch.setattr(crop_mod, 'adb_capture', lambda serial='', max_side=0: _png_bytes(size))


def _fake_node(monkeypatch, node: dict):
    """The answer of `adb_ui_find` — a ready node of the dump."""
    monkeypatch.setattr(crop_mod, 'adb_ui_find', lambda query, serial='', exact=False: node)


def _cli(*args):
    """The call of `python -m adb_.adb_crop` without a device; return (code, stderr or stdout)."""
    proc = subprocess.run([sys.executable, '-m', 'clacoto_tools.adb_.adb_crop', *args], cwd=str(REPO),
                          env={'HOME': os.environ['HOME'], 'PYTHONPATH': str(REPO)}, capture_output=True, text=True, timeout=60)
    return proc.returncode, (proc.stdout if proc.returncode == 0 else proc.stderr)