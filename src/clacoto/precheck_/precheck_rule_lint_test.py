"""Tests for the `lint` precheck rule — offline.

Search: lint precheck rule tests.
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
from clacoto.precheck_.precheck_rule_lint import precheck_rule_lint
from clacoto.precheck_ import precheck_rule_lint as rule_mod

def test_lint_check_is_registered_and_ordered():
    """`lint` is a check of the set — it replaced `order`, and it is in the registry."""
    assert 'lint' in DEPLOY_PRECHECK_ORDER
    assert dict(PRECHECK_RULES)['lint'] is precheck_rule_lint
def test_lint_check_reports_the_changed_file(tmp_path, monkeypatch):
    """A changed file with a stop finding lands in the report as the `lint` line;
    the untouched half of the tree stays out."""
    src = tmp_path / 'src'
    (src / 'pkg').mkdir(parents=True)
    (src / 'pkg' / 'a.py').write_text('def go():\n    return 1\n', encoding='utf-8')

    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_SRCS', ('src',))
    monkeypatch.setattr(precheck_base, 'code_lint',
                        lambda spot, **kw: [{'file': str(src / 'pkg' / 'a.py'), 'line': 1,
                                             'name': 'go', 'kind': 'search_line',
                                             'level': 'stop', 'what': 'no Search line'}])

    found = precheck_rule_lint(tmp_path, ['src/pkg/a.py'])

    assert len(found) == 1 and found[0]['check'] == 'lint' and found[0]['level'] == 'stop'
    assert 'search_line' in found[0]['what']

    assert precheck_rule_lint(tmp_path, ['src/other.py']) == []
def test_lint_check_carries_test_profile_findings(tmp_path, monkeypatch):
    """The `lint` line carries the test profile with no caller change: a changed
    `*_test.py` whose test has no docstring stops the deploy."""
    src = tmp_path / 'src'
    (src / 'pkg').mkdir(parents=True)
    (src / 'pkg' / 'a.py').write_text('"""A module."""\n', encoding='utf-8')
    (src / 'pkg' / 'a_test.py').write_text(
        '"""Checks for a."""\n\n\ndef test_a_works():\n    assert 1\n', encoding='utf-8')

    monkeypatch.setattr(precheck_base, 'DEPLOY_PRECHECK_SRCS', ('src',))

    found = precheck_rule_lint(tmp_path, ['src/pkg/a_test.py'])

    assert any(one['check'] == 'lint' and one['level'] == 'stop'
               and 'test_docstring' in one['what'] for one in found)
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
