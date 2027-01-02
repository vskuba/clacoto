# Tool Stats Sections — what each report page shows and which collector feeds it

> The report model is one collection over a window into per-day buckets per section. This page is
> the section map: what each page answers, which widgets it carries and which module owns the
> collection. The engine, the cache and the CLI are in [tool_report.md](tool_report.md).

Search: overview health tiles, tools report page, search report page, recipes report section, hooks and deploy report pages, time and tests report pages, lint report page, retro report section

## 1. Purpose and commands — overview

```bash
cct stats 7d
cct stats 7d --json
```

Verdict, health tiles, flags, the daily load and projects. One key KPI per section is folded into
a tile, so a red section is visible without opening it. The flags name the page to open. The
Overview is base-owned data; it has no collector module of its own.

Every tile and widget states a value and its change against the previous interval; there is no
target threshold and no install override, and no status is computed from one. The flags report
facts only: a failed run or landing, a killed process, a missed upkeep run,
days without a full run and a test suite 1.5 times slower than before. The Overview opens on 7d
while the history is younger than `TOOL_STATS_SHORT_HISTORY_DAYS` (60), because a 30d pick has no
previous window to compare.

## 2. Tools

What runs, what fails, what is new or changed. Widgets: tool runs per day, failing tools, failed
runs by tool, new and updated tools, use bands, the all-tools table and core hooks.
`tool_stats_changes` supplies window provenance (`added`, `commits`, `last`, `git`, `cids`) and
lifetime dates. A JSON ledger (`~/.cache/clacoto/stats-tool-dates.json`, `TOOL_STATS_CHANGES_LEDGER`)
keeps `{hash, born, changed, notes, rule}` by address: the code AST ignores docstrings, comments, positions and imports, a module file is judged by itself (only a real package without a same-named module file hashes its non-test `.py` files), a text-only change counts unless the commit
touches more than ten tools whose code did not change (docs, comments, imports or strings together), notes keep the creating commit only for new tools, an older rule keeps the earlier born, and a moved address inherits its vanished row. Meta carries `changed: {kind, at}`; unknown dates stay null on the first run, later new addresses fall
back to now, and history (a full checkout matched by `pyproject.toml` package name, core checkout's siblings included, never shallow)
fills first meetings and changed hashes; a both-null row is retried at most once a day, without git the first run is the fallback. `tool_stats_tokens` counts transcript tokens per day, session and project and the hook overhead, reading only the four `message.usage` numbers per assistant row
(deduplicated by `message.id`), never prompt or answer text. Its cache is
`~/.cache/clacoto/stats-tokens.json`, keyed by device/inode/mtime/size; the outcome classifier
caches at `~/.cache/clacoto/stats-outcomes.json` with the same key.

Every tool has one origin. `Project`: the file lies in `.clacoto/tools` of a registered project.
`Universal`: the layer and `clacoto-tools`. `Plugin`: an installed plugin. `Package`: a package of
the ecosystem that is neither, today `lekalo14` and its analyzer. A run nobody owns (a module of any
other installed package, a tool that no longer exists) is not a tool and is left out of the counts.

The failing-tool rule is one shared table (`TOOL_STATS_TOOL_FAIL_RULES`): a tool with fewer than
20 runs never turns red however loud its rate; Watch starts at 20 runs, 3 fails or 40% fails; red
starts at 20 runs, 20% fails or a 2× failure rise against the previous window. The origin labels
are `Universal`, `Project` and `Extension` (`TOOL_STATS_ORIGIN_LABELS`). A relative delta below 5
units, below 1% of the current value, or at/over 1000% reads `n/a`; a zero baseline with a
positive value reads `new` (`TOOL_STATS_DELTA_MIN_BASE`, `_MIN_SHARE`, `_MAX_PCT`).

## 3. Search

How searches end and what was learned. Widgets: misses, zero-hit and weak searches, the tool used
after search, solved without a tool, memory answered, search volume, the outcome pipeline, outcome
share, unmet needs, the memory store facts, memory events per day, the learned-outcome list and
the raw search log.

A search row carries `offered`: up to three tools the agent was shown, each with its percent. The
percents come from the show record (`find.show`) of the same words within one minute; an older search
without such a record keeps an empty list.

The learned-outcome rows come from `tool_stats_memory`: trusted records machine-wide with reads,
the exact/similar/draft split and the `redundant` mark. A filtered read writes nothing; the
machine-wide refresh removes gone Do-tool records first, one info event each, then lists the rest;
`Fix` and `Forget` write to the record's project store; event counts come from the unified journal.

The memory widget rides in the `search` section; the base hands the model out (report schema
version 43) and the plugin layout draws it. Rows are a snapshot of trusted records, not a day
flow. `tool_stats_memory_collect` walks `tool_usage_memory_records` of each store (search cwds
and collection root, plus the main checkout, the layer checkout and extensions, each resolved by
`tool_recipe_store_root_of` so worktrees share one store); a project without `.clacoto/`
contributes nothing. The refresh forgets gone Do-tool records before rows, one info event each.

Reads are counted by `_mark_read` in `tool_find_memory_read` (`reads`, `reads_exact`,
`reads_similar`, `reads_draft`, `last_read`); a `--probe` search counts nothing. Fix calls
`clacoto_report_memory_edit` -> `tool_usage_memory_edit` (linted with `outcome_lint`; id and local
state stay); Forget calls `clacoto_report_memory_forget` -> `tool_usage_memory_forget`. The row's
`root` selects the record's own store; the `/action/memory` route is checked by Origin + token.
`redundant` comes from `local/`, not a catalog walk; unconfirmed drafts stay CLI-side.

`memory_answered` counts only trusted and similar memory answers; drafts do not count. The Search
section's tiles read the same base model the page reads, and the `#search_memory` anchor is a
browser-level alias: the DOM carries `data-kpi` and `data-value`, the JSON model carries `value`.
The merged list rides `tool_find_memory_rank`; the project body is `ToolFindProject.show`.

The search log has two columns. The left is the search line; the right is the outcome: a found tool
ran -> `✓ <tool>` green (the only verified outcome); a different Clacoto tool ran within
`TOOL_FIND_OUTCOME_OTHER_MIN` (5 min) and its namespace matches the found tool or one of the top three
hits -> `↪ <tool>?` grey (inferred, never green); a different tool outside that test -> `?` grey
(`unclear`); no tool -> `own code`, `shell`, `web`, `subagent`, `answer only` or `—`. The namespace
is the tool key's prefix before the first dot (`whatsapp_.send` -> `whatsapp_`); a zero-result search
has no affinity, so a later run is `unclear`. A collapsed row shows the most frequent outcome with
the full breakdown in its tooltip. The row is `[count, used, other, unclear, own_code, shell, web,
subagent, answer, nothing, last_t]`; the client's `mergeLog` sums counts and keeps the newest
timestamp. A ranking miss keeps its day (`ranking_misses` per day; item meta carries `day` and
`last_day`); `_mark_read` splits `reads` into `reads_by_day`, shipped beside the lifetime totals.

`find.show` carries `cache: hit|miss` and `memory: trusted|similar|draft|none`. A chain cache counts
as a hit only when all its steps hit; its memory is the strongest step read (`similar` outranks
`draft`). The section reports exact-intent and similar-wording memory hit rates, plus the
result-cache hit rate, from the merged show stream (legacy `recipes.jsonl` and the unified journal,
duplicate rows collapsed on time, session and query); a zero denominator displays as a dash, and
the rates appear in a small `memory_kpis` list next to the search funnel.

## 4. Recipes

The chains that really happen. The collector `tool_stats_recipes` reads three sources: chains the
search assembled (find show rows with two or more steps), chains actually executed (usage journal
runs in one session within the gap, cut at a new find), and saved recipes plus candidates
(executed sequences seen the threshold times that the search does not assemble). A candidate has
a stable id; [Save] calls `tool_recipe_save --candidate <id>`, [Not needed] writes the forget mark.
A candidate that needs manual refs and ran on `loop.create_chain_days` days carries the
`chain_decision` flag (runs by day in `by_day`): a `create` decision, listed as executed.
Every save also writes a `recipe.saved` journal event, bucketed by `saved` on the event's day.
Widgets: chain runs, repeated-not-saved candidates, saved recipes, assembled chains,
run-as-assembled, the candidates table, chains per day and executed chains.

The collector uses `TOOL_STATS_RECIPE_CHAIN_GAP_MIN` (10 minutes), `TOOL_STATS_RECIPE_CANDIDATE_MIN`
(3 executions), `TOOL_STATS_RECIPE_SEARCHES_CAP` (5 search rows per candidate), a nested parent after
30 s, a saved recipe with 2+ steps, and a scheduled recipe shown for 5 days. The empty list names the
three sources; a candidate that has not run enough is not shown.

## 5. Time

Where the time of Claude Code sessions goes. The collector `tool_stats_time` reads the transcripts and
turns gaps and tool calls into a fixed category set: model, human, tests, land, poll, subagent, and the rest
of the palette, bucketed seconds per day, hour of day, project and operation. Widgets: counted hours,
pauses, blocked on subagents, human wait, landing and integrate, the where-the-time-goes ranking (`hbars`),
time across the window, when the top cut happens and the longest operations. The category order and labels
are `TOOL_STATS_TIME_ORDER` and `TOOL_STATS_TIME_CATEGORIES` (full order: `model`, `human`, `tests`, `land`,
`subagent`, `poll`, `build`, `files`, `web`, `vcs`, `tools`, `shell`, `other`); the tail rides the
categorical ramp `cat7`…`cat13` so no two donut slices share a colour.

A wait gap is capped at `TOOL_STATS_TIME_WAIT_CAP` (1800 s) and a model gap at
`TOOL_STATS_TIME_MODEL_CAP` (3600 s); a longer model gap is a hole in a resumed session, not
thinking. The cache is `~/.cache/clacoto/stats-time.json` (version 13, `TOOL_STATS_TIME_CACHE_V`);
the op table keeps `TOOL_STATS_TIME_OPS_PER_SESSION` (8) operations per session and
`TOOL_STATS_TIME_OPS_PER_DAY` (10) longest operations per day, and the normalized command heads
keep 20 per session day and category. Background loops are counted when the watcher covers at
least 6 hours and 70% of the session; they move to `loops_map` and leave the lead metrics.
`heads` is the per-day top-five `<category>|<normalised head>` map; the classifier rules are
`TOOL_STATS_TIME_RULES`. Each time tile states its value and its change against the previous
interval; no target threshold is attached to poll, subagent, human wait, landing or the other
categories.

Tests that ran inside another call are tests: `tool_stats_time_suites` reads the intervals of every suite of a
session from the `tests.run` rows of the journal, and the part of a landing, a wait or a script that a suite
covered moves to `tests`. The record keeps the stretches of its calls (`spans`, from
`TOOL_STATS_TIME_SPAN_MIN`, 2 s); `TOOL_STATS_TIME_OWN` names the categories nothing is taken from: tests,
model and human. The sum of the categories does not change.

The categories and the day chart are generated from `TOOL_STATS_TIME_RULES`; `TOOL_STATS_TIME_SERIES` and
`TOOL_STATS_TIME_CATS` name the series and categories, and a rule change raises `TOOL_STATS_TIME_CACHE_V`. A
session is a background loop when it counted at least 6 hours and 70% of that was `poll`. Buckets are
`hr_<category>`, `hr_total`, `hr_active`, `hr_wait`, `hr_loop` and `loops`; `tool_durs` carries the measured
land and tests op seconds. Parallel tool_use blocks split the gap evenly; a background task
(`run_in_background`, `toy-board wait`, a subagent) is credited only for the stretch the session blocked on
it, via `tool_result` or a `<task-notification>` row naming its `tool-use-id`, and a bare waiter in the
background is `subagent`, not `poll`; a subagent's own rows (`isSidechain`) are skipped. A human wait counts
up to the wait cap per gap and the rest lands in `hr_wait`; `hr_total` is the time the session spent.
`AskUserQuestion` is a human wait by its tool name; `job_output` and `job_kill` are classified by their
argument head. The widget kinds are `verdict`, `kpi`, `flags`, `hbars`, `timeseries`, `table` and `heatmap`; a
24 h window reads the `profile` hour map (`'00'`…`'23'`) and labels ticks `HH:00` or `HH:MM`.

## 6. Retro

The tool-gap view. The centre is one ranked list of candidates to create or improve tools: the
render of one `tool_usage_decisions` report in its full contract (`light=False`, so the page carries
`nearest`, `suggest` and the task text an accept copies), the same engine as `cct usage --decisions`.
The section owns no second candidate engine. It also carries the day counters (misses, weak
searches, own code, denies, records, sink minutes) and the secondary blocks (hook friction, time
sinks, suggestions). Candidate rows carry the decision ids, so a pass and the rolling-hour pass settle
the same metadata. Every decision carries `project_names` (the projects its evidence came from,
beside the `projects` count); a settled decision carries `settled` and `settled_t`; a per-project
scope keeps only the rows whose `project_names` name it, re-deriving the counts. `tool_stats_retro`
owns the section; the feeds are the weak clusters, the crashes, the inventory, the retro-store
signals and the search-memory proposals.

## 7. Tests

The suite's own health over time. `tool_stats_tests` reads the `tests.run`/`tests.memory`
events the isolation plugin writes per pytest session, plus a backfill from `deploy_integrate`
test steps up to the first live event. Widgets: runs per day, fast runs, full-suite duration,
slowest tests, failing runs, test count over time, suite memory peak, worker peak, the memory
cap line, module coverage and slot wait. The fast marker is a subset of runs, never a fourth
trigger; a partial run never lowers the full-suite memory trend.

`tool_stats_tests_callers_collect` answers who runs the tests: `by_caller` of a day and repository holds, for every session, card and the landing, the runs, the runs that did not pass, the
seconds, the highest memory of one run, and the counts of tests and pytest workers of that largest run, reading every event, cards too, while the other numbers of the section leave them out.
`tool_stats_tests_remarkable_collect` lists runs one by one: the latest that did not pass and the largest ones, each with its counts, memory, workers and the names of its failed tests. A run that did not pass also carries `fixed_t`: the time of the first later green run of the whole suite of the same project, or `None`. A run recorded under a monorepo root stands under the one plugin its failing ids or its cwd name, so that plugin's green runs fix it.

`tool_stats_tests_heavy_collect` keeps one observation per heavy test per run in `items['heavy']` — the `heavy` and `heavy_below` entries of new runs, and, for runs written before `heavy` existed, the `slowest` entries over the slow limit with no memory figure — plus `items['heavy_limits']`, the `tests.slow_seconds` and `tests.memory_mib` settings the page judges the medians of the last five runs against.

The section reports values and their change against the previous interval; no target threshold is
attached to suite duration, memory, coverage, slowing or slot wait; the flags report only the failed
full suites, the slowdown and coverage. Coverage is counted from the repo's own `.py` tree and rides
`tests.coverage`; `tool_durs.partial` and `tool_durs.fast` separate partial and fast runs. The
`deploy_tests` trigger counts as a full run of its own repo under its own name (never folded into
`manual`), and a coverage snapshot whose label is not in the project registry still lands under the
repo its cwd resolves to. The fast marker was born on `TOOL_STATS_FAST_BORN` (2026-12-18); a window
wholly before it reads `—`, not a bare 0. Slot wait was born on `TOOL_STATS_SLOT_WAIT_BORN`
(2026-12-19); a window without a waited run reads its honest zero.

## 8. Code lint

The lint debt slice. `tool_stats_lint` reads the `lint.debt` event the deploy precheck writes per
run. A rule's debt is a snapshot, not a flow: each day and repo bucket keeps the latest count per
rule and its timestamp; the table reads the latest value and its delta against the previous
interval, and each bucket also carries the total debt for the trend. A repo not linted on a day
still stands with its last whole measurement; `last_seen_of` names the last lint seen, and
`series_by` over `lint_debt_total` splits the carried debt by repo. The legend's window sums are
labelled by `sum_note` (debt summed over days, not the current debt); the payoff line uses
`delta_from_first`. The section reports values and their change against the previous interval;
no target threshold is attached to debt change or fresh repos.

## 9. Hooks

The hook events from the unified journal: denies, conversions to search, followed decisions, hook friction, budget overruns, the release valve and slow events. A hook that cannot compute still releases the turn; its failure is a visible event, not a missing row. A deny is converted when a search (`find.show`) follows it in the same session within `TOOL_STATS_HOOK_WINDOW_MIN` (10) minutes and the same action then passes: an explicit `allow` of the same hook on the same key, or a successful run (`rc=0`) of a tool the search surfaced, within 10 minutes of the search.
A silent hook pass writes no `gate.decision`, so the successful-run branch is what makes a find-first conversion observable — except the second try of a `cancel_once` hook, journaled as a `second_try` verdict (the `Second try passes` KPI is `second_try` over `cancel_once`). Each hook row carries `[deny, ask, cancel_once, allow, valve, searched, converted, followed, second_try]`; `dur_from` names the event durations for the median/p95 chart; a hook with no declared follow shows silence, never a 0% score.
"Valve right after deny" flags an `allow` released by a valve within 10 minutes of a deny of the same hook in the same session. The section reports values and their change against the previous interval; no target threshold is attached to followed denies, valve after deny or hook over budget.
Each `data[<day>][<project>]` cell also carries `hook_last`: `{<hook>: {"slow": <epoch seconds>, "not_followed": <epoch seconds>}}`. Each of the two times is present only when it happened on that day in that project, and `hook_last` itself is absent when empty.
`slow` is the newest check run of that hook above the `budget_ms` the model publishes for the check (`items.checks[<hook>].budget_ms`, read as the page's `meta.checks`), strictly `ms > budget_ms`; a hook without a budget has no `slow`. `not_followed` is the newest deny of that hook that the follow rule above did not count as followed — the same rule that fills the per-hook row, never a second one.
Hook names are the keys of `tool_durs` for `slow` and the keys of `hooks` for `not_followed` in the same cell. Aggregating days or projects keeps the newest time per field and never sums the times.
The hooks section reads the unified journal live and has no parsed-day cache of its own; the whole-model cache in `stats.json` is gated by `TOOL_STATS_MODEL_VERSION`, so an old cached model is rebuilt on the next collection.

`tool_stats_lekalo14` fills the section `lekalo14` from the `lekalo14.check` events (`deploy_lekalo14`):
runs, failed runs, errors and seconds of a day are sums, the size of a description is the last run's;
`items.runs` holds the newest 500, `items.roots` the folder of each repository.
`by_rule` counts faults by a short name: what differs from one fault to the next (names, hashes, paths) is
left out, so equal faults add up, and a failed run without a list of faults is a row of its own. The sum of
`by_rule` is `errors`.

## 10. Events

What happened to the machine and the project in the interval, in one place. `event_machine_sync`
reads the system journal with `journalctl` — the kernel with `-k` and `--grep` for the `oom-kill:` reports
and the disk trouble lines, the user journal filtered by the systemd message ids of "unit failed" and
"restart scheduled" (named constants, never the English `MESSAGE` text) and by `USER_UNIT` in the installed
units — and writes each new fact into the unified journal once (`machine.oom`, `machine.service`,
`machine.disk`), with its own time and a deterministic `key`. Only then does it store the cursor (the end
of the read interval, `now`), in `~/.cache/clacoto/stats-machine.json`; a build killed between the write
and the cursor loses nothing, and a second read writes no duplicate. The first read looks back 10 days;
later reads start at the cursor. No `journalctl`, no user bus — silently nothing. The sync runs only on
the machine-wide refresh (`record_coverage`); a filtered read is a pure read.

`event_page` reads the journal alone: `event.note`, `tests.home_write`, `deploy.release`, `setting.set`
and the `machine.*` rows, which name a process, never a command line (it may hold secrets). A note
declares its area, level, title, optional detail and project through `event_note`; other add-ons,
services and scripts reach the same function from Python, the terminal or the HTTP door.

Buckets count events by area (Tests, Memory, Disk, Services, Releases, Settings) and by level (bad: killed
process, failed service, rollback, home write; warn: disk trouble; info: restarted service, release done,
setting changed, a deliberate probe). An OOM kill names its cause: "a test run" or "a deliberate probe"
(info) of the layer, "a command with a limit" for a `run-*.scope`, else the unit or the machine. The layer's
services (`clacoto-*`, `claude-*`) are in its bucket, others in the leftover one; `(host)` is what touches the
whole machine. `items.events` holds the rows newest first, at most 2000, each `{t, at, area, level, project,
title, detail}` with one short plain English sentence as the title and never the value of a secret setting.
A `bad` or `warn` row with a `subject` also carries `fixed_at` (epoch seconds) when a later
`event.note` with `closes: true` names the same subject; the closing event stays an ordinary
`info` row, the chart buckets still count events as before, the lookup reads all event notes so
the shown days do not change the answer, and a new failure after the closing is open again.
`events_notes` explains the areas, levels, buckets and sources.

## 11. Deploy / integrate

The integrate runs, landing and deploy health, failure reasons, run duration and stuck repos. The
section is collected by the base from the deploy journal events, which also feed the Overview's
integrate tile and the deploy flags. Legacy `deploy.integrate` step rows of one repo within
`TOOL_STATS_DEPLOY_RUN_GAP` (600 s) group into one run; rows with the writer's own `run` id group
by it. Failure reasons are the machine codes in `DEPLOY_INTEGRATE_REASONS` (`ref_expand`,
`pick_conflict`, `check_failed`, `timeout`, …), with one capped error tail. The section reports
values and their change against the previous interval; no target threshold is attached to landing,
deploy duration or reasoned failures.

## 12. Section plugins

How a section is written, one file of one shape: [stats_section.md](../guide/stats_section.md).

## 13. Extensions and privacy

An extension registers a section in the `clacoto.stats_sections` entry-point group; its collector
is time-boxed and failure-soft, a broken section degrades to one "unavailable" line. A base-owned
id stays the base's page. The report is local: query texts are in the model unless
`--hide-queries`; prompt text, command bodies and the miss human context are never included.

## 14. Check and known problems

```bash
cct stats 7d --json > /tmp/clacoto-sections.json
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_lint_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_memory_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_recipes_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_retro_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_tests_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_time_test.py -q
```

Known problems: a section collector that exceeds its time box shows one `unavailable` line; a
base-owned id ignores an extension replacement; without a renderer the model is still built, no page.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2a5c8879
tool_stats_lekalo14 a9f0dffb
tool_stats_lint 431240d5
tool_stats_memory d94ccfc6
tool_stats_recipes 2c7216aa
tool_stats_retro c13640f7
tool_stats_tests d590be07
tool_stats_time e9b15aa8
-->
