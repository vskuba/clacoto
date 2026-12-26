"""Root discovery and layout helpers for the `clacoto_tools` package.

Search: layer layout, where the clacoto_tools package lives, root discovery, module address by path.
Documentation: api

The package is a regular Python package at the repository root: the checkout root holds
`clacoto_tools/` beside `pyproject.toml`, and an installed wheel puts the same `clacoto_tools/`
folder in `site-packages`. Both layouts are found from this file's own path: the layer root is the
directory that contains the `clacoto_tools` package directory (the checkout root or
`site-packages`), while the package directory itself is the `clacoto_tools` folder.

`CLACOTO_PATH_ROOT` names a base checkout when the core lives outside this install (the tools
wheel can sit in `site-packages` while the base floors stand in a checkout). An explicit root
argument always wins, the environment variable is the process-wide answer, and the root around
this file is the fallback for a standalone tools checkout or an installed wheel.

The module keeps the public helpers the core and the tools use: root and layer lookup, module
address and file conversion, package-area ownership, conflict reports, and the small bootstrap
record. Imports of the tools themselves use the canonical `clacoto_tools.<pkg>` addresses; no
short-name alias finder or path rewriting is installed at import time.
"""
import os
import sys

# Directory containing this module's package: `<root>/clacoto_tools` in a checkout or
# `<site-packages>/clacoto_tools` when installed.
CLACOTO_PATH_PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
# Root around this package: the checkout root or the site-packages directory.
CLACOTO_PATH_CORE = os.path.dirname(CLACOTO_PATH_PACKAGE_DIR)
# The explicit base root of a checkout whose core floors live elsewhere.
CLACOTO_PATH_ROOT_ENV = 'CLACOTO_PATH_ROOT'

# Layout names kept for callers that read them: this package, the base checkout's src layout,
# and the floor directories a base checkout may carry.
CLACOTO_PATH_PACKAGE = 'clacoto_tools'
CLACOTO_PATH_SRC = 'src'
CLACOTO_PATH_CORE_PACKAGE = 'clacoto'
CLACOTO_PATH_HOOKS = 'hooks'
CLACOTO_PATH_SCRIPTS = 'scripts'
CLACOTO_PATH_FLOORS = (CLACOTO_PATH_HOOKS, CLACOTO_PATH_SCRIPTS)

# TRANSITION: universal packages and modules whose name changed. The table stays under the same
# name so the core can keep annotating old-year statistics lines and project tool configs.
CLACOTO_PATH_RENAMED = {
    'browser_': 'browser', 'gnome_': 'gnome', 'gpu_': 'gpu',
    'jetbrains_': 'jetbrains', 'person_': 'person',
    'qdrant_': 'qdrant', 'symfony_': 'symfony', 'tiktok_': 'tiktok', 'tmux_': 'tmux',
    'video_': 'video', 'whatsapp_': 'whatsapp', 'x11_': 'x11',
    'ai': 'ai_', 'config': 'config_', 'microphone': 'microphone_',
    'state': 'state_', 'translator': 'translator_',
    'tests_e2e': 'tests_.e2e',
    'ai_.ai_thread': 'ai_.framework.ai_framework_dispatch',
    'mysql_.backup_engine': 'mysql_.mysql_backup',
    'mysql_.sql_export': 'mysql_.mysql_export',
    'mysql_.repository.abstract_repository': 'mysql_.mysql_repository',
    'sqllite3': 'sqlite3_',
    'sqllite3.sqllite3_': 'sqlite3_.sqlite3_',
    'sqllite3.sqllite3_llm_short_memory': 'ai_.ai_memory_short',
    'translator_': 'translate_',
    'translator_.translator_': 'translate_.translate_engine',
    'email_.email_': 'email_.email_address',
    'http_.http_card': 'media_.http_.http_card',
    'image_.image_sbi': 'media_.image_.image_sbi',
    'web_.web_rpc': 'media_.web_.web_rpc',
}


class ClacotoBootstrap:
    """What one public bootstrap answers: the root it put on the path and its version record.

    Search: bootstrap result fields install path commit sha version, what the clacoto bootstrap returns

    `install_path` is the resolved root; `git_commit_sha` and `version` are empty for a plain
    checkout or an importable wheel without a plugin registry card. Tuple-like: the three fields
    unpack in order.
    """
    __slots__ = ('install_path', 'git_commit_sha', 'version')

    def __init__(self, install_path, git_commit_sha='', version=''):
        self.install_path = install_path
        self.git_commit_sha = git_commit_sha
        self.version = version

    def __iter__(self):
        return iter((self.install_path, self.git_commit_sha, self.version))

    def __eq__(self, other):
        return isinstance(other, ClacotoBootstrap) and tuple(self) == tuple(other)

    def __repr__(self):
        return (f'ClacotoBootstrap(install_path={self.install_path!r}, '
                f'git_commit_sha={self.git_commit_sha!r}, version={self.version!r})')


def clacoto_path_ancestors(here: str) -> list:
    """The directory and all its parents up to the filesystem root.

    Search: ancestor directories, parent chain of a path, walk up to the filesystem root.

    Args:
        here: starting directory path.

    Returns:
        list: `here`, then each parent up to and including the filesystem root.
    """
    out = [here]
    while True:
        parent = os.path.dirname(here)
        if parent == here:
            return out
        out.append(parent)
        here = parent


def clacoto_path_fold_renamed(name: str) -> str:
    """A module address with its registered renames folded.

    Search: fold a renamed module address, old name to new name fold, renamed package fold

    The longest registered old prefix wins, and the folding repeats until saturation: a chained
    rename (`translator.translator` -> `translator_.translator_` -> the new engine) arrives in one
    call. A single-component package rename folds its namesake module too. An address with no
    registered rename comes back unchanged.
    """
    return _fold_renamed_in(str(name), CLACOTO_PATH_RENAMED)


def clacoto_path_root(root=None) -> str:
    """The layer root this process lays out: explicit argument, `CLACOTO_PATH_ROOT`, or this package's parent.

    Search: explicit base root, CLACOTO_PATH_ROOT environment root, which layer root is laid out

    The root is the directory containing the `clacoto_tools` package (the checkout root, or
    `site-packages` in a wheel). A base checkout whose core lives elsewhere is named by
    `CLACOTO_PATH_ROOT`; an explicit argument always wins.
    """
    if root is not None and str(root):
        return os.path.abspath(str(root))
    env = os.environ.get(CLACOTO_PATH_ROOT_ENV, '').strip()
    if env:
        return os.path.abspath(env)
    return CLACOTO_PATH_CORE


def clacoto_path_expand(core=None) -> list:
    """Put the layer root on `sys.path` and return the entries added.

    Search: lay out the layer root on sys.path, put the package root on the import path, extend sys.path for the layer

    The package directory is never put on `sys.path` themselves: the root that contains
    `clacoto_tools` is enough to import the package. Idempotent: entries already standing are
    not duplicated.
    """
    root = clacoto_path_root(core)
    added = []
    have = {os.path.realpath(item or os.getcwd()) for item in sys.path}
    if os.path.realpath(root) not in have:
        sys.path.append(root)
        added.append(root)
    return added


def clacoto_path_package_guard(core=None) -> list:
    """Keep the package directory itself off `sys.path`; return the entries removed.

    Search: package directory off sys.path, remove package roots from sys.path.
    """
    root = clacoto_path_root(core)
    packages = [os.path.realpath(one) for one in _clacoto_path_package_dirs(root, include_self=True)]
    removed, kept = [], []
    for entry in sys.path:
        real = os.path.realpath(entry) if entry else entry
        if any(real == package or real.startswith(package + os.sep) for package in packages):
            removed.append(entry)
        else:
            kept.append(entry)
    if removed:
        sys.path[:] = kept
    return removed


def clacoto_path_topic_dirs(core=None) -> list:
    """Directories to search for tools: the layer root, plus base floors that exist.

    Search: which layer directories to search for tools in, searchable topic directories list, directories the tool search covers
    """
    root = clacoto_path_root(core)
    dirs = []
    for name in CLACOTO_PATH_FLOORS:
        floor = os.path.join(root, name)
        if os.path.isdir(floor):
            dirs.append(floor)
    if os.path.isdir(_clacoto_path_package_dir(root)):
        dirs.append(root)
    return dirs


def clacoto_path_layer_packages(core=None) -> set:
    """The layer's top-level package names under its package directories.

    Search: list the layer top-level package names, which packages exist in the layer, layer package name set
    """
    return _clacoto_path_package_names(core, include_self=True)


def clacoto_path_layer_dirs(core=None) -> list:
    """Package directories for listings and labels: one directory per top-level package.

    Search: layer package directories, list of packages of the layer.
    """
    from pathlib import Path    # lazily: listings do not run at startup

    dirs = []
    for base in _clacoto_path_package_dirs(core, include_self=True):
        folder = Path(base)
        try:
            dirs.extend(child for child in folder.iterdir()
                        if child.is_dir() and not child.name.startswith(('__', '.')))
        except OSError:
            pass
    return sorted(set(dirs), key=lambda path: (path.name, str(path)))


def clacoto_path_layer_root(start=None):
    """Layer root by a file or directory inside it.

    Search: find the layer root, locate the clacoto_tools checkout directory, layer root from a start directory or env variable

    A tools checkout is recognized by `pyproject.toml` beside `clacoto_tools/`; an installed
    wheel by the ancestor that holds `clacoto_tools/`. A base checkout is recognized by its
    `src/clacoto` core tree or its project marker. With empty input the configured root is
    returned.
    """
    from pathlib import Path    # lazily: this path does not occur at startup

    if not start:
        return Path(clacoto_path_root())
    here = os.path.abspath(str(start))
    if os.path.isfile(here):
        here = os.path.dirname(here)
    explicit = clacoto_path_root()
    self_tree = os.path.realpath(CLACOTO_PATH_PACKAGE_DIR)
    here_real = os.path.realpath(here)
    if (here_real == self_tree or here_real.startswith(self_tree + os.sep)):
        if (os.path.realpath(explicit) != os.path.realpath(CLACOTO_PATH_CORE)
                and not _clacoto_path_is_checkout(explicit)
                and os.path.isdir(os.path.join(explicit, 'src', 'clacoto', 'clacoto'))):
            return Path(explicit)                 # installed tools answer with the base around them
    for base in clacoto_path_ancestors(here):
        if _clacoto_path_is_checkout(base):
            return Path(base)
        if os.path.isfile(os.path.join(base, CLACOTO_PATH_PACKAGE, 'path.py')):
            return Path(base)                     # installed wheel: site-packages holds the package
    if explicit != CLACOTO_PATH_CORE:
        explicit_real = os.path.realpath(explicit)
        if here_real == explicit_real or here_real.startswith(explicit_real + os.sep):
            return Path(explicit)
    return Path(CLACOTO_PATH_CORE)


def clacoto_path_module_name(where, core=None) -> str:
    """Module name by a file path: `clacoto_tools/config_/config_env.py` -> `clacoto_tools.config_.config_env`.

    Search: module name from a file path, fold a path into a dotted module name, name a module by its location

    Absolute paths are made relative to the layer root when they lie inside it; relative paths are
    read from the layer root. Both the tools package (`clacoto_tools/...`) and a base checkout's
    core package (`src/clacoto/...`, `clacoto/...`) keep their package name in the address.
    """
    text = str(where)
    if os.path.isabs(text):
        roots = [clacoto_path_root(core), CLACOTO_PATH_CORE] if core is not None else \
            [clacoto_path_root(), CLACOTO_PATH_CORE]
        for root in roots:
            real_root = os.path.realpath(root)
            real_text = os.path.realpath(text)
            if real_text == real_root or real_text.startswith(real_root + os.sep):
                text = os.path.relpath(text, root)
                break
    text = text.replace(os.sep, '/')
    if text.endswith('.py'):
        text = text[:-3]
    parts = [part for part in text.split('/') if part not in ('', '.')]
    if parts and parts[-1] == '__init__':
        parts = parts[:-1]
    if len(parts) > 2 and parts[0] == CLACOTO_PATH_SRC and parts[1] == CLACOTO_PATH_CORE_PACKAGE:
        parts = [CLACOTO_PATH_CORE_PACKAGE] + parts[2:]
    elif len(parts) > 2 and parts[0] == CLACOTO_PATH_CORE_PACKAGE:
        pass                                      # installed base package: clacoto/<pkg>/... already an address
    return '.'.join(parts)


def clacoto_path_module_path(module: str, core=None):
    """Module file by name: `clacoto_tools.config_.config_env` -> `.../clacoto_tools/config_/config_env.py`; none -> None.

    Search: module file by its name, find where a module lives on disk, resolve a dotted address to a file path

    The canonical address starts with `clacoto_tools`; a base core address (`clacoto.<pkg>`) is
    searched in the base package directory when one is present. A short address (`config_.config`)
    also resolves under the package directory for callers that still pass it.
    """
    from pathlib import Path    # lazily: statistics needs the module address, not startup

    parts = [part for part in str(module).split('.') if part]
    if not parts:
        return None
    root = clacoto_path_root(core)
    package_dirs = _clacoto_path_package_dirs(root, include_self=True)
    suffix = parts
    bases = []
    if parts[0] == CLACOTO_PATH_PACKAGE:
        suffix = parts[1:]
        bases.extend(package_dirs)
    elif parts[0] == CLACOTO_PATH_CORE_PACKAGE:
        suffix = parts[1:]
        bases.extend(package_dirs)
        bases.extend([os.path.join(root, CLACOTO_PATH_SRC), root])
    else:
        bases.extend(package_dirs)
        bases.extend([os.path.join(root, CLACOTO_PATH_SRC), root])
    for base in bases:
        target = os.path.join(base, *suffix)
        if os.path.isfile(target + '.py'):
            return Path(target + '.py')
        if os.path.isfile(os.path.join(target, '__init__.py')):
            return Path(target)
    return None


def clacoto_path_owner(base, path) -> str:
    """Name of the package area a file inside the root belongs to.

    Search: which package area a file belongs to, package-area name of a layer file, area owner by path

    `clacoto_tools/config_/config_env.py` -> `config_`, `src/clacoto/tool_/tool_find.py` ->
    `tool_`, `src/clacoto/hook_/claude_hook/...` -> `claude_hook`. A flat path -> the first component.
    """
    text = str(path).replace(os.sep, '/')
    rel = os.path.relpath(text, str(base)).replace(os.sep, '/')
    if rel.startswith('..'):
        text_real = os.path.realpath(text)
        for package in _clacoto_path_package_dirs(base, include_self=True):
            parent = os.path.realpath(os.path.dirname(str(package)))
            if text_real == parent or text_real.startswith(parent + os.sep):
                rel = os.path.relpath(text, parent).replace(os.sep, '/')
                break
    parts = [part for part in rel.split('/') if part not in ('', '.')]
    if len(parts) > 2 and parts[0] == CLACOTO_PATH_SRC and parts[1] == CLACOTO_PATH_CORE_PACKAGE:
        return parts[2]
    if parts and parts[0] in (CLACOTO_PATH_PACKAGE, CLACOTO_PATH_CORE_PACKAGE) and len(parts) > 1:
        return parts[1]
    if parts and parts[0] in CLACOTO_PATH_FLOORS and len(parts) > 1:
        return parts[1]
    return parts[0] if parts else ''


def clacoto_path_module_alias(module) -> str:
    """The current module name by its former address: old-year statistics lines.

    Search: current module name from its former address, rename a module keep statistics keys, old address to new module name
    """
    return '.'.join(_legacy_module_parts(str(module).split('.')))


def clacoto_path_alias_install(core=None, renamed=None) -> bool:
    """Put the short-name alias finder at the front of `sys.meta_path`, once per process.

    Search: install the short-name alias finder, old short module names keep importing, alias finder at the front of meta path

    The former short and deprecated module names stay aliases of the canonical
    `clacoto_tools.<pkg>...` modules: `mysql_.mysql_query` and the old renamed addresses reach
    the same module object. Returns True when the finder was added by this call; an existing
    finder is extended when a later caller supplies extra rename rows (the core registers its
    own rows this way) and stays one finder per process.

    Args:
        core: base root; empty — `clacoto_path_root()`.
        renamed: extra `old -> new` rows the caller owns (the core's package rows); empty — the
            universal table alone.
    """
    rows = dict(CLACOTO_PATH_RENAMED)
    if renamed:
        rows.update(renamed)
    package_dirs = _clacoto_path_package_dirs(core, include_self=True)
    names = _clacoto_path_package_names(core, include_self=True)
    if not names:
        return False
    names |= {old.split('.')[0] for old in rows
              if _fold_renamed_in(old, rows).split('.')[0] in names}
    for finder in sys.meta_path:
        if getattr(finder, '_clacoto_alias_finder', False):
            merged = dict(getattr(finder, '_renamed', {}))
            merged.update(rows)
            dirs = list(dict.fromkeys([*package_dirs, *getattr(finder, '_package_dirs', ())]))
            names = set(names) | set(getattr(finder, '_names', ()))
            finder.update(names, dirs, merged)
            return False
    sys.meta_path.insert(0, _ClacotoAliasFinder(names, package_dirs, rows))
    return True


def clacoto_path_conflicts(roots) -> list:
    """Where same-named packages from different path directories still lose content: a report.

    Search: same-named packages losing content silently, which package copy is never imported, package name conflict report

    Rows {'kind', 'package', 'winner', 'hidden'}; kind `module` for a shadowed `.py` module and
    `init` for a package `__init__.py` with real code that never runs. A glue-only init file is
    not a conflict.
    """
    homes = {}
    for root in roots:
        try:
            with os.scandir(str(root)) as it:
                entries = [(entry.name, entry.path) for entry in it]
        except OSError:
            continue
        for name, spot in sorted(entries):
            if name.startswith(('__', '.')):
                continue
            try:
                if os.path.isdir(spot):
                    homes.setdefault(name, []).append(spot)
            except OSError:
                continue
    rows = []
    for name, spots in homes.items():
        rows.extend(_conflict_rows(name, spots))
    return sorted(rows, key=lambda row: (row['package'], row['kind'], row['hidden']))


def clacoto_path_shadowing(file, roots=None) -> list:
    """Rows about one file being created, same shape as `clacoto_path_conflicts`.

    Search: what would a new file shadow, same-named file earlier on the path, shadowing rows for a file being created
    """
    where = os.path.abspath(str(file))
    base = os.path.basename(where)
    pkg = os.path.basename(os.path.dirname(where))
    if not base.endswith('.py') or not pkg or pkg.startswith(('__', '.')):
        return []
    spots = []
    for root in (roots if roots is not None else sys.path):
        try:
            spot = os.path.join(os.path.abspath(str(root)), pkg)
            if os.path.isdir(spot) and not any(one == spot for one in spots):
                spots.append(spot)
        except (ValueError, TypeError):
            continue
    own = os.path.dirname(where)
    if not any(os.path.realpath(one) == os.path.realpath(own) for one in spots):
        spots.append(own)
    return [row for row in _conflict_rows(pkg, spots, pending=(own, base))
            if row['winner'] == where or row['hidden'] == where]


def clacoto_path_bootstrap(settings_dir=None, root=None):
    """Put a clacoto layer root on `sys.path` and answer its bootstrap record.

    Search: bootstrap the clacoto base onto sys.path, put the installed clacoto on the import path, one public bootstrap

    The explicit root wins, then `CLACOTO_PATH_ROOT`, then this package's own root. A root that
    holds no layer package directory is refused (None). `settings_dir` is kept in the signature
    for callers from the plugin-registry era; this library has no plugin registry.

    Returns:
        ClacotoBootstrap or None.
    """
    candidate = root or os.environ.get(CLACOTO_PATH_ROOT_ENV, '').strip() or CLACOTO_PATH_CORE
    candidate = os.path.realpath(str(candidate))
    if not os.path.isdir(_clacoto_path_package_dir(candidate)):
        return None
    if candidate in sys.path:
        sys.path.remove(candidate)
    sys.path.insert(0, candidate)
    clacoto_path_expand(candidate)
    return ClacotoBootstrap(install_path=candidate, git_commit_sha='', version='')


def clacoto_path_demote(near_file, script_dir: str = ''):
    """Move the launched file's directory below the layer root on `sys.path`.

    Search: demote the script directory below the floors, launched file directory must not shadow the packages, sys.path order for a hook file run
    """
    if not script_dir and near_file:
        script_dir = os.path.dirname(os.path.realpath(near_file))
    for one in [item for item in sys.path if os.path.realpath(item or os.getcwd()) == script_dir]:
        sys.path.remove(one)
    sys.path.append(script_dir)


def _fold_renamed_in(name: str, rows: dict) -> str:
    parts = name.split('.')
    while True:
        best, best_len = '', 0
        for old in rows:
            old_parts = old.split('.')
            if len(old_parts) > best_len and parts[:len(old_parts)] == old_parts:
                best, best_len = old, len(old_parts)
        if not best:
            return '.'.join(parts)
        new_parts = rows[best].split('.')
        if '.' not in best and len(parts) > 1 and parts[1] == best:
            parts = new_parts + new_parts + parts[2:]
        else:
            parts = new_parts + parts[best_len:]


def _clacoto_path_package_dir(root: str) -> str:
    """The directory whose children are the packages: `clacoto_tools` in this layout."""
    tools = os.path.join(root, CLACOTO_PATH_PACKAGE)
    if os.path.isdir(tools):
        return tools
    # Base checkout compatibility: the core packages live under `src/clacoto`; a base wheel uses
    # `clacoto`. The tools package still lives in `clacoto_tools` beside it when present.
    src = os.path.join(root, CLACOTO_PATH_SRC, CLACOTO_PATH_CORE_PACKAGE)
    if os.path.isdir(src):
        return src
    if os.path.isdir(os.path.join(root, CLACOTO_PATH_CORE_PACKAGE)):
        return os.path.join(root, CLACOTO_PATH_CORE_PACKAGE)
    return tools


def _clacoto_path_is_checkout(base: str) -> bool:
    """Whether `base` is a source checkout rather than an installed wheel's site-packages."""
    base = os.path.abspath(str(base))
    if (os.path.isfile(os.path.join(base, 'pyproject.toml'))
            and os.path.isfile(os.path.join(base, CLACOTO_PATH_PACKAGE, 'path.py'))):
        return True
    if os.path.isdir(os.path.join(base, CLACOTO_PATH_SRC, CLACOTO_PATH_CORE_PACKAGE)):
        return True
    if all(os.path.exists(os.path.join(base, part)) for part in ('requirements.txt', 'project_/project_.py')):
        return True
    if os.path.isfile(os.path.join(base, 'tools', 'dev', 'project_', 'project_.py')):
        return True
    return False


def _clacoto_path_self_is_tools() -> bool:
    """Whether this module's own install is the standalone tools package."""
    return os.path.isdir(CLACOTO_PATH_PACKAGE_DIR)


def _clacoto_path_package_dirs(root=None, include_self=True) -> list:
    """Package directories for `root` (and optionally this module's own install)."""
    out = []
    seen = set()
    explicit = clacoto_path_root(root)
    candidates = [explicit]
    same_tree = os.path.realpath(explicit) == os.path.realpath(CLACOTO_PATH_CORE)
    if include_self and (same_tree or _clacoto_path_self_is_tools()):
        candidates.append(CLACOTO_PATH_CORE)
    for candidate in candidates:
        package = _clacoto_path_package_dir(candidate)
        real = os.path.realpath(package)
        if real not in seen and os.path.isdir(package):
            seen.add(real)
            out.append(package)
    return out


def _clacoto_path_package_names(root=None, include_self=False) -> set:
    """Top-level package names under the package directories of `root`."""
    names = set()
    for base in _clacoto_path_package_dirs(root, include_self=include_self):
        try:
            with os.scandir(base) as it:
                for entry in it:
                    if entry.name.startswith(('__', '.')):
                        continue
                    if entry.is_dir():
                        names.add(entry.name)
                    elif entry.name.endswith('.py'):
                        names.add(entry.name[:-3])
        except OSError:
            pass
    return names


class _ClacotoAliasLoader:
    """Loader of an alias: the module object is the already-imported canonical module."""

    def __init__(self, real: str, real_spec):
        self._real = real
        self._real_spec = real_spec

    def create_module(self, spec):
        import importlib
        return importlib.import_module(self._real)

    def exec_module(self, module):
        return None

    def get_code(self, fullname):
        loader = getattr(self._real_spec, 'loader', None)
        if loader is None or not hasattr(loader, 'get_code'):
            return None
        return loader.get_code(self._real)


class _ClacotoAliasFinder:
    """Meta-path finder: an old short or renamed name imports the SAME `clacoto_tools` module."""

    _clacoto_alias_finder = True
    _path_finder = None
    _loading = False

    def __init__(self, names, package_dirs, renamed=None):
        self.update(names, package_dirs, renamed)

    def update(self, names, package_dirs, renamed=None):
        dirs = package_dirs if isinstance(package_dirs, (list, tuple)) else [package_dirs]
        self._names = frozenset(names)
        self._package_dirs = tuple(os.path.realpath(one) for one in dirs)
        self._renamed = dict(CLACOTO_PATH_RENAMED)
        if renamed:
            self._renamed.update(renamed)
        self._renamed_heads = {old.split('.')[0] for old in self._renamed}

    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split('.')
        top = parts[0]
        if top == CLACOTO_PATH_PACKAGE:
            if self._loading or len(parts) < 2 or parts[1] not in self._renamed_heads:
                return None
            folded = self._canonical('.'.join(parts[1:]))
            if folded == '.'.join(parts[1:]):
                return None
            return self._alias_spec(fullname, f'{CLACOTO_PATH_PACKAGE}.{folded}')
        if top not in self._names or self._loading:
            return None
        if top in sys.builtin_module_names or top in getattr(sys, 'stdlib_module_names', ()):
            return None
        if self._path_finder is None:
            self._path_finder = _prime_path_finder()
            if self._path_finder is None:
                return None
        if path is None:
            spec = self._path_finder.PathFinder.find_spec(fullname, None)
            if spec is None:
                return self._alias_spec(fullname)
            where = _spec_home(spec)
            if where is None or not self._under_layer(where):
                return None
            return self._alias_spec(fullname)
        spec = self._path_finder.PathFinder.find_spec(fullname, path)
        if spec is not None:
            where = _spec_home(spec)
            if where is None or not self._under_layer(where):
                return None
            return self._alias_spec(fullname)
        return self._alias_spec(fullname)

    def _under_layer(self, where: str) -> bool:
        real = os.path.realpath(where)
        return any(real.startswith(directory + os.sep) for directory in self._package_dirs)

    def _canonical(self, fullname: str) -> str:
        return _fold_renamed_in(fullname, self._renamed)

    def _alias_spec(self, fullname: str, real: str = ''):
        import importlib.util
        real = real or f'{CLACOTO_PATH_PACKAGE}.{self._canonical(fullname)}'
        try:
            found = importlib.util.find_spec(real)
        except (ImportError, ValueError, ModuleNotFoundError):
            return None
        if found is None:
            return None
        spec = importlib.util.spec_from_loader(fullname, _ClacotoAliasLoader(real, found),
                                               origin=found.origin)
        if spec is not None and found.submodule_search_locations is not None:
            spec.submodule_search_locations = list(found.submodule_search_locations)
        return spec


def _prime_path_finder():
    """`importlib.machinery` for the finder, imported once under a re-entry guard."""
    machinery = sys.modules.get('importlib.machinery')
    if machinery is None:
        _ClacotoAliasFinder._loading = True
        try:
            import importlib.machinery as machinery_mod
            machinery = machinery_mod
        except ImportError:
            machinery = None
        finally:
            _ClacotoAliasFinder._loading = False
    return machinery if getattr(machinery, 'PathFinder', None) is not None else None


# ------------------------------------------------------------------ internals


def _spec_home(spec):
    """The directory or file a found spec lives at: its origin, or the first search location."""
    if spec.origin:
        return spec.origin
    locations = spec.submodule_search_locations
    try:
        return str(locations[0])
    except (IndexError, TypeError):
        return None


def _conflict_rows(name: str, spots, pending=None) -> list:
    """Conflicts of one package name across its directories, earlier spot wins."""
    uniq = []
    for spot in spots:
        if not any(os.path.realpath(one) == os.path.realpath(spot) for one in uniq):
            uniq.append(spot)
    if len(uniq) < 2:
        return []
    files = []
    for spot in uniq:
        try:
            with os.scandir(spot) as it:
                names = {entry.name for entry in it}
        except OSError:
            names = set()
        if pending and pending[0] == spot:
            names = names | {pending[1]}
        files.append(names)
    rows = []
    for i, later in enumerate(uniq[1:], start=1):
        for one in sorted(files[i]):
            if not one.endswith('.py'):
                continue
            winner = None
            for j in range(i):
                if one in files[j]:
                    winner = uniq[j]
                    break
            if winner is None:
                continue
            if one == '__init__.py':
                if _init_is_code(os.path.join(later, one)):
                    rows.append({'kind': 'init', 'package': name,
                                 'winner': os.path.join(winner, one),
                                 'hidden': os.path.join(later, one)})
            else:
                rows.append({'kind': 'module', 'package': name,
                             'winner': os.path.join(winner, one),
                             'hidden': os.path.join(later, one)})
    return rows


def _init_is_code(where) -> bool:
    """Whether the package `__init__.py` holds more than a docstring and `extend_path` glue."""
    try:
        import ast      # lazily: the conflict report needs it, the layer startup does not
        with open(where, encoding='utf-8', errors='replace') as fh:
            tree = ast.parse(fh.read())
    except (OSError, ValueError):
        return True
    body = list(tree.body)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == '__path__'):
            continue
        return True
    return False


def _legacy_module_parts(parts: list) -> list:
    """Folded former names for statistics lines (`claude_.hook.*` -> `claude_hook.*`)."""
    legacy = {('claude_', 'hook'): ('claude_hook',),
              ('clacoto', 'hook_', 'claude_hook'): ('claude_hook',),   # the statistics keep one name for a hook
              ('hook_', 'claude_hook'): ('claude_hook',),
              ('claude_', 'plugin'): ('claude_plugin',),
              ('claude_', 'claude_ext'): ('claude_plugin', 'claude_plugin_ext')}
    parts = list(parts)
    changed = True
    while changed:
        changed = False
        for old, new in legacy.items():
            if tuple(parts[:len(old)]) == old:
                parts = list(new) + parts[len(old):]
                changed = True
        if len(parts) > 2 and tuple(parts[:2]) == ('claude_hook', 'gate'):
            # The gate folder is gone: `gate.claude_hook_gate_deploy` and the older
            # `gate.claude_gate_deploy` both fold to `claude_hook_deploy`.
            parts = ['claude_hook', _legacy_gate_stem(str(parts[2])), *parts[3:]]
            changed = True
    return parts


def _legacy_gate_stem(stem: str) -> str:
    """The current stem of a former `gate` module: `claude_hook_gate_*` / `claude_gate_*`
    both become `claude_hook_*`, and the policy module becomes `claude_hook_policy`."""
    if stem in ('claude_hook_gate', 'claude_gate'):
        return 'claude_hook_policy'
    if stem.startswith('claude_hook_gate_'):
        return 'claude_hook_' + stem[len('claude_hook_gate_'):]
    if stem.startswith('claude_gate_'):
        return 'claude_hook_' + stem[len('claude_gate_'):]
    return stem


# Keep the old short and renamed module addresses answering during the transition.
clacoto_path_alias_install()
