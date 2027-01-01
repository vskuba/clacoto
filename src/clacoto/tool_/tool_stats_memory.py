"""Search memory M6: the learned outcomes the report lists, machine-wide, read-only on a filtered read.

Search: learned outcome report rows, search memory page rows, memory records machine-wide collect,
list learned outcomes of every project
Documentation: tool_stats_sections

A trusted record is not a per-day flow: it says what the project learned and keeps saying until a
person edits it or forgets it. So it is listed as it stands (`tool_usage_memory_records`) instead of
being bucketed by day — the rows land in `items['memory']` of the `search` section (the learned
outcomes moved onto the Search page, owner 19.12), and the dashboard's memory card shows them.
Its Fix and Forget buttons go through the base's memory
actions, which take the record's own `root` — a record of another project is edited in ITS store,
never in the one the page's server happens to sit in.

Which projects: the ones the report already knows — the cwds of the window's searches, the collection
root, the development roots of this checkout AND every configured project checkout that carries a
`.clacoto/memory` store, each resolved to its MAIN checkout (a linked worktree shares its
repository's store, `outcome_store_root`). Rows are labelled by the store's own project folder
(a plugin checkout no longer collapses into the layer bucket). No `.clacoto/` store — the project
contributes nothing. A filtered report read writes nothing; the machine-wide refresh
(`record_coverage=True`, the hourly self-refresh and `cct stats --refresh`) first forgets the
trusted records whose Do tool is gone from the whole catalogue, then lists the rest. The page's
Fix and Forget actions write through the facade.

How often is a record read? From its machine-local state (the read side's `_mark_read`): `reads` with
the exact/similar/draft split and the day of the last read. A committed pattern carries no counters,
so a teammate's record pulled from git shows zero reads here — the counters are this machine's
evidence, and the page says so in its own words. `redundant` and `relearn` are the store's own marks:
evidence a search recorded, not this collector's guess about the catalog.
"""
import os
from datetime import datetime

from clacoto.tool_.tool_stats_base import (_tool_stats_memory_project_roots,
                                           _tool_stats_store_project_label, _tool_stats_top_words)

# A row's `queries` are cut to this many wordings — the list is a hint at what reached the record,
# not a transcript; the store itself keeps at most OUTCOME_QUERIES_MAX.
TOOL_STATS_MEMORY_QUERIES_MAX = 4


def tool_stats_memory_roots(events, root='') -> list:
    """The MAIN store roots the report knows: the window's search cwds, the collection root, the development roots.

    Search: memory store roots machine wide, which projects have learned outcomes, outcome stores to list

    Same discovery the Recipes section uses for its saved recipes, plus the development roots and
    the configured project checkouts with a `.clacoto/memory` store (a project with memory but no
    search in this window still shows what it learned). Each cwd resolves through the recipes' own
    resolver to the MAIN checkout, so ten worktrees of one repository contribute one store, and the
    list is deduplicated by that root. A path that cannot be resolved or no longer exists is
    dropped: this list is read straight into the stores, so it holds only directories that could
    hold one.
    """
    from clacoto.tool_.recipe.tool_recipe_store import tool_recipe_store_root_of  # noqa: PLC0415
    cwds = {str(e.get('cwd')) for e in events or [] if e.get('cwd')}
    if root:
        cwds.add(str(root))
    try:
        from clacoto.tool_.tool_stats_base import _tool_stats_known_roots  # noqa: PLC0415
        cwds |= {str(one) for one in _tool_stats_known_roots(root or None)}
    except Exception:  # noqa: BLE001 — the discovery is a bonus; the cwds alone are enough
        pass
    try:
        cwds |= {str(one) for one in _tool_stats_memory_project_roots(root or '')}
    except Exception:  # noqa: BLE001 — the discovery is a bonus; the cwds alone are enough
        pass
    roots: dict = {}
    for cwd in sorted(cwds):
        try:
            owner = str(tool_recipe_store_root_of(cwd))
        except Exception:  # noqa: BLE001 — an unresolvable cwd is skipped, never a crash
            continue
        if not os.path.isdir(owner):
            continue                                       # a directory that is gone has no store
        if owner not in roots:
            roots[owner] = True
    return sorted(roots)


def tool_stats_memory_collect(events, root='', items=None, show_queries: bool = True,
                              forget_gone: bool = False, catalog=None) -> int:
    """Fill `items['memory']` with one row per trusted record of every project the report knows.

    Search: collect learned outcome rows, memory rows per project, learned outcome report item map

    Args:
        events: the window's usage events — their cwds are the projects searched in.
        root: the collection root of this report run.
        items: the section's item maps (`items['memory']` is filled in place); None — nothing written.
        show_queries: False — the stored wordings are reduced to their top words (a shareable page).
        forget_gone: True — the machine-wide refresh forgets gone Do-tool records before rows.
        catalog: the core catalog already scanned by the report build; None — the helper scans.

    Returns:
        int: how many rows the store gave (0 — no memory anywhere; the page shows its empty state).
    """
    from clacoto.tool_.tool_usage_memory import (tool_usage_memory_forget_gone,  # noqa: PLC0415
                                                 tool_usage_memory_records)
    if items is None:
        return 0
    rows = items.setdefault('memory', {})
    total = 0
    for owner in tool_stats_memory_roots(events, root):
        if forget_gone:
            try:
                core_records = catalog
                from clacoto.tool_ import tool_find_roots as roots_mod  # noqa: PLC0415
                from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT  # noqa: PLC0415
                if os.path.realpath(str(roots_mod.TOOL_CATALOG_ROOT)) \
                        != os.path.realpath(str(TOOL_CATALOG_ROOT)):
                    core_records = None
                tool_usage_memory_forget_gone(owner, core_records=core_records)
            except Exception:  # noqa: BLE001 — cleanup is maintenance, never empties the report
                pass
        try:
            found = tool_usage_memory_records(owner)
        except Exception:  # noqa: BLE001 — one unreadable store must not empty the page
            continue
        # Label by the store's own project folder (audit item 6): a plugin/dashboard store is
        # its project's row, not the machinery bucket the checkout resolves to.
        project = _tool_stats_store_project_label(owner, root)
        for one in found:
            record, state = one.get('record'), one.get('state') or {}
            intent = str(one.get('intent') or '')
            if record is None or not intent:
                continue
            wordings = [str(q) for q in (record.queries or [])][:TOOL_STATS_MEMORY_QUERIES_MAX]
            if not show_queries:
                wordings = [_tool_stats_top_words(q) for q in wordings]
            stamp = float(state.get('last_read') or 0)
            rows[f'{owner}|{intent}'] = {
                'intent': intent, 'project': project, 'root': owner,
                'kind': str(record.kind or ''), 'outcome': str(record.outcome or ''),
                'do': [str(step) for step in record.do], 'look': [str(step) for step in record.look],
                'avoid': str(record.avoid or ''), 'guard': str(record.guard or ''),
                'queries': [str(q) for q in wordings if q],
                'reads': int(state.get('reads') or 0),
                'reads_by_day': {str(day): int(n or 0) for day, n in
                                 (state.get('reads_by_day') or {}).items()
                                 if isinstance(state.get('reads_by_day'), dict)},
                'reads_exact': int(state.get('reads_exact') or 0),
                'reads_similar': int(state.get('reads_similar') or 0),
                'reads_draft': int(state.get('reads_draft') or 0),
                'last': datetime.fromtimestamp(stamp).strftime('%Y-%m-%d') if stamp else '',
                'last_t': stamp, 'written': _memory_written(owner, intent),
                'redundant': bool(one.get('redundant')), 'relearn': bool(state.get('relearn')),
            }
            total += 1
    return total


def _memory_written(owner: str, intent: str) -> float:
    """When the record's file was last written; 0.0 when it is not there.

    A checkout writes its files anew, so a fresh copy reads as young: a record is never called
    unused too early.
    """
    from clacoto.tool_.outcome.outcome_store import outcome_store_trusted_path  # noqa: PLC0415
    try:
        return os.path.getmtime(outcome_store_trusted_path(owner, intent))
    except OSError:
        return 0.0
