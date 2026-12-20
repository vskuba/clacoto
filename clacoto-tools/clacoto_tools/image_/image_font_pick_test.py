"""Tests for `image_font_pick`: picking a system font for text and raster coverage check — offline.

The path and directory lists are swapped for `tmp_path` with synthetic TTFs:
the tests read no real system fonts. Answers are checked by the drawing
(there is ink / there is no ink), not by the mock having twitched.
"""
import sys

import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

import clacoto_tools.image_.image_font_pick as pick_mod
from clacoto_tools.image_.image_font_pick import _font_load, _font_scan, _pillow_font, image_font_pick, image_font_pick_covers


@pytest.fixture
def latin_font(tmp_path):
    """A font that can only Latin 'a' (no accented glyph in cmap)."""
    return _font_file(tmp_path, 'latin.ttf', {97: 'latinA'})


@pytest.fixture
def ext_font(tmp_path):
    """A font that can 'é' (0xe9) and 'a'."""
    return _font_file(tmp_path, 'ext.ttf', {97: 'extA', 0xE9: 'extE'})


# ————— image_font_pick_covers: raster coverage —————

def test_covers_true_for_glyph_having_font(latin_font):
    """A font that has the glyph — True: the raster of 'a' differs from the .notdef sample."""
    assert image_font_pick_covers(_font_load(latin_font, 20), 'a') is True


def test_covers_flags_char_drawn_as_notdef(latin_font):
    """A symbol outside cmap draws with the same .notdef as a knowingly absent sign — False."""
    assert image_font_pick_covers(_font_load(latin_font, 20), 'é') is False


def test_covers_ignores_whitespace_and_empty_text(latin_font):
    """Spaces and newlines are skipped (the glyph is empty anyway), empty text — always True."""
    font = _font_load(latin_font, 20)
    assert image_font_pick_covers(font, '') is True
    assert image_font_pick_covers(font, 'a \n\t') is True


def test_covers_broken_font_answers_false_not_raising():
    """A font where getmask throws — the answer False: a caption is not worth a run."""
    class Boom:
        def getmask(self, ch):
            raise RuntimeError('broken font')

    assert image_font_pick_covers(Boom(), 'text') is False
    assert image_font_pick_covers(Boom(), '') is True  # empty text checks before the raster


def test_covers_duplicate_chars_checked_once(latin_font):
    """A set of symbols: duplicates change no answer, absence does."""
    font = _font_load(latin_font, 20)
    assert image_font_pick_covers(font, 'aaaa') is True
    assert image_font_pick_covers(font, 'aaaaé') is False


# ————— image_font_pick: picking from paths and the built-in fallback —————

def test_pick_prefers_first_covering_candidate(monkeypatch, latin_font, ext_font):
    """The path order is the preference order: for 'a' the first, for 'é' the second candidate."""
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_PATHS', [latin_font, ext_font])
    picked = image_font_pick(20, 'a')
    assert bytes(picked.getmask('a')) == bytes(_font_load(latin_font, 20).getmask('a'))
    picked = image_font_pick(20, 'é')
    assert image_font_pick_covers(picked, 'é') is True


def test_pick_ignores_text_when_not_given(monkeypatch, latin_font, ext_font):
    """Without text coverage is not needed — the first readable path is taken."""
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_PATHS', [latin_font, ext_font])
    picked = image_font_pick(20)
    assert bytes(picked.getmask('a')) == bytes(_font_load(latin_font, 20).getmask('a'))


def test_pick_skips_missing_and_broken_files(monkeypatch, tmp_path, ext_font):
    """No path / the file is not a font — skipped in silence, it reaches the working candidate."""
    junk = tmp_path / 'junk.ttf'
    junk.write_text('not a font')
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_PATHS', [str(tmp_path / 'nope.ttf'), str(junk), ext_font])
    assert image_font_pick_covers(image_font_pick(20, 'é'), 'é') is True


def test_pick_falls_back_to_builtin(monkeypatch, tmp_path):
    """Neither paths nor directories — always a font object: a Latin caption beats refusing to draw."""
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_PATHS', [str(tmp_path / 'nope.ttf')])
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_DIRS', (str(tmp_path / 'no_such_dir'),))
    font = image_font_pick(18, 'abc')
    assert font is not None and len(bytes(font.getmask('a'))) > 0


def test_font_load_returns_none_for_non_font(tmp_path):
    """A broken or missing file — None, not an exception: candidates are scanned, not crashed on."""
    bad = tmp_path / 'bad.ttf'
    bad.write_bytes(b'definitely not a font')
    assert _font_load(str(bad), 10) is None
    assert _font_load(str(tmp_path / 'missing.ttf'), 10) is None


# ————— walking directories —————

def test_scan_sorted_and_capped(monkeypatch, tmp_path):
    """Repeatability outranks speed: names sorted, the limit cuts off, .otf skipped."""
    root = tmp_path / 'fonts'
    (root / 'sub').mkdir(parents=True)
    for rel in ('z.ttf', 'a.ttf', 'm.ttc', 'ignored.otf', 'sub/n1.ttf'):
        (root / rel).write_bytes(b'x')
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_DIRS', (str(root), str(tmp_path / 'no_dir')))
    assert [p.rsplit('/', 1)[-1] for p in _font_scan()] == ['a.ttf', 'm.ttc', 'n1.ttf', 'z.ttf']
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_SCAN_MAX', 2)
    assert [p.rsplit('/', 1)[-1] for p in _font_scan()] == ['a.ttf', 'm.ttc']


def test_scan_covers_text_after_paths_miss(monkeypatch, tmp_path, ext_font):
    """Known paths miss — the second queue, walking directories, finds a working font."""
    fonts_dir = tmp_path / 'usr_fonts'
    fonts_dir.mkdir()
    moved = str(fonts_dir / 'ext.ttf')
    import shutil
    shutil.copy(ext_font, moved)
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_PATHS', [])
    monkeypatch.setattr(pick_mod, 'IMAGE_FONT_PICK_DIRS', (str(fonts_dir), str(tmp_path / 'no_dir')))
    assert image_font_pick_covers(image_font_pick(20, 'é'), 'é') is True


# ————— the refusal without Pillow —————

def test_pillow_missing_raises_runtime_error(monkeypatch):
    """No Pillow — RuntimeError in words about pip install, not a raw ImportError."""
    monkeypatch.setitem(sys.modules, 'PIL', None)
    with pytest.raises(RuntimeError, match='Pillow'):
        _pillow_font()


def _font_file(tmp_path, name: str, chars: dict) -> str:
    """A TTF on disk in tmp_path: named glyphs — a rectangle, .notdef empty."""
    fb = FontBuilder(1000, isTTF=True)
    order = ['.notdef'] + sorted(set(chars.values()))
    fb.setupGlyphOrder(order)
    empty = TTGlyphPen(None).glyph()
    glyphs = {'.notdef': empty}
    for glyph in order[1:]:
        pen = TTGlyphPen(None)
        pen.moveTo((50, 0)); pen.lineTo((550, 0)); pen.lineTo((550, 700))
        pen.lineTo((50, 700)); pen.closePath()
        glyphs[glyph] = pen.glyph()
    fb.setupGlyf(glyphs)
    fb.setupCharacterMap(chars)
    fb.setupHorizontalMetrics({g: (600, 0) for g in order})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({'familyName': name, 'styleName': 'Regular', 'psName': name})
    fb.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    path = tmp_path / name
    with open(path, 'wb') as fh:
        fb.save(fh)
    return str(path)
