"""Checks for `code_deps_tests`: the selection on synthetic repos, and the full-run triggers.

The safety contract in fixtures: a leaf change selects only its own tests, a hub change
selects its dependents' tests, a conftest change (direct or through the graph) forces the
full suite — and so do pytest config, dependencies, the isolation plugin, and a hub over
the threshold. Data files seed their readers; deleted modules seed the files that name
them. Git-backed fixtures pass the identity through the environment, never `git config`.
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
