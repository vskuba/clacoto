"""Tool collections discovered through the `clacoto.collections` entry-point group.

Search: tool collections, installed collections, collection entry point, collection order,
qualified tool address, collection version, third-party tools root.
Documentation: tool_find

A collection is an importable package whose top-level folders are tool namespaces. The core
discovers collections only through `importlib.metadata.entry_points(group='clacoto.collections')`;
`clacoto-tools` is the first collection and declares that entry point in its own distribution.
Every discovered collection is one search root, labelled `[<name> <version>]`.

The default search order is: project tools first (the roots resolver adds them before these),
then the collections other than `clacoto-tools`, then `clacoto-tools`. The order can be changed
with the `search.collections_order` setting: comma-separated collection names, highest priority
first; collections not named keep their default place after the named ones.
"""
import functools
import importlib
import importlib.metadata
import sys
from pathlib import Path

# The entry-point group every tool collection registers under.
TOOL_COLLECTIONS_GROUP = 'clacoto.collections'
# The collection the core ships against; it stays last by default so a more specific collection wins.
TOOL_COLLECTIONS_DEFAULT_NAME = 'clacoto-tools'
# The search-order setting: comma-separated collection names, highest priority first.
TOOL_COLLECTIONS_ORDER_SETTING = 'search.collections_order'
# One warning per broken collection per process.
_TOOL_COLLECTIONS_WARNED: set[str] = set()


def tool_collections() -> list[dict]:
    """The installed tool collections in search order: name, package, version, root and label.

    Search: list installed tool collections, which collections does search know, collection version

    Returns:
        list[dict]: rows with `name`, `package`, `version`, `root` (the package directory whose
        folders are namespaces), `tag` (`<name> <version>`) and `distribution`. A collection that
        fails to import is skipped after one warning on stderr; a broken collection never stops
        the search of the others.
    """
    rows = [dict(row) for row in _tool_collections_discovered()]
    priority = _tool_collections_order_names()
    if priority:
        listed = {name: index for index, name in enumerate(priority)}
        rows.sort(key=lambda row: (listed.get(row['name'], len(listed)), row['name']))
    else:
        rows.sort(key=lambda row: (row['name'] == TOOL_COLLECTIONS_DEFAULT_NAME, row['name']))
    return rows


def tool_collections_by_name(name: str) -> dict | None:
    """One collection row by its entry-point name, or None when it is absent or broken.

    Search: find a collection by name, resolve the collection name of a qualified address
    """
    for row in tool_collections():
        if row['name'] == str(name):
            return row
    return None


def tool_collections_package(name: str) -> str:
    """The import package of a collection name; empty when the name is unknown.

    Search: package name of a collection, collection import package lookup
    """
    row = tool_collections_by_name(name)
    return row['package'] if row else ''


def tool_collections_split(address: str) -> tuple[str, str]:
    """Split a qualified tool address `collection:pkg.mod` into its two parts.

    Search: qualified collection address, cct collection colon syntax, explicit tool collection.

    Returns:
        tuple[str, str]: `(collection, rest)` when the address names a collection, else `('', address)`.
    """
    text = str(address)
    if ':' not in text:
        return '', text
    name, rest = text.split(':', 1)
    if not name or not rest:
        return '', text
    return name, rest


def tool_collections_root(package: str) -> Path | None:
    """The package directory of an import package, or None when it is not importable.

    Search: collection package directory, root folder of a collection package
    """
    try:
        module = importlib.import_module(package)
    except Exception:                        # noqa: BLE001 — a broken package is skipped by discovery
        return None
    return _tool_collections_module_root(module, package)


def tool_collections_settings_register() -> int:
    """Kept for callers that used the old manual seam; the row rides the core entry point.

    Search: register the collections search-order setting, settings row for collection order
    """
    return 0


def tool_collections_settings_registration() -> dict:
    """The core's `clacoto.settings` registration for the collection search-order setting.

    Search: settings extension registration, collection search order declaration, tools settings entry point

    Returns:
        dict: the contract payload with one settings row, read by the tools settings store
        through the `clacoto.settings` entry point when the core distribution is installed.
    """
    return {
        'contract': 1,
        'settings': [{
            'key': TOOL_COLLECTIONS_ORDER_SETTING,
            'label': 'Tool collection search order',
            'kind': 'text',
            'default': '',
            'help': 'Comma-separated collection names, highest priority first; empty searches '
                    'other collections before clacoto-tools.',
            'tab': 'search',
            'group': 'collections',
            'order': 60,
            'owner': 'tool_/tool_collections.py',
            'since': '0.1.101',
        }],
    }


def tool_collections_cache_clear() -> None:
    """Forget the discovery cache — the test hook (entry points do not move in one process).

    Search: reset collection cache, clear collection discovery cache for tests
    """
    _tool_collections_discovered.cache_clear()
    _TOOL_COLLECTIONS_WARNED.clear()


@functools.lru_cache(maxsize=1)
def _tool_collections_discovered() -> tuple:
    """Load and cache the entry-point collections once per process (broken ones skipped)."""
    out = []
    try:
        points = importlib.metadata.entry_points(group=TOOL_COLLECTIONS_GROUP)
    except TypeError:                        # Python 3.9/3.10 backport shape
        points = importlib.metadata.entry_points().get(TOOL_COLLECTIONS_GROUP, ())
    except Exception:                        # noqa: BLE001 — broken metadata means no collections
        return ()
    for point in points:
        row = _tool_collections_row(point)
        if row:
            out.append(row)
    return tuple(out)


def _tool_collections_row(point) -> dict | None:
    """Resolve one entry point into a collection row; warn and skip when it cannot import."""
    name = str(getattr(point, 'name', '') or '')
    value = str(getattr(point, 'value', '') or '')
    package = value.split(':', 1)[0].strip()
    try:
        loaded = point.load()
    except Exception as error:               # noqa: BLE001 — one broken collection must not stop search
        _tool_collections_warn(name, package, error)
        return None
    module = loaded
    if isinstance(loaded, str):
        try:
            module = importlib.import_module(loaded)
        except Exception as error:           # noqa: BLE001 — same rule for a string target
            _tool_collections_warn(name, package, error)
            return None
    root = _tool_collections_module_root(module, package)
    if root is None:
        _tool_collections_warn(name, package, 'no package directory')
        return None
    version = _tool_collections_version(point, module, package)
    return {
        'name': name,
        'package': getattr(module, '__name__', '') or package,
        'version': version,
        'root': root,
        'tag': f'{name} {version}'.strip(),
        'distribution': getattr(getattr(point, 'dist', None), 'name', '') or '',
    }


def _tool_collections_module_root(module, package: str) -> Path | None:
    """The directory containing the tool namespaces of a loaded collection package."""
    filename = getattr(module, '__file__', None)
    if filename:
        path = Path(filename).resolve()
        if path.name == '__init__.py':
            return path.parent
        return path.parent
    paths = list(getattr(module, '__path__', ()) or ())
    if paths:
        return Path(paths[0]).resolve()
    return None


def _tool_collections_version(point, module, package: str) -> str:
    """Distribution version of a collection, with the package constant and metadata fallback."""
    dist = getattr(point, 'dist', None)
    version = str(getattr(dist, 'version', '') or '')
    if version:
        return version
    version = str(getattr(module, '__version__', '') or '')
    if version:
        return version
    try:
        return importlib.metadata.version(package.split('.')[0])
    except Exception:                        # noqa: BLE001 — an unversioned collection is still usable
        return ''


def _tool_collections_order_names() -> list[str]:
    """The explicit collection priority names from the setting, or an empty list for the default."""
    raw = ''
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        raw = str(config_setting_get(TOOL_COLLECTIONS_ORDER_SETTING, default='') or '')
    except Exception:                        # noqa: BLE001 — no store: the default order stands
        raw = ''
    return [name.strip() for name in raw.replace(';', ',').split(',') if name.strip()]


def _tool_collections_warn(name: str, package: str, error) -> None:
    """Print one stderr warning for a broken collection (once per collection per process)."""
    if name in _TOOL_COLLECTIONS_WARNED:
        return
    _TOOL_COLLECTIONS_WARNED.add(name)
    print(f'⚠ tool collection {name!r} ({package}) skipped: {error}', file=sys.stderr)
