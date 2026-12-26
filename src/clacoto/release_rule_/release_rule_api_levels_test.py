"""Tests for the `release_rule_api_levels` release rule: a good case and a breaking case.

Search: release_rule_api_levels tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_min_api_level_agree_good(tmp_path):
    """One number in both places, covering the frozen names the extension imports."""
    root = _extension_repo(
        tmp_path, 16, 16,
        'from clacoto.clacoto.clacoto_machine import clacoto_machine_stamp\n')
    _assert_ok(deploy_lint(str(root)))

def test_min_api_level_agree_breaks(tmp_path):
    """`plugin.json` and the registration disagree (16 and 2)."""
    root = _extension_repo(tmp_path, 16, 2)
    _assert_stop(deploy_lint(str(root)), 'min_api_level_agrees')

def test_min_api_level_agree_breaks_on_an_uncovered_frozen_name(tmp_path):
    """A frozen name frozen at level 21 needs min_api_level at least 21."""
    root = _extension_repo(
        tmp_path, 16, 16,
        'from clacoto.clacoto.clacoto_journal import clacoto_journal_append\n')
    res = deploy_lint(str(root))
    _assert_stop(res, 'min_api_level_agrees')
    assert any('21' in one['fact'] for one in _rule(res, 'min_api_level_agrees')['findings'])

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
