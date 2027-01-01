"""The search resolves its roots and catalog once per command, and shares the lists safely.

The law under test: inside one command (one CLI search entry, one programmatic search call)
`tool_find_roots` resolves once and `tool_catalog` loads each root's inventory once; the
shared lists survive every consumer untouched; a fresh command in the same process sees an
added tool file; two parallel searches with different roots do not mix.

The counts are the acceptance, never the clock: the tests count calls of `tool_find_roots_scan`
and of `tool_catalog`, not seconds.
"""
import contextlib
import copy
import threading

import pytest

from clacoto.tool_ import tool_find as tf
from clacoto.tool_ import tool_find_roots as tfr


@pytest.fixture(autouse=True)
def _tiny_core(tmp_path, monkeypatch):
    """Point the shared-layer root at a two-file tree: the test counts must not hide a
    multi-second AST walk of the real checkout behind every resolution."""
    core = tmp_path / 'core'
    ns = core / 'layer_'
    ns.mkdir(parents=True)
    (ns / 'layer_tool.py').write_text(
        'def layer_ping(path):\n    """Ping a layer path."""\n    return path\n',
        encoding='utf-8')
    monkeypatch.setattr(tfr, 'TOOL_CATALOG_ROOT', core)
    return core


def _make_project(root, marker):
    """A tool root with one namespaced module whose only unique word is `marker`."""
    ns = root / '.clacoto' / 'tools' / f'{marker}_'
    ns.mkdir(parents=True)
    (ns / f'{marker}_tool.py').write_text(
        f'def {marker}_do_the_thing(path):\n'
        f'    """Run the {marker} thing over a path."""\n    return path\n',
        encoding='utf-8')
    return ns


@contextlib.contextmanager
def _semantic_off(monkeypatch):
    """The embedding top-up must not wake the encoder service in a unit test."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    yield


@pytest.fixture
def counted(monkeypatch):
    """Count the real resolutions the memo is meant to absorb: scans and catalog loads."""
    state = {'scan': 0, 'catalog': [], 'roots': 0}
    orig_scan = tfr.tool_find_roots_scan
    orig_catalog = tfr.tool_catalog

    def spy_scan(base, package=''):
        state['scan'] += 1
        return orig_scan(base, package=package)

    def spy_catalog(root=None, package=''):
        state['catalog'].append((str(root), package))
        return orig_catalog(root, package=package)

    monkeypatch.setattr(tfr, 'tool_find_roots_scan', spy_scan)
    monkeypatch.setattr(tfr, 'tool_catalog', spy_catalog)
    return state


def test_flat_command_resolves_the_roots_once(tmp_path, monkeypatch, counted, capsys):
    """`cct find --flat` scans and loads each root exactly once for the whole command."""
    with _semantic_off(monkeypatch):
        tools = _make_project(tmp_path / 'proj', 'widget')
        monkeypatch.chdir(tmp_path / 'proj')
        tf.tool_find_main(['--flat', '--probe', '--root', str(tools), 'run the widget thing'])
        out = capsys.readouterr().out
    assert 'widget_do_the_thing' in out
    # every scan miss loaded the catalog once and every scan hit loaded nothing:
    # one resolution pass, no root inventoried twice
    assert len(counted['catalog']) == counted['scan'], counted
    assert len(set(counted['catalog'])) == len(counted['catalog']), counted['catalog']


def test_chain_command_resolves_the_roots_once(tmp_path, monkeypatch, counted, capsys):
    """A two-step chain shares one roots resolution and one catalog load per root."""
    with _semantic_off(monkeypatch):
        tools = _make_project(tmp_path / 'proj', 'widget')
        monkeypatch.chdir(tmp_path / 'proj')
        tf.tool_find_main(['--probe', '--root', str(tools),
                           'run the widget thing, then run the widget thing twice'])
        out = capsys.readouterr().out
    assert 'Chain of 2 steps:' in out
    assert len(counted['catalog']) == counted['scan'], counted
    assert len(set(counted['catalog'])) == len(counted['catalog']), counted['catalog']


def test_added_tool_file_is_found_by_the_next_search_in_one_process(tmp_path, monkeypatch):
    """Two searches in one process: a tool file added between them lands in the second answer."""
    tools = _make_project(tmp_path / 'proj', 'widget')
    monkeypatch.chdir(tmp_path / 'proj')
    with _semantic_off(monkeypatch):
        first = tf.tool_find('run the sprocket thing', roots=[tools])
        assert 'sprocket_do_the_thing' not in [r['name'] for r in first]
        (tools / 'sprocket_').mkdir(parents=True, exist_ok=True)
        (tools / 'sprocket_' / 'sprocket_tool.py').write_text(
            'def sprocket_do_the_thing(path):\n    """Run the sprocket thing over a path."""\n'
            '    return path\n', encoding='utf-8')
        second = tf.tool_find('run the sprocket thing', roots=[tools])
    assert 'sprocket_do_the_thing' in [r['name'] for r in second]


def test_shared_lists_stay_unchanged_by_a_search(tmp_path, monkeypatch, capsys):
    """A search never edits the shared bases, their records lists or the record dicts."""
    tools = _make_project(tmp_path / 'proj', 'widget')
    monkeypatch.chdir(tmp_path / 'proj')
    with _semantic_off(monkeypatch), tfr._tool_find_roots_scope():
        bases, _skipped = tfr.tool_find_roots(extra=[tools])
        snapshot = copy.deepcopy(bases)
        lists = [one['records'] for one in bases]
        tf.tool_find_main(['--flat', '--probe', '--root', str(tools), 'run the widget thing'])
        again, _again_skipped = tfr.tool_find_roots(extra=[tools])
        assert again is bases                    # the command shares one resolved list
        capsys.readouterr()
    for live, was, one_list in zip(bases, snapshot, lists):
        assert set(live) == set(was)
        assert live['base'] == was['base'] and live['tag'] == was['tag']
        assert live['default'] == was['default']
        assert live['records'] is one_list       # the lists were not replaced either
        assert live['records'] == was['records']
        assert live['layer'] == was['layer']


def test_parallel_searches_with_different_roots_do_not_mix(tmp_path, monkeypatch):
    """Two threads searching different projects get their own tools, not the other's."""
    left = _make_project(tmp_path / 'left', 'widget')
    right = _make_project(tmp_path / 'right', 'sprocket')
    monkeypatch.chdir(tmp_path)
    with _semantic_off(monkeypatch):
        results = {}
        barrier = threading.Barrier(2)

        def ask(key, tools, marker):
            barrier.wait()                   # overlap the two searches
            found = tf.tool_find(f'run the {marker} thing over a path', roots=[tools], limit=8)
            results[key] = [r['name'] for r in found]

        threads = [threading.Thread(target=ask, args=('left', left, 'widget')),
                   threading.Thread(target=ask, args=('right', right, 'sprocket'))]
        for one in threads:
            one.start()
        for one in threads:
            one.join()
    assert 'widget_do_the_thing' in results['left']
    assert 'sprocket_do_the_thing' not in results['left']
    assert 'sprocket_do_the_thing' in results['right']
    assert 'widget_do_the_thing' not in results['right']


def test_memo_key_follows_arguments_cwd_and_env(tmp_path, monkeypatch):
    """The same scope re-resolves when the roots, the folder or TOOL_FIND_ROOTS moved."""
    tools = _make_project(tmp_path / 'a' / '.clacoto' / 'tools', 'widget')
    other = _make_project(tmp_path / 'b' / '.clacoto' / 'tools', 'sprocket')
    with tfr._tool_find_roots_scope():
        first, _ = tfr.tool_find_roots(extra=[tools])
        same, _ = tfr.tool_find_roots(extra=[tools])
        assert same is first
        changed, _ = tfr.tool_find_roots(extra=[other])
        assert changed is not first
        monkeypatch.setenv(tfr.TOOL_FIND_ROOTS_ENV, str(other))
        from_env, _ = tfr.tool_find_roots(extra=[tools])
        assert from_env is not first
        monkeypatch.delenv(tfr.TOOL_FIND_ROOTS_ENV)
        plain_a, _ = tfr.tool_find_roots()
        monkeypatch.chdir(tmp_path / 'b')
        plain_b, _ = tfr.tool_find_roots()
        assert plain_b is not plain_a
