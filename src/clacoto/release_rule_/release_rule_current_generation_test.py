"""Tests for the `release_rule_current_generation` release rule: a good case and a breaking case.

Search: release_rule_current_generation tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import json
import pytest



def test_current_generation_complete_good(tmp_path):
    """Checks current generation complete good."""
    _assert_ok(deploy_lint(machine=True, data_dir=str(_make_machine(tmp_path)['data']),
                         claude_home=str(tmp_path / 'claude')))

@pytest.mark.parametrize('case', [
    'absolute', 'missing_target', 'missing_stamp', 'missing_python', 'missing_release',
    'stamp_mismatch', 'not_symlink', 'link_escapes', 'missing_release_list',
])
def test_current_generation_complete_breaks(tmp_path, case):
    """Checks current generation complete breaks."""
    fix = _make_machine(tmp_path)
    current = fix['data'] / 'venvs' / 'current'
    generation = fix['data'] / 'venvs' / fix['stamp']
    if case == 'absolute':
        current.unlink()
        current.symlink_to(generation.resolve())
    elif case == 'missing_target':
        current.unlink()
        current.symlink_to('0.9.9@missing')
    elif case == 'missing_stamp':
        (generation / '.clacoto-plugin-stamp').unlink()
    elif case == 'missing_python':
        (generation / 'bin' / 'python').unlink()
    elif case == 'missing_release':
        (generation / '.clacoto-release.json').unlink()
    elif case == 'stamp_mismatch':
        payload = dict(fix['payload'])
        payload['stamp'] = '9.9.9@other'
        _write(generation / '.clacoto-release.json', json.dumps(payload))
    elif case == 'not_symlink':
        current.unlink()
        current.mkdir()
    elif case == 'missing_release_list':
        (fix['data'] / 'releases' / f"{fix['stamp']}.json").unlink()
    else:
        current.unlink()
        current.symlink_to('../venvs/' + fix['stamp'])
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'current_generation_complete')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
