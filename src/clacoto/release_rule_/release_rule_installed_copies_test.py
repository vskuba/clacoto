"""Tests for the `release_rule_installed_copies` release rule: a good case and a breaking case.

Search: release_rule_installed_copies tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json



def test_installed_copies_not_newer_than_list_breaks(tmp_path):
    """An installed copy newer than the release list stops."""
    fix = _make_machine(tmp_path)
    _write(fix['claude'] / 'plugins' / 'cache' / 'clacoto' / FULL / 'pyproject.toml',
           '[project]\nname = "clacoto"\nversion = "0.3.0"\n')
    data = json.loads((fix['claude'] / 'plugins' / 'installed_plugins.json')
                      .read_text(encoding='utf-8'))
    data['plugins']['clacoto@clacoto'][0]['version'] = '0.3.0'
    _write(fix['claude'] / 'plugins' / 'installed_plugins.json', json.dumps(data))
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])),
                 'installed_copies_not_newer_than_list')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
