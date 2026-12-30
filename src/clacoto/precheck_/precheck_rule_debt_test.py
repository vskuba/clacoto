"""Tests for the `debt` precheck rule — offline.

Search: debt precheck rule tests.
Documentation: deploy_precheck
"""

import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import clacoto.deploy_.deploy_precheck as pc
from clacoto.deploy_.deploy_precheck import (DEPLOY_PRECHECK_LOOK, DEPLOY_PRECHECK_STOP,
                                     deploy_precheck, deploy_precheck_format,
                                     deploy_precheck_stopped, deploy_precheck_main)
from clacoto.deploy_.deploy_report import DEPLOY_PRECHECK_ORDER
from clacoto.precheck_ import precheck_base
from clacoto.precheck_.precheck_rules import PRECHECK_RULES
from clacoto.precheck_.precheck_base_test import _git
from clacoto.precheck_.precheck_rule_debt import precheck_rule_debt
from clacoto.precheck_ import precheck_rule_debt as debt_mod
from clacoto.precheck_.precheck_rule_debt import _debt_cache_file

def test_debt_grown_holds_the_deploy(tmp_path, monkeypatch):
    """The ratchet's reason to exist: one more function without a Search line than the
    base had — `search_line` grew, and the deploy stops naming the rule and the offender."""
    _debt_repo(tmp_path)
    spot = tmp_path / 'src' / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '''


def note_book_load() -> int:
    """Loads the book back."""
    return 2
''', encoding='utf-8')
    _debt_knobs(monkeypatch, tmp_path, base='main')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)
    grown = [one for one in found if one['check'] == 'debt']

    assert deploy_precheck_stopped(found) == len(grown) == 1
    assert grown[0]['level'] == DEPLOY_PRECHECK_STOP
    assert 'search_line debt grew 1 → 2' in grown[0]['what']
    assert 'note_book_load' in grown[0]['what']


def test_debt_paid_down_passes(tmp_path, monkeypatch):
    """The ratchet is one-way: the change removes the offending function, the count
    shrinks — no finding; paying debt down is never held."""
    _debt_repo(tmp_path, two_debts=True)
    spot = tmp_path / 'src' / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8').replace('''


def note_book_load() -> int:
    """Loads the book back."""
    return 2''', ''), encoding='utf-8')
    _debt_knobs(monkeypatch, tmp_path, base='main')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)

    assert deploy_precheck_stopped(found) == 0
    assert [one for one in found if one['check'] == 'debt' and one['level']] == []


def test_debt_of_a_plugin_in_a_subfolder_is_compared_with_its_own_folder(tmp_path, monkeypatch):
    """The old debt of the folder is not new, and a new fault in it still stops."""
    package = tmp_path / 'one'
    package.mkdir()
    _debt_repo(package)
    shutil.move(str(package / '.git'), str(tmp_path / '.git'))
    (package / 'pyproject.toml').write_text('[project]\nname = "one"\nversion = "0.1.0"\n', encoding='utf-8')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'the plugin has its own folder')
    _debt_knobs(monkeypatch, tmp_path, base='main')
    assert deploy_precheck_stopped(deploy_precheck(str(package), only=('debt',), whole=True)) == 0

    spot = package / 'src' / 'note_book.py'
    spot.write_text(spot.read_text(encoding='utf-8') + '\n\ndef note_book_load() -> int:\n    """Loads."""\n    return 2\n',
                    encoding='utf-8')
    found = [one for one in deploy_precheck(str(package), only=('debt',), whole=True) if one['level']]
    assert ['search_line debt grew 1 → 2' in one['what'] for one in found] == [True]


def test_debt_moves_with_its_file(tmp_path, monkeypatch):
    """A file that came into the code dir brings its old debt: the move is no growth, a new fault is."""
    _debt_repo(tmp_path)
    _git(tmp_path, 'mv', 'src', 'attic')
    _git(tmp_path, 'commit', '-q', '-m', 'the former place')
    (tmp_path / 'src').mkdir()
    _git(tmp_path, 'branch', 'before')
    _git(tmp_path, 'mv', 'attic/note_book.py', 'src/note_book.py')
    _git(tmp_path, 'commit', '-q', '-m', 'move')
    _debt_knobs(monkeypatch, tmp_path, base='before')

    def grown():
        return [one['what'] for one in deploy_precheck(str(tmp_path), only=('debt',), whole=True)
                if one['check'] == 'debt' and one['level']]

    assert grown() == []
    book = tmp_path / 'src' / 'note_book.py'
    book.write_text(book.read_text(encoding='utf-8')
                    + '\n\ndef note_book_load() -> int:\n    """Loads the book back."""\n    return 2\n',
                    encoding='utf-8')
    assert grown() == ['search_line debt grew 1 → 2: new src/note_book.py::note_book_load']


def test_debt_without_a_visible_base_is_silent(tmp_path, monkeypatch):
    """No base ref (fresh clone, renamed branch) — a note, not a finding: the ratchet
    must never hold a deploy it cannot honestly measure."""
    _debt_repo(tmp_path)
    _debt_knobs(monkeypatch, tmp_path, base='no-such-base')

    found = deploy_precheck(str(tmp_path), only=('debt',), whole=True)

    assert deploy_precheck_stopped(found) == 0
    assert [one for one in found if one['check'] == 'debt'][0]['level'] == ''
    assert 'silent' in found[0]['what']


def test_debt_repo_answers_nested_pyproject_worktree_and_plugins(tmp_path):
    """The debt record's subject follows project ownership: repo, main checkout, plugin folder."""
    repo = tmp_path / 'repo'
    (repo / '.clacoto').mkdir(parents=True)
    (repo / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (repo / 'backend' / 'src').mkdir(parents=True)
    (repo / 'backend' / 'pyproject.toml').write_text('[project]\nname = "backend"\n', encoding='utf-8')
    _git(repo, 'init', '-q')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'base')

    assert debt_mod._debt_repo(repo / 'backend') == repo.resolve()
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    assert debt_mod._debt_repo(worktree / 'backend') == repo.resolve()

    plugins = tmp_path / 'plugins'
    alpha = plugins / 'alpha'
    (alpha / 'src').mkdir(parents=True)
    (alpha / '.claude-plugin').mkdir()
    (alpha / '.claude-plugin' / 'plugin.json').write_text(
        '{"name": "alpha", "version": "0.1.0"}\n', encoding='utf-8')
    (alpha / 'pyproject.toml').write_text('[project]\nname = "alpha"\n', encoding='utf-8')
    beta = plugins / 'beta'
    (beta / 'src').mkdir(parents=True)
    (beta / '.clacoto').mkdir()
    (beta / '.clacoto' / 'env.json').write_text('{"vars": []}\n', encoding='utf-8')
    (beta / 'pyproject.toml').write_text('[project]\nname = "beta"\n', encoding='utf-8')
    _git(plugins, 'init', '-q')
    _git(plugins, 'add', '-A')
    _git(plugins, 'commit', '-q', '-m', 'base')

    assert debt_mod._debt_repo(alpha / 'src') == alpha.resolve()
    assert debt_mod._debt_repo(beta / 'src') == beta.resolve()
    plugins_worktree = tmp_path / 'plugins-worktree'
    _git(plugins, 'worktree', 'add', '-q', '--detach', str(plugins_worktree))
    assert debt_mod._debt_repo(plugins_worktree / 'alpha' / 'src') == alpha.resolve()


def _debt_repo(tmp_path, *, two_debts=False):
    """A git repo whose module carries one `search_line` debt in the base (two with the flag)."""
    (tmp_path / 'src').mkdir()
    code = ('"""A notebook of notes: keeps them and reads them back.\n\n'
            'Search: notebook save, notes read back.\n"""\n\n\n'
            'def note_book_save(note: str) -> None:\n'
            '    """Saves the note."""\n    return None')
    if two_debts:
        code += '\n\n\ndef note_book_load() -> int:\n    """Loads the book back."""\n    return 2'
    (tmp_path / 'src' / 'note_book.py').write_text(code + '\n', encoding='utf-8')
    _git(tmp_path, 'init', '-q')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-q', '-m', 'base')


def _debt_knobs(monkeypatch, tmp_path, *, base: str) -> None:
    """Point the ratchet at the local branch and keep its cache inside the test tree."""
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_BASE', base)
    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_SRCS', ('src',))
    monkeypatch.setattr(debt_mod, '_debt_cache_file', lambda tree, moved=None: tmp_path / 'cache' / f'{tree}.json')
