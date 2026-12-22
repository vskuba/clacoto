"""
The usage sections table: the report halves the usage tiles contribute, read instead of imported.

Search: usage report sections table, sections the usage tiles contribute, usage sections register,
usage hub without importing its tiles, tool_findability probe provider.
Documentation: tool_usage

`tool_usage` owns the usage JOURNAL — the record, its keys, the stats and the summary — and every
other floor reads it for those: the search writes through `tool_usage_log`, the journal readers
take `tool_usage_load`, the hooks take the keys. The report halves (the weak-candidate table, the
tool-decisions report, the memory proposals) sit ABOVE the search floor, and the search floor reads
the hub. So when the hub imported the halves, the family closed a circle: hub → report → search →
journal reader → hub. This table is how the circle is cut: a tile that owns a report section
registers it at import, and the hub reads the table instead of importing the tile — the same
stance the house takes toward extensions, which "contribute `usage_signals`"
(`docs/guide/ecosystem.md` §1, `docs/guide/extension_contract.md` §4) and are discovered, never named.

A tile contributes by declaring ONE public function of its own, named after its file (the
file-prefix rule of `docs/rule/pattern_tool.md` holds, so the hook is `<module>_sections`):

    # tool_usage_weak.py
    def tool_usage_weak_sections() -> dict:
        return {'weak': {'clusters': tool_usage_weak_clusters, 'table': tool_usage_weak_table}}

and the hub asks for a section by the name the tile registered it under
(`tool_usage_sections_get('weak')`). `tool_usage_sections_load()` returns the whole table and
loads the family floor once when the table is still empty — a bare
`python3 -m tool_.tool_usage --decisions` imports the hub alone, so the tiles it composes its
report from are found on the floor by name pattern (`tool_usage_*.py` beside this file), the way
`claude_plugin_ext` walks the floors for `claude_hook_ext_*` modules. The walk is failure-soft: a
tile that cannot be read is simply not there, and the hub answers with what it has (the summary
falls back to the raw weak query list, the documented old-caller shape). Nothing here imports a
tile by name: the floor is the registry, so a new usage tile contributes by standing on it.
"""
import importlib
from pathlib import Path

# The sections the usage hub reads: `{section: {name: callable}}`, filled by the tiles themselves.
TOOL_USAGE_SECTIONS: dict = {}
# Whether the family floor has already been walked once (the walk is idempotent and cheap after).
TOOL_USAGE_SECTIONS_FLOORED = False


def tool_usage_sections_register(section: str, provider: dict) -> None:
    """A tile contributes one report section: `tool_usage_sections_register('weak', {...})`.

    Search: register a usage report section, usage tile contributes its section.

    Called at module import by the tile that owns the section. Re-registering the same section
    replaces it (a reload in a test, an extension that overrides) — the table holds one provider
    per name, the last one registered. Failure-soft by contract: a malformed provider is stored
    as it came, and the reader checks the keys it needs.
    """
    if section and isinstance(provider, dict):
        TOOL_USAGE_SECTIONS[str(section)] = provider


def tool_usage_sections_get(section: str) -> dict:
    """One section's provider — loading the family floor first if nothing registered yet.

    Search: read a usage report section, the weak candidates provider, the decisions provider.

    Returns `{}` when no tile owns that section (an absent tile, a failure-soft read): the caller
    keeps its own documented fallback rather than raising through a report.
    """
    if section not in TOOL_USAGE_SECTIONS:
        tool_usage_sections_load()
    return TOOL_USAGE_SECTIONS.get(section) or {}


def tool_usage_sections_load() -> dict:
    """Fill the table from the usage family floor once, then hand back the whole table.

    Search: walk the usage family floor, discover usage tiles, the usage sections registry.

    The hub composes a report from tiles it must not import (they stand above the search floor,
    which reads the hub back), so the tiles are found the way the house finds every contributor:
    by the floor they lie on. Sibling modules named `tool_usage_*.py` are imported once, each
    registering its own sections; a module that cannot be imported is skipped, never raised
    (`claude_plugin_ext`'s rule). The walk runs at most once per process.
    """
    global TOOL_USAGE_SECTIONS_FLOORED
    if TOOL_USAGE_SECTIONS_FLOORED:
        return TOOL_USAGE_SECTIONS
    TOOL_USAGE_SECTIONS_FLOORED = True
    package = __package__ or 'clacoto.tool_'
    here = Path(__file__).resolve().parent
    for path in sorted(here.glob('tool_usage_*.py')):
        stem = path.name[:-3]
        if stem.endswith('_test') or stem in {'tool_usage', 'tool_usage_sections'}:
            continue
        try:
            module = importlib.import_module(f'{package}.{stem}')
            hook = getattr(module, f'{stem}_sections', None)
            if callable(hook):
                for section, provider in (hook() or {}).items():
                    tool_usage_sections_register(section, provider)
        except Exception:  # noqa: BLE001 — a missing or broken tile is an absent section, not a crash
            continue
    return TOOL_USAGE_SECTIONS
