# Deploy Precheck — seven checks of what leaves for prod

> `deploy_precheck` gathers seven checks from the layer and runs them over the code that
> **leaves** with the edit, not over the whole project. It is called from the gate `claude_hook_gate_deploy`
> (how gates work — `docs/claude/hook/`), but the same module is also used by hand.

## 1. Why a check when there is a suite

The suite checks behavior, and for what breaks exactly at deploy it has neither eyes nor
reason: a Cyrillic name works, the function order works, a `.js` with a typo
breaks the page silently (the suite never loads it), and a migration in a subfolder simply does not run.

## 2. What is checked

| Check | By what | Severity | Why it breaks the deploy |
|----------|-----|-----------|----------------------------|
| `cyrillic` | `code_cyrillic` + `tool_typo_cyrillic` | stop | names **and dictionary keys** in Latin letters — the rule in `code_rules.md` §1.2; a foreign key is marked `# cyrillic-key: reason` |
| `order` | `code_def_order` | stop | a public above a private |
| `js` | `js_check` | stop | a typo in the module = a dead page, the suite is silent |
| `migrations` | `mysql_migration_check_check` | by find type | `ALTER` before `CREATE`, a taken label, a new `UNIQUE` on a column with a default |
| `collate` | `mysql_collate_risks` | watch | different collations on prod and locally |
| `pages` | `page_wire_check` | watch | a template is missing, a page outside navigation |
| `instead` | `tool_instead` | watch | your own on top of a ready one |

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

⚠ `--whole` returns the full pass — for a one-off debt review, not for a deploy.

⚠ The selection goes **by files**, not by lines: a find in a file you touched
shows even if the line is old. This is a deliberate trade — checking against line
ranges would cost more than it saves.

## 5. Adjacent

- `claude/hook/` — the hooks' contract, the interruption policy and the gates themselves
- `tool_find.md` — searching by words: what does this
- `code_rules.md` — the rule "first look for a ready one" itself, §"First of all"
- `deploy_rules.md` — the deploy order
- `code_cyrillic.md`, `js_check.md` — individual checks in detail