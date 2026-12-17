"""
Real saved recipes for the stats report — the Recipes section reads the `.recipe` stores, read-only.

Search: collect real recipes for the stats report, scan recipe stores per project, recipe KPIs and chains.

A RECIPE in Clacoto is a saved chain of 2+ tool steps with a storage reason (`hidden_step`,
`context_choice`, `order`, `split`), written by `tool_recipe_save` into
`<project root>/.recipe/<area>.jsonl` (`tool_/recipe/tool_recipe_store.py`). The old "Recipes"
section counted the find show journal (search cards shown to the agent — the file name is
historical); those impressions now live in the Search section as "Search cards shown". This
collector rebuilds Recipes from the REAL stores: it scans `.recipe/*.jsonl` of every known project
root (the same roots the report attributes by cwd), never writing into them.

The buckets are per-day×project like every section: the current snapshot (total recipes, steps sum,
by-area, by-reason, the recipe list) lands on the collection day; "new in interval" lands on each
recipe's `added` date; recipe runs land on the run event's day (the usage journal's `recipe` events).
With no recipes the section shows an honest empty state — "No recipes saved yet" plus the one-line
`tool_recipe_save` example — rather than a misleading zero table.
"""
import os
from datetime import datetime

from clacoto.tool_.recipe.tool_recipe_store import (TOOL_RECIPE_FOLDER, tool_recipe_split_fn,
                                                    tool_recipe_store_dir_load,
                                                    tool_recipe_store_root_of)

# The honest empty state: no recipes on this machine yet — say so, and show how to save one.
TOOL_STATS_RECIPES_EMPTY = [
    'No recipes saved yet.',
    'A recipe is a saved chain of 2+ tool steps with a storage reason '
    '(hidden_step / context_choice / order / split).',
    'Save one with <code>cct recipe-save</code> (tool_recipe_save) into '
    '<code>&lt;project root&gt;/.recipe/&lt;area&gt;.jsonl</code>.',
]


def tool_stats_recipes_collect(events: list, impressions: list, root: str, now: float,
                               show_queries: bool = True) -> tuple[dict, dict]:
    """The Recipes section's per-day buckets and item metadata from the real `.recipe` stores.

    Search: collect recipe section buckets, total new runs by area by reason, recipe chains list.

    Args:
        events: the usage journal events (recipe runs are `kind == 'recipe'`).
        impressions: the find show journal rows (their cwds help discover the known project roots).
        root: the explicit project root, if any (also scanned).
        now: "now" in seconds — the snapshot day.
        show_queries: False reduces the recipe task phrases to top words (the shareable page).

    Returns:
        tuple: `(data, items)` — `data[day][project]` the numeric buckets, `items` the static
        metadata (`areas`, `reasons`, `recipes`). Read-only; a missing store is an empty snapshot.
    """
    from clacoto.tool_.tool_stats import _tool_stats_top_words  # noqa: PLC0415 — lazy: avoid a cycle
    data: dict = {}
    items: dict = {'areas': {}, 'reasons': {}, 'recipes': {}}
    now_day = datetime.fromtimestamp(now).strftime('%Y-%m-%d')

    def slot(day: str, proj: str) -> dict:
        return data.setdefault(day, {}).setdefault(proj, {})

    # The known project roots: every cwd the journals attribute, plus the explicit root. A session
    # cwd may be a linked worktree — resolve it to the recipe-owning main root and dedup.
    cwds = {str(e.get('cwd')) for e in events if e.get('cwd')}
    cwds |= {str(r.get('cwd')) for r in impressions if r.get('cwd')}
    if root:
        cwds.add(root)
    roots: dict = {}
    for cwd in sorted(cwds):
        try:
            owner = str(tool_recipe_store_root_of(cwd))
        except Exception:  # noqa: BLE001 — an unresolvable cwd is scanned as-is, never a crash
            owner = cwd
        roots.setdefault(owner, cwd)

    total = steps_sum = 0
    for owner in sorted(roots):
        proj = os.path.basename(owner.rstrip(os.sep)) or '(unknown)'
        folder = os.path.join(owner, TOOL_RECIPE_FOLDER)
        for rec in tool_recipe_store_dir_load(folder, owner=owner):
            steps = rec.get('steps') or []
            nsteps = len(steps)
            area = str(rec.get('_area') or '')
            why = str(rec.get('why') or '')
            task = str(rec.get('task') or '')
            label = task if show_queries else _tool_stats_top_words(task)
            tools = []
            for step in steps:
                split = tool_recipe_split_fn(str(step.get('fn') or ''))
                tools.append(split[1] if split else str(step.get('fn') or ''))
            rid = str(rec.get('id') or '') or f'{proj}-{total}'
            key = proj + '|' + rid
            # The current snapshot lands on the collection day (a recipe is a stored record, not a
            # per-day event); "new" lands on the recipe's own added date below.
            snap = slot(now_day, proj)
            snap['total'] = snap.get('total', 0) + 1
            snap['steps_sum'] = snap.get('steps_sum', 0) + nsteps
            areas = snap.setdefault('areas', {})
            areas[area] = areas.get(area, 0) + 1
            items['areas'].setdefault(area, {'short': area})
            reasons = snap.setdefault('reasons', {})
            reasons[why] = reasons.get(why, 0) + 1
            items['reasons'].setdefault(why, {'short': why})
            snap.setdefault('recipes', {})[key] = [1]
            items['recipes'][key] = {'task': label, 'area': area, 'why': why, 'tools': tools,
                                     'added': str(rec.get('added') or ''), 'project': proj}
            total += 1
            steps_sum += nsteps
            added = str(rec.get('added') or '')
            if added:
                new_slot = slot(added, proj)
                new_slot['new'] = new_slot.get('new', 0) + 1

    # Recipe runs from the usage journal (kind == 'recipe'), bucketed on the run day.
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        t = float(event.get('t') or 0)
        day = datetime.fromtimestamp(t).strftime('%Y-%m-%d')
        cwd = str(event.get('cwd') or '')
        proj = os.path.basename(cwd.rstrip(os.sep)) if cwd else '(unknown)'
        run_slot = slot(day, proj)
        run_slot['run'] = run_slot.get('run', 0) + 1

    # With no recipes at all, emit a zero snapshot so the section still renders its KPIs and the
    # honest empty state (the recipelog widget shows "No recipes saved yet") instead of a blank card.
    if total == 0:
        snap = slot(now_day, '(unknown)')
        snap.setdefault('total', 0)
        snap.setdefault('steps_sum', 0)
    return data, items