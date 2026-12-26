"""Tests for the `release_rule_registry_rows` release rule: a good case and a breaking case.

Search: release_rule_registry_rows tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import shutil



def test_registry_rows_have_folder_breaks(tmp_path):
    """A registry row whose install folder is gone stops."""
    fix = _make_machine(tmp_path)
    shutil.rmtree(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'registry_rows_have_folder')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
