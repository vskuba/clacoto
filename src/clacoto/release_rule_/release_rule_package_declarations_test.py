"""Tests for the `release_rule_package_declarations` release rule: a good case and a breaking case.

Search: release_rule_package_declarations tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import pytest



def test_packages_declare_checks_and_data_good(tmp_path):
    """A package with commands declares a check, and a writer declares its data."""
    root = _make_repo(tmp_path)
    _write(root / 'src' / 'clacoto' / 'cct.py', 'def cct_main():\n    return 0\n')
    _write(root / 'src' / 'clacoto' / 'check_' / 'checks.py', 'CHECKS = []\n')
    _write(root / 'src' / 'clacoto' / 'settings_' / 'settings.py',
           "def save():\n    return 'config_setting_set'\n")
    _write(root / 'src' / 'clacoto' / 'data_' / 'data.py', 'DATA = []\n')
    _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
           '\n[project.scripts]\ncct = "clacoto.cct:cct_main"\n'
           '\n[project.entry-points."clacoto.checks"]\n'
           'clacoto = "clacoto.check_.checks:CHECKS"\n'
           '\n[project.entry-points."clacoto.data"]\n'
           'clacoto = "clacoto.data_.data:DATA"\n')
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'settings_' / 'settings.py',
           "def save():\n    return 'config_setting_set'\n")
    _write(root / 'clacoto-tools' / 'clacoto_tools' / 'data_' / 'data.py', 'DATA = []\n')
    _write(root / 'clacoto-tools' / 'pyproject.toml',
           (root / 'clacoto-tools' / 'pyproject.toml').read_text() +
           '\n[project.entry-points."clacoto.data"]\n'
           'clacoto-tools = "clacoto_tools.data_.data:DATA"\n')
    _assert_ok(deploy_lint(str(root)))

@pytest.mark.parametrize('case', ['commands_no_check', 'data_no_declaration'])
def test_packages_declare_checks_and_data_breaks(tmp_path, case):
    """Commands without a check, or a writer without a data record, stops."""
    root = _make_repo(tmp_path)
    if case == 'commands_no_check':
        _write(root / 'src' / 'clacoto' / 'cct.py', 'def cct_main():\n    return 0\n')
        _write(root / 'pyproject.toml', (root / 'pyproject.toml').read_text() +
               '\n[project.scripts]\ncct = "clacoto.cct:cct_main"\n')
    else:
        _write(root / 'src' / 'clacoto' / 'settings_' / 'settings.py',
               "def save():\n    return 'config_setting_set'\n")
    _assert_stop(deploy_lint(str(root)), 'packages_declare_checks_and_data')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
