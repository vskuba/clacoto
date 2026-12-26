"""Tests for the `lock` precheck rule — offline.

Search: lock precheck rule tests.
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
from clacoto.precheck_.precheck_rule_lock import precheck_rule_lock

def test_lock_check_uses_the_selected_base_ref(tmp_path):
    """The lock check follows `--base` even when origin/master points at HEAD."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["old>=1"]\n', encoding='utf-8')
    (repo / 'uv.lock').write_text('version = 1\n', encoding='utf-8')
    (repo / 'requirements-pinned.txt').write_text('old==1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'base')
    _git(repo, 'checkout', '-q', '-b', 'feature')
    (repo / 'pyproject.toml').write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\ndependencies = ["new>=2"]\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'bump dep')
    _git(repo, 'update-ref', 'refs/remotes/origin/master', 'HEAD')
    found = deploy_precheck(repo, only=('lock',), base='main')
    assert any(one['level'] == DEPLOY_PRECHECK_STOP
               and 'uv.lock was not regenerated' in one['what'] for one in found)
def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
