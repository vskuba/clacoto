# Deploy Integrate — the integration loop in one command

> `deploy_integrate` is the orchestrator's loop, done by hand dozens of times a day:
> a scratch worktree, cherry-picks, the repo's checks, the commit identity, and only then
> the landing. The first failure stops the run with a clear report; the default branch is
> never touched before `--land`, and nothing is ever pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--fast] [--no-bump]
    cct deploy_.deploy_integrate <repo> --gc

## 1. The steps

| Step | What happens | On failure |
|------|--------------|------------|
| `worktree` | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the repo's local default branch: commits ahead whose `git patch-id` matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note naming what was dropped (§4) | a dirty worktree or a foreign directory at the stable path stops the run |
| `pick` | cherry-pick each ref; a local branch expands to its commits ahead of the default branch, oldest first; a kept pick (§4) is skipped with a note; a conflict is tried by `git_.git_conflict` first — a fully mechanical resolution is staged and continued, the row says `auto-resolved N hunk(s)`; when the mechanical resolver cannot finish and every conflicted hunk lies in generated docs, `deploy_.deploy_regen` regenerates them in the worktree and the pick continues, the row says `regenerated: <files>` (§6) | anything unresolved: the pick is aborted, the report names the files, the hunk counts and every unresolved hunk with its base/ours/theirs excerpts |
| `precheck` | the profile's `precheck` command (layer default: `deploy_precheck`) | the tail is printed, the full output saved under `/tmp` |
| `lint` | the profile's `lint` command, when set | the same |
| `test` | the profile's `test` command (layer default: the suite under a systemd memory scope); with `--fast` only the selected tests (§3) | the same |
| `smoke` | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips | the same |
| `identity` | every new commit's author and committer e-mail matches the profile's `identity_email` (and `identity_name`, when set) | the mismatching commits are named |
| `land` | with `--land`: `git merge --ff-only` of the integration branch into the default branch of the **main** checkout; the row names every landed commit with its subject | refused when the checkout has tracked changes, is on another branch, or the default branch moved during the run |
| `bump` | after a landing that brought commits: the PATCH version bumps in every declared place (`deploy_.deploy_version` — pyproject, plugin.json, the layer's checkout constant), the generated docs regenerate, the bump is committed with the profile identity (`release: vX.Y.Z`) and tagged `vX.Y.Z` **locally**; `--no-bump` opts out, a green rerun (nothing ahead) does not bump, a repo without a declared version skips | a row says so; the landing already succeeded, the run stays green — the dirty tree refuses the next land until a human looks |
| `gc` | after a successful `--land`: drop this repo's check logs beyond the newest 5 under the log directory (§7); `--gc` does the same standalone plus `git worktree prune` when a registration of the integration worktree went stale | a row says so; the landing already succeeded, the run stays green |

The answer is a short table — step, result, time — and the new HEAD on success. The header
always names the commits the integration branch has **ahead of the default branch**, with
their subjects (`ahead` in the returned dict): kept picks of a failed run are no longer
picked, but they are still on the branch and still land — so what a landing brings is always
shown. The default branch is found from `origin/HEAD`, else the first of `master`/`main`.

## 2. The per-repo profile

`<repo>/.clacoto/dsh.json` — the same profile the DSH cards read:

```json
{
  "precheck": "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_precheck .",
  "lint":     "{python} -m clacoto.code_.code_lint src",
  "test":     "systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0 {python} -m pytest -q -p no:cacheprovider -n 8",
  "smoke":    "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_smoke .",
  "identity_email": "owner@users.noreply.github.com",
  "identity_name": "owner"
}
```

* A value is a shell string (runs through `bash -c`, so env assignments work) or an argv list.
* `{python}`, `{repo}`, `{worktree}` are substituted: the main checkout's interpreter
  (`project_setup_python`), the main checkout, the integration worktree. Other braces stay
  as they are — an `awk '{print $1}'` in a command survives.
* The checks run **in the integration worktree**, under the main checkout's interpreter,
  with a **sanitized environment**: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*`
  are dropped from the inherited environment — an inherited `PYTHONPATH` pointing at
  another checkout makes the suite collect the wrong modules. A command that needs one of
  them sets it explicitly itself (a shell assignment like the defaults' `PYTHONPATH=src:.`,
  or an `env` wrapper); the drop never touches that setting. The DBus session address is
  supplied when the environment lacks it (the systemd scope needs it).
* `identity_email`, when set, is also the committer identity of the cherry-picks: the
  author stays as it was, the committer becomes the profile's. The identity step then
  verifies both roles of every new commit.
* No profile — defaults for a clacoto-layer checkout (the structural signs of
  `deploy_smoke_applies`): the precheck, the suite under the memory scope, the smoke.
  A repo that is neither a layer checkout nor carries a profile stops with a clear report:
  there is nothing to verify.

## 3. `--fast` — only the tests the change touches

The default stays the full suite. With `--fast` the test step runs the selection of
`clacoto.clacoto.code_.code_deps_tests` instead: the tests of every module the picked
commits touch, plus the tests of every transitive dependent, plus the tests of the
modules that read a changed data file. The selector runs **in the integration worktree,
on the worktree's own code**, against the default branch (`--base <default>`), and the
selected paths are appended to the profile's `test` command (quoted for a shell string,
as they stand for an argv list) — the command must end with its `pytest` invocation.

The step row always says what happened:

* `fast: N selected test file(s)` — the selection ran;
* `fast: full run — <reasons>` — the selector forced the whole suite (a conftest, pytest
  config or dependencies, the isolation plugin, a hub module over the threshold);
* `fast: the profile test command cannot take paths — full suite` — no `pytest` in the
  command, nothing to append to;
* `fast: selector unavailable in the worktree — full suite` — the worktree's code has no
  `code_deps_tests` module or it failed;
* `fast: no affected tests — step skipped` — the change touches no test (a docs-only pick).

## 4. ⚠⚠ The integration branch is scratch — and a rerun recognises itself

When a run stops (a failed check, a conflict), its cherry-picks stay on the integration
branch. The next run compares every commit the branch has ahead of the default with the
requested refs **by `git patch-id`** — the same change under another sha carries the same id:

* a commit whose patch matches a requested ref is **kept**: the pick step says
  `already picked on <branch> (ahead of <default>) — skipped`, nothing is picked again,
  nothing conflicts with it;
* any OTHER commit ahead belongs to an older unrelated run: the branch is **reset** to the
  default, and the note lists every dropped commit — they still live in their source
  branches and are nothing to this run;
* when the default moved meanwhile, the kept commits are **replayed** onto its new tip
  (`rebase --onto`); a replay that conflicts is not argued with: reset, and the picks are
  simply redone in order.

A dirty integration worktree is never reset: that may be human work, the run stops and says
so. A commit already in the default branch (or already applied under another sha — a rebased
twin) is skipped with a note saying where it really is; re-running the same command after
`--land` is a green no-op.

When the default branch has **not** moved since a failed run, the kept picks simply stay
where they are. The next run picks nothing new — but the header and the land row list those
commits ahead of the default with their subjects, so what is landed is never invisible.

## 5. ⚠ The landing guards

`--land` writes the default branch of the **main** checkout only when all three hold:

1. the checkout has no **tracked** changes (`git status --porcelain --untracked-files=no`
   is empty). Untracked files — another session's notes, a stray `.claude/worktrees/` — do
   not block the landing: an ff-only merge does not touch them, and git itself refuses the
   merge when an untracked file would be overwritten;
2. it stands on the default branch itself;
3. the default branch did not move since the run started (the tip is recorded up front).

Any refusal leaves everything as it was. The merge is `--ff-only` — no merge commits, no
rewrites. Nothing is pushed; no ref other than the integration branch, (with `--land`)
the default branch and the local release tag is ever written.

## 6. The failure report

A failing check prints the tail of its output (20 lines) and saves the whole output to
`/tmp/<user>/<repo>-integrate-<step>-<timestamp>.log` — the path is in the table and in the
error text. A conflict is first tried by `git_.git_conflict` (the mechanical kinds: identical
sides, one-sided changes, additive unions — registry tails, table rows, imports); a fully
resolved pick is staged and continued with the original author and the profile committer
identity, and the checks after it are the safety net.

When the mechanical resolver cannot finish, `deploy_.deploy_regen` asks whether EVERY
conflicted hunk lies in generated content the layer can render again: a docs block of the
`docs_blocks.DOCS_BLOCKS` registry (the about page's fact blocks included), the whole
generated pages `docs/env_registry.md` and `docs/alias_registry.md`, or the packaged About
mirror `src/clacoto/docs_/about/clacoto.html`. If so, it takes either side of each hunk,
reruns the generators in the integration worktree on its own code (`docs_blocks --docs
--only <files>`, the page modules' `--docs`, the packaged sync), and the pick is staged and
continued the same way — the row says `regenerated: <files>`. A conflict outside generated
content, a hunk outside a registered block, or a failed generator refuses the regeneration:
the pick aborts as before. Anything unresolved names the files, their hunk counts and every
unresolved hunk with its base/ours/theirs excerpts before the abort, so the report survives
the cleanup.

## 7. `--gc` — the loop's own temp outputs

The loop cleans after itself. A successful `--land` ends with a `gc` row: this repo's check
logs beyond the newest 5 (`DEPLOY_INTEGRATE_LOG_KEEP`) under `/tmp/<user>` are dropped —
only files named `<repo>-integrate-*.log`, never the worktree, never another repo's logs.

`cct deploy_.deploy_integrate <repo> --gc` does the same without integrating anything, and
additionally runs `git worktree prune` when a registration of this repo's integration
worktree went stale — its directory removed by hand under a human's fingers. A live worktree
is never pruned, a live file is never dropped, no ref is ever touched. The report names what
fell and which registrations were pruned.
