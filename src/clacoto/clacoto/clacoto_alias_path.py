"""Core-owned rows of the bootstrap rename table: the base package short names and their fold.

Search: core path alias rows, base package rename table, project_ short name, old model guard address,
clacoto_path core compatible alias rows.
Documentation: clacoto_alias

The tools bootstrap owns the universal rows in `clacoto_tools.path.CLACOTO_PATH_RENAMED`. Core-owned
addresses (`project_`, the old model-guard module) stay here, in the core. The core entry points
install the short-name finder of `clacoto_tools.path`, then put one core alias finder in front of
it: every moved `clacoto.<pkg>` import answers with the canonical `clacoto_tools.<pkg>` module and
a `DeprecationWarning` naming the new address. The core alias registry merges both tables for
reporting and its own dispatch fold uses the merged view.
"""
import importlib.util
import sys
import warnings
from pathlib import Path

# The core-specific package and module renames: old address -> current address.
CLACOTO_ALIAS_PATH_RENAMED = {
    'project_': 'project',
    'clacoto.clacoto_model_guard': 'tests_.tests_model_guard',
    # The gate folder is gone: released add-ons still import the old addresses until
    # the next release. The alias finder answers with the canonical module, whose
    # old function names are rebound there (see `claude_hook_policy` /
    # `claude_hook_answer`).
    'clacoto.hook_.claude_hook.gate.claude_hook_gate': 'hook_.claude_hook.claude_hook_policy',
    'clacoto.hook_.claude_hook.gate.claude_hook_gate_answer': 'hook_.claude_hook.claude_hook_answer',
}

# Former core hook/plugin module prefixes (statistics keys written by old years).
CLACOTO_ALIAS_LEGACY_PREFIXES = {
    ('claude_', 'hook'): ('claude_hook',),
    ('claude_', 'plugin'): ('claude_plugin',),
    ('claude_', 'claude_ext'): ('claude_plugin', 'claude_plugin_ext'),
}

# Live addresses the statistics write under one short name: a hook keeps its row after a move of its folder.
CLACOTO_ALIAS_SHORT_PREFIXES = {
    ('clacoto', 'hook_', 'claude_hook'): ('claude_hook',),
    ('hook_', 'claude_hook'): ('claude_hook',),
}

# One warning per old address per process: the finder answers many imports during startup.
_CLACOTO_ALIAS_WARNED: set[str] = set()


def clacoto_alias_path_install():
    """Install the core path rows into the shallow alias finders, failure-soft.

    Search: install core short names, extend the alias finder with core rows, core alias compatibility.

    The universal short-name finder of `clacoto_tools.path` is installed first; the core finder
    in front of it handles the core short name `project_`, the old model-guard address and every
    moved `clacoto.<pkg>` address. Both are idempotent per process.

    Returns:
        bool: True when a finder was added by this call, False when both already stood (or the
        tools bootstrap is absent and no moved package can be named).
    """
    try:
        import clacoto_tools.path
        clacoto_tools.path.clacoto_path_alias_install()
    except Exception:                        # noqa: BLE001 — a base entry must not break startup
        return False
    for finder in sys.meta_path:
        if getattr(finder, '_clacoto_core_alias_finder', False):
            return False
    sys.meta_path.insert(0, _ClacotoCoreAliasFinder())
    return True


def clacoto_alias_path_target(name: str) -> str:
    """The canonical `clacoto_tools` address of an old moved package name, or empty.

    Search: target of an old package address, moved package new import address

    Args:
        name: the old dotted address, for example `clacoto.config_.config_root`.

    Returns:
        str: the canonical `clacoto_tools.<pkg>...` address when the old name was a moved
        package (or the old bootstrap/face top-level modules); empty otherwise.
    """
    text = str(name or '')
    parts = text.split('.')
    if not parts or not parts[0]:
        return ''
    if parts[0] == 'clacoto_path':
        tail = '.'.join(parts[1:])
        return 'clacoto_tools.path' + (('.' + tail) if tail else '')
    if parts[0] == 'clacoto_tools_api':
        tail = '.'.join(parts[1:])
        return 'clacoto_tools.api' + (('.' + tail) if tail else '')
    if parts[0] != 'clacoto' or len(parts) < 2:
        return ''
    rest = '.'.join(parts[1:])
    moved = _clacoto_alias_moved_names()
    if parts[1] in moved:
        return 'clacoto_tools.' + rest
    rows = _clacoto_alias_core_rename()
    folded = _fold_renamed_in(rest, rows)
    if folded != rest and folded.split('.')[0] in moved:
        return 'clacoto_tools.' + folded
    return ''


def clacoto_alias_path_fold_renamed(name: str) -> str:
    """Fold a module address through the universal and core rename rows, to saturation.

    Search: core package rename fold, project_ to project fold, merge core and tools rename rows.

    Args:
        name: the module address to fold.

    Returns:
        str: the folded address, unchanged when no row matches.
    """
    try:
        import clacoto_tools.path
        rows = dict(clacoto_tools.path.CLACOTO_PATH_RENAMED)
    except ImportError:
        rows = {}
    rows.update(CLACOTO_ALIAS_PATH_RENAMED)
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


def clacoto_alias_path_module_alias(module) -> str:
    """Fold a former core hook/plugin module address for statistics keys.

    Search: old claude hook module name, claude_.hook fold, gate stats fold.

    Args:
        module: the module address from an old statistics line.

    Returns:
        str: the current module address, folded to saturation.
    """
    parts = str(module).split('.')
    changed = True
    while changed:
        changed = False
        for old, new in {**CLACOTO_ALIAS_LEGACY_PREFIXES, **CLACOTO_ALIAS_SHORT_PREFIXES}.items():
            if tuple(parts[:len(old)]) == old:
                parts = list(new) + parts[len(old):]
                changed = True
        if len(parts) > 2 and tuple(parts[:2]) == ('claude_hook', 'gate'):
            # The gate folder is gone: `gate.claude_hook_gate_deploy` and the older
            # `gate.claude_gate_deploy` both fold to `claude_hook_deploy`.
            parts = ['claude_hook', _clacoto_alias_gate_stem(str(parts[2])), *parts[3:]]
            changed = True
    return '.'.join(parts)


def _clacoto_alias_gate_stem(stem: str) -> str:
    """The current stem of a former `gate` module: `claude_hook_gate_*` / `claude_gate_*`
    both become `claude_hook_*`, and the policy module becomes `claude_hook_policy`."""
    if stem in ('claude_hook_gate', 'claude_gate'):
        return 'claude_hook_policy'
    if stem.startswith('claude_hook_gate_'):
        return 'claude_hook_' + stem[len('claude_hook_gate_'):]
    if stem.startswith('claude_gate_'):
        return 'claude_hook_' + stem[len('claude_gate_'):]
    return stem


def _clacoto_alias_tools_path():
    """The installed tools path module, or None when the dependency is unavailable."""
    try:
        import clacoto_tools.path
        return clacoto_tools.path
    except Exception:                        # noqa: BLE001 — a missing dependency degrades to no rows
        return None


def _clacoto_alias_moved_names() -> frozenset:
    """Top-level package names the installed tools package actually ships."""
    tools_path = _clacoto_alias_tools_path()
    if tools_path is None:
        return frozenset()
    try:
        return frozenset(p.name for p in Path(tools_path.__file__).resolve().parent.iterdir()
                         if p.is_dir() and not p.name.startswith('__'))
    except OSError:
        return frozenset()


def _clacoto_alias_core_rename() -> dict:
    """The old core package addresses that now live in tools, plus `project_`."""
    try:
        import clacoto_tools.path
        rows = dict(clacoto_tools.path.CLACOTO_PATH_RENAMED)
    except ImportError:
        rows = {}
    rows.update(CLACOTO_ALIAS_PATH_RENAMED)
    return rows


class _ClacotoCoreAliasLoader:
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


class _ClacotoCoreAliasFinder:
    """Meta-path finder: an old core or moved tools address imports the canonical module."""

    _clacoto_core_alias_finder = True
    _loading = False

    def __init__(self):
        self._renamed = _clacoto_alias_core_rename()
        self._moved = _clacoto_alias_moved_names()

    def find_spec(self, fullname, path=None, target=None):
        if self._loading:
            return None
        parts = fullname.split('.')
        top = parts[0]
        if top in ('clacoto_path', 'clacoto_tools_api'):
            target = 'clacoto_tools.path' if top == 'clacoto_path' else 'clacoto_tools.api'
            tail = '.'.join(parts[1:])
            return self._alias_spec(fullname, target + (('.' + tail) if tail else ''))
        if top == 'clacoto':
            if len(parts) < 2:
                return None
            target_name = self._core_target(fullname)
            if not target_name:
                return None
            return self._alias_spec(fullname, target_name)
        if top == 'project_':
            return self._alias_spec(fullname, self._fold_core(fullname))
        return None

    def _core_target(self, fullname: str) -> str:
        rest = '.'.join(fullname.split('.')[1:])
        best, best_len, target = '', 0, ''
        for old, new in self._renamed.items():
            old_parts = old.split('.')
            if old.startswith('clacoto.'):
                if (len(old_parts) > best_len
                        and (fullname == old or fullname.startswith(old + '.'))):
                    best, best_len, target = old, len(old_parts), new
            elif len(old_parts) > best_len and (
                    rest == old or rest.startswith(old + '.')):
                best, best_len, target = old, len(old_parts), new
        if best:
            if best.startswith('clacoto.'):
                tail = fullname[len(best + '.'):] if fullname.startswith(best + '.') else ''
                target_name = target + (('.' + tail) if tail else '')
            else:
                tail = rest[len(best + '.'):] if rest.startswith(best + '.') else ''
                target_name = target + (('.' + tail) if tail else '')
            if target_name.startswith('tests_.'):
                return f'clacoto_tools.{target_name}'
            return f'clacoto.{target_name}'
        head = fullname.split('.')[1]
        if head in self._moved:
            core_root = Path(__file__).resolve().parent.parent
            if (core_root / head).exists() or (core_root / f'{head}.py').exists():
                return ''
            return f'clacoto_tools.{rest}'
        # A historical tools package name (for example `sqllite3` or `browser_`) folds to its
        # current `clacoto_tools` package; the rename table knows every such row.
        folded = self._fold_tools(rest)
        if folded != rest and folded.split('.')[0] in self._moved:
            return f'clacoto_tools.{folded}'
        return ''

    def _fold_tools(self, name: str) -> str:
        return _fold_renamed_in(name, self._renamed)

    def _fold_core(self, name: str) -> str:
        folded = _fold_renamed_in(name, self._renamed)
        return f'clacoto.{folded}'

    def _alias_spec(self, fullname: str, real: str):
        try:
            found = importlib.util.find_spec(real)
        except (ImportError, ValueError, ModuleNotFoundError):
            return None
        if found is None:
            return None
        self._warn(fullname, real)
        spec = importlib.util.spec_from_loader(fullname, _ClacotoCoreAliasLoader(real, found),
                                               origin=found.origin)
        if spec is not None and found.submodule_search_locations is not None:
            spec.submodule_search_locations = list(found.submodule_search_locations)
        return spec

    def _warn(self, old: str, new: str) -> None:
        if old in _CLACOTO_ALIAS_WARNED:
            return
        _CLACOTO_ALIAS_WARNED.add(old)
        warnings.warn(
            f"importing '{old}' is deprecated; use '{new}' instead — the old address is removed "
            'in the next major release',
            DeprecationWarning,
            stacklevel=3)


def _fold_renamed_in(name: str, rows: dict) -> str:
    """Fold an address through the rows, longest key first, to saturation."""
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
