"""Tests for the `env` precheck rule — offline.

Search: env precheck rule tests.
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
from clacoto.precheck_.precheck_rule_env import precheck_rule_env
from clacoto.precheck_ import precheck_rule_env as rule_mod

def test_env_page_is_held_to_the_registry_of_the_checked_tree(tmp_path, monkeypatch):
    """A branch that changes the registry and its page together passes under older running code."""
    _env_tree(tmp_path, 'branch page\n')
    monkeypatch.setattr(rule_mod, 'config_env_page_drift', lambda path: [{'where': path, 'what': 'old code'}])
    monkeypatch.setattr(rule_mod, 'deploy_regen_output', lambda repo, module: (0, 'branch page\n', ''))
    assert precheck_rule_env(tmp_path, []) == []
    monkeypatch.setattr(rule_mod, 'deploy_regen_output', lambda repo, module: (0, 'other page\n', ''))
    assert [one['level'] for one in precheck_rule_env(tmp_path, [])] == [DEPLOY_PRECHECK_STOP]
def test_env_generator_failure_stops(tmp_path, monkeypatch):
    """A registry that cannot render its page is a stop with the reason, never a silent pass."""
    _env_tree(tmp_path, 'branch page\n')
    monkeypatch.setattr(rule_mod, 'deploy_regen_output', lambda repo, module: (1, '', 'boom'))
    found = precheck_rule_env(tmp_path, [])
    assert found[0]['level'] == DEPLOY_PRECHECK_STOP and 'boom' in found[0]['what']
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
def _env_tree(root, page):
    """A tree carrying its own registry module and the generated page with the given text."""
    module = root / 'clacoto-tools' / 'clacoto_tools' / 'config_' / 'config_env.py'
    module.parent.mkdir(parents=True)
    module.write_text('', encoding='utf-8')
    spot = root / 'clacoto-tools' / 'docs' / 'reference' / 'env_registry.md'
    spot.parent.mkdir(parents=True)
    spot.write_text(page, encoding='utf-8')
