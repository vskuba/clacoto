"""Tests for the `release_rule_version_tag` release rule: a good case and a breaking case.

Search: release_rule_version_tag tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_declared_version_has_tag_good(tmp_path):
    """Both declared versions carry their tags."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _assert_ok(deploy_lint(str(root)))

def test_declared_version_has_tag_breaks(tmp_path):
    """A declared version with no tag stops, once the repository has tags."""
    root = _git_repo(tmp_path, tags=('v0.0.9', 'clacoto-tools-v1.0.0'))
    _assert_stop(deploy_lint(str(root)), 'declared_version_has_tag')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
