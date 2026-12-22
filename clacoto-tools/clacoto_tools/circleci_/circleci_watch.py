"""
Wait out the branch's CI outcome and see in one glance how it ended.

Search: wait out CircleCI pipeline outcome, branch CI status snapshot, watch build tests deploy finish.
Documentation: circleci_release

`deploy_.deploy_wait` guards GitHub Actions and asks the server itself; here is the
same task for CircleCI, where the server cannot always be asked (k8s, foreign
stands) and the source of truth is the pipeline: push into a branch, and in
minutes it is clear whether `build → tests → deploy` finished or stopped.

Two ways to look, for two rhythms:

* `circleci_watch_probe` — **one** snapshot in words (`dev#687
  build-n-deploy=failed deploy-dev=failed ...`). Fine for blind use: its line is
  what the watchman (sentinel/command, interval ~60) is called with — it sleeps
  between checks and wakes you only on a change. By hand — the same: glance and
  leave.
* `circleci_watch_branch` — sits and waits for a terminal state, returns the breakdown
  per job. For "pushed and waiting for an answer".

⚠ Pipeline and workflow statuses interleave in time: a workflow can be `running`
while its jobs have already failed and settled — the workflows themselves are
taken as the terminal signal, the jobs are read as they are.
⚠ Do not confuse with `deploy_.deploy_wait`: that one is about "did the code reach
the server", this one about "what did CI decide". Green CI does not yet mean
"prod is alive" — after green look at deploy_wait/deploy_proof.

Exit codes: 0 — success (every workflow success); 3 — still running / waiting
(`--probe`: a running, on_hold or queued job); 4 — failed (`--probe`: a failed or
errored job; the wait: any non-success outcome, a timeout included). These are
verdicts about CI, not crashes: a non-zero code here is an answer, not a defect.

Machine contract (read by the stats core):
Crash codes: 70
Usage codes: 1, 2
No-result codes: 3, 4

"""
import argparse
import sys
import time

from clacoto_tools.circleci_.circleci_api import circleci_api_latest_jobs, circleci_api_slug
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

# Rarer — you learn of a failure a step late; more often — you knock in vain:
# pipelines run for minutes.
CIRCLECI_WATCH_EVERY = 30

# Waiting over half an hour is not worth it: a hung workflow is a reason to look
# with eyes, not at the screen.
CIRCLECI_WATCH_LIMIT = 1800

# Final workflow states. `on_hold` — waiting for approvals, not final.
CIRCLECI_WATCH_FINAL = ('success', 'failed', 'errored', 'canceled', 'not_run')


def circleci_watch_probe(slug: str = '', branches=('dev', 'staging')) -> str:
    """A snapshot of the branches' last pipelines — one line per branch.

    Search: check the deploy in CircleCI; watch a deploy in CircleCI;
    check how the branch build and deploy pipeline is going in CircleCI.

    The line format is exactly the one where a watchman catches the change
    comfortably, with a `build-n-deploy=(success|failed)` regex:

        dev#687 build-n-deploy=failed deploy-dev=failed app-tests-dev=success
        staging#685 build-n-deploy=running deploy-stage=not_run

    Args:
        slug: `gh/org/repo`; empty — from the git-remote of the directory.
        branches: the branches in order.

    Returns:
        The snapshot text; empty branches (no pipeline at all) — there is `—` there.
    """
    slug = slug or circleci_api_slug()
    lines = []
    for br in branches:
        got = circleci_api_latest_jobs(slug, br)
        if not got:
            lines.append(f'{br} —')
            continue
        parts = []
        for name, w in got['workflows'].items():
            parts.append(f"{name}={w['status']}")
            for jn, j in w['jobs'].items():
                parts.append(f"{jn}={j['status']}")
        lines.append(f"{br}#{got['number']} " + ' '.join(parts))
    return '\n'.join(lines)


def circleci_watch_branch(slug: str = '', branch: str = 'dev',
                          every: int = CIRCLECI_WATCH_EVERY,
                          limit: int = CIRCLECI_WATCH_LIMIT,
                          expect_sha: str = '') -> dict:
    """Wait for the terminal state of the branch's last pipeline.

    Search: watch the deploy in CircleCI until it finishes; wait for the
    branch pipeline build to settle in CircleCI.

    Args:
        slug: `gh/org/repo`; empty — from git-remote.
        branch: the branch.
        every: the pause, seconds.
        limit: the cap, seconds; past it — the status is `timeout`.
        expect_sha: which revision you wait for; a foreign one (e.g. CI has not
            picked up the new push yet) is waited through silently — we wait for
            ours, not for "the last one whenever".

    Returns:
        The `circleci_api_latest_jobs` breakdown plus `waited` and `status`
        (`success`/`failed`/... — by the first workflow; `timeout`).
    """
    slug = slug or circleci_api_slug()
    started = time.monotonic()
    last: dict = {}
    while True:
        last = circleci_api_latest_jobs(slug, branch)
        waited = int(time.monotonic() - started)
        if last and (not expect_sha or last['revision'].startswith(expect_sha)):
            statuses = [w['status'] for w in last['workflows'].values()]
            if statuses and all(s in CIRCLECI_WATCH_FINAL for s in statuses):
                last['waited'] = waited
                last['status'] = ('success' if all(s == 'success' for s in statuses)
                                  else 'failed')
                return last
        if waited >= limit:
            last = {**last, 'waited': waited, 'status': 'timeout'}
            return last
        time.sleep(every)


def _cli(argv=None):
    ap = ToolArgumentParser(description='A snapshot of, or a wait for, CircleCI CI pipelines.')
    ap.add_argument('--slug', default='')
    ap.add_argument('--branches', default='dev,staging', help='for --probe')
    ap.add_argument('--branch', default='dev', help='for waiting')
    ap.add_argument('--sha', default='', help='wait for the pipeline of this revision')
    ap.add_argument('--probe', action='store_true',
                    help='one snapshot; code 0 all success, 4 some failed, 3 still running')
    a = ap.parse_args(argv)

    if a.probe:
        text = circleci_watch_probe(a.slug, tuple(b.strip() for b in a.branches.split(',')))
        print(text)
        if '=failed' in text or '=errored' in text:
            sys.exit(4)
        if any(w in text for w in ('=running', '=on_hold', '=queued')):
            sys.exit(3)
        sys.exit(0)

    got = circleci_watch_branch(a.slug, a.branch, expect_sha=a.sha)
    print(f"pipeline #{got.get('number')} {got.get('status', '')} "
          f"({got.get('waited', 0)}s) rev {got.get('revision', '')[:7]}")
    for name, w in got.get('workflows', {}).items():
        print(f'  {name}: {w["status"]}')
        for jn, j in w['jobs'].items():
            print(f'    {jn}: {j["status"]} #{j["job_number"]}')
    sys.exit(0 if got.get('status') == 'success' else 4)


if __name__ == '__main__':
    _cli()
