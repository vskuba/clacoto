"""
A tag release up to hold: the next tag, an annotated tag on master, waiting for the pipeline.

Search: tag release on CircleCI, next tag annotated on master, wait for the tag pipeline, hold-prod approval.
Documentation: circleci_release

Production is deployed by pushing a tag (`v3.1.72`): CircleCI brings up a tag
pipeline, runs to `hold-prod` and **waits for manual approval**. The manual part
repeated itself identically through the whole last release: compose the next tag
by `git tag`, put an annotated tag on master, push, then poll the API blind —
"the pipeline is a tag one, the branch filter will not find it". Here it is one
call; the approval stays manual (the button is the owner's).

## What is here

* `circleci_release_next_tag(root)` — the next `vMAJOR.MINOR.PATCH` from origin tags;
* `circleci_release_tag(root, tag)` — an annotated tag on `origin/master` + push;
* `circleci_release_wait(slug, tag)` — polls the tag pipeline to `hold`
  (stood for approval), `success` or `failed`;
* `circleci_release_timeline(slug, pipeline_number)` — the pipeline job trace:
  one line per job, by start time, UTC;
* `circleci_release_tag_semver(ref)` — the `(major, minor, patch)` of a
  `refs/tags/[v]X.Y.Z[^]` ref, None for any other ref.

The trace was born from reconciling a release with prod: `RESULT=SUCCESS` answers
"the pipeline finished", while people ask another thing — **at what minute did
`deploy-prod` run** — to lay the logs and database slices next to it. It used to
take an ad-hoc script over `circleci_api_pipelines`/`workflows`/`jobs`; now the
same calls are assembled into one line per job, and `deployed_at` and
`hold_approved_at` arrive on their own.

⚠ The tag goes onto **`origin/master`**, not the local head: the local clone may
lag, and what must be released is exactly what is in the base. Before the
tag — `git fetch origin --tags`: after a merge through gh the local commit
object may be missing, and `git tag -a <tag> <sha>` fails with
`fatal: bad object type`.
⚠ A workflow in `on_hold` is neither hung nor failed: `circleci_watch` does not
tell that apart and hangs until the timeout. Here `on_hold` is a separate
outcome `hold`.
⚠ `deployed_at` — the stop of the `deploy*` job in CI, not the moment prod came
alive: the app has its own start after the stop, and after that —
`deploy_wait`/`deploy_proof`.
⚠ `seconds` of the approval job (`hold-prod`) is counted from its start to its
stop, i.e. it is the time a human was waited for, not a working time.

CLI:

    # which tag will be next
    python3 -m circleci_.circleci_release next --repo /srv/www/acme-service-accounts
    # tag + push + wait until it stands on hold (or fails/settles)
    python3 -m circleci_.circleci_release ship --repo /srv/www/acme-service-accounts
    # just wait for an already pushed tag
    python3 -m circleci_.circleci_release wait --repo /srv/www/acme-service-accounts --tag v3.1.72
    # the job trace of an already gone release — when what actually ran
    python3 -m circleci_.circleci_release timeline --repo /srv/www/acme-service-accounts --tag v3.1.72
    python3 -m circleci_.circleci_release timeline --repo /srv/www/acme-service-accounts --pipeline 687

The outcome in words goes last: `RESULT=SUCCESS` | `RESULT=HOLD_WAITING_APPROVAL` |
`RESULT=FAILED pipeline=...` | `RESULT=TIMEOUT` (exit codes 0/5/4/3).
Keys are only appended to the line, old ones do not move: `deployed_at=` (the stop
of a successful `deploy*`) and `hold_approved_at=` (the stop of a successful
`hold*`, i.e. the moment of the pressed button) arrive to `RESULT=... tag=...
pipeline=...` — parsing by `RESULT=` and `pipeline=` works as before.

Exit codes: 0 — success, 5 — hold (waiting for approval), 4 — failed, 3 — timeout;
2 — a refusal (the `--repo` dir is not a git clone, origin has no semver tag, a
foreign-endpoint 404), 1 — a missing `--tag`/`--pipeline`. These are verdicts and
refusals, not crashes. A wrong repo name (a short name from the wrong cwd, so
`git ls-remote` / the slug lookup fails) is a code-2 refusal with the message on
stderr, not a traceback. A 404 "Pipeline run not found" on a just-pushed tag is the
startup race / API lag `circleci_board` rides out: `circleci_release_wait` keeps the
target pending and polls until `timeout` (code 3), reusing the board's lag remark.

Machine contract (read by the stats core):
Crash codes: 70
Refusal codes: 1, 2
No-result codes: 3, 4, 5

"""
import argparse
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from clacoto_tools.circleci_.circleci_api import (CircleCiNotFound, circleci_api_job, circleci_api_jobs,
                                    circleci_api_latest_jobs, circleci_api_pipeline,
                                    circleci_api_slug, circleci_api_workflows)
from clacoto_tools.circleci_.circleci_board import CIRCLECI_BOARD_LAG_NOTE
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# semver tags like v1.2.3 (the project has no release tag suffixes)
_TAG_RX = re.compile(r'^refs/tags/(v?)(\d+)\.(\d+)\.(\d+)\^?$')

_FAILED = ('failed', 'errored', 'timed_out')
_WAIT = 30

# Job names the deployment outcome is read by: `deploy-prod` deploys,
# `hold-prod` holds the pipeline until a human presses the button.
_DEPLOY_PREFIX = 'deploy'
_HOLD_PREFIX = 'hold'

# Statuses of a job that has not started: no times in the list nor in its
# card — we do not go there, an extra call per every waiting job.
_UNRUN = ('', 'not_run', 'blocked', 'queued', 'pending', 'scheduled', 'action_pending',
          'on_hold', 'unauthorized')

# What an unknown time is drawn as in the trace line.
_NONE = '-'


def circleci_release_tag_semver(ref: str) -> tuple[int, int, int] | None:
    """The release semver of a git ref: (major, minor, patch), None for any other ref.

    Search: parse a tag ref into a semver triple, is this ref a release tag, version
    numbers of a git ref without a tag object

    A full ref line is read — `refs/tags/v1.2.3`, `refs/tags/1.2.3`, with the optional
    `^` peeling mark at the end (the `^{}` form ls-remote appends to annotated tags is
    another ref and does not parse, as `_TAG_RX` has always had it). A bare tag name
    (`v1.2.3`) is not a ref — None.

    Args:
        ref: the full ref name, as `git ls-remote` prints it.

    Returns:
        tuple[int, int, int] | None: the three numbers, None otherwise.
    """
    m = _TAG_RX.match(ref)
    if not m:
        return None
    return (int(m.group(2)), int(m.group(3)), int(m.group(4)))


def circleci_release_next_tag(repo_dir: str = '.', prefix: str = '') -> str:
    """The next tag from origin tags: max semver + 1 to the patch.

    Search: the next release tag number, max semver plus one patch, next version from origin tags

    Args:
        repo_dir: the repository directory.
        prefix: the required prefix (`v`); tags without it do not take part.

    Returns:
        a string like `v3.1.73`.
    """
    best = (0, 0, 0, '', 'v')
    for ref in _ls_remote(repo_dir):
        semver = circleci_release_tag_semver(ref)
        if semver is None:
            continue
        mark = 'v' if ref.startswith('refs/tags/v') else ''
        if prefix != '' and mark != prefix:
            continue
        got = (*semver, ref, mark)
        if got[:3] > best[:3]:
            best = got
    if best[:3] == (0, 0, 0):
        raise RuntimeError('origin has no semver tag at all — wrong prefix?')
    major, minor, patch, _, mark = best
    return f'{mark}{major}.{minor}.{patch + 1}'


def circleci_release_tag(repo_dir: str = '.', tag: str = '', message: str = '',
                        ref: str = 'refs/heads/master') -> dict:
    """Put an annotated tag on the branch head (origin/master by default) and push.

    Search: put an annotated tag and push, tag the branch head for release, push a version tag to origin

    Args:
        repo_dir: the repository directory.
        tag: the name; empty — `circleci_release_next_tag`.
        message: the tag annotation; empty — the name.
        ref: the source ref (`refs/heads/master` etc.).

    Returns:
        {'tag', 'sha'}.

    Raises:
        RuntimeError: the tag is already on origin, the ref sha is unknown (even
            after fetch) or the push did not go through.
    """
    # ls-remote shows origin's refs, while `git tag -a <tag> <sha>` works over
    # LOCAL objects: after a merge through gh the clone may not have seen them —
    # `fatal: bad object type`. First fetch, then the sha lookup.
    _run(['git', '-C', repo_dir, 'fetch', 'origin', '--tags', '--quiet'])
    refs = _ls_remote(repo_dir)
    tag = tag or circleci_release_next_tag(repo_dir)
    if f'refs/tags/{tag}' in refs:
        raise RuntimeError(f'tag {tag} is already on origin — take the next via '
                           f'circleci_release_next_tag or set it explicitly')
    parts = ref.split('/')
    sha = refs.get(ref) or refs.get(f'refs/heads/{ref}') or \
        next((s for r, s in refs.items() if r.endswith('/' + parts[-1])), '')
    if not sha:
        raise RuntimeError(f'the sha of ref {ref} is unknown even after '
                           f'`git fetch origin --tags` — there is nothing to tag')
    _run(['git', '-C', repo_dir, 'tag', '-a', tag, sha, '-m', message or tag])
    _run(['git', '-C', repo_dir, 'push', 'origin', tag])
    return {'tag': tag, 'sha': sha}


def circleci_release_wait(slug: str, tag: str, timeout: int = 1800,
                          interval: int = _WAIT, until: str = 'hold') -> dict:
    """Wait for the tag's pipeline.

    Search: wait for the tag pipeline to finish, did the release build pass, poll the pipeline of a version tag

    Args:
        slug: `gh/org/repo`.
        tag: the tag name — it is also the pipeline "branch" for the API.
        timeout: the waiting ceiling, seconds.
        interval: the pause between polls, seconds.
        until: `hold` — stop at the approval; `done` — go to the end
               (hold is waited through in that case).

    Returns:
        {'state': 'hold'|'success'|'failed'|'timeout', 'number', 'workflows'}
        plus `timeline` — the job trace (`circleci_release_timeline`) and, when the
        event happened, `deployed_at` with `hold_approved_at`.

    A 404 "Pipeline run not found" on a just-pushed tag is the startup race / API lag
    `circleci_board` rides out: while the pipeline card is on the exception the target
    stays pending and the loop polls it until `timeout` (state `timeout`), never a
    traceback. A 404 without a card (a foreign endpoint) is a refusal and propagates.
    """
    deadline = time.monotonic() + timeout
    last = {}
    noted = False
    while time.monotonic() < deadline:
        try:
            last = circleci_api_latest_jobs(slug, branch=tag)
        except CircleCiNotFound as err:
            if err.pipeline is None:
                raise  # not the pipeline's workflows: a real 404, not lag (as circleci_board)
            # the pipeline exists, its workflows are not readable yet — pending until the
            # deadline; the API-lag remark is printed once, not every tick
            if not noted:
                print(f'{slug} {tag}: {CIRCLECI_BOARD_LAG_NOTE}', file=sys.stderr)
                noted = True
            last = {}
        if last:
            statuses = [w['status'] for w in last['workflows'].values()]
            # `last` first, `state` after: latest_jobs carries its own pipeline 'state'
            # ('created'/'executing'); it must not overwrite the computed outcome
            if any(s in _FAILED for s in statuses) or last['state'] in _FAILED:
                return _finish(slug, last, 'failed')
            if all(s == 'success' for s in statuses):
                return _finish(slug, last, 'success')
            if 'on_hold' in statuses and until == 'hold':
                return _finish(slug, last, 'hold')
        time.sleep(interval)
    return _finish(slug, last, 'timeout')


def circleci_release_timeline(slug: str, pipeline_number) -> list:
    """The pipeline job trace: who ran when — by start time, in UTC.

    Search: pipeline job trace by start time, who ran when in the pipeline, jobs of a release in utc order

    Args:
        slug: `gh/org/repo`.
        pipeline_number: the pipeline number (not the uuid).

    Returns:
        list[{'name', 'workflow', 'job_number', 'status', 'started_at',
        'stopped_at', 'seconds'}] one per job of all the pipeline workflows;
        times as ISO strings in UTC (`''` if the job has not started yet:
        `queued`, a stuck `hold-prod`), with `seconds` being `None` then.

    Raises:
        RuntimeError: no pipeline with that number is visible.

    ⚠ Times in a workflow job list are poorer than in the job card: a finished job
    there may only have `started_at`, so whatever is unread is read out with
    `circleci_api_job` — one extra card per job that had a status but no times.
    The read-out happens once per pass: in `circleci_release_wait` the trace is
    built once, when the pipeline is watched through, not in every poll.
    ⚠ A job standing on approvals (`on_hold`) is not disturbed with a card — it has
    no times there, and `hold_approved_at` appears only when the button is
    pressed and the job stopped.
    """
    card = circleci_api_pipeline(slug, number=pipeline_number)
    if not card:
        raise RuntimeError(f'pipeline #{pipeline_number} is not visible for {slug} — '
                           f'is the number fresh?')
    rows = []
    for w in circleci_api_workflows(card['id']):
        for j in circleci_api_jobs(w['id']):
            rows.append(_row(w, j))
    rows.sort(key=_order)
    return rows


def circleci_release_timeline_line(row: dict) -> str:
    """The trace line of one job: `name status started_at..stopped_at (duration)`.

    Search: one job trace line, name status start and stop with duration, a single timeline row of a ci job
    """
    return (f"{row['name']} {row['status']} "
            f"{row['started_at'] or _NONE}..{row['stopped_at'] or _NONE} "
            f"({_dur_text(row['seconds'])})")


def circleci_release_deploy_times(rows: list) -> dict:
    """The deployment times from the trace — what the prod logs and database are reconciled with.

    Search: look at the deployments; when was the deployment;
    what time did deploy-prod run; the time of the last deployment.

    Args:
        rows: lines of `circleci_release_timeline`.

    Returns:
        `{'deployed_at': ...}` — the stop of the latest successful `deploy*` job;
        `{'hold_approved_at': ...}` — the stop of a successful `hold*`, i.e. the
        moment a human approved the pipeline. No key if the event did not happen.
    """
    out = {}
    for key, mark in (('deployed_at', _DEPLOY_PREFIX), ('hold_approved_at', _HOLD_PREFIX)):
        done = [r['stopped_at'] for r in rows
                if r['name'].startswith(mark) and r['status'] == 'success' and r['stopped_at']]
        if done:
            out[key] = max(done)
    return out


def _finish(slug: str, last: dict, state: str) -> dict:
    """The waiting outcome plus the job trace; the trace must not crash the waiting."""
    got = {**last, 'state': state}
    if not last.get('number'):
        return got
    try:
        rows = circleci_release_timeline(slug, last['number'])
    except RuntimeError as err:
        # the trace API gave nothing — the outcome does not change, but silence is not allowed
        return {**got, 'timeline_error': str(err)}
    return {**got, 'timeline': rows, **circleci_release_deploy_times(rows)}


def _row(workflow: dict, job: dict) -> dict:
    """The trace line from the workflow card + the jobs list job."""
    start, stop, seconds = _times(job)
    status = job.get('status') or ''
    if job.get('id') and status not in _UNRUN and (not start or not stop):
        try:
            later = _times({**job, **circleci_api_job(job['id'])})
        except RuntimeError:
            later = (None, None, None)  # the card is unavailable — a line without times
        start = start or later[0]
        stop = stop or later[1]
        seconds = seconds if seconds is not None else later[2]
    if start and stop and seconds is None:
        seconds = int((stop - start).total_seconds())
    return {'name': job.get('name') or '', 'workflow': workflow.get('name') or '',
            'job_number': job.get('job_number') or 0, 'status': status,
            'started_at': _text(start), 'stopped_at': _text(stop), 'seconds': seconds}


def _times(job: dict) -> tuple:
    """Job times from any API answer: start, stop, duration in seconds.

    The stop is called `stopped_at` in some endpoints and `finished_at` in others,
    and the duration — `duration`; we take what is there, the missing stays `None`.
    """
    start = _ts(job.get('started_at'))
    stop = _ts(job.get('stopped_at') or job.get('finished_at'))
    seconds = _secs(job.get('duration'))
    if seconds is None and start and stop:
        seconds = int((stop - start).total_seconds())
    return start, stop, seconds


def _secs(value) -> int | None:
    """The API answer duration in seconds: a number is it, anything else — None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _ts(value) -> datetime | None:
    """The API ISO time (`2026-11-18T09:31:02.417Z`) as naive UTC; garbage — None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        got = datetime.fromisoformat(text)
    except ValueError:
        return None
    if got.tzinfo is not None:
        got = got.astimezone(timezone.utc).replace(tzinfo=None)
    return got


def _text(when: datetime | None) -> str:
    """A naive UTC datetime in the same format as in the API answers; empty — empty string."""
    return when.strftime('%Y-%m-%dT%H:%M:%SZ') if when else ''


def _dur_text(seconds) -> str:
    """The duration in readable form: `45s`, `1m09s`, `2h03m`; without it — `-`."""
    if seconds is None:
        return _NONE
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f'{seconds}s'
    if seconds < 3600:
        return f'{seconds // 60}m{seconds % 60:02d}s'
    return f'{seconds // 3600}h{seconds % 3600 // 60:02d}m'


def _order(row: dict) -> tuple:
    """The trace order: by start time; the timeless (queued, a stuck hold) — last.

    ISO strings of one format compare as times, no business with datetime here.
    Without the start key the order is by job number, and for the timeless ones
    by name: it does not depend on the order the API answered them.
    """
    return (not row['started_at'], row['started_at'], row['job_number'], row['name'])


def _ls_remote(repo_dir: str) -> dict:
    """ref -> sha from origin in one command (`ls-remote --refs`)."""
    out = _run(['git', '-C', repo_dir, 'ls-remote', '--refs', 'origin'])
    refs = {}
    for line in out.splitlines():
        sha, _, ref = line.partition('\t')
        refs[ref.strip()] = sha.strip()
    return refs


def _run(argv: list) -> str:
    got = subprocess.run(argv, capture_output=True, text=True)
    if got.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)} -> {got.stderr.strip()[:200]}")
    return got.stdout


def _cli(argv=None):
    """CLI: `python -m circleci_.circleci_release next|ship|wait|timeline --repo PATH …`.

    Exit codes: 0 — success, 5 — hold (approval), 4 — failed, 3 — timeout; 2 — a refusal
    (the repo dir is not a git clone, origin has no semver tag, a foreign-endpoint 404),
    1 — a missing --tag/--pipeline. A refusal is not a crash: a wrong repo name or a
    fresh-pipeline 404 exits with a message or is waited out as API lag, never a traceback.
    """
    ap = ToolArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('cmd', choices=('next', 'ship', 'wait', 'timeline'))
    ap.add_argument('--repo', default='.', help='the repository directory')
    ap.add_argument('--tag', default='', help='the tag name; empty — the next one')
    ap.add_argument('--pipeline', type=int, default=0, help='the pipeline number for the timeline')
    ap.add_argument('--until', choices=('hold', 'done'), default='hold')
    ap.add_argument('--timeout', type=int, default=1800)
    a = ap.parse_args(argv)
    try:
        _release_cmd(a)
    except RuntimeError as exc:
        # a wrong repo dir / a short name from the wrong cwd / no semver tag / a foreign
        # 404 is a usage refusal, not a crash: the message to stderr, code 2 (not a traceback 70)
        print(f'error: {exc}', file=sys.stderr)
        raise SystemExit(2)


def _release_cmd(a):
    """The dispatch of one release subcommand; a RuntimeError is a refusal `_cli` turns into code 2."""
    if a.cmd == 'next':
        print(circleci_release_next_tag(a.repo))
        return
    slug = circleci_api_slug(a.repo)
    if a.cmd == 'timeline':
        if not (a.pipeline or a.tag):
            raise SystemExit('timeline needs --tag or --pipeline')
        number = a.pipeline or (circleci_api_pipeline(slug, branch=a.tag) or {}).get('number')
        if not number:
            raise SystemExit(f'no pipeline for {a.pipeline or a.tag} is not visible for {slug}')
        rows = circleci_release_timeline(slug, number)
        print(f'pipeline #{number} {slug}')
        for job in rows:
            print('  ' + circleci_release_timeline_line(job))
        extra = ' '.join(f'{k}={v}' for k, v in circleci_release_deploy_times(rows).items())
        print(f'  {extra}' if extra else '  there was no successful `deploy*` deployment')
        return
    tag = a.tag
    if a.cmd == 'ship':
        tag = circleci_release_tag(a.repo, tag).get('tag') or tag
        print(f'tag {tag} pushed, waiting for the pipeline {slug}…')
    elif not tag:
        raise SystemExit('wait needs --tag')
    got = circleci_release_wait(slug, tag, a.timeout, until=a.until)
    for name, wf in (got.get('workflows') or {}).items():
        print(f'  workflow {name}: {wf["status"]}')
    if got.get('timeline_error'):
        print(f'  the job trace is unavailable: {got["timeline_error"]}')
    elif got.get('timeline'):
        print('  the job trace (UTC):')
        for job in got['timeline']:
            print('    ' + circleci_release_timeline_line(job))
    end = {'success': 'SUCCESS', 'hold': 'HOLD_WAITING_APPROVAL',
           'failed': f"FAILED pipeline={got.get('number')}",
           'timeout': 'TIMEOUT'}[got['state']]
    code = {'success': 0, 'hold': 5, 'failed': 4, 'timeout': 3}[got['state']]
    # keys are only appended to the line end: parsing by `RESULT=`/`pipeline=`
    # must not sense any difference from the old format
    line = f'RESULT={end} tag={tag} pipeline={got.get("number", "?")}'
    for key in ('deployed_at', 'hold_approved_at'):
        if got.get(key):
            line += f' {key}={got[key]}'
    print(line)
    raise SystemExit(code)


if __name__ == '__main__':
    _cli()
