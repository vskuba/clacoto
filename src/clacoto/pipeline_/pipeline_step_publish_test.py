"""Tests for the publish pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.pipeline_ import pipeline_step_publish as step
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def test_publish_without_repo_skips_no_repo(monkeypatch):
    """A caller-updated copy set skips publish without a repository."""
    marked = []
    monkeypatch.setattr(step.deploy_ship_release, '_ship_after_mark',
                        lambda *args: marked.append(args))
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_publish(_run())
    assert bad.value.reason == 'no_repo'
    assert marked


def test_publish_dry_run_shows_the_commands(monkeypatch):
    """A dry-run publish records the two claude plugin commands and skips."""
    monkeypatch.setattr(step, 'deploy_plugin_identity',
                        lambda main: {'plugin_repo': True, 'key': 'demo@demo',
                                      'version': '1', 'marketplace': 'demo'})
    monkeypatch.setattr(step, 'deploy_plugin_installed_info',
                        lambda main, home: {'installed': True, 'commit': 'old', 'version': '',
                                            'home': home})
    run = _run(main='/repo', dry_run=True)
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_publish(run)
    assert bad.value.reason == 'dry-run'
    assert run.res['commands'][0].startswith('claude plugin marketplace update')


def test_publish_update_failure_keeps_its_own_error(monkeypatch):
    """A red claude plugin update is plugin_update_failed with the short error line."""
    monkeypatch.setattr(step, 'deploy_plugin_identity',
                        lambda main: {'plugin_repo': True, 'key': 'demo@demo',
                                      'version': '1', 'marketplace': 'demo'})
    monkeypatch.setattr(step, 'deploy_plugin_installed_info',
                        lambda main, home: {'installed': True, 'commit': 'old', 'version': '',
                                            'home': home})
    monkeypatch.setattr(step, 'deploy_integrate_shared_run',
                        lambda *args, **kwargs: {'rc': 1, 'timeout': False, 'out': 'bad'})
    run = _run(main='/repo')
    with pytest.raises(PipelineStop) as bad:
        step.pipeline_step_publish(run)
    assert bad.value.reason == 'plugin_update_failed'
    assert run.failure_row['error'] == 'demo@demo: claude plugin marketplace update failed'


def test_publish_success_reports_the_installed_commit(monkeypatch):
    """A green publish verifies the new commit and returns its detail line."""
    infos = iter([
        {'installed': True, 'commit': 'old', 'version': '', 'home': '/home'},
        {'installed': True, 'commit': 'abc123456789', 'version': '', 'home': '/home'},
    ])
    monkeypatch.setattr(step, 'deploy_plugin_identity',
                        lambda main: {'plugin_repo': True, 'key': 'demo@demo',
                                      'version': '1', 'marketplace': 'demo'})
    monkeypatch.setattr(step, 'deploy_plugin_installed_info',
                        lambda main, home: next(infos))
    monkeypatch.setattr(step, 'deploy_integrate_shared_run',
                        lambda *args, **kwargs: {'rc': 0, 'timeout': False, 'out': ''})
    monkeypatch.setattr(step, 'deploy_plugin_cache_sweep',
                        lambda claude_home=None, apply=False: {'dropped': []})
    monkeypatch.setattr(step.deploy_ship_release, '_ship_after_mark', lambda *args: None)
    run = _run(main='/repo', head='abc123456789')
    assert step.pipeline_step_publish(run) == 'demo@demo installed at commit abc123456789'


def _run(**changes):
    """A publish step run with no skip marks and an empty result."""
    base = SimpleNamespace(
        res={'commands': [], 'steps': []}, log=SimpleNamespace(write=lambda line: None),
        main='', head='abc', claude_home='', dry_run=False, profile={},
        data_dir='/tmp/data', payload={'stamp': 'new'}, skip_steps={}, failure_row=None)
    for key, value in changes.items():
        setattr(base, key, value)
    return base
