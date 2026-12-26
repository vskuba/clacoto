"""Tests for the check pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_checker as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_check_dry_run_skips():
    """A dry run skips the environment check with the dry-run reason."""
    run = SimpleNamespace(skip_steps={}, dry_run=True, payload={'stamp': 'new'})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_checker(run)
    assert bad.value.reason == 'dry-run'


def test_check_environment_failure_is_check_failed(monkeypatch):
    """A red environment check fails the check row with check_failed."""
    monkeypatch.setattr(step.deploy_service_live, '_ship_check_environment',
                        lambda *args: ('red', []))
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    run = SimpleNamespace(
        skip_steps={}, dry_run=False, env_python='/py', payload={'stamp': 'new'},
        profile={}, main='', log=None, claude_home='', data_dir='/tmp/data',
        res={'error': '', 'release': {}})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_checker(run)
    assert bad.value.reason == 'check_failed'


def test_check_success_snapshots_and_marks_checked(monkeypatch):
    """A good check stores the records and snapshot and returns the detail line."""
    record = SimpleNamespace(name='demo', timer=False, schedule='', replaces=[])
    monkeypatch.setattr(step.deploy_service_live, '_ship_check_environment',
                        lambda *args: ('', [record]))
    monkeypatch.setattr(step.deploy_service_live, '_ship_installed_launcher_check',
                        lambda *args: '')
    monkeypatch.setattr(step.deploy_service, '_ship_dropin_check', lambda records: '')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_current_python', lambda data: '/old')
    monkeypatch.setattr(step.deploy_package_checks, 'deploy_package_checks_step',
                        lambda *args: {'error': '', 'checks': []})
    monkeypatch.setattr(step.deploy_ship_release, '_ship_current_stamp', lambda data: '')
    monkeypatch.setattr(step.deploy_service_snapshot, '_ship_service_snapshot',
                        lambda *args, **kwargs: ({'demo.service': {}}, ''))
    monkeypatch.setattr(step.deploy_service, '_ship_record_payload', lambda record: {'name': 'demo'})
    marks = []
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark',
                        lambda *args: marks.append(args))
    monkeypatch.setattr(step.deploy_service_live, '_ship_check_detail',
                        lambda *args: 'checked detail')
    run = SimpleNamespace(
        skip_steps={}, dry_run=False, env_python='/py', payload={'stamp': 'new'},
        profile={}, main='', log=None, claude_home='', data_dir='/tmp/data',
        res={'error': '', 'release': {}})
    assert step.pipeline_step_checker(run) == 'checked detail'
    assert run.payload['services']['records'] == [{'name': 'demo'}]
    assert marks[-1][2] == 'checked'
