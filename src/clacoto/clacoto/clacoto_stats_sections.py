"""
Extension report sections: the base discovers installed sections and folds them into `cct stats`.

Search: discover stats report sections, entry point report sections, extension section collect,
stats section unavailable degrade, time-boxed section collect.

The dependency rule is base ← extensions (`docs/ecosystem.md`): an extension may read the base,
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
        "group": "Extensions",             # the menu group heading
        "order": 9,                        # sort order within the report (base sections are 1..12)
        "collect": collect,                # callable(window) -> {"data": {...}, "items": {...}}
        "widgets": [ ... ],                # render specs in the report's fixed widget vocabulary
    }

`collect(window)` reads the extension's own stores and returns the section's per-day buckets in the
report model's shapes: `data[day][project]` holds the day's numeric metrics (`day` is `YYYY-MM-DD`),
`items` the static item metadata a `table`/`list`/`funnel` widget reads. `window` carries
`{since, until, days, now, project, root}` so the section filters to the same interval and project
as the base. The widget vocabulary (`kpi`, `timeseries`, `bar`, `table`, `list`, `funnel`) is the
discovered report page's one layout (the `clacoto.stats_renderer` page's `tool_report.html`); a
section is data + widget specs, never template code, so a new section inherits the layout, the
interval switch, the comparison and the project filter for free.

Discovery has TWO sources, because an extension has two installation modes (`docs/ecosystem.md`
§3.5): a pip dist registers the entry-point group above, while a Claude Code plugin install is a
git cache copy with NO registered entry points — there the hourly self-refresh (the hook
interpreter) would silently lose every extension section. The second source is a committed
**sidecar** at the plugin root, `.clacoto/stats_sections.json`:

    {"contract": 1,
     "sections": [{"name": "subagents", "path": "scripts",
                   "module": "my_extension.stats_sections", "factory": "subagents"}],
     "tool_roots": ["scripts"]}

`path` is a plugin-relative directory added to `sys.path` for the import (it must stay inside the
plugin); `module`/`factory` name the same registration object the entry point resolves to. The
optional `tool_roots` (plugin-relative) declare the extension's tool roots for the same plugin
mode — `clacoto_stats_plugin_tool_roots` serves them to the stats origin classification. Only
ENABLED installed plugins are read (the `clacoto_path` settings decision, the same one the plugin
floors use). Entry points win a duplicate section id; the sidecar fills what they cannot see.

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


def clacoto_stats_sections() -> list:
    """Installed report sections as normalized registrations: entry points first, plugin sidecars second.

    Search: list stats report sections, discover extension sections, section registrations,
    plugin sidecar sections.

    Returns:
        list: one dict per usable section — `{id, title, group, order, contract, collect, widgets}`.
        A broken entry point, an unknown contract, a non-callable `collect`, an empty widget list or
        a duplicate id drops the registration — failure-soft, never an exception. Entry points win a
        duplicate id over the plugin sidecars (the pip mode is the canonical registration).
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
        norm = _normalize(registration, point.name)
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


def clacoto_stats_plugin_tool_roots() -> list:
    """The tool roots the installed enabled plugins declare in their stats sidecar (plugin mode).

    Search: plugin tool roots from sidecar, extension tool roots plugin mode, stats origin roots.

    The optional `tool_roots` of `.clacoto/stats_sections.json` — plugin-relative directories,
    resolved inside the install path. They mirror the `clacoto.extensions` entry-point tool roots
    for a plugin that is never pip-installed, so the stats origin classification (layer / project /
    extension) sees the extension's namespaces under the hook interpreter too. Failure-soft: a
    missing/broken sidecar contributes nothing.

    Returns:
        list[str]: absolute existing directories, deduplicated, in registry order.
    """
    out, seen = [], set()
    for install, data in _plugin_sidecars():
        for rel in data.get('tool_roots') or []:
            floor = _sidecar_inside(install, rel)
            if floor is None or not floor.is_dir():
                continue
            key = str(floor)
            if key not in seen:
                seen.add(key)
                out.append(key)
    return out


def clacoto_stats_sections_collect(window: dict, registrations: list | None = None) -> list:
    """Every discovered section as a report-model section, collected time-boxed and failure-soft.

    Search: collect extension report sections, fold sections into the stats model, unavailable section.

    Args:
        window: `{since, until, days, now, project, root}` — the interval/project the base collected.
        registrations: ready normalized registrations (tests); empty — discovered via entry points.

    Returns:
        list: one `{id, title, group, order, data, items, widgets}` per section, in discovery order,
        deduplicated by id (first wins). A section whose collect raises, returns a wrong shape or
        overruns the timeout becomes ONE "unavailable" line naming the error class — never a crash,
        never a broken report.
    """
    regs = clacoto_stats_sections() if registrations is None else registrations
    out, seen = [], set()
    for reg in regs:
        if reg['id'] in seen:
            continue
        seen.add(reg['id'])
        out.append(_collect_section(reg, window))
    return out


def _plugin_sidecars() -> list:
    """`(install_path, sidecar_data)` for every enabled installed plugin with a readable sidecar.

    The registry and the enabled decision are the `clacoto_path` helpers (the same ones the plugin
    floors read) — a wheel ships no `clacoto_path`, so the import is failure-soft: no plugin mode.
    """
    try:
        from clacoto_path import (_plugin_depends_on_clacoto,  # noqa: PLC0415 — the plugin-mode seam
                                  _plugin_install_entries, clacoto_path_plugin_enabled)
    except ImportError:
        return []
    out, seen = [], set()
    try:
        entries = _plugin_install_entries(os.path.expanduser('~'))
    except Exception:  # noqa: BLE001 — a broken registry is "no plugins", never a crash
        return []
    for name, install in entries:
        if install in seen:
            continue
        seen.add(install)
        try:
            if not _plugin_depends_on_clacoto(install) or not clacoto_path_plugin_enabled(name):
                continue
            with open(os.path.join(install, CLACOTO_STATS_SECTIONS_SIDECAR), encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception:  # noqa: BLE001 — any plugin failure (registry, manifest, sidecar) degrades alone
            continue
        if isinstance(data, dict) and data.get('contract') == CLACOTO_STATS_SECTIONS_CONTRACT:
            out.append((install, data))
    return out


def _plugin_sidecar_sections() -> list:
    """Normalized section registrations from the installed enabled plugins' sidecars."""
    out = []
    for install, data in _plugin_sidecars():
        for row in data.get('sections') or []:
            norm = _sidecar_section(install, row)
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


def _sidecar_section(install: str, row) -> dict | None:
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
    return _normalize(result, str(row.get('name') or module))


def _collect_section(reg: dict, window: dict) -> dict:
    """One registration → a report-model section; a failed collect degrades to 'unavailable'."""
    head = {'id': reg['id'], 'title': reg['title'], 'group': reg['group'], 'order': reg['order']}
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


def _normalize(registration, fallback_name: str) -> dict | None:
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
            'group': str(registration.get('group') or CLACOTO_STATS_SECTIONS_GROUP_DEFAULT),
            'order': order,
            'contract': CLACOTO_STATS_SECTIONS_CONTRACT,
            'collect': collect,
            'widgets': widgets}


def _main(argv) -> int:
    """CLI: print the discovered report sections (discovery only — no collect)."""
    found = clacoto_stats_sections()
    print(f'{len(found)} report section(s) via entry-point group {CLACOTO_STATS_SECTIONS_GROUP!r} '
          f'and the plugin sidecar {CLACOTO_STATS_SECTIONS_SIDECAR!r}')
    for section in found:
        print(f"  {section['id']} ({section['group']}, order {section['order']}): "
              f"{section['title']} — {len(section['widgets'])} widget(s)")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))