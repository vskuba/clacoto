"""Tests for `image_grain` — texture measure, grain fitting, finding the skin reference nearby."""
import numpy as np
import pytest
from PIL import Image

from clacoto_tools.image_.image_grain import image_grain_match, image_grain_measure, image_grain_ref

SKIN_BGR = (70, 120, 165)
BLUE_BGR = (180, 60, 40)                                # background: tone and light off-skin


# ----------------------------------------------------------------- measure

def test_measure_noise_and_flat(tmp_path):
    noisy = _im(tmp_path, 'n.png', _noisy((64, 64, 3), 6))
    res = image_grain_measure(noisy)
    assert res['box'] is None and res['scale'] == 1.0 and res['n'] == 4096
    assert all(s > 0.5 for s in res['sigma']) and res['sharp'] > 1
    flat = _im(tmp_path, 'f.png', np.full((64, 64, 3), 120, np.uint8))
    flat_res = image_grain_measure(flat)
    assert all(abs(s) < 0.2 for s in flat_res['sigma'])
    assert flat_res['sharp'] < 0.5 and flat_res['luma'] == 120.0


def test_measure_box_and_scale(tmp_path):
    path = _im(tmp_path, 'n.png', _noisy((64, 64, 3), 6))
    res = image_grain_measure(path, box=(10, 10, 30, 30))
    assert res['n'] == 400 and res['box'] == [10, 10, 30, 30]
    res = image_grain_measure(path, scale_to=32)          # brings only down
    assert res['scale'] == 0.5 and res['n'] == 1024 and 'small' not in res
    res = image_grain_measure(path, scale_to=200)         # does not blow up
    assert res['small'] is True and res['scale'] == 1.0 and res['n'] == 4096


def test_measure_mask_selects_pixels(tmp_path):
    path = _im(tmp_path, 'n.png', _noisy((64, 64, 3), 6))
    mask_arr = np.zeros((64, 64), np.uint8)
    mask_arr[:32] = 255
    mask = str(tmp_path / 'm.png')
    cv2.imwrite(mask, mask_arr)
    assert image_grain_measure(path, mask=mask)['n'] == 2048
    # window and mask are cut by one box: a third of the window stays under the mask
    assert image_grain_measure(path, box=(0, 20, 64, 64), mask=mask)['n'] == 12 * 64


def test_measure_errors(tmp_path):
    with pytest.raises(ValueError, match='cannot read the frame'):
        image_grain_measure(str(tmp_path / 'nope.png'))
    path = _im(tmp_path, 'n.png', _noisy((64, 64, 3), 4))
    with pytest.raises(ValueError, match='the area is empty'):
        image_grain_measure(path, box=(70, 70, 90, 90))
    with pytest.raises(ValueError, match='cannot read the mask'):
        image_grain_measure(path, mask=str(tmp_path / 'm.png'))
    dark = str(tmp_path / 'dark.png')
    cv2.imwrite(dark, np.zeros((64, 64), np.uint8))
    with pytest.raises(ValueError, match='no pixels under the mask'):
        image_grain_measure(path, mask=dark)


# ------------------------------------------------------------------- match

def test_match_adds_gauss_noise(tmp_path):
    patch = _im(tmp_path, 'p.png', _noisy((48, 48, 3), 0.4, seed=3))
    want = {'sigma': [3.0, 3.0, 3.0],
            'sharp': image_grain_measure(patch)['sharp'] * 3 + 10}
    res = image_grain_match(patch, str(tmp_path / 'a1.png'), want)
    assert res['added'] == 'gauss' and res['blurred'] is False
    assert all(a > b for a, b in zip(res['after']['sigma'], res['before']['sigma']))
    assert all(0.5 * w <= a <= 1.3 * w
               for a, w in zip(res['after']['sigma'], want['sigma']))


def test_match_is_deterministic(tmp_path):
    patch = _im(tmp_path, 'p.png', _noisy((48, 48, 3), 0.4, seed=3))
    want = {'sigma': [3.0, 3.0, 3.0], 'sharp': 1000.0}
    image_grain_match(patch, str(tmp_path / 'a1.png'), want)
    image_grain_match(patch, str(tmp_path / 'a2.png'), want)
    assert (tmp_path / 'a1.png').read_bytes() == (tmp_path / 'a2.png').read_bytes()


def test_match_blurs_sharper_patch_without_grain(tmp_path):
    checker = np.where(((np.arange(48)[:, None] + np.arange(48)[None, :]) % 2)[..., None],
                       150, 100).repeat(3, axis=2).astype('uint8')
    patch = _im(tmp_path, 'p.png', checker)
    res = image_grain_match(patch, str(tmp_path / 'a.png'),
                            {'sigma': [0.2, 0.2, 0.2], 'sharp': 1.0})
    assert res['blurred'] is True and res['added'] == ''
    assert res['after']['sharp'] < res['before']['sharp']


def test_match_rejects_missing_patch(tmp_path):
    with pytest.raises(ValueError, match='cannot read the patch'):
        image_grain_match(str(tmp_path / 'nope.png'), str(tmp_path / 'a.png'),
                          {'sigma': [1, 1, 1], 'sharp': 10})


# --------------------------------------------------------------------- ref


def test_ref_own_core_when_skin_only_on_face(tmp_path):
    photo = _face_photo(tmp_path, 'own.png', BLUE_BGR)
    res = image_grain_ref(photo, (80, 80, 120, 120))
    assert res['own'] is True and res['flat'] is False
    assert res['box'] == [90, 92, 110, 114]              # the core of the face itself
    assert res['skin_part'] == 1.0


def test_ref_finds_nearby_skin_window(tmp_path):
    # skin with grain across the whole frame: the ring around the face passes on
    # color and texture — the reference is taken OUTSIDE, not from the face core
    rng = np.random.default_rng(5)
    img = np.clip(np.asarray(SKIN_BGR)[None, None, :]
                  + rng.normal(0, 6, (200, 200, 3)), 0, 255).astype(np.uint8)
    photo = _im(tmp_path, 'skin.png', img)
    res = image_grain_ref(photo, (80, 80, 120, 120))
    assert res['own'] is False and res['flat'] is False
    assert res['skin_part'] > 0.5
    x0, y0, x1, y1 = res['box']
    assert not (x0 < 120 and x1 > 80 and y0 < 120 and y1 > 80)   # does not cross the face


def test_ref_flags_smooth_background(tmp_path):
    img = np.zeros((200, 200, 3), np.uint8)
    img[:, :] = SKIN_BGR                                # "skin" everywhere, but smooth
    rng = np.random.default_rng(11)
    img[80:120, 80:120] = np.clip(
        np.asarray(SKIN_BGR)[None, None, :] + rng.normal(0, 6, (40, 40, 3)),
        0, 255).astype('uint8')
    photo = _im(tmp_path, 'flat.png', img)
    res = image_grain_ref(photo, (80, 80, 120, 120))
    assert res['flat'] is True and res['own'] is False


def test_ref_rejects_missing_photo(tmp_path):
    with pytest.raises(ValueError, match='cannot read the frame'):
        image_grain_ref(str(tmp_path / 'nope.png'), (0, 0, 10, 10))


# ————— private helpers —————

def _im(tmp_path, name, arr):
    path = str(tmp_path / name)
    assert cv2.imwrite(path, arr)
    return path


def _noisy(shape, sigma, seed=7):
    rng = np.random.default_rng(seed)
    return np.clip(np.round(rng.normal(128, sigma, shape)), 0, 255).astype('uint8')


def _face_photo(tmp_path, name, surround):
    """A portrait mockup 200x200: the face template at (80,80)-(120,120), around — `surround`."""
    img = np.zeros((200, 200, 3), np.uint8)
    img[:, :] = surround
    img[80:120, 80:120] = SKIN_BGR
    rng = np.random.default_rng(11)
    img[80:120, 80:120] = np.clip(
        img[80:120, 80:120].astype(int) + rng.normal(0, 6, (40, 40, 3)),
        0, 255).astype('uint8')
    return _im(tmp_path, name, img)


@pytest.fixture(autouse=True, scope='module')
def _cv2():
    """cv2 at run time, not at collection: every xdist worker collects every file, and a
    collection-time importorskip loads opencv into all workers at once. With
    `--dist loadfile` only the worker that owns this file pays; no cv2 — the tests skip.
    """
    global cv2
    cv2 = pytest.importorskip('cv2')
    yield
