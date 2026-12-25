"""Tests of `tool_find_affinity`: imports and journal over a fake tree, without the real journal."""
import textwrap
from pathlib import Path

from clacoto.tool_.tool_find_affinity import (TOOL_FIND_AFFINITY_MAX, TOOL_FIND_AFFINITY_WINDOW_S, _imports,
                                      _wraps, tool_find_affinity, tool_find_affinity_namespace,
                                      tool_find_affinity_pair, tool_find_wraps)


def test_imports_link_namespaces(tmp_path):
    table = tool_find_affinity([_tree(tmp_path)], journal=[])
    assert table['imports'][frozenset(('adb_', 'image_'))] == 2
    assert tool_find_affinity_pair('adb_', 'image_', table) > 0
    assert tool_find_affinity_pair('adb_', 'jira_', table) == 0      # the standard library is not a tie


def test_own_namespace_is_max(tmp_path):
    table = tool_find_affinity([_tree(tmp_path)], journal=[])
    assert tool_find_affinity_pair('jira_', 'jira_', table) == TOOL_FIND_AFFINITY_MAX


def test_journal_moves_within_window_and_session(tmp_path):
    run = lambda t, name, s='s1': {'kind': 'run', 't': t, 'name': name, 'session': s}
    events = [run(0, 'clacoto_tools.jira_.jira_x'), run(10, 'clacoto_tools.http_.http_y'),          # the jira_→http_ move
              run(10 + TOOL_FIND_AFFINITY_WINDOW_S + 1, 'clacoto_tools.jira_.jira_x'),  # outside the window — does not count
              run(5, 'clacoto_tools.adb_.adb_shot', 's2'),                             # another session — not a neighbour
              run(20, 'src.deploy', 's1'), {'kind': 'find', 't': 30}]    # neither an area nor a run
    table = tool_find_affinity([_tree(tmp_path)], journal=events)
    assert table['journal'] == {frozenset(('jira_', 'http_')): 1}
    assert tool_find_affinity_pair('jira_', 'http_', table) > 0


def test_saturation_caps_at_max(tmp_path):
    events = [{'kind': 'run', 't': i, 'name': ('clacoto_tools.jira_.a' if i % 2 else 'clacoto_tools.http_.b'), 'session': 's'}
              for i in range(40)]
    table = tool_find_affinity([_tree(tmp_path)], journal=events)
    assert tool_find_affinity_pair('jira_', 'http_', table) == TOOL_FIND_AFFINITY_MAX


def test_namespace_of_record_and_module():
    assert tool_find_affinity_namespace({'where': 'adb_/adb_input.py'}) == 'adb_'
    assert tool_find_affinity_namespace('logs_.logs_x') == 'logs_'


def test_wraps_maps_project_imports_to_wrapper_modules(tmp_path):
    """A wrapper — an import from beyond the root; importing your own namespace does not count as a wrapper."""
    src = tmp_path / 'proj' / 'src'
    _write(src / 'logs_/logs_.py', 'from opensearch_.opensearch_ import opensearch_count\n'
                                   'from opensearch_ import opensearch_\n')
    _write(src / 'logs_/logs_auth.py', 'from logs_.logs_ import logs_login\nimport os.path\n')
    _wraps.cache_clear()

    found = tool_find_wraps([src])

    assert found[('opensearch_/opensearch_.py', 'opensearch_count')] == 'logs_/logs_.py'
    assert found[('opensearch_/opensearch_.py', '*')] == 'logs_/logs_.py'    # the whole module
    assert ('logs_/logs_.py', 'logs_login') not in found                     # own — not outward


def test_pip_owner_maps_every_layout(tmp_path):
    """Without clacoto_path the package area comes from the path shape itself."""
    from clacoto.tool_.tool_find_affinity import _pip_owner
    assert _pip_owner(tmp_path, tmp_path / 'src' / 'clacoto' / 'mysql_' / 'mysql_query.py') == 'mysql_'
    assert _pip_owner(tmp_path, tmp_path / 'tools' / 'data' / 'mysql_' / 'mysql_query.py') == 'mysql_'
    assert _pip_owner(tmp_path, tmp_path / 'src' / 'clacoto' / 'hook_' / 'claude_hook' / 'claude_hook.py') == 'claude_hook'
    assert _pip_owner(tmp_path, tmp_path / 'db_' / 'db_query.py') == 'db_'


def test_pip_layer_dirs_of_a_src_checkout(tmp_path):
    """A checkout root lists the src/clacoto packages, the hook folders and the scripts packages."""
    from clacoto.tool_.tool_find_affinity import _pip_layer_dirs
    for path in ('src/clacoto/mysql_', 'src/clacoto/hook_/claude_hook', 'scripts/claude_plugin', 'docs'):
        (tmp_path / path).mkdir(parents=True)
    names = [p.name for p in _pip_layer_dirs(tmp_path)]
    assert names == ['claude_hook', 'claude_plugin', 'docs', 'hook_', 'mysql_']


def test_imports_disk_copy_rebuilds_when_a_file_changes(tmp_path, monkeypatch):
    """The stored imports counter answers until a source file changes, then the walk runs again."""
    monkeypatch.setenv('TOOL_CATALOG_CACHE_DIR', str(tmp_path / 'cache'))
    monkeypatch.delenv('TOOL_CATALOG_CACHE', raising=False)
    monkeypatch.delenv('PYTEST_CURRENT_TEST', raising=False)
    import clacoto.tool_.tool_find_affinity as affinity_module

    tree = _tree(tmp_path)
    walks = []
    original = affinity_module._imports_walk

    def counting(bases, known):
        walks.append(1)
        return original(bases, known)

    monkeypatch.setattr(affinity_module, '_imports_walk', counting)
    first = _imports((str(tree),))
    affinity_module._imports.cache_clear()
    assert _imports((str(tree),)) == first and len(walks) == 1      # the disk copy, no walk
    (tree / 'image_' / 'image_diff.py').write_text(
        'import adb_.adb_shot\ndef image_diff(): pass\n', encoding='utf-8')
    affinity_module._imports.cache_clear()
    assert _imports((str(tree),))[frozenset(('image_', 'adb_'))] == first[frozenset(('image_', 'adb_'))] + 1 and len(walks) == 2


# ── stand-ins ──


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(body), encoding='utf-8')


def _tree(tmp_path):
    base = tmp_path / 'layer'
    _write(base / 'adb_/adb_shot.py', 'from image_.image_diff import image_diff\nimport image_.image_x\n')
    _write(base / 'image_/image_diff.py', 'def image_diff(): pass\n')
    _write(base / 'jira_/jira_x.py', 'import json\n')
    _imports.cache_clear()
    return base
