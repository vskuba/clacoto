# Deploy Precheck — what holds a deploy

> Fast static checks over the code that **leaves** with the edit, not over the whole project.
> Its outcome is read by the gate `claude_hook_gate_deploy` (how gates work — `tool/claude_hook_protocol.md`), and the
> same module is used by hand. Half of the checks are the layer's house rules, asked of a Clacoto
> repository only (§ 3). The table of every check is `docs/reference/deploy_checks.md`.

Search: pre-deploy checks, static checks before deploy, deploy pre-flight, precheck stops before
merge, check only what the change leaves, gate before deploy

    cct deploy_.deploy_precheck <root>                 # the departing selection
    cct deploy_.deploy_precheck <root> --only js,migrations
    cct deploy_.deploy_precheck <root> --base <ref>    # summary names the base
    cct deploy_.deploy_precheck <root> --whole         # full pass, one-off debt review

## 1. Where the checks live

One check is one file. `clacoto.deploy_.deploy_precheck` is only the command and the
runner: it resolves the base ref, builds the departing selection once, walks the list
and prints the report. The checks themselves live in `clacoto.precheck_/`:

| File | What it holds |
|------|---------------|
| `precheck_/precheck_rule_<name>.py` | one check: `precheck_rule_<name>(base, going) -> list[dict]`, plus the helpers only this check uses. It imports `precheck_base` and the tools it reads, never another rule |
| `precheck_/precheck_rules.py` | `PRECHECK_RULES`, the ordered list of `(key, function)` the runner walks; the order is the order of the report |
| `precheck_/precheck_base.py` | the shared ground every check stands on: git answers, the base ref and its resolution, visibility and caches, the departing selection, code directories, levels and constants |

A new check is a new `precheck_rule_<name>.py` file and one line in `PRECHECK_RULES`;
`.lekalo14/precheck.yaml` guards the shape (the function named after the file, no import
of another rule or of `deploy_precheck`). The tests travel with the check:
`precheck_rule_<name>_test.py` next to it. The key in the list never changes — it is
printed in the report and typed in `--only`.

The checks of the set, one file each: `precheck_rule_cyrillic`, `precheck_rule_lint`,
`precheck_rule_docs_lint`, `precheck_rule_lekalo14`, `precheck_rule_deploy_lint`,
`precheck_rule_debt`, `precheck_rule_env`, `precheck_rule_alias`, `precheck_rule_docs`,
`precheck_rule_isolation`, `precheck_rule_api`, `precheck_rule_lock`,
`precheck_rule_layers`, `precheck_rule_eco`, `precheck_rule_channels`,
`precheck_rule_surface`, `precheck_rule_tools_face`, `precheck_rule_js`,
`precheck_rule_migrations`, `precheck_rule_collate`, `precheck_rule_pages`,
`precheck_rule_dead`, `precheck_rule_instead`, `precheck_rule_keys`,
`precheck_rule_smoke`, `precheck_rule_conflict`, `precheck_rule_private`,
`precheck_rule_commits`, `precheck_rule_test_removed`, `precheck_rule_plugin`,
`precheck_rule_hooks`, `precheck_rule_memory` — plus `precheck_base` and
`precheck_rules`. The test files are `precheck_base_test`, `precheck_rule_alias_test`,
`precheck_rule_api_test`, `precheck_rule_channels_test`, `precheck_rule_commits_test`,
`precheck_rule_conflict_test`, `precheck_rule_cyrillic_test`, `precheck_rule_dead_test`,
`precheck_rule_debt_test`, `precheck_rule_deploy_lint_test`,
`precheck_rule_docs_lint_test`, `precheck_rule_docs_test`, `precheck_rule_env_test`,
`precheck_rule_isolation_test`, `precheck_rule_keys_test`, `precheck_rule_layers_test`,
`precheck_rule_lekalo14_test`, `precheck_rule_lint_test`, `precheck_rule_lock_test`,
`precheck_rule_memory_test`, `precheck_rule_plugin_test`, `precheck_rule_private_test`
and `precheck_rule_surface_test`.

## 2. Why a check when there is a suite

The suite checks behavior, and for what breaks exactly at deploy it has neither eyes nor
reason: a Cyrillic name works, the function order works, a `.js` with a typo breaks the page
silently (the suite never loads it), and a migration in a subfolder simply does not run. Live
things — the suite, production state, applied migrations — are deliberately not here: a check
that takes minutes stops being run before every deploy, and it is needed exactly every time.

## 3. Two scopes: what any repository owes, and what only a Clacoto one does

The checks are split in half by **whose rule they hold**, and the split is decided once, by
`clacoto.project.project.project_is_clacoto(root)`:

| Scope | Checks | Asked of |
|-------|--------|----------|
| universal | `conflict`, `private`, `commits`, `test_removed`, `js`, `migrations`, `collate`, `lock`, `plugin`, `pages`, `smoke`, `dead`, `keys`, `docs_lint`, `deploy_lint`, `lekalo14` | every repository: a secret leaving, an identity on a public repo, a half-merged file, a module that does not parse, a migration that will not run — none of it is Clacoto's business to define, it is the repository hurting itself; `docs_lint`, `deploy_lint` and `lekalo14` self-scope (the docs switch, the deploy rule pages and the `.lekalo14` folder decide) |
| conventions | `cyrillic`, `lint`, `debt`, `env`, `alias`, `docs`, `isolation`, `api`, `layers`, `eco`, `channels`, `surface`, `tools_face`, `instead`, `hooks`, `memory` (`DEPLOY_PRECHECK_CONVENTIONS`) | a repository **of the ecosystem** only: the layer's own checkout, or one with tools on the layer, the layer vendored, or `clacoto` among its dependencies |

A standalone project — its own `pyproject.toml`, the layer named nowhere — is not forced to
adopt the base isolation plugin, name its folders by the tool pattern, or keep the env and alias
registries in step: it never asked for the layer, and a gate that holds such a push is a gate
that gets bypassed. On a skipped run the report carries one line, `conventions: not a Clacoto
project — conventions skipped`, so the absent sections read as a decision rather than as a
broken set.

The repository answers for itself through its profile, `.clacoto/dsh.json`
(`tool/deploy_integrate.md` § 2):

```json
{"clacoto_conventions": false}      // or true: the signs are overruled either way
```

⚠ A key that is not a boolean is not an answer — a typo (`"false"` as a string) never silently
switches the checks off; the structural signs decide. An explicit `--only isolation` outranks the
predicate too: naming a check is asking a question, not requesting a scope.

## 4. ⚠⚠ Two severities, and the difference is material

`stop` holds the deploy, and so does a check that crashed: could not check is not checked;
`look` prints but does not hold; a **note** only says that a check had
nothing to look at. Guesses are obliged to be `look`: `collate` searches by pattern, `pages`
cannot know a page is hidden deliberately, `instead` returns candidates. A suite that holds on
guesses gets switched off, and the real finds go with it.

⚠ For migrations the severity depends on the find type: `alter-before-create`, `shared-label`,
`re-runs-on-start`, `merged-statements`, `unique-on-defaulted-column` — stop (the migration will
not run or will run the wrong one); `unguarded`, `no-stage-markers` — `look` (cosmetics);
`non-latin-in-query` is muted here (`DEPLOY_PRECHECK_MIGRATION_MUTE`) — the lint gate already
reports non-Latin in queries. `merged-statements` means that yoyo cuts the file differently than
it is written; why a rehearsal does not show it — `clacoto-tools/docs/tool/mysql_sync.md` § 6.

## 5. ⚠⚠ What is checked is what leaves, not the whole project

The most important setting. A full pass reports the whole accumulated debt at once, and a check
that demands fixing all of it does not get used. So only what leaves is checked: `git diff`
against the base branch plus the working tree. The base branch defaults to the repository's
default branch; `--base <ref>` compares against the merge-base with another ref; the summary
line names the ref and its commit (`N stops vs <ref> @ <sha>`). `--whole` returns the full pass
— for a one-off debt review, not for a deploy — except `commits`, which still judges only
upstream..HEAD, and `instead`, `dead` and `keys`, which stay on the departing set by design.

⚠ The selection goes **by files**, not by lines: a find in a file you touched shows even if the
line is old. (The Cyrillic check is the exception: an old line that only moved is a `look`, not
a `stop`.) This is a deliberate trade — checking against line ranges would cost more than it
saves.

**The repository release rules (`deploy_lint`).** This row reads the whole repository in the
`land` stage of `deploy_lint`: version agreement, floors, git pins, service declarations, entry
points, unique top modules and scripts, runtime paths, the API level and the rule-holder table.
Release-only rules (`release_tree_clean`, tags, cross-repository core pins and an unreleased
changelog entry) stay in `deploy_ship`, so a local commit, an unpushed branch or an unlanded
dependency never blocks a land. Machine rules run in `deploy_ship`, not here.

**`lekalo14` is a check of its own.** `deploy_lekalo14` starts the installed command for the landing (stage
`land`) and for the release (stage `release`, called by `deploy_ship`), before the tests and never from a hook or a
test run. A connected project has no such release: `deploy_lekalo14_report` judges it when the statistics are
collected (stage `report`), once per state of its files. Every run leaves one `lekalo14.check` event: the repository, the stage, the result, the seconds, the
faults per rule and the numbers of the report (files, patterns, validators, rules, lost).
The lock of a release, closed or open, is `deploy_lekalo14_lock` in the same module ([deploy_ship.md](deploy_ship.md)).

**The debt ratchet (`debt`).** The departing selection keeps a deploy from demanding the whole
debt at once — but it also lets the debt grow unseen, because an old file's new violation can
ride in as `look`, and an untracked new file is outside the diff entirely. The `debt` check is
the complement: it counts every rule's `--full` findings over the **whole** tree under check and
compares them with the counts on the selected base ref (`--base`, else the local default
branch). A rule whose count **grew** stops the deploy, naming the rule, the before → after
counts and the new offenders; a rule that shrank or held
passes — paying debt down is optional, adding it is not. The base counts are cached by tree hash
(`~/.cache/clacoto/lint_debt/`), so linting the base revision runs only when the base moves; with no
visible base the check is a silent note, never a hold. Each run records its per-rule counts as a
`lint.debt` journal event, which the stats report's Clacoto "Lint debt" table reads (rule × repo,
latest count, change vs the previous interval). The event also carries the run's STOP findings
count (`stop`) and the files with the most findings (`top_files`, capped at 10); the collector
marks the day as measured (`lint_measured`, with `lint_measured_repos`) so a day that only
carries an older snapshot is never read as a fresh measurement, and an old event without the
new fields reads as not recorded — never as zero.

**The severity switch.** The ratchet holds growth; it does not turn old debt into a wall. That is
a separate, deliberate flip: `CODE_LINT_STOP_ALWAYS` in `code_lint.py` names the rules that stop
in **every** file, touched or not. It names `CODE_LINT_SEARCH`: every missing line stops the
deploy, not just the ones in changed files (`tool/code_lint.md`).

## 6. The two live checks: `smoke` and `hooks`

The other checks parse files; `smoke` **runs** the layer's entry points the way outside callers
run them — in a subprocess, with a clean environment, from a temp dir, inside a 120-second
budget (`DEPLOY_SMOKE_BUDGET`, one probe at most 45 s). It applies when the repository IS the
layer (structural signs: `src/clacoto/cct.py` and `src/clacoto/hook_/claude_hook`) or any Claude Code plugin
repo (`.claude-plugin/plugin.json`); elsewhere it is skipped with a note. A repository that is
a plugin but not the layer runs the `plugin_installed` probe only: the copy installed under the
Claude home must not be a stale commit of the repo.

The probes: `bin/cct` in a synthetic new-layout project (the project tool must be found and
listed), `bin/cct status` in a synthetic project (the command must succeed and print the API
level), `bin/cct` in a synthetic old-layout project (the `tools/dev/project_` stub must be
reached), `bin/cct` with no project around (directly and through a `~/.local/bin/cct` symlink),
`bin/cct` in a synthetic pip project (its `.venv/bin/cct` stub must be exec'd, args and cwd
through), the same pip project nested under a checkout with the submodule layout (the walk must
stop at the nearest `.clacoto/`, not climb to the outer project), `hooks/hook.sh` for every wired
target — both `PreToolUse` matchers, both `PostToolUse` ones, the prompt submit and the turn end
— and one subprocess importing every `src/clacoto/<pkg>`. An extension ships the probes of its
own parts. Each failing layer probe is a `stop` naming the command and the last lines of its
stderr; the plugin probe is an in-process `look`. Standalone:
`python -m clacoto.deploy_.deploy_smoke <checkout>` — exit 1 on a `stop`.

`hooks` runs the same way — one subprocess per registered hook file (a dispatcher target runs
its checks merged as one process), a made-up event on stdin, a temp `HOME` and a temp `cwd`, 60
seconds for the whole check — but it runs the **whole registry**, not the launcher. `plugin`
already reads a plugin's `hooks.json` and asks whether the paths it names exist; `hooks` asks the
rest, which only running can answer: that every registered hook path is a file (a dispatcher
target expands through the core tables into its check files), that the file's own `HOOK` card
names the event the wiring calls it at (a hook moved to another event keeps running where its
answer means nothing), that it neither raises nor exits `1` nor prints prose where Claude Code
parses JSON, and that it answers inside its `budget_ms`. An overrun is a `look`; it becomes a
`stop` only when the fastest of five cold runs is also past twice the budget on a machine that
is not busy; a budget more than five times the measured median is also a `look`. A hook file
nothing registers is a `look`, and so is a registered file with no card — nothing times those,
they are debt. A single-file gate that stops the made-up event exited `2` and is not a finding:
it worked. Standalone:
`python -m clacoto.deploy_.deploy_hooks <checkout>` — exit 1 on a `stop`; the shape a hook is
written for is `rule/pattern_hook.md`.

## 7. `private` — traces of the private machine in a public repo

The repo is public; the machine that works on it is not. Two kinds of traces get here.
**Words the owner knows** — brands, machines, handles — come from the denylist file that
deliberately lives OUTSIDE the repo (`code_private_words`, `~/.config/clacoto/private-words.txt`,
`CLACOTO_PRIVATE_WORDS_FILE`): in the repo it would publish the very words it guards. One entry
per line: a bare line is a word, `/.../` is a regex, `#` is a comment. No file — the words part
says "skipped". The words apply to a **public** repository only: a private repo exists to hold
those names and is held by no word — the same one-gh-call publicity decision the `commits` check
uses. **Shapes anyone can recognize** run always, with or without that file, on public and
private repositories alike: a
routable IPv4 outside the RFC 5737 documentation ranges (documentation ranges and loopback are
the clean style; LAN ranges get a `look`, not a stop), an e-mail at a real domain (`example.*`,
reserved `.test`-class TLDs, GitHub `noreply` and the canonical public examples are quiet;
`a@2x.jpg` is a file, `app@home.service` a unit, `git@github.com` ssh notation).

⚠ The words are read from every **tracked file** (`git ls-files`; a folder without git falls back
to the selected files), not only the departing lines: a name usually arrived earlier and sits in
an untouched file. The shape detectors read the departing files (or the whole tree under
`--whole`); the layer's own fixture addresses answer for themselves in
`code_private_allow.txt` next to the tool.

## 8. `commits` — the commits that leave for the upstream

The selection here is **commits, not files**: everything in `origin/<branch>..HEAD` is judged
whole, and `--whole` does not widen it. No upstream (a fresh branch nobody pushed, a detached
HEAD) — the check is skipped with a note. What is judged, per commit:

* **Author and committer e-mail.** On a **public** repository only a GitHub noreply address
  (`*@users.noreply.github.com`) is allowed — anything else is a `stop`. Public is decided by
  `gh repo view --json visibility` when the remote is github.com and `gh` is available;
  otherwise the explicit marker the `private` check already lives by: the owner's denylist file
  exists because the repo is public. A gh that cannot answer falls back to the marker too. The
  visibility answer is taken **once per run** — the only network this check may touch is that
  one optional gh call. On **any** repository an address matched by the private words file is a
  `stop`.
* **Message shape — `look`:** an English subject (no Cyrillic), at most 72 characters, a blank
  line between the subject and the body.
* **A required trailer.** `CLACOTO_COMMIT_TRAILER` (e.g. `Co-Authored-By:`) names a trailer every
  departing commit must carry; a commit without it is a `stop`. Unset by default — no check, the
  layer invents no obligations for a foreign project.

## 9. `test_removed` — a test that disappears must be named in a commit

The check compares the test functions (`def test_*`, class methods named `Class::test`) of the
base with those of the head over the test files the diff touches, by git content — parsed with
`ast`, not imported. A test name that stood in the base and stands in no test file of the head
any more is a `stop`; a move to another file or folder is no removal, while a rename is still a
removal. A commit of the range allows it with a line `Removes test: <name>[, <name>...]`; for a
deleted file `Removes test: all of <path>` covers it. There is no other way out, no setting and
no allowance count. A touched test file that does not parse is a `stop` of its own, saying so;
the check never guesses past a file it cannot read. No test file touched — no finding and no
walk. The finding names the file, the test and the ready line to paste. The module is
`deploy_test_removed`; its commit messages are read from `base..HEAD`, so the landing runs the
same check from its clean detached worktree.

## 10. How to run it
```bash
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck .            # all checks, diff against the base branch
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck --only lint,debt,docs,env .   # a subset
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck --base master .               # compare with a ref
    PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck --full .                      # nothing truncated
```
Exit code 0 with no stops means the deploy is not held, 1 means stops, and 2 means the ref named
with `--base` does not exist. The deploy gate runs the same module
(`tool/claude_hook_gate_deploy.md`).

The outcome of a whole run is kept for the commit (`deploy_verdict`, `~/.cache/clacoto/deploy-gate`): the
hook before `git push` ([`claude_hook_gate_deploy.md`](claude_hook_gate_deploy.md)) reads it and runs no
check itself. A landing keeps it too. A run with `--only`, `--skip` or `--whole`, or with uncommitted
changes of tracked files, keeps nothing and says so. A linked worktree and an empty commit share the
record: its key is the repository and the tree of `HEAD`.

## 11. Known problems

* Precheck does not run the test suite — it is seconds, not minutes; the suite is the landing's
  job (`tool/deploy_integrate.md` § 3).
* The debt rows count findings over the whole tree and compare with the base: on a young branch
  the counts move for reasons outside the change; read the delta, not the total (§ 5).
* `smoke` imports entry points in a subprocess, so a service that dies only under systemd is
  not this check's find.

## 12. Adjacent

* `reference/deploy_checks.md` — every check, its tool and its severity
* `deploy_.deploy_conflict`, `deploy_.deploy_lock`, `deploy_.deploy_plugin` — three of the
  universal checks answer for themselves: merge markers, lock drift, plugin wiring. The lock
  check follows the same selected base ref as the rest of the precheck. A git-sourced package
  may move only its version floor without a lock change — the lock records source and commit,
  not the floor; a changed source or commit still stops. A lock that moved while the export
  stayed is fine when it still exports to the same rows. The plugin half has one
  rule worth knowing before a release: on a versioned plugin, changed files under
  `hooks/`, `skills/` or `scripts/` with `version` left at the upstream value are a `look`, and
  two different versions in `plugin.json` and `pyproject.toml` are a `stop` (one semver per repo).
* `tool/deploy_integrate.md` — the loop that runs the checks as its `precheck` step
* `guide/deploy_ship.md` § 3 — the step of a release the checks hold; `tool/code_cyrillic.md`,
  `clacoto-tools/docs/tool/js_check.md` — individual checks in detail

<!-- docs_lint:synced — written by docs_lint, do not edit
page          04849ec3
deploy_conflict 423c44fe
deploy_hooks  3c1f0d03
deploy_lekalo14 134ce12c  unverified
deploy_lock   45723047
deploy_plugin 4495cf9b
deploy_precheck 4fc5b0b0
deploy_smoke  d176d2b3
deploy_test_removed ff14e6ac  unverified
deploy_verdict 61e991da  unverified
precheck_base e431ce1e  unverified
precheck_base_test 5ee9ba6c  unverified
precheck_rule_alias adacbdec  unverified
precheck_rule_alias_test ac377a3e  unverified
precheck_rule_api 0a1c7086  unverified
precheck_rule_api_test 7610c013  unverified
precheck_rule_channels a5db4235  unverified
precheck_rule_channels_test 41ca7b71  unverified
precheck_rule_collate 1fa2af7a  unverified
precheck_rule_commits eed96ad4  unverified
precheck_rule_commits_test dc49c1cf  unverified
precheck_rule_conflict 4e233c7b  unverified
precheck_rule_conflict_test dc6342b3  unverified
precheck_rule_cyrillic 998a53f2  unverified
precheck_rule_cyrillic_test f6bae60d  unverified
precheck_rule_dead 0b119ff2  unverified
precheck_rule_dead_test 807be515  unverified
precheck_rule_debt 6ca53ae5  unverified
precheck_rule_debt_test 7377538e  unverified
precheck_rule_deploy_lint 74deeb94  unverified
precheck_rule_deploy_lint_test 39058d9b  unverified
precheck_rule_docs 662c120f  unverified
precheck_rule_docs_lint a4c71e45  unverified
precheck_rule_docs_lint_test 8b57a94d  unverified
precheck_rule_docs_test 112d5bd2  unverified
precheck_rule_eco 525bfc8b  unverified
precheck_rule_env 9878b2a3  unverified
precheck_rule_env_test e7d2d343  unverified
precheck_rule_hooks f85d296c  unverified
precheck_rule_instead 000f6b37  unverified
precheck_rule_isolation 9e69f420  unverified
precheck_rule_isolation_test 81fb4cad  unverified
precheck_rule_js 7e60aa68  unverified
precheck_rule_keys 0f48cbe8  unverified
precheck_rule_keys_test 6a8df53e  unverified
precheck_rule_layers 29765938  unverified
precheck_rule_layers_test 8902a25b  unverified
precheck_rule_lekalo14 021b210b  unverified
precheck_rule_lekalo14_test d650b604  unverified
precheck_rule_lint b123dc0a  unverified
precheck_rule_lint_test 3e1694f9  unverified
precheck_rule_lock 5a3eaf04  unverified
precheck_rule_lock_test 3b929b9d  unverified
precheck_rule_memory 4f6c370d  unverified
precheck_rule_memory_test 42e227d0  unverified
precheck_rule_migrations 30be3137  unverified
precheck_rule_pages bd186edc  unverified
precheck_rule_plugin 59c91719  unverified
precheck_rule_plugin_test 791731b0  unverified
precheck_rule_private 9d85a543  unverified
precheck_rule_private_test 4bd2e0e3  unverified
precheck_rule_smoke c10b4cd2  unverified
precheck_rule_surface f72adfec  unverified
precheck_rule_surface_test 22af0259  unverified
precheck_rule_test_removed cbe990fc  unverified
precheck_rule_tools_face 284f434d  unverified
precheck_rules 1b1f39d8  unverified
-->
