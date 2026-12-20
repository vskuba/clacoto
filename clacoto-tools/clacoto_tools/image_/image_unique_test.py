"""Tests for `image_unique` — perceptual hashes, landmark points and the processing price.

Each frame is assembled in memory and written only to `tmp_path`; `cv2` works
on synthetics, the tests know neither the network nor live frames. We measure
real numbers: hash invariance to luma, bit complementation under mirroring,
ORB-point survival under rotation, and grain/sharpness reconciliation on the
COMMON pixels after a crop.
"""

import numpy as np
import pytest

from clacoto_tools.image_.image_unique import image_unique_cost, image_unique_diff, image_unique_hash

FLAT_GRAY = 120
FLAT_AHASH = '0' * 16
FLAT_PHASH = '8' + '0' * 15          # the DC bit only: the median skips it


# -------------------------------------------------------------------- hash

def test_hash_format_and_determinism(tmp_path):
    """Three keys, 16 hex digits each; the second measurement is the same."""
    path = _noise(tmp_path, 'a.png')
    res, again = image_unique_hash(path), image_unique_hash(path)
    assert set(res) == {'ahash', 'dhash', 'phash'}
    for key in res:
        assert len(res[key]) == 16 and int(res[key], 16) >= 0
    assert res == again


def test_hash_flat_frame_is_all_zeros_but_dc(tmp_path):
    """A flat frame: `ahash`/`dhash` are zero, `phash` lights only the DC bit."""
    res = image_unique_hash(_write(tmp_path, 'flat.png', np.full((64, 64), FLAT_GRAY, np.uint8)))
    assert res['ahash'] == FLAT_AHASH and res['dhash'] == FLAT_AHASH
    assert res['phash'] == FLAT_PHASH


def test_hash_invariant_to_uniform_brightness(tmp_path):
    """A constant brightening moves none of the three hashes.

    The `ahash` and `phash` thresholds come from the frame's own mean/median,
    and the `dhash` step sign does not change from a constant: even if luma
    shifted by forty, deduplication must see the same frame.
    """
    before = _noise(tmp_path, 'a.png')
    assert image_unique_hash(before) == image_unique_hash(
        _write(tmp_path, 'b.png', _brighten(before, 40)))


def test_hash_unreadable_frame_raises(tmp_path):
    with pytest.raises(ValueError, match='cannot read the frame'):
        image_unique_hash(str(tmp_path / 'nope.png'))


# -------------------------------------------------------------------- diff

def test_diff_same_frame_is_zero_and_fully_matched(tmp_path):
    """The same frame: zeros on all hashes and all points matched."""
    path = _scene(tmp_path, 'a.png')
    res = image_unique_diff(path, path)
    assert set(res) == {'ahash', 'dhash', 'phash', 'mean_of', 'points',
                        'matched', 'points_share', 'recognizable', 'threshold'}
    assert res['ahash'] == res['dhash'] == res['phash'] == 0
    assert res['mean_of'] == 0.0 and res['recognizable'] is True and res['threshold'] == 10
    assert res['points'] > 0 and res['matched'] == res['points']
    assert res['points_share'] == 1.0


def test_diff_rotation_breaks_hashes_and_keeps_points(tmp_path):
    """Rotation: the hashes crumble (deduplication will not recognize them), the points all hold.

    Exactly the pair of numbers the module is written for: by hashes the frame
    looks different, while angle-normalized ORB descriptors match one to one.
    """
    before = _scene(tmp_path, 'a.png')
    res = image_unique_diff(before, _write(
        tmp_path, 'r.png', cv2.rotate(cv2.imread(before), cv2.ROTATE_90_COUNTERCLOCKWISE)))
    assert res['recognizable'] is False and res['mean_of'] > res['threshold']
    assert res['dhash'] > 0
    assert res['points'] > 0 and res['points_share'] >= 0.8


def test_diff_unrelated_scenes_not_recognizable(tmp_path):
    """Two different frames: the mean distance far beyond the bar, few points."""
    res = image_unique_diff(_scene(tmp_path, 'a.png', seed=7),
                            _scene(tmp_path, 'b.png', seed=99))
    assert res['recognizable'] is False and res['mean_of'] > res['threshold']
    assert res['points'] > 0 and res['points_share'] < 0.5


def test_diff_gradient_and_flip_are_bit_complements(tmp_path):
    """A gradient and its mirror: `ahash`/`dhash` — full complements, `phash` is blind.

    The step signs and half the bright pixels flip — every bit — while the low
    DCT frequencies barely change from mirroring: you can see the hashes pull
    the verdict apart and `mean_of` is taken between them.
    """
    grad = np.tile(np.linspace(0, 255, 64).astype('uint8'), (64, 1))
    res = image_unique_diff(_write(tmp_path, 'g.png', grad),
                            _write(tmp_path, 'f.png', np.fliplr(grad)))
    assert res['ahash'] == res['dhash'] == 64
    assert res['phash'] < 10
    assert res['recognizable'] is False and res['mean_of'] > res['threshold']


def test_diff_crop_breaks_hashes(tmp_path):
    """A crop of the same scene — by hashes already "another frame": the composition moved."""
    big = _scene(tmp_path, 'big.png', seed=11, shape=(480, 640))
    crop = _write(tmp_path, 'crop.png', cv2.imread(big)[120:360, 160:480])
    res = image_unique_diff(big, crop)
    assert res['recognizable'] is False and res['mean_of'] > res['threshold']


def test_diff_flat_frames_have_no_points(tmp_path):
    """Flat frames: hashes are equal, ORB has no pretects at all — the empty-list branch."""
    flat = np.full((64, 64), FLAT_GRAY, np.uint8)
    res = image_unique_diff(_write(tmp_path, 'a.png', flat), _write(tmp_path, 'b.png', flat))
    assert res['mean_of'] == 0.0 and res['recognizable'] is True
    assert res['points'] == 0 and res['matched'] == 0 and res['points_share'] == 0.0


# -------------------------------------------------------------------- cost

def test_cost_same_frame_costs_nothing(tmp_path):
    """The same frame: the grain and sharpness ratios are exactly 1, the verdict — photorealistic."""
    path = _noise(tmp_path, 'a.png')
    res = image_unique_cost(path, path)
    assert res['grain'] == res['sharpness'] == 1.0
    assert res['brightness_before'] == res['brightness_after']
    assert res['photoreal'] is True


def test_cost_blur_costs_sharpness_and_grain(tmp_path):
    """Blur is the price: sharpness and grain drop, the frame is "smoother than the original"."""
    before = _noise(tmp_path, 'a.png')
    res = image_unique_cost(before, _write(
        tmp_path, 'b.png', cv2.GaussianBlur(cv2.imread(before), (0, 0), 4)))
    assert res['sharpness'] < 0.8 and res['sharpness_after'] < res['sharpness_before']
    assert res['grain'] < 0.8 and res['photoreal'] is False


def test_cost_uniform_brightness_is_free(tmp_path):
    """Brightening leaves grain and sharpness alone: the kernels measure steps only."""
    before = _noise(tmp_path, 'a.png')
    res = image_unique_cost(before, _write(tmp_path, 'b.png', _brighten(before, 40)))
    assert res['grain'] == res['sharpness'] == 1.0 and res['photoreal'] is True
    assert res['brightness_after'] == round(res['brightness_before'] + 40.0, 1)


def test_cost_crop_measured_on_shared_pixels(tmp_path):
    """The crop is located in the original and reconciled on the same pixels: zero price.

    Without the `matchTemplate` anchoring the crop would balloon to the
    original's size, and sharpness would show interpolation, not processing.
    """
    before = _scene(tmp_path, 'big.png', seed=11, shape=(480, 640))
    crop = _write(tmp_path, 'crop.png', cv2.imread(before)[120:360, 160:480])
    res = image_unique_cost(before, crop)
    assert res['grain'] == res['sharpness'] == 1.0 and res['photoreal'] is True


def test_cost_upscaled_after_is_rescaled_back(tmp_path):
    """A frame scaled up twofold is brought back to the original size — the same price."""
    before = _scene(tmp_path, 'a.png', seed=11, shape=(480, 640))
    up = cv2.resize(cv2.imread(before), (1280, 960), interpolation=cv2.INTER_AREA)
    res = image_unique_cost(before, _write(tmp_path, 'up.png', up))
    assert res['grain'] == res['sharpness'] == 1.0 and res['photoreal'] is True
    assert res['brightness_after'] == res['brightness_before']


def test_cost_unreadable_frame_raises(tmp_path):
    """Either of the pair unreadable — the same ValueError as the hashes'."""
    good = _noise(tmp_path, 'a.png')
    with pytest.raises(ValueError, match='cannot read one of the frames'):
        image_unique_cost(good, str(tmp_path / 'nope.png'))
    with pytest.raises(ValueError, match='cannot read one of the frames'):
        image_unique_cost(str(tmp_path / 'nope.png'), good)


# ————— private helpers —————

def _write(tmp_path, name, arr):
    path = tmp_path / name
    assert cv2.imwrite(str(path), arr)
    return str(path)


def _noise(tmp_path, name, shape=(64, 64), seed=7, lo=60, hi=170):
    """Pixel noise in a mid tone — no clipping, no dips to black."""
    arr = np.random.default_rng(seed).integers(lo, hi, shape, dtype='uint8')
    return _write(tmp_path, name, arr)


def _scene(tmp_path, name, seed=7, shape=(256, 256)):
    """A frame with real corners: blurred noise plus random plates — for ORB."""
    rng = np.random.default_rng(seed)
    im = np.clip(np.round(rng.normal(128, 12, shape)), 0, 255).astype('uint8')
    im = cv2.GaussianBlur(im, (0, 0), 2)
    for _ in range(12):
        x = int(rng.integers(0, shape[1] - 40))
        y = int(rng.integers(0, shape[0] - 40))
        cv2.rectangle(im, (x, y), (x + int(rng.integers(10, 40)),
                                   y + int(rng.integers(10, 40))), int(rng.integers(0, 255)), -1)
    return _write(tmp_path, name, im)


def _brighten(path, delta):
    im = cv2.imread(path)
    return np.clip(im.astype('int16') + delta, 0, 255).astype('uint8')


@pytest.fixture(autouse=True, scope='module')
def _cv2():
    """cv2 at run time, not at collection: every xdist worker collects every file, and a
    collection-time importorskip loads opencv into all workers at once. With
    `--dist loadfile` only the worker that owns this file pays; no cv2 — the tests skip.
    """
    global cv2
    cv2 = pytest.importorskip('cv2')
    yield
