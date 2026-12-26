"""Tests for the `release_rule_installed_versions` release rule: a good case and a breaking case.

Search: release_rule_installed_versions tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import pytest
import shutil



def test_installed_plugin_versions_treat_pep440_equivalents_as_equal(tmp_path):
    """Installed 0.2.0 and list/plugin 0.2 are the same version."""
    fix = _make_machine(tmp_path)
    payload = dict(fix['payload'])
    payload['packages'] = [dict(one, version='0.2') if one['name'] == 'clacoto' else one
                           for one in payload['packages']]
    _rewrite_release(fix, payload)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))

def test_installed_versions_match_list_good(tmp_path):
    """Checks installed versions match list good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))

@pytest.mark.parametrize('case', ['package_version', 'missing', 'locked_version'])
def test_installed_versions_match_list_breaks(tmp_path, case):
    """Checks installed versions match list breaks."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    dist = generation / 'lib' / 'python3.11' / 'site-packages' / 'clacoto-0.2.0.dist-info'
    if case == 'package_version':
        _write(dist / 'METADATA', 'Name: clacoto\nVersion: 0.9.9\n')
    elif case == 'missing':
        shutil.rmtree(dist)
    else:
        payload = dict(fix['payload'])
        payload['locked'] = {'dep': '2.0.0'}
        _rewrite_release(fix, payload)
        _write(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL /
               'pyproject.toml', '[project]\nname = "clacoto"\nversion = "0.2.0"\n')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'installed_versions_match_list')

def test_installed_versions_match_list_breaks_on_an_extra_package(tmp_path):
    """An installed distribution the release list does not name breaks the equality."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    _write(generation / 'lib' / 'python3.11' / 'site-packages' / 'extra-9.9.dist-info' /
           'METADATA', 'Name: extra\nVersion: 9.9\n')

    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))

    _assert_stop(res, 'installed_versions_match_list')
    assert any('extra' in one['fact'] for one in _rule(
        res, 'installed_versions_match_list')['findings'])

def test_installed_versions_match_list_ignores_the_bootstrap_packages(tmp_path):
    """pip and setuptools are the venv's own bootstrap, not release-list extras."""
    fix = _make_machine(tmp_path)
    generation = fix['data'] / 'venvs' / fix['stamp']
    for name, version in (('pip', '25.1.1'), ('setuptools', '68.0.0')):
        _write(generation / 'lib' / 'python3.11' / 'site-packages' /
               f'{name}-{version}.dist-info' / 'METADATA',
               f'Name: {name}\nVersion: {version}\n')

    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
