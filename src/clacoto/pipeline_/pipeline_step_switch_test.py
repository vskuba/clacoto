"""Tests for the switch pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_switch as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_switch_skips_when_the_predecided_reason_is_set():
    """A dry-run or resume skip row carries the stored reason and detail."""
    run = SimpleNamespace(skip_steps={'switch': ('dry-run', 'current -> new')})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_switch(run)
    assert bad.value.reason == 'dry-run'


def test_switch_previous_generation_missing_stops(monkeypatch, tmp_path):
    """A previous release without its venv directory stops with previous_missing."""
    (tmp_path / 'releases').mkdir()
    (tmp_path / 'releases' / 'old.json').write_text('{}', encoding='utf-8')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    run = SimpleNamespace(
        skip_steps={}, main='', data_dir=tmp_path, payload={'stamp': 'new'},
        stamp='new', previous_stamp='old', res={'release': {}, 'error': ''},
        lock_handle=None, profile={})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_switch(run)
    assert bad.value.reason == 'previous_missing'


def test_switch_lock_replaced_stops(monkeypatch):
    """Another release taking the lock makes the switch lock_replaced."""
    monkeypatch.setattr(step, '_ship_release_lock_still',
                        lambda handle, path: 'lock moved')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_mark', lambda *args: None)
    run = SimpleNamespace(
        skip_steps={}, main='', data_dir='/tmp/data', payload={'stamp': 'new'},
        stamp='new', previous_stamp='', res={'release': {}, 'error': ''},
        lock_handle=None, profile={})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_switch(run)
    assert bad.value.reason == 'lock_replaced'


def test_switch_success_points_the_release_at_the_new_stamp(monkeypatch):
    """A good switch records the previous stamp and returns the current line."""
    writes = []
    monkeypatch.setattr(step, '_ship_release_lock_still',
                        lambda handle, path: '')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_current_stamp',
                        lambda data: 'old')
    monkeypatch.setattr(step.deploy_ship_release, '_ship_write_release',
                        lambda data, payload: writes.append(payload.copy()))
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_switch',
                        lambda data, stamp: {'ok': True, 'previous': 'old'})
    monkeypatch.setattr(step.deploy_ship_release, '_ship_timeout',
                        lambda profile, kind: 999.0)
    run = SimpleNamespace(
        skip_steps={}, main='', data_dir='/tmp/data', payload={'stamp': 'new'},
        stamp='new', previous_stamp='old', res={'release': {}, 'error': ''},
        lock_handle=None, profile={})
    assert step.pipeline_step_switch(run) == 'current -> new (previous old)'
    assert run.res['release']['result'] == 'checked'
    assert run.switch_previous == 'old' and run.switched is True
    assert writes[-1]['previous'] == 'old'
