"""Tests for `font_`: passport, coverage, upem-normalized compare, ink and size fitting — offline.

Fonts are synthetic, built by `fontTools.fontBuilder` into memory: a rectangular
glyph 50..550 x 0..700 at upem 1000 — every number in the checks is computable
by hand. No system font, no network, no disk but `tmp_path`.
"""
import io
import json
import os
import sys

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from PIL import Image

from clacoto_tools.font_.font_ import (font_baseline_top, font_compare, font_coverage, font_fit_size,
                         font_info, font_render_text, font_text_diff, font_text_ink,
                         main, _format, _image_stats, _norm)


def _font_bytes(upem: int = 1000, scale: int = 1, asc: int = 800, desc: int = -200,
                ps_name: str = 'TestFont:Regular', chars: dict | None = None,
                wide: bool = False, drop_os2: bool = False) -> bytes:
    """A TTF in bytes: .notdef/space empty, other glyphs — a rectangle; metrics set by numbers."""
    chars = chars or {32: 'space', 97: 'a'}
    fb = FontBuilder(upem, isTTF=True)
    order = ['.notdef'] + sorted(set(chars.values()))
    fb.setupGlyphOrder(order)
    empty = TTGlyphPen(None).glyph()
    glyphs = {'.notdef': empty}
    for name in order[1:]:
        if name == 'space':
            glyphs[name] = empty
            continue
        pen = TTGlyphPen(None)
        x1 = (900 if wide else 550) * scale
        pen.moveTo((50 * scale, 0)); pen.lineTo((x1, 0))
        pen.lineTo((x1, 700 * scale)); pen.lineTo((50 * scale, 700 * scale)); pen.closePath()
        glyphs[name] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupCharacterMap(chars)
    fb.setupHorizontalMetrics({name: (600, 0) for name in order})
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    fb.setupNameTable({'familyName': 'Test', 'styleName': 'Regular', 'psName': ps_name})
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, usWinAscent=asc, usWinDescent=-desc)
    fb.setupPost()
    if drop_os2:
        del fb.font['OS/2']
    buf = io.BytesIO()
    fb.save(buf)
    return buf.getvalue()


# ————— the passport (font_info) —————

def test_info_reports_passport_fields():
    """Every passport field comes from its own table, values match the laid-in ones."""
    info = font_info(_font_bytes())
    assert info['format'] == 'TrueType'
    assert (info['upem'], info['num_glyphs']) == (1000, 3)
    assert (info['ascender'], info['descender']) == (800, -200)
    assert (info['family'], info['subfamily'], info['postscript']) == ('Test', 'Regular', 'TestFont:Regular')
    assert info['chars'] == 2  # space + 'a'


def test_info_subset_prefix_by_postscript_name():
    """The `ABCDEF+` prefix in the PostScript name — a subset; lowercase — not, the pattern is A-Z only."""
    assert font_info(_font_bytes(ps_name='ABCDEF+Test'))['subset_prefix'] is True
    assert font_info(_font_bytes(ps_name='abcdef+Test'))['subset_prefix'] is False
    assert font_info(_font_bytes())['subset_prefix'] is False


def test_info_same_from_path_and_bytes(tmp_path):
    """The input is shared: path, bytes and stream give one passport (a PDF subset — as bytes)."""
    data = _font_bytes()
    p = tmp_path / 'f.ttf'
    p.write_bytes(data)
    assert font_info(str(p)) == font_info(data) == font_info(io.BytesIO(data))


# ————— baseline from the line top (font_baseline_top) —————

def test_baseline_top_hhea_when_typo_flag_off():
    """`(1 + asc + desc)/2` em from the line top: (1 + 0.8 − 0.2)/2 = 0.8 em, at 28pt — 22.4."""
    assert font_baseline_top(_font_bytes(), 28.0) == pytest.approx(22.4)


def test_baseline_top_switches_to_typo_metrics_with_flag():
    """Bit 0x80 in fsSelection — the engine takes sTypo ascents, the inflated hhea go unread."""
    data = _font_bytes()
    t = TTFont(io.BytesIO(data))
    t['OS/2'].fsSelection |= 0x80
    t['OS/2'].sTypoAscender, t['OS/2'].sTypoDescender = 500, -200
    buf = io.BytesIO(); t.save(buf)
    # (1 + 0.5 − 0.2)/2 = 0.65 em → 18.2pt, not 22.4 by hhea.
    assert font_baseline_top(buf.getvalue(), 28.0) == pytest.approx(18.2)


def test_baseline_top_without_os2_falls_to_hhea():
    """A font without OS/2 at all — the same formula on hhea, no refusal."""
    assert font_baseline_top(_font_bytes(drop_os2=True), 28.0) == pytest.approx(22.4)


# ————— cmap coverage (font_coverage) —————

def test_coverage_missing_chars_in_order_deduped():
    """cmap holes — a list in order of appearance, without repeats: 'aaéàa' gives ['é','à']."""
    assert font_coverage(_font_bytes(), 'aaéàa') == ['é', 'à']


def test_coverage_full_covered_is_empty():
    """Symbols present in cmap (and a space repeat) — an empty hole list."""
    assert font_coverage(_font_bytes(), 'a a') == []


# ————— outline compare (font_compare) —————

def test_compare_identical_font_no_differences():
    same = _font_bytes()
    res = font_compare(same, same)
    assert res['count_a'] == res['count_b'] == 2  # .notdef is not counted
    assert res['outlines_differ'] == [] and res['only_a'] == res['only_b'] == []
    assert res['upems'] == [1000, 1000] and res['formats'] == ['TrueType', 'TrueType']


def test_compare_upem_scaled_contours_are_equal():
    """The essence of the function: the same outlines x2 at upem x2 — the same font (PDF re-encode)."""
    a = _font_bytes(upem=1000, scale=1)
    b = _font_bytes(upem=2000, scale=2)
    res = font_compare(a, b)
    assert res['outlines_differ'] == [] and res['common'] == 2


def test_compare_shifted_contour_flagged():
    """The same upem, another outline — the glyph is named by name, not "everything differs"."""
    res = font_compare(_font_bytes(), _font_bytes(wide=True))
    assert res['outlines_differ'] == ['a'] and res['common'] == 2


def test_compare_glyph_set_exclusives():
    """Different glyph sets: the divergence is named in only_a / only_b, common is only space."""
    a = _font_bytes()  # glyphs space, a
    b = _font_bytes(chars={32: 'space', 98: 'b'})  # glyphs space, b
    res = font_compare(a, b)
    assert res['only_a'] == ['a'] and res['only_b'] == ['b'] and res['common'] == 1
    assert res['outlines_differ'] == []  # nothing to compare


# ————— raster and ink (font_render_text / font_text_ink) —————

def test_render_text_canvas_formula(tmp_path):
    """The canvas `max(2s, 2*s*len) x 3s`, a PNG on disk — per the function header formula."""
    out = str(tmp_path / 'sub' / 'x.png')
    path = font_render_text(_font_bytes(), 'aa', out, size=40)
    assert path == out and os.path.isfile(out)
    with Image.open(out) as img:
        assert img.size == (160, 120)  # max(80, 40*2*2) x 40*3


def test_ink_box_relative_to_baseline():
    """Ink above the baseline: y0 < 0, `ascent == -y0`, `h == y1 - y0`, the size echo."""
    ink = font_text_ink(_font_bytes(), 'a', size=32)
    assert ink['y0'] < 0 and ink['w'] > 0 and ink['h'] > 0
    assert ink['ascent'] == -ink['y0']
    assert ink['h'] == ink['y1'] - ink['y0'] and ink['w'] == ink['x1'] - ink['x0']
    assert ink['size'] == 32 and ink['x0'] >= 0


def test_ink_empty_text_raises():
    with pytest.raises(ValueError):
        font_text_ink(_font_bytes(), '', 32)


def test_ink_whitespace_only_raises():
    """A line without ink (spaces — an empty glyph) — a refusal, not zero bounds."""
    with pytest.raises(ValueError):
        font_text_ink(_font_bytes(), '   ', 32)


# ————— size fitting (font_fit_size) —————

def test_fit_size_largest_within_target():
    """Returns the largest size whose ink is not wider than the target: result+1 already is."""
    data = _font_bytes()
    target = font_text_ink(data, 'a', 40)['w']
    size = font_fit_size(data, 'a', target, max_size=96)
    assert size >= 40  # the target must be reachable
    assert font_text_ink(data, 'a', size)['w'] <= target
    assert font_text_ink(data, 'a', size + 1)['w'] > target


def test_fit_size_unreachable_target_raises():
    """Even size 1 leaves ink — the target is unreachable, this is a worded ValueError."""
    with pytest.raises(ValueError):
        font_fit_size(_font_bytes(), 'a', 0, max_size=96)


# ————— the raster dispute (font_text_diff) —————

def test_text_diff_identical_fonts_are_zero():
    res = font_text_diff(_font_bytes(), _font_bytes(), 'aa')
    assert res['max_diff'] == 0 and res['mean_abs'] == 0.0
    assert res['pct_pixels'] == {'threshold': 24, 'pct': 0.0} and res['images'] is None


def test_text_diff_different_glyphs_nonzero():
    res = font_text_diff(_font_bytes(), _font_bytes(wide=True), 'aa', size=40)
    assert res['max_diff'] > 0 and res['pct_pixels']['pct'] > 0


def test_text_diff_out_dir_writes_three_images(tmp_path):
    out = str(tmp_path / 'diff')
    res = font_text_diff(_font_bytes(), _font_bytes(wide=True), 'aa', size=40, out_dir=out)
    assert sorted(os.listdir(out)) == ['a.png', 'b.png', 'diff.png']
    assert res['images'] == {'a': f'{out}/a.png', 'b': f'{out}/b.png', 'diff': f'{out}/diff.png'}
    for p in res['images'].values():
        assert os.path.isfile(p)


# ————— private details —————

def test_norm_divides_coordinates_by_upem():
    """Pen records to upem: coordinates divide and round, operation names stay."""
    norm = _norm([('moveTo', ((100, 200),)), ('lineTo', ((300, 400), (500, 600)))], 1000)
    assert norm == [('moveTo', ((0.1, 0.2),)), ('lineTo', ((0.3, 0.4), (0.5, 0.6)))]
    assert _norm([('lineTo', ((1, 1),))], 3) == [('lineTo', ((0.3333, 0.3333),))]  # round to 4 digits


def test_format_detects_cff_table():
    assert _format({'CFF ': object()}) == 'CFF'
    assert _format({'glyf': object()}) == 'TrueType'


def test_image_stats_identical_and_opposite():
    white, black = Image.new('RGB', (4, 4), (255, 255, 255)), Image.new('RGB', (4, 4), (0, 0, 0))
    assert _image_stats(white, white)['max_diff'] == 0
    stats = _image_stats(white, black)
    assert stats['max_diff'] == 255 and stats['mean_abs'] == 255.0
    assert stats['pct_pixels']['pct'] == 100.0


# ————— CLI —————

def test_cli_info_prints_json(tmp_path, monkeypatch, capsys):
    p = tmp_path / 'f.ttf'
    p.write_bytes(_font_bytes())
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.font_.font_', 'info', str(p)])
    main()
    assert json.loads(capsys.readouterr().out)['upem'] == 1000


def test_cli_fit_prints_bare_number(tmp_path, monkeypatch, capsys):
    """`fit` — a whole number, not JSON: the value is pasted into CSS/template."""
    p = tmp_path / 'f.ttf'
    p.write_bytes(_font_bytes())
    target = font_text_ink(str(p), 'a', 40)['w']
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.font_.font_', 'fit', str(p), 'a',
                                      '--target-w', str(target), '--max-size', '96'])
    main()
    assert capsys.readouterr().out.strip() == str(font_fit_size(str(p), 'a', target, max_size=96))


def test_cli_baseline_top_prints_three_decimals(tmp_path, monkeypatch, capsys):
    p = tmp_path / 'f.ttf'
    p.write_bytes(_font_bytes())
    monkeypatch.setattr(sys, 'argv', ['clacoto_tools.font_.font_', 'baseline-top', str(p), '28'])
    main()
    assert capsys.readouterr().out.strip() == '22.400'
