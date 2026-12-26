"""Tests for the `isolation` precheck rule — offline.

Search: isolation precheck rule tests.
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
from clacoto.precheck_.precheck_list import PRECHECK_RULES
from clacoto.precheck_.precheck_rule_isolation import precheck_rule_isolation

def test_isolation_check_is_registered_and_ordered():
    """`isolation` is a check of the set: after `docs` in the order and in the registry."""
    assert DEPLOY_PRECHECK_ORDER.index('isolation') == DEPLOY_PRECHECK_ORDER.index('docs') + 1
    assert dict(PRECHECK_RULES)['isolation'] is precheck_rule_isolation
def test_isolation_check_flags_a_conditional_conftest(tmp_path):
    """A declaration inside `except` — the base-less machine skips it, so the deploy is held."""
    (tmp_path / 'conftest.py').write_text(
        'try:\n'
        '    import clacoto\n'
        'except ImportError:\n'
        "    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    found = precheck_rule_isolation(tmp_path, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert found[0]['where'].startswith('conftest.py:')
def test_isolation_check_passes_on_the_layer_conftest():
    """The layer's own root conftest adopts the isolation unconditionally — the check is empty."""
    assert precheck_rule_isolation(Path(__file__).resolve().parents[3], []) == []
def test_isolation_check_accepts_the_clacoto_tools_entry_point(tmp_path):
    """A repo with tests and no conftest adopts through its pyproject pytest11 entry point."""
    repo = _clacoto_tools_repo(tmp_path)
    assert precheck_rule_isolation(repo, []) == []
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
