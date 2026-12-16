"""
Feature into the base and dev/staging syncs — one command instead of "five moves".

Search: feature into the base and environment syncs in one command, the whole ship chain instead of five moves, pr to master then sync dev and staging

The order for every prod repository is the same every time: a PR of the feature branch
into `master`, merge, and two more sync PRs `master → dev` and `master → staging`,
otherwise the environments lag behind and the next deploy carries someone else's. By hand that is ten
gh calls per change, and gh keeps losing the connection to api.github.com
(i/o timeout) — manual retries got old. The module walks the whole chain itself,
with retry on network misses.

## What is here

* `commit_pr_ship(root, title, body, base='master', sync=('dev','staging'), dry=False)`
  — branch push, PR into the base, merge, sync PRs of the base into each environment; returns
  {'pr','merge_commit','sync': {env: {'pr','state'}}}.
* `commit_pr_ship_retry(argv, cwd, attempts=3)` — one gh/git command with retries on
  network misses; for neighbouring modules that need it too (own retry was already
  started twice — here, not a third time).
* `commit_pr_ship_pr_ensure(root, head, base, title, body)` — number of the open PR head→base,
  none — create one; a repeated create is no trouble.

⚠ Merge only by merge-commit (`--merge --admin`): squash rewrites
history, and the next `master → dev` sync conflicts with what is already merged.
⚠ No push into dev/staging — the merge goes through a temporary branch
`merge/<base>-into-<env>`, the environment itself changes only by the PR merge.
⚠ PRs are created by `gh`, so an authorized gh is needed in this directory;
on a network miss the command is retried up to three times.

CLI (from the repository directory):

    python3 -m commit_.commit_pr_ship --title "helm: remove zombie queues job" \\
        --body "drops dod.* and replenishment.* on every deploy"
    # plan without actions
    python3 -m commit_.commit_pr_ship --dry
"""
import argparse
import json
import subprocess
import time
from pathlib import Path

# protected branches: do not ship from them, do not push into them directly
_COMMIT_PR_SHIP_PROTECTED = ('master', 'main', 'dev', 'staging')
_RETRY = 3


def commit_pr_ship(root: str = '.', title: str = '', body: str = '',
                   base: str = 'master', sync=('dev', 'staging'),
                   dry: bool = False) -> dict:
    """Walk the whole chain: feature → base → syncs into environments.

    Search: walk the whole ship chain, feature to base to environment syncs, one command release for prod repos

    Args:
        root: repository directory.
        title: PR title; empty — the last commit of the branch.
        body: PR body.
        base: base (`master`).
        sync: environments for the base sync; empty list — only the PR into the base.
        dry: True — only print the steps, do nothing.

    Returns:
        {'branch','pr','merge_commit','sync': {env: {'pr','state'}}};
        sync state — 'merged' or 'already' (the environment already contains the base).

    Raises:
        RuntimeError: dirty tree, protected branch or gh/git refused
                      after three attempts.
    """
    root = str(Path(root).resolve())
    branch = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    if branch in _COMMIT_PR_SHIP_PROTECTED:
        raise RuntimeError(f'do not ship from {branch!r} — checkout a feature branch')
    if _git(root, 'status', '--porcelain'):
        raise RuntimeError('dirty tree — commit it or hand it over')
    if dry:
        return _dry_plan(root, branch, base, sync)

    title = title or _git(root, 'log', '-1', '--format=%s')
    commit_pr_ship_retry(['git', 'push', '-u', 'origin', branch], cwd=root)

    pr = commit_pr_ship_pr_ensure(root, branch, base, title, body)
    _gh(root, 'pr', 'merge', str(pr), '--merge', '--admin')
    commit = _pr_merged(root, pr)

    out = {'branch': branch, 'pr': pr, 'merge_commit': commit[:9], 'sync': {}}
    for target in sync:
        out['sync'][target] = _sync_one(root, base, target, dry=False)
    _git(root, 'checkout', branch)  # return where we came from
    return out


def commit_pr_ship_pr_ensure(root: str, head: str, base: str, title: str, body: str) -> int:
    """Number of the open PR head→base; none — create one. A repeated create is no trouble.

    Search: open pr head to base or take the existing one, ensure an open pull request, create a pr only if none exists
    """
    got = subprocess.run(['gh', 'pr', 'list', '--head', head, '--base', base,
                          '--state', 'open', '--json', 'number'],
                         cwd=root, capture_output=True, text=True)
    if got.returncode == 0 and got.stdout.strip() != '[]':
        return json.loads(got.stdout)[0]['number']
    try:
        _gh(root, 'pr', 'create', '--head', head, '--base', base,
            '--title', title, '--body', body or '.')
    except RuntimeError as exc:
        # race/past creation: the PR already exists — take its number
        if 'already exists' not in str(exc):
            raise
    # `gh pr view` cannot --head — take the number by the same list, but without state
    got = _gh(root, 'pr', 'list', '--head', head, '--base', base,
              '--state', 'all', '--json', 'number')
    items = json.loads(got)
    if not items:
        raise RuntimeError(f'PR {head}→{base} not visible after create')
    return items[0]['number']


def commit_pr_ship_retry(argv: list, cwd: str, attempts: int = _RETRY) -> str:
    """gh/git with retry: i/o timeout to api.github.com is a routine occurrence here.

    Search: gh command with retry on timeouts, github api i o timeout retry, push or gh call that retries itself

    Raises:
        RuntimeError: `attempts` in a row the command returned a nonzero code; the text carries
                      the stderr (or stdout) tail of the last miss.
    """
    for n in range(1, attempts + 1):
        got = subprocess.run(argv, cwd=cwd, capture_output=True, text=True)
        if got.returncode == 0:
            return got.stdout
        if n < attempts:
            time.sleep(4 * n)
    raise RuntimeError(f"{' '.join(argv)} -> {(got.stderr or got.stdout).strip()[-300:]}")


def _sync_one(root: str, base: str, target: str, dry: bool = False) -> dict:
    """Sync base → environment: temporary branch, merge, PR, PR merge."""
    tmp = f'merge/{base}-into-{target}'
    commit_pr_ship_retry(['git', 'fetch', 'origin', target, base], cwd=root)
    _git(root, 'checkout', '-B', tmp, f'origin/{target}')
    got = subprocess.run(['git', 'merge', '--no-edit', f'origin/{base}'],
                         cwd=root, capture_output=True, text=True)
    text = got.stdout + got.stderr
    if got.returncode != 0:
        raise RuntimeError(f'sync conflict {base}→{target}: {text[-300:]}')
    if 'Already up to date' in text:
        return {'pr': None, 'state': 'already'}
    if dry:
        return {'pr': None, 'state': 'dry'}
    commit_pr_ship_retry(['git', 'push', '-f', 'origin', tmp], cwd=root)
    pr = commit_pr_ship_pr_ensure(root, tmp, target, f'Merge {base} into {target}',
                    f'Sync {base} into {target} (branch law).')
    _gh(root, 'pr', 'merge', str(pr), '--merge', '--admin')
    _pr_merged(root, pr)
    return {'pr': pr, 'state': 'merged'}


def _dry_plan(root: str, branch: str, base: str, sync) -> dict:
    for target in ('', *sync):
        step = (f'gh pr create --base {base} --head {branch} && gh pr merge --merge --admin'
                if target == '' else
                f'git checkout -B merge/{base}-into-{target} origin/{target}; '
                f'git merge origin/{base}; push; PR → merge')
        print('· ' + (step if not target else f'sync into {target}: ' + step))
    return {'branch': branch, 'pr': None, 'merge_commit': '', 'sync': {}}


def _pr_merged(root: str, pr: int, timeout: int = 60) -> str:
    """Wait for MERGED and return the merge-commit sha."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = json.loads(_gh(root, 'pr', 'view', str(pr),
                               '--json', 'state,mergeCommit'))
        if state['state'] == 'MERGED':
            return (state.get('mergeCommit') or {}).get('oid', '')
        time.sleep(2)
    raise RuntimeError(f'PR #{pr} did not merge within {timeout}s')


def _gh(root: str, *argv: str) -> str:
    return commit_pr_ship_retry(['gh', *argv], cwd=root)


def _git(root: str, *argv: str) -> str:
    # git ends output with a line break; without rstrip the branch name went into
    # push with a newline inside the refspec — fatal: invalid refspec
    return commit_pr_ship_retry(['git', *argv], cwd=root).rstrip('\n')


if __name__ == '__main__':
    _P = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    _P.add_argument('--root', default='.')
    _P.add_argument('--title', default='')
    _P.add_argument('--body', default='')
    _P.add_argument('--base', default='master')
    _P.add_argument('--sync', default='dev,staging', help='sync environments; empty — base only')
    _P.add_argument('--dry', action='store_true')
    _C = _P.parse_args()
    try:
        res = commit_pr_ship(_C.root, _C.title, _C.body, _C.base,
                             tuple(s for s in _C.sync.split(',') if s), _C.dry)
    except RuntimeError as exc:
        raise SystemExit(f'error: {exc}')
    if not _C.dry:
        print(f"{res['branch']} → PR #{res['pr']} merged ({res['merge_commit']})")
        for target, one in res['sync'].items():
            print(f"  sync {target}: " +
                  (f"PR #{one['pr']} merged" if one['state'] == 'merged'
                   else 'already contains the base' if one['state'] == 'already' else one['state']))
    raise SystemExit(0)
