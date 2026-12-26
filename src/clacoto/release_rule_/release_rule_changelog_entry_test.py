"""Tests for the `release_rule_changelog_entry` release rule: a good case and a breaking case.

Search: release_rule_changelog_entry tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_unreleased_version_has_entry_without_changelog(tmp_path):
    """Checks unreleased version has entry without changelog."""
    _assert_ok(deploy_lint(str(_git_repo(
        tmp_path, tags=['v0.1.0', 'v0.2.0', 'clacoto-tools-v1.0.0']))))

def test_unreleased_version_has_entry_when_version_is_tagged(tmp_path):
    """Checks unreleased version has entry when version is tagged."""
    root = _make_repo(tmp_path, core='0.2.0')
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    _git(root, 'tag', 'v0.2.0')
    _git(root, 'tag', 'clacoto-tools-v1.0.0')
    _assert_ok(deploy_lint(str(root)))

def test_unreleased_version_has_entry_treats_pep440_tag_as_current(tmp_path):
    """Tag v1.0.0 is the current 1.0 version, so no changelog entry is required."""
    root = _make_repo(tmp_path, core='1.0')
    _write(root / 'CHANGELOG.md', '## 0.9.0\n- old release\n')
    _git(root, 'init', '-q')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'base')
    _git(root, 'tag', 'v1.0.0')
    _git(root, 'tag', 'clacoto-tools-v1.0.0')
    _assert_ok(deploy_lint(str(root)))

def test_unreleased_version_has_entry_good_entry(tmp_path):
    """Checks unreleased version has entry good entry."""
    root = _git_repo(tmp_path, tags=['v0.1.0', 'v0.2.0', 'clacoto-tools-v1.0.0'])
    _write(root / 'CHANGELOG.md', '## 0.1.0\n- first release\n')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'changelog')
    _assert_ok(deploy_lint(str(root)))

def test_unreleased_version_has_entry_breaks_without_entry(tmp_path):
    """Checks unreleased version has entry breaks without entry."""
    root = _git_repo(tmp_path, tags=['v0.2.0'])
    _write(root / 'CHANGELOG.md', '## 0.0.9\n- old release\n')
    _assert_stop(deploy_lint(str(root)), 'unreleased_version_has_entry')

def test_unreleased_version_has_entry_breaks_for_tools_tag(tmp_path):
    """Checks unreleased version has entry breaks for tools tag."""
    root = _git_repo(tmp_path, tags=['clacoto-tools-v1.1.0'])
    _write(root / 'CHANGELOG.md', '## 0.9.0\n')
    _assert_stop(deploy_lint(str(root)), 'unreleased_version_has_entry')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
