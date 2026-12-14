"""Tests of the inventory disk cache (`tool_catalog`): the cache speeds up but does not go stale.

The main test is `test_edit_seen_next_search`: the next search sees a docstring edit at once,
without any flags. The rest hold smaller promises: cache validity by the tree marks (edit,
addition, deletion), equality of a hit and a fresh walk, atomic file replacement, silent
resilience to a corrupt cache and a write failure, the switch and the pytest rule (under tests
without an explicit path — no `~/.cache`).
"""
import os
import pickle
import textwrap
import threading
import time
from pathlib import Path

import pytest

import clacoto.tool_.tool_catalog as tc
from clacoto.tool_.tool_catalog import tool_catalog

SOURCE = '''
    """Модуль про плёнку."""

    def film_scan(frame):
        """Считать кадры старой плёнки."""
        return frame
'''


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    """The cache is on the test's disk: the tests neither write nor read the home `~/.cache`."""
    directory = tmp_path / 'cache'
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, str(directory))
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)
    return directory


@pytest.fixture
def layer(tmp_path):
    """A fake layer of one module; edits — by rewriting this file."""
    base = tmp_path / 'layer'
    module = base / 'film_' / 'film_scan.py'
    module.parent.mkdir(parents=True)
    module.write_text(textwrap.dedent(SOURCE), encoding='utf-8')
    return base


def _cache_files(cache_dir):
    return sorted(Path(cache_dir).glob('*.pickle')) if cache_dir.is_dir() else []


def test_edit_seen_next_search(cache_dir, layer):
    """A docstring edit is visible to the next search: the cache does not go stale silently.

    The check is via `tool_catalog`, not `tool_find`: the search has its own per-process
    inventory cache ("files do not change within one run"), while in the test they change
    between calls right in the middle of a run.
    """
    assert 'кадры' in tool_catalog(layer)[0]['summary']

    edited = SOURCE.replace('Считать кадры старой плёнки',
                            'Кадрировать плёнку ровно по краям кадра')
    assert len(edited) != len(SOURCE)  # otherwise the file mark might not move
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(edited), encoding='utf-8')
    # the timestamp is explicitly past the former: on a file system with a coarse clock
    # two quick writes could land in one tick, and the edit must be visible
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    found = tool_catalog(layer)
    assert 'Кадрировать' in found[0]['summary']
    assert _cache_files(cache_dir)             # and the cache file is rewritten, not ignored


def test_same_size_edit_seen(cache_dir, layer):
    """An edit without a size change is an edit too: the file mark moves."""
    tool_catalog(layer)                       # the cache is built

    same_size = SOURCE.replace('старой', 'тёмной')   # the same 6 letters — the size is the same
    assert len(same_size) == len(SOURCE)
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(same_size), encoding='utf-8')
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    records = tool_catalog(layer)
    assert 'тёмной' in records[0]['summary']


def test_cache_hit_skips_walk(cache_dir, layer, monkeypatch):
    """A second call of the same tree does no walk — that is the whole cache."""
    tool_catalog(layer)
    calls = []

    def _boom(base):
        calls.append(base)
        return tc._build(base)

    monkeypatch.setattr(tc, '_build', _boom)
    records = tool_catalog(layer)
    assert not calls, 'the cache is valid — the walk was called'
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']


def test_new_file_goes_to_catalog(cache_dir, layer):
    """A file that was not there moves the folder mark: the inventory sees it at once."""
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').write_text(
        '"""\nРезка плёнки.\n"""\n\n\ndef film_cut(strip):\n    """Резать плёнку по перфорации."""\n'
        '    return strip\n', encoding='utf-8')

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' in names


def test_deleted_file_goes_away(cache_dir, layer):
    """A deleted file moves the folder mark: it disappears from the cache too."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Резать плёнку."""\n    return strip\n', encoding='utf-8')
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').unlink()

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' not in names


def test_write_is_atomic(cache_dir, layer):
    """The cache file is only a ready pickle: no temporary stubs lie around after the write."""
    tool_catalog(layer)
    files = _cache_files(cache_dir)
    assert len(files) == 1
    assert {x.name for x in cache_dir.iterdir()} == {files[0].name}   # no stubs left
    payload = pickle.loads(files[0].read_bytes())                # reads whole
    assert sorted(payload) == ['dirs', 'entries', 'files', 'roots', 'version']
    assert payload['version'] == tc.TOOL_CATALOG_CACHE_VERSION
    assert oct(files[0].stat().st_mode & 0o777) == '0o600'    # like the other cache files


def test_parallel_builders_agree(cache_dir, layer):
    """Two builders of one root leave no streak: the winner is visible whole."""
    results = []

    def build():
        time.sleep(0.02)                     # the builders start almost simultaneously
        results.append(len(tool_catalog(layer)))

    for _ in range(4):
        threading.Thread(target=build).start()
    deadline = time.time() + 10
    while len(results) < 4 and time.time() < deadline:
        time.sleep(0.05)
    assert len(results) == 4
    assert len(set(results)) == 1            # all saw the same inventory
    assert _cache_files(cache_dir)           # and all left one readable file


def test_corrupt_cache_rebuilds(cache_dir, layer):
    """A corrupt cache file is not a breakage: the inventory is rebuilt and the file is fixed."""
    tool_catalog(layer)
    _cache_files(cache_dir)[0].write_bytes(b'\x00\x01junk pickle bytes')

    records = tool_catalog(layer)
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']
    payload = pickle.loads(_cache_files(cache_dir)[0].read_bytes())
    assert payload['version'] == tc.TOOL_CATALOG_CACHE_VERSION


def test_foreign_version_ignored(cache_dir, layer):
    """A file of another format version is not read — a walk, and the file is rewritten."""
    tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    payload = pickle.loads(path.read_bytes())
    payload['version'] = 0
    path.write_bytes(pickle.dumps(payload))

    records = tool_catalog(layer)
    assert records
    assert pickle.loads(path.read_bytes())['version'] == tc.TOOL_CATALOG_CACHE_VERSION


def test_hit_equals_fresh_build(cache_dir, layer, monkeypatch):
    """A cache hit answers exactly the same as a fresh walk: the cache does not distort the answer.

    The comparison is with a walk with the cache off: the same list of records, field for field.
    """
    cached = tool_catalog(layer)
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    fresh = tool_catalog(layer)
    assert cached == fresh


def test_touch_only_rebuilds(cache_dir, layer, monkeypatch):
    """An edit without a content change (only `mtime`) — a rebuild: the cache is more honest than needed.

    The file mark is the cache's only memory of the file; the mark moved — a walk anew,
    even if the content is the same. The answer meanwhile is the former one.
    """
    before = tool_catalog(layer)
    original = tc._build
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or original(base))

    path = layer / 'film_' / 'film_scan.py'
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))  # the content is the same

    after = tool_catalog(layer)
    assert len(calls) == 1                     # the walk was done again — the mark moved
    assert after == before                     # but the answer is the same


def test_roots_mismatch_rebuilds(cache_dir, tmp_path):
    """One cache file for two different roots: each gets its own inventory, a foreign one does not stick."""
    first = tmp_path / 'layer_a'
    second = tmp_path / 'layer_b'
    for base, name, where, source in (
            (first, 'film_scan', 'film_', SOURCE),
            (second, 'strip_cut', 'strip_',
             SOURCE.replace('film_scan', 'strip_cut').replace('Модуль про плёнку', 'Модуль про полосы'))):
        module = base / where / f'{name}.py'
        module.parent.mkdir(parents=True)
        module.write_text(textwrap.dedent(source), encoding='utf-8')

    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']
    assert [r['name'] for r in tool_catalog(second) if r['kind'] == 'func'] == ['strip_cut']
    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']


def test_write_failure_does_not_raise(layer, monkeypatch, tmp_path):
    """The cache is not written (the path is taken by a regular file) — the inventory comes anyway."""
    blocked = tmp_path / 'a_regular_file'
    blocked.write_text('не каталог', encoding='utf-8')
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, str(blocked / 'cache.pickle'))

    records = tool_catalog(layer)
    assert [r['name'] for r in records if r['kind'] == 'func'] == ['film_scan']


def test_switch_off_builds_every_time(cache_dir, layer, monkeypatch):
    """`TOOL_CATALOG_CACHE=0` — no cache: neither a file nor mercy for the walk."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or tc._functions(base))

    tool_catalog(layer)
    tool_catalog(layer)
    assert len(calls) == 2
    assert not _cache_files(cache_dir)


def test_empty_value_switches_off(cache_dir, layer, monkeypatch):
    """An empty `TOOL_CATALOG_CACHE` value — the same switch-off: neither a file nor mercy."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or tc._functions(base))

    tool_catalog(layer)
    assert len(calls) == 1
    assert not _cache_files(cache_dir)
    assert tc._cache_path(layer) is None


def test_under_pytest_home_untouched(layer, monkeypatch):
    """Without an explicit directory under pytest the cache is not written at all — the home disk is clean."""
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, raising=False)
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)
    assert tool_catalog(layer)               # the inventory meanwhile is ordinary
    assert tc._cache_path(layer) is None     # there was nowhere to write — and it did not write
