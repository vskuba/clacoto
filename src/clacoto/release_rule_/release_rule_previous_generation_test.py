"""Tests for the `release_rule_previous_generation` release rule: a good case and a breaking case.

Search: release_rule_previous_generation tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json
import pytest
import shutil



def test_previous_generation_complete_good(tmp_path):
    """Checks previous generation complete good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))

@pytest.mark.parametrize('case', [
    'missing', 'missing_stamp', 'missing_python', 'no_previous', 'wrong_list_stamp',
])
def test_previous_generation_complete_breaks(tmp_path, case):
    """Checks previous generation complete breaks."""
    fix = _make_machine(tmp_path)
    previous = fix['data'] / 'venvs' / '0.1.0@old'
    if case == 'missing':
        shutil.rmtree(previous)
    elif case == 'missing_stamp':
        (previous / '.clacoto-plugin-stamp').unlink()
    elif case == 'missing_python':
        (previous / 'bin' / 'python').unlink()
    elif case == 'no_previous':
        payload = dict(fix['payload'])
        payload['previous'] = ''
        _rewrite_release(fix, payload)
    else:
        _write(previous / '.clacoto-release.json',
               json.dumps({'stamp': '9.9.9@other', 'packages': [{'name': 'x'}],
                           'locked': {}}))
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'previous_generation_complete')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
