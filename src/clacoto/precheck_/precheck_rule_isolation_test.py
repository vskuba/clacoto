"""Tests for the `isolation` precheck rule — offline.

Search: isolation precheck rule tests.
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
from clacoto.precheck_.precheck_rules import PRECHECK_RULES
from clacoto.precheck_.precheck_base_test import _git
from clacoto.deploy_.deploy_precheck_test import _clacoto_tools_repo
from clacoto.precheck_.precheck_rule_isolation import precheck_rule_isolation

def test_isolation_check_is_registered_and_ordered():
    """`isolation` is a check of the set: after `docs` in the order and in the registry."""
    assert DEPLOY_PRECHECK_ORDER.index('isolation') == DEPLOY_PRECHECK_ORDER.index('docs') + 1
    assert dict(PRECHECK_RULES)['isolation'] is precheck_rule_isolation
def test_isolation_check_flags_a_conditional_conftest(tmp_path):
    """A declaration inside `except` — the base-less machine skips it, so the deploy is held."""
    (tmp_path / 'conftest.py').write_text(
        'try:\n'
        '    import clacoto\n'
        'except ImportError:\n'
        "    pytest_plugins = ['clacoto_tools.tests_.tests_isolation']\n", encoding='utf-8')
    found = precheck_rule_isolation(tmp_path, [])
    assert [one['level'] for one in found] == [DEPLOY_PRECHECK_STOP]
    assert found[0]['where'].startswith('conftest.py:')
def test_isolation_check_passes_on_the_layer_conftest():
    """The layer's own root conftest adopts the isolation unconditionally — the check is empty."""
    assert precheck_rule_isolation(Path(__file__).resolve().parents[3], []) == []
def test_isolation_check_accepts_the_clacoto_tools_entry_point(tmp_path):
    """A repo with tests and no conftest adopts through its pyproject pytest11 entry point."""
    repo = _clacoto_tools_repo(tmp_path)
    assert precheck_rule_isolation(repo, []) == []


