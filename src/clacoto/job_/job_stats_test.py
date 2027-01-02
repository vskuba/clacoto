"""Tests for the job statistics card: every field, the last run, the fresh running flag.

Search: job stats tests, meta jobs fields, job running flag stats.
"""
from clacoto.job_.job_stats import job_stats_collect
from clacoto.job_.job_store import job_store_update


def test_job_stats_carries_the_whole_card_and_last_run(tmp_path):
    """The model card has the definition, next due, failure flag, last run facts and runs."""
    path = tmp_path / 'jobs.json'
    run = {'start': 10.0, 'seconds': 2.5, 'status': 'failed', 'summary': 'boom'}
    _put(path, {'name': 'nightly', 'owner': 'alice', 'title': 'Nightly',
                'command': ['/bin/true'], 'schedule': 'every 5 min', 'timeout': 30,
                'created': 1.0, 'updated': 2.0, 'next_due': 100.0, 'runs': [run],
                'failing': True, 'last_failure': 'boom', 'last_start': 10.0,
                'last_status': 'failed', 'running': True})
    row = job_stats_collect(str(path))['alice/nightly']
    assert row == {
        'owner': 'alice', 'name': 'nightly', 'title': 'Nightly', 'description': '',
        'declared_schedule': 'every 5 min', 'own_schedule': '', 'schedule': 'every 5 min',
        'timeout': 30, 'command': ['/bin/true'], 'next_due': 100.0, 'running': True, 'last_start': 10.0,
        'last_status': 'failed', 'last_seconds': 2.5, 'last_summary': 'boom',
        'failing': True, 'declared': False, 'runs': [run],
    }


def test_job_stats_without_runs_has_empty_last_fields_and_runtime_override(tmp_path):
    """A job that never ran has no last run yet; a caller's runtime answer overrides storage."""
    path = tmp_path / 'jobs.json'
    _put(path, {'name': 'idle', 'owner': 'alice', 'title': 'Idle', 'command': ['/bin/true'],
                'schedule': '', 'timeout': 5, 'created': 1.0, 'updated': 1.0,
                'next_due': None, 'runs': [], 'failing': False, 'last_failure': '',
                'last_start': None, 'last_status': '', 'running': False})
    row = job_stats_collect(str(path))['alice/idle']
    assert row['last_start'] is None and row['last_status'] == ''
    assert row['last_seconds'] is None and row['last_summary'] == ''
    assert row['running'] is False
    assert job_stats_collect(str(path), running=lambda owner, name: True)['alice/idle']['running'] is True
    assert job_stats_collect(str(path), running={'alice/idle': True})['alice/idle']['running'] is True


def _put(path, job):
    def change(records):
        records.setdefault(job['owner'], {})[job['name']] = job
        return True, True
    job_store_update(change, str(path))
