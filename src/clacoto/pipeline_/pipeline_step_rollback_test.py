"""Tests for the rollback pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_rollback as step
from clacoto.pipeline_.pipeline import PipelineStop


def test_rollback_without_previous_is_unavailable(monkeypatch):
    """No previous generation makes the rollback row rollback_unavailable."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_rollback(_run(''))
    assert bad.value.reason == 'rollback_unavailable'


def test_rollback_switch_failure_is_reported(monkeypatch):
    """A failed rollback switch is a rollback_failed stop."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_switch',
                        lambda data_dir, stamp: {'ok': False, 'error': 'red'})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_rollback(_run('old'))
    assert bad.value.reason == 'rollback_failed'


def test_rollback_success_marks_the_release_rolled_back(monkeypatch):
    """A good rollback returns its line and records the state on the release list."""
    marks = []
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark',
                        lambda *args: marks.append(args))
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_switch',
                        lambda data_dir, stamp: {'ok': True})
    monkeypatch.setattr(step.deploy_service_snapshot, '_ship_service_restore_snapshot',
                        lambda *args: '')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_event', lambda *args: None)
    monkeypatch.setattr(step.deploy_ship_release, '_ship_read_release', lambda path: {})
    run = _run('old')
    detail = step.pipeline_step_rollback(run)
    assert detail.startswith('rolled back to old:')
    assert run.res['release']['result'] == 'rolled_back'
    assert marks[-1][2] == 'rolled_back'


def _run(previous, res=None, payload=None, restore_error=''):
    """A rollback run with a minimal release result."""
    return SimpleNamespace(
        res=res if res is not None else {'release': {}, 'steps': [], 'error': ''},
        log=SimpleNamespace(write=lambda line: None), main='', data_dir='/tmp/data',
        payload=payload if payload is not None else {'stamp': 'new', 'packages': []},
        claude_home='', rollback_previous=previous, rollback_reason='post-switch step failed',
        profile={})
