# Git commit — identity, patch id, message shape, status checks, and a pre-ship branch review

> Read what a commit range carries, compare changes by patch id, check CI status of a commit, and review a branch against its base before shipping.

Search: commits ahead identity and message, git patch id same change, commit status checks from github, branch review against master before ship, last commit touching a file

## 1. What it is for

`git_commit` reads commits and staged changes: ahead commits with author and committer identity,
patch ids, message shape, last touch of a file, staged file names and diff, and the repository's
author identity as `GIT_*` variables. `git_commit_status` reads
GitHub commit statuses and check runs for a sha and checks whether it is the branch head.
`git_commit_diff_master` summarizes commits, diffstat, and risks such as migrations, submodule
pointers, and build files before a branch is merged.

The module never commits or amends. It only reads.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_commit_status <sha> --branch main
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_commit_diff_master
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_commit_diff_master feature/task --diff
```

`git_commit_diff_master` takes `--base`, `--root`, and `--diff`. `git_commit_status` takes
`--repo` and `--branch`; without a sha it checks the current commit. `--repo` is the GitHub
`owner/name` slug; empty reads the remote of cwd. `git_commit_diff_master` exits 1 when it finds
a risk flag or the base moved ahead (or on a git error), 0 otherwise. `git_commit_status` exits 0
on success, 3 while pending, and 4 on failure or error.

## 3. Worked example

Before pushing a branch, see what will leave and which checks answered:

```bash
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_commit_diff_master
PYTHONPATH=clacoto-tools python -m clacoto_tools.git_.git_commit_status "$(git rev-parse HEAD)" --branch main
```

The first command lists commits, files, and flags for migrations, submodules, and build files.
The second shows whether the sha is the head and which checks passed, failed, or are still pending.

## 4. Known problems

- A GitHub status is a foreign statement, not proof that the deployed service is alive. Use the
  deployment check for that.
- The old status API and check-runs both matter. Reading only one can hide a setup pipeline.
- `git_commit_diff_master` compares against the merge base, so shared history does not count as
  a foreign change.
- A patch id identifies the same change under another sha, not a related change. It is not a
  substitute for a content diff.
- A status can be stale if the sha is not the branch head; the branch check is there to catch it.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6a9a71ea
git_commit    78e16084
git_commit_diff_master af15d1da
git_commit_status 9300311e
-->
