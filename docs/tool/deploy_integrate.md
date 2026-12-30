# Deploy Integrate — the landing loop in one command

> The landing loop in one command: a scratch worktree, cherry-picks, the repo's checks, the commit
> identity, and only then the landing. The first failure stops the run with a clear report; the
> default branch is never touched before `--land`, and nothing is ever pushed.

Search: land a branch into master, integrate a branch without touching my checkout, cherry-pick into
an integration branch, land several branches at once, why the land was refused, clean integrate temp files

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--full|--fast] [--no-bump]
    cct deploy_.deploy_integrate <repo> <branch1> <branch2> ... [--batch|--no-batch] [--land] [--no-bump]
    cct deploy_.deploy_integrate <repo> --gc

The shared command, git, timeout, log and profile-token mechanics live in this module.
## 1. Purpose and commands — the steps
```bash
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_integrate <repo> <ref> [ref…]   # land refs
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_integrate --land . <branch>     # the full landing
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_integrate --land --fast .       # touched tests only
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_integrate --land --gc .         # also clear the loop's temp outputs
```
The tool is the landing itself: it cherry-picks the refs onto the default branch in a scratch
worktree, runs the steps (§ 4–7) and merges the result; nothing of it touches your checkout.

A repository takes part when its checkout stands beside the core and its own `pyproject.toml` has
the table `[tool.clacoto.tests]`; whether its plugin is switched on in the assistant changes nothing.
The checks and tests of all of them are built by one launcher and reported in one
table by `deploy_tests`; the landing prints its faults through the same formatter.

A repository says in its own `pyproject.toml` what its suite needs, under `[tool.clacoto.tests]`:
`workers` is the number of pytest workers (never more than a third of the processors) and
`memory_mib` the memory limit. Repositories run side by side while their workers fit the processors
and their limits the free memory; a small machine runs them one after another. The command itself
knows no repository by name. The core has two suites, its own and the one of `clacoto-tools`; both
run, and the table shows both counts.

| Step | What happens | On failure |
|------|--------------|------------|
| `worktree` | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the repo's local default branch: commits ahead whose `git patch-id` matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note naming what was dropped (§ 4) | a dirty worktree or a foreign directory at the stable path stops the run |
| `pick` | cherry-pick each ref; a local branch expands to its commits ahead of the default branch, oldest first; a kept pick (§ 4) is skipped with a note; a conflict goes through the automatic rules of § 6, and the row says `auto-resolved N hunk(s)`, `counters: …` or `regenerated: <files>` | anything unresolved (real code): the pick is aborted, the report shows every unresolved hunk (§ 6); in a batch (`tool/deploy_batch.md`) only that branch is skipped |
| `counters` | after the picks, the drift rules of `tool/deploy_counters.md` run over the merged tree, and the profile's optional `regen_goldens` command runs; whatever moved is committed as one `chore: shared counters resolved for the integrated set` commit | a golden command that fails stops the run with its tail saved, like any check |
| `precheck` | the core's `deploy_precheck` in the core's own environment (`tool/deploy_precheck.md`); a profile `precheck` command is data, named once as ignored, never run | the tail is printed, the full output saved under `/tmp` |
| `lint` | the core's `deploy_lint` in the core's own environment; a profile `lint` command is ignored the same way | the same |
| `test` | one launcher runs the judged repository's suite in its own land environment; a single-branch land runs **fast by default** — only the selected tests (§ 3); `--full` forces the suite, a batch always runs it. A profile `test` command is data, named once as ignored, never run. An extension that depends on the base runs this step against the base at its CURRENT default-branch commit through a land-owned overlay (§ 2). With `matrix_deps` in the profile it runs each suite cell at the declared dependency's floor and newest (`tool/deploy_matrix.md`) | the same |
| `smoke` | the core's `deploy_smoke` in the core's own environment; a profile `smoke` command is ignored the same way; `--no-smoke` skips | the same |
| `dependent` | only when the integrated repo is the base: the test files the repositories beside the base name under `dependent_tests` in `[tool.clacoto.tests]`, run against the integration worktree on an interpreter resolved **against the extension** — its `dependent_python` profile key (a path, an env-var name, or `{land_python}` for a land-owned venv carrying its pins), its `.venv`, or the `.venv` of the checkout behind a worktree copy, each probed to carry the extension's declared deps | the first red command stops the run like any check, with its log saved; an extension whose deps no found interpreter carries is a `skip` row with that reason, never a false failure |
| `downstream` | only with a `downstream` list in the profile: the suites of the named repositories run against the candidate build (`tool/deploy_matrix.md`); no list — a `skip` row | the first red suite stops the run, with its log saved and the repository named |
| `identity` | every new commit's author and committer e-mail matches the profile's `identity_email` (and `identity_name`, when set) | the mismatching commits are named |
| `land` | with `--land`: `git merge --ff-only` of the integration branch into the default branch of the **main** checkout; the row names every landed commit with its subject | refused when the checkout has tracked changes, is on another branch, or the default branch moved during the run (§ 5) |
| `bump` | after a landing that brought commits: the PATCH version bumps in every declared place (`deploy_.deploy_version` — pyproject, plugin.json, the layer's checkout constant; for the workspace member also its `__version__` and the floors in the core's `requirements*.txt`) and the generated docs regenerate; the bump commits with the profile identity (`release: <tag list>`) and tags **locally** — in the monorepo only the packages the landed commits touched, each under its own prefixed tag (`clacoto-vX.Y.Z` / `clacoto-tools-vX.Y.Z`), so a tools-only landing spends no core version; `--no-bump` opts out of the bump, not of the tag — a declared version with no tag yet gets one on the landed commit, bump or not; a green rerun (nothing ahead) does not bump, a repo without a declared version skips | a row says so; the landing already succeeded, the run stays green — the dirty tree refuses the next land until a human looks |
| `gc` | after a successful `--land`: drop this repo's check logs beyond the newest `tests.log_keep` (default 5) under the log directory, and report the plugin cache copies nobody uses without removing any (§ 7); `--gc` does the same standalone plus `git worktree prune` when a registration of the integration worktree went stale | a row says so; the landing already succeeded, the run stays green |

A finished bump or `--no-bump` tag also writes one `deploy.release` journal row per package
(package, version from, version to, result `released` or `tagged`); the ship's switch and
rollback write the same kind against the previous release. The Events page reads them.

The answer is a short table — step, result, time — and the new HEAD on success. The header
always names the commits the integration branch has **ahead of the default branch**, with
their subjects (`ahead` in the returned dict): kept picks of a failed run are no longer
picked, but they are still on the branch and still land — so what a landing brings is always
shown. The default branch is found from `origin/HEAD`, else the first of `master`/`main`.

The release (`deploy_ship`) hands over the tree its check passed: when the picked commits give exactly that
tree, the checks are not repeated ([pipeline.md](pipeline.md)).
## 2. The per-repo profile

`<repo>/.clacoto/dsh.json` — the same profile the DSH cards read. An extension commits it. The core
keeps its own out of git (`.gitignore`), because the repository is public and the file may name
neighbouring checkouts; a fresh clone of the core therefore lands on the defaults below.

```json
{
  "precheck": "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_precheck .",
  "lint":     "{python} -m clacoto.code_.code_lint src",
  "test":     "systemd-run --user --scope -q -p MemoryMax={memory_max} -p MemorySwapMax=0 {python} -m pytest -q -p no:cacheprovider",
  "smoke":    "PYTHONPATH=src:. {python} -m clacoto.deploy_.deploy_smoke .",
  "identity_email": "owner@users.noreply.github.com",
  "identity_name": "owner",
  "regen_goldens": "PYTHONPATH=src:. {python} -m <module that rewrites the goldens>"
}
```

* A value is a shell string (runs through `bash -c`, so env assignments work) or an argv list.
* `{python}`, `{repo}`, `{worktree}` are substituted: the main checkout's interpreter
  (`project_setup_python`), the main checkout, the integration worktree. Other braces stay
  as they are — an `awk '{print $1}'` in a command survives. The check profile also knows
  `{layer_src}` (the directory holding the running `clacoto` package).
* **An extension's test step sees the base at its current master.** An extension repository
  declares its base dependency with `depends_on_base` in the profile (`false` opts out even
  when a manifest names the base; a plain `depends_on` also counts when it names the base
  package), or the dependency is read from `pyproject.toml`
  (`dependencies`, optional dependencies, dependency groups) and the plugin manifest's
  `dependencies`. `base_repo` (also `base_path`/`base_checkout`/`base_root`/`base`) names
  the base checkout; without it the main checkout behind the running base layer is used.
  Before the test step the loop reads the base's CURRENT local default-branch sha, archives
  that commit into the integrate directory (`<worktree-root>/<repo>-land/<sha>/base`) and
  creates or reuses a **land-owned** overlay venv beside it — under
  `.../<sha>/<lock-hash>/venv` when the extension commits `requirements-pinned.txt` or
  `uv.lock`, else `.../<sha>/venv` — `uv venv` when available, else
  `python -m venv --without-pip`. The cache key is `(base sha, lock hash)`: changing either
  gets a fresh venv, while a rerun reuses the pair. The extension's own pinned dependencies
  are installed into the land venv from `requirements-pinned.txt` (or exported from
  `uv.lock` with `uv`); a pin newer than the fallback interpreter's installed copy wins, and
  the fallback is never modified. The pins of the base's own two packages are left out: an
  installed copy would win over the snapshot. The venv's `.pth` puts the snapshot's `src/`,
  root and `clacoto-tools` first on the path, followed by the site-packages of the extension's previous interpreter
  and the running base, so the extension's own deps remain importable and no shared venv is
  ever written. For that step `{python}` and `{land_python}` resolve to the land venv,
  `{base}` to the snapshot root, and the test environment also starts with
  `PYTHONPATH=<snapshot>/src:<snapshot>` and `CLACOTO_PATH_ROOT=<snapshot>`; the other checks keep the main interpreter. The
  test step detail starts `base <repo> @ <sha>` (and names the lock hash when pins are
  installed), and every `deploy.integrate` journal event carries `base_sha`, `base_branch`,
  `base_repo` and `base_lock`. Every step row also carries `commits` (the
  run's ahead count), `seconds`, `reason` and `error`, the last two empty when the step has none — so the collector reads the first failed step and its first error line per run,
  and old rows without the new fields read as not recorded, never as zero. A dependency with no resolvable base checkout, or a pinned
  install that cannot complete, fails the test step with reason `base_dependency` instead of
  testing an old snapshot.
* The checks (`precheck`, `lint`, `smoke`) run **against the integration worktree's clean
  copy, in the core's own environment** (its pinned lock, including the dev extra the checks
  need); only `test` enters the judged repository's environment. A profile's `precheck`,
  `lint`, `test`, `smoke` and `dependent_tests` keys are kept as data for one transition:
  the run names them once in its notes as ignored and does not stop on them; `deploy_tests`
  runs all five checks in the core environment for every repository of the release.
  Every check command has a **sanitized environment**: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*`
  are dropped from the inherited environment, together with the names of the project
  settings injected at launch (`config_env_injected`) — an inherited `PYTHONPATH` pointing
  at another checkout makes the suite collect the wrong modules. A command that needs one of
  them sets it explicitly itself (a shell assignment like the defaults' `PYTHONPATH=src:.`,
  or an `env` wrapper); the drop never touches that setting. The DBus session address is
  supplied when the environment lacks it (the systemd scope needs it).
* `identity_email`, when set, is the committer identity of the cherry-picks (their author
  stays as it was), and **both roles** of the `counters` commit — that commit is the loop's
  own work, so it carries the profile identity as author and committer. The identity step
  then verifies both roles of every new commit.
* `regen_goldens`, when set, is the repo's golden-regeneration command
  (`tool/deploy_counters.md`): the `counters` step runs it in the worktree after the picks
  and commits the goldens it rewrote. It takes the same tokens (`{python}`, `{repo}`,
  `{worktree}`, `{layer_src}`, `{regen_python}`).
* No profile — defaults for a clacoto-layer checkout (the structural signs of
  `deploy_smoke_applies`): the precheck, the suite under the memory scope, the smoke.
  A repo that is neither a layer checkout nor carries a profile stops with a clear report:
  there is nothing to verify.
## 3. The fast test step — only the tests the change touches (the default)

A single-branch land runs the test step **fast by default**: it runs the selection of
`clacoto.clacoto.code_.code_deps_tests` instead of the whole suite — the tests of every module
the picked commits touch, plus the tests of every transitive dependent, plus the tests of the
modules that read a changed data file. `--full` forces the suite (it contradicts `--fast`;
`--fast` is accepted as the default made explicit). The selector runs **in the integration
worktree, on the worktree's own code**, against the default branch (`--base <default>`), and the
selected paths are appended to the profile's `test` command (quoted for a shell string,
as they stand for an argv list) — the command must end with its `pytest` invocation. The
selector subprocess runs under the main checkout's interpreter; when that interpreter lacks
the layer's `clacoto_tools` (for example `CLAUDE_PLUGIN_OPTION_PYTHON` points at a bare system
Python), the selector is retried once on the interpreter running the integration. In the
monorepo the decision also names its scope: a `tools`-only change runs the member's own
pytest inside `clacoto-tools/`, a change touching both packages chains the two suites with
`&&`.

Whatever the loop runs as the whole suite — a `--full` land, a FULL decision, a command that
cannot take paths — carries `CLACOTO_TESTS_FULL=1` in the check environment, and the sandbox
budget plan (`tests_budget`, `clacoto-tools/docs/tool/tests_sandbox.md` § 10) schedules it: a full-suite slot from
the machine's pool, a wait that names its holders, and `-n` bounded by cores over the active
runs (the plan cuts the profile's number under contention, it never widens it). A selected run
takes no slot.

The step row always says what happened:

* `fast: N selected test file(s)` — the selection ran;
* `fast: full run — <reasons>` — the selector forced the whole suite (a conftest, pytest
  config or dependencies, the isolation plugin, a hub module over the threshold);
* `fast: the profile test command cannot take paths — full suite` — no `pytest` in the
  command, nothing to append to;
* `fast: selector unavailable in the worktree — <reason>; full suite` — the worktree's code
  has no `code_deps_tests` module or it failed; `<reason>` is the selector's first error line
  (for a Python traceback, its exception line);
* `fast: no affected tests — step skipped` — the change touches no test and the repo
  declares no lints; when it does declare them (`[tool.clacoto.tests]` in `pyproject.toml`,
  `clacoto-tools/docs/tool/tests_lint.md`), an empty selection runs exactly those lints;
* `fast: docs/assets-only change — the suite adds nothing` — the fast lane's end:
  every touched path is documentation or a non-code asset (`deploy_.deploy_batch.deploy_batch_docs_only`:
  no source, test, config or lock file moved), so the step skips without consulting the
  selector — unless the repo declares lints, where the step runs just those; the docs that
  matter are held by the precheck's `docs`/`env`/`alias` checks and, where declared, by the
  `counters` step's golden diff (`tool/deploy_counters.md`).

A batch always runs the full suite (`tool/deploy_batch.md`).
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
1. the checkout has no **tracked** changes (`git status --porcelain --untracked-files=no` is empty);
   untracked files (another session's notes, a stray `.claude/worktrees/`) do not block an
   ff-only merge, and git itself refuses when an untracked file would be overwritten;
2. it stands on the default branch itself;
3. the default branch did not move since the run started (the tip is recorded up front).
Any refusal leaves everything as it was. The merge is `--ff-only` — no merge commits, no rewrites.
Nothing is pushed; no ref other than the integration branch, (with `--land`) the default branch
and the local release tag is ever written.
## 6. The failure report
A failing check prints the tail of its output (20 lines) and saves the whole output to
`/tmp/<user>/<repo>-integrate-<step>-<timestamp>.log` — the path is in the table and in the
error text. A conflict is first tried by `git_.git_conflict` (the mechanical kinds: identical
sides, one-sided changes, additive unions — registry tails, table rows, imports); a fully
resolved pick is staged and continued with the original author and the profile committer
identity, and the checks after it are the safety net.
When the mechanical resolver cannot finish, the shared-counter rules get the conflicted files first
(`tool/deploy_counters.md`). What still has markers goes to `deploy_.deploy_regen`: it asks
whether EVERY conflicted hunk lies in generated content the layer can render again: a docs block of
the `docs_blocks.DOCS_BLOCKS` registry (the about page's fact blocks included), the whole generated
pages `clacoto-tools/docs/reference/env_registry.md` and `docs/reference/alias_registry.md`, or the packaged About mirror
`src/clacoto/docs_/about/clacoto.html`. If so, it strips the markers keeping the ours side (the
block body is about to be re-rendered anyway), reruns the
generators in the integration worktree on its own code (`docs_blocks --docs --only <files>`, the
page modules' `--docs`, the packaged sync), and the pick is staged and continued the same way — the
row says `regenerated: <files>`. A conflict outside generated content, a hunk outside a registered
block, or a failed generator refuses the regeneration: the pick aborts as before. Anything
unresolved names the files, their hunk counts and every unresolved hunk with its base/ours/theirs
excerpts before the abort, so the report survives the cleanup.
## 7. `--gc` — the loop's own temp outputs
The loop cleans after itself. A successful `--land` ends with a `gc` row: this repo's check
logs beyond `tests.log_keep` (default 5, `CLACOTO_TESTS_LOG_KEEP`) under `/tmp/<user>` are dropped —
only files named `<repo>-integrate-*.log`, never the worktree, never another repo's logs.
The same row reports old copies in the Claude Code plugin cache (`deploy_plugin_cache`) and
names the by-hand command that moves them, as
`plugin cache: <N> old versions, <MiB> MiB; to move them to the trash: cct deploy_.deploy_plugin_cache --apply`.
Nothing old is removed by itself any more: a landing and `--gc` only report. The one way
out is that command, started by a person — it moves the copies to the desktop trash
(`gio trash`, else the freedesktop trash folder on the same disk), never empties it, and
keeps the installed copy, the versions a process stands in, fresh versions, and the
newest two others. The scratch that crashed runs left under any `*-land` tree of the temp root goes too,
of the base directories in every such tree the newest 2 stay, and a tree untouched for three
days goes whole: its worktree is gone.
`cct deploy_.deploy_integrate <repo> --gc` does the same without integrating anything, and
additionally runs `git worktree prune` when a registration of this repo's integration
worktree went stale because its directory was removed by hand. A live worktree
is never pruned, a live file is never dropped, no ref is ever touched. The report names what
fell and which registrations were pruned.
## 8. Batch, counters, matrix, precheck
* `tool/deploy_batch.md`, `tool/deploy_counters.md`, `tool/deploy_matrix.md`,
  `tool/deploy_precheck.md`, `reference/deploy_checks.md`, `guide/deploy_ship.md` — batch, counters,
  matrix, checks and the landing's place in a release.
* Loop parts: `deploy_.deploy_profile` and `deploy_.deploy_workdirs` read the profile and roots;
  `deploy_.deploy_baseland`, `deploy_.deploy_dependent`, `deploy_.deploy_version`,
  `deploy_.deploy_regen` and `deploy_.deploy_plugin_cache` carry steps; `deploy_.deploy_report`
  renders findings; `deploy_.deploy_command`, `deploy_.deploy_git`, `deploy_.deploy_meta` and
  `deploy_.deploy_remote` hold shared helpers.
## 9. Several plugins in one repository
A package may live in a subfolder of a git repository carrying several plugins; a single plugin at the git root keeps the old plain `v` tag and behaviour. `deploy_.deploy_place` returns `git_root`, `package_root`, `subdir`, `name` and `tag_prefix` (`''` at the root, `<name>-` in a subfolder); package roots carry `pyproject.toml` or `.claude-plugin/plugin.json`.
The marketplace manifest is read from the package root first, then the git root; its plugin entry has source `./<subdir>` and id `<plugin>@<marketplace name>`. Releases tag `<name>-vX.Y.Z`; branch, worktree, logs, clean copy, ship status, pins, stamps, release rows and lekalo14 lock keys take the package name.
The clean copy is the whole repository; checks and tests run in the subfolder with package-relative changed paths and `#subdirectory=<subdir>` install addresses. One landing carries one plugin — a branch changing another plugin's folder is refused naming its files, while git-root files stay allowed.
`deploy_tests` treats package roots beside the core, including subfolders of one repository, as neighbours. `deploy_.deploy_place_test_helpers` builds the synthetic `alpha`/`beta` checkout; `deploy_place_*_test` covers the place, release, plugin, ship, landing, rehearsal and audit layers.
## 10. Known problems
* The integration branch is scratch: nobody should base work on it (§ 4).
* The run is only as good as the profile: a wrong interpreter in `<repo>/.clacoto/dsh.json` makes
  the test step green in the wrong environment (§ 2).
* One landing at a time per repository: two concurrent runs fight over the scratch branch; the
  second fails fast by design (§ 5).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          db331dba
deploy_baseland af9861e8
deploy_command cc097635  unverified
deploy_dependent 58a07ebc
deploy_git    367c7737  unverified
deploy_integrate 2ba7f45c
deploy_meta   df46c6aa  unverified
deploy_place  a0b262f8  unverified
deploy_place_test_helpers 034aab80  unverified
deploy_plugin_cache 59a71567
deploy_profile 778ec281
deploy_regen  d66ad1c7
deploy_remote 528e0939  unverified
deploy_report d898878e
deploy_tests  54a74e26  unverified
deploy_version 68f40906
deploy_workdirs baa54de9
-->
