"""Tests for the job record declaration and its console script address rules."""
from pathlib import Path

import pytest

from clacoto.job_.job_record import JobRecord
from clacoto.job_.job_validate import job_validate_command


def test_job_record_defaults_and_validates_every_field():
    """A valid record keeps its defaults; a path or bad field is refused."""
    record = JobRecord(name='nightly', title='Nightly check', command='nightly-check')
    assert record.args == () and record.schedule == '' and record.timeout == 60
    assert JobRecord(name='a', title='A', command='a', args=['--x'], schedule='every 5 min',
                     timeout=5).args == ('--x',)
    bad = [
        {'command': '/usr/local/bin/nightly'},
        {'command': '../nightly'},
        {'command': 'python3'},
        {'command': 'nightly.py'},
        {'name': 'bad/name'},
        {'title': '   '},
        {'args': 'not-a-tuple'},
        {'args': ['']},
        {'schedule': 'weekly 1'},
        {'timeout': 0},
    ]
    base = {'name': 'nightly', 'title': 'Nightly check', 'command': 'nightly-check'}
    for change in bad:
        with pytest.raises(ValueError):
            JobRecord(**{**base, **change})


def test_job_command_accepts_the_current_link_and_refuses_a_missing_script(tmp_path):
    """The validator follows `venvs/current` and names a missing console script."""
    runtime = tmp_path / 'data'
    stamp = runtime / 'venvs' / 'v1'
    script = stamp / 'bin' / 'nightly-check'
    script.parent.mkdir(parents=True)
    script.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    script.chmod(0o755)
    current = runtime / 'venvs' / 'current'
    current.symlink_to(stamp.name, target_is_directory=True)
    accepted = str(current / 'bin' / 'nightly-check')
    assert job_validate_command([accepted, '--arg']) == [accepted, '--arg']
    missing = str(current / 'bin' / 'missing-check')
    with pytest.raises(ValueError) as bad:
        job_validate_command([missing])
    assert 'missing' in str(bad.value) and missing in str(bad.value)
    assert Path(accepted).exists() and current.is_symlink()


def test_core_declares_the_jobs_entry_point_and_an_empty_list():
    """The core's job list is registered under clacoto.jobs exactly like the other groups."""
    import tomllib
    from clacoto.job_.job import JOBS
    assert JOBS == []
    root = Path(__file__).resolve().parents[3]
    pyproject = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))
    jobs = pyproject['project']['entry-points']['clacoto.jobs']
    assert jobs['clacoto'] == 'clacoto.job_.job:JOBS'
    assert 'Registry: clacoto.job_.job:JOBS' in (root / 'src/clacoto/job_/job.py').read_text(
        encoding='utf-8')
