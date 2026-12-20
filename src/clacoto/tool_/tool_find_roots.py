"""
Which roots a project's tool catalog lives on — the search roots, without the search.

Search: project tool roots, the search roots law, which folders hold a catalog, root inventory once
per run, extension tool roots resolver.

`tool_find` searches the roots this module names: the project's own `.clacoto/tools` (or the
legacy `src`), the roots installed extensions declare, and the shared layer.
`tool_find_roots_extension_rows` is the ONE resolver of extension tool roots — the
`clacoto.extensions` entry points ∪ the sidecar roots of the installed plugins (the plugin mode,
`docs/ecosystem.md`) — used by the search floors and by the usage stats alike. It is a catalog
law, not a ranking law — it needs `tool_catalog`, `project` and `clacoto_extensions`, and nothing
of the search hub. It lives here for the consumers that stand below the hub and may not import
it: the outcome record (`outcome_base` asks it which Do modules the catalog knows), the recipe
store (which maps a module back to its file) and the usage stats. `tool_find` imports every name
back and keeps answering under its own historical names (`_roots`, `_scan`, `_tag`,
`_auto_roots`, `_extension_roots`, `_ROOTS_SCAN`), so no consumer of the hub changes.

The order of the bases is the ranking order (project roots first, the shared layer last), and
the inventory of one root is taken once per process — the cache is `TOOL_FIND_ROOTS_SCAN`, a
plain dict: whoever clears it clears the same object for the hub and for these consumers.

The shared layer itself grew two-sided ahead of the split (contract.md, plan §4.6): the universal
tools are either the core's own tree (today — one physical root) or the installed `clacoto-tools`
distribution (a separate root discovered through `importlib.metadata` and the `clacoto` namespace
`__path__`). `tool_find_roots_tools_layer` is the ONE resolver of that question; every base of the
shared layer carries a `layer` tag (`kind` + `version`), and a root inside a root stays one base —
the shared `site-packages/clacoto` of a split install is inventoried once, not twice.
"""
import os
from functools import lru_cache
from pathlib import Path

from clacoto.project.project import (CLACOTO_DIR, CLACOTO_SRC_LEGACY_NAME, CLACOTO_SUBMODULE_DIR,
                                     CLACOTO_TOOLS_NAME, clacoto_tool_dirs)
from clacoto.tool_.tool_catalog import (TOOL_CATALOG_NESTED_SRC, TOOL_CATALOG_ROOT, tool_catalog,
                                        tool_catalog_covers)

# Extra roots, `os.pathsep`-separated: the environment's say in what the search looks at.
TOOL_FIND_ROOTS_ENV = 'TOOL_FIND_ROOTS'
# A root's inventory once per process — see `tool_find_roots_scan`.
TOOL_FIND_ROOTS_SCAN: dict[str, list[dict]] = {}


def tool_find_roots(extra=None, root=None) -> tuple[list[dict], list[str]]:
    """Search roots: project ones first, installed extensions next, the shared layer last.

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
        root: the shared layer; empty — the one where `tool_catalog` lives.

    Returns:
        (bases, skipped): bases — `{base, tag, default, records}` in ranking order, the shared
        layer bases carrying the `layer` provenance tag (see `_layers`); skipped — the paths
        of the skipped **given** project roots.
    """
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
    todo = [(item, True) for item in given]
    todo += [(item, False) for item in ([] if given else tool_find_roots_auto())]
    # Installed extensions are machine-wide, like the layer itself: their tool roots are
    # searched even when the human named project roots (docs/ecosystem.md, base ← extensions).
    todo += [(item, False) for item in tool_find_roots_extensions()]
    # After the split the universal tools live in their own installed distribution; until
    # then the resolver names no extra root and the shared layer stays the core's own tree.
    tools_roots, tools_meta = tool_find_roots_tools_layer()
    todo += [(item, False) for item in tools_roots]
    todo.append((default, False))

    candidates: list[tuple[Path, bool]] = []
    for item, is_project in todo:
        base = Path(item).resolve()
        if str(base) in seen:
            continue
        seen.add(str(base))
        candidates.append((base, is_project))

    # A root inside another root is inventoried by the outer walk already — the inner one
    # is dropped before the scan, so the tree is walked once, not twice.
    todo = [(base, is_project) for base, is_project in candidates
            if not any(tool_catalog_covers(other, base) for other, _ in candidates
                       if other != base)]

    for base, is_project in todo:
        records = tool_find_roots_scan(base)
        if not records:
            if is_project and not tool_find_roots_declaration_only(base):
                skipped.append(str(base))
            continue

        bases.append({
            'base': base,
            'tag': tool_find_roots_tag(base),
            'default': str(base) == str(Path(default).resolve()),
            'records': records,
        })

    # The order decides the ties: the project roots before the shared layer, inside the order — as given.
    bases.sort(key=lambda item: item['default'])
    _layers(bases, tools_roots, tools_meta, Path(default).resolve())

    return bases, skipped


def tool_find_roots_layer_text(layer: dict) -> str:
    """One line for a base's `layer` tag: the source and the version it carries.

    Search: layer tag wording, which distribution carries this root, tools version per row.
    """
    kind = layer.get('kind', '')
    if kind == 'bundled' or not kind:
        return 'clacoto-tools: bundled (same tree)'
    parts = []
    if kind in ('clacoto', 'shared'):
        parts.append(f"clacoto {layer['core']}".strip())
    if kind in ('clacoto-tools', 'shared'):
        parts.append(f"clacoto-tools {layer['version']}".strip())
    return ' + '.join(parts)


@lru_cache(maxsize=1)
def tool_find_roots_tools_layer() -> tuple[list[Path], dict]:
    """Where the universal tools live: the installed `clacoto-tools` roots and the layer meta.

    Search: tools distribution root, where the universal tools live, bundled same tree layer,
    namespace path discovery, tools version for the search roots.

    Until the split lands no distribution answers and the resolver says `bundled` — the shared
    layer is the core's own tree, one root. After it the distribution's own directory names the
    version and the place, and the `clacoto` namespace `__path__` is the second look (an install
    puts both halves beside each other). A root equal to the core's or inside another is not
    filtered here — `tool_find_roots` dedups roots the way it always did. Failure-soft: a broken
    metadata degrades to `bundled`, never raises. Answered once per process (`lru_cache` —
    the same rule as the root inventory; a test that installs a fake distribution clears it).
    """
    try:
        from clacoto.clacoto.clacoto_versions import (CLACOTO_TOOLS_DIST, clacoto_tools_state)
        state = clacoto_tools_state()
    except Exception:  # noqa: BLE001 — the reader out of reach: the same-tree answer stands
        return [], {'source': 'bundled', 'version': ''}
    if state['source'] != 'installed':
        return [], {'source': 'bundled', 'version': ''}

    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(candidate) -> None:
        try:
            path = Path(candidate).resolve()
            key = os.path.realpath(str(path))
        except OSError:
            return
        if (key in seen or not path.is_dir()
                or not tool_find_roots_has_namespaces(path)):
            return
        seen.add(key)
        dirs.append(path)

    try:
        import importlib.metadata
        dist = importlib.metadata.distribution(CLACOTO_TOOLS_DIST)
        _add(dist.locate_file('clacoto'))               # `clacoto/` under the dist's own root
    except Exception:  # noqa: BLE001 — metadata half-broken: the namespace path may still answer
        pass
    try:
        import clacoto
        import clacoto.clacoto as _core_pkg
        entries = list(getattr(clacoto, '__path__', []))
        # The dir that carries the core package is the core's own — a namespace path entry
        # standing there is the checkout itself or the shared wheel dir, never a tools root.
        core_dir = os.path.realpath(str(Path(_core_pkg.__file__).resolve().parent.parent))
    except Exception:  # noqa: BLE001 — not importable at all: the metadata answer stands
        entries, core_dir = [], ''
    for one in entries:
        if not core_dir or os.path.realpath(str(one)) != core_dir:
            _add(one)

    return dirs, {'source': 'installed', 'version': state['version']}


def tool_find_roots_scan(base: Path) -> list[dict]:
    """A root's inventory once per process: the header and the search both call `tool_find_roots`.

Search: inventory of one root once per run, cached tool catalog scan, roots scan memo.    The cache lives until the end of the run — for the CLI it is seconds of saving without
    losing freshness (files do not change within one run). The output copies records, the
    cache is not dirtied.
    """
    if not base.is_dir():
        return []
    if str(base) not in TOOL_FIND_ROOTS_SCAN:
        TOOL_FIND_ROOTS_SCAN[str(base)] = tool_catalog(base)
    return TOOL_FIND_ROOTS_SCAN[str(base)]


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

Search: extension tool root rows, entry points union plugin sidecars, which extension owns a root, newest installed plugin version.    Two sources, both discovered and neither named (rule 6, `docs/ecosystem.md`): the
    `clacoto.extensions` entry-point registrations (pip mode) and the sidecar `tool_roots` of
    the installed enabled plugins (plugin mode — the registry names them, the newest installed
    record per plugin). The roots keep their declaring extension's name so the Retro chip can
    say `plugin: <name>` for a tool that lives on a sidecar floor. De-duplicated by real path,
    entry points first; each source is failure-soft on its own — a broken discovery contributes
    nothing, never a crash.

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
    out, seen = [], set()
    for root, name in rows:
        key = os.path.realpath(str(root))
        if key not in seen:
            seen.add(key)
            out.append((root, name))
    return out


@lru_cache(maxsize=1)
def tool_find_roots_extensions() -> tuple:
    """Tool roots of installed extensions, once per process — discovery is failure-soft.

Search: extension tool roots, installed plugin floors to search, discover extension roots.    The base names no extension: it discovers whatever declares the `clacoto.extensions`
    entry point AND whatever the installed plugin registry lists with a sidecar
    (`docs/ecosystem.md`) — one resolver, `tool_find_roots_extension_rows`. A broken or
    absent discovery is an empty tuple, never a crash of the search.
    """
    try:
        return tuple(root for root, _name in tool_find_roots_extension_rows())
    except Exception:  # noqa: BLE001 — an extension must never knock the search down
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


def _layers(bases: list, tools_roots: list, tools_meta: dict, default: Path) -> None:
    """The `layer` tag of the shared-layer bases: which distribution carries each root's files.

    `bundled` — today's state, the universal tools are the core's own tree; `clacoto-tools` —
    a base discovered as the installed tools distribution; `clacoto` — the core root when the
    tools live apart; `shared` — one physical root carrying both halves (the split wheel shares
    `site-packages/clacoto`, so it stays one base with both versions). Project and extension
    floors carry no tag: their rows belong to no distribution.
    """
    tool_keys = {os.path.realpath(str(item)) for item in tools_roots}
    core_key = os.path.realpath(str(default))
    core_version = ''
    if tools_meta['source'] == 'installed':
        try:
            from clacoto.clacoto.clacoto_extensions import _base_version
            core_version = _base_version()
        except Exception:  # noqa: BLE001 — the tag degrades to the name, never stops the search
            pass
    for base in bases:
        key = os.path.realpath(str(base['base']))
        if key == core_key:
            if tools_meta['source'] != 'installed':
                base['layer'] = {'kind': 'bundled', 'version': '', 'core': ''}
            elif tool_keys and not tool_keys - {core_key}:
                base['layer'] = {'kind': 'shared', 'version': tools_meta['version'],
                                 'core': core_version}
            else:
                # the tools were found elsewhere (or not at all): this root is the core's own
                base['layer'] = {'kind': 'clacoto', 'version': '', 'core': core_version}
        elif key in tool_keys:
            base['layer'] = {'kind': 'clacoto-tools', 'version': tools_meta['version'],
                             'core': ''}
