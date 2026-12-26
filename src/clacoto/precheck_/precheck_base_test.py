"""Tests for `precheck_base`: departing selection, paths, code directories — offline.

Search: precheck base tests, departing files, code directories.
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
from clacoto.project.project import project_code_packages

def test_going_distinguishes_whole_project_from_empty_changes(tmp_path):
    """`None` is the whole project, `[]` is nothing departing; collapsing them breaks `--whole`."""
    base = tmp_path.resolve()
    assert precheck_base.precheck_base_going(base, base / 'a.py', None) is True
    assert precheck_base.precheck_base_going(base, base / 'a.py', []) is False
    assert precheck_base.precheck_base_going(base, base / 'b.py', ['a.py']) is False
    assert precheck_base.precheck_base_going(base, base / 'a.py', ['a.py']) is True
def test_short_reports_paths_from_project_root(tmp_path):
    """The report shows paths from the project root; a foreign path stays as is and does not crash."""
    base = tmp_path.resolve()
    assert precheck_base.precheck_base_short(base, base / 'src' / 'x.py') == 'src/x.py'
    assert precheck_base.precheck_base_short(base, Path('/elsewhere/z.py')) == '/elsewhere/z.py'
def test_changed_lists_only_tracked_code_changes(tmp_path):
    """Changed code departs: `.txt` and untracked files are out, a changed `.py` is in the list."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('x = 1\n', encoding='utf-8')
    (repo / 'b.txt').write_text('note\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'init')
    (repo / 'a.py').write_text('x = 2\n', encoding='utf-8')
    (repo / 'b.txt').write_text('note2\n', encoding='utf-8')
    (repo / 'new.py').write_text('y = 1\n', encoding='utf-8')       # untracked — does not depart

    assert precheck_base.precheck_base_changed(repo) == ['a.py']
def test_changed_uses_the_merge_base_with_the_named_base_ref(tmp_path):
    """Only files changed against the merge-base with `--base` depart; untouched files stay out."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    (repo / 'b.py').write_text('B = "80.90.110.23"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (repo / 'a.py').write_text('A = "80.90.110.23"\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'change a only')

    found = pc.deploy_precheck(str(repo), only=('private',), base='main')
    places = [one['where'] for one in found if one['level']]
    assert places == ['a.py:1']
    assert not any('b.py' in one['where'] for one in found)
def test_changed_works_in_a_detached_tree(tmp_path):
    """A detached HEAD still sees what departs against the default branch."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'a.py').write_text('A = 1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '--detach')
    (repo / 'a.py').write_text('A = 2\n', encoding='utf-8')

    assert precheck_base.precheck_base_changed(repo) == ['a.py']
def test_plain_library_repo_code_dir_is_the_pyproject_package(tmp_path):
    """The clacoto-tools shape has no src/ or .clacoto/: the top-level package is its code dir."""
    repo = _clacoto_tools_repo(tmp_path)
    assert project_code_packages(repo) == ['clacoto_tools']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr




def _clacoto_tools_repo(root: Path) -> Path:
    """A plain library repo shaped like clacoto-tools: package at root, pyproject, no conftest."""
    repo = root / 'clacoto-tools'
    package = repo / 'clacoto_tools'
    (package / 'tests_').mkdir(parents=True)
    (repo / 'docs').mkdir()
    (repo / 'README.md').write_text('# Clacoto tools\n', encoding='utf-8')
    (repo / 'LICENSE').write_text('MIT\n', encoding='utf-8')
    (package / '__init__.py').write_text('"""The clacoto tools package."""\n', encoding='utf-8')
    (package / 'tests_' / '__init__.py').write_text('"""The tools tests."""\n', encoding='utf-8')
    (package / 'tests_' / 'tests_isolation.py').write_text(
        '"""The isolation plugin shim.\n\nSearch: isolation plugin shim.\n"""\n',
        encoding='utf-8')
    (package / 'tools_mod.py').write_text(
        '"""The tools module: one step.\n\nSearch: tools module, run one step.\n"""\n\n\n'
        'def tools_mod_run() -> int:\n'
        '    """Runs one step.\n\n    Search: run one step.\n    """\n    return 1\n',
        encoding='utf-8')
    (package / 'tools_mod_test.py').write_text(
        '"""The tests for the tools module."""\n\n\n'
        'def test_tools_run_returns_one():\n'
        '    """The step returns one."""\n    assert 1\n', encoding='utf-8')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "clacoto-tools"\n'
        '[project.entry-points.pytest11]\n'
        '"clacoto_tools.tests_.tests_isolation" = "clacoto_tools.tests_.tests_isolation"\n'
        '[tool.setuptools.packages.find]\nwhere = ["."]\ninclude = ["clacoto_tools*"]\n',
        encoding='utf-8')
    return repo
