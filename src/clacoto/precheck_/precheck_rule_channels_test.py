"""Tests for the `channels` precheck rule — offline.

Search: channels precheck rule tests.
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
from clacoto.precheck_.precheck_rule_channels import precheck_rule_channels
from clacoto.precheck_ import precheck_rule_channels as rule_mod

def test_channels_check_is_registered_after_eco():
    """`channels` is a check of the set: in the order after `eco`, in the registry, one line."""
    assert DEPLOY_PRECHECK_ORDER.index('channels') == DEPLOY_PRECHECK_ORDER.index('eco') + 1
    assert dict(PRECHECK_RULES)['channels'] is precheck_rule_channels
def test_channels_check_skips_without_code_dirs(tmp_path):
    """A tree with no code floor — a note, not a finding and not a crash."""
    found = precheck_rule_channels(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']
def test_channels_check_reports_the_departing_files(tmp_path, monkeypatch):
    """Guard findings land as `channels` rows; untouched files stay out of a departing run."""
    (src := tmp_path / 'src').mkdir()
    (src / 'a.py').write_text('X = 1\n', encoding='utf-8')
    (src / 'b.py').write_text('Y = 2\n', encoding='utf-8')
    monkeypatch.setattr(rule_mod, 'code_channel_findings', lambda root, base='': [
        {'file': str(src / 'a.py'), 'line': 1, 'kind': 'port', 'name': '9411', 'level': 'stop',
         'what': 'hard-coded port of another owner `clacoto-x` (rule 9)'},
        {'file': str(src / 'b.py'), 'line': 1, 'kind': 'env', 'name': 'CLACOTO_Z', 'level': 'look',
         'what': 'env read no registry declares (rule 9)'}])
    found = precheck_rule_channels(tmp_path, ['src/a.py'])
    assert len(found) == 1 and found[0]['check'] == 'channels'
    assert found[0]['level'] == 'stop' and 'port `9411`' in found[0]['what']
    assert found[0]['where'] == 'src/a.py:1'
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
