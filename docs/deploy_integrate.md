# Deploy Integrate — the integration loop in one command

> `deploy_integrate` is the orchestrator's loop, done by hand dozens of times a day:
> a scratch worktree, cherry-picks, the repo's checks, the commit identity, and only then
> the landing. The first failure stops the run with a clear report; the default branch is
> never touched before `--land`, and nothing is ever pushed.

    cct deploy_.deploy_integrate <repo> <commit|branch> [<commit|branch> ...] [--land] [--no-smoke] [--full|--fast] [--no-bump]
    cct deploy_.deploy_integrate <repo> <branch1> <branch2> ... [--batch|--no-batch] [--land] [--no-bump]
    cct deploy_.deploy_integrate <repo> --gc

## 1. The steps

| Step | What happens | On failure |
|------|--------------|------------|
| `worktree` | reuse (or create) `/tmp/<user>/<repo>-integrate` on branch `<repo>-integrate`, align it to the repo's local default branch: commits ahead whose `git patch-id` matches a requested ref stay (the picks of a failed run, recognised as `already picked`), any OTHER commit ahead (an older unrelated run) resets the branch to the default with a note naming what was dropped (§4) | a dirty worktree or a foreign directory at the stable path stops the run |
| `pick` | cherry-pick each ref; a local branch expands to its commits ahead of the default branch, oldest first; a kept pick (§4) is skipped with a note; a conflict is tried by `git_.git_conflict` first — a fully mechanical resolution is staged and continued, the row says `auto-resolved N hunk(s)`; when the mechanical resolver cannot finish, the SHARED-COUNTER rules (`deploy_.deploy_counters`, §9) resolve `CLACOTO_API_LEVEL`/`CLACOTO_API_NAMES`/`TOOL_STATS_MODEL_VERSION` hunks from the three index stages, and `deploy_.deploy_regen` regenerates what lies wholly in generated docs; the row says `counters: …`/`regenerated: <files>` (§6) | anything unresolved (real code): the pick is aborted, the report names the files, the hunk counts and every unresolved hunk with its base/ours/theirs excerpts; in a batch (§8) only that branch is skipped |
| `counters` | after the picks, the drift rules over the merged tree (§9): the level follows the names union, `TOOL_STATS_MODEL_VERSION` takes max when the tree sits below the default branch, the generated docs (alias page, About + packaged copy, the api-names/env/about blocks) regenerate, and the profile's optional `regen_goldens` command runs; whatever moved is committed as one `chore: shared counters resolved for the integrated set` commit | a golden command that fails stops the run with its tail saved, like any check |
| `precheck` | the profile's `precheck` command (layer default: `deploy_precheck`) | the tail is printed, the full output saved under `/tmp` |
| `lint` | the profile's `lint` command, when set | the same |
| `test` | the profile's `test` command (layer default: the suite under a systemd memory scope); a single-branch land runs **fast by default** — only the selected tests (§3); `--full` forces the suite, a batch always runs it. An extension that depends on the base runs this step against the base at its CURRENT default-branch commit through a land-owned overlay (§2) | the same |
| `smoke` | the profile's `smoke` command (layer default: `deploy_smoke`); `--no-smoke` skips | the same |
| `dependent` | only when the integrated repo is the base: the `dependent_tests` commands of the discovered extensions (plugin mode + entry points, `deploy_.deploy_dependent`), run against the integration worktree on an interpreter resolved **against the extension** — its `dependent_python` profile key (a path, an env-var name, or `{land_python}` for a land-owned venv carrying its pins), its `.venv`, or the `.venv` of the checkout behind a worktree copy, each probed to carry the extension's declared deps | the first red command stops the run like any check, with its log saved; an extension whose deps no found interpreter carries is a `skip` row with that reason, never a false failure |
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
  "identity_name": "owner",
  "regen_goldens": "PYTHONPATH=src:. {python} -m tool_.tool_dashboard_golden --regen"
}
```

* A value is a shell string (runs through `bash -c`, so env assignments work) or an argv list.
* `{python}`, `{repo}`, `{worktree}` are substituted: the main checkout's interpreter
  (`project_setup_python`), the main checkout, the integration worktree. Other braces stay
  as they are — an `awk '{print $1}'` in a command survives. The check profile also knows
  `{layer_src}` (the directory holding the running `clacoto` package).
* **An extension's test step sees the base at its current master.** An extension repository
  declares its base dependency with `depends_on_base` in the profile (`false` opts out even
  when a manifest names the base), or the dependency is read from `pyproject.toml`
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
  the fallback is never modified. The venv's `.pth` puts the snapshot's `src/` and root
  first on the path, followed by the site-packages of the extension's previous interpreter
  and the running base, so the extension's own deps remain importable and no shared venv is
  ever written. For that step `{python}` and `{land_python}` resolve to the land venv,
  `{base}` to the snapshot root, and the test environment also starts with
  `PYTHONPATH=<snapshot>/src:<snapshot>`; the other checks keep the main interpreter. The
  test step detail starts `base <repo> @ <sha>` (and names the lock hash when pins are
  installed), and every `deploy.integrate` journal event carries `base_sha`, `base_branch`,
  `base_repo` and `base_lock`. A dependency with no resolvable base checkout, or a pinned
  install that cannot complete, fails the test step with reason `base_dependency` instead of
  testing an old snapshot.
* The checks run **in the integration worktree**, under the main checkout's interpreter,
  with a **sanitized environment**: `PYTHONPATH`, `PYTHONHOME`, `VIRTUAL_ENV` and `PYTEST_*`
  are dropped from the inherited environment — an inherited `PYTHONPATH` pointing at
  another checkout makes the suite collect the wrong modules. A command that needs one of
  them sets it explicitly itself (a shell assignment like the defaults' `PYTHONPATH=src:.`,
  or an `env` wrapper); the drop never touches that setting. The DBus session address is
  supplied when the environment lacks it (the systemd scope needs it).
* `identity_email`, when set, is also the committer identity of the cherry-picks and of
  the `counters` commit: the author stays as it was, the committer becomes the profile's.
  The identity step then verifies both roles of every new commit.
* `regen_goldens`, when set, is the repo's golden-regeneration command (§9): the `counters`
  step runs it in the worktree after the picks and commits the goldens it rewrote. It takes
  the same tokens (`{python}`, `{repo}`, `{worktree}`, `{layer_src}`, `{regen_python}`).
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
Python), the selector is retried once on the interpreter running the integration.

Whatever the loop runs as the whole suite — a `--full` land, a FULL decision, a command that
cannot take paths — carries `CLACOTO_TESTS_FULL=1` in the check environment, and the sandbox
budget plan (`tests_budget`, `docs/tests_sandbox.md` § 8) schedules it: a full-suite slot from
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
* `fast: no affected tests — step skipped` — the change touches no test (a docs-only pick);
* `fast: docs/assets-only change — the suite adds nothing` — the fast lane's end:
  every touched path is documentation or a non-code asset (`deploy_.deploy_batch.deploy_batch_docs_only`:
  no source, test, config or lock file moved), so the step skips without consulting the
  selector; the docs that matter are held by the precheck's `docs`/`env`/`alias` gates and,
  where declared, by the `counters` step's golden diff (§9).

A BATCH (§8) never takes the fast lane: the full suite over the combined tree is the batch's
point, and it pays the full-suite slot for it.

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

When the mechanical resolver cannot finish, the shared-counter rules get the conflicted
files first (`deploy_.deploy_counters`, §9): the two sides of `CLACOTO_API_NAMES` union and
the level takes max(both)+1, `TOOL_STATS_MODEL_VERSION` likewise — only whole declaration
lines qualify, a clash that reached anything else in the file stays real code. What still
has markers goes to `deploy_.deploy_regen`: it asks whether EVERY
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

## 8. Batch landing: several branches, one suite run

`deploy_integrate <repo> <branch1> <branch2> ... --land` runs the whole set as ONE batch —
the flag `--batch` forces it for a single ref, `--no-batch` keeps the flat sequence. Two or
more **local branch** refs engage the batch automatically; a commit-sha list keeps the
single-run loop, and a single branch is byte-for-byte the old CLI. The retro it answers:
~110 integrate attempts and 99 full suite runs (~113 s each) in a busy day, most of them
re-runs of the same branches after a counter conflict — a batch pays the suite once.

* **One cycle**: all branches are picked in the given order onto the scratch branch, then
  precheck, lint, the FULL suite and the smoke run ONCE over the combined tree; on green all
  branches land together with one version bump (`bump` runs after the landing, unchanged).
* **A conflicting branch is skipped, not fatal**: a pick that the automatic rules cannot
  resolve aborts, the branch goes to `skipped` with its full conflict report, and the rest
  continue. The run ends red (nothing about a real clash is silent), but the green branches
  still land.
* **A red suite bisects**: the set halves (`deploy_.deploy_batch.deploy_batch_bisect`) — a
  binary search over the prefixes finds the largest green prefix, the rest are tried one by
  one against it. The green set is rebuilt on the branch (no second suite — the rebuild
  repeats the picks and the counters pass only), lands, and bumps once; the culprit branches
  are named in the report and in `culprits`. Every extra cycle is a `bisect-run` row; the
  header line counts them (`batch: N run(s), S skipped, C culprit(s)`), `runs` carries the
  number for the journal.
* **The batch never takes the fast lane** (§3): the full suite over the combined tree is
  exactly what the batch is for, and it runs marked for the sandbox full-suite slots.

## 9. Shared counters: the merge rules and the drift pass

The counters several branches move at once — `CLACOTO_API_LEVEL`, `CLACOTO_API_NAMES`
(`src/clacoto/clacoto/clacoto_api.py`), `TOOL_STATS_MODEL_VERSION`
(`src/clacoto/tool_/tool_stats.py`) — are ecosystem numbers, not line content, so
`deploy_.deploy_counters` decides them by rule instead of stopping the batch (§6 applies
them mid-pick; the `counters` step applies them after it):

| situation | resolution |
|---|---|
| a pick where both sides added frozen names | names: the union (ours, then theirs' additions); level: max(both) **+ 1** — the union freezes more surface than either bump covered |
| a pick where the names did not move, both sides re-levelled | level: max(both) |
| `TOOL_STATS_MODEL_VERSION` moved on both sides | max(both) + 1 (a trailing `# N: …` history note is kept) |
| drift: names differ from the default branch, the level did not move | level: base + 1 (this is exactly the precheck `api` stop, repaired) |
| drift: names added by two or more branches | level: max(base, tree, every contributing branch) + 1 |
| drift: the tree's version below the default's | version: max(tree, base) + 1 |
| anything moved | the generated docs re-render from the merged tree: `docs/env_registry.md`, `docs/alias_registry.md`, the About page and its packaged copy, the api-names/env/about blocks (`deploy_.deploy_regen`) |
| the profile declares `regen_goldens` | the command runs in the worktree after the picks; the files it rewrote are committed and named in the row |

⚠ These rules own **declaration lines only**: whole-line integer constants and the named
collection entries. A conflicted counter file whose clash reaches any other line (real code),
a constant with no parseable value, a conflict beyond the named collection — all refuse, the
markers stay and the pick aborts with the original report: **real code conflicts are never
auto-resolved here**. Whatever the rules repair is committed as one
`chore: shared counters resolved for the integrated set` commit; a rerun recognises its own
counters commit on the scratch branch (§4) and does not stack a second one.

## 10. Dependency matrix

A repository whose dependency is released separately can make its land test the whole range it
declares instead of the one copy its interpreter happens to carry. The machinery is generic: no
distribution name lives in the code, everything comes from the repository profile and its own
`pyproject.toml`.

**Forward direction — the tested repo is the consumer.** The profile lists dependencies under
`matrix_deps` and optionally gives each one a source under `matrix_source`:

```json
{
  "test": "PYTHONPATH=src:. {python} -m pytest -q -p no:cacheprovider -n 8",
  "matrix_deps": ["<dist-name>"],
  "matrix_source": {"<dist-name>": "$DEP_SOURCE or /path/to/checkout or https://git.example/dep.git"}
}
```

For every listed dependency the land test step reads the range from the repo's
`pyproject.toml` (`<dist>>=X.Y,<X+1` — the floor is the lower bound, the upper bound bounds the
newest), then builds **two** clean land-owned venvs and runs the repo's suite in both:

* `floor` — the dependency at the declared range's FLOOR, matched to the source tag of the same
  version;
* `newest` — the highest source tag/version the declared range allows (tags outside the upper
  bound are ignored).

`matrix_source` may be a local checkout path, an environment reference (`$VAR`, `${VAR}`,
`env:VAR`, or the bare name of a set variable), or a git URL (cloned into the cache). When a
dependency has no explicit source, the variable
`CLACOTO_MATRIX_SOURCE_<NORMALIZED_DIST>` or a direct `@ git+...` requirement URL is tried. The
source is read through its git tags, so the same checkout works in local runs and public CI.
The two venvs are cached under
`<worktree-parent>/<repo>-land/matrix/deps/<base-sha>/<lock-hash>/<dist>/<version>/venv` —
the dependency version, the tested tree's base-branch sha (or base dependency sha) and its lock hash (`nolock` without a lock)
key the cache, so a rerun reuses the pair while a moved tree, lock or version gets a fresh one.
Each venv carries the chosen dependency snapshot before the tested repo and the fallback
interpreter's site-packages; the dependency's version is also visible through
`importlib.metadata`.

The suite runs with the land's fast selection by default and the full suite with `--full` (a
batch always uses the full suite). The test row's detail logs one line per dependency:

```
dep <name> floor <v> · newest <v>
```

The first red end stops the land with that end and version named (`dep <name> floor <v> failed`
or `dep <name> newest <v> failed`), its whole output saved as the step log like any check, and
the default branch left untouched.

**Reverse direction — a tools-side land checks its consumers.** The committed profile of the
candidate repository lists downstream checkouts and their suites:

```json
{
  "downstream": [
    {"repo": "$CORE_CHECKOUT or /path/to/core", "suite": "PYTHONPATH=src:. {python} -m pytest -q"}
  ]
}
```

`repo` resolves the same way as a matrix source path (path, env reference, or env variable
name). `suite` is a shell string or argv list; when omitted it falls back to the downstream
checkout's own `.clacoto/dsh.json` `test` command. For each entry the loop snapshots the
candidate at the integrated HEAD and runs the downstream suite in a clean land-owned venv with
the downstream checkout's code on the path (the candidate snapshot is the candidate build being
checked). The same venv cache is used:
`<worktree-parent>/<repo>-land/matrix/downstream/<candidate-sha>/<lock-hash>/<downstream>-<downstream-sha>/<candidate-version>/venv`.
The first red downstream stops the land as its own `downstream` step, naming the downstream
checkout and saving its log; no `downstream` key skips the step with a note.

**Outside land.** The same matrix is a public CI entry point:

```bash
cct deploy_.deploy_matrix <repo> [--full|--fast] [--worktree-root <base>] [--json]
```

It snapshots the repo's current HEAD, runs the same floor/newest dependency suites and every
declared downstream suite, prints the same detail lines and returns non-zero on the first red
end. It writes no git ref and pushes nothing.
