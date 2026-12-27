"""Scheduler tests: missed start once, restart, clock moved back, no two runs, manual run.

Search: job scheduler tests, missed job start once, job restart, clock moved back job,
two runs at once job, manual job run does not move schedule.
"""
import threading
import time

from clacoto.job_.job_scheduler import JobScheduler
from clacoto.job_.job_store import job_store_read, job_store_update


def test_missed_start_after_sleep_is_made_up_once_and_restart_does_not_repeat(tmp_path):
    """Checks missed start after sleep is made up once and restart does not repeat."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=100.0))
    clock = [100.0]
    calls = []

    def execute(job, now=None):
        calls.append(now())
        return {'start': 100.0, 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}

    scheduler = JobScheduler(now=lambda: clock[0], poll_s=0.01, store_path=str(path),
                             execute=execute, apply_result=_no_apply,
                             script_events=_no_script)
    assert scheduler.tick() == [{'owner': 'owner', 'name': 'j'}]
    _wait_gone(scheduler)
    assert job_store_read(path)['owner']['j']['next_due'] == 160.0
    # Sleep past many slots: one run now, then the grid jumps to the next future slot.
    clock[0] = 500.0
    fresh = JobScheduler(now=lambda: clock[0], poll_s=0.01, store_path=str(path),
                         execute=execute, apply_result=_no_apply,
                         script_events=_no_script)
    assert len(fresh.tick()) == 1
    _wait_gone(fresh)
    assert job_store_read(path)['owner']['j']['next_due'] == 520.0
    assert fresh.tick() == []
    assert len(calls) == 2


def test_clock_moved_back_neither_runs_early_nor_repeats_a_slot(tmp_path):
    """Checks clock moved back neither runs early nor repeats a slot."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=200.0))
    clock = [200.0]
    calls = []

    def execute(job, now=None):
        calls.append(now())
        return {'start': 200.0, 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}

    scheduler = JobScheduler(now=lambda: clock[0], poll_s=0.01, store_path=str(path),
                             execute=execute, apply_result=_no_apply,
                             script_events=_no_script)
    assert len(scheduler.tick()) == 1
    _wait_gone(scheduler)
    assert job_store_read(path)['owner']['j']['next_due'] == 260.0
    clock[0] = 150.0
    assert scheduler.tick() == []
    clock[0] = 259.9
    assert scheduler.tick() == []
    clock[0] = 260.0
    assert len(scheduler.tick()) == 1
    _wait_gone(scheduler)
    assert len(calls) == 2


def test_never_two_runs_at_once_and_manual_run_conflicts(tmp_path):
    """Checks never two runs at once and manual run conflicts."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(next_due=1000.0))
    entered = threading.Event()
    release = threading.Event()
    starts = []

    def execute(job, now=None):
        starts.append(job['name'])
        entered.set()
        assert release.wait(timeout=5.0)
        return {'start': 1000.0, 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}

    scheduler = JobScheduler(now=lambda: 1000.0, poll_s=0.01, store_path=str(path),
                             execute=execute, apply_result=_no_apply,
                             script_events=_no_script)
    assert len(scheduler.tick()) == 1
    assert entered.wait(timeout=5.0)
    assert scheduler.tick() == []
    conflict = scheduler.run_now('owner', 'j')
    assert conflict['ok'] is False and conflict['status'] == 409
    release.set()
    _wait_gone(scheduler)
    assert starts == ['j']


def test_manual_run_does_not_move_the_schedule_and_drop_removes_the_job(tmp_path):
    """Checks manual run does not move the schedule and drop removes the job."""
    path = tmp_path / 'jobs.json'
    _put(path, _job(schedule='every 5 min', next_due=99999.0))
    done = threading.Event()
    starts = []

    def execute(job, now=None):
        starts.append(job['name'])
        done.set()
        return {'start': 100.0, 'seconds': 0.0, 'status': 'ok', 'summary': 'fine',
                'events': [], 'timed_out': False, 'failure_key': '', 'reason': ''}

    scheduler = JobScheduler(now=lambda: 100.0, poll_s=0.01, store_path=str(path),
                             execute=execute, apply_result=_no_apply,
                             script_events=_no_script)
    started = scheduler.run_now('owner', 'j')
    assert started['ok'] and started['status'] == 202
    assert done.wait(timeout=5.0)
    _wait_gone(scheduler)
    assert starts == ['j']
    assert job_store_read(path)['owner']['j']['next_due'] == 99999.0
    dropped = scheduler.drop('owner', 'j')
    assert dropped['ok']
    assert scheduler.run_now('owner', 'j')['status'] == 404
    assert scheduler.drop('owner', 'j')['ok'] is False


def _job(**over):
    job = {'name': 'j', 'owner': 'owner', 'title': 'Job', 'command': ['/bin/sh'],
           'schedule': 'every 1 min', 'timeout': 5, 'created': 1.0, 'updated': 1.0,
           'next_due': 100.0, 'runs': [], 'failing': False, 'last_failure': '',
           'last_start': None, 'last_status': ''}
    job.update(over)
    return job


def _put(path, job):
    def change(records):
        records.setdefault(job['owner'], {})[job['name']] = dict(job)
        return True, True
    job_store_update(change, str(path))


def _no_apply(owner, name, result, journal_path='', now=None, expected_created=None,
              store_path=''):
    return {'stored': True, 'event_ids': []}


def _no_script(owner, result, journal_path='', now=None):
    return []


def _wait_gone(scheduler, owner='owner', name='j', timeout=5.0):
    limit = time.time() + timeout
    while time.time() < limit:
        if not scheduler.running(owner, name):
            return
        time.sleep(0.005)
    raise AssertionError('job run did not finish')
