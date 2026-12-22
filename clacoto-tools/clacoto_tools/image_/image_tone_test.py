"""Tests for `image_tone`: row profile, the "band" verdict, deltas and the glass contract — offline.

Frames are solid tones by zones: the row median and the window mean are then
exact numbers, and a "step" and a "gradient" are set by arithmetic, not noise.
"""
import pytest
from PIL import Image

from clacoto_tools.image_.image_tone import (image_tone_band, image_tone_edge,
                               image_tone_glass_contract,
                               image_tone_glass_solve, image_tone_glass_verify,
                               image_tone_row_delta, image_tone_rows)


# ————— rows —————

def test_rows_profile_is_signed_median_per_line(tmp_path):
    got = image_tone_rows(_stepped(tmp_path), step=1)
    assert got['chan'] == 'g-b' and got['count'] == 40
    assert got['rows'][0] == (0, 0) and got['rows'][19] == (19, 0)
    assert got['rows'][20] == (20, 12) and got['rows'][39] == (39, 12)


def test_rows_rect_window_and_flipped_chan(tmp_path):
    path = _stepped(tmp_path)
    got = image_tone_rows(path, rect=(10, 15, 90, 25), step=2, chan='b-g')
    assert got['rect'] == (10, 15, 90, 25)
    assert got['rows'][0] == (15, 0) and got['rows'][-1] == (24, -12)


def test_rows_dark_lines_fall_out_as_none(tmp_path):
    """A dark row (text) does not enter the median: the value is None, count is below h."""
    img = Image.new('RGB', (100, 10), (150, 150, 150))
    img.paste((30, 30, 30), (0, 5, 100, 6))
    got = image_tone_rows(_save(tmp_path, img), step=1)
    assert got['rows'][5] == (5, None) and got['count'] == 9


def test_rows_rejects_junk_chan_and_rect(tmp_path):
    path = _stepped(tmp_path)
    with pytest.raises(ValueError, match='chan'):
        image_tone_rows(path, chan='x-y')
    with pytest.raises(ValueError, match='does not lie'):
        image_tone_rows(path, rect=(0, 0, 500, 10))


# ————— band —————

def test_band_step_is_a_band(tmp_path):
    got = image_tone_band(_stepped(tmp_path), step=1)
    assert got['band'] is True and got['band_y'] == 20
    assert got['jump'] == 12 and got['before'] == 0 and got['after'] == 12
    assert got['max_jump'] == 12


def test_band_gradient_is_not_a_band(tmp_path):
    """Wallpaper with a slow gradient: jumps of 1 — "even", but the place is reported."""
    got = image_tone_band(_stepped(tmp_path, step_grad=1), step=1)
    assert got['band'] is False and got['jump'] == 1 and got['band_y'] == 10


def test_band_single_measured_line_has_no_verdict(tmp_path):
    img = Image.new('RGB', (100, 10), (5, 5, 5))
    img.paste((200, 200, 200), (0, 3, 100, 4))
    got = image_tone_band(_save(tmp_path, img), step=1)
    assert got['band'] is False and got['jump'] is None and got['band_y'] is None


def test_row_delta_same_line_is_honest(tmp_path):
    got = image_tone_row_delta(_card_in_row(tmp_path), 10, (0, 20), (40, 80), height=5)
    assert got['bg_rgb'] == (128, 130, 132) and got['card_rgb'] == (150, 140, 130)
    assert got['delta'] == (22, 10, -2)


def test_row_delta_windows_must_lie_in_frame(tmp_path):
    path = _card_in_row(tmp_path)
    with pytest.raises(ValueError, match='do not lie in the width'):
        image_tone_row_delta(path, 10, (190, 210), (40, 80))
    with pytest.raises(ValueError, match='does not lie in the height'):
        image_tone_row_delta(path, 48, (0, 20), (40, 80), height=5)


def test_edge_zones_and_delta_against_probe(tmp_path):
    img = Image.new('RGB', (200, 10), (200, 200, 200))
    img.paste((150, 150, 150), (50, 0, 53, 10))          # rim 2-3 px
    img.paste((220, 220, 220), (53, 0, 200, 10))         # panel
    got = image_tone_edge(_save(tmp_path, img), 5, 50, w=3)
    assert got['before_rgb'] == (200, 200, 200) and got['edge_rgb'] == (150, 150, 150)
    assert got['after_rgb'] == (220, 220, 220) and got['probe_rgb'] is None
    assert got['delta'] == (-70, -70, -70)
    deep = image_tone_edge(str(got['file']), 5, 50, w=3, probe=(100, 150))
    assert deep['probe_rgb'] == (220, 220, 220) and deep['delta'] == (-70, -70, -70)


def test_edge_geometry_errors(tmp_path):
    path = _save(tmp_path, Image.new('RGB', (200, 10), 'gray'), 'e.png')
    with pytest.raises(ValueError, match='do not lie in the width'):
        image_tone_edge(path, 5, 1, w=3)                 # the background does not fit on the left
    with pytest.raises(ValueError, match='w and height'):
        image_tone_edge(path, 5, 50, w=0)
    with pytest.raises(ValueError, match='probe'):
        image_tone_edge(path, 5, 50, probe=(150, 100))


# ————— glass contract —————

BG, FILL, ALPHA = (100, 120, 140), (150, 120, 90), 128


def test_contract_delta_is_alpha_times_difference():
    got = image_tone_glass_contract(BG, FILL, ALPHA)
    assert got['share'] == round(128 / 255, 4)
    assert got['delta'] == (25.1, 0.0, -25.1)
    assert got['bg'] == BG and got['fill'] == FILL and got['alpha'] == 128


def test_contract_alpha_fourth_channel_is_dropped():
    assert image_tone_glass_contract(BG, FILL + (200,), ALPHA)['fill'] == FILL


def test_contract_alpha_bounds():
    for bad in (0, -1, 256):
        with pytest.raises(ValueError, match='alpha'):
            image_tone_glass_contract(BG, FILL, bad)
    with pytest.raises(ValueError, match='bg'):
        image_tone_glass_contract((1, 2), FILL, ALPHA)


def test_solve_inverts_contract_round_trip():
    d = image_tone_glass_contract(BG, FILL, ALPHA)['delta']
    got = image_tone_glass_solve(BG, d, ALPHA)
    assert got['fill'] == FILL and got['clipped'] == ()
    assert got['delta_check'] == pytest.approx(d, abs=0.02)


def test_solve_clipped_when_alpha_too_small_for_delta():
    got = image_tone_glass_solve((250, 250, 250), (25.5, 0.0, -25.5), 10)
    assert got['clipped'] == ('r', 'b')
    assert got['fill'] == (255, 250, 0)                   # clamped to the scale edges
    assert abs(got['delta_check'][0]) <= 0.2              # stays inside the past-white contract


def test_solve_delta_must_be_three():
    with pytest.raises(ValueError, match='three numbers'):
        image_tone_glass_solve(BG, (1.0, 2.0), ALPHA)


def test_verify_accepts_contract_exact_fill(tmp_path):
    got = image_tone_glass_verify(_pasted_glass(tmp_path), 5, (0, 10), (20, 40),
                                  FILL, ALPHA)
    assert got['ok'] is True
    assert got['measured'] == (25, 10, -5)    # rounded pixels 125,110,95
    assert max(abs(r) for r in got['residual']) <= 1.0


def test_verify_rejects_opaque_paste(tmp_path):
    got = image_tone_glass_verify(_pasted_glass(tmp_path, exact=False), 5,
                                  (0, 10), (20, 40), FILL, ALPHA)
    assert got['ok'] is False and got['measured'] == (50, 20, -10)


def _save(tmp_path, img, name='shot.png'):
    path = str(tmp_path / name)
    img.save(path)
    return path


def _stepped(tmp_path, h=40, split=20, step_grad=0):
    """g-b = 0 on top, = 12 at the bottom; step_grad>0 gives a smooth gradient instead of a step."""
    img = Image.new('RGB', (100, h), (150, 150, 150))
    for y in range(h):
        tone = (y // 10) if step_grad else (12 if y >= split else 0)
        img.paste((150, 150 + tone, 150), (0, y, 100, y + 1))
    return _save(tmp_path, img)


# ————— row_delta / edge —————

def _card_in_row(tmp_path):
    img = Image.new('RGB', (200, 50), (128, 130, 132))
    img.paste((150, 140, 130), (40, 0, 80, 50))          # the "card" x 40..79
    return _save(tmp_path, img)


# ————— verify with a live frame —————

def _pasted_glass(tmp_path, exact=True):
    """Frame: background 100,100,100; the "card" x 20..39 — plate F over the background."""
    a = ALPHA / 255
    img = Image.new('RGB', (100, 20), (100, 100, 100))
    if exact:
        card = tuple(round(b + a * (f - b)) for b, f in zip((100, 100, 100), FILL))
    else:
        card = FILL                                       # error: poured too thick
    img.paste(card, (20, 0, 40, 20))
    return _save(tmp_path, img)
