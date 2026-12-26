"""Tests for the `release_rule_service_runtime` release rule: a good case and a breaking case.

Search: release_rule_service_runtime tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_service_runtime as dm




def test_service_runtime_good(tmp_path, monkeypatch):
    """A process running the current generation passes the runtime rule."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def test_service_runtime_breaks(tmp_path, monkeypatch):
    """A process running an older generation stops the machine lint."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, '_lint_process_generation',
                        lambda pid, data, cmdline: '0.1.0@old')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_runtime')
    assert any('0.1.0@old' in one['fact']
               for one in _rule(res, 'service_runtime')['findings'])

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
