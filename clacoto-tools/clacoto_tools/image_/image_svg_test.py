"""Tests for `image_svg`: bringing markup to the wanted size — on strings; the rasterizer is faked.

`_with_size` is a pure tag edit, tested as is. The end-to-end `image_svg_render`
runs with a mock of ImageMagick: the "rasterizer" writes big.png with PIL itself,
so the cascade check (supersampling → LANCZOS → exact size) is real, the external
binary is not.
"""
import re
import subprocess

import pytest
from PIL import Image

import clacoto_tools.image_.image_svg as image_svg
from clacoto_tools.image_.image_svg import _is_file, _magick, _with_size, image_svg_render


# ————— _with_size: a pure root edit —————

def test_size_replaced_and_viewbox_synthesized_from_numeric_sides():
    tag = _with_size('<svg width="24" height="24"><path d="M0 0"/></svg>', 96, 96)
    root = re.search(r'<svg[^>]*>', tag).group(0)
    assert 'viewBox="0 0 24 24"' in root          # without viewBox content would stay in the corner
    assert 'width="96"' in root and 'height="96"' in root
    assert 'width="24"' not in root               # the old size is stripped, not doubled
    assert tag.endswith('<path d="M0 0"/></svg>')  # content untouched


def test_existing_viewbox_survives_and_old_sides_are_stripped():
    src = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 16" width="32" height="16"/>'
    root = re.search(r'<svg[^>]*>', _with_size(src, 64, 32)).group(0)
    assert root.count('viewBox') == 1 and 'viewBox="0 0 32 16"' in root
    assert root.count('width') == 1 and root.count('height') == 1
    assert 'width="64"' in root and 'height="32"' in root and 'width="32" ' not in root


def test_multiline_root_tag_is_handled():
    root = re.search(r'<svg[^>]*>', _with_size('<svg\n  width="8"\n  height="8">\n</svg>',
                                               16, 16), re.DOTALL).group(0)
    assert 'viewBox="0 0 8 8"' in root and 'width="16"' in root


def test_fractional_sides_seed_viewbox_verbatim():
    root = re.search(r'<svg[^>]*>', _with_size('<svg width="24.5" height="10.25"/>',
                                               50, 50)).group(0)
    assert 'viewBox="0 0 24.5 10.25"' in root


def test_no_svg_tag_raises():
    with pytest.raises(ValueError, match='root <svg> tag'):
        _with_size('<html><body/></html>', 10, 10)


def test_percent_sides_without_viewbox_raise():
    """Nothing to scale with: percent sizes define no viewBox — an explicit error."""
    with pytest.raises(ValueError, match='nothing to scale'):
        _with_size('<svg width="100%" height="100%"/>', 10, 10)


def test_is_file_distinguishes_markup_from_path(tmp_path):
    p = tmp_path / 'i.svg'
    p.write_text('<svg/>', encoding='utf-8')
    assert _is_file(str(p)) is True
    assert _is_file('<svg width="1"/>') is False
    assert _is_file('  <svg/>') is False          # leading whitespace is still markup
    assert _is_file(str(tmp_path / 'none.svg')) is False


def test_magick_prefers_v7_over_v6(monkeypatch):
    _fake_env(monkeypatch, {'magick': 'Version: ImageMagick 7.x',
                            'convert': 'Version: ImageMagick 6.x'})
    assert _magick() == '/usr/bin/magick'


def test_magick_accepts_convert_when_v7_absent(monkeypatch):
    _fake_env(monkeypatch, {'convert': 'Version: ImageMagick 6.9'})
    assert _magick() == '/usr/bin/convert'


def test_magick_rejects_homonymous_e2fsprogs_convert(monkeypatch):
    """`convert` without the word ImageMagick is not it (ext2fs shares the name)."""
    _fake_env(monkeypatch, {'convert': 'convert 1.47.0 (e2fsprogs)'})
    with pytest.raises(FileNotFoundError):
        _magick()


def test_magick_raises_when_nothing_in_path(monkeypatch):
    monkeypatch.setattr(image_svg.shutil, 'which', lambda name: None)
    with pytest.raises(FileNotFoundError):
        _magick()


def test_render_downsamples_to_exact_size_with_alpha(tmp_path, monkeypatch):
    _fake_rasterizer(monkeypatch, big=96)
    out = str(tmp_path / 'icon.png')
    got = image_svg_render('<svg viewBox="0 0 24 24"/>', out=out, size=32, supersample=3)
    assert got == out
    img = Image.open(out)
    assert img.size == (32, 32) and img.mode == 'RGBA'
    assert img.getpixel((5, 5))[3] == 128          # alpha survived to the output


def test_render_pair_size_without_supersample(tmp_path, monkeypatch):
    _fake_rasterizer(monkeypatch, big=48)
    out = str(tmp_path / 'up.png')
    image_svg_render('<svg viewBox="0 0 8 8"/>', out=out, size=(40, 20), supersample=1)
    assert Image.open(out).size == (40, 20)


def test_render_bakes_supersampled_size_into_markup(tmp_path, monkeypatch):
    """The rasterized svg gets the size with the supersample multiplier (32*4 = 128)."""
    seen = {}
    _fake_rasterizer(monkeypatch, big=128, seen=seen)
    image_svg_render('<svg viewBox="0 0 8 8"/>', out=str(tmp_path / 's.png'),
                     size=32, supersample=4)
    assert 'width="128"' in seen['svg'] and 'height="128"' in seen['svg']


def test_render_rasterizer_failure_raises(tmp_path, monkeypatch):
    """A nonzero return code — RuntimeError with the stderr tail, not a broken png."""
    _fake_rasterizer(monkeypatch, status=1)
    with pytest.raises(RuntimeError, match='ImageMagick'):
        image_svg_render('<svg viewBox="0 0 1 1"/>', out=str(tmp_path / 'x.png'))
    assert not (tmp_path / 'x.png').exists()


def test_render_from_file_defaults_out_next_to_source(tmp_path, monkeypatch):
    src = tmp_path / 'in.svg'
    src.write_text('<svg viewBox="0 0 16 16"><rect width="16" height="16"/></svg>',
                   encoding='utf-8')
    _fake_rasterizer(monkeypatch, big=64)
    out = image_svg_render(str(src), size=16, supersample=2)
    assert out == str(tmp_path / 'in.png')         # by default — next to the source
    assert Image.open(out).size == (16, 16)


def test_render_size_error_propagates_before_spawn(tmp_path, monkeypatch):
    """Markup without viewBox and without numeric sizes — ValueError, and magick is not called."""
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: calls.append(a))
    monkeypatch.setattr(image_svg, '_magick', lambda: '/usr/bin/magick')
    with pytest.raises(ValueError, match='nothing to scale'):
        image_svg_render('<svg width="100%"/>', out=str(tmp_path / 'x.png'))
    assert calls == []


# ————— _magick: finding the binary with a version check —————

def _fake_env(monkeypatch, versions):
    """versions: {name: stdout for -version}; a name outside the dict — no such binary in PATH."""
    monkeypatch.setattr(image_svg.shutil, 'which',
                        lambda name: f'/usr/bin/{name}' if name in versions else None)

    def fake_run(cmd, **kw):
        class R:
            returncode = 0
            stdout = versions[cmd[0].rsplit('/', 1)[-1]]
            stderr = ''
        return R()
    monkeypatch.setattr(image_svg.subprocess, 'run', fake_run)


# ————— image_svg_render: the cascade with a swapped raster engine —————

def _fake_rasterizer(monkeypatch, big=96, status=0, seen=None):
    """subprocess.run writes big.png of size big instead of ImageMagick; seen catches the svg."""
    def fake_run(cmd, **kw):
        if seen is not None:
            seen.update(svg=open(cmd[3], encoding='utf-8').read(), cmd=list(cmd))
        Image.new('RGBA', (big, big), (255, 0, 0, 128)).save(cmd[-1])
        class R:
            returncode = status
            stdout = ''
            stderr = 'boom' if status else ''
        return R()
    monkeypatch.setattr(subprocess, 'run', fake_run)
    monkeypatch.setattr(image_svg, '_magick', lambda: '/usr/bin/magick')
