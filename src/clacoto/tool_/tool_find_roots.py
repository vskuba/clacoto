"""
Which roots a project's tool catalog lives on — the search roots, without the search.

Search: project tool roots, the search roots law, which folders hold a catalog, root inventory once
per run, extension tool roots resolver.
Documentation: tool_find

`tool_find` searches the roots this module names: the project's own `.clacoto/tools` (or the
legacy `src`), the roots installed extensions declare, every discovered tool collection and the
core itself. `tool_find_roots_extension_rows` is the ONE resolver of extension tool roots — the
`clacoto.extensions` entry points ∪ the sidecar roots of the installed plugins (the plugin mode,
`docs/rule/ecosystem.md`) — used by the search floors and by the usage stats alike. It is a catalog
law, not a ranking law — it needs `tool_catalog`, `project` and `clacoto_extensions`, and nothing
of the search hub. It lives here for the consumers that stand below the hub and may not import
it: the outcome record (`outcome_base` asks it which Do modules the catalog knows), the recipe
store (which maps a module back to its file) and the usage stats. `tool_find` imports every name
back and keeps answering under its own historical names (`_roots`, `_scan`, `_tag`,
`_auto_roots`, `_extension_roots`, `_ROOTS_SCAN`), so no consumer of the hub changes.

The order of the bases is the ranking order: project roots first, installed extension roots and
other collections next, `clacoto-tools` last among collections, and the core root last. Each
collection is one search root labelled `[<name> <version>]`; the discovery is the
`clacoto.collections` entry-point group only (`tool_collections`). The inventory of one root is
taken once per process — the cache is `TOOL_FIND_ROOTS_SCAN`, a plain dict: whoever clears it
clears the same object for the hub and for these consumers.
"""
import contextlib
import contextvars
import os

from functools import lru_cache, wraps
from pathlib import Path

from clacoto.project.project import (CLACOTO_DIR, CLACOTO_SRC_LEGACY_NAME, CLACOTO_SUBMODULE_DIR,
                                     CLACOTO_TOOLS_NAME, clacoto_tool_dirs)
from clacoto.tool_.tool_catalog import (TOOL_CATALOG_NESTED_SRC, TOOL_CATALOG_ROOT, tool_catalog,
                                        tool_catalog_covers)
from clacoto.tool_.tool_collections import (TOOL_COLLECTIONS_DEFAULT_NAME, tool_collections,
                                            tool_collections_by_name)

# Extra roots, `os.pathsep`-separated: the environment's say in what the search looks at.
TOOL_FIND_ROOTS_ENV = 'TOOL_FIND_ROOTS'
# A root's inventory once per process — see `tool_find_roots_scan`.
TOOL_FIND_ROOTS_SCAN: dict[str, list[dict]] = {}
# The extension rows behind the cached root tuple: the docs search reuses them without a
# second entry-point discovery in the same run.
_EXTENSION_ROWS_CACHE: tuple = ()
_EXTENSION_ROWS_SOURCE = None

# The memo of one command: `{'roots': {key: (bases, skipped)}, 'scan': {key: records}}`. The
# search calls `tool_find_roots` many times per command — the ranking, the memory read, the
# penalties, the recipes, the map, the chain text — and inside a scope they all receive the
# same resolved `(bases, skipped)`: one resolution per arguments + cwd + `TOOL_FIND_ROOTS`,
# one inventory load per root, the lists shared, never re-derived. The context variable is the
# lifetime itself — `tool_find_roots_scope` opens it at a command entry, empty by default —
# so the scope lives for ONE command, not for the life of the process: a long-lived consumer
# (an API service, a hooks worker, a report build, a test run) entering each search sees an
# edited, added or removed tool file at the next one, because the next scope re-calls
# `tool_catalog`, which re-checks the tree by its `stat` marks. Outside any scope nothing here
# is remembered; only the shared `TOOL_FIND_ROOTS_SCAN` applies, as it always did. Because the
# resolved lists are shared within the scope, consumers read them as they are: no record and
# no list of a base is changed in place (the scorer copies records before marking them — see
# `_tool_find_prepare`). Threads and asyncio requests start in their own context, which is
# what keeps parallel searches from sharing a half-built memo.
_ROOTS_MEMO = contextvars.ContextVar('tool_find_roots_memo', default=None)


@contextlib.contextmanager
def _tool_find_roots_scope():
    """Open (or join) the roots memo of one command; the outermost entry owns its lifetime."""
    if _ROOTS_MEMO.get() is not None:
        yield
        return
    token = _ROOTS_MEMO.set({'roots': {}, 'scan': {}})
    try:
        yield
    finally:
        _ROOTS_MEMO.reset(token)


def _roots_scoped(fn):
    """Run a search entry with the command's roots memo open: nested entries join the outer one."""
    @wraps(fn)
    def _wrapped(*args, **kwargs):
        with _tool_find_roots_scope():
            return fn(*args, **kwargs)
    return _wrapped


def _tool_find_roots_memo_key(extra, root) -> tuple:
    """What a roots resolution depends on besides its arguments: the folder and the env it reads."""
    items = [extra] if isinstance(extra, (str, Path)) else list(extra or [])
    given = tuple(str(item) for item in items if str(item).strip())
    return (given, str(root or ''), os.getcwd(), os.environ.get(TOOL_FIND_ROOTS_ENV, ''))


# The public door of the command scope for the consumers that run many searches in one process
# (an API service, a hooks worker, a report build): wrap each search request with it, and the
# request resolves the roots once while the next request sees the edited tree again. The alias
# is a name binding, not a `def` — the catalog indexes functions, not aliases, so the corpus
# of the search (and every ranking) stays exactly as it was.
tool_find_roots_scope = _tool_find_roots_scope


def tool_find_roots(extra=None, root=None) -> tuple[list[dict], list[str]]:
    """Search roots: project ones first, extensions and collections next, the core root last.

Search: search roots of a project, which folders the search looks at, resolve the tool roots, skipped project roots.    A root is a directory whose subdirectories are namespaces (like `clacoto` itself: the
    `ci_/` package with `ci_*.py` files); the inventory is taken by the same `tool_catalog`,
    there is no separate scanner for the project. Duplicate paths count once. Duplicate
    containment counts once too: a root inside a root (`src` of the checkout beside the
    checkout itself) is a second inventory of the same files — the outer root is kept, the
    inner goes out before the scan, without losing a record; a root the outer walk does not
    index (`.clacoto/tools` inside the project — the branch is pruned there) stays. A missing
    or empty **project** root is not an error: it goes into `skipped`; an empty shared layer
    silently gives an empty output, as before.

    Args:
        extra: roots from `--root`; the paths from `TOOL_FIND_ROOTS` are added to them.
        root: the core root; empty — the one where `tool_catalog` lives.

    Returns:
        (bases, skipped): bases — `{base, tag, default, records}` in ranking order; skipped —
        the paths of the skipped **given** project roots.
    """
    # One command, one resolution: the same arguments from the same folder with the same env
    # give the same lists to everyone (`_tool_find_roots_scope` owns the lifetime; outside a
    # scope nothing is remembered and every call resolves, as it always did).
    memo = _ROOTS_MEMO.get()
    memo_key = None
    if memo is not None:
        memo_key = _tool_find_roots_memo_key(extra, root)
        got = memo['roots'].get(memo_key)
        if got is not None:
            return got
    default = Path(root) if root else TOOL_CATALOG_ROOT
    if isinstance(extra, (str, Path)):  # one root as a string must not break apart character by character
        extra = [extra]
    given = [item for item in (extra or []) if str(item).strip()]
    env = os.environ.get(TOOL_FIND_ROOTS_ENV, '')
    given += [item for item in env.split(os.pathsep) if item.strip()]

    bases: list[dict] = []
    skipped: list[str] = []
    seen: set[str] = set()
    # The given roots turn off the auto-search: since the human named the roots — the order is theirs.
    todo = [(item, True, {}) for item in given]
    todo += [(item, False, {}) for item in ([] if given else tool_find_roots_auto())]
    # Installed extensions are machine-wide, like the layer itself: their tool roots are
    # searched even when the human named project roots (docs/rule/ecosystem.md, base ← extensions).
    todo += [(item, False, {}) for item in tool_find_roots_extensions()]
    # Every collection is one root; the discovery is the entry-point group, never a hardcoded
    # import. The monorepo exception: when the checkout carries the tools member tree, that
    # tree is inventoried by the default root walk — the installed collection copy would
    # index every universal tool twice, and twice the same name costs the top ranks.
    member = _member_tools_spot(Path(default).resolve())
    for collection in tool_collections():
        if member and collection['name'] == TOOL_COLLECTIONS_DEFAULT_NAME:
            continue
        todo.append((collection['root'], False, {'collection': collection}))
    todo.append((default, False, {'core': True}))

    candidates: list[tuple[Path, bool, dict]] = []
    for item, is_project, meta in todo:
        base = Path(item).resolve()
        key = str(base)
        if key in seen:
            continue
        seen.add(key)
        candidates.append((base, is_project, meta))

    # A root inside another root is inventoried by the outer walk already — the inner one
    # is dropped before the scan, so the tree is walked once, not twice.
    todo = [(base, is_project, meta) for base, is_project, meta in candidates
            if not any(tool_catalog_covers(other, base) for other, _, _ in candidates
                       if other != base)]

    for base, is_project, meta in todo:
        collection = meta.get('collection')
        package = collection['package'] if collection else ''
        records = tool_find_roots_scan(base, package=package)
        if not records:
            if is_project and not tool_find_roots_declaration_only(base):
                skipped.append(str(base))
            continue

        if collection:
            tag = collection['tag']
            layer = {'kind': ('clacoto-tools' if collection['name'] == TOOL_COLLECTIONS_DEFAULT_NAME
                              else 'collection'),
                     'name': collection['name'], 'version': collection['version'],
                     'package': collection['package'], 'core': ''}
        else:
            tag = tool_find_roots_tag(base)
            layer = None
        bases.append({
            'base': base,
            'tag': tag,
            'default': str(base) == str(Path(default).resolve()),
            'records': records,
            'layer': layer,
        })

    # The order decides the ties: the project roots before the shared layer, inside the order — as given.
    bases.sort(key=lambda item: item['default'])
    _layers(bases, Path(default).resolve())

    result = (bases, skipped)
    if memo is not None:
        memo['roots'][memo_key] = result
    return result


def tool_find_roots_layer_text(layer: dict) -> str:
    """One line for a base's `layer` tag: the source and the version it carries.

    Search: layer tag wording, which distribution carries this root, tools version per row.
    """
    kind = layer.get('kind', '')
    if not kind:
        return 'clacoto-tools: not installed'
    parts = []
    if kind in ('clacoto', 'shared'):
        parts.append(f"clacoto {layer.get('core', '')}".strip())
    if kind in ('clacoto-tools', 'shared'):
        parts.append(f"clacoto-tools {layer.get('version', '')}".strip())
    if kind == 'collection':
        parts.append(f"{layer.get('name', '')} {layer.get('version', '')}".strip())
    return ' + '.join(parts)


@lru_cache(maxsize=1)
def tool_find_roots_tools_layer() -> tuple[list[Path], dict]:
    """The installed `clacoto-tools` collection root and its meta (the compatibility reader).

    Search: tools distribution root, where the universal tools live, missing tools layer,
    collection version for the search roots.

    The resolver reads the collection rows discovered through `clacoto.collections`; it does
    not import a hardcoded package. Without the collection it names no root and answers
    `missing`. Failure-soft: a broken metadata backend degrades to `missing`, never raises.
    Answered once per process (`lru_cache` — the same rule as the root inventory; a test that
    changes the entry points clears it).
    """
    try:
        row = tool_collections_by_name(TOOL_COLLECTIONS_DEFAULT_NAME)
    except Exception:                        # noqa: BLE001 — broken metadata means no tools root
        return [], {'source': 'missing', 'version': ''}
    if not row:
        return [], {'source': 'missing', 'version': ''}
    return [row['root']], {'source': 'installed', 'version': row['version']}


def tool_find_roots_scan(base: Path, package: str = '') -> list[dict]:
    """A root's inventory once per process: the header and the search both call `tool_find_roots`.

Search: inventory of one root once per run, cached tool catalog scan, roots scan memo.    The cache lives until the end of the run — for the CLI it is seconds of saving without
    losing freshness (files do not change within one run). The output copies records, the
    cache is not dirtied.
    """
    if not base.is_dir():
        return []
    key = str(base) if not package else f'{base}\0{package}'
    # Inside a command the inventory lives with the roots memo: the next command re-calls
    # `tool_catalog`, which re-checks the tree by its `stat` marks and sees an edited, added
    # or removed file. Outside one the shared process dict applies, as before — consumers
    # that clear `TOOL_FIND_ROOTS_SCAN` clear the same object the hub reads.
    memo = _ROOTS_MEMO.get()
    table = TOOL_FIND_ROOTS_SCAN if memo is None else memo['scan']
    if key not in table:
        records = tool_catalog(base, package=package)
        table[key] = records
        if table is not TOOL_FIND_ROOTS_SCAN:
            # write-through: consumers that stand outside the scope (the stats report) keep
            # finding the warmed inventory; the scope itself never reads these entries back
            TOOL_FIND_ROOTS_SCAN[key] = records
    return table[key]


def tool_find_roots_auto() -> list[Path]:
    """The project root by itself, from cwd: `.clacoto/` (or `src/` for un-migrated) of the git toplevel, full of namespaces.

Search: auto tool roots from cwd, project clacoto tools folder, find the project without --root.    The global instruction calls the search from the project directory without `--root`;
    without this auto-root the project tools (`.clacoto/provider_/…`) stay invisible, and
    the agent writes its own over the ready-made. No git, no roots, or no `*_` in them —
    not a warning, but silence: cwd can be any directory.
    """
    top = tool_find_roots_git_toplevel(Path.cwd())
    if top is None:
        return []
    return [base for base in clacoto_tool_dirs(top) if tool_find_roots_has_namespaces(base)]


def tool_find_roots_extension_rows() -> list:
    """(tool root, extension name) rows of every installed extension — the one resolver the search and the stats share.

Search: extension tool root rows, entry points union plugin sidecars, which extension owns a root, newest installed plugin version.    Two sources, both discovered and neither named (rule 6, `docs/rule/ecosystem.md`): the
    `clacoto.extensions` entry-point registrations (pip mode) and the sidecar `tool_roots` of
    the installed enabled plugins (plugin mode — the registry names them, the newest installed
    record per plugin). The roots keep their declaring extension's name so the Retro chip can
    say `plugin: <name>` for a tool that lives on a sidecar floor. De-duplicated by real path,
    entry points first; each source is failure-soft on its own — a broken discovery contributes
    nothing, never a crash. An extension that stands on the machine twice, as an installed
    package and as a plugin, is one floor: the plugin's copy is kept, because `cct` runs it.

    Returns:
        list[tuple[Path, str]]: existing root directories with the extension name, in order.
    """
    rows: list[tuple] = []
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions
        for extension in clacoto_extensions():
            for root in extension['tool_roots']:
                rows.append((root, str(extension.get('name') or '')))
    except Exception:  # noqa: BLE001 — a broken pip-mode discovery adds no floor
        pass
    try:
        from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_plugin_tool_root_rows
        rows.extend(clacoto_stats_plugin_tool_root_rows())
    except Exception:  # noqa: BLE001 — a broken registry adds no floor
        pass
    floors: dict[tuple, tuple] = {}
    for root, name in rows:
        real = os.path.realpath(str(root))
        # A package keeps its folder name wherever it stands; a later row is the plugin's copy.
        package = os.path.basename(real) if os.path.isfile(os.path.join(real, '__init__.py')) else ''
        if package or real not in floors:
            floors[package or real] = (root, name)
    out, seen = [], set()
    for root, name in floors.values():
        key = os.path.realpath(str(root))
        if key not in seen:
            seen.add(key)
            out.append((root, name))
    return out


def tool_find_roots_extension_rows_cached() -> list:
    """The extension rows already discovered for the root tuple; discover once when absent.

    Search: cached extension rows, reuse extension discovery, docs roots extension rows.

    The root discovery and a later docs hint in the same run share one entry-point walk; a
    changed resolver, a cleared root cache or a fresh process discovers again.
    """
    global _EXTENSION_ROWS_SOURCE
    current = tool_find_roots_extension_rows
    if _EXTENSION_ROWS_SOURCE is not current:
        tool_find_roots_extensions.cache_clear()
    if tool_find_roots_extensions.cache_info().currsize == 0:
        tool_find_roots_extensions()
    return list(_EXTENSION_ROWS_CACHE)


@lru_cache(maxsize=1)
def tool_find_roots_extensions() -> tuple:
    """Tool roots of installed extensions, once per process — discovery is failure-soft.

Search: extension tool roots, installed plugin floors to search, discover extension roots.    The base names no extension: it discovers whatever declares the `clacoto.extensions`
    entry point AND whatever the installed plugin registry lists with a sidecar
    (`docs/rule/ecosystem.md`) — one resolver, `tool_find_roots_extension_rows`. A broken or
    absent discovery is an empty tuple, never a crash of the search.
    """
    global _EXTENSION_ROWS_CACHE, _EXTENSION_ROWS_SOURCE
    try:
        rows = tuple(tool_find_roots_extension_rows())
        _EXTENSION_ROWS_CACHE = rows
        _EXTENSION_ROWS_SOURCE = tool_find_roots_extension_rows
        return tuple(root for root, _name in rows)
    except Exception:  # noqa: BLE001 — an extension must never knock the search down
        _EXTENSION_ROWS_CACHE = ()
        _EXTENSION_ROWS_SOURCE = tool_find_roots_extension_rows
        return ()


def tool_find_roots_git_toplevel(start: Path) -> Path | None:
    """The nearest ancestor with `.git` — the same as `git rev-parse --show-toplevel`.

Search: git toplevel of a directory, nearest ancestor with git, project root by path."""
    for base in (start, *start.parents):
        if (base / '.git').exists():
            return base
    return None


def tool_find_roots_has_namespaces(base: Path) -> bool:
    """A tool directory — a root if it holds directories like `dashboard_/` under it.

Search: a folder of namespaces, is this a tool root, directories ending with underscore."""
    if not base.is_dir():
        return False
    return any(p.is_dir() and len(p.name) > 1 and p.name.endswith('_')
               for p in base.iterdir())


def tool_find_roots_declaration_only(base: Path) -> bool:
    """A root with only project declarations: the project has no topics there and none is promised.

Search: declaration-only tool root, a project with no topics yet, empty root not a warning.    A core-only project after the layer move: `.clacoto/tools` is set up for the search
    declaration, real `*_` topics have not appeared there yet — there is no indexable
    content, but it is not a layout error. An empty or ghost root does not lose the
    warning: without declarations it stays empty.
    """
    try:
        kids = [p for p in base.iterdir() if p.is_dir() and p.name.endswith('_')]
    except OSError:
        return False
    return bool(kids) and all(p.name in TOOL_CATALOG_NESTED_SRC for p in kids)


def tool_find_roots_tag(base: Path) -> str:
    """The short root label for the output: `acme-service-ai/.clacoto/tools`, `clacoto`.

Search: short root label, tag a search root, project tools root shown in the output."""
    base = Path(base).resolve()
    if base.name in (CLACOTO_SUBMODULE_DIR, 'py_modules'):
        return base.name                                    # the layer checkout: short, by name
    if base.parent.name == CLACOTO_DIR \
            and base.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME):
        return f'{base.parent.parent.name}/{CLACOTO_DIR}/{base.name}'  # `.clacoto/tools` — two levels up
    return f'{base.parent.name}/{base.name}' if base.parent.name else (base.name or '.')


def _layers(bases: list, default: Path) -> None:
    """Fill the `layer` tag of the core base; collection bases already carry theirs."""
    core_key = os.path.realpath(str(default))
    core_version = ''
    try:
        from clacoto.clacoto.clacoto_extensions import _base_version
        core_version = _base_version()
    except Exception:  # noqa: BLE001 — the tag degrades to the name, never stops the search
        pass
    for base in bases:
        key = os.path.realpath(str(base['base']))
        if key == core_key:
            base['layer'] = {'kind': 'clacoto', 'version': '', 'core': core_version}
        elif base.get('layer') is None:
            base['layer'] = None


def _member_tools_spot(default: Path) -> Path | None:
    """The workspace member's package dir beside the core root — the monorepo mark.

    Search: monorepo member tools spot, installed collection duplicate, checkout tools tree.
    The member sits at the checkout root, so the search climbs from the core root upward a
    few floors; a wheel install (site-packages floors) and the split layouts (no member dir)
    find nothing: there the installed collection root stays the tools source of the search.
    """
    for floor in (default, *default.parents):
        spot = floor / 'clacoto-tools' / 'clacoto_tools'
        if spot.is_dir():
            return spot
    return None
