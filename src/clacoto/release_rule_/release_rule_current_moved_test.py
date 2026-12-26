"""Tests for the `release_rule_current_moved` release rule: a good case and a breaking case.

Search: release_rule_current_moved tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_current_moved as dm




def test_current_moved_only_by_release_breaks(tmp_path):
    """A current generation whose list is not live was moved by hand, not by a release."""
    fix = _make_machine(tmp_path, result='rolled_back')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'current_moved_only_by_release')

def test_current_moved_only_by_release_accepts_checked_only_with_the_lock(
        tmp_path, monkeypatch):
    """A checked list is in flight only while the release lock is really held."""
    fix = _make_machine(tmp_path, result='checked')
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']), release_live=True)
    _assert_stop(res, 'current_moved_only_by_release')

    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: True)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'current_moved_only_by_release')['status'] == 'ok'

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
