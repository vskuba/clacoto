"""
CircleCI API v2: pipelines, workflows, jobs — no poking at endpoints by hand.

Search: CircleCI API pipelines workflows jobs, job log output, why pipeline failed, CircleCI endpoint traps.
Documentation: circleci_api

The module was born in an outage where getting "why it failed" by hand cost hours
of poking: the API traps are not written to be found right away, and they look
like a broken endpoint. The trap map is in the docstring — that is half of the
module's value.

## API map (verified on a live project, 2026-11)

* **Logs go through the v1.1 card, not v2.** v2 has no output endpoints
  (`openapi.json` is silent), and that misled: it seemed there were no logs at
  all. But `/api/v1.1/project/{slug}/{number}` answers to the **same CCIPAT
  token** (the `Circle-Token` header), and in the card every step carries
  `actions[0].output_url` — a presigned address of the console stream
  (`…/api/private/output/presigned/…`), whose body is a JSON array of chunks
  `{"message": …}`. That is the full job log: `circleci_api_job_log`. People
  used to believe the only path to a log was a human pressing `Rerun Job with
  SSH`; now that is only for interactive debugging.
* **workflow is asked by the pipeline uuid, not the number**: `/pipeline/687/...`
  answers "Invalid pipeline ID" — that reads like a broken endpoint, and it is a
  number where a uuid belongs.
* **404 `Pipeline run not found` on `pipeline/<uuid>/workflow` (and on `workflow/<uuid>/job`)
  — is a race, not a failure**: workflows come up seconds after the pipeline, and on
  CircleCI incident days (status.circleci.com, "Issues with loading pipeline
  data") the API serves pipeline data tens of minutes — sometimes hours — later
  than it creates them. `circleci_api_latest_jobs` hangs the pipeline card on the
  exception (`CircleCiNotFound.pipeline`) — 404 with a card means "the pipeline
  exists, workflows are not readable yet", 404 without a card — a refusal on the
  merits (see.
  `circleci_board_wait`).
* **GraphQL (`circleci.com/graphql`) is a dead end**: it answers without auth, has
  no introspection, no pipeline/job fields were found under the token. Do not
  waste time.
* **The token is read-only: any POST gives `403 Permission denied`.** Verified
  2026-11-18 on `workflow/{uuid}/rerun` and on pipeline start
  `project/{slug}/pipeline` (same as the Approval `hold-prod`). If it is not code
  that failed but infrastructure (e.g. `setup` did not fetch the pipeline:
  `tar: This does not look like a tar archive`), a human reruns with the
  "Rerun workflow from failed" button in the UI. A rerun wrapper for this token
  is pointless.
* The chain that works: `pipeline?branch=` → (uuid) `pipeline/{uuid}/workflow`
  → (uuid) `workflow/{uuid}/job` → (uuid) `jobs/{uuid}`.

## What is here

* `circleci_api_token` — the token from the environment or `~/.config/circleci_token`.
* `circleci_api_pipelines` — the project pipelines, optional branch filter.
* `circleci_api_pipeline` — one pipeline card by branch/tag or by number.
* `circleci_api_workflows` — the workflows of a pipeline (by uuid).
* `circleci_api_jobs` — the workflow jobs with numbers, statuses and uuids.
* `circleci_api_job` — one job detail (times; no logs — see the map).
* `circleci_api_job_log` — the full job log: v1.1 card → the step output_url.
* `circleci_api_latest_jobs` — the whole chain down to the jobs of the branch's last pipeline.

CLI:

    python -m circleci_.circleci_api pipelines --slug gh/org/repo --branch dev
    python -m circleci_.circleci_api pipeline --slug gh/org/repo --branch v3.1.72
    python -m circleci_.circleci_api pipeline --slug gh/org/repo --number 687
    python -m circleci_.circleci_api jobs --slug gh/org/repo --branch dev
    python -m circleci_.circleci_api jobs --workflow <uuid-workflow>
    python -m circleci_.circleci_api job-log --job 3957 --tail 40

⚠ `slug` is `gh/<org>/<repo>` (or the git-remote of the current directory, if the
directory is a clone of that very project).
"""
import argparse
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

BASE = 'https://circleci.com/api/v2'
BASE_V1 = 'https://circleci.com/api/v1.1/project'


class CircleCiError(RuntimeError):
    """An HTTP failure of CircleCI: code, address and a piece of body — a RuntimeError
    descendant so old `except RuntimeError` did not scatter, and new readers tell codes apart."""

    def __init__(self, code: int, url: str, body: str = ''):
        super().__init__(f'{code} {url}: {body}')
        self.code = code
        self.url = url
        self.body = body


class CircleCiNotFound(CircleCiError):
    """404. For a pipeline's workflow data (`pipeline/<uuid>/workflow`,
    `workflow/<uuid>/job`) it is a startup race (hours on incident days), not a
    target failure. `circleci_api_latest_jobs` hangs `pipeline` on the exception
    — the card of the pipeline whose workflows were not waited out; the card's
    presence is what tells a lag-404 ("wait") from a refusal on a foreign
    endpoint."""

    pipeline: dict | None = None


def circleci_api_token() -> str:
    """The CircleCI token: the `CIRCLE_TOKEN` environment, else `~/.config/circleci_token`.

    Search: where the circleci token comes from, circle token from env or home file, circleci credentials

    Raises:
        RuntimeError: no token in either place.
    """
    tok = os.environ.get('CIRCLE_TOKEN', '').strip()
    if tok:
        return tok
    path = os.path.expanduser('~/.config/circleci_token')
    if os.path.exists(path):
        return open(path).read().strip()
    raise RuntimeError('no CircleCI token: set CIRCLE_TOKEN or ~/.config/circleci_token')


def circleci_api_slug(repo_dir: str = '.') -> str:
    """The project slug `gh/org/repo` from the git-remote of the current directory.

    Search: which repository is this; which repository in circleci;
    which repository is this directory from; the repository slug `gh/org/repo`.

    Raises:
        RuntimeError: the directory is not git or the remote lacks github.com.
    """
    try:
        url = subprocess.run(['git', '-C', repo_dir, 'remote', 'get-url', 'origin'],
                             capture_output=True, text=True, check=True).stdout.strip()
    except subprocess.CalledProcessError:
        raise RuntimeError(f'not a git clone: {repo_dir}')
    for sep in ('github.com:', 'github.com/'):
        if sep in url:
            tail = url.split(sep, 1)[1].removesuffix('.git').strip('/')
            if '/' in tail:
                return 'gh/' + tail
    raise RuntimeError(f'the remote has no github.com: {url}')


def circleci_api_get(path: str, params: dict | None = None,
                     token: str | None = None, timeout: float = 15,
                     base: str = BASE):
    """A GET to the API (v2 by default); returns parsed JSON.

    Search: a get request to the circleci api, circleci rest json call, circleci api v2 request

    Args:
        path: the path after the version, e.g. `project/gh/org/repo/pipeline`.
        params: query parameters, empty ones dropped.
        token: overrides `circleci_api_token`.
        base: the version prefix; `BASE_V1` for v1.1 cards.

    Raises:
        CircleCiError: an HTTP error — the answer text in the message; at 404 —
            `CircleCiNotFound` (both are RuntimeError descendants).
    """
    tok = token or circleci_api_token()
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in (None, '')})
    url = f'{base}/{path}' + (f'?{query}' if query else '')
    req = urllib.request.Request(url, headers={'Circle-Token': tok})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        cls = CircleCiNotFound if err.code == 404 else CircleCiError
        raise cls(err.code, url, err.read().decode(errors='replace')[:200])


def circleci_api_pipelines(slug: str, branch: str = '', page_size: int = 20,
                           page_token: str = '') -> dict:
    """The project pipelines, freshest on top.

    Search: list of pipelines of the project, latest circleci pipelines for a branch, pipeline history of a repo

    Args:
        slug: `gh/org/repo`.
        branch: a branch filter; empty — all.
        page_size: a page of up to 100.
        page_token: the next page from the previous answer.

    Returns:
        `{'items': [...], 'next_page_token': ...}`; items carry `id` (a uuid),
        `number`, `state`, `vcs.revision`, `vcs.branch`.
    """
    return circleci_api_get(f'project/{slug}/pipeline',
                            {'branch': branch, 'page-size': page_size,
                             'page-token': page_token})


def circleci_api_pipeline(slug: str, branch: str = '', number: int = 0, pages: int = 3) -> dict:
    """One pipeline card — by branch (by tag for a tag pipeline) or by number.

    Search: one pipeline card by branch or number, the latest pipeline of a branch, circleci pipeline by number or tag

    Args:
        slug: `gh/org/repo`.
        branch: the branch name; for a release pipeline of a tag push — the tag name.
        number: the pipeline number; when set, the branch is not looked at.
        pages: how many pages of 100 to walk (by number — until they run out).

    Returns:
        The first matching item: `id` (the uuid for `circleci_api_workflows`),
        `number`, `state`, `vcs`; `{}` — the pipeline is not visible.

    Raises:
        RuntimeError: an API refusal (see `circleci_api_get`).

    ⚠ A tag is not served by the `branch=` filter: a tag pipeline has an empty
    branch in `vcs` and the name in `vcs.tag`. After a filter miss we retry
    without it and compare on the spot; the branch filter is also checked on the
    spot — old instances answered without it.
    """
    if number:
        return _pipeline_scan(slug, '', pages, lambda p: _num(p.get('number')) == _num(number))
    for filt in (branch, ''):
        hit = _pipeline_scan(slug, filt, pages, lambda p: _named(p, branch))
        if hit:
            return hit
    return {}


def circleci_api_workflows(pipeline_id: str) -> list:
    """The workflows of a pipeline: `name`, `status`, `id` (the uuid for `circleci_api_jobs`).

    Search: workflows of a pipeline, pipeline workflow names and statuses, workflow uuids of a pipeline

    Raises:
        RuntimeError: a pipeline number was passed instead of the uuid ("Invalid pipeline ID").
    """
    return circleci_api_get(f'pipeline/{pipeline_id}/workflow')['items']


def circleci_api_jobs(workflow_id: str) -> list:
    """The workflow jobs: `name`, `job_number`, `status`, `id` (the uuid for `circleci_api_job`).

    Search: jobs of a workflow, workflow job names and statuses, job uuids to fetch a job
    """
    return circleci_api_get(f'workflow/{workflow_id}/job')['items']


def circleci_api_job(job_id: str) -> dict:
    """The job detail by uuid: `started_at`/`stopped_at` times, status. No log here.

    Search: circleci job details by uuid, job start and stop times, job status detail
    """
    return circleci_api_get(f'jobs/{job_id}')


def circleci_api_job_log(slug: str, job_number: int, step: str = '',
                         all_steps: bool = False) -> str:
    """The full console log of a job, cleaned of ANSI codes and `\\r`.

    Search: the console log of a circleci job, full job log without ansi codes, which step of the job failed

    The path: the v1.1 card (`project/{slug}/{number}`) → steps → the actions'
    `output_url` → JSON chunks `{"message": ...}`. By default the failed step is
    taken (exit_code != 0) or, if none is recognized, the steps with logs at
    full; `step` — a substring of the step name, `all_steps` — gather
    everything.

    Raises:
        RuntimeError: the card or the step stream is unavailable.
    """
    card = circleci_api_get(f'{slug}/{job_number}', base=BASE_V1, timeout=30)
    steps = card.get('steps', [])
    chosen = []
    for s_ in steps:
        if step and step not in (s_.get('name') or ''):
            continue
        acts = s_.get('actions') or []
        # without a step we take only the failed one; an empty exit_code means the
        # step has not reported yet, it is not a failure
        if all_steps or step or any(a.get('exit_code') for a in acts):
            chosen.append((s_, acts))
    if not chosen and not step:
        chosen = [(s_, s_.get('actions') or []) for s_ in steps]
    parts = []
    for s_, acts in chosen:
        name = s_.get('name') or ''
        for a in acts:
            url = a.get('output_url')
            if not url:
                continue
            req = urllib.request.Request(url, headers={'Circle-Token': circleci_api_token()})
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = resp.read().decode('utf-8', 'replace')
            try:
                chunks = json.loads(body)
                body = ''.join(c.get('message', '') for c in chunks)
            except (json.JSONDecodeError, AttributeError):
                pass
            parts.append(f'===== step: {name} =====\n' + _clean(body))
    if not parts:
        raise RuntimeError(f'step {step!r} has no log in job {job_number}')
    return '\n'.join(parts)


def circleci_api_latest_jobs(slug: str, branch: str) -> dict:
    """The jobs of the branch's last pipeline at once — the whole chain in one call.

    Search: all jobs of the last pipeline of a branch, whole ci chain of the branch at once, latest pipeline jobs per repo branch

    Returns:
        `{'number', 'state', 'revision', 'workflows': {name: {'status',
        'jobs': {name: {'status', 'job_number', 'id'}}}}}`;
        an empty dict if the branch has no pipelines at all.

    The pipeline is found by `circleci_api_pipeline` — the tag trap lives there too:
    a release pipeline (a `v*` tag push) is not served by the `branch=` filter.

    ⚠ A rerun leaves the old workflow in the pipeline: two rows with one name, the
    newest first. The newest one counts, so a failure fixed by a rerun is not a failure.
    """
    p = circleci_api_pipeline(slug, branch=branch)
    if not p:
        return {}
    out = {'number': p['number'], 'state': p['state'],
           'revision': p.get('vcs', {}).get('revision', ''), 'workflows': {}}
    try:
        # the rows come newest first: the old run goes first, the rerun of the same name over it
        newest = {w['name']: w for w in sorted(reversed(circleci_api_workflows(p['id'])),
                                               key=lambda w: w.get('created_at') or '')}
        # jobs are the same story: on incident days 404 also comes from workflow/<uuid>/job
        out['workflows'] = {w['name']: {
            'status': w['status'],
            'jobs': {j['name']: {'status': j['status'],
                                 'job_number': j['job_number'],
                                 'id': j['id']}
                     for j in circleci_api_jobs(w['id'])}
        } for w in newest.values()}
    except CircleCiNotFound as err:
        # the pipeline exists, workflow data is unreadable — waiters decide by the card
        err.pipeline = p
        raise
    return out


def _clean(text: str) -> str:
    """The console stream to readable text: ANSI, `\\r` as in `docker compose`."""
    text = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', text)
    return text.replace('\r\n', '\n').replace('\r', '')


def _pipeline_scan(slug: str, filt: str, pages: int, keep) -> dict:
    """The first pipeline that passes `keep`, walking up to `pages` pages (freshest on top)."""
    token = ''
    for _ in range(max(1, pages)):
        got = circleci_api_pipelines(slug, branch=filt, page_size=100, page_token=token)
        for p in got.get('items') or ():
            if keep(p):
                return p
        token = got.get('next_page_token') or ''
        if not token:
            break
    return {}


def _named(pipeline: dict, name: str) -> bool:
    """The pipeline is named by `name`, a branch or a tag; an empty `name` fits any."""
    if not name:
        return True
    vcs = pipeline.get('vcs') or {}
    return name in (vcs.get('branch'), vcs.get('tag'))


def _num(value) -> int:
    """The pipeline number as int: the API answer gives int, the CLI a string; junk — 0."""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _cli(argv=None):
    ap = ToolArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('cmd', choices=['pipelines', 'pipeline', 'workflows', 'jobs', 'job-log'])
    ap.add_argument('--slug', default='', help='gh/org/repo; empty — from the git-remote of the directory')
    ap.add_argument('--branch', default='')
    ap.add_argument('--number', type=int, default=0, help='the pipeline number for pipeline')
    ap.add_argument('--pipeline', default='', help='the pipeline uuid (not the number)')
    ap.add_argument('--workflow', default='', help='uuid workflow')
    ap.add_argument('--limit', type=int, default=10)
    ap.add_argument('--job', type=int, default=0, help='the job number for job-log')
    ap.add_argument('--step', default='', help='a substring of the step name')
    ap.add_argument('--tail', type=int, default=0, help='the last N lines of the log')
    a = ap.parse_args(argv)
    slug = a.slug or circleci_api_slug()

    if a.cmd == 'job-log':
        if not a.job:
            raise SystemExit('--job <number> is required')
        log = circleci_api_job_log(slug, a.job, step=a.step, all_steps=a.step == '')
        if a.tail:
            log = '\n'.join(log.splitlines()[-a.tail:])
        print(log)
        return
    if a.cmd == 'pipeline':
        p = circleci_api_pipeline(slug, branch=a.branch, number=a.number)
        if not p:
            raise SystemExit(f'pipeline {a.number or a.branch} is not visible for {slug}')
        v = p.get('vcs', {})
        print(f"{p['number']} {v.get('branch') or v.get('tag') or '?'} {p['state']} "
              f"{v.get('revision', '')[:7]} {p['id']}")
        return
    if a.cmd == 'pipelines':
        for p in circleci_api_pipelines(slug, branch=a.branch,
                                        page_size=a.limit)['items']:
            v = p.get('vcs', {})
            print(f"{p['number']} {v.get('branch') or v.get('tag') or '?'} "
                  f"{p['state']} {v.get('revision', '')[:7]} {p['id']}")
    elif a.cmd == 'workflows':
        if not a.pipeline:
            raise SystemExit('--pipeline <uuid> is required')
        for w in circleci_api_workflows(a.pipeline):
            print(f"{w['name']} {w['status']} {w['id']}")
    else:
        wid = a.workflow
        if not wid:
            got = circleci_api_latest_jobs(slug, a.branch)
            if not got:
                raise SystemExit(f'branch {a.branch} has no pipelines')
            print(f"pipeline #{got['number']} {got['state']} {got['revision'][:7]}")
            for name, w in got['workflows'].items():
                for jn, j in w['jobs'].items():
                    print(f"  {jn} {j['status']} #{j['job_number']} {j['id']}")
            return
        for j in circleci_api_jobs(wid):
            print(f"{j['name']} {j['status']} #{j['job_number']} {j['id']}")


if __name__ == '__main__':
    _cli()
