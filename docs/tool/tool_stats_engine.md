# Tool Stats Engine — model shape, renderer contract and self-refresh

> The base owns collection, aggregation, the model and the cache; the renderer owns layout and
> client-side switching. This page is the engine contract behind [tool_report.md](tool_report.md):
> the model shape, the renderer tokens and widget spec, and the background refresh.

Search: stats report model shape, renderer contract, report layout containers, stats self refresh, report refresh lock, report cache paths

## 1. Purpose and commands

The hub is `tool_stats`: `tool_stats_model`, `tool_stats_summary`, `tool_stats_collect`,
`tool_stats_report`, `tool_stats_render_page`, `tool_stats_render_legacy_html`,
`tool_stats_report_path`, `tool_stats_cached_model`, `tool_stats_refresh`, `tool_stats_reports_dir`.
`tool_stats_base` holds the text, cwd, project-bucket and quantile helpers shared by the hub and
the collectors. `tool_stats_base_project_key` is the one function that turns a project bucket
label into its filter key (shared buckets to fixed slugs, a concrete name slugified), and the
model ships the pair for every bucket as `project_key_labels`. `_tool_stats_quantile` mirrors the layout's `quantile`, `_tool_stats_aggregate`
rolls up buckets, `forSource` picks the day family of a source, `tool_stats_kpi_value` renders one
tile value and the plugin's `kpiCompute` mirrors it; `dur_key` and `dur_keys_of` name duration
columns, `top_share` folds `rule|repo` keys onto a rule, `fresh_repos` counts fresh repos, and
`_tool_stats_origin_resolver` classifies extension machinery before chaining. `tool_usage_load`
dedupes usage rows across the legacy and unified journals. `old-label` is an example legacy label
resolved through the session alias; `tool₁` and `tool₂` are example chain steps, `file:function`
an example step ref, and `slack_env`, `session_goal`, `rabbit_dlq` example chain tools.
`searches_more` and `needs_manual` are candidate item flags; `overflow-wrap:anywhere` wraps long
chain lines. `TOOL_STATS_RENDERER_HINT` is the missing-renderer message. `tool_stats_tokens` counts transcript
token usage per day, session and project; `tool_stats_changes` adds git provenance for new and
updated tools; `tool_stable_test_clock` pins local noon for tests that assert day buckets. Collectors are in
[tool_stats_sections.md](tool_stats_sections.md).

```python
from clacoto.tool_.tool_stats import tool_stats_model, tool_stats_summary, tool_stats_render_page

model = tool_stats_model(days=90, project='')      # {version, meta, days, sections}
print(tool_stats_summary(model, '30d'))            # the KPI lines with deltas
path = tool_stats_render_page(model)               # the page via the renderer; '' when not installed
```

The legacy form takes a collect dictionary; the markdown stays in the base, the page comes from the
renderer. Both page functions return `''` when no renderer is installed, and the caller prints
`TOOL_STATS_RENDERER_HINT`.

## 2. The report engine

The base owns collection, aggregation, the model and the cache. The renderer owns layout,
client-side interval switching, the project filter and the comparison with the previous
interval. A plugin section gets the same bucket helpers and rolling-hour slots as a base section.
The About page renders its fact lists from the code (`docs_blocks`), not from the report model.

The model is `{version, meta, days, hours, sections}`. `meta` carries title/project/root/stamp,
`mode` (`live` or `static`), the initial `interval` and the `projects` filter options; `meta.plugins`
names every installed add-on distribution (the `clacoto.extensions` entry-point group) sorted by
`id`, each with `version`, `released` (the unix second that exact version first became live, or
null), `checked` (unix seconds when the services were asked), `releases` (every version the journal remembers
going live, `version` and `t`, newest first) and `services` (`name`, `kind` =
service/timer, `state` = running/waiting/stopped/failed/unknown, `since` = unix seconds of the
last state change or null). The service records come from `clacoto.services`; all declared units
are asked in one `systemctl --user show` call with a five-second ceiling and a machine without
systemd answers `unknown`, never an error. The collector is `tool_stats_plugins`
(`tool_stats_plugins_collect`). `meta.jobs` is keyed by `owner/name` and carries every job's `owner`, `name`, `title`,
`schedule`, `timeout`, `next_due`, `running`, `last_start`, `last_status`, `last_seconds`,
`last_summary`, `failing`, `declared` and `runs` (the last 50 runs with `start`, `seconds`, `status`,
`summary`); it comes from `job_stats` (`job_stats_collect`). `meta.tokens` is the token list
from `token_stats` (`token_stats_collect`), sorted by name, with `name`, `rights`, `created`
and `last_used` — never the stored hash. The dashboard reads either list fresh, without
rebuilding the whole model, through `clacoto_report_jobs()` and `clacoto_report_tokens()`.
`days` are
the ordered day labels; `hours` are the ordered local hour slots (`YYYY-MM-DDTHH`,
`TOOL_STATS_HOUR_BUCKETS` = 48 of them). An `Nd` selection is N dates with today, its
previous one the N dates before. A rolling `24h` selection reads the last 24; inside a
section's `data` an hour bucket is a sibling key of the day keys with the same shape, and `'T' in
key` tells them apart (`tool_stats_base_is_hour_key`). A selection is always one family; a source
without hour buckets reads the calendar days the window touches (`_tool_stats_family_days`). A
section is `{id, title, description, group, order, data, items, widgets}`, optionally with a
`layout` naming widget ids per slot and `containers` (default page-constructor containers with
`id`, `title`, `w`, `blocks`). The dashboard add-on stores viewer
changes in settings it declares itself and keeps localStorage only as its offline cache.

A timeseries series names a `metric` or a `num`/`den` ratio (pooled across the projects of the day
before dividing); it may carry `refs` — dashed horizontal lines at the interval max of named
bucket metrics. The console-log renderers (`searchlog`, `chainlog`, `execlog`) share one bucket
pass (`mergeLog`) that sums count columns but keeps the latest timestamp. A widget spec names a
`metric` (or `num`/`den`, or `stat: median|p95`), an `items` map, an optional `source` section, an
optional `cap` (top-N with a "show all" toggle), `place: {h, fit}`, `filter: true`, `tabs` (`{key,
all, order?, labels?}`), `hide_zero_cols`, `hide_zero`, `hidden: true` (declared hidden by default;
the base uses it for `fast_cmp`, `stop_look`, `top_files`, `second_try`), and a `type` from the
vocabulary. A duration stat with nothing measured renders `n/a`; a KPI whose previous interval is
empty renders a `—` chip. Big numbers render compact (1.66M, 9.1B) with the exact value in a
`title` tooltip. The chosen interval/range/compare/project and a table's active tab persist in
localStorage across the meta refresh.

The layout knows ten tokens: `TITLE`, `PROJECT`, `DAYS`, `ROOT`, `GENERATED`, `UPDATED`,
`REFRESH_META`, `PERIOD`, `FOOTER`, `MODEL_JSON`. `UPDATED` is the header's "updated HH:MM (date)"
line; `REFRESH_META` is `<meta http-equiv="refresh" content="900">` for a live page (empty for a
static one), so the page re-reads itself every 15 minutes. The model is embedded as JSON with `</`
and `{{` neutralized; the renderers escape every text node at draw time. A static table cell
`{'html': fragment}` is the one pass-through, and the caller owns its safety. If a `{{` marker survives substitution, the renderer raises `ValueError` instead of emitting a
broken page.

## 3. Known problems — self-refresh

A normal `cct stats` answers from the stable cache when it is fresh and recomputes in the
foreground when it is stale (waiting for a concurrent refresher's model rather than building a
second copy, unless another release built it: `built_by`); the background refresh is started by the prompt tick, not by the command.
`--refresh` forces the foreground recompute. A filtered request (`--project`,
`--root`, `--days`, `--hide-queries`, `all`) takes the fresh-collect path and never touches the
cache. A stale lock is recovered; a lock naming a dead process is stale. A missing or broken renderer is a message, not a
crash. A failed section collector leaves the rest of the report intact.

The prompt tick is `src/clacoto/hook_/claude_hook/claude_hook_stats_refresh.py` (the `UserPromptSubmit` row),
calling `clacoto.clacoto.clacoto_stats_cache.clacoto_stats_cache_tick` on every prompt. The common
case is a `stat` of `stats.json` and one of the release mark (about a millisecond) and an immediate answer; it never
holds the prompt. When the model is older than an hour or than the running release and no fresh lock stands, it spawns a
detached low-priority child (`nice`, `start_new_session`, stdin from `/dev/null`, stdout/stderr
into `refresh.log`) running `python -m clacoto.tool_.tool_stats --refresh --quiet`, and returns at
once. The child recollects, rewrites the stable outputs atomically (tmp + rename) and releases the
lock. The child runs under the hook interpreter (`/usr/bin/python3` with the plugin floors on
`PYTHONPATH`), where extensions are Claude Code plugins, not pip dists; extension sections are
discovered through the committed `.clacoto/stats_sections.json` sidecar
([extension_sections.md](../rule/extension_sections.md) §3), not entry points.

The lock `~/.cache/clacoto/report/stats.lock` is taken atomically (`O_CREAT|O_EXCL`) and carries the refresher's pid; a
second tick sees a fresh lock and does not spawn again. A lock older than
`CLACOTO_STATS_LOCK_STALE_S` (900 s) is a crashed refresher's and the next tick takes it over. The
spawn never happens under `CLACOTO_STATS_REFRESH=0`, the probe mark (`CLACOTO_USAGE_PROBE=1`) or a
pytest run. On every refresh `docs/reference/clacoto_about.html` of the installed layer is copied
to `~/.cache/clacoto/report/about.html` and linked relatively from the menu; when the wheel does
not ship `docs/`, `meta.about` is false and the menu item hides. The header reads "updated HH:MM
(date)"; a live page carries a 15-minute meta refresh. The chosen interval, range, comparison and
project persist in `localStorage` across that reload.

## 4. Check

```bash
PYTHONPATH=. python3 -c "from clacoto.tool_.tool_stats import tool_stats_model; import json; json.dumps(tool_stats_model(days=7))" && echo model intact
PYTHONPATH=. python3 -m pytest src/clacoto/clacoto/clacoto_stats_cache_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_stats_refresh_test.py -q
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          043716f0
tool_stats_base 99baa6e6
tool_stats_plugins 15f61fa2
-->
