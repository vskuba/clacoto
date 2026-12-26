"""Tests for the `plugin` precheck rule — offline.

Search: plugin precheck rule tests.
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
from clacoto.precheck_.precheck_rule_plugin import precheck_rule_plugin

def test_check_plugin_delegates_to_the_manifest_check(tmp_path):
    """`_check_plugin` runs the plugin manifest check: a broken manifest surfaces as a stop."""
    (tmp_path / '.claude-plugin').mkdir(parents=True)
    (tmp_path / '.claude-plugin' / 'plugin.json').write_text('{oops', encoding='utf-8')
    found = precheck_rule_plugin(tmp_path, [])
    assert any(one['check'] == 'plugin' and one['level'] == DEPLOY_PRECHECK_STOP for one in found)
def test_check_plugin_on_a_plain_repo_is_a_note(tmp_path):
    """A repo without any plugin manifest: the check says so with a note, nothing else."""
    found = precheck_rule_plugin(tmp_path, [])
    assert len(found) == 1 and not found[0]['level'] and 'plugin.json' in found[0]['what']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
