"""
Extension report sections: the base discovers installed sections and folds them into `cct stats`.

Search: discover stats report sections, entry point report sections, extension section collect,
stats section unavailable degrade, time-boxed section collect.
Documentation: clacoto_report

The dependency rule is base ← extensions (`docs/rule/ecosystem.md`): an extension may read the base,
the base never reads an extension. So the base does not name, import or depend on any extension —
it **discovers** whatever is installed through the standard Python entry-point group
`clacoto.stats_sections` and folds each section's per-day buckets into the report model
(`tool_.tool_stats.tool_stats_model`). No registry file, no environment variable, no hardcoded
extension name lives here. This mirrors `clacoto_extensions` (the tool-root seam) one-for-one:
same failure-soft discipline, same versioned contract, same entry-point discovery.

An extension ships an importable package with one entry point per section:

    [project.entry-points."clacoto.stats_sections"]
    my_section = "my_extension.stats:section"

resolving to a registration dict (contract 1), or a callable returning one:

    section = {
        "contract": 1,
        "id": "subagents",                 # unique section id (the menu anchor)
        "title": "Subagents",              # the menu / heading caption
        "description": "Cards the robot agents ran",  # one-line page summary (optional)
        "group": "Extensions",             # the menu group heading
        "order": 9,                        # sort order within the report (base sections are 1..12)
        "collect": collect,                # callable(window) -> {"data": {...}, "items": {...}}
        "widgets": [ ... ],                # render specs in the report's fixed widget vocabulary
        "containers": [                    # optional default containers (see below)
            {"id": "charts", "title": "", "w": 6, "blocks": ["runs_day", "fail_tools"]}
        ],
    }

`description` is optional: the dashboard shows it, muted, next to the page title (the line the
`Reset layout` button left, owner 19.12). A registration that names none renders the title alone.

A widget spec may carry `"hidden": true` to declare a pre-made block hidden by default. The dashboard
still receives the block in the model (its data is never deleted) and lists it under the page menu's
**Add block**; the viewer can show it and the choice persists in that browser's layout store. The
field is optional and additive inside the version 1 contract, so a widget without it is visible by
default exactly as before.

A section may declare `"containers"` — the default page-constructor containers, in display order:
`[{id, title, w, blocks}]`. `id` is unique, `w` is the width in the 12-column grid (default 12,
clamped 1..12), `blocks` names widget ids of the same section. An empty `title` means a titleless
container: the frame, menu and resize handle stay, only the header row is absent. The dashboard
starts the page from these containers and keeps every viewer change (hide, move, resize, rename)
in its layout store; the model itself stays the default. The base's own sections declare their
areas this way, so the base ships today's layout as the default. `containers` is optional and
additive inside contract 1 — an older registration without it still renders with the renderer's
kind fallback.

`collect(window)` reads the extension's own stores and returns the section's per-day buckets in the
report model's shapes: `data[day][project]` holds the day's numeric metrics (`day` is `YYYY-MM-DD`),
`items` the static item metadata a `table`/`list`/`funnel` widget reads. `window` carries
`{since, until, days, now, project, root}` so the section filters to the same interval and project
as the base, and `project_of(folder)`, the report's own rule that names the project of a folder. The widget vocabulary (`kpi`, `timeseries`, `bar`, `table`, `list`, `funnel`) is the
discovered report page's one layout (the `clacoto.stats_renderer` page's `tool_report.html`); a
section is data + widget specs, never template code, so a new section inherits the layout, the
interval switch, the comparison and the project filter for free.

Discovery has TWO sources, because an extension has two installation modes (`docs/rule/extension_sections.md` §3): a pip dist registers the entry-point group above, while a Claude Code plugin install is a
git cache copy with NO registered entry points — there the hourly self-refresh (the hook
interpreter) would silently lose every extension section. The second source is a committed
**sidecar** at the plugin root, `.clacoto/stats_sections.json`:

    {"contract": 1,
     "sections": [{"name": "subagents", "path": "scripts",
                   "module": "my_extension.stats_sections", "factory": "subagents"}],
     "tool_roots": ["scripts"],
     "usage_signals": [{"name": "retro", "path": "scripts",
                        "module": "my_extension.retro", "factory": "usage_signals"}],
     "retro_channels": [{"name": "my-agent", "tool": "Bash",
                         "out": "^my-agent ask", "in": "^my-agent wait"}],
     "console_scripts": ["my-agent"]}

`path` is a plugin-relative directory added to `sys.path` for the import (it must stay inside the
plugin); `module`/`factory` name the same registration object the entry point resolves to. The
optional `tool_roots` (plugin-relative) declare the extension's tool roots for the same plugin
mode — `clacoto_stats_plugin_tool_root_rows` serves them to the one extension-root resolver
(`tool_.tool_find_roots.tool_find_roots_extension_rows`), which the search floors and the stats
origin classification share; only the newest installed record of a plugin contributes. The
optional `usage_signals` rows are the plugin-mode half of the one contributed-signal resolver
(`clacoto_extensions.clacoto_extensions_usage_signal_providers`, `docs/rule/extension_contract.md` §4); each names a
callable `usage_signals() -> list` of signal records. The optional `retro_channels` rows are
channel dicts in the `retro.channels` shape; the core retro reader
(`clacoto.clacoto.clacoto_retro._clacoto_retro_channels_get`) merges them with the owner
setting, so a plugin-mode install catches its answers without a Settings edit. The optional
`console_scripts` rows are the bare command names the plugin owns (the bin entries callable from
any cwd); the one name resolver `clacoto_extensions.clacoto_extensions_cli_names` hands them to
the Bash run detector (`tool_.tool_usage_bash`) and the stats origin split, so a plugin CLI run
called from Bash is counted as that plugin's tool run. Only
ENABLED installed plugins are read (the `clacoto_tools.path` settings decision, the same one the plugin
floors use). Entry points win a duplicate section id; the sidecar fills what they cannot see.

Every normalized registration carries a `plugin` — the distribution name it was discovered under
(the entry point's dist, the sidecar's plugin registry name). The report menu folds a plugin's
sections under that real name (the dashboard's Plugins levels); the base and the renderer name no
plugin, the name rides the data.

The same discovery serves the base's Retro section through the entry-point group
`clacoto.retro_sources`: a point (or a `retro_sources` row of the same sidecar) resolves to a
callable `collect(window) -> list` of retro records, each `{ts, project, session, card, source,
items}` — the shape a tool's own retrospective keeps. `clacoto_retro_sources(window)` calls every
source time-boxed and failure-soft and returns the normalized records; `tool_.tool_stats_retro`
merges them with the base's session rows into one ranked candidate list. The base names no
extension: no sources installed, the section rides on the session rows alone.

Discovery and collection are failure-soft (the `claude_plugin_ext` rule): a missing, broken or
throwing entry point degrades to "not present"; a section whose `collect` raises, returns a wrong
shape, or runs past `CLACOTO_STATS_SECTION_TIMEOUT_S` degrades to ONE "unavailable" line naming the
error class — it never breaks the report. The collect runs in a daemon thread joined with a timeout
so a slow store (a live host call) cannot hang the report; the timed-out thread is abandoned. A
sidecar import + factory call is time-boxed the same way. The registration schema is versioned by
`contract` independently of the base version.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_stats_sections   # what is discovered
"""
import importlib
import importlib.metadata
import json
import os
import sys
import threading
from pathlib import Path

# The standard entry-point group an extension declares its report sections under.
CLACOTO_STATS_SECTIONS_GROUP = 'clacoto.stats_sections'
# The registration-schema version this reader understands.
CLACOTO_STATS_SECTIONS_CONTRACT = 1
# How long one section's collect may run before it degrades to "unavailable" (seconds).
CLACOTO_STATS_SECTION_TIMEOUT_S = 3.0
# The menu group a section lands in when its registration names none.
CLACOTO_STATS_SECTIONS_GROUP_DEFAULT = 'Extensions'
# The sort order a section lands at when its registration names none (after the base sections).
CLACOTO_STATS_SECTIONS_ORDER_DEFAULT = 100
# The plugin-root sidecar a Claude Code plugin install declares its sections in (no pip dist,
# no entry points there): `{"contract": 1, "sections": [{name, path, module, factory}], ...}`.
CLACOTO_STATS_SECTIONS_SIDECAR = os.path.join('.clacoto', 'stats_sections.json')
# The standard entry-point group an extension contributes its retro records under (the base's
# Retro section merges them with its own session rows — `tool_.tool_stats_retro`). A point
# resolves to a callable `collect(window) -> list` of records, each
# `{ts, project, session, card, source, items}`; the sidecar declares the same callables for the
# plugin mode as `retro_sources` rows of the stats sidecar file. The base names no extension:
# no sources installed, the Retro section rides on the session rows alone.
CLACOTO_RETRO_SOURCES_GROUP = 'clacoto.retro_sources'


def clacoto_stats_sections() -> list:
    """Installed report sections as normalized registrations: entry points first, plugin sidecars second.

    Search: list stats report sections, discover extension sections, section registrations,
    plugin sidecar sections.

    Returns:
        list: one dict per usable section — `{id, title, description, group, order, plugin,
        contract, collect, widgets}`. `plugin` is the distribution name the registration was
        discovered under (the
        entry point's dist, the sidecar's plugin registry name; empty when metadata cannot answer)
        — the report menu folds a plugin's sections under its real name. A broken entry point, an
        unknown contract, a non-callable `collect`, an empty widget list or a duplicate id drops
        the registration — failure-soft, never an exception. Entry points win a duplicate id over
        the plugin sidecars (the pip mode is the canonical registration).
    """
    out, seen = [], set()
    try:
        points = importlib.metadata.entry_points(group=CLACOTO_STATS_SECTIONS_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        points = []
    for point in points:
        registration = _load(point)
        if registration is None:
            continue
        norm = _normalize(registration, point.name, _point_plugin(point))
        if norm is None or norm['id'] in seen:
            continue
        seen.add(norm['id'])
        out.append(norm)
    for norm in _plugin_sidecar_sections():
        if norm['id'] in seen:
            continue
        seen.add(norm['id'])
        out.append(norm)
    return out


def clacoto_stats_plugin_tool_root_rows() -> list:
    """`(tool root, plugin name)` rows the installed enabled plugins declare in their sidecar (plugin mode).

    Search: plugin tool root rows, which plugin declares a tool root, extension tool roots plugin
    mode, newest installed plugin version roots.

    The optional `tool_roots` of `.clacoto/stats_sections.json` — plugin-relative directories,
    resolved inside the install path (the same containment check as the sidecar sections). They
    mirror the `clacoto.extensions` entry-point tool roots for a plugin that is never pip-installed,
    so the shared resolver `tool_.tool_find_roots.tool_find_roots_extension_rows` (the search's
    floors AND the stats origin classification) sees the extension's namespaces under the hook
    interpreter too. Only the NEWEST installed record of a plugin contributes (the cache keeps old
    versions; they declare the same namespaces, stale). Failure-soft: a missing/broken sidecar
    contributes nothing; the base names no plugin — the registry does.

    Returns:
        list[tuple[Path, str]]: existing root directories with the registry name of their plugin,
        deduplicated by real path, in registry order.
    """
    out, seen = [], set()
    newest = _plugin_newest_installs()
    for name, install, data in _plugin_sidecars():
        if newest and newest.get(name, install) != install:
            continue                     # a stale record of a plugin the registry lists newer
        for rel in data.get('tool_roots') or []:
            floor = _sidecar_inside(install, rel)
            if floor is None or not floor.is_dir():
                continue
            key = os.path.realpath(str(floor))
            if key not in seen:
                seen.add(key)
                out.append((floor, name))
    return out


def clacoto_stats_plugin_tool_roots() -> list:
    """The plugin-mode tool roots, flat paths — the rows above without the names.

    Search: plugin tool roots from sidecar, stats origin roots.

    Returns:
        list[str]: absolute existing directories, deduplicated, in registry order.
    """
    return [str(floor) for floor, _name in clacoto_stats_plugin_tool_root_rows()]


def clacoto_stats_plugin_console_scripts() -> list:
    """`(command name, plugin name)` rows the installed enabled plugins declare in their sidecar (plugin mode).

    Search: plugin console scripts sidecar, which plugin declares a CLI name, console names
    plugin mode, bin command ownership plugin.

    The optional `console_scripts` of `.clacoto/stats_sections.json` — bare command names the
    plugin owns, the same declaration the `clacoto.extensions` entry point carries for a pip
    install. The plugin's entry often lives OUTSIDE any venv (the machine resolver of 16.12,
    `~/.local/bin/toy-board`), so no path rule can name its owner — the declaration does. The
    one resolver `clacoto_extensions.clacoto_extensions_cli_names` merges both routes for the Bash
    run detector (`tool_.tool_usage_bash`) and the stats origin split. Read newest-install-only,
    like the tool roots; failure-soft, and the base names no plugin — the registry does.

    Returns:
        list[tuple[str, str]]: command name with the registry name of its plugin, deduplicated
        by name, in registry order.
    """
    out, seen = [], set()
    newest = _plugin_newest_installs()
    for name, install, data in _plugin_sidecars():
        if newest and newest.get(name, install) != install:
            continue                     # a stale record of a plugin the registry lists newer
        for row in data.get('console_scripts') or []:
            cli = row.strip() if isinstance(row, str) else ''
            if cli and cli not in seen:
                seen.add(cli)
                out.append((cli, name))
    return out


def clacoto_stats_plugin_usage_signals() -> list:
    """`(name, ref, callable, error)` rows for every sidecar `usage_signals` row of an enabled plugin.

    Search: plugin usage signals sidecar, signals provider plugin mode, sidecar module factory signals.

    The plugin-mode half of the one provider resolver
    (`clacoto_extensions.clacoto_extensions_usage_signal_providers`, `docs/rule/extension_contract.md` §4): a sidecar
    row `{"name", "path", "module", "factory"}` names the provider the same way a
    `retro_sources` row names its collect — the callable `usage_signals() -> list` of contributed
    records. Resolution is failure-soft per row (a broken import answers with the row and its
    error string, never a crash); the rows are read newest-install-only, like the tool roots.
    """
    out = []
    newest = _plugin_newest_installs()
    for plugin, install, data in _plugin_sidecars():
        if newest and newest.get(plugin, install) != install:
            continue                     # a stale record of a plugin the registry lists newer
        for row in data.get('usage_signals') or []:
            if not isinstance(row, dict):
                continue
            module = str(row.get('module') or '').strip()
            factory = str(row.get('factory') or '').strip()
            if not module or not factory:
                continue
            name = str(row.get('name') or plugin or '').strip()
            ref = f'{module}:{factory}'
            call, error = _sidecar_source(install, row)
            out.append((name, ref, call, error))
    return out


def clacoto_stats_sections_collect(window: dict, registrations: list | None = None) -> list:
    """Every discovered section as a report-model section, collected time-boxed and failure-soft.

    Search: collect extension report sections, fold sections into the stats model, unavailable section.

    Args:
        window: `{since, until, days, now, project, root}` — the interval/project the base collected.
        registrations: ready normalized registrations (tests); empty — discovered via entry points.

    Returns:
        list: one `{id, title, description, group, order, plugin, data, items, widgets}` per
        section (plus `containers` when the registration declares them), in discovery order,
        deduplicated by id (first wins). A section whose collect raises, returns
        a wrong shape or overruns the timeout becomes ONE "unavailable" line naming the error
        class — never a crash, never a broken report.
    """
    regs = clacoto_stats_sections() if registrations is None else registrations
    out, seen = [], set()
    for reg in regs:
        if reg['id'] in seen:
            continue
        seen.add(reg['id'])
        out.append(_collect_section(reg, window))
    return out


def clacoto_retro_sources(window: dict) -> list:
    """The retro records installed extensions contribute (group `clacoto.retro_sources`).

    Search: discover extension retro records, retro sources entry point, plugin retro contribution.

    Each point — and each `retro_sources` row of the plugins' `.clacoto/stats_sections.json`
    sidecar (the plugin mode) — resolves to a callable `collect(window) -> list` of records;
    every record is normalized to `{ts, project, session, card, source, items}` and the unusable
    rows drop. A `searched_not_found` or `hand_written` entry may carry `proposed` — a name the
    card chose for the missing tool, `{name, namespace, scope}`: the canonical `<topic>_<matter>`
    of the tool naming rules, the namespace folder of the nearest existing tool, the scope the
    card judged — and the base validates every proposal against the naming rules and the live
    inventories, deriving a name itself where a proposal is absent or fails. Failure-soft like
    the sections: a missing, broken or throwing source contributes nothing — never a crash, never
    a broken report; each collect is time-boxed. The base names no extension: no sources
    installed, the answer is an empty list.

    Args:
        window: `{since, until, days, now, project, root}` — the interval the base collected;
            passed through to each source, which may ignore it (the base filters too).

    Returns:
        list: normalized records in discovery order.
    """
    out = []
    for collect in _retro_source_collects():
        result, _error = _collect_timeboxed(collect, dict(window or {}),
                                            CLACOTO_STATS_SECTION_TIMEOUT_S)
        if not isinstance(result, list):
            continue
        for row in result:
            record = _retro_record(row)
            if record is not None:
                out.append(record)
    return out


def _plugin_retro_channels() -> list:
    """Raw `retro_channels` rows from the newest sidecar of every enabled plugin, failure-soft.

    The retro-config reader validates and dedupes the rows; this helper only walks the same
    enabled, clacoto-dependent, newest-install sidecars as the tool roots and providers.
    """
    out = []
    newest = _plugin_newest_installs()
    for plugin, install, data in _plugin_sidecars():
        if newest and newest.get(plugin, install) != install:
            continue                     # a stale record of a plugin the registry lists newer
        for row in data.get('retro_channels') or []:
            if isinstance(row, dict):
                out.append(row)
    return out




def _retro_source_collects() -> list:
    """The retro-source callables: entry points first, plugin sidecars second; broken ones drop."""
    out = []
    try:
        points = importlib.metadata.entry_points(group=CLACOTO_RETRO_SOURCES_GROUP)
    except Exception:  # noqa: BLE001 — no metadata backend: entry-point mode contributes nothing
        points = []
    for point in points:
        try:
            obj = point.load()
        except Exception:  # noqa: BLE001 — a broken extension is "not present", never a crash
            continue
        if callable(obj):
            out.append(obj)
    for _name, install, data in _plugin_sidecars():
        for row in data.get('retro_sources') or []:
            collect = _sidecar_retro_source(install, row)
            if collect is not None:
                out.append(collect)
    return out


def _sidecar_retro_source(install: str, row):
    """One sidecar `retro_sources` row → the collect callable; None — the row is unusable.

    The row names the collect itself (`module` + `factory` attribute), a callable
    `collect(window) -> list` — the same object the entry point resolves to.
    """
    collect, _error = _sidecar_source(install, row)
    return collect


def _sidecar_source(install: str, row):
    """One sidecar provider row → `(callable, error)`; the import runs time-boxed.

    Shared by the retro sources and the usage_signals rows: `{path?, module, factory}` names a
    callable living inside the plugin (the `path` floor is resolved under the install and put on
    `sys.path` for the import). A broken or late row answers `(None, why)` — discovery never
    crashes, and the probe can name the failure.
    """
    if not isinstance(row, dict):
        return None, 'not a dict row'
    module = str(row.get('module') or '').strip()
    factory = str(row.get('factory') or '').strip()
    if not module or not factory:
        return None, 'row names no module/factory'
    floor = _sidecar_inside(install, row.get('path')) if row.get('path') else Path(install).resolve()
    if floor is None or not floor.is_dir():
        return None, 'path escapes the install or is gone'

    def load():
        entry = str(floor)
        if entry not in sys.path:
            sys.path.insert(0, entry)
        return getattr(importlib.import_module(module), factory)

    result, error = _collect_timeboxed(lambda _window: load(), {}, CLACOTO_STATS_SECTION_TIMEOUT_S)
    if error is not None:
        return None, f'{type(error).__name__}: {error}'
    if not callable(result):
        return None, f'{module}:{factory} is not callable'
    return result, ''


def _retro_record(row):
    """One contributed retro record to the fixed shape; a row without a usable stamp drops."""
    if not isinstance(row, dict):
        return None
    try:
        ts = float(row.get('ts') or 0)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    items = row.get('items')
    return {'ts': ts,
            'project': str(row.get('project') or ''),
            'session': str(row.get('session') or ''),
            'card': str(row.get('card') or ''),
            'source': str(row.get('source') or ''),
            'items': items if isinstance(items, dict) else {}}


def _plugin_sidecars() -> list:
    """`(plugin_name, install_path, sidecar_data)` for every enabled installed plugin with a sidecar.

    The registry and the enabled decision are the core plugin helpers.
    """
    try:
        from clacoto.clacoto.clacoto_extensions import (  # noqa: PLC0415 — the plugin-mode seam
            clacoto_plugin_depends_on, clacoto_plugin_enabled,
            clacoto_plugin_registry_entries)
    except ImportError:
        return []
    out, seen = [], set()
    try:
        entries = clacoto_plugin_registry_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — a broken registry is "no plugins", never a crash
        return []
    for name, install in entries:
        if install in seen:
            continue
        seen.add(install)
        try:
            if not clacoto_plugin_depends_on(install) or not clacoto_plugin_enabled(name):
                continue
            with open(os.path.join(install, CLACOTO_STATS_SECTIONS_SIDECAR), encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception:  # noqa: BLE001 — any plugin failure (registry, manifest, sidecar) degrades alone
            continue
        if isinstance(data, dict) and data.get('contract') == CLACOTO_STATS_SECTIONS_CONTRACT:
            out.append((name, install, data))
    return out


def _plugin_newest_installs() -> dict:
    """Plugin name → the install path of its NEWEST installed registry record; empty when unreadable.

    The cache directory keeps old versions and the registry can list several records per name;
    the newest wins by version (`X.Y[.Z]` as ints), then the record's update and install stamps,
    then the order of appearance.
    """
    try:
        from clacoto.clacoto.clacoto_extensions import (  # noqa: PLC0415 — one parser and registry
            _version_tuple, clacoto_plugin_registry_records)
        best = {}
        for index, (name, install, version, last_updated, installed_at) in enumerate(
                clacoto_plugin_registry_records(os.path.expanduser('~'))):
            key = (_version_tuple(version), last_updated, installed_at, index)
            if name not in best or key > best[name][0]:
                best[name] = (key, install)
        return {name: one[1] for name, one in best.items()}
    except Exception:  # noqa: BLE001 — no records: no filtering, the sidecar rows stand
        return {}


def _plugin_sidecar_sections() -> list:
    """Normalized section registrations from the installed enabled plugins' sidecars."""
    out = []
    for name, install, data in _plugin_sidecars():
        for row in data.get('sections') or []:
            norm = _sidecar_section(install, row, name)
            if norm is not None:
                out.append(norm)
    return out


def _sidecar_inside(install: str, rel) -> Path | None:
    """A plugin-relative sidecar path resolved INSIDE the install path; outside/absolute — None."""
    rel = str(rel or '')
    if not rel or os.path.isabs(rel):
        return None
    try:
        root = Path(install).resolve()
        floor = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if floor != root and root not in floor.parents:
        return None
    return floor


def _sidecar_section(install: str, row, plugin: str = '') -> dict | None:
    """One sidecar section row → a normalized registration; the import + factory run time-boxed."""
    if not isinstance(row, dict):
        return None
    module = str(row.get('module') or '').strip()
    factory = str(row.get('factory') or '').strip()
    if not module or not factory:
        return None
    floor = _sidecar_inside(install, row.get('path')) if row.get('path') else Path(install).resolve()
    if floor is None or not floor.is_dir():
        return None

    def load():
        entry = str(floor)
        if entry not in sys.path:
            sys.path.insert(0, entry)
        obj = getattr(importlib.import_module(module), factory)
        return obj() if callable(obj) else obj

    result, error = _collect_timeboxed(lambda _window: load(), {}, CLACOTO_STATS_SECTION_TIMEOUT_S)
    if error is not None:
        return None
    return _normalize(result, str(row.get('name') or module), plugin)


def _collect_section(reg: dict, window: dict) -> dict:
    """One registration → a report-model section; a failed collect degrades to 'unavailable'."""
    head = {'id': reg['id'], 'title': reg['title'], 'group': reg['group'], 'order': reg['order'],
            'description': str(reg.get('description') or ''),
            'plugin': str(reg.get('plugin') or '')}
    if reg.get('containers'):
        head['containers'] = reg['containers']
    if reg.get('answers'):
        # The capability keys this section answers (model 31): a base page may link to `cards`
        # or `sessions` without naming any extension; the renderer resolves the key to the one
        # installed section that declared it and drops the button when nobody answers.
        head['answers'] = list(reg['answers'])
    result, error = _collect_timeboxed(reg['collect'], window, CLACOTO_STATS_SECTION_TIMEOUT_S)
    if error is not None:
        return {**head, 'data': {},
                'items': {'unavailable': {'0': {'reason': 'unavailable',
                                                'error': type(error).__name__}}},
                'widgets': [{'type': 'list', 'title': reg['title'], 'map': 'unavailable',
                             'key': 'reason', 'value': 'error'}]}
    result = result if isinstance(result, dict) else {}
    data = result.get('data')
    items = result.get('items')
    return {**head,
            'data': data if isinstance(data, dict) else {},
            'items': items if isinstance(items, dict) else {},
            'widgets': reg['widgets']}


def _collect_timeboxed(collect, window: dict, timeout: float):
    """Run `collect(window)` in a daemon thread joined with a timeout; (result, error).

    A raise lands as the error; an overrun lands as a `TimeoutError` and the thread is abandoned
    (daemon — it never blocks the process exit). The report never waits past `timeout`.
    """
    box = {}

    def run():
        try:
            box['result'] = collect(window)
        except Exception as exc:  # noqa: BLE001 — any collect failure degrades, never crashes
            box['error'] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return None, TimeoutError(f'collect exceeded {timeout:g}s')
    if 'error' in box:
        return None, box['error']
    return box.get('result'), None


def _load(point):
    """Resolve one entry point to its registration object; a callable is called."""
    try:
        obj = point.load()
        return obj() if callable(obj) else obj
    except Exception:  # noqa: BLE001 — a broken extension is "not present", never a crash
        return None


def _point_plugin(point) -> str:
    """The distribution name an entry point belongs to — the report menu's plugin level.

    `point.dist` answers on Python 3.13+; older readers map the point's top-level module through
    the installed distributions. Failure-soft: no metadata answer — an empty name, and the
    section rides the plain group (the renderer keeps no plugin names of its own).
    """
    try:
        dist = getattr(point, 'dist', None)
        name = str(getattr(dist, 'name', '') or '')
        if name:
            return name
        top = str(getattr(point, 'module', '') or '').split('.')[0]
        if not top:
            return ''
        return str((importlib.metadata.packages_distributions().get(top) or [''])[0])
    except Exception:  # noqa: BLE001 — no metadata: the plugin level stays empty
        return ''


def _normalize(registration, fallback_name: str, plugin: str = '') -> dict | None:
    """One registration dict to the fixed schema; a wrong contract or shape is dropped."""
    if not isinstance(registration, dict):
        return None
    if registration.get('contract') != CLACOTO_STATS_SECTIONS_CONTRACT:
        return None
    sid = str(registration.get('id') or fallback_name or '').strip()
    if not sid:
        return None
    collect = registration.get('collect')
    if not callable(collect):
        return None
    widgets = [w for w in (registration.get('widgets') or [])
               if isinstance(w, dict) and w.get('type')]
    if not widgets:
        return None
    try:
        order = int(registration.get('order', CLACOTO_STATS_SECTIONS_ORDER_DEFAULT))
    except (TypeError, ValueError):
        order = CLACOTO_STATS_SECTIONS_ORDER_DEFAULT
    return {'id': sid,
            'title': str(registration.get('title') or sid),
            'description': str(registration.get('description') or '').strip(),
            'group': str(registration.get('group') or CLACOTO_STATS_SECTIONS_GROUP_DEFAULT),
            'order': order,
            'plugin': str(plugin or registration.get('plugin') or ''),
            'answers': [str(one) for one in (registration.get('answers') or [])
                        if isinstance(one, str) and one],
            'contract': CLACOTO_STATS_SECTIONS_CONTRACT,
            'collect': collect,
            'widgets': widgets,
            **({'containers': _normalize_containers(registration.get('containers'))}
               if registration.get('containers') is not None else {})}


def _normalize_containers(raw) -> list:
    """The optional default containers: `[{id, title, w, blocks}]`, in declaration order.

    A container id is unique (first wins), `w` is a column count in the 12-column grid (default
    12, clamped 1..12), and `blocks` names widget ids the section carries. An absent/empty `title`
    means a titleless container: the renderer still draws its frame, menu and resize handle.
    """
    out, seen = [], set()
    for one in raw if isinstance(raw, list) else []:
        if not isinstance(one, dict):
            continue
        cid = str(one.get('id') or '').strip()
        if not cid or cid in seen:
            continue
        seen.add(cid)
        try:
            width = int(one.get('w', 12))
        except (TypeError, ValueError):
            width = 12
        out.append({'id': cid,
                    'title': str(one.get('title') or '').strip(),
                    'w': max(1, min(12, width)),
                    'blocks': [str(block) for block in (one.get('blocks') or [])
                               if isinstance(block, str) and block]})
    return out


def _main(argv) -> int:
    """CLI: print the discovered report sections and retro sources (discovery only — no collect)."""
    found = clacoto_stats_sections()
    print(f'{len(found)} report section(s) via entry-point group {CLACOTO_STATS_SECTIONS_GROUP!r} '
          f'and the plugin sidecar {CLACOTO_STATS_SECTIONS_SIDECAR!r}')
    for section in found:
        plugin = f', plugin {section["plugin"]}' if section.get('plugin') else ''
        print(f"  {section['id']} ({section['group']}, order {section['order']}{plugin}): "
              f"{section['title']} — {len(section['widgets'])} widget(s)")
    sources = sum(1 for _ in _retro_source_collects())
    print(f'{sources} retro source(s) via entry-point group {CLACOTO_RETRO_SOURCES_GROUP!r} '
          'and the plugin sidecar')
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))