# Deploy Precheck — twenty-eight checks of what leaves for prod

> `deploy_precheck` gathers the static checks of the layer and runs them over the code that
> **leaves** with the edit, not over the whole project. It is called from the gate `claude_hook_gate_deploy`
> (how gates work — `docs/claude/hook/`), but the same module is also used by hand.
> Half of the checks are the layer's house rules and are asked of a Clacoto repository only —
> § 2.1 is the split and the knob that switches it.

## 1. Why a check when there is a suite

The suite checks behavior, and for what breaks exactly at deploy it has neither eyes nor
reason: a Cyrillic name works, the function order works, a `.js` with a typo
breaks the page silently (the suite never loads it), and a migration in a subfolder simply does not run.

## 2. What is checked

| Check | By what | Severity | Why it breaks the deploy |
|----------|-----|-----------|----------------------------|
| `cyrillic` | `code_cyrillic` + `tool_typo_cyrillic` | stop | names **and dictionary keys** in Latin letters — the rule in `code_rules.md` §1.2; a foreign key is marked `# cyrillic-key: reason` |
| `lint` | `code_lint` | stop/look | the tool pattern: order, names, docstrings, Search lines (`tool_pattern.md`) |
| `debt` | `code_lint` (`--full` counts) | stop (a rule grew) / note (no base) | the debt ratchet: a rule whose whole-tree count grew since the base holds the deploy; paying debt down never holds (`tool_pattern.md`) |
| `env` | `config_env` | stop (no registry page — a note) | the env registry docs page drifted from `config_.config_env` — the table lies about a variable |
| `alias` | `clacoto_alias` | stop (no registry page — a note) | an alias site without a registry row, a row whose place is gone, the alias page drifted, a row past its `remove_after` |
| `docs` | `docs_blocks` | stop (no registered blocks — a note) | a generated docs block drifted from its renderer — the block lies about the code it describes |
| `isolation` | `tests_isolation_adopt` | stop (no pytest suite — a note) | the suite conftest dropped the shared isolation or adopted it inside a `try:`/`if:` branch — exactly on the machine without the base such a suite runs on the real home; the rule — `testing_rules.md` §5.2 |
| `api` | the `clacoto_api.py` declarations vs the base branch | stop (no module / no base copy — a note) | the frozen public names list changed without an API level bump, or the level went down — an extension's compatibility contract must not move silently (`ecosystem.md` §4) |
| `lock` | `deploy_lock` | stop (no lock adopted — a note) | a dependency declaration moved while `uv.lock` stayed, or the lock moved while the committed export `requirements-pinned.txt` did not — the installer gets another dependency graph than the developer |
| `layers` | `code_deps` | stop/look | a tool reaching into the core — the core/tools boundary; a production reach is `stop` always (the universal side stays free of core reaches), a test reach stays `look` |
| `eco` | `code_eco` | stop/look | the base naming a graduated extension — the reverse rule (`ecosystem.md` §1.1, rule 6); `look` is a known site, `stop` is a new name on a touched line |
| `channels` | `code_channel` | stop/look | rule 9 on literals — a path or port of another owner hard-coded in code (the ledger `config_channel`: base rows, env defaults, a repo's `.clacoto/env.json`, installed plugins), an env read no registry declares in the shell/web the lint does not parse; `look` is existing debt, `stop` is a new line (`ecosystem.md` §3.6) |
| `tools_face` | `clacoto_tools.api` | stop/look | a production core import of a universal name/module absent from the frozen tools face, or a face entry removed without a major bump; a test import is `look` |
| `js` | `js_check` | stop | a typo in the module = a dead page, the suite is silent |
| `migrations` | `mysql_migration_check_check` | by find type | `ALTER` before `CREATE`, a taken label, a new `UNIQUE` on a column with a default |
| `collate` | `mysql_collate_risks` | watch | different collations on prod and locally |
| `pages` | `page_wire_check` | watch | a template is missing, a page outside navigation |
| `dead` | `code_dead` | watch | a name the change left without callers |
| `instead` | `tool_instead` | watch | your own on top of a ready one |
| `keys` | dict-registry parsing | watch | a key vanished from a registry — a set value reverts to the default |
| `smoke` | `deploy_smoke` | stop | a live entry point broken — the suite imports modules one by one and never sees the call site |
| `conflict` | `deploy_conflict` | stop | a file still carrying both sides of a conflict (`<<<<<<<` with `>>>>>>>`), or a path the index still holds unmerged: half a merge deploys as a broken artifact, and git lets you commit it |
| `hooks` | `deploy_hooks` | stop (an unregistered file, a missing card — watch) | the hook wiring run: a registered hook that is gone, a card naming another event than the wiring, a hook that dies or overruns on the event it is handed |
| `private` | `code_private` | stop (internal addresses — watch) | traces of the private machine in a public repo: denylist words, routable IPv4, an e-mail at a real domain |
| `commits` | `git log` + `code_private` | stop (message shape — watch) | the commits ahead of the upstream: a non-noreply author on a public repo, a denylisted address, message shape, a required trailer |
| `plugin` | `deploy_plugin` | stop (wiring is a guess — look) | a hooks.json entry points at a file that does not exist, a skill without frontmatter — the plugin loads with a hole in it |

⚠ `private` differs from the rest: the **denylist file is not in the repo** — it would
defeat its own purpose. It lives in `~/.config/clacoto/private-words.txt`
(`CLACOTO_PRIVATE_WORDS_FILE`): one entry per line, a bare line is a word, `/.../` is a
regex, `#` is a comment. No file — the words part says "skipped", and the **shape**
detectors run anyway: they need no config (a routable IPv4 outside the RFC 5737
documentation ranges, an e-mail at a real domain; `example.com/.net/.org`, GitHub
`noreply` and the usual public examples are quiet). The words are judged over every
**tracked file** (`git ls-files`), not only the departing lines; a folder without git
falls back to the selected files. For a full shape sweep of the repo rather than the
departing files: `--whole --only private`.

### 2.1 ⚠⚠ Two scopes: what any repository owes, and what only a Clacoto one does

The checks are split in half by **whose rule they hold**, and the split is decided once, by
`project_.project.project_is_clacoto(root)`:

| Scope | Checks | Asked of |
|-------|--------|----------|
| universal | `conflict`, `private`, `commits`, `js`, `migrations`, `collate`, `lock`, `plugin`, `pages`, `smoke`, `dead`, `keys` | every repository: a secret leaving, an identity on a public repo, a half-merged file, a module that does not parse, a migration that will not run — none of it is Clacoto's business to define, it is the repository hurting itself |
| conventions | `cyrillic`, `lint`, `debt`, `env`, `alias`, `docs`, `isolation`, `api`, `layers`, `eco`, `channels`, `surface`, `tools_face`, `instead`, `hooks`, `memory` | a repository **of the ecosystem** only: the layer's own checkout, or one with tools on the layer, the layer vendored, or `clacoto` among its dependencies |

A standalone project — its own `pyproject.toml`, the layer named nowhere — is not forced to
adopt the base isolation plugin, name its folders by the tool pattern, or keep the env and alias
registries in step: it never asked for the layer, and a gate that holds such a push is a gate
that gets bypassed. On a skipped run the report carries one line, `conventions: not a Clacoto
project — conventions skipped`, so the absent sections read as a decision rather than as a
broken set.

The repository answers for itself through its machine-local profile, `.clacoto/dsh.json`:

```json
{"clacoto_conventions": false}      // or true: the signs are overruled either way
```

⚠ A key that is not a boolean is not an answer — a typo (`"false"` as a string) never silently
switches the checks off; the structural signs decide. An explicit `--only isolation` outranks the
predicate too: naming a check is asking a question, not requesting a scope.

## 3. ⚠⚠ Two severities, and the difference is material

`stop` holds the deploy; `watch` prints but does not hold. Guesses are obliged to be
`watch`: `collate` searches by pattern, `pages` cannot know a page is hidden
deliberately, `instead` returns candidates. A suite that fires on guesses gets switched
off wholesale — and real finds leave together with the guesses.

⚠ For migrations the severity depends on the find type: `alter-before-create`, `shared-label`,
`re-runs-on-start`, `merged-statements` — "stop" (the migration will not run or will run the wrong
one); `unguarded`, `no-stage-markers`, `non-latin-in-query` — "watch" (cosmetics).

⚠⚠ **`merged-statements` — about the file applying differently than it is written.**
yoyo does not split a migration into statements itself but via `sqlparse.split()`, and on nested
calls with backslashes it loses the boundary: a file of eight statements went into the database
as **two**, MySQL answered `1064 … near 'UPDATE …'`, the migration broke off, and the application
fell at start together with it — the prod deploy rolled back by slot.

Neither eyes nor a rehearsal see this: eyes — because the semicolons are in place,
a rehearsal — because it runs the file with the **`mysql` client**, which has its own parser, and it
accepts the same thing silently. The check compares the statement count of `sqlparse` with the
semicolon tally and complains **only when it is smaller**: "more" is legal
(`sqlparse` splits finer), "less" — always a glue. Over 295 live files of two
projects "less" was never met. The device — `mysql_migration_split_merged`.

## 4. ⚠⚠ What is checked is what leaves, not the whole project

The most important setting, and it is measured. A full pass over a live project gave **642**
holding finds: the whole accumulated debt at once, including the frozen initial schema.
A suite that on day one demands fixing 642 places does not get launched on day two.

The same project, selecting what leaves (`git diff` against the base branch plus the working
tree): **7** finds, all in files touched by this edit.

The base branch defaults to the repository's default branch; `--base <ref>` compares against the
merge-base with another ref and names it in the summary line (`N stops vs <ref> @ <sha>`).

⚠ `--whole` returns the full pass — for a one-off debt review, not for a deploy.

⚠ The selection goes **by files**, not by lines: a find in a file you touched
shows even if the line is old. This is a deliberate trade — checking against line
ranges would cost more than it saves.

**The debt ratchet (`debt`).** The departing selection keeps a deploy from demanding the whole
642-place debt at once — but it also lets the debt grow unseen, because an old file's new violation
can ride in as `look`, and an untracked new file is outside the diff entirely. The `debt` check is
the complement: it counts every rule's `--full` findings over the **whole** tree under check and
compares them with the counts on the base (`origin/master`). A rule whose count **grew** stops the
deploy, naming the rule, the before → after counts and the new offenders; a rule that shrank or held
passes — paying debt down is optional, adding it is not. The base counts are cached by tree hash
(`~/.cache/clacoto/lint_debt/`), so linting the base revision runs only when the base moves; with no
visible base the check is a silent note, never a hold. Each run records its per-rule counts as a
`lint.debt` journal event, which the stats report's Clacoto "Lint debt" table reads (rule × repo,
latest count, change vs the previous interval).

**The severity switch.** The ratchet holds growth; it does not turn old debt into a wall. That is a
separate, deliberate flip: `CODE_LINT_STOP_ALWAYS` in `code_lint.py` names the rules that stop in
**every** file, touched or not. It names `CODE_LINT_SEARCH` since 18.12 (the repos paid their
missing-`Search:`-line debt): every missing line stops the deploy, not just the ones in changed files
(`tool_pattern.md`).

## 5. The two live checks: `smoke` and `hooks`

The other checks parse files; `smoke` **runs** the layer's entry points the way outside callers
run them — in a subprocess, with a clean environment, from a temp dir, inside a 120-second budget (one probe at most 45 s).
It applies when the pushed repository IS the layer itself (structural signs: `src/clacoto/cct.py`
and `hooks/claude_hook`) or any Claude Code plugin repo (`.claude-plugin/plugin.json`); elsewhere
it is skipped with a note, like every check that finds nothing to look at. A plugin repo runs the
`plugin_installed` probe only: the copy installed under the Claude home must not be a stale commit
of the repo — dsh-board once ran from a plugin copy a day behind, and nothing ever compared the two.

The probes: `bin/cct` in a synthetic new-layout project (the project tool must be found and
listed), `bin/cct` in a synthetic old-layout project (the `tools/dev/project_` stub must be
reached — the entry point once asked for a package that does not exist there), `bin/cct` with no
project around, `bin/cct` in a synthetic pip project (its `.venv/bin/cct` stub must be exec'd,
args and cwd through), the same pip project nested under a checkout with the submodule layout
(the walk must stop at the nearest `.clacoto/`, not climb to the outer project),
`hooks/hook.sh` for a PreToolUse Bash and Write event, and one subprocess importing every
`src/clacoto/<pkg>`. Each failing probe is one `stop` finding with the command and the last
lines of its stderr. (The session-table probe graduated with the session machinery — the
session extension plugin ships its own panel smoke probe.)

Run it standalone: `python -m clacoto.deploy_.deploy_smoke <checkout>` — exit 1 on a `stop`.

`hooks` runs the same way — one subprocess per hook, a made-up event on stdin, a temp `HOME` and
a temp `cwd`, the same 60-second promise — but it runs the **whole registry**, not the launcher.
`plugin` already reads a plugin's `hooks.json` and asks whether the paths it names exist; `hooks`
asks the rest, which only running can answer: that every registered hook is a file, that the file's
own `HOOK` card names the event the wiring calls it at (a hook moved to another event keeps running
where its answer means nothing), that it neither raises nor exits `1` nor prints prose where Claude
Code parses JSON, and that it answers inside its `budget_ms`. A hook file nothing registers is a
`watch`, and so is a registered file with no card — nothing times those, they are debt. A gate that
stops the made-up event exited `2` and is not a finding: it worked. Run it standalone:
`python -m clacoto.deploy_.deploy_hooks <checkout>` — exit 1 on a `stop`; the shape a hook is
written for is `hook_pattern.md`.

## 6. `private` — traces of the private machine in a public repo

The repo is public; the machine that works on it is not. Two kinds of traces get
here. **Words the owner knows** — brands, machines, handles — come from the
denylist file that deliberately lives OUTSIDE the repo (`~/.config/clacoto/private-words.txt`,
`CLACOTO_PRIVATE_WORDS_FILE`): a file naming the secrets cannot live where they
hide from the world. **Shapes anyone can recognize** run always, with or without
that file: a routable IPv4 outside the RFC 5737 documentation ranges (documentation
ranges and loopback are the clean style; LAN ranges get a watch, not a stop), an
e-mail at a real domain (`example.*`, reserved `.test`-class TLDs, GitHub `noreply`
and the canonical public examples are quiet; `a@2x.jpg` is a file, `app@home.service`
a unit, `git@github.com` ssh notation).

⚠ The words are read from every **tracked file**, not only the departing lines: a
name usually arrived earlier and sits in an untouched file. The shape detectors read
the departing files (or the whole tree under `--whole --only private`); the layer's
own fixture addresses answer for themselves in `code_private_allow.txt` next to the
tool.

## 7. `commits` — the commits that leave for the upstream

The selection here is **commits, not files**: everything in `origin/<branch>..HEAD`
is judged whole, and `--whole` does not widen it. No upstream (a fresh branch nobody
pushed, a detached HEAD) — the check is skipped with a note.

What is judged, per commit:

- **Author and committer e-mail.** On a **public** repository only a GitHub noreply
  address (`*@users.noreply.github.com`) is allowed — anything else is a `stop`.
  Public is decided by `gh repo view --json visibility` when the remote is
  github.com and `gh` is available; otherwise the explicit marker the `private`
  check already lives by: the owner's denylist file exists because the repo is
  public. A gh that cannot answer falls back to the marker too. The visibility
  answer is taken **once per run** — the only network this check may touch is that
  one optional gh call. On **any** repository an address matched by the private
  words file (`code_private_words`, `~/.config/clacoto/private-words.txt`, may be
  absent) is a `stop`.
- **Message shape — `watch`:** an English subject (no Cyrillic), a subject of at
  most 72 characters, a blank line between the subject and the body.
- **A required trailer.** `CLACOTO_COMMIT_TRAILER` (e.g. `Co-Authored-By:`) names a
  trailer every departing commit must carry; a commit without it is a `stop`.
  Unset by default — no check, the layer invents no obligations for a foreign project.

## 8. Adjacent

- `claude/hook/` — the hooks' contract, the interruption policy and the gates themselves
- `tool_find.md` — searching by words: what does this
- `code_rules.md` — the rule "first look for a ready one" itself, §"First of all"
- `deploy_rules.md` — the deploy order
- `code_cyrillic.md`, `js_check.md` — individual checks in detail