"""Tests for the `release_rule_bak_units` release rule: a good case and a breaking case.

Search: release_rule_bak_units tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *




def test_no_bak_units_breaks(tmp_path, monkeypatch):
    """A `*.bak` file beside a unit stops the machine lint."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _write(fix['units'] / 'svc.service.bak.20260101-120000', 'old\n')
    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_bak_units')

def test_no_bak_units_ignores_backups_of_foreign_units(tmp_path, monkeypatch):
    """A backup beside a unit we do not declare or replace is not our finding."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    _write(fix['units'] / 'other-product.service.bak.20260101-120000', 'old\n')

    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def test_no_bak_units_stops_for_a_replaced_unit_backup(tmp_path, monkeypatch):
    """A backup of a unit named in `replaces` is still a backup beside our units."""
    fix = _service_machine(tmp_path)
    _unit_env(monkeypatch, fix)
    payload = dict(fix['payload'])
    payload['services'] = {'records': [{
        'name': 'svc', 'command': 'svc-cli', 'schedule': '',
        'replaces': ['legacy.service']}]}
    _rewrite_release(fix, payload)
    _write(fix['units'] / 'legacy.service.bak', 'old\n')

    _assert_stop(deploy_lint(machine=True, data_dir=str(fix['data']),
                             claude_home=str(fix['claude'])), 'no_bak_units')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
