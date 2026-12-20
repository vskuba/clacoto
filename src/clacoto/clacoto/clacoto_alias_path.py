"""Core-owned rows of the bootstrap rename table: the base package short names and their fold.

Search: core path alias rows, base package rename table, project_ short name, old model guard address,
clacoto_path core compatible alias rows.

The tools bootstrap owns the universal rows in `clacoto_path.CLACOTO_PATH_RENAMED`. Core-owned
addresses (`project_`, the old model-guard module) stay here, in the core, and the core entry
points install them into the same alias finder after importing the bootstrap. The core alias
registry merges both tables for reporting and its own dispatch fold uses the merged view.
"""

# The core-specific package and module renames: old address -> current address.
CLACOTO_ALIAS_PATH_RENAMED = {
    'project_': 'project',
    'clacoto.clacoto_model_guard': 'tests_.tests_model_guard',
}

# Former core hook/plugin module prefixes (statistics keys written by old years).
CLACOTO_ALIAS_LEGACY_PREFIXES = {
    ('claude_', 'hook'): ('claude_hook',),
    ('claude_', 'plugin'): ('claude_plugin',),
    ('claude_', 'claude_ext'): ('claude_plugin', 'claude_plugin_ext'),
}


def clacoto_alias_path_install():
    """Install the core path rows into the shared alias finder, failure-soft.

    Search: install core short names, extend the alias finder with core rows, core alias compatibility.

    Returns:
        bool: what `clacoto_path_alias_install` answers; False when the bootstrap is absent or no
        package directory is available.
    """
    try:
        import clacoto_path
        return clacoto_path.clacoto_path_alias_install(renamed=CLACOTO_ALIAS_PATH_RENAMED)
    except Exception:                        # noqa: BLE001 — a base entry must not break startup
        return False


def clacoto_alias_path_fold_renamed(name: str) -> str:
    """Fold a module address through the universal and core rename rows, to saturation.

    Search: core package rename fold, project_ to project fold, merge core and tools rename rows.

    Args:
        name: the module address to fold.

    Returns:
        str: the folded address, unchanged when no row matches.
    """
    try:
        import clacoto_path
        rows = dict(clacoto_path.CLACOTO_PATH_RENAMED)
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
        for old, new in CLACOTO_ALIAS_LEGACY_PREFIXES.items():
            if tuple(parts[:len(old)]) == old:
                parts = list(new) + parts[len(old):]
                changed = True
        if (len(parts) > 2 and tuple(parts[:2]) == ('claude_hook', 'gate')
                and str(parts[2]).startswith('claude_gate')):
            parts[2] = str(parts[2]).replace('claude_gate', 'claude_hook_gate', 1)
            changed = True
    return '.'.join(parts)
