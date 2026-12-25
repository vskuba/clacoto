"""
Namespace affinity 0–10: how closely `ssh_` and `mysql_`, `adb_` and `jira_` work together.

Search: namespace affinity, area relatedness, tool chain step choice, wrapper finder.
Documentation: tool_find_chain

Needed when building a tool chain: a step has two similar candidates from different areas —
the one whose area is more closely tied to the areas of the neighbouring steps wins («phone
screenshot» next to `adb_` steps goes to `adb_`, not to a neighbouring area). The scores are
**computed, not stored**: a hand-made table for a hundred namespaces is thousands of pairs, and
it goes stale with the first new namespace. There are two sources, and each on its own is
evidence of a tie:

* **imports** — modules of area A import area B (`whatsapp_report` → `pdf_`);
* the `tool_usage` **journal** — tools of two areas were run in one session right after each
  other within a window (`TOOL_FIND_AFFINITY_WINDOW_S`): this shows a tie absent from the
  code (`jira_` and `http_` in an agent's hands).

The pair score — the larger of the two; an area with itself — 10. Saturation: this many ties
(`TOOL_FIND_AFFINITY_IMPORT_FULL` imports, `TOOL_FIND_AFFINITY_JOURNAL_FULL` moves) already
give 10, beyond that the count does not grow.

    python3 -m tool_.tool_find_affinity adb_          # the area's neighbours by score
    python3 -m tool_.tool_find_affinity adb_ jira_    # one pair score with a breakdown
    python3 -m tool_.tool_find_affinity               # the most tied pairs of the layer

The same walk serves `tool_find_wraps`: which shared-layer functions are wrapped by project
modules — a project step search picks the wrapper on the step, not the wrapped.

⚠ Affinity tells **areas** apart, not tools inside one: `ssh_put` vs `ssh_x` it will not
judge — they share the same neighbours. That is the word search and voting's job.
⚠ An empty journal is not an error: only the imports remain.
"""
import argparse
import ast
import hashlib
import os
import pickle
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog_namespace

TOOL_FIND_AFFINITY_MAX = 10
TOOL_FIND_AFFINITY_IMPORT_FULL = 5     # this many import lines between areas — a full tie
TOOL_FIND_AFFINITY_JOURNAL_FULL = 5    # this many A↔B moves in sessions — a full tie
TOOL_FIND_AFFINITY_WINDOW_S = 600      # a move counts if the runs are no more than 10 minutes apart
TOOL_FIND_AFFINITY_IMPORTS_VERSION = 1  # stored affinity imports format; editing the walk — +1


def tool_find_affinity(roots=None, journal=None) -> dict:
    """Compute the affinity of all pairs of areas; return {'pairs': {frozenset: score}, 'imports', 'journal'}.

    Search: affinity of all area pairs, how related are two namespaces, area affinity table from imports and journal

    Args:
        roots: roots with namespace subdirectories (like `clacoto`); empty — the shared layer.
        journal: `tool_usage` events as a list; None — the default journal is read,
            `[]` — without a journal (imports only).

    Returns:
        dict: `pairs` — a 0–10 score per pair of areas (an area with itself is not stored,
        see `tool_find_affinity_pair`); `imports` and `journal` — raw counters per pair, for the breakdown.
    """
    bases = tuple(str(Path(r).resolve()) for r in (roots or [TOOL_CATALOG_ROOT]))
    imports = _imports(bases)
    if journal is None:
        from clacoto.tool_.tool_usage import tool_usage_load
        journal = tool_usage_load()
    moves = _journal_moves(journal, {one for pair in imports for one in pair})
    pairs = {}
    for pair in set(imports) | set(moves):
        pairs[pair] = max(_scale(imports.get(pair, 0), TOOL_FIND_AFFINITY_IMPORT_FULL),
                          _scale(moves.get(pair, 0), TOOL_FIND_AFFINITY_JOURNAL_FULL))
    return {'pairs': pairs, 'imports': dict(imports), 'journal': dict(moves)}


def tool_find_affinity_pair(a: str, b: str, table: dict) -> int:
    """A 0–10 pair score of areas from a ready `tool_find_affinity` table; own area — 10, no tie — 0.

    Search: pair score of two areas, how close are these namespaces, affinity score of an area pair
    """
    a, b = _norm(a), _norm(b)
    if a == b:
        return TOOL_FIND_AFFINITY_MAX
    return table['pairs'].get(frozenset((a, b)), 0)


def tool_find_affinity_namespace(record: dict) -> str:
    """The area of a `tool_find` hit (or a module name `logs_.logs_x`): the first path segment.

    Search: area of a find hit or module name, first path segment of a hit, which namespace is this hit
    """
    where = record.get('where', '') if isinstance(record, dict) else str(record)
    return _norm(tool_catalog_namespace(_strip_clacoto(where.replace('\\', '/'))).split('.')[0])


def tool_find_wraps(roots=None) -> dict:
    """Who wraps what: {(shared module path, name): project module path}.

    Search: who wraps what shared module to project module, which project module wraps a layer function, wrapping map

    Needed for the project step search: a step found a Clacoto function but the project calls
    it through its own wrapper — the wrapper must be chosen, not the wrapped. The scan — the
    same as for the affinity imports (`file_walk` + AST over namespace directories), only it
    looks at imports **from beyond** the root: what sits in the roots themselves does not count
    as a project wrapper.

    Args:
        roots: project roots with namespace subdirectories; empty — nothing is scanned.

    Returns:
        dict: the key — a pair (shared module path `a/b.py`, imported name); on a whole-module
        import the name is `*`; the first importing module counts as the wrapper.
    """
    return _wraps(tuple(str(Path(r).resolve()) for r in roots or []))


# ── implementation details ──


def _pip_layer_dirs(base) -> list:
    """Namespace directories of a root without `clacoto_path`: the pip layouts.

    A checkout root with `src/clacoto/` — the packages under it plus the root's own
    non-floor children and the `hooks/`/`scripts/` packages; a plain root (the project's
    `.clacoto/tools`, an installed `clacoto/` package dir) — its child directories.
    """
    base = Path(base)
    src = base / 'src' / 'clacoto'
    if not src.is_dir():
        return sorted((p for p in base.iterdir()
                       if p.is_dir() and not p.name.startswith(('__', '.'))),
                      key=lambda p: p.name)
    floors = {'src', 'tools', 'hooks', 'scripts', 'harness', 'plugin', 'plugins'}
    dirs = [p for p in base.iterdir()
            if p.is_dir() and p.name not in floors and not p.name.startswith(('__', '.'))]
    dirs += [p for p in src.iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))]
    if (src / 'hook_').is_dir():             # the hooks beside their registration are packages too
        dirs += [p for p in (src / 'hook_').iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))]
    for floor in ('hooks', 'scripts'):
        f = base / floor
        if f.is_dir():
            dirs += [p for p in f.iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))]
    return sorted(set(dirs), key=lambda p: p.name)


def _pip_owner(base, path) -> str:
    """The package area of a file under a root without `clacoto_path`.

    `src/clacoto/<pkg>/…` → `<pkg>`, `tools/<topic>/<pkg>/…` → `<pkg>` (the old layout),
    `hooks/<pkg>/…`/`scripts/<pkg>/…` → `<pkg>`, a flat path — the first component.
    """
    parts = Path(path).relative_to(base).parts
    if parts[:2] == ('src', 'clacoto'):
        if parts[2:3] == ('hook_',) and len(parts) > 4:
            return parts[3]                        # the hooks beside their registration
        return parts[2] if len(parts) > 3 else ''
    if parts and parts[0] == 'tools':
        return parts[2] if len(parts) > 3 else ''
    if parts and parts[0] in ('hooks', 'scripts') and len(parts) > 2:
        return parts[1]
    return parts[0] if parts else ''


def _norm(name: str) -> str:
    return (name or '').strip().lower()


def _resolve(name: str, table: dict) -> str:
    """An area name from the command line: `adb` → `adb_` if that area does not exist but the one with the underscore does."""
    name = _norm(name)
    known = {one for pair in table['pairs'] for one in pair}
    return name + '_' if name not in known and name + '_' in known else name


def _catalog_layer_dirs(base) -> list:
    """Layer package directories for a root; the shared layer only when the root is the catalog root.

    An explicit project or toy root lists its own packages, never the installed tools layer —
    the split wheel merges its universal packages into `clacoto_path_layer_dirs` for every
    explicit root, which would turn a project's foreign import into an internal one.
    """
    try:
        from clacoto_tools.path import clacoto_path_layer_dirs
    except ImportError:
        return _pip_layer_dirs(base)
    if Path(base).resolve() == Path(TOOL_CATALOG_ROOT).resolve():
        return clacoto_path_layer_dirs(base)
    return _pip_layer_dirs(base)


_AFFINITY_FILE_HASH = ''


def _affinity_file_hash() -> str:
    """A hash of this module's bytes: a walk edit retires every stored imports counter."""
    global _AFFINITY_FILE_HASH
    if not _AFFINITY_FILE_HASH:
        try:
            _AFFINITY_FILE_HASH = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        except OSError:
            _AFFINITY_FILE_HASH = 'unknown'
    return _AFFINITY_FILE_HASH


def _affinity_disk_path(bases: tuple, known: set) -> Path | None:
    """The stored imports counter beside the catalog cache; None — no disk copy this run."""
    raw = os.environ.get('TOOL_CATALOG_CACHE')
    if raw is not None:
        raw = raw.strip()
        if raw in ('', '0'):
            return None
        if raw:
            directory = Path(raw).parent
        else:
            directory = None
    else:
        directory = None
    if directory is None:
        directory_text = str(os.environ.get('TOOL_CATALOG_CACHE_DIR') or '').strip()
        if directory_text:
            directory = Path(directory_text)
    if directory is None:
        if 'PYTEST_CURRENT_TEST' in os.environ:
            return None
        directory = Path.home() / '.cache' / 'clacoto'
    address = repr((bases, sorted(known))).encode()
    return directory / f'tool_find_affinity.{hashlib.sha256(address).hexdigest()[:12]}.pickle'


def _affinity_stamps(base: Path) -> tuple[dict, dict]:
    """Directory mtimes and `.py` file stamps under a root (a superset of the walk's set)."""
    dirs: dict[str, int] = {}
    files: dict[str, tuple] = {}
    for folder, subdirs, names in os.walk(base):
        try:
            dirs[Path(folder).relative_to(base).as_posix()] = Path(folder).stat().st_mtime_ns
        except OSError:
            pass
        for name in names:
            if not name.endswith('.py'):
                continue
            path = Path(folder) / name
            try:
                stat = path.stat()
            except OSError:
                continue
            files[path.relative_to(base).as_posix()] = (stat.st_mtime_ns, stat.st_size)
    return dirs, files


def _affinity_stamps_hold(base: Path, saved: dict) -> bool:
    """Every recorded stamp still holds: a new or deleted file moves its folder's stamp."""
    for rel, mtime in (saved.get('dirs') or {}).items():
        try:
            if (base / rel).stat().st_mtime_ns != mtime:
                return False
        except OSError:
            return False
    for rel, mark in (saved.get('files') or {}).items():
        try:
            stat = (base / rel).stat()
        except OSError:
            return False
        if (stat.st_mtime_ns, stat.st_size) != tuple(mark):
            return False
    return True


def _imports_disk_load(bases: tuple, known: set) -> Counter | None:
    """The stored imports counter, or None when absent, broken or any source changed."""
    path = _affinity_disk_path(bases, known)
    if path is None:
        return None
    try:
        with open(path, 'rb') as handle:
            saved = pickle.load(handle)
    except (OSError, ValueError, EOFError, AttributeError, ImportError, IndexError,
            pickle.UnpicklingError, MemoryError, TypeError):
        return None
    if not isinstance(saved, dict) or saved.get('version') != TOOL_FIND_AFFINITY_IMPORTS_VERSION \
            or saved.get('file') != _affinity_file_hash() \
            or saved.get('known') != sorted(known) \
            or not isinstance(saved.get('counts'), dict):
        return None
    stamps = saved.get('stamps') or {}
    for base in bases:
        if not _affinity_stamps_hold(Path(base), stamps.get(base, {})):
            return None
    return Counter({frozenset(pair): count for pair, count in saved['counts'].items()})


def _imports_disk_store(bases: tuple, known: set, found: Counter) -> None:
    """Write the imports counter atomically, beside the catalog cache; a failure is swallowed."""
    path = _affinity_disk_path(bases, known)
    if path is None:
        return
    stamps = {base: _affinity_stamps(Path(base)) for base in bases}
    payload = {'version': TOOL_FIND_AFFINITY_IMPORTS_VERSION,
               'file': _affinity_file_hash(), 'known': sorted(known),
               'stamps': {base: {'dirs': dirs, 'files': files}
                          for base, (dirs, files) in stamps.items()},
               'counts': {tuple(sorted(pair)): count for pair, count in found.items()}}
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            pickle.dump(payload, handle)
        os.replace(tmp, path)
    except (OSError, TypeError, pickle.PicklingError):
        try:
            os.unlink(tmp)
        except OSError:
            pass


@lru_cache(maxsize=8)
def _imports(bases: tuple) -> Counter:
    """Import lines between different areas of all roots, per pair.

    The walk parses every file once per process; the counter is also stored
    beside the catalog cache, guarded by the stamps of every directory and
    `.py` file under the roots and by the layer-directory set — a new or
    edited file moves a stamp and the walk runs again.
    """
    known = {p.name for base in bases for p in _catalog_layer_dirs(base)}
    cached = _imports_disk_load(bases, known)
    if cached is not None:
        return cached
    found = _imports_walk(bases, known)
    _imports_disk_store(bases, known, found)
    return found


def _imports_walk(bases: tuple, known: set) -> Counter:
    """The imports walk itself: every `.py` file parsed once, import nodes only."""
    from clacoto_tools.file_.file_walk import file_walk
    found = Counter()
    for base in bases:
        for path in file_walk(base, suffixes=('.py',)):
            own = _pip_owner(base, path)
            if own not in known or len(path.relative_to(base).parts) < 2:
                continue
            try:
                tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for other in _imported(node):
                    if other in known and other != own:
                        found[frozenset((_norm(own), _norm(other)))] += 1
    return found


def _imported(node) -> list:
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        return [_strip_clacoto(node.module).split('.')[0]]
    if isinstance(node, ast.Import):
        return [_strip_clacoto(alias.name).split('.')[0] for alias in node.names]
    return []


def _strip_clacoto(name: str) -> str:
    """The canonical core or tools prefix folds away: the area and the path are the package's own."""
    for prefix in ('clacoto_tools.', 'clacoto.'):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


@lru_cache(maxsize=8)
def _wraps(bases: tuple) -> dict:
    """The wrapper edges of the same walk as `_imports`, but the direction — from the root outward.

    An import of an area absent from the roots themselves is the shared layer used by a root
    module. The name after `import` is kept: it is a function, and if a whole module is
    imported — `*`, the wrapper is then the whole module. Foreign names (standard library)
    land on equal terms and do not interfere: the search inventory does not have them.
    """
    from clacoto_tools.file_.file_walk import file_walk
    found = {}
    for base in bases:
        known = {p.name for p in _pip_layer_dirs(base)}
        for path in sorted(file_walk(base, suffixes=('.py',))):
            rel = path.relative_to(base)
            if len(rel.parts) < 2 or _pip_owner(base, path) not in known:
                continue
            try:
                tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                for mod, name in _wrap_edges(node):
                    if mod.split('/')[0] not in known:  # from beyond the root — the shared layer
                        found.setdefault((mod, name), rel.as_posix())
    return found


def _wrap_edges(node) -> list:
    """The wrapper edges from an import node: `(module path, name)`; the name `*` — the whole module."""
    if isinstance(node, ast.ImportFrom) and node.module and not node.level:
        module = _strip_clacoto(node.module)
        if '.' in module:  # from a.b import f — f lives in a/b.py
            return [(module.replace('.', '/') + '.py', alias.name) for alias in node.names]
        # from a import b — b is either the module a/b.py or a name from the package a: nothing here can tell,
        # the `*` key catches the first form, and the second simply never matches a hit.
        return [(f"{module}/{alias.name}.py", '*') for alias in node.names]
    if isinstance(node, ast.Import):
        return [(_strip_clacoto(alias.name).replace('.', '/') + '.py', '*') for alias in node.names]
    return []


def _journal_moves(events: list, known: set) -> Counter:
    """Moves between areas: neighbouring runs of one session within a window.

    The area from the journal is taken if it is known by imports or named by the layer rule —
    with a trailing `_` (the project's `logs_`); the rest (`src.x` — a path prefix) is skipped.
    """
    last = {}
    moves = Counter()
    for event in sorted(events, key=lambda e: e.get('t', 0)):
        name = _strip_clacoto(event.get('name') or '')
        here = _norm(name.split('.')[0])
        if event.get('kind') != 'run' or '.' not in name or not (here in known or here.endswith('_')):
            continue
        session = event.get('session') or event.get('project') or ''
        prev = last.get(session)
        if prev and prev[0] != here and event.get('t', 0) - prev[1] <= TOOL_FIND_AFFINITY_WINDOW_S:
            moves[frozenset((prev[0], here))] += 1
        last[session] = (here, event.get('t', 0))
    return moves


def _scale(count: int, full: int) -> int:
    return round(TOOL_FIND_AFFINITY_MAX * min(1.0, count / full))


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python3 -m tool_.tool_find_affinity',
                                 description='Namespace (area) affinity 0–10 from imports and the run journal')
    ap.add_argument('names', nargs='*', help='one area — its neighbours; two — the pair score')
    ap.add_argument('--root', action='append', default=None, help='root with namespaces (repeatable)')
    ap.add_argument('--no-journal', action='store_true', help='imports only')
    ap.add_argument('--limit', type=int, default=20)
    ns = ap.parse_args(argv)
    roots = (ns.root or []) + [TOOL_CATALOG_ROOT] if ns.root else None
    table = tool_find_affinity(roots, [] if ns.no_journal else None)
    if len(ns.names) == 2:
        a, b = (_resolve(x, table) for x in ns.names)
        pair = frozenset((a, b))
        print(f'{a} ↔ {b}: {tool_find_affinity_pair(a, b, table)}/10'
              f'  (imports {table["imports"].get(pair, 0)}, journal moves {table["journal"].get(pair, 0)})')
        return 0
    rows = sorted(table['pairs'].items(), key=lambda kv: -kv[1])
    if ns.names:
        me = _resolve(ns.names[0], table)
        rows = [(p, s) for p, s in rows if me in p]
    for pair, score in rows[:ns.limit]:
        a, b = sorted(pair)
        print(f'{score:>2}/10  {a} ↔ {b}  (imports {table["imports"].get(pair, 0)},'
              f' moves {table["journal"].get(pair, 0)})')
    return 0


if __name__ == '__main__':
    sys.exit(_main())
