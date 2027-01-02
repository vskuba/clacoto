"""Tests for the `release_rule_plugin_copies` release rule: a good case and a breaking case.

Search: release_rule_plugin_copies tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json
import pytest



def test_plugin_copies_match_list_good(tmp_path):
    """Checks plugin copies match list good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))

def test_plugin_copies_match_list_accepts_a_library_with_plugin_copy_false(tmp_path):
    """A git library marked plugin_copy false needs no installed plugin copy."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=False)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))

def test_plugin_copies_match_list_stops_missing_plugin_copy_fact(tmp_path):
    """A list without the fact cannot decide a library; the stop names the field to write."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=None)
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'plugin_copies_match_list')
    row = _rule(res, 'plugin_copies_match_list')
    assert any('plugin_copy' in one['fix'] for one in row['findings'])

def test_plugin_copies_match_list_stops_a_plugin_copy_true_row_without_copy(tmp_path):
    """A row that says plugin_copy true still needs an installed plugin copy."""
    fix = _make_machine(tmp_path)
    _add_listed_library(fix, fact=True)
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                            claude_home=str(fix['claude'])), 'plugin_copies_match_list')

@pytest.mark.parametrize('installed, status', [(FULL, 'ok'), (OTHER, 'stop'), (None, 'stop')])
def test_plugin_copies_match_list_reads_a_plugin_of_a_subdirectory(tmp_path, installed, status):
    """A plugin that lives in a folder of a shared repository is compared like any other."""
    fix = _make_machine(tmp_path)
    payload = _add_listed_library(fix, fact=True)
    payload['packages'][-1]['subdirectory'] = 'ui-kit'
    _rewrite_release(fix, payload)
    if installed:
        copy = fix['claude'] / 'plugins' / 'cache' / 'ui-kit' / installed
        _write(copy / 'pyproject.toml', '[project]\nname = "ui-kit"\nversion = "1.0.0"\n')
        registry = fix['claude'] / 'plugins' / 'installed_plugins.json'
        data = json.loads(registry.read_text(encoding='utf-8'))
        data['plugins']['ui-kit@shared'] = [{
            'installPath': str(copy), 'gitCommitSha': installed, 'version': '1.0.0'}]
        registry.write_text(json.dumps(data), encoding='utf-8')
    res = deploy_lint(machine=True, data_dir=str(fix['data']), claude_home=str(fix['claude']))
    assert _rule(res, 'plugin_copies_match_list')['status'] == status, res

@pytest.mark.parametrize('case', [
    'version', 'commit', 'extra_copy', 'missing_copy', 'extra_listed', 'bad_registry',
])
def test_plugin_copies_match_list_breaks(tmp_path, case):
    """Checks plugin copies match list breaks."""
    fix = _make_machine(tmp_path)
    registry = fix['claude'] / 'plugins' / 'installed_plugins.json'
    if case == 'version':
        _write(fix['root'] / 'pyproject.toml',
               '[project]\nname = "clacoto"\nversion = "0.3.0"\n')
    elif case == 'commit':
        data = json.loads(registry.read_text(encoding='utf-8'))
        data['plugins']['clacoto@clacoto'][0]['gitCommitSha'] = OTHER
        registry.write_text(json.dumps(data), encoding='utf-8')
    elif case == 'extra_copy':
        extra = fix['claude'] / 'plugins' / 'cache' / 'extra' / FULL
        _write(extra / 'pyproject.toml',
               '[project]\nname = "extra"\nversion = "1.0.0"\n')
        data = json.loads(registry.read_text(encoding='utf-8'))
        data['plugins']['extra@extra'] = [{
            'installPath': str(extra), 'gitCommitSha': FULL, 'version': '1.0.0'}]
        registry.write_text(json.dumps(data), encoding='utf-8')
    elif case == 'missing_copy':
        registry.write_text(json.dumps({'plugins': {}}), encoding='utf-8')
    elif case == 'extra_listed':
        payload = dict(fix['payload'])
        payload['packages'] = list(payload['packages']) + [{
            'name': 'extra', 'version': '1.0.0', 'source': 'https://example.com/extra',
            'commit': FULL}]
        _rewrite_release(fix, payload)
    else:
        registry.write_text('{not json', encoding='utf-8')
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'plugin_copies_match_list')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
