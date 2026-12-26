"""Tests for the `deploy_lint` precheck rule — offline.

Search: deploy_lint precheck rule tests.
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
from clacoto.precheck_.precheck_rule_deploy_lint import precheck_rule_deploy_lint
from clacoto.precheck_ import precheck_rule_deploy_lint as rule_mod

def test_deploy_lint_check_runs_land_rules_and_reports_stops(tmp_path, monkeypatch):
    """The precheck row runs the repository `land` rules and keeps their file, fact and fix."""
    calls = []

    def lint(root, stage=''):
        calls.append((str(root), stage))
        return {'ok': False, 'error': '', 'rules': [
            {'rule': 'rule_holders_exist', 'status': 'stop', 'findings': [
                {'file': 'docs/rule/deploy.md', 'fact': 'rule row has no holder',
                 'fix': 'name a check or write by hand: <reason>'}]}]}

    monkeypatch.setattr(rule_mod, 'deploy_lint', lint)
    found = precheck_rule_deploy_lint(tmp_path, [])

    assert calls == [(str(tmp_path), 'land')]
    stops = [one for one in found if one['level'] == 'stop']
    assert len(stops) == 1 and stops[0]['check'] == 'deploy_lint'
    assert stops[0]['where'] == 'docs/rule/deploy.md'
    assert 'rule_holders_exist' in stops[0]['what']
    assert 'rule row has no holder' in stops[0]['what']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
