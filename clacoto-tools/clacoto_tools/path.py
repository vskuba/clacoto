"""
Layer layout: how the `clacoto` package and the hook/plugin floors are found, and how the
old short names keep importing the very same modules during the transition.

Search: layer layout, where the clacoto package lives, short module names transition.

The package lives in `src/clacoto/` (the standard Python src layout); `hooks/` and
`scripts/` stay beside it with the `claude_hook` and `claude_plugin` packages. The project
puts only the layer root on the path (via the `PYTHONPATH` variable, a `sys.path.insert`
line, or `pythonpath` in pytest ini) — this file lays out the rest once: it is called from
`sitecustomize` (when the layer root is on `PYTHONPATH`), from the root `conftest.py` (own
tests), and from the hook file wrappers (when a hook is run as a file). A repeated import
does nothing.

⚠ This file is imported at the start of every python whose layer root is on the path
(`sitecustomize`), so only `os`/`sys` here: `pathlib` is imported lazily inside the
functions that need `Path` — it is not loaded at all at startup.

Entries are written later than the layer root: the project's own packages remain
primary, `import config` in a project finds the project's `config`, not the layer's.

TRANSITION (mark for removal once the consumers migrate): the projects and the private
plugin still import the short names (`mysql_.mysql_query`, `config.config`). The alias
finder (`clacoto_path_alias_install`) makes a short name the SAME module object as
`clacoto.<name>`: `mysql_` → `clacoto.mysql_`, `mysql_.mysql_query` →
`clacoto.mysql_.mysql_query` — `sys.modules` aliasing through a loader that returns the
already-imported module, no double import. Importing `clacoto` itself never installs the
finder: a wheel user gets the plain package, no path magic.

If the PROJECT has its own top-level package of that name (`.clacoto/tools/jira_/`), the
project package wins; its missing submodules fall back to aliases of the layer's
(`jira_.jira_api` → `clacoto.jira_.jira_api`). The hand-written `pkgutil.extend_path` glue
keeps working: the layer's package directory stands on `sys.path`, so the glue finds it,
and the finder still aliases the layer-located submodules — one module object per address.
Installed libraries are never aliased over: a name whose first path hit is outside the
layer passes through untouched.

What the alias does not merge — the same-named files inside a project package and the
layer's — is what `clacoto_path_conflicts` reports: the project file wins, the layer copy
is hidden. `cct doctor` and the tool gate read the report.

Three questions answered here, in one place:
    where the layer root is      → `layer_root` (also accepts the old flat layout),
    which directories to put     → `topic_dirs` (for paths), `layer_dirs` (for listings),
    how a module is named by path → `module_name` (the old addresses still fold).

The layout itself:
    <layer>/src/clacoto/        the universal packages, flat (the former `tools/<topic>/`)
    <layer>/hooks/              Claude Code hooks: the `claude_hook` package (+ the `hook.sh` launcher)
    <layer>/scripts/            plugin code: the `claude_plugin` package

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
CLACOTO_PATH_SRC = 'src'
CLACOTO_PATH_PACKAGE = 'clacoto'
# The former package floor: old checkouts (projects keep a pinned submodule) still have it.
CLACOTO_PATH_TOOLS = 'tools'
# Code floors: plugin hooks and its python code; names from the official plugin layout.
CLACOTO_PATH_HOOKS = 'hooks'
CLACOTO_PATH_SCRIPTS = 'scripts'
# Floors of the layer's own code, put on the path next to the package.
CLACOTO_PATH_FLOORS = (CLACOTO_PATH_HOOKS, CLACOTO_PATH_SCRIPTS)
# Former Claude Code code directory — one more release as a fallback floor for extension plugins.
CLACOTO_PATH_PLUGIN = 'harness'
# Former plugins directory inside the layer — only for old-year addresses and old projects.
CLACOTO_PATH_PLUGINS = 'plugins'

# TRANSITION: packages and modules whose name changed (docs/naming_rules.md). A consumer's old
# short name still aliases the renamed package, in both directions: the underscore dropped
# (`project_.project_tools` → `clacoto.project.project_tools`) and the underscore added because
# the bare name is taken on PyPI (`config.config` → `clacoto.config_.config_`). The namesake
# module renames too (`project_.project_` → `clacoto.project.project`). A new name may be a
# dotted path — a package that moved into another one (`tests_e2e.tests_e2e_run` →
# `clacoto.tests_.e2e.tests_e2e_run`). An old key may itself be dotted — a module that moved or
# was renamed inside its namespace (`ai_.ai_thread` → `ai_.framework.ai_framework_dispatch`).
# Remove together with the alias finder once consumers migrate.
CLACOTO_PATH_RENAMED = {
    'browser_': 'browser', 'gnome_': 'gnome', 'gpu_': 'gpu',
    'jetbrains_': 'jetbrains', 'person_': 'person', 'project_': 'project',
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
    # the composers moved out of the media floors into media_ (rule 7: floors, no upward edges)
    'http_.http_card': 'media_.http_.http_card',
    'image_.image_sbi': 'media_.image_.image_sbi',
    'web_.web_rpc': 'media_.web_.web_rpc',
    # the no-real-model guard moved into the universal test isolation (rule 8): the old core
    # address `clacoto.clacoto.clacoto_model_guard` folds to `clacoto.tests_.tests_model_guard`.
    'clacoto.clacoto_model_guard': 'tests_.tests_model_guard',
}


def clacoto_path_fold_renamed(name: str) -> str:
    """A module address with its registered renames folded — the one fold of the table above.

    Search: fold a renamed module address, old name to new name fold, renamed package fold

    The longest registered old prefix wins (a module's own move outranks the fold of the
    namespace it sits in), and the folding repeats until saturation: a chained rename
    (`translator.translator` → `translator_.translator_` → the new engine) arrives in one
    call. A single-component package rename folds its namesake module too
    (`project_.project_` → `project.project`). An address with no registered rename comes
    back unchanged. The alias finder and the cct dispatch fold through this one function —
    the table is the only place the renames are written.
    """
    parts = name.split('.')
    while True:
        best, best_len = '', 0
        for old in CLACOTO_PATH_RENAMED:
            old_parts = old.split('.')
            if len(old_parts) > best_len and parts[:len(old_parts)] == old_parts:
                best, best_len = old, len(old_parts)
        if not best:
            return '.'.join(parts)
        new_parts = CLACOTO_PATH_RENAMED[best].split('.')
        if '.' not in best and len(parts) > 1 and parts[1] == best:
            parts = new_parts + new_parts + parts[2:]   # the namesake module folds with the package
        else:
            parts = new_parts + parts[best_len:]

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

    Search: is the plugin enabled in settings, which plugins are enabled in settings.json, plugin enabled by directory name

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

    Search: lay out the layer floors on sys.path, put hooks scripts src on the import path, extend sys.path for the layer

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
    clacoto_path_package_guard(core)
    return added


def clacoto_path_package_guard(core=None) -> list:
    """Keep `src/clacoto` (and anything under it) OFF `sys.path`; return the entries removed.

    Search: keep the package directory off sys.path, bare layer name shadowing a library, src only on the import path

    The package dir on the path would let a bare layer name shadow a library: `import json`
    would find `src/clacoto/json` before the stdlib. Only `src` belongs on the path; the short
    names reach the layer through the alias finder. This runs at the end of `expand`, so even a
    hook or launcher that put the package dir on the path is corrected before any import.

    Args:
        core: layer root; empty — the root of this file.

    Returns:
        list: the sys.path strings removed (empty — the rule already held).
    """
    core_entry = str(core) if core else CLACOTO_PATH_CORE
    package = os.path.realpath(os.path.join(core_entry, CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE))
    removed = []
    kept = []
    for entry in sys.path:
        real = os.path.realpath(entry) if entry else entry
        if real == package or real.startswith(package + os.sep):
            removed.append(entry)
        else:
            kept.append(entry)
    if removed:
        sys.path[:] = kept
    return removed


def clacoto_path_layer_packages(core=None) -> set:
    """The layer's top-level package names: the children of `src/clacoto/` (dirs and modules).

    Search: list the layer top-level package names, which packages exist in src clacoto, layer package name set

    The alias finder's name set and the dispatcher's «is this a layer name» question share
    this one listing. An old checkout without `src/clacoto/` gives the empty set.
    """
    base = os.path.join(str(core) if core else CLACOTO_PATH_CORE,
                        CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE)
    names = set()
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


def clacoto_path_alias_install(core=None) -> bool:
    """Put the short-name alias finder at the front of `sys.meta_path`, once per process.

    Search: install the short-name alias finder, old short module names keep importing, alias finder at the front of meta path

    Returns True when the finder was added by this call. The check is by the marker on the
    finder itself, not by a flag in this module: different copies of `clacoto_path` (a
    checkout and a plugin clone) import as separate modules, and each would install a
    second finder.

    TRANSITION: remove together with the finder once the consumers import `clacoto.<pkg>`
    themselves. Importing `clacoto` never calls this — the wheel stays plain.
    """
    for finder in sys.meta_path:
        if getattr(finder, '_clacoto_alias_finder', False):
            return False
    core_entry = str(core) if core else CLACOTO_PATH_CORE
    package_dir = os.path.join(core_entry, CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE)
    names = clacoto_path_layer_packages(core_entry)
    if not names:
        return False                    # an old flat checkout: nothing to alias
    # the old short names of the renamed packages stay intercepted, so a consumer that still
    # says `project_.project_tools` reaches `clacoto.project.project_tools`; a dotted new name
    # is intercepted by its first component (`tests_e2e` — moved under `tests_/e2e/`), and a
    # dotted old key by its head (`sqllite3.sqllite3_llm_short_memory` — by `sqllite3`). The
    # head is claimed when its **saturated** fold lands on a real package, so a chained rename
    # keeps answering too (`translator` → `translator_` → `translate_`: the bare `translator`
    # is still intercepted even though `translator_` itself no longer exists)
    names |= {old.split('.')[0] for old in CLACOTO_PATH_RENAMED
              if clacoto_path_fold_renamed(old).split('.')[0] in names}
    sys.meta_path.insert(0, _ClacotoAliasFinder(names, package_dir))
    return True


def clacoto_path_conflicts(roots) -> list:
    """Where same-named packages from different path directories still lose content: a report.

    Search: same-named packages losing content silently, which package copy is never imported, package name conflict report

    The project package wins over the layer's namesake, and two kinds of loss stay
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
        list: rows {'kind', 'package', 'winner', 'hidden'}; empty — no shadow.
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

    Search: what would a new file shadow, same-named file earlier on the path, shadowing rows for a file being created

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


def clacoto_path_layer_root(start=None):
    """Layer root by a file or directory inside it; the old flat checkout too.

    Search: find the layer root, locate the clacoto checkout directory, layer root from a start directory or env variable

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
    """Directories of this layout that should stand on the path: `hooks/`, `scripts/`, `src/`, the old `tools/` topics, an enabled plugin's floor.

    Search: which layer directories to search for tools in, searchable topic directories list, directories the tool search covers

    Strings (for `sys.path`); the package list is given by `layer_dirs`. Topics and plugin floors are found
    by listing (topics — directories of `tools/`, floors — the installations registry), not by a list from memory:
    a new topic or a new plugin is a folder or an installation, not an edit of this file.
    The old flat layout gives only the floors that exist: there the packages lie in the root anyway.

    ⚠ `src/clacoto` itself is NEVER put on the path — only `src`. Otherwise a bare layer name
    (`json`, `config`, `logging`) would shadow the library of the same name. The short names
    reach the layer through the alias finder, and a project package's missing submodule falls
    back to the layer's alias — the `pkgutil.extend_path` glue does not need the package dir on
    the path. `clacoto_path_package_guard` enforces the rule at runtime.
    """
    core = str(core) if core else CLACOTO_PATH_CORE
    dirs = []
    for name in CLACOTO_PATH_FLOORS:
        floor = os.path.join(core, name)
        if os.path.isdir(floor):
            dirs.append(floor)
    package = os.path.join(core, CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE)
    if os.path.isdir(package):
        dirs.append(os.path.join(core, CLACOTO_PATH_SRC))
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
    """Layer package directories for listings and labels: the showcase of packages, not layout dirs.

    The new layout exposes `src/clacoto/*` plus the `hooks/` and `scripts/` packages and
    what always lay in the root (`docs`, `bin`); the old — the `tools/<topic>/*` packages
    and the root's children as before. The nested core, `src/clacoto/clacoto/*`, stands
    for itself by its packages, not by the `clacoto` directory.

    Search: layer package directories, list of packages of the layer.
    """
    from pathlib import Path    # lazily: the package list is needed by listings, not startup

    core = Path(str(core) if core else CLACOTO_PATH_CORE)
    dirs = _child_dirs(core)
    floors = (CLACOTO_PATH_SRC, CLACOTO_PATH_TOOLS, *CLACOTO_PATH_FLOORS,
              CLACOTO_PATH_PLUGIN, CLACOTO_PATH_PLUGINS)
    if any((core / name).is_dir() for name in (CLACOTO_PATH_SRC, CLACOTO_PATH_TOOLS,
                                               *CLACOTO_PATH_FLOORS)):
        dirs = [d for d in dirs if d.name not in floors]
        for base in _package_bases(str(core)):
            dirs.extend(_child_dirs(Path(base)))
    nested = core / CLACOTO_PATH_SRC / CLACOTO_PATH_PACKAGE / CLACOTO_PATH_PACKAGE
    if nested.is_dir():                       # the nested core: its packages answer for it
        dirs = [d for d in dirs if d != nested]
        dirs.extend(_child_dirs(nested))
    return sorted(set(dirs), key=lambda p: p.name)


def clacoto_path_module_name(where, core=None) -> str:
    """Module name by a file path: `src/clacoto/tool_/tool_find.py` → `clacoto.tool_.tool_find`.

    Search: module name from a file path, fold a path into a dotted module name, name a module by its location

    The old addresses still fold to their old names (`tools/dev/tool_/tool_find.py` →
    `tool_.tool_find`): the statistics lines of the old years keep their keys. Project
    (not layer) paths are returned as they were: they have no layout floor.

    Args:
        where: path to a .py (or a module string via `/`) relative to the layer root or absolute.
        core: layer root; needed only for absolute paths outside this checkout.

    Returns:
        str: a dot-name; without `.py` at the end.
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
    elif len(parts) > 2 and parts[0] == CLACOTO_PATH_SRC and parts[1] == CLACOTO_PATH_PACKAGE:
        parts = [CLACOTO_PATH_PACKAGE] + parts[2:]   # src/clacoto/<pkg>/… → clacoto.<pkg>.…
    elif parts[:2] == [CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE]:
        parts = [CLACOTO_PATH_PACKAGE]               # the package's own __init__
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
    """Module file by name: `clacoto.tool_.tool_find` → `.../src/clacoto/tool_/tool_find.py`; none — None.

    Search: module file by its name, find where a module lives on disk, resolve a dotted address to a file path

    The short layer address (`tool_.tool_find`) finds the same file — the consumers have
    not migrated yet. The same address that `module_name` prints, in both directions and
    for both layouts — by it statistics decides whose module it is (the layer or this project).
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
    bases = [core, os.path.join(core, CLACOTO_PATH_SRC),
             os.path.join(core, CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE), *floors]
    for base in bases:
        target = os.path.join(base, *parts)
        if os.path.isfile(target + '.py'):
            return Path(target + '.py')         # module — a file
        if os.path.isfile(os.path.join(target, '__init__.py')):
            return Path(target)                 # module — a package
    return None


def clacoto_path_owner(base, path) -> str:
    """Name of the package-area a file inside the root belongs to (layer or tools directory).

    Search: which package area a file belongs to, package-area name of a layer file, area owner by path

    Computes the area from the relative path: `src/clacoto/tool_/tool_find.py` → `tool_`,
    `tools/dev/tool_/tool_find.py` → `tool_` (the old layout),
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
    if len(parts) > 2 and parts[0] == CLACOTO_PATH_SRC and parts[1] == CLACOTO_PATH_PACKAGE:
        return parts[2]                  # src/clacoto/<pkg>/… → the package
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


def clacoto_path_module_alias(module) -> str:
    """The current module name by its former address: old-year statistics lines.

    Search: current module name from its former address, rename a module keep statistics keys, old address to new module name

    `claude_.hook.*` → `claude_hook.*`, `claude_.plugin.*` → `claude_plugin.*`,
    `claude_.claude_ext` → `claude_plugin.claude_plugin_ext`; `claude_.session.*`
    and the rest — as they were. The gates moved once: `claude_hook.gate.claude_gate_*`
    → `claude_hook.gate.claude_hook_gate_*`. Readers of statistics fold old and new
    keys into one.
    """
    return '.'.join(_legacy_module_parts(str(module).split('.')))


class ClacotoBootstrap:
    """What one public bootstrap answers: the clacoto base it put on the path and its registry entry.

    Search: bootstrap result fields install path commit sha version, what the clacoto bootstrap returns

    `install_path` is the base's own path (the resolved root); `git_commit_sha` and `version` come
    from the installations registry card when one stands for it, empty otherwise (a dev checkout or
    an importable wheel has no registry card). Tuple-like: the three fields unpack in order.
    """
    __slots__ = ('install_path', 'git_commit_sha', 'version')

    def __init__(self, install_path, git_commit_sha, version):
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


# The two signs of a clacoto root: the logic launcher in its place — the current layout, then the
# former one kept for older installations. The same two signs an extension's own probe reads.
_PLUGIN_ROOT_MARKER_NEW = ('scripts', 'claude_plugin', 'claude_plugin_hook.py')
_PLUGIN_ROOT_MARKER_OLD = ('harness', 'claude_', 'plugin', 'claude_plugin_hook.py')


def _is_clacoto_root(candidate) -> bool:
    """Whether the directory is a clacoto root: the logic launcher in its place.

    Search: is this directory a clacoto root, clacoto root marker check

    Both the current and the former layout answer; anything else (a stray directory, a foreign
    plugin) does not. `os` only — this runs while the layer is being put together.
    """
    return any(os.path.isfile(os.path.join(str(candidate), *parts))
               for parts in (_PLUGIN_ROOT_MARKER_NEW, _PLUGIN_ROOT_MARKER_OLD))


def _plugin_clacoto_card(settings_dir=None):
    """The first valid `clacoto@<marketplace>` card of the installations registry, or None.

    Search: read the clacoto card from the plugin install registry, first clacoto installation record

    The card is the full record — `installPath` (required, a clacoto root), `gitCommitSha` and
    `version` — the pairs `_plugin_install_entries` hands out for floors drop the last two. The
    settings dir: the argument, else `CLAUDE_CONFIG_DIR`, else `$HOME/.claude`. A value of a list
    of records by scopes or a single record; a flat dictionary of keys is also accepted.
    """
    if settings_dir is None:
        settings_dir = os.environ.get(CLAUDE_SETTINGS_DIR_ENV) or os.path.join(os.path.expanduser('~'), '.claude')
    else:
        settings_dir = str(settings_dir)
    try:
        import json    # lazily: the layer startup does not need json until plugins are installed
        with open(os.path.join(settings_dir, _PLUGIN_INSTALLS_DIR, _PLUGIN_INSTALLED_FILE), encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    rows = data.get('plugins') if isinstance(data, dict) else None
    if not isinstance(rows, dict):
        rows = data if isinstance(data, dict) else {}   # a flat dictionary of keys is also accepted
    for key, value in rows.items():
        if not isinstance(key, str) or '@' not in key or key.split('@', 1)[0] != 'clacoto':
            continue
        for card in (value if isinstance(value, list) else [value]):
            if isinstance(card, dict):
                install = card.get('installPath')
                if isinstance(install, str) and install and _is_clacoto_root(install):
                    return card
    return None


def clacoto_path_bootstrap(settings_dir=None, root=None):
    """The one public bootstrap: the clacoto base from the plugin registry, on the path, with its floors.

    Search: bootstrap the clacoto base onto sys.path, put the installed clacoto on the import path, one public bootstrap

    This is the single place an extension calls to put the base on the path: it reads the
    installations registry for the `clacoto@<marketplace>` card, puts the base root on `sys.path`
    and lays its floors through `clacoto_path_expand`, then answers a `ClacotoBootstrap` — the
    base's path and its registry entry (`git_commit_sha`, `version`).

    Args:
        settings_dir: the settings dir whose registry is read; empty — `CLAUDE_CONFIG_DIR`, then
            `$HOME/.claude`. The directory the `installed_plugins.json` lives in (under `plugins/`).
        root: the base root already found by a caller's own search (a dev checkout, an env pointer,
            an importable wheel); empty — the registry card answers. A root that is not a clacoto
            root is refused (None), so a caller's stray path never lands on the import path.

    Returns:
        ClacotoBootstrap or None: None when there is no clacoto base to put (no registry card and no
        usable root); otherwise the record — `install_path` is the base's path, the registry entry's
        `git_commit_sha`/`version` when a card stands for it, empty otherwise.
    """
    card = _plugin_clacoto_card(settings_dir)
    if root is None:
        if card is None:
            return None
        root = card['installPath']
    root = os.path.realpath(str(root))
    if not _is_clacoto_root(root):
        return None
    if root in sys.path:
        sys.path.remove(root)
    sys.path.insert(0, root)
    clacoto_path_expand(root)
    sha = version = ''
    if card is not None and os.path.realpath(str(card['installPath'])) == root:
        sha = card.get('gitCommitSha', '') or ''
        version = card.get('version', '') or ''
    return ClacotoBootstrap(install_path=root, git_commit_sha=sha, version=version)


def clacoto_path_plugin_floors(home=None) -> list:
    """All floors of installed plugins: `(name, floor)` for those that depend on clacoto.

    Search: floors of installed plugins, clacoto-dependent plugin hooks scripts directories, plugin floors from the installations registry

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


def clacoto_path_demote(near_file, script_dir: str = ''):
    """Move the launched file's directory below the floors: a `claude_hook.py` next to
    `hooks/claude_hook/claude_hook_dispatch.py` must not shadow the same-named package.

    Search: demote the script directory below the floors, launched file directory must not shadow the packages, sys.path order for a hook file run

    Called by the hooks bootstrap (`python <file>`: `sys.path[0]` is the file's directory, and
    `sitecustomize` may have laid out the paths before `__main__` appeared). A repeated
    import of `clacoto_path` does not reshuffle the floors, so the hook calls this itself.
    """
    if not script_dir and near_file:
        script_dir = os.path.dirname(os.path.realpath(near_file))
    for one in [item for item in sys.path if os.path.realpath(item or os.getcwd()) == script_dir]:
        sys.path.remove(one)
    sys.path.append(script_dir)


# ------------------------------------------------- the short-name alias finder (transition)


class _ClacotoAliasLoader:
    """Loader of an alias: the module object is the already-imported `clacoto.<name>`.

    `create_module` returns the real module (importing it once through the ordinary
    machinery), `exec_module` runs nothing — the code has already run under the real name.
    The import system sets `__spec__` to this alias spec and it stays: the spec is shared by
    both names (one module object), and its loader serves `get_code` for either name — the
    short one `runpy` asks for and the real one — compiling through the real loader captured
    before the alias was built. Going back to `find_spec(real)` for the code would recurse
    (the cached spec is this alias), and restoring the real spec would make `runpy` hand the
    short name to a `SourceFileLoader` that only answers to the real one.
    """

    def __init__(self, real: str, real_spec):
        self._real = real
        self._real_spec = real_spec

    def create_module(self, spec):
        import importlib
        return importlib.import_module(self._real)

    def exec_module(self, module):
        return None    # the code already ran under the real name; the alias spec stays put

    def get_code(self, fullname):
        loader = getattr(self._real_spec, 'loader', None)
        if loader is None or not hasattr(loader, 'get_code'):
            return None
        return loader.get_code(self._real)


class _ClacotoAliasFinder:
    """Meta-path finder: a short layer name imports the SAME module as `clacoto.<name>`.

    Top-level `X` of the layer: when the first `sys.path` hit is the layer's own
    `src/clacoto/X`, the name aliases `clacoto.X`; a project directory earlier on the
    path wins and passes through untouched (its missing submodules still fall back to
    the layer's, below). An installed library of the same name is never aliased over.

    Submodule `X.sub`: a file found in the project's own package passes through; a file
    found under the layer's `src/clacoto/` (including a directory the `extend_path` glue
    added to the project package's `__path__`) aliases `clacoto.X.sub`; nothing found —
    the alias is offered when `clacoto.X.sub` exists.

    Only the layer's own top-level names are intercepted; everything else passes
    (`None`), so the usual import chain keeps its say. One extra pass: a `clacoto.`
    address whose tail starts with a registered old name folds to the new one — the old
    full spelling (`clacoto.tests_e2e.…`, `clacoto.ai_.ai_thread`) reaches the moved
    package or module too.
    """

    _clacoto_alias_finder = True    # marker: the finder is installed once per process
    _path_finder = None             # `importlib.machinery.PathFinder`, primed once
    _loading = False                # re-entry guard for the priming import

    def __init__(self, names, package_dir):
        self._names = frozenset(names)
        self._package_dir = os.path.realpath(package_dir)
        self._renamed = CLACOTO_PATH_RENAMED
        # the heads a fold can start from: a package name, or the namespace of a moved module
        self._renamed_heads = {old.split('.')[0] for old in self._renamed}

    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split('.')
        top = parts[0]
        if top == CLACOTO_PATH_PACKAGE:
            # the old full address of a renamed package or module: `clacoto.tests_e2e.tests_e2e_run`
            # reaches `clacoto.tests_.e2e.tests_e2e_run`, `clacoto.ai_.ai_thread` reaches
            # `clacoto.ai_.framework.ai_framework_dispatch` — the short one's twin
            if self._loading or len(parts) < 2 or parts[1] not in self._renamed_heads:
                return None
            folded = self._canonical('.'.join(parts[1:]))
            if folded == '.'.join(parts[1:]):
                return None
            return self._alias_spec(fullname, f'{CLACOTO_PATH_PACKAGE}.{folded}')
        if top not in self._names or self._loading:
            return None
        if top in sys.builtin_module_names or top in getattr(sys, 'stdlib_module_names', ()):
            return None           # a stdlib name is never aliased (the layer's naming avoids these)
        if self._path_finder is None:
            self._path_finder = _prime_path_finder()
            if self._path_finder is None:
                return None           # the machinery failed to load: the usual chain decides
        if path is None:
            spec = self._path_finder.PathFinder.find_spec(fullname, None)
            if spec is None:
                return self._alias_spec(fullname)
            where = _spec_home(spec)
            if where is None or not self._under_layer(where):
                return None           # a project package or an installed library wins
            return self._alias_spec(fullname)
        spec = self._path_finder.PathFinder.find_spec(fullname, path)
        if spec is not None:
            where = _spec_home(spec)
            if where is None or not self._under_layer(where):
                return None           # the project's own submodule
            return self._alias_spec(fullname)
        return self._alias_spec(fullname)   # missing in the project — the layer's, if it exists

    def _under_layer(self, where: str) -> bool:
        return os.path.realpath(where).startswith(self._package_dir + os.sep)

    def _canonical(self, fullname: str) -> str:
        """A short address with its renamed components folded to the new names.

        `project_` → `project`, `project_.project_tools` → `project.project_tools`, the
        namesake module `project_.project_` → `project.project`, and a moved module
        `ai_.ai_thread` → `ai_.framework.ai_framework_dispatch`. A name that did not
        rename passes through unchanged. The fold itself is `clacoto_path_fold_renamed`.
        """
        return clacoto_path_fold_renamed(fullname)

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


def _spec_home(spec):
    """The directory or file a found spec lives at: its origin, or the first search location."""
    if spec.origin:
        return spec.origin
    locations = spec.submodule_search_locations
    try:
        return str(locations[0])
    except (IndexError, TypeError):
        return None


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
        _ClacotoAliasFinder._loading = True
        try:
            import importlib.machinery as machinery_mod      # noqa: F811 — once, guarded
            machinery = machinery_mod
        except ImportError:
            machinery = None
        finally:
            _ClacotoAliasFinder._loading = False
    return machinery if getattr(machinery, 'PathFinder', None) is not None else None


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


# ------------------------------------------------------------------ internals


def _package_bases(core: str) -> list:
    """Directories whose children are the layer's packages: the showcase bases, in order."""
    bases = []
    for name in CLACOTO_PATH_FLOORS:
        floor = os.path.join(core, name)
        if os.path.isdir(floor):
            bases.append(floor)
    package = os.path.join(core, CLACOTO_PATH_SRC, CLACOTO_PATH_PACKAGE)
    if os.path.isdir(package):
        bases.append(package)
    tools = os.path.join(core, CLACOTO_PATH_TOOLS)
    if os.path.isdir(tools):
        try:
            with os.scandir(tools) as it:
                bases.extend(sorted(entry.path for entry in it
                                    if entry.is_dir() and not entry.name.startswith(('__', '.'))))
        except OSError:
            pass
    bases.extend(floor for _, floor in clacoto_path_plugin_floors())
    return bases


def _plugin_install_entries(home: str) -> list:
    """`(name, installPath)` pairs from the installations registry: key `<name>@<marketplace>`, value — a list of records or a single record."""
    return [(name, install) for name, install, *_ in _plugin_install_records(home)]


def _plugin_install_records(home: str) -> list:
    """`(name, installPath, version, lastUpdated, installedAt)` per registry record, in registry order.

    The rich sibling of `_plugin_install_entries`: the fields that mark WHICH installation is the
    newest. A cache holds several versions of a plugin and the registry can list more than one
    record per name; a reader that wants the installed truth takes the newest record by name.
    Absent or non-string fields read as ''.
    """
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
                extra = [entry.get(field) if isinstance(entry.get(field), str) else ''
                         for field in ('version', 'lastUpdated', 'installedAt')]
                out.append((key.split('@', 1)[0], entry['installPath'], *extra))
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
    clacoto_path_alias_install()
    clacoto_path_expand()
    setattr(sys.modules[__name__], _SETUP_DONE, True)
