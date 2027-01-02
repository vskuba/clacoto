"""The job scheduler inside the API service: due starts, one run at a time, missed once.

Search: job scheduler, run due jobs, job service restart, missed job start once, manual job run.

Documentation: token_api

The scheduler lives in the API service process. Every poll it reads the job store and starts a
due job when no run of that job is in flight; a due time that passed while the service slept or
was stopped is made up ONCE and the next due time jumps to the next future occurrence. At most
`JOB_SCHEDULER_RUNS_MAX` jobs run at once; a due job without a free place keeps its due time and
waits for the next poll, oldest due first, without being lost or counted as missed. A job never
has two runs at once, whether the start came from the schedule or from `POST /api/jobs/NAME/run`.
A manual run does not move the schedule. The store remains the one holder of definitions, next
due times, failure state and the last 50 runs.
"""
import threading
import time

from clacoto.job_.job_own_schedule import job_own_schedule_get
from clacoto.job_.job_runner import (job_runner_apply_result, job_runner_apply_script_events,
                                     job_runner_execute)
from clacoto.job_.job_schedule import job_schedule_after_due, job_schedule_next, job_schedule_parse
from clacoto.job_.job_store import job_store_records, job_store_update
from clacoto.job_.job_validate import job_validate_time_is_hhmm

JOB_SCHEDULER_RUNS_MAX = 2


class JobScheduler:
    """The scheduler and runner manager owned by one API service process.

    Search: job scheduler class, job run threads, tick due jobs, start stop scheduler.

    `now` and `poll_s` are injectable for fake-clock tests; `execute`, `apply_result` and
    `script_events` are seams for tests that replace the process runner. `owner_may(owner)` says
    whether a job's owner may still run jobs; the service asks the token store.
    """

    def __init__(self, now=None, poll_s=0.5, store_path='', journal_path='',
                 execute=None, apply_result=None, script_events=None, owner_may=None,
                 setting_get=None):
        self._now = time.time if now is None else now
        self.poll_s = float(poll_s)
        self._store_path = store_path or None
        self.journal_path = journal_path
        self._execute = job_runner_execute if execute is None else execute
        self._apply_result = job_runner_apply_result if apply_result is None else apply_result
        self._script_events = job_runner_apply_script_events if script_events is None else script_events
        self._owner_may = owner_may
        self._setting_get = setting_get if setting_get is not None else _job_scheduler_setting_get
        self._lock = threading.RLock()
        self._running = {}
        self._stop = threading.Event()
        self._thread = None
        self._trouble = None

    def set_trouble(self, report) -> None:
        """Set the service reporter for loop failures (None clears the trouble)."""
        self._trouble = report

    @property
    def store_path(self):
        """The job store path this scheduler reads and writes (None means the home default)."""
        return self._store_path

    def start(self) -> None:
        """Start the daemon polling thread once; safe when called again."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._forget_running()
            self._thread = threading.Thread(target=self._loop, name='job-scheduler', daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Ask the polling thread to stop and join it; in-flight runs finish on their own."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)

    def tick(self) -> list:
        """One scheduler pass: start due jobs up to the limit, oldest due first.

        Search: scheduler tick, start due jobs once, job concurrency limit, waiting due job.
        """
        now = float(self._now())
        started = []
        records = job_store_records(self._store_path or '')
        due_jobs = []
        for owner in sorted(records):
            jobs = records[owner]
            if self._owner_may is not None and not self._owner_may(owner):
                continue
            for name in sorted(jobs):
                job = jobs[name]
                job = self._sync_time_setting(owner, name, job, now)
                schedule = self._effective_schedule(job)
                if not schedule:
                    continue
                due = job.get('next_due')
                if due is None:
                    self._set_next_due(owner, name, now)
                    continue
                if float(due) > now:
                    continue
                due_jobs.append((float(due), owner, name, job))
        due_jobs.sort(key=lambda one: (one[0], one[1], one[2]))
        for _due, owner, name, job in due_jobs:
            key = (owner, name)
            with self._lock:
                if key in self._running:
                    continue
                if len(self._running) >= JOB_SCHEDULER_RUNS_MAX:
                    break
                self._running[key] = job
            if not self._advance_due(owner, name, now):
                with self._lock:
                    self._running.pop(key, None)
                continue
            self._launch(key, job)
            started.append({'owner': owner, 'name': name})
        return started

    def run_now(self, owner: str, name: str) -> dict:
        """Start one job on request unless it is already running.

        Search: start job on request, POST jobs run, job already running.

        Returns:
            `{ok, status, error}` where ok is False with status 404 for an unknown job and 409
            for a job already running; ok True with status 202 when its thread was started.
        """
        records = job_store_records(self._store_path or '')
        job = records.get(owner, {}).get(name)
        if not isinstance(job, dict):
            return {'ok': False, 'status': 404, 'error': 'job not found'}
        key = (owner, name)
        with self._lock:
            if key in self._running:
                return {'ok': False, 'status': 409, 'error': 'job is already running'}
            if len(self._running) >= JOB_SCHEDULER_RUNS_MAX:
                return {'ok': False, 'status': 409, 'error': 'all job slots are busy'}
            self._running[key] = job
        self._launch(key, job)
        return {'ok': True, 'status': 202, 'error': ''}

    def drop(self, owner: str, name: str) -> dict:
        """Remove one job from the store; an unknown job answers ok False.

        Search: remove job, delete job by name.

        A run already in flight is left to finish; its completion sees the job gone and writes
        no run row and sends no event. A later job with the same name is a new definition.
        """
        removed = {'ok': False, 'error': 'job not found'}

        def change(records):
            jobs = records.get(owner)
            if not isinstance(jobs, dict) or name not in jobs:
                return removed, False
            del jobs[name]
            if not jobs:
                records.pop(owner, None)
            return {'ok': True, 'error': ''}, True

        try:
            answer = job_store_update(change, self._store_path)
        except (ValueError, OSError):
            return {'ok': False, 'error': 'job store is not available'}
        return answer

    def running(self, owner: str, name: str) -> bool:
        """Whether a run of this owner's job is in flight right now."""
        with self._lock:
            return (owner, name) in self._running

    def _launch(self, key, job) -> None:
        owner, name = key
        snapshot = dict(job)
        snapshot['command'] = list(job.get('command') or [])
        snapshot['runs'] = list(job.get('runs') or [])
        expected = snapshot.get('created')
        self._set_running(owner, name, True, expected)
        thread = threading.Thread(target=self._run_job,
                                  args=(owner, name, snapshot, expected),
                                  name=f'job-{owner}-{name}', daemon=True)
        self._running[key] = {'job': snapshot}
        thread.start()

    def _run_job(self, owner: str, name: str, job: dict, expected_created) -> None:
        key = (owner, name)
        try:
            result = self._execute(job, now=self._now)
            current = self._now()
            still = job_store_records(self._store_path or '').get(owner, {}).get(name)
            if isinstance(still, dict) \
                    and float(still.get('created') or 0.0) == float(expected_created or 0.0):
                self._apply_result(owner, name, result, journal_path=self.journal_path,
                                   now=current, expected_created=expected_created,
                                   store_path=self._store_path or '')
                self._script_events(owner, result, journal_path=self.journal_path, now=current)
        finally:
            self._set_running(owner, name, False, expected_created)
            with self._lock:
                self._running.pop(key, None)

    def _forget_running(self) -> None:
        """A fresh service has no run in flight: marks left by a service that was killed go."""
        def change(records):
            marked = [job for jobs in records.values() for job in jobs.values() if job.get('running')]
            for job in marked:
                job['running'] = False
            return True, bool(marked)

        try:
            job_store_update(change, self._store_path)
        except (ValueError, OSError):
            pass

    def _set_running(self, owner: str, name: str, running: bool, expected_created) -> None:
        def change(records):
            job = records.get(owner, {}).get(name)
            if not isinstance(job, dict) or bool(job.get('running')) == running:
                return False, False
            if expected_created is not None and float(job.get('created') or 0.0) != float(expected_created):
                return False, False
            job['running'] = running
            return True, True
        try:
            job_store_update(change, self._store_path)
        except (ValueError, OSError):
            pass

    def _set_next_due(self, owner: str, name: str, now: float) -> None:
        def change(records):
            job = records.get(owner, {}).get(name)
            if not isinstance(job, dict) or job.get('next_due') is not None:
                return False, False
            schedule = self._effective_schedule(job)
            if not schedule:
                return False, False
            job['next_due'] = job_schedule_next(schedule, now)
            return True, True

        try:
            job_store_update(change, self._store_path)
        except (ValueError, OSError):
            pass

    def _effective_schedule(self, job: dict) -> str:
        """The schedule the scheduler uses: the person's first, then a daily time setting.

        Search: effective job schedule, person schedule wins, time setting overrides daily schedule.
        """
        return job_scheduler_effective(job, self._store_path or '', self._setting_get)

    def _sync_time_setting(self, owner: str, name: str, job: dict, now: float) -> dict:
        """Move a future next_due when the time setting changed; a day that already ran keeps its run.

        Search: sync job time setting, move next due when setting changed, daily time setting poll.

        Only a future next_due moves (a due one is made up once as today); a moved time takes
        the next occurrence strictly after now, so a day that already ran never runs again.
        """
        if job_own_schedule_get(owner, name, self._store_path or ''):
            return job
        if not job.get('time_setting') or job.get('next_due') is None:
            return job
        effective = self._effective_schedule(job)
        if effective == (job.get('schedule') or ''):
            return job
        try:
            parsed = job_schedule_parse(effective)
        except ValueError:
            return job
        if not parsed or parsed.get('kind') != 'daily':
            return job
        from datetime import datetime

        stored = float(job.get('next_due'))
        if stored <= now:
            return job
        hour, minute = effective.split()[1].split(':')
        if datetime.fromtimestamp(stored).strftime('%H:%M') == f'{hour}:{minute}':
            return job
        moved = {'next_due': job_schedule_next(effective, now)}

        def change(records):
            current = records.get(owner, {}).get(name)
            if not isinstance(current, dict) or current.get('next_due') is None \
                    or float(current['next_due']) <= now \
                    or float(current['next_due']) == moved['next_due']:
                return False, False
            current['next_due'] = moved['next_due']
            return True, True

        try:
            job_store_update(change, self._store_path)
        except (ValueError, OSError):
            return job
        return {**job, 'next_due': moved['next_due']}

    def _advance_due(self, owner: str, name: str, now: float) -> bool:
        ok = {'written': False}

        def change(records):
            job = records.get(owner, {}).get(name)
            if not isinstance(job, dict):
                return False, False
            schedule = self._effective_schedule(job)
            due = job.get('next_due')
            if not schedule or due is None or float(due) > now:
                return False, False
            job['next_due'] = job_schedule_after_due(schedule, float(due), now)
            ok['written'] = True
            return True, True

        try:
            job_store_update(change, self._store_path)
        except (ValueError, OSError):
            return False
        return bool(ok['written'])

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as bad:             # noqa: BLE001 — report once, keep polling
                if callable(self._trouble):
                    self._trouble(bad)
            else:
                if callable(self._trouble):
                    self._trouble(None)
            self._stop.wait(self.poll_s)


def job_scheduler_effective(job: dict, store_path='', setting_get=None, own_schedule=None) -> str:
    """The effective schedule of one job: the person's own, else the declared with any daily setting.

    Search: effective job schedule, person schedule first, time setting daily override.

    When `own_schedule` is given, it stands in for the person's schedule file value; None reads
    the file. A person's schedule wins over both the declared schedule and `time_setting`.
    """
    owner = str(job.get('owner') or '')
    name = str(job.get('name') or '')
    if own_schedule is None:
        own_schedule = job_own_schedule_get(owner, name, store_path) if owner and name else ''
    if own_schedule:
        return own_schedule
    schedule = job.get('schedule') or ''
    key = job.get('time_setting') or ''
    if not key:
        return schedule
    try:
        parsed = job_schedule_parse(schedule)
    except ValueError:
        return schedule
    if not parsed or parsed.get('kind') != 'daily':
        return schedule
    getter = setting_get if setting_get is not None else _job_scheduler_setting_get
    try:
        value = getter(key)
    except Exception:                                     # noqa: BLE001 — a bad setting keeps its schedule
        return schedule
    if not job_validate_time_is_hhmm(value):
        return schedule
    hour, minute = value.strip().split(':')
    return f'daily {int(hour):02d}:{int(minute):02d}'


def _job_scheduler_setting_get(key: str):
    """Read one setting through the core settings store; a missing key raises as it does there."""
    from clacoto_tools.config_.config_setting import config_setting_get
    return config_setting_get(key)
