"""The whole picture for the project tools over any period in one shot: `cct stats`, CLI and hook command.

Gathers what was run, how searches ended, which recipes were shown and saved, and what was not
found — from three journals (`~/.cache/tool_usage/usage.jsonl`, the `tool_find_journal` recipe
journal, the `tool_missing` miss registry) and the `tool_catalog` catalog.

Two forms live here, one collection core:

* `tool_stats_model` — the report model `{version, meta, days, sections}`: ONE collection over a
  90-day window into per-day buckets per section. The base owns the data and the model; the HTML
  page is rendered by an installed renderer extension discovered through the
  `clacoto.stats_renderer` entry-point group (`clacoto_stats_renderer`), which switches the
  interval (24h/7d/30d/90d/All/custom),
  the comparison with the previous interval and the project filter client-side over the embedded
  buckets. `cct stats [7d|30d|90d|all] [--project P] [--open] [--json]` prints 5–10 key KPI lines
  with deltas; `--html/--open/--pdf` delegate to the installed renderer and otherwise
  say plainly how to get one. The default machine-wide shape answers from the stable cache
  `~/.cache/clacoto/report/stats.json` (+ `stats.html` when a renderer is installed; the
  self-refresh keeps it current, `--refresh` forces a recompute, `--quiet` prints nothing); a
  per-project copy lands in `.clacoto/report/` only with `--out`. A filtered request (`--project`,
  `--root`, `--days`, `--hide-queries`, `all`) keeps the legacy fresh-collect path.
* `tool_stats_collect` + `tool_stats_report` — the legacy markdown picture over N days, kept for
  the hook command `/tool-stats` (a deprecated alias of `cct stats`, see `clacoto_alias`).

Privacy: the report is local (in `~/.cache`), so by default the model carries the full journal query
texts (the console search log shows them); `--hide-queries` reduces them to top words for sharing.
Either way never prompt text, never command bodies, never the miss `context` (a human message).

⚠ Event-to-project binding goes by `cwd` (an explicit event field or a session→folder map from
the recipe journal and transcript slugs), not by the `project` label: search events carry a label
that may be a module name (`tool_find_steps`), not a project. Old records without `cwd` are
attributed only by label or session — a documented limitation, see `docs/tool/tool_report.md`.

Search: project statistics; tool usage over days; weak searches and misses report;
cct stats interval report with deltas; per-day buckets stats model.
Documentation: tool_report
"""
import argparse
import bisect
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto.clacoto.clacoto_stats_cache import (CLACOTO_STATS_CACHE_TTL_S,
                                                 clacoto_stats_cache_dir,
                                                 clacoto_stats_cache_lock_acquire,
                                                 clacoto_stats_cache_lock_fresh,
                                                 clacoto_stats_cache_lock_release,
                                                 clacoto_stats_cache_paths)
from clacoto.clacoto.clacoto_stats_renderer import (CLACOTO_STATS_RENDERER_GROUP,
                                                    clacoto_stats_renderer,
                                                    clacoto_stats_renderer_legacy,
                                                    clacoto_stats_renderer_page)
from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_sections_collect
from clacoto.docs_.docs_about import DOCS_ABOUT_PAGE, docs_about_packaged
from clacoto_tools.config_.config_setting import config_setting_get
from clacoto_tools.file_.file_write_atomic import file_write_atomic
from clacoto.project.project import CLACOTO_DIR, CLACOTO_LEGACY_DIR
from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog, tool_catalog_module_name
from clacoto.tool_.tool_find_journal import tool_find_journal_load
from clacoto.tool_.tool_find_outcome import (TOOL_FIND_OUTCOME_KINDS, TOOL_FIND_OUTCOME_SOLVED,
                                             tool_find_outcome_collect)
from clacoto.tool_.tool_missing import tool_missing_load
from clacoto.tool_.tool_retro_signal import tool_retro_signal_all_records
from clacoto.tool_.tool_stats_tokens import tool_stats_tokens_buckets, tool_stats_tokens_collect
from clacoto.tool_.tool_stats_changes import tool_stats_changes_collect
from clacoto.tool_.tool_stats_recipes import (TOOL_STATS_RECIPE_CANDIDATE_MIN,
                                              tool_stats_recipes_collect)
from clacoto.tool_.tool_stats_retro import (tool_stats_retro_collect,
                                            tool_stats_retro_decisions)
from clacoto.tool_.tool_stats_time import (TOOL_STATS_TIME_CATEGORIES, TOOL_STATS_TIME_CATS,
                                          TOOL_STATS_TIME_ORDER, TOOL_STATS_TIME_SERIES,
                                          tool_stats_time_buckets, tool_stats_time_collect)
from clacoto.tool_.tool_stats_tests import (TESTS_MEM_LOOK_RATIO,
                                            tool_stats_tests_coverage_collect,
                                            tool_stats_tests_coverage_record,
                                            tool_stats_tests_callers_collect,
                                            tool_stats_tests_remarkable_collect,
                                            tool_stats_tests_collect,
                                            tool_stats_tests_slots_state)
from clacoto.tool_.tool_stats_lint import tool_stats_lint_collect
from clacoto.tool_.tool_stats_base import (TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_HOUR_BUCKETS,
                                           TOOL_STATS_LEGACY_BUCKET, TOOL_STATS_LAYER_BUCKET,
                                           TOOL_STATS_OTHER_BUCKET,
                                           _tool_stats_anon_key, _tool_stats_bucket_for_label,
                                           _tool_stats_event_project, _tool_stats_known_roots,
                                           _tool_stats_norm, _tool_stats_project_for_cwd,
                                           _tool_stats_projects_offered, _tool_stats_quantile,
                                           _tool_stats_repo_name, _tool_stats_root,
                                           _tool_stats_session_cwds, _tool_stats_slot,
                                           _tool_stats_tool_label, _tool_stats_top_words,
                                           _tool_stats_words, tool_stats_base_day_key,
                                           tool_stats_base_hour_key, tool_stats_base_hour_slots,
                                           tool_stats_base_is_hour_key, tool_stats_base_previous_keys,
                                           tool_stats_base_recent_rows, tool_stats_base_window,
                                           tool_stats_base_windows, tool_stats_base_project_key)
from clacoto.tool_.tool_stats_memory import tool_stats_memory_collect
from clacoto.tool_.tool_usage import (TOOL_USAGE_LAYER_PREFIX, TOOL_USAGE_SERVICE_PREFIXES,
                                      TOOL_USAGE_WINDOW_MIN, tool_usage_event_live,
                                      tool_usage_is_crash, tool_usage_load,
                                      tool_usage_name_key, tool_usage_stats)

# Default number of days and rows in the report tables.
TOOL_STATS_DEFAULT_DAYS = 7
TOOL_STATS_TOP = 25

# The searchlog confidence labels: unknown — no honest number; none — below the floor;
# weak — the band; confident — at/above the found floor. `verdict` carries the label and
# `confidence` the clamped numeric percent (0-100), or None when the record carries no score.
TOOL_STATS_SEARCH_CONFIDENCE_LEVELS = ('unknown', 'weak', 'none', 'confident')

# The report model: one collection window (the journal retention horizon), per-day buckets.
TOOL_STATS_WINDOW_DAYS = 90
TOOL_STATS_MODEL_VERSION = 41  # 41: the ONE rolling interval window (`tool_stats_base_window`) is published
                               #     in `meta.windows` for the page and the terminal summary; the public
                               #     section API carries the hour/day bucket helpers, the rolling hour
                               #     slots and the 48 h input cut for plugin sections.
                               # 40: the search choice outcome model: used_after_pick (a later run
                               #     linked inside the bounded window), optional rank/rank_1/picked_from_list
                               #     fields and effective one-outcome-per-search counting;
                               # 39: the origin split reads the declared console names — a dotless
                               #     run name owned through the extension point (`console_scripts`,
                               #     docs/rule/extension_contract.md` §2) classifies as an extension tool; the
                               #     Bash detector journals such calls as the plugin's runs too
                               #     (the plugin-CLI stats gap of 20.12)
                               # 38: the dashboard-review base batch: only registry current projects are
                               #     offered (foreign checkouts are the external bucket, old core the
                               #     legacy one); card retro records merge through the extension seam;
                               #     memory.draft rows carry project/cwd at write time and searchlog
                               #     items carry numeric confidence with unknown/weak/none/confident;
                               #     Time names shell-token heads; lint rules retire at the latest
                               #     snapshot and lint repos carry rows plus first-measurement metadata;
                               #     tool item meta carries use days and band.
                               # 37: the guard-rail pages (dashboard-ux redesign 21.12): the four
                              #     pages — Tests, Hooks & gates, Code lint, Deploy — speak the same
                              #     contract as the Overview (verdict + `flags` + goal tiles +
                              #     declarative charts); `deploy` day buckets carry `reasons`
                              #     (reason code → [count]) from the failing step rows and the
                              #     `reasons` item map; `hooks` gates item meta carries `kind`
                              #     (search|retry|redirect|undeclared|plugin) and `budget_ms`,
                              #     checks item meta carries the observed `budget_ms` (the
                              #     registry's own budget); a KPI `agg: 'keys'` reads an optional
                              #     `slot` (which row position it counts nonzero — the Deploy
                              #     landed-branches tile counts `branches` slot 1); a timeseries
                              #     may carry `sum_note` — the legend's window sums are an area,
                              #     not a state
                              # 36: memory rows in the Search report label by their own store
                              #     project and include every configured project checkout with a
                              #     memory store; drafts never count in `memory_answered`.
                              # 5: the All tools table declares value `tabs` (origin) in its spec;
                              # 6: a section layout may stack `left_below` cards under the left chart
                              # 7: a timeseries may carry `refs` (horizontal reference lines over
                              #    the max of a named metric) — the Tests page memory cap/look lines
                              # 8: the Overview `activity` chart splits Runs into universal/project
                              #    tool runs and recipe runs — five series over four volume kinds
                              #    (`neutral3`/`neutral4` join the renderer's palette)
                              # 8: `eventbars` — one bar per event of an item map (the Tests memory
                              #    chart), the item meta carries `t`; a KPI may aggregate `max`
                              # 9: a KPI may declare `capable`/`born`/`na`/`note` — a zero that
                              #    could not have been nonzero reads as the `na` glyph, not a 0
                              # 10: the Tests page drops the full-suite duration and test count charts
                              # 11: executed item meta carries `searches` (the originating find
                              #    queries behind the chain, most frequent first, each with its
                              #    count, capped) and `searches_more` — the phrases behind each
                              #    save candidate on the Recipes page
                              # 12: a timeseries may declare `style: 'bars'` — grouped (or `stack`)
                              #    bars per period; the Tests per-day charts read bars (owner 18.12)
                              # 12: the `search_memory` section — a snapshot of the learned outcome
                              #     stores (rows in `items['memory']`, read by the page's memory widget)
                              # 13: the base-owned Retro section (Usage, right after Recipes) —
                              #    one ranked list of candidates to create or improve tools, merged
                              #    from the session stream and the core retro store (OUT/IN hook
                              #    records), read by the Retro widgets; extension sections carry the
                              #    `plugin` name discovery found — the menu's Plugins levels fold
                              #    their pages under it
                              # 14: the learned outcomes move onto the Search page — the `memory`
                              #    widget (rows in `items['search']['memory']`) rides in the `search`
                              #    section after the miss widgets and carries its `help` lines (the
                              #    old "How to read this" note) on the card; the `search_memory`
                              #    section is gone (owner 19.12)
                              # 15: Tokens & performance and Development pages removed; Projects merged
                              #    into the Overview's `below` (owner 19.12). The model gains `feeds`:
                              #    data no page draws — the transcript tokens ride there for the terminal
                              #    `Tokens in/out` line (the collector stays, its page does not)
                              # 16: the Tools `top_tools` bar becomes `tools_changes` (owner 19.12) —
                              #    a `classify: 'change'` bar: rows are the tools born (git `added`,
                              #    the run-first fallback) or changed (commits in the interval) in the
                              #    selected interval, coloured by kind with the two counts in the
                              #    legend, newest change first, and a declared table behind "Show all
                              #    N rows"; the tool item meta carries the dates, one git pass per repo
                              #    cached by HEAD feeds them
                              # 17: every section spec carries `description` — the one-line page summary
                              #    the dashboard shows next to the title in place of the dropped
                              #    `Reset layout` button (owner 19.12); an extension section ships it
                              #    through the same seam (docs/rule/extension_sections.md` §3), and `meta` carries
                              #    `about_description` — the About page is a document, not a section
                              # 18: honest memory tiles (recon 19.12): a ratio KPI with a zero
                              #    denominator reads as no data (the `na` glyph), never a bare 0.0 %
                              #    — silence is not a measurement; the three Search memory KPIs carry
                              #    `since` (the first day the flag field appears) and `tip` (the raw
                              #    "N of M"); their cache/memory denominators bucket from the merged
                              #    show stream, so journal rotation no longer truncates them
                              # 19: About is its own page (the dashboard card of 19.12): `meta` drops
                              #    the embedded `about_html` and `about_description` — the page lived
                              #    in an iframe of the stats report; the dashboard page server now
                              #    serves `/about.html` and its sidebar links there. The `about`
                              #    flag stays (it gates that item), and the copy beside the report
                              #    stays — the written page's link lands on it from `file://` too
                              # 20: the base-owned Time section (Usage, between Recipes and Retro) —
                              #    where the time of the Claude Code sessions goes. Day buckets carry
                              #    `hr_<category>` additive hours (the fixed set of
                              #    `tool_stats_time.TOOL_STATS_TIME_ORDER`) plus `hr_total`/
                              #    `hr_active`/`hr_wait`; the item map `profile` (hour of day → the
                              #    same category columns) and `ops` (the longest single operations,
                              #    rows [seconds], meta when/project/cat/head) feed the new `donut`
                              #    and `hourbars` widgets; `tool_durs` keeps the land and test op
                              #    seconds for the median tiles; the `Retro` section moves to order 6
                              # 21: the Time category set grows 10 → 13 (`poll`, `vcs`, `tools` —
                              #    the "Other shell" slice split): `profile` rows are 13 columns and
                              #    the day buckets carry three more additive `hr_<category>` keys
                              # 22: ONE project rule (owner 19.12: the selector listed garbage). Every
                              #    project label of the report now comes from
                              #    `tool_stats_base._tool_stats_event_project`: a cwd climbs to its
                              #    repository's MAIN checkout, and that checkout is judged by what of
                              #    the layer stands in it — the layer and its plugins (their checkouts,
                              #    their install dirs under `~/.claude/plugins`, the version folders
                              #    inside them) report as `Clacoto (layer & plugins)`, a project
                              #    carrying only the pinned old core reports as `Legacy (old core)`,
                              #    and what resolves to no project at all reports as `Other`.
                              #    `meta.projects` is the selector's OFFERED list (the machine's
                              #    installed-layer registry plus the two buckets, never `Other`),
                              #    `meta.project_keys` every bucket the window holds; the old
                              #    `(unknown)` label is gone
                              # 23: the Retro gap rows say WHERE the tool belongs — each gap item
                              #    carries `scope` {kind: layer|plugin|project|?, name, path}: the
                              #    floor an existing tool really lives on (the search's own walk of
                              #    the roots) or the proposal for a new tool (`tool_stats_retro_
                              #    propose`, ties toward the project) — and `projects`, the evidence
                              #    projects of the row for the meta line (owner card 19.12)
                              # 24: the Retro gap rows come NAMED — each gap item also carries
                              #    `proposed` {name, namespace, cct, by}: the full namespaced
                              #    identity of an existing tool ('floor'), or for a new tool the
                              #    source card's `proposed` entry that passed the naming rules
                              #    and the live-inventory collision check ('source'), else the
                              #    base's deterministic derivation — a namespace whose own tools
                              #    share a content word with the intent plus one or two intent
                              #    words ('derived'), never a folder that merely ranked high;
                              #    when nothing speaks, by 'ask' and the row says `name?`; a
                              #    valid proposed scope from the source wins the chip (owner 19.12)
                              # 25: the Tests page grows `slots` — a `slots` widget for the
                              #    machine-wide full-suite cap (owner 19.12): the widget spec
                              #    carries the live pool snapshot in `state` (cap, where it comes
                              #    from, the busy slots with repo/branch/pid/age), the day×repo
                              #    buckets gain the slot-wait trail (`wait_runs`, `wait_sum`, the
                              #    `slot_wait` duration list behind the p95) from the `slot_wait_s`
                              #    field of the `tests.run` events, and the setter is a base action
                              #    (`clacoto_report_slots_set`) the page forwards its −/+ control to
                              # 26: hour buckets for the rolling 24 h window: sections carry
                              #    `YYYY-MM-DDTHH` keys beside their day keys (one dict, the keys never
                              #    collide), the model gains `hours` — the hour slots of the last
                              #    TOOL_STATS_HOUR_BUCKETS h — and the interval is named `24h` where
                              #    the old `today` (calendar day) was: the hour pass runs the SAME
                              #    collectors over the recent rows (tool_stats_base's bucketing
                              #    helpers; `bucket_key` on every collector)
                              # 27: the data bugs the page designers found (20.12): the text-heavy item maps
                              #    are capped per day/hour bucket, never per horizon (the selected window's
                              #    items always stand in the model); a run tool's `origin` re-derives each
                              #    build from the catalog floor its file stands on now (the inventory's
                              #    `clacoto.` addresses fold into the journal key space), not from the first
                              #    event; the Tools item map also lists born/changed tools that never ran
                              #    (`never_run`, provenance from the git roots); core gates (a `gate` package
                              #    in the run address) bucket apart — day `gates` rows and the
                              #    `gate_runs`/`gate_failures` metrics, out of every tool count and rate;
                              #    the 6–7 Dec bench burst (bare finds under the machinery's own module
                              #    label) reads synthetic (`origin: bench`), excluded like every other
                              #    probe; the guard-rail pages (second batch, 20.12): coverage keys by
                              #    the CHECKOUT rule's repo (a tool floor is its repository, not a repo)
                              #    and each repo's last snapshot carries forward over the days it was
                              #    not re-recorded; the lint day sum carries each repo's last whole
                              #    measurement too (a quiet day reads as flat debt, not a −62 % fall);
                              #    `deploy.integrate` steps group by the writer's `run` id (legacy rows
                              #    keep the gap rule) and a fail step journals a reason code + one
                              #    error tail; suite durations keep `partial` and `fast` runs; the gate
                              #    funnel counts `searched`/`converted`/`followed` ON the gate row (8
                              #    ints) against each gate's declared `asks`/`follow` (CLACOTO_HOOK_CHECKS)
                              # 28: the Retro candidates come from the ONE tool-decisions engine:
                              #    the section renders a light `tool_usage_decisions` report (the
                              #    same rows `cct usage --decisions` and the pending line answer
                              #    with), the gaps map is keyed by the decision id and its marks
                              #    are bucketed from the row's evidence stamps (`marks`), no second
                              #    grouping and no second top-20 ranking; the day counters (misses,
                              #    weak_searches, own_code, denies, records, sink_minutes) and the
                              #    secondary blocks (friction, sinks, suggestions) stay as the
                              #    streams give them; a bench/probe label ('tool_find',
                              #    'tool_find_steps') names no project — the attribution rule
                              #    (`tool_usage_event_project`, one home in the hub) falls to the
                              #    cwd, so a fake second project no longer marks a create universal
                              # 29: the Overview redesign (dashboard-ux proposal, owner 20.12): the
                              #    19-KPI list becomes SIX health tiles with per-tile `goal`
                              #    thresholds (base defaults, overridable per installation through
                              #    `tool_stats_overview_goals`); a `flags` widget declares the
                              #    "Needs attention" rule list the renderer evaluates over the
                              #    window's item maps; `kpi_list`, `proj_runs` and `proj_note` leave
                              #    the section and the extension-KPI fold stops (About owns the
                              #    attribution prose now); the activity chart rides three origin
                              #    series with `compare` (the previous window faded) and a totals
                              #    row; the projects table gains per-column `source`, a `spark`
                              #    column, a `status` column, prev sub-values and bucket `groups`;
                              #    meta gains `buckets` (the not-a-project entries) and `data_first`
                              #    (the first day any journal carries — the no-baseline note)
                              # 30: `deploy.integrate` carries the raw source `branch`/`branches`
                              #    — empty on a commit-only run; old rows without them still read
                              #    and count exactly as before. The Deploy page gains
                              #    `items['deploy']['branches']` (per-branch [runs, ok, failed]
                              #    rows) and the `branches_table`; repo item meta carries its
                              #    branches
                              # 31: the Tools · Search · Recipes redesign (dashboard-ux proposals,
                              #     owner 20.12): every section is a health page now — a section may
                              #     carry `loop` (the About-map steps and parts the page head names),
                              #     its `verdict` may read `mode:'tiles'` (pills count the section's
                              #     goal tiles, the sentence names the worst row of its `flags`
                              #     rules — a flags widget with `bare` feeds verdict and dots without
                              #     a card); the Tools page rides a `failtable` (Red/Amber/Watch
                              #     groups from the ONE `TOOL_STATS_TOOL_FAIL_RULES` the Overview
                              #     flag shares, a 14-day failed-in-red spark, computed state tags),
                              #     a `changes` roster (legend-with-counts filter, born/changed
                              #     per-day charts, bulk folds by commit id, the repo column), and a
                              #     `usebands` list — the tool item meta gains `repo` and `cids`
                              #     (model of bug: "Where" is the file's repository); the Search page
                              #     becomes six tiles + a `pipeline` (five stages over the day
                              #     buckets) + the outcome stacked compare + share `stack` rows + a
                              #     grouped `needs` table (rows merged by the new item `intent`, the
                              #     offered chain strip and the outcome mini-stack per row) + the
                              #     memory block (`facts` step cards, the new per-day
                              #     `mem_draft`/`mem_trusted_new`/`mem_demoted`/`mem_nop` and the
                              #     `memory_answered` numerator, records keep Fix/Forget); the
                              #     Recipes page becomes five tiles + a six-stage `pipeline` + the
                              #     decide-now candidates (chips, weight bars, chain strips, the new
                              #     `scheduled`/`followed` executed meta, Save routes to the gated
                              #     action) + a grouped `assembled` table (the new per-chain
                              #     `run_after`, faded previous window) + the chains-per-day compare
                              #     with the assembled marker; saved recipes count ONLY records whose
                              #     2+ steps resolve to tools (bug 6 — memory records were recipes);
                              #     each page carries a read-only `knobs` block; the base's own
                              #     legacy renderers skip a widget type they do not know — the
                              #     dashboard draws them all through the kit's component set
                              # 32: the Time page answers 'what to cut next' — per-category goal flags with a gain
                              #     bar, watcher loops excluded, hours over goal ranking, command heads;
                              #     extension sections declare the capability keys they answer.
                              # 33: `meta` carries `tools` — the universal side of the coming split
                              #     (`clacoto_versions.clacoto_tools_state`: version, source, the core's
                              #     declared range, the verdict); Overview and About show it (contract.md).
                              # 34: exit-code contract read generically from each module docstring
                              #     (`Crash codes:` / `Usage codes:` / `No-result codes:` /
                              #     `Refusal codes:`): failures count only crashes, every other
                              #     non-zero answer rides `nonzero_exits`; `cancel_once` is not a
                              #     deny; gate origins resolve to the core; searchlog keeps the
                              #     latest occurrence's metadata and miss labels name the registry,
                              #     not zero-hit finds; memory labels say events; run time says
                              #     median/measured; Time labels say open-session wait and declare
                              #     cut-next / top-project units; a tiny baseline delta is n/a.
                              # 35: the search no longer has an external reranker — the agent chooses among
                              #     the hook's numbered choices; the Search page carries the `chosen` and
                              #     `none_fit` choice outcomes, and show hits no longer read `reranker`.
TOOL_STATS_DEFAULT_INTERVAL = '30d'
TOOL_STATS_ITEMS_CAP = 100  # text-heavy item maps (queries, misses, recipes): top-N per DAY/hour
                           # bucket, never per horizon — the selected window's items stay present

# The Overview health goals (the redesign, owner 20.12): starting thresholds for the six tiles —
# good until `good`, amber until `bad`, red beyond (with `dir: 'up'` a rate rising is better, with
# 'down' a falling one is). Optional per-goal modifiers the renderer reads: `drop_red_pp`
# (red also when the window lost this many points against the previous one), `rise_red_pp`
# (amber turns red when a lower-is-better rate gained this many points), `min_den`
# (the rate only judges when its denominator reaches this size; quieter than that is silence),
# `red_items` (red when ANY row of a named item map of the source section reaches the count).
# They are per-installation SETTINGS: `report_goals.json` (the coming Settings page will edit
# them) layers over these base defaults; the page and the terminal read the merged answer.
TOOL_STATS_OVERVIEW_GOALS = {
    'integrate_ok': {'good': 90, 'bad': 75, 'dir': 'up', 'drop_red_pp': 10},
    'denies_converted': {'good': 25, 'bad': 10, 'dir': 'up', 'min_den': 10},
    'tests_full_ok': {'good': 95, 'bad': 85, 'dir': 'up', 'drop_red_pp': 5},
    'tool_fails': {'good': 5, 'bad': 10, 'dir': 'down', 'rise_red_pp': 2},
    'not_found': {'good': 0, 'bad': 4, 'dir': 'down'},
    'human_wait': {'good': 30, 'bad': 50, 'dir': 'down'},
}
# The Time page's per-category share goals (model 32): a share of the lead COUNTED time. `good`
# is the approved starting threshold, `bad` the red line (1.5 × good by default); the same merged
# installation file overrides these as the Overview's (`tool_stats_overview_goals`).
TOOL_STATS_TIME_GOALS = {
    'time_human': {'good': 30, 'bad': 45, 'dir': 'down'},
    'time_poll': {'good': 10, 'bad': 15, 'dir': 'down'},
    'time_subagent': {'good': 20, 'bad': 30, 'dir': 'down'},
    'time_land': {'good': 5, 'bad': 7.5, 'dir': 'down'},
    'time_tests': {'good': 5, 'bad': 7.5, 'dir': 'down'},
    'time_shell': {'good': 5, 'bad': 7.5, 'dir': 'down'},
    'time_build': {'good': 5, 'bad': 7.5, 'dir': 'down'},
    'time_vcs': {'good': 5, 'bad': 7.5, 'dir': 'down'},
}
# The guard-rail pages' tile goals (redesign 21.12) — one dict per page, the same mechanism as
# the Overview's and the Time page's: `report_goals.json` layers over these base defaults by
# tile id. Proposed goals, marked NEW on the page until the owner sets the real numbers.
TOOL_STATS_TESTS_GOALS = {
    'suite_p95': {'good': 300, 'bad': 450, 'dir': 'down'},        # seconds, full-suite runs
    'mem_vs_cap': {'good': 85, 'bad': 100, 'dir': 'down'},         # %, run peak vs its own cap
    'coverage': {'good': 90, 'bad': 75, 'dir': 'up'},             # %, modules with a co-located test
    'suite_slowing': {'good': 0, 'bad': 150, 'dir': 'down'},       # %, last day p50 vs first day
    'slot_wait': {'good': 0, 'bad': 500, 'dir': 'down'},           # s, sum of slot waits
}
TOOL_STATS_HOOKS_GOALS = {
    'denies_followed': {'good': 25, 'bad': 10, 'dir': 'up', 'min_den': 10},
    'valve_after_deny': {'good': 0, 'bad': 5, 'dir': 'down'},
    'hook_over_budget': {'good': 2, 'bad': 5, 'dir': 'down'},      # %, fires over their budget
}
TOOL_STATS_LINT_GOALS = {
    'debt_now': {'good': 0, 'bad': 1, 'dir': 'down'},              # change since first measured
    'debt_fresh': {'good': 5, 'bad': 2, 'dir': 'up'},              # repos measured in 24 h
}
TOOL_STATS_DEPLOY_GOALS = {
    'land_ok': {'good': 90, 'bad': 75, 'dir': 'up'},               # %, runs that landed a head
    'deploy_p95': {'good': 600, 'bad': 900, 'dir': 'down'},        # s, p95 of an integrate run
    'fail_reasoned': {'good': 90, 'bad': 50, 'dir': 'up'},         # %, failures carrying a reason
}
TOOL_STATS_GOALS_FILE = 'report_goals.json'         # inside CLACOTO_DIR, beside the report folder
TOOL_STATS_GOALS_ENV = 'CLACOTO_REPORT_GOALS'       # explicit path override (tests, another box)
# The Overview opens on 7d while the oldest journal is younger than two 30d windows: a 30d pick
# has no previous window to compare against before then (the redesign, owner 20.12).
TOOL_STATS_SHORT_HISTORY_DAYS = 60

# The ONE failing-tool rule (the Tools redesign §3a, owner 20.12): the page's Red/Amber/Watch
# groups, this page's verdict, the sidebar dot and the Overview "Failing tool" flag all read the
# SAME numbers — a tool is never red in one place and clean in another. A tool with fewer than
# `watch_runs` runs never turns red however loud its rate (lead decision 3: Watch stays visible,
# amber at most); it enters Watch at `watch_fails` fails and `watch_share` %; `red_mult` also
# marks red a tool whose failures multiplied against the previous window.
# Item 12 (model 34): a relative percent over a tiny baseline is noise, not a measurement.
# One shared delta helper reads these: below 5 units or below 1 % of the current value, or a
# relative change at/over 1000 %, the chip says `n/a` (a zero baseline with a positive value
# still says `new`). The dashboard's own helper reads the same thresholds (batch D).
TOOL_STATS_DELTA_MIN_BASE = 5.0
TOOL_STATS_DELTA_MIN_SHARE = 0.01
TOOL_STATS_DELTA_MAX_PCT = 1000.0
TOOL_STATS_TOOL_FAIL_RULES = {'runs_slot': 0, 'fails_slot': 1, 'nonzero_slot': 2,
                              'red_runs': 20, 'red_share': 20, 'red_mult': 2,
                              'amber_share': 10, 'watch_runs': 20, 'watch_fails': 3,
                              'watch_share': 40, 'watch_show': 3}


def tool_stats_overview_goals(root: str = '') -> dict:
    """The merged health goals: the base defaults with this installation's file on top.

    Search: overview health goals, per-installation report goals, report_goals.json

    The installation file (`<root>/.clacoto/report_goals.json`, or the `CLACOTO_REPORT_GOALS`
    path) names tile ids and the fields to replace ({'integrate_ok': {'good': 92}}); unknown ids
    and fields pass through unread, unreadable JSON keeps the defaults — a goal file is a setting,
    never a crash. A plain number replaces the whole `goal` shape ({'good': n, 'bad': b}).

    Args:
        root: the collection root whose `.clacoto` holds the file; empty — defaults only.

    Returns:
        dict: {tile_id: goal} — a fresh copy, safe to embed in a model.
    """
    goals = {k: dict(v) for k, v in TOOL_STATS_OVERVIEW_GOALS.items()}
    goals.update({k: dict(v) for k, v in TOOL_STATS_TIME_GOALS.items()})
    for table in (TOOL_STATS_TESTS_GOALS, TOOL_STATS_HOOKS_GOALS,
                  TOOL_STATS_LINT_GOALS, TOOL_STATS_DEPLOY_GOALS):
        goals.update({k: dict(v) for k, v in table.items()})
    path = str(os.environ.get(TOOL_STATS_GOALS_ENV) or '').strip()
    if not path and root:
        path = os.path.join(root, CLACOTO_DIR, TOOL_STATS_GOALS_FILE)
    if not path or not os.path.isfile(path):
        return goals
    try:
        with open(path, encoding='utf-8') as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return goals
    if not isinstance(stored, dict):
        return goals
    for tile_id, one in stored.items():
        if tile_id not in goals:
            continue
        if isinstance(one, dict):
            goals[tile_id].update(one)
        elif isinstance(one, (int, float)):
            goals[tile_id]['good'] = one
    return goals


# The tool origin as the owner reads it (18.12): the base's tools are the UNIVERSAL tools layer, so
# no page says "layer" where it means a class of tools. The STORED value stays `layer` — the journal
# record, the bucket metric (`layer_runs`) and the tab's `order`/filter key are untouched; only the
# display word changes, and it comes from this one map: the Tools origin bar legend, the All-tools
# table tabs (`tabs.labels`), the table's Origin column (a column's `labels` map, drawn by the
# renderer) and the Overview activity series.
TOOL_STATS_ORIGIN_LABELS = {'layer': 'Universal', 'project': 'Project', 'extension': 'Extension'}

# The search-log row: [count, <one count per outcome kind>, last_t]. The outcome counts sit between
# the count and the timestamp so the client's mergeLog sums them and keeps the newest timestamp.
TOOL_STATS_SEARCHLOG_ROW_LEN = 1 + len(TOOL_FIND_OUTCOME_KINDS) + 1

# The effectiveness window: a deny converted by a search (and then a pass) within these minutes.
TOOL_STATS_GATE_WINDOW_MIN = 10
# The stems of the search machinery's own modules (`clacoto.tool_.tool_find` → 'tool_find'): the
# writer half of the journal names a bench/probe line after itself when the record has no project
# to bind to — the Dec 6–7 burst carries the labels 'tool_find' and 'tool_find_steps' this way
# (data bug 6: the bench only started marking its rows synthetic on 15.12).
TOOL_STATS_MACHINERY_STEMS = tuple(dict.fromkeys(
    one.rstrip('.').rsplit('.', 1)[-1] for one in TOOL_USAGE_SERVICE_PREFIXES))
# A deploy run of the LEGACY journal rows: consecutive `deploy.integrate` step events of one
# repo within this gap are one run. Steps written since 20.12 carry the writer's own `run` id
# and group by it (data bug 9 of the guard-rail review: back-to-back integrations of one repo,
# minutes apart, merged into a single run and the run counts read low against the lands).
TOOL_STATS_DEPLOY_RUN_GAP = 600
# The day the `CLACOTO_TESTS_FAST` marker was born (`deploy_integrate --fast` started marking the
# selected runs; commit 28bfb914). A window whose integrate runs all precede it could not have held
# a fast run at all — the tile says so with '—', never with a bare 0.
TOOL_STATS_FAST_BORN = '2026-12-18'

# The day the `CLACOTO_TESTS_SLOT_WAIT` marker was born: the budget wrapper started handing the
# waited seconds to the child, and the isolation plugin records them as `slot_wait_s` on the
# `tests.run` event (owner's ask 19.12 — the Tests page slots card). Runs before it waited
# unknowingly; the card states the day, a window without a waited run reads its honest zero.
TOOL_STATS_SLOT_WAIT_BORN = '2026-12-19'

# Where the hook puts report files (`--html`/`--pdf` in the `/tool-stats` command).
TOOL_STATS_REPORTS_DIR = f'{CLACOTO_DIR}/report'  # relative to the project root; a visible folder
TOOL_STATS_REPORTS_ENV = 'TOOL_STATS_REPORTS_DIR'  # override from the environment or the project .env.local
# The search-log verdict marks come from the search's own verdict (`search.found_min_percent`);
# `_tool_stats_search_verdict` below reads the field and keeps no second score floor.

# The HTML page belongs to a renderer extension (rule 6: the base discovers it through the
# `clacoto.stats_renderer` group, it names none). When none is installed the base says plainly
# how to get one instead of rendering nothing silently. The terminal summary,
# the model and the cache stay the base's regardless.
TOOL_STATS_RENDERER_HINT = ('The HTML report is rendered by a stats renderer extension '
                            f'(entry-point group `{CLACOTO_STATS_RENDERER_GROUP}`), which is not '
                            'installed here. Install any renderer registered in that group, then '
                            'rerun with `--html OUT`. '
                            'The terminal summary above and `cct stats --json` work without it.')


def tool_stats_collect(days: int = TOOL_STATS_DEFAULT_DAYS, project: str = '', root: str = '',
                       now: float = 0.0, usage_path: str = '', recipes_path: str = '',
                       missing_path: str = '', catalog: list | None = None) -> dict:
    """
    Merge the journals and the catalog into one project statistics: totals, tools, weak searches,
    recipes, misses, breakdown by day.

    Search: merge journals and catalog into project statistics, totals tools and weak searches, collect usage statistics

    Args:
        days: window in days from `now`; 0 — the whole journal.
        project: project name or path: a path (has `/` or the directory exists) sets the root,
            a name only overrides the journal label. Empty — the name comes from the root.
        root: project root; empty — the git top of the current folder (for a worktree — the main
            project folder), still empty — the current folder itself.
        now: "now" in seconds; 0 — `time.time()` (tests substitute their own).
        usage_path, recipes_path, missing_path: journal files for tests; empty — defaults
            from the environment.
        catalog: a ready `tool_catalog` catalog; empty — built on its own.

    Returns:
        dict: `{'days', 'project', 'root', 'since', 'generated', 'totals', 'tools', 'weak',
        'recipes', 'misses', 'daily'}` — see `tool_stats_report` (reads the same keys).
    """
    now = float(now or time.time())
    root = _tool_stats_root(root, project) or os.getcwd()
    short = project if project and _tool_stats_is_name(project) else os.path.basename(root)
    events = [e for e in tool_usage_load(usage_path, days=int(days))
              if _tool_stats_in_scope(e, root, short, _tool_stats_session_cwds(e, recipes_path))]
    recipes = [r for r in tool_find_journal_load(recipes_path, since=now - days * 86400 if days else 0.0)
               if _tool_stats_is_dir(r.get('cwd', ''), root)
               or str(r.get('cwd', '')).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short]
    stats = tool_usage_stats(events)
    catalog = tool_catalog(TOOL_CATALOG_ROOT) if catalog is None else catalog
    funcs = _tool_stats_funcs(catalog)
    runs = [name for name, _n in stats['runs']]
    run_names = set(runs)
    miss_rows = [r for r in tool_missing_load(days=int(days), path=missing_path)
                 if _tool_stats_is_dir(r.get('cwd', ''), root) or r.get('project') == short]
    func_keys = [tool_usage_name_key(f) for f in funcs]  # catalog keys carry the layer prefix; runs do not
    used = sum(1 for f in func_keys if any(n == f or n.startswith(f + '.') or f.startswith(n + '.')
                                           for n in run_names))
    return {
        'days': int(days), 'project': short, 'root': root,
        'since': now - days * 86400 if days else 0.0, 'generated': now,
        'totals': {
            'catalog': len(funcs), 'catalog_used': used,
            'catalog_used_pct': round(100 * used / len(funcs), 1) if funcs else 0.0,
            'searches': stats['finds']['total'], 'searches_zero': stats['finds']['zero'],
            'searches_weak': stats['finds']['weak'], 'searches_followed': stats['finds']['followed'],
            'followed_pct': round(100 * stats['finds']['followed'] / stats['finds']['total'], 1)
            if stats['finds']['total'] else 0.0,
            'runs': sum(c for _n, c in stats['runs']),
            'sessions': len({e.get('session') for e in events if e.get('session')}),
            'recipes_shown': len(recipes),
            'recipes_run': sum(1 for e in events if e.get('kind') == 'recipe'),
            'miss_events': len(miss_rows), 'miss_groups': len(_tool_stats_miss_groups(miss_rows)),
        },
        'tools': _tool_stats_tools(stats, _tool_stats_last_runs(events), limit=TOOL_STATS_TOP),
        'weak': _tool_stats_weak(events, recipes),
        'recipes': _tool_stats_recipes(recipes, events),
        'misses': _tool_stats_miss_groups(miss_rows),
        'daily': _tool_stats_daily(events, miss_rows, now, int(days)),
    }


def tool_stats_event_checks_count(journal: list) -> dict:
    """How many journal events the write-time record check marked ok, mismatch or undeclared.

    Search: event check counts, journal record mismatches stats, undeclared kinds stats.

    `cct stats --json` carries the counts under `meta.event_checks` (`by_kind` names the
    kinds with a mismatch or an undeclared write); `unmarked` counts rows written before
    the record check existed.
    """
    counts = {'ok': 0, 'mismatch': 0, 'undeclared': 0, 'unmarked': 0, 'by_kind': {}}
    for event in journal or []:
        if not isinstance(event, dict):
            continue
        status = event.get('check')
        if status in ('ok', 'mismatch', 'undeclared'):
            counts[status] += 1
            if status != 'ok':
                kind = str(event.get('kind') or '')
                if kind:
                    counts['by_kind'][kind] = counts['by_kind'].get(kind, 0) + 1
        else:
            counts['unmarked'] += 1
    return counts


def tool_stats_model(days: int = TOOL_STATS_WINDOW_DAYS, project: str = '', root: str = '',
                     now: float = 0.0, usage_path: str = '', recipes_path: str = '',
                     missing_path: str = '', catalog: list | None = None,
                     interval: str = '', since: str = '', until: str = '',
                     show_queries: bool = True, journal_path: str = '',
                     tokens_cache_path: str = '', outcome_cache_path: str = '',
                     time_cache_path: str = '', record_coverage: bool = False,
                     roster: list | None = None) -> dict:
    """
    The report model: one collection over the window into per-day buckets per section.

    Search: collect the stats report model, per-day buckets per section, build the 90-day stats model

    The shape is `{version, meta, days, sections}`; a section is `{id, title, description, group,
    order, data, items, widgets}` — `data[day][project]` holds the day's numeric metrics (and the
    per-item tuples), `items` the static item metadata, `widgets` the render specs. The HTML
    switches intervals, the previous-interval comparison and the project filter client-side
    over these buckets; a new section is data + a widget spec, never template code.

    Args:
        days: collection window in days from `now`; 0 — the whole journal ("all").
        project: project name or path; empty — all projects (the HTML project filter narrows).
        root: project root; empty — derived as in `tool_stats_collect`.
        now: "now" in seconds; 0 — `time.time()`.
        usage_path, recipes_path, missing_path: journal files for tests; empty — defaults.
        catalog: a ready `tool_catalog` catalog; empty — built on its own.
        interval: the initial interval selection (`24h`, `7d`, `30d`, `90d`, `all`, `custom`);
            the legacy `today` maps to `24h` — the window is now rolling, not the calendar day.
        since, until: the custom range bounds (`YYYY-MM-DD`), with `interval='custom'`.
        show_queries: embed full journal query texts; default True — the report is local (in
            `~/.cache`), so the console-style search log shows the real queries. `--hide-queries`
            reduces queries, miss steps and recipe queries to their top words (length >= 4) and
            counts for a shareable page.
        journal_path: the unified event journal file for tests; empty — the default layout. The
            hooks & gates, deploy/integrate and the token feed read it (`hook.timing`,
            `gate.decision`, `gate.stray_file`, `deploy.integrate`, `find.show`, `tool.run`).
        tokens_cache_path: the transcript token cache file for tests; empty — the default layout.
        outcome_cache_path: the transcript outcome parse cache file for tests; empty — the default
            layout (`~/.cache/clacoto/stats-outcomes.json`, categories and timestamps only).
        time_cache_path: the transcript time parse cache for tests; empty — the default layout
            (`~/.cache/clacoto/stats-time.json`, categories, seconds and command heads only).
        record_coverage: True lets this read append the Tests page's fresh coverage snapshots it
            just counted (one `tests.coverage` event per repo per day) so the trend has history;
            default False — the model is a pure read. Only the machine-wide refresh (`cct stats
            --refresh`, the hourly self-refresh) turns it on; a filtered read never writes.
        roster: [(key, absolute file, origin)] — the tool files the born/changed roster pass
            trims by the git window (data bug 3: born-but-never-run tools join the Tools item map
            with 0 runs). Empty — no roster; a test passes its own pairs. Default None — built
            from the real catalogs when the model built its own (the machine-mode act); an
            injected catalog keeps the roster off, so a stand-in inventory never reads the disk.

    Returns:
        dict: the model. Probe/synthetic events are excluded (`tool_usage_event_live`);
        no prompt text, no command bodies, no miss `context`, no transcript text — the report
        may be shared. The token feed carries counts only (deduplicated by `message.id`).
    """
    now = float(now or time.time())
    # The rolling 24 h window (model 21) replaced the calendar-day `today`: the old name maps to
    # `24h` here, once, so every reader below — meta, terminal, page — only knows the new name.
    if interval == 'today':
        interval = '24h'
    root = _tool_stats_root(root, project) or os.getcwd()
    short = project if project and _tool_stats_is_name(project) else os.path.basename(root)
    days = int(days)
    since_ts = now - days * 86400 if days else 0.0
    # The bench burst of 6–7 Dec was written before `tool_find_bench` marked its own journal
    # rows synthetic — label the legacy records now (data bug 6), then read the stream live-only.
    usage_events = tool_usage_load(usage_path, days=days)
    for _one in usage_events:
        _tool_stats_mark_bench(_one)
    events = [e for e in usage_events if tool_usage_event_live(e)]
    recipes = tool_find_journal_load(recipes_path, since=since_ts)
    miss_rows = tool_missing_load(days=days, path=missing_path)
    if project:
        events = [e for e in events
                  if _tool_stats_in_scope(e, root, short, _tool_stats_session_cwds(e, recipes_path))]
        recipes = [r for r in recipes
                   if _tool_stats_is_dir(r.get('cwd', ''), root)
                   or str(r.get('cwd', '')).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short]
        miss_rows = [r for r in miss_rows
                     if _tool_stats_is_dir(r.get('cwd', ''), root) or r.get('project') == short]
    # The unified event journal feeds the observability sections (hooks & gates, deploy)
    # and the token feed (hook.timing overhead spread).
    journal_all = clacoto_journal_load(journal_path, days=days)
    journal = [e for e in journal_all if tool_usage_event_live(e)]
    # The find-show stream ("Search cards shown") must count the same live searches as the finds KPI.
    # A legacy recipe record carries no synthetic flag, so an agent probe written with a session id
    # passes the reader rules on its own; the unified journal's find.show twin marks it synthetic —
    # drop those too, so probes/subagent cards never inflate the shown count above the searches.
    syn_show = {(float(e.get('t') or 0), str(e.get('session') or ''),
                 str((e.get('payload') or {}).get('query') or ''))
                for e in journal_all if e.get('kind') == 'find.show' and e.get('synthetic')}
    recipes = [r for r in recipes if tool_usage_event_live(r)
               and (float(r.get('t') or 0), str(r.get('session') or ''),
                    str(r.get('query') or '')) not in syn_show]
    # find.show already counted for "shown" through the recipes stream: the journal pass below must
    # not count the same search a second time (the dual-write lands it in both sources). Only the
    # records the recipes pass actually buckets (a non-synthetic cwd) suppress the journal count.
    recipe_show_keys = set()
    for r in recipes:
        cwd = str(r.get('cwd') or '')
        if (_tool_stats_project_for_cwd(cwd, root) if cwd else TOOL_STATS_OTHER_BUCKET) is not None:
            recipe_show_keys.add((float(r.get('t') or 0), str(r.get('session') or ''),
                                  str(r.get('query') or '')))
    tokens = tool_stats_tokens_collect(since=since_ts, cache_path=tokens_cache_path)
    if project:
        journal = [e for e in journal
                   if _tool_stats_is_dir(e.get('cwd', ''), root)
                   or str(e.get('cwd', '')).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short
                   or str(e.get('project') or '') == short]
        tokens = {sid: info for sid, info in tokens.items() if info.get('project') == short}
    machine_catalog = catalog is None
    catalog = tool_catalog(TOOL_CATALOG_ROOT) if catalog is None else catalog
    funcs = _tool_stats_funcs(catalog)
    modules = {tool_catalog_module_name(str(r.get('where') or '')) for r in catalog or []
               if r.get('where')}
    run_names = {tool_usage_name_key(str(e.get('name') or '')) for e in events
                 if e.get('kind') == 'run'}
    used = sum(1 for f in funcs if any(n == f or n.startswith(f + '.') or f.startswith(n + '.')
                                       for n in run_names))
    sections = _tool_stats_sections(show_queries, goals=tool_stats_overview_goals(root))
    data = {s['id']: {} for s in sections}
    items = {s['id']: {} for s in sections}
    tokens_data: dict = {}      # the transcript-token feed: no page, the terminal line reads it
    tokens_items: dict = {}
    origin = _tool_stats_origin_resolver(modules)
    exit_crash_codes = _tool_stats_exit_contracts(catalog, root)
    aliases = _tool_stats_session_aliases(events, recipes, journal, root)
    # Synthetic searches: the search machinery's own bench/probe records carry a module label
    # ('tool_find', 'tool_find_steps') and no resolvable cwd. A find that falls back to a bare label
    # which is no real project (no cwd, no session alias resolves it) is noise — drop it like the
    # synthetic runs other sections already drop. Legacy labels that resolve through the session
    # alias or a cwd stay.
    real_projects = _tool_stats_real_projects(events, recipes, journal, root, aliases, short)
    events = [e for e in events
              if e.get('kind') != 'find'
              or not _tool_stats_find_noise(e, recipes_path, root, aliases, real_projects)]
    # The outcome of each surviving find (read-only): what solved the task next in the session.
    outcome_map = tool_find_outcome_collect(events, since=since_ts, cache_path=outcome_cache_path)
    # The merged show stream (model 18): the flag-carrying `find.show` keys the journal pass will
    # count below. The recipes pass buckets flags only for the shows missing from this set — the
    # trail the unified journal has already rotated away (or delivered truncated) — so every live
    # show enters the memory/cache denominators exactly once, and the rotation stops truncating.
    journal_flag_keys = set()
    for _e in journal:
        if _e.get('kind') != 'find.show':
            continue
        _pay = _e.get('payload') or {}
        if any(_tool_stats_flags_of(_pay)):
            journal_flag_keys.add((float(_e.get('t') or 0), str(_e.get('session') or ''),
                                   str(_pay.get('query') or '')))
    _tool_stats_buckets(events, recipes, miss_rows, data, items, modules, recipes_path, show_queries,
                        root=root, origin=origin, aliases=aliases, outcome_map=outcome_map,
                        journal_flag_keys=journal_flag_keys, exit_crash_codes=exit_crash_codes)
    # New and updated tools (owner 19.12): where the tool's file lives and when git last touched
    # it. The INTERVAL verdict is the page's (it classifies these dates per selection); the model
    # ships dates. Failure-soft: a repo git will not answer leaves its tools without provenance.
    run_cwds: dict = {}
    for e in events:
        if e.get('kind') == 'run':
            k = tool_usage_name_key(str(e.get('name') or ''))
            if k and k not in run_cwds and e.get('cwd'):
                run_cwds[k] = str(e['cwd'])
    if roster is None:
        # The born/changed roster reads the git roots the stats knows — a machine-mode act (the
        # catalog the caller injected may be a stand-in); a test passes [] or its own pairs.
        roster = _tool_stats_roster_files(catalog) if machine_catalog else []
    tools_store = items['tools'].setdefault('tools', {})
    tool_stats_changes_collect(tools_store, since_ts, now, run_cwds, roster=roster)
    for key, meta in tools_store.items():
        if meta.get('never_run'):          # a roster row labels like a run row, minus the run
            label = _tool_stats_tool_label(key)
            if label != key:
                meta['short'] = label
    # The Recipes section shows the chains that really happen: chains the search assembled (the
    # find show journal), chains actually executed (the same usage runs the Tools section counts)
    # and the saved recipes (the project outcome stores) plus save candidates — read-only, not the
    # find show impressions alone.
    data['recipes'], items['recipes'] = tool_stats_recipes_collect(
        events, recipes, root, now, show_queries, journal=journal, catalog=catalog, origin=origin)
    # Search memory M6, moved onto the Search page (owner 19.12): the learned outcomes as they
    # stand — the Search page's memory card lists them, and its Fix/Forget buttons go through the
    # base's memory actions. A snapshot of the stores the report knows (not a per-day flow): what
    # the projects learned, with this machine's read counts, in `items['search']['memory']`.
    tool_stats_memory_collect(events, root, items['search'], show_queries=show_queries)
    _tool_stats_journal_buckets(journal, data, items, recipes_path, root=root, aliases=aliases,
                                recipe_show_keys=recipe_show_keys)
    # Tokens (owner 19.12): the page is gone — Clacoto is not about token accounting — but the
    # terminal `cct stats` line "Tokens in/out" stays, so the collector stays too. Its buckets ride
    # in the model's `feeds`, not in a section: the feeds carry data no page draws, the summary
    # reads them through `_tool_stats_aggregate`, the page never sees them.
    tool_stats_tokens_buckets(tokens, [e for e in journal if e.get('kind') == 'hook.timing'],
                              tokens_data, tokens_items)
    # Time (owner 19.12): where the wall clock of the Claude Code sessions goes. The SAME
    # transcripts the token feed reads, read once more for their timestamps: every tool_use closes
    # at its tool_result (one operation, one category), a gap after a turn ends is a wait, anything
    # else is the model writing. The categories are `tool_stats_time`'s data table, never a branch
    # of code; a background job counts only for the stretch the session waited on it, so no second
    # is ever credited twice (docs/tool/tool_stats_sections.md §5).
    time_sessions = tool_stats_time_collect(since=since_ts, cache_path=time_cache_path,
                                            project=short if project else '', root=root)
    tool_stats_time_buckets(time_sessions, data['time'], items['time'], show_queries=show_queries)
    # Clacoto: the suite's own health — live tests.run events plus the integrate backfill.
    tool_stats_tests_collect(journal, data['clacoto'], items['clacoto'])
    tool_stats_tests_callers_collect(journal_all, data['clacoto'], items['clacoto'])
    tool_stats_tests_remarkable_collect(journal_all, items['clacoto'])
    # The Tests page's slots card reads the live pool once: the cap with its source and the busy
    # slots. A read of the pool files at collection time — no write, no project scoping (the cap is
    # machine-wide); a budget module that cannot answer leaves the widget state `{}`, honest.
    slots_live = tool_stats_tests_slots_state()
    # Code lint: the lint-debt trail — per-rule `--full` counts the deploy precheck records per run.
    tool_stats_lint_collect(journal, data['code_lint'], items['code_lint'], now=now)
    # The roots the stats knows: repos whose tool files the Tests page counts coverage over.
    # (The Development page that also read them is gone — owner 19.12.)
    known_roots = _tool_stats_known_roots(root)
    # Coverage: tool modules with a co-located `*_test.py` over all of them, per repo per day.
    # The buckets are always a read; only the machine-wide refresh records today's snapshots.
    pending_coverage = tool_stats_tests_coverage_collect(known_roots, journal, data['clacoto'],
                                                   now=now, root=root)
    if record_coverage:
        tool_stats_tests_coverage_record(pending_coverage, journal_path)
    # Retro: the session stream (searches answered nothing or weakly, solved-without-a-tool
    # outcomes, gate denies) plus every card retro record: the core store's own plus the records
    # installed extensions contribute through `clacoto_retro_sources`. The extension seam is one
    # seam for both report modes (plugin sidecars and entry points), never a hard-coded plugin.
    window = {'since': since_ts, 'until': now, 'days': days, 'now': now,
              'project': short if project else '', 'root': root}
    retro_records = tool_retro_signal_all_records(window)
    data['retro'], items['retro'] = tool_stats_retro_collect(
        events, miss_rows, journal, outcome_map, retro_records,
        since=since_ts, until=now, recipes_path=recipes_path, root=root, aliases=aliases,
        show_queries=show_queries)
    # Hour buckets for the rolling 24 h window (model 21) — the ONE bucketing place: a SECOND
    # pass of the SAME collectors (never a copy of their logic) over the rows of the last
    # TOOL_STATS_HOUR_BUCKETS h, each threading `bucket_key=tool_stats_base_hour_key`. The hour keys
    # (`YYYY-MM-DDTHH`) merge as sibling keys INTO the same section dicts: day keys keep the
    # whole day's rows, hour keys add the recent hours' rows on top — a reader given day keys
    # sums days, a reader given hour keys sums hours, and the two never double count because a
    # selection is always one family of keys. `hdata` merges BEFORE the item cap so one top-N
    # trims both families' item rows together. The tokens feed stays day-resolved (the
    # transcript cache stores per-day counts — there is nothing honest to bucket by hour).
    hour_slots = tool_stats_base_hour_slots(now)
    # The public section API (model 35): the same local bucket helpers, the rolling hour slots and
    # their input cut the base uses, so a plugin section offers real hourly 24 h buckets instead of
    # falling back to the whole calendar days the window touches.
    window.update({
        'day_key': tool_stats_base_day_key,
        'hour_key': tool_stats_base_hour_key,
        'is_hour_key': tool_stats_base_is_hour_key,
        'hour_slots': list(hour_slots),
        'hour_since': now - TOOL_STATS_HOUR_BUCKETS * 3600,
    })
    hevents = tool_stats_base_recent_rows(events, now)
    hrecipes = tool_stats_base_recent_rows(recipes, now)
    hmiss = tool_stats_base_recent_rows(miss_rows, now)
    hjournal = tool_stats_base_recent_rows(journal, now)
    hdata: dict = {s['id']: {} for s in sections}
    _tool_stats_buckets(hevents, hrecipes, hmiss, hdata, items, modules, recipes_path,
                        show_queries, root=root, origin=origin, aliases=aliases,
                        outcome_map=outcome_map, bucket_key=tool_stats_base_hour_key,
                        exit_crash_codes=exit_crash_codes)
    hdata['recipes'] = tool_stats_recipes_collect(
        hevents, hrecipes, root, now, show_queries, journal=hjournal, catalog=catalog,
        origin=origin, bucket_key=tool_stats_base_hour_key)[0]
    _tool_stats_journal_buckets(hjournal, hdata, items, recipes_path, root=root,
                                aliases=aliases, recipe_show_keys=recipe_show_keys,
                                bucket_key=tool_stats_base_hour_key)
    tool_stats_tests_collect(hjournal, hdata['clacoto'], items['clacoto'],
                             bucket_key=tool_stats_base_hour_key)
    tool_stats_tests_callers_collect(tool_stats_base_recent_rows(journal_all, now), hdata['clacoto'],
                                     items['clacoto'], bucket_key=tool_stats_base_hour_key)
    tool_stats_lint_collect(hjournal, hdata['code_lint'], items['code_lint'],
                            bucket_key=tool_stats_base_hour_key)
    # Coverage: recorded snapshots only, bucketed by their event hour; the fresh walk is a
    # day-shaped act (roots empty, pending dropped — the model never records on this pass).
    tool_stats_tests_coverage_collect([], hjournal, hdata['clacoto'], now=now,
                                      bucket_key=tool_stats_base_hour_key)
    hdata['retro'] = tool_stats_retro_collect(
        hevents, hmiss, hjournal, outcome_map, retro_records,
        since=now - TOOL_STATS_HOUR_BUCKETS * 3600, until=now,
        recipes_path=recipes_path, root=root, aliases=aliases, show_queries=show_queries,
        bucket_key=tool_stats_base_hour_key)[0]
    for sid in data:
        data[sid].update(hdata[sid])
    # The latest-occurrence timestamp is bookkeeping for the merge above, not item metadata.
    for meta in (items.get('search') or {}).get('searchlog', {}).values():
        meta.pop('_t', None)
    _tool_stats_cap_items(data, items)
    try:                                # the approved looks of the hooks: declared beside the renderers
        from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_catalog
        items['hooks']['hook_widgets'] = clacoto_hook_widgets_catalog()
    except Exception:                   # noqa: BLE001 — the page stands without the widgets tab
        pass
    for section in sections:
        section['data'] = data[section['id']]
        section['items'] = items[section['id']]
        if section['id'] == 'clacoto':
            for w in section['widgets']:
                if w.get('id') == 'slots':
                    w['state'] = slots_live      # the live pool, read once above
    # Extension sections (base ← extensions): discovered via the `clacoto.stats_sections` entry-point
    # group AND the installed plugins' sidecars (the plugin mode the hourly refresh runs in),
    # collected time-boxed and failure-soft — a broken/slow section degrades to one "unavailable"
    # line, never breaks the report. The base names no extension.
    ext_sections = clacoto_stats_sections_collect(window)
    # A section id the base already owns stays the base's ONE page: a plugin registered under a base
    # id (an older build that still shipped its own Retro page, for one) does not get a second copy
    # of it under its own menu level. The rule reads ids, never names — the base still names none.
    ext_sections = [one for one in ext_sections if one['id'] not in data]
    sections.extend(ext_sections)
    # The Overview redesign (owner 20.12): the extension KPI fold stopped — the page answers with
    # six health tiles, not with a number per plugin; every extension's KPI stays on its own page.
    project_keys = sorted({p for section in sections for day in section['data'].values() for p in day})
    # Retro (design 20.12): the section embeds the ONE decisions report (the same engine and state
    # as `cct usage --decisions`), its project-scoped copies for the page's project filter, the
    # last-record stamp and the thresholds the knobs draw. The report is built here once per
    # model; the rolling-hour pass reuses it through the collector's memo.
    retro_section = next((s for s in sections if s.get('id') == 'retro'), None)
    if retro_section:
        retro_meta = (items.get('retro') or {}).get('meta') or {}
        retro_section['meta'] = {
            'last_record_t': float(retro_meta.get('last_record_t') or 0.0)}
        all_report = {}
        try:
            all_report = tool_stats_retro_decisions(events, root, now, retro_records,
                                                     show_queries=show_queries)
        except Exception:  # noqa: BLE001 — a broken decisions build degrades the page, not the model
            all_report = {}
        retro_section['decisions'] = all_report
        scope_reports = {}
        buckets = (TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                   TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_OTHER_BUCKET)
        for key in project_keys:
            if key in buckets or str(key).startswith('('):
                continue
            try:
                scope_reports[key] = tool_stats_retro_decisions(
                    events, root, now, retro_records, scope='project', project=key,
                    show_queries=show_queries)
            except Exception:  # noqa: BLE001 — one scope failure leaves its report absent
                continue
        retro_section['decisions_by_scope'] = scope_reports
        weights = all_report.get('weights') or {}
        knobs = [
            {'label': 'Recency half-life',
             'value': f"{weights.get('half_life', 14.0)} d"},
            {'label': 'Project bonus',
             'value': str(weights.get('project_bonus', 0.5))},
            {'label': 'Lost-minute weight',
             'value': str(weights.get('minutes_weight', 0.1))},
            {'label': 'Same-intent overlap', 'value': str(all_report.get('jaccard', 0.6))},
            {'label': 'Retire after unused', 'value': f"{all_report.get('remove_days', 60)} d"},
            {'label': 'Later returns after',
             'value': f"{all_report.get('later_days', 7)} d or weight × "
                      f"{all_report.get('later_growth', 1.5)}"},
            {'label': 'Probes & bench', 'value': 'excluded'},
        ]
        for widget in retro_section.get('widgets') or []:
            if widget.get('id') == 'retro_thresholds':
                widget['items'] = knobs
    start = (datetime.fromtimestamp(since_ts).date() if days
           else _tool_stats_first_date(events, recipes, miss_rows, now, journal, tokens,
                                       time_sessions))
    if not days:
        # "all": an extension may carry older history than the base sources — cover its days too.
        for section in sections:
            for day in section['data']:
                try:
                    earlier = datetime.strptime(day, '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    continue
                if earlier < start:
                    start = earlier
    day_list = [(start + timedelta(days=i)).strftime('%Y-%m-%d')
                for i in range((datetime.fromtimestamp(now).date() - start).days + 1)]
    # B6: per-tool use metadata beside the daily rows the use bands already count. The page still
    # derives its selected-interval split client-side (`useBands`); the item meta carries the whole
    # collection window's count, band and day list so a plain row can show the same run-days answer.
    _tool_stats_use_meta(data.get('tools') or {}, items.get('tools') or {}, day_list)
    # The first day any section's buckets carry a live number (model 29): the tiles state
    # "no baseline (data from <this day>)" while the previous window is empty, and the model's
    # default interval answers to the same age (7d until the history reaches 2 × 30d).
    data_first = _tool_stats_data_first(sections)
    # Item 11: the idle line says "since <section data start>", never the global Time start:
    # run/search data began 2026-12-02 while Time's wall clock began 2026-11-05.
    for section in sections:
        section['data_first'] = _tool_stats_data_first([section])
        if section.get('id') == 'code_lint' and section.get('data_first'):
            # B5: the page documents the first measurement day as the debt baseline (the D page
            # reads it instead of calling a window with no lint data a zero start).
            goals = next((w for w in section.get('widgets') or []
                          if w.get('id') == 'lint_goals'), None)
            if goals is not None:
                line = (f"First lint measurement: {section['data_first']} — debt and its rule "
                        'bars read the latest whole snapshot of every repo, and a rule retired '
                        'by that snapshot carries a zero at its timestamp.')
                lines = goals.setdefault('lines', [])
                if line not in lines:
                    lines.append(line)
    windows = tool_stats_base_windows(day_list, hour_slots, now)
    return {
        'version': TOOL_STATS_MODEL_VERSION,
        # The hour slots of the last TOOL_STATS_HOUR_BUCKETS h (model 21): sorted hour keys the
        # sections may carry buckets under — the 24 h view's time axis, DST-safe by construction
        # (a repeated wall hour stands once, a skipped one never appears).
        'hours': hour_slots,
        'meta': {
            'title': 'Clacoto dashboard', 'mode': 'live',
            'project': short if project else 'all projects', 'root': root,
            'generated': now,
            'generated_text': datetime.fromtimestamp(now).strftime('%d.%m.%Y %H:%M'),
            'window_days': days or len(day_list), 'since': since_ts, 'until': now,
            'interval': interval or _tool_stats_default_interval(data_first, day_list),
            'data_first': data_first,
            # The ONE interval selection (model 35): every page interval's current and immediately
            # preceding equal-length bucket keys, computed from the same rolling-window rule the
            # terminal summary and the base collectors use. The page reads these keys instead of
            # re-deriving a window from the day list.
            'windows': windows,
            'event_checks': tool_stats_event_checks_count(journal_all),
            'custom_since': since, 'custom_until': until,
            'show_queries': bool(show_queries),
            # The universal tools row (model 33, contract.md): where the tools live, their version,
            # the range the core declares and the verdict — Overview and About show it, an
            # out-of-range install raises the warning flag there.
            'tools': _tool_stats_tools_state(),
            # The selector's options come from the project rule and the machine's registry — not from
            # the labels the journals happened to carry (owner 19.12): the connected projects, the one
            # layer/plugins entry and the one legacy entry. `project_keys` stays every bucket the
            # collection produced, so a page that lists what the window held still tells the truth.
            'projects': _tool_stats_projects_offered(root, project_keys),
            'project_keys': project_keys,
            # The key+label pair of every bucket (the one function), so a page filters by
            # key and shows the label without re-deriving either from the other.
            'project_key_labels': {label: {'key': tool_stats_base_project_key(label)[0],
                                           'label': tool_stats_base_project_key(label)[1]}
                                   for label in project_keys},
            # The not-a-project entries the window may carry (model 29): the Overview's projects
            # table groups exactly these under its collapsed bucket header (the redesign §b5).
            'buckets': [TOOL_STATS_LAYER_BUCKET, TOOL_STATS_LEGACY_BUCKET,
                        TOOL_STATS_EXTERNAL_BUCKET, TOOL_STATS_OTHER_BUCKET],
            'catalog': len(funcs), 'catalog_used': used,
            'catalog_used_pct': round(100 * used / len(funcs), 1) if funcs else 0.0,
            'footer': 'Sources: the usage journal (live events; probes and synthetic runs excluded), '
                      'the recipe shown journal, the miss registry, the unified event journal '
                      '(hook.timing, gate.decision, gate.stray_file, deploy.integrate, find.show, '
                      'tool.run) and the Claude transcripts (token counts and search-outcome '
                      'categories only). Project attribution '
                      'resolves the cwd to the git main repository (a linked worktree counts under its '
                      'project); old records without cwd fall back to the session map and the label. '
                      'A search whose label resolves to no real project (the machinery bench/probe '
                      'labels, an unattributable legacy label) is dropped as synthetic. The search '
                      'outcome is what solved the task next in the session — a found tool run '
                      '(verified ✓), another tool run within 5 min and in-namespace (inferred ↪?, '
                      'unverified), an unclear run (?), or hand-solved (own code / shell / web / '
                      'subagent / answer); categories and tool names only, no command bodies or file '
                      'contents. '
                      + ('Tool names, counts and journal query texts — no prompt text, no command bodies. '
                         'The report is local; use --hide-queries to reduce queries to top words for sharing.'
                         if show_queries else
                         'Tool names and counts only; query texts are reduced to top words (length >= 4). '
                         'No prompt text, no command bodies, no transcript text. '
                         'Full query texts are shown by default (the report is local).'),
        },
        'days': day_list,
        'sections': sections,
        # The feeds: data the model carries that no page draws — the terminal summary reads them.
        'feeds': {'tokens': {'data': tokens_data, 'items': tokens_items}},
    }


def tool_stats_summary(model: dict, interval: str = '', project: str = '',
                       since: str = '', until: str = '') -> str:
    """
    The terminal picture: the key KPI lines with deltas vs the previous equal interval.

    Search: terminal stats summary with deltas, key kpi lines vs previous interval, short stats output

    Args:
        model: a `tool_stats_model` dictionary.
        interval: `24h`, `Nd`, `all` or `custom`; empty — the model's initial interval.
        project: a project label to narrow the buckets; empty — all embedded projects.
        since, until: the custom range bounds (`YYYY-MM-DD`).

    Returns:
        str: the header line and the KPI lines, ready to print; the HTML path is the caller's line.
    """
    days = _tool_stats_interval_days(model, interval, since, until)
    prev = _tool_stats_previous_days(model, days, interval, since, until)
    cur = _tool_stats_aggregate(model, 'overview', days, project)
    old = _tool_stats_aggregate(model, 'overview', prev, project) if prev else None
    sea = _tool_stats_aggregate(model, 'search', days, project)
    sea_old = _tool_stats_aggregate(model, 'search', prev, project) if prev else None
    m, o = cur['metrics'], old['metrics'] if old else None
    s, so = sea['metrics'], sea_old['metrics'] if sea_old else None
    label = _tool_stats_interval_label(model, days, interval, since, until)

    def _edge(day: str) -> str:    # readable window edges for both bucket families
        return (day.replace('T', ' ') + ':00') if tool_stats_base_is_hour_key(day) else day
    span = f'{_edge(days[0])} – {_edge(days[-1])}' if days else 'no days'
    unit = 'h' if days and tool_stats_base_is_hour_key(days[0]) else 'd'
    lines = [f"Clacoto dashboard — {model['meta']['project']} — {label} ({span})"
             + (f' vs previous {len(prev)} {unit}' if prev else '')]

    # A previous interval with NO data at all is not a comparison base: the delta shows '—'
    # (no comparison), never a misleading 'new' on every KPI. 'new' stays for a metric that is
    # itself new while the section did carry other data in the previous interval.
    ov_empty = old is not None and not _tool_stats_agg_has_data(old)
    sea_empty = sea_old is not None and not _tool_stats_agg_has_data(sea_old)

    def add(name, value, before, invert=False, pp=False, empty_prev=False):
        if value is None:  # an empty section has no rate to show
            lines.append(f'{name}: —')
            return
        text = f'{value:.1f}%' if pp else str(value)
        if empty_prev:
            lines.append(f'{name}: {text} (—)')
            return
        delta = _tool_stats_delta(value, before, invert=invert, pp=pp)
        lines.append(f'{name}: {text}' + (f' ({delta})' if delta else ''))

    def rate(src, num, den):
        # a zero denominator is silence, not a measurement: no data in the window has no rate —
        # the summary prints '—' for None (model 18, the tiles' `na` rule mirrored).
        return 100 * src.get(num, 0) / src[den] if src and src.get(den) else None

    add('Runs', m.get('runs', 0), o.get('runs', 0) if o else None, empty_prev=ov_empty)
    add('Failures (crashes)', m.get('failures', 0), o.get('failures', 0) if o else None, invert=True,
        empty_prev=ov_empty)
    add('Non-zero exits', m.get('nonzero_exits', 0),
        o.get('nonzero_exits', 0) if o else None, invert=True, empty_prev=ov_empty)
    add('Searches (probes excluded)', m.get('searches', 0), o.get('searches', 0) if o else None,
        empty_prev=ov_empty)
    add('Hit rate', rate(s, 'hits', 'finds'), rate(so, 'hits', 'finds'), pp=True, empty_prev=sea_empty)
    add('Confident hit rate', rate(s, 'shown_confident', 'shown'),
        rate(so, 'shown_confident', 'shown') if so else None, pp=True, empty_prev=sea_empty)
    add('Memory hit rate (exact)', rate(s, 'memory_trusted', 'memory_total'),
        rate(so, 'memory_trusted', 'memory_total') if so else None, pp=True, empty_prev=sea_empty)
    add('Memory hit rate (similar)', rate(s, 'memory_similar', 'memory_total'),
        rate(so, 'memory_similar', 'memory_total') if so else None, pp=True, empty_prev=sea_empty)
    add('Result cache hit rate', rate(s, 'cache_hits', 'cache_total'),
        rate(so, 'cache_hits', 'cache_total') if so else None, pp=True, empty_prev=sea_empty)
    add('Followed by a run', rate(s, 'followed', 'finds'), rate(so, 'followed', 'finds'), pp=True,
        empty_prev=sea_empty)
    add('Found tool used', rate(s, 'outcome_used', 'finds'), rate(so, 'outcome_used', 'finds'),
        pp=True, empty_prev=sea_empty)
    add('Other tool used (inferred)', rate(s, 'outcome_other', 'finds'),
        rate(so, 'outcome_other', 'finds'), invert=True, pp=True, empty_prev=sea_empty)
    add('Solved without a tool', rate(s, 'outcome_solved', 'finds'),
        rate(so, 'outcome_solved', 'finds'), pp=True, empty_prev=sea_empty)
    add('Unclear (tool ran, unverified)', s.get('outcome_unclear', 0),
        so.get('outcome_unclear', 0) if so else None, empty_prev=sea_empty)
    add('Sessions', len(cur['sessions']), len(old['sessions']) if old else None, empty_prev=ov_empty)
    shown, shown_old = m.get('recipes_shown', 0), o.get('recipes_shown', 0) if o else None
    shown_delta = '—' if ov_empty else _tool_stats_delta(shown, shown_old)
    lines.append(f"Search cards shown/recipe runs: {shown}/{m.get('recipes_run', 0)}"
                 + (f" ({shown_delta})" if shown_old is not None else ''))
    add('Zero-result searches', m.get('searches_zero', 0), o.get('searches_zero', 0) if o else None,
        invert=True, empty_prev=ov_empty)
    add('Miss registry events', m.get('miss_events', 0), o.get('miss_events', 0) if o else None, invert=True,
        empty_prev=ov_empty)
    hooks = _tool_stats_aggregate(model, 'hooks', days, project)
    hooks_old = _tool_stats_aggregate(model, 'hooks', prev, project) if prev else None
    h, ho = hooks['metrics'], hooks_old['metrics'] if hooks_old else None
    hooks_empty = hooks_old is not None and not _tool_stats_agg_has_data(hooks_old)
    add('Gate denies', h.get('denies', 0), ho.get('denies', 0) if ho else None, invert=True,
        empty_prev=hooks_empty)
    add('Converted', rate(h, 'converted', 'denies'), rate(ho, 'converted', 'denies'), pp=True,
        empty_prev=hooks_empty)
    # The tokens feed is day-resolved: the transcript cache stores per-session per-DAY counts, so
    # an hour-shaped selection has no honest buckets to read — the rolling 24 h line then states
    # the calendar days the window touched (at most two), said plainly.
    tok_days = (sorted({str(d)[:10] for d in days})
                if any(tool_stats_base_is_hour_key(d) for d in days) else list(days))
    tok = _tool_stats_aggregate(model, 'tokens', tok_days, project)['metrics']
    tok_in = tok.get('tokens_input', 0) + tok.get('tokens_cache_creation', 0)
    lines.append(('Tokens in/out (rolling 24 h, day-resolved): '
                  if len(tok_days) != len(days) else 'Tokens in/out: ')
                 + f"{tok_in}/{tok.get('tokens_output', 0)}")
    return '\n'.join(lines)


def tool_stats_report_path() -> str:
    """The stable machine-wide HTML report path for extensions: `~/.cache/clacoto/report/stats.html`.

    Search: stats report path for extensions, stable stats html path, tool_stats_report_path

    An extension (a menu button, a link) reads the report from here without recollecting; the
    self-refresh keeps it current (an installed page renderer rewrites it). The path is
    stable across runs — unlike the dated per-project copies a `--out` request lays down.

    Returns:
        str: the absolute path of the cached HTML page; it may not exist yet — a refresh builds it
        when a page renderer is installed.
    """
    return clacoto_stats_cache_paths()[0]


def tool_stats_cached_model(now: float = 0.0) -> dict | None:
    """The cached machine-wide model when fresh and of the current version; None — recompute.

    Search: load the cached stats model, fresh stats json load, cached model version check

    Args:
        now: "now" in epoch seconds; 0 — `time.time()`.

    Returns:
        dict|None: the model when `stats.json` is younger than the TTL and its version matches;
        None when missing, stale, unreadable or of another version — the caller recomputes.
    """
    now = float(now or time.time())
    path = clacoto_stats_cache_paths()[1]
    try:
        st = os.stat(path)
        if now - st.st_mtime > CLACOTO_STATS_CACHE_TTL_S:
            return None
        with open(path, encoding='utf-8') as handle:
            model = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(model, dict) or model.get('version') != TOOL_STATS_MODEL_VERSION:
        return None
    if not isinstance(model.get('sections'), list) or not isinstance(model.get('days'), list):
        return None
    return model


# How long a synchronous refresh waits for another refresher's model before giving up.
TOOL_STATS_REFRESH_WAIT_S = 600.0


def tool_stats_refresh(interval: str = '', since: str = '', until: str = '',
                       now: float = 0.0) -> dict:
    """Recollect the machine-wide model and write the stable outputs; the lock is taken and released.

    Search: refresh the cached stats report, recompute and write stable stats outputs

    This is what the detached child (`--refresh --quiet`) and a manual `--refresh` run: one
    collection over the full window, then `stats.html` + `stats.json` (+ `about.html` when the
    layer carries the page) in the stable cache folder. The refresh lock is taken here when free
    (so a concurrent tick does not spawn a second refresher) and released at the end, even on a
    stumble. A filtered request (`--project`, `--root`, `--days`, `--show-queries`, `all`) never
    comes here — it keeps the legacy fresh-collect path and does not touch the machine-wide cache.

    Args:
        interval: the initial interval selection for the page; empty — the default.
        since, until: the custom range bounds (`YYYY-MM-DD`).
        now: "now" in epoch seconds; 0 — `time.time()`.

    Returns:
        dict: the freshly collected model, also written to the cache.
    """
    if not clacoto_stats_cache_lock_acquire():
        # Another refresher owns the lock. Wait for its model instead of building a second copy
        # over the same transcripts (the memory blow-up when two refreshes overlap), then reuse it.
        deadline = time.time() + TOOL_STATS_REFRESH_WAIT_S
        while True:
            model = tool_stats_cached_model(now)
            if model is not None:
                return model
            if not clacoto_stats_cache_lock_fresh():
                break
            if time.time() >= deadline:
                model = tool_stats_cached_model(now)
                if model is not None:
                    return model
                raise RuntimeError('stats refresh is already running')
            time.sleep(0.5)
        if not clacoto_stats_cache_lock_acquire():
            model = tool_stats_cached_model(now)
            if model is not None:
                return model
            raise RuntimeError('stats refresh is already running')
    try:
        model = tool_stats_model(days=TOOL_STATS_WINDOW_DAYS,
                                 interval=interval or TOOL_STATS_DEFAULT_INTERVAL,
                                 since=since, until=until, now=now, record_coverage=True)
        return _tool_stats_cache_write(model)
    finally:
        clacoto_stats_cache_lock_release()


def tool_stats_renderer():
    """The installed renderer's page writer `(model, path) -> path`; None when no renderer is there.

    Search: find the stats page renderer, stats renderer discovery, stats html delegate seam

    The base owns the model; the page belongs to a renderer extension, discovered through the
    `clacoto.stats_renderer` entry-point group (and the plugin sidecars) by `clacoto_stats_renderer`
    — the base names no extension (rule 6). Discovery is failure-soft and needs no extension to be
    importable: the base collects, summarizes and caches the model without one. None means "no
    renderer installed": the caller prints `TOOL_STATS_RENDERER_HINT` rather than rendering nothing.
    """
    if clacoto_stats_renderer() is None:
        return None
    return lambda model, path='': clacoto_stats_renderer_page(model, path)


def tool_stats_render_page(model: dict, path: str = '') -> str:
    """The model as the HTML page through the installed renderer; the written path, '' when none.

    Search: render the stats model page via renderer, stats html page delegate, write stats page

    The single seam the CLI and the cache use to turn the base model into the self-contained page.
    '' means no renderer is installed — the caller decides whether that is a plain hint (the default
    run) or an error (an explicit `--html/--out/--open/--pdf`). A page written into a project's
    `.clacoto/` keeps the base's gitignore plumbing (`report/` stays out of git).
    """
    renderer = tool_stats_renderer()
    if renderer is None:
        return ''
    path = renderer(model, path)
    root = str((model.get('meta') or {}).get('root') or '')
    if path and root and path.startswith(os.path.join(root, CLACOTO_DIR) + os.sep):
        try:  # the project machinery owns the ignore row; a failure must not drop the report
            from clacoto.project.project_tools import _project_tools_core_ignore
            _project_tools_core_ignore(Path(root))
        except Exception:
            pass
    return path


def tool_stats_render_legacy_html(data: dict) -> str:
    """The legacy `tool_stats_collect` dict as an HTML page through the installed renderer; '' when none.

    Search: render legacy stats collect html via renderer, hook tool-stats html delegate

    The hook's `/tool-stats html|pdf` path keeps working: the card-building and the layout live
    with the renderer extension, the base only forwards the collect dict through the
    `clacoto.stats_renderer` discovery. '' means no renderer offers a legacy page — the hook shows
    the install hint instead of a file.
    """
    return clacoto_stats_renderer_legacy(data)


def tool_stats_report(data: dict) -> str:
    """
    A statistics report in words and tables for the terminal: totals, tools, weak searches,
    recipes, misses, breakdown by day — markdown.

    Search: statistics report in words and tables, totals tools weak searches for terminal, render the stats report

    Args:
        data: a `tool_stats_collect` dictionary.

    Returns:
        str: ready-to-print text; empty sections are dropped (except the totals and table headers).
    """
    t = data['totals']
    lines = [f"# Tools — {data['project']} — over {data['days']} d.",
             f"Root: `{data['root']}`", '',
             '## Statistics',
             f"- Catalog: {t['catalog']} functions, launched {t['catalog_used']} ({t['catalog_used_pct']}%)",
             f"- Searches: {t['searches']}; empty {t['searches_zero']}, weak {t['searches_weak']}, "
             f"ended in a launch {t['searches_followed']} ({t['followed_pct']}%)",
             f"- Runs: {t['runs']}; sessions: {t['sessions']}",
             f"- Search cards shown: {t['recipes_shown']}; recipe runs: {t['recipes_run']}",
             f"- Miss registry: {t['miss_events']} events, {t['miss_groups']} distinct queries", '']
    if data['tools']:
        lines += ['## Tools (top by runs)', '| Tool | Runs | Shown in search '
                  '| Shown but not run | Last run |', '|---|---|---|---|---|']
        lines += [f"| {r['name']} | {r['runs']} | {r['shown']} | "
                  f"{'yes' if r['shown_not_run'] else '—'} | {r['last']} |" for r in data['tools']]
        lines.append('')
    if data['weak']:
        lines += ['## Weak and empty searches', '| Times | Query | What the lexicon offered |', '|---|---|---|']
        lines += [f"| {r['count']} | «{r['query']}» | {r['offered'] or '—'} |" for r in data['weak']]
        lines.append('')
    if data['recipes']:
        lines += ['## Recipes', '| Query | Shown | Saved | Run | Last | Why | Tool chain |',
                  '|---|---|---|---|---|---|---|']
        lines += [f"| {r['query']} | {r['shown']} | {r['saved']} | {r['runs']} | {r['last']} "
                  f"| {r['why'] or '—'} | {_tool_stats_chain_plain(r['chain'])} |" for r in data['recipes']]
        lines.append('')
    if data['misses']:
        lines += ['## Not found / requested', '| Times | Project | Query | Sessions | Last '
                  '| Context |', '|---|---|---|---|---|---|']
        lines += [f"| {r['count']} | {r['project']} | «{r['step']}» | {r['sessions']} | {r['last']} "
                  f"| {r['context'][:60]} |" for r in data['misses']]
        lines.append('')
    if data['daily']:
        lines += ['## By day', '| Date | Searches | Runs | Misses |', '|---|---|---|---|']
        lines += [f"| {r['date']} | {r['searches']} | {r['runs']} | {r['misses']} |" for r in data['daily']]
    return '\n'.join(lines)


def tool_stats_reports_dir() -> str:
    """
    Where to put report files: `TOOL_STATS_REPORTS_DIR` from the environment, then from `.env.local`
    and `.env` of the project root (that is how a project deployment sets the variable); without
    the variable — `.clacoto/report/` inside the current project root. A relative value is counted
    from the project root, `~` is expanded.

    Search: where to put report files, reports dir from env then env local, the stats reports directory

    Returns:
        str: the expanded path to the reports folder; the folder may not exist yet.

    ⚠ The folder must be visible: snap browsers (Firefox) do not open files from hidden
    `~/.cache` — "Access to the file was denied". So in the project the report lies in
    `.clacoto/report/`, and only a repository without `.clacoto` goes to `~/.cache` — there
    there is no point creating a layout folder. A value from `.env` is taken as is,
    edge quotes are stripped.
    """
    value = os.environ.get(TOOL_STATS_REPORTS_ENV, '')
    root = _tool_stats_root()
    if not value:
        for name in ('.env.local', '.env'):
            try:
                with open(os.path.join(root, name), encoding='utf-8') as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith(TOOL_STATS_REPORTS_ENV + '='):
                            value = line.split('=', 1)[1].strip().strip('"\'')
                            break
            except OSError:
                continue
            if value:
                break
    # the old consumer wrote to `project_ai/report/`; an explicit setting (absolute path)
    # and an already created new folder have priority; `project_ai/` is never created.
    if (not value and not os.path.isabs(TOOL_STATS_REPORTS_DIR)
            and not os.path.isdir(os.path.join(root, TOOL_STATS_REPORTS_DIR))
            and os.path.isdir(os.path.join(root, CLACOTO_LEGACY_DIR, 'report'))):
        value = os.path.join(root, f'{CLACOTO_LEGACY_DIR}/report')
    if (not value and not os.path.isabs(TOOL_STATS_REPORTS_DIR)
            and not os.path.isdir(os.path.join(root, CLACOTO_DIR))):
        # a repository without `.clacoto` (and a checkout of the layer itself): no layout
        # folder here — reports go to `~/.cache/clacoto/report/<project>`.
        value = os.path.join(os.path.expanduser('~'), '.cache', 'clacoto', 'report',
                             os.path.basename(root.rstrip('/')) or 'project')
    value = os.path.expanduser(value or TOOL_STATS_REPORTS_DIR)
    return value if os.path.isabs(value) else os.path.join(root, value)


def tool_stats_kpi_value(model: dict, section_id: str, widget: dict, days: list,
                         project: str = '') -> float | int | None:
    """One KPI widget's value over an interval — the exact Python mirror of the page's `kpiCompute`.

    Search: kpi value from model, mirror kpiCompute, dom json kpi equality, overview kpi value.

    The DOM-vs-JSON acceptance reads the page's `data-value` and compares it to this: the terminal
    model and the rendered page must not drift. `source` reads another section's buckets (the
    Overview's per-section KPIs); a duration stat returns None when nothing was measured (the page
    shows 'n/a'); a ratio with a zero denominator is None too — silence is not a zero (model 18).

    Args:
        model: a `tool_stats_model` dictionary.
        section_id: the section the widget belongs to (its default bucket source).
        widget: the KPI widget spec (`metric`/`num`/`den`/`stat`/`agg`/`items`/`source`/`value`).
        days: the interval's day strings.
        project: a project label to narrow the buckets; empty — all.

    Returns:
        float|int|None: the value; None — an unmeasured duration stat or a ratio with no
        denominator in the window.
    """
    w = widget
    if w.get('value') is not None:
        return float(w.get('value') or 0)
    source = w.get('source') or section_id
    days = _tool_stats_family_days(model, source, days)   # so the `last`/`max` loops read the same
    agg = _tool_stats_aggregate(model, source, days, project)
    if w.get('stat') in ('median', 'p95'):
        if w.get('dur_key'):
            vals = list(agg['tool_durs'].get(w['dur_key'], []))
        elif w.get('dur_keys_of'):
            # durations keyed by an item map's own names (the deploy runs sit in `tool_durs` under
            # repo names next to step names): only the keys of the named map count into the stat.
            vals = [v for k in (agg['items'].get(w['dur_keys_of']) or {})
                    for v in agg['tool_durs'].get(k, [])]
        else:
            vals = [v for lst in agg['tool_durs'].values() for v in lst]
        if not vals:
            return None
        return _tool_stats_quantile(vals, 0.5 if w['stat'] == 'median' else 0.95)
    if w.get('agg') == 'union':
        return len(agg['sessions'])
    sec = next((x for x in model.get('sections') or [] if x.get('id') == source), None) or {}
    if w.get('cap'):
        # the worst measured value against the ceiling the RECORD carried (the suite memory vs the
        # cap the slot gave the run): each day's `items` rows are read straight from the buckets —
        # a summed average would hide the one run that touched the wall — and the day's own limit
        # metric rules; a run that knew no cap falls back to the declared pool default.
        c = w['cap']
        slot = c.get('slot', 0)
        worst = None
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                bucket = by_proj.get(proj) or {}
                limit = (bucket.get(c.get('limit')) or c.get('fallback') or 0)
                if not limit:
                    continue
                for row in (bucket.get(c.get('items')) or {}).values():
                    value = row[slot] if isinstance(row, list) else row
                    if value and (worst is None or value / limit > worst):
                        worst = value / limit
        return None if worst is None else 100 * worst
    if w.get('agg') == 'top_share':
        # the biggest part of a last-value map as a share of the whole (which rule owns the debt):
        # every key keeps its LAST value in the window (an item map sums across days, so the days
        # are walked directly); `split` folds compound `a|b` keys onto their first part.
        sep = w.get('split')
        last: dict = {}
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                for key, value in ((by_proj.get(proj) or {}).get(w.get('items')) or {}).items():
                    last[key] = value
        parts: dict = {}
        for key, value in last.items():
            value = value[0] if isinstance(value, list) else value
            head = key.split(sep, 1)[0] if sep else key
            parts[head] = parts.get(head, 0) + (value or 0)
        total = sum(parts.values())
        return 100 * max(parts.values()) / total if parts and total else None
    if w.get('calc') == 'fresh_repos':
        # projects whose map row carries a stamp no older than `within_h` hours at the window's
        # end (which repos' lint actually ran): each key keeps its LAST row in the window and that
        # row's own stamped time (slot 1 — the carrying fold preserves the original stamp).
        if not days:
            return 0
        metas = (sec.get('items') or {}).get(w.get('items'), {})
        last_t: dict = {}
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                for key, row in ((by_proj.get(proj) or {}).get(w.get('items')) or {}).items():
                    if isinstance(row, (list, tuple)) and len(row) > 1:
                        last_t[key] = row[1]
        # The window's END is the model's generated time, not the end of the last day bucket:
        # just after midnight a snapshot from 23:40 yesterday is one hour old, not stale. The
        # old end-of-day arithmetic called the future midnight and dropped it at 00:40.
        until = float((model.get('meta') or {}).get('until') or 0.0)
        if until:
            lo = until - float(w.get('within_h') or 24) * 3600
        else:
            fmt, tail = ('%Y-%m-%d', 86399) if not tool_stats_base_is_hour_key(days[-1]) \
                else ('%Y-%m-%dT%H', 3599)
            lo = datetime.strptime(days[-1], fmt).timestamp() + tail \
                - float(w.get('within_h') or 24) * 3600
        return len({str((metas.get(key) or {}).get('project') or key.split('|')[-1])
                    for key, t in last_t.items() if t and float(t) >= lo})
    if w.get('agg') == 'last':
        # the latest value of a latest-value metric (the suite's collected count): each project's
        # most recent day carrying it in the interval, summed across the projects in scope.
        latest: dict = {}
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                value = (by_proj.get(proj) or {}).get(w.get('metric'))
                if value is not None:
                    latest[proj] = value
        return sum(latest.values()) if latest else 0
    if w.get('agg') == 'max':
        # the highest value of the metric over the whole window — across the days and the projects
        # in scope (the memory tiles: the highest run total / single worker, not the last day's).
        top = None
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                value = (by_proj.get(proj) or {}).get(w.get('metric'))
                if value is not None and (top is None or value > top):
                    top = value
        return top if top is not None else 0
    if w.get('agg') == 'active_projects':
        runs: dict = {}
        for day in days:
            by_proj = (sec.get('data') or {}).get(day) or {}
            for p in ([project] if project else list(by_proj)):
                runs[p] = runs.get(p, 0) + (by_proj.get(p) or {}).get('runs', 0)
        return sum(1 for v in runs.values() if v > 0)
    if w.get('agg') == 'keys':
        # the keys of an item map whose row slot is positive: slot 0 by default (a row that is
        # a bare number counts as its own slot 0), `slot` names another position — the Deploy
        # landed-branches tile counts the `ok` slot of `branches`, not the `runs` one
        merged = agg['items'].get(w.get('items'), {})
        slot = int(w.get('slot') or 0)
        return sum(1 for row in merged.values()
                   if (((row[slot] if slot < len(row) else 0) if isinstance(row, list) else row) or 0) > 0)
    if w.get('agg') == 'candidates':
        # executed sequences whose interval count reaches the threshold, that the search does not
        # assemble (the static `assembled` flag) and that the person has not marked "not needed"
        # (the dismissed store) — the JS kpiCompute mirrors this.
        merged = agg['items'].get(w.get('items'), {})
        metas = (sec.get('items') or {}).get(w.get('items'), {})
        return sum(1 for key, row in merged.items()
                   if (row[0] if isinstance(row, list) else row) >= TOOL_STATS_RECIPE_CANDIDATE_MIN
                   and not (metas.get(key) or {}).get('assembled')
                   and not (metas.get(key) or {}).get('dismissed'))
    if w.get('agg') == 'new':
        metas = (sec.get('items') or {}).get(w.get('items'), {})
        if not days:
            return 0
        # Window edges of the selection's own bucket family: day keys span calendar days, hour
        # keys (the rolling 24 h window) span their hours.
        def _edge(day: str, is_end: bool) -> float:
            fmt, tail = ('%Y-%m-%d', 86399) if not tool_stats_base_is_hour_key(day) \
                else ('%Y-%m-%dT%H', 3599)
            return datetime.strptime(day, fmt).timestamp() + (tail if is_end else 0)
        lo = _edge(days[0], False)
        hi = _edge(days[-1], True)
        return sum(1 for m in metas.values() if lo <= (m.get('first_t') or 0) <= hi)
    if w.get('num') is not None:
        den = agg['metrics'].get(w.get('den'), 0) or 0
        if not den:
            return None       # a zero denominator is silence, not a measurement: the tile shows
                              # its `na` glyph, never a bare 0.0 % (model 18; the JS kpiCompute mirrors)
        ratio = (agg['metrics'].get(w['num'], 0) or 0) / den
        return ratio if w.get('format') == 'dec' else 100 * ratio
    value = agg['metrics'].get(w.get('metric'), 0) or 0
    if value == 0 and w.get('capable'):
        # a zero of a metric that could not have been nonzero here is not a fact, it is silence:
        # no day in the window carries a run even able to take the marker (`born`) — the tile shows
        # its `na` glyph with the note, never a bare 0. The JS kpiCompute mirrors this exactly.
        born = str(w.get('born') or '')
        for day in days:
            if born and day < born:
                continue
            by_proj = (sec.get('data') or {}).get(day) or {}
            for proj in ([project] if project else list(by_proj)):
                if (by_proj.get(proj) or {}).get(w['capable']):
                    return value
        return None
    return value


def _tool_stats_acquire(*, refresh=False, interval='', since='', until='', project='', root='',
                       days=0, show_queries=True) -> tuple:
    """The report model for a request: the fresh-collect path when filtered, else the stable cache.

    Search: stats model acquire, filtered fresh collect or cached model, stats cache read path

    The ONE owner of the acquisition rule: a filtered or legacy request keeps the fresh-collect
    path and never touches the machine-wide cache; the default machine-wide shape answers from
    the cache (recompute when stale or `refresh`). `cct stats` and the public report API
    (`clacoto_report.model`) share this path so they can never drift apart.

    Args:
        refresh: True — ignore the cached model and recompute.
        interval: `24h`, `Nd`, `all` or `custom`; empty — the default.
        since, until: the custom range bounds (`YYYY-MM-DD`).
        project, root: the project filter; any set — the request is filtered.
        days: legacy explicit window in days; 0 — derive it from the interval.
        show_queries: False (queries reduced to words) marks the request filtered.

    Returns:
        tuple: `(model, filtered, interval)` — the model, whether the fresh path was taken,
        and the interval as adjusted for the window (`Nd` when `days` set it).
    """
    if days:
        window, interval = days, f'{days}d'
    elif interval == 'all':
        window = 0
    else:
        window = TOOL_STATS_WINDOW_DAYS
        match = re.fullmatch(r'(\d+)d', interval)
        if match and int(match.group(1)) > window:
            window = int(match.group(1))
    filtered = bool(project or root or days or not show_queries
                    or interval == 'all' or window > TOOL_STATS_WINDOW_DAYS)
    if filtered:
        model = tool_stats_model(days=window, project=project, root=root,
                                 interval=interval or TOOL_STATS_DEFAULT_INTERVAL,
                                 since=since, until=until, show_queries=show_queries)
    else:
        model = None if refresh else tool_stats_cached_model()
        if model is None:
            model = tool_stats_refresh(interval=interval or TOOL_STATS_DEFAULT_INTERVAL,
                                       since=since, until=until)
    return model, filtered, interval


def _tool_stats_chain_plain(steps: list) -> str:
    """The step chain as plain text (markdown report): «step text» and the choice marks without colour.

    Search: step chain as plain markdown text, choice marks without colour, render the chain as text
    """
    out = []
    for step in steps or []:
        marks = ''.join(text for _kind, text in _tool_stats_step_parts(step))
        out.append(f'«{step.get("text") or ""}» {marks}'.strip())
    return '; '.join(out) or '—'


def _tool_stats_step_parts(step):
    """The show hook's step marks; without the hooks floor (a wheel) — the plain step text.

    The import is lazy: `claude_hook` lives in `hooks/`, outside the wheel; importing
    this module must not need it.
    """
    try:
        from claude_hook.claude_hook_recipe_show import claude_hook_recipe_show_step_parts
    except ImportError:
        return [('plain', str(step.get('text') or ''))]
    return claude_hook_recipe_show_step_parts(step)


def _tool_stats_cache_write(model: dict) -> dict:
    """Write the stable outputs atomically; return the model written.

    Search: write the stable stats cache outputs, atomic stats json write, cache stats html via renderer

    `stats.json` and `about.html` are the base's own; the HTML page (`stats.html`) belongs to the
    renderer extension — written here only when one is discovered. Without a renderer the
    cache still holds the model and the About page, and `cct stats` says how to get one. The
    about page is copied beside the report when the installed layer carries it: the copy is the
    address the report's sidebar item opens from `file://` (the dashboard's page server answers
    the same relative link at its own `/about.html` route — model 19); the model's `meta.about`
    flag tells the page whether that item shows, and no About content rides in the model itself.
    Each file is written to a
    temporary sibling and renamed, so a reader (the browser's meta refresh) never sees a half file.
    The returned model carries the `about` flag — the same one embedded in `stats.json`.
    """
    html_path, json_path, _lock = clacoto_stats_cache_paths()
    folder = os.path.dirname(html_path)
    os.makedirs(folder, exist_ok=True)
    about = _tool_stats_about_copy(folder)
    model = {**model, 'meta': {**(model.get('meta') or {}), 'about': about}}
    renderer = tool_stats_renderer()
    if renderer is not None:
        renderer(model, html_path)
    _tool_stats_atomic_write(json_path, json.dumps(model, ensure_ascii=False))
    return model


def _tool_stats_about_copy(folder: str) -> bool:
    """Place the About page beside the report; True when it is there.

    Search: copy the about clacoto page beside the report, about page presence

    Two sources, in order: the checkout's `docs/reference/clacoto_about.html` (the generated source, the
    freshest in a dev tree) and — when there is no checkout (a pip/wheel install, which ships no
    `docs/`) — the copy carried inside the package (`clacoto/docs_/about/clacoto.html`, mirrored
    from the checkout page by `docs_about_packaged_sync` and guarded by its test). Absence of both
    is graceful — the menu item hides. The checkout root comes from `config_root_layer_checkout`
    (None in a wheel), never a bare `parents[n]` climb. A copy already beside the report (a shared
    folder) also counts: the relative link works.
    """
    import shutil                                           # noqa: PLC0415 — the rare refresh path
    from clacoto_tools.config_.config_root import config_root_layer_checkout  # noqa: PLC0415
    target = os.path.join(folder, 'about.html')
    checkout = config_root_layer_checkout(__file__)
    source = checkout / DOCS_ABOUT_PAGE if checkout else None
    if source is not None and source.is_file():
        try:
            shutil.copyfile(source, target)
        except OSError:
            pass
    elif not os.path.isfile(target):
        data = docs_about_packaged()
        if data is not None:
            try:
                with open(target, 'wb') as out:
                    out.write(data)
            except OSError:
                pass
    return os.path.isfile(target)


def _tool_stats_atomic_write(path: str, text: str) -> None:
    """Write text to a temporary sibling and rename it over the target — a reader never sees a half file.

    Search: atomic text write rename, write a file atomically

    The mechanics live in the public `file_.file_write_atomic`; this name stays
    for the module's own call sites.
    """
    file_write_atomic(path, text, mode=0o600)


def _tool_stats_is_name(value) -> bool:
    """Whether this is a short project name (not a path): the journal label is overridden by name only."""
    text = str(value or '')
    return bool(text) and os.sep not in text and not text.startswith('~') and not os.path.isdir(text)


def _tool_stats_is_dir(cwd, root: str) -> bool:
    """Whether the event folder lies inside the project root (the root itself counts too)."""
    cwd = str(cwd or '')
    return bool(cwd) and (cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep))


def _tool_stats_in_scope(event: dict, root: str, short: str, cwds: dict) -> bool:
    """Whether the event belongs to the project: the run label, the event `cwd` or the session map.

    For a run the journal label is the owner of `cwd` at the launch moment, we trust it first:
    historical run records carry no `cwd` at all. For a search the label is unreliable (a
    sub-package name), there first comes `cwd`, then the session map, and only then the label.
    """
    if str(event.get('kind') or '') == 'run' and str(event.get('project') or '') == short:
        return True
    cwd = str(event.get('cwd') or '') or cwds.get(str(event.get('session') or ''), '')
    if cwd:
        if _tool_stats_is_dir(cwd, root):
            return True
        return str(cwd).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short
    return str(event.get('project') or '') == short


def _tool_stats_funcs(catalog: list) -> list:
    """Catalog keys at the function level (`path.name`) for public functions with a description; no duplicates."""
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    keys = set()
    for row in catalog or []:
        where, name = str(row.get('where') or ''), str(row.get('name') or '')
        if (row.get('kind') == 'func' and row.get('summary') and name
                and not name.startswith(('test_', '_')) and name != 'main'
                and not where.endswith('_test.py')):
            keys.add((tool_catalog_module_name(where) + '.' + name) if where else name)
    return sorted(keys)


def _tool_stats_tools(stats: dict, last_at: dict, limit: int = TOOL_STATS_TOP) -> list:
    """Tool table rows: runs, shows, "shown but not run", last run."""
    shown = stats.get('shown') or {}
    run_names = [name for name, _n in stats['runs']]
    rows = []
    for name, runs_n in stats['runs'][:limit]:
        shown_n = sum(c for k, c in shown.items()
                      if k == name or k.startswith(name + '.') or name.startswith(k + '.'))
        last = last_at.get(name, 0.0)
        rows.append({'name': name, 'runs': runs_n, 'shown': shown_n, 'shown_not_run': False,
                     'last': datetime.fromtimestamp(last).strftime('%Y-%m-%d') if last else ''})
    for key, shown_n in sorted(shown.items(), key=lambda kv: -kv[1]):
        if len(rows) >= limit:
            break
        if any(k == key or k.startswith(key + '.') or key.startswith(k + '.') for k in run_names):
            continue
        rows.append({'name': key, 'runs': 0, 'shown': shown_n, 'shown_not_run': True, 'last': ''})
    return rows


def _tool_stats_last_runs(events: list) -> dict:
    """Time of the last run of each name: for the "Last run" column of the tool table."""
    out = {}
    for event in events:
        if event.get('kind') != 'run':
            continue
        name = tool_usage_name_key(str(event.get('name') or ''))
        if name:
            out[name] = max(out.get(name, 0.0), float(event.get('t') or 0))
    return out



def _tool_stats_search_confidence(event: dict) -> tuple:
    """One find event → `(verdict, confidence)`; the ONE confidence rule the log and shows share.

    Search: search log verdict, confident weak none mark, classify a find hit confidence.

    A zero-hit search is a miss (`none`) with no numeric score. When the event carries an
    explicit `verdict` (`confident`/`weak`/`none`) it wins — the search wrote it through the one
    confidence floor (`search.found_min_percent`). A numeric `confidence` percent fills the
    label when no explicit verdict arrived (the same floor clamp the hook uses), and rides beside
    the label as the item's `confidence` field. An old event with neither a verdict nor a
    numeric score is `weak` when the old `weak` flag says so, otherwise `unknown` (a yellow ?,
    never a confident check). There is no second score floor here.
    """
    confidence = None
    raw = event.get('confidence')
    if raw is not None:
        try:
            confidence = max(0.0, min(100.0, float(raw)))
        except (TypeError, ValueError):
            confidence = None
    verdict = event.get('verdict')
    if verdict in ('confident', 'weak', 'none'):
        return verdict, confidence
    # A find.show step names its offered hit by `lexical` rather than the find event's `hits`
    # list; both mean a result was offered. A find with no hits (and no lexical) is a miss.
    if not ((event.get('hits') or []) or event.get('lexical')):
        return 'none', confidence
    if confidence is not None:
        try:
            from clacoto.tool_.tool_find_score import tool_find_score_floor_verdict  # noqa: PLC0415
            return tool_find_score_floor_verdict(confidence), confidence
        except Exception:                # noqa: BLE001 — an unreadable floor leaves it unknown
            return 'unknown', confidence
    if event.get('weak'):
        return 'weak', None
    return 'unknown', None


def _tool_stats_search_verdict(event: dict) -> str:
    """One find event → 'confident' | 'weak' | 'none' | 'unknown' for the console search log."""
    return _tool_stats_search_confidence(event)[0]


def _tool_stats_weak(events: list, recipes: list) -> list:
    """Weak and empty searches: query repeats and what the lexicon offered for them."""
    offered_by_step = {}
    for rec in recipes:
        for step in rec.get('steps') or []:
            if isinstance(step, dict) and step.get('lexical'):
                offered_by_step.setdefault(_tool_stats_norm(step.get('text')), str(step['lexical']))
    groups = Counter()
    offered = {}
    for event in events:
        if event.get('kind') != 'find':
            continue
        hits = list(event.get('hits') or [])
        if not event.get('weak') and hits:
            continue
        query = str(event.get('query') or '').strip()
        if not query:
            continue
        key = _tool_stats_norm(query)
        groups[key] += 1
        if key not in offered:
            offered[key] = (str(hits[0]) if hits else offered_by_step.get(key, ''))
    return [{'count': n, 'query': q, 'offered': offered.get(_tool_stats_norm(q), '')}
            for q, n in groups.most_common(15)]


def _tool_stats_recipes(recipes: list, events: list) -> list:
    """Recipes by chains: shown, saved, run (`recipe` events by folder or title)."""
    groups = {}
    for rec in recipes:
        key = _tool_stats_norm(rec.get('query'))
        if not key:
            continue
        group = groups.setdefault(key, {'query': str(rec.get('query') or ''), 'shown': 0, 'saved': 0,
                                        'runs': 0, 'why': '', 'last': 0.0, 'cwd': str(rec.get('cwd') or '')})
        group['shown'] += 1
        t = float(rec.get('t') or 0)
        if t >= group['last']:  # the tool chain comes from the freshest record of the group
            group['steps'] = rec.get('steps') or []
        group['last'] = max(group['last'], t)
        saved = rec.get('saved_recipe') or {}
        if saved.get('title'):
            group['saved'] += 1
            group['why'] = str(saved['title'])
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        title = str(event.get('recipe') or '')
        for group in groups.values():
            if (title and title in group['why']) or (group['cwd'] and group['cwd'] == str(event.get('root') or '')):
                group['runs'] += 1
                break
    out = []
    for group in groups.values():
        out.append({'query': group['query'][:80], 'shown': group['shown'], 'saved': group['saved'],
                    'runs': group['runs'], 'why': group['why'], 'last_t': group['last'],
                    'chain': group.get('steps') or [],
                    'last': datetime.fromtimestamp(group['last']).strftime('%Y-%m-%d') if group['last'] else ''})
    return sorted(out, key=lambda r: (-r['shown'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_miss_groups(rows: list) -> list:
    """Miss grouping like in `tool_missing_report`, but over its own rows (folder filter)."""
    groups = {}
    for row in rows:
        stamp = float(row.get('t') or 0)
        key = (str(row.get('project') or ''), _tool_stats_norm(row.get('step')))
        group = groups.setdefault(key, {'count': 0, 'sessions': set(), 'last_t': stamp, 'last': row})
        group['count'] += 1
        group['sessions'].add(str(row.get('session') or ''))
        group['last_t'] = max(group['last_t'], stamp)
        if stamp >= group['last_t']:
            group['last'] = row
    out = []
    for group in groups.values():
        last = group['last']
        out.append({'count': group['count'], 'project': str(last.get('project') or ''),
                    'step': str(last.get('step') or ''), 'sessions': len(group['sessions']),
                    'last_t': group['last_t'],
                    'last': datetime.fromtimestamp(group['last_t']).strftime('%Y-%m-%d'),
                    'context': str(last.get('context') or '')})
    return sorted(out, key=lambda r: (-r['count'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_daily(events: list, miss_rows: list, now: float, days: int) -> list:
    """Breakdown by day: searches, runs, misses; from today back, empty days as zeros."""
    by_day = {}
    for event in events:
        if event.get('kind') not in ('find', 'run'):
            continue
        day = datetime.fromtimestamp(float(event.get('t') or 0)).strftime('%Y-%m-%d')
        slot = by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})
        slot['searches' if event['kind'] == 'find' else 'runs'] += 1
    for row in miss_rows:
        day = datetime.fromtimestamp(float(row.get('t') or 0)).strftime('%Y-%m-%d')
        by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})['misses'] += 1
    out = []
    for i in range(max(days, 1)):
        day = datetime.fromtimestamp(now - i * 86400).strftime('%Y-%m-%d')
        slot = by_day.get(day, {'searches': 0, 'runs': 0, 'misses': 0})
        out.append({'date': day, **slot})
    return list(reversed(out))


def _tool_stats_tools_state() -> dict:
    """The universal tools row for the model's meta — one call, failure-soft.

    The stats model is the dashboard's only window onto the layer, so the tools version the
    core sees rides along (`meta['tools']`, model 33). Read here, at collection time, through
    the core's own reader — the stats never parse distribution files themselves. An
    unreachable reader costs the key its content, not the model: an empty dict, and the
    dashboard shows nothing instead of guessing.
    """
    try:
        from clacoto.clacoto.clacoto_versions import clacoto_tools_state  # noqa: PLC0415
        return clacoto_tools_state()
    except Exception:  # noqa: BLE001 — the row is informative; its reader must not stop collection
        return {}


def _tool_stats_data_first(sections: list) -> str:
    """The earliest DAY key any section carries live data under; '' when the model is empty.

    Search: first day with data, journal start day, no baseline note date

    The renderer states "no baseline (data from …)" with this date, and the model decides its
    default interval from it — both read the same first day. Hour keys (`YYYY-MM-DDTHH`) fold to
    their day; a bucket counts when any of its numbers is non-zero.
    """
    first = ''
    for section in sections:
        for day, by_proj in (section.get('data') or {}).items():
            day = str(day)[:10]
            if first and day >= first:
                continue
            if any(any(isinstance(v, (int, float)) and v for v in (bucket or {}).values())
                   for bucket in by_proj.values()):
                first = day
    return first


def _tool_stats_default_interval(data_first: str, days: list) -> str:
    """The interval a fresh reader opens on: 7d while the history is younger than 2 × 30d."""
    if data_first and days:
        try:
            span = (datetime.strptime(days[-1], '%Y-%m-%d')
                    - datetime.strptime(data_first, '%Y-%m-%d')).days + 1
        except (ValueError, TypeError):
            return TOOL_STATS_DEFAULT_INTERVAL
        if span < TOOL_STATS_SHORT_HISTORY_DAYS:
            return '7d'
    return TOOL_STATS_DEFAULT_INTERVAL

# The default page-constructor containers are the areas the dashboard used to infer from each
# section's layout and widget kinds. The declaration now lives in the spec (`containers`), so the
# renderer no longer carries the mapping and an extension can name its own containers. The base
# keeps this table only to convert its existing sections once, at spec-build time.
_AREA_SLOT = {'left': 'charts', 'left_below': 'charts', 'right': 'side', 'above': 'top',
              'below': 'wide'}
_AREA_TITLE = {'kpis': 'Key numbers', 'top': 'The loop', 'charts': 'Charts', 'side': 'Detail',
               'tables': 'Tables', 'wide': 'Everything else', 'logs': 'Logs'}
_AREA_RANK = {'kpis': 0, 'top': 1, 'charts': 2, 'side': 3, 'tables': 4, 'logs': 5, 'wide': 6}
_AREA_HALF = {'charts', 'side'}
_AREA_KIND = {
    'kpi': 'kpis', 'kpilist': 'side', 'timeseries': 'charts', 'eventbars': 'charts',
    'bar': 'charts', 'flags': 'side', 'verdict': 'kpis', 'failtable': 'charts',
    'changes': 'wide', 'needs': 'wide', 'assembled': 'charts', 'share': 'side',
    'usebands': 'charts', 'donut': 'charts', 'hourbars': 'charts', 'funnel': 'charts',
    'list': 'side', 'table': 'tables', 'searchlog': 'logs', 'console': 'logs',
    'recipelog': 'logs', 'chainlog': 'logs', 'execlog': 'logs', 'candidates': 'logs',
    'memory': 'logs', 'hbars': 'charts', 'heatmap': 'charts', 'pipeline': 'charts',
    'hourstrip': 'charts', 'checklist': 'side', 'settings': 'wide', 'facts': 'charts',
    'decisions_states': 'charts', 'settled_days': 'charts', 'tools_changed': 'charts',
    'decisions': 'wide', 'gauge': 'charts', 'stagepipe': 'wide', 'planned': 'wide',
}


def _tool_stats_default_containers(section: dict) -> list:
    """The section's default containers, mirroring the dashboard's pre-constructor areas.

    A widget's home is its own `area` hint, else the section's `areas` declaration, else the
    section's reusable `layout` slots, else the kind fallback (`_AREA_KIND`). The result keeps
    the dashboard's area order and its paired-column widths: Charts and Detail share a row as
    two six-column containers when both carry blocks; every other container is full width.
    An empty title is deliberate for `no_area_titles` pages (Overview) — the blocks title
    themselves, so the header row would be new chrome.
    """
    widgets = [w for w in (section.get('widgets') or [])
               if isinstance(w, dict) and w.get('id')]
    folded = set()
    for widget in widgets:
        if widget.get('type') != 'kpilist':
            continue
        ids = widget.get('ids') or [w.get('id') for w in widgets if w.get('type') == 'kpi']
        folded.update(str(one) for one in ids)
    named, declared = {}, []
    areas = section.get('areas') or []
    for area in areas:
        if not isinstance(area, dict) or not area.get('id'):
            continue
        declared.append(area['id'])
        for block in area.get('widgets') or []:
            named[str(block)] = area['id']
    layout = section.get('layout')
    if isinstance(layout, dict) and layout.get('kind') == 'chart-left-stack-right':
        for slot, area_id in _AREA_SLOT.items():
            ids = [layout.get(slot)] if slot == 'left' else (layout.get(slot) or [])
            for block in ids:
                if block:
                    named[str(block)] = area_id
        for area_id in ('kpis', 'charts', 'side', 'wide'):
            if area_id not in declared:
                declared.append(area_id)
    buckets = {}
    for widget in widgets:
        wid = str(widget['id'])
        if widget.get('type') == 'kpi' and wid in folded:
            continue
        area_id = str(widget.get('area') or named.get(wid)
                      or _AREA_KIND.get(widget.get('type')) or 'wide')
        buckets.setdefault(area_id, []).append(wid)
    names = [name for name in declared if buckets.get(name)]
    names += [name for name in buckets if name not in declared]
    names.sort(key=lambda name: (declared.index(name) if name in declared else 1,
                                 _AREA_RANK.get(name, 9)))
    paired = sum(1 for name in names if name in _AREA_HALF) > 1
    titleless = bool(section.get('no_area_titles'))
    area_titles = {str(a.get('id')): str(a.get('title') or '') for a in areas
                   if isinstance(a, dict) and a.get('id')}
    return [{'id': name,
             'title': '' if titleless else (area_titles.get(name) or _AREA_TITLE.get(name, name)),
             'w': 6 if paired and name in _AREA_HALF else 12,
             'blocks': buckets[name]}
            for name in names]


def _tool_stats_sections(show_queries: bool = True, goals: dict | None = None) -> list:
    """The section registry: id, title, description, group, order and the widget specs — data only,
    no template code.

    A widget is one of the fixed vocabulary (`kpi`, `timeseries`, `eventbars`, `bar`, `table`,
    `list`, `funnel`, `searchlog`, `console`, `recipelog`, `chainlog`, `execlog`, `candidates`,
    `gaps`, `donut`, `hourbars`, `flags`); `metric`/`num`/`den`
    name per-day bucket metrics, `items` a per-day item
    map, `source` another section's buckets (the Projects rollup), `stat` a duration quantile
    (`median`/`p95`) over the per-item duration lists (`tool_durs`). A series/bar names a semantic
    `kind`: a volume tier (`neutral` → `neutral2` → `neutral3` → `neutral4` — plain counts, four
    distinguishable steps for a chart with many series) or a verdict (`failure`/`success`/`warning`)
    — the renderer picks the palette token, never an index.
    A section may also carry a reusable `layout` naming widget ids per slot —
    `{kind: 'chart-left-stack-right', left, left_below?, right, below}` draws one compact chart
    left, a stack right and full-width widgets below on wide content, one column in DOM order on
    narrow content; `left_below` cards stack under the left chart in both flows.
    Every section carries a one-line `description` — what the page shows, read next to its title by
    the dashboard (≤ 60 characters, no trailing period; the shape guard is in `tool_stats_test`).
    A `donut` is the round share of one fixed taxonomy: it names its slices either as `metrics`
    (`[{label, metric, kind}]` — the Time page's categories over the day buckets) or as `items`
    with a `value` metric (the per-project share); the renderer draws the ring, the legend of
    values and percents, and the hover. An `hourbars` widget is the stacked profile of an item map
    whose rows are tuples aligned to a fixed list (`cats: [{label, kind}]`), plotted per key of the
    map — the Time page's hour-of-day reading. Both are data, never template code.
    A timeseries series may name `num`/`den` instead of `metric` — a per-day RATIO pooled over the
    projects of the day before dividing (summing percents across projects would lie); a
    timeseries may carry `refs` — horizontal reference lines at the interval max of a named
    bucket metric (`[{metric, label, kind}]`); a renderer that does not know an option draws the
    plain chart. Both are data, never template code.
    The Overview redesign (model 29) adds the options the health page is built from: a `kpi` may
    carry a `goal` ({good, bad, dir} + the optional `drop_red_pp`/`rise_red_pp`/`min_den`/
    `red_items` modifiers), `page`/`page_label` (the whole tile links to that section), `spark`
    (a per-day ratio inside the tile) and `sub` (extra metrics for the sub line); a timeseries may
    carry `compare: true` (the previous window drawn faded behind the current one, one dashed
    divider), `cap` (at most this many bars), `tip_extra` (one more metric in the day tooltip) and
    `totals` (a row of {label, metric | num+den, format, delta} sums under the chart — the
    Searches total gains a note when the leftover bucket dominated the previous window); a `table`
    of `items: 'projects'` may carry per-column `source` (a cross-section metric), `spark: '<metric>'`
    (a runs-per-day sparkline column over the model's days), `status: true` on the name column
    ("active today"/"quiet since <day>"/"searches only"), `delta: true` + `better: 'up'|'down'`
    (the previous window in parentheses, the delta coloured), `groups: true` (the leftover entries
    under one collapsed grey header, `meta.buckets` names them), `idle_line: true` (real projects
    with no runs in one line) and `phone_hide` on a column. A `flags` widget declares the rule
    list the renderer evaluates over the window's buckets and item maps (`tile` mirrors a health
    KPI's goal; the checks carry their own thresholds); the same evaluation feeds the verdict
    line and the sidebar dots, so an older renderer that does not know the type loses no data.
    A section may set `no_area_titles: true` when its cards already title themselves.
    `goals` — the merged Overview health goals (`tool_stats_overview_goals`); empty — the base
    defaults.
    An `eventbars` widget is the per-event bar timeseries: `items` names an item map, `value` and
    `marker` the row slots (the bar height and the tick on it), `value_label`/`marker_label` the
    legend, `kind`/`marker_kind` the palette; the item meta `t` (epoch seconds) orders the bars on
    the time axis and feeds the tooltip, `short`/`project` name the event. It carries the same
    `refs` and an `empty` note for a window with no events — never a fake 0..1 axis. A KPI with
    `agg: 'max'` is the highest value of its metric over the whole window (the memory tiles). A
    KPI may declare `capable` + `born`: a zero whose window holds no day at or after `born` carrying
    the capable metric could not have been nonzero — the tile shows its `na` glyph instead of the
    bare 0, and a `note` line under the label explains the reading (the fast-runs tile).
    A table may also declare `tabs` — value tabs over one column/item-meta field:
    `{key, all, order?, labels?}` names the field, the "everything" tab label, the tab order and
    the per-value labels; a renderer that knows tabs draws the strip in place of the plain title
    (one tab per value in `order`, then any other value present, each with its row count), a
    renderer that does not draws the plain table — the option is data, never template code.
    The guard-rail pages (model 31) add the shared frame: a section may name `loop` (the loop
    numbers the page answers into) and `parts` (the mechanisms it is made of); a KPI may be
    `planned` (a dashed NEW DATA tile with a `note` — the honest placeholder for a metric the
    journal does not carry), compute a `stat` ('median'/'p95' over `dur_key` of `tool_durs`, or
    over every key named by the `items` map when `dur_keys_of` names it), read a share with
    `cap` ({items, slot, limit, fallback, look_ratio} — the cap the record itself carried),
    count freshness with `calc: 'fresh_repos'` + `within_h`, name the biggest part with
    `agg: 'top_share'` + `split`, compare with `delta_from: 'window_start'` (change since the
    first day of the window carrying the metric, not the previous window), and link to a block
    of its own page with `anchor` (a widget id). A timeseries may stack (`style: 'stack'`),
    split days by data (`series_by`: {metric} one series per project bucket, or {items, slot,
    meta, order, top, rest} one per item grouped by its item-meta field), draw quantile lines
    (`stat_lines` with `dur_key`, or one line per key with `dur_from` naming an item map),
    fade a series planned but unmeasured (`series[].planned` — legend text, never a fake 0),
    start its lines at each series' own first value (`delta_from_first`), hatch the days before
    the first record (`empty: true` reads the model's data-first day), take a reference line at
    a goal threshold (`refs[].goal`), and `refs[].y` sits at a literal value. A `gauge` widget
    is one bar per item against its own cap ({items, slot|stat, limit|limit_meta, fallback,
    look_ratio, unit, top}), a `pipeline` widget is a run's stages in code order ({items,
    order, durs} from a map, or {stages: [{label, metric|planned}]} from metrics), a `planned`
    block is the full-width honest note ({text, from} — where the implementation belongs). A
    table may group by an item-meta field (`groups: '<field>'`), and a column may read item
    meta (`meta: '<field>'`), divide by another column (`per: <slot>`), take the last value of
    a metric per row (`agg: 'last'`) or the age of the row snapshots (`last_seen_of`). Flags
    rules gain the checks `cap_share`, `trend` (first vs last day of a `dur_key` quantile,
    `red_mult`/`amber_mult`), `stat_map` (a per-item quantile against its meta `budget`),
    `stale` (age of the newest row per project), `map_grew` (`by` an item-meta field),
    `no_lands`, `missing_metric`, plus `sum`/`red_sum`/`amber_any`/`delta_from` modifiers.
    A new section adds data + specs here, never template code. With `show_queries` False the text
    widgets show top words instead of full query texts (the shareable `--hide-queries` page).
    """
    goals = {one: dict(TOOL_STATS_OVERVIEW_GOALS[one], **((goals or {}).get(one) or {}))
             for one in TOOL_STATS_OVERVIEW_GOALS}
    goals.update({one: dict(TOOL_STATS_TIME_GOALS[one], **((goals or {}).get(one) or {}))
                  for one in TOOL_STATS_TIME_GOALS})
    for table in (TOOL_STATS_TESTS_GOALS, TOOL_STATS_HOOKS_GOALS,
                  TOOL_STATS_LINT_GOALS, TOOL_STATS_DEPLOY_GOALS):
        goals.update({one: dict(table[one], **((goals or {}).get(one) or {}))
                      for one in table})
    # A goal tile answers in five lines — label + state, value, counts, delta, the page link —
    # so it asks the renderer to grow with its content instead of a fixed pane.
    _TILE_PLACE = {'fit': True}
    memory_fallback_mib = max(1, int(config_setting_get('tests.memory_limit_mb')))
    sections = [
        {'id': 'overview', 'title': 'Overview', 'group': 'General', 'order': 1,
         'description': 'Verdict, health tiles, flags, the daily load, projects',
         # The redesign (owner 20.12): the page answers four questions in order — anything red?
         # (the verdict line, built from the flags); healthy vs the previous window? (the six
         # health tiles, each the link to its page); where must I act? (the flags feed, worst
         # first); which projects carry the load? (the table). The old 19-KPI list, the runs bar
         # and the attribution prose are gone (About owns the prose now), and the extension KPI
         # fold stopped: every other number stays on its own page.
         'no_area_titles': True,   # the card titles say what the blocks answer (no CHARTS/DETAIL)
         'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['activity'],
                    'below': ['proj_table']},
         'widgets': [
            # The verdict line (block 1, f7): the renderer derives it from the flags evaluation —
            # "N areas need you", the red/amber/clear pills and a sentence built from the red
            # rules' titles. It sits above the tiles, full width, and the same evaluation dots
            # the sidebar links, so the state reads from every page.
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
             'place': {'h': 2, 'fit': True}},
            # (f)3 — SIX health KPIs (§b block 2). Each tile carries its `goal` (the merged
            # per-installation thresholds), links to its `page`, and states itself by goal +
            # trend: the renderer draws the state word + icon, the "x of y · goal" sub line, the
            # delta vs the previous window, and "no baseline (data from <meta.data_first>)" when
            # the source journal has no previous window (f)4. `spark` names a per-day ratio
            # (num/den over the tile's own source) the tile draws as a tiny bar row; `sub` names
            # extra metrics for the sub line ("of 154 searches · 17 weak").
            {'type': 'kpi', 'id': 'integrate_ok', 'label': 'Integrate runs OK', 'place': _TILE_PLACE,
             'num': 'ok_runs', 'den': 'runs', 'format': 'pct', 'source': 'deploy',
             'page': 'deploy', 'page_label': 'Deploy / integrate',
             'goal': goals['integrate_ok']},
            {'type': 'kpi', 'id': 'denies_converted', 'label': 'Denies → search',
             'place': _TILE_PLACE, 'num': 'converted', 'den': 'denies', 'format': 'pct', 'source': 'hooks',
             'invert': True, 'page': 'hooks', 'page_label': 'Hooks & gates',
             'goal': goals['denies_converted']},
            {'type': 'kpi', 'id': 'tests_full_ok', 'label': 'Full test runs OK',
             'place': _TILE_PLACE, 'num': 'full_pass', 'den': 'runs_full', 'format': 'pct', 'source': 'clacoto',
             'page': 'clacoto', 'page_label': 'Tests', 'goal': goals['tests_full_ok']},
            {'type': 'kpi', 'id': 'tool_fails', 'label': 'Tool runs failing',
             'place': _TILE_PLACE, 'num': 'failures', 'den': 'runs', 'format': 'pct', 'invert': True,
             'spark': {'num': 'failures', 'den': 'runs'},
             'page': 'tools', 'page_label': 'Tools', 'goal': goals['tool_fails']},
            # Item 7 (model 34): the tile is the TRUE zero-hit count (4 of 963), not the miss
            # registry's 25 events; the registry has its own Search tile and the miss flags.
            {'type': 'kpi', 'id': 'not_found', 'label': 'Zero-hit searches', 'place': _TILE_PLACE,
             'metric': 'zero',
             'source': 'search', 'invert': True, 'page': 'search', 'page_label': 'Search',
             'sub': {'of': 'finds', 'of_label': 'searches', 'and': 'weak', 'and_label': 'weak'},
             'goal': goals['not_found']},
            {'type': 'kpi', 'id': 'human_wait', 'label': 'Human wait', 'place': _TILE_PLACE,
             'num': 'hr_human', 'den': 'hr_total', 'format': 'pct', 'invert': True,
             'source': 'time', 'sub_format': 'hour', 'page': 'time', 'page_label': 'Time',
             'goal': goals['human_wait']},
            # (f)5/6 — the `flags` widget: the rule list declared here, evaluated by the renderer
            # over the window's buckets and item maps so it re-slices with the interval and the
            # project filter. Every rule names its target `page` (the button and the sidebar
            # dot), the data its sentence reads (`source` + `num`/`den`, or a `check` over item
            # maps), and the severity: `tile` mirrors a health tile's goal (trend rules included)
            # while the checks carry their own thresholds. `text`/`was`/`clear` are the line
            # templates the renderer fills: {t} {d} {p} {op} (num, den, the rate, the opposite
            # rate), {wt} {wd} {wp} (the previous window), {name} (the named culprit), {top}
            # (the other rows' line), {day} (the window's first data day).
            {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
             'place': {'h': 10, 'fit': True}, 'info': 'worst first · each line opens its page', 'clear': 'All clear',
             'rules': [
                {'id': 'integrate', 'tile': 'integrate_ok', 'page': 'deploy',
                 'page_label': 'Deploy / integrate', 'short': 'integrate',
                 'source': 'deploy', 'num': 'fail_runs', 'den': 'runs',
                 'text': '{t} of {d} integrate runs failed ({p} %)',
                 'clear': 'Integrate: {op} % of {d} runs landed',
                 'culprits': [{'items': 'repos', 'slot': 2, 'label': 'Most failures'},
                               {'items': 'steps', 'slot': 1, 'label': 'failing step'}]},
                {'id': 'failing_tool', 'page': 'tools', 'page_label': 'Tools',
                 'short': 'a failing tool', 'check': 'failing_tool',
                 'source': 'tools', 'items': 'tools', 'runs': 0, 'fails': 1,
                 # the ONE rule (model 30): the tools page groups and this flag read one number
                 'red_runs': TOOL_STATS_TOOL_FAIL_RULES['red_runs'],
                 'red_share': TOOL_STATS_TOOL_FAIL_RULES['red_share'],
                 'red_mult': TOOL_STATS_TOOL_FAIL_RULES['red_mult'],
                 'amber_share': TOOL_STATS_TOOL_FAIL_RULES['amber_share'],
                 'text': '{name} failed {t} of {d} runs ({p} %)',
                 'was': ' — was {wt} of {wd} ({wp} %)',
                 'clear': 'No tool fails over {amber_share} % of its runs',
                 'also': {'min_fails': 5, 'top': 2}},
                {'id': 'denies', 'tile': 'denies_converted', 'page': 'hooks',
                 'page_label': 'Hooks & gates', 'short': 'gate denies',
                 'source': 'hooks', 'num': 'converted', 'den': 'denies',
                 'text': '{d} gate denies, only {t} led to a search',
                 'clear': 'Gate denies: {t} of {d} led to a search',
                 'culprits': [{'items': 'gates', 'slot': 0, 'label': 'Top gates',
                                'extra_slot': 4, 'extra': '({e} released by a valve)'}]},
                {'id': 'tests', 'tile': 'tests_full_ok', 'page': 'clacoto',
                 'page_label': 'Tests', 'short': 'test failures',
                 'source': 'clacoto', 'num': 'full_fail', 'den': 'runs_full',
                 'text': '{t} of {d} full test runs failed ({op} % pass)',
                 'clear': 'Tests: {op} % of {d} full runs passed',
                 'projects': {'num': 'full_fail', 'den': 'runs_full'}},
                {'id': 'retro', 'page': 'retro', 'page_label': 'Retro', 'short': 'retro loop',
                 'check': 'retro_loop', 'source': 'retro',
                 'text': '{retro_line}', 'clear': '{retro_line}'},
                {'id': 'misses', 'page': 'search', 'page_label': 'Search', 'short': 'search misses',
                 'check': 'miss_repeats', 'source': 'search', 'items': 'misses', 'slot': 0,
                 'amber_any': 2, 'red_distinct': 5,
                 'text': 'the query “{name}” was missed {t} times ({d} distinct miss queries)',
                 'clear': '{n} miss registry events, {d} distinct queries'},
                {'id': 'lint', 'page': 'code_lint', 'page_label': 'Code lint', 'short': 'lint debt',
                 'check': 'debt_grew', 'source': 'code_lint', 'metric': 'lint_debt_total',
                 'text': 'Lint debt grew to {t} (+{d} since {day})',
                 'clear': 'Lint debt {t}, {d} since {day}'},
                {'id': 'wait', 'tile': 'human_wait', 'page': 'time', 'page_label': 'Time',
                 'short': 'human wait',
                 'source': 'time', 'num': 'hr_human', 'den': 'hr_total',
                 'text': 'Human wait is {p} % of session time',
                 'was': ' (was {wp} %)', 'clear': 'Human wait {p} % of session time'}]},
            # The redesign §b4: the load chart answers "is the load changing?" — the previous
            # window faded beside the current one (`compare`), stacked by tool origin in the
            # owner's search order (project first), no value labels, one tooltip per day carrying
            # the failed count (`tip_extra`), capped at 60 bars. `totals` draws the sums under
            # the chart: the window's runs with the percent delta, the project-tools share, and
            # the searches — with a note when the leftover bucket dominated the previous window.
            {'type': 'timeseries', 'id': 'activity', 'title': 'Tool runs per day',
             'info': 'previous window faded', 'compare': True, 'style': 'stack', 'cap': 60,
             'tip_extra': {'metric': 'failures', 'label': 'failed'},
             'series': [{'label': 'Project tools', 'metric': 'project_runs', 'kind': 'neutral'},
                         {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools',
                          'metric': 'layer_runs', 'kind': 'neutral3'},
                         {'label': 'Plugin tools', 'metric': 'extension_runs',
                          'kind': 'neutral4'}],
             'totals': [{'label': 'This window', 'metric': 'runs', 'delta': 'pct'},
                         {'label': 'Project tools share', 'num': 'project_runs', 'den': 'runs',
                          'format': 'pct', 'delta': 'pp'},
                         {'label': 'Searches', 'metric': 'searches', 'delta': 'pct',
                          'other_note': True}]},
            # (f)9/10 — Projects as one table: real projects sorted by the window's runs, the
            # leftover entries under one grey group header (collapsed), zero-run real projects in
            # one line. A numeric column carries the previous window in parentheses with the
            # delta coloured by `better`; `spark` draws the daily runs since the horizon (the
            # window's days solid, earlier faded); `status` reads "active today" / "quiet since
            # <day>" / "searches only"; the name click sets the global project filter.
            # `outcome_used/finds` replaces Hit rate (always ~100 % — owner decision 3), and
            # Search cards shown went back to the Search page.
            {'type': 'table', 'id': 'proj_table', 'title': 'Projects', 'items': 'projects',
             'place': {'h': 11, 'fit': True},
             'info': 'this window · (previous) · sparkline = runs per day since {day}',
             'hide_zero': ['runs', 'searches'], 'groups': True, 'idle_line': True,
             'idle_label': 'no runs or searches',
             'columns': [{'label': 'Project', 'key': 'key', 'status': True},
                          {'label': 'Tool runs', 'key': 'runs', 'delta': True},
                          {'label': 'Runs per day', 'spark': 'runs'},
                          {'label': 'Failing', 'key': 'failures', 'per': 'runs',
                           'format': 'pct', 'delta': True, 'better': 'down'},
                          {'label': 'Searches', 'key': 'searches', 'phone_hide': True},
                          {'label': 'Tool used after search', 'source': 'search',
                           'key': 'outcome_used', 'per': 'finds', 'format': 'pct',
                           'delta': True, 'better': 'up'},
                          {'label': 'Miss registry events', 'key': 'miss_events', 'delta': True,
                           'better': 'down'}]},
        ]},
        # The redesign (dashboard-ux, owner 20.12): the page answers "what runs, what fails, what is
        # new or updated?" — a verdict line, six state-carrying tiles, the failing-tools table, the
        # load chart, the change roster, the use bands and the thresholds. The retired KPI row, the
        # origin bar, the top-failures bars and the CHARTS/DETAIL labels are gone (§3 of the design).
        {'id': 'tools', 'title': 'Tools', 'group': 'Usage', 'order': 2,
         'description': 'What runs, what fails, what is new or changed',
         'loop': {'steps': [{'n': '9', 'label': 'The dashboard shows it'},
                            {'n': '10', 'label': 'Found next time'}],
                  'parts': [{'label': 'project tools', 'kind': 'project'},
                            {'label': 'universal tools', 'kind': 'layer'},
                            {'label': 'plugin tools', 'kind': 'plugin'}]},
         'no_area_titles': True,
         'layout': {'kind': 'chart-left-stack-right', 'left': 'failtable',
                    'right': ['runs_day', 'fail_tools'],
                    'below': ['changes', 'usebands', 'tools_table', 'core_gates', 'tool_knobs']},
         'widgets': [
            # The verdict line reads the SECTION's own tiles (mode 'tiles'): the pills count tile
            # states, the head names the failing tools and the fresh ones, the sentence the worst
            # tool — taken from the bare `flags` rule list the page shares with the Overview flag.
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
             'place': {'h': 2, 'fit': True},
             'head': {'bad': '{red_word} fail, {new} new tools to look at',
                      'warn': '{amber_word} need a look, {new} new tools this week',
                      'good': 'No tool fails · {new} new, {updated} updated'},
             'sentence': {'any': '{worst} failed {w_fail} of {w_runs} runs ({w_pct} %). '
                                 '{new} tools were born and {updated} changed this week.'}},
            # (f)2 — six tiles. Two are health tiles with goals (the failing share, the failing
            # tools); two report news (`info`, "● REVIEW", never red — a born tool is not a fault);
            # `Tools in use` is `flat` (idle is never a problem — the rule unused ≠ delete); the run
            # time tile states itself by the p95 trend rule (amber when the p95 doubles).
            {'type': 'kpi', 'id': 't_fails', 'label': 'Tool runs failing', 'place': _TILE_PLACE,
             'num': 'failures', 'den': 'runs', 'format': 'pct', 'invert': True,
             'spark': {'num': 'failures', 'den': 'runs'},
             'goal': {'good': 5, 'bad': 10, 'dir': 'down', 'rise_red_pp': 2},
             'goto': 'failtable', 'go': 'Failing tools ↓'},
            {'type': 'kpi', 'id': 't_fail_tools', 'label': 'Failing tools', 'place': _TILE_PLACE,
             'agg': 'fail_tools', 'items': 'tools', 'invert': True,
             'goto': 'failtable', 'go': 'Failing tools ↓'},
            {'type': 'kpi', 'id': 't_new', 'label': 'New tools', 'place': _TILE_PLACE,
             'agg': 'changes', 'kind': 'new', 'state': 'info', 'goto': 'changes',
             'go': 'New and updated ↓'},
            {'type': 'kpi', 'id': 't_updated', 'label': 'Updated tools', 'place': _TILE_PLACE,
             'agg': 'changes', 'kind': 'updated', 'state': 'info', 'goto': 'changes',
             'go': 'New and updated ↓'},
            {'type': 'kpi', 'id': 't_use', 'label': 'Tools in use', 'place': _TILE_PLACE,
             'agg': 'use_bands', 'state': 'flat', 'state_word': '✓ OK', 'goto': 'tools_table',
             'go': 'All tools ↓'},
            # Item 8: the value is the MEDIAN over measured runs only (sec > 0); the label and
            # note say so, and `scope` carries the measured/total counts for the renderer.
            {'type': 'kpi', 'id': 't_time', 'label': 'Run time (median, measured)',
             'place': _TILE_PLACE,
             'stat': 'median', 'format': 'sec', 'sub_stat': 'p95', 'unit_word': 'median',
             'note': 'median and p95 over measured runs (sec > 0)',
             'scope': {'num': 'measured_runs', 'den': 'runs'},
             'warn_rule': {'stat': 'p95', 'rise_mult': 2}, 'goto': 'tools_table',
             'go': 'All tools ↓'},
            # The bare rule list (model 30): no card, but the verdict, the tile of failing tools
            # and the sidebar dot all read it — and the rules ARE `TOOL_STATS_TOOL_FAIL_RULES`,
            # the same numbers the failtable groups by and the Overview flag checks.
            {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Tool flags',
             'rules': [
                {'id': 'failing_tool', 'page': 'tools', 'page_label': 'Tools',
                 'short': 'a failing tool', 'check': 'failing_tool',
                 'source': 'tools', 'items': 'tools', 'runs': 0, 'fails': 1,
                 'red_runs': TOOL_STATS_TOOL_FAIL_RULES['red_runs'],
                 'red_share': TOOL_STATS_TOOL_FAIL_RULES['red_share'],
                 'red_mult': TOOL_STATS_TOOL_FAIL_RULES['red_mult'],
                 'amber_share': TOOL_STATS_TOOL_FAIL_RULES['amber_share'],
                 'text': '{name} failed {t} of {d} runs ({p} %)',
                 'was': ' — was {wt} of {wd} ({wp} %)',
                 'clear': 'No tool fails over {amber_share} % of its runs'}]},
            # (f)3a — the failing tools: groups by the ONE rule, a 14-day sparkline with the failed
            # part in red, state tags computed from the per-day map (never typed): "n of n failed on
            # <day>", "one day · <day>", "new failures", "in chain …" (a step of a Recipes candidate).
            # A row opens its failed runs; where the model carries `faillog`, the last error line
            # reads under the day (the Tests page shape).
            {'type': 'failtable', 'id': 'failtable', 'title': 'Failing tools', 'items': 'tools',
             'rules': TOOL_STATS_TOOL_FAIL_RULES, 'days': 14,
             'info': 'crash runs (70 / signal / declared crash code) · (previous) · bars = 14 days, crashes in red',
             'empty': 'no tool fails in this window', 'place': {'h': 9, 'fit': True}},
            # (f)3b — the load: stacked by origin, the previous window faded, failed runs a red
            # marker above the bars; the totals line answers runs, the universal share, the plugin
            # share; under it the failed runs by tool as neutral hbars (top five, the rest folded).
            {'type': 'timeseries', 'id': 'runs_day', 'title': 'Tool runs per day',
             'compare': True, 'style': 'stack', 'cap': 60,
             'info': 'previous window faded · the red tick is failed runs',
             'marker': {'metric': 'failures', 'label': 'failed', 'kind': 'failure'},
             'series': [{'label': 'Project tools', 'metric': 'project_runs', 'kind': 'neutral'},
                        {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' tools',
                         'metric': 'layer_runs', 'kind': 'neutral3'},
                        {'label': 'Plugin tools', 'metric': 'extension_runs', 'kind': 'neutral4'}],
             'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                        {'label': TOOL_STATS_ORIGIN_LABELS['layer'] + ' share',
                         'num': 'layer_runs', 'den': 'runs', 'format': 'pct', 'delta': 'pp'},
                        {'label': 'Plugin share', 'num': 'extension_runs', 'den': 'runs',
                         'format': 'pct', 'delta': 'pp'}]},
            {'type': 'bar', 'id': 'fail_tools', 'title': 'Failed runs by tool', 'items': 'tools',
             'value': 1, 'top': 5, 'style': 'hbars', 'kind': 'failure',
             'other': '{n} other tools', 'empty': 'no failed runs in this window'},
            # (f)4 — the change roster (owner 19.12 + the redesign): the legend with counts IS the
            # filter; two small per-day charts (born, changed — stacked by WHERE the file lives,
            # the previous window faded); the roster grouped New / Updated, bulk commits folded into
            # one row (the tool meta `cids` answer a commit's tool set), repos and tags computed.
            {'type': 'changes', 'id': 'changes', 'title': 'New and updated tools', 'items': 'tools',
             'info': 'from git: a tool file\'s first commit and its commits in the window · '
                     'first run where git has no history',
             'legend': [{'key': 'all', 'label': 'All changes', 'sub': 'tools born or changed'},
                        {'key': 'new', 'label': 'New', 'kind': 'success', 'parts': 'origin'},
                        {'key': 'updated', 'label': 'Updated', 'kind': 'neutral2',
                         'parts': 'where'},
                        {'key': 'norun', 'label': 'New, not run yet', 'kind': 'warning',
                         'sub': 'born, no runs this week'},
                        {'key': 'failing', 'label': 'Changed and failing', 'kind': 'failure'}],
             'charts': [{'title': 'Born per day', 'date': 'added', 'else': 'run_first',
                         'stack': 'origin', 'compare': True},
                        {'title': 'Changed per day', 'dates': 'commits', 'stack': 'where',
                         'compare': True}],
             'roster': {'groups': [{'key': 'new', 'title': 'New', 'order': 'newest', 'show': 8},
                                   {'key': 'updated', 'title': 'Updated', 'order': 'commits',
                                    'show': 6, 'bulk': True}],
                        'bulk_min': 20,
                        'columns': [{'label': 'Tool', 'key': 'tool'},
                                    {'label': 'Where', 'key': 'origin',
                                     'labels': TOOL_STATS_ORIGIN_LABELS},
                                    {'label': 'Repo', 'key': 'repo'},
                                    {'label': 'Born', 'key': 'added', 'format': 'date'},
                                    {'label': 'Last change', 'key': 'last', 'format': 'date'},
                                    {'label': 'Commits', 'key': 'nc', 'phone_hide': True},
                                    {'label': 'Runs', 'key': 'value'},
                                    {'label': 'Failed', 'key': 'fails'},
                                    {'label': '', 'key': 'tags'}]},
             'note': 'Previous week\'s “new” bars are first runs (the journal starts {first}), '
                     'not births.', 'place': {'h': 14, 'fit': True}},
            # (f)5 — the reference: use bands first (neutral greys, never red — the header note is
            # the owner's rule), then the roster table the page always had, with the new Use column.
            {'type': 'usebands', 'id': 'usebands', 'title': 'Use bands', 'items': 'tools',
             'note': 'rarely used is fine — unused ≠ delete',
             'bands': [{'min_days': 6, 'label': 'Every day (6–7 of 7 days)'},
                       {'min_days': 3, 'label': 'Most days (3–5)'},
                       {'min_days': 1, 'label': 'Rare (1–2 days)'},
                       {'label': 'Not run this week'}],
             'place': {'h': 5, 'fit': True}},
            {'type': 'table', 'id': 'tools_table', 'title': 'All tools', 'items': 'tools',
             'cap': 50, 'filter': True,
             'tabs': {'key': 'origin', 'all': 'All tools', 'order': ['layer', 'project', 'extension'],
                      'labels': TOOL_STATS_ORIGIN_LABELS},
             'columns': [{'label': 'Tool', 'key': 'key'},
                         {'label': 'Origin', 'key': 'origin', 'labels': TOOL_STATS_ORIGIN_LABELS},
                         {'label': 'Runs', 'key': 0, 'prev': True},
                         {'label': 'Failures (crashes)', 'key': 1},
                         {'label': 'Non-zero exits', 'key': 2},
                         {'label': 'Median sec (measured)', 'stat': 'median', 'format': 'sec'},
                         {'label': 'Use', 'use': True}]},
            # Owner 20.12 (data bug 5): the core gates — hook machinery, not tools — stand collapsed
            # UNDER the roster, out of every tool count and rate on this page (lead decision 4).
            {'type': 'table', 'id': 'core_gates', 'title': 'Core gates', 'items': 'gates',
             'cap': 10, 'collapsed': True,
             'note': 'Hook machinery: runs apart, never counted among the tools.',
             'columns': [{'label': 'Module', 'key': 'key'},
                         {'label': 'Origin', 'key': 'origin', 'labels': TOOL_STATS_ORIGIN_LABELS},
                         {'label': 'Runs', 'key': 0}, {'label': 'Failures (crashes)', 'key': 1},
                         {'label': 'Non-zero exits', 'key': 2}]},
            {'type': 'knobs', 'id': 'tool_knobs', 'title': 'Current thresholds',
             'info': 'read-only · edited on Settings',
             'items': [{'label': 'Runs failing goal', 'value': '≤ 5 %',
                        'title': 'the Overview goal, one number for both pages'},
                       {'label': 'Red tool', 'value': '≥ 20 runs, ≥ 20 %'},
                       {'label': 'Amber tool', 'value': '≥ 20 runs, ≥ 10 %'},
                       {'label': 'Watch', 'value': '< 20 runs, ≥ 3 failed, ≥ 40 %',
                        'title': 'visible, never red'},
                       {'label': 'Bulk change', 'value': '≥ 20 tools in one commit'}],
             'settings': {'href': '#settings', 'label': 'Settings →'},
             'place': {'h': 2, 'fit': True}},
        ]},
        # The redesign (dashboard-ux, owner 20.12): the page answers "does a need find its tool? is
        # memory answering repeats?" — six tiles, the after-search pipeline, the outcome mix, the
        # needs table and the memory block. The 13 KPIs, the funnel, the memory kpilist, the raw
        # 40-row log and the methodology prose leave: the funnel became the pipeline, the log a
        # drawer, the prose About's (About owns the method now).
        {'id': 'search', 'title': 'Search', 'group': 'Usage', 'order': 3,
         'description': 'Does a need find its tool; is memory answering repeats',
         'loop': {'steps': [{'n': '2', 'label': 'Search'},
                            {'n': '3', 'label': 'Outcome memory'},
                            {'n': '10', 'label': 'Found next time'}],
                  'parts': [{'label': 'search', 'kind': 'core'},
                            {'label': 'outcome memory', 'kind': 'core'}]},
         'no_area_titles': True,
         'layout': {'kind': 'chart-left-stack-right', 'above': ['after'],
                    'left': 'outcomes_day', 'right': ['outcomes_share'],
                    'below': ['needs', 'mem_facts', 'mem_day', 'memory_list',
                              'searchlog', 'search_knobs']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
             'place': {'h': 2, 'fit': True},
             'head': {'bad': 'Memory answers no repeat',
                      'warn': 'Searches find a tool, the outcome needs a look',
                      'good': 'Searches find their tool and repeats answer'},
             'sentence': {'any': '{answered} of {checks} memory checks answered; '
                                 '{used_pct} % of searches end with the found tool running; '
                                 '{solved_pct} % end without a tool.'}},
            # (f)2 — six tiles: misses (with the ×2-repeats red rule), weak, the two outcome halves
            # (tool used ≥ 40 %, solved without a tool ≤ 15 %), memory answered (red at zero, amber
            # under a fifth), and the volume `flat`.
            # Two different numbers, two tiles: the miss registry's events/distinct queries and
            # the genuinely zero-hit searches. `miss_new` counts each registry key once (the
            # distinct-query count over the model window); putting miss_events over `finds`
            # would read "25 of 963 returned nothing" — false, only 4 did.
            {'type': 'kpi', 'id': 's_miss', 'label': 'Miss registry events', 'place': _TILE_PLACE,
             'metric': 'miss_events', 'invert': True,
             # Never over the 963 finds: the registry's events are not zero-hit searches.
             'sub': {'and': 'miss_new', 'and_label': 'distinct queries'},
             'goal': {'good': 0, 'bad': 4, 'dir': 'down', 'red_items': {'map': 'misses', 'min': 2}},
             'goto': 'needs', 'go': 'Needs without a tool ↓'},
            {'type': 'kpi', 'id': 's_zero', 'label': 'Zero-hit searches', 'place': _TILE_PLACE,
             'metric': 'zero', 'invert': True,
             'sub': {'of': 'finds', 'of_label': 'searches', 'and': 'weak', 'and_label': 'weak'},
             'goal': {'good': 0, 'bad': 4, 'dir': 'down'},
             'goto': 'needs', 'go': 'Needs without a tool ↓'},
            {'type': 'kpi', 'id': 's_weak', 'label': 'Weak result', 'place': _TILE_PLACE,
             'num': 'weak', 'den': 'finds', 'format': 'pct', 'invert': True,
             'goal': {'good': 10, 'bad': 20, 'dir': 'down'}, 'goto': 'needs',
             'go': 'Needs without a tool ↓'},
            {'type': 'kpi', 'id': 's_used', 'label': 'Tool used after search', 'place': _TILE_PLACE,
             'num': 'outcome_used', 'den': 'finds', 'format': 'pct',
             'spark': {'num': 'outcome_used', 'den': 'finds'},
             'goal': {'good': 40, 'bad': 20, 'dir': 'up'}, 'goto': 'after',
             'go': 'After each search ↓'},
            {'type': 'kpi', 'id': 's_solved', 'label': 'Solved without a tool', 'place': _TILE_PLACE,
             'num': 'outcome_solved', 'den': 'finds', 'format': 'pct', 'invert': True,
             'goal': {'good': 15, 'bad': 30, 'dir': 'down'}, 'goto': 'after',
             'go': 'After each search ↓'},
            {'type': 'kpi', 'id': 's_mem', 'label': 'Memory answered', 'place': _TILE_PLACE,
             'num': 'memory_answered', 'den': 'memory_total', 'format': 'pct',
             'since': 'memory_total', 'tip': {'num': 'memory_answered', 'den': 'memory_total'},
             'goal': {'good': 20, 'bad': 0.5, 'dir': 'up', 'min_den': 1}, 'na': '—',
             'goto': 'mem_facts', 'go': 'Search memory ↓'},
            {'type': 'kpi', 'id': 's_volume', 'label': 'Searches', 'place': _TILE_PLACE,
             'metric': 'finds', 'state': 'flat', 'per_bucket': True, 'goto': 'after',
             'go': 'After each search ↓'},
            {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Search flags',
             'rules': [
                {'id': 'misses', 'page': 'search', 'page_label': 'Search', 'short': 'search misses',
                 'check': 'miss_repeats', 'source': 'search', 'items': 'misses', 'slot': 0,
                 'amber_any': 2, 'red_distinct': 5,
                 'text': 'the query “{name}” was missed {t} times ({d} miss queries)',
                 'clear': '{d} miss queries, {t} not-found events'}]},
            # (f)3 — the pipeline: one need, did memory answer, what the ranking offered, what ran
            # next, what was learned. A stage states by the tile rule it mirrors; the arrow out of a
            # red stage is dashed red, and the break note names the cause with numbers.
            {'type': 'pipeline', 'id': 'after', 'title': 'What happens after a search',
             'info': 'one need → memory → ranking → what ran next (15 min) → what was learned',
             'cols': 5, 'place': {'h': 7, 'fit': True},
             'stages': [
                {'step': '1 · Need', 'title': 'Searches', 'value': {'metric': 'finds'},
                 'rows': [{'label': 'per project', 'split': 'projects'}],
                 'who': 'by sessions · probes and card sessions left out'},
                {'step': '2 · Memory', 'title': 'Repeat answered first',
                 'value': {'num': 'memory_answered', 'of': 'memory_total', 'of_word': 'checked'},
                 'rows': [{'label': 'exact intent', 'metric': 'memory_trusted'},
                          {'label': 'similar wording', 'metric': 'memory_similar'},
                          {'label': 'result cache hit', 'metric': 'cache_hits'},
                          {'label': 'records in this project', 'agg': 'memory_records'}],
                 'mirrors': 's_mem', 'who': 'by core · outcome memory · flags since 18 Dec',
                 'goto': 'mem_facts'},
                {'step': '3 · Ranking', 'title': 'Tool offered', 'value': {'metric': 'finds'},
                 'rows': [{'label': 'confident', 'num': 'shown_confident', 'den': 'shown_verdict',
                           'word': 'rated'},
                          {'label': 'weak', 'metric': 'weak'},
                          {'label': 'zero results', 'metric': 'zero'}],
                 'mirrors': 's_weak',
                 'who': 'by core · search · project → plugins → layer', 'goto': 'needs'},
                {'step': '4 · Next step', 'title': 'What ran',
                 'value': {'metric': 'outcome_used', 'unit_word': 'used the found tool'},
                 'rows': [{'label': 'other tool (inferred)', 'metric': 'outcome_other'},
                          {'label': 'unclear', 'metric': 'outcome_unclear'},
                          {'label': 'own code / shell / answer', 'metric': 'outcome_solved'},
                          {'label': 'nothing', 'metric': 'outcome_nothing'},
                          {'label': 'chosen', 'metric': 'chosen'},
                          {'label': 'used after pick', 'metric': 'used_after_pick'},
                          {'label': 'picked from list', 'num': 'choice_picked',
                           'den': 'choice_total', 'word': 'picked'},
                          {'label': 'rank 1 pick', 'num': 'choice_rank1',
                           'den': 'choice_ranked', 'word': 'ranked'},
                          {'label': 'none_fit', 'metric': 'none_fit'}],
                 'mirrors': 's_used', 'who': 'usage runs + transcripts · 15-min window',
                 'goto': 'outcomes_day'},
                {'step': '5 · Learned', 'title': 'Outcome memory events',
                 'value': {'metric': 'mem_trusted_new', 'unit_word': 'trusted events'},
                 'rows': [{'label': 'draft events', 'metric': 'mem_draft'},
                          {'label': 'demoted events', 'metric': 'mem_demoted'},
                          {'label': 'draft events with no project', 'metric': 'mem_nop',
                           'word': 'draft events'}],
                 'mirrors': 's_mem', 'who': 'stop-time confirm + card retros', 'goto': 'mem_day'}],
             'note': {'when': 'mirrors_bad', 'lead': 'Memory is asked but cannot answer.',
                      'text': '{answered} of {checks} checks answered from the store; '
                              '{nop_drafts} draft events were written with no project.'}},
            # (f)4 — the outcome mix: five kinds stacked per day against the previous window (the
            # hues are the kit's `--o-*` kinds — one colour per meaning, legend always on), the
            # share as two 100 % rows plus the percent hbars, and the honest “unclear” note.
            {'type': 'timeseries', 'id': 'outcomes_day', 'title': 'Outcome per day',
             'compare': True, 'style': 'stack', 'cap': 60,
             'info': 'previous window faded',
             'legend_outcome': True,
             'series': [{'label': 'Found tool used', 'metric': 'outcome_used', 'kind': 'used'},
                        {'label': 'Other tool (inferred)', 'metric': 'outcome_other', 'kind': 'other'},
                        {'label': 'Unclear', 'metric': 'outcome_unclear', 'kind': 'unclear'},
                        {'label': 'Without a tool', 'metric': 'outcome_solved', 'kind': 'solved'},
                        {'label': 'Nothing', 'metric': 'outcome_nothing', 'kind': 'nothing'}]},
            {'type': 'share', 'id': 'outcomes_share', 'title': 'Outcome share',
             'info': 'this window vs previous',
             'parts': [{'label': 'Found tool used', 'metric': 'outcome_used', 'kind': 'used'},
                       {'label': 'Other tool (inferred)', 'metric': 'outcome_other', 'kind': 'other'},
                       {'label': 'Unclear', 'metric': 'outcome_unclear', 'kind': 'unclear'},
                       {'label': 'Without a tool', 'metric': 'outcome_solved', 'kind': 'solved'},
                       {'label': 'Nothing', 'metric': 'outcome_nothing', 'kind': 'nothing'}],
             'note': '“Unclear” = a tool ran, but too late or in another namespace to link it.',
             'place': {'h': 7, 'fit': True}},
            # (f)5 — needs that did not get their tool: rows merged by the memory intent id (the
            # wordings of one need answer as one row), grouped Found-not-used / Ranking miss /
            # Weak / Not found; the offered chain and the outcome mini-stack ride the kit builders;
            # the “Do” line names the action (add a phrase / create a tool → Retro).
            {'type': 'needs', 'id': 'needs', 'title': 'Needs that did not get their tool',
             'info': 'grouped by need · wordings of one intent merged · newest first', 'cap': 12,
             'groups': [{'key': 'offered', 'title': 'Found, not used', 'sev': 'warn',
                         'rule': {'verdict': 'confident', 'outcome': 'not_used'},
                         'note': 'the right tool was offered and confident, but did not run'},
                        {'key': 'ranking', 'title': 'Ranking miss', 'sev': 'warn',
                         'items': 'ranking',
                         'note': 'offered X, a different tool in the same namespace ran within 5 min'},
                        {'key': 'weak', 'title': 'Weak result', 'sev': '', 'rule': {'verdict': 'weak'},
                         'note': 'the queries themselves'},
                        {'key': 'miss', 'title': 'Not found', 'sev': 'good', 'items': 'misses',
                         'note': '{n} this week', 'prev_top': 3, 'quiet': 'quiet since {day}'}],
             'empty': 'every need got its tool this window', 'place': {'h': 10, 'fit': True}},
            # (f)6 — search memory: three facts about the store as it stands (records per store,
            # the kind split, the reads), the lifecycle events per day, and the records themselves —
            # Fix/Forget unchanged. The flag lines name the store's own weaknesses.
            {'type': 'facts', 'id': 'mem_facts', 'title': 'Search memory store',
             'info': 'the store as it stands · event counts below are the journal flow, not store size',
             'map': 'memory',
             'facts': [{'label': 'Records', 'split': 'project'},
                       {'label': 'Kind', 'split': 'kind'},
                       {'label': 'Read', 'rows': 'reads'}],
             'notes': [{'metric': 'mem_nop', 'of': 'mem_draft',
                        'text': '{n} of {d} draft events were written with no project — '
                                'they cannot answer a project\'s repeat search.'},
                       {'agg': 'mem_own',
                        'text': '{n} of {records} records point to own code, not to a tool.'}],
             'place': {'h': 6, 'fit': True}},
            {'type': 'timeseries', 'id': 'mem_day', 'title': 'Memory events per day',
             'style': 'stack', 'cap': 60,
             'info': 'journal transitions, not the store size — the store is the list below',
             'series': [{'label': 'Draft events', 'metric': 'mem_draft', 'kind': 'neutralbar'},
                        {'label': 'Trusted events', 'metric': 'mem_trusted_new', 'kind': 'used'},
                        {'label': 'Demoted events', 'metric': 'mem_demoted', 'kind': 'failure'}]},
            {'type': 'memory', 'id': 'memory_list', 'title': 'Learned outcomes — current store',
             'map': 'memory',
             'filter': True, 'compact': True, 'help': [
                  'One row is one learned outcome: a trusted record in a project\'s '
                  '.clacoto/memory/<id>.json — the OUTCOME a search learned and shows first '
                  'whenever the same intent (or a wording that ranks to it) comes up again. '
                  'The list is the store AS IT STANDS, not the window\'s flow.',
                  'Fix rewrites the Outcome phrase in place; Forget drops the pattern and its '
                  'local state. Both go through the dashboard server into the record\'s OWN '
                  'project store; with the server offline nothing changes and the button says so.']},
            # The raw log moved out of the page body into a drawer under the needs table (the
            # design §3): the rows are the same console lines, folded behind a click.
            # Item 7: left mark = confidence, right mark = outcome; `tool` is the OFFERED top
            # hit and `used_tool` is the outcome's used tool, never the same field.
            {'type': 'searchlog', 'id': 'searchlog', 'title': 'Raw search log',
             'items': 'searchlog', 'top': 40, 'drawer': True,
             'label_tool': 'Offered top hit', 'label_used': 'Other tool used',
             'label_outcome': 'Outcome', 'mark_left': 'confidence', 'mark_right': 'outcome'},
            {'type': 'knobs', 'id': 'search_knobs', 'title': 'Current thresholds',
             'info': 'read-only · edited on Settings',
             'items': [{'label': 'Outcome window', 'value': '15 min'},
                       {'label': 'Other tool counts within', 'value': '≤ 5 min'},
                       {'label': 'Weak goal', 'value': '≤ 10 %'},
                       {'label': 'Tool used goal', 'value': '≥ 40 %'},
                       {'label': 'Solved without a tool goal', 'value': '≤ 15 %'},
                       {'label': 'Memory answered', 'value': 'goal > 0'},
                       {'label': 'Trust rule', 'value': 'confirm or 2 repeats'}],
             'settings': {'href': '#settings', 'label': 'Settings →'},
             'place': {'h': 2, 'fit': True}},
        ]},
        # The redesign (dashboard-ux, owner 20.12): the page answers "which chains of tools are
        # assembled and run, and are they followed?" — five tiles, the recipe-loop pipeline, the
        # decide-now list, the assembled chains and the per-day compare. The saved-recipes block
        # left until bug 6 is fixed (the records it showed were outcome memory); the raw exec log
        # is a drawer under the candidates.
        {'id': 'recipes', 'title': 'Recipes', 'group': 'Usage', 'order': 4,
         'description': 'Which chains run, which wait to be saved, which are followed',
         'loop': {'steps': [{'n': '2', 'label': 'Search, multi-step'},
                            {'n': '10', 'label': 'Found next time'}],
                  'parts': [{'label': 'search', 'kind': 'core'},
                            {'label': 'recipes', 'kind': 'core'}]},
         'no_area_titles': True,
         'layout': {'kind': 'chart-left-stack-right', 'above': ['after_r', 'decide'],
                    'left': 'assembled_table', 'right': ['chains_day'],
                    'below': ['exec_list', 'recipe_knobs']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'mode': 'tiles', 'area': 'kpis',
             'place': {'h': 2, 'fit': True},
             'head': {'warn': 'Chains run every day, {cand} wait to be saved',
                      'good': 'The chains that repeat are the chains you saved'},
             'sentence': {'any': '{top_chain} runs {top_days} days of the window; '
                                 '{saved} recipes are saved, {cand} candidates wait.'}},
            # (f)2 — five tiles: volume (`flat`), the waiting candidates (amber above zero — the
            # rule is never red: a candidate is work, not a fault), the saved stores, what search
            # assembles (`flat`), and the followed rate (amber under half, honest “too few”).
            # Item 4/Recipes: 609 is chain EXECUTIONS, 292 are distinct chains — the label
            # names the count ("Chain runs"), not a number of chains.
            {'type': 'kpi', 'id': 'exec_total', 'label': 'Chain runs', 'place': _TILE_PLACE,
             'metric': 'exec_total', 'state': 'flat', 'sub_agg': 'exec_distinct',
             'sub_word': 'distinct chains', 'spark_metric': 'exec_total', 'goto': 'chains_day',
             'go': 'Chains per day ↓'},
            {'type': 'kpi', 'id': 'candidates', 'label': 'Repeated, not saved', 'place': _TILE_PLACE,
             'agg': 'candidates', 'items': 'executed', 'invert': True,
             'goal': {'good': 0, 'bad': 0, 'dir': 'down', 'cap': 'warn'}, 'goto': 'decide',
             'go': 'Decide now ↓'},
            {'type': 'kpi', 'id': 'total', 'label': 'Saved recipes', 'place': _TILE_PLACE,
             'metric': 'total', 'goal': {'good': 1, 'bad': 0, 'dir': 'up'}, 'goto': 'decide',
             'go': 'Decide now ↓'},
            {'type': 'kpi', 'id': 'assembled', 'label': 'Assembled by search', 'place': _TILE_PLACE,
             'metric': 'assembled', 'state': 'flat', 'state_word': 'LOW', 'goto': 'assembled_table',
             'go': 'Assembled chains ↓'},
            {'type': 'kpi', 'id': 'exec_followed', 'label': 'Run as assembled', 'place': _TILE_PLACE,
             'num': 'exec_followed', 'den': 'assembled', 'format': 'pct',
             'goal': {'good': 50, 'bad': 0, 'dir': 'up', 'min_den': 5},
             'min_den_word': 'too few to judge', 'goto': 'assembled_table',
             'go': 'Assembled chains ↓'},
            {'type': 'flags', 'id': 'flags', 'bare': True, 'title': 'Recipe flags',
             'rules': [
                {'id': 'waiting', 'page': 'recipes', 'page_label': 'Recipes',
                 'short': 'chains to save', 'tile': 'candidates',
                 'source': 'recipes',
                 'text': '{t} repeated chains wait, {saved} saved',
                 'clear': 'No repeated chain waits (saved {saved})'}]},
            # (f)3 — the recipe loop as six stages: the runs the Tools page counts, the chains cut
            # from them, what repeats, what is SAVED (the broken arrow of the design stands here),
            # what search offers again, and whether it is followed.
            {'type': 'pipeline', 'id': 'after_r', 'title': 'From repeated runs to a recipe the search offers',
             'cols': 6, 'place': {'h': 7, 'fit': True},
             'stages': [
                {'step': '1', 'title': 'Runs', 'value': {'metric': 'runs', 'source': 'tools'},
                 'who': 'the Tools page counts them', 'goto': 'tools'},
                {'step': '2', 'title': 'Chains', 'value': {'metric': 'exec_total'},
                 'unit': '{distinct} distinct',
                 'rows': [{'label': 'after a chain search', 'metric': 'exec_followed'}],
                 'who': '2+ tools within 10 min'},
                {'step': '3', 'title': 'Repeated ≥ 3×', 'value': {'agg': 'candidates'},
                 'rows': [{'label': 'steps resolve', 'agg': 'cand_resolve'},
                          {'label': 'need manual refs', 'agg': 'cand_manual'}],
                 'who': 'the search does not assemble them'},
                {'step': '4', 'title': 'Saved', 'value': {'metric': 'total'},
                 'mirrors': 'total', 'who': 'the project outcome stores'},
                {'step': '5', 'title': 'Offered by search', 'value': {'metric': 'assembled'},
                 'rows': [{'label': 'matched a recipe', 'agg': 'chains_saved'}],
                 'who': 'chains the search assembles'},
                {'step': '6', 'title': 'Followed',
                 'value': {'num': 'exec_followed', 'of': 'assembled', 'of_word': 'assembled'},
                 'mirrors': 'exec_followed', 'who': 'a matching chain ran after the search'}],
             'note': {'when': 'mirrors_warn', 'lead': 'Candidates wait, nothing is saved.',
                      'text': '{manual} of {cand} need manual refs; the biggest chain looks like '
                              'a scheduled loop and ends in a failing tool.'}},
            # (f)4 — decide now: the candidates as the design's ranked list — the weight bar
            # normalised to the top row, the chain strip, the phrases behind it, the computed tags
            # (resolve / manual / scheduled loop / a step failing on Tools), Save / Not needed
            # through the gated action, and the chips that filter. Scheduled loops group apart
            # (lead decision 1: they are not a person's repeated work).
            {'type': 'candidates', 'id': 'decide', 'title': 'Decide now: chains to save',
             'items': 'executed', 'cap': 10, 'decide': True, 'place': {'h': 12, 'fit': True},
             'chips': [{'key': '', 'label': 'All'},
                       {'key': 'resolve', 'label': 'Steps resolve'},
                       {'key': 'manual', 'label': 'Needs manual refs'},
                       {'key': 'loop', 'label': 'Looks scheduled'}],
             'note': 'Save writes a trusted outcome record with resolved steps; a candidate that '
                     'needs refs routes to Retro (a step is no tool yet). Scheduled loops run on '
                     'their own: they wait in their own group, never counted as your chains.'},
            # (f)5a — the assembled chains: this window grouped first, the previous faded under it;
            # the per-step marks (✓ confident / ? weak / ✕ a gate or a wrong tool), the confident
            # count, and the per-chain run_after (model 30: the executed map answers a chain's own
            # follow-through, not only the window total).
            {'type': 'assembled', 'id': 'assembled_table', 'title': 'Chains the search assembled',
             'items': 'chains', 'cap': 12,
             'info': 'per step: ✓ confident · ? weak or unknown · ✕ a gate or no word shared',
             'groups': [{'key': 'cur', 'title': 'This window'},
                        {'key': 'prev', 'title': 'Previous window', 'top': 3, 'quiet': True}],
             'empty': 'the search assembled no multi-step chain this window',
             'place': {'h': 9, 'fit': True}},
            # (f)5b — chains per day: the busiest chain apart (the loop shape), the rest grey, the
            # previous window faded, the assembled marker above; the totals say how much ONE loop is.
            {'type': 'timeseries', 'id': 'chains_day', 'title': 'Chains per day',
             'compare': True, 'style': 'stack', 'cap': 60,
             'marker': {'metric': 'assembled', 'label': 'assembled by search'},
             'split': 'exec_top_chain',
             'series': [{'label': '{top}', 'split': 'exec_top_chain', 'kind': 'warning'},
                        {'label': 'Other chains', 'rest': True, 'kind': 'neutralbar'}],
             'totals': [{'label': 'Chains', 'metric': 'exec_total', 'delta': 'pct'},
                        {'label': 'Without the top', 'metric': 'exec_total', 'minus_split': True},
                        {'label': 'Assembled', 'metric': 'assembled', 'delta': 'pct'}]},
            # The long tail (45-step chains included) into a drawer under the candidates — the rows
            # stay the same console lines the page always had.
            {'type': 'execlog', 'id': 'exec_list', 'title': 'Chains actually executed',
             'items': 'executed', 'top': 40, 'drawer': True},
            {'type': 'knobs', 'id': 'recipe_knobs', 'title': 'Current thresholds',
             'info': 'read-only · edited on Settings',
             'items': [{'label': 'Chain window', 'value': '10 min, cut at a new search'},
                       {'label': 'Candidate', 'value': '≥ 3 runs'},
                       {'label': 'Scheduled loop', 'value': '≥ 1 run on 5 days'},
                       {'label': 'Run as assembled goal', 'value': '≥ 50 %'},
                       {'label': 'Displayed steps', 'value': '8, the middle collapses'}],
             'settings': {'href': '#settings', 'label': 'Settings →'},
             'place': {'h': 2, 'fit': True}},
        ]},
        # Owner 18.12: Retro — ONE base-owned section merging the session's tool gaps (searches
        # answered nothing or weakly, tasks solved without a found tool, gate denies) with the
        # card retros of the core retro store (the OUT/IN hooks feed that one store; the base names
        # no extension). The centre is one ranked list of candidates to create or improve tools —
        # same intent, one row, counts per source, "improve <tool>" when a near existing tool answers
        # it (the search's own top hit, else the shared scorer). It rides the Usage group right
        # after Recipes: this is the feedback loop for search/tools/recipes.
        # The Time page (owner 19.12): where the wall clock of the Claude Code sessions goes. The
        # categories are `tool_stats_time`'s DATA TABLE, so the chart rows below are generated from it
        # — a new category is a new row there and lands in the donut, the day chart and the hour
        # profile without a line of page code. Day buckets carry additive HOURS (`hr_<category>`,
        # `hr_total`, `hr_active`, `hr_wait`); the item map `profile` is hour-of-day → the same
        # category columns; `ops` is the longest single operations with their seconds.
        {'id': 'time', 'title': 'Time', 'group': 'Usage', 'order': 5,
         'description': 'Where session time goes: tools, tests, waits, thinking',
         # The Time redesign (group 3, model 32): the page answers "where does the lead's time go,
         # and what should I cut next?" in the approved order — verdict, one volume + four goal
         # tiles, the cut-next flags with a gain bar, ranked hbars with previous tick and goal
         # mark, the stacked window, the projects table with sparklines, the heat map of the
         # top-ranked category, the longest operations, the current thresholds and the background
         # loops shown apart (watcher sessions excluded from the cut ranking and lead totals).
         'no_area_titles': True,
         'layout': {'kind': 'chart-left-stack-right', 'left': 'time_flags',
                    'right': ['time_cats'],
                    'below': ['time_day', 'time_projects', 'time_heat', 'time_ops',
                              'time_loops', 'time_knobs']},
         'widgets': [
            {'type': 'verdict', 'id': 'time_verdict', 'flags': 'time_flags',
             'head': 'Cut next: {name} — {over} h above goal'},
            {'type': 'kpi', 'id': 'counted_hours', 'label': 'Counted time',
             'metric': 'hr_total', 'format': 'hour',
             'goal': {'good': 1000000000, 'bad': 1000000000, 'dir': 'down'},
             'sub': {'sessions': True, 'left_open': 'hr_wait',
                     'left_open_label': 'h open-session wait, not counted (hr_wait)'},
             'spark': {'num': 'hr_total', 'den': 'hr_total'}, 'page': 'time',
             'page_label': 'Time'},
            {'type': 'kpi', 'id': 'time_poll', 'label': 'Waits / polling',
             'num': 'hr_poll', 'den': 'hr_total', 'format': 'pct', 'invert': True,
             'sub_format': 'hour', 'goal': TOOL_STATS_TIME_GOALS['time_poll'],
             'page': 'time', 'page_label': 'Heat map'},
            {'type': 'kpi', 'id': 'time_subagent', 'label': 'Blocked on subagents',
             'num': 'hr_subagent', 'den': 'hr_total', 'format': 'pct', 'invert': True,
             'sub_format': 'hour', 'goal': TOOL_STATS_TIME_GOALS['time_subagent'],
             'page': 'cards', 'page_label': 'Subagents'},
            {'type': 'kpi', 'id': 'time_human', 'label': 'Human wait',
             'num': 'hr_human', 'den': 'hr_total', 'format': 'pct', 'invert': True,
             'sub_format': 'hour', 'goal': TOOL_STATS_TIME_GOALS['time_human'],
             'page': 'sessions', 'page_label': 'Sessions'},
            {'type': 'kpi', 'id': 'time_land', 'label': 'Landing / integrate',
             'num': 'hr_land', 'den': 'hr_total', 'format': 'pct', 'invert': True,
             'sub_format': 'hour', 'goal': TOOL_STATS_TIME_GOALS['time_land'],
             'dur_tip': 'land', 'page': 'deploy', 'page_label': 'Deploy / integrate'},
            # The one decision line: rank by HOURS over goal (`over(c)`), name the culprit from
            # the command heads and the top project, and carry the gain bar in the kit feed.
            {'type': 'flags', 'id': 'time_flags', 'title': 'Cut next', 'clear': 'Within goal',
             'rules': [
                {'id': 'time_cut', 'check': 'over_goal', 'short': 'Cut next',
                 'text': '{name}: {h} h ({p} %) — {over} h above the {goal} % goal',
                 'clear': 'Every category is within its goal',
                 'metrics': [
                    {'id': c, 'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                     'metric': 'hr_' + c,
                     'goal': TOOL_STATS_TIME_GOALS.get('time_' + c)}
                    for c in TOOL_STATS_TIME_ORDER],
                 'den': 'hr_total',
                 # Item 11: cut-next values are seconds; the spec names the unit so a renderer
                 # formats them as durations instead of printing raw seconds with no unit.
                 'culprits': {'map': 'heads', 'filter_by': 'cat_id', 'strip': True, 'top': 2,
                              'unit': 'sec', 'format': 'dur'},
                 # Item 11: two honest top-project ratios need their denominators named.
                 # `num`/`den` keep the legacy comparison (category hours over project total);
                 # `category_den` is the category share, and the labels say which is which.
                 'projects': {'num': 'hr_poll', 'den': 'hr_total',
                              'num_label': 'top project category hours',
                              'den_label': 'project total counted hours',
                              'category_den': 'category',
                              'category_label': 'category share',
                              'category_den_label': 'category total counted hours'},
                 'page_map': {'poll': 'time', 'subagent': 'cards', 'human': 'sessions',
                              'land': 'deploy', 'tests': 'clacoto', 'shell': 'tools',
                              'build': 'tools', 'vcs': 'tools'},
                 'page_labels': {'cards': 'Subagents', 'sessions': 'Sessions',
                                 'deploy': 'Deploy / integrate', 'clacoto': 'Tests',
                                 'tools': 'Tools', 'time': 'Time'}},
             ]},
            # Every category: hours, share, previous tick, goal mark; the long tail collapses.
            {'type': 'hbars', 'id': 'time_cats', 'title': 'Where the time goes',
             'metrics': [{'id': c, 'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                          'metric': 'hr_' + c, 'kind': TOOL_STATS_TIME_CATEGORIES[c]['kind'],
                          'goal': TOOL_STATS_TIME_GOALS.get('time_' + c)}
                         for c in TOOL_STATS_TIME_ORDER],
             'den': 'hr_total', 'format': 'hour', 'min_cur': 0.5, 'min_prev': 2.0,
             'rest_label': 'Rest (smaller categories)'},
            {'type': 'timeseries', 'id': 'time_day', 'title': 'Time across the window',
             'style': 'stack', 'compare': True, 'format': 'hour', 'source': 'time',
             'series': [
                {'label': 'Subagents & waits', 'metric': 'hr_subagent', 'kind': 'neutral4'},
                {'label': 'Waits / polling', 'metric': 'hr_poll', 'kind': 'cat11'},
                {'label': 'Human wait', 'metric': 'hr_human', 'kind': 'neutral2'},
                {'label': 'Model', 'metric': 'hr_model', 'kind': 'neutral'},
                {'label': 'Landing / integrate', 'metric': 'hr_land', 'kind': 'success'},
                {'label': 'Rest', 'kind': 'neutral3', 'metrics': [
                    'hr_tests', 'hr_build', 'hr_vcs', 'hr_tools', 'hr_files', 'hr_web',
                    'hr_shell', 'hr_other']}],
             'totals': [
                {'label': 'Counted', 'metric': 'hr_total', 'format': 'hour'},
                {'label': 'Polling', 'metric': 'hr_poll', 'format': 'hour'},
                {'label': 'Subagents', 'metric': 'hr_subagent', 'format': 'hour'}]},
            {'type': 'table', 'id': 'time_projects', 'title': 'Projects', 'items': 'projects',
             'source': 'time', 'groups': True, 'idle_line': True, 'metric_mode': True,
             'idle_label': 'no counted time',
             'activity_metric': 'hr_total', 'sort_metric': 'hr_total',
             'biggest_metrics': [{'metric': 'hr_' + c,
                                  'label': TOOL_STATS_TIME_CATEGORIES[c]['label']}
                                 for c in TOOL_STATS_TIME_ORDER],
             'place': {'w': 7},
             'columns': [
                {'label': 'Project', 'key': 'key'},
                {'label': 'Counted', 'key': 'hr_total', 'format': 'hour', 'delta': True,
                 'better': 'down'},
                {'label': 'Polling', 'key': 'hr_poll', 'format': 'hour', 'delta': True,
                 'better': 'down'},
                {'label': 'Subagent waits', 'key': 'hr_subagent', 'format': 'hour'},
                {'label': 'Human wait', 'key': 'hr_human', 'per': 'hr_total',
                 'format': 'pct', 'phone_hide': True},
                {'label': 'Counted per day', 'key': 'spark', 'spark': 'hr_total'}]},
            {'type': 'heatmap', 'id': 'time_heat', 'title': 'When the top cut happens',
             'items': 'profile', 'category': 'first', 'unit': 'hour', 'facts': True,
             'den': 'hr_total',
             'categories': [
                {'id': c, 'label': TOOL_STATS_TIME_CATEGORIES[c]['label'],
                 'metric': 'hr_' + c, 'goal': TOOL_STATS_TIME_GOALS.get('time_' + c)}
                for c in TOOL_STATS_TIME_ORDER],
             'place': {'w': 5}},
            {'type': 'table', 'id': 'time_ops', 'title': 'The longest single operations',
             'items': 'ops', 'cap': 12, 'place': {'w': 12},
             'tabs': {'key': 'cat_id', 'all': 'All categories',
                      'order': list(TOOL_STATS_TIME_ORDER),
                      'labels': {c: TOOL_STATS_TIME_CATEGORIES[c]['label']
                                 for c in TOOL_STATS_TIME_ORDER}},
             'columns': [{'label': 'When', 'key': 'when'}, {'label': 'Project', 'key': 'project'},
                         {'label': 'Category', 'key': 'cat'},
                         {'label': 'Operation', 'key': 'head', 'mono': True},
                         {'label': 'Duration', 'key': 0, 'format': 'dur'}]},
            {'type': 'table', 'id': 'time_loops', 'title': 'Background loops (not in the ranking)',
             'items': 'loops_map', 'cap': 8, 'place': {'w': 12},
             'columns': [{'label': 'Loop session', 'key': 'key'},
                         {'label': 'Hours', 'key': 0, 'format': 'hour'},
                         {'label': 'Polling share', 'key': 1, 'format': 'pct'}]},
            {'type': 'knobs', 'id': 'time_knobs', 'title': 'Current thresholds',
             'place': {'w': 12},
             'items': [
                {'label': 'Human wait', 'value': '\u2264 30 %',
                 'title': 'share of counted time'},
                {'label': 'Waits / polling', 'value': '\u2264 10 %'},
                {'label': 'Subagents & waits', 'value': '\u2264 20 %'},
                {'label': 'Landing / integrate', 'value': '\u2264 5 %'},
                {'label': 'Tests / shell / build / git', 'value': '\u2264 5 % each'},
                {'label': 'Human wait cap', 'value': '30 min',
                 'title': 'an open gap waiting for a person stops counting here'},
                {'label': 'Model gap cap', 'value': '1 h',
                 'title': 'an open gap of model work stops counting here'},
             ],
             'settings': {'href': '#settings', 'label': 'Settings \u2192'}},
         ]},
        {'id': 'retro', 'title': 'Retro', 'group': 'Usage', 'order': 6,
         'description': 'What the retro loop took in, decided and changed',
         'no_area_titles': True,
         'layout': {'kind': 'chart-left-stack-right', 'left': 'retro_input',
                    'right': ['retro_out_states', 'retro_settled', 'retro_tools'],
                    'below': ['retro_decide', 'retro_card_kinds', 'retro_card_totals',
                              'retro_gates', 'retro_sinks_day', 'retro_suggestions',
                              'retro_sinks', 'retro_thresholds']},
         'areas': [
            {'id': 'kpis', 'title': 'Loop health', 'widgets': [
                'retro_verdict', 'last_retro', 'signals_collected', 'signals_decisions',
                'decisions_waiting', 'last_settled']},
            {'id': 'flow', 'title': 'How the retro works',
             'widgets': ['retro_pipe']},
            {'id': 'charts', 'title': 'When does it run?', 'widgets': [
                'retro_input', 'retro_heat', 'retro_facts']},
            {'id': 'side', 'title': 'What came out', 'widgets': [
                'retro_out_states', 'retro_settled', 'retro_tools']},
            {'id': 'wide', 'title': 'Decide and friction', 'widgets': [
                'retro_decide', 'retro_card_kinds', 'retro_card_totals', 'retro_gates',
                'retro_sinks_day', 'retro_suggestions', 'retro_sinks', 'retro_thresholds']},
         ],
         'footer': {'text': 'How the retro block, the signals and the weights work: ',
                    'href': 'about.html#retro-loop', 'label': 'About Clacoto → Retro loop'},
         'widgets': [
            # — 1. the verdict reads the loop's own six rules, shared with the Overview flag.
            {'type': 'verdict', 'id': 'retro_verdict', 'title': 'Is the loop working end to end?',
             'head': 'The loop needs attention',
             'head_ok': 'Loop healthy: {signals} signals → {decisions} decisions → {settled} settled',
             'rules': [
                {'id': 'cards_alive', 'short': 'card retros alive', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'cards_alive'},
                {'id': 'card_signals', 'short': 'card signals → decisions', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'card_signals'},
                {'id': 'cards_report', 'short': 'cards report what happened', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'cards_report'},
                {'id': 'decisions_wait', 'short': 'decisions wait', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'decisions_wait'},
                {'id': 'settle_age', 'short': 'settle age', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'settle_age'},
                {'id': 'accepted_not_done', 'short': 'accepted not done', 'page': 'retro',
                 'page_label': 'Retro', 'source': 'retro', 'check': 'retro_loop',
                 'rule': 'accepted_not_done'},
             ],
             'pill_rules': ['card_signals', 'cards_report', 'decisions_wait'],
             'place': {'h': 2, 'fit': True}},
            # — 2. five loop-health tiles.
            {'type': 'kpi', 'id': 'last_retro', 'label': 'Last card retro',
             'place': _TILE_PLACE, 'source': 'retro', 'rule': 'cards_alive',
             'meta_key': 'last_record_t', 'format': 'last_record',
             'sub': {'text': '{records_n} records from {cards_n} cards'},
             'page': 'retro', 'page_label': 'Retro'},
            {'type': 'kpi', 'id': 'signals_collected', 'label': 'Signals collected',
             'place': _TILE_PLACE, 'source': 'retro', 'metric': 'signals',
             'rule': 'volume',
             'sub': {'text': '{card_items_n} from cards · {sessions_signals_n} from sessions'},
             'page': 'retro', 'page_label': 'Retro'},
            {'type': 'kpi', 'id': 'signals_decisions', 'label': 'Card signals → decisions',
             'place': _TILE_PLACE, 'source': 'retro', 'rule': 'card_signals',
             'report_key': 'counts.by_source.contributed', 'ratio_metric': 'card_items',
             'format': 'pct', 'page': 'retro', 'page_label': 'Retro',
             'sub': {'text': '{contributed_n} of {card_items_n} · goal > 0 %'},
             'delta_text': 'goal > 0 %: a card retro must reach a decision'},
            {'type': 'kpi', 'id': 'decisions_waiting', 'label': 'Decisions waiting',
             'place': _TILE_PLACE, 'source': 'retro', 'rule': 'decisions_wait',
             'report_key': 'counts.active', 'page': 'retro', 'page_label': 'Retro',
             'sub': {'text': '{new_create_n} create · {new_improve_description_n} improve · '
                              '{new_fix_n} fix · {new_remove_merge_n} remove'},
             'delta_text': 'oldest waits {oldest_wait_days} d · goal ≤ 7 d'},
            {'type': 'kpi', 'id': 'last_settled', 'label': 'Last settled',
             'place': _TILE_PLACE, 'source': 'retro', 'rule': 'settle_age',
             'settle_key': 'last', 'format': 'date_short', 'page': 'retro',
             'page_label': 'Retro',
             'sub': {'text': '{settle_last_count_n} settled that day ({settle_last_action})'},
             'delta_text': '{settle_last_days} d ago · goal ≤ 7 d'},
            # — 3. the six-step pipeline, the arrow after step 3 red while signals do not reach.
            {'type': 'pipeline', 'id': 'retro_pipe',
             'title': "How the retro works, with this window's counts",
             'source': 'retro', 'place': {'w': 12, 'h': 8},
             'note': {'sev': 'info', 'lead': 'One engine:',
                      'text': 'the page reads the same decisions report as cct usage --decisions; '
                              'card retros enter through the core store, never a plugin feed.'},
             'stages': [
                {'step': '1', 'title': 'Sources', 'value_metric': 'cards', 'unit': 'cards',
                 'sub_metric': 'records', 'sub_label': 'records', 'who': 'DSH + extensions',
                 'rows': [{'label': 'Main sessions', 'sessions': True},
                          {'label': 'Card retros', 'metric': 'cards'},
                          {'label': 'Blocks without items', 'metric': 'records_empty'}]},
                {'step': '2', 'title': 'Retro records', 'value_metric': 'records',
                 'unit': 'records', 'sub_metric': 'card_items', 'sub_label': 'with items',
                 'who': 'core store · OUT hooks',
                 'rows': [{'label': 'Blocks', 'metric': 'records'},
                          {'label': 'Empty blocks', 'metric': 'records_empty'},
                          {'label': 'Weak searches', 'metric': 'weak_searches'},
                          {'label': 'Gate denies', 'metric': 'denies'}]},
                {'step': '3', 'title': 'Signals', 'value_metric': 'signals', 'unit': 'signals',
                 'who': 'core store + session stream',
                 'rows': [{'label': 'From cards', 'metric': 'card_items'},
                          {'label': 'Weak searches', 'metric': 'weak_searches'},
                          {'label': 'Solved without a tool', 'metric': 'own_code'},
                          {'label': 'Gate denies', 'metric': 'denies'}]},
                {'step': '4', 'title': 'Decisions', 'value_report': 'counts.active',
                 'unit': 'waiting', 'state_rule': 'card_signals',
                 'broken_rule': 'card_signals', 'who': 'one decisions engine',
                 'rows': [{'label': 'Evidence: search journal',
                           'report_key': 'counts.by_source.search_journal'},
                          {'label': 'Evidence: card retros',
                           'report_key': 'counts.by_source.contributed'},
                          {'label': 'New: create · improve',
                           'report_pair': ['counts.new_create',
                                           'counts.new_improve_description']},
                          {'label': 'New: fix · remove',
                           'report_pair': ['counts.new_fix', 'counts.new_remove_merge']}]},
                {'step': '5', 'title': 'Settled', 'value_settle': 'all', 'unit': 'actions',
                 'state_rule': 'settle_age', 'who': 'state file',
                 'rows': [{'label': 'Done', 'settle_action': 'done'},
                          {'label': 'Accepted', 'settle_action': 'accept'},
                          {'label': 'Rejected', 'settle_action': 'reject'},
                          {'label': 'Later', 'settle_action': 'later'}]},
                {'step': '6', 'title': 'Tools changed', 'value_tool_done': 'all',
                 'unit': 'tools', 'state_rule': 'accepted_not_done',
                 'who': 'settled done', 'rows': [
                    {'label': 'Created', 'tool_done': 'create'},
                    {'label': 'Description improved', 'tool_done': 'improve_description'},
                    {'label': 'Crash fixed', 'tool_done': 'fix'},
                    {'label': 'Removed / merged', 'tool_done': 'remove_merge'}]},
             ]},
            # — 4a. when it runs: input per day, records by hour, three facts.
            {'type': 'timeseries', 'id': 'retro_input',
             'title': 'Retro input per day', 'info': 'previous 7 days faded',
             'compare': True, 'style': 'stack', 'place': {'w': 12, 'h': 8},
             'series': [{'label': 'Card retro records', 'metric': 'records', 'kind': 'neutral'},
                        {'label': 'Session signals (weak search, solved without a tool, gate deny)',
                         'metric': 'sessions_signals', 'kind': 'neutral3'}]},
            {'type': 'heatmap', 'id': 'retro_heat', 'source': 'retro', 'mode': 'records_h',
             'title': 'Card retro records by hour', 'place': {'w': 12, 'h': 9},
             'note': 'darker = more records'},
            {'type': 'facts', 'id': 'retro_facts', 'source': 'retro', 'place': {'w': 12, 'h': 3},
             'facts': [
                {'label': 'last record', 'meta_key': 'last_record_t', 'format': 'time_long'},
                {'label': 'records per card', 'num': 'records', 'den': 'cards_d', 'format': 'dec'},
                {'label': 'blocks were empty', 'num': 'records_empty', 'den': 'records',
                 'format': 'pct'},
             ]},
            # — 4b. what came out.
            {'type': 'decisions_states', 'id': 'retro_out_states', 'source': 'retro',
             'title': 'Decisions by state', 'place': {'w': 12, 'h': 8}},
            {'type': 'settled_days', 'id': 'retro_settled', 'source': 'retro',
             'title': 'Settled per day', 'place': {'w': 12, 'h': 5}},
            {'type': 'tools_changed', 'id': 'retro_tools', 'source': 'retro',
             'title': 'Tools changed by the loop', 'place': {'w': 12, 'h': 6}},
            # — 5. decide now (the kit's one action block).
            {'type': 'decisions', 'id': 'retro_decide', 'source': 'retro',
             'title': 'Decide now', 'place': {'w': 12, 'h': 12}},
            # — 6a. what the cards report.
            {'type': 'timeseries', 'id': 'retro_card_kinds',
             'title': 'What the cards report, by kind per day', 'style': 'stack',
             'place': {'w': 6, 'h': 8},
             'series': [{'label': 'Searched, not found', 'metric': 'snf', 'kind': 'neutral3'},
                        {'label': 'Written by hand', 'metric': 'hand', 'kind': 'neutral2'},
                        {'label': 'Gate blocks', 'metric': 'gate_blocks', 'kind': 'failure'},
                        {'label': 'Time sinks', 'metric': 'sinks_n', 'kind': 'warning'},
                        {'label': 'Suggestions', 'metric': 'suggestions_n', 'kind': 'neutral4'}]},
            {'type': 'facts', 'id': 'retro_card_totals', 'source': 'retro',
             'title': 'Card items in this window', 'place': {'w': 6, 'h': 8},
             'facts': [
                {'label': 'helpers written by hand', 'metric': 'hand'},
                {'label': 'helpers marked reusable', 'metric': 'hand_reusable'},
                {'label': 'searches that found nothing', 'metric': 'snf'},
                {'label': 'suggestions (read the drawer below)', 'metric': 'suggestions_n'},
             ]},
            # — 6b. where agents lose time.
            {'type': 'hbars', 'id': 'retro_gates', 'source': 'retro', 'items': 'gates',
             'meta_items': 'gate_groups', 'title': 'Gate blocks the cards hit',
             'place': {'w': 6, 'h': 8}},
            {'type': 'timeseries', 'id': 'retro_sinks_day',
             'title': 'Time sinks: minutes per card per day', 'place': {'w': 6, 'h': 8},
             'series': [{'label': 'Minutes per card', 'num': 'sink_minutes', 'den': 'cards',
                         'kind': 'warning'}]},
            {'type': 'list', 'id': 'retro_suggestions', 'source': 'retro',
             'title': 'Suggestions', 'map': 'suggestions', 'key': 'text',
             'drawer': True, 'group': 'project', 'full': True, 'top': 200,
             'place': {'w': 6, 'h': 8}},
            {'type': 'list', 'id': 'retro_sinks', 'source': 'retro',
             'title': 'Time sinks', 'map': 'sinks', 'key': 'text',
             'drawer': True, 'group': 'project', 'full': True, 'top': 200,
             'place': {'w': 6, 'h': 8}},
            # — 7. the knobs go to Settings.
            {'type': 'knobs', 'id': 'retro_thresholds', 'title': 'Current thresholds',
             'items': [], 'place': {'w': 12, 'h': 3},
             'settings': {'href': '#settings', 'label': 'Settings →'}},
         ]},
        {'id': 'clacoto', 'title': 'Tests', 'group': 'Quality', 'order': 5,
         'description': 'Suite runs, pass rate, coverage, memory, slots, slow tests',
         # The guard-rail redesign (owner 21.12, dashboard-ux/tests): the page answers "are the
         # suites healthy?" in the shared frame — verdict, four goal tiles, the flags feed beside
         # the runs chart, then speed, memory, the per-repo table, the failing console, goals.
         # The 140-bar memory chart and the Heaviest runs table became ONE gauge bar per repo.
         'no_area_titles': True,
         'loop': {'steps': [{'n': '7', 'label': 'A card builds it'},
                            {'n': '8', 'label': 'Land'}],
                  'parts': [{'label': 'tests sandbox', 'kind': 'core'},
                            {'label': 'integrate test step', 'kind': 'layer'},
                            {'label': 'isolation plugin', 'kind': 'plugin'}]},
         'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['runs_day'],
                    'below': ['suite_day', 'fast_cmp', 'mem_gauge', 'slow_bars', 'repos_table',
                              'faillog', 'slots', 'tests_goals']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
             'place': {'h': 2, 'fit': True}},
            {'type': 'kpi', 'id': 'tests_full_ok', 'label': 'Full runs OK', 'place': _TILE_PLACE,
             'num': 'full_pass', 'den': 'runs_full', 'format': 'pct',
             'spark': {'num': 'full_pass', 'den': 'runs_full'}, 'anchor': 'repos_table',
             'goal': goals['tests_full_ok']},
            {'type': 'kpi', 'id': 'suite_p95', 'label': 'Suite p95', 'place': _TILE_PLACE,
             'stat': 'p95', 'dur_key': 'full', 'format': 'sec', 'invert': True,
             'sub': {'of': 'runs_full', 'of_label': 'full runs'}, 'anchor': 'suite_day',
             'goal': goals['suite_p95']},
            {'type': 'kpi', 'id': 'mem_vs_cap', 'label': 'Memory vs cap', 'place': _TILE_PLACE,
             'format': 'pct', 'invert': True, 'anchor': 'mem_gauge',
             'cap': {'items': 'mem_runs', 'slot': 0, 'limit': 'mem_cap_mib', 'fallback': memory_fallback_mib,
                     'look_ratio': TESTS_MEM_LOOK_RATIO},
             'goal': goals['mem_vs_cap']},
            {'type': 'kpi', 'id': 'coverage', 'label': 'Modules with a test', 'place': _TILE_PLACE,
             'num': 'cov_tested', 'den': 'cov_total', 'format': 'pct',
             'tip': {'num': 'cov_tested', 'den': 'cov_total'}, 'anchor': 'repos_table',
             'goal': goals['coverage']},
            {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
             'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
             'clear': 'All clear',
             'rules': [
                {'id': 'suite', 'tile': 'tests_full_ok', 'page': 'clacoto',
                 'short': 'test failures', 'num': 'full_fail', 'den': 'runs_full',
                 'text': '{t} of {d} full test runs failed ({op} % pass)',
                 'clear': 'Tests: {op} % of {d} full runs passed',
                 'projects': {'num': 'full_fail', 'den': 'runs_full'}},
                {'id': 'memory', 'tile': 'mem_vs_cap', 'page': 'clacoto', 'short': 'memory',
                 'check': 'cap_share', 'items': 'mem_runs', 'slot': 0, 'limit': 'mem_cap_mib',
                 'fallback': memory_fallback_mib, 'look_ratio': TESTS_MEM_LOOK_RATIO,
                 'text': '{name} peaked at {t} MiB — {p} % of its {d} MiB cap',
                 'clear': 'No suite run crossed its memory cap'},
                {'id': 'slowing', 'page': 'clacoto', 'short': 'the suite slows',
                 'check': 'trend', 'stat': 'median', 'dur_key': 'full',
                 'red_mult': 2, 'amber_mult': 1.5,
                 'text': 'the median full run went from {t} s to {d} s in this window',
                 'clear': 'Suite time is steady ({t} s to {d} s)',
                 'clear_moved': 'Suite time went from {t} s to {d} s'},
                {'id': 'wait', 'tile': 'slot_wait', 'page': 'clacoto',
                 'short': 'runs waiting for a slot', 'num': 'wait_runs', 'den': 'runs_full',
                 'sum': 'wait_sum', 'red_sum': 600,
                 'text': '{t} of {d} full runs queued for a slot ({s} of queue time)',
                 'clear': 'No run waited for a full-suite slot'},
                {'id': 'coverage', 'tile': 'coverage', 'page': 'clacoto', 'short': 'coverage',
                 'num': 'cov_tested', 'den': 'cov_total',
                 'text': '{t} of {d} tool modules have a co-located test ({p} %)',
                 'clear': 'Coverage {p} % ({t} of {d} modules)'}]},
            # One stacked bar per day: a land run is full-suite or extension-only (the cross-tab
            # the record itself carries), precheck and manual rides are the other two triggers.
            # `fast` is a SUBSET of a land ride, never a fourth series — it rides in the totals
            # and the tooltip; the nightly lane says plainly that the job does not exist yet.
            {'type': 'timeseries', 'id': 'runs_day', 'title': 'Runs per day by trigger',
             'style': 'stack', 'compare': True, 'empty': True,
             'series': [{'label': 'Land · full suite', 'metric': 'runs_land_full',
                         'kind': 'neutral'},
                        {'label': 'Land · extension tests', 'metric': 'runs_land_ext',
                         'kind': 'neutral3'},
                        {'label': 'Precheck', 'metric': 'runs_precheck', 'kind': 'neutral2'},
                        {'label': 'Manual', 'metric': 'runs_manual', 'kind': 'success'},
                        {'label': 'Nightly', 'metric': 'runs_nightly', 'kind': 'neutral4',
                         'planned': '0 · no nightly job yet'}],
             'tip_extra': {'metric': 'full_fail', 'label': 'failed full runs'},
             'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                        {'label': 'Started with `fast`', 'metric': 'runs_fast', 'delta': 'pct'}]},
            # Speed: p50/p95 lines of the full-suite seconds pooled over repos, the goal line on
            # top; the run count of the day rides in the tooltip (a one-run day reads honestly).
            {'type': 'timeseries', 'id': 'suite_day',
             'title': 'Full-suite seconds per day · p50 · p95',
             'info': 'all repos pooled · the dashed line is the proposed goal',
             'stat_lines': ['median', 'p95'], 'dur_key': 'full',
             'refs': [{'goal': 'suite_p95', 'label': 'goal p95'}],
             'tip_extra': {'metric': 'runs_full', 'label': 'full runs'}},
            {'type': 'planned', 'id': 'fast_cmp', 'title': 'Fast vs full, the same day',
             'hidden': True,
             'text': 'A narrowed run journals its `fast` marker but no duration of its own, so '
                     'the fast-vs-full bar has no second bar to draw. Implementation: '
                     '`tool_stats_tests` records the partial-suite seconds beside the full ones.',
             'from': 'clacoto'},
            # One bar per repo against the cap the run actually got — the memory wall in one
            # glance; the tick is the look ratio the deploy precheck memory check warns at.
            {'type': 'gauge', 'id': 'mem_gauge', 'title': 'Suite memory: run peak vs its cap, MiB',
             'items': 'mem_runs', 'slot': 0, 'limit': 'mem_cap_mib', 'fallback': memory_fallback_mib,
             'look_ratio': TESTS_MEM_LOOK_RATIO, 'unit': 'MiB', 'top': 8,
             'note': 'the tallest run of the window per repo, against the MemoryMax that run ran '
                     f'under; a repo whose runs recorded no cap is drawn against '
                     f'{memory_fallback_mib:,} MiB and the bar says so'},
            {'type': 'bar', 'id': 'slow_bars', 'title': 'Slowest tests, median sec',
             'items': 'slowest', 'stat': 'median', 'top': 6},
            {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'projects',
             'info': 'this window · (previous window) · spark is runs per day', 'groups': True,
             'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                         {'label': 'Full runs', 'key': 'runs_full', 'delta': True,
                          'source': 'clacoto'},
                         {'label': 'OK', 'num': 'full_pass', 'den': 'runs_full',
                          'source': 'clacoto', 'format': 'pct', 'better': 'up'},
                         {'label': 'Failed', 'key': 'full_fail', 'source': 'clacoto',
                          'delta': True, 'better': 'down'},
                         {'label': 'p95 sec', 'stat': 'p95', 'dur_key': 'full',
                          'format': 'sec', 'phone_hide': True},
                         {'label': 'Tests', 'key': 'tests_collected', 'source': 'clacoto',
                          'agg': 'last', 'phone_hide': True},
                         {'label': 'Coverage', 'num': 'cov_tested', 'den': 'cov_total',
                          'source': 'clacoto', 'format': 'pct', 'phone_hide': True},
                         {'label': 'Runs per day', 'spark': 'runs'}]},
            {'type': 'console', 'id': 'faillog', 'title': 'Failing runs', 'items': 'faillog',
             'top': 8, 'newest': True},
            {'type': 'slots', 'id': 'slots', 'title': 'Full-suite slots', 'state': {},
             'wait_born': TOOL_STATS_SLOT_WAIT_BORN},
            {'type': 'knobs', 'id': 'tests_goals', 'title': 'Current thresholds', 'items': [
                {'label': 'Full runs OK',
                 'value': f"goal ≥ {goals['tests_full_ok']['good']} %, red under "
                          f"{goals['tests_full_ok']['bad']} %",
                 'title': 'proposed, marked NEW until the owner sets it'},
                {'label': 'Suite p95',
                 'value': f"≤ {goals['suite_p95']['good']} s, red over "
                          f"{goals['suite_p95']['bad']} s",
                 'title': 'proposed, marked NEW until the owner sets it'},
                {'label': 'Memory look line',
                 'value': f"{int(TESTS_MEM_LOOK_RATIO * 100)} % of the run's own cap",
                 'title': 'the deploy precheck ratio; red at the cap itself; a run that recorded '
                          f'no cap reads against {memory_fallback_mib:,} MiB'},
                {'label': 'Coverage',
                 'value': f"goal ≥ {goals['coverage']['good']} %, red under "
                          f"{goals['coverage']['bad']} %",
                 'title': 'co-located *_test.py files only, no line claim'},
                {'label': 'Slot wait',
                 'value': f"red past {goals['slot_wait']['bad']} s summed queue time",
                 'title': 'amber when any run queued'},
                {'label': 'Goals file', 'value': '.clacoto/report_goals.json',
                 'title': 'every tile on every guard-rail page reads the same thresholds'},
             ],
             'settings': {'href': '#settings|tests', 'label': 'Settings →'}},
        ]},
        # The lint-debt trail lives in its own "Core" group (guard-rail redesign, owner 21.12):
        # debt is a STATE, not a daily rate — every day carries each repo's last measurement
        # (`tool_stats_lint._lint_debt_carry`), so a quiet day reads flat, never as a −62 %
        # victory (data bug 2 of the guard-rail review).
        {'id': 'code_lint', 'title': 'Code lint', 'group': 'Core', 'order': 7,
         'description': 'Lint debt over time, per rule and per repo',
         'no_area_titles': True,
         'loop': {'steps': [{'n': '7', 'label': 'A card builds it'}],
                  'parts': [{'label': 'tool pattern', 'kind': 'core'},
                            {'label': 'layer rules', 'kind': 'core'},
                            {'label': 'deploy precheck lint lane', 'kind': 'layer'}]},
         'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['debt_day'],
                    'below': ['payoff', 'rule_bars', 'stop_look', 'top_files', 'repos_table',
                              'lint_goals']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
             'place': {'h': 2, 'fit': True}},
            {'type': 'kpi', 'id': 'debt_now', 'label': 'Lint debt now', 'place': _TILE_PLACE,
             'agg': 'last', 'metric': 'lint_debt_total', 'invert': True,
             'delta_from': 'window_start', 'anchor': 'payoff', 'goal': goals['debt_now']},
            {'type': 'kpi', 'id': 'lint_stop', 'label': 'New-code findings (STOP)',
             'place': _TILE_PLACE, 'planned': True,
             'note': 'the precheck gate counts only the --full LOOK sweep today; the STOP count '
                     'of changed code is not journaled (implementation: the lint lane of the '
                     'deploy precheck)'},
            {'type': 'kpi', 'id': 'biggest_rule', 'label': 'Biggest rule', 'place': _TILE_PLACE,
             'agg': 'top_share', 'items': 'lint_debt', 'split': '|', 'anchor': 'rule_bars',
             'tip': 'the rule holding the largest share of the current debt, last value per key'},
            {'type': 'kpi', 'id': 'debt_fresh', 'label': 'Repos measured in 24 h',
             'place': _TILE_PLACE, 'calc': 'fresh_repos', 'items': 'lint_debt', 'within_h': 24,
             'anchor': 'repos_table', 'goal': goals['debt_fresh']},
            {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
             'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
             'clear': 'All clear',
             'rules': [
                {'id': 'stale', 'tile': 'debt_fresh', 'page': 'code_lint',
                 'short': 'a repo not measured', 'check': 'stale', 'items': 'lint_debt',
                 'amber_days': 1, 'red_days': 7,
                 'text': '{name} carries a lint snapshot {t} days old',
                 'clear': 'every repo in the sum was measured in the last day'},
                {'id': 'stop', 'page': 'code_lint', 'short': 'new-code findings hidden',
                 'check': 'missing_metric', 'metric': 'lint_stop',
                 'text': 'new-code (STOP) findings are not journaled — the page cannot promise '
                         'clean changed code, only the LOOK sweep of whole repos',
                 'clear': 'STOP findings ride the journal'},
                {'id': 'debt', 'tile': 'debt_now', 'page': 'code_lint', 'short': 'lint debt',
                 'check': 'debt_grew', 'metric': 'lint_debt_total',
                 'delta_from': 'window_start',
                 'text': 'lint debt grew {t} since {day} (now {d})',
                 'clear': 'lint debt {d}, {t} since {day}'},
                {'id': 'repo_grew', 'page': 'code_lint', 'short': 'a repo grew',
                 'check': 'map_grew', 'by': 'project', 'metric': 'lint_debt_total',
                 'red_above': 50,
                 'text': '{name} added {t} findings since its first measurement',
                 'clear': 'no repo grew since its first measurement'}]},
            # Debt as a state: one carried stack bar per day split by repo — the height is the
            # debt that EXISTS, a quiet day keeps its slice at the last measured height.
            {'type': 'timeseries', 'id': 'debt_day', 'title': 'Lint debt per day by repo',
             'info': 'carried forward — a repo not measured again keeps its last height',
             'style': 'stack', 'empty': True,
             'series_by': {'metric': 'lint_debt_total', 'top': 5, 'rest': 'other repos'},
             'sum_note': 'debt summed over days (area), not the current debt',
             'totals': [{'label': 'Debt now', 'metric': 'lint_debt_total', 'agg': 'last',
                         'delta': 'abs'}]},
            # Who pays it off: each repo's line starts at 0 on its first measurement day; a flat
            # line is a repo nobody linted again — the same honesty as the stack above.
            {'type': 'timeseries', 'id': 'payoff',
             'title': "Who pays it off · change since each repo's first measurement",
             'info': '0 is the first measurement · flat means not measured again', 'style': 'line',
             'series_by': {'metric': 'lint_debt_total', 'top': 8}, 'delta_from_first': True,
             'refs': [{'y': 0, 'label': 'first measurement'}]},
            {'type': 'bar', 'id': 'rule_bars', 'title': 'The debt by rule · last snapshot',
             'items': 'lint_debt', 'split': '|', 'last': True, 'top': 12,
             'note': 'keys are `rule|repo`; the bar sums the last value of every repo of the rule'},
            {'type': 'planned', 'id': 'stop_look', 'title': 'STOP vs LOOK, run by run',
             'hidden': True,
             'text': 'The gate counts only the --full LOOK sweep today, so the page cannot show '
                     'what a run blocked outright. Implementation: the lint lane of the deploy '
                     'precheck journals its STOP count beside the LOOK count per run.',
             'from': 'deploy'},
            {'type': 'planned', 'id': 'top_files', 'title': 'Where the debt sits, file by file',
             'hidden': True,
             'text': 'The journal stores one count per rule per repo — no file paths, so a '
                     'hot-file list would be an invention. Implementation: the lint collector '
                     'keeps a top-file tail beside the per-rule counts.',
             'from': 'code_lint'},
            {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'projects',
             'source': 'code_lint', 'groups': True,
             'info': 'debt carried from each repo’s last run · spark is debt per day',
             'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                         {'label': 'Debt', 'key': 'lint_debt_total', 'source': 'code_lint',
                          'agg': 'last', 'delta': True, 'better': 'down'},
                         {'label': 'Since first measured', 'source': 'code_lint',
                          'key': 'lint_debt_total', 'delta_from': 'window_start',
                          'better': 'down'},
                         {'label': 'Last measured', 'last_seen_of': 'lint_debt'},
                         {'label': 'Debt per day', 'spark': 'lint_debt_total'}]},
            {'type': 'list', 'id': 'lint_goals', 'title': 'How to read this', 'lines': [
                'Debt is a state: an integrate run records lint only for the repos it touched, '
                'so every day carries each repo’s LAST measurement forward (since 20.12, the '
                'data bug of the guard-rail review). A repo whose snapshot is older than a day '
                'is flagged stale instead of silently dropped from the sum.',
                'The table column pairs this way: Debt = current snapshot, Since first measured = '
                'who pays off (negative means a real payoff), Last measured = the snapshot’s age.',
                'LOOK debt counts whole repos; STOP findings (changed code only, blocking in the '
                'gate) are not journaled yet — until they are, the page never claims "clean new '
                'code", only "no growth in what we can see".',
                'Rules with a zero at the window’s end are hidden; the bar top-12 hides the '
                'long tail, the table never silently dropped a nonzero rule.']},
        ]},
        {'id': 'hooks', 'title': 'Hooks & gates', 'group': 'Quality', 'order': 6,
         'description': 'Hook fires, gate denies, valves and event timings',
         'tabs': [
             {'id': 'overview', 'label': 'Overview'},
             {'id': 'widgets', 'label': 'Widgets',
              'kind': 'hook_widgets'},
         ],
         # The guard-rail redesign (owner 21.12, dashboard-ux/hooks): the page answers "does the
         # wall work?" — a deny that changes nothing is the failure mode, so the first tile is
         # FOLLOWED (the gate's own rule applied), not "a search happened somewhere".
         'no_area_titles': True,
         'loop': {'steps': [{'n': '1', 'label': 'A need'}, {'n': '3', 'label': 'Outcome memory'}],
                  'parts': [{'label': 'hooks & gates', 'kind': 'core'},
                            {'label': 'plugin gates', 'kind': 'plugin'},
                            {'label': 'plugin hooks', 'kind': 'plugin'}]},
         'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['denies_day'],
                    'below': ['deny_pipe', 'gates_table', 'events_day', 'events_table',
                              'checks_gauge', 'valves_bar', 'stray_table', 'hooks_goals']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
             'place': {'h': 2, 'fit': True}},
            {'type': 'kpi', 'id': 'denies_followed', 'label': 'Denies followed',
             'place': _TILE_PLACE, 'num': 'followed', 'den': 'denies', 'format': 'pct',
             'spark': {'num': 'followed', 'den': 'denies'},
             'sub': {'of': 'searched', 'of_label': 'searched within 10 min'},
             'anchor': 'deny_pipe', 'goal': goals['denies_followed']},
            {'type': 'kpi', 'id': 'second_try', 'label': 'Second try passes',
             'place': _TILE_PLACE, 'num': 'second_try', 'den': 'cancel_once', 'format': 'pct',
             'spark': {'num': 'second_try', 'den': 'cancel_once'}},
            {'type': 'kpi', 'id': 'valve_after_deny',
             'label': 'Valve right after a deny', 'place': _TILE_PLACE,
             'metric': 'valve_after_deny', 'invert': True, 'anchor': 'gates_table',
             'goal': goals['valve_after_deny']},
            {'type': 'kpi', 'id': 'hook_over_budget', 'label': 'Fires over budget',
             'place': _TILE_PLACE, 'num': 'overruns', 'den': 'hook_fires', 'format': 'pct',
             'invert': True, 'spark': {'num': 'overruns', 'den': 'hook_fires'},
             'anchor': 'events_day', 'goal': goals['hook_over_budget']},
            {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
             'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
             'clear': 'All clear',
             'rules': [
                {'id': 'followed', 'tile': 'denies_followed', 'page': 'hooks',
                 'short': 'gates block without effect', 'num': 'followed', 'den': 'denies',
                 'text': 'of {d} gate denies only {t} did what the gate asked',
                 'clear': 'gate denies: {t} of {d} followed',
                 'culprits': [{'items': 'gates', 'slot': 0, 'label': 'Top gates',
                               'extra_slot': 7, 'extra': '{e} followed'}]},
                {'id': 'budget', 'page': 'hooks', 'short': 'checks over budget',
                 'check': 'stat_map', 'items': 'checks', 'stat': 'p95', 'budget': 'budget_ms',
                 'amber_mult': 1, 'red_mult': 2, 'red_count': 3,
                 'text': '{name} runs at p95 {t} ms against its {d} ms budget',
                 'clear': 'checks keep to their budgets'},
                {'id': 'valve', 'tile': 'valve_after_deny', 'page': 'hooks',
                 'short': 'a valve right after a deny', 'metric': 'valve_after_deny',
                 'text': '{t} valve release(s) came minutes after a deny of the same gate — the '
                         'gate was stepped around, not heeded',
                 'clear': 'no valve was used right after a deny'},
                {'id': 'slow_event', 'page': 'hooks', 'short': 'an event over budget',
                 'check': 'stat_map', 'items': 'events', 'stat': 'p95', 'budget': 'budget_ms',
                 'amber_mult': 1, 'red_mult': 2,
                 'text': '{name} runs at p95 {t} ms against its {d} ms budget',
                 'clear': 'every hook event stays inside its budget'},
                {'id': 'stray', 'page': 'hooks', 'short': 'stray-file facts',
                 'metric': 'stray_events', 'amber_any': 1,
                 'text': '{t} stray-file facts: writes landing outside any project folder',
                 'clear': 'no stray-file facts in this window'}]},
            # Denies split by what the gate ASKS (search / redirect / retry / undeclared): the
            # stack shows which kind of wall is doing the blocking; `followed` rides the tooltip.
            {'type': 'timeseries', 'id': 'denies_day', 'title': 'Denies per day by gate kind',
             'style': 'stack', 'empty': True,
             'series_by': {'items': 'gates', 'slot': 0, 'meta': 'kind',
                           'order': ['search', 'redirect', 'retry', 'undeclared', 'plugin']},
             'tip_extra': {'metric': 'followed', 'label': 'followed'},
             'totals': [{'label': 'Denies', 'metric': 'denies', 'delta': 'pct'},
                        {'label': 'Followed', 'num': 'followed', 'den': 'denies',
                         'format': 'pct', 'delta': 'pp'}]},
            # The funnel in one line, each stage measured on the same denies; the last stage is
            # honestly NEW: the retry that passes stays unjournaled until the second allow is a row.
            {'type': 'stagepipe', 'id': 'deny_pipe', 'title': 'What happens after a deny',
             'stages': [{'label': 'Denied', 'metric': 'denies'},
                        {'label': 'Searched within 10 min', 'metric': 'searched'},
                        {'label': 'Followed the gate', 'metric': 'followed'},
                        {'label': 'Second try passes', 'metric': 'second_try'}],
             'note': 'searching is the RIGHT answer only for a search gate; "Followed" applies '
                     'each gate’s own declared rule — delegate, wait and deploy ask for their '
                     'own action'},
            {'type': 'table', 'id': 'gates_table', 'title': 'Gates', 'items': 'gates',
             'groups': 'kind',
             'info': 'grouped by what the gate asks the agent to do · Asks counts gate decisions '
                     'with verdict=ask only; a hook block (the loop gate) is journaled as a '
                     'deny or a cancel-once — the deny reads under Denies, the cancel-once '
                     'under Cancel-once (a cancel is not a deny), never under Asks',
             'columns': [{'label': 'Gate', 'key': 'key'},
                         {'label': 'Gate asks', 'key': 1},
                         {'label': 'Denies', 'key': 0, 'delta': True},
                         {'label': 'Cancel-once', 'key': 2, 'phone_hide': True},
                         {'label': 'Valves', 'key': 4},
                         {'label': 'Followed', 'key': 7},
                         {'label': 'Second try', 'key': 8, 'phone_hide': True},
                         {'label': 'Denies per day', 'spark': 0}]},
            {'type': 'timeseries', 'id': 'events_day', 'title': 'Event time per day · p95 ms',
             'info': 'one line per hook event, busiest first',
             'stat_lines': ['p95'], 'dur_from': 'events', 'top': 5},
            {'type': 'table', 'id': 'events_table', 'title': 'Events', 'items': 'events',
             'columns': [{'label': 'Event', 'key': 'key'}, {'label': 'Fires', 'key': 0},
                         {'label': 'Overruns', 'key': 1}, {'label': 'Cuts', 'key': 2,
                                                                'phone_hide': True},
                         {'label': 'Budget ms', 'meta': 'budget_ms'},
                         {'label': 'p95 ms', 'stat': 'p95'}]},
            # Every check against the budget it is REGISTERED with (the registry budget; the
            # event budget only as fallback) — a check at 100 ms inside a 100 ms budget is
            # green even when the event total ran long.
            {'type': 'gauge', 'id': 'checks_gauge', 'title': 'Check time vs its budget · p95 ms',
             'items': 'checks', 'stat': 'p95', 'limit_meta': 'budget_ms', 'unit': 'ms', 'top': 8,
             'note': 'p95 over the window against the budget the check is registered with; the '
                     '×n badge counts how many times over the budget the check runs'},
            {'type': 'bar', 'id': 'valves_bar', 'title': 'Valves used', 'items': 'valve_names',
             'value': 0, 'top': 10},
            {'type': 'table', 'id': 'stray_table', 'title': 'Stray-file gate facts',
             'items': 'stray_facts', 'columns': [{'label': 'Fact', 'key': 'key'},
                                                 {'label': 'Count', 'key': 0}]},
            {'type': 'list', 'id': 'hooks_goals', 'title': 'How to read this', 'lines': [
                f"Denies followed: goal ≥ {goals['denies_followed']['good']} %, red under "
                f"{goals['denies_followed']['bad']} % (from {goals['denies_followed']['min_den']} "
                'denies) — followed applies the gate’s own declared rule, so a delegate-ask deny '
                'is followed when the delegation happened, not when someone searched',
                'Searched within 10 min is shown as the sub-line only: it is the right measure '
                'for search gates, the wrong promise for the rest',
                'Asks counts gate decisions with verdict=ask only; a hook block (the creation '
                'loop gate) is journaled as a deny or a cancel-once (a cancel is not a deny) '
                '— it reads in the loop row under Denies or Cancel-once, never under Asks',
                'Valve right after a deny: an allow released within 10 min of a deny of the same '
                'gate in the same session — the false-positive signal the owner asked to see',
                'Budgets: checks are measured against the budget the registry declares; p50/p95 '
                'are nearest-rank quantiles over the milliseconds of the window; record-cap cuts '
                'count checks stopped over the record ceiling',
                'Source: the unified event journal (hook.timing, gate.decision, gate.stray_file, '
                'find.show, tool.run); live events only']},
        ]},
        {'id': 'deploy', 'title': 'Deploy / integrate', 'group': 'Operations', 'order': 8,
         'description': 'Deploy and integrate runs, steps, branches, timings',
         # The guard-rail redesign (owner 21.12, dashboard-ux/deploy): the page answers "did the
         # machine land what it caught?" — every step row already journals a machine reason
         # code and a run id, so "why it failed" is data, not a guess; what the journal does
         # not know (was a landed commit pushed, where else a branch may have landed) is said
         # plainly instead of decorated.
         'no_area_titles': True,
         'loop': {'steps': [{'n': '8', 'label': 'Land'}],
                  'parts': [{'label': 'integrate', 'kind': 'layer'},
                            {'label': 'deploy precheck', 'kind': 'layer'},
                            {'label': 'tests sandbox', 'kind': 'core'},
                            {'label': 'extension tests', 'kind': 'plugin'}]},
         'layout': {'kind': 'chart-left-stack-right', 'left': 'flags', 'right': ['runs_day'],
                    'below': ['steps_pipe', 'reasons_bars', 'speed_day', 'repos_table',
                              'branches_table', 'faillog', 'deploy_goals']},
         'widgets': [
            {'type': 'verdict', 'id': 'verdict', 'flags': 'flags', 'area': 'kpis',
             'place': {'h': 2, 'fit': True}},
            {'type': 'kpi', 'id': 'land_ok', 'label': 'Runs landed', 'place': _TILE_PLACE,
             'num': 'ok_runs', 'den': 'runs', 'format': 'pct',
             'spark': {'num': 'ok_runs', 'den': 'runs'}, 'anchor': 'repos_table',
             'goal': goals['land_ok']},
            {'type': 'kpi', 'id': 'run_p95', 'label': 'Run p95', 'place': _TILE_PLACE,
             'stat': 'p95', 'dur_keys_of': 'repos', 'format': 'sec', 'invert': True,
             'sub': {'of': 'runs', 'of_label': 'integrate runs'}, 'anchor': 'speed_day',
             'goal': goals['deploy_p95']},
            {'type': 'kpi', 'id': 'fail_reasoned', 'label': 'Failures with a reason',
             'place': _TILE_PLACE, 'num': 'fail_reasoned', 'den': 'steps_fail', 'format': 'pct',
             'sub': {'and': 'fail_plain', 'and_label': 'without a reason'},
             'anchor': 'reasons_bars', 'goal': goals['fail_reasoned']},
            {'type': 'kpi', 'id': 'runs', 'label': 'Runs', 'place': _TILE_PLACE,
             'metric': 'runs', 'sub': {'and': 'lands', 'and_label': 'land steps'},
             'spark': {'metric': 'runs'}, 'anchor': 'runs_day'},
            {'type': 'kpi', 'id': 'landed_branches', 'label': 'Landed branches',
             'place': _TILE_PLACE, 'agg': 'keys', 'items': 'branches', 'slot': 1,
             'sub': {'and': 'lands', 'and_label': 'land steps'},
             'tip': 'distinct branch names carried by OK runs — one branch once, however many '
                    'runs landed it',
             'anchor': 'branches_table'},
            {'type': 'flags', 'id': 'flags', 'title': 'Needs attention',
             'place': {'h': 10, 'fit': True}, 'info': 'worst first · a line opens its block',
             'clear': 'All clear',
             'rules': [
                {'id': 'land', 'tile': 'land_ok', 'page': 'deploy', 'short': 'integrate runs',
                 'num': 'fail_runs', 'den': 'runs',
                 'text': '{t} of {d} integrate runs failed ({op} % landed)',
                 'clear': 'Deploy: {op} % of {d} runs landed',
                 'projects': {'num': 'fail_runs', 'den': 'runs'},
                 'culprits': [{'items': 'steps', 'slot': 1, 'label': 'failing step'},
                              {'items': 'reasons', 'slot': 0, 'label': 'Top reason'}]},
                {'id': 'stuck', 'page': 'deploy', 'short': 'a repo that never lands',
                 'check': 'no_lands', 'min_runs': 3,
                 'text': '{name}: {t} integrate runs in the window, no land step succeeded',
                 'clear': 'every repo that runs also lands'},
                {'id': 'reasons', 'tile': 'fail_reasoned', 'page': 'deploy',
                 'short': 'failures without a reason', 'num': 'fail_plain', 'den': 'steps_fail',
                 'text': '{t} of {d} failing steps carry no reason code',
                 'clear': '{p} % of failing steps explain themselves'},
                {'id': 'slow', 'tile': 'run_p95', 'page': 'deploy', 'short': 'slow runs',
                 'check': 'stat', 'stat': 'p95', 'dur_keys_of': 'repos', 'format': 'sec',
                 'text': 'an integrate run runs {t} s at p95',
                 'clear': 'integrate runs finish inside the goal ({t} s p95)'}]},
            {'type': 'timeseries', 'id': 'runs_day', 'title': 'Integrate runs per day',
             'compare': True, 'empty': True,
             'series': [{'label': 'Runs', 'metric': 'runs', 'kind': 'neutral'},
                        {'label': 'Failed', 'metric': 'fail_runs', 'kind': 'failure'}],
             'tip_extra': {'metric': 'lands', 'label': 'land steps'},
             'totals': [{'label': 'Runs', 'metric': 'runs', 'delta': 'pct'},
                        {'label': 'Landed', 'num': 'ok_runs', 'den': 'runs', 'format': 'pct',
                         'delta': 'pp'}]},
            # The run as a line of stages in code order; each stage carries its ok/fail row and
            # its p50 from the step seconds; a dashed arrow marks a step the failed runs of the
            # window never reached — the place where runs stop is the answer of this block.
            {'type': 'stagepipe', 'id': 'steps_pipe', 'title': 'The integrate steps',
             'items': 'steps', 'durs': True,
             'order': ['worktree', 'pick', 'precheck', 'test', 'lint', 'dependent', 'counters',
                       'checks', 'smoke', 'identity', 'land', 'bump', 'gc'],
             'note': 'ok · failed per step, ordered as the code runs them; a skipped step '
                     'measured nothing and stays out of p50'},
            {'type': 'bar', 'id': 'reasons_bars', 'title': 'Why runs failed', 'items': 'reasons',
             'slot': 0, 'top': 8, 'sort': 'desc',
             'note': 'the machine reason codes of the failing step rows — the error tails sit '
                     'in the console below'},
            {'type': 'timeseries', 'id': 'speed_day', 'title': 'Run seconds per day · p95',
             'info': 'one line per repo, the goal line across the chart',
             'stat_lines': ['p95'], 'dur_from': 'repos', 'top': 6,
             'refs': [{'goal': 'deploy_p95', 'label': 'goal p95'}]},
            {'type': 'table', 'id': 'repos_table', 'title': 'Repos', 'items': 'repos',
             'info': 'integrate runs of the window · spark is runs per day',
             'columns': [{'label': 'Repo', 'key': 'key', 'status': True},
                         {'label': 'Runs', 'key': 0, 'delta': True},
                         {'label': 'OK', 'key': 1, 'per': 0, 'format': 'pct', 'better': 'up'},
                         {'label': 'Failed', 'key': 2, 'delta': True, 'better': 'down'},
                         {'label': 'p95 sec', 'stat': 'p95', 'format': 'sec'},
                         {'label': 'Runs per day', 'spark': 0}]},
            {'type': 'table', 'id': 'branches_table', 'title': 'Branches', 'items': 'branches',
             'info': 'distinct branch names the runs named · OK counts the runs of that branch '
                     'that landed',
             'columns': [{'label': 'Branch', 'key': 'key'}, {'label': 'Runs', 'key': 0},
                         {'label': 'OK', 'key': 1}, {'label': 'Failed', 'key': 2}]},
            {'type': 'console', 'id': 'faillog', 'title': 'Failing steps · reason + error tail',
             'items': 'faillog', 'top': 8, 'newest': True},
            {'type': 'list', 'id': 'deploy_goals', 'title': 'Current thresholds & honesty',
             'lines': [
                f"Run time: goal p95 ≤ {goals['deploy_p95']['good']} s, red over "
                f"{goals['deploy_p95']['bad']} s; landed rate: goal ≥ "
                f"{goals['land_ok']['good']} %, red under {goals['land_ok']['bad']} %",
                'A run is the step rows of one deploy_integrate call (the run id the journal '
                'carries since the data fix of 20.12); it is OK when no step failed; skipped '
                'steps are counted but carry no duration',
                'Land steps count the OK rows of the land step — a batch run can land more than '
                'one head, so land steps can exceed runs; Landed branches counts the distinct '
                'branch names carried by OK runs (the Branches table). Whether a landed commit '
                'was later pushed is not journaled, so the page never claims it; a repo whose '
                'runs never land reads on the stuck flag — a dry/probe profile is a legitimate '
                'reason',
                'Canonical landing runs through deploy_integrate only; the retired dsh-board '
                'land route left no journal, so it is simply not counted anywhere']},
        ]},

    ]
    titles = {section.get('id'): section.get('title') or section.get('id')
              for section in sections}
    for section in sections:
        section.setdefault('containers', _tool_stats_default_containers(section))
        for widget in section.get('widgets') or []:
            if widget.get('type') != 'flags':
                continue
            for rule in widget.get('rules') or []:
                page = rule.get('page')
                if page and not rule.get('page_label'):
                    title = titles.get(page)
                    if title:
                        rule['page_label'] = title
    return sections


# cwd → project resolution cache: many records share a cwd; git is asked once per folder.
def _tool_stats_origin_resolver(modules: set):
    """A run-name classifier: 'layer' | 'project' | 'extension' — built once per model.

    Search: tool origin layer project extension, classify run origin, extension tool namespaces.

    Layer: the base inventory modules (and the `clacoto.` prefix). Extension: the module
    addresses of the discovered extension tool roots — the one resolver the search uses
    (`tool_find_roots_extension_rows`: the `clacoto.extensions` entry points ∪ the installed
    plugins' sidecar roots, the plugin mode the hourly refresh runs in).
    A historical prefix is peeled segment by segment: `claude_.session.X` graduated into the
    session plugin whose root declares the `session` namespace, so `session.X` matches there.
    The journal key of a layer tool carries NO `clacoto.` prefix (`tool_usage_name_key` strips
    it) while the inventory folds the src layout WITH it — the two spaces are folded to one
    (data bug 2): a bare `jira_.jira_api` answers as a layer module, not as a project tool.
    A dotless console name (`dsh-board`) matches a command the extension DECLARES at the
    extension point (`console_scripts`, `clacoto_extensions_cli_names` — the plugin's entry
    often lives outside every venv and registry bin listing, the stats gap of 20.12), or an
    executable shim in an installed extension plugin's `bin/` (or the base checkout's `bin/`).
    Everything else is a project tool. The
    base names no extension: the namespaces come from the discovered registrations only.
    Failure-soft: a discovery problem degrades to the layer/project split.
    """
    layer_modules = set()
    for one in modules:
        layer_modules.add(one)
        if one.startswith(TOOL_USAGE_LAYER_PREFIX):
            layer_modules.add(one[len(TOOL_USAGE_LAYER_PREFIX):])
    ext_modules, ext_bins, base_bins = set(), set(), set()
    ext_cli = set()
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions_cli_names  # noqa: PLC0415
        ext_cli = {name for name, _plugin in clacoto_extensions_cli_names()}
    except Exception:  # noqa: BLE001 — declared names are a label too; the old rules stand
        pass
    try:
        from clacoto.clacoto.clacoto_stats_sections import _plugin_sidecars  # noqa: PLC0415
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows  # noqa: PLC0415
        roots = [str(r) for r, _name in tool_find_roots_extension_rows()]
        for root in dict.fromkeys(roots):
            for row in tool_catalog(root) or []:
                if row.get('where'):
                    ext_modules.add(tool_catalog_module_name(str(row['where'])))
        for _name, install, _data in _plugin_sidecars():
            bin_dir = os.path.join(install, 'bin')
            if os.path.isdir(bin_dir):
                ext_bins.update(os.listdir(bin_dir))
    except Exception:  # noqa: BLE001 — origin is a label; discovery trouble must not drop the report
        pass
    try:
        from clacoto_tools.config_.config_root import config_root_layer_checkout  # noqa: PLC0415
        checkout = config_root_layer_checkout(__file__)
        bin_dir = checkout / 'bin' if checkout else None
        if bin_dir is not None and bin_dir.is_dir():
            base_bins.update(os.listdir(str(bin_dir)))
    except Exception:  # noqa: BLE001 — a wheel has no checkout bin; the split still works
        pass

    def classify(raw: str, key: str) -> str:
        if raw.startswith(TOOL_USAGE_LAYER_PREFIX):
            return 'layer'
        parts = key.split('.')
        for i in range(len(parts)):
            cand = '.'.join(parts[i:])
            if cand in layer_modules:
                return 'layer'
            if cand in ext_modules:
                return 'extension'
        if '.' not in key:
            if key in ext_cli or key in ext_bins:
                return 'extension'
            if key in base_bins:
                return 'layer'
        return 'project'

    return classify


def _tool_stats_mark_bench(event: dict) -> None:
    """Data bug 6: the bench burst of 6–7 Dec, labelled synthetic after the fact.

    Search: mark legacy bench searches synthetic, bench burst excluded, probe bench origin label.

    `tool_find_bench` wraps its runs in `tool_usage_synthetic_scope` since 15.12 — the 6–7 Dec
    burst was written before that and stands in the journal unmarked: 1,175 repeats of the bench
    queries under the machinery's own module label, with no cwd and no session to attribute.
    Mark such a record `synthetic` with the `bench` origin label — the live filter then drops it
    exactly as it drops every other probe, and the Search page's previous window reads the real
    401, not 1,576. A record WITH a cwd or a session is a person's search whatever its label
    claims: intent is never guessed from the text, only from the writer's own signature.
    """
    if event.get('kind') != 'find' or event.get('synthetic') or event.get('origin'):
        return
    if event.get('cwd') or event.get('session'):
        return
    tail = str(event.get('project') or '').strip().rsplit('.', 1)[-1]
    if tail and any(tail == stem or tail.startswith(stem + '_')
                    for stem in TOOL_STATS_MACHINERY_STEMS):
        event['synthetic'] = True
        event['origin'] = 'bench'


def _tool_stats_is_gate(key: str) -> bool:
    """Data bug 5: a core gate is hook machinery, not a tool.

    Search: gate not a tool, core gates separated, hook machinery module shape.

    The shape names it, no module list is hard-coded: the run address runs THROUGH a `gate`
    package — `claude_dsh.gate.…`, `claude_hook.gate.…`, `claude_.hook.gate.…` are the verdict
    processes of the hook chain, launched on the event path, never picked by a person. They ride
    the Tools page as the separate 'Core gates' group, out of the tool counts and rates.
    """
    parts = str(key or '').split('.')
    return len(parts) > 1 and 'gate' in parts[:-1]


def _tool_stats_exit_contracts(catalog: list, root: str = '') -> dict:
    """`{normalized module key: set(declared crash codes)}` from the catalogs that apply.

    Search: tool exit contract crash codes, declared crash codes for stats, non-zero exits.

    The contract is the one `tool_catalog_exit_contract` parser reads from a module docstring;
    this helper only maps a record's `where` to the same run key the usage journal uses. The
    layer's own records come from the model's `catalog`; a project's tools are read from its
    `.clacoto/tools` floor (and legacy roots) with the shared catalog scan, so a project tool
    with a `Crash codes:` line is understood without naming the project in the base. Missing or
    unreadable contracts are silent: the core default (70 / a signal) still applies.
    """
    contracts: dict = {}

    def _add(rows) -> None:
        for row in rows or []:
            contract = row.get('exit') if isinstance(row, dict) else None
            crash = set((contract or {}).get('crash') or ()) if isinstance(contract, dict) else set()
            where = str((row or {}).get('where') or '') if isinstance(row, dict) else ''
            if not crash or not where:
                continue
            key = tool_usage_name_key(tool_catalog_module_name(where))
            if key:
                contracts.setdefault(key, set()).update(crash)

    _add(catalog)
    try:
        from clacoto.project.project import clacoto_tool_dirs  # noqa: PLC0415 — project layout helper
        from clacoto.tool_.tool_find_roots import tool_find_roots_scan  # noqa: PLC0415
        for base in clacoto_tool_dirs(root or None):
            _add(tool_find_roots_scan(base))
    except Exception:  # noqa: BLE001 — a project without a floor keeps the default contract
        pass
    return contracts


def _tool_stats_roster_files(catalog: list) -> list:
    """(key, absolute file, origin) for every tool the floors know — the roster git trims (bug 3).

    Search: tool roster files from catalogs, born changed never-run tools list.

    The layer's catalog (the one this model was given) answers as 'layer'; the installed
    extensions' floors — the same discovery the origin resolver uses — answer as 'extension'.
    A record folds to the SAME key space the journal writes (`clacoto.` stripped); `*_test.py`,
    package inits and core gates are not roster tools. Failure-soft: a floor whose catalog will
    not answer contributes no rows; the roster shrinks to what is known, the report never breaks.
    """
    out, seen = [], set()

    def _rows(base: str, side: str, rows: list) -> None:
        for one in rows or []:
            if one.get('kind') != 'func':
                continue
            where = str(one.get('where') or '')
            if not where.endswith('.py') or where.endswith('_test.py'):
                continue
            key = tool_usage_name_key(tool_catalog_module_name(where))
            if not key or '.' not in key or key in seen or _tool_stats_is_gate(key):
                continue
            seen.add(key)
            out.append((key, os.path.join(base, where), side))

    _rows(str(TOOL_CATALOG_ROOT), 'layer', catalog)
    try:
        from clacoto.tool_.tool_find_roots import tool_find_roots_extension_rows  # noqa: PLC0415
        for ext_root, _name in tool_find_roots_extension_rows():
            try:
                _rows(str(ext_root), 'extension', tool_catalog(ext_root))
            except Exception:  # noqa: BLE001 — a broken floor adds no rows
                pass
    except Exception:  # noqa: BLE001 — no discovery means no extension floors
        pass
    return out


def _tool_stats_session_aliases(events: list, recipes: list, journal: list, root: str = '') -> dict:
    """A learned session→project map: the first record of a session whose cwd resolves to a real project.

    Search: learned project alias, legacy label to project, session resolved cwd alias.

    Old records carry a label but no cwd ('old-label'); when another record of the SAME session resolved
    to a project ('acme-service-ai'), the label is an alias of that project. The alias is learned
    from the session's own resolved records — no project name is hard-coded in the layer. A session
    with no resolved cwd is absent (its records keep their label). Synthetic temp cwds teach nothing.
    """
    out: dict = {}
    for rec in events + recipes + journal:
        session = str(rec.get('session') or '')
        cwd = str(rec.get('cwd') or '')
        if not session or not cwd or session in out:
            continue
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj:                       # a real project answer (not None/synthetic, not empty)
            out[session] = proj
    return out


def _tool_stats_real_projects(events: list, recipes: list, journal: list, root: str,
                              aliases: dict | None, short: str = '') -> set:
    """The set of project names that a cwd or a session alias actually resolves to in this window.

    Search: real project names set, decide a bare search label is machinery noise.

    A search label that is none of these (and resolves through neither a cwd nor the session alias)
    is the search machinery's own bench/probe label or an unattributable legacy label — noise. The
    collection root's own project always counts as real.
    """
    real = set((aliases or {}).values())
    for rec in (*events, *recipes, *journal):
        cwd = str(rec.get('cwd') or '')
        if cwd:
            proj = _tool_stats_project_for_cwd(cwd, root)
            if proj:
                real.add(proj)
    if root:
        real.add(os.path.basename(root.rstrip(os.sep)))
    if short:
        real.add(short)
    return real


def _tool_stats_find_noise(event: dict, recipes_path: str, root: str,
                           aliases: dict | None, real_projects: set) -> bool:
    """Whether a find is synthetic noise: a synthetic temp cwd, or a bare label that is no real project.

    Search: drop synthetic search rows, bench probe find noise, legacy label resolves to nothing.

    A find whose cwd (its own or the session map's) resolves to a real project, or whose session
    alias resolves, is kept. Only the bare-label fallback — no cwd answer, no alias — is dropped
    when the label is not a real project name (the machinery labels 'tool_find'/'tool_find_steps',
    or a legacy label that resolves to nothing). No project name is hard-coded.
    """
    cwd = str(event.get('cwd') or '')
    if not cwd:
        cwd = _tool_stats_session_cwds(event, recipes_path).get(str(event.get('session') or ''), '')
    if cwd:
        proj = _tool_stats_project_for_cwd(cwd, root)
        if proj is None:
            return True                # a synthetic temp cwd
        if proj:
            return False               # resolved to a real project
    if (aliases or {}).get(str(event.get('session') or '')):
        return False                   # the learned session alias resolves it
    return _tool_stats_bucket_for_label(str(event.get('project') or ''), root) not in real_projects


def _tool_stats_flags_of(source) -> tuple:
    """One show record's memory/cache flags, validated: `(cache, memory)`, '' for absent or junk.

    Search memory M3/M4: the record-level fields carry what the chain's steps aggregated. Only a
    record that carries a valid value enters that metric's denominator — the honest line starts
    where the field starts. This is the one owner of the validation, shared by the recipes pass
    and the journal pass of the merged show stream.

    Args:
        source: the record dict (the legacy record or a journal `find.show` payload).

    Returns:
        tuple: `(cache, memory)` — each the valid flag value or ''.
    """
    cache = str(source.get('cache') or '')
    memory = str(source.get('memory') or '')
    return (cache if cache in ('hit', 'miss') else '',
            memory if memory in ('trusted', 'similar', 'draft', 'none') else '')


def _tool_stats_bucket_flags(bucket: dict, cache: str, memory: str) -> None:
    """Add one show's validated flags (`_tool_stats_flags_of`) to its day×project bucket.

    The four numbers behind the Search memory tiles: cache_total/cache_hits and
    memory_total/memory_trusted/memory_similar.
    """
    if cache:
        bucket['cache_total'] = bucket.get('cache_total', 0) + 1
        bucket['cache_hits'] = bucket.get('cache_hits', 0) + (1 if cache == 'hit' else 0)
    if memory:
        bucket['memory_total'] = bucket.get('memory_total', 0) + 1
        bucket['memory_trusted'] = bucket.get('memory_trusted', 0) + (1 if memory == 'trusted' else 0)
        # Search memory M4: a wording variant that reached a trusted record counts apart —
        # the exact and the similar rates answer different questions and must not mix.
        bucket['memory_similar'] = bucket.get('memory_similar', 0) + (1 if memory == 'similar' else 0)
        # Model 30 (the Search redesign tile): the ONE numerator "did memory answer at all" —
        # exact and similar together; the split stays for the pipeline rows above it.
        bucket['memory_answered'] = (bucket.get('memory_answered', 0)
                                     + (1 if memory in ('trusted', 'similar') else 0))


def _tool_stats_buckets(events: list, recipes: list, miss_rows: list, data: dict, items: dict,
                        modules: set, recipes_path: str, show_queries: bool = False,
                        root: str = '', origin=None, aliases: dict | None = None,
                        outcome_map: dict | None = None, journal_flag_keys: set | None = None,
                        bucket_key=None, exit_crash_codes: dict | None = None) -> None:
    """Fill the per-day×project buckets and the static item metadata of every section in one pass.

    All metrics are additive per day (sums, counts, session-id lists, per-item tuples, per-tool
    duration lists) so the HTML can aggregate any interval client-side. `followed` is decided here
    at collect time (a run of any offered hit within TOOL_USAGE_WINDOW_MIN after the search) and
    bucketed by the search day. With `show_queries` False, query/step/recipe texts are reduced to
    top words (length >= 4) and their group keys anonymized, so the embedded page carries no full
    query text.

    Projects are attributed by the resolved cwd (the git main repo, `_tool_stats_project_for_cwd`);
    a synthetic temp cwd drops the record. `origin` classifies a run as layer/project/extension;
    only measured run durations (sec > 0) enter the per-tool duration lists — an unmeasured run
    stored as 0 must not drag the medians to zero.

    `journal_flag_keys` are the `(t, session, query)` keys of the flag-carrying `find.show` events
    the journal pass still sees (the unified journal rotates; the legacy show file does not). The
    memory/cache flags ride the merged show stream (model 18): this pass buckets a record's flags
    only when its key is NOT among them — every live show enters the memory/cache denominators
    exactly once, whatever half of the stream its trail survived in.

    `bucket_key` — an optional epoch→key callable overriding the day bucket; the rolling-24 h
    pass of `tool_stats_model` runs this SAME function over the recent rows with
    `tool_stats_base_hour_key`, so hourly buckets are the same shape as day buckets, never a copy.
    """
    classify = origin if origin is not None else (lambda raw, key: 'layer')
    journal_flag_keys = journal_flag_keys or set()
    _key = bucket_key or tool_stats_base_day_key
    # Model 30 (the Search redesign §5): the intent id of a query — the SAME id the outcome memory
    # keys its records by — rides into the searchlog/misses item meta so the renderer merges the
    # wordings of one need into one row without knowing the memory's normalizer of its own.
    def _intent_of(query: str) -> str:
        try:
            from clacoto.tool_.outcome.outcome import outcome_intent_id  # noqa: PLC0415 — lazy: outcome imports the catalog
            return str(outcome_intent_id(query or '') or '')
        except Exception:  # noqa: BLE001 — provenance is context; a row without an intent still renders
            return ''
    # recipe impressions first: the per-recipe run attribution below reads their item metadata
    # Search-card impressions (the find show journal — search cards shown to the agent; the file name
    # is historical). These belong to the Search section as "Search cards shown", NOT to Recipes:
    # a recipe in Clacoto is a saved chain of 2+ steps, read from the project outcome stores by the
    # collector (with the migrate-read of the old .recipe stores).
    for rec in recipes:
        t = float(rec.get('t') or 0)
        day = _key(t)
        cwd = str(rec.get('cwd') or '')
        proj = _tool_stats_event_project(rec, recipes_path, root, aliases)
        if proj is None:
            continue                     # a synthetic temp folder: not a project's work
        ov = _tool_stats_slot(data['overview'], day, proj)
        ov['recipes_shown'] = ov.get('recipes_shown', 0) + 1
        sb = _tool_stats_slot(data['search'], day, proj)
        sb['shown'] = sb.get('shown', 0) + 1
        # Search memory flags from the merged show stream (recon fix 2, model 18): a show whose
        # flagged trail still stands in the unified journal is bucketed by the journal pass —
        # this half takes the shows the rotation already dropped (or delivered truncated): the
        # never-rotated legacy file is why the memory/cache denominators no longer stop at the
        # rotation horizon. The record-level fields are the chain's aggregate; a record without
        # steps carries no measured flags here — the same gate the journal pass applies.
        if rec.get('steps') and (t, str(rec.get('session') or ''),
                                 str(rec.get('query') or '')) not in journal_flag_keys:
            _tool_stats_bucket_flags(sb, *_tool_stats_flags_of(rec))
    runs_at = sorted((float(e.get('t') or 0), tool_usage_name_key(str(e.get('name') or '')))
                     for e in events if e.get('kind') == 'run')
    run_times = [t for t, _n in runs_at]
    for event in events:
        t = float(event.get('t') or 0)
        day = _key(t)
        kind = str(event.get('kind') or '')
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            continue                     # a synthetic temp cwd: not a project's work
        ov = _tool_stats_slot(data['overview'], day, proj)
        session = str(event.get('session') or '')
        if session:
            ov.setdefault('sessions', []).append(session)
        if kind == 'run':
            raw = str(event.get('name') or '')
            key = tool_usage_name_key(raw)
            if not key:
                continue
            rc = event.get('rc', 0) or 0
            # Item 9 (model 34): failure is a crash, not every non-zero exit. The module's
            # docstring contract names its extra crash codes; 70 and signals stay the default.
            # Every other non-zero code is a working answer and rides `nonzero_exits` apart.
            fail = 1 if tool_usage_is_crash(rc, (exit_crash_codes or {}).get(key, ())) else 0
            nonzero = 1 if rc else 0
            sec = float(event.get('sec') or 0)
            gate_machinery = _tool_stats_is_gate(key)
            # Item 10: gate origins come from the core gate machinery, not from an address the
            # catalog never knew (`claude_.hook.gate.…`, `claude_dsh.gate.…` are all core gates).
            side = 'layer' if gate_machinery else classify(raw, key)
            if gate_machinery:
                # Data bug 5: a core gate is hook machinery, not a tool — it runs apart, in its
                # own item map and day metrics, out of the tool counts, rates and the roster.
                gmeta = items['tools'].setdefault('gates', {})
                grow = gmeta.get(key)
                if grow is None:
                    gmeta[key] = {'origin': side, 'run_first': t}
                else:
                    if t < grow.get('run_first', t):
                        grow['run_first'] = t
                    grow['origin'] = side      # the current floor, like every other origin here
                gtb = _tool_stats_slot(data['tools'], day, proj)
                gtb['gate_runs'] = gtb.get('gate_runs', 0) + 1
                gtb['gate_failures'] = gtb.get('gate_failures', 0) + fail
                gtb['gate_nonzero_exits'] = gtb.get('gate_nonzero_exits', 0) + nonzero
                gk = gtb.setdefault('gates', {}).setdefault(key, [0, 0, 0])
                gk[0] += 1
                gk[1] += fail
                gk[2] += nonzero
                continue
            store = items['tools'].setdefault('tools', {})
            first = store.get(key)
            if first is None:
                meta = {'origin': side, 'run_first': t}   # the fallback birth: the first run seen
                label = _tool_stats_tool_label(key)
                if label != key:
                    meta['short'] = label
                store[key] = meta
                first = meta
            elif t < first.get('run_first', t):
                first['run_first'] = t
            # Data bug 2: the origin is re-derived on every build from where the tool file
            # stands NOW (the catalog roots of this collection), not frozen by the first run
            # the journal happened to see: a tool that graduated to the layer or a plugin
            # reads Universal/Extension today, not Project as at its first event.
            first['origin'] = side
            tb = _tool_stats_slot(data['tools'], day, proj)
            for bucket in (ov, tb):
                bucket['runs'] = bucket.get('runs', 0) + 1
                bucket['failures'] = bucket.get('failures', 0) + fail
                bucket['nonzero_exits'] = bucket.get('nonzero_exits', 0) + nonzero
                metric = {'layer': 'layer_runs', 'extension': 'extension_runs'}.get(side, 'project_runs')
                bucket[metric] = bucket.get(metric, 0) + 1
            row = tb.setdefault('tools', {}).setdefault(key, [0, 0, 0])
            row[0] += 1
            row[1] += fail
            row[2] += nonzero
            if sec > 0:                  # unmeasured runs (stored 0) stay out of the quantiles
                tb['measured_runs'] = tb.get('measured_runs', 0) + 1
                tb.setdefault('tool_durs', {}).setdefault(key, []).append(round(sec, 2))
        elif kind == 'find':
            hits = {tool_usage_name_key(str(h)) for h in event.get('hits') or []}
            verdict, confidence = _tool_stats_search_confidence(event)
            zero = not hits or verdict == 'none'
            followed = False
            if hits:
                i = bisect.bisect_left(run_times, t)
                while i < len(runs_at) and runs_at[i][0] <= t + TOOL_USAGE_WINDOW_MIN * 60:
                    if runs_at[i][1] in hits:
                        followed = True
                        break
                    i += 1
            ov['searches'] = ov.get('searches', 0) + 1
            ov['searches_zero'] = ov.get('searches_zero', 0) + (1 if zero else 0)
            ov['searches_hits'] = ov.get('searches_hits', 0) + (0 if zero else 1)
            ov['searches_weak'] = ov.get('searches_weak', 0) + (1 if verdict == 'weak' else 0)
            ov['searches_followed'] = ov.get('searches_followed', 0) + (1 if followed else 0)
            sb = _tool_stats_slot(data['search'], day, proj)
            sb['finds'] = sb.get('finds', 0) + 1
            sb['hits'] = sb.get('hits', 0) + (0 if zero else 1)
            sb['zero'] = sb.get('zero', 0) + (1 if zero else 0)
            sb['weak'] = sb.get('weak', 0) + (1 if verdict == 'weak' else 0)
            sb['followed'] = sb.get('followed', 0) + (1 if followed else 0)
            # The console-style search log: one line per query (identical queries collapse client-side
            # with a ×N badge), newest first. The verdict drives the left mark — confident ✓, weak ?,
            # miss. The right column is the outcome: what solved the task next in the session.
            outcome = (outcome_map or {}).get(id(event)) or {'kind': 'nothing', 'found': '', 'used': ''}
            okind = outcome['kind']
            sb['outcome_used'] = sb.get('outcome_used', 0) + (1 if okind == 'used' else 0)
            sb['outcome_other'] = sb.get('outcome_other', 0) + (1 if okind == 'other' else 0)
            sb['outcome_unclear'] = sb.get('outcome_unclear', 0) + (1 if okind == 'unclear' else 0)
            sb['outcome_solved'] = sb.get('outcome_solved', 0) + (1 if okind in TOOL_FIND_OUTCOME_SOLVED else 0)
            sb['outcome_nothing'] = sb.get('outcome_nothing', 0) + (1 if okind == 'nothing' else 0)
            norm_q = _tool_stats_norm(event.get('query'))
            if norm_q:
                qkey = proj + '|' + (norm_q if show_queries else _tool_stats_anon_key(norm_q))
                shown_names = event.get('shown') or []
                hits_list = event.get('hits') or []
                tool = str(shown_names[0] if shown_names else (hits_list[0] if hits_list else ''))
                label = (str(event.get('query') or '')[:120] if show_queries
                         else _tool_stats_top_words(event.get('query')))
                # Item 7 (model 34): a repeated query takes the LATEST occurrence's metadata.
                # The first-write setdefault froze `tool`, `verdict`, `intent` and project at
                # the first sight, so a later occurrence whose top hit or verdict changed kept
                # the stale left mark. The row's counts still sum every occurrence; the offered
                # tool stays distinct from the outcome's used tool.
                log_meta = items['search'].setdefault('searchlog', {})
                meta = log_meta.get(qkey)
                if meta is None:
                    meta = log_meta[qkey] = {}
                meta.pop('used_tool', None)
                meta.pop('other_tool', None)
                meta.pop('unclear_tool', None)
                meta.update({'query': label, 'tool': tool,
                             'intent': _intent_of(event.get('query')),
                             'verdict': verdict, 'confidence': confidence,
                             'project': proj, '_t': t})
                if okind == 'used':
                    meta['used_tool'] = outcome['used']
                elif okind == 'other':
                    meta['other_tool'] = outcome['used']
                elif okind == 'unclear':
                    meta['unclear_tool'] = outcome['used']
                row = sb.setdefault('searchlog', {}).setdefault(
                    qkey, [0] * TOOL_STATS_SEARCHLOG_ROW_LEN)
                row[0] += 1
                row[1 + TOOL_FIND_OUTCOME_KINDS.index(okind)] += 1
                row[-1] = max(row[-1], t)
                # An inferred ranking miss: the query found X but a different tool Y ran soon and in
                # the same namespace. One row per (query, found, used); 'unclear' runs are NOT misses.
                if okind == 'other':
                    found = outcome['found'] or tool
                    used = outcome['used']
                    rkey = qkey + '|' + found + '|' + used
                    # The miss keeps its day(s): `day` is the first occurrence, `last_day`
                    # the newest — a ranking row without a day cannot be dated at all.
                    meta = items['search'].setdefault('ranking', {}).setdefault(
                        rkey, {'query': label, 'found': found, 'used': used, 'project': proj,
                               'day': tool_stats_base_day_key(t), 'last_day': ''})
                    day_key = tool_stats_base_day_key(t)
                    if day_key > str(meta.get('last_day') or ''):
                        meta['last_day'] = day_key
                    sb['ranking_misses'] = sb.get('ranking_misses', 0) + 1
                    rrow = sb.setdefault('ranking', {}).setdefault(rkey, [0])
                    rrow[0] += 1
        elif kind == 'recipe':
            ov['recipes_run'] = ov.get('recipes_run', 0) + 1
    miss_seen = set()
    for rec in sorted(miss_rows, key=lambda r: float(r.get('t') or 0)):
        t = float(rec.get('t') or 0)
        day = _key(t)
        cwd = str(rec.get('cwd') or '')
        proj = _tool_stats_event_project(rec, recipes_path, root, aliases)
        if proj is None:
            continue
        ov = _tool_stats_slot(data['overview'], day, proj)
        ov['miss_events'] = ov.get('miss_events', 0) + 1
        sb = _tool_stats_slot(data['search'], day, proj)
        sb['miss_events'] = sb.get('miss_events', 0) + 1
        norm = _tool_stats_norm(rec.get('step'))
        key = proj + '|' + (norm if show_queries else _tool_stats_anon_key(norm))
        if key not in miss_seen:
            miss_seen.add(key)
            sb['miss_new'] = sb.get('miss_new', 0) + 1
        label = (str(rec.get('step') or '')[:120] if show_queries
                 else _tool_stats_top_words(rec.get('step')))
        miss_meta = items['search'].setdefault('misses', {}).get(key)
        if miss_meta is None:
            items['search']['misses'][key] = {'step': label, 'project': proj}
        else:
            miss_meta['step'] = label       # latest wording of the same need
        row = sb.setdefault('misses', {}).setdefault(key, [0])
        row[0] += 1
        # A miss-registry request is a pale-pink "nothing found" line in the console search log;
        # no tool ran for it, so its outcome is 'nothing' (the right column shows —). It shares
        # the latest-occurrence rule with a find line: only a newer miss occurrence overwrites
        # the query's metadata, an older one never clobbers a later find.
        if norm:
            log_meta = items['search'].setdefault('searchlog', {})
            meta = log_meta.get(key)
            if meta is None or t >= float(meta.get('_t') or 0):
                if meta is None:
                    meta = log_meta[key] = {}
                meta.clear()
                meta.update({'query': label, 'tool': '', 'verdict': 'none',
                             'confidence': None, 'project': proj, '_t': t})
            srow = sb.setdefault('searchlog', {}).setdefault(
                key, [0] * TOOL_STATS_SEARCHLOG_ROW_LEN)
            srow[0] += 1
            srow[1 + TOOL_FIND_OUTCOME_KINDS.index('nothing')] += 1
            srow[-1] = max(srow[-1], t)
    for day in data['overview'].values():  # session ids: unique per day×project, the union is the client's
        for bucket in day.values():
            if 'sessions' in bucket:
                bucket['sessions'] = sorted(set(bucket['sessions']))


def _tool_stats_journal_buckets(journal: list, data: dict, items: dict, recipes_path: str,
                                root: str = '', aliases: dict | None = None,
                                recipe_show_keys: set | None = None,
                                bucket_key=None) -> None:
    """Fill the hooks & gates and deploy/integrate sections from the unified event journal.

    Search: bucket hook timings and gate decisions per day, gate effectiveness funnel,
    deploy integrate runs per repo, land count

    `hook.timing` gives fires per event and per check, the p50/p95 duration lists, budget overruns
    and record-cap cuts; `gate.decision` gives the verdicts, the valves and the effectiveness funnel
    (a deny → a `find.show` search in the same session within 10 min → the same action passes) —
    the funnel counts `searched`/`converted` and the per-gate `followed` on the gate's own row:
    each gate declares what it ASKS (`clacoto_hook.CLACOTO_HOOK_CHECKS`, 'asks'/'follow'), and a
    deny counts followed when within the window the session answered THAT ask (searched, ran the
    tool the gate redirects to, or passed the retried action);
    `gate.stray_file` gives the stray facts; `deploy.integrate` groups into runs per repo (consecutive
    steps within the gap) with per-step pass/fail and the land count. Funnel metrics bucket by the
    deny's day; deploy runs by the run's first step day, steps by their own day. A journal event
    from a synthetic temp cwd stays under `TOOL_STATS_OTHER_BUCKET` (real machine work, no project
    folder); a
    skipped step carries no measured duration.

    `recipe_show_keys` are the `(t, session, query)` find.show keys the recipes pass already counted
    for "shown" (the dual-write lands the same search in both sources): the journal pass adds the
    verdict/confident/memory/cache metrics for every live show but does not count `shown` twice.

    `bucket_key` — the rolling-24 h pass buckets the same facts by hour (a deploy run rides on
    its first step's hour); the funnel links a deny to the show/allow events by TIME, so the
    window logic is bucket-family agnostic.
    """
    _key = bucket_key or tool_stats_base_day_key
    recipe_show_keys = recipe_show_keys or set()
    try:
        from clacoto.clacoto.clacoto_hook import CLACOTO_HOOK_CHECKS  # noqa: PLC0415
    except Exception:  # noqa: BLE001 — the gate declarations are context; the page stands without them
        CLACOTO_HOOK_CHECKS = {}
    hooks, deploy = data['hooks'], data['deploy']
    hitems, ditems = items['hooks'], items['deploy']
    timings = [e for e in journal if e.get('kind') == 'hook.timing']
    decisions = [e for e in journal if e.get('kind') == 'gate.decision']
    stray = [e for e in journal if e.get('kind') == 'gate.stray_file']
    integrates = [e for e in journal if e.get('kind') == 'deploy.integrate']
    shows = [e for e in journal if e.get('kind') == 'find.show']
    runs = [e for e in journal if e.get('kind') == 'tool.run']

    # Model 30 (the Search redesign §6): the memory lifecycle counted per day×project from the
    # journal the memory writer already feeds (`memory.draft` / `memory.trusted` / `memory.demoted`).
    # The Learning stage and the events chart read these; a draft whose event names no project
    # (the /tmp card-retro shape, bug 8) counts under `mem_nop` too — the flag line "N of M drafts
    # have no project" must come from the store, not a guess.
    for event in journal:
        mkind = str(event.get('kind') or '')
        if not mkind.startswith('memory.'):
            continue
        mt = float(event.get('t') or 0)
        mproj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if mproj is None:
            mproj = TOOL_STATS_OTHER_BUCKET
        mbucket = _tool_stats_slot(data['search'], _key(mt), mproj)
        if mkind == 'memory.draft':
            mbucket['mem_draft'] = mbucket.get('mem_draft', 0) + 1
            if mproj == TOOL_STATS_OTHER_BUCKET or not str(event.get('project') or ''):
                mbucket['mem_nop'] = mbucket.get('mem_nop', 0) + 1
        elif mkind == 'memory.trusted':
            mbucket['mem_trusted_new'] = mbucket.get('mem_trusted_new', 0) + 1
        elif mkind == 'memory.demoted':
            mbucket['mem_demoted'] = mbucket.get('mem_demoted', 0) + 1

    # The agent's choice outcomes (model 35/39): a shown weak/ambiguous search ends either in a
    # listed tool being run (`chosen:<tool>`), no fit (`none_fit`), or a later run inside the
    # bounded link window (`used_after_pick`, overriding an earlier none_fit). The public outcome
    # model gives one effective row per search id; count it once per day×project and keep the
    # per-search rows (with the optional rank fields) in the Search page's `choices` item map.
    try:
        from clacoto.tool_.tool_find_choices import tool_find_choices_journal_outcomes
        choice_outcomes = tool_find_choices_journal_outcomes(journal)
    except Exception:                                      # noqa: BLE001 — stats stands without the reader
        choice_outcomes = {}
    for search_id, row in choice_outcomes.items():
        ct = float(row.get('t') or 0)
        cproj = _tool_stats_event_project(row, recipes_path, root, aliases)
        if cproj is None:
            cproj = TOOL_STATS_OTHER_BUCKET
        outcome = str(row.get('outcome') or '')
        cbucket = _tool_stats_slot(data['search'], _key(ct), cproj)
        if outcome.startswith('chosen:'):
            cbucket['chosen'] = cbucket.get('chosen', 0) + 1
        elif outcome == 'none_fit':
            cbucket['none_fit'] = cbucket.get('none_fit', 0) + 1
        elif outcome == 'used_after_pick':
            cbucket['used_after_pick'] = cbucket.get('used_after_pick', 0) + 1
        else:
            continue
        cbucket['choice_total'] = cbucket.get('choice_total', 0) + 1
        if outcome.startswith('chosen:') or outcome == 'used_after_pick':
            if row.get('picked_from_list'):
                cbucket['choice_picked'] = cbucket.get('choice_picked', 0) + 1
            if int(row.get('rank') or 0) > 0:
                cbucket['choice_ranked'] = cbucket.get('choice_ranked', 0) + 1
            if row.get('rank_1'):
                cbucket['choice_rank1'] = cbucket.get('choice_rank1', 0) + 1
        if search_id:
            items['search'].setdefault('choices', {})[search_id] = {
                'query': str(row.get('query') or '')[:120], 'project': cproj,
                'outcome': outcome, 'tool': str(row.get('tool') or ''),
                'name': str(row.get('name') or ''), 'run': str(row.get('run') or ''),
                't': ct, 'rank': int(row.get('rank') or 0),
                'picked_from_list': bool(row.get('picked_from_list')),
                'rank_1': bool(row.get('rank_1')),
                'run_name': str(row.get('run_name') or ''),
                'run_t': row.get('run_t'), 'via': str(row.get('via') or ''),
                'note': str(row.get('note') or ''),
                'overrides': str(row.get('overrides') or '')}

    for event in timings:
        t = float(event.get('t') or 0)
        day = _key(t)
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            proj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
        payload = event.get('payload') or {}
        bucket = _tool_stats_slot(hooks, day, proj)
        bucket['hook_fires'] = bucket.get('hook_fires', 0) + 1
        total = float(payload.get('total_ms') or 0)
        budget = float(payload.get('budget_ms') or 0)
        bucket['hook_total_ms'] = bucket.get('hook_total_ms', 0.0) + total
        overrun = 1 if budget and total > budget else 0
        bucket['overruns'] = bucket.get('overruns', 0) + overrun
        skipped = payload.get('skipped') or {}
        cuts = sum(1 for why in skipped.values() if 'ceiling' in str(why))
        bucket['cuts'] = bucket.get('cuts', 0) + cuts
        target = str(payload.get('event') or '') or '(unknown)'
        row = bucket.setdefault('events', {}).setdefault(target, [0, 0, 0])
        row[0] += 1
        row[1] += overrun
        row[2] += cuts
        bucket.setdefault('tool_durs', {}).setdefault(target, []).append(round(total, 1))
        emeta = hitems.setdefault('events', {}).setdefault(target, {})
        if budget and budget > (emeta.get('budget_ms') or 0):
            emeta['budget_ms'] = budget      # the budget the event ran under — gauge/flag cap
        for check, ms in (payload.get('timings') or {}).items():
            check = str(check)
            crow = bucket.setdefault('checks', {}).setdefault(check, [0])
            crow[0] += 1
            bucket.setdefault('tool_durs', {}).setdefault(check, []).append(round(float(ms), 1))
            cmeta = hitems.setdefault('checks', {}).setdefault(check, {})
            if not cmeta.get('budget_ms'):
                # The gauge cap for the check: the budget the check is registered with, else the
                # budget of the event it ran under — data, never an invented number.
                cmeta['budget_ms'] = (CLACOTO_HOOK_CHECKS.get(check) or {}).get('budget_ms') or budget

    denies = []  # (t, session, gate, key, proj, day, gate row) — the row feeds the per-gate funnel
    allows_by_session: dict = {}
    for event in decisions:
        t = float(event.get('t') or 0)
        day = _key(t)
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            proj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
        payload = event.get('payload') or {}
        gate = str(payload.get('gate') or '') or '(unknown)'
        verdict = str(payload.get('verdict') or '')
        key = str(payload.get('key') or '')
        valve = str(payload.get('valve_used') or '')
        session = str(event.get('session') or '')
        bucket = _tool_stats_slot(hooks, day, proj)
        # Row: [deny, ask, cancel_once, allow, valve, searched, converted, followed] —
        # the last three ride the funnel below (data bug 7: the funnel was per day×project
        # only, never per gate; owner 20.12: each gate declares what it ASKS, `followed`
        # measures exactly that ask, gate by gate).
        grow = bucket.setdefault('gates', {}).setdefault(gate, [0, 0, 0, 0, 0, 0, 0, 0, 0])
        if gate not in hitems.setdefault('gates', {}):
            spec = CLACOTO_HOOK_CHECKS.get(gate) or {}
            follow_spec = str(spec.get('follow') or '')
            kind = ('search' if follow_spec == 'search' else
                    'retry' if follow_spec == 'retry' else
                    'redirect' if follow_spec else 'undeclared')
            hitems['gates'][gate] = ({'asks': str(spec.get('asks') or ''),
                                      'follow': follow_spec,
                                      'owner': 'clacoto',
                                      'kind': kind,
                                      'budget_ms': spec.get('budget_ms'),
                                      'cancel_once': bool(spec.get('cancel_once'))}
                                     if spec else {'kind': 'plugin'})
        # Item 10 (model 34): `cancel_once` is the gate's one cancel of an episode, not a deny.
        # It has its own metric/row slot and never enters the deny funnel (a cancel is not an
        # ask the agent has to answer with a search or a retry).
        if verdict == 'deny':
            bucket['denies'] = bucket.get('denies', 0) + 1
            grow[0] += 1
            denies.append((t, session, gate, key, proj, day, grow))
        elif verdict == 'cancel_once':
            bucket['cancel_once'] = bucket.get('cancel_once', 0) + 1
            grow[2] += 1
        elif verdict == 'second_try':
            bucket['second_try'] = bucket.get('second_try', 0) + 1
            grow[8] += 1
        elif verdict == 'ask':
            bucket['asks'] = bucket.get('asks', 0) + 1
            grow[1] += 1
        elif verdict == 'allow':
            grow[3] += 1
            if valve:
                bucket['valves'] = bucket.get('valves', 0) + 1
                grow[4] += 1
                vrow = bucket.setdefault('valve_names', {}).setdefault(valve, [0])
                vrow[0] += 1
                hitems.setdefault('valve_names', {}).setdefault(valve, {})
            allows_by_session.setdefault(session, []).append((t, gate, key, valve))

    for event in stray:
        t = float(event.get('t') or 0)
        day = _key(t)
        proj = _tool_stats_event_project(event, recipes_path, root, aliases)
        if proj is None:
            proj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
        payload = event.get('payload') or {}
        bucket = _tool_stats_slot(hooks, day, proj)
        bucket['stray_events'] = bucket.get('stray_events', 0) + 1
        fact = str(payload.get('fact') or '') or '(unknown)'
        frow = bucket.setdefault('stray_facts', {}).setdefault(fact, [0])
        frow[0] += 1
        hitems.setdefault('stray_facts', {}).setdefault(fact, {})

    # The effectiveness funnel: deny → search (find.show) → the same action passes.
    shows_by_session: dict = {}
    for event in shows:
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        hits = set()
        steps = []
        for step in (event.get('payload') or {}).get('steps') or []:
            if not isinstance(step, dict):
                continue
            steps.append(step)
            name = tool_usage_name_key(str(step.get('lexical') or ''))
            if name:
                hits.add(name)
        shows_by_session.setdefault(session, []).append((t, hits))
        # The honest hit rate, bucketed by day×project: a search counts confident only when
        # **every** step's top hit is `confident` (the weakest step is what the person would
        # run blind). This is the number to trust, unlike the "any result" hit rate: a show
        # that merely returned something is not an answer. The rate's denominator is the
        # verdict-carrying shows (`shown_verdict`), not every show — the honest line starts
        # where the verdict field starts, so verdict-less history never drags it toward zero.
        if steps:
            sday = _key(t)
            sproj = _tool_stats_event_project(event, recipes_path, root, aliases)
            if sproj is None:
                sproj = TOOL_STATS_OTHER_BUCKET   # real machine work from a temp cwd — no project folder
            sb = _tool_stats_slot(data['search'], sday, sproj)
            # The recipes pass already counted this show for "shown" when it resolved to a project
            # there (the dual-write lands the same search in both sources); count it here only when
            # the recipes pass did not — a journal-only show, or one the recipes pass dropped as a
            # synthetic temp cwd (kept under the 'Other' bucket). Never count the same show twice.
            skey = (t, session, str((event.get('payload') or {}).get('query') or ''))
            if skey not in recipe_show_keys:
                sb['shown'] = sb.get('shown', 0) + 1
            verdicts = [_tool_stats_search_confidence(step)[0] for step in steps]
            # The honest confident rate covers only searches whose every step carries a verdict
            # (the field rides into the journal since bb5c9e0b, now with the numeric confidence
            # the searchlog exports). A verdict-less search — an old record, or a session still
            # running pre-verdict code — cannot say confident, so it stays out of both the
            # numerator and this denominator; `shown` keeps the full count.
            if all(v in ('confident', 'weak', 'none') for v in verdicts):
                sb['shown_verdict'] = sb.get('shown_verdict', 0) + 1
            if all(v == 'confident' for v in verdicts):
                sb['shown_confident'] = sb.get('shown_confident', 0) + 1
            # Search memory M3: the cache and memory flags ride on the record (a chain aggregates
            # its steps). Only records that carry a flag enter its denominator — the honest line
            # starts where the field starts, exactly like the verdicts above. The recipes pass of
            # the merged stream skips exactly the keys collected in `journal_flag_keys` (model 18).
            pay = event.get('payload') or {}
            _tool_stats_bucket_flags(sb, *_tool_stats_flags_of(pay))
    runs_by_session: dict = {}
    for event in runs:
        session = str(event.get('session') or '')
        t = float(event.get('t') or 0)
        payload = event.get('payload') or {}
        name = tool_usage_name_key(str(payload.get('name') or ''))
        runs_by_session.setdefault(session, []).append((t, name, payload.get('rc', 0) or 0))
    for lst in shows_by_session.values():
        lst.sort(key=lambda row: row[0])
    for lst in runs_by_session.values():
        lst.sort(key=lambda row: row[0])
    for lst in allows_by_session.values():
        lst.sort(key=lambda row: row[0])
    window = TOOL_STATS_GATE_WINDOW_MIN * 60
    for t, session, gate, key, proj, day, grow in denies:
        bucket = _tool_stats_slot(hooks, day, proj)
        search = None
        for st, hits in shows_by_session.get(session, []):
            if st <= t:
                continue
            if st > t + window:
                break
            search = (st, hits)
            break
        if search:
            bucket['searched'] = bucket.get('searched', 0) + 1
            grow[5] += 1
            st, hits = search
            converted = False
            for at, agate, akey, _valve in allows_by_session.get(session, []):
                if at <= st:
                    continue
                if at > st + window:
                    break
                if agate == gate and akey == key:
                    converted = True
                    break
            if not converted and hits:
                for rt, name, rc in runs_by_session.get(session, []):
                    if rt <= st:
                        continue
                    if rt > st + window:
                        break
                    if rc == 0 and name in hits:
                        converted = True
                        break
            if converted:
                bucket['converted'] = bucket.get('converted', 0) + 1
                grow[6] += 1
        # Data bug 7: the deny is followed per GATE, by what that gate asked for. A search gate
        # is answered by the search itself; a redirect gate by a clean run of the tool it names
        # inside the window; a retry gate by the same action passing after the deny. A gate with
        # no declared follow (a plugin gate until its owner declares one) is not measured — the
        # row stays 0 and the item meta says `follow: ''`; the page must read it as silence.
        follow = str(CLACOTO_HOOK_CHECKS.get(gate, {}).get('follow') or '')
        if follow == 'search':
            if search:
                grow[7] += 1
                bucket['followed'] = bucket.get('followed', 0) + 1
        elif follow == 'retry':
            for at, agate, akey, _valve in allows_by_session.get(session, []):
                if at <= t:
                    continue
                if at > t + window:
                    break
                if agate == gate and akey == key:
                    grow[7] += 1
                    bucket['followed'] = bucket.get('followed', 0) + 1
                    break
        elif follow:
            ran = False
            for rt, name, rc in runs_by_session.get(session, []):
                if rt <= t:
                    continue
                if rt > t + window:
                    break
                if rc == 0 and follow in name:
                    ran = True
                    break
            if not ran and follow == 'tool_find' and search:
                # The confirmation command the outcome gate hands out IS a `cct find --note`
                # call; its show line answers the ask even when the run line is absent.
                ran = True
            if ran:
                grow[7] += 1
                bucket['followed'] = bucket.get('followed', 0) + 1
        for at, agate, _akey, valve in allows_by_session.get(session, []):
            if at <= t:
                continue
            if at > t + window:
                break
            if valve and agate == gate:
                bucket['valve_after_deny'] = bucket.get('valve_after_deny', 0) + 1
                break

    # Deploy/integrate: group step events per repo into runs, bucket steps and runs.
    by_repo: dict = {}
    for event in integrates:
        repo = _tool_stats_repo_name(str(event.get('cwd') or ''),
                                     str((event.get('payload') or {}).get('repo') or ''))
        by_repo.setdefault(repo, []).append(event)
    for repo, evs in by_repo.items():
        evs.sort(key=lambda e: float(e.get('t') or 0))
        grouped = _deploy_runs(evs)
        for rn in grouped:
            day = _key(float(rn[0].get('t') or 0))
            ok = not any((e.get('payload') or {}).get('result') == 'fail' for e in rn)
            seconds = sum(float((e.get('payload') or {}).get('seconds') or 0) for e in rn)
            bucket = _tool_stats_slot(deploy, day, repo)
            bucket['runs'] = bucket.get('runs', 0) + 1
            bucket['ok_runs' if ok else 'fail_runs'] = bucket.get('ok_runs' if ok else 'fail_runs', 0) + 1
            rrow = bucket.setdefault('repos', {}).setdefault(repo, [0, 0, 0])
            rrow[0] += 1
            rrow[1 if ok else 2] += 1
            repo_meta = ditems.setdefault('repos', {}).setdefault(repo, {})
            bucket.setdefault('tool_durs', {}).setdefault(repo, []).append(round(seconds, 2))
            # The run's shape, read once per run (every step row carries it): the commit count
            # is the run's own, never a sum over its steps.
            commits = max(int((e.get('payload') or {}).get('commits') or 0) for e in rn)
            if commits:
                bucket['commits'] = bucket.get('commits', 0) + commits
            # The first failure in run order: the step and its first error line, so a failed
            # run reads as a reason, not just a red row. Runs without the error field keep
            # their step, with an empty line — never an invented one.
            first_fail = next((e for e in rn
                               if (e.get('payload') or {}).get('result') == 'fail'), None)
            if first_fail:
                fstep = str((first_fail.get('payload') or {}).get('step') or '') or '(unknown)'
                ferr = str((first_fail.get('payload') or {}).get('error') or '').strip()
                fkey = f'{fstep}|{repo}'
                brow = bucket.setdefault('fail_steps', {}).setdefault(fkey, [0])
                brow[0] += 1
                failed_at = float(first_fail.get('t') or 0)
                fmeta = ditems.setdefault('fail_steps', {}).setdefault(
                    fkey, {'short': fstep, 'project': repo, 'error': '', 'error_t': 0.0})
                if ferr and failed_at >= fmeta['error_t']:      # the newest error of this step
                    fmeta.update(error=ferr.splitlines()[0][:120], error_t=failed_at)
            for branch in _deploy_branches(rn):
                ditems.setdefault('branches', {}).setdefault(branch, {})
                brow = bucket.setdefault('branches', {}).setdefault(branch, [0, 0, 0])
                brow[0] += 1
                brow[1 if ok else 2] += 1
                known = repo_meta.setdefault('branches', [])
                if branch not in known:
                    known.append(branch)
                repo_meta.setdefault('branch', branch)
        for event in evs:
            t = float(event.get('t') or 0)
            day = _key(t)
            payload = event.get('payload') or {}
            step = str(payload.get('step') or '') or '(unknown)'
            result = str(payload.get('result') or '')
            seconds = float(payload.get('seconds') or 0)
            bucket = _tool_stats_slot(deploy, day, repo)
            idx = {'ok': 0, 'fail': 1, 'skip': 2}.get(result)
            if idx is None:
                continue
            srow = bucket.setdefault('steps', {}).setdefault(step, [0, 0, 0])
            srow[idx] += 1
            ditems.setdefault('steps', {}).setdefault(step, {})
            reason = str(payload.get('reason') or '')
            if idx == 1:
                if reason:   # a failing step row carries its machine reason code
                    rrow = bucket.setdefault('reasons', {}).setdefault(reason, [0])
                    rrow[0] += 1
                    ditems.setdefault('reasons', {}).setdefault(reason, {})
                    bucket['fail_reasoned'] = bucket.get('fail_reasoned', 0) + 1
                else:
                    bucket['fail_plain'] = bucket.get('fail_plain', 0) + 1
                # The Deploy page's failing console line, newest first — the step, its reason
                # code and the first line of the error the writer journaled.
                parts = [{'t': f'{repo} {step}', 'k': 'neutral'},
                         {'t': '✗ ' + (reason or 'no reason code'), 'k': 'failure'}]
                tail = str(payload.get('error') or '').strip().splitlines()
                if tail:
                    parts.append({'t': '· ' + tail[0][:120], 'k': 'muted'})
                fkey = f'{repo}|{step}|{t:.3f}'
                bucket.setdefault('faillog', {})[fkey] = [1, t]
                ditems.setdefault('faillog', {}).setdefault(
                    fkey, {'word': 'Deploy', 'parts': parts, 'project': repo})
            if result != 'skip':         # a skipped step measured no work — keep it out of p50/p95
                bucket.setdefault('tool_durs', {}).setdefault(step, []).append(round(seconds, 2))
            metric = {'ok': 'steps_ok', 'fail': 'steps_fail', 'skip': 'steps_skip'}.get(result)
            if metric:
                bucket[metric] = bucket.get(metric, 0) + 1
            if step == 'land' and result == 'ok':
                bucket['lands'] = bucket.get('lands', 0) + 1


def _deploy_branches(events: list) -> list:
    """The raw source branches a deploy run names; rows written before the fields give [].

    Search: deploy source branch from journal, branches per land, legacy deploy rows.

    The writer stores the raw branch list and the joined `branch` string; either reads, and old
    rows without a branch stay untouched (no invented branch row).
    """
    branches = []
    for event in events:
        payload = event.get('payload') or {}
        names = payload.get('branches')
        if isinstance(names, list) and names:
            found = [str(one) for one in names if str(one)]
        else:
            found = [one.strip() for one in str(payload.get('branch') or '').split(',')
                     if one.strip()]
        for name in found:
            if name not in branches:
                branches.append(name)
    return branches


def _deploy_runs(events: list) -> list:
    """Step events grouped into integration runs — by the journal's own run id when it has one.

    Search: deploy integrate steps into runs, run id grouping, legacy gap fallback.

    The writer stamps every step row of one `deploy_integrate` call with the call's id (20.12,
    data bug 9), so back-to-back integrations of one repo are as many runs as there were calls
    — the lands and the step counts stop contradicting each other. Rows written before the id
    keep the old shape: one repo's consecutive steps with a gap over
    `TOOL_STATS_DEPLOY_RUN_GAP` end a run; a run of no id is its own group.
    """
    by_run: dict = {}
    order: list = []
    legacy: list = []
    for event in events:
        rid = str((event.get('payload') or {}).get('run') or '')
        if not rid:
            legacy.append(event)
            continue
        if rid not in by_run:
            by_run[rid] = []
            order.append(rid)
        by_run[rid].append(event)
    grouped = [by_run[rid] for rid in order]
    run: list = []
    for event in legacy:
        if run and (float(event.get('t') or 0) - float(run[-1].get('t') or 0)
                    > TOOL_STATS_DEPLOY_RUN_GAP):
            grouped.append(run)
            run = []
        run.append(event)
    if run:
        grouped.append(run)
    return sorted(grouped, key=lambda rn: float(rn[0].get('t') or 0))


def _tool_stats_use_meta(tools_data: dict, tools_items: dict, days: list) -> None:
    """Per-tool use days and band over the collected day window, beside the daily run rows.

    Search: per-tool use metadata, use band, tool run days.

    The dashboard computes the selected-interval split from the same day×tool rows; this meta
    states the whole collection window's answer (the same band thresholds: >=6 daily, >=3 most,
    >=1 rare, 0 idle) for rows and exports that do not walk the buckets.
    """
    metas = (tools_items or {}).get('tools') or {}
    if not metas:
        return
    per_tool: dict = {}
    for day in days:
        if 'T' in str(day):
            continue
        for bucket in ((tools_data or {}).get(day) or {}).values():
            for key, row in (bucket.get('tools') or {}).items():
                runs = row[0] if isinstance(row, (list, tuple)) else row
                if runs:
                    per_tool.setdefault(key, []).append(day)
    for key, meta in metas.items():
        used_days = sorted(per_tool.get(key) or [])
        n = len(used_days)
        band = 'daily' if n >= 6 else 'most' if n >= 3 else 'rare' if n >= 1 else 'idle'
        meta['use'] = n
        meta['use_days'] = n
        meta['use_band'] = band
        meta['use_day_keys'] = used_days
        meta['last_run_day'] = used_days[-1] if used_days else ''


def _tool_stats_cap_items(data: dict, items: dict) -> None:
    """Cap the text-heavy item maps PER BUCKET KEY (per day, per hour) — the embedded file stays
    small, and the selected window's items are always present.

    Search: item maps top-N cap per day, window items evicted by old burst, cap items model.

    The cap used to be one top-N set over the WHOLE horizon: the 6–7 Dec bench burst (thousands
    of repeated queries under few keys) filled it and evicted the recent week — 4 of the 154
    queries of the selected window survived the model (data bug 1). A page switches intervals
    client-side over buckets it cannot refill, so the cap is applied inside every bucket key:
    each day keeps its own top-N by count, and every hour of the rolling 24 h keeps its own;
    the static item meta keeps the union of the keys any bucket kept. Count maps cap by the most
    frequent keys; a console log of one-off events (failing runs) caps by the newest timestamp.
    Synthetic rows never reach the cap — the live filter drops them before bucketing (bug 6).
    """
    for sid, names in (('search', ('misses', 'searchlog', 'ranking')),
                       ('recipes', ('recipes', 'chains', 'executed')),
                       ('clacoto', ('slowest', 'mem_runs')),
                       ('code_lint', ('lint_debt',))):
        for name in names:
            for key_map in data[sid].values():          # one day (or one hour): the cap is local
                totals = Counter()
                for bucket in key_map.values():
                    for key, row in (bucket.get(name) or {}).items():
                        totals[key] += row[0] if isinstance(row, list) else row
                keep = {k for k, _n in totals.most_common(TOOL_STATS_ITEMS_CAP)}
                for bucket in key_map.values():
                    if name in bucket:
                        bucket[name] = {k: v for k, v in bucket[name].items() if k in keep}
            if name in items[sid]:
                alive = {k for key_map in data[sid].values() for bucket in key_map.values()
                         for k in (bucket.get(name) or {})}
                items[sid][name] = {k: v for k, v in items[sid][name].items() if k in alive}
    for name in ('faillog',):
        for key_map in data['clacoto'].values():
            newest: dict = {}
            for bucket in key_map.values():
                for key, row in (bucket.get(name) or {}).items():
                    stamp = row[-1] if isinstance(row, list) else 0
                    newest[key] = max(newest.get(key, 0), stamp)
            keep = {k for k, _t in sorted(newest.items(), key=lambda kv: kv[1],
                                         reverse=True)[:TOOL_STATS_ITEMS_CAP]}
            for bucket in key_map.values():
                if name in bucket:
                    bucket[name] = {k: v for k, v in bucket[name].items() if k in keep}
        if name in items['clacoto']:
            alive = {k for key_map in data['clacoto'].values() for bucket in key_map.values()
                     for k in (bucket.get(name) or {})}
            items['clacoto'][name] = {k: v for k, v in items['clacoto'][name].items() if k in alive}


def _tool_stats_first_date(events: list, recipes: list, miss_rows: list, now: float,
                           journal: list | None = None, tokens: dict | None = None,
                           time_sessions: dict | None = None):
    """The earliest day with data — the start of the day list for an "all" collection."""
    stamps = [float(r.get('t') or 0) for r in (*events, *recipes, *miss_rows, *(journal or []))
              if r.get('t')]
    stamps += [float(info.get('first_t') or 0) for info in (tokens or {}).values()
               if info.get('first_t')]
    # the Time section's own transcripts: an old session the journals forgot still has a clock
    stamps += [float(info.get('first_t') or 0) for info in (time_sessions or {}).values()
               if info.get('first_t')]
    return datetime.fromtimestamp(min(stamps) if stamps else now).date()


def _tool_stats_interval_days(model: dict, interval: str = '', since: str = '', until: str = '') -> list:
    """The bucket keys of an interval, through the ONE rolling-window helper.

    The keys are always one family: hour keys for `24h` when the collected model carries hour
    buckets, day keys otherwise. `Nd` includes every day bucket the rolling span touches (the
    partial first and last buckets included); `all` is every day; `custom` is the exact chosen
    local-day range. The legacy `today` names the same rolling window.
    """
    days = model.get('days') or []
    hours = model.get('hours') or []
    meta = model.get('meta') or {}
    interval = interval or meta.get('interval') or TOOL_STATS_DEFAULT_INTERVAL
    now = float(meta.get('until') or meta.get('generated') or 0.0)
    lo = since or meta.get('custom_since') or ''
    hi = until or meta.get('custom_until') or ''
    return tool_stats_base_window(days, hours, now, interval, lo, hi)['current']


def _tool_stats_previous_days(model: dict, days: list, interval: str = '',
                              since: str = '', until: str = '') -> list:
    """The immediately preceding equal-length span, through the ONE rolling-window helper.

    A model publishes its fixed intervals under `meta.windows`; the terminal summary reads that
    same answer. When a caller hands an explicit slice (custom range, old model, test), the
    helper with the interval name is used if given, else the same-length span before the slice
    in its own bucket family.
    """
    if not days:
        return []
    meta = model.get('meta') or {}
    if interval:
        lo = since or meta.get('custom_since') or ''
        hi = until or meta.get('custom_until') or ''
        now = float(meta.get('until') or meta.get('generated') or 0.0)
        win = tool_stats_base_window(model.get('days') or [], model.get('hours') or [],
                                     now, interval, lo, hi)
        if list(win['current']) == list(days):
            return list(win['previous'])
    # An explicit slice without an interval name: among the published windows that have the same
    # current keys, one agreed previous answer is enough; otherwise fall back to the same-length
    # span before the slice in its own family.
    matches = []
    for win in (meta.get('windows') or {}).values():
        if isinstance(win, dict) and list(win.get('current') or []) == list(days):
            matches.append(tuple(win.get('previous') or []))
    if matches and len(set(matches)) == 1:
        return list(matches[0])
    all_days = ((model.get('hours') or []) if tool_stats_base_is_hour_key(days[0])
                else (model.get('days') or []))
    return tool_stats_base_previous_keys(all_days, days)


def _tool_stats_interval_label(model: dict, days: list, interval: str = '',
                               since: str = '', until: str = '') -> str:
    """The interval as a word for the header line."""
    meta = model.get('meta') or {}
    interval = interval or meta.get('interval') or TOOL_STATS_DEFAULT_INTERVAL
    if interval == 'custom':
        lo = since or meta.get('custom_since') or (days[0] if days else '?')
        hi = until or meta.get('custom_until') or (days[-1] if days else '?')
        return f'{lo} – {hi}'
    if interval == 'all':
        return f'all ({len(days)} d)'
    if interval == 'today':    # an older model's meta may still name the calendar day
        return '24h'
    return interval


def _tool_stats_family_days(model: dict, source: str, days: list) -> list:
    """A selection as one source can serve it — the page's `forSource` mirror.

    The 24 h window selects hour keys; a source without hour buckets (a plugin section, an old
    saved model) honestly falls back to the calendar days the window touches — never to nothing.
    """
    if not days or not tool_stats_base_is_hour_key(days[0]):
        return list(days)
    sec = next((s for s in model.get('sections') or [] if s.get('id') == source), None)
    if sec and any(tool_stats_base_is_hour_key(k) for k in (sec.get('data') or {})):
        return list(days)
    return sorted({str(d)[:10] for d in days})


def _tool_stats_aggregate(model: dict, section_id: str, days: list, project: str = '') -> dict:
    """Sum a section's buckets over days (one project or all): metrics, merged item tuples, session union.

    The JS aggregator in the layout mirrors this exactly — the terminal and the page must not drift.
    `tool_durs` (per-tool run-duration lists) concatenates rather than sums, so the page can take
    the median/p95 over any interval; the quantile helper `_tool_stats_quantile` mirrors the JS one.
    """
    sec = next((s for s in model.get('sections') or [] if s.get('id') == section_id), None)
    if sec is None:   # a feed (model['feeds'][id]) — data no page draws; the JS mirror never reads feeds
        sec = (model.get('feeds') or {}).get(section_id)
    metrics, merged, sessions, tool_durs = {}, {}, set(), {}
    if not sec:
        return {'metrics': metrics, 'items': merged, 'sessions': sessions, 'tool_durs': tool_durs}
    days = _tool_stats_family_days(model, section_id, days)
    for day in days:
        by_proj = (sec.get('data') or {}).get(day) or {}
        for proj in ([project] if project else list(by_proj)):
            bucket = by_proj.get(proj) or {}
            for key, value in bucket.items():
                if key == 'sessions':
                    sessions.update(value)
                elif key == 'tool_durs':
                    for name, vals in value.items():
                        tool_durs.setdefault(name, []).extend(vals)
                elif isinstance(value, dict):
                    dst = merged.setdefault(key, {})
                    for item_key, row in value.items():
                        if isinstance(row, list):
                            cur = dst.setdefault(item_key, [0] * len(row))
                            for i, v in enumerate(row):
                                cur[i] += v
                        else:
                            dst[item_key] = dst.get(item_key, 0) + row
                elif isinstance(value, list):
                    # Heatmap metrics (`records_h[24]`) are vectors, not scalars: sum them
                    # elementwise so a non-empty Retro section aggregates like an empty one.
                    cur = metrics.get(key)
                    if not isinstance(cur, list) or len(cur) != len(value):
                        cur = [0] * len(value)
                    for i, v in enumerate(value):
                        if isinstance(v, (int, float)):
                            cur[i] += v
                    metrics[key] = cur
                else:
                    metrics[key] = metrics.get(key, 0) + value
    return {'metrics': metrics, 'items': merged, 'sessions': sessions, 'tool_durs': tool_durs}


def _tool_stats_delta(value, before, invert=False, pp=False) -> str:
    """The delta chip text: `+12%`, `-3%`, `+2.1pp`, `new`, `n/a`, `0%`; no previous — empty.

    `invert` marks "up is bad" metrics for the page's colouring; the text itself is direction-neutral.
    A non-zero baseline below the shared floor (5 units or 1 % of current) — or a relative change
    at/over 1000 % — has no meaningful percent: it returns `n/a` instead of `+719900%`. A zero
    baseline with a positive value is `new`; zero to zero stays `0%`. Percentage-point changes
    (`pp`) are absolute, so the floor does not apply to them.
    """
    if before is None:
        return ''
    before, value = float(before), float(value)
    if pp:
        diff = value - before
        return '0pp' if abs(diff) < 0.05 else f'{diff:+.1f}pp'
    if before == 0:
        return 'new' if value else '0%'
    if abs(before) < TOOL_STATS_DELTA_MIN_BASE \
            or abs(before) < TOOL_STATS_DELTA_MIN_SHARE * abs(value):
        return 'n/a'
    pct = 100 * (value - before) / before
    if abs(pct) >= TOOL_STATS_DELTA_MAX_PCT:
        return 'n/a'
    return '0%' if abs(pct) < 0.5 else f'{pct:+.0f}%'


def _tool_stats_agg_has_data(agg: dict) -> bool:
    """Whether an aggregate carries ANY data: a non-zero metric, an item row, a session or a duration.

    Search: aggregate has data, previous interval empty check, no comparison base.

    The previous-interval comparison shows '—' (no comparison) when this is False — an empty
    previous interval is not a base to grow from, so every KPI must not read 'new'.
    """
    if agg.get('sessions') or agg.get('items') or agg.get('tool_durs'):
        return True
    return any(v for v in (agg.get('metrics') or {}).values())


def _tool_stats_pdf(html_path: str, out_pdf: str) -> None:
    """Print HTML to PDF via Chrome from `pdf_.pdf_`; the import is lazy — the layer does not pull pdf_ for nothing."""
    from clacoto_tools.pdf_.pdf_ import pdf_print_html
    pdf_print_html(html_path, out_pdf)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog='cct stats',
        description='Clacoto usage stats: key KPI lines with deltas to the terminal; '
                    'the HTML page is rendered by an installed renderer extension '
                    '(entry-point group clacoto.stats_renderer).')
    ap.add_argument('interval', nargs='?', default='',
                    help='24h | 7d | 30d | 90d | all (default 30d; the HTML switches client-side; '
                         'the legacy `today` maps to 24h — the window is rolling now)')
    ap.add_argument('--days', type=int, default=0,
                    help='legacy: collect and show exactly N days (0 — the whole journal)')
    ap.add_argument('--project', default='', help='project name or path to its folder')
    ap.add_argument('--root', default='', help='project root instead of deriving it from the current folder')
    ap.add_argument('--since', default='', help='custom range start, YYYY-MM-DD')
    ap.add_argument('--until', default='', help='custom range end, YYYY-MM-DD')
    ap.add_argument('--json', action='store_true', help='print the collected model as JSON (no HTML written)')
    ap.add_argument('--hide-queries', action='store_true',
                    help='reduce query texts to top words (length >= 4) for a shareable page '
                         '(default: full queries — the report is local in ~/.cache)')
    ap.add_argument('--show-queries', action='store_true',
                    help='deprecated no-op: full query texts are now the default (the report is local)')
    ap.add_argument('--open', action='store_true', help='open the HTML report in the browser')
    ap.add_argument('--html', default='', help='write the HTML report to this file (default: the reports dir)')
    ap.add_argument('--pdf', default='', help='also print the PDF report to a file (Chrome is needed)')
    ap.add_argument('--limit', type=int, default=TOOL_STATS_TOP,
                    help='legacy: accepted for compatibility; the HTML tables sort and cut client-side')
    ap.add_argument('--refresh', action='store_true',
                    help='force recompute of the cached machine-wide report (ignore the 1 h cache)')
    ap.add_argument('--quiet', action='store_true',
                    help='print no summary or paths (the background self-refresh uses this)')
    ap.add_argument('--out', nargs='?', const='', default=None,
                    help='also write a per-project copy: bare — a dated file in the reports dir, '
                         'or an explicit path')
    a = ap.parse_args(argv)
    interval = a.interval.lower()
    if interval == 'today':
        interval = '24h'      # the window became rolling; the old name keeps working, same answer
    if interval and interval not in ('24h', 'all', 'custom') and not re.fullmatch(r'\d+d', interval):
        print(f'unknown interval {a.interval}; use 24h, 7d, 30d, 90d or all', file=sys.stderr)
        return 2
    for name, value in (('--since', a.since), ('--until', a.until)):
        if value and not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            print(f'{name} wants YYYY-MM-DD, got {value}', file=sys.stderr)
            return 2
    if a.since or a.until:
        interval = 'custom'
    model, filtered, interval = _tool_stats_acquire(
        refresh=a.refresh, interval=interval, since=a.since, until=a.until,
        project=a.project, root=a.root, days=a.days, show_queries=not a.hide_queries)
    if a.json:
        print(json.dumps(model, ensure_ascii=False, indent=1))
        return 0

    # The HTML page belongs to the renderer extension. An explicit page request
    # (--html/--out/--open/--pdf) with no renderer installed is a plain hint (exit 2), not a
    # silent no-op; the default run still prints the terminal summary and either the page path
    # or the hint.
    wants_page = bool(a.html or a.out is not None or a.open or a.pdf)
    renderer = tool_stats_renderer()
    if wants_page and renderer is None:
        print(TOOL_STATS_RENDERER_HINT, file=sys.stderr)
        return 2

    html_path = ''
    if filtered:
        if renderer is not None:
            html_path = renderer(model, a.html or a.out or '')
    else:
        html_path = tool_stats_report_path()   # the stable cache page (a refresh renders it)
        if renderer is not None:
            if a.out is not None:              # bare — a dated per-project copy; or a path
                renderer(model, a.out)
            if a.html:
                html_path = renderer(model, a.html)
            elif not os.path.isfile(html_path):
                renderer(model, html_path)     # ensure the stable page exists for a plain run
    if not a.quiet:
        print(tool_stats_summary(model, interval or TOOL_STATS_DEFAULT_INTERVAL,
                                 since=a.since, until=a.until))
        if html_path and os.path.isfile(html_path):
            print(f'HTML: {html_path}')
        else:
            print(TOOL_STATS_RENDERER_HINT)
    if a.pdf:
        source = html_path if (html_path and os.path.isfile(html_path)) else ''
        if not source and renderer is not None:
            source = renderer(model, '')       # a dated page in the reports dir to print from
        if source:
            os.makedirs(os.path.dirname(os.path.abspath(a.pdf)), exist_ok=True)
            _tool_stats_pdf(source, a.pdf)
            if not a.quiet:
                print(f'PDF: {a.pdf}')
    if a.open and html_path and os.path.isfile(html_path):
        import webbrowser
        from urllib.request import pathname2url
        webbrowser.open_new_tab('file:' + pathname2url(html_path))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
