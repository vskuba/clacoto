# Tool Report — one extensible HTML layout; the first consumer is the tools' statistics

> `src/clacoto/tool_/tool_report.py` turns a report dictionary into a ready, self-contained HTML
> page through the single layout `src/clacoto/project/report/tool_report.html`. The layout is an
> app shell: the report model is embedded as JSON and the widgets are drawn client-side, so the
> interval, the comparison with the previous interval and the project filter switch without
> regeneration. The first consumer is `src/clacoto/tool_/tool_stats.py`: the `usage.jsonl` journals
> (searches and launches), `recipes.jsonl` (what was shown) and `missing.jsonl` (what was not found)
> plus the inventory are collected once over a 90-day window into per-day buckets per section. The
> short entry is `cct stats`; the terminal prints a handful of KPI lines with deltas and the HTML
> path, the full picture lives in the page. The `/tool-stats` hook command keeps working and answers
> a human without a single token of the model.

## 1. When to call it

When you need the whole picture: what from the inventory is actually launched, which searches are
weak or empty, what was shown and not launched, what was searched repeatedly, how the projects
compare. Not for one question — for it there are neighboring CLIs (`tool_usage.md`, `tool_find.md`
§6.6, `tool_missing` §6.7); `cct stats` is the general overview.

```bash
cct stats                       # 30 days, all projects: KPI lines + the HTML report path
cct stats 7d                    # a week; also today, 30d, 90d, all
cct stats all --open            # the whole journal, open the page in the browser
cct stats 30d --project clacoto # one project (the page filter narrows further, client-side)
cct stats --since 2026-12-01 --until 2026-12-10   # a custom range
cct stats --json                # the collected model as JSON, no HTML written
cct stats --show-queries        # embed full journal query texts (default: top words only)
cct stats --html out.html       # an explicit file; --pdf out.pdf prints PDF (Chrome is needed)
```

The same entry as a module: `PYTHONPATH=. python3 -m clacoto.tool_.tool_stats [interval] [flags]`.
`cct stats` is dispatched in `project/project_tools.py` and logs its run to the usage journal like
any other tool. The interval argument selects the terminal window and the page's initial selection;
the page itself switches Today / 7d / 30d / 90d / All / custom client-side over the embedded buckets.

A hook-command — the very same right in a Claude Code session, without tokens: the message
`/tool-stats`, `stats`, or «статистика инструментов» (the Russian phrase "tool statistics" — a live
trigger; a number of days and a format are allowed: `/tool-stats 30 pdf`) is printed to a human in
full through stderr, the input being thereby consumed (exit 2), the model is not called. The hook
keeps the legacy markdown/HTML/PDF path (`tool_stats_collect` → `tool_stats_report`/`tool_stats_html`);
`/tool-stats` is registered in the alias registry as the old entry of `cct stats`.

## 2. What is in the report

The live HTML report is a set of sections, each a list of widgets over per-day buckets. A section is
data plus a widget spec — never template code; a new section adds a collector and a spec, not a
renderer. The widget vocabulary is fixed: `kpi` (value + delta), `timeseries`, `bar` (top-N),
`table` (sortable), `list`, `funnel` — one renderer each in the layout.

| Section | Widgets | What fills it |
|--------|---------|-------------|
| Overview | KPI tiles (runs, failures, searches, hit rate, sessions, recipes shown/run, not found), an activity timeseries | the usage journal + the recipe and miss journals, per day |
| Tools | runs / unique / failures / median-run-time / p95-run-time KPIs, layer-vs-project bars, runs-per-day timeseries, top tools (with each tool's median) and top failures bars, a sortable all-tools table with a median-sec column | run events + per-run durations; the layer flag from the inventory modules |
| Search | finds / hit-rate / followed / zero KPIs, a search funnel, a searches-per-day timeseries, a zero-result list, not-found KPIs and a miss table | find events (probes excluded) + `missing.jsonl` |
| Recipes | shown / saved / run / new KPIs, a recipes-per-day timeseries, a sortable recipe table | `recipes.jsonl` + recipe runs |
| Hooks & gates | fires / denies / asks / cancel-once / valves / budget-overruns / record-cap-cuts / converted / valve-after-deny / stray-facts KPIs, an effectiveness funnel (denies → searched → converted), a fires-and-denies timeseries, fires-per-event bars, sortable event/check tables with p50/p95 ms columns, a gate-verdict table, a valves bar and a stray-facts table | the unified journal `hook.timing`, `gate.decision`, `gate.stray_file` (+ `find.show`/`tool.run` for the funnel) |
| Tokens & performance | input / output / cache-read / cache-creation / hook-overhead-share / sessions KPIs, a tokens-per-day timeseries, top-sessions and tokens-per-project bars, a sortable per-session table | the Claude transcripts (`message.usage`, counts only, deduped by `message.id`) + `hook.timing` for the overhead share |
| Deploy / integrate | runs / ok-runs / failed-runs / held-lands / steps-ok / steps-failed KPIs, a runs-per-day timeseries, runs-per-repo bars, sortable repo and step tables with p50/p95 sec columns | the unified journal `deploy.integrate` |
| Projects | runs-per-project bars, a sortable per-project table (runs, searches, hit rate, failures, recipes, not found) | the overview buckets rolled up by project |

The terminal summary (`tool_stats_summary`) prints twelve KPI lines with deltas against the previous
equal interval — runs, failures (rc!=0), searches, hit rate, followed-by-a-run, sessions, recipes
shown/run, zero-result searches, not-found events, gate denies, converted percent, tokens in/out —
then the HTML path. "Followed by a run" means a
launch of a top hit within the `TOOL_USAGE_WINDOW_MIN` minutes' window after the search; it is
decided at collect time and bucketed by the search day. "Failures" counts runs with `rc != 0`.
"Gate denies" counts `deny` + `cancel_once` verdicts; "Converted" is the share of denies that a
search then a pass converted (below); "Tokens in/out" is the uncached input plus cache-creation over
the output (cache reads are shown separately in the HTML).

**Gate effectiveness.** A deny is *converted* when a search (`find.show`) follows it in the same
session within `TOOL_STATS_GATE_WINDOW_MIN` (10) minutes and then the same action passes — an explicit
`allow` of the same gate on the same key, or a successful run (`rc=0`) of a tool the search surfaced —
within 10 minutes of the search. A silent gate pass writes no `gate.decision`, so the successful-run
branch is what makes a find-first conversion observable. The funnel buckets by the deny's day.
"Valve right after deny" flags an `allow` released by a valve within 10 minutes of a deny of the same
gate in the same session — a false-positive signal (the gate was released, not heeded). Budget
overruns count `hook.timing` events whose `total_ms` exceeded `budget_ms`; record-cap cuts count
checks skipped with a "stopped over the … ceiling" reason.

**Tokens.** The collector (`tool_stats_tokens`) reuses `claude_session_transcript_index` and counts
only the four `message.usage` numbers per assistant row, deduplicated by `message.id` — it never reads
or stores prompt or answer text. An on-disk cache (`~/.cache/clacoto/stats-tokens.json`) keyed by each
transcript's device/inode/mtime/size skips unchanged files and reads grown files from the last offset,
so `cct stats` stays fast over a large transcripts tree. The hook overhead share pairs each session's
`hook.timing` `total_ms` against its wall span (transcript last write minus first entry), spread over
active days in proportion to the day's tokens; only sessions with a transcript contribute.

**Deploy.** A run is a batch of `deploy.integrate` step events of one repo (consecutive steps within
`TOOL_STATS_DEPLOY_RUN_GAP`, 600 s); it is OK when no step failed. The integration loop never pushes by
design, so every successful `land` step counts as a held push (held for the human to push).

Run time is shown as the **median** and **p95** (nearest-rank quantiles over the per-run durations),
not the mean — a few long-running commands (board waits and the like) dominate a mean and hide the
typical run. The Tools table and the top-tools bars carry each tool's own median. The quantile is
computed client-side over any interval from the per-tool duration lists; `_tool_stats_quantile`
mirrors the layout's `quantile` so the terminal and the page agree.

**Privacy for sharing.** By default the page carries no full query texts: zero-result queries become
a top-words list (letter tokens of length >= 4 with counts), and miss-step / recipe labels are reduced
to their top three words, with the group keys anonymized (a short hash). `--show-queries` embeds the
full journal query texts instead. Either way there is no prompt text, no command bodies, no miss
`context` (a human's last line) and no transcript text — the tokens section carries counts only.
The header's `window N d` is the real collected span (for `all`, the
number of days from the first event to today, not 0).

The legacy hook report (`tool_stats_report`, markdown) keeps its own sections: Statistics, Tools,
Weak and empty searches, Recipes (with a tool chain in the hook's coloring), Not found, By day.

## 3. The scope: whose events

Historically the journal's records carry no `cwd`: a search is written with a sub-package's label
(`tool_find_steps` — not a project), a launch — with an owner's label. Therefore the scope is built
in three layers:

1. **The new records** carry a `cwd` (`tool_usage_log` writes it for `find` and `run`) — an event
   belongs to a project if the `cwd` is under the root or its basename equals the short name.
2. **A map of sessions**: `session → cwd` from `recipes.jsonl` plus `claude_session_transcript_cwd`
   (a slug match, without reading the content — a hook is obliged to be fast). Covers searches
   without a `cwd`.
3. **A label**: for launches the label is the `cwd`'s owner at the moment of launch, we believe it
   first; for searches the label is unreliable and stays as the last layer.

The project's root: an explicit `--root`/`--project`, else the git top from cwd; a worktree
`…/<project>/.claude/worktrees/<name>` is raised to `…/<project>` so that sessions from a worktree
are counted into the main project. The model collects all projects at once; `--project` narrows the
collection, and the page's project filter narrows the embedded buckets client-side.

## 4. Files and formats

| What | Where | Notes |
|-----|-----|------------|
| terminal | the CLI's stdout | twelve KPI lines with deltas (`tool_stats_summary`) and the `HTML: <path>` line; `--json` prints the model instead |
| HTML | `stats-<YYYYMMDD-HHMM>.html` in the reports dir; `--html FILE` | a self-contained app shell: inline CSS/JS/SVG, the model embedded as JSON, a left grouped menu with `#section` hash routing, a top bar with the interval switcher, the compare toggle and the project filter, light/dark tokens plus a manual theme toggle, print rules that show every section. No external libraries or CDN |
| markdown | the hook's stderr | the legacy `tool_stats_report` (header `# Tools — <project> — over N d.`) |
| The engine | `src/clacoto/tool_/tool_report.py` | `tool_report_model_html(model, layout='')` — the live page; `tool_report_html(data, layout='')` — the legacy card shape adapted onto static widgets of the same layout; `tool_report_fill(page, tokens)` — a `{{NAME}}` substitution with a leftover check; chains — `tool_report_chain_html/plain`; the CLI with `--example`/`--example-model` (§ 7) |
| PDF | `--pdf FILE`; a hook's `pdf` | `pdf_.pdf_.pdf_print_html` (a lazy import); the page's print rules show all sections. The reports dir is `.clacoto/report/` in a project (a `report/` row is added to `.clacoto/.gitignore`), else `~/.cache/clacoto/report/`. Overridden by `TOOL_STATS_REPORTS_DIR` (the environment, then `.env.local` and `.env` of the root; a relative value — from the root). In a project the directory is visible deliberately: snap browsers (Firefox) do not open files from a hidden `~/.cache` |

On a file write failure the hook still prints the report: a file is an addition, not a condition.

## 5. Registration

| Place | What it does |
|-------|------------|
| `project/project_tools.py` dispatch | the `stats` built-in command runs `clacoto.tool_.tool_stats` and logs the run; the help line lists `stats` |
| `clacoto/clacoto_alias.py` | one `cct-command` row: `/tool-stats` → `cct stats` (the hook stays live); `docs/alias_registry.md` is generated from the registry |
| `PROJECT_SETUP_HOOKS` in `src/clacoto/project/project_setup.py` | the `UserPromptSubmit` target of the hook dispatcher `src/clacoto/clacoto/clacoto_hook.py`; optional |
| `project_.project_setup setup --claude-hooks` | appends the hook to a project's `.claude/settings.local.json` or, with `--claude-hooks=user`, into `~/.claude/settings.json`; a merge without duplicates |
| `~/.claude/settings.json` | a manual global registration: the command — an absolute path to the hook; ⚠ outside the repository, moved only together with the host |

## 6. Code

```python
from clacoto.tool_.tool_stats import tool_stats_model, tool_stats_summary, tool_stats_write

model = tool_stats_model(days=90, project='')      # {version, meta, days, sections}
print(tool_stats_summary(model, '30d'))            # the KPI lines with deltas
path = tool_stats_write(model)                     # the self-contained HTML page, returns the path
```

The legacy form still works (the hook uses it):

```python
from clacoto.tool_.tool_stats import tool_stats_collect, tool_stats_report, tool_stats_html

data = tool_stats_collect(days=7, project='clacoto')   # totals/tools/weak/recipes/misses/daily
print(tool_stats_report(data))                        # markdown
open('out.html', 'w').write(tool_stats_html(data))    # the same layout, static cards
```

`tool_stats_html` accepts both shapes: a model (a `sections` key) goes through
`tool_report_model_html`, a legacy collect dictionary through the card adapter.

## 7. The report engine

One layout serves two data shapes:

* **The report model** `{version, meta, days, sections}` (`tool_report_model_html`). `meta` carries
  the title/project/root/stamp, `mode` (`live` — per-day buckets with the interval switcher;
  `static` — stacked cards), the initial `interval` and the `projects` filter options; `days` are the
  ordered day labels; a section is `{id, title, group, order, data, items, widgets}`. `data[day][project]`
  holds the day's additive metrics (sums, counts, session-id lists, per-item tuples, per-item
  duration lists); `items` the static item metadata; `widgets` the render specs. The layout's JS
  aggregates any interval, unions sessions, merges item tuples, concatenates the duration lists and
  draws the six widgets — the Python `_tool_stats_aggregate` mirrors it so the terminal and the page
  do not drift.
* **The legacy card shape** (`tool_report_html`): `kpis` + `cards` (table/bars/list), adapted onto
  static widgets of the same template so old consumers keep working.

The layout knows eight tokens: `TITLE`, `PROJECT`, `DAYS`, `ROOT`, `GENERATED`, `PERIOD`, `FOOTER`,
`MODEL_JSON`. The model is embedded as JSON with `</` and `{{` neutralized so a data string cannot
close the script block or read as an unfilled token; the renderers escape every text node at draw
time. A widget spec names a `metric` (or `num`/`den` for a rate, or `stat: median|p95` for a duration
quantile), an `items` map, an optional `source` section (the Projects rollup) and a `type` from the
vocabulary.

```bash
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --example > data.json          # the legacy card shape
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --example-model > model.json   # the report model shape
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --data model.json --out report.html
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --data data.json --layout my_layout.html
```

The CLI detects a `sections` key and renders through the model path, otherwise the card path.
`tool_report_fill(page, tokens)` is the same `{{NAME}}` substitution separately: by it any layout is
filled by whoever needs a single token.

## Pitfalls

1. **The old search records have no `cwd`** — the scope holds on the map of sessions; a session
   without a record in `recipes.jsonl` and without a transcript does not get into the scope.
2. **A search's label is not a project**: `tool_find_steps` is written from a sub-package, not from
   the root; the map of sessions stands above the label.
3. **Privacy**: by default the model carries tool names and counts only — query texts are reduced to
   top words (length >= 4) and the group keys anonymized; `--show-queries` embeds the full journal
   query texts. Either way no prompt text, no command bodies, and the miss `context` (a human's last
   line) is dropped, so the page may be shared.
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
PYTHONPATH=. python3 -m pytest -q src/clacoto/tool_/tool_stats_test.py src/clacoto/tool_/tool_stats_tokens_test.py src/clacoto/tool_/tool_report_test.py hooks/claude_hook/claude_hook_tool_stats_test.py
cct stats 7d | head                                  # a live run against ~/.cache
PYTHONPATH=. python3 -m clacoto.tool_.tool_report --example-model | python3 -m json.tool > /dev/null && echo model intact
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo       # prose before a commit
```

The page is accepted against `docs/frontend_check_rules.md`: numbers from the DOM against `--json`,
geometry at three widths, frames in both themes, the console clean.
