"""Jobs for the statistics model: the `meta.jobs` map with each job's last 50 runs.

Search: job statistics, meta jobs runs, last 50 job runs, jobs in stats model.

Documentation: token_api

The map is keyed by `owner/name`; every value carries the job definition facts, the declared
schedule, the person's own schedule ('' when unset), the effective schedule, the next due
time, whether a run is in flight, the last run's start/status/seconds/summary, the failure
flag, `declared`, `description`, `timeout`, `command` and `runs`, the same rows the job store keeps
(start, seconds, status, summary). An unreadable store answers an empty map, never a failure
of the whole statistics model.
"""
from clacoto.job_.job_own_schedule import job_own_schedule_read
from clacoto.job_.job_record import job_record_descriptions
from clacoto.job_.job_scheduler import job_scheduler_effective
from clacoto.job_.job_store import job_store_records


def job_stats_collect(path='', running=None) -> dict:
    """Return the fresh `meta.jobs` map from the job store.

    Search: collect job statistics, job runs for dashboard, fresh jobs list.

    Args:
        path: a job store path; empty — the home store.
        running: optional runtime answer — a callable `(owner, name) -> bool`, a mapping
            keyed by `owner/name` or `(owner, name)`, or an iterable of such keys. When it is
            omitted, the stored `running` flag is used (the scheduler keeps it current).

    Returns:
        `{owner/name: {owner, name, title, description, declared_schedule, own_schedule,
        schedule, timeout, command, next_due, running, last_start, last_status, last_seconds,
        last_summary, failing, declared, runs}}`; unreadable is `{}`.
    """
    records = job_store_records(path)
    descriptions = job_record_descriptions()
    own_schedules = job_own_schedule_read(path)
    answer = {}
    for owner in sorted(records):
        for name in sorted(records[owner]):
            job = records[owner][name]
            runs = [dict(one) for one in (job.get('runs') or [])]
            last = runs[-1] if runs else None
            declared = job.get('schedule', '')
            own_entry = (own_schedules.get(owner) or {}).get(name) or {}
            own = own_entry.get('schedule', '') if isinstance(own_entry, dict) else ''
            answer[f'{owner}/{name}'] = {
                'owner': owner, 'name': name, 'title': job.get('title', ''),
                'description': (descriptions.get(owner) or {}).get(name, ''),
                'declared_schedule': declared, 'own_schedule': own,
                'schedule': job_scheduler_effective(job, path, own_schedule=own),
                'timeout': job.get('timeout'),
                'command': list(job.get('command') or []),
                'next_due': job.get('next_due'),
                'running': _job_stats_running(running, job, owner, name),
                'last_start': job.get('last_start'),
                'last_status': job.get('last_status', ''),
                'last_seconds': last['seconds'] if last else None,
                'last_summary': last['summary'] if last else '',
                'failing': bool(job.get('failing')),
                'declared': bool(job.get('declared')),
                'runs': runs,
            }
    return answer


def _job_stats_running(running, job: dict, owner: str, name: str) -> bool:
    """Whether one job is running: the caller's runtime answer, else the stored flag."""
    if running is None:
        return bool(job.get('running'))
    if callable(running):
        return bool(running(owner, name))
    if isinstance(running, dict):
        if (owner, name) in running:
            return bool(running[(owner, name)])
        return bool(running.get(f'{owner}/{name}'))
    try:
        return (owner, name) in running or f'{owner}/{name}' in running
    except TypeError:
        return False
