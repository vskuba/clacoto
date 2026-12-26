"""Tests for the restart pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_restart as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_restart_dry_run_skips_without_applying():
    """A dry run skips restart without touching systemd."""
    run = SimpleNamespace(skip_steps={}, dry_run=True, payload={}, records=[])
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_restart(run)
    assert bad.value.reason == 'dry-run'


def test_restart_failure_names_the_reason(monkeypatch):
    """An apply error is restart_failed; a timeout and record error get their own reasons."""
    monkeypatch.setattr(step.deploy_service_apply, '_ship_service_apply',
                        lambda *args: ([], 'service record bad'))
    run = SimpleNamespace(skip_steps={}, dry_run=False, res={'error': ''}, log=None,
                          main='', profile={}, data_dir='/data', payload={'stamp': 'new'})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_restart(run)
    assert bad.value.reason == 'service_records_failed'


def test_restart_timeout_names_restart_timeout(monkeypatch):
    """An apply error containing timed out is restart_timeout."""
    monkeypatch.setattr(step.deploy_service_apply, '_ship_service_apply',
                        lambda *args: ([], 'matrix restart timed out after 30 s'))
    run = SimpleNamespace(skip_steps={}, dry_run=False, res={'error': ''}, log=None,
                          main='', profile={}, data_dir='/data', payload={'stamp': 'new'})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_restart(run)
    assert bad.value.reason == 'restart_timeout'


def test_restart_without_services_is_not_declared(monkeypatch):
    """No records and no removed units skip restart as not_declared and mark it done."""
    marks = []
    monkeypatch.setattr(step.deploy_service_apply, '_ship_service_apply',
                        lambda *args: ([], ''))
    monkeypatch.setattr(step.deploy_service, '_ship_stored_services', lambda payload: {})
    monkeypatch.setattr(step.deploy_service, '_ship_records', lambda rows: [])
    monkeypatch.setattr(step.deploy_ship_release, '_ship_after_mark',
                        lambda *args: marks.append(args))
    run = SimpleNamespace(skip_steps={}, dry_run=False, res={'error': ''}, log=None,
                          main='', profile={}, data_dir='/data', payload={'stamp': 'new'})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_restart(run)
    assert bad.value.reason == 'not_declared'
    assert marks


def test_restart_success_returns_its_line(monkeypatch):
    """A restart reports how many services moved and marks the step done."""
    record = SimpleNamespace(name='demo', may_restart=True, schedule='', replaces=[])
    monkeypatch.setattr(step.deploy_service_apply, '_ship_service_apply',
                        lambda *args: ([record], ''))
    monkeypatch.setattr(step.deploy_service, '_ship_stored_services', lambda payload: {})
    monkeypatch.setattr(step.deploy_service, '_ship_records', lambda rows: [])
    monkeypatch.setattr(step.deploy_service, '_ship_units_leaving', lambda *args: ([], []))
    monkeypatch.setattr(step.deploy_ship_release, '_ship_after_mark', lambda *args: None)
    run = SimpleNamespace(skip_steps={}, dry_run=False, res={'error': ''}, log=None,
                          main='', profile={}, data_dir='/data', payload={'stamp': 'new'})
    assert step.pipeline_step_restart(run) == '1 service(s) restarted'


def test_restart_already_done_skip_uses_stored_reason(monkeypatch):
    """A pre-decided restart skip keeps its reason and detail."""
    monkeypatch.setattr(step.deploy_service, '_ship_stored_services', lambda payload: {})
    monkeypatch.setattr(step.deploy_service, '_ship_service_discover', lambda *args: ([], ''))
    run = _run(skip_steps={'restart': ('already_done', 'already done for this release')},
               dry_run=False, data_dir='/data', profile={}, log=None, main='')
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_restart(run)
    assert bad.value.reason == 'already_done'


def _run(**changes):
    """A restart run with minimal fields."""
    base = SimpleNamespace(skip_steps={}, dry_run=True, payload={}, records=[])
    for key, value in changes.items():
        setattr(base, key, value)
    return base
