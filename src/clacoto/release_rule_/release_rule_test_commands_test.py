"""Tests for the `release_rule_test_commands` release rule: a good case and a breaking case.

Search: release_rule_test_commands tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json

def test_tests_started_uniformly_breaks(tmp_path):
    """An old test command in the profile stops: one launcher starts every test."""
    root = _make_repo(tmp_path)
    _write(root / '.clacoto' / 'dsh.json', json.dumps({'test': 'pytest'}))
    _assert_stop(deploy_lint(str(root)), 'tests_started_uniformly')
