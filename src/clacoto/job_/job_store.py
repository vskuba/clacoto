"""The one reader and writer of `~/.local/state/clacoto/jobs.json` (0600, folder 0700, lock).

Search: job store, read jobs.json, write jobs.json, lock the job store, job record runs.

Documentation: token_api

The store holds one record per owner and job name: `{owner: {name: record}}`. A record carries
the definition (title, command, schedule, timeout, declared), the next due time, the running flag,
the failure transition state and the last 50 runs (`start`, `seconds`, `status`, `summary`). The folder is 0700, the
file and its side lock are 0600, and every change replaces the file atomically under an
exclusive flock held for the whole read-change-write. No other module reads or writes this
file.
"""
import contextlib
import fcntl
import json
import math
import os
from pathlib import Path

from clacoto_tools.file_.file_write_atomic import file_write_atomic

from clacoto.job_.job_schedule import job_schedule_parse

JOB_STORE_REL = '.local/state/clacoto/jobs.json'
JOB_TROUBLE_NAME = 'job-trouble.json'
JOB_STORE_LOCK_SUFFIX = '.lock'
JOB_RUNS_KEEP = 50
JOB_RUN_STATUSES = ('ok', 'nothing', 'failed')
JOB_SUMMARY_CHARS = 300
_JOB_STORE_FIELDS = frozenset(('name', 'owner', 'title', 'command', 'schedule', 'timeout',
                               'created', 'updated', 'next_due', 'runs', 'failing',
                               'last_failure', 'last_start', 'last_status', 'running', 'declared',
                               'time_setting'))
_JOB_RUN_FIELDS = frozenset(('start', 'seconds', 'status', 'summary'))


def job_store_path() -> Path:
    """The job store path in the current home (`~/.local/state/clacoto/jobs.json`).

    Search: job store path, where jobs live, jobs.json location.
    """
    return Path.home() / JOB_STORE_REL


def job_store_state_path(state_home='') -> Path:
    """The job store path under an explicit state folder; empty — the current home store.

    Search: job store path for state folder, jobs under explicit state home.
    """
    if not state_home:
        return job_store_path()
    return Path(state_home) / 'clacoto' / 'jobs.json'


def job_store_subject(owner: str, name: str) -> str:
    """The one stable subject of a job's trouble: `job:<owner>/<name>`.

    Search: job event subject, stable job subject, close a job alert.
    """
    return f'job:{owner}/{name}'


def job_store_trouble_path(store_path='') -> Path:
    """The open-trouble registry beside the job store; explicit store path wins.

    Search: job trouble store path, open job trouble file.
    """
    base = Path(store_path) if store_path else job_store_path()
    return base.with_name(JOB_TROUBLE_NAME)


def job_store_trouble_open(owner: str, name: str, now=None, store_path='') -> bool:
    """Remember that a job has an open trouble; answers whether the registry is written.

    Search: remember open job trouble, mark job failure open, refused job registration trouble.
    """
    import time
    path = job_store_trouble_path(store_path)
    subject = job_store_subject(owner, name)
    try:
        with job_store_lock(path):
            troubles = _job_trouble_read(path)
            if subject not in troubles:
                troubles[subject] = {'owner': owner, 'name': name,
                                     'opened': float(time.time() if now is None else now)}
                _job_trouble_write(path, troubles)
            return True
    except (ValueError, OSError):
        return False


def job_store_trouble_is_open(owner: str, name: str, store_path='') -> bool:
    """Whether the registry holds an open trouble for this job.

    Search: check open job trouble, job trouble still open.
    """
    path = job_store_trouble_path(store_path)
    try:
        with job_store_lock(path):
            return job_store_subject(owner, name) in _job_trouble_read(path)
    except (ValueError, OSError):
        return False


def job_store_trouble_close(owner: str, name: str, writer, store_path='') -> tuple:
    """Write the closing event while the trouble is still open, then clear it.

    Search: close job trouble once, take the open job trouble, job works again once.

    `writer()` is called only when the subject is open; a truthy result clears the subject.
    Answers `(was_open, result)`. Concurrent callers serialize on the registry lock, so only
    one of them writes the closing event.
    """
    path = job_store_trouble_path(store_path)
    subject = job_store_subject(owner, name)
    try:
        with job_store_lock(path):
            troubles = _job_trouble_read(path)
            if subject not in troubles:
                return False, None
            result = writer()
            if result:
                troubles.pop(subject, None)
                _job_trouble_write(path, troubles)
            return True, result
    except (ValueError, OSError):
        return False, None


@contextlib.contextmanager
def job_store_lock(target=None):
    """Hold the exclusive side lock of one job store: folder 0700, lock file 0600, flock.

    Search: lock the job store, job store context manager, exclusive jobs.json lock.
    """
    path = Path(target) if target else job_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
    except OSError as bad:
        raise _JobStoreError('job store folder is not available') from bad
    lock_path = path.with_name(path.name + JOB_STORE_LOCK_SUFFIX)
    try:
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as bad:
        raise _JobStoreError('job store lock is not available') from bad
    try:
        try:
            os.chmod(lock_path, 0o600)
        except OSError:
            pass
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as bad:
            raise _JobStoreError('job store lock is not available') from bad
        yield path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def job_store_read(target=None) -> dict:
    """Read the job store: `{owner: {name: record}}`; missing is `{}` (fail closed on bad data).

    Search: read the job store, job records by owner, load jobs.json.

    Raises:
        ValueError: the store is unreadable or a record is malformed.
    """
    path = Path(target) if target else job_store_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as bad:
        raise _JobStoreError('job store is unreadable') from bad
    if not isinstance(data, dict):
        raise _JobStoreError('job store is unreadable')
    records = {}
    for owner, jobs in data.items():
        if not isinstance(owner, str) or not owner or not isinstance(jobs, dict):
            raise _JobStoreError('job store is unreadable')
        clean_jobs = {}
        for name, entry in jobs.items():
            clean = _job_store_record(owner, name, entry)
            if clean is None:
                raise _JobStoreError('job store is unreadable')
            clean_jobs[name] = clean
        records[owner] = clean_jobs
    return records


def job_store_write(target, records: dict) -> None:
    """Replace the job store atomically at mode 0600; caller holds the lock.

    Search: write the job store, save jobs.json atomically.
    """
    path = Path(target) if target else job_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        text = json.dumps(records, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(path), text, mode=0o600)
    except OSError as bad:
        raise _JobStoreError('job store could not be written') from bad


def job_store_update(change, target=None):
    """Lock, read, let `change(records)` mutate the map, write when asked, return its result.

    Search: change the job store atomically, job store read change write.

    `change` receives `{owner: {name: record}}` and returns `(result, changed)`. The lock covers
    the whole read-change-write.
    """
    with job_store_lock(target) as path:
        records = job_store_read(path)
        result, changed = change(records)
        if changed:
            job_store_write(path, records)
        return result


def job_store_records(path='') -> dict:
    """The job records as a private copy; an unreadable store answers `{}` (fail closed).

    Search: all job records, job store snapshot.
    """
    try:
        return job_store_read(Path(path) if path else job_store_path())
    except ValueError:
        return {}


class _JobStoreError(ValueError):
    """A private store error: helpers raise it, public functions turn it into a reason."""


def _job_store_record(owner: str, name: str, entry) -> dict | None:
    """One validated job record (own owner/name, command list, runs list) or None."""
    if not isinstance(name, str) or not name or not isinstance(entry, dict):
        return None
    if set(entry) - _JOB_STORE_FIELDS or not {'name', 'owner', 'title', 'command', 'schedule',
                                               'timeout', 'created', 'updated'} <= set(entry):
        return None
    if entry.get('name') != name or entry.get('owner') != owner:
        return None
    if not isinstance(entry.get('title'), str) or not entry['title']:
        return None
    command = entry.get('command')
    if not isinstance(command, list) or not command \
            or any(not isinstance(one, str) or not one for one in command):
        return None
    try:
        parsed = job_schedule_parse(entry.get('schedule'))
    except ValueError:
        return None
    if entry.get('schedule') != (parsed['text'] if parsed else ''):
        return None
    timeout = entry.get('timeout')
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600:
        return None
    for key in ('created', 'updated'):
        if not _job_store_number(entry.get(key)):
            return None
    for key in ('next_due', 'last_start'):
        if entry.get(key) is not None and not _job_store_number(entry.get(key)):
            return None
    if not isinstance(entry.get('failing'), bool):
        return None
    if 'running' in entry and not isinstance(entry.get('running'), bool):
        return None
    if 'declared' in entry and not isinstance(entry.get('declared'), bool):
        return None
    if 'time_setting' in entry:
        from clacoto.job_.job_validate import job_validate_time_setting
        try:
            entry_time_setting = job_validate_time_setting(entry.get('time_setting'))
        except ValueError:
            return None
    else:
        entry_time_setting = ''
    if not isinstance(entry.get('last_failure'), str):
        return None
    status = entry.get('last_status')
    if status not in ('', *JOB_RUN_STATUSES):
        return None
    runs = entry.get('runs')
    if not isinstance(runs, list) or len(runs) > JOB_RUNS_KEEP:
        return None
    clean_runs = []
    for run in runs:
        clean = _job_store_run(run)
        if clean is None:
            return None
        clean_runs.append(clean)
    clean = dict(entry)
    clean['runs'] = clean_runs
    clean['command'] = list(command)
    clean['running'] = bool(entry.get('running'))
    clean['declared'] = bool(entry.get('declared'))
    clean['time_setting'] = entry_time_setting
    return clean


def _job_store_run(entry) -> dict | None:
    """One validated run row `{start, seconds, status, summary}` or None."""
    if not isinstance(entry, dict) or set(entry) != _JOB_RUN_FIELDS:
        return None
    start = entry.get('start')
    seconds = entry.get('seconds')
    status = entry.get('status')
    summary = entry.get('summary')
    if not _job_store_number(start) or not _job_store_number(seconds) or seconds < 0:
        return None
    if status not in JOB_RUN_STATUSES or not isinstance(summary, str):
        return None
    return {'start': float(start), 'seconds': float(seconds), 'status': status,
            'summary': summary[:JOB_SUMMARY_CHARS]}


def _job_trouble_read(path: Path) -> dict:
    """Read the open-trouble map; a missing or unreadable file is an empty map."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): value for key, value in data.items() if isinstance(value, dict)}


def _job_trouble_write(path: Path, troubles: dict) -> None:
    """Replace the open-trouble map atomically at mode 0600; caller holds the lock."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        text = json.dumps(troubles, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
        file_write_atomic(str(path), text, mode=0o600)
    except OSError as bad:
        raise _JobStoreError('job trouble store could not be written') from bad


def _job_store_number(value) -> bool:
    """A finite int/float (not a bool) number."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(float(value))

