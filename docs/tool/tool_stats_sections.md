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
facts only: a failed run or landing, a killed process, a stray disk write, a missed upkeep
run, days without a full run and a test suite 1.5 times slower than before. Rules that
compared a value with a limit of ours and the read-only current-threshold tables are gone. The
Overview opens on 7d while the history is younger than `TOOL_STATS_SHORT_HISTORY_DAYS` (60),
because a 30d pick has no previous window to compare.

## 2. Tools

What runs, what fails, what is new or changed. Widgets: tool runs per day, failing tools, failed
runs by tool, new and updated tools, use bands, the all-tools table and core gates.
`tool_stats_changes` supplies the git provenance: the first commit of the file in the
window, the commits that touched it, and the tracked flag. Where git has nothing, the tool's
first run is the fallback. `tool_stats_tokens` counts transcript tokens per day, session and
project and the hook overhead share of the session span. It reads only the four `message.usage`
numbers per assistant row, deduplicated by `message.id`, and never reads or stores prompt or answer
text. Its on-disk cache is `~/.cache/clacoto/stats-tokens.json`, keyed by device/inode/mtime/size;
the outcome classifier caches at `~/.cache/clacoto/stats-outcomes.json` with the same key.

The failing-tool rule is one shared table (`TOOL_STATS_TOOL_FAIL_RULES`): a tool with fewer than
20 runs never turns red however loud its rate; Watch starts at 20 runs, 3 fails or 40% fails; red
starts at 20 runs, 20% fails or a 2× failure rise against the previous window. The origin labels
are `Universal`, `Project` and `Extension` (`TOOL_STATS_ORIGIN_LABELS`). A relative delta below 5
units, below 1% of the current value, or at/over 1000% reads `n/a`; a zero baseline with a
positive value reads `new` (`TOOL_STATS_DELTA_MIN_BASE`, `_MIN_SHARE`, `_MAX_PCT`).

## 3. Search

How searches end and what was learned. Widgets: misses, zero-hit and weak searches, the tool used
after search, solved without a tool, memory answered, search volume, the outcome pipeline, outcome
share, needs that did not get their tool, the memory store facts, memory events per day, the
current learned-outcome list and the raw search log.

The learned-outcome rows come from `tool_stats_memory`: it lists trusted records machine-wide,
read-only, with reads, the exact/similar/draft split and the `redundant` and `relearn` marks.
The `Fix` and `Forget` controls write to the record's project store. The event counts come from
`tool_find_outcome` and the unified journal.

The memory widget rides in the `search` section; the base hands the model out (report schema
version 42) and the plugin layout draws it. The `#search_memory` link lands on `#search` at the
card. Rows are a snapshot of trusted records, not a day flow. `tool_stats_memory_collect` walks
`tool_usage_memory_records` of each store: the search cwds and collection root, plus the
collection root's main checkout, the layer checkout and extensions, each resolved by
`tool_recipe_store_root_of` so worktrees share one store. A project without `.clacoto/`
contributes nothing; the collector never writes.

Reads are counted by `_mark_read` in `tool_find_memory_read`: `reads`, `reads_exact`,
`reads_similar`, `reads_draft`, `last_read`. A `--probe` search counts nothing. Fix calls
`clacoto_report_memory_edit(intent, outcome, root)` -> `tool_usage_memory_edit`: the base lints
with `outcome_lint` and refuses an edit that does not lint; id and local state stay. Forget calls
`clacoto_report_memory_forget(intent, root)` -> `tool_usage_memory_forget` and drops the pattern
and local state. The row's `root` selects the record's own store. The dashboard's
`/action/memory` route is gated by Origin + token. Empty says what a record is; the widget
declares `map`. `redundant` and `relearn` come from `local/`, not a catalog walk. Unconfirmed
drafts are not listed (`tool_usage_memory_drafts` stays CLI-side).

`memory_answered` counts only trusted and similar memory answers; drafts do not count. The Search
section's tiles read the same base model the page reads, and the `#search_memory` anchor is a
browser-level alias: the DOM carries `data-kpi` and `data-value`, the JSON model carries `value`.
The merged list rides `tool_find_memory_rank`; the project body is `ToolFindProject.show`.

The search log has two columns. The left is the search line; the right is the outcome: a found tool
ran -> `✓ <tool>` green (the only verified outcome); a different Clacoto tool ran within
`TOOL_FIND_OUTCOME_OTHER_MIN` (5 min) and its namespace matches the found tool or one of the top three hits
-> `↪ <tool>?` grey (inferred, never green); a different tool outside that test -> `?` grey
(`unclear`, not a ranking miss); no tool -> `own code`, `shell`, `web`, `subagent`, `answer only`
or `—`. The namespace is the tool key's prefix before the first dot (`whatsapp_.send` ->
`whatsapp_`); a zero-result search has no affinity, so a later run is `unclear`. A collapsed row
shows the most frequent outcome with the full breakdown in its tooltip. The row is `[count, used,
other, unclear, own_code, shell, web, subagent, answer, nothing, last_t]`; the client's `mergeLog`
sums counts and keeps the newest timestamp. A ranking miss (found X, ran a different Y) keeps
its day: the bucket counts `ranking_misses` per day, and the item meta carries `day` (first
occurrence) and `last_day` (newest). Memory reads keep the same day discipline: `_mark_read`
splits `reads` into `reads_by_day` (one `tool_stats_base_day_key` per read), and the memory
collector ships that split beside the lifetime totals.

`find.show` carries `cache: hit|miss` and `memory: trusted|similar|draft|none`. A chain cache counts
as a hit only when all its steps hit; its memory is the strongest step read (`similar` outranks
`draft`). The section reports exact-intent and similar-wording memory hit rates, plus the result-cache hit
rate. Both use the merged show stream — legacy `recipes.jsonl` and the unified journal — with duplicate
rows collapsed on time, session and query. A zero denominator displays as a dash. The rates appear in
a small `memory_kpis` list next to the search funnel; the tile row is unchanged.

## 4. Recipes

The chains that really happen. The collector `tool_stats_recipes` reads three sources: chains the
search assembled (find show journal rows with two or more steps), chains actually executed (usage
journal runs in one session within the gap, cut at a new find), and saved recipes plus candidates
(executed sequences seen the threshold times that the search does not assemble). A candidate has
a stable id; the page's [Save] button calls `tool_recipe_save --candidate <id>`, [Not needed]
writes the forget mark. Every save also writes a `recipe.saved` journal event (intent, task,
why, step count), and the collector buckets `saved` on the event's day — a save now has a
dated fact beside the store snapshot. Widgets: chain runs, repeated-not-saved candidates, saved recipes,
assembled chains, run-as-assembled, the candidates table, chains per day and executed chains.

The collector uses `TOOL_STATS_RECIPE_CHAIN_GAP_MIN` (10 minutes), `TOOL_STATS_RECIPE_CANDIDATE_MIN`
(3 executions), `TOOL_STATS_RECIPE_SEARCHES_CAP` (5 search rows per candidate), a nested parent
after 30 s, a saved recipe with 2+ steps, and a scheduled recipe shown for 5 days. The empty list
names the three sources; a candidate that has not run enough is not shown.

## 5. Time

Where the time of Claude Code sessions goes. The collector `tool_stats_time` reads the transcripts and turns
gaps and tool calls into a fixed category set: model, human, tests, land, poll, subagent, and the rest of the
palette. It buckets seconds per day, hour of day, project and operation. Widgets: counted hours, pauses,
blocked on subagents, human wait, landing and integrate, the where-the-time-goes ranking (`hbars`), time
across the window, when the top cut happens and the longest operations. The category order and labels are
`TOOL_STATS_TIME_ORDER` and `TOOL_STATS_TIME_CATEGORIES`; the full order is `model`, `human`, `tests`, `land`,
`subagent`, `poll`, `build`, `files`, `web`, `vcs`, `tools`, `shell`, `other`. The tail rides the categorical
ramp `cat7`…`cat13` so no two donut slices share a colour.

A wait gap is capped at `TOOL_STATS_TIME_WAIT_CAP` (1800 s) and a model gap at `TOOL_STATS_TIME_MODEL_CAP`
(3600 s); a longer model gap is a hole in a resumed session, not thinking. The cache is
`~/.cache/clacoto/stats-time.json` (version 13, `TOOL_STATS_TIME_CACHE_V`); the op table keeps
`TOOL_STATS_TIME_OPS_PER_SESSION` (8) operations per session and `TOOL_STATS_TIME_OPS_PER_DAY` (10) longest
operations per day in the model, and the normalized command heads keep 20 per session day and category.
Background loops are counted when the watcher covers at least 6 hours and 70% of the session; they move to
`loops_map` and leave the lead metrics. `heads` is the per-day top-five `<category>|<normalised head>` map;
the classifier rules are `TOOL_STATS_TIME_RULES`; `__clacoto_retro_channel__` marks a configured subagent
channel. Each time tile states its value and its change against the previous interval; no target threshold is
attached to poll, subagent, human wait, landing or the other categories.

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
render of one `tool_usage_decisions` report in its full contract (`light=False`, so the page
carries `nearest`, `suggest` and the task text an accept copies), the same engine as
`cct usage --decisions`. The section owns no second candidate engine. It also carries the day
counters (misses, weak searches, own code, denies, records, sink minutes) and the secondary blocks
(gate friction, time sinks, suggestions). Candidate rows carry the decision ids, so a pass and the
rolling-hour pass settle the same metadata. Every decision carries `project_names` — the
projects its evidence (marks, evidence families) came from, beside the `projects` count — and
a settled decision carries `settled` (the day it was settled) and `settled_t`; a per-project
scope keeps only the rows whose `project_names` name it, re-deriving the counts. `tool_stats_retro`
owns the section; the feeds are
the weak clusters, the crashes, the inventory, the retro-store signals and the search-memory
proposals.

## 7. Tests

The suite's own health over time. `tool_stats_tests` reads the `tests.run` and `tests.memory`
events the isolation plugin writes per pytest session, plus a backfill from `deploy_integrate`
test steps up to the first live event. Widgets: runs per day, fast runs, full-suite duration,
slowest tests, failing runs, test count over time, suite memory peak, worker peak, the memory cap
line, module coverage and slot wait. The fast marker is a subset of runs, never a fourth trigger;
a partial run never lowers the full-suite memory trend.

`tool_stats_tests_callers_collect` answers who runs the tests: `by_caller` of a day and repository
holds, for every session, card and the landing, the runs, the runs that did not pass, the seconds,
the highest memory of one run, the counts of tests and the pytest workers of that largest run.
It reads every event, the ones of cards too, while the other numbers of the section leave them out.
`tool_stats_tests_remarkable_collect` lists runs one by one: the latest that did not pass and the
largest ones, each with its counts, memory, workers and the names of its failed tests.

The section reports values and their change against the previous interval; no target threshold is
attached to suite duration, memory, coverage, slowing or slot wait; the flags report only the
failed full suites, the slowdown and coverage. Coverage is counted from the
repo's own `.py` tree and
rides `tests.coverage`; `tool_durs.partial` and `tool_durs.fast` separate partial and fast runs.
The `deploy_tests` trigger counts as a full run of its own repo under its own name (never folded
into `manual`), and a coverage snapshot whose label is not in the project registry still lands
under the repo its cwd resolves to — a version-dir or foreign label never drops the day. The fast marker was born on `TOOL_STATS_FAST_BORN`
(2026-12-18); a window wholly before it reads `—`, not a bare 0. Slot wait was born on
`TOOL_STATS_SLOT_WAIT_BORN` (2026-12-19); a window without a waited run reads its honest zero.

## 8. Code lint

The lint debt slice. `tool_stats_lint` reads the `lint.debt` event the deploy precheck writes per
run. A rule's debt is a snapshot, not a flow: each day and repo bucket keeps the latest count per
rule and its timestamp; the table reads the latest value and its delta against the previous
interval. Each bucket also carries the total debt so the section can draw the trend. A repo not
linted on a day still stands with its last whole measurement; `last_seen_of` names the last lint
seen, and `series_by` over `lint_debt_total` splits the carried debt by repo. The legend's window
sums are labelled by `sum_note` — debt summed over days, not the current debt. The payoff line
uses `delta_from_first`. The section reports values and their change against the previous
interval; no target threshold is attached to debt change or fresh repos.

## 9. Hooks & gates

The hook events from the unified journal: denies, conversions to search, followed decisions, gate friction,
budget overruns, the release valve and slow events. The section is collected by the base from the journal's
hook records; it has no separate collector module in `tool_`. A hook that cannot compute still releases the
turn; its failure is a visible event, not a missing row. A deny is converted when a search (`find.show`)
follows it in the same session within `TOOL_STATS_GATE_WINDOW_MIN` (10) minutes and the same action then
passes: an explicit `allow` of the same gate on the same key, or a successful run (`rc=0`) of a tool the
search surfaced, within 10 minutes of the search. A silent gate pass writes no `gate.decision`, so the
successful-run branch is what makes a find-first conversion observable — except the second try of a
`cancel_once` gate, which the dispatcher remembers in its pending-cancel state and journals as a `second_try`
verdict (the `Second try passes` KPI is `second_try` over `cancel_once`). Each gate row carries `[deny, ask,
cancel_once, allow, valve, searched, converted, followed, second_try]`; `dur_from` names the event durations
for the median/p95 chart, and `gate.stray_file` is the stray-facts row; a gate with no declared follow shows
silence, never a 0% score. "Valve right after deny" flags an `allow` released by a valve within 10 minutes of
a deny of the same gate in the same session. The section reports values and their change against the previous
interval; no target threshold is attached to followed denies, valve after deny or hook over budget.

`tool_stats_lekalo14` fills the section `lekalo14` from the `lekalo14.check` events (`deploy_lekalo14`): runs,
failed runs, errors and seconds of a day are sums, the size of a description is the last run's; `items.runs` holds the newest 500, `items.roots` the folder of each repository.

## 10. Events

What happened to the machine and the project in the interval, in one place. `tool_stats_events_machine_sync`
reads the system journal with `journalctl` — the kernel with `-k` and `--grep` for the `oom-kill:` reports and
the disk trouble lines, the user journal filtered by the systemd message ids of "unit failed" and "restart
scheduled" (named constants, never the English `MESSAGE` text) and by `USER_UNIT` in the installed units (the
unit files under `$XDG_CONFIG_HOME/systemd/user`, plus the service records) — and writes each new fact into
the unified journal once (`machine.oom`, `machine.service`, `machine.disk`), with its own time and a
deterministic `key`. Only then does it store the cursor: the end of the read interval (`now`), in
`~/.cache/clacoto/stats-machine.json`. A build killed between the write and the cursor loses nothing; a second
read of the same lines writes no duplicate (the key is already in the journal). The first read looks back 10
days; later reads start at the cursor. No `journalctl`, no user bus — silently nothing. The sync runs only on
the machine-wide refresh (`record_coverage`); a filtered read is a pure read.

`tool_stats_events` reads the journal alone: `tests.home_write`, `deploy.release`, `setting.set` and the
`machine.*` rows, which name a process, never a command line (it may hold secrets).

Buckets count events by area (Tests, Memory, Disk, Services, Releases, Settings) and by level (bad: killed
process, failed service, rollback, home write; warn: disk trouble; info: restarted service, release done,
setting changed, a deliberate probe). An OOM kill names its cause: "a test run" or "a deliberate probe" (info)
of the layer, "a command with a limit" for a `run-*.scope`, else the unit or the machine. The layer's services
(`clacoto-*`, `claude-*`) are in its bucket, others in the leftover one; `(host)` is what touches the whole
machine. `items.events` holds the rows newest first, at most 2000, each `{t, at, area, level, project, title,
detail}` with one short plain English sentence as the title and never the value of a secret setting. The
dashboard keeps `(host)` with every project choice. The "How to read this" list (`events_notes`) explains the
areas, levels, buckets and sources.

## 11. Deploy / integrate

The integrate runs, landing and deploy health, failure reasons, run duration and stuck repos. The
section is collected by the base from the deploy journal events. The same events feed the
Overview's integrate tile and the deploy flags. Legacy `deploy.integrate` step rows of one repo
within `TOOL_STATS_DEPLOY_RUN_GAP` (600 s) group into one run; rows with the writer's own `run`
id group by it. Failure reasons are the machine codes in `DEPLOY_INTEGRATE_REASONS` (`ref_expand`, `pick_conflict`,
`check_failed`, `timeout`, …), with one capped error tail. The section reports values and their
change against the previous interval; no target threshold is attached to landing, deploy duration
or reasoned failures.

## 12. Section plugins

A base section is one file of one shape: `src/clacoto/tool_/section/tool_stats_section_{section}.py`
carries exactly two public functions — `tool_stats_section_{section}_define(show_queries)` (the
section definition, moved unchanged from the old `_tool_stats_sections` list) and
`tool_stats_section_{section}_collect(run)` (writes the section's numbers into `run.data` and
`run.items` from the present collectors). A section never imports another section; a day-only
behaviour is decided inside the section from `run.hourly`. The one list naming every section in
report order is `TOOL_STATS_SECTIONS` in `tool_stats_section_list.py`; `tool_stats.py` prepares the
inputs, runs the shared row preparation once, walks the list twice (day pass, then the rolling-hour
pass over the same collectors with `bucket_key` set), merges the hour buckets, caps the items and
adds the extension sections — it knows no section by name. A new base section is a new file plus
one line in the list.

The shared inputs of one pass are the `StatsRun` dataclass in `tool_stats_section.py` (fields only:
journal, events, recipes, misses, data, items, now, since, days, root, project, show_queries,
catalog, aliases, outcome_map, retro_records and the paths and prepared helpers). The shared
event and journal bucketing (`_tool_stats_buckets`, `_tool_stats_journal_buckets`) lives in
`tool_stats_section_rows.py` and runs once per pass, before the list: overview, tools, search,
hooks and deploy read those buckets. The tokens feed is not a section — it is collected after the
rows prep and before the section list. Section-owned finishing steps (tool use meta, retro
decisions, the slots state, the lint first-measurement note) run after the merge, the extension
sections and `data_first`, through `run.finishers`. The `.lekalo14/stats.yaml` patterns pin the
shape: `stats_section`, `stats_section_list` and `stats_run` under the `stats_sections` design
pattern of kind `plugin`.

## 13. Extensions and privacy

An extension registers a section in the `clacoto.stats_sections` entry-point group. Its collector
is time-boxed and failure-soft; a broken section degrades to one "unavailable" line and does not
sink the rest. A base-owned id stays the base's page. The report is local: query texts are in the
model unless `--hide-queries`; prompt text, command bodies and the miss human context are never
included.

## 14. Check and known problems

```bash
cct stats 7d --json > /tmp/clacoto-sections.json
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/section/tool_stats_section_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_lint_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_memory_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_recipes_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_retro_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_tests_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_time_test.py -q
```

Known problems: a section collector that exceeds its time box shows one `unavailable` line; a
base-owned id ignores an extension replacement; without a renderer the model is still built but
no page is written.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          71dcacc9
tool_stats_events d2f30d2b
tool_stats_lekalo14 4d4bad2e
tool_stats_lint 431240d5
tool_stats_memory ea661d2d
tool_stats_recipes 65bc6252
tool_stats_retro b8ef0427
tool_stats_tests dfd43bcb
tool_stats_time e9b15aa8
-->
