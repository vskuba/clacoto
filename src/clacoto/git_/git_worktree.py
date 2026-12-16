"""The worktrees of a repository: create, find, reuse, remove — and the state of a checkout.

Search: create a git worktree, find worktrees of a repo, reuse an integration worktree,
remove a git worktree, main checkout of a worktree, worktree dirty status, submodule paths.

A worktree is a working directory of the same repository; these are the mechanical questions
about it, free of any one loop's policy. The main checkout is the parent of the shared `.git`
(the same for every worktree); a copy is created on a branch that grows from a base, reused only
when it belongs to the repository, stands on the expected branch and is clean, and removed with
git's own `worktree remove`. Creating copies of one repository is serialized (`git_worktree_lock`)
and the add retries a foreign config-lock tear (`git_worktree_add`) — two creators in the same
second used to break each other on «could not lock config file».
"""
import contextlib
import os
import time

from pathlib import Path

from clacoto.git_.git_command import git_command_ask, git_command_need, git_command_run
from clacoto.git_.git_ref import git_ref_branch, git_ref_exists

# Ceiling for the quick "where is the main checkout" question, seconds — it is asked from every
# entry point, so a hang on a network share must not hold the caller (mirrors config_root's own).
GIT_WORKTREE_ROOT_TIMEOUT = 10.0

# Lock file for creating copies of one repository, kept in its shared `.git`.
GIT_WORKTREE_LOCK = 'git-worktree.lock'

# Retry of `worktree add` on a foreign config-lock tear, and the base pause (doubles per attempt).
GIT_WORKTREE_ADD_TRIES = 4
GIT_WORKTREE_ADD_BACKOFF = 0.2


def git_worktree_main_root(root) -> Path:
    """The main checkout root for this checkout — the parent of the shared `.git`.

    Search: main checkout of a worktree, git common dir root, the repository a copy belongs to.

    Works from the checkout passed in, wherever this module was loaded from: git answers
    `--git-common-dir` from the copy itself. Outside git — the same `root` unchanged.

    Mirrors `config_.config_root.config_root_main_root`, which must stay stdlib-only because it
    ships self-contained in the wheel; this is the full-layer git_ reading of the same question.
    """
    base = Path(root)
    try:
        rc, common, _ = git_command_run(base, 'rev-parse', '--git-common-dir',
                                        timeout=GIT_WORKTREE_ROOT_TIMEOUT)
    except RuntimeError:
        return base
    common = common.strip() if rc == 0 else ''
    if not common:
        return base
    path = Path(common)
    if not path.is_absolute():
        path = (base / path).resolve()
    return path.parent if path.name == '.git' else base


def git_worktree_prune(repo) -> None:
    """Drop the stale worktree registrations git still remembers (`worktree prune`).

    Search: prune git worktrees, clean stale worktree registrations.
    """
    git_command_need(repo, 'worktree', 'prune')


def git_worktree_add(repo, path, branch='', base='HEAD', new_branch=False, no_track=False,
                     force_branch=False, quote_path=False, tries=1,
                     backoff=GIT_WORKTREE_ADD_BACKOFF) -> None:
    """Register a worktree (`worktree add`), retrying a foreign config-lock tear.

    Search: create a git worktree, git worktree add a branch, worktree add no-track retry.

    Args:
        repo: the repository (any checkout of it).
        path: the directory the worktree occupies.
        branch: the branch to stand on; empty — a detached checkout of `base`.
        base: where a new branch grows from (an existing ref).
        new_branch: create `branch` from `base` (`-b`); False with a branch — check out an
            existing one; False without a branch — detach at `base`.
        no_track: write no upstream entry into the shared `.git/config` (`--no-track`) — the
            entry a parallel creator falls over.
        force_branch: `-B` instead of `-b` (reset the branch if it exists).
        quote_path: `-c core.quotePath=false` so non-Latin paths come back readable.
        tries: attempts on «could not lock config file»; from the second a new branch uses `-B`
            (a broken add leaves the branch alive, `-b` would die «already exists» forever).
        backoff: base pause between attempts, doubling.

    Raises:
        RuntimeError: git refused the add (its own words).
    """
    for attempt in range(max(1, tries)):
        argv = ['-c', 'core.quotePath=false'] if quote_path else []
        argv += ['worktree', 'add']
        if no_track:
            argv.append('--no-track')
        if new_branch:
            argv += ['-B' if (force_branch or attempt) else '-b', branch, str(path), base]
        elif branch:
            argv += [str(path), branch]
        else:
            argv += [str(path), base]
        rc, out, err = git_command_run(repo, *argv)
        if rc == 0:
            return
        said = (err or out).strip()
        if 'could not lock config file' in said and attempt + 1 < max(1, tries):
            git_command_run(repo, 'worktree', 'prune')   # in case of a dropped registration
            time.sleep(backoff * (2 ** attempt))
            continue
        raise RuntimeError(f'git worktree add: {said}')


def git_worktree_create(repo, path, branch, base='HEAD') -> None:
    """Create a worktree on `branch`, growing it from `base` when the branch does not exist yet.

    Search: create a git worktree on a branch, worktree from the default branch, integration worktree.

    Prunes stale registrations first; an existing branch is checked out as it stands, a new one
    is created from `base`. The caller aligns the branch afterwards (fast-forward or reset).
    """
    git_worktree_prune(repo)
    if git_ref_exists(repo, f'refs/heads/{branch}'):
        git_worktree_add(repo, path, branch=branch)
    else:
        git_worktree_add(repo, path, branch=branch, base=base, new_branch=True)


def git_worktree_reuse(repo, path, branch) -> str:
    """Validate an existing worktree for reuse: it belongs to `repo`, stands on `branch`, is clean.

    Search: reuse an integration worktree, validate a worktree before reuse, worktree reuse guard.

    Returns:
        `'reused'` when the worktree is fit to reuse.

    Raises:
        RuntimeError: the path is a worktree of another repository, stands on another branch,
        or carries uncommitted edits — the caller moves it away or cleans it, never takes it over.
    """
    if git_worktree_main_root(path) != Path(repo):
        raise RuntimeError(f'{path} exists but is not a worktree of {repo} — move it away')
    here = git_ref_branch(path)
    if here != branch:
        raise RuntimeError(f'{path} is on branch {here!r}, not {branch!r} — move it away')
    if git_worktree_dirty(path):
        raise RuntimeError(f'the worktree {path} is dirty — clean it first')
    return 'reused'


def git_worktree_remove(path, force=False) -> None:
    """Remove a worktree (`worktree remove`); the branch stays — it is merged or deleted by hand.

    Search: remove a git worktree, drop a repository copy, worktree remove force.

    Args:
        path: the worktree directory.
        force: remove even with uncommitted edits or a submodule (`--force`); the caller guards
            cleanliness itself when it must not lose work.

    Raises:
        RuntimeError: git refused the removal (its own words).
    """
    argv = ['worktree', 'remove']
    if force:
        argv.append('--force')
    git_command_need(path, *argv, str(path))


def git_worktree_list(repo) -> list:
    """The repository's worktrees from `worktree list --porcelain`: path, head, branch.

    Search: find worktrees of a repo, list git worktrees, worktree list porcelain.

    Returns:
        `[{'path', 'head', 'branch', 'bare', 'detached'}]` — `branch`/`bare`/`detached` only
        when git reports them; an empty list when the worktrees cannot be read.
    """
    rc, out, _ = git_command_run(repo, 'worktree', 'list', '--porcelain')
    if rc != 0:
        return []
    rows, cur = [], {}
    for line in out.splitlines():
        if not line:
            if cur:
                rows.append(cur)
                cur = {}
            continue
        key, _, val = line.partition(' ')
        if key == 'worktree':
            cur = {'path': val}
        elif key == 'HEAD':
            cur['head'] = val
        elif key == 'branch':
            cur['branch'] = val.removeprefix('refs/heads/')
        elif key == 'bare':
            cur['bare'] = True
        elif key == 'detached':
            cur['detached'] = True
    if cur:
        rows.append(cur)
    return rows


def git_worktree_status(repo) -> list:
    """The working-tree changes from `status --porcelain`: file and status, rename to the new path.

    Search: worktree status porcelain, what is changed in the tree, git status parsed rows.

    Returns:
        `[{'file', 'status'}]` — a rename reports the new path, quotes stripped; `status` is the
        two-letter code trimmed (`?` for an untracked file). An empty list on a clean tree.
    """
    rc, out, _ = git_command_run(repo, 'status', '--porcelain')
    if rc != 0:
        return []
    rows = []
    for line in out.splitlines():
        status, where = line[:2], line[3:].split(' -> ')[-1].strip('"')
        rows.append({'file': where, 'status': status.strip() or '?'})
    return rows


def git_worktree_dirty(repo) -> bool:
    """Whether the checkout carries uncommitted edits (untracked files count).

    Search: is a worktree dirty, worktree has uncommitted changes, clean checkout test.
    """
    return bool(git_command_ask(repo, 'status', '--porcelain'))


def git_worktree_submodules(repo) -> list:
    """The submodule paths declared in `.gitmodules` — `git worktree add` does not create them.

    Search: submodule paths of a repo, gitmodules paths, empty submodules in a worktree.

    Returns:
        the declared paths in declaration order; an empty list when there is no `.gitmodules`.
    """
    out = git_command_ask(repo, 'config', '--file', '.gitmodules', '--get-regexp', r'\.path$')
    return [line.split(maxsplit=1)[1] for line in out.splitlines() if ' ' in line]


@contextlib.contextmanager
def git_worktree_lock(repo):
    """Serialize creating copies of one repository — an exclusive lock in its shared `.git`.

    Search: lock worktree creation, serialize git worktree add, repository copy creation lock.

    Two creators started in the same second fought over git's own lock on `.git/config`; the
    flock holds the whole base-pick + add sequence until one is done. All worktrees share one
    `.git`, so the lock is one for every checkout of the repository.
    """
    import fcntl

    common = git_command_ask(repo, 'rev-parse', '--path-format=absolute', '--git-common-dir')
    if not os.path.isabs(common):
        common = os.path.join(str(repo), common or '.git')
    with open(os.path.join(common, GIT_WORKTREE_LOCK), 'a+') as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
