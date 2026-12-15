"""Tests of the inventory disk cache (`tool_catalog`): the cache speeds up but does not go stale.

The main test is `test_edit_seen_next_search`: the next search sees a docstring edit at once,
without any flags. The rest hold smaller promises: cache validity by the tree marks (edit,
addition, deletion), equality of a hit and a fresh walk, atomic file replacement, silent
resilience to a corrupt cache and a write failure, the switch and the pytest rule (under tests
without an explicit path — no `~/.cache`). The per-root group holds the promises of the
slot-per-root scheme: two roots hit both, an edit rebuilds its own root only, the directory
of slots holds the cap.
"""
import os
import pickle
import re
import textwrap
import threading
import time
from pathlib import Path

import pytest

import clacoto.tool_.tool_catalog as tc
from clacoto.tool_.tool_catalog import tool_catalog

SOURCE = '''
    """A module about film."""

    def film_scan(frame):
        """Count frames of aged film."""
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


def test_edit_seen_next_search(cache_dir, layer):
    """A docstring edit is visible to the next search: the cache does not go stale silently.

    The check is via `tool_catalog`, not `tool_find`: the search has its own per-process
    inventory cache ("files do not change within one run"), while in the test they change
    between calls right in the middle of a run.
    """
    assert 'frames' in tool_catalog(layer)[0]['summary']

    edited = SOURCE.replace('Count frames of aged film',
                            'Crop the film exactly by the frame edges')
    assert len(edited) != len(SOURCE)  # otherwise the file mark might not move
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(edited), encoding='utf-8')
    # the timestamp is explicitly past the former: on a file system with a coarse clock
    # two quick writes could land in one tick, and the edit must be visible
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    found = tool_catalog(layer)
    assert 'Crop' in found[0]['summary']
    assert _cache_files(cache_dir)             # and the cache file is rewritten, not ignored


def test_same_size_edit_seen(cache_dir, layer):
    """An edit without a size change is an edit too: the file mark moves."""
    tool_catalog(layer)                       # the cache is built

    same_size = SOURCE.replace('aged', 'dark')   # the same 4 letters — the size is the same
    assert len(same_size) == len(SOURCE)
    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(same_size), encoding='utf-8')
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    records = tool_catalog(layer)
    assert 'dark' in records[0]['summary']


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
        '"""\nFilm cutting.\n"""\n\n\ndef film_cut(strip):\n    """Cut the film by perforation."""\n'
        '    return strip\n', encoding='utf-8')

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert 'film_cut' in names


def test_deleted_file_goes_away(cache_dir, layer):
    """A deleted file moves the folder mark: it disappears from the cache too."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Cut the film."""\n    return strip\n', encoding='utf-8')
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
    """The `roots` stamp of the payload is the second guard: a foreign inventory does not stick.

    The per-root file names already separate the slots, but the stamp must keep holding too:
    a file moved under another root's name — a rebuild, not a foreign answer.
    """
    first = tmp_path / 'layer_a'
    second = tmp_path / 'layer_b'
    for base, name, where, source in (
            (first, 'film_scan', 'film_', SOURCE),
            (second, 'strip_cut', 'strip_',
             SOURCE.replace('film_scan', 'strip_cut').replace('A module about film', 'A module about strips'))):
        module = base / where / f'{name}.py'
        module.parent.mkdir(parents=True)
        module.write_text(textwrap.dedent(source), encoding='utf-8')

    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']
    assert [r['name'] for r in tool_catalog(second) if r['kind'] == 'func'] == ['strip_cut']
    assert [r['name'] for r in tool_catalog(first) if r['kind'] == 'func'] == ['film_scan']


def test_two_roots_both_hit(cache_dir, tmp_path, monkeypatch):
    """Two roots of one search do not push each other out of the cache: both hit from the second call.

    This is the whole reason for the per-root files: a search over a project and the layer
    inventories two roots every call, and in one shared slot they overwrote each other's
    file — the cache worked for neither.
    """
    first = _layer_at(tmp_path / 'first', 'film_scan', 'film_', 'Count frames of aged film.')
    second = _layer_at(tmp_path / 'second', 'strip_cut', 'strip_', 'Cut the strip by perforation.')

    tool_catalog(first)                                  # the first round builds both
    tool_catalog(second)

    calls = []
    original = tc._build
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or original(base))
    a, b = tool_catalog(first), tool_catalog(second)
    assert not calls, 'the second round took both roots from the cache'
    assert _plain(a) == _plain(original(first))          # and each root's own inventory, not the other's
    assert _plain(b) == _plain(original(second))

    files = _cache_files(cache_dir)
    assert len(files) == 2                               # a slot per root
    assert all(re.fullmatch(r'tool_catalog\.[0-9a-f]{12}\.pickle', x.name) for x in files)
    assert {pickle.loads(x.read_bytes())['roots'][0] for x in files} == \
           {str(first.resolve()), str(second.resolve())}


def test_edit_rebuilds_only_own_root(cache_dir, tmp_path, monkeypatch):
    """An edit in one root rebuilds that root: the second slot stays valid and hits."""
    first = _layer_at(tmp_path / 'first', 'film_scan', 'film_', 'Count frames of aged film.')
    second = _layer_at(tmp_path / 'second', 'strip_cut', 'strip_', 'Cut the strip by perforation.')
    tool_catalog(first)
    tool_catalog(second)

    calls = []
    original = tc._build
    monkeypatch.setattr(tc, '_build', lambda base: calls.append(base) or original(base))

    edited = first / 'film_' / 'film_scan.py'
    edited.write_text(edited.read_text(encoding='utf-8').replace('Count frames', 'Count seconds'),
                      encoding='utf-8')
    stat = edited.stat()                                 # the edit past the former tick, as above
    os.utime(edited, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    assert 'seconds' in [r['summary'] for r in tool_catalog(first) if r['kind'] == 'func'][0]
    assert calls == [first]                              # the edit rebuilt its own root only
    tool_catalog(second)
    assert calls == [first]                              # the second root came from its slot


def test_hit_marks_slot_used(cache_dir, layer):
    """A hit brings the slot file up to date: the cap throws out a stale root, not a needed one."""
    tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    os.utime(path, ns=(1_000_000, 1_000_000))            # the slot is "from a past life"
    tool_catalog(layer)                                  # a hit — and a touch
    assert path.stat().st_mtime_ns > 1_000_000


def test_root_slots_are_capped(cache_dir, tmp_path):
    """No more than `TOOL_CATALOG_CACHE_ROOTS_MAX` roots live in the cache directory.

    The slot of the first root is made deliberately the oldest — so eviction goes by time,
    not by the order of the file system. The evicted root loses speed, not truth: its
    inventory is simply rebuilt.
    """
    legacy = cache_dir / tc.TOOL_CATALOG_CACHE_FILENAME  # the relic of the single-slot era
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b'one slot, all roots')
    os.utime(legacy, ns=(1, 1))

    roots = []
    for index in range(tc.TOOL_CATALOG_CACHE_ROOTS_MAX + 1):
        base = _layer_at(tmp_path / f'layer{index}', f'film{index}_scan', f'film{index}_',
                         'Count frames.')
        tool_catalog(base)
        os.utime(tc._cache_path(base), ns=(1_000_000 + index,) * 2)
        roots.append(base)

    assert len(_cache_files(cache_dir)) == tc.TOOL_CATALOG_CACHE_ROOTS_MAX
    assert not legacy.exists()                           # the relic left with the others
    assert not tc._cache_path(roots[0]).exists()         # the least used root went out
    assert tc._cache_path(roots[-1]).exists()
    names = {r['name'] for r in tool_catalog(roots[0]) if r['kind'] == 'func'}
    assert names == {'film0_scan'}                      # the answer of an evicted root is the same


def test_write_failure_does_not_raise(layer, monkeypatch, tmp_path):
    """The cache is not written (the path is taken by a regular file) — the inventory comes anyway."""
    blocked = tmp_path / 'a_regular_file'
    blocked.write_text('not a catalog', encoding='utf-8')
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


def _cache_files(cache_dir):
    return sorted(Path(cache_dir).glob('*.pickle')) if cache_dir.is_dir() else []


def _layer_at(base, func, pkg, summary):
    """A fake layer of one module in its own folder: material for per-root cache tests."""
    module = base / pkg / f'{func}.py'
    module.parent.mkdir(parents=True)
    module.write_text(f'"""\nA module about {func}.\n"""\n\n\ndef {func}(x):\n'
                      f'    """{summary}"""\n    return x\n', encoding='utf-8')
    return base


def _plain(records):
    return [(r['name'], r['where']) for r in records]
