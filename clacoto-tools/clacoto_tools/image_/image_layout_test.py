"""Tests for `image_layout` — the background field, card borders, the dot row, the alpha cutout."""
import sys

import numpy as np
import pytest
from PIL import Image

from clacoto_tools.image_.image_layout import (image_layout_alpha, image_layout_bgfield,
                                 image_layout_cutout, image_layout_dots,
                                 image_layout_edge, main)


# ------------------------------------------------------------------ bgfield

def test_bgfield_rebuilds_background_under_card(tmp_path):
    src = _card_img()
    field = image_layout_bgfield(_png(tmp_path, 'c.png', src))
    assert field.shape == (200, 400, 3) and field.dtype == np.float32
    truth = 100 + 0.12 * np.arange(400)
    assert abs(field[0, 200, 0] - truth[200]) <= 1.0    # outside the card — exact
    assert abs(field[100, 200, 0] - truth[200]) <= 3.0  # under the card — completion
    assert abs(field[100, 380, 0] - truth[380]) <= 1.0


def test_bgfield_uniform_field_is_exact():
    flat = np.full((80, 120, 3), 77, np.uint8)
    field = image_layout_bgfield(flat)
    np.testing.assert_allclose(field, 77.0)


# --------------------------------------------------------------------- edge

def test_edge_finds_card_rows_and_columns(tmp_path):
    path = _png(tmp_path, 'c.png', _card_img())
    e = image_layout_edge(path)
    assert e['axis'] == 'y' and e['rise_at'] == 60 and e['fall_at'] == 140
    assert abs(e['rise_step']) > 0 and abs(e['fall_step']) > 0
    e = image_layout_edge(path, axis='x')
    assert e['rise_at'] == 100 and e['fall_at'] == 300


def test_edge_rejects_bad_axis(tmp_path):
    path = _png(tmp_path, 'c.png', _card_img())
    with pytest.raises(ValueError, match='expected'):
        image_layout_edge(path, axis='z')


def test_dots_centers_pitch_and_active(tmp_path):
    path = _png(tmp_path, 'd.png', _dots_img())
    res = image_layout_dots(path, (24, 36))
    assert len(res['dots']) == 3                        # the 1px stroke is cut by width
    centers = [d['center'] for d in res['dots']]
    assert all(abs(c - e) <= 2 for c, e in zip(centers, (60, 100, 140)))
    assert res['pitch'] == 40
    assert res['active'] == 1                           # brightest of all — the middle dot
    assert res['dots'][1]['peak'] > res['dots'][0]['peak']


def test_dots_no_dots_and_narrow_band(tmp_path):
    path = _png(tmp_path, 'b.png', np.full((60, 200, 3), 100, np.uint8))
    res = image_layout_dots(path, (24, 36))
    assert res['dots'] == [] and res['active'] is None and res['pitch'] is None


# -------------------------------------------------------------------- alpha

def test_alpha_is_sdf_fade():
    a = image_layout_alpha(64, 64, (16, 16, 48, 48), radius=4)
    assert a.dtype == np.uint8 and a.shape == (64, 64)
    assert a[32, 32] == 255                             # the plate's center
    assert a[4, 4] == 0                                 # far away — zero
    assert 0 < a[32, 16] < 255                          # the border — the feather


# ------------------------------------------------------------------- cutout

def test_cutout_alpha_and_hidden_pixels(tmp_path):
    src = _png(tmp_path, 's.png', np.full((64, 64, 3), 200, np.uint8))
    res = image_layout_cutout(src, str(tmp_path / 'o.png'), (16, 16, 48, 48),
                              radius=4)
    assert res['size'] == (64, 64) and res['bytes'] > 0
    assert 0 < res['opaque_pct'] < 100
    arr = np.asarray(Image.open(res['file']))
    assert arr[32, 32, 3] == 255                        # inside the plate — opaque
    assert arr[4, 4, 3] == 0                            # outside — transparent
    assert tuple(arr[4, 4, :3]) == (0, 0, 0)            # zero_hidden under alpha


def test_cutout_rejects_jpeg(tmp_path):
    src = _png(tmp_path, 's.png', np.full((64, 64, 3), 200, np.uint8))
    with pytest.raises(ValueError, match='expected .webp or .png'):
        image_layout_cutout(src, str(tmp_path / 'o.jpg'), (16, 16, 48, 48), radius=4)


# ---------------------------------------------------------------------- CLI

def test_cli_bgfield_prints_points(tmp_path, monkeypatch, capsys):
    path = _png(tmp_path, 'c.png', _card_img())
    monkeypatch.setattr(sys, 'argv', ['prog', 'bgfield', path, '--xy', '200,100'])
    main()
    out = capsys.readouterr().out
    assert 'background field at (200,100)' in out and 'rgb(' in out


def test_cli_edge_reports_bounds(tmp_path, monkeypatch, capsys):
    path = _png(tmp_path, 'c.png', _card_img())
    monkeypatch.setattr(sys, 'argv', ['prog', 'edge', path])
    main()
    out = capsys.readouterr().out
    assert 'start 60' in out and 'end 140' in out


def test_cli_dots_needs_band(tmp_path, monkeypatch, capsys):
    path = _png(tmp_path, 'd.png', _dots_img())
    monkeypatch.setattr(sys, 'argv', ['prog', 'dots', path])
    with pytest.raises(SystemExit, match='--band'):
        main()
    monkeypatch.setattr(sys, 'argv', ['prog', 'dots', path, '--band', '24,36'])
    main()
    assert 'dots 3, active slot 2' in capsys.readouterr().out


def test_cli_cutout_writes_and_reports(tmp_path, monkeypatch, capsys):
    src = _png(tmp_path, 's.png', np.full((64, 64, 3), 200, np.uint8))
    out = str(tmp_path / 'o.png')
    monkeypatch.setattr(sys, 'argv', ['prog', 'cutout', src, '--rect',
                                      '16,16,48,48', '--out', out])
    main()
    assert 'opaque' in capsys.readouterr().out
    assert Image.open(out).mode == 'RGBA'


def test_cli_error_wrapped(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['prog', 'cutout', str(tmp_path / 'no.png'),
                                      '--rect', '0,0,4,4', '--out', 'x.jpg'])
    with pytest.raises(SystemExit, match='error:'):
        main()


def _card_img():
    """A 200x400 frame: a monotone background gradient along x and a white card in the center."""
    x = np.arange(400)
    bg = 100 + 0.12 * x
    img = np.repeat(bg[None, :, None], 200, axis=0).repeat(3, axis=2)
    img[60:140, 100:300, :] = 255.0                     # the card in the frame's center
    return np.clip(np.round(img), 0, 255).astype(np.uint8)


def _png(tmp_path, name, arr):
    path = str(tmp_path / name)
    Image.fromarray(arr).save(path)
    return path


# --------------------------------------------------------------------- dots

def _dots_img():
    """A dot band: background 100, inactive 140, active 180; plus a thin interference column."""
    img = np.full((60, 200, 3), 100, np.uint8)
    yy, xx = np.mgrid[0:60, 0:200]
    for cx, col in ((60, 140), (100, 180), (140, 140)):     # three discs d=12
        img[(yy - 30) ** 2 + (xx - cx) ** 2 <= 36] = col
    img[24:37, 180] = 140                                   # a 1px stroke — not a dot
    return img
