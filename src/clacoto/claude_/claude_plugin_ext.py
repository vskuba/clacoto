"""Extension points: foreign modules are found by name on `sys.path`, without a registry or variables.

Search: plugin extension points by module name prefix, discover session hook extension modules on sys.path, extension points without a registry
Documentation: claude_plugin_ext

Run as a file it takes no argv and prints the extensions the current `sys.path` shows.

Clacoto knows nothing about any specific harness: instead of importing a specific package
it walks `sys.path` and looks for importable modules with a name by prefix —
`claude_session_ext_*` for session panels and tables, `claude_hook_ext_*` for hooks.
Found — it calls their documented functions (see `docs/tool/claude_plugin_ext.md`); no module,
or it fell on import, or the function threw — the neutral default behavior.
The one whose floor lies on `sys.path` is responsible for the extension: the plugin launcher itself
decides which extension points its processes will see.

⚠ The walk is over the actual `sys.path`, but its result is memoized for a short while
(`CLAUDE_PLUGIN_EXT_TTL`), keyed by the `sys.path` snapshot: a launcher or `conftest` that adds
a floor changes the key and the next call walks again at once; a module appearing on a floor
already on the path is picked up within the TTL. A hook is a process for a second and sees a
fresh walk; the panel calls the extension points dozens of times per table build, and one walk
per call listed every floor whole — a floor like `/tmp` with tens of thousands of entries melted
the CPU of the click server and the status-line builder. (A `find_spec` check over a pre-known
list of names does not do: then clacoto would know the extension names.)

⚠ A directory floor is scanned by prefix, not by a full `pkgutil.iter_modules`: the generic walk
stats every entry and opens every subdirectory looking for `__init__.py` — on a big floor that is
tens of thousands of syscalls per call, while only the `prefix*` names can be extensions.
"""
import importlib
import importlib.machinery
import inspect
import os
import pkgutil
import sys
import time

# Families of extension modules: the module name = prefix + harness name, `claude_session_ext_<name>`.
CLAUDE_PLUGIN_EXT_SESSION = 'claude_session_ext_'
CLAUDE_PLUGIN_EXT_HOOK = 'claude_hook_ext_'

# How long the found module list lives: the panel builds its table once in ~2 s and calls the
# extension points dozens of times per build — one walk per build is enough. A new floor on
# `sys.path` invalidates the memo at once (the key is the path snapshot); this bound only covers
# a module appearing on a floor already on the path.
CLAUDE_PLUGIN_EXT_TTL = 5.0

# prefix -> (sys.path snapshot, monotonic time of the walk, modules).
_CLAUDE_PLUGIN_EXT_CACHE = {}


def claude_plugin_ext_modules(prefix: str = CLAUDE_PLUGIN_EXT_SESSION) -> list:
    """The `prefix*` modules visible on `sys.path` — in alphabetical order of name.

    Search: list extension modules by name prefix, which extension modules are on sys.path, memoized walk of floors for extension names

    One walk over all floors, memoized for `CLAUDE_PLUGIN_EXT_TTL` seconds while `sys.path`
    stays the same: the name is searched by prefix, not by a list of candidates — an unknown
    clacoto extension will be found itself. A module that does not import (broken, no
    dependencies) is skipped: an extension has no right to knock down the caller.
    """
    key = tuple(sys.path)
    now = time.monotonic()
    cached = _CLAUDE_PLUGIN_EXT_CACHE.get(prefix)
    if cached is not None and cached[0] == key and now - cached[1] < CLAUDE_PLUGIN_EXT_TTL:
        return cached[2]

    names = set()
    for entry in sys.path:
        try:
            names.update(_claude_plugin_ext_floor_names(entry, prefix))
        except (OSError, ValueError, ImportError):      # the floor is unreachable, a broken path hook
            continue

    modules = []

    for name in sorted(names):
        try:
            modules.append(importlib.import_module(name))
        except Exception:                              # noqa: BLE001 — foreign code, any breakages
            continue

    _CLAUDE_PLUGIN_EXT_CACHE[prefix] = (key, now, modules)
    return modules


def claude_plugin_ext_call(prefix: str, name: str, *args, **kwargs) -> list:
    """The results of the `name` function of each module of the `prefix` family; the order — by module name.

    Search: call an extension function with a neutral default, results of each extension module, safe extension call when the module is missing

    A module without such a function is skipped; a module that threw on the call too:
    an extension that went out of order belongs in the neutral default behavior,
    not in the fall of a hook or a panel.
    """
    out = []

    for module in claude_plugin_ext_modules(prefix):
        func = getattr(module, name, None)

        if func is None:
            continue

        try:
            out.append(func(*args, **kwargs))
        except Exception:                              # noqa: BLE001 — see the docstring
            continue

    return out


def claude_plugin_ext_first(prefix: str, name: str, *args, default=None, **kwargs):
    """The first non-empty result of `name` among the family modules; none — `default`.

    Search: first non-empty extension answer, badge caption from extensions, one extension value with default

    For badge and caption functions, where the answer of one extension is the answer.
    """
    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if value:
            return value

    return default


def claude_plugin_ext_any(prefix: str, name: str, *args, **kwargs) -> bool:
    """True if at least one extension answered truthy (thresholds, permissions).

    Search: any extension answered yes, boolean extension question thresholds permissions, at least one extension agrees
    """
    return any(claude_plugin_ext_call(prefix, name, *args, **kwargs))


def claude_plugin_ext_merge(prefix: str, name: str, *args, default=None, **kwargs) -> dict:
    """The merged dictionary results of `name`: later in alphabetical module — overwrites.

    Search: merge extension dictionary results, table columns weights from all extensions, later module overwrites dict

    For table columns and weights, where each extension adds its own.
    """
    out = dict(default or {})

    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if isinstance(value, dict):
            out.update(value)

    return out


def _claude_plugin_ext_floor_names(entry: str, prefix: str) -> set:
    # The `prefix*` module names of one floor. A directory is listed once and filtered by prefix
    # before any stat — the generic `pkgutil.iter_modules` stats every entry and opens every
    # subdirectory for `__init__.py`, which on a floor like `/tmp` is tens of thousands of syscalls.
    # A floor that is not a directory (a zip, a custom finder) keeps the generic walk.
    path = entry or os.getcwd()
    if not os.path.isdir(path):
        return {name for _, name, _ in pkgutil.iter_modules([entry])
                if name.startswith(prefix) and not name.startswith('__') and not name.endswith('_test')}
    names = set()
    try:
        entries = os.listdir(path)
    except OSError:                                  # the floor is unreachable
        return names
    for filename in entries:
        if not filename.startswith(prefix) or filename.startswith('__') or filename.endswith('_test'):
            continue
        modname = inspect.getmodulename(filename)
        if modname and modname != '__init__' and '.' not in modname and not modname.endswith('_test'):
            names.add(modname)
        elif not modname and '.' not in filename and os.path.isdir(os.path.join(path, filename)):
            # A package: a directory with an `__init__` of any importable suffix.
            if any(os.path.exists(os.path.join(path, filename, '__init__' + suffix))
                   for suffix in importlib.machinery.all_suffixes()):
                names.add(filename)
    return names


if __name__ == '__main__':
    # What is visible on the current sys.path: the extension name and where the file is from — debugging the floors
    # and launchers. Empty — no extensions, the behavior is neutral everywhere.
    for _family in (CLAUDE_PLUGIN_EXT_SESSION, CLAUDE_PLUGIN_EXT_HOOK):
        for _module in claude_plugin_ext_modules(_family):
            print(f'{_module.__name__}: {getattr(_module, "__file__", "?")}')
