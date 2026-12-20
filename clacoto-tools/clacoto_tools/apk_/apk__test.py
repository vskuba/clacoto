"""`apk_` tests: the entry list, the dump filter, xmltree parsing, aapt2 choice — offline.

An APK is a real zip built in tmp_path: `apk_entries`/`apk_extract` work with
it without fakes. `aapt2` is not in CI and cannot be — its output is replaced at the
`_aapt2_run` point, and our own logic is checked: the dump lines' context, guessing the entry
path, gluing the moved pathData values, picking the fresh build-tools version.
"""
import os
import shutil
import subprocess
import sys
import zipfile
from types import ModuleType, SimpleNamespace

import pytest

import clacoto_tools.apk_.apk_ as mod


# ————— apk_entries: the list and filters —————

def test_apk_entries_sorted_whole_list(tmp_path):
    """Without a filter — all entries, sorted by name."""
    apk = _make_apk(tmp_path, ['resources.arsc', 'AndroidManifest.xml', 'classes.dex',
                               'res/drawable/ic_a.xml', 'assets/data.json'])
    assert mod.apk_entries(apk) == ['AndroidManifest.xml', 'assets/data.json', 'classes.dex',
                                    'res/drawable/ic_a.xml', 'resources.arsc']


def test_apk_entries_pattern_filters_by_fnmatch(tmp_path):
    """The fnmatch pattern: `res/drawable*/` catches the dpi variants too, foreign names — not."""
    apk = _make_apk(tmp_path, ['res/drawable/ic_a.xml', 'res/drawable-hdpi/ic_b.webp',
                               'res/layout/activity.xml', 'assets/drawable_notes.txt'])
    assert mod.apk_entries(apk, 'res/drawable*/ic_*') == ['res/drawable-hdpi/ic_b.webp',
                                                          'res/drawable/ic_a.xml']


def test_apk_entries_base_only_drops_apk_junk(tmp_path):
    """base_only keeps res/ and assets/, throwing out META-INF, dex, and arsc."""
    apk = _make_apk(tmp_path, ['META-INF/CERT.SF', 'classes.dex', 'resources.arsc',
                               'res/mipmap/ic.webp', 'assets/app.so'])
    assert mod.apk_entries(apk, base_only=True) == ['assets/app.so', 'res/mipmap/ic.webp']


def test_apk_entries_missing_file_raises(tmp_path):
    """The file is not there — a FileNotFoundError, not an empty list."""
    with pytest.raises(FileNotFoundError, match='APK not found'):
        mod.apk_entries(str(tmp_path / 'nope.apk'))


def test_apk_entries_not_a_zip_raises(tmp_path):
    """The file is there but is not a zip — a ValueError (not to be confused with «no file»)."""
    junk = tmp_path / 'junk.apk'
    junk.write_bytes(b'not a zip at all')
    with pytest.raises(ValueError, match='is not an APK'):
        mod.apk_entries(str(junk))


# ————— apk_dump: grep with context and the configuration filter —————

DUMP = """packages:
package com.example id=0x7f
  type drawable id=02
    resource 0x7f020001 drawable/splash_icon
      (default) config=default: (file) res/drawable/splash.xml (file offset 88)
      (xxhdpi) config=xxhdpi: (file) res/drawable-xxhdpi/splash.png (file offset 190)
    resource 0x7f020002 drawable/logo
      (default) config=default: (file) res/drawable/logo.png (file offset 240)
  type string id=03
    resource 0x7f030000 string/title
      (default) config=default: (string8) "Hello"
      (ua) config=ua: (string8) "Pryvit"
"""


def test_apk_dump_without_grep_returns_all_lines(monkeypatch):
    """An empty grep — the whole dump, line by line; the apk went to aapt2."""
    box = []
    _fake_aapt2_run(monkeypatch, out='one\ntwo\n', args_box=box)
    assert mod.apk_dump('app.apk') == ['one', 'two']
    assert box == [['dump', 'resources', 'app.apk']]


def test_apk_dump_value_match_carries_resource_header(monkeypatch):
    """A value without a resource name is useless — the `resource` header is glued to it."""
    out = _dump(monkeypatch, 'offset 190', config='')
    assert out == ['    resource 0x7f020001 drawable/splash_icon',
                   '      (xxhdpi) config=xxhdpi: (file) res/drawable-xxhdpi/splash.png '
                   '(file offset 190)']


def test_apk_dump_resource_name_match_not_duplicated(monkeypatch):
    """The resource name matched — exactly one line, without a header duplicate; the case is all-eating."""
    out = _dump(monkeypatch, 'SPLASH_ICON', config='')
    assert out == ['    resource 0x7f020001 drawable/splash_icon']


def test_apk_dump_header_printed_once_for_several_values(monkeypatch):
    """Two matches under one resource — the header once before both."""
    out = _dump(monkeypatch, 'string8', config='')
    assert out == ['    resource 0x7f030000 string/title',
                   '      (default) config=default: (string8) "Hello"',
                   '      (ua) config=ua: (string8) "Pryvit"']


def test_apk_dump_config_filters_value_lines(monkeypatch):
    """config='default' cuts the lines of foreign configurations; config='' keeps all."""
    kept = _dump(monkeypatch, 'splash', config='default')
    assert kept == ['    resource 0x7f020001 drawable/splash_icon',
                    '      (default) config=default: (file) res/drawable/splash.xml '
                    '(file offset 88)']
    assert '      (xxhdpi) config=xxhdpi: (file) res/drawable-xxhdpi/splash.png ' \
        '(file offset 190)' in _dump(monkeypatch, 'splash', config='')


def test_apk_dump_no_match_returns_empty(monkeypatch):
    """Nothing matched — an empty list, without junk from the headers."""
    assert _dump(monkeypatch, 'nonexistent_token') == []


# ————— apk_xml: the entry path and guessing —————

def test_apk_xml_exact_entry_passed_to_aapt2(tmp_path, monkeypatch):
    """The exact entry name goes into aapt2 as is, the output is returned whole."""
    apk = _make_apk(tmp_path, ['AndroidManifest.xml'])
    box = []
    _fake_aapt2_run(monkeypatch, out='E: manifest (line=1)\n', args_box=box)
    assert mod.apk_xml(apk, 'AndroidManifest.xml') == 'E: manifest (line=1)\n'
    assert box == [['dump', 'xmltree', '--file', 'AndroidManifest.xml', apk]]


def test_apk_xml_guesses_single_res_candidate(tmp_path, monkeypatch):
    """«ic_logo.xml» without res/ is guessed if there is exactly one candidate."""
    apk = _make_apk(tmp_path, ['AndroidManifest.xml', 'res/drawable/ic_logo.xml'])
    box = []
    _fake_aapt2_run(monkeypatch, out='E: vector (line=2)\n', args_box=box)
    mod.apk_xml(apk, 'ic_logo.xml')
    assert box[0][3] == 'res/drawable/ic_logo.xml'


def test_apk_xml_ambiguous_guess_raises_with_candidates(tmp_path, monkeypatch):
    """Two candidates under one name — a ValueError, and both names are named in the message."""
    apk = _make_apk(tmp_path, ['res/drawable/ic_logo.xml', 'res/drawable-v21/ic_logo.xml'])
    _fake_aapt2_run(monkeypatch, out='')
    with pytest.raises(ValueError) as err:
        mod.apk_xml(apk, 'ic_logo.xml')
    msg = str(err.value)
    assert 'res/drawable-v21/ic_logo.xml' in msg and 'res/drawable/ic_logo.xml' in msg


def test_apk_xml_absent_without_lookalikes_says_none(tmp_path, monkeypatch):
    """There are no similar entries — so it is written, aapt2 is not even called."""
    apk = _make_apk(tmp_path, ['AndroidManifest.xml', 'classes.dex'])
    box = []
    _fake_aapt2_run(monkeypatch, out='', args_box=box)
    with pytest.raises(ValueError, match='no similar ones'):
        mod.apk_xml(apk, 'res/drawable/ghost.xml')
    assert box == []


def test_apk_pathdata_keeps_only_elements_with_pathdata(tmp_path, monkeypatch):
    """A `vector` without pathData drops out, a `path` stays with the shortened attribute names."""
    tree = ('E: vector (line=2)\n'
            '  A: http://schemas.android.com/apk/res/android:width(0x01010140)=108dp\n'
            '  A: http://schemas.android.com/apk/res/android:viewportWidth(0x01010142)=108.000000\n'
            'E: path (line=6)\n'
            '  A: android:fillColor(0x010101a5)=#ffffffff\n'
            '  A: android:pathData(0x01010101)="M 54,62 L 54,54" (Raw: "M 54,62 L 54,54")\n')
    assert _pathdata(tmp_path, monkeypatch, tree) == [
        {'tag': 'path',
         'attrs': {'fillColor': '#ffffffff', 'pathData': 'M 54,62 L 54,54'}}]


def test_apk_pathdata_raw_copy_is_cut_from_value(tmp_path, monkeypatch):
    """The `(Raw: ...)` copy is cut off: a short value does not break in half."""
    tree = ('E: path (line=3)\n'
            '  A: android:pathData(0x1)="M 0,0 Z" (Raw: "M 0,0 Z")\n')
    assert _pathdata(tmp_path, monkeypatch, tree)[0]['attrs']['pathData'] == 'M 0,0 Z'


def test_apk_pathdata_rejoins_multiline_value(tmp_path, monkeypatch):
    """A long pathData was moved by aapt2 onto lines — the values are glued into one."""
    tree = ('E: path (line=9)\n'
            '  A: android:pathData(0x1)="M 0,0 C 20,0\n'
            '    40,20 40,40 C 40,60 20,80\n'
            '    0,80" (Raw: "M 0,0 C 20,0 40,20 40,40 C 40,60 20,80 0,80")\n')
    assert _pathdata(tmp_path, monkeypatch, tree)[0]['attrs']['pathData'] == \
        'M 0,0 C 20,0 40,20 40,40 C 40,60 20,80 0,80'


def test_apk_pathdata_document_order_kept(tmp_path, monkeypatch):
    """The order is the documentary one: the first path is drawn under the rest."""
    tree = ('E: path (line=2)\n'
            '  A: android:pathData(0x1)="FIRST"\n'
            'E: path (line=4)\n'
            '  A: android:pathData(0x1)="SECOND"\n')
    assert [p['attrs']['pathData'] for p in _pathdata(tmp_path, monkeypatch, tree)] == \
        ['FIRST', 'SECOND']


# ————— apk_extract: extraction and webp→png —————

def test_apk_extract_writes_file_into_new_dir(tmp_path):
    """The entry moves into out_dir with a flat name; the directory is created, the bytes are intact."""
    apk = _make_apk(tmp_path, ['res/mipmap-xxxhdpi/ic_launcher.webp'])
    out_dir = tmp_path / 'out' / 'deeper'
    got = mod.apk_extract(apk, 'res/mipmap-xxxhdpi/ic_launcher.webp', out_dir=str(out_dir))
    assert got == str(out_dir / 'ic_launcher.webp')
    assert open(got, 'rb').read() == b'payload-res/mipmap-xxxhdpi/ic_launcher.webp'


def test_apk_extract_missing_entry_raises(tmp_path):
    """The entry is not there — a RuntimeError with the entry name, nothing is created."""
    apk = _make_apk(tmp_path, ['AndroidManifest.xml'])
    out_dir = tmp_path / 'out'
    with pytest.raises(RuntimeError, match='ghost.png'):
        mod.apk_extract(apk, 'res/drawable/ghost.png', out_dir=str(out_dir))


def test_apk_extract_webp_to_png_converts_that_source(tmp_path, monkeypatch):
    """png=True: the webp is converted from exactly the extracted file, the output suffix — .png."""
    calls = []
    _fake_pil(monkeypatch, calls)
    apk = _make_apk(tmp_path, ['res/mipmap-xxxhdpi/ic_launcher.webp'])
    out_dir = tmp_path / 'out'
    got = mod.apk_extract(apk, 'res/mipmap-xxxhdpi/ic_launcher.webp',
                          out_dir=str(out_dir), png=True)
    assert got == str(out_dir / 'ic_launcher.png') and open(got, 'rb').read() == b'PNG'
    assert calls == [(str(out_dir / 'ic_launcher.webp'), got)]


def test_apk_extract_png_flag_ignores_non_webp(tmp_path, monkeypatch):
    """png=True does not touch xml: no converter, the file comes out as is."""
    calls = []
    _fake_pil(monkeypatch, calls)
    apk = _make_apk(tmp_path, ['res/drawable/ic.xml'])
    got = mod.apk_extract(apk, 'res/drawable/ic.xml', out_dir=str(tmp_path / 'out'), png=True)
    assert got.endswith('ic.xml') and calls == []


# ————— _aapt2: where to take the binary —————

def test_apk_aapt2_prefers_path_hit(monkeypatch):
    """aapt2 in PATH — the SDK is not searched at all."""
    monkeypatch.setattr(shutil, 'which', lambda exe: '/opt/bin/aapt2')
    assert mod._aapt2() == '/opt/bin/aapt2'


def test_apk_aapt2_picks_highest_build_tools_numerically(tmp_path, monkeypatch):
    """build-tools: 36.0.0 is fresher than 9.0.0, although alphabetically «9» comes first."""
    for ver in ('9.0.0', '36.0.0', '34.0.0'):
        tools = tmp_path / 'sdk' / 'build-tools' / ver
        tools.mkdir(parents=True)
        (tools / 'aapt2').write_text('#!/bin/sh\n')
    monkeypatch.setattr(shutil, 'which', lambda exe: None)
    monkeypatch.setenv('ANDROID_HOME', str(tmp_path / 'sdk'))
    monkeypatch.setattr(os.path, 'expanduser', lambda p: str(tmp_path / 'no-home'))
    assert mod._aapt2() == str(tmp_path / 'sdk' / 'build-tools' / '36.0.0' / 'aapt2')


def test_apk_aapt2_missing_everywhere_raises_file_error(tmp_path, monkeypatch):
    """Neither PATH nor SDK — a FileNotFoundError with a hint, not an empty path."""
    monkeypatch.setattr(shutil, 'which', lambda exe: None)
    monkeypatch.setenv('ANDROID_HOME', '')
    monkeypatch.setattr(os.path, 'expanduser', lambda p: str(tmp_path / 'no-home'))
    with pytest.raises(FileNotFoundError, match='aapt2 not found'):
        mod._aapt2()


# ————— _aapt2_run: the launch and the errors —————

def test_apk_aapt2_run_returns_stdout_on_zero(monkeypatch):
    """Success — the whole stdout, the arguments reached subprocess.run with the binary in front."""
    box = []

    def fake_run(cmd, **kw):
        box.append(cmd)
        return SimpleNamespace(returncode=0, stdout='ok\n', stderr='')

    monkeypatch.setattr(mod, '_aapt2', lambda: '/fake/aapt2')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    assert mod._aapt2_run(['dump', 'resources', 'a.apk']) == 'ok\n'
    assert box == [['/fake/aapt2', 'dump', 'resources', 'a.apk']]


def test_apk_aapt2_run_failure_names_command_and_stderr_tail(monkeypatch):
    """A nonzero exit — a RuntimeError with the command and the TAIL of stderr (300 characters)."""
    long_err = 'E' * 299 + 'BADFILE'

    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout='', stderr=long_err)

    monkeypatch.setattr(mod, '_aapt2', lambda: '/fake/aapt2')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    with pytest.raises(RuntimeError) as err:
        mod._aapt2_run(['dump', 'resources', 'a.apk'])
    msg = str(err.value)
    assert msg.startswith('aapt2 dump resources a.apk: ')
    assert msg[len('aapt2 dump resources a.apk: '):] == long_err[-300:]


def test_apk_aapt2_run_failure_falls_back_to_stdout(monkeypatch):
    """stderr is empty — the tail is taken from stdout, not a stub."""
    def fake_run(cmd, **kw):
        return SimpleNamespace(returncode=2, stdout='boom: bad apk', stderr='')

    monkeypatch.setattr(mod, '_aapt2', lambda: '/fake/aapt2')
    monkeypatch.setattr(subprocess, 'run', fake_run)
    with pytest.raises(RuntimeError, match='boom: bad apk'):
        mod._aapt2_run(['dump', 'xmltree', '--file', 'x', 'a.apk'])


# ————— common blanks —————

def _make_apk(tmp_path, names, root='app.apk'):
    """A real zip «APK» with the given entries; returns the file path."""
    apk = tmp_path / root
    with zipfile.ZipFile(apk, 'w') as zf:
        for name in names:
            zf.writestr(name, b'payload-' + name.encode())
    return str(apk)


def _fake_aapt2_run(monkeypatch, out='', args_box=None):
    """The aapt2 launch substitute: fixed output, the argument calls — into box."""
    def fake(args):
        if args_box is not None:
            args_box.append(list(args))
        return out
    monkeypatch.setattr(mod, '_aapt2_run', fake)


def _fake_pil(monkeypatch, calls):
    """The PIL fake: `open(...).convert(...).save(path)` writes a stub and remembers the path."""
    pil = ModuleType('PIL')

    class _Image:
        def __init__(self, src):
            self._src = src

        def convert(self, mode):
            return self

        def save(self, path):
            calls.append((self._src, path))
            with open(path, 'wb') as f:
                f.write(b'PNG')

    pil.Image = SimpleNamespace(open=lambda path: _Image(path))
    monkeypatch.setitem(sys.modules, 'PIL', pil)


def _dump(monkeypatch, grep, config='default'):
    _fake_aapt2_run(monkeypatch, out=DUMP)
    return mod.apk_dump('app.apk', grep, config=config)


# ————— apk_pathdata: parsing the xmltree —————

def _pathdata(tmp_path, monkeypatch, tree, entry='res/drawable/ic.xml'):
    """A zip with the wanted entry + a fixed xmltree; apk_pathdata on this pair."""
    apk = _make_apk(tmp_path, [entry])
    _fake_aapt2_run(monkeypatch, out=tree)
    return mod.apk_pathdata(apk, entry)