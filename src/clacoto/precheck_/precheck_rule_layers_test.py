"""Tests for the `layers` precheck rule — offline.

Search: layers precheck rule tests, core tools boundary gate.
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
from clacoto.precheck_.precheck_rule_layers import precheck_rule_layers


def test_layers_check_stops_on_a_production_reach_and_keeps_tests_look(tmp_path):
    """The layer rule R2 is promoted for production: a universal tool reaching the core
    is `stop` even when the line is old, so no new reach can land; a test's reach stays
    `look` and does not hold the deploy."""
    spot = tmp_path / 'src' / 'clacoto'
    (spot / 'toolx').mkdir(parents=True)
    (spot / 'toolx' / 'toolx_mod.py').write_text(
        'from clacoto.project.project import project_root\n', encoding='utf-8')
    (spot / 'toolx' / 'toolx_mod_test.py').write_text(
        'from clacoto.project.project import project_root\n', encoding='utf-8')

    found = precheck_rule_layers(tmp_path, None)

    levels = {Path(one['where'].rsplit(':', 1)[0]).name: one['level'] for one in found}
    assert levels == {'toolx_mod.py': DEPLOY_PRECHECK_STOP,
                      'toolx_mod_test.py': DEPLOY_PRECHECK_LOOK}


def _git(cwd, *args, env=None):
    """Local git without global hooks and signatures; does not touch the network."""
    proc = subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',
                           '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                           '-c', 'init.defaultBranch=main', *args],
                          cwd=cwd, capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
