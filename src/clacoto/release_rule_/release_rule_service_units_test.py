"""Tests for the `release_rule_service_units` release rule: a good case and a breaking case.

Search: release_rule_service_units tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_service_unit_installed_good(tmp_path, monkeypatch):
    """The installed unit and timer equal the text rendered from the release record."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def test_service_unit_installed_breaks(tmp_path, monkeypatch):
    """A missing installed unit stops the machine lint."""
    fix = _live_service_machine(tmp_path)
    _live_patch_service(fix, monkeypatch)
    (fix['units'] / 'clacoto-svc.service').unlink()
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_unit_installed')
    assert any('is missing' in one['fact']
               for one in _rule(res, 'service_unit_installed')['findings'])

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
