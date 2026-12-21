"""Image measurement tools: background, tone, seams, borders, coordinates.

This checks real pixel arithmetic, not mock calls: frames are assembled in
memory and written only to `tmp_path`, images are read from disk exactly as in
battle. Frames stay small (120-200 px) — otherwise the test crawls — and no
smaller than 120 px for `image_audit`: the thin frame edges collapse to zero
on a tiny frame, which is a check of its own.
"""

import pathlib

import numpy as np
import pytest
from PIL import Image, ImageDraw

from clacoto_tools.image_.image_ import (
    IMAGE_AUDIT_EDGES,
    IMAGE_SEAM_STEP,
    _corner_radius,
    _counts,
    _interp,
    _levels_lut,
    _literal_hex,
    _LITERAL_RE,
    _luma,
    _median_luma_profile,
    _mode,
    _spread,
    _tones,
    image_audit,
    image_contract,
    image_diff_zones,
    image_expose,
    image_font,
    image_frac,
    image_literals,
    image_match,
    image_measure,
    image_rect_seams,
    image_seam,
    image_stroke,
)

GREY = (200, 200, 200)
LIGHT = (240, 240, 240)
DARK = (20, 20, 20)

WIDE, TALL = 120, 90


# ── luma arithmetic ───────────────────────────────────────────────────────

def test_luma_is_rec601_weighting():
    """Luma is Rec.601: green outweighs blue, gray returns itself."""
    assert _luma((0, 0, 0)) == 0
    assert _luma((255, 255, 255)) == 255
    assert _luma((255, 0, 0)) == 76
    assert _luma((0, 0, 255)) == 29
    assert _luma((128, 128, 128)) == 128


def test_levels_lut_anchors_background_and_repeats_channels():
    """The levels LUT: background to target, black and white pinned, three channels equal."""
    lut = _levels_lut(170, 214)
    assert len(lut) == 768
    assert lut[0] == 0 and lut[170] == 214 and lut[255] == 255
    for channel in range(3):
        strip = lut[channel * 256:(channel + 1) * 256]
        assert strip == lut[:256]
        assert all(a <= b for a, b in zip(strip, strip[1:]))


def test_interp_clamps_beyond_anchors():
    """The polyline between anchors: inside by segments, outside the edge anchor."""
    assert _interp([0, 100, 255], [0, 50, 255], 50) == 25
    assert _interp([0, 100, 255], [0, 50, 255], 150) == 116
    assert _interp([0, 100, 255], [0, 50, 255], -5) == 0
    assert _interp([0, 100, 255], [0, 50, 255], 300) == 255


def test_median_luma_profile_ignores_single_pixels():
    """The luma median: lone text pixels do not shift it, empty is 0."""
    assert _median_luma_profile([]) == 0
    assert _median_luma_profile([1, 2, 3, 4]) == 3
    assert _median_luma_profile([5] + [1] * 9) == 1


def test_counts_and_mode_rank_colors_by_frequency():
    """Colors by frequency; on a tie, the first encountered."""
    px = np.array([[1, 2, 3], [1, 2, 3], [4, 5, 6], [1, 2, 30]], dtype=np.uint8)
    assert _counts(px) == [((1, 2, 3), 2), ((4, 5, 6), 1), ((1, 2, 30), 1)]
    assert _mode(px) == (1, 2, 3)


def test_spread_is_zero_on_uniform_window():
    """The p95-p5 spread of a uniform window is zero: the tone holds, there is no text."""
    assert _spread(np.full((400, 3), 200, dtype=np.uint8)) == 0
    mixed = np.array([[240, 240, 240]] * 380 + [[20, 20, 20]] * 20, dtype=np.uint8)
    assert _spread(mixed) == 220


def test_tones_groups_neighbouring_lumas_by_frequency():
    """Probes neighbouring in luma are one background; the most frequent comes first."""
    assert _tones([(11, 'a'), (12, 'b'), (60, 'c')]) == [[12, ['a', 'b']], [60, ['c']]]


def test_corner_radius_from_arc_points():
    """The arc radius from its points; an empty point list is 0."""
    assert _corner_radius([(10, 0.5), (5, 2), (1, 8)], 24) == 12.25
    assert _corner_radius([], 24) == 0.0


def test_font_returns_requested_size():
    """The caption font comes back as an object of the right size and with Cyrillic."""
    font = image_font(15)
    assert font.size == 15
    assert font.getbbox('Hello')[2] > 0


# ── image_measure ────────────────────────────────────────────────────────────

def test_measure_reports_mode_luma_and_spread(tmp_path):
    """A solid frame: the mode is the color itself, spread zero, the whole frame measured."""
    got = image_measure(_png(tmp_path, 'flat.png', color=GREY))
    assert got['mode'] == GREY and got['luma'] == 200
    assert got['mean_luma'] == 200 and got['spread'] == 0
    assert got['samples'] == WIDE * TALL


def test_measure_top_lists_leading_colors(tmp_path):
    """`top=2` — the frame two top colors by occurrence count."""
    shot = Image.new('RGB', (100, 100), GREY)
    ImageDraw.Draw(shot).rectangle((0, 0, 9, 49), fill=DARK)
    path = tmp_path / 'two.png'
    shot.save(path)
    assert image_measure(str(path), top=2)['top'] == [(GREY, 9500), (DARK, 500)]


def test_measure_box_measures_only_window(tmp_path):
    """A window in frame fractions: beyond its edges the background is not counted at all."""
    path = _split(tmp_path, 'split.png', left=LIGHT, right=DARK)
    assert image_measure(path, box=(0.5, 0.0, 1.0, 1.0))['luma'] == _luma(DARK)


def test_measure_degenerate_box_raises_words(tmp_path):
    """A window collapsed to 0 rows — a refusal in words, not an empty measurement."""
    with pytest.raises(ValueError, match=r'19x0 px: nothing to measure'):
        image_measure(_png(tmp_path, 'tiny.png', wide=20, tall=20), box=(0.02, 0.005, 0.98, 0.035))


# ── image_audit / image_diff_zones ───────────────────────────────────────────

def test_audit_uniform_frame_is_single_tone(tmp_path):
    """An even frame: all zones and edges in one tone, no warnings."""
    got = image_audit(_png(tmp_path, 'flat.png', wide=200, tall=150, color=GREY))
    assert len(got['tones']) == 1 and len(got['tones'][0][1]) == 13
    assert got['warnings'] == []
    assert {zone['luma'] for zone in got['zones']} == {200}


def test_audit_two_tone_frame_names_both_backgrounds(tmp_path):
    """Two backgrounds in the frame — two tones and a warning where to take the measure window."""
    got = image_audit(_split(tmp_path, 'split.png', wide=200, tall=150))
    assert [t[0] for t in got['tones']] == [_luma(LIGHT), _luma(DARK)]
    assert len(got['warnings']) == 1
    assert 'background is not unified' in got['warnings'][0]
    assert 'take the measure window inside' in got['warnings'][0]


def test_audit_edges_are_checked_separately(tmp_path):
    """Edges are measured by their own windows: the right edge of a dark frame is dark."""
    got = image_audit(_split(tmp_path, 'split.png', wide=200, tall=150))
    assert got['edges']['right']['luma'] == _luma(DARK)
    assert got['edges']['left']['luma'] == _luma(LIGHT)
    assert got['edges']['left']['box'] == IMAGE_AUDIT_EDGES['left']


def test_audit_refuses_empty_grid(tmp_path):
    """A 0x3 grid is a refusal: there are no zones, nothing to audit with."""
    with pytest.raises(ValueError, match=r'grid: expected at least 1x1, got 0x3'):
        image_audit(_png(tmp_path, 'flat.png'), grid=(0, 3))


def test_audit_small_frame_edge_says_not_measurable(tmp_path):
    """A tiny frame: the edge collapses to 0 rows — the same honest refusal."""
    with pytest.raises(ValueError, match='nothing to measure'):
        image_audit(_png(tmp_path, 'tiny.png', wide=20, tall=20))


def test_diff_zones_same_picture_is_quiet(tmp_path):
    """One frame against itself: zero delta, no zone is an edge."""
    path = _png(tmp_path, 'flat.png', wide=120, tall=120)
    got = image_diff_zones(path, path)
    assert got['zones'][0] == {'box': (0.0, 0.0, 0.333, 0.333), 'a': 200,
                              'b': 200, 'delta': 0, 'edge': False}
    assert got['warnings'] == []


def test_diff_zones_spots_changed_zone(tmp_path):
    """A repainted frame third — a zone with a delta and a warning."""
    same = _png(tmp_path, 'flat.png', wide=120, tall=120, color=GREY)
    moved = _png(tmp_path, 'lit.png', wide=120, tall=120, color=LIGHT)
    got = image_diff_zones(same, moved)
    assert got['zones'][0]['delta'] == -40 and got['zones'][0]['edge'] is True
    assert len(got['warnings']) == 1


def test_diff_zones_refuses_empty_grid(tmp_path):
    """An empty grid axis is refused here too, as in `image_audit`."""
    path = _png(tmp_path, 'flat.png')
    with pytest.raises(ValueError, match=r'grid: expected at least 1x1'):
        image_diff_zones(path, path, grid=(1, 0))


# ── image_match ──────────────────────────────────────────────────────────────

def test_match_moves_background_to_target(tmp_path):
    """The background reaches the reference, black and white stay pinned."""
    path = _png(tmp_path, 'flat.png', color=(170, 170, 170))
    got = image_match(path, 214)
    assert got == {'file': path, 'before': 170, 'after': 214, 'target': 214,
                   'changed': True}


def test_match_rerun_without_backup_does_nothing(tmp_path):
    """A second pass over an already-edited file adds nothing to the luma."""
    path = _png(tmp_path, 'flat.png', color=(170, 170, 170))
    image_match(path, 214)
    assert image_match(path, 214)['changed'] is False


def test_match_backup_makes_rerun_repeat_first(tmp_path):
    """The original in `backup` is the edit base: the second pass repeats the first."""
    path = _png(tmp_path, 'flat.png', color=(170, 170, 170))
    store = tmp_path / 'orig'
    first = image_match(path, 214, backup=str(store))
    second = image_match(path, 214, backup=str(store))
    assert first['before'] == second['before'] == 170
    assert second['after'] == 214 and second['changed'] is True
    assert image_measure(str(store / 'flat.png'))['luma'] == 170


def test_match_already_at_target_leaves_file_untouched(tmp_path):
    """The background already is the target — the file is not rewritten even byte for byte."""
    path = _png(tmp_path, 'flat.png', color=(214, 214, 214))
    before = pathlib.Path(path).read_bytes()
    assert image_match(path, 215)['changed'] is False
    assert pathlib.Path(path).read_bytes() == before


def test_match_target_may_be_a_picture(tmp_path):
    """The reference as an image path: its background luma is taken."""
    dark = _png(tmp_path, 'dark.png', color=(170, 170, 170))
    lit = _png(tmp_path, 'lit.png', color=(214, 214, 214))
    assert image_match(dark, lit)['target'] == 214


def test_match_black_background_is_left_alone(tmp_path):
    """A black background is not matched: levels are undefined at zero, the file is intact."""
    path = _png(tmp_path, 'black.png', color=(0, 0, 0))
    got = image_match(path, 200)
    assert got == {'file': path, 'before': 0, 'after': 0, 'target': 200,
                   'changed': False}


def test_match_keeps_alpha_channel(tmp_path):
    """RGBA: levels run over RGB, alpha comes back as it was."""
    path = tmp_path / 'alpha.png'
    Image.new('RGBA', (60, 60), (170, 170, 170, 128)).save(path)
    image_match(str(path), 214)
    assert Image.open(path).getpixel((30, 30)) == (214, 214, 214, 128)


def test_match_jpeg_stays_rgb(tmp_path):
    """JPEG stays a JPEG and RGB: alpha is not written there."""
    path = tmp_path / 'shot.jpg'
    Image.new('RGBA', (60, 60), (170, 170, 170, 128)).convert('RGB').save(path)
    image_match(str(path), 214)
    shot = Image.open(path)
    assert shot.mode == 'RGB' and abs(shot.getpixel((30, 30))[0] - 214) <= 2


# ── image_seam / image_rect_seams ────────────────────────────────────────────

def test_seam_hard_edge_is_a_seam(tmp_path):
    """The border of two halves is a seam: delta and step equal the tone difference."""
    path = _split(tmp_path, 'split.png', left=(200, 200, 200), right=(160, 160, 160),
                  wide=100, tall=60, at=50)
    got = image_seam(path, 50, span=20, band=6)
    assert got['a'] == 200 and got['b'] == 160 and got['delta'] == 40
    assert got['max_step'] == 40 and got['edge'] is True


def test_seam_soft_transition_is_not_a_seam(tmp_path):
    """A transition stretched over forty pixels is not an edge: the step at the border is small."""
    shot = Image.new('RGB', (100, 60))
    for x in range(100):
        shot.paste((150 + x,) * 3, (x, 0, x + 1, 60))
    path = tmp_path / 'ramp.png'
    shot.save(path)
    got = image_seam(str(path), 50, span=20, band=6)
    assert got['a'] == 190 and got['b'] == 210 and got['delta'] == -20
    assert got['max_step'] == 1 and got['max_step'] <= IMAGE_SEAM_STEP
    assert got['edge'] is False


def test_seam_flat_frame_has_no_step(tmp_path):
    """An even frame: no step, the verdict — the joint does not read."""
    got = image_seam(_png(tmp_path, 'flat.png', wide=100, tall=60), 50, span=20)
    assert got['edge'] is False and got['max_step'] == 0


def test_seam_best_skips_glyph_step(tmp_path):
    """A glyph stroke across the border: the band over it gives an edge, `best` bypasses it."""
    shot = Image.new('RGB', (200, 90), (250, 250, 250))
    ImageDraw.Draw(shot).rectangle((50, 10, 51, 20), fill=(26, 26, 26))
    path = tmp_path / 'stem.png'
    shot.save(path)
    over_glyph = image_seam(str(path), 50, span=20, at=15)
    assert over_glyph['max_step'] == 224 and over_glyph['edge'] is True
    calm = image_seam(str(path), 50, span=20, best=True)
    assert calm['max_step'] == 0 and calm['edge'] is False
    assert calm['at'] == 45 and calm['scanned'] > 1 and calm['agree'] < calm['scanned']


def test_seam_axis_y_crosses_horizontally(tmp_path):
    """`axis='y'` — a horizontal border; without the fix-up it would not be found."""
    shot = Image.new('RGB', (80, 60), (200, 200, 200))
    ImageDraw.Draw(shot).rectangle((0, 30, 79, 59), fill=(160, 160, 160))
    path = tmp_path / 'horiz.png'
    shot.save(path)
    got = image_seam(str(path), 30, axis='y', span=20)
    assert got['a'] == 200 and got['b'] == 160 and got['edge'] is True


def test_seam_rejects_unknown_axis(tmp_path):
    """An axis other than `x`/`y` — a refusal in words, not silence."""
    with pytest.raises(ValueError, match=r"axis: expected 'x' or 'y', got 'z'"):
        image_seam(_png(tmp_path, 'flat.png'), 10, axis='z')


def test_seam_rejects_position_outside_frame(tmp_path):
    """A border outside the frame is a refusal: nothing to compare."""
    with pytest.raises(ValueError, match=r'pos=0 outside the frame along axis x \(0\.\.120\)'):
        image_seam(_png(tmp_path, 'flat.png'), 0)


def test_rect_seams_all_four_sides_of_a_visible_card(tmp_path):
    """A card with a visible border: all four edges are seams, `ok` does not lie."""
    path = _card(tmp_path, 'card.png', fill=(250, 250, 250), line=(105, 105, 105),
                 rect=(30, 30, 60, 60), wide=120, tall=120)
    got = image_rect_seams(path, (30, 30, 60, 60))
    assert got['ok'] is False
    assert set(got['sides']) == {'left', 'right', 'top', 'bottom'}
    assert all(side['edge'] is True for side in got['sides'].values())
    assert got['rect'] == {'x': 30, 'y': 30, 'w': 60, 'h': 60}


def test_rect_seams_skips_side_on_frame_border(tmp_path):
    """A side exactly on the frame edge — a skip: nothing to compare there."""
    path = _card(tmp_path, 'card.png', fill=(250, 250, 250), line=(105, 105, 105),
                 rect=(0, 10, 60, 60), wide=120, tall=120)
    assert 'skip' in image_rect_seams(path, (0, 10, 60, 60))['sides']['left']


def test_rect_seams_reads_rect_from_record(tmp_path):
    """The rectangle can be passed as the `screen` record — by keys."""
    path = _card(tmp_path, 'card.png', fill=(250, 250, 250), line=(105, 105, 105),
                 rect=(20, 20, 60, 50), wide=120, tall=120)
    got = image_rect_seams(path, {'x': 20, 'y': 20, 'w': 60, 'h': 50})
    assert got['rect'] == {'x': 20, 'y': 20, 'w': 60, 'h': 50}


def test_rect_seams_rejects_empty_rect(tmp_path):
    """A rectangle of zero width — a refusal in words."""
    with pytest.raises(ValueError, match=r'rectangle size 0×5: nothing to measure'):
        image_rect_seams(_png(tmp_path, 'flat.png'), (10, 10, 0, 5))


# ── literals and the tone contract ──────────────────────────────────────────────

def test_literal_hex_normalizes_every_css_form():
    """Short hex, long with alpha, `rgb()`/`rgba()` — all reduce to '#rrggbb'."""
    def _hex(text):
        found = _LITERAL_RE.match(text)
        return _literal_hex(found) if found else None
    assert _hex('#ABC') == '#aabbcc'
    assert _hex('#ABCDEF01') == '#abcdef'
    assert _hex('#12345') is None
    assert _hex('#AB') is None
    assert _hex('rgb(1,2,3)') == '#010203'
    assert _hex('rgba(4, 5, 6, 0.5)') == '#040506'


def test_literals_inventory_counts_and_sorts(tmp_path):
    """The markup color inventory: frequency, luma, descending-occurrence order."""
    css = tmp_path / 'page.css'
    css.write_text('.a{color:#ffffff;background:#ffffff}\n'
                   '.b{border:#101010;background:rgb(16, 16, 16)}\n', encoding='utf-8')
    got = image_literals(str(css))
    assert [c['color'] for c in got['colors']] == ['#101010', '#ffffff']
    assert [c['count'] for c in got['colors']] == [2, 2]
    assert [c['luma'] for c in got['colors']] == [16, 255]


def test_contract_ok_when_literal_matches_the_picture(tmp_path):
    """A literal equal to the image background and attributed — the contract holds."""
    shot = _png(tmp_path, 'card_front.png', wide=120, tall=120, color=(240, 234, 216))
    html = tmp_path / 'index.html'
    html.write_text('<style>/* card_front.png (0.05,0.30,0.95,0.62) */\n'
                    '.card{background:#f0ead8}</style>', encoding='utf-8')
    got = image_contract(str(html))
    item = got['colors'][0]
    assert item['status'] == 'ok' and item['measured'] == (240, 234, 216)
    assert item['file'].endswith('card_front.png') and got['ok'] is True
    assert got['summary'] == {'ok': 1, 'drifted': 0, 'unattributed': 0, 'missing': 0}


def test_contract_flags_drift_by_two_lumas(tmp_path):
    """A literal drifted off the image background — status `drifted` with measurement numbers."""
    _png(tmp_path, 'card_front.png', wide=120, tall=120, color=(240, 234, 216))
    html = tmp_path / 'index.html'
    html.write_text('<style>/* card_front.png (0.05,0.30,0.95,0.62) */\n'
                    '.card{background:#ffffff}</style>', encoding='utf-8')
    got = image_contract(str(html))
    item = got['colors'][0]
    assert item['status'] == 'drifted' and item['measured'] == (240, 234, 216)
    assert got['summary']['drifted'] == 1 and got['ok'] is False


def test_contract_flags_unattributed_and_missing(tmp_path):
    """Without attribution, with a broken window or a missing image — the contract is not credited."""
    _png(tmp_path, 'card_front.png', wide=120, tall=120, color=(240, 234, 216))
    far = '/* card_front.png (0.0,0.0,1.0,1.0) */\n' + '.x{margin:0}\n' * 60
    cases = {
        'no_comment': '<style>.card{background:#f0ead8}</style>',
        'bad_box': '<style>/* card_front.png (5,6,7,8) */\n'
                   '.card{background:#f0ead8}</style>',
        'far_comment': f'<style>{far}.card{{background:#f0ead8}}</style>',
        'no_picture': '<style>/* gone.png (0.0,0.0,1.0,1.0) */\n'
                      '.card{background:#f0ead8}</style>',
    }
    statuses = {}
    for name, body in cases.items():
        page = tmp_path / f'{name}.html'
        page.write_text(body, encoding='utf-8')
        got = image_contract(str(page))
        statuses[name] = got['colors'][0]['status'], got['ok']
    assert statuses['no_comment'][0] == 'unattributed'
    assert statuses['bad_box'][0] == 'unattributed'
    assert statuses['far_comment'][0] == 'unattributed'
    assert statuses['no_picture'][0] == 'missing'
    assert all(ok is False for _, ok in statuses.values())


def test_contract_attribution_may_follow_the_literal(tmp_path):
    """The attributing comment also after the literal: adjacency within the gap limit."""
    _png(tmp_path, 'card_front.png', wide=120, tall=120, color=(240, 234, 216))
    html = tmp_path / 'index.html'
    html.write_text('<style>.card{background:#f0ead8}/* card_front.png '
                    '(0.05,0.30,0.95,0.62) */</style>', encoding='utf-8')
    assert image_contract(str(html))['colors'][0]['status'] == 'ok'


def test_contract_does_not_inventory_literals_of_comments(tmp_path):
    """A color inside a comment is not a markup literal: it never reaches the sheet."""
    _png(tmp_path, 'card_front.png', wide=120, tall=120, color=(240, 234, 216))
    html = tmp_path / 'note.html'
    html.write_text('/* was #ff0000 */\n'
                    '<style>.card{background:#f0ead8} /* card_front.png '
                    '(0.0,0.0,1.0,1.0) */</style>', encoding='utf-8')
    assert [c['color'] for c in image_contract(str(html))['colors']] == ['#f0ead8']


def test_contract_finds_picture_in_images_folder(tmp_path):
    """An image in `images/` next to the markup — the attribution counts."""
    images = tmp_path / 'images'
    images.mkdir()
    Image.new('RGB', (120, 120), (240, 234, 216)).save(images / 'card_front.png')
    html = tmp_path / 'index.html'
    html.write_text('/* card_front.png (0.0,0.0,1.0,1.0) */\n'
                    '<style>.card{background:#f0ead8}</style>', encoding='utf-8')
    assert image_contract(str(html))['colors'][0]['status'] == 'ok'


# ── image_frac ───────────────────────────────────────────────────────────────

def test_frac_rect_to_fractions_and_vw(tmp_path):
    """Pixels to fractions and vw: height in vw counts from the width, as in the layout."""
    path = _png(tmp_path, 'shot.png', wide=1080, tall=1920)
    got = image_frac(path, rect=(54, 747, 972, 700))
    assert got['cropped'] == {'w': 1080, 'h': 1920}
    assert got['frac'] == {'x0': 0.05, 'y0': 0.3891, 'x1': 0.95, 'y1': 0.7536}
    assert got['vw'] == {'x': 5.0, 'y': 69.1667, 'w': 90.0, 'h': 64.8148}


def test_frac_box_to_pixels(tmp_path):
    """Cropped-frame fractions to pixels, adding back the cropped margins."""
    path = _png(tmp_path, 'shot.png', wide=1080, tall=2277)
    got = image_frac(path, box=(0.05, 0.30, 0.95, 0.62), crop=(0, 91, 1080, 2277))
    assert got['cropped'] == {'w': 1080, 'h': 2186}
    assert got['px'] == {'x': 54, 'y': 747, 'w': 972, 'h': 700}
    assert got['px_cropped'] == {'x': 54, 'y': 656, 'w': 972, 'h': 700}


def test_frac_crop_moves_rect_origin(tmp_path):
    """A whole-frame rectangle in the cropped one — minus the cropped margin."""
    path = _png(tmp_path, 'shot.png', wide=1080, tall=2277)
    got = image_frac(path, rect=(54, 747, 972, 700), crop=(0, 200, 1080, 2277))
    assert got['px_cropped'] == {'x': 54, 'y': 547, 'w': 972, 'h': 700}


def test_frac_without_rect_or_box_raises(tmp_path):
    """Neither rect nor box — the coordinate conversion is meaningless, refusal in words."""
    with pytest.raises(ValueError, match='need rect \\(pixels\\) or box \\(frame fractions\\)'):
        image_frac(_png(tmp_path, 'shot.png'))


def test_frac_crop_outside_frame_raises(tmp_path):
    """A crop window outside the frame — a refusal, not a silent shift."""
    with pytest.raises(ValueError, match='does not lie inside'):
        image_frac(_png(tmp_path, 'shot.png', wide=100, tall=100),
                   rect=(0, 0, 10, 10), crop=(0, 200, 100, 400))


# ── image_expose ─────────────────────────────────────────────────────────────

def test_expose_maps_color_between_frames(tmp_path):
    """One color in frame A and the same in B: the gain and the repaint point."""
    a = _png(tmp_path, 'a.png', wide=60, tall=60, color=(120, 120, 120))
    b = _png(tmp_path, 'b.png', wide=60, tall=60, color=(240, 240, 240))
    got = image_expose(a, b, [(0, 0, 1, 1)], [(120, 120, 120), (60, 60, 60)])
    assert got['pairs'] == [{'box': (0, 0, 1, 1), 'a': (120, 120, 120),
                             'b': (240, 240, 240), 'a_luma': 120, 'b_luma': 240}]
    assert got['gains'] == (2.0, 2.0, 2.0) and got['residual'] == 0
    assert got['mapped'] == [{'from': (120, 120, 120), 'to': (240, 240, 240)},
                             {'from': (60, 60, 60), 'to': (120, 120, 120)}]


def test_expose_needs_a_reference_color(tmp_path):
    """Without reference colors there is nothing to gain against — a refusal in words."""
    a = _png(tmp_path, 'a.png', wide=60, tall=60)
    with pytest.raises(ValueError, match='without reference windows'):
        image_expose(a, a, [])


def test_expose_refs_must_be_distinguishable(tmp_path):
    """Identical references in one frame — a refusal: the curve is undefined."""
    a = _png(tmp_path, 'a.png', wide=60, tall=60)
    with pytest.raises(ValueError, match='indistinguishable by luma'):
        image_expose(a, a, [(0, 0, 0.5, 1), (0.5, 0, 1, 1)])


def test_expose_channel_curve_must_rise(tmp_path):
    """A reference channel goes out of step — the transfer is undefined, refusal in words."""
    shot = Image.new('RGB', (60, 60))
    draw = ImageDraw.Draw(shot)
    draw.rectangle((0, 0, 29, 59), fill=(200, 20, 20))
    draw.rectangle((30, 0, 59, 59), fill=(20, 200, 20))
    path = tmp_path / 'refs.png'
    shot.save(path)
    with pytest.raises(ValueError, match=r'channel 0: the transfer is non-monotonic'):
        image_expose(str(path), str(path), [(0, 0, 0.5, 1), (0.5, 0, 1, 1)])


# ── image_stroke ─────────────────────────────────────────────────────────────

def test_stroke_measures_a_flat_outline(tmp_path):
    """A 2 px border: found, width and color real, CSS in vw."""
    path = _card(tmp_path, 'card.png', fill=(250, 250, 250), line=(60, 60, 90),
                 rect=(40, 30, 120, 80), wide=200, tall=150, thick=2)
    got = image_stroke(path, rect=(40, 30, 120, 80))
    assert got['found'] is True and got['radius'] == 0
    assert got['css'] == {'border_vw': 1.0, 'radius_vw': 0.0}
    assert got['sides']['left']['rgb'] == (60, 60, 90)
    assert got['sides']['left']['width'] == 2
    assert got['sides']['right']['pos'] == 160 and got['sides']['left']['offset'] == 0
    assert got['sides']['top']['pos'] == 30 and got['sides']['bottom']['pos'] == 110


def test_stroke_estimates_corner_radius(tmp_path):
    """Rounded corners: the arc radius reads off the frame and transplants to vw."""
    path = _card(tmp_path, 'card.png', fill=(250, 250, 250), line=(60, 60, 90),
                 rect=(40, 30, 120, 80), wide=200, tall=150, thick=2, round_to=12)
    got = image_stroke(path, rect=(40, 30, 120, 80))
    assert got['found'] is True
    assert got['radius'] == pytest.approx(14, abs=2)
    assert got['css']['radius_vw'] == pytest.approx(7.0, abs=1.0)


def test_stroke_flat_area_is_not_a_line(tmp_path):
    """Where there is no line — `found: False`, not an invented border."""
    got = image_stroke(_png(tmp_path, 'flat.png', wide=200, tall=150),
                       rect=(40, 30, 120, 80))
    assert got['found'] is False and got['radius'] is None
    assert all('none' in side for side in got['sides'].values())
    assert got['css'] is None


def test_stroke_finds_light_line_on_dark_card(tmp_path):
    """A light border on a dark field is the same line: deviation is sought, not "darker"."""
    shot = Image.new('RGB', (200, 150), (20, 20, 20))
    ImageDraw.Draw(shot).rectangle((40, 30, 159, 109), outline=(230, 230, 230), width=3)
    path = tmp_path / 'dark.png'
    shot.save(path)
    got = image_stroke(str(path), rect=(40, 30, 120, 80))
    assert got['found'] is True
    assert got['sides']['left']['width'] == 3
    assert got['css']['border_vw'] == pytest.approx(1.5, abs=0.3)


def test_stroke_rejects_empty_rect(tmp_path):
    """A zero-width rectangle — nothing to measure, a refusal in words."""
    with pytest.raises(ValueError, match='nothing to measure'):
        image_stroke(_png(tmp_path, 'flat.png'), rect=(40, 30, 0, 80))


def _png(tmp_path, name, wide=WIDE, tall=TALL, color=GREY):
    """A solid-color PNG in `tmp_path`; returns the path to it."""
    path = tmp_path / name
    Image.new('RGB', (wide, tall), color).save(path)
    return str(path)


def _split(tmp_path, name, left=LIGHT, right=DARK, at=None, wide=WIDE, tall=TALL):
    """A two-half frame: the vertical border exactly at `at`."""
    shot = Image.new('RGB', (wide, tall), left)
    ImageDraw.Draw(shot).rectangle((at or wide // 2, 0, wide - 1, tall - 1), fill=right)
    path = tmp_path / name
    shot.save(path)
    return str(path)


def _card(tmp_path, name, wide=120, tall=90, fill=(250, 250, 250), line=None,
          rect=(20, 15, 80, 60), thick=2, round_to=0):
    """A card with a `thick`-pixel border: the polygon for `image_stroke`."""
    shot = Image.new('RGB', (wide, tall), (255, 255, 255))
    draw = ImageDraw.Draw(shot)
    x, y, w, h = rect
    if round_to:
        draw.rounded_rectangle((x, y, x + w, y + h), radius=round_to, fill=fill,
                               outline=line, width=thick)
    else:
        draw.rectangle((x, y, x + w, y + h), fill=fill, outline=line, width=thick)
    path = tmp_path / name
    shot.save(path)
    return str(path)
