# Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard

> The **base** collects the journals into the versioned model `{version, meta, days, sections}`,
> prints the terminal summary and keeps the stable cache. The **HTML page** is rendered by an
> installed renderer extension (`clacoto.stats_renderer`, today `clacoto-dashboard`). The page
> section by section is in [tool_stats_sections.md](tool_stats_sections.md).

The base reads `usage.jsonl` (searches and launches), `recipes.jsonl` (the find show journal; the
file name is historical), `missing.jsonl`, the unified event journal (`tool.run`, `tool.find`,
`find.show`, hooks, deploy) and the real `.recipe/*.jsonl` stores of known project roots, read-only.
A run is counted only when somebody owns the tool: a registered project, the layer, a plugin or a
package of the ecosystem (`project_tools` of `tool_stats_model` names the projects' tools).
The usage stream is deduped by `tool_usage_load`; the show journal and the unified `find.show` are
merged for the search counts. The machine-wide refresh (`--refresh`, `record_coverage`) also syncs the machine facts
(OOM kills, disk trouble, service failures) from the system journal into the unified journal
before reading; a filtered read is a pure read. The short
entry is `cct stats`; the terminal prints the KPI lines and the HTML path. The `/tool-stats` hook
command answers a human without a token of the model.

Search: tool report, cct stats, report sections, cached report, report self refresh, report model, report engine

## 1. Purpose and commands — when to call

```bash
cct stats
cct stats 7d --project clacoto
cct stats 30d --json
cct stats 180d --open
cct stats all --out /tmp/clacoto-stats.html
cct stats --refresh --quiet
PYTHONPATH=. python3 -m clacoto.tool_.tool_stats 7d --project clacoto
```

The positional interval is `24h`, `7d`, `30d`, `180d` or `all` (default `30d`); the HTML switches
the interval client-side. `7d` is exactly seven dates, today among them, and it is compared with
the seven dates before. The legacy name `today` maps to the rolling `24h` wherever an interval
is read. `--days N` is the legacy exact-N-days collection. `--since` and `--until` take
`YYYY-MM-DD`; `--project` takes a name or a folder, `--root` the project root. `--json` prints the
model and writes no HTML. `--hide-queries` reduces query texts to top words for a shareable page;
`--show-queries` is a deprecated no-op. `--html FILE` writes HTML to a file, `--pdf FILE` also
prints a PDF (Chrome is needed), `--open` opens the page, `--out` writes a per-project copy,
`--quiet` prints nothing, `--refresh` ignores the one-hour cache.

`cct stats` is dispatched in `project/project_tools.py` and logs its run to the usage journal like
any other tool. The hook command accepts `/tool-stats`, `stats` or the Russian phrase for tool
statistics, with a number of days and a format (`/tool-stats 30 pdf`); it prints the legacy report
to a human through stderr, consumes the input with exit 2, and never calls the model. The hook
keeps the legacy markdown/HTML/PDF path (`tool_stats_collect` -> `tool_stats_report`,
`tool_stats_render_legacy_html`); `/tool-stats` is the legacy alias of `cct stats`.

Without an installed renderer, `--html`, `--open` and `--pdf` say plainly how to install one; the
terminal summary and the JSON model still work. `tool_stats_render_page` and
`tool_stats_render_legacy_html` return an empty string, and the caller prints
`TOOL_STATS_RENDERER_HINT`. The base has no HTML template of its own.

## 2. What is in the report

The model has per-day buckets for ten base sections: Overview, Tools, Search, Recipes, Time,
Retro, Tests, Code lint, Hooks and Deploy / integrate. Extensions may add sections. `meta.plugins`
lists the installed add-ons with their versions, release moments and service/timer states, as
documented in [tool_stats_engine.md](tool_stats_engine.md) §2. Each
section has `id`, `title`, `description`, `group`, `order`, `widgets`, `data` and `items`. The
Overview folds one key KPI per section into health tiles and flags. The exact tiles and widgets
are in [tool_stats_sections.md](tool_stats_sections.md).

The widget vocabulary is fixed and it is exactly the block types the section registry names:
`verdict`, `kpi`, `flags`, `timeseries`, `bar`, `hbars`, `share`, `heatmap`, `gauge`, `knobs`,
`table`, `list`, `console`, `searchlog`, `execlog`, `changes`, `needs`, `facts`, `memory`,
`pipeline`, `stagepipe`, `planned`, `slots`, `settled_days`, `usebands`, `tools_changed`,
`decisions`, `decisions_states`, `failtable`, `candidates` and `assembled` (the per-section list is
in `tool_stats_sections.md`; shapes like `funnel`, `donut`, `hourbars`, `recipelog` and `chainlog`
stand only in the area ranking — no base section names them anymore). Every series names a
semantic `kind` (the neutral tiers `neutral`…`neutral4`, the verdicts `failure`/`warning`/`success`,
the outcome hues `used`/`other`/`unclear`/`solved`/`nothing`, and the categorical slots
`cat7`…`cat13`); the renderer picks the palette token by meaning, never by series index. Each of the
Time page's thirteen categories gets one distinct kind — six ride the semantic kinds, the tail of
seven rides the categorical ramp — so no two slices share a colour. The guard-rail pages (Tests,
Hooks, Code lint, Deploy) share one frame: verdict, value tiles, flags and a section header
carrying the loop number and parts.

The Search section's outcome KPIs are `outcome_used` (found tool used), `outcome_offered` (a tool was
offered and did not run) and `outcome_none` (no tool was found); together they are all `finds`, and
each is shown as its share of them. How the agent did it instead stands in the row of the need.
The classifier is `tool_.tool_find_outcome`; it persists no learned store.

The terminal summary prints about twenty KPI lines with deltas to the previous equal interval:
runs, failures, non-zero exits, searches, hit rate, confident hit rate, memory hit rate by exact
intent and by similar wording, result cache hit rate, followed-by-a-run, found tool used, offered
and not used, no tool, sessions, search cards shown/recipe runs, zero-result
searches, miss registry events, hook denies, converted and tokens in/out. A delta reads `—` when
the previous interval has no data at all for that section; `new` only when the section had data but
this metric was 0 and is now > 0. "Followed by a run" is a launch of any hit the search offered
within `TOOL_USAGE_WINDOW_MIN` (10) minutes after it. "Failures (crashes)" counts crashed runs only
— exit by a crashing signal, code 70, or the extra crash codes the module's docstring contract
declares; a run stopped from outside (SIGTERM, SIGINT, SIGHUP, `timeout`'s 124) is not a crash,
and any other non-zero code is a working answer and rides the separate "Non-zero exits" line.
"Hook denies" counts `deny` verdicts only; `cancel_once` is not a deny. "Converted" is the share of
denies that a search and then a pass converted. "Tokens in/out" is uncached input plus
cache-creation over output.

A tool's item meta also carries `crashes` — the newest 50 failure runs in the model window,
newest first, each `{'at', 'sec', 'rc', 'project', 'error', 'cause'}`, plus `args` when the run kept
them and `worktree` when it ran in a linked copy. They are exactly the runs the buckets count as
`failures` for that tool (exit 70, a crashing signal, or a declared crash code; outside stops are
excluded); `error` is the journal's crash text, or `null` for events written before it existed;
`cause` is `tool_crash_cause`'s text and `worktree` is the copy name (`my-project · row-order` on
the page). A tool without crashes has no key.

Synthetic searches are dropped: a find whose project label resolves through neither a cwd (its
own or the session map's, to the git main repo) nor the learned session alias, and whose bare
label is no real project name in the window (`_tool_stats_real_projects`), is the search
machinery's bench/probe record or an unattributable legacy label (`_tool_stats_find_noise`). A
legacy label resolved through the session alias stays; no project name is hard-coded.

The legacy hook report (`tool_stats_report`, markdown) keeps its own sections: Statistics, Tools,
Weak and empty searches, Recipes, Not found, By day. The model carries the full data; the renderer
only lays it out. A new section is data plus a widget spec, never template code.

A failed tool is **processed** in the dashboard's Errors tab when its `fix` proposal was answered
(`done` or `rejected`) and the answer is newer than the tool's last failure; a newer failure makes
it an ordinary failed row again. The processed row carries the `processed` badge for
`badges.error_processed_days` days from the answer (default 7, bounds 1..90, the answer day
included), then leaves Errors in every interval. The model carries the number in
`meta.badge_days.error_processed`. The Errors tab count and the verdict strip count only
non-processed tools; the failing-runs charts keep every failure.

The answers a person wrote for the Overview error rows ride in `meta.row_answers`:
`{subject: {'t', 'note'}}` of the newest `event.note` with `closes` and `answered` per
`overview:` subject, kept 90 days (`tool_stats_row_answers`). A failed lekalo14 run and a
failed deploy step also carry `fixed_t`, the first later passing run of the same project
or repository, beside the failed test runs that already had it.

Tool dates have two records. The window fields keep their names: `added` (the first commit inside
the window; absent from a shallow repository, whose boundary is not a birth), `commits`, `last`,
`git` and `cids`. An installed copy without usable git (site-packages, a plugin cache, a shallow
clone) takes those fields and `repo` from the matched full checkout the lifetime dates come from;
one cached log pass per repository answers every tool of that repository. The lifetime record is
`changed: {kind, at, notes}` in each tool's item meta, where
`kind` is `new` for the calendar days of the setting `badges.new_days` (7) after the birth and later when `changed` is absent or not
later than `born + 1 day`, else `improved`. A universal or plugin tool met as new
is listed even before its first run and stays listed (a core module without a command of its own joins by running), and
`at` is `born` of a new tool and `changed` of an improved one. `notes` are up to five commits behind
the dates, newest first — `{at, commit, subject, body}`; the last one of a `new` tool is always its
creating commit, marked `created: true` (without a checkout that holds the history — its date
alone), and an `improved` tool with no history has one note, the date of the change. It is fed by the JSON ledger
`~/.cache/clacoto/stats-tool-dates.json` (`TOOL_STATS_CHANGES_LEDGER`), keyed by module address
with `{hash, born, changed, notes, rule}` and optional `looked`/`core` on a null row. The hash is
the Python AST without docstrings, comments, positions or Import/ImportFrom nodes; a renamed
binding still changes its Name uses and counts. A module file is judged by itself even when its
address ends `_`: `release_.release_` hashes `release_/release_.py`, not its neighbours such as
`release_prod.py`; the folder form (all non-test `.py` files sorted by name) covers only a real
package without a same-named module file, and any other file hashes its bytes. A text-only change
— versions AST-equal after every string constant is blanked — counts unless the same commit
touches more than ten tools of the repository whose code did not change (docstring-, comment-,
import- or string-only together), counted over the files of the commit
(`TOOL_STATS_CHANGES_MASS_TOOLS`): a mass rewording that is not an improvement. A pure move or
rename with the same fingerprint never counts, and birth survives the rename through history. A
new address is dated from full-checkout history when known, a changed hash records the last
code-change commit or now, and an unchanged hash writes nothing. A row written under an older
`rule` is recomputed once under the current rule, keeping the earlier `born`, then reused. A moved
address with the same hash inherits the vanished row,
disappeared rows stay, and the first run leaves unknown dates null. History is read once per
repository (at most 60 versions per file, renames followed, comments/docstrings-only and
import-only commits ignored), never from a shallow repository, and falls back to a full checkout
the core knows. The
sibling scan starts from every known working checkout — the universal setting, the core's own
checkout when run from sources, and every marketplace whose source is a directory — and covers
their siblings and direct children plus the known checkout's own direct children. Cache copies,
marketplace clones and registered user projects are package-matching roots only, never scan
origins. Matching is by `pyproject.toml` package name (never folder name) and path inside the
package. Several checkouts for one package: the same code hash wins, then the longer history. A
row with both dates null is retried at most once a day while the core release matches, and
immediately when the recorded `core` release differs after an update, so history found later
fills it though the hash is unchanged. The ledger is updated atomically under a side-file lock at
mode 0600.

## 3. Scope and attribution

An event belongs to a project by its `cwd` (explicit field, or a session-to-folder map from the
recipe journal and transcript slugs), not by the `project` label. A search event's label may be a
module name (`tool_find_steps`), not a project. Records without `cwd` are attributed only by
label or session; that limitation is visible in the model. A linked worktree resolves to its main
checkout. The layer, a project running the layer, a legacy submodule and a folder outside any
checkout get distinct buckets (`tool_stats_base` owns the rule).

The scope is built in three layers: new records carry `cwd` (`tool_usage_log` writes it for `find`
and `run`) resolved to the git top-level, with a worktree mapped to its main repository through the
git common dir; a session map (`session -> cwd`) comes from `recipes.jsonl` plus
`claude_session_transcript_cwd`; a label is the last layer. A synthetic temp `cwd` (`/tmp`,
`/var/tmp`, `pytest-of-*`, `pytest-N`) is dropped from usage buckets; a `cwd` inside the collection
root is never dropped. Journal hook and memory events from a synthetic `cwd` have no project
answer and are kept under the `Other` bucket (the old `(unknown)` label is gone; the rule is
`_tool_stats_event_project` in `tool_stats_base`, the single writer of every project label).
The Projects table hides rows with zero runs and zero searches. The retired `#projects` link lands
on the projects table.

`--project` narrows the model to one project; `--all-projects` on `cct usage` is a different
report. `--root` changes the collection root, not the attribution rule.

## 4. Files, formats and the cache

The stable machine-wide outputs are `~/.cache/clacoto/report/stats.html`, `stats.json` and the lock
`stats.lock`. The cache TTL is `CLACOTO_STATS_CACHE_TTL_S` (default 3600 seconds); the lock is
stale after `CLACOTO_STATS_LOCK_STALE_S` (default 900). `CLACOTO_STATS_REFRESH=0` turns the
background self-refresh off. A per-project copy goes to `.clacoto/report/` (or the reports dir
`~/.cache/clacoto/report/`); `TOOL_STATS_REPORTS_DIR` overrides the folder. The reports dir is the
project's `.clacoto/report/` (a `report/` row is added to `.clacoto/.gitignore`), else
`~/.cache/clacoto/report/`; the override comes from the environment, then `.env.local` and `.env`
of the root, and a relative value is from the root. A project's copy is visible deliberately:
snap browsers (Firefox) do not open files from a hidden `~/.cache`. When another refresh already
holds the lock, a synchronous refresh waits for that run's model instead of building a second
copy, up to `TOOL_STATS_REFRESH_WAIT_S` (600 s), and then fails with a plain
"stats refresh is already running" error.

| What | Where | Notes |
|------|-------|-------|
| Stable HTML | `~/.cache/clacoto/report/stats.html` | the machine-wide page the default `cct stats` answers from; `tool_stats_report_path()` returns this path for extensions |
| Stable model | `~/.cache/clacoto/report/stats.json` | `{version, meta, days, sections}`; its mtime is the freshness stamp (1 h TTL); `about.html` is copied beside it when the layer ships the page |
| Tool dates ledger | `~/.cache/clacoto/stats-tool-dates.json` | `{address: {hash, born, changed, notes}}`, with `listed` once it was met as new and optional `looked`/`core` on a null row, overridden by `TOOL_STATS_CHANGES_LEDGER`; written atomically at mode 0600 under a side-file lock |
| HTML copy | `stats-<YYYYMMDD-HHMM>.html` in the reports dir, `--html FILE`, `--out` | a self-contained app shell: inline CSS/JS/SVG, the model embedded as JSON, a left grouped menu with `#section` hash routing, a top bar with interval switcher, compare toggle and project filter, light/dark tokens plus a manual theme toggle, print rules that show every section; no external libraries or CDN |
| Markdown | the hook's stderr | the legacy `tool_stats_report` (header `# Tools — <project> — over N d.`) |
| PDF | `--pdf FILE`, a hook's `pdf` | `pdf_.pdf_.pdf_print_html` (a lazy import); the page's print rules show all sections; Chrome is needed |
| The engine | an installed page renderer (`clacoto.stats_renderer`) | the registration carries a page writer, a legacy card renderer and a console CLI name; today the page lives in the `clacoto-dashboard` extension (`report_/report.py`): `report_model_html`, `report_html`, `report_fill`, `report_chain_html/plain` and the CLI with `--example`/`--example-model` |

On a file write failure the hook still prints the report: a file is an addition, not a condition.
`tool_stats_report` is the legacy markdown report over N days, kept for the hook command
`/tool-stats` (a deprecated alias of `cct stats`). `tool_stats_render_legacy_html` is the legacy
HTML path; the current page comes from the renderer extension. `tool_stats_report_path` names the
stable HTML path; `tool_stats_cached_model` reads the cached JSON; `tool_stats_refresh` rebuilds it.
The token, change and test-clock helpers are `tool_stats_tokens`, `tool_stats_changes` and
`tool_stable_test_clock`.

## 5. Registration

A renderer registers in the `clacoto.stats_renderer` entry-point group and exposes a page builder
and an interval switch. A section extension registers in `clacoto.stats_sections`; its section is
collected time-boxed and failure-soft, and a broken section degrades to one "unavailable" line.
A section id the base already owns stays the base's page. The legacy alias table points
`/tool-stats` at `cct stats`.

| Place | What it does |
|-------|------------|
| `project/project_tools.py` dispatch | the `stats` built-in runs `clacoto.tool_.tool_stats` and logs the run; the help line lists `stats` |
| `clacoto/clacoto_alias.py` | one `cct-command` row: `/tool-stats` -> `cct stats`; `docs/reference/alias_registry.md` is generated from the registry |
| `PROJECT_SETUP_HOOKS` in `src/clacoto/project/project_setup.py` | the `UserPromptSubmit` target of the hook dispatcher `src/clacoto/clacoto/clacoto_hook.py`; optional |
| `cct project.project_setup --claude-hooks` | appends the hook to a project's `.claude/settings.local.json` or, with `--claude-hooks=user`, into `~/.claude/settings.json`; a merge without duplicates |
| `~/.claude/settings.json` | a manual global registration: the command is an absolute path to the hook; outside the repository, move it only with the host |

## 6. Known problems

1. **The base does not draw the page.** Without a renderer extension there is no HTML, only the
   summary and JSON.
2. **Events without cwd** fall back to label or session and may land in the wrong project bucket.
   A search's label is not a project (`tool_find_steps` is written from a sub-package); the session
   map stands above the label.
3. **The cache is machine-wide.** A per-project view is a filter, not a separate store.
4. **A stale cache can hide a just-finished run for up to the TTL.** Use `--refresh` when it
   matters.
5. **`--hide-queries` changes the model.** It is for sharing, not for a normal local report. It
   reduces query texts to top words (length >= 4) with anonymized group keys; no prompt text, no
   command bodies and no miss `context` are in the model either way.
6. **A section extension can be slow or broken.** It is time-boxed; the rest of the report still
   renders.
7. **The grouping of misses is textual** (case, spaces, punctuation): synonyms are different
   strings, so repeats are honestly understated.
8. **A PDF requires Chrome** on the host; without it `--pdf` fails in `pdf_print_html`.
9. **A hook's exit 2** means "the input is consumed": the orchestrator appends
   `Original prompt: <text>` to the stderr block.
10. **The home may be read-only** (containers, CI): a report write degrades to an empty path and
    the report is printed in the terminal.
11. **Data enter the page escaped**: the model rides as JSON with `</` and `{{` neutralized and the
    renderers escape every text node. A static table cell `{'html': fragment}` is the one
    pass-through; the caller owns its safety.
12. **A leftover `{{` after a substitution is a `ValueError`**, not a page with a hole.
13. **The header's words are the layout's `TITLE` token**, not a data line; another subject sets
    `meta.title` or edits a copy given by `--layout`.
14. **The page needs JavaScript** to draw the widgets (a `<noscript>` note says so); the data is
    always present in the source as JSON. The print path renders synchronously, so HTML -> PDF
    works.
15. **The first tokens collection is the slow one**: a cold cache parses every transcript in the
    window once; after that the mtime/size cache serves unchanged files and reads only appended
    bytes, so steady-state `cct stats` stays well under 5 s.
16. **A silent hook pass writes no `gate.decision`**: a find-first retry after a search passes
    quietly, so "converted" also counts a successful run of a tool the search surfaced.
17. **Legacy search records have no `cwd`**: the scope holds on the session map; a session without
    a record in `recipes.jsonl` and without a transcript does not get into the scope.

## 7. Check

```bash
cct stats 7d --json > /tmp/clacoto-stats.json
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_base_test.py src/clacoto/tool_/tool_stats_tokens_test.py -q
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_changes_test.py -q
PYTHONPATH=. python3 -m pytest -q src/clacoto/clacoto/clacoto_stats_cache_test.py src/clacoto/hook_/claude_hook/claude_hook_stats_refresh_test.py src/clacoto/hook_/claude_hook/claude_hook_tool_stats_test.py
PYTHONPATH=. python3 -m pytest src/clacoto/tool_/tool_stats_test.py src/clacoto/tool_/tool_stats_tokens_test.py -q
PYTHONPATH=. python3 -m clacoto.docs_.docs_blocks --check
```

<!-- docs_lint:synced — written by docs_lint, do not edit
page          0308bb8f
tool_stable_test_clock 48b296a7
tool_stats    ff4584c6
tool_stats_changes 3aa61fd4
tool_stats_row_answers 36e9ee52  unverified
tool_stats_tokens 02af7c97
-->
