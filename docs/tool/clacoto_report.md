# clacoto_report — the base side of the stats report page

> One public facade for a dashboard-style extension: the versioned report model, the fixed
> action API, the section and renderer discovery, and the cached report's self-refresh. The
> page itself belongs to the renderer extension; the base only collects, folds and discovers.

Search: report facade public model, report action API, discover report renderer, report section fold, stats cache self-refresh

## 1. What it is for

Take this page when you **render the report** (read the model through `clacoto_report_model`,
call actions through `clacoto_report_action`), or when **a section or the page is missing**
(check discovery with the two modules below). A page user wants
[tool_report.md](tool_report.md); a section author wants
[../rule/extension_sections.md](../rule/extension_sections.md); the compatibility rule is
[../rule/ecosystem_versioning.md](../rule/ecosystem_versioning.md) §3.

## 2. Commands

| Task | Command |
|---|---|
| the report page and model | `cct stats [--days N\|--since DATE --until DATE] [--project P] [--json]` |
| force a fresh machine-wide model | `cct stats --refresh` |
| write the HTML elsewhere | `cct stats --html PATH` |
| open the HTML report in the browser | `cct stats --open` |
| also print the PDF report to a file | `cct stats --pdf PATH` |
| the facade's surface and schema | `python -m clacoto.clacoto.clacoto_report` |
| what sections are discovered | `python -m clacoto.clacoto.clacoto_stats_sections` |
| what renderer is discovered | `python -m clacoto.clacoto.clacoto_stats_renderer` |
| the cached report's files | `python -c "from clacoto.clacoto.clacoto_stats_cache import clacoto_stats_cache_paths; print(clacoto_stats_cache_paths())"` |

From Python: `clacoto_report_model(refresh=False, interval='', since='', until='', project='')`
answers `{version, meta, days, sections}`; `clacoto_report_jobs()` and
`clacoto_report_tokens()` read the fresh `meta.jobs` map and `meta.tokens` list straight from
their stores without rebuilding the model; `clacoto_report_schema_version()` says what this base
emits; `clacoto_report_sections_contract()` and `clacoto_report_sections()` describe the
section seam; `clacoto_report_reports_dir()` is where the page is written. The fixed actions
are the names in `CLACOTO_REPORT_ACTIONS` (`recipe.save`, `recipe.dismiss`, `usage.apply`,
`memory.forget`, `memory.edit`, `slots.set`, `decision.decide`); each has a named function and
`clacoto_report_action(name, cid, text)` dispatches through an explicit table, never a composed
lookup. Every action answers `{ok, message, path}` and is failure-soft.

```bash
cct stats --json
```

## 3. How it works

The base collects the model (`clacoto.tool_.tool_stats`), discovers installed sections through
the `clacoto.stats_sections` group and the plugin sidecar, and folds each into the one model
with a per-section time box; a section that raises, returns the wrong shape or overruns
degrades to one "unavailable" line. The page renderer is discovered separately through
`clacoto.stats_renderer` (or `.clacoto/stats_renderer.json`); the base calls its page writer
and never imports the extension by name. A filtered model request collects fresh; the default
machine-wide shape answers from `~/.cache/clacoto/report/stats.json`, and the `UserPromptSubmit`
tick refreshes it in a detached low-priority child when it is older than the TTL or than the
release that reads it (a model of the previous release misses what the new one adds). The lock and
the detached spawn live in `clacoto_background`, shared with the loop verdict worker. The tick is
two `stat` calls in the common case; the lock prevents two refreshers, and a stale lock is taken
over. The report is built by the plugin's released
environment, never by the older plugin copy an open session still holds. `CLACOTO_STATS_REFRESH=0` turns the spawn off; probes and tests never spawn.

## 4. Known problems

1. **`cct stats` prints a hint about no renderer** — no page extension is installed or its
   registration is broken. The terminal summary and `--json` still work; an explicit page
   request (`--html`, `--out`, `--open`, `--pdf`) prints the hint and exits `2`. Install the
   renderer or use `--json`.
2. **A section is missing from the page** — its `collect` raised, timed out or returned the
   wrong shape; the report carries one "unavailable" line naming the error class. Check the
   section with `python -m clacoto.clacoto.clacoto_stats_sections` and its own logs.
3. **The page shows an hour-old number** — the machine-wide model is cached; `cct stats
   --refresh` recomputes, or wait for the next prompt tick. A filter (`--project`, a custom
   range) collects fresh.
4. **Two refreshers or a stuck lock** — the lock is taken before the work and released by the
   child; a lock older than the stale window may be taken over. Check the lock file and the
   child's `refresh.log` under the cache directory; never delete a live child's lock.
5. **An action answers `{ok: False, message}`** — that is the contract, not a crash: the page
   shows the message. A malformed name is refused by the dispatcher and lists the valid
   actions.
6. **A new section does not reach the Overview** — the Overview folds the first KPI widget of
   each section; declare a `kpi` widget in the registration (see extension_sections).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          f5baf23c
clacoto_background 795950b6
clacoto_report 78d26d11
clacoto_stats_cache 5b3c3584
clacoto_stats_renderer 0355a0ca
clacoto_stats_sections 095bbb1b
-->
