"""Tests for the release-list pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_manifest as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_list_empty_release_stops_release_empty(monkeypatch):
    """No packages and no repository is release_empty."""
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_prepare',
                        lambda *args: {'merged': []})
    run = SimpleNamespace(
        data_dir='/data', main='', head='abc', res={'error': '', 'release': {}, 'steps': []},
        claude_home='', update=False)
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_manifest(run)
    assert bad.value.reason == 'release_empty'


def test_list_pinned_library_ends_green_without_rows(monkeypatch):
    """An installed consumer pinning another library revision ends the list early."""
    prepared = {'merged': [{'name': 'core'}], 'payload': {'stamp': 'new'},
                'stamp': 'new', 'release_path': '/tmp/new.json', 'state': 'from_start',
                'previous_stamp': '', 'existing': {}, 'roots': {}}
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_prepare',
                        lambda *args: prepared)
    monkeypatch.setattr(step, '_ship_pinned_consumer_conflicts',
                        lambda *args: [{'key': 'demo'}])
    monkeypatch.setattr(step, '_ship_pinned_library_line', lambda *args: 'pinned line')
    run = SimpleNamespace(
        data_dir='/data', main='', head='abc', res={'error': '', 'release': {}, 'steps': []},
        claude_home='', update=False, log=SimpleNamespace(write=lambda line: None),
        dry_run=False, roots=[], skip_steps={})
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_manifest(run)
    assert bad.value.reason == 'pinned_library'
    assert run.pinned_library is True
    assert run.res['next'] == 'pinned line'


def test_list_dry_run_sets_skip_marks_and_plan(monkeypatch):
    """A clean dry run records the release-list command and the dry-run skip rows."""
    prepared = {'merged': [{'name': 'core'}], 'payload': {'stamp': 'new', 'packages': []},
                'stamp': 'new', 'release_path': '/tmp/new.json', 'state': 'from_start',
                'previous_stamp': '', 'existing': {}, 'roots': {}}
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_prepare',
                        lambda *args: prepared)
    monkeypatch.setattr(step, '_ship_pinned_consumer_conflicts', lambda *args: [])
    monkeypatch.setattr(step, '_ship_check_ranges', lambda roots, merged: '')
    monkeypatch.setattr(step, '_ship_dry_run_unit_plan', lambda *args: (
        {'write': ['demo.service'], 'replace': [], 'remove': [], 'restart': [], 'next': []}, ''))
    run = SimpleNamespace(
        data_dir='/data', main='', head='abc',
        res={'error': '', 'release': {}, 'steps': [], 'commands': [], 'next': ''},
        claude_home='', update=False, log=SimpleNamespace(write=lambda line: None),
        dry_run=True, roots=[], skip_steps={})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_manifest(run)
    assert bad.value.reason == 'dry-run'
    assert run.skip_steps['check'][0] == 'dry-run'
    assert any('write release list' in one for one in run.res['commands'])


def test_list_live_state_marks_all_later_steps(monkeypatch):
    """An already-live release skips build through publish and still cleans up."""
    prepared = {'merged': [{'name': 'core'}], 'payload': {'stamp': 'new', 'result': 'live'},
                'stamp': 'new', 'release_path': '/tmp/new.json', 'state': 'live',
                'previous_stamp': '', 'existing': {}, 'roots': {}, 'dropped': []}
    monkeypatch.setattr(step.deploy_ship_release, '_ship_release_prepare',
                        lambda *args: prepared)
    monkeypatch.setattr(step, '_ship_pinned_consumer_conflicts', lambda *args: [])
    run = SimpleNamespace(
        data_dir='/data', main='', head='abc',
        res={'error': '', 'release': {}, 'steps': []},
        claude_home='', update=False, log=SimpleNamespace(write=lambda line: None),
        dry_run=False, roots=[], skip_steps={})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_manifest(run)
    assert bad.value.reason == 'already_live'
    assert run.skip_steps['build'][0] == 'already_live'
    assert run.skip_steps['publish'][0] == 'already_done'
