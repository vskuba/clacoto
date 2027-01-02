"""Tests of the person's own job schedules: read, set, reset, refusals and the scheduler rule.

Search: own job schedule tests, job-schedules.json tests, person schedule scheduler tests.
"""
import json
import stat
import time

from clacoto.job_.job_own_schedule import (job_own_schedule_get, job_own_schedule_read,
                                           job_own_schedule_set)
from clacoto.job_.job_scheduler import JobScheduler
from clacoto.job_.job_store import job_store_read, job_store_update


def test_read_missing_or_malformed_file_is_empty(tmp_path):
    """A missing file, broken JSON and malformed entries all read as no overrides."""
    path = tmp_path / 'jobs.json'
    assert job_own_schedule_read(str(path)) == {}
    assert job_own_schedule_get('owner', 'j', str(path)) == ''
    own = path.with_name('job-schedules.json')
    own.write_text('{not json', encoding='utf-8')
    assert job_own_schedule_read(str(path)) == {}
    own.write_text(json.dumps({'owner': {'j': {'schedule': 'weekly', 't': 1}}}),
                   encoding='utf-8')
    assert job_own_schedule_read(str(path)) == {}
    own.write_text(json.dumps({'owner': {'j': {'schedule': 'every 5 min', 't': 'x'}}}),
                   encoding='utf-8')
    assert job_own_schedule_read(str(path)) == {}


def test_set_writes_the_file_moves_next_due_and_leaves_a_running_run(tmp_path):
    """A valid person schedule lands in the file at 0600 and moves next_due; running stays."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(running=True, next_due=999.0))
    answer = job_own_schedule_set('owner', 'j', '  every   10 min ', now=100.0,
                                  store_path=str(path))
    assert answer == {'ok': True, 'error': '', 'schedule': 'every 10 min', 'next_due': 700.0}
    own = path.with_name('job-schedules.json')
    assert stat.S_IMODE(own.stat().st_mode) == 0o600
    raw = json.loads(own.read_text(encoding='utf-8'))
    assert raw == {'owner': {'j': {'schedule': 'every 10 min', 't': 100.0}}}
    assert job_own_schedule_get('owner', 'j', str(path)) == 'every 10 min'
    stored = job_store_read(path)['owner']['j']
    assert stored['next_due'] == 700.0 and stored['running'] is True
    assert stored['runs'] == [] and stored['schedule'] == 'every 5 min'
    assert 'description' not in stored


def test_reset_returns_the_job_to_its_declared_schedule(tmp_path):
    """An empty schedule removes the override and recomputes next_due from the declared schedule."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=999.0))
    job_own_schedule_set('owner', 'j', 'every 10 min', now=100.0, store_path=str(path))
    answer = job_own_schedule_set('owner', 'j', '', now=200.0, store_path=str(path))
    assert answer == {'ok': True, 'error': '', 'schedule': 'every 5 min', 'next_due': 500.0}
    assert job_own_schedule_read(str(path)) == {}
    assert job_own_schedule_get('owner', 'j', str(path)) == ''
    assert job_store_read(path)['owner']['j']['next_due'] == 500.0


def test_refusals_leave_the_file_and_the_store_untouched(tmp_path):
    """Unknown jobs, jobs without a schedule, empty text and broken text are refused clearly."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=999.0))
    _put(path, _job(name='manual', schedule='', next_due=None))
    before = path.read_text(encoding='utf-8')
    for owner, name, text, words in (
            ('owner', 'j', 'weekly', 'schedule must be'),
            ('owner', 'j', '   ', 'schedule must not be empty'),
            ('owner', 'j', 42, 'schedule must be text'),
            ('owner', 'missing', 'every 5 min', 'job not found'),
            ('owner', 'manual', 'every 5 min', 'job has no schedule'),
            ('owner', 'manual', '', 'job has no schedule')):
        answer = job_own_schedule_set(owner, name, text, now=100.0, store_path=str(path))
        assert answer['ok'] is False and words in answer['error'], answer
        assert answer['next_due'] is None and answer['schedule'] == ''
    assert path.read_text(encoding='utf-8') == before
    assert not path.with_name('job-schedules.json').exists()


def test_scheduler_uses_the_person_schedule_and_advances_on_it(tmp_path):
    """The person's schedule wins over the declared one and over time_setting in every pass."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(schedule='every 5 min', next_due=100.0, time_setting='some.time'))
    job_own_schedule_set('owner', 'j', 'every 10 min', now=50.0, store_path=str(path))
    calls = []

    def execute(job, now=None):
        calls.append(now())
        return {'start': 700.0, 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}

    scheduler = JobScheduler(now=lambda: 700.0, poll_s=0.01, store_path=str(path),
                             execute=execute, apply_result=_no_apply,
                             script_events=_no_script,
                             setting_get=lambda key: '05:00')
    assert scheduler.tick() == [{'owner': 'owner', 'name': 'j'}]
    _wait_gone(scheduler)
    assert job_store_read(path)['owner']['j']['next_due'] == 1250.0
    assert calls == [700.0]


def test_scheduler_uses_the_own_schedule_when_next_due_is_missing(tmp_path):
    """A person's schedule gives a missing next_due its first due time even without a declared one."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(schedule='', next_due=None))
    own = path.with_name('job-schedules.json')
    own.write_text(json.dumps({'owner': {'j': {'schedule': 'every 10 min', 't': 1.0}}}),
                   encoding='utf-8')
    scheduler = JobScheduler(now=lambda: 100.0, poll_s=0.01, store_path=str(path))
    assert scheduler.tick() == []
    assert job_store_read(path)['owner']['j']['next_due'] == 700.0


def test_api_update_keeps_next_due_when_the_person_schedule_is_in_force(tmp_path):
    """An API update recomputes next_due from the effective schedule, not the declared one."""
    from types import SimpleNamespace
    from clacoto.api_.api_handlers import api_handlers_jobs_create
    path = tmp_path / 'jobs.json'
    script = tmp_path / 'job.sh'
    script.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    script.chmod(0o700)
    _put(path, _job(command=[str(script)], next_due=700.0))
    job_own_schedule_set('owner', 'j', 'every 10 min', now=50.0, store_path=str(path))
    request = SimpleNamespace(
        owner='owner', now=100.0, service=SimpleNamespace(jobs=SimpleNamespace(store_path=str(path))),
        json={'name': 'j', 'title': 'Changed', 'schedule': 'every 7 min'})
    status, body = api_handlers_jobs_create(request)
    assert status == 200 and body['ok'] is True
    stored = job_store_read(path)['owner']['j']
    assert stored['schedule'] == 'every 7 min'
    assert stored['next_due'] == 650.0
    assert job_store_read(path)['owner']['j']['runs'] == []


def test_job_record_description_is_not_stored_and_validates(tmp_path):
    """The declared description lives on JobRecord only; bad descriptions are refused."""
    import pytest
    from clacoto.job_.job_record import JobRecord, job_record_descriptions
    record = JobRecord(name='nightly', title='Nightly', command='nightly-check',
                       description='Runs the nightly check. Reports one line.')
    assert record.description == 'Runs the nightly check. Reports one line.'
    for bad in ({'description': 'One. Two. Three.'}, {'description': 'x' * 501},
                {'description': 7}):
        with pytest.raises(ValueError):
            JobRecord(name='nightly', title='Nightly', command='nightly-check', **bad)
    import types
    fake = types.SimpleNamespace(
        job_record_discover=lambda with_owners=False: {'owners': {'nightly-pkg': [record]}})
    original = __import__('clacoto.job_.job_record', fromlist=['job_record_discover'])
    original.job_record_discover, saved = fake.job_record_discover, original.job_record_discover
    try:
        assert job_record_descriptions() == {'nightly-pkg': {
            'nightly': 'Runs the nightly check. Reports one line.'}}
    finally:
        original.job_record_discover = saved


def _job(**over):
    """Build a job record; deliberately duplicated local helper for this test family."""
    job = {'name': 'j', 'owner': 'owner', 'title': 'Job', 'command': ['/bin/sh'],
           'schedule': 'every 5 min', 'timeout': 5, 'created': 1.0, 'updated': 1.0,
           'next_due': 100.0, 'runs': [], 'failing': False, 'last_failure': '',
           'last_start': None, 'last_status': ''}
    job.update(over)
    return job


def _put(path, job):
    """Store one job on a scratch path; deliberately duplicated local helper."""
    def change(records):
        records.setdefault(job['owner'], {})[job['name']] = dict(job)
        return True, True
    job_store_update(change, str(path))


def _no_apply(owner, name, result, journal_path='', now=None, expected_created=None,
              store_path=''):
    """A no-op result applier for the scheduler; deliberately duplicated local helper."""
    return {'stored': True, 'event_ids': []}


def _no_script(owner, result, journal_path='', now=None):
    """No script events for the scheduler; deliberately duplicated local helper."""
    return []


def _wait_gone(scheduler, owner='owner', name='j', timeout=5.0):
    """Wait for a run to finish; deliberately duplicated local helper."""
    limit = time.time() + timeout
    while time.time() < limit:
        if not scheduler.running(owner, name):
            return
        time.sleep(0.005)
    raise AssertionError('job run did not finish')
