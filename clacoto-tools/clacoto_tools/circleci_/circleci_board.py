"""
A CircleCI status board: one table of the last pipelines over repo×branch targets.

Search: CircleCI status board, watch several branches at once, pipeline table over repos and branches, wait until CI final.
Documentation: circleci_release

`circleci_watch` guards one branch at a time, while a deployment check needs to
watch several branches of several services at once. Running `--probe` per branch
by hand means assembling the answer by eye; here it is one command: the board
shows the state at a glance, and `--wait` sits until every target is final and
prints a line per change — a background run shows progress, not silence.

## What is here

* `circleci_board_targets(args, repos, branches)` — targets from `slug:branch` and
  from the direct product `--repos` × `--branches` (with the `gh/AcmeCorp/` prefix).
* `circleci_board_snapshot(targets)` — one snapshot: a line per target with the
  pipeline number, sha, workflow statuses and a verdict; a pipeline whose
  workflows the API does not serve yet — verdict `pending (CircleCI API lag)`,
  not "no pipelines".
* `circleci_board_state(workflows)` — the verdict from workflow statuses: `success` /
  `failed` / `hold` / `running` / `empty`.
* `circleci_board_gh_jobs(slug, revision)` — the fallback source when workflows
  are unreadable: the GitHub statuses of the commit (`ci/circleci: <job>`), which
  CircleCI reports reliably even in the hours when its own API is silent.
* `circleci_board_wait(targets, ...)` — polling until each target is final, `(rows, timed_out)`.
* `circleci_board_exit(rows)` — the exit code: 0 — all success, 4 — a failure,
  5 — waiting for approvals, 3 — still running or timed out.

⚠ `on_hold` shows on the board as `hold` and, unlike in `circleci_watch`, counts
as final: waiting for manual approvals is an outcome, not a hang (and
`circleci_release` treats it the same way).
⚠ Workflows of a fresh pipeline come up seconds after it, and on CircleCI
incident days the API serves pipeline data tens of minutes — sometimes hours —
later than it creates them (status.circleci.com, "Issues with loading pipeline
data"). 404 "Pipeline run not found" on a pipeline's workflows — is lag at any
pipeline age: in `--wait` such a target is pending, the loop polls it until
`timeout` itself and never prints a traceback; without `--wait` the line still
names the pipeline by number and sha with the lag verdict. While workflows are
unreadable, the board takes job statuses from the GitHub statuses of the
revision (`circleci_board_gh_jobs`) — they survive even in such hours; if that
is unreadable too — the verdict stays `pending (CircleCI API lag)`. The line
"no pipelines" — only about a branch without pipelines at all. 404 without a
pipeline card (a foreign endpoint) — a refusal at once.
⚠ The `setup` workflow spawns `build-n-deploy` in the same pipeline and appears in
the workflow list before the spawned one: `setup=success` alone means nothing —
the target is final when **all** workflows of the pipeline are final.

CLI:

    python -m circleci_.circleci_board gh/AcmeCorp/acme-service-apm:dev \\
        gh/AcmeCorp/acme-service-apm:staging [--wait] [--timeout 1500] [--interval 30] [--json]
    python -m circleci_.circleci_board --repos acme-service-apm,acme-service-accounts \\
        --branches dev,staging --wait

Machine contract (read by the stats core):
Crash codes: 70
Usage codes: 1, 2
No-result codes: 3, 4, 5

"""
import argparse
import json
import os
import sys
import time

from clacoto_tools.circleci_.circleci_api import CircleCiNotFound, circleci_api_latest_jobs
from clacoto_tools.git_.git_commit_status import git_commit_status_checks
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# The slug prefix for `--repos`: repos are called by short name. The organization is
# one's own per install — `CIRCLECI_BOARD_PREFIX` in the environment (`gh/<org>/`).
CIRCLECI_BOARD_PREFIX = os.environ.get('CIRCLECI_BOARD_PREFIX', 'gh/AcmeCorp/')

# A CircleCI slug starts with the vcs type: `gh/<org>/<repo>` in the cloud,
# `-enterprise` on servers. A short repo name without a prefix — only via `--repos`.
CIRCLECI_BOARD_VCS = ('gh/', 'bb/', 'gh-enterprise/', 'bb-enterprise/')

# Rarer — you learn of a failure a step late; more often — you knock in vain
# (the same considerations as for CIRCLECI_WATCH_EVERY).
CIRCLECI_BOARD_INTERVAL = 30

# Pipelines with a deploy run for tens of minutes; longer — a reason to look by eye.
CIRCLECI_BOARD_TIMEOUT = 1500

# Final workflow statuses in the board output (`on_hold` → `hold`). `not_run` —
# skipped and will not run (as in circleci_watch); `hold` is final here, unlike
# in watch: an approval is waited by a human, not a timer.
CIRCLECI_BOARD_FINAL = ('success', 'failed', 'errored', 'error', 'canceled', 'not_run', 'hold')

# Final but not success — they make the verdict `failed`.
CIRCLECI_BOARD_BAD = ('failed', 'errored', 'error', 'canceled', 'not_run')

# The verdict of a target whose pipeline is visible but whose workflows the API
# does not serve yet: 404 "Pipeline run not found" (a startup race or a lag on
# incident days) or an empty workflow list. The line still names the pipeline;
# the verdict is not final.
CIRCLECI_BOARD_LAG = 'pending (CircleCI API lag)'

# 404 "Pipeline run not found" with the pipeline card on the exception — is lag: on
# incident days CircleCI (status.circleci.com, "Issues with loading pipeline
# data") delivers pipeline data tens of minutes — sometimes hours — later than
# the pipelines themselves. `--wait` rides this out up to `timeout` on its own,
# noting it once with this remark.
CIRCLECI_BOARD_LAG_NOTE = ('CircleCI API lags (pipeline data not readable yet) '
                           '- see status.circleci.com')

# Under this context CircleCI reports each job into the commit's GitHub statuses
# — they work even when the CircleCI API does not serve pipeline data.
CIRCLECI_BOARD_GH_CONTEXT = 'ci/circleci: '

# GitHub status state → the job status on the board; GitHub's `pending` is both the
# CircleCI queue and an already running job: on the board it is the same `running`.
CIRCLECI_BOARD_GH_STATE = {'success': 'success', 'failure': 'failed',
                           'error': 'errored', 'pending': 'running'}


def circleci_board_targets(args=(), repos: str = '', branches: str = '') -> list:
    """Targets `(slug, branch)`: from `slug:branch` arguments and from the repo×branch product.

    Search: targets repo by branch for the ci board, slug and branch pairs from arguments, expand repos times branches into targets

    Args:
        args: CLI positions like `gh/org/repo:dev`, in order.
        repos: comma separated; without a slash — with the `gh/AcmeCorp/` prefix.
        branches: comma separated; each × every repo.

    Raises:
        SystemExit: a target without `:branch`, a slug without a vcs prefix (code 2)
            or `--repos` without `--branches`.
    """
    out = []
    for text in args:
        slug, sep, branch = text.rpartition(':')
        if not sep or not slug or not branch:
            raise SystemExit(f'target `{text}`: need `slug:branch`, e.g. gh/org/repo:dev')
        if not slug.startswith(CIRCLECI_BOARD_VCS):
            print(f'slug `{slug}`: CircleCI expects a vcs prefix, format `gh/<org>/<repo>` '
                  f'(the org — from the repo\'s git-remote; a short repo name without a '
                  f'prefix — via --repos with --branches)', file=sys.stderr)
            raise SystemExit(2)
        out.append((slug, branch))
    if repos:
        repys = [x.strip() for x in repos.split(',') if x.strip()]
        brs = [x.strip() for x in branches.split(',') if x.strip()]
        if not brs:
            raise SystemExit('--repos needs --branches')
        for repo in repys:
            slug = CIRCLECI_BOARD_PREFIX + repo if '/' not in repo else 'gh/' + repo
            out += [(slug, br) for br in brs]
    return out


def circleci_board_state(workflows: dict) -> str:
    """The verdict from the target's workflow statuses: `success` / `failed` / `hold` / `running` / `empty`.

    Search: verdict from workflow statuses, is the ci success failed or on hold, running or empty pipeline verdict
    """
    statuses = list(workflows.values())
    if not statuses:
        return 'empty'
    if not all(s in CIRCLECI_BOARD_FINAL for s in statuses):
        # and a failure with unfinished neighbors is not a verdict yet: one yardstick for all
        return 'running'
    if any(s in CIRCLECI_BOARD_BAD for s in statuses):
        return 'failed'
    return 'hold' if any(s == 'hold' for s in statuses) else 'success'


def circleci_board_line(row: dict, width: int = 0) -> str:
    """One target on the board: slug, branch, pipeline number, sha, workflow statuses, verdict.

    Search: circleci board line, watch pipelines on staging, pipeline status per branch, follow circleci pipelines

    "no pipelines" — about a target with no pipeline at all (`number: None`);
    a pipeline with still-unreadable workflows is still named by number and sha.
    """
    head = f"{row['slug']} {row['branch']}".ljust(width)
    if row['number'] is None:
        return f'{head} — no pipelines'
    wf = ' '.join(f'{name}={status}' for name, status in row['workflows'].items())
    return f"{head} #{row['number']} {row['sha']}{' ' + wf if wf else ''} [{row['state']}]"


def circleci_board_table(rows: list) -> str:
    """The board table: target lines, headers aligned into a column.

    Search: the ci board table, aligned ci status rows per target, ci statuses as a readable table
    """
    width = max((len(f"{r['slug']} {r['branch']}") for r in rows), default=0)
    return '\n'.join(circleci_board_line(r, width) for r in rows)


def circleci_board_gh_jobs(slug: str, revision: str) -> dict:
    """The fallback status source: the GitHub statuses of the pipeline's revision commit.

    Search: github statuses as ci fallback, check runs of a commit when circleci is silent, ci status from the api fallback

    CircleCI reports each job into `gh api
    repos/<org>/<repo>/commits/<sha>/status` under the `ci/circleci: <job>` context;
    these reports get through even in incident hours when CircleCI's own API
    ("Issues with loading pipeline data") does not serve pipelines.

    Args:
        slug: `gh/org/repo` — for a foreign vcs (bitbucket, enterprise) there is no
            gh fallback source.
        revision: the full pipeline sha (not the 7-char one).

    Returns:
        `{job: status}` with the GitHub states translated into the board language
        (`running` / `success` / `failed` / `errored`); `{}` — nothing to take
        from there: gh is unavailable, the commit has no CircleCI statuses yet.
    """
    if not slug.startswith('gh/') or not revision:
        return {}
    try:
        got = git_commit_status_checks(revision, repo=slug[len('gh/'):])
    except RuntimeError:  # gh not installed / not authorized / api.github.com refused
        return {}
    return {ctx[len(CIRCLECI_BOARD_GH_CONTEXT):]:
            CIRCLECI_BOARD_GH_STATE.get(chk['state'], 'running')
            for ctx, chk in got['checks'].items()
            if ctx.startswith(CIRCLECI_BOARD_GH_CONTEXT)}


def circleci_board_snapshot(targets: list, lag: set | None = None) -> list:
    """One snapshot of all targets, without waiting: one row per target.

    Search: one snapshot of ci across repos and branches, ci board in one row per target, no waiting ci statuses

    Args:
        targets: targets from `circleci_board_targets`.
        lag: a set of targets whose workflows the API does not serve yet, shared
            between snapshots; when given, lagging ones get recorded into it —
            `--wait` uses it to show the API-lag remark once. The snapshot
            itself is unaffected by its presence.

    404 "Pipeline run not found" (or an empty workflow list) for a pipeline whose
    card is readable — is lag at any pipeline age: on incident days CircleCI
    makes pipelines readable hours later than it creates them.
    Such a target's statuses come from the GitHub statuses of the revision, and if
    that is unreadable too — the verdict is `pending (CircleCI API lag)`. 404
    without a pipeline card (a foreign endpoint) — a refusal at once, lag or
    not.

    Returns:
        A list of `{slug, branch, number, sha, workflows, state}`; `workflows`
        statuses are already in board output (`hold` instead of `on_hold`),
        `state` — the `circleci_board_state` verdict, `pending (CircleCI API
        lag)` for a pipeline whose workflows are not readable yet, and `empty`
        only for a branch without pipelines.
    """
    rows = []
    for slug, branch in targets:
        try:
            got = circleci_api_latest_jobs(slug, branch)
        except CircleCiNotFound as err:
            card = err.pipeline
            if card is None:
                raise  # not the pipeline's workflows: a real 404, not lag
            wf, state = _lag_view(slug, branch,
                                  (card.get('vcs') or {}).get('revision', ''), lag)
            # the pipeline exists — the line must name it, even without workflows
            rows.append({'slug': slug, 'branch': branch, 'number': card.get('number'),
                         'sha': (card.get('vcs') or {}).get('revision', '')[:7],
                         'workflows': wf, 'state': state})
            continue
        row = {'slug': slug, 'branch': branch, 'number': None, 'sha': '',
               'workflows': {}, 'state': 'empty'}
        if got:
            row['number'] = got['number']
            row['sha'] = got['revision'][:7]
            row['workflows'] = {name: _shown(w['status']) for name, w in got['workflows'].items()}
            if not row['workflows']:
                # the pipeline exists, the workflow list is empty — the same race without 404
                row['workflows'], row['state'] = _lag_view(slug, branch,
                                                          got['revision'], lag)
            else:
                row['state'] = circleci_board_state(row['workflows'])
        rows.append(row)
    return rows


def circleci_board_wait(targets: list, timeout: int = CIRCLECI_BOARD_TIMEOUT,
                        interval: int = CIRCLECI_BOARD_INTERVAL, emit=None) -> tuple:
    """Poll the targets until each verdict becomes final; return `(rows, timed_out)`.

    Search: wait until every ci verdict is final, poll pipelines until success or failed, ci board wait for the whole fleet

    `success`, `failed` and `hold` count as final: hold waits for a human, not for
    a timer; `running`, `empty` (the pipeline has not come up after the push yet)
    and `pending (CircleCI API lag)` (the pipeline exists, the API does not
    serve its workflows yet) are waited up to `timeout`. 404 "Pipeline run not
    found" — is lag at any pipeline age: the target stays pending and the loop
    polls it until `timeout`, never breaking into a traceback (on incident days
    CircleCI makes pipelines readable hours later; the API-lag remark is printed
    once), and the target line still names the pipeline by number and sha.
    While workflows are unreadable, job statuses come from the GitHub statuses
    of the revision, and by them a target can well reach a finale without
    waiting for the CircleCI API. Other 404s (without a pipeline card) — a
    refusal at once.

    Args:
        targets: targets from `circleci_board_targets`.
        timeout: the waiting cap, seconds.
        interval: the pause between polls, seconds.
        emit: `callable(row)` on every change in the target's picture (the first
            snapshot counts too) — a background run prints progress and does not
            go silent.
    """
    emit = emit or (lambda row: print(circleci_board_line(row)))
    started = time.monotonic()
    seen: dict = {}
    lag: set = set()
    noted: set = set()
    while True:
        rows = circleci_board_snapshot(targets, lag)
        for key in lag - noted:  # about the API lag — once, not every tick
            print(f'{key[0]} {key[1]}: {CIRCLECI_BOARD_LAG_NOTE}', file=sys.stderr)
        noted |= lag
        for row in rows:
            key = (row['slug'], row['branch'])
            sig = (row['number'], row['sha'], tuple(row['workflows'].items()))
            if seen.get(key) != sig:
                seen[key] = sig
                emit(row)
        if all(r['state'] in ('success', 'failed', 'hold') for r in rows):
            return rows, False
        if time.monotonic() - started >= timeout:
            return rows, True
        time.sleep(interval)


def circleci_board_exit(rows: list) -> int:
    """The exit code: 0 — all success, 4 — a failure, 5 — someone on approvals, 3 — still running.

    Search: ci board exit code, exit code for all success or failure or hold, probe exit code ranking ci results

    Ranked like `circleci_watch --probe`: a failure outweighs waiting; staying on
    approvals earns a 5, like `RESULT=HOLD_WAITING_APPROVAL` in
    `circleci_release`.
    """
    states = [r['state'] for r in rows]
    if 'failed' in states:
        return 4
    if any(s not in ('success', 'failed', 'hold') for s in states):
        return 3
    return 5 if 'hold' in states else 0


def _lag_view(slug: str, branch: str, revision: str, lag: set | None) -> tuple:
    """Statuses and verdict of a target with unreadable workflows: first the GitHub
    statuses of the revision, without them — the lag verdict. The target is remembered in `lag` either way."""
    if lag is not None:
        lag.add((slug, branch))
    gh = circleci_board_gh_jobs(slug, revision)
    return gh, (circleci_board_state(gh) if gh else CIRCLECI_BOARD_LAG)


def _shown(status: str) -> str:
    """The workflow status in board output: `on_hold` is a manual approval, shown as `hold`."""
    return 'hold' if status == 'on_hold' else status


def _cli(argv=None):
    ap = ToolArgumentParser(description=__doc__.split('\n')[1])
    ap.add_argument('targets', nargs='*', help='targets `slug:branch`')
    ap.add_argument('--repos', default='', help='comma separated repos, without the gh/AcmeCorp/ prefix')
    ap.add_argument('--branches', default='', help='comma separated branches — the product with --repos')
    ap.add_argument('--wait', action='store_true', help='wait for all targets to be final')
    ap.add_argument('--timeout', type=int, default=CIRCLECI_BOARD_TIMEOUT)
    ap.add_argument('--interval', type=int, default=CIRCLECI_BOARD_INTERVAL)
    ap.add_argument('--json', dest='as_json', action='store_true')
    a = ap.parse_args(argv)
    targets = circleci_board_targets(a.targets, a.repos, a.branches)
    if not targets:
        raise SystemExit('no targets: list `slug:branch` or give --repos with --branches')
    emit = ((lambda row: print(json.dumps(row, ensure_ascii=False))) if a.as_json
            else (lambda row: print(circleci_board_line(row))))

    if a.wait:
        rows, timed_out = circleci_board_wait(targets, timeout=a.timeout,
                                              interval=a.interval, emit=emit)
        if not a.as_json and not timed_out:
            print()
            print(circleci_board_table(rows))
    else:
        rows = circleci_board_snapshot(targets)
        print(json.dumps(rows, ensure_ascii=False) if a.as_json else circleci_board_table(rows))
    sys.exit(circleci_board_exit(rows))


if __name__ == '__main__':
    _cli()
