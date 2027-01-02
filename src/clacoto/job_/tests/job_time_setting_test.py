"""Time-setting tests: a setting moves a daily job's next due time on each poll.

Search: job time setting tests, daily time setting scheduler, time_setting moves next due
"""
import time
from datetime import datetime, timedelta

from clacoto.job_.job_record import JobRecord
from clacoto.job_.job_scheduler import JobScheduler
from clacoto.job_.job_store import job_store_read, job_store_update


def test_record_time_setting_defaults_and_validates(tmp_path):
    """JobRecord carries `time_setting`, default empty; a bad key name is refused."""
    record = JobRecord(name='inspect', title='Inspect', command='inspect-overview')
    assert record.time_setting == ''
    record = JobRecord(name='inspect', title='Inspect', command='inspect-overview',
                       schedule='daily 04:00', time_setting='overview.inspect_time')
    assert record.time_setting == 'overview.inspect_time'
    import pytest
    with pytest.raises(ValueError):
        JobRecord(name='inspect', title='Inspect', command='inspect-overview',
                  time_setting='not a key')


def test_setting_change_moves_future_next_due_and_runs_at_new_time(tmp_path):
    """A setting change from 04:00 to 05:00 moves the future next_due; the job runs at 05:00."""
    path = tmp_path / 'jobs.json'
    _put(path, _job())
    clock = [_at(3)]
    values = {'overview.inspect_time': '05:00'}
    scheduler = _scheduler(path, clock, values)
    assert scheduler.tick() == []
    assert job_store_read(path)['owner']['inspect']['next_due'] == _at(5)
    clock[0] = _at(5)
    assert scheduler.tick() == [{'owner': 'owner', 'name': 'inspect'}]
    _wait_gone(scheduler)
    assert job_store_read(path)['owner']['inspect']['next_due'] == _at(5, day_offset=1)


def test_changed_time_never_causes_an_extra_run_of_a_day_that_ran(tmp_path):
    """After today's run, moving the time moves tomorrow's start only, not a second run today."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=_at(4, day_offset=1)))
    clock = [_at(6)]
    values = {'overview.inspect_time': '05:00'}
    scheduler = _scheduler(path, clock, values)
    assert scheduler.tick() == []
    assert job_store_read(path)['owner']['inspect']['next_due'] == _at(5, day_offset=1)


def test_invalid_setting_value_keeps_the_records_own_schedule(tmp_path):
    """An invalid HH:MM setting value leaves the record's own daily time standing."""
    path = tmp_path / 'jobs.json'
    _put(path, _job())
    clock = [_at(3)]
    values = {'overview.inspect_time': '25:00'}
    scheduler = _scheduler(path, clock, values)
    assert scheduler.tick() == []
    assert job_store_read(path)['owner']['inspect']['next_due'] == _at(4)
    clock[0] = _at(4)
    assert scheduler.tick() == [{'owner': 'owner', 'name': 'inspect'}]
    _wait_gone(scheduler)


def test_no_next_due_uses_the_setting_time_first(tmp_path):
    """A job with no next_due yet gets its first start from the setting, not the record."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=None))
    clock = [_at(3)]
    values = {'overview.inspect_time': '06:00'}
    scheduler = _scheduler(path, clock, values)
    assert scheduler.tick() == []
    assert job_store_read(path)['owner']['inspect']['next_due'] == _at(6)


def _at(hour, minute=0, day_offset=0):
    """The epoch of a local wall time today (or `day_offset` days ahead)."""
    base = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (base + timedelta(days=day_offset)).timestamp()




def _job(**over):
    job = {'name': 'inspect', 'owner': 'owner', 'title': 'Inspect', 'command': ['/bin/sh'],
           'schedule': 'daily 04:00', 'timeout': 60, 'created': 1.0, 'updated': 1.0,
           'next_due': _at(4), 'runs': [], 'failing': False, 'last_failure': '',
           'last_start': None, 'last_status': '', 'time_setting': 'overview.inspect_time'}
    job.update(over)
    return job


def _put(path, job):
    def change(records):
        records.setdefault(job['owner'], {})[job['name']] = dict(job)
        return True, True
    job_store_update(change, str(path))


def _scheduler(path, clock, values):
    def execute(job, now=None):
        return {'start': now(), 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}
    return JobScheduler(now=lambda: clock[0], poll_s=0.01, store_path=str(path),
                        execute=execute, apply_result=_no_apply, script_events=_no_script,
                        setting_get=lambda key: values[key])


def _no_apply(owner, name, result, journal_path='', now=None, expected_created=None, store_path=''):
    return {'stored': True, 'event_ids': []}


def _no_script(owner, result, journal_path='', now=None):
    return []


def _wait_gone(scheduler, timeout=5.0):
    limit = time.time() + timeout
    while time.time() < limit:
        if not scheduler.running('owner', 'inspect'):
            return
        time.sleep(0.005)
    raise AssertionError('job run did not finish')


