# Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard

> The report is split across two repositories (`docs/guide/ecosystem.md` §1). The **base** owns the
> statistics engine: `src/clacoto/tool_/tool_stats.py` collects the journals into the versioned
> report model `{version, meta, days, sections}`, prints the terminal summary and keeps the stable
> cache. The **clacoto-dashboard** extension owns the rendering: the single layout
> `report_/assets/tool_report.html` and the report engine that turns the model into a ready,
> self-contained HTML page. The layout is an app shell: the model is embedded as JSON and the
> widgets are drawn client-side, so the interval, the comparison with the previous interval and the
> project filter switch without regeneration. The base delegates the page to the dashboard through a
> lazy seam (`tool_stats_render_page`); without the extension installed it prints a plain install
> hint and keeps the terminal summary and `--json`. The first consumer is the tools' statistics: the
> `usage.jsonl` journals (searches and launches), `recipes.jsonl` (the find show journal — search
> cards shown and the chains the search assembled; the file name is historical), `missing.jsonl`
> (what was not found), the unified event journal (`tool.run` merged into the usage runs — the chains
> actually executed, the same source the Tools section counts; `find.show`/`tool.find`, hooks, deploy)
> and the real `.recipe/*.jsonl` stores of every known project root (read-only) plus the inventory are
> collected once over a 90-day window into per-day buckets per section. The short entry is `cct stats`;
> the terminal prints a handful of KPI lines with deltas and the HTML path (when the dashboard is
> installed), the full picture lives in the page. The `/tool-stats` hook command keeps working and
> answers a human without a single token of the model.

## 1. When to call it

When you need the whole picture: what from the inventory is actually launched, which searches are
weak or empty, what was shown and not launched, what was searched repeatedly, how the projects
compare. Not for one question — for it there are neighboring CLIs (`tool_usage.md`, `tool/tool_find.md`
§6.6, `tool_missing` §6.7); `cct stats` is the general overview.

```bash
cct stats                       # 30 days, all projects: KPI lines + the stable HTML report path
cct stats 7d                    # a week; also 24h, 30d, 90d, all
cct stats all --open            # the whole journal, open the page in the browser
cct stats 30d --project clacoto # one project (the page filter narrows further, client-side)
cct stats --since 2026-12-01 --until 2026-12-10   # a custom range
cct stats --json                # the model as JSON (from the cache when fresh), no HTML written
cct stats --refresh             # force a recompute of the cached machine-wide report
cct stats --refresh --quiet     # what the background self-refresh runs: recompute, print nothing
cct stats --out                 # also write a per-project copy (a dated file in the reports dir)
cct stats --out copy.html       # also write a per-project copy to an explicit path
cct stats --hide-queries        # reduce query texts to top words for a shareable page (default: full queries)
cct stats --html out.html       # an explicit file; --pdf out.pdf prints PDF (Chrome is needed)
```

The same entry as a module: `PYTHONPATH=. python3 -m clacoto.tool_.tool_stats [interval] [flags]`.
`cct stats` is dispatched in `project/project_tools.py` and logs its run to the usage journal like
any other tool. The interval argument selects the terminal window and the page's initial selection;
the page itself switches 24h / 7d / 30d / 90d / All / custom client-side over the embedded buckets.
The legacy name `today` (the calendar day) maps to the rolling `24h` wherever an interval is read.

A hook-command — the very same right in a Claude Code session, without tokens: the message
`/tool-stats`, `stats`, or «статистика инструментов» (the Russian phrase "tool statistics" — a live
trigger; a number of days and a format are allowed: `/tool-stats 30 pdf`) is printed to a human in
full through stderr, the input being thereby consumed (exit 2), the model is not called. The hook
keeps the legacy markdown/HTML/PDF path (`tool_stats_collect` → `tool_stats_report` for markdown,
`tool_stats_render_legacy_html` for the page through the dashboard);
`/tool-stats` is registered in the alias registry as the old entry of `cct stats`.

## 2. What is in the report

The live HTML report is a set of sections, each a list of widgets over per-day buckets. A section is
data plus a widget spec — never template code; a new section adds a collector and a spec, not a
renderer. The widget vocabulary is fixed: `kpi` (value + delta), `timeseries`, `bar` (top-N),
`table` (sortable), `list`, `funnel`, `donut` (the round share of one fixed taxonomy, with the
legend of values and percents), `hourbars` (one stacked bar per key of an item map whose rows are
tuples — the hour-of-day profile), `searchlog` (console-style search lines), `recipelog`
(console-style saved recipe chains), `chainlog` (console-style chains the search assembled),
`execlog` (console-style chains actually executed), `candidates` (executed chains worth saving,
each with a copyable `tool_recipe_save` command), `gauge` (the last value per key of an item map
as a bar against the ceiling the record itself carried, with a look tick), `pipeline` (a stage
strip: a stage box with count + median, an arrow between carrying the share, a broken arrow when
a stage drops to zero, a planned stage drawn as `◇ NEW DATA`), `planned` (a block that names the
missing measurement and the implementation behind it) — one renderer each in the layout. The four
guard-rail pages (Tests · Hooks & gates · Code lint · Deploy, redesign owner 21.12) share one
frame: a `verdict` line, goal tiles, the `flags` feed beside the page's main chart, and a section
header carrying the loop number and the parts (`loop`, `parts`) the page watches. Every series and bar names a
semantic **`kind`** — the volume tiers `neutral`/`volume` (blue), `neutral2` (pale blue),
`neutral3` (petrol), `neutral4` (violet) for plain counts, the verdicts `failure`/`miss`/`deny`
(pale pink) and — for a taxonomy wider than the seven semantic hues — the categorical slots
`cat7`…`cat13` (`--cat-7`…`--cat-13`, one colour per category, so the Time page's thirteen
categories never share a fill),
(pale pink), `success` (green), `warning` (amber) — and the renderer picks the palette token by
meaning, never by series index, so a new section inherits the one colour scheme (the `--neutral`,
`--neutral2`, `--neutral3`, `--neutral4`, `--failure`, `--success`, `--warning` theme tokens, light
and dark; the dark pale pink keeps WCAG non-text contrast ≥ 3:1 against the card). The `searchlog` widget mirrors the PostToolUse show-hook line
`Search: "query" → tool ✓`: a confident exact match is a green ✓, a found-but-not-confident hit a
yellow `?`, a miss a pale-pink "nothing found"; identical queries collapse with a ×N badge, newest
first, filterable by interval and project. The verdict comes from the find event's `verdict` field
when present, else its stored top score, else `?` (unknown — never a confident ✓).

The search log has **two columns**. The left is the search line above. The right is the **outcome** —
what solved the task next in the same session, from the find until the next find or a
15-minute gap (`TOOL_FIND_OUTCOME_GAP_MIN`, classified read-only by `tool_.tool_find_outcome`):
a found tool ran → `✓ <tool>` **green** (the only verified outcome); a DIFFERENT clacoto tool ran
within `TOOL_FIND_OUTCOME_OTHER_MIN` (5 min) **and** sharing a namespace with the found tool or the
query's top-3 hits → `↪ <tool>?` **grey**, an **inferred, unverified** ranking miss (the run may be
unrelated orchestrator work, so it is never green); a different tool ran but too late or in another
namespace → `?` **grey** (`unclear`, **not** counted as a ranking miss); no tool ran → the Claude
transcript's next actions classify it — Edit/Write of code → `own code`, a Bash not through
cct/clacoto → `shell`, WebFetch/WebSearch → `web`, a subagent (Agent/Task/dsh-board) → `subagent`,
only assistant text → `answer only`, nothing → `—`. The namespace is the tool key's prefix before the
first dot (`whatsapp_.send` → `whatsapp_`); a zero-result search has no affinity, so a later tool run
is always `unclear`. A collapsed row shows the most frequent outcome with the full breakdown in its
tooltip (e.g. `✓ 5 · ↪ 1 · ? 2 · shell 1`); `↪`/`?` rows add `inferred, unverified` / `unclear` to the
tooltip. On a narrow screen (≤ 800px) the outcome sits under the search line. The outcome carries
categories and tool names only — never a command body or a file content. The search-log row is
`[count, used, other, unclear, own_code, shell, web, subagent, answer, nothing, last_t]` so the
client's `mergeLog` sums the outcome counts and keeps the newest timestamp.

The Search section adds outcome KPIs over the same buckets — **Found tool used %**
(`outcome_used / finds`, verified), **Other tool used (inferred) %** (`outcome_other / finds`,
inverted, unverified), **Solved without a tool %** (`outcome_solved / finds`, the hand-solved
categories) — plus count KPIs **Other tool used (inferred), count** (`outcome_other`) and **Unclear
(tool ran, unverified)** (`outcome_unclear`). A **Ranking misses (inferred)** table lists each query
that found X but inferred Y (`items['ranking']`, one row per query×found×used; `unclear` runs are
excluded), so the ranking can be improved; it is embedded in `--json` like every other item map.
`tool_stats_kpi_value` mirrors the page's `kpiCompute` for these KPIs (the DOM-vs-JSON acceptance),
including the guard-rail tiles: a quantile over durations (`stat` with `dur_key` / `dur_keys_of`),
the worst value against the ceiling the record carried (`cap`), the biggest part of a last-value
map (`agg:'top_share'` with `split` folding compound keys) and the projects whose rows still carry
a fresh stamp (`calc:'fresh_repos'`).

**Synthetic searches are dropped** like the synthetic runs other sections already exclude. A find
whose project label resolves through neither a cwd (its own or the session map's, to the git main
repo) nor the learned session alias, and whose bare label is no real project name in the window
(`_tool_stats_real_projects`), is the search machinery's own bench/probe record (`tool_find`,
`tool_find_steps`) or an unattributable legacy label — `_tool_stats_find_noise` drops it. A legacy
label that resolves through the session alias (e.g. `old-label` → the project its session worked in) or a
cwd stays; no project name is hard-coded.

The Recipes section shows the chains that really happen, from three honest sources. `chainlog`
mirrors the search log for **chains the search assembled** (a find show row with 2+ steps):
`Chain: "query" → tool₁ ✓ → tool₂ ?`, each step with its own verdict mark, a "saved ✓" tag when a
saved recipe matched, ×N collapse, newest first. `execlog` lists **chains actually executed** — the
SAME usage runs the Tools section counts (the usage journal merged with the unified journal's
`tool.run` and deduped by `tool_usage_load`), one session within `TOOL_STATS_RECIPE_CHAIN_GAP_MIN`
(10) minutes, cut at a gap or a new find, consecutive repeats of one tool collapsed — most frequent
first, with the count, the projects and an "after search ✓" tag when a chain search preceded them.
A run whose origin is `extension` (the three-valued classifier `_tool_stats_origin_resolver`:
session-loop driver, subagent orchestration — machinery, not a task step) is dropped from the run
sequence BEFORE chaining, so `slack_env → [session_goal] → rabbit_dlq → logs_` reads
`slack_env → rabbit_dlq → logs_`. `candidates` lists executed sequences seen
`TOOL_STATS_RECIPE_CANDIDATE_MIN` (3) + times in the interval that the search does **not** assemble
(not a contiguous part of any assembled chain), each with a suggested, copyable
`cct tool_.recipe.tool_recipe_save …` command. Every step reference is resolved through the tool
inventory (the layer + the chain project's own `.clacoto/tools` roots) to an existing `file:function`
and verified alive by `tool_recipe_live`; a step that resolves to no existing file:function (e.g. a
CLI-only module with no public function of that name) marks the candidate "needs manual refs" rather
than printing a broken command. Candidates are capped to the top 10 by count with a "show all N"
toggle (like the tools table), and candidates with a ready command sort first. Above each candidate
the page shows the **search phrases behind the chain**: the latest find of any kind within the gap
before each occurrence (a usage `find` or a find show impression — a dual-written search counts
once), accumulated per sequence as distinct queries most frequent first, each with its own ×N count
when it led to the chain more than once; the list is capped at `TOOL_STATS_RECIPE_SEARCHES_CAP` (5)
with a "+N more" count of the distinct phrases beyond the cap (`searches` / `searches_more` in the
executed item meta, model version 11). A chain with no preceding search says plainly "no search
before this chain". `recipelog` keeps the saved `.recipe` chains with an honest empty state at zero.
The candidate count is interval-aware
client-side; the `assembled` flag, the command, the `needs_manual` flag and the search phrases are
static item metadata.
The chain/exec/candidate console lines wrap inside the card (`overflow-wrap:anywhere`) so a long
chain never widens the page.

| Section | Widgets | What fills it |
|--------|---------|-------------|
| Overview | the health page (redesign, owner 20.12, model 29): a **verdict** line ("N areas need you" + red/amber/clear pills, built from the flags — the same flags also dot the sidebar), **six health tiles** (integrate runs OK ≥ 90 %, denies → search ≥ 25 % when denies ≥ 10, full test runs OK ≥ 95 %, tool runs failing ≤ 5 %, not found 0, human wait ≤ 30 % — every goal is data on the tile, base defaults `TOOL_STATS_OVERVIEW_GOALS` merged with the per-installation `report_goals.json`; state = goal band + trend rule, the tile links to its page, "no baseline (data from …)" while the journal is young), a **Needs attention** feed (the `flags` widget: the rule list is data — tile-mirrored rates and item-map checks, top-3 culprits named, an "All clear" list, a no-baseline note), a **Tool runs per day** chart (the previous window faded, stacked by tool origin — project / universal / plugin — with a totals row: runs with the delta, the project-tools share, searches with a note when the leftover bucket dominates), and the **projects** table (real projects sorted by the window's runs with status lines and a runs-per-day sparkline, the previous window in parentheses, `outcome_used/finds` in place of Hit rate; the leftover entries under one collapsed group, quiet projects in one line; the retired `#projects` link lands here) | the same per-day buckets as before — the tiles read their sections (`deploy`/`hooks`/`clacoto`/`overview`/`search`/`time`), the flags read the window's item maps client-side so they re-slice with the interval and the project filter; projects are the overview buckets rolled up by project (a `cwd` resolves to its git top-level, a linked worktree to its **main** repository, the home folder's own label to `Other`) |
| Tools | runs / unique / failures / median-run-time / p95-run-time KPIs, an **origin** split (layer / project / extension), runs-per-day timeseries, a **New and updated tools** chart (owner 19.12, model 16: one bar per tool = runs in the interval, each row coloured by its kind — NEW when the tool's file was first committed inside the interval (or, where git knows nothing of it, when its first run is inside), UPDATED when the tracked file is older but got commits inside; the legend counts both kinds, bars go newest change first, and "Show all N rows" opens the roster table — where it lives, kind, added, last change, commits, runs, failures), and the top failures bar, a sortable all-tools table (top 50 by runs, a filter box and a "show all" toggle) with a median-sec column and an Origin column, above it **origin tabs** (All tools / Universal / Project / Extension, each with its row count, declared by the table's `tabs` option). The origin **displays** in the owner's word from one map (`TOOL_STATS_ORIGIN_LABELS`: the bar legend, the tabs, the Origin column through a column's `labels` map, the Overview series), while the stored value stays `layer`; labels collapse a repeated path segment (`logs_.logs_` → `logs_`), the full id rides in the tooltip | run events + per-run durations; origin from the inventory modules, the extension tool roots and the plugin bin shims; the provenance dates come from `tool_stats_changes` — one read-only `git log` pass + `ls-files` per owning repo, cached by HEAD, with the first journal run as the fallback for files git does not know |
| Search | finds / confident / hit-rate / followed / zero / cards-shown / not-found KPIs, a search funnel, a searches-per-day timeseries (searches, zero-result, cards shown), a console-style search log (confident ✓ / weak ? / pale-pink misses, ×N collapse, newest first) | find events (probes excluded) + `missing.jsonl` + the find show journal ("Search cards shown") |
| Recipes | chains-assembled-by-search / executed-chains (distinct + total) / saved-recipes / candidates KPIs, a console-style list of chains the search assembled (per-step verdict, "saved ✓", ×N, newest first), a console-style list of chains actually executed (count, projects, "after search ✓", most frequent first), the save candidates with the search phrases behind each chain (distinct queries most frequent first, ×N per phrase, top 5 with "+N more"; "no search before this chain" when none preceded it) and copyable `tool_recipe_save` commands (refs resolved to an existing file:function, else "needs manual refs"), the saved `.recipe` chains (honest empty state at zero) and a "how to read this" note | the find show journal (`recipes.jsonl`, 2+ steps — assembled chains) + the usage runs (the Tools source, deduped with the unified journal's `tool.run`; a new find cuts a chain) + the real `.recipe/*.jsonl` stores of every known project root (read-only) |
| Hooks & gates | the guard-rail page (redesign, owner 21.12, model 37): a verdict, four goal tiles (denies followed ≥ 25 % when denies ≥ 10, the second try `planned`, valve-after-deny ≈ 0, over-budget hooks ≤ 2), flags (follow-through / budget / valve-after-deny / slow event / stray), a **denies-per-day stack split by gate kind** (search / redirect / retry / undeclared / plugin — the kind is gate meta; the followed count of the same denies rides the tooltip; totals: Denies with the delta, Followed in pp), the deny **pipeline** (Denied → Searched within 10 min → Followed, the "journal the second allow" stage `planned`), the gates table grouped by kind (Gate asks — verdict=ask only, so a hook block (the loop gate) is journaled as a deny or a cancel-once and reads under Denies or Cancel-once —, Denies with the delta, Cancel-once, Valves, Followed, spark), an events quantile chart (median + p95 lines from the durations named by the events map, `dur_from`), the events table with the registry **Budget ms** column, a checks **gauge** (p95 against each check's own budget, red over), a valves bar, a stray-facts table, thresholds | the unified journal `hook.timing`, `gate.decision`, `gate.stray_file` (+ `find.show`/`tool.run` for the funnel); budgets come from the hook registry read-only |
| Deploy / integrate | the guard-rail page (redesign, owner 21.12, model 37): a verdict, four goal tiles (land OK ≥ 90 %, run p95 — the quantile over the repo-named durations only, `dur_keys_of`, reasoned failures ≥ 90 %, runs — its sub names the land steps, not runs), a landed-branches tile (`agg:'keys'` over `branches` slot 1 — distinct branch names carried by OK runs; the raw `lands` still count every OK land step), flags (land / stuck / reasons / slow), a runs-per-day chart (Runs + Failed, the previous window faded; totals: Runs with the delta, Landed in pp), the step **pipeline** (worktree → … → gc, each box the ok/failed count and the median, a step that only ever `skip`ped is hidden), failure-**reason bars** (the word a failed step carried), a speed chart (p95 per day against the goal, `delta_from_first` on the payoff line), the repos table (Runs, OK %, Failed, p95 sec, spark), a branches table with the raw source branch, a failing-steps console (newest first, the reason + error tail), thresholds | the unified journal `deploy.integrate` (the raw source `branch`/`branches` and the failed step's `reason` included) |
| Time (Usage, between Recipes and Retro) | the redesign (owner 20.12, model 32): a **verdict** line naming the first cut (`Cut next: <label> — <over> h above goal`), **five tiles** (counted hours + poll / subagent / human / land, each goal in data — `TOOL_STATS_TIME_GOALS` merged with `report_goals.json`), a **Needs attention** feed whose rules name the culprit heads (the over-goal category ranked by hours above goal), **hbars** of the category hours with goal marks and the previous window, a **stacked per-day** window chart (five groups + Rest, previous window faded), a **projects** table in metric mode (counted hours, biggest category, per-day sparkline, quiet projects in one line), a **heat map** of the top-ranked category by day×hour with three facts, the **ops** table with category tabs, a **background loops** table (long polling sessions shown apart), and the **knobs** row (goals read-only, Settings →). The donut, the hour-profile bars and the old note are retired | the Claude Code transcripts (`~/.claude/projects/*/*.jsonl`), read through `claude_session_transcript_index` and cached by device/inode/mtime/size + offset (`~/.cache/clacoto/stats-time.json`): the session's project is the **majority cwd** of its rows resolved to its repo (B1), and a cached raw label is re-resolved on read (B2); every `tool_use` closes at its `tool_result`, every gap between two rows belongs to one owner — see § 2.5 |
| Tests (Quality group) | the guard-rail page (redesign, owner 21.12, model 37): a verdict, four goal tiles (full runs OK ≥ 95 %, suite p95 ≤ 300 s — `stat:'p95'` over the `full` durations, memory vs cap — the worst run against the cap the record carried, `cap`, coverage ≥ 90 %), flags (test failures / memory / the suite slows / slot wait / coverage), a runs-per-day **stack by trigger** (a land run is full-suite or extension-only — the cross-tab the record's own `full` flag carries — plus precheck and manual; the nightly lane is an honest `planned` series, `fast` rides the totals, never a fourth bar), a suite-speed chart (median + p95 lines with the goal ref), a `planned` block for the fast-vs-full bar (the narrowed run journals no duration of its own), a memory **gauge** (the tallest run per repo against the MemoryMax that run ran under; no cap recorded → against 3,072 MiB, the bar says so), slowest-test median bars, the repos table, the failing-run console (newest first), the slot widget, thresholds | the unified journal `tests.run` / `tests.memory` / `tests.coverage` events (+ the `deploy.integrate` test-step backfill); coverage is counted from the repo's own `.py` tree; the repo of a row or of a root is the
checkout rule's answer, never the folder name (a tool floor is its repository, not a repo of its
own), and each repo's last snapshot CARRIES forward over the days it was not re-recorded (owner
20.12) — the daily percent divides one stable repo set; partial and `--fast` runs keep their wall
times too (`tool_durs.partial` / `tool_durs.fast`) |
| Code lint (Quality group) | the guard-rail page (redesign, owner 21.12, model 37): a verdict, tiles (carried debt with the delta from the window start, fresh repos — projects whose rows still carry a stamp of the last day, `calc:'fresh_repos'`, biggest rule — `agg:'top_share'` folding the `rule|repo` keys onto the rule, the lint-stop rule `planned`), flags (stale rules / a rule the stop would cut / debt / repo grew), the carried-debt stack split by repo (`series_by` over `lint_debt_total`, the legend's window sums labelled by `sum_note` — debt summed over days (area), not the current debt; the current debt is the Lint debt now tile and the `Debt now` totals row, `agg:'last'`), the payoff line (`delta_from_first` — fixed lines vs new ones), rule bars (top 12 by the last value), the repos table (debt, the last lint seen, `last_seen_of`), a `planned` block for the stop rule, thresholds | `lint.debt` events (the latest snapshot per rule, the original measured stamp carried forward over quiet days) + the lint rule registry read-only |

The terminal summary (`tool_stats_summary`) prints twelve KPI lines with deltas against the previous
equal interval — runs, failures (rc!=0), searches, hit rate, followed-by-a-run, sessions, recipes
shown/run, zero-result searches, not-found events, gate denies, converted percent, tokens in/out —
then the HTML path. A delta reads **`—`** when the previous interval carries **no data at all** for
that section (there is nothing to compare against — not a "new" metric); it reads **`new`** only when
the section did carry data before but this metric itself is new (was 0, now > 0). The page's KPI
chips mirror this: `—` for an empty previous interval, `new` for a genuinely new metric.
"Followed by a run" means a
launch of a top hit within the `TOOL_USAGE_WINDOW_MIN` minutes' window after the search; it is
decided at collect time and bucketed by the search day. "Failures" counts runs with `rc != 0`.
"Gate denies" counts `deny` verdicts only — a `cancel_once` is the gate's one cancel of an
episode, not a deny (model 34; it rides the Cancel-once line); "Converted" is the share of denies that a
search then a pass converted (below); "Tokens in/out" is the uncached input plus cache-creation over
the output (the page no longer draws token charts — owner 19.12; the terminal line stays).

**Gate effectiveness.** A deny is *converted* when a search (`find.show`) follows it in the same
session within `TOOL_STATS_GATE_WINDOW_MIN` (10) minutes and then the same action passes — an explicit
`allow` of the same gate on the same key, or a successful run (`rc=0`) of a tool the search surfaced —
within 10 minutes of the search. A silent gate pass writes no `gate.decision`, so the successful-run
branch is what makes a find-first conversion observable. The funnel buckets by the deny's day, and since 20.12 it also counts per GATE: each row of
`gates` carries `[deny, ask, cancel, allow, valve, searched, converted, followed]`, and every
base gate declares what it ASKS the agent to do (`CLACOTO_HOOK_CHECKS` `asks`/`follow`): `search`
(a find.show inside the window answers it), `retry` (the same action passes after), or the token
of the tool the gate redirects to (a clean run of it inside the window — `tests_sandbox`,
`deploy_integrate`, the outcome's `tool_find --note` command). A gate with no declared follow —
a plugin gate until its owner declares one — shows silence, never a 0 % score.
"Valve right after deny" flags an `allow` released by a valve within 10 minutes of a deny of the same
gate in the same session — a false-positive signal (the gate was released, not heeded). Budget
overruns count `hook.timing` events whose `total_ms` exceeded `budget_ms`; record-cap cuts count
checks skipped with a "stopped over the … ceiling" reason.

**Tokens.** The token page is gone (owner 19.12) — the collector stays, because the terminal
`Tokens in/out` line reads it: its buckets ride in the model's `feeds` (`feeds['tokens']`), data no
page draws. The collector (`tool_stats_tokens`) reuses `claude_session_transcript_index` and counts
only the four `message.usage` numbers per assistant row, deduplicated by `message.id` — it never reads
or stores prompt or answer text. An on-disk cache (`~/.cache/clacoto/stats-tokens.json`) keyed by each
transcript's device/inode/mtime/size skips unchanged files and reads grown files from the last offset,
so `cct stats` stays fast over a large transcripts tree. The hook overhead share pairs each session's
`hook.timing` `total_ms` against its wall span (transcript last write minus first entry), spread over
active days in proportion to the day's tokens; only sessions with a transcript contribute.

**Search outcomes.** The classifier (`tool_find_outcome`) is read-only: it derives each find's outcome
from the usage runs (the Tools source) and the transcript's next assistant actions, and persists no
learned store. It reuses `claude_session_transcript_index` and keeps a transcript **parse cache**
(`~/.cache/clacoto/stats-outcomes.json`) keyed by device/inode/mtime/size — categories, timestamps
and tool_use line byte offsets only, the same discipline as the token cache, so an unchanged
transcript is not read again; window actions seek those offsets rather than rereading the file. A Bash
command is inspected only to tell cct/clacoto and dsh-board from ordinary shell work; the command text
is never stored. Only the sessions that have a find are read.

### 2.5 Time — where the session clock goes

The Time section is the one page that reads the transcripts for their **timestamps**, not their
tokens (`tool_stats_time`, on the same reader and the same cache discipline as the token feed).
Every tool call is measured `tool_use` → its `tool_result`; every gap between two consecutive rows
has an owner too. The result is one fixed, small set of categories (`TOOL_STATS_TIME_ORDER`):
`model` (thinking and writing between results), `human` (a turn's end → the next prompt, and an
`AskUserQuestion`), `tests` (pytest, `tests_.tests_sandbox`, `clacoto_tools.tests_`, phpunit/artisan test,
jest, `go test`, `npm test`), `land` (`deploy_integrate`, `git push`/`merge`/`rebase`/`worktree`/
`cherry-pick`/`tag`, `gh pr merge`, `gh run watch`, CircleCI), `subagent` (`Agent`/`Task`,
`dsh-board`, `job_output`/`job_kill`), `build` (pip/uv/npm/composer install, docker build, make,
cargo, tsc), `files` (Read/Write/Edit/Glob/Grep), `web` (WebFetch/WebSearch, an http curl),
`shell` (every other Bash) and `other` (a tool the table says nothing about — the unknown, never
dropped).

**The classifier is a data table.** `TOOL_STATS_TIME_RULES` holds rows
`(tool pattern, argument pattern, category)`, checked in order, FIRST MATCH WINS, over the tool name
and the head of its arguments (the command, the path, the query — never a body); nothing matched,
`other`. A new shape of work is a new row, and the widgets follow: the donut's slices, the day
chart's series and the hour profile's columns are generated from that table
(`TOOL_STATS_TIME_SERIES`/`TOOL_STATS_TIME_CATS`), so no page code names a category. The table is
pinned on fixtures in `tool_stats_time_test.py`; a rule change raises `TOOL_STATS_TIME_CACHE_V` so
the parse cache recomputes instead of serving half-old numbers.

**No second count of the same second.** One timeline is summed per session, so the categories are a
partition of the session's counted span, never a sum of overlapping intervals:

* parallel `tool_use` blocks in one assistant row **split** the gap to their results evenly;
* a **background task** (`run_in_background`, a `dsh-board wait`, a subagent) is credited only for
  the stretch the session actually blocked on it — the gap that closes at its `tool_result`, or the
  `<task-notification>` row that names its `tool-use-id` (which is how the wait finds the job's own
  category). Whatever the session did while the job ran is credited to that work instead;
* a subagent's own rows (`isSidechain`) are **skipped** — the parent's wait on the `Agent` tool is
  the one segment that counts them;
* a **session left open stops the clock**: a human wait counts up to `TOOL_STATS_TIME_WAIT_CAP`
  (30 min) per gap and the rest lands in `hr_wait` (nobody's work), so `hr_total` is the time the
  session spent and the "Left open" tile is the honest remainder. Two sessions open at once each
  count their own clock — the tile reads SESSION hours.

**The buckets** are per day×project, additive: `hr_<category>` hours, plus `hr_total`, `hr_active`
(the counted time without the human wait), `hr_wait`, and `hr_loop` / `loops` for watcher sessions.
A session is a **background loop** when it counted at least six hours and at least 70 % of that was
`poll`: it leaves the lead metrics, the heads, ops, profile and sessions, lands in `loops_map` and is
shown on the Time page apart, because a watcher is not work the owner cut. `heads` is the per-day
top-five `<category>|<normalised head>` map (more on the item metadata) naming the command behind a
category; `TOOL_STATS_TIME_CACHE_V` is 10 because `cwds` and `heads` joined the parse cache. `tool_durs` carries the measured `land`
and `tests` op seconds, so the median land tile is a duration quantile exactly like the Tools page's
median run time. The item maps keep their column meaning across days: `profile` is hour-of-day
(`'00'`…`'23'`) → the tuple of `TOOL_STATS_TIME_ORDER` in hours — **the shape a 24h window reads**
(the window card reuses it rather than inventing a second one) — and `ops` is one operation →
its seconds, with the static meta (when, project, category, command head, session) in `items`. Ops
are capped to the `TOOL_STATS_TIME_OPS_KEEP` longest of the window; each transcript keeps
`TOOL_STATS_TIME_OPS_PER_SESSION`.

**Privacy.** Timestamps, tool names, category seconds and a 72-character command head — no prompt
text, no answer text, no command body, no file content; `--hide-queries` reduces the heads to top
words like every other text widget.

**Widget kinds.** A closed taxonomy is coloured by TAXONOMY SLOT, not by verdict, so the layout
carries a categorical ramp (`--cat-7`…`--cat-10`, theme-aware like the rest) and one category keeps
its colour in the hbars, the day stack and the heat map. The Time spec now uses the generic `hbars`,
`heatmap`, `pipeline`, `hourstrip`, `checklist` and `knobs` contracts from the kit — the base names
no widget of a page and the renderer only dispatches the type. A stacked `timeseries` may name an
item map (`series_items: {slot, top}`) to draw one series per top key — the plugin's per-model day
chart, with the model names in the map metadata rather than in the renderer. Goals are data: `time_poll` ≤ 10,
`time_subagent` ≤ 20, `time_human` ≤ 30, `time_land` ≤ 5, and tests / shell / build / vcs ≤ 5, each
with an amber value at 1.5×, merged with the per-installation `report_goals.json`
(`tool_stats_overview_goals`).

 — since 20.12 every step
row of one `deploy_integrate` call shares the writer's `run` id and the rows group by it, so
back-to-back integrations of one repo are as many runs as there were calls; legacy rows written
before the id keep the gap rule (consecutive steps within `TOOL_STATS_DEPLOY_RUN_GAP`, 600 s).
A failed step journals its machine reason code (`DEPLOY_INTEGRATE_REASONS`: `ref_expand`,
`pick_conflict`, `check_failed`, `timeout`, …) and one capped error tail line; the whole output
stays in the log file. A run is OK when no step failed. The **Lands** KPI counts successful
`land` steps. The payload carries the raw source `branch`/`branches`; old rows without them
still read, with an empty branch and no branch row. An extension land that ran its test step
against a base snapshot also carries `base_sha`, `base_branch` and `base_repo` on every step
event, so the report can say which base master the extension was tested against.
The integration loop never pushes by design and the payload carries no commit or pushed flag,
so pushed-vs-held cannot be derived from the journal — the report does not claim it (the former
"lands held (not pushed)" KPI was dropped as unfounded). A step that only ever `skip`ped (e.g. `lint`
when it is always skipped) is hidden from the steps table and contributes no duration.

Run time is shown as the **median** and **p95** (nearest-rank quantiles over the per-run durations),
not the mean — a few long-running commands (board waits and the like) dominate a mean and hide the
typical run. **Unmeasured durations are excluded**: a run stored with `sec == 0` (no timing recorded)
is not a zero-second run, so it never enters the quantile or a per-tool median; a tool/section with
nothing measured shows **`n/a`**, never a fake `0`. The Tools table and the top-tools bars carry each
tool's own median. The quantile is computed client-side over any interval from the per-tool duration
lists; `_tool_stats_quantile` mirrors the layout's `quantile` so the terminal and the page agree.

**Privacy for sharing.** The report is local (in `~/.cache`), so by default it shows the full journal
query texts in the console-style search log. `--hide-queries` produces a shareable page: query texts,
miss-step and recipe-task labels, the assembled-chain query texts, the candidate task/command texts
and the candidate search phrases (`searches`) reduce to their top words (letter tokens of length >= 4;
phrases that reduce to the same label merge their counts), and the
group keys are anonymized (a short hash). `--show-queries` is kept as a deprecated no-op alias (full
queries are now the default). Either way there is no prompt text, no command bodies, no miss
`context` (a human's last line) and no transcript text — the token feed carries counts only.
The header's window label shows the **selected interval** (`24h`, `7 d`, `30 d`, `90 d`, `all`), not
a fixed "window 90 d"; the real collected span rides in the label's tooltip (`collected window: N d`,
for `all` the number of days from the first event to today). `24h` is the ROLLING last 24 hours, not
the calendar day (the old `Today`): the model carries hour buckets beside the day ones (§7), a 24 h
selection reads them, so an x-axis names its hours (`HH:00` ticks, sparse) instead of repeating one
date, and a per-run chart labels its bars with the reader's local `HH:MM`. The `7d`/`30d`/`90d`
windows keep per-day buckets (`MM-DD` ticks). On the `30 d` / `90 d` / `all` intervals a
timeseries starts its x-axis at the **first day that carries data** in the interval (leading all-zero
days are trimmed) and notes `data since <date>` — an empty leading stretch is not drawn as a flat zero
line. The sidebar background runs the full page height.

The legacy hook report (`tool_stats_report`, markdown) keeps its own sections: Statistics, Tools,
Weak and empty searches, Recipes (with a tool chain in the hook's coloring), Not found, By day.

## 3. The scope: whose events

Historically the journal's records carry no `cwd`: a search is written with a sub-package's label
(`tool_find_steps` — not a project), a launch — with an owner's label. Therefore the scope is built
in three layers:

1. **The new records** carry a `cwd` (`tool_usage_log` writes it for `find` and `run`) — the `cwd` is
   resolved to a project: its **git top-level**, with a linked worktree mapped to its **main**
   repository through the git common dir (so `…/<project>/.claude/worktrees/<card>` counts into
   `<project>`, not into a basename like `dsh-stats-…-7df5`). The resolution is cached per `cwd`.
   A synthetic temp `cwd` (`/tmp`, `/var/tmp`, a `pytest-of-*`/`pytest-N` folder) is **dropped** from
   the usage buckets entirely — it is test scaffolding, not a project; a `cwd` inside the collection
   root is never dropped (the report's own subject stays). Journal (hook/deploy) events from a
   synthetic `cwd` are kept under `(unknown)` — they are real machine work.
2. **A map of sessions**: `session → cwd` from `recipes.jsonl` plus `claude_session_transcript_cwd`
   (a slug match, without reading the content — a hook is obliged to be fast). Covers searches
   without a `cwd`; the mapped `cwd` goes through the same resolution.
3. **A label**: for launches the label is the `cwd`'s owner at the moment of launch, we believe it
   first; for searches the label is unreliable and stays as the last layer. A **search** whose label
   resolves through neither a `cwd` nor the session alias, and whose bare label is no real project
   name in the window (`_tool_stats_real_projects`), is dropped as synthetic (`_tool_stats_find_noise`)
   — the machinery's bench/probe labels (`tool_find`, `tool_find_steps`) and unattributable legacy
   labels. A legacy label the session alias resolves (e.g. `old-label` → its session's project) stays.

The project's root: an explicit `--root`/`--project`, else the git top from cwd. The model collects
all projects at once; `--project` narrows the collection, and the page's project filter narrows the
embedded buckets client-side. The Projects table hides rows with zero runs **and** zero searches.

## 4. Files and formats

| What | Where | Notes |
|-----|-----|------------|
| terminal | the CLI's stdout | twelve KPI lines with deltas (`tool_stats_summary`) and the `HTML: <path>` line; `--json` prints the model instead; `--quiet` prints nothing |
| Stable HTML | `~/.cache/clacoto/report/stats.html` | the machine-wide report the default `cct stats` answers from; the self-refresh keeps it current (§ 8). `tool_stats_report_path()` returns this path for extensions |
| Stable model | `~/.cache/clacoto/report/stats.json` | the embedded model `{version, meta, days, sections}`; its mtime is the freshness stamp (1 h TTL). `about.html` is copied beside it when the layer ships the page |
| HTML | `stats-<YYYYMMDD-HHMM>.html` in the reports dir; `--html FILE`; `--out` | a self-contained app shell: inline CSS/JS/SVG, the model embedded as JSON, a left grouped menu with `#section` hash routing, a top bar with the interval switcher, the compare toggle and the project filter, light/dark tokens plus a manual theme toggle, print rules that show every section. No external libraries or CDN |
| markdown | the hook's stderr | the legacy `tool_stats_report` (header `# Tools — <project> — over N d.`) |
| The engine | an installed page renderer (declared in the entry-point group `clacoto.stats_renderer`) | the registration carries a page writer, a legacy card renderer and a console CLI name; today the page lives in the **clacoto-dashboard** extension (`report_/report.py`): `report_model_html(model, layout='')` — the live page; `report_html(data, layout='')` — the legacy card shape adapted onto static widgets of the same layout; `report_fill(page, tokens)` — a `{{NAME}}` substitution with a leftover check; chains — `report_chain_html/plain`; the `clacoto-dashboard` CLI with `--example`/`--example-model` (§ 7). The base reaches it through `tool_stats_render_page` / `tool_stats_render_legacy_html`, which call the renderer discovered by `clacoto.clacoto.clacoto_stats_renderer` — no extension name in the base |
| PDF | `--pdf FILE`; a hook's `pdf` | `pdf_.pdf_.pdf_print_html` (a lazy import); the page's print rules show all sections. The reports dir is `.clacoto/report/` in a project (a `report/` row is added to `.clacoto/.gitignore`), else `~/.cache/clacoto/report/`. Overridden by `TOOL_STATS_REPORTS_DIR` (the environment, then `.env.local` and `.env` of the root; a relative value — from the root). In a project the directory is visible deliberately: snap browsers (Firefox) do not open files from a hidden `~/.cache` |

On a file write failure the hook still prints the report: a file is an addition, not a condition.

## 5. Registration

| Place | What it does |
|-------|------------|
| `project/project_tools.py` dispatch | the `stats` built-in command runs `clacoto.tool_.tool_stats` and logs the run; the help line lists `stats` |
| `clacoto/clacoto_alias.py` | one `cct-command` row: `/tool-stats` → `cct stats` (the hook stays live); `docs/reference/alias_registry.md` is generated from the registry |
| `PROJECT_SETUP_HOOKS` in `src/clacoto/project/project_setup.py` | the `UserPromptSubmit` target of the hook dispatcher `src/clacoto/clacoto/clacoto_hook.py`; optional |
| `project_.project_setup setup --claude-hooks` | appends the hook to a project's `.claude/settings.local.json` or, with `--claude-hooks=user`, into `~/.claude/settings.json`; a merge without duplicates |
| `~/.claude/settings.json` | a manual global registration: the command — an absolute path to the hook; ⚠ outside the repository, moved only together with the host |

## 6. Code

```python
from clacoto.tool_.tool_stats import tool_stats_model, tool_stats_summary, tool_stats_render_page

model = tool_stats_model(days=90, project='')      # {version, meta, days, sections}
print(tool_stats_summary(model, '30d'))            # the KPI lines with deltas
path = tool_stats_render_page(model)               # the page via the dashboard; '' when not installed
```

The legacy form still works (the hook uses it); the markdown stays in the base, the page is the
dashboard's:

```python
from clacoto.tool_.tool_stats import (tool_stats_collect, tool_stats_report,
                                      tool_stats_render_legacy_html)

data = tool_stats_collect(days=7, project='clacoto')   # totals/tools/weak/recipes/misses/daily
print(tool_stats_report(data))                        # markdown
html = tool_stats_render_legacy_html(data)            # the page via the renderer; '' when none
```

`tool_stats_render_page` takes the model; `tool_stats_render_legacy_html` takes a legacy collect
dictionary and forwards it to the renderer's card adapter. Both return `''`
when no page renderer is installed — the caller prints `TOOL_STATS_RENDERER_HINT`.

## 7. The report engine (in clacoto-dashboard)

The rendering engine lives in the dashboard extension; the base produces the model it consumes.
One layout serves two data shapes:

* **The report model** `{version, meta, days, hours, sections}` (`report_model_html`). `meta` carries
  the title/project/root/stamp, `mode` (`live` — per-day buckets with the interval switcher;
  `static` — stacked cards), the initial `interval` and the `projects` filter options; `days` are the
  ordered day labels; `hours` (model 21) the ordered local hour slots of the collected hour window
  (`YYYY-MM-DDTHH`, `TOOL_STATS_HOUR_BUCKETS` of them) — the rolling `24h` selection is their last
  24, and inside a section's `data` an hour bucket is a SIBLING key of the day keys, the same shape,
  so every bucket reader treats the two families alike; `'T' in key` tells them apart
  (`tool_stats_base_is_hour_key`), a selection is always one family, and a source without hour buckets
  honestly reads the calendar days the window touches (`_tool_stats_family_days`, mirrored by the
  page's `forSource`). A section is `{id, title, description, group, order, data, items, widgets}`
  (`description` — the one-line page summary the dashboard shows next to the title, model 17;
  plugins bring it through the §3.5 seam), optionally with a
  `layout` naming widget ids per slot — `{kind: 'chart-left-stack-right', left, left_below?, right?,
  below?}` puts one compact chart left (cards named in `left_below` stack under it in both flows), a
  card stack right and full-width widgets below; the dashboard balances the two columns on wide
  content. A section also carries `containers` — its default page-constructor containers, in
  display order: `[{id, title, w, blocks}]` with a unique `id`, `w` in 12-column grid steps
  (default 12), `blocks` naming widget ids, and an empty `title` for a titleless frame; the base's
  sections ship their current areas as the default, the dashboard stores viewer changes under the
  `dashboard.layout.project` / `dashboard.layout.global` settings keys (JSON: per-project pages
  and shared pages) and keeps localStorage only as its offline cache. `data[day][project]`
  holds the day's additive metrics (sums, counts, session-id lists, per-item tuples, per-item
  duration lists); `items` the static item metadata; `widgets` the render specs. A timeseries
  series names either a `metric` or a `num`/`den` pair (a per-day **ratio**, pooled across the
  projects of the day before dividing so a percent is never summed across repos); a timeseries may
  also carry `refs` — dashed horizontal reference lines drawn at the interval **max** of named
  bucket metrics (the Tests page plots each full-suite run's `MemoryMax` cap and its 85 % look
  share this way). Both are data, never template code; a renderer that does not know an option
  draws the plain chart. The layout's JS
  aggregates any interval, unions sessions, merges item tuples, concatenates the duration lists and
  draws each widget — the Python `_tool_stats_aggregate` mirrors it so the terminal and the page
  do not drift. The console-log renderers (`searchlog`, `chainlog`, `execlog`) share one bucket pass
  (`mergeLog`) that sums the count columns but keeps the **latest** timestamp (a summed timestamp
  would be meaningless) and collects the projects.
* **The legacy card shape** (`report_html`): `kpis` + `cards` (table/bars/list), adapted onto
  static widgets of the same template so old consumers keep working.

The layout knows ten tokens: `TITLE`, `PROJECT`, `DAYS`, `ROOT`, `GENERATED`, `UPDATED`,
`REFRESH_META`, `PERIOD`, `FOOTER`, `MODEL_JSON`. `UPDATED` is the header's "updated HH:MM (date)"
line (from the collection epoch); `REFRESH_META` is a `<meta http-equiv="refresh" content="900">`
for a live page (empty for a static one) so the page re-reads itself every 15 minutes and a
background refresh shows without a manual reload. The model is embedded as JSON with `</` and `{{`
neutralized so a data string cannot close the script block or read as an unfilled token; the
renderers escape every text node at draw time. A widget spec names a `metric` (or `num`/`den` for a
rate, or `stat: median|p95` for a duration quantile), an `items` map, an optional `source` section
(the Overview's tiles and flags read their sections through it), an optional
`cap` (a table's top-N with a "show all" toggle), an optional `place: {h, fit}` (the renderer's
preferred grid height and its permission to size the card to its content instead of a fixed pane —
the Overview's verdict, health tiles, flags and projects table), an optional `filter: true` (a live filter box over
the table rows), an optional `tabs` (value tabs over one table field — `{key, all, order?, labels?}`
names the column/item field, the "everything" tab label, the tab order and the per-value labels; the
dashboard draws a tab strip in place of the table title, one tab per value in `order` plus any other
value present, each with its row count; the active tab narrows the rows, the filter box applies
within it, and the choice persists in `localStorage`), an optional `hide_zero_cols` (drop table
columns that are all zero, e.g. a step that
only ever skipped) / `hide_zero` (drop rows whose named metrics are all zero, e.g. a project with no
runs and no searches), an optional `hidden: true` (declare a pre-made block hidden by default — the
block and its data stay in the model and the page menu's **Add block** lists it by title and a
one-line description; the base uses it only for the planned blocks the visual review names as
low-value: `fast_cmp`, `stop_look`, `top_files`, `second_try`), and a `type` from the vocabulary. A duration stat with nothing measured renders
`n/a`; a KPI whose previous interval is empty renders a `—` chip. Big numbers render compact (1.66M,
9.1B) with the exact value in a `title` tooltip; the chosen interval/range/compare/project persist in
`localStorage` (as does a table's active tab) across the meta refresh so the view does not jump
back to the default.

```bash
clacoto-dashboard --example > data.json          # the legacy card shape
clacoto-dashboard --example-model > model.json   # the report model shape
clacoto-dashboard --data model.json --out report.html
clacoto-dashboard --data data.json --layout my_layout.html
```

The CLI detects a `sections` key and renders through the model path, otherwise the card path.
`report_fill(page, tokens)` is the same `{{NAME}}` substitution separately: by it any layout is
filled by whoever needs a single token.

## 8. The cached report and self-refresh

The default machine-wide `cct stats` answers from a stable cache, not a fresh collection:

* **Stable outputs.** `~/.cache/clacoto/report/stats.html` + `stats.json` (the model, with a
  `version` field). `tool_stats_report_path()` returns the HTML path for extensions (a menu button,
  a link) without recollecting. `cct stats` reads `stats.json` when it is younger than
  `CLACOTO_STATS_CACHE_TTL_S` (3600 s = 1 h) and its `version` matches; otherwise it recomputes.
  `--refresh` forces a recompute; `--quiet` prints nothing (the background use). A per-project
  `.clacoto/report/` copy is written only with `--out` (bare — a dated file; or an explicit path).
* **Filtered requests keep the legacy path.** `--project`, `--root`, `--days`, `--hide-queries`,
  `all`, or a window wider than 90 days collect fresh and write a dated file to the reports dir;
  they never overwrite the machine-wide cache.
* **Self-refresh on the prompt.** A `record` check of the hook dispatcher
  (`hooks/claude_hook/claude_hook_stats_refresh.py`, the `UserPromptSubmit` row) calls
  `clacoto.clacoto.clacoto_stats_cache.clacoto_stats_cache_tick` on every prompt. The common case is
  one `stat` of `stats.json`'s age (about a millisecond) and an immediate answer — it never holds
  the prompt. When the model is older than an hour and no fresh lock stands, it spawns a DETACHED
  low-priority child (`nice`, `start_new_session`, stdin from `/dev/null`, stdout/stderr into a small
  `refresh.log`) running `python -m clacoto.tool_.tool_stats --refresh --quiet`, and returns at once.
  The child recollects, rewrites the stable outputs atomically (tmp + rename) and releases the lock.
  That child runs under the **hook interpreter** (`/usr/bin/python3` with the plugin floors on
  `PYTHONPATH`), where extensions are Claude Code plugins, not pip dists — so extension sections are
  discovered through the committed `.clacoto/stats_sections.json` **sidecar** (`docs/guide/extension_sections.md` §3), not entry points; without it the Subagents/Retro/Sessions sections would vanish from the
  hourly refresh while still showing in a pip-installed `cct stats`.
* **The lock.** `~/.cache/clacoto/report/stats.lock` is taken atomically (`O_CREAT|O_EXCL`) and
  carries the refresher's pid; a second tick sees a fresh lock and does not spawn again. A lock
  older than `CLACOTO_STATS_LOCK_STALE_S` (900 s = 15 min) is a crashed refresher's — the next tick
  takes it over. The spawn never happens under `CLACOTO_STATS_REFRESH=0` (the off switch), the probe
  mark (`CLACOTO_USAGE_PROBE=1` — a smoke/deploy check) or a pytest run.
* **The page keeps itself current.** The header reads "updated HH:MM (date)"; a live page carries a
  15-minute meta refresh, so a background refresh shows on its own. The chosen interval, range,
  comparison and project persist in `localStorage` across that reload.
* **"About Clacoto" link.** On every refresh `docs/reference/clacoto_about.html` of the installed layer (a
  page another card owns) is copied to `~/.cache/clacoto/report/about.html` and linked relatively
  from the menu. The wheel does not ship `docs/`, so the source may be absent — then `meta.about`
  is false and the menu item hides; the refresh never breaks.

```python
from clacoto.tool_.tool_stats import tool_stats_report_path, tool_stats_cached_model, tool_stats_refresh

path = tool_stats_report_path()          # ~/.cache/clacoto/report/stats.html (for an extension)
model = tool_stats_cached_model()        # the fresh cached model, or None when stale/missing
model = tool_stats_refresh()             # force a recompute and rewrite the stable outputs
```

## Pitfalls

1. **The old search records have no `cwd`** — the scope holds on the map of sessions; a session
   without a record in `recipes.jsonl` and without a transcript does not get into the scope.
2. **A search's label is not a project**: `tool_find_steps` is written from a sub-package, not from
   the root; the map of sessions stands above the label.
3. **Privacy**: the report is local, so by default the model carries the full journal query texts (the
   console search log shows them); `--hide-queries` reduces query texts to top words (length >= 4) with
   the group keys anonymized for a shareable page (`--show-queries` is a deprecated no-op alias). Either
   way no prompt text, no command bodies, and the miss `context` (a human's last line) is dropped.
4. **The grouping of misses is textual** (case, spaces, punctuation): synonyms are different
   strings, the number of repeats is honestly understated, as a lower edge.
5. **A PDF requires Chrome** on the host; without it `--pdf` falls in `pdf_print_html`.
6. **A hook's exit 2** means "the input is consumed": the orchestrator appends
   `Original prompt: <text>` to the stderr block.
7. **The home may be read-only** (containers, CI): a report's write degrades to an empty path, the
   report is printed in the terminal.
8. **Data enter the page escaped**: the model rides as JSON (with `</` and `{{` neutralized) and the
   renderers escape every text node. Need an HTML insert — a static table cell `{'html': fragment}`
   is the one pass-through, the caller owns its safety; otherwise edit the layout.
9. **A leftover `{{` after a substitution is a `ValueError`**, not a page with a hole: the layout
   asks for a token that is not in the data; the same catches accidental double brackets in the
   layout's own CSS/JS.
10. **The header's words are the layout's `TITLE` token**, not a data line: a report on another
    subject sets `meta.title` or edits a copy given by `--layout`.
11. **The page needs JavaScript** to draw the widgets (a `<noscript>` note says so); the data is
    always present in the source as JSON. The print path renders synchronously, so HTML→PDF works.
12. **The first tokens collection is the slow one**: a cold cache parses every transcript in the
    window once (the bytes filter skips non-usage lines); after that the mtime/size cache serves
    unchanged files and reads only appended bytes, so steady-state `cct stats` stays well under 5 s.
13. **A silent gate pass writes no `gate.decision`**: a find-first retry after a search passes
    quietly, so the funnel's "converted" also counts a successful run of a tool the search surfaced
    — otherwise the most common gate's conversions would be invisible.

## Check

```bash
PYTHONPATH=. python3 -m pytest -q src/clacoto/tool_/tool_stats_test.py src/clacoto/tool_/tool_stats_tokens_test.py src/clacoto/clacoto/clacoto_stats_cache_test.py hooks/claude_hook/claude_hook_stats_refresh_test.py hooks/claude_hook/claude_hook_tool_stats_test.py
cct stats 7d | head                                  # a live run against the stable cache
cct stats --refresh --quiet                          # force the machine-wide recompute (background form)
PYTHONPATH=. python3 -c "from clacoto.tool_.tool_stats import tool_stats_model; import json; json.dumps(tool_stats_model(days=7))" && echo model intact
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo       # prose before a commit
```

The page itself is accepted in the dashboard repository against `docs/rule/frontend_check.md`:
numbers from the DOM against `--json`, geometry at three widths, frames in both themes, the console
clean. The dashboard's golden-render guard pins the page byte-for-byte against the pre-split base.
