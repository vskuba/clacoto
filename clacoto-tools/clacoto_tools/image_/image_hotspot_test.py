"""Tests for `image_hotspot` — zone borders on a screenshot and percentage `<a>` markup."""
import numpy as np
import pytest
from PIL import Image

from clacoto_tools.image_.image_hotspot import _rects, image_hotspot_markup, image_hotspot_overlay

RED = (255, 0, 0)
BLUE = (0, 191, 255)                                    # CSS deepskyblue = #00BFFF


# ------------------------------------------------------------------- overlay

def test_overlay_draws_rect_pixels(tmp_path):
    shot = _shot(tmp_path)
    res = image_hotspot_overlay(shot, [(10, 10, 20, 20)], out=str(tmp_path / 'o.png'),
                                width=2)
    assert res['drawn'] == 1                            # (x,y,w,h) → border (x0,y0,x1,y1)
    px = np.asarray(Image.open(res['out']))
    assert tuple(px[10, 10]) == RED                     # the border corner
    assert tuple(px[20, 20]) == (100, 100, 100)         # the center is not filled


def test_overlay_boxes_follow_rects_and_points_dotted(tmp_path):
    shot = _shot(tmp_path)
    res = image_hotspot_overlay(shot, [(10, 10, 20, 20)], out=str(tmp_path / 'o.png'),
                                boxes=[(50, 20, 70, 40)], points=[(5, 5)], width=2)
    assert res['drawn'] == 2                            # rects first, then boxes
    assert res['dots'] == 1
    px = np.asarray(Image.open(res['out']))
    assert tuple(px[5, 5]) == BLUE                      # the marker point
    assert tuple(px[20, 50]) == RED                     # the box border along its edge


def test_overlay_default_file_name(tmp_path):
    shot = _shot(tmp_path)
    res = image_hotspot_overlay(shot, [(1, 1, 5, 5)])
    assert res['out'].endswith('shot-hotspots.png')
    assert Image.open(res['out']).size == (100, 60)


def test_overlay_crop_only_echoed(tmp_path):
    shot = _shot(tmp_path)
    res = image_hotspot_overlay(shot, [(10, 10, 20, 20)], out=str(tmp_path / 'o.png'),
                                crop=(0, 0, 50, 60))
    assert res['crop'] == (0, 0, 50, 60)
    assert Image.open(res['out']).size == (100, 60)     # the frame is not cropped


def test_overlay_labels_draw(tmp_path):
    shot = _shot(tmp_path)
    res = image_hotspot_overlay(shot, [(10, 10, 40, 20)], out=str(tmp_path / 'o.png'),
                                labels=['zone'])
    assert res['drawn'] == 1
    px = np.asarray(Image.open(res['out']))
    assert (px == (255, 0, 0)).any()                    # the border and caption are red


# -------------------------------------------------------------------- markup

def test_markup_percents_from_crop():
    res = image_hotspot_markup([(10, 20, 40, 50)], crop=(0, 0, 200, 100))
    assert res['frame'] == {'w': 200, 'h': 100}
    link = res['links'][0]
    assert link.startswith('<a ') and link.endswith('</a>')
    assert 'href="#"' in link
    for frag in ('position:absolute', 'left:5.0%', 'top:20.0%',
                 'width:20.0%', 'height:50.0%'):
        assert frag in link


def test_markup_offsets_by_crop_origin():
    res = image_hotspot_markup([(110, 20, 40, 50)], crop=(100, 0, 200, 100))
    assert res['frame'] == {'w': 100, 'h': 100}
    assert 'left:10.0%' in res['links'][0]
    assert res['crop'] == (100, 0, 200, 100)


def test_markup_hrefs_labels_class(tmp_path):
    res = image_hotspot_markup([(1, 1, 2, 2), (3, 3, 4, 4)], crop=(0, 0, 10, 10),
                               hrefs=['/a'], labels=['zone', ''], cls='zone')
    assert 'href="/a"' in res['links'][0]
    assert 'href="#"' in res['links'][1]                # hrefs shorter than rects
    assert 'aria-label="zone"' in res['links'][0]
    assert 'aria-label' not in res['links'][1]
    assert res['links'][0].count('class="zone"') == 1


def test_markup_without_crop_needs_path(tmp_path):
    with pytest.raises(ValueError, match='a path is needed'):
        image_hotspot_markup([(1, 1, 2, 2)])
    shot = _shot(tmp_path, w=200, h=100)
    res = image_hotspot_markup([(0, 0, 20, 10)], path=shot)
    assert res['frame'] == {'w': 200, 'h': 100}
    assert 'width:10.0%' in res['links'][0]


# -------------------------------------------------------------------- _rects

def test_rects_parsing_and_errors():
    rects, labels = _rects(['10,20,30,40:button', '1,2,3,4'])
    assert rects == [(10, 20, 30, 40), (1, 2, 3, 4)]
    assert labels == ['button', '']
    with pytest.raises(ValueError, match='expected x,y,w,h'):
        _rects(['1,2,3'])


def _shot(tmp_path, w=100, h=60, name='shot.png'):
    path = str(tmp_path / name)
    Image.new('RGB', (w, h), (100, 100, 100)).save(path)
    return path
