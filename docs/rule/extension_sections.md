# Report sections — how an extension adds a page to the stats report

> An extension contributes a whole section to `cct stats` by registering it under
> `clacoto.stats_sections` or by declaring it in the plugin sidecar. The base discovers the
> section, folds its data and widgets into the one model, and never names the extension.

Search: extension report section, stats_sections entry point, report section registration schema, report section plugin sidecar, widget vocabulary report section

## 1. What a section declares

A section registers one entry point:

```toml
# extension's pyproject.toml
[project.entry-points."clacoto.stats_sections"]
clacoto_toy_subagents = "toy_.toy_stats:subagents_section"
```

The value it resolves to is a **registration object** — a dict, or a callable returning one:

```python
# toy_/toy_stats.py
def collect(window):
    # window = {since, until, days, now, project, root, project_of} — the interval/project
    # collected; project_of(folder) names the project of a folder by the rule of the report.
    # Read the extension's OWN stores; return per-day buckets in the report model's shapes.
    return {"data": {day: {project: {"metric": value}}},   # day = "YYYY-MM-DD"
            "items": {map_name: {key: {...}}}}              # static metadata for table/list/funnel

subagents_section = {
    "contract": 1,                       # registration-schema version
    "id": "subagents",                   # unique section id (the menu anchor)
    "title": "Subagents",
    "description": "Cards the robot agents ran",  # optional one-line page summary
    "answers": ["cards"],                # capability keys a page answers for (optional)
    "group": "Extensions",               # menu group heading (default "Extensions")
    "order": 9,                          # sort order (base sections are 1..12; default 100)
    "collect": collect,                  # callable(window) -> {"data", "items"}
    "widgets": [                         # the base's fixed widget vocabulary, never template code
        {"type": "kpi", "metric": "cards", "title": "Cards"},
        {"type": "timeseries", "series": [{"metric": "rounds", "label": "Rounds"}]},
    ],
}
```

**`description`** is the one-line page summary (optional, additive in contract 1): one line
saying what the page shows, rendered muted on the same line as the page title (≤ 60
characters, no trailing period). A registration that names no description renders the title
alone.

**`hidden`** — a widget spec may carry `"hidden": true` (optional, additive inside contract
1). The block stays in the model with all its data; the dashboard's page menu lists it under
**Add block** (title plus one-line description) and the viewer turns it on. A widget without
the field is visible by default. Hidden state persists per page and per browser in the same
layout store the block placement and chart type use, never in the model.

**`containers`** — default container layout: `[{id, title, w, blocks}]`; `id` is unique, `w`
the width in the 12-column grid (default 12), `blocks` the widget ids the container holds,
and an empty `title` gives a titleless container (frame, menu and resize handle, no header
row). The dashboard starts the page from these containers and keeps every viewer change —
hide, move, resize, rename, added or deleted containers — in the layout store, so the spec
stays the default. The section's own areas are declared this way today. The
`dashboard.layout.project` and `dashboard.layout.global` settings keys, declared by the dashboard
add-on, are the server truth behind that store, with
localStorage only as the offline cache. The project key holds `{projects: {<project id>:
{pages: {<page>: layout}}}}` and the global key `{pages: {<page>: layout}}`, so the scope
switch keeps one project's changes out of another and global changes visible everywhere.

**`answers`** — capability keys (model 32). A section may declare a list of keys it answers
for, e.g. `["cards"]`. Base pages link to another page by capability key
(`target: "cards"`); the renderer resolves the key to the first section declaring it, and
drops the link when no extension answers — the base and the renderer never name a plugin or a
section id. The key is passed through `_normalize` / `_collect_section` unchanged (a missing
key is omitted).

The folded section carries one more field the extension does **not** declare: `plugin` — the
distribution name discovery found (the entry point's dist, the sidecar's plugin registry
name). The report menu folds a plugin's pages under that real name; neither the base nor the
renderer names any plugin.

## 2. How the base discovers and folds

`clacoto.clacoto.clacoto_stats_sections`:

* `clacoto_stats_sections()` discovers registrations from **two sources** and merges them:
  the pip entry points (`importlib.metadata.entry_points(group="clacoto.stats_sections")`)
  and the **plugin-mode sidecar** (§3). Each registration is loaded (calling a factory),
  normalized to the schema, and a wrong `contract`, a non-callable `collect`, an empty widget
  list or a duplicate id is dropped — **failure-soft**, a broken entry point is "not
  present". A duplicate id present in both sources resolves to the **entry point** (the pip
  install is canonical).
* `clacoto_stats_sections_collect(window)` runs each `collect(window)` in a daemon thread
  joined with a `CLACOTO_STATS_SECTION_TIMEOUT_S` (3 s) timeout and folds the result into a
  report-model section `{id, title, description, group, order, plugin, data, items, widgets}`.
  A collect that **raises, returns a wrong shape, or overruns the timeout** degrades to ONE
  "unavailable" line naming the error class — it never breaks the report. The timed-out
  thread is abandoned (daemon).
* `tool_stats_model` appends these sections after the base ones; their days extend the "all"
  range and their projects join the filter. A section is data + widget specs, so it inherits
  the interval switch, the previous-interval comparison, the project filter and the semantic
  palette (`docs/tool/tool_report.md`) for free. The Overview also folds in **one key KPI per
  section** — each extension section's first `kpi` widget — so the summary page names every
  section, extension ones included, without the base naming an extension.

## 3. The plugin-mode sidecar

A Claude Code plugin is a git repo cached under `~/.claude/plugins/cache/…`, *not* a pip
dist — under the hook interpreter that runs the hourly self-refresh (`/usr/bin/python3` with
the plugin floors on `PYTHONPATH`) there are **no entry points to find**, so the pip source
alone would silently drop every extension section. The extension therefore also commits a
**`.clacoto/stats_sections.json`** at its repository root — the same idea as
`.clacoto/env.json` ([extension_declarations.md](extension_declarations.md) §1), a declaration
that travels in commits, not a key in `plugin.json`:

```json
{
  "contract": 1,
  "sections": [
    {"name": "subagents", "path": "scripts", "module": "toy_.toy_stats_sections", "factory": "subagents"}
  ],
  "usage_signals": [
    {"name": "toy", "path": "scripts", "module": "toy_.toy_retro_store", "factory": "toy_retro_usage_signals"}
  ],
  "retro_channels": [
    {"name": "toy-board", "tool": "Bash", "out": "^toy-board (new|ask)\\b",
     "in": "^toy-board (wait|answer|history)\\b"}
  ],
  "tool_roots": ["scripts"],
  "console_scripts": ["toy-board"]
}
```

* `sections[]` — `name` matches the entry-point name (the dedupe key is the registration
  `id`); `path` is a **plugin-relative** directory added to `sys.path` (an absolute path or
  one escaping the install path is refused); `module` + `factory` address the same
  registration object the entry point names. The import and the factory call are time-boxed
  exactly like a collect.
* `retro_sources[]` — retired: the old `clacoto.retro_sources` entry point and its sidecar
  row are ignored. The Retro page reads the core retro store (`tool_retro_signal_records`),
  not a plugin-side collect.
* `usage_signals[]` (optional) — the same row shape again, naming the contributed-signal
  providers: each `factory` is a no-argument callable `usage_signals() -> list` of signal
  records. Together with the `usage_signals` field of the `clacoto.extensions` registration
  it forms the one provider resolver `clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers()`; a
  provider discovered on both routes (pip-installed and enabled plugin) is kept once, entry
  point first.
* `retro_channels[]` (optional) — channel rows in the `retro.channels` shape
  (`{name, tool, out, in, out_field}`). The core retro reader appends them after the owner's
  configured rows, skipping malformed rows and any name the owner already defined. Only the
  newest installed record contributes.
* `console_scripts[]` (optional) — the bare command names the plugin owns (its callable bin
  entries, services excluded). Together with the registration field it forms the one owner
  resolver `clacoto_extensions_cli_names()`; only the newest installed record contributes.
* `tool_roots[]` (optional) — the extension's tool-root directories, plugin-relative,
  resolved inside the install path. They feed the one resolver
  `tool_find_roots_extension_rows()` (`clacoto_stats_plugin_tool_roots()` is its flat
  projection): the **search** puts these floors between the project and the layer, so a
  plugin's tools are findable by `cct find`, and the report's **origin** classifier
  attributes a tool launched from an extension to the *extension* — even under the hook
  interpreter where `clacoto.extensions` entry points are likewise absent. Only the **newest
  installed record** of a plugin contributes its roots (the cache keeps old versions; they
  declare the same namespaces, stale).

The base reads the sidecar only for a plugin that is **enabled** in the Claude Code settings
and whose manifest **depends on clacoto** (the same checks as the plugin floors). A missing,
broken or wrong-contract file declares nothing — failure-soft. The base names no extension: it
walks the installed-plugin registry and reads whatever sidecar each enabled, clacoto-dependent
plugin carries.

## 4. Naming rules for extension authors

* A section `id` is unique across the whole report (it is the menu anchor and the dedupe key);
  the sidecar `name` mirrors the entry-point name. Two extensions must not share an id.
* Address modules by their **current** package name. The origin classifier peels a historical
  graduation prefix (e.g. `claude_.session.*` → the session extension's `session.*`) and
  matches the extension's declared tool roots, so a renamed/graduated tool still reads as
  *extension*.
* Tool display labels collapse a repeated module-path segment (`logs_.logs_` → `logs_`); the
  full id stays the item key and rides in the tooltip — keep ids stable, the label is cosmetic.
* A KPI that is a **ratio** must say what it is a ratio of (and whether it can exceed 100%);
  an accumulated saving against one window's quota is labelled as such, not shown as a bare
  percent.

The widget vocabulary (`kpi`, `timeseries`, `bar`, `table`, `list`, `funnel`, `searchlog`,
`gaps`) and the semantic colour tokens live in the dashboard's one layout
(`clacoto_dashboard/report_/assets/tool_report.html`); a widget spec names a **meaning**
(e.g. a series `kind: "failure"`), the renderer picks the token — so a new section inherits
the palette without naming colours. The base only **discovers and folds**; it names no
extension. Reading the stores and shaping the buckets is the extension's side.

## 5. Retro records stay in the core

The report's **Retro** section belongs to the base: its candidate list is the render of ONE
tool-decisions report (`tool_.tool_usage_decisions`), and the section's day counters (misses,
weak searches, solved-without-a-tool, hook denies, records with items, sink minutes) come
from the streams it reads directly. The OUT/IN hooks write records to
`~/.cache/clacoto/usage/retro-signals.jsonl`; the core exposes them through the public
`tool_retro_signal_records()` reader. There is no plugin-side retro feed. The record shape
and the decision loop are documented once in
[project_usage_contract.md](../reference/project_usage_contract.md) §3 and [../tool/tool_report.md](../tool/tool_report.md).

## 6. Why

A report section is a contract between the base and an extension, not a template in the
base: the extension owns its data and widgets, the base owns the fold, the time box and the
one failure line. Entry points and the plugin sidecar let either installation mode deliver
the same section without the base importing the extension's package.

## 7. Example

❌ The base imports `example_` to collect its report section.
✅ The extension registers a `clacoto.stats_sections` entry point; the base calls it with the
window and degrades a throwing section to one "unavailable" line.
