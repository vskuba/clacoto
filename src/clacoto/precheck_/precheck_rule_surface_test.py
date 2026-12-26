"""Tests for the `surface` precheck rule — offline.

Search: surface precheck rule tests.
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
from clacoto.precheck_.precheck_rule_surface import precheck_rule_surface
from clacoto.precheck_ import precheck_rule_surface as rule_mod

def test_surface_check_is_registered_after_channels():
    """`surface` is a check of the set: in the order after `channels`, in the registry, one line."""
    assert DEPLOY_PRECHECK_ORDER.index('surface') == DEPLOY_PRECHECK_ORDER.index('channels') + 1
    assert dict(PRECHECK_RULES)['surface'] is precheck_rule_surface
def test_surface_check_skips_the_base_itself(tmp_path):
    """The base repo is the surface — there the check is a note, core reading core is legal."""
    core = tmp_path / 'src' / 'clacoto' / 'clacoto'
    core.mkdir(parents=True)
    (core / 'clacoto_api.py').write_text('X = 1\n', encoding='utf-8')
    found = precheck_rule_surface(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']
def test_surface_check_skips_without_code_dirs(tmp_path):
    """A tree with no code floor — a note, not a finding and not a crash."""
    found = precheck_rule_surface(tmp_path, None)
    assert len(found) == 1 and found[0]['level'] == ''
    assert 'skipped' in found[0]['what']
def test_surface_check_reports_the_departing_files(tmp_path, monkeypatch):
    """Guard findings land as `surface` rows; untouched files stay out of a departing run."""
    (src := tmp_path / 'src').mkdir()
    (src / 'a.py').write_text('from clacoto.clacoto.clacoto_hook import clacoto_hook_run\n',
                              encoding='utf-8')
    (src / 'b.py').write_text('import clacoto.ghost\n', encoding='utf-8')
    monkeypatch.setattr(rule_mod, 'code_surface_findings', lambda root, base='': [
        {'file': str(src / 'a.py'), 'line': 1, 'name': 'clacoto.clacoto.clacoto_hook:clacoto_hook_run',
         'kind': 'unfrozen', 'level': 'stop',
         'what': 'core name `clacoto.clacoto.clacoto_hook:clacoto_hook_run` is not in '
                 'CLACOTO_API_NAMES — freeze it with a level bump'},
        {'file': str(src / 'b.py'), 'line': 1, 'name': 'clacoto.ghost', 'kind': 'phantom',
         'level': 'look', 'what': 'module `clacoto.ghost` is not in the base clacoto tree'}])
    found = precheck_rule_surface(tmp_path, ['src/a.py'])
    assert len(found) == 1 and found[0]['check'] == 'surface'
    assert found[0]['level'] == 'stop' and 'clacoto_hook_run' in found[0]['what']
    assert found[0]['where'] == 'src/a.py:1'
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
