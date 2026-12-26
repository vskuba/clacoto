"""Tests for the `release_rule_top_modules` release rule: a good case and a breaking case.

Search: release_rule_top_modules tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_top_modules_unique_good(tmp_path):
    """A top module in one package only is fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'only_core' / '__init__.py', '')
    _assert_ok(deploy_lint(str(root)))

def test_top_modules_unique_breaks(tmp_path):
    """The same top module in `src/` and in the tools member stops."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'shared_mod' / '__init__.py', '')
    _write(root / 'clacoto-tools' / 'shared_mod' / '__init__.py', '')
    _assert_stop(deploy_lint(str(root)), 'top_modules_unique')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
