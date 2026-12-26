"""Tests for the `release_rule_core_data_folder` release rule: a good case and a breaking case.

Search: release_rule_core_data_folder tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json



def test_one_core_data_folder_breaks(tmp_path):
    """Two folders with core environments stop; an extension's own folder does not."""
    fix = _make_machine(tmp_path)
    folders = fix['claude'] / 'plugins' / 'data'
    (folders / 'clacoto-clacoto' / 'venvs').mkdir(parents=True)
    (folders / 'clacoto-demo-clacoto-demo').mkdir(parents=True)
    rows = deploy_lint(machine=True, data_dir=str(fix['data']), claude_home=str(fix['claude']))
    assert 'data folders hold core environments' not in json.dumps(rows, default=str)
    (folders / 'clacoto-backup' / 'venvs').mkdir(parents=True)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'one_core_data_folder')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
