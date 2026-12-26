"""Tests for the `release_rule_release_tree` release rule: a good case and a breaking case.

Search: release_rule_release_tree tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_release_tree_clean_good(tmp_path):
    """A committed tree is fit to release."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _assert_ok(deploy_lint(str(root)))

def test_release_tree_clean_breaks(tmp_path):
    """An uncommitted file stops the release."""
    root = _git_repo(tmp_path, tags=('v0.1.0', 'clacoto-tools-v1.0.0'))
    _write(root / 'uncommitted.txt', 'work in progress\n')
    _assert_stop(deploy_lint(str(root)), 'release_tree_clean')

def test_release_tree_clean_breaks_on_a_commit_not_pushed(tmp_path):
    """A local commit the default branch does not have stops the release."""
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q', '-b', 'master')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    _git(root, 'remote', 'add', 'origin', str(bare))
    _git(root, 'push', '-q', '-u', 'origin', 'master')
    _write(root / 'ahead.txt', 'not pushed\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'ahead')
    _assert_stop(deploy_lint(str(root)), 'release_tree_clean')

def test_release_tree_clean_accepts_a_checkout_behind_its_branch(tmp_path):
    """Nothing is unpushed when local HEAD is an ancestor of the pushed branch."""
    root = _make_repo(tmp_path)
    _git(root, 'init', '-q', '-b', 'master')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    bare = tmp_path / 'origin.git'
    _git(tmp_path, 'init', '-q', '--bare', str(bare))
    _git(root, 'remote', 'add', 'origin', str(bare))
    _git(root, 'push', '-q', '-u', 'origin', 'master')
    _write(root / 'later.txt', 'pushed later\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'later')
    _git(root, 'push', '-q', 'origin', 'master')
    _git(root, 'reset', '--hard', 'HEAD~1')
    _assert_ok(deploy_lint(str(root)))

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
