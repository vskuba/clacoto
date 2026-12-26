"""Tests for the cleanup pipeline step."""
from types import SimpleNamespace
import pytest
from clacoto.deploy_ import deploy_ship_release
from clacoto.pipeline_ import pipeline_step_cleanup as step
from clacoto.pipeline_.pipeline import PipelineSkip


def test_cleanup_returns_the_old_generations_report(monkeypatch):
    """The cleanup step reports the old environments and writes its log lines."""
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_cleanup',
                        lambda data_dir, previous='': {
                            'ok': True, 'kept': ['new'], 'old': ['old'],
                            'sizes': {'old': 12}, 'line': 'move old'})
    run = _run()
    detail = step.pipeline_step_cleanup(run)
    assert detail == 'old: old (12 bytes); move old'
    assert '# release cleanup kept: new' in run.log.lines


def test_cleanup_reports_a_skipped_cleanup(monkeypatch):
    """A red cleanup report is a skipped row, not a failed release."""
    monkeypatch.setattr(step.deploy_ship_release, 'claude_plugin_venv_release_cleanup',
                        lambda data_dir, previous='': {'ok': False, 'error': 'busy'})
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_cleanup(_run())
    assert bad.value.reason == 'cleanup_skipped'


def test_dry_run_does_not_touch_cleanup():
    """A dry run skips cleanup without calling the plugin environment cleanup."""
    with pytest.raises(PipelineSkip) as bad:
        step.pipeline_step_cleanup(_run(dry_run=True))
    assert bad.value.reason == 'dry-run'


class _Log:
    """A log that keeps its lines."""

    def __init__(self):
        self.lines = []

    def write(self, line):
        """Keep one line."""
        self.lines.append(line)


def _run(**changes):
    """A cleanup step run with a nested log and empty result."""
    base = SimpleNamespace(
        res={'next': '', 'steps': []}, log=_Log(), data_dir='/tmp/data',
        payload={'previous': 'old'}, records=[], dry_run=False, pinned_library=False)
    for key, value in changes.items():
        setattr(base, key, value)
    return base
