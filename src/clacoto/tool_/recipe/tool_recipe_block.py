"""
The recipe block for the search output: a header, recipes, steps; any failure — a quiet skip.

Recipes are printed ABOVE the lexical output of `tool_find` and above "by meaning:": a ready
chain for the task is worth more than a list of candidates — a person sees the answer first,
the alternatives second. The block is an addition: any of its failures (no recipes, the search
crashed, no numpy) must not sink the search itself, so all failures are swallowed here: one
line in `stderr` per process and an empty output line.

The block looks like:

    recipes (reranker):
      ℞ page-screenshot-to-telegram  (score 0.42) — take a screenshot of a page…
        1. capture the page screenshot → web_/web_shot.py:web_shot_capture
        2. send the result to the bot → telegram_/telegram_ask.py:telegram_ask_send
        note: the screenshot is jpeg, the bot answers in text

The header is honest about the ordering: "recipes (reranker):" when the ordering came from the
reranker, and "recipes (without a reranker):" when the RRF fallback kicked in (the reranker is
off or unavailable) — the person knows what the ordering was measured by. A dead step is marked
"⚠ step is outdated" (see `tool_recipe_live`), a recipe with no live step at all is not hidden.

The ℞ sign by a recipe is the same as in the ℞ column of the session table: every shown recipe
is counted (`tool_usage_log('recipe', …)`), and a counting failure does not break the block —
recipes are shown regardless of whether the journal write succeeded.

The search takes not only the block text but also the top hit (the journal records it as a
"saved recipe"): `tool_recipe_block_show` returns `(text, hit)` in one call — a repeated recipe search
would cost a second trip to the reranker.

    print(tool_recipe_block('take a screenshot of a page and send it to telegram'))

Search: recipe block output; show recipes above search; recipe print format; recipe display.
"""
import sys
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_block.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path

from clacoto.tool_.recipe.tool_recipe_search import TOOL_RECIPE_TOP, tool_recipe_enabled, tool_recipe_search_hits

TOOL_RECIPE_HEADER_RERANK = 'recipes (reranker):'         # the ordering came from the reranker
TOOL_RECIPE_HEADER_RRF = 'recipes (without a reranker):'  # RRF fallback: no reranker
TOOL_RECIPE_DEAD_MARK = '⚠ step is outdated'              # the step function no longer exists

# One warning in stderr per process: the block prints on every search run, and repeating the
# same complaint per recipe is noise nobody reads.
_BLOCK_WARNED = False


def tool_recipe_block_show(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                           encoder=None, rerank=None, use_rerank=None) -> tuple:
    """The recipes of a task — both the block text and the top hit: printing and the journal take the same thing.

    Search: recipes of a task for printing and journal, show the recipe block and top hit, what recipes match this run

    Args:
        query: the task in human words.
        roots: the search roots like `tool_find`; empty — auto-roots.
        limit: how many recipes to show.
        encoder: the semantic-list encoder (in tests); empty — the shared `bge-m3`.
        rerank: the reranker call (in tests); empty — the shared one.
        use_rerank: the ordering branch; empty — decided on the spot (`ai_llm_rerank_enabled`).

    Returns:
        tuple[str, dict]: `(block, hit)` — the block for printing (the header and the recipes
        with steps; on the `TOOL_RECIPE=0` switch, on an empty list and on any failure — an empty
        line, the failure — one line in stderr) and the top hit of `tool_recipe_search_hits` whole (its
        header and similarity go into the search journal as a "saved recipe"); on the same switch,
        empty list and failure — `None` instead of the hit.

    ⚠ The recipe ordering is computed by the reranker: a repeated call for the same output —
    another trip to the service. Printing and the journal must take the same answer, so the search
    calls this once and takes both the text and the hit from it.
    """
    if not tool_recipe_enabled():
        return '', None
    try:
        hits = tool_recipe_search_hits(query, roots=roots, limit=limit, encoder=encoder,
                                       rerank=rerank, use_rerank=use_rerank)
        if not hits:
            return '', None
        _tool_recipe_log_shown(hits)
        return '\n'.join(_tool_recipe_lines(hits)), hits[0]
    except Exception as exc:
        _tool_recipe_warn(exc)
        return '', None


def tool_recipe_block(query: str, roots=None, limit: int = TOOL_RECIPE_TOP,
                      encoder=None, rerank=None, use_rerank=None) -> str:
    """The recipe block for printing above the output; an empty line — nothing to show.

    Search: recipe block printed above the output, the recipe banner for a run, recipe text to show above results

    Args:
        query: the task in human words.
        roots: the search roots like `tool_find`; empty — auto-roots.
        limit: how many recipes to show.
        encoder: the semantic-list encoder (in tests); empty — the shared `bge-m3`.
        rerank: the reranker call (in tests); empty — the shared one.
        use_rerank: the ordering branch; empty — decided on the spot (`ai_llm_rerank_enabled`).

    Returns:
        str: the header and the recipes with steps; on the `TOOL_RECIPE=0` switch, on an empty
        list and on any failure — an empty line (the failure — one line in stderr).
        The text and the hit — `tool_recipe_block_show`; the block — only its text.
    """
    return tool_recipe_block_show(query, roots=roots, limit=limit, encoder=encoder,
                                  rerank=rerank, use_rerank=use_rerank)[0]


# ── implementation details ──

def _tool_recipe_lines(hits: list[dict]) -> list[str]:
    """The block lines: the header by the ordering branch, then each recipe with steps."""
    header = (TOOL_RECIPE_HEADER_RERANK if hits[0].get('via') == 'rerank'
              else TOOL_RECIPE_HEADER_RRF)
    lines = [header]

    for recipe in hits:
        head = f"  ℞ {recipe['id']}"
        head += _tool_recipe_score(recipe)
        head += f" — {recipe.get('task', '')}"
        lines.append(head)

        for number, step in enumerate(recipe.get('steps', []), 1):
            mark = f'  {TOOL_RECIPE_DEAD_MARK}' if step.get('dead') else ''
            lines.append(f"    {number}. {step.get('text', '')} → {step.get('fn', '')}{mark}")

        if recipe.get('note'):
            lines.append(f"    note: {recipe['note']}")
        lines.append('')  # an empty line separates the recipes — even after the last one: the block reads easily

    return lines


def _tool_recipe_score(recipe: dict) -> str:
    """The score caption: for the reranker — a score, for RRF — in which lists the candidate was."""
    if recipe.get('via') == 'rerank':
        return f"  (score {recipe.get('score', 0.0):.2f})"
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