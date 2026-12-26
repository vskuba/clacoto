"""Tests for the build pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_builder as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_build_dry_run_skips():
    """A dry run skips the build with the build dry-run line."""
    run = SimpleNamespace(skip_steps={}, dry_run=True, payload={'stamp': 'new'})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_builder(run)
    assert bad.value.reason == 'dry-run'


def test_build_range_error_stops_range_excluded():
    """A range error from the release list fails the build as range_excluded."""
    run = SimpleNamespace(skip_steps={}, dry_run=False, range_error='range red',
                          res={'error': ''})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_builder(run)
    assert bad.value.reason == 'range_excluded'
    assert run.res['error'] == 'range red'


def test_build_failure_is_build_failed(monkeypatch):
    """A builder error fails build with build_failed and keeps the log tail."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_timeout', lambda *args: 100.0)
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_build',
                        lambda data_dir, payload, timeout: {'ok': False, 'error': 'red',
                                                            'log': 'builder log'})
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    run = SimpleNamespace(
        skip_steps={}, dry_run=False, range_error='', main='', stamp='new', profile={},
        data_dir='/data', payload={'stamp': 'new'}, res={'error': '', 'release': {}},
        log=SimpleNamespace(write=lambda line: None))
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_builder(run)
    assert bad.value.reason == 'build_failed'
    assert bad.value.tail == 'builder log'


def test_build_success_remembers_the_python(monkeypatch):
    """A good build records its interpreter and returns the detail line."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_timeout', lambda *args: 100.0)
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_build',
                        lambda data_dir, payload, timeout: {'ok': True, 'python': '/new/py',
                                                            'detail': 'built new'})
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    run = SimpleNamespace(
        skip_steps={}, dry_run=False, range_error='', main='', stamp='new', profile={},
        data_dir='/data', payload={'stamp': 'new'}, res={'error': '', 'release': {}},
        log=SimpleNamespace(write=lambda line: None))
    assert step.pipeline_step_builder(run) == 'built new'
    assert run.env_python == '/new/py'
