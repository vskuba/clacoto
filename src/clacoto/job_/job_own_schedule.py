"""The person's own schedule of one job, kept in `job-schedules.json` beside the job store.

Search: own job schedule, job-schedules.json, person schedule overrides declared, reset job
schedule, effective job schedule.

Documentation: token_api

The file lies beside the job store as `{owner: {name: {"schedule": text, "t": epoch}}}`; the
store holds the declared schedule, this file only the person's override. The folder is 0700,
the file and its side lock are 0600, and every change replaces the file atomically under a
flock. An empty or broken file reads as no overrides. The person's schedule wins over the
declared one and over the job's `time_setting`; an empty schedule hands the job back to its
declared schedule. Changing an override also moves the job's `next_due` in the store; an
in-flight run is left untouched.
"""
import json
import math
import time
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

from clacoto.job_.job_schedule import job_schedule_next, job_schedule_parse
from clacoto.job_.job_store import (job_store_lock, job_store_path, job_store_read,
                                    job_store_write)

JOB_OWN_SCHEDULE_NAME = 'job-schedules.json'


def job_own_schedule_read(store_path='') -> dict:
    """Read all person schedules: `{owner: {name: {'schedule', 't'}}}`; bad or missing is `{}`.

    Search: read own job schedules, job-schedules.json read, list person job schedules.

    Never raises: an unreadable or malformed file reads as no overrides.
    """
    try:
        path = _job_own_schedule_path(store_path)
        return _job_own_schedule_file_read(path)
    except Exception:                                  # noqa: BLE001 — a bad read is no override
        return {}


def job_own_schedule_get(owner, name, store_path='') -> str:
    """The person's schedule text of one job, or '' when the person did not set one.

    Search: read own job schedule, person schedule of one job, reset target schedule.

    Never raises: an unreadable or malformed file answers ''.
    """
    try:
        owner_text = str(owner or '')
        name_text = str(name or '')
        entry = (job_own_schedule_read(store_path).get(owner_text) or {}).get(name_text)
        if not isinstance(entry, dict):
            return ''
        text = entry.get('schedule')
        return str(text) if isinstance(text, str) else ''
    except Exception:                                  # noqa: BLE001 — a bad read is no override
        return ''


def job_own_schedule_set(owner, name, schedule, now=None, store_path='') -> dict:
    """Set, replace or reset one job's person schedule and move its next due time.

    Search: set own job schedule, save person job schedule, reset job schedule to declared,
    job schedules next_due.

    `schedule=''` removes the person's override and returns the job to its declared schedule;
    any other text must parse as one of the three schedule forms. An unknown job, a job that
    declares no schedule and an empty or broken text are refused with a clear error. The
    schedule file and the job's `next_due` change together under the locks; an in-flight run
    and its history are untouched.

    Args:
        owner: the job owner.
        name: the job name.
        schedule: schedule text, or '' to reset to the declared schedule.
        now: optional clock epoch; default is the current time.
        store_path: optional job store path; empty means the home store.

    Returns:
        dict: `{ok, error, schedule, next_due}` where `schedule` is the effective schedule
        after the change and `next_due` its next occurrence from `now`.
    """
    answer = {'ok': False, 'error': '', 'schedule': '', 'next_due': None}
    try:
        if not isinstance(owner, str) or not owner:
            answer['error'] = 'owner must be text'
            return answer
        if not isinstance(name, str) or not name:
            answer['error'] = 'name must be text'
            return answer
        if not isinstance(schedule, str):
            answer['error'] = 'schedule must be text'
            return answer
        try:
            clock = float(time.time() if now is None else now)
        except (TypeError, ValueError):
            answer['error'] = 'now must be a number'
            return answer
        own_path = _job_own_schedule_path(store_path)
        store_file = Path(store_path) if store_path else job_store_path()
        with job_store_lock(own_path):
            with job_store_lock(store_file):
                records = job_store_read(store_file)
                record = (records.get(owner) or {}).get(name)
                if not isinstance(record, dict):
                    answer['error'] = f'job not found: {owner}/{name}'
                    return answer
                declared = record.get('schedule') or ''
                if not isinstance(declared, str) or not declared.strip():
                    answer['error'] = (
                        f'job has no schedule: {owner}/{name} runs only on request')
                    return answer
                if schedule == '':
                    new_own = ''
                else:
                    try:
                        parsed = job_schedule_parse(schedule)
                    except ValueError as bad:
                        answer['error'] = str(bad)
                        return answer
                    if parsed is None:
                        answer['error'] = 'schedule must not be empty'
                        return answer
                    new_own = parsed['text']
                from clacoto.job_.job_scheduler import job_scheduler_effective
                effective = job_scheduler_effective(
                    record, str(store_file), own_schedule=new_own)
                next_due = job_schedule_next(effective, clock)
                schedules = _job_own_schedule_file_read(own_path)
                jobs = dict(schedules.get(owner) or {})
                if new_own:
                    jobs[name] = {'schedule': new_own, 't': clock}
                else:
                    jobs.pop(name, None)
                if jobs:
                    schedules[owner] = jobs
                else:
                    schedules.pop(owner, None)
                if schedules or own_path.exists():
                    _job_own_schedule_write(own_path, schedules)
                record = dict(record)
                record['next_due'] = next_due
                records[owner][name] = record
                job_store_write(store_file, records)
                answer.update({'ok': True, 'error': '', 'schedule': effective,
                               'next_due': next_due})
                return answer
    except Exception as bad:                            # noqa: BLE001 — the caller gets a reason
        answer['error'] = f'job schedule was not saved: {bad}'
        return answer


def _job_own_schedule_path(store_path='') -> Path:
    """The person's schedule file beside a job store path (or the home store)."""
    base = Path(store_path) if store_path else job_store_path()
    return base.with_name(JOB_OWN_SCHEDULE_NAME)


def _job_own_schedule_clean(data) -> dict:
    """Validate the whole file; any malformed owner, job or entry makes the read empty."""
    if not isinstance(data, dict):
        raise ValueError('job schedules are unreadable')
    clean = {}
    for owner, jobs in data.items():
        if not isinstance(owner, str) or not owner or not isinstance(jobs, dict):
            raise ValueError('job schedules are unreadable')
        clean_jobs = {}
        for name, entry in jobs.items():
            if not isinstance(name, str) or not name or not isinstance(entry, dict):
                raise ValueError('job schedules are unreadable')
            if set(entry) != {'schedule', 't'}:
                raise ValueError('job schedules are unreadable')
            text = entry.get('schedule')
            if not isinstance(text, str) or not text.strip():
                raise ValueError('job schedules are unreadable')
            parsed = job_schedule_parse(text)
            if parsed is None:
                raise ValueError('job schedules are unreadable')
            stamp = entry.get('t')
            if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) \
                    or not math.isfinite(float(stamp)):
                raise ValueError('job schedules are unreadable')
            clean_jobs[name] = {'schedule': parsed['text'], 't': float(stamp)}
        clean[owner] = clean_jobs
    return clean


def _job_own_schedule_file_read(path: Path) -> dict:
    """Read one schedule file; a missing or broken file is `{}`."""
    try:
        return _job_own_schedule_clean(json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return {}


def _job_own_schedule_write(path: Path, schedules: dict) -> None:
    """Replace the schedule file atomically at mode 0600; caller holds the lock."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o700)
        text = json.dumps(schedules, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(path), text, mode=0o600)
    except OSError as bad:
        raise ValueError('job schedules could not be written') from bad
