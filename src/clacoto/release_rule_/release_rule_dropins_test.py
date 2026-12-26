"""Tests for the `release_rule_dropins` release rule: a good case and a breaking case.

Search: release_rule_dropins tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_no_dropin_changes_execstart_breaks(tmp_path, monkeypatch):
    """A drop-in that sets ExecStart of a declared unit stops."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _write(fix['units'] / 'svc.service.d' / 'override.conf',
           '[Service]\nExecStart=\nExecStart=/old/env/bin/svc\n')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_dropin_changes_execstart')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
