"""
Extension discovery: the base finds installed extensions and adds their tool roots.

Search: discover installed extensions, entry point tool roots, extension registration.
Documentation: clacoto_extensions

The dependency rule is base ← extensions (`docs/rule/ecosystem.md`): an extension may read the
base, the base never reads an extension. So the base does not name, import or depend on any
extension — it **discovers** whatever is installed through the standard Python entry-point
group `clacoto.extensions` and adds the tool roots each registration declares. No registry
file, no environment variable, no hardcoded extension name lives here.

An extension ships an importable package with one entry point:

    [project.entry-points."clacoto.extensions"]
    my_extension = "my_extension.extension:extension"

resolving to a registration dict (contract 1):

    extension = {
        "contract": 1,
        "name": "my-extension",
        "min_base_version": "0.1",
        "min_api_level": 1,                   # the canonical compatibility declaration (`docs/rule/ecosystem_versioning.md` §1)
        "tool_roots": ["/abs/path/to/src"],   # directories whose subdirs are namespaces
        "hooks_floor": "/abs/path/hooks",     # optional, for the name-based extension points
        "scripts_floor": "/abs/path/scripts",
        "skills": "/abs/path/skills",
        "usage_signals": "my_extension.retro:usage_signals",
        "retro_channels": [                # optional retro OUT/IN channel rows
            {"name": "my-agent", "tool": "Bash", "out": "^my-agent ask", "in": "^my-agent wait"},
        ],
        "console_scripts": ["my-agent"],   # optional CLI names the extension owns (`docs/rule/extension_contract.md` §2)
        "console_reads": {"my-agent": ["status"]},   # optional: the words after which a command only looks
    }

Discovery is failure-soft (the `claude_plugin_ext` rule): a missing, broken or throwing
entry point degrades to "not present", never crashes the base. An extension that requires a
newer base than the one installed — by `min_base_version` or by `min_api_level`
(`clacoto.clacoto.clacoto_api.CLACOTO_API_LEVEL`) — is skipped. The registration schema is
versioned by `contract` independently of the base version.

This module is the DISCOVERY side only. It returns registrations and tool roots; the search
(`tool_find._roots`) appends the roots, the existing name-based extension points keep their
own route. Of the registration's fields the base consumes three today: `tool_roots` (the one
resolver `tool_find_roots.tool_find_roots_extension_rows`), `usage_signals` — resolved and
called here (`clacoto_extensions_usage_signal_providers()`) so a pip-installed extension's contributed
signals reach the decisions report (`tool_.tool_usage_decisions`) in a consumer venv — and
`retro_channels`, the extension's OUT/IN channel rows merged by the core retro reader
next to the owner's `retro.channels` setting (owner rows win a duplicate name). A fourth field
is consumed for run counting: `console_scripts`, the bare CLI names the extension owns, resolved
by `clacoto_extensions_cli_names()` so the Bash detector (`tool_.tool_usage_bash`) and the stats
origin split (`tool_.tool_stats`) count a plugin's console run as the plugin's tool run — the
base names no CLI itself, the declaration does. Wiring
hooks/skills from a registration stays the extension's side.
`clacoto_extensions_report()` keeps the skipped registrations too, each with its reason —
what `cct status` (`clacoto.clacoto.clacoto_versions`) prints so a mismatch is never silent.
`clacoto_extensions_installed()` lists every installed add-on distribution and version from the
same group, metadata only (no registration load) — the add-on inventory the stats model carries.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_extensions      # what is discovered
"""
import importlib
import importlib.metadata
import json
import os
import sys
import tomllib
from pathlib import Path

from clacoto.clacoto.clacoto_api import CLACOTO_API_LEVEL
from clacoto_tools.config_.config_root import config_root_layer_up

# The standard entry-point group an extension declares its registration under.
CLACOTO_EXTENSIONS_GROUP = 'clacoto.extensions'
# The registration-schema version this reader understands.
CLACOTO_EXTENSIONS_CONTRACT = 1
# The base version for a checkout/submodule that is not pip-installed (keep in sync with
# pyproject.toml). A pip install reports its own version through importlib.metadata.
CLACOTO_BASE_VERSION = '0.1.212'

# Where Claude Code stores the «plugin is enabled» decision and the plugin installations
# registry. The plugin-mode helpers live in the core (rule 6: the universal tools know no
# plugins; rule 8: the plugin registry is core state).
CLAUDE_SETTINGS_DIR_ENV = 'CLAUDE_CONFIG_DIR'
CLAUDE_SETTINGS_PROJECT = ('.claude/settings.json', '.claude/settings.local.json')
_CLAUDE_SETTINGS_TRUE = ('1', 'true', 'yes', 'on')
_PLUGIN_ENABLED = {}          # decision cache: settings do not change during a run
_PLUGIN_INSTALLS_DIR = 'plugins'
_PLUGIN_INSTALLED_FILE = 'installed_plugins.json'
_PLUGIN_MANIFEST = '.claude-plugin/plugin.json'
_DEPENDS_ON = 'clacoto'
_PLUGIN_FLOORS = {}           # floor-search cache: home -> [(name, floor)]
_PLUGIN_FLOOR_LABELS = ('hooks', 'scripts', 'harness')


def clacoto_extensions() -> list:
    """Installed extensions as normalized registrations, discovered via entry points.

    Search: list installed extensions, extension registrations, discover extensions.

    Returns:
        list: one dict per usable extension — `{name, contract, min_base_version,
        min_api_level, tool_roots, hooks_floor, scripts_floor, skills, usage_signals,
        retro_channels, console_scripts, console_reads}`.
        `tool_roots` are resolved `Path`s that exist as directories; the floors/skills are
        strings or empty. A broken entry point, an unknown contract, a duplicate name, a
        too-new `min_base_version` or a too-new `min_api_level` drops the extension —
        failure-soft, never an exception. The skipped ones keep their reason in
        `clacoto_extensions_report()`.
    """
    return [norm for norm, _name, problem, _version in _discover() if not problem]


def clacoto_extensions_installed() -> list:
    """Every installed add-on distribution and version, discovered through the extension group.

    Search: installed add-ons, extension distributions, installed extensions with versions.

    An add-on is an installed distribution that registers the `clacoto.extensions` entry-point
    group; the core and libraries register no extension point there and so do not appear. This
    reader reads only the distribution metadata: it never loads the registration, never names an
    add-on, and is failure-soft (a broken metadata backend discovers nothing).

    Returns:
        list[dict]: `{id, version}` rows sorted by `id` (the pip distribution name); one row per
        distribution even when it registers several entry points in the group.
    """
    rows = {}
    for point in _extension_points():
        dist_id = _point_dist_name(point) or str(getattr(point, 'name', '') or '').strip()
        if not dist_id or dist_id in rows:
            continue
        rows[dist_id] = {'id': dist_id, 'version': _point_version(point)}
    return sorted(rows.values(), key=lambda row: row['id'])


def clacoto_extensions_report() -> list:
    """Every discovered registration with its compatibility verdict — what `cct status` prints.

    Search: extension compatibility report, skipped extensions with reasons, status registrations.

    Returns:
        list: one dict per entry point, in discovery order — the normalized registration
        (see `clacoto_extensions`) plus `version` (the pip distribution's, '' when unknown)
        and `problem` ('' when usable, else one line saying why it is skipped). A registration
        that did not load or is not a contract-1 dict appears as `{name, version, problem}`
        only — the report names it, never raises.
    """
    out = []
    for norm, name, problem, version in _discover():
        row = dict(norm) if norm is not None else {'name': name}
        row['version'] = version
        row['problem'] = problem
        out.append(row)
    return out


def clacoto_extensions_tool_roots() -> list:
    """The tool roots of every installed extension (pip mode), flat — the registrations' half.

    Search: extension tool roots for cct find, extension search roots.

    The search and the stats walk the ONE resolver `tool_.tool_find_roots
    .tool_find_roots_extension_rows`, which pairs these roots with the installed plugins'
    sidecar roots (the plugin mode, `docs/rule/ecosystem.md`); this function serves the entry-point
    registrations only — the shape frozen for extensions (`docs/reference/api_names.md`).

    Returns:
        list[Path]: existing root directories, in discovery order, deduplicated by path.
    """
    out, seen = [], set()
    for extension in clacoto_extensions():
        for root in extension['tool_roots']:
            key = str(root)
            if key not in seen:
                seen.add(key)
                out.append(root)
    return out


def clacoto_extensions_usage_signal_providers() -> list:
    """The declared `usage_signals` providers, both install modes — the one resolver the report uses.

    Search: discover usage signal providers, extension signals entry points, signals plugin sidecar.

    The contributed-signal seam of `docs/rule/extension_contract.md` §4, discovered the way the search
    discovers roots: the `usage_signals = "module:func"` field of the `clacoto.extensions`
    registrations (the pip mode, this module) ∪ the `usage_signals` rows of the installed
    plugins' sidecar (the plugin mode, served by `clacoto_stats_plugin_usage_signals`). Every
    reference is resolved here, import failure captured per provider — a broken extension
    names its error to the probe, contributes nothing to the report, never crashes it. A
    reference discovered on both routes (pip-installed and enabled as a plugin) yields one
    provider row, the entry point keeping it.

    Returns:
        list[dict]: one row per provider, in discovery order —
        `{name, mode, ref, call, error}`; `call` the resolved callable (None when the import
        or the attribute failed, with `error` naming why), `mode` one of `'entry point'`,
        `'plugin sidecar'`.
    """
    rows, seen_refs = [], set()
    try:
        extensions = clacoto_extensions()
    except Exception:  # noqa: BLE001 — a broken pip discovery still leaves the plugin mode
        extensions = []
    for extension in extensions:
        ref = str(extension.get('usage_signals') or '').strip()
        if not ref or ref in seen_refs:
            continue
        seen_refs.add(ref)
        rows.append(_provider_row(extension.get('name') or ref, 'entry point', ref))
    try:
        from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_plugin_usage_signals
        for name, ref, call, error in clacoto_stats_plugin_usage_signals():
            if not ref or ref in seen_refs:
                continue                     # the same provider the entry point already keeps
            seen_refs.add(ref)
            rows.append({'name': name or ref, 'mode': 'plugin sidecar', 'ref': ref,
                         'call': call, 'error': error})
    except Exception:  # noqa: BLE001 — no plugin mode here (a wheel ships no clacoto_tools.path)
        pass
    return rows


def clacoto_extensions_cli_names() -> list:
    """The declared `console_scripts` names of installed extensions, both install modes — the one resolver.

    Search: plugin declared console names, extension CLI name ownership, plugin console scripts discovery.

    The CLI-ownership seam of `docs/rule/extension_contract.md` §2: the `console_scripts` field of the
    `clacoto.extensions` registrations (the pip mode, this module) ∪ the `console_scripts` rows
    of the installed plugins' sidecar (the plugin mode, served by
    `clacoto_stats_plugin_console_scripts`). A name discovered on both routes yields one row,
    owned by the entry point's plugin. The consumers are the Bash run detector
    (`tool_.tool_usage_bash` — a bare command of a declared name is that plugin's tool run,
    the plugin's bin often living outside every venv where no path rule could name its owner)
    and the stats origin split (`tool_.tool_stats._tool_stats_origin_resolver`). Failure-soft
    both routes; the base names no plugin — no declaration, an empty list.

    Returns:
        list[tuple[str, str]]: `(command name, plugin name)`, in discovery order, deduplicated
        by name.
    """
    rows, seen = [], set()
    try:
        extensions = clacoto_extensions()
    except Exception:  # noqa: BLE001 — a broken pip discovery still leaves the plugin mode
        extensions = []
    for extension in extensions:
        for cli in extension.get('console_scripts') or []:
            if cli not in seen:
                seen.add(cli)
                rows.append((cli, str(extension.get('name') or '')))
    try:
        from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_plugin_console_scripts
        for cli, name in clacoto_stats_plugin_console_scripts():
            if cli not in seen:
                seen.add(cli)
                rows.append((cli, name))
    except Exception:  # noqa: BLE001 — no plugin mode here (a wheel ships no clacoto_path)
        pass
    return rows


def clacoto_extensions_cli_reads() -> dict:
    """The read-only words of the add-ons' own commands: `{'my-agent': ('status', 'list')}`.

    Search: add-on command only looks, read-only subcommands declared by an extension.

    `console_reads` of the `clacoto.extensions` registrations. The search hook asks it before it
    stops a command: `my-agent status` whose text mentions `ssh` acts on no machine. Failure-soft;
    the base names no command of an add-on.

    Returns:
        dict[str, tuple[str, ...]]: command name → the words after which it only looks.
    """
    reads = {}
    try:
        for extension in clacoto_extensions():
            for cli, words in (extension.get('console_reads') or {}).items():
                reads.setdefault(cli, tuple(words))
    except Exception:  # noqa: BLE001 — no answer means no exemption, never a crash
        return {}
    return reads


def clacoto_plugin_enabled(name, cwd=None, home=None) -> bool:
    """Whether the plugin `name` is enabled in the Claude Code settings — by the directory name, without plugin names.

    Search: is the plugin enabled in settings, which plugins are enabled in settings.json, plugin enabled by directory name

    Places, in increasing priority: the user's `~/.claude/settings.json` (the directory can be
    reassigned via `CLAUDE_CONFIG_DIR`), then the project's `.claude/settings.json` and
    `.claude/settings.local.json` — the project overrides the user. The key —
    `enabledPlugins`, a name of the form `<name>@<anything>`; a value from a later place
    overrides an earlier one, an explicit false turns it off. The key is not found anywhere — disabled.

    Args:
        name: plugin name — the part of the registry key before `@`.
        cwd: project whose settings to inspect; empty — the current directory.
        home: home whose settings to inspect; empty — `$HOME`.

    Returns:
        bool: whether the plugin is enabled by the settings.
    """
    try:
        here = str(cwd) if cwd else os.getcwd()
    except OSError:                       # directory is gone — the home decision remains
        here = ''
    key = (str(name), here, str(home) if home else '')
    if key in _PLUGIN_ENABLED:
        return _PLUGIN_ENABLED[key]
    config = os.environ.get(CLAUDE_SETTINGS_DIR_ENV, '').strip()
    files = [os.path.join(config or os.path.join(str(home) if home else
                                                 os.path.expanduser('~'), '.claude'),
                          'settings.json')]
    if here:
        files.extend(os.path.join(here, *rel.split('/')) for rel in CLAUDE_SETTINGS_PROJECT)
    state = False
    for setting in files:
        try:
            with open(setting, encoding='utf-8', errors='replace') as fh:
                plugins = json.load(fh).get('enabledPlugins')
        except (OSError, ValueError, AttributeError):     # no file / not JSON / not a dictionary
            continue
        if not isinstance(plugins, dict):
            continue
        prefix = f'{name}@'
        for one, value in plugins.items():
            if str(one).startswith(prefix):
                state = (value is True or
                         (isinstance(value, str) and value.strip().lower()
                          in _CLAUDE_SETTINGS_TRUE))
    _PLUGIN_ENABLED[key] = state
    return state


def clacoto_plugin_registry_entries(home: str) -> list:
    """`(name, installPath)` pairs from the installations registry: key `<name>@<marketplace>`, value — a list of records or a single record.

    Search: plugin install entries, installed plugins registry pairs, plugin installation paths.
    """
    return [(name, install) for name, install, *_ in clacoto_plugin_registry_records(home)]


def clacoto_plugin_registry_records(home: str) -> list:
    """`(name, installPath, version, lastUpdated, installedAt)` per registry record, in registry order.

    Search: plugin install records version stamps, newest registry record fields.

    The rich sibling of `clacoto_plugin_registry_entries`: the fields that mark WHICH installation is the
    newest. A cache holds several versions of a plugin and the registry can list more than one
    record per name; a reader that wants the installed truth takes the newest record by name.
    Absent or non-string fields read as ''.
    """
    base = os.environ.get(CLAUDE_SETTINGS_DIR_ENV) or os.path.join(home, '.claude')
    try:
        with open(os.path.join(base, _PLUGIN_INSTALLS_DIR, _PLUGIN_INSTALLED_FILE), encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    rows = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        rows = data if isinstance(data, dict) else {}   # a flat dictionary of keys is also accepted
    out = []
    for key, value in rows.items():
        if not isinstance(key, str) or '@' not in key:
            continue
        for entry in (value if isinstance(value, list) else [value]):
            if isinstance(entry, dict) and isinstance(entry.get('installPath'), str) and entry['installPath']:
                extra = [entry.get(field) if isinstance(entry.get(field), str) else ''
                         for field in ('version', 'lastUpdated', 'installedAt')]
                out.append((key.split('@', 1)[0], entry['installPath'], *extra))
    return out


def clacoto_plugin_depends_on(install_path: str) -> bool:
    """Whether the plugin manifest `.claude-plugin/plugin.json` lists a dependency on clacoto.

    Search: plugin depends on clacoto, plugin manifest dependency check, clacoto dependency name.

    The dependency — a string (`clacoto` or `clacoto@<marketplace>`) or an object with a `name`
    field of the same kind; a dictionary of dependencies is accepted by its keys.
    """
    try:
        with open(os.path.join(install_path, _PLUGIN_MANIFEST), encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return False
    deps = data.get('dependencies') if isinstance(data, dict) else None
    if isinstance(deps, dict):
        deps = list(deps)
    if not isinstance(deps, (list, tuple)):
        return False
    for dep in deps:
        name = dep if isinstance(dep, str) else (dep.get('name') if isinstance(dep, dict) else None)
        if isinstance(name, str) and (name == _DEPENDS_ON or name.startswith(_DEPENDS_ON + '@')):
            return True
    return False


def clacoto_plugin_floors(home=None) -> list:
    """All floors of installed plugins: `(name, floor)` for those that depend on clacoto.

    Search: floors of installed plugins, plugin hooks scripts directories, plugin floors from the installations registry

    The installations registry — `<settings dir>/plugins/installed_plugins.json` (the directory is configurable
    via `CLAUDE_CONFIG_DIR`); key `<name>@<marketplace>`, value — a list of records by scopes or a
    single record. The installation directories `hooks/` and `scripts/` count as floors — the ones that exist in it,
    if the `.claude-plugin/plugin.json` manifest lists a dependency on clacoto (`clacoto`,
    `clacoto@<marketplace>`, or an object with a `name` field). One plugin gives several pairs — one per
    floor directory. The former `harness/` is accepted for one more release as a fallback floor.

    Whether it is enabled does not enter here; `clacoto_plugin_floor_dirs` filters the enabled ones.
    The search is cached per process.
    """
    key = home if home is not None else os.path.expanduser('~')
    if key not in _PLUGIN_FLOORS:
        floors = []
        for name, install in clacoto_plugin_registry_entries(key):
            if not clacoto_plugin_depends_on(install):
                continue
            for label in _PLUGIN_FLOOR_LABELS:
                floor = os.path.join(install, label)
                if os.path.isdir(floor):
                    floors.append((name, os.path.abspath(floor)))
        _PLUGIN_FLOORS[key] = floors
    return _PLUGIN_FLOORS[key]


def clacoto_plugin_floor_dirs(home=None) -> list:
    """The floors of enabled plugins, in registry order.

    Search: enabled plugin floor directories, plugin floors on the path, plugin-mode roots.

    The core asks for these when it needs the enabled plugin floors (shadow checks, path roots);
    a disabled plugin gives no floor here. The universal `clacoto_tools.path` knows no plugins.
    """
    return [floor for name, floor in clacoto_plugin_floors(home)
            if clacoto_plugin_enabled(name)]


def _provider_row(name: str, mode: str, ref: str) -> dict:
    """Resolve one `"module:func"` provider reference; the failure rides as the row's error."""
    module_name, _, attr = str(ref).partition(':')
    call, error = None, ''
    try:
        func = getattr(importlib.import_module(module_name), attr)
        call = func if callable(func) else None
        if call is None:
            error = f'{ref} is not callable'
    except Exception as exc:  # noqa: BLE001 — a broken provider degrades to "not present"
        error = f'{type(exc).__name__}: {exc}'
    return {'name': str(name or ref), 'mode': mode, 'ref': ref, 'call': call, 'error': error}


def _extension_points() -> list:
    """The installed extension entry points; a broken metadata backend is an empty list."""
    try:
        return list(importlib.metadata.entry_points(group=CLACOTO_EXTENSIONS_GROUP))
    except Exception:  # noqa: BLE001 — no metadata backend / broken install: nothing discovered
        return []


def _discover():
    """Every entry point as `(registration-or-None, name, problem, version)`; failure-soft per point.

    The one walk both public readers share: `clacoto_extensions()` keeps the rows without a
    problem, `clacoto_extensions_report()` keeps them all. A duplicate name, a too-new
    `min_base_version` or a too-new `min_api_level` is a problem string, never an exception.
    """
    base = _version_tuple(_base_version())
    seen = set()
    for point in _extension_points():
        version = _point_version(point)
        registration = _load(point)
        if registration is None:
            yield None, point.name, 'the registration did not load', version
            continue
        norm = _normalize(registration, point.name)
        if norm is None:
            yield None, point.name, 'not a contract-1 registration dict', version
            continue
        problem = ''
        if norm['name'] in seen:
            problem = 'duplicate name'
        elif _version_tuple(norm['min_base_version']) > base:
            problem = (f'needs base version {norm["min_base_version"]}, '
                       f'installed {_base_version()}')
        elif norm['min_api_level'] > CLACOTO_API_LEVEL:
            problem = (f'needs base API level {norm["min_api_level"]}, '
                       f'installed {CLACOTO_API_LEVEL}')
        if not problem:
            seen.add(norm['name'])
        yield norm, norm['name'], problem, version


def _base_version() -> str:
    """The version of the code actually running, not of a distribution on the path.

    The running checkout's own `pyproject.toml` answers first: a land environment runs
    the base from a snapshot of a newer commit while the interpreter's bridged
    site-packages still carry the previous release's `dist-info`, and an extension whose
    floor is the new version must not be dropped as needing a newer base than installed.
    A pip wheel has no `pyproject.toml` beside its code, so the installed distribution
    answers next, and the checkout constant last.
    """
    try:
        here = Path(__file__).resolve()
        manifest = here.parents[config_root_layer_up(here)] / 'pyproject.toml'
        version = str(tomllib.loads(manifest.read_text(encoding='utf-8'))
                      .get('project', {}).get('version') or '').strip()
        if version:
            return version
    except (OSError, ValueError):
        pass
    try:
        return importlib.metadata.version('clacoto')
    except importlib.metadata.PackageNotFoundError:
        return CLACOTO_BASE_VERSION


def _point_dist_name(point) -> str:
    """The pip distribution name an entry point belongs to; '' when it cannot be read."""
    try:
        dist = getattr(point, 'dist', None)
        if dist is None:
            return ''
        name = getattr(dist, 'name', '') or ''
        if not name:
            metadata = getattr(dist, 'metadata', None)
            if metadata is not None:
                name = metadata.get('Name', '') or ''
        return str(name or '').strip()
    except Exception:  # noqa: BLE001 — a broken metadata backend names no distribution
        return ''


def _point_version(point) -> str:
    """The pip distribution version an entry point belongs to; '' when it cannot be read."""
    try:
        dist = getattr(point, 'dist', None)
        return dist.version if dist is not None else ''
    except Exception:  # noqa: BLE001 — a broken metadata backend names no version
        return ''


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
    if registration.get('contract') != CLACOTO_EXTENSIONS_CONTRACT:
        return None
    name = str(registration.get('name') or fallback_name or '').strip()
    if not name:
        return None
    roots = []
    for item in registration.get('tool_roots') or []:
        try:
            path = Path(item).expanduser().resolve()
        except (TypeError, ValueError, OSError):
            continue
        if path.is_dir():
            roots.append(path)
    return {'name': name,
            'contract': CLACOTO_EXTENSIONS_CONTRACT,
            'min_base_version': str(registration.get('min_base_version') or '0'),
            'min_api_level': _api_level(registration.get('min_api_level')),
            'tool_roots': roots,
            'hooks_floor': str(registration.get('hooks_floor') or ''),
            'scripts_floor': str(registration.get('scripts_floor') or ''),
            'skills': str(registration.get('skills') or ''),
            'usage_signals': str(registration.get('usage_signals') or ''),
            'retro_channels': _retro_channels(registration.get('retro_channels')),
            'console_scripts': _console_scripts(registration.get('console_scripts')),
            'console_reads': _console_reads(registration.get('console_reads'))}


def _console_scripts(value) -> list:
    """A registration's optional `console_scripts`: clean bare command names, junk and duplicates drop."""
    if not isinstance(value, (list, tuple)):
        return []
    out, seen = [], set()
    for one in value:
        name = one.strip() if isinstance(one, str) else ''
        if name and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _console_reads(value) -> dict:
    """A registration's optional `console_reads`: command name → its read-only words; junk drops."""
    if not isinstance(value, dict):
        return {}
    rows = {name.strip(): _console_scripts(words) for name, words in value.items()
            if isinstance(name, str) and name.strip()}
    return {name: words for name, words in rows.items() if words}


def _retro_channels(value) -> list:
    """A registration's optional `retro_channels` rows, kept as plain dicts for the retro reader."""
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for row in value:
        if isinstance(row, dict):
            out.append({key: row.get(key) for key in
                        ('name', 'tool', 'out', 'in', 'out_field') if key in row})
    return out


def _api_level(value) -> int:
    """A declared `min_api_level` as a non-negative int; absent or unreadable — 0 (no requirement)."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _version_tuple(text: str) -> tuple:
    """`X.Y[.Z]` to a comparable tuple of ints; a trailing suffix or junk part is ignored."""
    parts = []
    for piece in str(text or '0').split('.')[:3]:
        digits = ''
        for char in piece:
            if char.isdigit():
                digits += char
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _main(argv) -> int:
    """CLI: print the discovered extensions and their tool roots."""
    found = clacoto_extensions()
    print(f'base version {_base_version()}, API level {CLACOTO_API_LEVEL}; '
          f'{len(found)} extension(s) via entry-point group {CLACOTO_EXTENSIONS_GROUP!r}')
    for extension in found:
        roots = ', '.join(str(one) for one in extension['tool_roots']) or '—'
        print(f"  {extension['name']} (min base {extension['min_base_version']}, "
              f"min API {extension['min_api_level']}): {roots}")
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
