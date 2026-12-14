"""
Layer layout: how clacoto's namespace packages are found once they are spread across `hooks/`, `scripts/`, and `tools/<topic>/`.

The project puts only the layer root on the path (via the `PYTHONPATH` variable, a `sys.path.insert`
line, or `pythonpath` in pytest ini) — but the layer's packages sit one floor deeper. This file lays out the floors on `sys.path` once:
it is called from `sitecustomize` (when the layer root is on `PYTHONPATH`), from the root `conftest.py` (own tests), and from the hook file wrappers
(when a hook is run as a file). A repeated import does nothing.

⚠ This file is imported at the start of every python whose layer root is on the path
(`sitecustomize`), so only `os`/`sys` here: `pathlib` is imported lazily inside the
functions that need `Path` — it is not loaded at all at startup.

Entries are written later than the layer root: the project's own packages remain
primary, `import config` in a project finds the project's `config`, not the layer's (the shadow of
`pkgutil.extend_path` still works as before).

A package of the same name found in several directories of the path is glued into one
automatically: `clacoto_path_merge_install` puts a finder at the front of `sys.meta_path`,
and a top-level package gets the union of all its directories into `__path__`, in
`sys.path` order — the project first, the layer after. The hand-written
`extend_path` glue keeps working: the finder spells locations the same way `PathFinder`
does, so the glue adds no duplicate entries. Installed libraries (stdlib, site-packages) are
excluded: a project directory of the same name is not glued into them and cannot shadow their
modules. What the merge does not fix — the same-named files inside such a package — is what
`clacoto_path_conflicts` reports; `cct doctor` and the tool gate read the report.

Three questions answered here, in one place:
    where the layer root is      → `layer_root` (also accepts the old flat layout),
    which directories to put     → `topic_dirs` (for paths), `layer_dirs` (for listings),
    how a module is named by path → `module_name` (the same address in the old layout too).

The layout itself:
    <layer>/hooks/             Claude Code hooks: the `claude_hook` package (+ the `hook.sh` launcher)
    <layer>/scripts/           plugin code: the `claude_plugin` package
    <layer>/tools/<topic>/      universal packages of six topics (data, web, media, service, system, dev),
                                session code (`tools/dev/claude_/` — the `claude_` package)

⚠ Plugins live outside the layer — each in its own marketplace. The plugin's floors are its `hooks/` and `scripts/`
directories: a search through the installations registry (`~/.claude/plugins/installed_plugins.json`)
among the enabled plugins that depend on clacoto (`clacoto_path_plugin_floors`). The former
`harness/` floor is supported for one more release as a fallback — so that old plugin installations
do not lose their extension points on the day of the layer's move.
A plugin without such a dependency gives no floor, a disabled one is not put on the path:
the repository arrives whole with each installation, and an extension noticed silently
would run in processes where nobody asked for it. The address with a floor is composed independently
of whether it is enabled (`clacoto_path_module_name`): a floor directory is not part of the address.
"""
import os
import sys

# Root of this layer checkout: the file lies in it itself. A string, not a Path — startup is cheaper.
CLACOTO_PATH_CORE = os.path.dirname(os.path.abspath(__file__))

# Layout directories of this checkout — layer names, not inherited by projects.
CLACOTO_PATH_TOOLS = 'tools'
# Code floors: plugin hooks and its python code; names from the official plugin layout.
CLACOTO_PATH_HOOKS = 'hooks'
CLACOTO_PATH_SCRIPTS = 'scripts'
# Floors of the layer's own code, put on the path next to the topics.
CLACOTO_PATH_FLOORS = (CLACOTO_PATH_HOOKS, CLACOTO_PATH_SCRIPTS)
# Former Claude Code code directory — one more release as a fallback floor for extension plugins.
CLACOTO_PATH_PLUGIN = 'harness'
# Former plugins directory inside the layer — only for old-year addresses and old projects.
CLACOTO_PATH_PLUGINS = 'plugins'

# Layer checkout markers: new — these files, old — the flat layout before the move.
_MARKER_NEW = 'clacoto_path.py'
_MARKER_OLD = ('requirements.txt', 'project_/project_.py')

_SETUP_DONE = '_clacoto_path_done'

# Where Claude Code stores the «plugin is enabled» decision: the user file (the directory can be
# reassigned by the `CLAUDE_CONFIG_DIR` variable), then the project files — in increasing
# priority. A key of the form `<name>@<anything>` in the `enabledPlugins` dictionary.
CLAUDE_SETTINGS_DIR_ENV = 'CLAUDE_CONFIG_DIR'
CLAUDE_SETTINGS_PROJECT = ('.claude/settings.json', '.claude/settings.local.json')
_CLAUDE_SETTINGS_TRUE = ('1', 'true', 'yes', 'on')
_PLUGIN_ENABLED = {}          # decision cache: settings do not change during a run

# Claude Code plugin installations registry: `<settings dir>/plugins/installed_plugins.json`;
# keys — `<name>@<marketplace>`, values — a list of records by scopes or a single record;
# a record has `installPath`. Plugin floors — `<installPath>/hooks` and `<installPath>/scripts`
# (the former `<installPath>/harness` — fallback for one more release), if the manifest
# `.claude-plugin/plugin.json` lists a dependency on clacoto. Only `os`/`json` — startup is cheap.
_PLUGIN_INSTALLS_DIR = 'plugins'
_PLUGIN_INSTALLED_FILE = 'installed_plugins.json'
_PLUGIN_MANIFEST = '.claude-plugin/plugin.json'
_DEPENDS_ON = 'clacoto'       # the dependency name that makes the plugin an extension of this layer
_PLUGIN_FLOORS = {}           # floor-search cache: home -> [(name, floor)] — do not change during a run


def clacoto_path_plugin_enabled(name, cwd=None, home=None) -> bool:
    """Whether the plugin `name` is enabled in the Claude Code settings — by the directory name, without plugin names.

    Places, in increasing priority: the user's `~/.claude/settings.json` (the directory can be
    reassigned via `CLAUDE_CONFIG_DIR`), then the project's `.claude/settings.json` and
    `.claude/settings.local.json` — the project overrides the user. The key —
    `enabledPlugins`, a name of the form `<name>@<anything>`; a value from a later place
    overrides an earlier one, an explicit false turns it off. The key is not found anywhere — disabled: «enabled
    by default» is exactly the breakage that made a foreign extension land in foreign
    processes.

    Args:
        name: plugin name — the part of the registry key before `@` (for example, `clacoto-extension`).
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
    import json                           # lazily: the settings are read by processes with plugin floors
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


def clacoto_path_expand(core=None) -> list:
    """Lay out this layout on `sys.path` and return the added entries.

    Entries are inserted right after the layer root entry (or at the end if the root is not on the path):
    the project's own packages stay above, stdlib — below. Idempotent: entries already standing
    are not duplicated.

    Args:
        core: layer root; empty — the root of this file.

    Returns:
        list: sys.path strings added by this call (empty — everything was already standing).
    """
    core_entry = str(core) if core else CLACOTO_PATH_CORE
    added = []
    # The directory of the launched file (`sys.path[0]` under `python <file>`) must not stand
    # above the floors: a `claude_hook.py` file next to `hooks/claude_hook/claude_hook_dispatch.py`
    # would shadow the same-named package. Inside the layer a scriptdir is never a shadow of the
    # project — we move it behind the floors; the project's shadow (a directory outside the layer)
    # stays where it was.
    core_real = os.path.realpath(core_entry)
    for script_dir in _script_dirs():
        if script_dir.startswith(core_real + os.sep):
            clacoto_path_demote(None, script_dir)
    # the set of realized paths is computed once: realpath over the whole sys.path for each
    # entry — that is exactly the extra milliseconds of startup
    have = _real_paths()

    # The layer root — on the path itself: without it the next round's `import clacoto_path` will not find it.
    if os.path.realpath(core_entry) not in have:
        sys.path.append(core_entry)

    for entry in clacoto_path_topic_dirs(core):
        if os.path.realpath(entry) not in have:
            added.append(entry)
            _insert_after(core_entry, entry)
            have.add(os.path.realpath(entry))
    return added


# ------------------------------------------------- automatic merge of same-named packages


class _ClacotoMergeFinder:
    """Meta-path finder: a top-level package of the same name in several path directories
    becomes one package with all those directories in `__path__`, in `sys.path` order.

    Without it two rules of the import machinery decide by accident: the first directory
    with `__init__.py` swallows a same-named directory without one (its modules are not
    visible at all), and plain directories assemble into a namespace package only when no
    `__init__.py` exists anywhere. With the finder both cases give the same result: the
    union of the directories, an earlier file wins.

    Only top-level names and only packages: a plain module or a name found in one place
    passes through untouched (`None`), so `BuiltinImporter`, `FrozenImporter` and finders
    registered after `PathFinder` keep their ordinary say.

    Installed libraries are never touched: a package whose home is an installation directory
    (stdlib or site-packages) passes through, and installation directories are not merge floors —
    a project `email/` or `test/` cannot shadow the stdlib. Floors nested below an installation
    directory (the pip layout) still merge.
    """

    _clacoto_merge_finder = True      # marker: the finder is installed once per process
    _path_finder = None               # `importlib.machinery.PathFinder`, primed once
    _loading = False                  # re-entry guard for the priming import

    def find_spec(self, fullname, path=None, target=None):
        if '.' in fullname or path is not None or self._loading:
            return None               # not top-level: the parent's `__path__` decides the rest
        if self._path_finder is None:
            self._path_finder = _prime_path_finder()
            if self._path_finder is None:
                return None           # the machinery failed to load: the usual chain decides
        spec = self._path_finder.PathFinder.find_spec(fullname, None)
        if spec is None:
            return None                       # not on the path: the rest of meta_path decides
        locations = spec.submodule_search_locations
        if locations is None:
            return None                       # a module, not a package
        try:
            first = str(locations[0])
        except (IndexError, TypeError):
            return None
        if _in_install_dir(os.path.dirname(first)):
            return None                       # an installed library: the merge never touches it
        merged = _merged_locations(fullname, locations)
        if merged is None:
            return None                       # one home, or the namespace is already whole
        spec.submodule_search_locations = merged
        return spec


def _prime_path_finder():
    """`importlib.machinery` for the finder: from `sys.modules`, importing only under the guard.

    ⚠ The import inside `find_spec` is dangerous: loading a module from the finder re-enters
    `sys.meta_path` — and this very finder. The `_loading` guard makes that re-entry a
    pass-through, so the machinery can be brought in once here and the finder body never
    imports again. In practice `sys.modules` usually has it already (`site` pulls the
    importlib machinery in during startup).
    """
    machinery = sys.modules.get('importlib.machinery')
    if machinery is None:
        _ClacotoMergeFinder._loading = True
        try:
            import importlib.machinery as machinery_mod      # noqa: F811 — once, guarded
            machinery = machinery_mod
        except ImportError:
            machinery = None
        finally:
            _ClacotoMergeFinder._loading = False
    return machinery if getattr(machinery, 'PathFinder', None) is not None else None


# Installation directories of the running interpreter: its stdlib and site-packages, and those of
# the base interpreter behind a virtual environment. A package living DIRECTLY in one of them is an
# installed library — the merge never touches it, so a project directory of the same name (`email/`,
# `test/`, `scripts/`…) is not glued into it and cannot shadow its modules. A directory BELOW an
# installation directory (a layer floor inside site-packages — the pip layout) is not itself an
# installation directory and still merges. Computed once and cached on the module; a test may point
# the cache at a fake installation.
_INSTALL_DIRS = None
_install_loading = False


def _install_key(where: str) -> str:
    """The comparison key of a directory: case-folded and symlink-resolved, both sides alike."""
    return os.path.normcase(os.path.realpath(where))


def _compute_install_dirs() -> frozenset:
    dirs = set()
    try:
        import sysconfig
        for prefix in {sys.prefix, sys.base_prefix}:
            try:
                paths = sysconfig.get_paths(vars={'base': prefix, 'platbase': prefix,
                                                  'installed_base': prefix,
                                                  'installed_platbase': prefix})
            except Exception:
                continue
            for key in ('stdlib', 'platstdlib', 'purelib', 'platlib'):
                value = paths.get(key)
                if value:
                    dirs.add(value)
    except Exception:
        pass
    try:
        import site
        try:
            for one in site.getsitepackages():
                dirs.add(one)
        except Exception:
            pass
        try:
            dirs.add(site.getusersitepackages())
        except Exception:
            pass
    except Exception:
        pass
    return frozenset(_install_key(one) for one in dirs)


def _install_dirs() -> frozenset:
    """The cached installation-directory set; computed once, never inside the finder's hot path.

    The setup block primes it before the finder is installed, so the imports here (`sysconfig`,
    `site`) cannot re-enter `find_spec`. The `_install_loading` guard is the belt for a direct
    `clacoto_path_merge_install()` call: a re-entry while computing skips nothing and recurses never.
    """
    global _INSTALL_DIRS, _install_loading
    if _INSTALL_DIRS is not None:
        return _INSTALL_DIRS
    if _install_loading:
        return frozenset()
    _install_loading = True
    try:
        _INSTALL_DIRS = _compute_install_dirs()
    finally:
        _install_loading = False
    return _INSTALL_DIRS


def _in_install_dir(where: str) -> bool:
    try:
        return _install_key(where) in _install_dirs()
    except (OSError, ValueError):
        return False


def _merged_locations(name: str, locations) -> list:
    """All `<sys.path entry>/<name>` directories in `sys.path` order; None — nothing to add.

    The spelling is `os.path.join(entry, name)` from the raw path entry, the same spelling
    `PathFinder` and `pkgutil.extend_path` use (the empty entry and `.` stand for the
    working directory there too): a hand-written `extend_path` compares entries as
    strings, so after our merge it adds no duplicates. Locations the path scan cannot
    reach (a package inside a zip archive) stay at the end.
    """
    homes = []
    for entry in sys.path:
        if not isinstance(entry, str):
            continue
        base = os.getcwd() if entry in ('', os.curdir) else entry
        if _in_install_dir(base):
            continue                          # an installation directory itself: not a merge floor
        cand = os.path.join(base, name)
        try:
            if not os.path.isdir(cand):
                continue
        except (OSError, ValueError):           # a broken path entry — nothing to merge here
            continue
        if not any(os.path.normcase(one) == os.path.normcase(cand) for one in homes):
            homes.append(cand)
    try:
        own = [str(one) for one in locations]
    except TypeError:                           # a namespace path recalculation raced with us
        return None
    # The verdict is by EXTRAS, not by list equality: a namespace `__path__` lists one
    # duplicate per sys.path entry, and a plain comparison would "improve" — i.e. replace —
    # a perfectly calculated `_NamespacePath`. No new directories — we say nothing.
    keys = [os.path.normcase(one) for one in own]
    extras = [one for one in homes if os.path.normcase(one) not in keys]
    if not extras:
        return None
    return homes + [one for one in own
                    if not any(os.path.normcase(one) == os.path.normcase(h) for h in homes)]


def clacoto_path_merge_install() -> bool:
    """Put the same-name merge finder at the front of `sys.meta_path`, once per process.

    Returns True when the finder was added by this call. The check is by the marker on the
    finder itself, not by a flag in this module: different copies of `clacoto_path` (a
    checkout and a plugin clone) import as separate modules, and each would install a
    second finder.

    Idempotent and cheap: repeated calls are one pass over `sys.meta_path`.
    """
    for finder in sys.meta_path:
        if getattr(finder, '_clacoto_merge_finder', False):
            return False
    sys.meta_path.insert(0, _ClacotoMergeFinder())
    return True


def clacoto_path_conflicts(roots) -> list:
    """Where same-named packages from different path directories still lose content: a report.

    The merge finder glues the directories together, and after it two kinds of loss stay
    silent — the report lists exactly them:
      (a) kind `module` — the same-named `.py` in a same-named package directory: an
          earlier file wins, the later copy is never imported by that name;
      (b) kind `init` — a package `__init__.py` with real code that no import ever runs,
          because an earlier directory of the same name has its own `__init__.py`
          (a glue-only file with docstring and `pkgutil.extend_path` lines is not real
          code: shadowing such a file is exactly what the glue is for).

    Args:
        roots: path directories in priority order — the project's floors first, the
            layer's floors after (the order the import machinery sees).

    Returns:
        list: rows {'kind', 'package', 'winner', 'hidden'}; empty — the merge is clean.
            The same directory under two spellings (a symlinked root) is not a conflict.

    ⚠ Reads the directories (one `scandir` per package directory); not for the import
    path — for `cct doctor`, the tool gate and the tests.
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

    The tool gate asks: `file` does not exist yet (or exists half-way); the rows say what
    its creation would hide (the file is earlier on the path) or what would hide it (a
    same-named file in an earlier directory, a shadowed package `__init__.py` with code).

    Args:
        file: the .py file being created or edited.
        roots: path directories in priority order; empty — `sys.path` as it stands.

    Returns:
        list: rows where `file` is the winner or the hidden side; empty — no shadow.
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


def _conflict_rows(name: str, spots, pending=None) -> list:
    """Conflicts of one package name across its directories, earlier spot wins.

    `pending=(spot, file)` pretends that `spot/file` exists: the tool gate asks about a
    file that is being created and is not on the disk yet.
    """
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
        return True                             # unreadable is not glue
    body = list(tree.body)
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]                         # the module docstring
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue                            # `from pkgutil import extend_path`
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == '__path__'):
            continue                            # `__path__ = extend_path(__path__, __name__)`
        return True
    return False


def clacoto_path_layer_root(start=None):
    """Layer root by a file or directory inside it; the old flat checkout too.

    A new checkout is recognized by this file, an old one (projects keep a pinned submodule) —
    by the pair `requirements.txt` + `project_/project_.py`. No false hits: a topic
    directory (`tools/dev`) does not have the second marker.

    Args:
        start: file or directory inside the layer; empty — the root of this file.

    Returns:
        Path: the layer root; with empty input — the root of this file.
    """
    from pathlib import Path    # lazily: this path does not occur at startup

    if not start:
        return Path(CLACOTO_PATH_CORE)
    here = os.path.abspath(str(start))
    if os.path.isfile(here):
        here = os.path.dirname(here)
    for base in _ancestors(here):
        if os.path.isfile(os.path.join(base, _MARKER_NEW)):
            return Path(base)
        if all(os.path.exists(os.path.join(base, part)) for part in _MARKER_OLD):
            return Path(base)
    return Path(CLACOTO_PATH_CORE)


def clacoto_path_topic_dirs(core=None) -> list:
    """Directories of this layout that should stand on the path: `hooks/`, `scripts/`, each `tools/` topic, the floor of an enabled plugin.

    Strings (for `sys.path`); the package list is given by `layer_dirs`. Topics and plugin floors are found
    by listing (topics — directories of `tools/`, floors — the installations registry), not by a list from memory:
    a new topic or a new plugin is a folder or an installation, not an edit of this file.
    The old flat layout gives an empty list: there everything lies in the root anyway.
    """
    core = str(core) if core else CLACOTO_PATH_CORE
    dirs = []
    for name in CLACOTO_PATH_FLOORS:
        floor = os.path.join(core, name)
        if os.path.isdir(floor):
            dirs.append(floor)
    tools = os.path.join(core, CLACOTO_PATH_TOOLS)
    if os.path.isdir(tools):
        try:
            with os.scandir(tools) as it:
                dirs.extend(sorted(
                    entry.path for entry in it
                    if entry.is_dir() and not entry.name.startswith(('__', '.'))))
        except OSError:
            pass
    # Floors of installed plugins: `hooks/` and `scripts/` (plus the former `harness/` — one release)
    # of plugins that depend on clacoto.
    # Only an enabled plugin's floor (`clacoto_path_plugin_enabled`) is put on the path: the
    # repository arrives whole with each installation, and without this rule the extension points
    # of foreign plugins would silently land in layer processes where nobody enabled them. The
    # plugin's own launcher puts the floor via PYTHONPATH itself — there the layout does not duplicate it.
    for name, floor in clacoto_path_plugin_floors():
        if clacoto_path_plugin_enabled(name):
            dirs.append(floor)
    return dirs


def clacoto_path_layer_dirs(core=None) -> list:
    """Layer package directories for listings and labels: the same showcase that the flat root had.

    The new layout exposes packages from all floors (`hooks/*`, `scripts/*`, `tools/<topic>/*`) plus
    what always lay in the root (`docs`, `bin`); the old — the root's children as before.
    """
    from pathlib import Path    # lazily: the package list is needed by listings, not startup

    core = Path(str(core) if core else CLACOTO_PATH_CORE)
    dirs = _child_dirs(core)
    if any((core / name).is_dir() for name in (CLACOTO_PATH_TOOLS, *CLACOTO_PATH_FLOORS)):
        dirs = [d for d in dirs
                if d.name not in (CLACOTO_PATH_TOOLS, *CLACOTO_PATH_FLOORS,
                                  CLACOTO_PATH_PLUGIN, CLACOTO_PATH_PLUGINS)]
        for base in (Path(one) for one in clacoto_path_topic_dirs(str(core))):
            dirs.extend(_child_dirs(base))
    return sorted(set(dirs), key=lambda p: p.name)


def clacoto_path_module_name(where, core=None) -> str:
    """Module name by a file path: `tools/dev/tool_/tool_find.py` → `tool_.tool_find`.

    The module address does not depend on the layout floor — in the old flat checkout as well as next to
    the `cct` entry point the module is named the same. Project (not layer) paths are returned as
    they were: they have no layout floor.

    Args:
        where: path to a .py (or a module string via `/`) relative to the layer root or absolute.
        core: layer root; needed only for absolute paths outside this checkout.

    Returns:
        str: a name of the form `package.module`; without `.py` at the end.
    """
    text = _strip_plugin_floor(str(where))     # a plugin floor from the registry — not part of the address
    text = text.replace(os.sep, '/')
    if text.endswith('.py'):
        text = text[:-3]
    parts = [p for p in text.split('/') if p not in ('', '.')]
    if parts and parts[-1] == '__init__':
        parts = parts[:-1]
    if parts and parts[0] == CLACOTO_PATH_PLUGINS and parts[2:3] == [CLACOTO_PATH_PLUGIN]:
        # The former plugin floor inside the layer — not part of the address: the module address does not
        # change when the package moves to a neighboring plugin (old-year statistics lines).
        parts = parts[3:]
    elif (parts and parts[0] == CLACOTO_PATH_PLUGINS and len(parts) > 4
          and parts[2] in CLACOTO_PATH_FLOORS):
        parts = parts[3:]                        # a new-layout plugin floor — also not the address
    elif parts and parts[0] == 'plugin':
        parts = parts[1:]                           # former floor: old-year statistics lines
    elif len(parts) > 2 and parts[0] == CLACOTO_PATH_TOOLS:
        parts = parts[2:]
    else:
        folded = _FLOOR_PACKAGES.get(parts[0] if parts else '', ())
        if len(parts) > 1 and tuple(parts[1:2]) == folded:
            parts = parts[1:]                       # new-layout floor: `hooks/`, `scripts/`
        elif parts and parts[0] == CLACOTO_PATH_PLUGIN:
            parts = parts[1:]                       # former code floor: old-year lines
    return '.'.join(_legacy_module_parts(parts))


def clacoto_path_module_path(module: str, core=None):
    """Module file by name: `tool_.tool_find` → `.../tools/dev/tool_/tool_find.py`; none — None.

    The same address that `module_name` prints, in both directions and for both layouts — by it
    statistics decides whose module it is (the layer or this project).
    """
    from pathlib import Path    # lazily: statistics needs the module address, not startup

    parts = _legacy_module_parts(str(module).split('.'))
    if not parts or parts == ['']:
        return None
    core = str(core) if core else CLACOTO_PATH_CORE
    # Plugin floors are composed into addresses regardless of whether they are enabled: an address by a
    # known name must be found, even when the floor is not on the path — the layout here is not for imports.
    floors = clacoto_path_topic_dirs(core)
    floors += [one for _, one in clacoto_path_plugin_floors() if one not in floors]
    for base in [core, *floors]:
        target = os.path.join(base, *parts)
        if os.path.isfile(target + '.py'):
            return Path(target + '.py')         # module — a file
        if os.path.isfile(os.path.join(target, '__init__.py')):
            return Path(target)                 # module — a package
    return None


def clacoto_path_owner(base, path) -> str:
    """Name of the package-area a file inside the root belongs to (layer or tools directory).

    Computes the area from the relative path: `tools/dev/tool_/tool_find.py` → `tool_`,
    `hooks/claude_hook/...` → `claude_hook`, `scripts/claude_plugin/...` → `claude_plugin`,
    a flat path → the first component, as before. A file from a registry plugin floor —
    the package-area under the floor (a single file under a floor is not enough: there is no package-area);
    former floors are folded the same way (old-year statistics lines).
    """
    text = str(path).replace(os.sep, '/')
    stripped = _strip_plugin_floor(text)
    if stripped == text:                      # no floor in the path: rel by base, as before
        rel = os.path.relpath(text, str(base)).replace(os.sep, '/')
    else:
        parts = [p for p in stripped.split('/') if p not in ('', '.')]
        return parts[0] if len(parts) > 1 else ''
    parts = [p for p in rel.split('/') if p not in ('', '.')]
    if parts and parts[0] == CLACOTO_PATH_PLUGINS and parts[2:3] == [CLACOTO_PATH_PLUGIN]:
        # The former plugin floor — not part of the address: the area is the package under it.
        parts = parts[3:]
    if (parts and parts[0] == CLACOTO_PATH_PLUGINS and len(parts) > 4
            and parts[2] in CLACOTO_PATH_FLOORS):
        parts = parts[3:]                # a new-layout plugin floor — also not an area
    if parts and parts[0] == CLACOTO_PATH_TOOLS:
        return parts[2] if len(parts) > 3 else ''
    folded = _FLOOR_PACKAGES.get(parts[0] if parts else '', ())
    if len(parts) > 1 and tuple(parts[1:2]) == folded:
        return parts[1]                                   # `hooks/claude_hook/…`, `scripts/claude_plugin/…`
    if parts and parts[0] in (CLACOTO_PATH_PLUGIN, 'plugin'):
        return parts[1] if len(parts) > 2 else ''         # former floors: old-year statistics lines
    return parts[0] if parts else ''


# Packages that lie under a layout floor: a check when folding the address.
# The `hooks/` and `scripts/` floors — generic words, checked against the package name so as not to
# fold a foreign project path; `harness/` and `plugin/` are folded as former floors.
_FLOOR_PACKAGES = {'hooks': ('claude_hook',), 'scripts': ('claude_plugin',)}

# Former module names — the former address of the same file (old-year statistics lines).
_LEGACY_MODULE_PREFIXES = {('claude_', 'hook'): ('claude_hook',),
                           ('claude_', 'plugin'): ('claude_plugin',),
                           ('claude_', 'claude_ext'): ('claude_plugin', 'claude_plugin_ext')}


def _legacy_module_parts(parts: list) -> list:
    """Folded former names: `claude_.hook.*` → `claude_hook.*`, `claude_.claude_ext` → the new address.

    A pass until saturation: folding a former address may open the next move — the gates moved once:
    `claude_hook.gate.claude_gate_*` → `claude_hook.gate.claude_hook_gate_*`
    (and in the former layout `claude_.hook.gate.claude_gate_*` — first the floor, then the name).
    """
    parts = list(parts)
    changed = True
    while changed:
        changed = False
        for old, new in _LEGACY_MODULE_PREFIXES.items():
            if tuple(parts[:len(old)]) == old:
                parts = list(new) + parts[len(old):]
                changed = True
        if (len(parts) > 2 and tuple(parts[:2]) == ('claude_hook', 'gate')
                and str(parts[2]).startswith('claude_gate')):
            parts[2] = str(parts[2]).replace('claude_gate', 'claude_hook_gate', 1)
            changed = True
    return parts


def clacoto_path_module_alias(module) -> str:
    """The current module name by its former address: old-year statistics lines.

    `claude_.hook.*` → `claude_hook.*`, `claude_.plugin.*` → `claude_plugin.*`,
    `claude_.claude_ext` → `claude_plugin.claude_plugin_ext`; `claude_.session.*`
    and the rest — as they were. The gates moved once: `claude_hook.gate.claude_gate_*`
    → `claude_hook.gate.claude_hook_gate_*`. Readers of statistics fold old and new
    keys into one.
    """
    return '.'.join(_legacy_module_parts(str(module).split('.')))


# ------------------------------------------------------------------ internals


def clacoto_path_plugin_floors(home=None) -> list:
    """All floors of installed plugins: `(name, floor)` for those that depend on clacoto.

    The installations registry — `<settings dir>/plugins/installed_plugins.json` (the directory is configurable
    via `CLAUDE_CONFIG_DIR`); key `<name>@<marketplace>`, value — a list of records by scopes or a
    single record. The installation directories `hooks/` and `scripts/` count as floors — the ones that exist in it,
    if the `.claude-plugin/plugin.json` manifest lists a dependency on clacoto (`clacoto`,
    `clacoto@<marketplace>`, or an object with a `name` field). One plugin gives several pairs — one per
    floor directory. The former `harness/` is accepted for one more release as a fallback floor: the layer's move
    must not, on release day, cut off extension points from former installations.

    Whether it is enabled does not enter here: the address with a floor is composed even for a disabled plugin, and
    `clacoto_path_topic_dirs` puts the floor on the path only for an enabled one. The search is cached per process: the registry
    and manifests do not change during a run, and the startup cost is two or three `os`/`json` files.
    """
    key = home if home is not None else os.path.expanduser('~')
    if key not in _PLUGIN_FLOORS:
        floors = []
        for name, install in _plugin_install_entries(key):
            if not _plugin_depends_on_clacoto(install):
                continue
            for label in (*CLACOTO_PATH_FLOORS, CLACOTO_PATH_PLUGIN):
                floor = os.path.join(install, label)
                if os.path.isdir(floor):
                    floors.append((name, os.path.abspath(floor)))
        _PLUGIN_FLOORS[key] = floors
    return _PLUGIN_FLOORS[key]


def _plugin_install_entries(home: str) -> list:
    """`(name, installPath)` pairs from the installations registry: key `<name>@<marketplace>`, value — a list of records or a single record."""
    base = os.environ.get(CLAUDE_SETTINGS_DIR_ENV) or os.path.join(home, '.claude')
    try:
        import json    # lazily: the layer startup does not need json until plugins are installed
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
                out.append((key.split('@', 1)[0], entry['installPath']))
    return out


def _plugin_depends_on_clacoto(install_path: str) -> bool:
    """Whether the plugin manifest `.claude-plugin/plugin.json` lists a dependency on clacoto.

    The dependency — a string (`clacoto` or `clacoto@<marketplace>`) or an object with a `name`
    field of the same kind; a dictionary of dependencies is accepted by its keys.
    """
    try:
        import json    # the same lazy import as in the installations registry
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


def _strip_plugin_floor(where) -> str:
    """Path without the prefix of the found plugin floor: the floor directory is not part of the module address.

    An absolute installation path (`<installPath>/hooks/<package>/…`, `<installPath>/scripts/…`,
    and for former installations `<installPath>/harness/<package>/…`) loses everything up to and including the floor;
    the former relative form (`plugins/<name>/harness/…`) is cut higher up,
    in `module_name` and `owner`. No prefix — the string as is.
    """
    text = str(where).replace(os.sep, '/')
    for _, floor in clacoto_path_plugin_floors():
        prefix = floor.replace(os.sep, '/') + '/'
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def _real_paths() -> set:
    """Realized paths of the whole sys.path (PYTHONPATH can be relative)."""
    cwd = os.getcwd()
    return {os.path.realpath(item or cwd) for item in sys.path}


def clacoto_path_demote(near_file, script_dir: str = ''):
    """Move the launched file's directory below the floors: a `claude_hook.py` next to
    `hooks/claude_hook/claude_hook_dispatch.py` must not shadow the same-named package.

    Called by the hooks bootstrap (`python <file>`: `sys.path[0]` is the file's directory, and
    `sitecustomize` may have laid out the paths before `__main__` appeared). A repeated
    import of `clacoto_path` does not reshuffle the floors, so the hook calls this itself.
    """
    if not script_dir and near_file:
        script_dir = os.path.dirname(os.path.realpath(near_file))
    for one in [item for item in sys.path if os.path.realpath(item or os.getcwd()) == script_dir]:
        sys.path.remove(one)
    sys.path.append(script_dir)


def _script_dirs() -> set:
    """Directories that the interpreter considers the launched file's directory."""
    out = set()
    if sys.path:
        out.add(os.path.realpath(sys.path[0] or os.getcwd()))   # file launch: site without __main__ yet
    main_file = getattr(sys.modules.get('__main__'), '__file__', '')
    if main_file:
        out.add(os.path.dirname(os.path.realpath(main_file)))   # bootstrap after insert(0)
    return out


def _insert_after(anchor: str, entry: str):
    """Insert `entry` right after the first `anchor` entry; no anchor — at the end (the project's shadow matters more than order).

    ⚠ The anchor is the FIRST occurrence: with a duplicate of the root (the root in `PYTHONPATH` plus the launcher's insert)
    the floor must stand before the script's own directory in `sys.path[0]`, otherwise
    a `claude_hook.py` file next to the launched file would shadow the same-named package.
    """
    want = os.path.realpath(anchor)
    index = -1
    for i, item in enumerate(sys.path):
        if os.path.realpath(item or os.getcwd()) == want:
            index = i
            break
    if index < 0:
        sys.path.append(entry)
        return
    sys.path.insert(index + 1, entry)


def _ancestors(here: str) -> list:
    """The directory and all its parents up to the filesystem root."""
    out = [here]
    while True:
        parent = os.path.dirname(here)
        if parent == here:
            return out
        out.append(parent)
        here = parent


def _child_dirs(base):
    """Non-service subdirectories: without hidden ones and without `__pycache__`."""
    try:
        return [p for p in base.iterdir() if p.is_dir() and not p.name.startswith(('__', '.'))]
    except OSError:
        return []


# ------------------------------------------------------------------ setup at import

# The import already happened (a second entry in the same process) — we do not touch the path.
if not getattr(sys.modules[__name__], _SETUP_DONE, False):
    _install_dirs()                     # prime the cache before the finder exists: no import in find_spec
    clacoto_path_merge_install()
    clacoto_path_expand()
    setattr(sys.modules[__name__], _SETUP_DONE, True)
