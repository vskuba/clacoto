# Git ref — default branch, snapshots, ahead commits, the shared runner, and worktrees

> Read and move refs deliberately, run git through one runner, and create, reuse, or remove worktrees with the repository's rules.

Search: git default branch by origin head, compare git refs snapshot, commits ahead of a ref, git subprocess runner, create and remove git worktree

## 1. What it is for

`git_ref` reads the local default branch named by `origin/HEAD`, takes a snapshot of branches,
remotes, and tags, compares two snapshots, lists commits ahead of a base, and can fast-forward a
branch on request. `git_command` is the shared runner for all git calls, keeping return codes and
raw output. `git_worktree` creates, finds, reuses, and removes worktrees, reports dirty state,
and serializes worktree creation.

Nothing here fetches or pushes unless the caller explicitly asks for the one fast-forward or
worktree operation.

## 2. How to call

```python
from clacoto_tools.git_.git_ref import git_ref_default_branch, git_ref_snapshot, git_ref_ahead
from clacoto_tools.git_.git_command import git_command_run, git_command_need
from clacoto_tools.git_.git_worktree import git_worktree_create, git_worktree_reuse, git_worktree_remove

base = git_ref_default_branch('/srv/repo')
before = git_ref_snapshot('/srv/repo')
commits = git_ref_ahead('/srv/repo', base, 'HEAD')
```

`git_command_run` returns `(returncode, stdout, stderr)`; `git_command_need` raises with git's
message on a non-zero code; `git_command_ask` returns an empty string. The default timeout is
120 seconds.

## 3. Worked example

Create an isolated copy for a branch, work in it, then remove it:

```python
from clacoto_tools.git_.git_worktree import git_worktree_create, git_worktree_reuse, git_worktree_remove

repo, path = '/srv/repo', '/srv/worktrees/task'
git_worktree_create(repo, path, 'feature/task', 'origin/main')
git_worktree_reuse(repo, path, 'feature/task')
# run the suite or edit files in path
git_worktree_remove(path, force=False)
```

The main checkout is the parent of the shared `.git` directory. `git_worktree_create` returns
`None`; `git_worktree_reuse` returns `'reused'` only when the copy belongs to the repository,
stands on the expected branch, and is clean.

## 4. Known problems

- `git_ref_fast_forward` and `git_ref_reset_hard` move a ref. They are explicit calls; nothing
  else in the module moves refs.
- A worktree add can fail on a config lock when two creators run at once. Use the module's lock
  and retry path instead of calling git directly.
- A worktree may contain root-owned run artifacts. Remove them before removing the worktree.
- The default branch is the local branch named by `origin/HEAD`. A remote-tracking ref can be
  stale and is not used as the answer.
- The runner has a 120-second ceiling. A network share or broken index should not hold a caller
  forever; pass a shorter timeout where needed.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          c3b1d508
git_command   8156ecda  unverified
git_ref       87d9856c  unverified
git_worktree  dcad6170  unverified
-->
