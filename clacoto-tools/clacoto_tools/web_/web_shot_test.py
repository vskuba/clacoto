"""Tests of `web_shot`: argv/headless flags, the browser search and script splicing — offline.

Chrome is not launched (`_render` is substituted), the server is not raised
(`web_shot_serve` is substituted); what is checked is the argv decision, the parsing of
the variant file's dump and the frame by PIL.
"""
import contextlib
import os
import pathlib
import subprocess

import pytest
from PIL import Image

import clacoto_tools.web_.web_shot as shot
from clacoto_tools.config_.config_env import TESTS_SANDBOX_MARKER_BWRAP, TESTS_SANDBOX_MARKER_ENV
from clacoto_tools.web_.web_shot import (WEB_SHOT_FLAGS, web_shot_argv, web_shot_browser,
                           web_shot_capture, _write_variant)


# ————— the headless runner's argv —————

def test_argv_has_browser_first_and_head_flags(monkeypatch):
    """The binary first, the common flags in place, the window — the last pair of pixels."""
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 1000)
    monkeypatch.delenv(TESTS_SANDBOX_MARKER_ENV, raising=False)  # a sandboxed suite run carries the marker
    args = web_shot_argv('/opt/chrome', (1080, 2400))
    assert args[0] == '/opt/chrome'
    assert all(f in args for f in WEB_SHOT_FLAGS)
    assert '--window-size=1080,2400' in args
    assert '--no-sandbox' not in args                 # not root — the flag would strip protection for nothing


def test_argv_adds_size_only_given_and_root_flag(monkeypatch):
    """size=None — no window flag is set; root (euid=0) must get `--no-sandbox`."""
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 1000)
    monkeypatch.delenv(TESTS_SANDBOX_MARKER_ENV, raising=False)
    assert not any(a.startswith('--window-size') for a in web_shot_argv('/c', None))
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 0)
    assert '--no-sandbox' in web_shot_argv('/c', None)


def test_argv_adds_no_sandbox_inside_test_sandbox(monkeypatch):
    """Under the bwrap marker even a plain user loses Chrome's sandbox — the flag comes on."""
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 1000)
    monkeypatch.setenv(TESTS_SANDBOX_MARKER_ENV, TESTS_SANDBOX_MARKER_BWRAP)
    assert '--no-sandbox' in web_shot_argv('/c', (800, 600))


def test_argv_keeps_sandbox_outside_test_sandbox(monkeypatch):
    """No marker, and the opt-out marker (no bwrap around us) — the plain user keeps protection."""
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 1000)
    monkeypatch.delenv(TESTS_SANDBOX_MARKER_ENV, raising=False)
    assert '--no-sandbox' not in web_shot_argv('/c', None)
    monkeypatch.setenv(TESTS_SANDBOX_MARKER_ENV, '1')   # the wrapper saw the run, but did not wrap it
    assert '--no-sandbox' not in web_shot_argv('/c', None)


# ————— the browser search (PATH and playwright cache) —————

def test_browser_prefers_path(monkeypatch, tmp_path):
    """A binary in PATH outranks the cache: whatever the system gives by name, we take."""
    monkeypatch.setattr(shot.shutil, 'which',
                        lambda name: '/usr/bin/google-chrome' if name == 'google-chrome' else None)
    assert web_shot_browser() == '/usr/bin/google-chrome'


def test_browser_from_playwright_cache_by_number(monkeypatch, tmp_path):
    """In the cache the directories carry versions: the higher version by NUMBER, string sorting lies here."""
    for version, bin_name in (('999', 'chrome'), ('1234', 'chrome')):
        bindir = tmp_path / f'chromium-{version}' / 'chrome-linux'
        bindir.mkdir(parents=True)
        binary = bindir / bin_name
        binary.write_bytes(b'#!/bin/sh\n')
        binary.chmod(0o755)
    monkeypatch.setattr(shot.shutil, 'which', lambda name: None)
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', str(tmp_path))
    assert web_shot_browser().endswith(os.path.join('chromium-1234', 'chrome-linux', 'chrome'))


def test_browser_absent_everywhere_raises(monkeypatch, tmp_path):
    """PATH and the playwright cache both empty — the search names the miss in a FileNotFoundError."""
    monkeypatch.setattr(shot.shutil, 'which', lambda name: None)
    monkeypatch.setenv('PLAYWRIGHT_BROWSERS_PATH', str(tmp_path))
    with pytest.raises(FileNotFoundError, match='not found'):
        web_shot_browser()


def test_inject_goes_before_the_last_body(tmp_path):
    """The state script — before the LAST `</body>`: earlier than a nested srcdoc there is nowhere to splice."""
    page, original = _variant(tmp_path, '<html><body>skeleton</body><!--</body>--></body></html>',
                              inject_js='open()')
    assert page.index('<script>open()</script>') > page.rindex('skeleton')
    assert page.count('</body>') == 3 and '<script>open()</script></body></html>' in page
    assert original == '<html><body>skeleton</body><!--</body>--></body></html>'  # the original untouched


def test_inject_without_body_appends_and_head_is_first(tmp_path):
    """No `</body>` — to the file's end; head_js — right after `<head>`, before the page's scripts."""
    page, _ = _variant(tmp_path, '<html><p>fragment', inject_js='stop()')
    assert page == '<html><p>fragment<script>stop()</script>'

    page, _ = _variant(tmp_path, '<HTML><HEAD><script src=a.js></script><body></body></HTML>',
                       head_js='seed()')
    assert page.index('<script>seed()</script>') < page.index('src=a.js')

    page, _ = _variant(tmp_path, '<p>snippet', head_js='seed()')
    assert page == '<script>seed()</script><p>snippet'


def test_served_page_variant_keeps_assets(tmp_path, monkeypatch):
    """The variant lives in a directory of symlinks: assets nearby, the original untouched, tmp removed."""
    base = tmp_path / 'public'
    (base / 'sub').mkdir(parents=True)
    (base / 'sub' / 'app.css').write_text('body{}', encoding='utf-8')
    (base / 'index.html').write_text('<html><body>ok</body></html>', encoding='utf-8')
    served = {}

    @contextlib.contextmanager
    def fake_serve(directory, port=0):
        served['dir'] = str(directory)
        yield 'http://127.0.0.1:1'
    monkeypatch.setattr(shot, 'web_shot_serve', fake_serve)

    with shot._served_page(str(base / 'index.html'), inject_js='go()') as url:
        assert url == 'http://127.0.0.1:1/index.html'
        variant_dir = pathlib.Path(served['dir'])
        assert 'go()' in (variant_dir / 'index.html').read_text(encoding='utf-8')
        assert os.path.realpath(variant_dir / 'sub') == os.path.realpath(base / 'sub')
    assert not variant_dir.exists()                   # the temporary directory is removed
    assert 'go()' not in (base / 'index.html').read_text(encoding='utf-8')


# ————— capture: refusals before any Chrome, and the frame by the file's fact —————

def test_capture_refuses_inject_with_url():
    """An injection with an address — a ValueError, not a silent shot "as is": the rakes are documented."""
    with pytest.raises(ValueError, match='inject_js works only'):
        web_shot_capture('https://site.test/', 'x.png', inject_js='open()', chrome='/c')


def test_capture_refuses_absent_local_file():
    """An absent local page is named as a miss, and no browser is launched for it."""
    with pytest.raises(FileNotFoundError, match='the page was not found'):
        web_shot_capture('/no/such/page.html', 'x.png', chrome='/c')


def test_capture_reports_real_png_and_crop(tmp_path, monkeypatch):
    """Width/height — from the PNG actually written (Chrome could give +1 px), crop truly cuts."""
    out = tmp_path / 'shot.png'
    _png(out, 6, 4)

    def fake_render(browser, url, out, size, budget):
        pass                                     # the "render" has already laid the file
    monkeypatch.setattr(shot, '_render', fake_render)

    res = web_shot_capture('http://h/p.html', str(out), chrome='/c')
    assert res == {'file': str(out), 'url': 'http://h/p.html', 'width': 6, 'height': 4}

    web_shot_capture('http://h/p.html', str(out), chrome='/c', crop=(1, 1, 4, 3))
    with Image.open(str(out)) as img:
        assert img.size == (3, 2)


def test_render_errors_are_named(monkeypatch, tmp_path):
    """A timeout, a nonzero code and an empty file — three different in words; the stderr tail in the text."""
    monkeypatch.setattr(shot.os, 'geteuid', lambda: 1000)
    out = tmp_path / 's.png'

    def run_timeout(args, **kw):
        raise subprocess.TimeoutExpired(args, 1)
    monkeypatch.setattr(shot, 'web_headless_run', run_timeout)
    with pytest.raises(RuntimeError, match='did not finish'):
        shot._render('/c', 'http://h', str(out), None, 0)

    monkeypatch.setattr(shot, 'web_headless_run', lambda args, **kw:
                        subprocess.CompletedProcess(args, 1, stdout='', stderr='x' * 500 + 'OOM'))
    with pytest.raises(RuntimeError, match='code 1'):
        shot._render('/c', 'http://h', str(out), None, 0)

    monkeypatch.setattr(shot, 'web_headless_run', lambda args, **kw:
                        subprocess.CompletedProcess(args, 0, stdout='', stderr=''))
    with pytest.raises(FileNotFoundError, match='did not write'):
        shot._render('/c', 'http://h', str(out), None, 0)


def _png(path, w=6, h=4):
    Image.new('RGB', (w, h), 'white').save(str(path))


# ————— splicing scripts into the page's copy —————

def _variant(tmp_path, html, inject_js='', head_js=''):
    src, dst = tmp_path / 'p.html', tmp_path / 'p-var.html'
    src.write_text(html, encoding='utf-8')
    _write_variant(str(src), str(dst), inject_js, head_js)
    return dst.read_text(encoding='utf-8'), src.read_text(encoding='utf-8')
