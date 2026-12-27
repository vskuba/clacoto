"""Jobs for the statistics model: the `meta.jobs` map with each job's last 50 runs.

Search: job statistics, meta jobs runs, last 50 job runs, jobs in stats model.

Documentation: token_api

The map is keyed by `owner/name`; every value carries the job definition facts and `runs`, the
same rows the job store keeps (start, seconds, status, summary). An unreadable store answers an
empty map, never a failure of the whole statistics model.
"""
from clacoto.job_.job_store import job_store_records


def job_stats_collect(path='') -> dict:
    """Return `{owner/name: {owner, name, title, schedule, timeout, runs}}` from the store.

    Search: collect job statistics, job runs for dashboard.
    """
    records = job_store_records(path)
    answer = {}
    for owner in sorted(records):
        for name in sorted(records[owner]):
            job = records[owner][name]
            answer[f'{owner}/{name}'] = {
                'owner': owner, 'name': name, 'title': job.get('title', ''),
                'schedule': job.get('schedule', ''), 'timeout': job.get('timeout'),
                'runs': [dict(one) for one in (job.get('runs') or [])],
            }
    return answer
