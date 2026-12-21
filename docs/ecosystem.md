# The Clacoto ecosystem: the base layer and its extensions

> The architecture of the base plugin `clacoto` and the extension plugins that grow out of
> it: the dependency rule, the extension contract, versioning, the incubation/graduation
> principle and the mechanical guards that enforce them. The per-package classification and
> the import-edge debt were measured with `cct code_deps . --json`; this document states the
> rule and the mechanism, not the verdicts.

## 1. The dependency rule: base ← extensions

The base plugin `clacoto` keeps **the core** and depends on the **universal tools** distribution
`clacoto-tools`. They are two regular Python packages with separate import names: core is
`clacoto`, universal tools are `clacoto_tools` (there is no shared `clacoto` namespace):

* **core** — what Clacoto does to itself: tool search/catalog/usage (`tool_`), the project
  environment and `cct` dispatcher (`project`, `cct`), code checks (`code_`), deploy
  (`deploy_`, `commit_`), the hook dispatcher (`hooks/claude_hook`), the plugin/extension
  plumbing (`scripts/claude_plugin`), the Claude-session transcript locator (`claude_`),
  the self-documentation engine (`docs_`:
  the About-page generator and the docs-blocks engine render the layer's own facts), and the
  nested core namespace `clacoto.clacoto.*`. This is the **one** core list:
  `code_deps.CODE_DEPS_CORE` is its mechanical mirror, and `docs/clacoto.md` points here
  rather than re-listing it. The packages outside the nested namespace (`tool_`, `project`,
  `code_`, `deploy_`, `cct`, `commit_`, `claude_`, `docs_` and the two floors)
  are **core-in-place** during the transition — core where they stand, not universal tools.
* **universal** — useful to any project **without domain knowledge**: storage clients,
  config/logging/time/json/file, HTTP, git/ssh/docker, the AI framework base, text quality,
  and the path/bootstrap (`clacoto_tools.path`). They live in the separate public
  `clacoto-tools` repository and ship as the `clacoto-tools` distribution, which the base
  declares as a dependency (`clacoto-tools>=1.0,<2`); the base checkout does not carry their
  source. The core discovers installed tool collections only through the
  `clacoto.collections` entry-point group; `clacoto-tools` registers itself as the first
  collection, and a consumer package can add another one without the base naming it.

Everything that needs application-domain knowledge is a **domain**: it incubates inside the
base as a marked package (§6) and **graduates** into an extension plugin once the domain has
enough tools. The first domain, `patterns` (`code_/map`, `code_/pattern`, `html_`, `css_`,
`font_`, the `code-map` skill and the design-review gate), has graduated: the packages are
gone from the base, the plugin is discovered through the entry-point group of §3.1, and the
base now incubates no domain (§6).

The arrow points one way:

```
        imports / depends on
  extension  ───────────────►  base (clacoto)
  (a graduated domain plugin)         core + universal
```

* An extension **may** import the base's public constants and functions, register hooks and
  skills, and contribute `usage_signals`.
* The base **never** imports, depends on, or names an extension. Not in code, not in
  `pyproject.toml` dependencies, not in the plugin manifest, not in a hook command. If the
  base needs a behaviour an extension provides, it exposes an **extension point** and stays
  neutral when no extension is present (the `claude_plugin_ext` pattern).
* **The report page is discovered, not named.** The HTML report page graduated to its own
  extension, but `cct stats --html/--open/--pdf` must keep working while one is installed. The
  base reaches no named package: it discovers a page renderer registered under the entry-point
  group `clacoto.stats_renderer` (or declared by the sidecar `.clacoto/stats_renderer.json` of
  an enabled plugin root) and calls only the normalized contract — a page writer, a legacy card
  renderer, a console CLI name (`clacoto.clacoto.clacoto_stats_renderer`). Nothing registered,
  the base prints one clear line and keeps the terminal summary, the model cache and `--json`.
  Discovery is lazy and failure-soft, and the base still names no extension anywhere. In the
  other direction the extension reads the base through the one public report facade
  `clacoto.clacoto.clacoto_report` (§ 4) — the versioned model and the fixed action API — so the
  seam is clean both ways: neither side imports the other's internals.

This is the existing core/tools boundary (`code_deps`) turned outward: the base is the
stable floor; extensions are leaves that may read it but that it never reads.

### 1.1 The nine rules (owner, 2026-12-18)

Four layers — **core**, **universal tools**, **plugins** (extensions on top of the base)
and **project tools** (a consumer app's `.clacoto/tools/`). The dependency arrow is
one-way; the reverse arrow is forbidden. These nine rules are the contract; the About
page (`docs/about/clacoto.html`, slide "Layers") draws them, and `docs/clacoto.md`
restates them for a reader of the layer alone.

1. **Core** → may use universal tools.
2. **Universal tools** → depend only on each other, on nothing else (not core, plugins or
   projects).
3. **Plugins** → depend on the core and may use universal tools.
4. **Project tools** → universal tools, and the core only through its **public API** (the
   same one plugins use), never its internals; never a plugin.
5. **Plugin ↔ plugin**: no imports; they meet only through an extension point the core or
   a plugin offers, and the link is **soft** — without the other plugin everything still
   works.
6. **Reverse direction**: the core names no plugin or project (it offers extension points,
   they register); universal tools know none of core, plugins or projects.
7. **No cycles**: universal tools depend on each other only top-down (floors), so any one
   of them can be taken alone.
8. **Placement**: hooks/gates, the usage journal, the extension registry and the stats
   schedule are **core**; the shared test isolation (`tests_isolation`, `tests_sandbox`) is
   a **universal tool** and must not depend on core.
9. **Not only imports**: files on disk, env variables, HTTP ports and command calls are
   dependencies too and follow rules 1–8. Each channel has **one owner** that declares its
   name in one place (public API or extension point); consumers ask, never hard-code; an
   absent owner degrades softly. Env names live in `docs/env_registry.md`; the paths and ports
   of rule 9 have their own ledger — `clacoto_tools.config_.config_channel` (§3.6).

`code_deps` (`--layers`) enforces rules 1–4/6 on imports today: a universal tool reaching
into the core is a finding (`stop` on a new/changed line, `look` on existing debt); the
precheck `layers` line promotes a production reach to `stop` regardless of the diff and
keeps a test reach `look`, so no new universal → core edge can land. Rules 3
and 4 have their own half of that line: a plugin or a project tool that crosses into the core
only at frozen `module:name` pairs of §4.1 stands on the **public face**, not inside the core,
so it is not a finding — the same list `code_surface` guards by name (`clacoto_api.CLACOTO_API_NAMES`,
read live). Inside the base's own `src/clacoto/` floor the face never applies: rule 2 forbids a
universal tool to reach the core at all, frozen name included. The
reverse-leak source guard (`tests/clacoto_ecosystem_test.py`) enforces rule 6 on names. The
channel guard (`clacoto.clacoto.code_.code_channel`, the precheck `channels` line) enforces
rule 9 on the literals: a path or port another owner declared, hard-coded in code, and env
reads no registry declares (§3.4, §3.6). The cycle floors (rule 7) and the placement move of
`tests_isolation` (rule 8) are the guards still being built.

## 2. How an extension plugs in today

Three mechanisms already exist; the contract below keeps them and adds the missing one
(tool roots, §3.1).

1. **Floors by manifest.** `clacoto.clacoto.clacoto_extensions.clacoto_plugin_floors()` reads the installations
   registry `~/.claude/plugins/installed_plugins.json`; for every installed plugin whose
   `.claude-plugin/plugin.json` declares a dependency on `clacoto`
   (`_plugin_depends_on_clacoto`) it puts that plugin's `hooks/` and `scripts/` directories
   (legacy `harness/`) on `sys.path` — only for an **enabled** plugin. The manifest dependency
   is a string `clacoto` / `clacoto@<marketplace>` or an object with a `name` field.
2. **Extension points by name.** `claude_plugin_ext` (`scripts/claude_plugin/claude_plugin_ext.py`)
   walks `sys.path` with `pkgutil.iter_modules` for modules named `claude_session_ext_*`
   (session panels) and `claude_hook_ext_*` (hooks). No registry, no config, no env vars: a
   module that lies on a floor is found; a missing / broken / throwing module degrades to
   neutral behaviour.
3. **`usage_signals`.** A function `usage_signals() -> list` — historically only a floors
   route (`claude_hook_ext_*` on `sys.path`, walked by `claude_plugin_ext`). The report now
   discovers providers through the **one extension resolver** (§3.1: the registration's
   `usage_signals = "module:func"` field, pip mode, ∪ the sidecar `usage_signals` rows, plugin
   mode), and keeps the floors walk as the checkout fallback — used only when the resolver named
   no provider; rows arriving through two addresses are counted once
   (`tool_usage_decisions.tool_usage_decisions_signals`). The layer folds the contributed records into
   its one tool-decisions report (`cct usage --decisions`). The record shape is versioned by
   `TOOL_USAGE_SIGNALS_VERSION`; a contributor checks it before feeding (§4). This is the only
   designed seam in `code_deps_allow.txt`.

**The gap these did not cover:** an extension's **tool roots** were not registered, so
`cct find` / `cct list` did not see extension tools — the catalog walked the layer root plus
the project's `.clacoto/tools` roots, and plugin floors were importable but never searched.
§3.1 closes it on the discovery side.

## 3. The extension contract

An extension is a Claude Code plugin **and/or** a pip-installable Python package that:

* declares a dependency on `clacoto` (manifest) and a **minimal base version** (§4);
* registers a **tool root** so `cct find` / `cct list` index its tools (§3.1);
* may ship **hooks** and **skills** floors (§3.2);
* may contribute **`usage_signals`** (§3.3);
* registers its own **deprecated names** as rows in its own repo through the base's alias
  shape (§3.7);
* imports only the base's public surface, never the reverse (§1, §5).

### 3.1 Registering tool roots — entry-point discovery (implemented)

**The mechanism is the standard Python entry-point group `clacoto.extensions`.** The base
already uses entry points (`[project.scripts] cct`, `[project.entry-points.pytest11]`), so
this is the native, standard discovery path — no new registry file, no env var, and **no
extension name anywhere in the base**.

Each extension ships an importable package that declares one entry point:

```toml
# extension's pyproject.toml
[project]
name = "clacoto-example"
dependencies = ["clacoto>=0.1"]          # minimal base version, see §4

[project.entry-points."clacoto.extensions"]
clacoto_example = "clacoto_example.extension:extension"
```

The entry point resolves to a **registration object** (a dict, or a callable returning one)
with a fixed, versioned schema:

```python
# clacoto_example/extension.py
from pathlib import Path

extension = {
    "contract": 1,                       # registration-schema version
    "name": "clacoto-example",
    "min_base_version": "0.1",           # §4
    # A tool root: a directory whose subdirectories are namespaces (the same shape
    # tool_catalog already walks).
    "tool_roots": [str(Path(__file__).parent / "src")],
    # Floors for the existing name-based extension points and hooks (optional):
    "hooks_floor": str(Path(__file__).parent / "hooks"),
    "scripts_floor": str(Path(__file__).parent / "scripts"),
    "skills": str(Path(__file__).parent / "skills"),
    # Optional contributed-signal provider (same contract as usage_signals):
    "usage_signals": "clacoto_example.retro:usage_signals",
    # Optional OUT/IN channels in the retro.channels shape: the base's retro hooks read them
    # next to the owner's setting, so the extension catches its own answers without a Settings row.
    "retro_channels": [
        {"name": "my-agent", "tool": "Bash", "out": "^my-agent ask", "in": "^my-agent wait"},
    ],
    # Optional console names the extension owns (its callable CLI entries, §3.5 rows in plugin mode):
    # a call of one from the agent's Bash is counted as THIS plugin's tool run in the stats.
    "console_scripts": ["my-agent"],
}
```

**The discovery side lives in the base** — `clacoto.clacoto.clacoto_extensions`:

* `clacoto_extensions()` discovers registrations with
  `importlib.metadata.entry_points(group="clacoto.extensions")`, loads each (calling a
  factory), normalizes it to the schema, drops a wrong `contract`, a duplicate name, or a
  `min_base_version` newer than the installed base, and is **failure-soft**: a missing,
  broken or throwing entry point degrades to "not present", never crashes the base.
* `clacoto_extensions_tool_roots()` returns the existing root directories of the
  entry-point registrations, flat (the pip mode).
* `tool_find_roots.tool_find_roots_extension_rows()` is the **one resolver of extension tool
  roots** the search and the stats share: entry points ∪ the installed plugins' sidecar
  `tool_roots` (§3.5), each row carrying the name of the extension that declared it,
  de-duplicated by real path, the newest installed plugin record only. The base names no
  plugin — it reads whatever the installations registry lists.
* `tool_find._roots` appends those roots (after project roots, before the shared layer), so
  an extension tool is found and runnable exactly like a base tool, marked with its root
  label; a tool living on a sidecar floor reads as `plugin: <name>` in the Retro section.
  The roots are searched even when the human named project roots — an installed
  extension is machine-wide, like the layer itself. Discovery is cached per process and
  wrapped failure-soft (`tool_find._extension_roots`).

The base only **discovers and adds roots**; it names no extension. Wiring an extension's
hooks/skills from its registration is the extension's side, through the existing name-based
routes (§2). The registration fields the base *consumes* beyond the roots are two. The
`usage_signals` (§3.3): `clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers` resolves each
registration's `"module:func"` reference (pip mode) ∪ the installed plugins' sidecar
`usage_signals` rows (§3.5, plugin mode), and the decisions report calls them. And the
`console_scripts` — the bare command names the extension owns:
`clacoto.clacoto.clacoto_extensions.clacoto_extensions_cli_names` folds the registration field
(pip mode) ∪ the sidecar rows (§3.5, plugin mode) into one `(name, plugin)` list; the Bash run
detector (`tool_.tool_usage_bash`) counts a call of a declared name as that plugin's tool run,
and the stats origin split (`tool_.tool_stats`) reads a run of such a name as a plugin tool. An
extension's entry often lives outside every venv (a resolver copy in `~/.local/bin`), where no
path rule could name its owner — the declaration names it; the base itself names no CLI.

**Bridge for the git-cache plugin mode.** A Claude Code plugin is a git repo cached under
`~/.claude/plugins/cache/…`, *not* pip-installed, so its entry points are not registered
automatically. The clean bridge: have the extension's SessionStart `pip install -e
<installPath>` into the plugin venv the base already maintains, so its `clacoto.extensions`
entry point registers and **one** discovery path (`importlib.metadata`) serves both the
pip/submodule and the plugin mode. A manifest-declared `clacoto` block carrying the same
fields is the fallback for a plugin that is never pip-installed; the schema is identical, so
an extension author writes one registration and both installation modes consume it. For the
**report sections** and for the extension **tool roots** (the search's floors and the stats origin —
§3.1, §3.5) the implemented plugin-mode bridge is the committed `.clacoto/stats_sections.json`
sidecar of §3.5 — it needs no pip install and works under the hook interpreter that runs the
hourly self-refresh.

### 3.2 Hooks and skills

* **Hooks** keep the existing route: an extension's `hooks/hook.sh` calls the base launcher
  `scripts/claude_plugin/claude_plugin_hook.py` with the absolute hook-file path, so dedup
  with project hooks and "stay silent in a foreign project" are inherited. The extension's
  `hooks/hooks.json` lists its own entries; the base never lists an extension hook.
  Session/hook **extension points** (`claude_session_ext_*`, `claude_hook_ext_*`) are
  discovered by name on the floors (§2) — unchanged.
* **Skills** ship in the extension's `skills/` floor and are surfaced like base skills. The
  base keeps only its core skills (`clacoto-first`, `find`, `setup`, `tool-new`); a domain
  skill travels with its domain when it graduates (the `code-map` skill was the first).

### 3.3 `usage_signals` contribution

An extension contributes signals by **naming a provider in its registration** (§3.1: the
`usage_signals = "module:func"` field; §3.5: the same reference as a sidecar row for the plugin
mode) — a `claude_hook_ext_*` module on a floor still works, as the checkout fallback the report
walks when no registration answers. Records are normalized to the versioned schema
`{source, ts, session, project, kind, what, minutes, card, note, version}` (plus the optional
`proposed` `{name, namespace, scope}` the card chose for the missing tool) with
`kind ∈ {searched_not_found, hand_written, gate_block, time_sink, suggestion}`. The extension
**must** check `TOOL_USAGE_SIGNALS_VERSION` before contributing and feed nothing on a
mismatch. The base folds all contributions into `cct usage --decisions`; a standalone create
candidate from a signal needs the intent repeated across records, or to be this project's own
evidence in a project-scoped report (`docs/project_tools.md` §13.4). An extension never
reads or writes the base's decision state directly; `cct usage --signals-check` prints the
discovered sources, their row counts and their import failures.

### 3.4 Environment variables — entry-point or repo-file declaration (implemented)

A graduated tool reads variables the base never names (its packages are gone). An extension
declares them two ways. **Entry points:** through the standard entry-point group
`clacoto_env` — one entry point resolves to a sequence of `ConfigEnvVar` records
(`clacoto/config_/config_env.py` — exact names and `*` families), or to a callable returning
one. **Repo file (a plugin plugged in by path):** an extension that is not a pip package —
it is checked out by path and has no `pyproject.toml` — has no entry points to register, so
it declares its variables in a committed **`.clacoto/env.json`** at its repository root: a
JSON list of `{"name", "purpose", "default", "secret", "owner"}` records (`*` families
allowed; a name is an exact name or a family, the same two kinds as in the base registry).
The lint passes the root it lints to `config_env_known`; the lookup starts there, walks up
to the repository boundary (a folder holding `.git`), and reads the first file it finds —
`.clacoto/env.json`, falling back to `clacoto.env.json` at the tree root. The fallback exists
because some repos gitignore `.clacoto/` whole (for `dsh.json`/`.env`): the *declaration*
must travel in commits, unlike those machine files. A repo with a folder-wide ignore line
allows just the declaration with `!.clacoto/`, then `.clacoto/*`, then `!.clacoto/env.json`
(in that order — git cannot re-include a file under an excluded directory); with the setup
guards (which ignore exactly `.clacoto/.env` and `.clacoto/dsh.json`) the file commits as
is. A broken or malformed file, like a broken entry point, declares nothing — failure-soft,
cached per root. `config_env_known` consults the base registry first and the extension
slices after it, so the env lint (`code_lint`, the precheck `env` gate) knows the
extension's variables when linting the extension's own repo — with no extension name in
the base. The committed docs page (`docs/env_registry.md`) stays the base registry alone;
`python -m clacoto_tools.config_.config_env --extensions` prints what the installed plugins
declare, `--repo PATH` what the repo at PATH declares. See `docs/env_config_rules.md`.

### 3.5 Report sections — entry-point discovery (implemented)

**The mechanism is the standard Python entry-point group `clacoto.stats_sections`**, the report
 twin of §3.1. An extension contributes a whole section to `cct stats` (the per-day report model)
 without the base naming it: the base discovers whatever is installed and folds each section's
 buckets into the one layout. No registry file, no env var, **no extension name in the base**.

Each section ships one entry point:

```toml
# extension's pyproject.toml
[project.entry-points."clacoto.stats_sections"]
clacoto_dsh_subagents = "dsh_.dsh_stats:subagents_section"
```

The entry point resolves to a **registration object** (a dict, or a callable returning one) with a
fixed, versioned schema:

```python
# dsh_/dsh_stats.py
def collect(window):
    # window = {since, until, days, now, project, root} — the interval/project the base collected.
    # Read the extension's OWN stores; return per-day buckets in the report model's shapes.
    return {"data": {day: {project: {"metric": value}}},   # day = "YYYY-MM-DD"
            "items": {map_name: {key: {...}}}}              # static metadata for table/list/funnel

subagents_section = {
    "contract": 1,                       # registration-schema version
    "id": "subagents",                   # unique section id (the menu anchor)
    "title": "Subagents",
    "description": "Cards the robot agents ran",  # optional one-line page summary (§ below)
    "answers": ["cards"],                # capability keys a page answers for (optional, model 32)
    "group": "Extensions",               # menu group heading (default "Extensions")
    "order": 9,                          # sort order (base sections are 1..12; default 100)
    "collect": collect,                  # callable(window) -> {"data", "items"}
    "widgets": [                         # the base's fixed widget vocabulary, never template code
        {"type": "kpi", "metric": "cards", "title": "Cards"},
        {"type": "timeseries", "series": [{"metric": "rounds", "label": "Rounds"}]},
    ],
}
```

**`description` — the one-line page summary (optional, model 17).** Every base section spec carries
a `description`: one line saying what the page shows, which the dashboard renders, muted, on the
same line as the page title (it took the place of the dropped `Reset layout` button, owner 19.12;
≤ 60 characters, no trailing period). A plugin section gets the same line through this seam —
declare `description` in the registration and discovery folds it into the model section unchanged.
The field is optional and additive, so the registration contract stays version 1: a registration
that names no description renders the title alone.

**`hidden` — a pre-made block hidden by default.** A widget spec may carry `"hidden": true`
(optional, additive inside contract 1). The block stays in the model with all its data; the
dashboard's page menu lists it under **Add block** (title plus one-line description) and the
viewer turns it on. A widget without the field is visible by default, as before; the base's own
low-value planned blocks name it only where the visual review explicitly calls them low-value
(`fast_cmp`, `stop_look`, `top_files`, `second_try`). Hidden state persists per page and per
browser in the same layout store the block placement and chart type use, never in the model.

**`containers` — default container layout.** A section may declare its page-constructor
containers as `[{id, title, w, blocks}]`: `id` is unique, `w` the width in the 12-column grid
(default 12), `blocks` the widget ids the container holds, and an empty `title` gives a titleless
container (frame, menu and resize handle, no header row). The dashboard starts the page from
these containers and keeps every viewer change — hide, move, resize, rename, added or deleted
containers — in the layout store, so the spec stays the default. The section's own areas are
declared this way today (base sections ship today's layout as the default), so the renderer no
longer needs to infer an area from a widget kind. The field is optional and additive inside
contract 1; the `dashboard.layout.project` and `dashboard.layout.global` settings keys
(`src/clacoto/config_/config_setting.py`) are the server truth behind that store, with
localStorage only as the offline cache. The project key holds `{projects: {<project id>:
{pages: {<page>: layout}}}}` and the global key `{pages: {<page>: layout}}`, so the scope switch
keeps one project's changes out of another and global changes visible everywhere.

**`answers` — capability keys (model 32).** A section may declare a list of capability keys it
answers for, e.g. `["cards"]`. Base pages link to another page by capability key (`target: "cards"`);
the renderer resolves the key to the first section declaring it, and drops the link when no
extension answers — the base and the renderer never name a plugin or a section id. The key is
passed through `_normalize` / `_collect_section` unchanged (a missing key is omitted).

The folded section carries one more field the extension does **not** declare: `plugin` — the
distribution name discovery found (the entry point's dist, the sidecar's plugin registry name).
The report menu folds a plugin's pages under that real name; neither the base nor the renderer
names any plugin.

**The discovery side lives in the base** — `clacoto.clacoto.clacoto_stats_sections`:

* `clacoto_stats_sections()` discovers registrations from **two sources** and merges them:
  the pip entry points (`importlib.metadata.entry_points(group="clacoto.stats_sections")`) and
  the **plugin-mode sidecar** below. Each registration is loaded (calling a factory), normalized
  to the schema, and a wrong `contract`, a non-callable `collect`, an empty widget list or a
  duplicate id is dropped — **failure-soft**, a broken entry point is "not present". A duplicate
  id present in both sources resolves to the **entry point** (the pip install is canonical).
* `clacoto_stats_sections_collect(window)` runs each `collect(window)` in a daemon thread joined
  with a `CLACOTO_STATS_SECTION_TIMEOUT_S` (3 s) timeout and folds the result into a report-model
  section `{id, title, description, group, order, plugin, data, items, widgets}`. A collect that **raises, returns a
  wrong shape, or overruns the timeout** degrades to ONE "unavailable" line naming the error class
  — it never breaks the report. The timed-out thread is abandoned (daemon).
* `tool_stats_model` appends these sections after the base ones; their days extend the "all"
  range and their projects join the filter. A section is data + widget specs, so it inherits the
  interval switch, the previous-interval comparison, the project filter and the semantic palette
  (`docs/tool_report.md`) for free. The Overview also folds in **one key KPI per section** — each
  extension section's first `kpi` widget — so the summary page names every section, extension ones
  included, without the base naming an extension.

**The plugin-mode sidecar (the second discovery source).** A Claude Code plugin is a git repo
cached under `~/.claude/plugins/cache/…`, *not* a pip dist — under the hook interpreter that runs
the hourly self-refresh (`/usr/bin/python3` with the plugin floors on `PYTHONPATH`) there are **no
entry points to find**, so the pip source alone would silently drop every extension section. The
extension therefore also commits a **`.clacoto/stats_sections.json`** at its repository root — the
same idea as `.clacoto/env.json` (§3.4), a declaration that travels in commits, not a key in
`plugin.json`:

```json
{
  "contract": 1,
  "sections": [
    {"name": "subagents", "path": "scripts", "module": "dsh_.dsh_stats_sections", "factory": "subagents"}
  ],
  "usage_signals": [
    {"name": "dsh", "path": "scripts", "module": "dsh_.dsh_retro_store", "factory": "dsh_retro_usage_signals"}
  ],
  "retro_channels": [
    {"name": "dsh-board", "tool": "Bash", "out": "^dsh-board (new|ask)\\b",
     "in": "^dsh-board (wait|answer|history)\\b"}
  ],
  "tool_roots": ["scripts"],
  "console_scripts": ["dsh-board"]
}
```

* `sections[]` — `name` matches the entry-point name (the dedupe key is the registration `id`);
  `path` is a **plugin-relative** directory added to `sys.path` (an absolute path or one escaping
  the install path is refused); `module` + `factory` address the same registration object the entry
  point names. The import and the factory call are time-boxed exactly like a collect.
* `retro_sources[]` — retired: the Retro page reads the core retro store
  (`tool_retro_signal_records`), not a plugin-side collect; a row is ignored by the report.
* `usage_signals[]` (optional) — the same row shape again, naming the contributed-signal providers
  (§3.3): each `factory` is a no-argument callable `usage_signals() -> list` of signal records.
  Together with the `usage_signals` field of the `clacoto.extensions` registration it forms the
  one provider resolver `clacoto_extensions_usage_signal_providers()`; a provider discovered on both routes
  (pip-installed and enabled plugin) is kept once, entry point first.
* `retro_channels[]` (optional) — channel rows in the `retro.channels` shape
  (`{name, tool, out, in, out_field}`). The core retro reader
  (`clacoto.clacoto.clacoto_retro._clacoto_retro_channels_get`) appends them after the owner's
  configured rows, skipping malformed rows and any name the owner already defined.
  The plugin-mode bridge for the retro OUT/IN hooks: an enabled, clacoto-dependent plugin's
  answers are caught without editing Settings. Only the newest installed record contributes.
* `console_scripts[]` (optional) — the bare command names the plugin owns (its callable bin
  entries, services excluded). With the `console_scripts` field of the `clacoto.extensions`
  registration it forms the one owner resolver `clacoto_extensions_cli_names()` (§3.1): the Bash
  run detector counts a call of a declared name as that plugin's tool run and the stats origin
  split reads such a run as a plugin tool. Only the newest installed record contributes.

**Retro records — the core store.** The report's **Retro** section belongs to the base: its
candidate list is the render of ONE tool-decisions report (`tool_.tool_usage_decisions`), and the
section's day counters (misses, weak searches, solved-without-a-tool, gate denies, records with
items, sink minutes) come from the streams it reads directly: the session stream (searches
answered nothing or weakly, tasks solved without a found tool, gate denies) and the card retro
records of the core store.

The OUT/IN hooks on the configured channels write `{ts, project, session, card, source, items}`
records to `~/.cache/clacoto/usage/retro-signals.jsonl`; the core exposes them through the public
`tool_retro_signal_records()` reader. Items are `searched_not_found`, `hand_written`,
`gate_blocks`, `time_sinks`, `suggestions` — the shape a tool's own retrospective keeps. A gap
item (`searched_not_found`/`hand_written`) may carry `proposed`: `{name, namespace, scope}` — the
name the card chose for the missing tool (the canonical `<topic>_<matter>` of
docs/project_tools.md), the namespace folder of the nearest existing tool its own search saw, and
the scope it judged (`layer`/`plugin: x`/`project: y`). The base validates every proposal against
the naming rules and the live inventories and derives a name itself where one is absent or fails,
marking which won. The base consumes the core records directly: there is no plugin-side retro
feed, and the retired `clacoto.retro_sources` entry point / sidecar row does not feed this page.
Universal candidates (`scope: universal`) are dropped unless maintainer mode is on
(`loop.universal_checkout` in Settings); the reader and the decision engine keep the same one
store. `loop.create_mode` decides how a matured **project** candidate reaches the agent (default
`auto`), and `loop.universal_create_mode` does the same for a universal (layer) candidate in
maintainer mode (default `ask`). `ask` asks yes / later / never and prints
`cct-loop-answer <id> yes|later|never` (the plugin-root runner), while `auto` tells the agent to create or
improve the tool directly with the tool-new skill (the same tool pattern, test, lint and probe,
commit in that checkout) and report after. A CREATE intent that names its nearest existing tool
and clears the found threshold becomes IMPROVE of that tool (same id), so a missing option extends
the tool instead of creating another. `later` snoozes for `loop.answer_later_days` (default 7), `never`
suppresses for good, and every answer is journaled as `loop.answer`. The two modes are
independent. Universal auto commits in the maintainer checkout and never pushes or publishes —
publishing the public repository stays a manual step. `loop.create_min_occurrences` is a whole
number with a minimum of 3 and default 3; the dashboard refuses lower values, and a lower value
read from `settings.json` is clamped to 3 with a warning.
* `tool_roots[]` (optional) — the extension's tool-root directories, plugin-relative, resolved
  inside the install path. They feed the one resolver `tool_find_roots_extension_rows()`
  (`clacoto_stats_plugin_tool_roots()` is its flat projection): the **search** puts these floors
  between the project and the layer, so a plugin's tools are findable by `cct find`, and the
  report's **origin** classifier attributes a tool launched from an extension to the *extension*
  — even under the hook interpreter where `clacoto.extensions` entry points are likewise absent.
  Only the **newest installed record** of a plugin contributes its roots (the cache keeps old
  versions; they declare the same namespaces, stale).
* The base reads the sidecar only for a plugin that is **enabled** in the Claude Code settings and
  whose manifest **depends on clacoto** (the same gates as the plugin floors, the core registry helpers). A
  missing, broken or wrong-contract file declares nothing — failure-soft. The base names no
  extension: it walks the installed-plugin registry and reads whatever sidecar each enabled,
  clacoto-dependent plugin carries.

**Naming rules for extension authors.**

* A section `id` is unique across the whole report (it is the menu anchor and the dedupe key); the
  sidecar `name` mirrors the entry-point name. Two extensions must not share an id.
* Address modules by their **current** package name. The origin classifier peels a historical
  graduation prefix (e.g. `claude_.session.*` → the session extension's `session.*`) and matches
  the extension's declared tool roots, so a renamed/graduated tool still reads as *extension*.
* Tool display labels collapse a repeated module-path segment (`logs_.logs_` → `logs_`); the full
  id stays the item key and rides in the tooltip — keep ids stable, the label is cosmetic.
* A KPI that is a **ratio** must say what it is a ratio of (and whether it can exceed 100%); an
  accumulated saving against one window's quota is labelled as such, not shown as a bare percent.

The widget vocabulary (`kpi`, `timeseries`, `bar`, `table`, `list`, `funnel`, `searchlog`,
`gaps`) and the
semantic colour tokens live in the dashboard's one layout
(`clacoto_dashboard/report_/assets/tool_report.html`); a widget spec
names a **meaning** (e.g. a series `kind: "failure"`), the renderer picks the token — so a new
section inherits the palette without naming colours. The base only **discovers and folds**; it
names no extension. Reading the stores and shaping the buckets is the extension's side.

### 3.6 Paths and ports — the channel ledger (implemented)

Rule 9 says a file on disk or an HTTP port is a dependency like an import: one owner declares
the name, consumers ask. The ledger is `clacoto_tools.config_.config_channel`; the guard is
`clacoto.clacoto.code_.code_channel`, run as the precheck `channels` line. No extension name
lives in either: the guard judges whatever is **declared**, and a declaration reaches it three
ways —

* **the base ledger**: `CONFIG_CHANNELS` names the layer's state folders (journal, report cache,
  config home); an env row whose name ends in `PORT` and whose default is digits declares a
  port, and a `~/…` path default declares a path — one place holds the value, the `owner` column
  says who answers for it (`docs/env_registry.md` stays the same one registry for names).
* **the repo declaration file** (§3.4): an extension's `.clacoto/env.json` is read by the same
  derivation — declaring `CLACOTO_<DOMAIN>_PORT` with a default *is* declaring the port channel —
  and the file may also be an object `{"vars": [...], "channels": [...]}`, the explicit rows
  being `{"kind": "path"|"port", "name", "purpose", "owner"}`. A plain list keeps declaring
  variables, so every existing file reads unchanged. The pip route is the same `clacoto_env`
  registration carrying a `channels` key.
* **the installed-plugin registry**: a scan of one repository sees the declarations of the other
  plugins on the machine through `installed_plugins.json` (the file already routes the plugin
  floors, §2.1) — read-only, failure-soft, self skipped. A plugin that declared nothing still
  owns its state folder: the first folder under `~/.cache/<name>/` (or config/state/share) that
  matches an installed plugin is treated as that plugin's channel by shape.

**The verdict is directional, like the rules themselves.** Inside the base: a universal-tool
file naming a core-owned path is the non-import twin of the tool→core import reach (rule 2); a
plugin repo naming a core folder of the base is rule 3/9 (ask, don't copy); the base naming a
plugin's folder is rule 6; plugin↔plugin is rule 5. Tool-owned folders are shared ground —
rules 1–3 let everyone use tools. The ledger files themselves are exempt by design: the registry
is exactly the one place where every layer's names live **as data**, and a declaration is not a
consumer hard-coding; anywhere else the literal is a finding — `stop` on a new/changed line,
`look` on existing debt (the `code_deps` split). A deliberate foreign literal (a test pinning
another layer's wire format) carries a `# channel-owner: why` mark on its line and stays visible
in the source instead of hidden in an allow-file.

### 3.7 Deprecated names — rows registered in the plugin's own repo (implemented)

An extension that ships a deprecated name (an env fallback, a re-export, a constant it still
answers to) registers a row for it **in its own repository**, through the base's one alias
shape: `clacoto.clacoto.clacoto_alias.DeprecatedAlias` with its kind vocabulary
`CLACOTO_ALIAS_KINDS` — both frozen surface names (§4.1), so the import rides the public face
(§1, §5). The row carries the old name, its replacement, a `kind` from `CLACOTO_ALIAS_KINDS`,
a `where` relative to the **plugin's** root, the date the rename landed (`since`), the date past
which the bridge may go (`remove_after`) and a `note` naming the removal event — the same
columns `docs/alias_registry.md` shows for the base's own rows. The registration lives beside
the code that reads the old name, the way an extension declares its variables next to its tools
(§3.4):

```python
# the plugin's extension module
from clacoto.clacoto.clacoto_alias import DeprecatedAlias

def extension_alias_rows():
    """The deprecated names this plugin still answers for (§3.7)."""
    return (DeprecatedAlias('OLD_ENV_NAME', 'NEW_ENV_NAME', 'env-var',
                            'hooks/.../gate_x.py:76', '2026-12-12', '2027-02-15',
                            'remove once the host settings drop the old key'),)
```

**Who holds the row.** Rule 6 keeps every plugin name out of the base's registry — a folded
foreign row would also break the base's own gates: the precheck `alias` check resolves each
row's `where` against the checked-out tree and walls each passed `remove_after`, so a plugin
path in the list would stop the base over another repository's debt. The base's readers
(`clacoto_alias_rows`, `clacoto_alias_expired`) and the generated page therefore stay the base
registry alone — identical with or without an extension installed, as `docs/env_registry.md`
is (§3.4). The **plugin's own suite** holds its registry to the same properties: a valid
`DeprecatedAlias` shape, a `kind` from the base's vocabulary, a `where` that still names a live
line in the plugin's tree, and a `remove_after` that has not passed (the wall, judged at test
time). The first registered row is `clacoto-patterns`' `CLACOTO_PLUGIN_DESIGN_REVIEW`.

**No discovery hook yet, deliberately.** An entry-point group would let the base fold these
rows into `clacoto_alias_of` at run time — but nothing is pip-installed on this machine's
runtimes (the install bridge of §3.1 is a pending event), so a hook would read an empty list
while adding a schema to hold. The row *shape* is the stable seam: when a real reader arrives,
the group and the fold land then, and no plugin rewrite follows.

## 4. Versioning: per-repo semver, one API level

The owner's decision (18.12): **each repository carries its own version number**;
compatibility across the ecosystem is checked by the base's **API level**, not by comparing
the repositories' versions.

**Semver per repo.**

* Every repo declares its version in `pyproject.toml` (`[project] version`) and — for a
  plugin repo — `.claude-plugin/plugin.json` (`version`), **kept equal**: the precheck
  `plugin` check stops a difference, and the suite holds the base's three declarations
  (pyproject, manifest, the `CLACOTO_BASE_VERSION` checkout constant in
  `clacoto_extensions`) equal. The base exposes its version once:
  `importlib.metadata.version("clacoto")` for a pip install, the constant for the
  submodule/checkout mode.
* The bump cannot be forgotten: `deploy_integrate --land` bumps the PATCH in every declared
  place after the fast-forward (`deploy_.deploy_version`), regenerates the layer's generated
  docs (the About page renders the base version), commits the bump with the profile identity
  (`release: vX.Y.Z`) and tags `vX.Y.Z` **locally**. `--no-bump` opts out; a landing that
  brought no commits does not bump; a repo that declares no version skips; nothing is pushed.
* `cct status` (`clacoto.clacoto.clacoto_versions`) prints the installed version and API
  level of the base and every extension on this machine — read-only — and flags mismatches.
  The second line names the universal tools half: it carries the installed `clacoto-tools`
  version and the range the core declares (`clacoto-tools>=1.0,<2`); an installed pair outside
  that range counts as a mismatch, and a missing tools distribution is reported as missing.

**The API level.**

* The base exports one integer from one public place:
  `clacoto.clacoto.clacoto_api.CLACOTO_API_LEVEL`.
* **Bump rule.** The level moves up by one when the public seam changes: a frozen public
  name (§4.1) is added, removed or renamed, or a frozen name's signature or guaranteed
  behaviour changes in a way an extension can notice. A bug fix or an internal refactor does
  not move it. The level never goes down.
* The names list and the level move together: the precheck `api` gate stops a change that
  edits `CLACOTO_API_NAMES` without bumping the level (and a level that went down); the
  suite holds every frozen name to a live address; the `api-names` docs block (§4.1) renders
  both from the code.
* An extension declares the minimal level it needs — **`min_api_level` in its registration
  is the canonical place** (the same dict that already carries `min_base_version`; a
  plugin-mode plugin that is never pip-installed carries the same block in its manifest's
  `clacoto` field, the §3.1 fallback). At session start its existing SessionStart hook checks
  it through the base helper:

  ```python
  from clacoto.clacoto.clacoto_api import clacoto_api_check
  line = clacoto_api_check(MIN_API_LEVEL, 'my-extension')
  if line:
      print(line)      # one clear line: what to update — never a crash, never silence
  ```

* On discovery the base skips an extension whose `min_api_level` exceeds the installed level
  (or whose `min_base_version` exceeds the installed version) — degrade, don't crash, exactly
  like a missing extension. The skip is never silent: `clacoto_extensions_report()` keeps the
  reason, and `cct status` prints it.
* The `contract` field versions the *registration schema* independently so the shape can
  evolve without breaking old readers. The `usage_signals` schema version
  (`TOOL_USAGE_SIGNALS_VERSION`) and the decisions-report version
  (`TOOL_USAGE_DECISIONS_VERSION`) remain the compatibility handshake for contributed
  signals (§3.3).
* Base public-surface stability follows `docs/clacoto.md`: extend with defaulted parameters,
  never rename/reorder/delete a public function an extension may call.

### 4.1 The frozen plugin-facing surface (session machinery)

The Claude-session machinery has graduated: the `claude_/session` package (all of it except
one module), the three session hooks and the panel's core entries travelled into a session
extension plugin. What the plugin and the harness extensions may import from the base is
frozen in `CLACOTO_API_NAMES` (`clacoto.clacoto.clacoto_api`) — the stability rule above
applies to every name below. The table and the level render from the code; a change to the
list without a level bump is a precheck stop.

<!-- generated:api-names -->
API level: **20**.

| Name | Address |
|---|---|
| `CLACOTO_ALIAS_KINDS` | `clacoto.clacoto.clacoto_alias` |
| `DeprecatedAlias` | `clacoto.clacoto.clacoto_alias` |
| `CLACOTO_API_LEVEL` | `clacoto.clacoto.clacoto_api` |
| `CLACOTO_API_NAMES` | `clacoto.clacoto.clacoto_api` |
| `clacoto_api_check` | `clacoto.clacoto.clacoto_api` |
| `CLACOTO_EXTENSIONS_GROUP` | `clacoto.clacoto.clacoto_extensions` |
| `CLACOTO_EXTENSIONS_CONTRACT` | `clacoto.clacoto.clacoto_extensions` |
| `CLACOTO_BASE_VERSION` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions_tool_roots` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_extensions_report` | `clacoto.clacoto.clacoto_extensions` |
| `clacoto_machine_stamp` | `clacoto.clacoto.clacoto_machine` |
| `clacoto_machine_refresh` | `clacoto.clacoto.clacoto_machine` |
| `CLACOTO_REPORT_ACTIONS` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_action` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_actions` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_default_interval` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_live_example` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_memory_edit` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_memory_forget` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_model` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_model_cached` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_page_refresh_s` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_recipe_dismiss` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_recipe_save` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_refresh` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_schema_version` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_result_cases` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_collect` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_contract` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_group_default` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_sections_order_default` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_slots_set` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_summary` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_usage_apply` | `clacoto.clacoto.clacoto_report` |
| `CLACOTO_RETRO_ASK` | `clacoto.clacoto.clacoto_retro` |
| `CLACOTO_RETRO_KEYS` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_extract` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_hash` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_instruction` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_normalize` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_out_instruction` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_retro_parse` | `clacoto.clacoto.clacoto_retro` |
| `clacoto_settings_set` | `clacoto.clacoto.clacoto_settings` |
| `clacoto_settings_state` | `clacoto.clacoto.clacoto_settings` |
| `clacoto_report_dir` | `clacoto.clacoto.clacoto_stats_cache` |
| `CLACOTO_STATS_RENDERER_CONTRACT` | `clacoto.clacoto.clacoto_stats_renderer` |
| `CLACOTO_STATS_RENDERER_GROUP` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer_legacy` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_stats_renderer_page` | `clacoto.clacoto.clacoto_stats_renderer` |
| `clacoto_versions` | `clacoto.clacoto.clacoto_versions` |
| `CLAUDE_SESSION_TRANSCRIPT_ROOT` | `clacoto.claude_.session.claude_session_transcript` |
| `CLAUDE_SESSION_TRANSCRIPT_HOMES` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_path` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_cwd` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_index` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_session_transcript_pass` | `clacoto.claude_.session.claude_session_transcript` |
| `claude_subscription_same` | `clacoto.claude_.session.claude_subscription` |
| `http_guard_token` | `clacoto_tools.http_.http_guard` |
| `http_guard_allow` | `clacoto_tools.http_.http_guard` |
| `tool_find_bench_row_checks` | `clacoto.tool_.tool_find_bench` |
| `tool_find_bench_row_good` | `clacoto.tool_.tool_find_bench` |
| `ToolFindProject` | `clacoto.tool_.tool_find_project` |
| `file_walk_defaults` | `clacoto_tools.file_.file_walk` |
| `image_font_pick_defaults` | `clacoto_tools.image_.image_font_pick` |
| `TOOL_USAGE_FILE` | `clacoto.tool_.tool_usage` |
| `tool_usage_session_counts` | `clacoto.tool_.tool_usage_session` |
| `TOOL_USAGE_SIGNALS_VERSION` | `clacoto.tool_.tool_usage_decisions` |
| `TOOL_USAGE_DECISIONS_VERSION` | `clacoto.tool_.tool_usage_decisions` |
| `tool_retro_signal_records` | `clacoto.tool_.tool_retro_signal` |
| `clacoto_path_bootstrap` | `clacoto_tools.path` |
| `clacoto_path_expand` | `clacoto_tools.path` |
| `text_short` | `clacoto_tools.text_.text_short` |
| `code_dotted_name` | `clacoto.code_.code_dotted` |
| `project_layer_template_render` | `clacoto.project.project_layer_template` |
| `project_layer_template_drift` | `clacoto.project.project_layer_template` |
| `project_layer_template_main` | `clacoto.project.project_layer_template` |
| `tests_plugin_seams_allow_patterns` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_api_mismatch_speaks_one_line` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_card_says_what_the_wiring_says` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_fake_systemctl` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_floors_point_at_the_repository` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_hook_context` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_never_raises_without_base` | `clacoto_tools.tests_.tests_plugin_seams` |
| `tests_plugin_seams_no_base` | `clacoto_tools.tests_.tests_plugin_seams` |
| `file_write_atomic` | `clacoto_tools.file_.file_write_atomic` |
| `clacoto_report_chain_plain` | `clacoto.clacoto.clacoto_report` |
| `clacoto_report_step_parts` | `clacoto.clacoto.clacoto_report` |
| `clacoto_hook_main` | `clacoto.clacoto.clacoto_hook` |
| `commit_pr_retry` | `clacoto.commit_.commit_pr` |
| `commit_pr_gh` | `clacoto.commit_.commit_pr` |
| `systemd_service_install` | `clacoto_tools.systemd_.systemd_service` |
| `clacoto_report_reports_dir` | `clacoto.clacoto.clacoto_report` |
| `docs_about_html` | `clacoto.docs_.docs_about` |
| `docs_about_packaged` | `clacoto.docs_.docs_about` |
| `claude_hook_claude_pid` | `claude_hook.claude_hook` |
| `claude_hook_cli` | `claude_hook.claude_hook` |
| `claude_hook_is_tool` | `claude_hook.claude_hook` |
| `claude_hook_journal_path` | `claude_hook.claude_hook` |
| `claude_hook_tool_calls` | `claude_hook.claude_hook` |
| `claude_hook_transcript_rows` | `claude_hook.claude_hook` |
| `claude_hook_wanted` | `claude_hook.claude_hook` |
| `CLAUDE_HOOK_ARGV_ASSIGN_RE` | `claude_hook.claude_hook_argv` |
| `CLAUDE_HOOK_ARGV_LAUNCHERS` | `claude_hook.claude_hook_argv` |
| `CLAUDE_HOOK_ARGV_SHELLS` | `claude_hook.claude_hook_argv` |
| `claude_hook_argv_c_texts` | `claude_hook.claude_hook_argv` |
| `claude_hook_argv_is_interpreter` | `claude_hook.claude_hook_argv` |
| `claude_hook_argv_split` | `claude_hook.claude_hook_argv` |
| `claude_hook_argv_words` | `claude_hook.claude_hook_argv` |
| `claude_hook_gate_asked` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_forget` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_note` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_noted` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_off` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_remember` | `claude_hook.gate.claude_hook_gate` |
| `claude_hook_gate_spot` | `claude_hook.gate.claude_hook_gate` |
| `CLAUDE_PLUGIN_HOOKS_COMMAND` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_build_from` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_text_from` | `claude_plugin.claude_plugin_hooks` |
| `claude_plugin_hooks_write_from` | `claude_plugin.claude_plugin_hooks` |
| `project_exec` | `clacoto.project.project` |
<!-- /generated:api-names -->

The contracts in detail:

* **Counts.** `{sessionId: {'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {name: N},
  'projects': {project: {name: N}}}}`; a read error is an empty dict, never an exception. The
  answer is cached while the journal keeps its mtime and size; the cached dict is shared —
  callers only read it. The journal's other readers (`tool_usage_session_overall`, the tail
  helpers) stay in the base too; the live-table part (`tool_usage_session_live`, `--live`)
  travelled with the plugin.
* **The usage journal format** (the data contract behind `TOOL_USAGE_FILE`): append-only JSONL,
  one JSON object per line, file mode 0600. The `TOOL_USAGE_FILE` environment variable overrides
  the path, `TOOL_USAGE_OFF=1` turns writing off. Every record carries `t` (epoch seconds, int),
  `kind` (`run` | `find` | `recipe`) and `project` (the project label); a record from an agent
  console carries `session` (the session id), `find`/`run` records carry `cwd`, and a synthetic
  probe/card record carries `synthetic: true` with an `origin` label. By kind: `run` — `name`
  (the module address), `rc` (the return code; absent on hook records), `sec`; `find` — `query`,
  `hits`, `n`, `best`, `weak`; `recipe` — `recipe`, `root`. The writers stay in the base
  (`tool_usage_log`, the Bash hook, the `cct` entry); an extension reads the journal through
  `tool_usage_session_counts` and never writes it.
* **Transcript.** The constants `CLAUDE_SESSION_TRANSCRIPT_ROOT` and
  `CLAUDE_SESSION_TRANSCRIPT_HOMES` (the latter fed by the environment variable of the same
  name) keep their meaning. The module imports only the standard library — it held no edge
  to any module that moved, so nothing in it needed cutting before the graduation.

The session table's truncation helper `claude_session_switch_short(text, limit)` travelled
**with the session plugin**, not with the base (the old private `_claude_session_switch_short`
stays as an alias there). A harness extension's `agent_tip` imports it from the plugin
(`docs/claude_plugin_ext.md` §2).

### 4.2 The machine-piece refresh and pinned dependencies (API level 2)

A `claude plugin update <name>@…` replaces the read-only plugin cache (`${CLAUDE_PLUGIN_ROOT}`)
but leaves the **machine pieces** the plugin installed outside it behind: the status line script,
the systemd user unit, the plugin venv, the DSH bridge hooks file. The lead used to refresh those
by hand after every landing (`clacoto-session update`, a manual `uv pip install` into the dashboard
venvs). Two base mechanics close that gap, both frozen at API level 2:

* **`clacoto_machine_stamp(plugin_root)`** answers a `<version>@<sha12>` stamp of the install — the
  manifest version plus the cache's git HEAD, so even a same-version reinstall (a new commit under
  the same version) reads as new.
* **`clacoto_machine_refresh(plugin_root, stamp_path, refresh=…, command=…, name=…)`** compares that
  stamp with the record stored beside the plugin's data directory and, only when it differs, claims
  the refresh under a lock, writes the new stamp **first** (so the work is attempted at most once per
  version even on a crash), then runs the plugin's own `refresh` callable synchronously or spawns a
  detached `command` for the slow half. A failure is recorded and spoken as one line, never raised,
  and is not retried until the version moves again.

The base owns the stamp/claim/once mechanic and names no extension; **what** to refresh is the
extension's side, passed in as `refresh` or `command`. Each extension's SessionStart hook calls
`clacoto_api_check(min_api_level, name)` (one clear line on a base mismatch, never a crash) and then
`clacoto_machine_refresh` with its own installer: the session refreshes the status line and unit and
backgrounds the venv update; the dashboard keeps its unit current and backgrounds the package
reinstall into the machine venvs; the DSH bridge re-runs `hooks-sync`; the patterns domain installs
no machine pieces, so it speaks the API line alone. An older base without `clacoto_machine` degrades
to the API line — the refresh arrives with the base update. The `statusLine` setting in
`~/.claude/settings.json` is never touched by a refresh (its `refreshInterval` stays as the lead set it).

**Pinned dependencies.** Every venv rebuild used to pull new versions (`>=` floors, no `==`). Each
repository that has dependencies now commits a `uv.lock` and a `requirements-pinned.txt` exported
from it (`uv export --no-emit-project --no-hashes --format requirements-txt`, plus `--extra` /
`--no-emit-package` as the venv needs). The installer paths install **from the export**, not the
floors: the base plugin-data venv, the session venv update, the dashboard machine venvs. The base
plugin-data venv is re-synced on every plugin version change (its stamp is
`<version>@<sha256 of requirements-pinned.txt>`) and the sync verifies `import clacoto_tools` and
the alias `import clacoto.text_` before recording success; a failure degrades to one line with the
fix command instead of a traceback. The
precheck `lock` gate (`deploy_.deploy_lock`) holds the pin honest — a dependency declaration that
changed without the lock being regenerated is a `stop`, and a lock that changed without the export
being refreshed is a `stop` too. Regenerate both with `python -m clacoto.deploy_.deploy_lock`.

### 4.3 The report seam (API level 3)

The dashboard page and the base meet at exactly two public places, both frozen at API level 3.

* **Renderer discovery, base → page.** `clacoto.clacoto.clacoto_stats_renderer` discovers the
  installed page renderer through the entry-point group `clacoto.stats_renderer`, or through the
  sidecar `.clacoto/stats_renderer.json` of an enabled plugin root (the same install-discovery
  the report sections use). A registration is `{contract, page, legacy, cli}` — a page writer
  `page(model, path)`, a legacy card renderer `legacy(data)`, a console-script name `cli` used
  only when the plugin's modules cannot be imported; a bare callable means the page writer.
  Nothing registered, every seam answers `''` and the caller prints one clear hint. The base
  names no extension while discovering — the group and the sidecar carry the name, not `tool_stats`.
* **The report facade, page → base.** `clacoto.clacoto.clacoto_report` is the one module a
  dashboard-style extension imports for data and actions: `clacoto_report_model(...)` answers
  the versioned model with the base's own acquisition rule (filtered collects fresh; the
  machine-wide shape answers from the stable cache), `clacoto_report_reports_dir()`,
  `clacoto_report_schema_version()`, the section contract, and the **fixed action API** —
  named functions (`clacoto_report_recipe_save/recipe_dismiss/usage_apply/memory_forget/
  memory_edit/slots_set/decision_decide`) plus `clacoto_report_action(name, …)` dispatching
  through an explicit table, never a composed-name lookup. Every action answers `{ok, message, path}`, failure-soft.
  A dashboard declares `CLACOTO_DASHBOARD_MIN_API_LEVEL = 3`; on an older base every page and
  action degrades to the one `clacoto_api_check` line instead of importing internals.

## 5. Mechanical guards

Two guards make the rule enforceable, not aspirational:

1. **`code_deps`: the base never references a domain package.** `code_deps` already builds
   the namespace graph and enforces the inward core/tools boundary (`code_deps_layers`).
   The outward companion `code_deps_domains` (`cct code_deps . --domains`) judges every edge
   **into** a domain package (§6): a base core or universal package reaching a domain package
   is a finding — `stop` when its line is new or changed in the diff, `look` on existing debt
   (the `code_lint` stop/look split). Domain → base is fine; domain → another domain is `look`
   (cross-domain debt, never blocks). The graph keeps domain subpackages unfolded
   (`code_deps_graph(..., keep=code_domain_keep())`) so an edge into one is seen
   instead of folded into the parent namespace. Test files are excluded as sources
   (`code_deps_is_test`): the boundary measures **production** references, and a test naming a
   domain to exercise the classifier or the guard is not architectural debt — the same stance
   the graduation report takes for modules and functions. The CLI exit code is the `stop`
   count, so a base edit that reaches outward fails CI. The seam allowlist
   (`code_deps_allow.txt`) stays reserved for the inward `usage_signals` seam; base → domain
   debt is never allow-listed into invisibility.
2. **The base manifest and packaging name no extension.** `tests/clacoto_ecosystem_test.py`
   asserts the base `.claude-plugin/plugin.json` carries **no `dependencies` field** (a base
   dependency would be a cycle), that no requirements file or `pyproject.toml` declares a
   `clacoto-<domain>` distribution, and that neither the domain declaration nor the discovery
   module hard-codes an extension name.

Together: guard 1 catches code references, guard 2 catches manifest/packaging references.

## 6. Domain marking, incubation and graduation

A domain is marked in **one place**: `clacoto.clacoto.code_.code_domain.CODE_DOMAINS` —
domain → its packages (paths under the floor, a whole package or a `pkg/sub` subpackage),
its skills and its hooks. Every domain the base has incubated has graduated, so the
declaration is currently empty (`CODE_DOMAINS = {}`); a marked declaration has this shape —
the first domain's, before it moved out:

```python
CODE_DOMAINS = {
    'patterns': {
        'packages': ('code_/map', 'code_/pattern', 'html_', 'css_', 'font_'),
        'skills': ('code-map',),
        'hooks': (),
    },
}
```

The boundary rule (§5) and the graduation report both read this declaration, so a package is
marked once and judged everywhere. The declaration names domains and their in-base
packages/skills/hooks only — never an extension plugin.

**Graduation report** — `cct code_deps . --domains` (or `python -m
clacoto.clacoto.code_.code_graduation .`). Per domain it measures:

* **modules** and **public functions** (the catalog inventory, tests excluded);
* **live runs** in the usage journal (`cct usage` data; synthetic probe records dropped);
* its **own skills and hooks** that travel with it;
* **edges to the rest of the base**: base → domain (must reach zero), domain → base (fine),
  and cross-domain (debt to cut or co-locate).

The verdict is **READY** only when the base → domain site count is zero and both thresholds
are met; the thresholds are constants in `code_domain`:

```python
CODE_DOMAIN_GRADUATION_MIN_FUNCTIONS = 20   # enough tools to justify a plugin
CODE_DOMAIN_GRADUATION_MIN_RUNS = 10        # real usage in the journal
```

A ready domain is also surfaced as a one-line candidate in the tool-decisions report
(`cct usage --decisions`, shown from the layer checkout where graduation is actionable);
the line names the domain, never an extension plugin.

**The first graduation is done.** Before the move, the report measured the `patterns`
domain at 17 modules, 47 public functions, 161 live runs, its `code-map` skill and 0
base → domain sites — READY. The former blocker — the universal `image_` reading `font_`
(`image_film.py`, lazy) — was cut first: the caption font picker is universal image-rendering
groundwork, so it moved into the base as `image_/image_font_pick.py` (`image_font_pick`,
`image_font_pick_covers`), and `image_film` reads it there; the compatibility re-export at
the old address travelled out with the package. With the declaration empty (above) the
report and the boundary name no domain, and `cct code_deps . --domains` prints an empty,
clean report — the machinery stays for the next domain to incubate. (Test-file sites are
excluded from these counts — they exercise the domain machinery, they are not architectural
debt.)

**Incubation/graduation principle.** A domain grows inside the base until it has enough
tools and real usage; then it graduates into an extension plugin that depends on the base
and declares a minimal base version (§4). Graduation moves a domain out — it does not wire
one in: the base never depends on, imports or names the graduated extension.

## 7. Migration checklist (per domain)

1. Cut every **base → domain** production edge to zero (`cct code_deps . --domains`),
   refactoring the base feature that called it (e.g. `image_` → `font_`).
2. Move or genericize test/nominal references so no base test names the domain's future
   extension.
3. Split mixed packages internally first (a core package's domain subpackage, e.g.
   `code_/map` + `code_/pattern`, is kept unfolded by the graph and travels as a unit).
4. Register the extension's tool root (§3.1), floors, skills and `usage_signals`; declare
   `min_base_version` (§4) and the variables its tools read (§3.4); give every deprecated name
   it still answers a row in its own repo (§3.7).
5. Run `cct code_deps . --domains` — the base → domain boundary must be clean; run the
   manifest guard (`tests/clacoto_ecosystem_test.py`).
6. The domain's skills and hooks travel with it; the base keeps only its core skills.

## 8. What to read nearby

| Question | File |
|---|---|
| The layer's own rules / public-surface caution | `docs/clacoto.md` |
| Extension points (session/hook) | `docs/claude_plugin_ext.md` |
| The plugin installation / floors / venv | `docs/plugin.md` |
| The core/tools boundary tool and the domain rule | `src/clacoto/clacoto/code_/code_deps.py` |
| The domain declaration and thresholds | `src/clacoto/clacoto/code_/code_domain.py` |
| The graduation report | `src/clacoto/clacoto/code_/code_graduation.py` |
| Extension discovery (entry points) | `src/clacoto/clacoto/clacoto_extensions.py` |
| Report-section discovery (entry points) | `src/clacoto/clacoto/clacoto_stats_sections.py` |
| `usage_signals` / tool decisions | `docs/project_tools.md`, `tool_usage_decisions.py` |
| The deprecated-alias registry and the plugin-side rows (§3.7) | `src/clacoto/clacoto/clacoto_alias.py`, `docs/alias_registry.md` |
