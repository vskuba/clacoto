"""Tests for the `dead` precheck rule — offline.

Search: dead precheck rule tests.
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
from clacoto.precheck_.precheck_rule_dead import precheck_rule_dead
import types
from clacoto.precheck_ import precheck_rule_dead as dead_mod
from clacoto.precheck_.precheck_rule_dead import _dropped

def test_dropped_words_exclude_moved_and_added(tmp_path, monkeypatch):
    """Words of removed lines minus words of added lines: a moved line does not count as a farewell."""
    diff = '\n'.join(['--- a/f.py', '+++ b/f.py', '@@',
                      '-legacy_call(x)', '-moved_line = 1', '+moved_line = 1'])
    monkeypatch.setattr(dead_mod, 'subprocess', types.SimpleNamespace(
        run=lambda args, **kw: types.SimpleNamespace(stdout=diff, stderr='', returncode=0)))

    assert _dropped(Path('.')) == {'legacy_call', 'x'}
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
