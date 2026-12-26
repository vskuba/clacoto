"""Tests for the `release_rule_script_names` release rule: a good case and a breaking case.

Search: release_rule_script_names tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_script_names_unique_good(tmp_path):
    """Different script names in the two packages are fine."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'clacoto' / 'check_' / 'checks.py', 'CHECKS = []\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'check_' / 'checks.py',
           'CHECKS = []\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\ncore-tool = "clacoto:main"\n'
           '\n[project.entry-points."clacoto.checks"]\n'
           'clacoto = "clacoto.check_.checks:CHECKS"\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n\n'
           '[project.scripts]\ntools-tool = "clacoto_tools:main"\n\n'
           '[project.entry-points."clacoto.checks"]\n'
           'clacoto-tools = "clacoto_tools.check_.checks:CHECKS"\n')
    _assert_ok(deploy_lint(str(root)))

def test_script_names_unique_breaks(tmp_path):
    """One console script name declared by two packages stops."""
    root = _make_repo(tmp_path)
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\nshared-tool = "clacoto:main"\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           '[project]\nname = "clacoto-tools"\nversion = "1.0.0"\n\n'
           '[project.scripts]\nshared-tool = "clacoto_tools:main"\n')
    _assert_stop(deploy_lint(str(root)), 'script_names_unique')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
