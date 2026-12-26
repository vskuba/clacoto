"""Tests for the `release_rule_plugin_keep` release rule: a good case and a breaking case.

Search: release_rule_plugin_keep tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import os
import time



def test_plugin_copies_within_keep_breaks(tmp_path):
    """More than two old copies stop; one touched in the last day is not old, as for the cleaner."""
    fix = _make_machine(tmp_path)
    copies = [fix['claude'] / 'plugins' / 'cache' / 'clacoto' / 'clacoto' / sha
              for sha in ('c' * 40, 'd' * 40, 'e' * 40)]
    week_ago = time.time() - 7 * 86400
    for copy in copies:
        _write(copy / 'pyproject.toml', '[project]\nname = "clacoto"\nversion = "0.9.0"\n')
        for one in (copy / 'pyproject.toml', copy):
            os.utime(one, (week_ago, week_ago))
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'plugin_copies_within_keep')
    os.utime(copies[0])
    res = deploy_lint(machine=True, data_dir=str(fix['data']), claude_home=str(fix['claude']))
    assert _rule(res, 'plugin_copies_within_keep')['status'] == 'ok'

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
