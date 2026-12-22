"""
A feature into environments before master — one command: PRs of the branch into `dev` and `staging`, merge, and on
conflict — a base sync into the environment with lock-file resolution.

Search: ship a feature to dev and staging before master, one command environment deploy by pr, merge feature into environments with lock resolution
Documentation: commit_pr

The order of checking a change on Acme services: the feature first goes to `dev` and
`staging` (checked there), and only then — to `master` (`commit_pr_ship`).
By hand that is two PRs per repository, `gh` retries on network misses and — when
the environment diverged from the base — a `merge/<base>-into-<env>` sync. On the sync a routine
conflict is `composer.lock`: the environment and the base have different `content-hash` and package blocks.
Resolving it by hand is dangerous: on CORE2-1647 (2026-11-30) one of the two file conflicts
was left with `<<<<<<<` markers and went to `staging`, the environment build would have fallen.

## What is here

* `commit_pr_env(root, envs=('dev','staging'), base='master', title, body, sync_base=True, dry=False)`
  — branch push, a PR into each environment, merge; a PR in conflict and `sync_base` — first
  a base sync into the environment (`commit_pr_env_sync`), then the feature PR again. Returns
  `{env: {'pr', 'state', 'sync'}}`.
* `commit_pr_env_sync(root, base, env, dry=False)` — base sync into the environment: a temporary
  branch from the environment, merge of the base; conflicts **only** in lock files whose manifest
  after the merge matched the base one are resolved with the base version; any other conflict —
  refusal with a file list, the merge is aborted. Before the commit — a check of markers
  and lock-file JSON.
* `commit_pr_env_markers(root, paths)` — lines with conflict markers in files:
  `[(path, line number, text)]`; empty — clean.

⚠ A lock file is taken from the base whole only if the manifest (`composer.json`,
`package.json`) after the merge equals the base one byte for byte: then the base lock
matches it. Otherwise the lock must be rebuilt by the package manager — that is a human
decision, the module refuses.
⚠ Merge — merge-commit only (`--merge --admin`), as in `commit_pr_ship`.
⚠ After the work the module returns the repository to the original branch.

CLI (from the repository directory, on a feature branch):

    python3 -m commit_.commit_pr_env --title "CORE-1647 Acme Pay" --body "…"
    python3 -m commit_.commit_pr_env --envs dev            # dev only
    python3 -m commit_.commit_pr_env --no-sync             # conflict — refusal, no sync
    python3 -m commit_.commit_pr_env --dry                 # plan without actions
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from clacoto.commit_.commit_pr import commit_pr_gh, commit_pr_retry
from clacoto.commit_.commit_pr_ship import commit_pr_ship_pr_ensure

# Lock file → the manifest it corresponds to.
COMMIT_PR_ENV_LOCKS = {
    'composer.lock': 'composer.json',
    'package-lock.json': 'package.json',
    'yarn.lock': 'package.json',
    'pnpm-lock.yaml': 'package.json',
}

_PROTECTED = ('master', 'main', 'dev', 'staging')
_MARKER = re.compile(r'^(<{7}|>{7})( |$)|^={7}$')
_MERGEABLE_WAIT = 60


def commit_pr_env(root: str = '.', envs=('dev', 'staging'), base: str = 'master',
                  title: str = '', body: str = '', sync_base: bool = True,
                  dry: bool = False) -> dict:
    """Feature branch — by PRs into each environment.

    Search: feature branch into each environment by prs, open prs into dev and staging at once, ship to environments before master

    Args:
        root: repository directory, current branch — the feature one.
        envs: environments in order.
        base: sync base when the environment diverged from it (`master`).
        title: PR title; empty — "<last commit> into <env>".
        body: PR body.
        sync_base: PR in conflict → base sync into the environment and retry; False — refusal.
        dry: plan only.

    Returns:
        `{env: {'pr': number, 'state': 'merged'|'dry', 'sync': sync result or None}}`.

    Raises:
        RuntimeError: protected branch, dirty tree, conflict not resolved by sync.
    """
    branch = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD')
    if branch in _PROTECTED:
        raise RuntimeError(f'current branch {branch} is protected — a feature branch is needed')
    if _git(root, 'status', '--porcelain', '--untracked-files=no'):
        raise RuntimeError('the tree has uncommitted changes of tracked files')
    subject = title or _git(root, 'log', '-1', '--format=%s')
    if dry:
        for env in envs:
            print(f'· {branch} → {env}: PR + merge; conflict → sync {base}→{env}, retry')
        return {env: {'pr': None, 'state': 'dry', 'sync': None} for env in envs}
    commit_pr_retry(['git', 'push', '-u', 'origin', branch], cwd=root)
    out = {}
    try:
        for env in envs:
            out[env] = _env_one(root, branch, env, base, f'{subject} into {env}', body, sync_base)
    finally:
        _git(root, 'checkout', branch)
    return out


def commit_pr_env_sync(root: str, base: str, env: str, dry: bool = False) -> dict:
    """Base sync into the environment with lock-file resolution.

    Search: sync the base into an environment, merge master into dev with lock file resolution, resolve environment branch conflicts

    Returns:
        `{'pr', 'state': 'merged'|'already'|'dry', 'resolved': [lock files taken from the base]}`.

    Raises:
        RuntimeError: conflict outside lock files, manifest diverged from the base,
                      markers left or lock not JSON — the merge is aborted.
    """
    tmp = f'merge/{base}-into-{env}'
    commit_pr_retry(['git', 'fetch', 'origin', env, base], cwd=root)
    _git(root, 'checkout', '-B', tmp, f'origin/{env}')
    got = subprocess.run(['git', 'merge', '--no-ff', '--no-commit', f'origin/{base}'],
                         cwd=root, capture_output=True, text=True)
    if 'Already up to date' in got.stdout + got.stderr:
        return {'pr': None, 'state': 'already', 'resolved': []}
    try:
        resolved = _resolve_locks(root, base)
        staged = _git(root, 'diff', '--cached', '--name-only').splitlines()
        _check_clean(root, staged)
    except RuntimeError:
        subprocess.run(['git', 'merge', '--abort'], cwd=root, capture_output=True)
        raise
    if dry:
        subprocess.run(['git', 'merge', '--abort'], cwd=root, capture_output=True)
        return {'pr': None, 'state': 'dry', 'resolved': resolved}
    note = f'; lock files taken from {base}: {", ".join(resolved)}' if resolved else ''
    _git(root, 'commit', '--no-edit', '-m', f'Merge {base} into {env}{note}')
    commit_pr_retry(['git', 'push', '-f', 'origin', tmp], cwd=root)
    pr = commit_pr_ship_pr_ensure(root, tmp, env, f'Merge {base} into {env}',
                                  f'Sync {base} into {env}.' + (
                                      f' Conflicts only in {", ".join(resolved)}: taken from '
                                      f'{base}, the manifest equals {base}.' if resolved else ''))
    _merge(root, pr)
    return {'pr': pr, 'state': 'merged', 'resolved': resolved}


def commit_pr_env_markers(root: str, paths) -> list:
    """Conflict markers: `[(path, line number, line)]` over existing files.

    Search: conflict markers with line numbers, which files are still conflicted, list of merge conflict lines
    """
    found = []
    for rel in paths:
        path = Path(root) / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue
        hits = [(rel, n, line[:40]) for n, line in enumerate(text.splitlines(), 1) if _MARKER.match(line)]
        # A lone `=======` is a Markdown heading, it is a marker only next to `<<<<<<<`/`>>>>>>>`.
        if any(not line.startswith('=') for _, _, line in hits):
            found.extend(hits)
    return found


def _env_one(root: str, branch: str, env: str, base: str, title: str, body: str,
             sync_base: bool) -> dict:
    """One environment: PR, on conflict — sync and recheck, merge."""
    pr = commit_pr_ship_pr_ensure(root, branch, env, title, body)
    sync = None
    if _mergeable(root, pr) == 'CONFLICTING':
        if not sync_base:
            raise RuntimeError(f'PR #{pr} {branch}→{env} is in conflict; sync is off')
        sync = commit_pr_env_sync(root, base, env)
        if _mergeable(root, pr) == 'CONFLICTING':
            files = _conflict_files(root, env, branch)
            raise RuntimeError(f'PR #{pr} {branch}→{env} is in conflict even after sync: '
                               f'{", ".join(files) or "?"}')
    _merge(root, pr)
    return {'pr': pr, 'state': 'merged', 'sync': sync}


def _resolve_locks(root: str, base: str) -> list:
    """Conflicting lock files — with the base version if the manifest equals the base one."""
    conflicted = _git(root, 'diff', '--name-only', '--diff-filter=U').splitlines()
    alien = [f for f in conflicted if Path(f).name not in COMMIT_PR_ENV_LOCKS]
    if alien:
        raise RuntimeError(f'conflict outside lock files: {", ".join(alien)} — resolve by hand')
    resolved = []
    for lock in conflicted:
        manifest = str(Path(lock).with_name(COMMIT_PR_ENV_LOCKS[Path(lock).name]))
        if _git(root, 'diff', f'origin/{base}', '--', manifest):
            raise RuntimeError(f'{lock}: {manifest} after the merge differs from {base} — '
                               'the lock must be rebuilt by the package manager')
        _git(root, 'checkout', f'origin/{base}', '--', lock)
        _git(root, 'add', lock)
        resolved.append(lock)
    return resolved


def _check_clean(root: str, paths: list) -> None:
    """Neither markers nor broken JSON in the merge lock files."""
    markers = commit_pr_env_markers(root, paths)
    if markers:
        raise RuntimeError('conflict markers: ' + '; '.join(f'{p}:{n}' for p, n, _ in markers[:10]))
    for rel in paths:
        if rel.endswith(('.lock', '.json')) and Path(rel).name in COMMIT_PR_ENV_LOCKS \
                and (Path(root) / rel).is_file():
            try:
                json.loads((Path(root) / rel).read_text(encoding='utf-8'))
            except ValueError as exc:
                raise RuntimeError(f'{rel} not JSON after the merge: {exc}') from exc


def _conflict_files(root: str, env: str, branch: str) -> list:
    """Files that will not merge: `git merge-tree` without touching the tree."""
    commit_pr_retry(['git', 'fetch', 'origin', env], cwd=root)
    got = subprocess.run(['git', 'merge-tree', '--write-tree', '--name-only',
                          f'origin/{env}', branch], cwd=root, capture_output=True, text=True)
    files = []
    for line in got.stdout.splitlines()[1:]:
        if not line:
            break
        files.append(line)
    return files


def _mergeable(root: str, pr: int) -> str:
    """MERGEABLE / CONFLICTING; GitHub does not compute it instantly — wait out UNKNOWN."""
    deadline = time.monotonic() + _MERGEABLE_WAIT
    state = 'UNKNOWN'
    while time.monotonic() < deadline:
        state = json.loads(_gh(root, 'pr', 'view', str(pr), '--json', 'mergeable'))['mergeable']
        if state != 'UNKNOWN':
            return state
        time.sleep(3)
    return state


def _merge(root: str, pr: int) -> None:
    """Merge-commit with admin rights and waiting for MERGED."""
    _gh(root, 'pr', 'merge', str(pr), '--merge', '--admin')
    deadline = time.monotonic() + _MERGEABLE_WAIT
    while time.monotonic() < deadline:
        if json.loads(_gh(root, 'pr', 'view', str(pr), '--json', 'state'))['state'] == 'MERGED':
            return
        time.sleep(2)
    raise RuntimeError(f'PR #{pr} did not merge within {_MERGEABLE_WAIT}s')


def _gh(root: str, *argv: str) -> str:
    return commit_pr_gh(root, *argv)


def _git(root: str, *argv: str) -> str:
    got = subprocess.run(['git', *argv], cwd=root, capture_output=True, text=True)
    if got.returncode != 0:
        raise RuntimeError(f"git {' '.join(argv)} -> {(got.stderr or got.stdout).strip()[-300:]}")
    return got.stdout.rstrip('\n')


def _cli() -> None:
    ap = argparse.ArgumentParser(description='feature branch by PRs into dev/staging, base sync on conflict')
    ap.add_argument('--root', default='.')
    ap.add_argument('--envs', default='dev,staging', help='comma-separated environments')
    ap.add_argument('--base', default='master')
    ap.add_argument('--title', default='')
    ap.add_argument('--body', default='')
    ap.add_argument('--no-sync', action='store_true', help='conflict — refusal without base sync')
    ap.add_argument('--dry', action='store_true')
    a = ap.parse_args()
    try:
        out = commit_pr_env(a.root, tuple(e for e in a.envs.split(',') if e), a.base,
                            a.title, a.body, sync_base=not a.no_sync, dry=a.dry)
    except RuntimeError as exc:
        print(f'error: {exc}', file=sys.stderr)
        sys.exit(2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    _cli()
