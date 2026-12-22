# Commit PR — where branch commits went, environment PRs, and the ship chain

> `commit_pr` shows whether a branch's commits landed in the base or hang in no PR; `commit_pr_env`
> sends a feature to dev/staging by PR and resolves a lock-file conflict by syncing the base;
> `commit_pr_ship` walks feature → base → dev/staging in one command. All three use `gh`;
> `commit_pr_env` and `commit_pr_ship` retry network misses.

Search: did my branch commits land in the base, orphaned commits of a branch, ship a feature to dev and staging, feature into base and environment syncs

## 1. What it is for

Use `commit_pr` when a branch has commits after a PR merged and you need to know whether they are
orphaned. Use `commit_pr_env` to put a feature through dev and staging before the base. Use
`commit_pr_ship` for the whole production chain when the branch is ready for the base.

The order is: `commit_pr` (check for orphans) → `commit_pr_env` (staging/dev checks) →
`commit_pr_ship` (base and environment syncs).

## 2. Commands

```bash
python -m clacoto.commit_.commit_pr [--branch B] [--base B] [--root DIR] [--create]
python -m clacoto.commit_.commit_pr_env [--root DIR] [--envs dev,staging] [--base master]
    [--title TEXT] [--body TEXT] [--no-sync] [--dry]
python -m clacoto.commit_.commit_pr_ship [--root DIR] [--title TEXT] [--body TEXT]
    [--base master] [--sync dev,staging] [--dry]
```

- `commit_pr` compares the branch with the base (`origin/master`, `master`, `origin/main`, `main`
  in that order) and lists each commit as in an open PR, in a merged PR, or orphaned. It exits `1`
  when any commit is orphaned. `--create` opens a second PR for the orphaned commits.
- `commit_pr_env` opens and merges a PR into each named environment. On a conflict it first syncs
  the base into the environment, unless `--no-sync` is passed. It prints a JSON result and exits
  `2` on a runtime error.
- `commit_pr_ship` pushes the feature branch, opens and merges the PR into the base, then opens
  and merges a sync PR from the base into each environment. `--dry` prints the plan only.
- `--root` selects the repository. `commit_pr_env` and `commit_pr_ship` take `--title` (default:
  the last commit subject) and `--body`; an empty body becomes `.` when the PR is created.
- `--sync` with an empty value skips the environment syncs; `--envs` limits the environments.

## 3. How it works

`commit_pr_env` and `commit_pr_ship` refuse to start from a protected branch (`master`, `main`,
`dev`, `staging`) and refuse a dirty tree; `commit_pr_env` checks tracked changes only, while
`commit_pr_ship` also refuses untracked files. `commit_pr` uses `gh pr list` and `git log` to place
each commit; an orphan is a commit that is not an ancestor of any PR head of the branch.
`commit_pr_ship` merges with a merge commit, never squash, because a squash rewrites history and
makes the next base-to-environment sync conflict. The base-sync PRs are created from a temporary
`merge/<base>-into-<env>` branch; the environment branch itself changes only through the PR merge.
`commit_pr_env` returns the repository to the original branch.

`commit_pr_env` and `commit_pr_ship` retry their `gh` calls (and `commit_pr_ship` its `git` calls)
up to three times on a network miss; `commit_pr` does not retry. `commit_pr_env` resolves a
lock-file conflict only when the merged manifest equals the base manifest byte for byte; any other
conflict is aborted with a file list and a refusal.

## 4. Worked example

```bash
# Is anything orphaned?
python -m clacoto.commit_.commit_pr --branch feature/task-42 --base origin/master
# If yes, open a second PR for the orphaned commits:
python -m clacoto.commit_.commit_pr --branch feature/task-42 --create

# Check the feature on dev and staging first:
python -m clacoto.commit_.commit_pr_env --title "orders: accept payment" --dry
python -m clacoto.commit_.commit_pr_env --title "orders: accept payment"

# Then ship to the base and sync the environments:
python -m clacoto.commit_.commit_pr_ship --title "orders: accept payment" --dry
python -m clacoto.commit_.commit_pr_ship --title "orders: accept payment"
```

## 5. Known problems

| Symptom | Cause and fix |
|---------|---------------|
| `commit_pr` exits `1` | One or more commits are in no PR. Reopen with `--create`; they will not land by themselves. |
| `dirty tree — commit it or hand it over` | Commit or stash first; the chain refuses to ship a mixed tree. |
| `do not ship from 'master'` | Check out the feature branch; protected branches are never shipped from. |
| A conflict is refused | Only lock files whose manifest matches the base are resolved automatically. Resolve the code conflict by hand and rerun. |
| `gh` fails with a network miss | `commit_pr_env` and `commit_pr_ship` retry three times; if it still fails, check `gh auth status` in the repository. `commit_pr` does not retry. |
| `--dry` printed a plan but changed nothing | That is the contract. Run again without `--dry`. |
| The environment still lacks the base | A sync PR is open or failed; inspect `git`/`gh` output. The feature PR alone does not update dev/staging. |

<!-- docs_lint:synced — written by docs_lint, do not edit
page          1ae8be7f
commit_pr     4aef33fe
commit_pr_env 829a1b09
commit_pr_ship ef0794b1
-->
