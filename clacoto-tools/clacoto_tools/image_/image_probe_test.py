"""Tests for `image_probe`: zone geometry and patch measurement — offline, on generated frames.

Frames are drawn with PIL into tmp_path: flat tones so a zone's median is an
exact number and Δ is a tone difference, not live-shot statistics.
"""
import pytest
from PIL import Image

from clacoto_tools.image_.image_probe import image_probe_diff, image_probe_zones


BOX = [20, 20, 80, 80]
GRAY, RED = (200, 200, 200), (255, 0, 0)


def test_zones_without_kps_cut_box_by_fixed_ratios():
    """Without points: top 30%, core 30-85% by height and a quarter at the side, bottom 15%."""
    z = image_probe_zones([0, 0, 100, 200])
    assert z['top'] == (0, 0, 100, 60)
    assert z['core'] == (25, 60, 75, 170)
    assert z['bottom'] == (0, 170, 100, 200)


def test_zones_with_kps_follow_eyes_and_mouth():
    """With points: the forehead between eyes and mouth, the oval and body — by the mask's same fractions."""
    kps = [[10, 40], [30, 40], [20, 60], [12, 90], [28, 90]]   # eyes y=40, mouth y=90
    z = image_probe_zones([0, 0, 100, 200], kps, body=0.45)
    # fh = 90-40 = 50: above_oval up to 40-17.5=22, forehead 22..85, cheeks 90..160.
    assert z['above_oval'] == (0, 0, 100, 22)
    assert z['forehead'] == (60, 22, 40, 85)
    assert z['cheeks'] == (60, 90, 40, 160)
    assert z['below_oval'] == (0, 120, 100, 200)
    assert z['body_zone'] == (0, 200, 100, 290)


def test_identical_frames_are_zero_everywhere(tmp_path):
    """The same file on both sides: no Δ, no trace outside the box, no seam."""
    a = _frame(tmp_path, 'a.png', GRAY)
    got = image_probe_diff(a, a, BOX)
    assert got['outside'] == 0 and got['seam'] == 0
    for zone in got['zones'].values():
        assert zone['delta'] == pytest.approx([0.0, 0.0, 0.0])


def test_patch_inside_box_shows_rgb_delta_and_clean_outside(tmp_path):
    """A patch inside the box: zone medians — the new tone against the old, 0 outside the box."""
    src = _frame(tmp_path, 'src.png', GRAY)
    comp = _frame(tmp_path, 'comp.png', GRAY, patch=(20, 20, 80, 80), patch_color=RED)
    got = image_probe_diff(comp, src, BOX)
    # RGB order, not BGR: red is [255, 0, 0].
    assert got['zones']['top']['now'] == pytest.approx([255.0, 0.0, 0.0])
    assert got['zones']['top']['was'] == pytest.approx([200.0, 200.0, 200.0])
    assert got['zones']['core']['delta'] == pytest.approx([55.0, -200.0, -200.0])
    assert got['outside'] == 0


def test_touch_outside_box_is_caught(tmp_path):
    """A touched column outside the box — outside must show the graze size."""
    src = _frame(tmp_path, 'src.png', GRAY)
    comp = _frame(tmp_path, 'comp.png', GRAY)
    img = Image.open(comp)
    for y in range(100):
        img.putpixel((0, y), (100, 100, 100))
    img.save(comp)
    got = image_probe_diff(comp, src, BOX)
    assert got['outside'] == 100


def test_seam_is_jump_on_top_band_of_box(tmp_path):
    """Seam: the patch starts right at the box border — a 200 jump on a 2 px band."""
    src = _frame(tmp_path, 'src.png', GRAY)
    comp = _frame(tmp_path, 'comp.png', GRAY, patch=(20, 20, 80, 80), patch_color=RED)
    assert image_probe_diff(comp, src, BOX)['seam'] == 200


def test_seam_is_measured_when_box_starts_at_top(tmp_path):
    """Top border at row 0: the first two rows are still the seam, not zero."""
    src = _frame(tmp_path, 'src.png', GRAY)
    comp = _frame(tmp_path, 'comp.png', GRAY, patch=(20, 0, 80, 80), patch_color=RED)
    assert image_probe_diff(comp, src, [20, 0, 80, 80])['seam'] == 200


def test_whole_frame_box_never_falls_over_edges(tmp_path):
    """box=None — the whole frame: the top slice is empty, seam=0, point-less zones are in place."""
    a = _frame(tmp_path, 'a.png', GRAY)
    got = image_probe_diff(a, a)
    assert got['seam'] == 0 and got['outside'] == 0
    assert set(got['zones']) == {'top', 'core', 'bottom'}


def test_unreadable_pair_raises(tmp_path):
    """Not an image but garbage: an explicit ValueError, not a silent None frame."""
    bad = tmp_path / 'bad.png'
    bad.write_bytes(b'not an image')
    good = _frame(tmp_path, 'good.png', GRAY)
    with pytest.raises(ValueError):
        image_probe_diff(str(bad), good)


def _frame(tmp_path, name, color, patch=None, patch_color=None):
    """A 100x100 frame of a given tone; optionally a 20,20-80,80 patch of its own color."""
    img = Image.new('RGB', (100, 100), color)
    if patch:
        for x in range(patch[0], patch[2]):
            for y in range(patch[1], patch[3]):
                img.putpixel((x, y), patch_color)
    path = str(tmp_path / name)
    img.save(path)
    return path
