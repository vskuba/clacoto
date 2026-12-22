"""Tests for `image_sheet` — offline: the grid is built from PIL squares in tmp_path.

The mtime order is checked by cell color (not by reading captions): each file's
preview is its own solid tone, so the order reads straight off the sheet raster.
"""
import os
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

import clacoto_tools.image_.image_sheet as sheet
from clacoto_tools.image_.image_sheet import IMAGE_SHEET_BAR, image_sheet, image_sheet_crops

NOW = datetime(2026, 5, 1, 12, 0)
COLORS = {'old.png': (200, 0, 0), 'mid.png': (0, 200, 0), 'new.png': (0, 0, 200)}


def test_sheet_orders_cells_by_mtime_and_sizes_grid(tmp_path):
    """Left to right — from old to new; the sheet size = the grid with caption margins."""
    files = _frames(tmp_path)
    got = image_sheet(files, str(tmp_path / 'sheet.png'), cols=3, thumb=30)
    assert got['n'] == 3 and Path(got['out']).exists()
    sheet = Image.open(got['out'])
    assert sheet.size == (3 * 30, 1 * (30 + IMAGE_SHEET_BAR))
    assert _cell_px(sheet, 0) == COLORS['old.png']      # the oldest comes first
    assert _cell_px(sheet, 1) == COLORS['mid.png']
    assert _cell_px(sheet, 2) == COLORS['new.png']


def test_sheet_wraps_rows_left_to_right(tmp_path):
    """Four frames in two columns: the second row picks up the rest by mtime."""
    files = []
    for name, c, age in zip((f'{c}.png' for c in 'abcd'),
                            [(200, 0, 0), (0, 200, 0), (0, 0, 200), (200, 200, 0)],
                            (4.0, 3.0, 2.0, 1.0)):
        img = Image.new('RGB', (40, 40), c)
        img.save(tmp_path / name)
        ts = (NOW - timedelta(hours=age)).timestamp()
        os.utime(tmp_path / name, (ts, ts))
        files.append(str(tmp_path / name))
    sheet = Image.open(image_sheet(files, str(tmp_path / 's.png'),
                                   cols=2, thumb=30)['out'])
    assert sheet.size == (60, 2 * (30 + IMAGE_SHEET_BAR))
    assert _cell_px(sheet, 0, 0) == (200, 0, 0)         # a — the oldest
    assert _cell_px(sheet, 1, 1) == (200, 200, 0)       # d — the newest


def test_sheet_keeps_aspect_when_thumbing(tmp_path):
    """A wide frame is not squashed in the cell: the preview is 30x15, below — white fill."""
    path = tmp_path / 'wide.png'
    Image.new('RGB', (400, 200), (10, 10, 10)).save(path)
    got = image_sheet([str(path)], str(tmp_path / 's.png'), cols=1, thumb=30)
    sheet = Image.open(got['out'])
    assert sheet.getpixel((15, IMAGE_SHEET_BAR + 8)) == (10, 10, 10)
    assert sheet.getpixel((15, IMAGE_SHEET_BAR + 28)) == (255, 255, 255)


def test_crops_by_box_lay_side_by_side(tmp_path):
    """One box cropped from two frames in a row: each region tone at its own position."""
    a = Image.new('RGB', (40, 40), (128, 128, 128))
    a.paste((200, 0, 0), (10, 10, 30, 30))
    b = Image.new('RGB', (40, 40), (128, 128, 128))
    b.paste((0, 0, 200), (10, 10, 30, 30))
    files = []
    for name, img, age in (('a.png', a, 1.0), ('b.png', b, 0.0)):
        img.save(tmp_path / name)
        ts = (NOW - timedelta(hours=age)).timestamp()
        os.utime(tmp_path / name, (ts, ts))
        files.append(str(tmp_path / name))
    out = tmp_path / 'crops.png'
    got = image_sheet_crops(files, str(out), box=(10, 10, 30, 30), cols=2, thumb=30)
    assert got['n'] == 2
    sheet = Image.open(out)
    assert _cell_px(sheet, 0) == (200, 0, 0)            # a — older, first
    assert _cell_px(sheet, 1) == (0, 0, 200)            # b — newer, in the second cell


def test_crops_of_smaller_frame_are_clipped_not_burst(tmp_path):
    """A frame smaller than the crop does not burst: the actual region is taken, no holes."""
    path = tmp_path / 'small.png'
    Image.new('RGB', (12, 12), (5, 100, 5)).save(path)
    out = tmp_path / 'c.png'
    image_sheet_crops([str(path)], str(out), box=(-5, -5, 1000, 1000), cols=1, thumb=30)
    assert Image.open(out).getpixel((5, IMAGE_SHEET_BAR + 5)) == (5, 100, 5)


def test_crops_skip_unreadable_frame(tmp_path):
    """A broken file is skipped in silence, a live frame lands in the first cell."""
    good = _frames(tmp_path, names=('good.png',), age_h=(0.0,), color=(7, 7, 7))
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'not an image')
    got = image_sheet_crops([str(bad), *good], str(tmp_path / 's.png'),
                            box=(0, 0, 40, 40), cols=2, thumb=30)
    assert got['n'] == 1
    assert _cell_px(Image.open(got['out']), 0) == (7, 7, 7)



def test_cli_face_mode_without_box_crops_by_landmark(tmp_path, monkeypatch):
    """--mode face_hair without --box goes through image_sheet_crops and its landmark path."""
    seen = {}

    def fake_crops(files, out, **kwargs):
        seen.update(kwargs)
        return {'out': out, 'n': 0}

    def fake_sheet(*args, **kwargs):
        raise AssertionError('plain grid called for a face mode')

    monkeypatch.setattr(sheet, 'image_sheet_crops', fake_crops)
    monkeypatch.setattr(sheet, 'image_sheet', fake_sheet)
    image = tmp_path / 'face.png'
    image.write_bytes(b'')
    sheet._image_sheet_main([str(image), '--out', str(tmp_path / 'out.png'),
                             '--mode', 'face_hair'])
    assert seen['mode'] == 'face_hair' and seen['box'] is None


def _frames(tmp_path, names=('old.png', 'mid.png', 'new.png'), age_h=(2.0, 1.0, 0.0),
            size=(40, 40), color=None):
    """Solid square frames with a given mtime age."""
    paths = []
    for name, age in zip(names, age_h):
        img = Image.new('RGB', size, color or COLORS[name])
        path = tmp_path / name
        img.save(path)
        ts = (NOW - timedelta(hours=age)).timestamp()
        os.utime(path, (ts, ts))
        paths.append(str(path))
    return paths


def _cell_px(sheet, col, row=0, thumb=30):
    """The center pixel of the (i,j) cell preview of the sheet."""
    return sheet.getpixel((col * thumb + thumb // 2,
                           row * (thumb + IMAGE_SHEET_BAR) + IMAGE_SHEET_BAR + thumb // 2))
