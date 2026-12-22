"""
The recipe block for the search output: a header, recipes, steps; any failure — a quiet skip.

Recipes are printed AFTER the lexical output of `tool_find` (and after "by meaning:" in a
flat search): a saved chain is an addition to the ranked answer, never the first thing that
hides it. Only a relevant recipe (its lexical confidence at or above the found floor), with at
least one live step, is shown, and at most two (`TOOL_RECIPE_MAX`). The block is an addition:
any of its failures (no recipes, the search crashed, no numpy) must not sink the search itself,
so all failures are swallowed here: one line in `stderr` per process and an empty output line.

The block looks like:

    recipes:
      ℞ page-screenshot-to-telegram  (score 0.42) — take a screenshot of a page…
        1. capture the page screenshot → web_/web_shot.py:web_shot_capture
        2. send the result to the bot → telegram_/telegram_ask.py:telegram_ask_send
        note: the screenshot is jpeg, the bot answers in text

The header names the ordering: "recipes:" for the RRF merge of the lexical and semantic lists.
No external reranker is called. A dead step is marked
"⚠ step is outdated" (see `tool_recipe_live`); a recipe whose every step is outdated is not
shown at all.

The ℞ sign by a recipe is the same as in the ℞ column of the session table: every shown recipe
is counted (`tool_usage_log('recipe', …)`), and a counting failure does not break the block —
recipes are shown regardless of whether the journal write succeeded.

The search takes not only the block text but also the top hit (the journal records it as a
"saved recipe"): `tool_recipe_block_show` returns `(text, hit)` in one call.

    print(tool_recipe_block('take a screenshot of a page and send it to telegram'))

Search: recipe block output; show recipes after search; recipe print format; recipe display.
Documentation: tool_recipe
"""
import os
import sys
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_block.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[4])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto.tool_.recipe.tool_recipe_search import (TOOL_RECIPE_MAX, TOOL_RECIPE_TOP,
                                                   tool_recipe_enabled, tool_recipe_search_hits)
from clacoto.tool_.tool_find_score import tool_find_score_found_min_percent

TOOL_RECIPE_HEADER = 'recipes:'                           # the RRF merge of the two lists
TOOL_RECIPE_DEAD_MARK = '⚠ step is outdated'              # the step function no longer exists

# One warning in stderr per process: the block prints on every search run, and repeating the
# same complaint per recipe is noise nobody reads.
_BLOCK_WARNED = False


def tool_recipe_block_show(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                           encoder=None) -> tuple:
    """The relevant live recipes of a task — both the block text and the top hit: printing and the journal take the same thing.

    Search: recipes of a task for printing and journal, show the recipe block and top hit, what recipes match this run

    Args:
        query: the task in human words.
        roots: the search roots like `tool_find`; empty — auto-roots.
        limit: how many recipes to show (clamped to `TOOL_RECIPE_MAX` — two).
        encoder: the semantic-list encoder (in tests); empty — the shared `bge-m3`.

    Returns:
        tuple[str, dict]: `(block, hit)` — the block for printing (the header and the recipes
        with steps; on the `TOOL_RECIPE=0` switch, on an empty list and on any failure — an empty
        line, the failure — one line in stderr) and the first shown hit of
        `tool_recipe_search_hits` whole (its header, confidence and similarity go into the
        search journal as a "saved recipe"); on the same switch, an empty relevant list and
        failure — `None` instead of the hit.

    ⚠ Printing and the journal must take the same answer, so the search calls this once and
    takes both the text and the hit from it.
    """
    if not tool_recipe_enabled():
        return '', None
    try:
        hits = tool_recipe_search_hits(query, roots=roots, limit=limit, encoder=encoder)
        if not hits:
            return '', None
        floor = tool_find_score_found_min_percent()
        cap = min(max(0, int(limit)), TOOL_RECIPE_MAX)
        if cap <= 0:
            return '', None
        shown = []
        for hit in hits:
            try:
                confidence = float(hit.get('confidence') or 0.0)
            except (TypeError, ValueError):
                confidence = 0.0
            steps = hit.get('steps') or []
            if confidence < floor or not steps or all(step.get('dead') for step in steps):
                continue
            shown.append(hit)
            if len(shown) >= cap:
                break
        if not shown:
            return '', None
        _tool_recipe_log_shown(shown)
        return '\n'.join(_tool_recipe_lines(shown)), shown[0]
    except Exception as exc:
        _tool_recipe_warn(exc)
        return '', None


def tool_recipe_block(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                      encoder=None) -> str:
    """The recipe block for printing after the output; an empty line — nothing to show.

    Search: recipe block printed after the output, the recipe banner for a run, recipe text to show after results

    Args:
        query: the task in human words.
        roots: the search roots like `tool_find`; empty — auto-roots.
        limit: how many recipes to show (clamped to `TOOL_RECIPE_MAX` — two).
        encoder: the semantic-list encoder (in tests); empty — the shared `bge-m3`.

    Returns:
        str: the header and the recipes with steps; on the `TOOL_RECIPE=0` switch, on an empty
        list and on any failure — an empty line (the failure — one line in stderr).
        The text and the hit — `tool_recipe_block_show`; the block — only its text.
    """
    return tool_recipe_block_show(query, roots=roots, limit=limit, encoder=encoder)[0]


# ── implementation details ──

def _tool_recipe_lines(hits: list[dict]) -> list[str]:
    """The block lines: the ordering header, then each recipe with steps."""
    lines = [TOOL_RECIPE_HEADER]

    for recipe in hits:
        head = f"  ℞ {recipe['id']}"
        head += _tool_recipe_score(recipe)
        head += f" — {recipe.get('task', '')}"
        lines.append(head)

        for number, step in enumerate(recipe.get('steps', []), 1):
            mark = f'  {TOOL_RECIPE_DEAD_MARK}' if step.get('dead') else ''
            if step.get('agent'):
                lines.append(f"    {number}. {step.get('text', '')} — agent work{mark}")
            else:
                lines.append(f"    {number}. {step.get('text', '')} → {step.get('fn', '')}{mark}")

        if recipe.get('note'):
            lines.append(f"    note: {recipe['note']}")
        lines.append('')  # an empty line separates the recipes — even after the last one: the block reads easily

    return lines


def _tool_recipe_score(recipe: dict) -> str:
    """The score caption: in which RRF lists the candidate was."""
    lists = recipe.get('lists') or []
    return f"  ({' + '.join(lists)})" if lists else ''


def _tool_recipe_warn(exc: Exception) -> None:
    """One line about the block failure per process: a recipe is an addition, the search is not sunk."""
    global _BLOCK_WARNED
    if not _BLOCK_WARNED:
        _BLOCK_WARNED = True
        print(f'⚠ Recipe block skipped: {exc}', file=sys.stderr)


def _tool_recipe_log_shown(hits: list[dict]) -> None:
    """The show counter: one record per each recipe in the search output.

    The project tag — the same one `tool_find` passes to its own records `'find'`:
    the counter sees the whole tool family in one place, the ℞ column of the session
    table knows which recipes were really shown. Two recipes in the block — two calls.
    A counting failure does not break the block: the journal is an addition to the show,
    not a condition of it.
    """
    try:
        from clacoto.tool_.tool_usage import tool_usage_log
        for hit in hits:
            tool_usage_log('recipe', 'tool_find', recipe=hit.get('id', '?'),
                           root=str(hit.get('_root') or ''))
    except Exception:
        pass  # the counter has no right to drop the block: the show is silently skipped without a record