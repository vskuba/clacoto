"""
How the branch's last pipeline ended: the failed job, the reason from the live log.

Search: why CI pipeline failed, failed job reason from the log, behat phpunit failure diagnosis, CircleCI branch blame.
Documentation: circleci_api

Since 2026-11 the job log is available through the API (`circleci_api_job_log`),
so the diagnosis is built from output markers, not from guesses:

* behat: the `--- Failed scenarios:` block with the scenario list and the `N failed` summary;
* phpunit: `FAILURES!`/`Failed asserting` with the failed test's name;
* build: `E: Failed to fetch`, `Temporary failure resolving` — network during apt;
* none of these: the last log lines as they are.

The job duration stayed a fallback hint — only when the log is unreachable.
The duration map (a typical project): ≤1 min — stopped before the build; 2-4
min — apt/base downloads; 5-8 min — deeper in the Dockerfile; beyond that — the
tests themselves. A deploy job silent for minutes before failing — `helm
--wait`, the rollout did not pass readiness.
"""
import argparse
import re
from datetime import datetime

from clacoto_tools.circleci_.circleci_api import (circleci_api_job, circleci_api_job_log,
                                    circleci_api_latest_jobs, circleci_api_slug)
from clacoto_tools.circleci_.circleci_watch import circleci_watch_probe
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# The "job started nothing" threshold: below it — it stopped before the first step.
CIRCLECI_BLAME_BIRTH = 60
# Failure markers in the console stream: (who, signature phrases).
CIRCLECI_BLAME_MARKS = (
    ('behat', ('--- Failed scenarios:',)),
    ('phpunit', ('FAILURES!', 'Failed asserting')),
    ('apt/network', ('E: Failed to fetch', 'Temporary failure resolving',
                  'Could not get', 'Unable to fetch')),
)


def circleci_blame_latest(slug: str = '', branch: str = 'dev') -> dict:
    """The breakdown of the branch's last pipeline.

    Search: who broke the build on the branch, breakdown of the last pipeline, blame for the failing ci of a branch

    Args:
        slug: `gh/org/repo`; empty — from git-remote.
        branch: the branch.

    Returns:
        `{'number', 'state', 'revision', 'status' (by workflow), 'failed':
        [{name, job_number, id, seconds, guess}], 'jobs': {name: status}}`;
        `guess` — a duration guess (see the map in the docstring), `''` for
        the ones that succeeded.
    """
    slug = slug or circleci_api_slug()
    got = circleci_api_latest_jobs(slug, branch)
    if not got:
        return {'number': None, 'failed': [], 'jobs': {}}
    failed, jobs = [], {}
    status = 'success'
    for w in got['workflows'].values():
        if w['status'] != 'success':
            status = w['status']
        for jn, j in w['jobs'].items():
            jobs[jn] = j['status']
            if j['status'] not in ('failed', 'errored', 'canceled'):
                continue
            seconds = _seconds(j['id'])
            entry = {'name': jn, 'job_number': j['job_number'],
                     'id': j['id'], 'seconds': seconds,
                     'guess': _guess(seconds, jn)}
            entry.update(circleci_blame_failure(slug, j['job_number'], jn))
            failed.append(entry)
    return {'number': got['number'], 'state': got['state'],
            'revision': got['revision'], 'status': status,
            'failed': failed, 'jobs': jobs}


def circleci_blame_failure(slug: str, job_number: int, name: str = '') -> dict:
    """The reason a job failed, from the live log.

    Search: why did the job fail; what did the branch pipeline
    fail on down to the log line.

    Returns:
        `{'cause': str, 'evidence': [lines], 'from_log': bool}`; with an
        unreachable log `cause` is a duration guess, `from_log=False`.
    """
    if 'deploy' in name:
        # the deploy log is short and specific (helm/kubectl), test markers are not expected
        return {'cause': '', 'evidence': [], 'from_log': False}
    try:
        log = circleci_api_job_log(slug, job_number)
    except Exception:
        return {'cause': '', 'evidence': [], 'from_log': False}
    lines = [l.strip() for l in log.splitlines() if l.strip()]
    for who, marks in CIRCLECI_BLAME_MARKS:
        if not any(m in log for m in marks):
            continue
        if who == 'behat':
            return {'cause': 'behat: ' + _behat_tally(log),
                    'evidence': _behat_scenarios(log), 'from_log': True}
        if who == 'phpunit':
            return {'cause': 'phpunit: failures',
                    'evidence': _dedup([l for l in lines if 'Failed asserting' in l
                                        or re.match(r'^\d+\)', l)])[:4],
                    'from_log': True}
        return {'cause': 'build: network while fetching packages',
                'evidence': _dedup([l for l in lines
                                    if 'Failed to fetch' in l or 'resolving' in l])[:4],
                'from_log': True}
    return {'cause': 'no markers — the last log lines',
            'evidence': lines[-3:], 'from_log': True}


def _behat_tally(log: str) -> str:
    """The behat summary in one line: `2 of 36 scenarios`. A marker without a summary — 'scenarios failed'."""
    m = re.search(r'(\d+) scenarios \((\d+) passed, (\d+) failed\)', log)
    return f'{m.group(3)} of {m.group(1)} scenarios' if m else 'scenarios failed'


def _behat_scenarios(log: str) -> list:
    """The list from the `--- Failed scenarios:` block (file:line per scenario).

    The block lines arrive with a container prefix (`fpm |  features/...:72 ...`),
    so not `startswith` but a search in the log piece after the marker: before it
    scenarios flash by in step comments and must not be taken.
    """
    _, _, tail = log.partition('--- Failed scenarios:')
    tail = tail.partition(' scenarios (')[0]
    return _dedup(re.findall(r'features/\S+?\.feature:\d+(?: \(on line \d+\))?', tail))[:8]


def _dedup(lines: list) -> list:
    seen, out = set(), []
    for l in lines:
        if l not in seen:
            seen.add(l)
            out.append(l)
    return out


def _seconds(job_id: str) -> int:
    """The job duration, seconds; 0 — the times could not be fetched."""
    try:
        j = circleci_api_job(job_id)
        a = datetime.fromisoformat(j['started_at'].replace('Z', '+00:00'))
        b = datetime.fromisoformat(j['stopped_at'].replace('Z', '+00:00'))
        return max(0, int((b - a).total_seconds()))
    except Exception:
        return 0


def _guess(seconds: int, name: str = '') -> str:
    """A duration guess — the map from the docstring; deploy jobs have their own phases."""
    if 'deploy' in name:
        if seconds < CIRCLECI_BLAME_BIRTH:
            return 'deploy stopped before acting: cluster access/context'
        if seconds < 600:
            return ('deploy ran and rolled back: the new pod did not come up '
                    '(readiness/liveness) or a step after push did not pass')
        return 'deploy hung on the rollout timeout — check the stand pods'
    if seconds <= CIRCLECI_BLAME_BIRTH:
        return 'stopped before the build: config/authorization'
    if seconds < 260:
        return 'image build failed at the network layer (apt/downloads)'
    if seconds < 500:
        return 'build failed deeper (dependencies, image scripts)'
    return 'failure after the build — tests'


def _cli(argv=None):
    ap = ToolArgumentParser(description='What failed in the branch\'s last pipeline.')
    ap.add_argument('--slug', default='')
    ap.add_argument('--branches', default='dev,staging')
    a = ap.parse_args(argv)
    print(circleci_watch_probe(a.slug, tuple(b.strip() for b in a.branches.split(','))))
    for br in (b.strip() for b in a.branches.split(',')):
        got = circleci_blame_latest(a.slug, br)
        for f in got.get('failed', []):
            why = f.get('cause') or (f"guess: {f['guess']}" if f['guess'] else '')
            print(f"  {br} #{got['number']} {f['name']}: {f['seconds']}s — {why}"
                  if why else
                  f"  {br} #{got['number']} {f['name']}: {f['seconds']}s")
            for e in f.get('evidence', []):
                print(f'      {e}')


if __name__ == '__main__':
    _cli()
