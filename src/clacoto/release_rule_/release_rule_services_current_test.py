"""Tests for the `release_rule_services_current` release rule: a good case and a breaking case.

Search: release_rule_services_current tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *
import clacoto.release_rule_.release_rule_service_live as dm

import json
import pytest



def test_services_run_current_good(tmp_path, monkeypatch):
    """A console-script shebang in the active generation is current, not another environment."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [
        f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python',
        f'{fix["data"]}/venvs/current/bin/svc-cli', 'serve',
        f'--python={fix["data"]}/venvs/{fix["stamp"]}/bin/python'])
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))

def test_services_run_current_good_with_only_the_active_generation_path(tmp_path, monkeypatch):
    """A process pointing at the generation current resolves to is current even without the link text."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                         claude_home=str(fix['claude'])))

@pytest.mark.parametrize('case', [
    'unit_old', 'unit_foreign', 'process_old', 'process_mixed_old', 'missing_unit',
    'inactive', 'settings_old', 'command_old', 'undeclared_data_old', 'current_old',
    'missing_timer', 'replaces_old',
])
def test_services_run_current_breaks(tmp_path, monkeypatch, case):
    """Checks services run current breaks."""
    schedule = 'hourly' if case == 'missing_timer' else ''
    fix = _service_machine(tmp_path, schedule=schedule)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    old = f'{fix["data"]}/venvs/0.1.0@old/bin/python'
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/current/bin/python', '-m', 'svc'])
    if case == 'unit_old':
        _write(fix['units'] / 'svc.service', f'[Service]\nExecStart={old} -m svc\n')
    elif case == 'unit_foreign':
        _write(fix['units'] / 'svc.service',
               '[Service]\nExecStart=$HOME/.local/share/other/venv/bin/python -m svc\n')
    elif case == 'current_old':
        _write(fix['units'] / 'svc.service',
               f'[Service]\nExecStart={fix["data"]}/venvs/current-old/bin/python -m svc\n')
    elif case == 'process_old':
        _patch_service(monkeypatch, [old, '-m', 'svc'])
    elif case == 'process_mixed_old':
        _patch_service(monkeypatch, [
            old, f'{fix["data"]}/venvs/current/bin/svc-cli', 'serve'])
    elif case == 'missing_unit':
        (fix['units'] / 'svc.service').unlink()
    elif case == 'inactive':
        monkeypatch.setattr(dm, 'systemd_status_get',
                            lambda unit, user=True: {'state': 'inactive', 'pid': 0})
    elif case == 'settings_old':
        _write(fix['claude'] / 'settings.json',
               json.dumps({'plugins': {'options': {'PYTHON': old}}}))
    elif case == 'command_old':
        _write(fix['claude'] / 'commands' / 'run.md', f'Run {old} -m svc\n')
    elif case == 'undeclared_data_old':
        _write(fix['units'] / 'other.service', f'[Service]\nExecStart={old} -m other\n')
    elif case == 'replaces_old':
        payload = dict(fix['payload'])
        payload['services'] = {'records': [{
            'name': 'svc', 'command': 'svc-cli', 'schedule': '',
            'replaces': ['legacy.service']}]}
        _rewrite_release(fix, payload)
        _write(fix['units'] / 'legacy.service',
               f'[Service]\nExecStart={old} -m legacy\n')
    else:
        pass
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    _assert_stop(res, 'services_run_current')

def test_services_run_current_stops_when_the_process_generation_cannot_be_told(
        tmp_path, monkeypatch):
    """A command line saying venvs/current is not evidence when /proc cannot name the generation."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/current/bin/python', '-m', 'svc'])
    monkeypatch.setattr(dm, '_lint_process_generation', lambda pid, data, cmdline: None)

    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))

    _assert_stop(res, 'services_run_current')

def test_services_run_current_ignores_foreign_unit_settings_and_commands(tmp_path, monkeypatch):
    """Checks files outside the declared or data-directory scope vanish from the report."""
    fix = _service_machine(tmp_path)
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    _patch_service(monkeypatch, [f'{fix["data"]}/venvs/{fix["stamp"]}/bin/python', '-m', 'svc'])
    foreign = '/home/other-product/.venv/bin/python'
    _write(fix['units'] / 'foreign.service', f'[Service]\nExecStart={foreign} -m foreign\n')
    _write(fix['claude'] / 'settings.json',
           json.dumps({'plugins': {'options': {'PYTHON': foreign}}}))
    _write(fix['claude'] / 'commands' / 'run.md', f'Run {foreign} -m foreign\n')
    _assert_ok(deploy_lint(machine=True, data_dir=str(fix['data']),
                           claude_home=str(fix['claude'])))

def test_services_run_current_scheduled_good(tmp_path, monkeypatch):
    """Checks a scheduled service is checked by its timer, not by a persistent process."""
    fix = _service_machine(tmp_path, schedule='hourly')
    _write(fix['units'] / 'svc.timer',
           '[Timer]\nOnCalendar=hourly\nUnit=svc.service\n')
    monkeypatch.setenv('CLACOTO_SERVICE_UNIT_DIR', str(fix['units']))
    monkeypatch.setattr(dm, 'systemd_status_get',
                        lambda unit, user=True: {'state': 'inactive', 'pid': 0})
    res = deploy_lint(machine=True, data_dir=str(fix['data']),
                      claude_home=str(fix['claude']))
    assert _rule(res, 'services_run_current')['status'] == 'ok'

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
