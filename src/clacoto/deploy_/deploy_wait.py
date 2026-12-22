"""
Wait for the deploy and answer: is prod already on the new code or still old.

Search: wait for the deploy to finish, is prod on the new code yet, poll the CI run until the deploy lands
Documentation: deploy_sha

A deploy takes minutes, and all that time every check on prod is about the
**old** code. Hence two misses that repeat:

- you look at the test-run log and see a trouble you just fixed — but the run
  was before the deploy;
- you decide the change does not work and start fixing what is already fixed.

Time alone cannot tell these apart: prod stamps go in its own zone, your clock —
in yours, and a three-hour difference looks like "an hour ago". Only the
**commit** can tell: it either arrived or it did not.

## What it does

`deploy_wait_run()` waits until the deploy finishes and states the outcome in
words. `deploy_wait_landed()` answers the main question — whether this very
commit is on prod now; it does not care what CI shows, it asks the server itself.

## ⚠ "The deploy succeeded" is not the same as "the code is on prod"

Between the green CI check and the restarted container pass seconds, sometimes
minutes: the image is rolled out, the old process finishes a request. That is why
`deploy_wait_landed` asks prod, not CI, and asks about the commit.

## ⚠ What this module does not do

It neither deploys nor rolls back. It only watches — so that the "works / does
not work" verdict is made on what actually runs.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

# How often to ask CI. Less often — you learn about a failure late; more often —
# you knock for nothing: a deploy takes minutes, not seconds.
DEPLOY_WAIT_EVERY = 20

# Waiting limit. A deploy running longer than half an hour is already a reason to
# look at it with your own eyes, not to keep waiting.
DEPLOY_WAIT_LIMIT = 1800


def deploy_wait_run(run_id: str = '', repo_dir: str = '.',
                    every: int = DEPLOY_WAIT_EVERY,
                    limit: int = DEPLOY_WAIT_LIMIT,
                    workflow: str = '') -> dict:
    """
    Wait for the deploy to finish.

    Search: wait for a CI run by its number, poll the deploy workflow until it succeeds, deploy run status with a time limit

    Args:
        run_id: the run number; empty — the latest on the current branch.
        repo_dir: the repository directory.
        every: how often to ask, seconds.
        limit: total wait time, seconds.
        workflow: a piece of the wanted CI process name. ⚠ Almost mandatory:
            several processes answer one push (the deploy itself and the
            notification of its outcome), and "the latest" turns out to be the
            short notification — it finishes first, and the wait ends before
            the deploy.
            ⚠⚠ The piece must be **discriminating**: `deploy` matches both
            "Deploy to Oracle Cloud" and "On Deploy Status". Take what the
            neighbour lacks: `oracle`, `cloud`.

    Returns:
        `{'id', 'status', 'conclusion', 'title', 'waited'}`.

    Raises:
        RuntimeError: `gh` unavailable or the run not found.

    ⚠ We wait **by number**, not "the latest every time": while you wait, another
    push may leave, and the wait quietly moves onto someone else's deploy.
    """
    run_id = str(run_id or '') or _last_run(repo_dir, workflow)
    started = time.monotonic()

    while True:
        got = _run_view(run_id, repo_dir)
        waited = int(time.monotonic() - started)

        if got.get('status') == 'completed':
            return {**got, 'id': run_id, 'waited': waited}

        if waited >= limit:
            return {**got, 'id': run_id, 'waited': waited,
                    'conclusion': 'wait timed out'}

        time.sleep(max(1, int(every)))


def deploy_wait_landed(commit: str, probe: str) -> dict:
    """
    Whether this very commit is on prod now.

    Search: is this commit on prod now, verify the deployed commit on the server, ask prod directly which commit runs

    Args:
        commit: the expected commit (the first seven characters suffice).
        probe: the command printing a **marker** of the deployed code. What
            exactly to check depends on the stand, and no single way fits all:

                ssh host 'cd ~/app && git rev-parse HEAD'   # the deploy clones
                ssh host 'cat ~/app/.commit'                # writes a stamp as a file
                curl -s https://…/version                   # serves the version itself

            ⚠ `git rev-parse` is not a universal answer: half the stands roll out
            **files**, and there is no `.git` there at all. Verified on two
            neighbouring projects: one has a repository, the other does not.

    Returns:
        `{'want', 'got', 'landed'}` — `landed` answers the question.

    ⚠ We ask **prod**, not CI: the green check means "the deploy went through",
    not "the process restarted". Between them are seconds, and it is in those
    seconds that the "the change does not work" verdict is born.
    """
    want = str(commit or '').strip()
    if not want:
        raise RuntimeError('the commit we expect is required')

    got = _shell(probe).strip().splitlines()
    here = got[-1].strip() if got else ''
    short = min(len(want), len(here), 7)

    return {'want': want, 'got': here,
            'landed': bool(here) and here[:short] == want[:short]}


def deploy_wait_format(run: dict, landed: dict = None) -> str:
    """Outcome in words: what with the deploy and what is on prod.

    Search: deploy outcome in words, what with the deploy and what is on prod report, summarize the wait run result
    """
    mark = {'success': '✓ succeeded', 'failure': '✗ FAILED',
            'cancelled': '⊘ cancelled'}.get(str(run.get('conclusion')),
                                            str(run.get('conclusion') or '—'))
    lines = [f"deploy #{run.get('id')}: {mark}"
             f"  ({run.get('waited', 0)} s, \"{str(run.get('title') or '')[:48]}\")"]

    if landed:
        lines.append('on prod: ' + ('the very commit' if landed.get('landed')
                                    else f"STILL OLD ({landed.get('got') or '?'})"))
        if not landed.get('landed'):
            lines.append('⚠ Too early to check behaviour: the old code is running.')

    return '\n'.join(lines)


def _last_run(repo_dir: str, workflow: str = '') -> str:
    """The number of the last matching run.

    ⚠ We take ten and filter by name: several processes answer one push, and the
    "most recent" is usually the short notification, not the deploy.
    """
    raw = _shell('gh run list --limit 10 --json databaseId,workflowName,name',
                 repo_dir)
    try:
        got = json.loads(raw or '[]')
    except ValueError as err:
        raise RuntimeError(f'gh answered not-JSON: {raw[:120]}') from err

    want = str(workflow or '').lower()
    for row in got:
        title = f"{row.get('workflowName') or ''} {row.get('name') or ''}".lower()
        if not want or want in title:
            return str(row['databaseId'])

    raise RuntimeError(f'run not found: {workflow or "any"}')


def _run_view(run_id: str, repo_dir: str) -> dict:
    """The state of the run by its number."""
    raw = _shell(f'gh run view {int(run_id)} '
                 f'--json status,conclusion,displayTitle', repo_dir)
    try:
        got = json.loads(raw or '{}')
    except ValueError as err:
        raise RuntimeError(f'gh answered not-JSON: {raw[:120]}') from err

    return {'status': got.get('status'), 'conclusion': got.get('conclusion'),
            'title': got.get('displayTitle')}


def _shell(command: str, cwd: str = None) -> str:
    """A shell command.

    ⚠ `shell=True` is deliberate: the operator's command comes here with ssh and
    three layers of quotes (`--probe`). The string comes from the operator's own
    command line; foreign input has no place here. The run number, however, is
    cast to `int` — it is the one that arrives from the `gh` answer.
    """
    got = subprocess.run(command, shell=True, capture_output=True,
                         text=True, timeout=300,
                         cwd=str(cwd) if cwd else None)
    if got.returncode and not got.stdout.strip():
        raise RuntimeError(f'{command[:60]}…: {got.stderr.strip()[:200]}')

    return got.stdout


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Wait for the deploy and say whether the commit reached prod.')
    parser.add_argument('--run', default='', help='run number; empty — the latest')
    parser.add_argument('--dir', default='.', help='repository directory')
    parser.add_argument('--commit', default='',
                        help='the commit we expect on prod; empty — HEAD')
    parser.add_argument('--probe', default='',
                        help='the command printing the commit from prod')
    parser.add_argument('--workflow', default='',
                        help='a piece of the wanted CI process name: several '
                             'answer one push, and "the latest" may be the wrong one')
    parser.add_argument('--every', type=int, default=DEPLOY_WAIT_EVERY)
    parser.add_argument('--limit', type=int, default=DEPLOY_WAIT_LIMIT)
    args = parser.parse_args()

    try:
        run = deploy_wait_run(args.run, args.dir, args.every,
                              args.limit, args.workflow)
        landed = None

        if args.probe:
            want = args.commit or _shell('git rev-parse HEAD', args.dir).strip()
            landed = deploy_wait_landed(want, args.probe)

        print(deploy_wait_format(run, landed))
        raise SystemExit(0 if run.get('conclusion') == 'success' else 1)
    except RuntimeError as err:
        raise SystemExit(f'error: {err}')
