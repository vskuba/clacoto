"""Tests for the live-check pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_live as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_live_check_dry_run_skips():
    """A dry run skips the live probe without touching the machine."""
    run = SimpleNamespace(skip_steps={}, dry_run=True)
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_live(run)
    assert bad.value.reason == 'dry-run'


def test_live_check_red_stops_with_its_reason(monkeypatch):
    """A red live probe stops the live-check step with live_check_red."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_current_python', lambda data: '/py')
    monkeypatch.setattr(step.deploy_service_live, '_ship_environment_probe',
                        lambda *args, **kwargs: 'red')
    run = SimpleNamespace(skip_steps={}, dry_run=False, data_dir='/data', main='', profile={},
                          records=[], payload={}, res={'error': ''}, log=None)
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_live(run)
    assert bad.value.reason == 'live_check_red'


def test_live_check_success_returns_detail_and_marks(monkeypatch):
    """A green live check reports the installed version and marks live_check done."""
    marks = []
    monkeypatch.setattr(step.deploy_ship_release, '_ship_current_python', lambda data: '/py')
    monkeypatch.setattr(step.deploy_service_live, '_ship_environment_probe',
                        lambda *args, **kwargs: '')
    monkeypatch.setattr(step.deploy_service_live, '_ship_service_live',
                        lambda *args, **kwargs: ('', ['old.service']))
    monkeypatch.setattr(step.deploy_service_live, '_ship_check_detail',
                        lambda env, records: 'new environment')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_after_mark',
                        lambda *args: marks.append(args))
    run = SimpleNamespace(skip_steps={}, dry_run=False, data_dir='/data', main='',
                          profile={}, records=[], payload={}, res={'error': ''}, log=None)
    assert step.pipeline_step_live(run) == 'new environment; still old: old.service'
    assert marks


def test_live_check_skip_row_uses_the_skip_reason():
    """A pre-decided skip row carries the stored reason and detail."""
    run = _run(skip_steps={'live_check': ('already_done', 'already done for this release')})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_live(run)
    assert bad.value.reason == 'already_done'


def _run(**changes):
    """A live-check run with minimal fields."""
    base = SimpleNamespace(skip_steps={}, dry_run=True)
    for key, value in changes.items():
        setattr(base, key, value)
    return base
