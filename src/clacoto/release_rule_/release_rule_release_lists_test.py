"""Tests for the `release_rule_release_lists` release rule: a good case and a breaking case.

Search: release_rule_release_lists tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_release_lists as dm

import pytest



def test_release_lists_not_orphaned_live_list_is_ok(tmp_path):
    """Checks release lists not orphaned live list is ok."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))

@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_breaks_without_a_live_lock(tmp_path, result, monkeypatch):
    """Checks release lists not orphaned breaks without a live lock."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'release_lists_not_orphaned')

@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_passes_with_a_live_lock(tmp_path, result, monkeypatch):
    """Checks release lists not orphaned passes with a live lock."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: True)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'release_lists_not_orphaned')['status'] == 'ok'

@pytest.mark.parametrize('result', ['planned', 'built', 'checked'])
def test_release_lists_not_orphaned_accepts_a_continuing_ship(tmp_path, result, monkeypatch):
    """A continuing --resume/--update is the living process that owns its list."""
    fix = _make_machine(tmp_path, result=result)
    monkeypatch.setattr(dm, '_lint_release_lock_held', lambda data: False)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']), release_live=True)
    assert _rule(res, 'release_lists_not_orphaned')['status'] == 'ok'

def test_release_lists_not_orphaned_unreadable_list_stops(tmp_path):
    """Checks release lists not orphaned unreadable list stops."""
    fix = _make_machine(tmp_path)
    _write(fix['data'] / 'releases' / 'broken.json', '{not json')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'release_lists_not_orphaned')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
