"""Tests for the `release_rule_service_health` release rule: a good case and a breaking case.

Search: release_rule_service_health tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_service_health as dm




def test_service_health_live_good(tmp_path, monkeypatch):
    """A ported service answers 200 with its name and the installed runtime version."""
    fix = _live_service_machine(tmp_path, port=18997)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, 'systemd_service_record_health_ask', lambda record: {
        'ok': True, 'status': 200, 'url': 'http://127.0.0.1:18997/health', 'reason': '',
        'json': {'service': 'clacoto-svc', 'version': '0.2.0'}})
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def test_service_health_live_breaks(tmp_path, monkeypatch):
    """A health answer other than 200 stops the machine lint with the real reason."""
    fix = _live_service_machine(tmp_path, port=18997)
    _live_patch_service(fix, monkeypatch)
    monkeypatch.setattr(dm, 'systemd_service_record_health_ask', lambda record: {
        'ok': False, 'status': 503, 'url': 'http://127.0.0.1:18997/health',
        'reason': 'HTTP 503'})
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'service_health_live')
    assert any('HTTP 503' in one['fact']
               for one in _rule(res, 'service_health_live')['findings'])

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
