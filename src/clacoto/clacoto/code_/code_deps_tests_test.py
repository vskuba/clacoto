"""Checks for `code_deps_tests`: the selection on synthetic repos, and the full-run triggers.

The safety contract in fixtures: a leaf change selects only its own tests, a hub change
selects its dependents' tests, a conftest change (direct or through the graph) forces the
full suite — and so do pytest config, dependencies, the isolation plugin, and a hub over
the threshold. Data files seed their readers; deleted modules seed the files that name
them. A hub edit proven additive against its git pre-image (only new names, nothing
running) selects the hub's own tests, its direct importers' and the files naming the
added symbols; a modified or removed definition, a new import, a statement that calls
code, or a conftest behind the hub keeps the full run. Untracked machine-local artifacts
(card memories, `.claude`, caches, pickles) are not a change; a committed one still is.
Git-backed fixtures pass the identity through the environment, never `git config`.
"""
import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest

from clacoto.clacoto.code_ import code_deps_tests as ct

_IDENTITY = {'GIT_AUTHOR_NAME': 'test', 'GIT_AUTHOR_EMAIL': 'test@example.invalid',
             'GIT_COMMITTER_NAME': 'test', 'GIT_COMMITTER_EMAIL': 'test@example.invalid'}


def test_leaf_change_selects_only_its_tests(tmp_path):
    """The safety contract, leaf half: nothing beyond the changed module's own tests."""
    _tree(tmp_path)
    _file(tmp_path, 'src/clacoto/leaf_/leaf_mod.py',
          'from clacoto.base_.base_mod import base_one\n')
    _file(tmp_path, 'src/clacoto/leaf_/leaf_mod_test.py',
          'from clacoto.leaf_.leaf_mod import leaf_one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/leaf_/leaf_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert res['tests'] == ['src/clacoto/leaf_/leaf_mod_test.py']
    assert 'changed module clacoto.leaf_.leaf_mod' in res['why'][res['tests'][0]]


def test_hub_change_selects_its_dependents_tests(tmp_path):
    """The safety contract, hub half: the dependents' tests come, the unrelated stay out."""
    _tree(tmp_path)
    for name in ('a_', 'b_'):
        _file(tmp_path, f'src/clacoto/{name}/{name}mod.py',
              'from clacoto.hub_.hub_mod import hub_one\n')
        _file(tmp_path, f'src/clacoto/{name}/{name}mod_test.py',
              f'from clacoto.{name}.{name}mod import one\n')
    _file(tmp_path, 'src/clacoto/hub_/hub_mod_test.py',
          'from clacoto.hub_.hub_mod import hub_one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/hub_/hub_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert set(res['tests']) == {'src/clacoto/hub_/hub_mod_test.py',
                                 'src/clacoto/a_/a_mod_test.py',
                                 'src/clacoto/b_/b_mod_test.py'}


def test_transitive_dependents_are_selected(tmp_path):
    """A change at the bottom of a chain climbs every reverse edge to the top."""
    _tree(tmp_path)
    _file(tmp_path, 'src/clacoto/a_/a_mod.py', 'from clacoto.b_.b_mod import b_one\n')
    _file(tmp_path, 'src/clacoto/b_/b_mod.py', 'from clacoto.c_.c_mod import c_one\n')
    _file(tmp_path, 'src/clacoto/c_/c_mod.py', 'def c_one():\n    return 1\n')
    for name in ('a_', 'b_', 'c_'):
        _file(tmp_path, f'src/clacoto/{name}/{name}mod_test.py',
              f'from clacoto.{name}.{name}mod import one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/c_/c_mod.py'])

    assert set(res['tests']) == {'src/clacoto/a_/a_mod_test.py',
                                 'src/clacoto/b_/b_mod_test.py',
                                 'src/clacoto/c_/c_mod_test.py'}
    chain = res['chains']['src/clacoto/a_/a_mod_test.py']
    assert chain[0] == 'clacoto.c_.c_mod' and chain[-1] == 'clacoto.a_.a_mod_test'


def test_conftest_change_forces_full(tmp_path):
    """The safety contract, conftest half: fixtures apply to every test — full run, with a why."""
    _tree(tmp_path)
    _file(tmp_path, 'conftest.py', 'import pytest\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['conftest.py'])

    assert res['full'] and res['mode'] == ct.CODE_DEPS_TESTS_FULL
    assert res['tests'] == []
    assert any('conftest' in one for one in res['reasons'])


def test_conftest_reached_through_the_graph_forces_full(tmp_path):
    """A module the conftest imports is a whole-suite change too: every test loads the fixture."""
    _tree(tmp_path)
    _file(tmp_path, 'conftest.py', 'from clacoto.base_.base_mod import base_one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/base_/base_mod.py'])

    assert res['full']
    assert any('affected through real imports' in one for one in res['reasons'])


def test_conftest_soft_reference_does_not_force_full(tmp_path):
    """A cache-reset name in the conftest is not an import: the selection stays piecewise."""
    _tree(tmp_path)
    _file(tmp_path, 'conftest.py', "CACHES = ('clacoto.base_.base_mod',)\n")

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/base_/base_mod.py'])

    assert not res['full']
    assert res['tests'] == ['src/clacoto/base_/base_mod_test.py']


@pytest.mark.parametrize('spot', ['pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini',
                                  'requirements.txt', 'requirements-dev.txt'])
def test_config_and_dependency_changes_force_full(tmp_path, spot):
    """pytest config and dependency lists can redirect every test — the whole suite runs."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path, changed=[spot])

    assert res['full']
    assert any(spot in one for one in res['reasons'])


def test_isolation_plugin_change_forces_full(tmp_path):
    """The shared isolation plugin stands under every test of the layer."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path,
                                    changed=['src/clacoto/tests_/tests_isolation.py'])

    assert res['full']
    assert any('isolation' in one for one in res['reasons'])


def test_hub_over_the_threshold_forces_full(tmp_path):
    """A module most of the tree stands on: piecewise selection is the suite — full, with the count."""
    _tree(tmp_path, unrelated=1)
    for name in ('a_', 'b_', 'c_'):
        _file(tmp_path, f'src/clacoto/{name}/{name}mod.py',
              'from clacoto.hub_.hub_mod import hub_one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/hub_/hub_mod.py'])

    assert res['full']
    assert any('hub module clacoto.hub_.hub_mod' in one
               and '3 reverse-dependent modules of 7' in one for one in res['reasons'])


def test_additive_hub_change_selects_importers_instead_of_full(tmp_path):
    """A hub edit that only adds names runs the hub's and its importers' tests, not the suite."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text(hub.read_text(encoding='utf-8')
                   + "\ndef hub_two():\n    return 2\n\nHUB_NEW = 'fresh'\n", encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert not res['full'] and res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert set(res['tests']) == {'src/clacoto/hub_/hub_mod_test.py',
                                 'src/clacoto/a_/a_mod_test.py',
                                 'src/clacoto/b_/b_mod_test.py',
                                 'src/clacoto/c_/c_mod_test.py'}
    assert any('additive change to hub clacoto.hub_.hub_mod' in res['why'][one]
               for one in res['tests'])


def test_additive_hub_preimage_is_the_base_ref(tmp_path):
    """The same additive edit measured against `base=` (a land replay) narrows as well."""
    hub = _hub_over_threshold(tmp_path)
    _git(tmp_path, 'checkout', '-qb', 'feature')
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_NEW = 'fresh'\n", encoding='utf-8')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'additive hub constant')

    res = ct.code_deps_tests_select(tmp_path, base='master')

    assert not res['full']
    assert set(res['tests']) == {'src/clacoto/hub_/hub_mod_test.py',
                                 'src/clacoto/a_/a_mod_test.py',
                                 'src/clacoto/b_/b_mod_test.py',
                                 'src/clacoto/c_/c_mod_test.py'}


def test_additive_hub_names_reach_the_files_that_use_them(tmp_path):
    """A file that spells the added symbol in a string (no import) is picked by the name scan."""
    hub = _hub_over_threshold(tmp_path, extra={
        'src/clacoto/nam_/nam_mod.py': "REF = 'clacoto.hub_.hub_mod.HUB_NEW'\n",
        'src/clacoto/nam_/nam_mod_test.py': 'from clacoto.nam_.nam_mod import REF\n'})
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_NEW = 'fresh'\n", encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert not res['full']
    assert 'src/clacoto/nam_/nam_mod_test.py' in res['tests']
    assert 'names the added HUB_NEW' in res['why']['src/clacoto/nam_/nam_mod_test.py']


def test_hub_prose_only_edit_narrows_to_importers(tmp_path):
    """Comments and the module docstring bind nothing: the hub edit is additive, no new names."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text('# a note about the hub\n' + hub.read_text(encoding='utf-8'), encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert not res['full'] and len(res['tests']) == 4


def test_hub_modified_definition_still_forces_full(tmp_path):
    """A new statement that rebinds an existing name is a modification: the suite runs."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text(hub.read_text(encoding='utf-8') + 'def hub_one():\n    return 3\n',
                   encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('hub module clacoto.hub_.hub_mod' in one for one in res['reasons'])


def test_hub_removed_definition_still_forces_full(tmp_path):
    """A gone constant changes every consumer: the suite runs."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text('HUB_CONST = 1\n', encoding='utf-8')      # hub_one removed, a constant added

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('hub module clacoto.hub_.hub_mod' in one for one in res['reasons'])


def test_additive_hub_with_running_statement_forces_full(tmp_path):
    """A constant built by a call runs code at import of 295 dependents — not additive."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_TWO = len('abc')\n", encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('hub module clacoto.hub_.hub_mod' in one for one in res['reasons'])


def test_additive_hub_with_new_import_forces_full(tmp_path):
    """A new top-level import executes a module at every hub load — not proven additive."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text(hub.read_text(encoding='utf-8') + 'import json\n\nHUB_TWO = 2\n',
                   encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']


def test_additive_hub_behind_a_conftest_import_forces_full(tmp_path):
    """The conftest imports the hub: its fixtures load for every test whatever the hub adds."""
    hub = _hub_over_threshold(tmp_path, extra={'conftest.py':
                                               'from clacoto.hub_.hub_mod import hub_one\n'})
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_NEW = 'fresh'\n", encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('conftest' in one and 'imports the hub' in one for one in res['reasons'])


def test_additive_hub_merges_with_other_seeds(tmp_path):
    """The narrowed hub joins the ordinary selection of the other changed files, not replaces it."""
    hub = _hub_over_threshold(tmp_path)
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_NEW = 'fresh'\n", encoding='utf-8')
    leaf = tmp_path / 'src' / 'clacoto' / 'leaf_' / 'leaf_mod.py'
    leaf.write_text(leaf.read_text(encoding='utf-8') + 'LEAF_TWO = 2\n', encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert not res['full']
    assert set(res['tests']) == {'src/clacoto/hub_/hub_mod_test.py',
                                 'src/clacoto/a_/a_mod_test.py',
                                 'src/clacoto/b_/b_mod_test.py',
                                 'src/clacoto/c_/c_mod_test.py',
                                 'src/clacoto/leaf_/leaf_mod_test.py'}


def test_hub_change_reading_changed_data_stays_full(tmp_path):
    """An additive hub edit next to a change of the data file the hub itself reads: data decides."""
    hub = _hub_over_threshold(tmp_path, extra={
        'src/clacoto/hub_/hub_mod.py': "LEX = 'hub_/lexicon.txt'\n"
                                       'def hub_one():\n    return 1\n',
        'src/clacoto/hub_/lexicon.txt': 'word\n'})
    hub.write_text(hub.read_text(encoding='utf-8') + "HUB_NEW = 'fresh'\n", encoding='utf-8')
    (tmp_path / 'src' / 'clacoto' / 'hub_' / 'lexicon.txt').write_text('word\nnew\n',
                                                                       encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('hub module' in one for one in res['reasons'])


def test_data_file_change_selects_its_readers_and_their_dependents(tmp_path):
    """A lexicon is read by a module: the reader's tests and its dependents' tests come."""
    _tree(tmp_path)
    _file(tmp_path, 'src/clacoto/lex_/lex_read.py',
          "from pathlib import Path\nLEX = Path(__file__).with_name('lexicon.txt')\n")
    _file(tmp_path, 'src/clacoto/lex_/lexicon.txt', 'word\n')
    _file(tmp_path, 'src/clacoto/lex_/lex_read_test.py',
          'from clacoto.lex_.lex_read import LEX\n')
    _file(tmp_path, 'src/clacoto/dep_/dep_mod.py',
          'from clacoto.lex_.lex_read import LEX\n')
    _file(tmp_path, 'src/clacoto/dep_/dep_mod_test.py',
          'from clacoto.dep_.dep_mod import one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/lex_/lexicon.txt'])

    assert set(res['tests']) == {'src/clacoto/lex_/lex_read_test.py',
                                 'src/clacoto/dep_/dep_mod_test.py'}
    assert any('reads changed data' in one for one in res['why'].values())


def test_data_named_by_a_path_constant_is_found(tmp_path):
    """A constant carrying a path suffix names the data file as well as a bare basename."""
    _tree(tmp_path)
    _file(tmp_path, 'src/clacoto/lex_/lex_read.py', "DATA = 'data/lexicon.txt'\n")
    _file(tmp_path, 'src/clacoto/lex_/lex_read_test.py',
          'from clacoto.lex_.lex_read import DATA\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['data/lexicon.txt'])

    assert res['tests'] == ['src/clacoto/lex_/lex_read_test.py']


def test_every_reference_shape_selects(tmp_path):
    """Module, lazy, importlib, const, short-alias and relative references are all edges."""
    _tree(tmp_path, unrelated=8)
    _file(tmp_path, 'src/clacoto/ref_/ref_module.py',
          'from clacoto.target_.target_mod import t_one\n')
    _file(tmp_path, 'src/clacoto/ref_/ref_lazy.py',
          'def go():\n    from clacoto.target_.target_mod import t_one\n')
    _file(tmp_path, 'src/clacoto/ref_/ref_string.py',
          "import importlib\nimportlib.import_module('clacoto.target_.target_mod')\n")
    _file(tmp_path, 'src/clacoto/ref_/ref_const.py', "TARGET = 'clacoto.target_.target_mod'\n")
    _file(tmp_path, 'src/clacoto/ref_/ref_short.py', 'from target_ import target_mod\n')
    _file(tmp_path, 'src/clacoto/target_/target_sibling.py',
          'from . import target_mod\n')
    _file(tmp_path, 'src/clacoto/target_/target_mod_test.py',
          'from clacoto.target_.target_mod import t_one\n')
    for path in Path(tmp_path / 'src' / 'clacoto').rglob('*.py'):
        if not path.stem.endswith('_test') and path.stem != 'target_mod':
            _file(tmp_path, str(path.relative_to(tmp_path)).replace('.py', '_test.py'),
                  f'from clacoto.{path.parent.name}.{path.stem} import one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/target_/target_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert len(res['tests']) == 7      # six referrers' tests plus the target's own


def test_deleted_module_selects_the_files_that_name_it(tmp_path):
    """A removed module breaks its referrers: their tests run, and its own if it remains."""
    _tree(tmp_path)
    _file(tmp_path, 'src/clacoto/ref_/ref_mod.py',
          'from clacoto.gone_.gone_mod import g_one\n')
    _file(tmp_path, 'src/clacoto/ref_/ref_mod_test.py',
          'from clacoto.ref_.ref_mod import one\n')
    _file(tmp_path, 'src/clacoto/gone_/gone_mod_test.py', 'def test_gone():\n    assert True\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/gone_/gone_mod.py'])

    assert set(res['tests']) == {'src/clacoto/ref_/ref_mod_test.py',
                                 'src/clacoto/gone_/gone_mod_test.py'}


def test_changed_test_file_selects_itself(tmp_path):
    """A test is a graph node: its own change needs no module to carry it."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path,
                                    changed=['src/clacoto/base_/base_mod_test.py'])

    assert res['tests'] == ['src/clacoto/base_/base_mod_test.py']
    assert res['why'][res['tests'][0]] == 'changed test file'


def test_docs_only_change_selects_nothing(tmp_path):
    """Prose breaks no import: a docs-only change runs no tests."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path, changed=['docs/readme.md'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_NONE
    assert res['tests'] == [] and not res['full']


def test_unmapped_file_forces_full(tmp_path):
    """A change no module names and no prose covers is not proven safe — the suite runs."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path, changed=['scripts/run.sh'])

    assert res['full']
    assert any('maps to no module' in one for one in res['reasons'])


def test_machine_local_artifacts_do_not_force_full(tmp_path):
    """Card memories and agent artifacts of a worktree are not a change: no FULL, no seeds."""
    _tree(tmp_path)
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    for spot in ('.clacoto/memory/11fe12.json', '.claude/settings.json', '.claude/x/y.md',
                 '.pytest_cache/v/cache/lastfailed', 'build/cache.pickle', '.clacoto/dsh.json'):
        _file(tmp_path, spot, '{"draft": true}\n')
    _file(tmp_path, 'src/clacoto/leaf_/leaf_mod.py',
          'from clacoto.base_.base_mod import base_one\ndef leaf_one():\n    return 2\n')

    res = ct.code_deps_tests_select(tmp_path)

    assert not res['full'] and res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert res['tests'] == ['src/clacoto/leaf_/leaf_mod_test.py']
    assert not any('memory' in one or '.claude' in one for one in res['changed'])
    # an explicit list is filtered the same way: the replay over history sees no artifacts
    alone = ct.code_deps_tests_select(tmp_path, changed=['.clacoto/memory/11fe12.json',
                                                         '.claude/settings.json'])
    assert alone['mode'] == ct.CODE_DEPS_TESTS_NONE and not alone['full']
    assert alone['changed'] == []


def test_committed_memory_record_still_counts(tmp_path):
    """The exclusion is for UNTRACKED artifacts: a committed record is a real data change."""
    _tree(tmp_path)
    _file(tmp_path, '.clacoto/memory/trusted.json', '{"answer": 1}\n')
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    (tmp_path / '.clacoto' / 'memory' / 'trusted.json').write_text('{"answer": 2}\n',
                                                                   encoding='utf-8')

    res = ct.code_deps_tests_select(tmp_path)

    assert res['full']
    assert any('trusted.json' in one and 'maps to no module' in one for one in res['reasons'])


def test_working_tree_changes_are_seen(tmp_path):
    """Unstaged edits and untracked files are part of the change, not only commits."""
    _tree(tmp_path)
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    spot = tmp_path / 'src' / 'clacoto' / 'base_' / 'base_mod.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '# touched\n', encoding='utf-8')
    _file(tmp_path, 'src/clacoto/new_/new_mod.py', 'def one():\n    return 1\n')
    _file(tmp_path, 'src/clacoto/new_/new_mod_test.py',
          'from clacoto.new_.new_mod import one\n')

    res = ct.code_deps_tests_select(tmp_path)

    assert set(res['tests']) == {'src/clacoto/base_/base_mod_test.py',
                                 'src/clacoto/new_/new_mod_test.py'}


def test_base_ref_diff_is_seen(tmp_path):
    """`--base` reads the commits ahead of the ref, plus the working tree."""
    _tree(tmp_path)
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    _git(tmp_path, 'checkout', '-qb', 'feature')
    spot = tmp_path / 'src' / 'clacoto' / 'leaf_' / 'leaf_mod.py'
    spot.write_text('def leaf_one():\n    return 2\n', encoding='utf-8')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'leaf change')

    res = ct.code_deps_tests_select(tmp_path, base='master')

    assert res['tests'] == ['src/clacoto/leaf_/leaf_mod_test.py']


def test_main_prints_reasons_explain_and_json(tmp_path, capsys):
    """The CLI: a reason per test, the chain under --explain, a machine-readable --json."""
    _tree(tmp_path)
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    spot = tmp_path / 'src' / 'clacoto' / 'base_' / 'base_mod.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '# touched\n', encoding='utf-8')

    assert ct._main([str(tmp_path), '--explain']) == 0
    out = capsys.readouterr().out
    assert 'base_mod_test.py' in out and 'changed module' in out and 'via' in out

    assert ct._main([str(tmp_path), '--json']) == 0
    res = json.loads(capsys.readouterr().out)
    assert res['tests'] == ['src/clacoto/base_/base_mod_test.py']


def test_main_full_run_prints_the_why(tmp_path, capsys):
    """A full-run decision is printed with its reasons, not silently."""
    _tree(tmp_path)
    _git_init(tmp_path)
    _file(tmp_path, 'conftest.py', 'import pytest\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    (tmp_path / 'conftest.py').write_text('import pytest\n# touched\n', encoding='utf-8')

    assert ct._main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert 'FULL RUN' in out and 'conftest' in out


# The monorepo's two-package scoping: a tools change never runs a core test, a root shared
# file runs both suites, and a tree without the member keeps the split-repo answer 'core'.

def test_tools_change_never_selects_core_tests(tmp_path):
    """The scoping rule: a tools edit runs the member's tests alone — a core reader stays out."""
    _tree(tmp_path)
    _member(tmp_path)
    # The core is allowed to read the tools; that reading does not make a tools change a
    # core event — the walk-back ends at the member border.
    _file(tmp_path, 'src/clacoto/reader_/reader_mod.py',
          'from clacoto_tools.t_.t_mod import t_one\n')
    _file(tmp_path, 'src/clacoto/reader_/reader_mod_test.py',
          'from clacoto.reader_.reader_mod import one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['clacoto-tools/clacoto_tools/t_/t_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert res['scope'] == 'tools'
    assert res['tests'] == ['clacoto-tools/clacoto_tools/t_/t_mod_test.py']


def test_core_change_never_selects_tools_tests(tmp_path):
    """The other half of the rule: a core edit runs core tests, even where it reads the tools."""
    _tree(tmp_path)
    _member(tmp_path)
    _file(tmp_path, 'src/clacoto/reader_/reader_mod.py',
          'from clacoto_tools.t_.t_mod import t_one\n\n\ndef one():\n    return t_one\n')
    _file(tmp_path, 'src/clacoto/reader_/reader_mod_test.py',
          'from clacoto.reader_.reader_mod import one\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/reader_/reader_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert res['scope'] == 'core'
    assert res['tests'] == ['src/clacoto/reader_/reader_mod_test.py']


def test_root_shared_file_full_runs_both_suites(tmp_path):
    """A single file at the checkout root belongs to both packages: the full run is 'both'."""
    _tree(tmp_path)
    _member(tmp_path)

    for rel in ('conftest.py', 'pyproject.toml', 'uv.lock'):
        res = ct.code_deps_tests_select(tmp_path, changed=[rel])
        assert res['mode'] == ct.CODE_DEPS_TESTS_FULL, rel
        assert res['scope'] == 'both', rel


def test_member_config_full_runs_the_tools_suite_only(tmp_path):
    """The member's conftest and config belong to the tools alone."""
    _tree(tmp_path)
    _member(tmp_path)
    _file(tmp_path, 'clacoto-tools/conftest.py', 'import pytest\n')

    res = ct.code_deps_tests_select(tmp_path, changed=['clacoto-tools/conftest.py'])
    assert res['mode'] == ct.CODE_DEPS_TESTS_FULL and res['scope'] == 'tools'

    res = ct.code_deps_tests_select(tmp_path, changed=['clacoto-tools/pyproject.toml'])
    assert res['mode'] == ct.CODE_DEPS_TESTS_FULL and res['scope'] == 'tools'


def test_tools_unmapped_data_full_runs_the_tools_suite_only(tmp_path):
    """Data that maps to no module forces the full run — inside the tools, not everywhere."""
    _tree(tmp_path)
    _member(tmp_path)

    res = ct.code_deps_tests_select(tmp_path, changed=['clacoto-tools/clacoto_tools/t_/x.json'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_FULL and res['scope'] == 'tools'


def test_mixed_change_selects_both_suites(tmp_path):
    """Core and tools edited in one change: each suite runs its own selected files."""
    _tree(tmp_path)
    _member(tmp_path)

    res = ct.code_deps_tests_select(
        tmp_path, changed=['src/clacoto/leaf_/leaf_mod.py',
                           'clacoto-tools/clacoto_tools/t_/t_mod.py'])

    assert res['mode'] == ct.CODE_DEPS_TESTS_SELECTED
    assert res['scope'] == 'both'
    assert set(res['tests']) == {'src/clacoto/leaf_/leaf_mod_test.py',
                                 'clacoto-tools/clacoto_tools/t_/t_mod_test.py'}


def test_split_repo_tree_answers_core(tmp_path):
    """Without the member dir the tree is one package: the scope stays 'core' everywhere."""
    _tree(tmp_path)

    res = ct.code_deps_tests_select(tmp_path, changed=['src/clacoto/leaf_/leaf_mod.py'])
    assert res['scope'] == 'core'

    res = ct.code_deps_tests_select(tmp_path, changed=['conftest.py'])
    assert res['mode'] == ct.CODE_DEPS_TESTS_FULL and res['scope'] == 'core'


def _hub_over_threshold(tmp_path, extra=None) -> Path:
    """A committed repo whose hub crosses the share: 3 importers of 6 modules (> 40%).

    The git base is what the additive-hub check compares against; `extra` adds (or
    overwrites) files BEFORE that base commit, so they are unchanged-but-present parts
    of the scene. Returns the hub module path, ready for an edit.
    """
    _tree(tmp_path, unrelated=0)
    for name in ('a_', 'b_', 'c_'):
        _file(tmp_path, f'src/clacoto/{name}/{name}mod.py',
              'from clacoto.hub_.hub_mod import hub_one\n')
        _file(tmp_path, f'src/clacoto/{name}/{name}mod_test.py',
              f'from clacoto.{name}.{name}mod import one\n')
    _file(tmp_path, 'src/clacoto/hub_/hub_mod_test.py',
          'from clacoto.hub_.hub_mod import hub_one\n')
    for spot, code in (extra or {}).items():
        _file(tmp_path, spot, code)
    _git_init(tmp_path)
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'base')
    return tmp_path / 'src' / 'clacoto' / 'hub_' / 'hub_mod.py'


def _tree(root, unrelated=4) -> None:
    """The base fixture: a hub, a leaf, a base, and unrelated modules — each with its test.

    Four unrelated modules keep the hub's two dependents under the 40% threshold
    (2 of 7 modules); a test that wants the threshold passed shrinks the tree.
    """
    _file(root, 'src/clacoto/hub_/hub_mod.py', 'def hub_one():\n    return 1\n')
    _file(root, 'src/clacoto/base_/base_mod.py', 'def base_one():\n    return 1\n')
    _file(root, 'src/clacoto/base_/base_mod_test.py',
          'from clacoto.base_.base_mod import base_one\n')
    _file(root, 'src/clacoto/leaf_/leaf_mod.py', 'def leaf_one():\n    return 1\n')
    _file(root, 'src/clacoto/leaf_/leaf_mod_test.py',
          'from clacoto.leaf_.leaf_mod import leaf_one\n')
    for index in range(unrelated):
        _file(root, f'src/clacoto/u{index}/u{index}_mod.py', 'def one():\n    return 1\n')
        _file(root, f'src/clacoto/u{index}/u{index}_mod_test.py',
              f'from clacoto.u{index}.u{index}_mod import one\n')


def _file(root, name: str, code: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(textwrap.dedent(code).lstrip('\n'), encoding='utf-8')


def _git_init(root: Path) -> None:
    """A throwaway repository; the identity rides in the environment, never in git config."""
    _git(root, 'init', '-q', '-b', 'master')


def _git(root: Path, *args: str) -> None:
    subprocess.run(['git', '-c', 'commit.gpgsign=false', '-C', str(root), *args],
                   capture_output=True, text=True, check=True,
                   env={**os.environ, **_IDENTITY})


def _member(root) -> None:
    """The workspace member beside the core tree: its own package, its own tests."""
    _file(root, 'clacoto-tools/clacoto_tools/t_/t_mod.py', 'def t_one():\n    return 1\n')
    _file(root, 'clacoto-tools/clacoto_tools/t_/t_mod_test.py',
          'from clacoto_tools.t_.t_mod import t_one\n')
    _file(root, 'clacoto-tools/clacoto_tools/u_/u_mod.py', 'def u_one():\n    return 1\n')
    _file(root, 'clacoto-tools/clacoto_tools/u_/u_mod_test.py',
          'from clacoto_tools.u_.u_mod import u_one\n')
