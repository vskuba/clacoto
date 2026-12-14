"""Extension points: foreign modules are found by name on `sys.path`, without a registry or variables.

Clacoto knows nothing about any specific harness: instead of importing a specific package
it walks `sys.path` and looks for importable modules with a name by prefix —
`claude_session_ext_*` for session panels and tables, `claude_hook_ext_*` for hooks.
Found — it calls their documented functions (see `docs/claude_plugin_ext.md`); no module,
or it fell on import, or the function threw — the neutral default behavior.
The one whose floor lies on `sys.path` is responsible for the extension: the plugin launcher itself
decides which extension points its processes will see.

⚠ The walk is over the actual `sys.path` and without caching the result: the path lives the whole run
(`conftest`s and launchers add floors on the fly), and a hook is a process for a second;
the price of a cache — a stale list for exactly one run. (A `find_spec` check over a
pre-known list of names does not do: then clacoto would know the extension names.)
"""
import importlib
import pkgutil
import sys

# Families of extension modules: the module name = prefix + harness name, `claude_session_ext_<name>`.
CLAUDE_PLUGIN_EXT_SESSION = 'claude_session_ext_'
CLAUDE_PLUGIN_EXT_HOOK = 'claude_hook_ext_'


def claude_plugin_ext_modules(prefix: str = CLAUDE_PLUGIN_EXT_SESSION) -> list:
    """The `prefix*` modules visible on `sys.path` — in alphabetical order of name.

    One `pkgutil.iter_modules` walk over all floors at once: the name is searched by prefix,
    not by a list of candidates — an unknown clacoto extension will be found itself.
    A module that does not import (broken, no dependencies) is skipped:
    an extension has no right to knock down the caller.
    """
    names = set()

    for entry in sys.path:
        try:
            # The prefix — ourselves: `iter_modules` does not filter by its `prefix`, it glues it
            # to the found name (it is for packages of the form `pkg.`). Test modules (`*_test`)
            # are cut off: they fall under the prefix, but an extension in a panel and hook has
            # no place in pytest fixtures.
            names.update(name for _, name, _ in pkgutil.iter_modules([entry])
                         if name.startswith(prefix) and not name.startswith('__')
                         and not name.endswith('_test'))
        except (OSError, ValueError, ImportError):      # the floor is unreachable, a broken path hook
            continue

    modules = []

    for name in sorted(names):
        try:
            modules.append(importlib.import_module(name))
        except Exception:                              # noqa: BLE001 — foreign code, any breakages
            continue

    return modules


def claude_plugin_ext_call(prefix: str, name: str, *args, **kwargs) -> list:
    """The results of the `name` function of each module of the `prefix` family; the order — by module name.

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

    For badge and caption functions, where the answer of one extension is the answer.
    """
    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if value:
            return value

    return default


def claude_plugin_ext_any(prefix: str, name: str, *args, **kwargs) -> bool:
    """True if at least one extension answered truthy (thresholds, permissions)."""
    return any(claude_plugin_ext_call(prefix, name, *args, **kwargs))


def claude_plugin_ext_merge(prefix: str, name: str, *args, default=None, **kwargs) -> dict:
    """The merged dictionary results of `name`: later in alphabetical module — overwrites.

    For table columns and weights, where each extension adds its own.
    """
    out = dict(default or {})

    for value in claude_plugin_ext_call(prefix, name, *args, **kwargs):
        if isinstance(value, dict):
            out.update(value)

    return out


if __name__ == '__main__':
    # What is visible on the current sys.path: the extension name and where the file is from — debugging the floors
    # and launchers. Empty — no extensions, the behavior is neutral everywhere.
    for _family in (CLAUDE_PLUGIN_EXT_SESSION, CLAUDE_PLUGIN_EXT_HOOK):
        for _module in claude_plugin_ext_modules(_family):
            print(f'{_module.__name__}: {getattr(_module, "__file__", "?")}')
