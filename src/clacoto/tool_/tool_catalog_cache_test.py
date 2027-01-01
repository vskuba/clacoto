"""Tests of the inventory caches (`tool_catalog`): they speed up but do not go stale.

The main test is `test_edit_seen_next_search`: the next search sees a docstring edit at once,
without any flags. The rest hold smaller promises: cache validity by the tree marks (edit,
addition, deletion), equality of a hit and a fresh walk, atomic file replacement, silent
resilience to a corrupt cache and a write failure, the switch and the pytest rule (under tests
without an explicit path — no `~/.cache`). The per-root group holds the promises of the
slot-per-root scheme: two roots hit both, an edit rebuilds its own root only, the directory
of slots holds the cap. The memo group holds the in-process layer over them all: a declared-
static tree is walked once per process (`tool_catalog_static_add`, `TOOL_CATALOG_STATIC`) and
the repeat is verified by the same tree marks, while an undeclared tree — every test's own
tmp layer — keeps being walked fresh on every call, and a tree with a `plugins/` floor is
refused even under the declaration.
"""
import os
import pickle
import re
import textwrap
import threading
from pathlib import Path

import pytest

import clacoto.tool_.tool_catalog as tc
from clacoto.tool_.tool_catalog import tool_catalog, tool_catalog_static_add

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

    def _boom(base, package=''):
        calls.append(base)
        return tc._build(base, package)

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


def test_folder_time_alone_walks_without_parsing(cache_dir, layer, monkeypatch):
    """A folder time moved by `__pycache__` alone costs a walk, not a parse: the tools are the same."""
    before = tool_catalog(layer)
    parsed = _parse_counter(monkeypatch)

    folder = layer / 'film_'
    pycache = folder / '__pycache__'
    pycache.mkdir()
    (pycache / 'film_scan.cpython-314.pyc').write_bytes(b'bytecode')
    stat = folder.stat()
    os.utime(folder, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    after = tool_catalog(layer)
    assert parsed == []                         # no file was parsed for a folder time alone
    assert after == before

    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
    assert after == tool_catalog(layer)         # and the answer equals a build without cache


def test_write_is_atomic(cache_dir, layer):
    """The cache file is only a ready pickle: no temporary stubs lie around after the write."""
    tool_catalog(layer)
    files = _cache_files(cache_dir)
    assert len(files) == 1
    assert {x.name for x in cache_dir.iterdir()} == {files[0].name}   # no stubs left
    payload = pickle.loads(files[0].read_bytes())                # reads whole
    assert sorted(payload) == ['dirs', 'entries', 'file_records', 'files', 'roots', 'version']
    assert payload['version'] == tc.TOOL_CATALOG_CACHE_VERSION
    assert oct(files[0].stat().st_mode & 0o777) == '0o600'    # like the other cache files


def test_parallel_builders_agree(cache_dir, layer):
    """Two builders of one root leave no streak: the winner is visible whole."""
    results = []
    barrier = threading.Barrier(4)

    def build():
        barrier.wait(timeout=5)
        results.append(len(tool_catalog(layer)))

    threads = [threading.Thread(target=build) for _ in range(4)]
    for one in threads:
        one.start()
    for one in threads:
        one.join(timeout=10)
    assert all(not one.is_alive() for one in threads)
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
    monkeypatch.setattr(tc, '_build', lambda base, package='': calls.append(base) or original(base, package))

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
    monkeypatch.setattr(tc, '_build', lambda base, package='': calls.append(base) or original(base, package))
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
    monkeypatch.setattr(tc, '_build', lambda base, package='': calls.append(base) or original(base, package))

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
    monkeypatch.setattr(tc, '_build', lambda base, package='': calls.append(base) or tc._functions(base, package))

    tool_catalog(layer)
    tool_catalog(layer)
    assert len(calls) == 2
    assert not _cache_files(cache_dir)


def test_empty_value_switches_off(cache_dir, layer, monkeypatch):
    """An empty `TOOL_CATALOG_CACHE` value — the same switch-off: neither a file nor mercy."""
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '')
    calls = []
    monkeypatch.setattr(tc, '_build', lambda base, package='': calls.append(base) or tc._functions(base, package))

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


# ── per-file reuse: count the files parsed through the parser ──


def test_edited_file_parses_only_itself(cache_dir, layer, monkeypatch):
    """One edited file: the walk parses exactly that file and equals a build without cache."""
    before = tool_catalog(layer)
    parsed = _parse_counter(monkeypatch)

    path = layer / 'film_' / 'film_scan.py'
    path.write_text(textwrap.dedent(SOURCE.replace('aged film', 'fresh film')), encoding='utf-8')
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))

    after = tool_catalog(layer)
    assert len(parsed) == 1
    assert 'fresh' in after[0]['summary']
    assert after != before
    assert after == _fresh_answer(layer, monkeypatch)


def test_new_file_parses_only_the_new_file(cache_dir, layer, monkeypatch):
    """One new file: only the added module is parsed; the old records are reused."""
    tool_catalog(layer)
    parsed = _parse_counter(monkeypatch)

    added = layer / 'film_' / 'film_cut.py'
    added.write_text('def film_cut(strip):\n    """Cut the film by perforation."""\n    return strip\n',
                     encoding='utf-8')

    records = tool_catalog(layer)
    assert len(parsed) == 1
    assert 'film_cut' in {record['name'] for record in records if record['kind'] == 'func'}
    assert records == _fresh_answer(layer, monkeypatch)


def test_deleted_file_parses_nothing(cache_dir, layer, monkeypatch):
    """One deleted file: nothing is parsed, the removed records drop out, the answer stays fresh."""
    cut = layer / 'film_' / 'film_cut.py'
    cut.write_text('def film_cut(strip):\n    """Cut the film."""\n    return strip\n', encoding='utf-8')
    tool_catalog(layer)
    parsed = _parse_counter(monkeypatch)

    cut.unlink()
    records = tool_catalog(layer)
    assert parsed == []
    assert 'film_cut' not in {record['name'] for record in records if record['kind'] == 'func'}
    assert records == _fresh_answer(layer, monkeypatch)


def test_renamed_file_parses_only_the_new_path(cache_dir, layer, monkeypatch):
    """A renamed file: the new path is parsed once, the old records drop out."""
    folder = layer / 'film_'
    old = folder / 'film_scan.py'
    new = folder / 'film_moved.py'
    tool_catalog(layer)
    parsed = _parse_counter(monkeypatch)

    old.rename(new)
    records = tool_catalog(layer)
    assert len(parsed) == 1
    assert [record['where'] for record in records] == ['film_/film_moved.py']
    assert records == _fresh_answer(layer, monkeypatch)


def test_pruned_branch_flip_adds_and_drops_files(cache_dir, layer, monkeypatch):
    """A flipped prune: the branch drops out when pruned and is parsed when unpruned."""
    branch = layer / 'section_'
    branch.mkdir()
    tool = branch / 'section_cut.py'
    marker = branch / 'tool_stats_section.py'
    tool.write_text('def section_cut(x):\n    """Cut a section."""\n    return x\n', encoding='utf-8')
    initial = tool_catalog(layer)
    assert 'section_cut' in {record['name'] for record in initial}

    parsed = _parse_counter(monkeypatch)
    marker.write_text('"""A stats section marker."""\n', encoding='utf-8')
    pruned = tool_catalog(layer)
    assert parsed == []
    assert 'section_cut' not in {record['name'] for record in pruned}
    assert pruned == _fresh_answer(layer, monkeypatch)

    parsed.clear()
    marker.unlink()
    unpruned = tool_catalog(layer)
    assert len(parsed) == 1
    assert 'section_cut' in {record['name'] for record in unpruned}
    assert unpruned == _fresh_answer(layer, monkeypatch)


def test_file_without_records_is_not_parsed_again(cache_dir, layer, monkeypatch):
    """A file that gave no records stays in the payload with an empty list and is not reparsed."""
    empty = layer / 'empty_' / 'empty_module.py'
    empty.parent.mkdir()
    empty.write_text('"""Only a module docstring, no public function."""\n', encoding='utf-8')
    tool_catalog(layer)
    payload = pickle.loads(_cache_files(cache_dir)[0].read_bytes())
    assert payload['file_records']['empty_/empty_module.py']['records'] == []

    parsed = _parse_counter(monkeypatch)
    edited = layer / 'film_' / 'film_scan.py'
    edited.write_text(textwrap.dedent(SOURCE.replace('aged film', 'fresh film')), encoding='utf-8')
    stat = edited.stat()
    os.utime(edited, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))
    records = tool_catalog(layer)
    assert len(parsed) == 1
    assert records == _fresh_answer(layer, monkeypatch)


def test_old_payload_version_is_a_full_build(cache_dir, layer, monkeypatch):
    """An old payload version is not reused: every file is parsed and the payload is rewritten."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Cut the film."""\n    return strip\n', encoding='utf-8')
    tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    payload = pickle.loads(path.read_bytes())
    payload['version'] = tc.TOOL_CATALOG_CACHE_VERSION - 1
    path.write_bytes(pickle.dumps(payload))

    parsed = _parse_counter(monkeypatch)
    records = tool_catalog(layer)
    assert len(parsed) == 2
    assert pickle.loads(path.read_bytes())['version'] == tc.TOOL_CATALOG_CACHE_VERSION
    assert records == _fresh_answer(layer, monkeypatch)


def test_broken_payload_is_a_full_build(cache_dir, layer, monkeypatch):
    """A broken payload of the current version is not reused: it is a full build, never an error."""
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Cut the film."""\n    return strip\n', encoding='utf-8')
    before = tool_catalog(layer)
    path = _cache_files(cache_dir)[0]
    payload = pickle.loads(path.read_bytes())
    payload['file_records'] = {'film_/film_scan.py': 'not a per-file record'}
    path.write_bytes(pickle.dumps(payload))

    parsed = _parse_counter(monkeypatch)
    records = tool_catalog(layer)
    assert len(parsed) == 2
    assert records == before
    assert records == _fresh_answer(layer, monkeypatch)
    assert isinstance(pickle.loads(path.read_bytes())['file_records'], dict)


# ── the memo of the static trees: the same truth, paid once per process ──

@pytest.fixture
def memo_box(monkeypatch):
    """A sealed memo: the test's own declarations, the test's own remembered inventories."""
    monkeypatch.setattr(tc, '_STATIC_ROOTS', set())
    monkeypatch.setattr(tc, '_CATALOG_MEMO', {})
    monkeypatch.delenv(tc.TOOL_CATALOG_MEMO_ENV, raising=False)
    monkeypatch.delenv(tc.TOOL_CATALOG_STATIC_ENV, raising=False)
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_ENV, raising=False)      # the disk stays off: memo alone
    monkeypatch.delenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, raising=False)


@pytest.fixture
def builds(monkeypatch, memo_box):
    """Count the real AST walks — every memo promise below is a promise about this counter."""
    counter = []
    original = tc._build

    def counted(base, package=''):
        counter.append(base)
        return original(base, package)

    monkeypatch.setattr(tc, '_build', counted)
    return counter


def test_static_tree_walks_once_per_process(builds, layer):
    """A declared tree is walked once; the repeat comes from the memo and answers the same.

    Search: catalog memo static tree built once, checkout inventory shared across tests.
    """
    tool_catalog_static_add(layer)
    first = tool_catalog(layer)
    assert len(builds) == 1

    second = tool_catalog(layer)
    assert len(builds) == 1, 'the repeat re-walked the static tree'
    assert [r['name'] for r in second if r['kind'] == 'func'] == \
           [r['name'] for r in first if r['kind'] == 'func']


def test_undeclared_tree_walks_every_call(builds, layer):
    """Nobody declared this tree — every call walks it again: a test's own layer stays fresh.

    Search: tmp tree not memoized, per-test catalog stays fresh.
    """
    tool_catalog(layer)
    tool_catalog(layer)
    assert len(builds) == 2
    assert not tc._CATALOG_MEMO                          # and nothing was remembered of it


def test_package_memo_walks_once_per_process(builds, layer):
    """A package-filtered inventory of a declared tree also walks once: the memo payload's
    `roots`/`package` fields answer `_cache_fresh` as the disk slot's do, not by the memo
    address with its `\\0package` suffix.

    Search: package catalog memo built once, package memo roots package fields.
    """
    tool_catalog_static_add(layer)
    first = tool_catalog(layer, package='film_')
    assert len(builds) == 1

    second = tool_catalog(layer, package='film_')
    assert len(builds) == 1, 'the package repeat re-walked the static tree'
    assert [r['name'] for r in second if r['kind'] == 'func'] == \
           [r['name'] for r in first if r['kind'] == 'func']


def test_session_declarations_cover_the_collection_roots():
    """The root conftest's session start declares every installed collection root static, so
    the search's repeated scans of the member tree come from the memo, not a fresh walk.

    Search: session static declarations collection roots, conftest catalog static roots.
    """
    from pathlib import Path

    from clacoto.tool_.tool_collections import tool_collections
    declared = {str(Path(one).resolve()) for one in tc._STATIC_ROOTS}
    for row in tool_collections():
        if row.get('root'):
            assert str(Path(row['root']).resolve()) in declared, row['name']


def test_edit_rebuilds_the_memo(builds, layer):
    """An edit moves the file mark: the memo rebuilds — the declaredness never means a stale answer.

    Search: memo rebuild after edit, static tree inventory not stale.
    """
    tool_catalog_static_add(layer)
    assert 'aged' in tool_catalog(layer)[0]['summary']
    assert len(builds) == 1

    path = layer / 'film_' / 'film_scan.py'
    stat = path.stat()
    path.write_text(textwrap.dedent(SOURCE.replace('aged film', 'fresh film')), encoding='utf-8')
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000))   # past a coarse tick

    assert 'fresh' in tool_catalog(layer)[0]['summary']
    assert len(builds) == 2
    tool_catalog(layer)
    assert len(builds) == 2, 'the rebuilt memo serves the third call'


def test_added_file_rebuilds_via_folder_mark(builds, layer):
    """A file that appeared moves the folder mark: the added function lands in the answer.

    Search: memo sees a new file by the folder stamp.
    """
    tool_catalog_static_add(layer)
    tool_catalog(layer)
    (layer / 'film_' / 'film_cut.py').write_text(
        'def film_cut(strip):\n    """Cut the film by perforation."""\n    return strip\n',
        encoding='utf-8')

    names = {r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'}
    assert names == {'film_scan', 'film_cut'}
    assert len(builds) == 2


def test_memo_switch_off_walks_again(builds, layer, monkeypatch):
    """`TOOL_CATALOG_MEMO=0` — no memo even for a declared root: the switch of the speed.

    Search: catalog memo switch off, TOOL_CATALOG_MEMO zero.
    """
    monkeypatch.setenv(tc.TOOL_CATALOG_MEMO_ENV, '0')
    tool_catalog_static_add(layer)
    tool_catalog(layer)
    tool_catalog(layer)
    assert len(builds) == 2
    assert not tc._CATALOG_MEMO


def test_env_declares_static_roots(builds, layer, monkeypatch):
    """`TOOL_CATALOG_STATIC` declares roots from outside the process — a relative name too.

    Search: TOOL_CATALOG_STATIC env declaration, static roots pathsep.
    """
    monkeypatch.chdir(layer.parent)
    monkeypatch.setenv(tc.TOOL_CATALOG_STATIC_ENV, 'layer')           # the same tree, by a relative name
    tool_catalog(layer)
    tool_catalog(layer)
    assert len(builds) == 1


def test_two_static_roots_keep_their_own_answers(builds, layer, tmp_path):
    """Each declared root remembers its own inventory; a repeat of either does not re-walk.

    Search: two roots memo own inventory, no cross-root memo answer.
    """
    other = tmp_path / 'other'
    module = other / 'strip_' / 'strip_cut.py'
    module.parent.mkdir(parents=True)
    module.write_text('def strip_cut(x):\n    """Cut the strip."""\n    return x\n', encoding='utf-8')
    tool_catalog_static_add(layer)
    tool_catalog_static_add(other)

    assert [r['name'] for r in tool_catalog(layer) if r['kind'] == 'func'] == ['film_scan']
    assert [r['name'] for r in tool_catalog(other) if r['kind'] == 'func'] == ['strip_cut']
    assert len(builds) == 2
    tool_catalog(layer)
    tool_catalog(other)
    assert len(builds) == 2


def test_plugins_floor_is_refused(builds, memo_box, tmp_path):
    """A tree with a `plugins/` floor is never memoized even under declaration: its cut reads the home.

    `_plugin_unindexed` answers from the enabled-plugins settings — outside the walked tree,
    invisible to its marks; the memo of such a tree could hold an answer the settings changed.

    Search: plugins floor refused memo, settings-dependent pruning not remembered.
    """
    base = tmp_path / 'layered'
    module = base / 'plugins' / 'one' / 'hooks' / 'pkg_' / 'pkg_go.py'
    module.parent.mkdir(parents=True)
    module.write_text('def pkg_go_run():\n    """Run."""\n    return 1\n', encoding='utf-8')
    tool_catalog_static_add(base)

    tool_catalog(base)
    tool_catalog(base)
    assert len(builds) == 2
    assert not tc._CATALOG_MEMO


def test_memo_payload_is_nobody_s(builds, layer):
    """The caller gets copies: scribbling on records leaves the remembered inventory whole and unmarked.

    Search: memo returns copies, catalog records not shared mutable.
    """
    tool_catalog_static_add(layer)
    first = tool_catalog(layer)
    first[0]['name'] = 'scribbled'
    first.append({'kind': 'func', 'name': 'ghost'})

    second = tool_catalog(layer)
    assert [r['name'] for r in second if r['kind'] == 'func'] == ['film_scan']
    payload = tc._CATALOG_MEMO[str(layer.resolve())]
    assert all('missing' not in record for record in payload['entries'])
    assert len(builds) == 1


def test_memo_hit_skips_the_disk_slot(layer, memo_box, monkeypatch, tmp_path):
    """A memo hit answers without the disk slot: one load per process, the slot stays for the next one.

    Search: memo hit skips disk cache load, slot read once per process.
    """
    box = tmp_path / 'kesh'
    monkeypatch.setenv(tc.TOOL_CATALOG_CACHE_DIR_ENV, str(box))
    loads = []
    original_load = tc._cache_load

    def counted(path):
        loads.append(path)
        return original_load(path)

    monkeypatch.setattr(tc, '_cache_load', counted)
    original_build = tc._build
    walked = []
    monkeypatch.setattr(tc, '_build', lambda base, package='': walked.append(base) or original_build(base, package))
    tool_catalog_static_add(layer)

    tool_catalog(layer)                    # build: the slot consulted once (miss), written, memo stored
    assert len(loads) == 1 and len(walked) == 1
    for _ in range(3):
        tool_catalog(layer)                # memo hits: no slot load, no walk, no re-store
    assert len(loads) == 1 and len(walked) == 1
    assert box.is_dir()                    # the slot exists for the next process all the same


def _fresh_answer(layer, monkeypatch):
    """The same inventory built with the cache switched off: the equality oracle."""
    with monkeypatch.context() as patch:
        patch.setenv(tc.TOOL_CATALOG_CACHE_ENV, '0')
        return tool_catalog(layer)


def _parse_counter(monkeypatch):
    """Count the files parsed through `ast.parse` during the test."""
    parsed = []
    original = tc.ast.parse

    def counted(source, *args, **kwargs):
        parsed.append(source)
        return original(source, *args, **kwargs)

    monkeypatch.setattr(tc.ast, 'parse', counted)
    return parsed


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
