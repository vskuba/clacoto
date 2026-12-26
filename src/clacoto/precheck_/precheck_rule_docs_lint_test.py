"""Tests for the `docs_lint` precheck rule — offline.

Search: docs_lint precheck rule tests.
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
from clacoto.precheck_.precheck_rule_docs_lint import precheck_rule_docs_lint
from clacoto.precheck_ import precheck_rule_docs_lint as rule_mod

def test_docs_lint_check_skips_when_docs_not_moved(tmp_path):
    """No docs switch — a note, not a finding: the check self-scopes."""
    found = precheck_rule_docs_lint(tmp_path, [])
    assert len(found) == 1 and found[0]['level'] == '' and 'skipped' in found[0]['what']
def test_docs_lint_check_reports_stops_only(tmp_path, monkeypatch):
    """Every docs_lint stop lands in the report; looks do not hold the deploy."""
    page = tmp_path / 'docs' / 'rule' / 'broken.md'
    page.parent.mkdir(parents=True)
    page.write_text('', encoding='utf-8')
    monkeypatch.setattr(rule_mod, 'docs_lint_switch', lambda root: True)
    monkeypatch.setattr(rule_mod, 'docs_lint', lambda root: [
        {'file': str(page), 'line': 1, 'kind': 'bad_title', 'level': 'stop',
         'what': 'no title', 'hint': ''},
        {'file': str(page), 'line': 2, 'kind': 'soft', 'level': 'look',
         'what': 'a guess', 'hint': ''}])

    found = precheck_rule_docs_lint(tmp_path, [])

    assert len(found) == 1 and found[0]['check'] == 'docs_lint' and found[0]['level'] == 'stop'
    assert found[0]['where'] == 'docs/rule/broken.md:1'
    assert 'bad_title' in found[0]['what']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
