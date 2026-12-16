"""
Recipe save CLI: `python3 -m tool_.recipe.tool_recipe_save --task … --step …`.

The command builds a recipe from the arguments, checks it (`tool_recipe_check`), cross-checks
it against the current search (if the search already finds the chain the save is noise: a
refusal, override — `--force`) and writes a line into `<project root>/.recipe/<area>.jsonl`
— the personal recipes folder of the project where the command ran (recipes are personal
and never go into git, whatever functions the chain is made of). It prints where the recipe
was written — the path and the area are visible to the saver without reading the code.

    python3 -m tool_.recipe.tool_recipe_save \
        --task 'take a screenshot of a page and send it to telegram' \
        --phrase 'page screenshot to a bot' \
        --step 'capture the page screenshot=web_/web_shot.py:web_shot_capture' \
        --step 'send the result to the bot=telegram_/telegram_ask.py:telegram_ask_send' \
        --why hidden_step --why-text 'the bot must decide on its own which screenshot to send'

The required pair `--why`/`--why-text` is the storage reason: a hidden step (`hidden_step`),
a context pick (`context_choice`), an order (`order`) or a non-trivial split (`split`).
Without it the recipe is not saved: a chain the search finds anyway is not worth storing —
the cross-check against the search runs before the write.

Exit codes: 0 — written; 1 — the recipe is not savable (the search already finds the chain
without `--force`, a duplicate `id`); 2 — the arguments did not parse (an empty task, a broken
`--step`, no `--why`/`--why-text`) or a step reference leads to no file in any root (a spare
prefix like `.clacoto/`, `src/` is fixed by itself, the rest goes here; the check — by `--root`).

Search: save a recipe; store a tool chain CLI; recipe save command; recipe from arguments.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_save.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path

from clacoto.project.project import CLACOTO_DIR, PROJECT_LEGACY_TOOLS_DIR
from clacoto.tool_.tool_find import _kinship, _tokens
from clacoto.tool_.recipe.tool_recipe_live import tool_recipe_live
from clacoto.tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_WHYS,
    tool_recipe_area,
    tool_recipe_check,
    tool_recipe_save,
    tool_recipe_split_fn,
)

TOOL_RECIPE_SAVE_SLUG_SPLIT = re.compile(r'[^0-9a-zа-яё_-]+', re.UNICODE)


def tool_recipe_save_main(argv=None) -> int:
    """The recipe save CLI: parse the arguments, check, cross-check with the search, write.

    Search: save a recipe from the command line, recipe save cli with checks, write a recipe after cross checking search

    Returns:
        int: the exit code — 0 written, 1 not savable, 2 arguments did not parse.
    """
    ns = _tool_recipe_parse(argv)
    if ns is None:
        return 2

    recipe = _tool_recipe_build(ns)
    problems = tool_recipe_check(recipe)
    if problems:
        for problem in problems:
            print(f'⚠ Recipe is unfit: {problem}', file=sys.stderr)
        return 2

    roots = _tool_recipe_roots(ns.root)

    # Step references are checked against the roots BEFORE the write: a broken path with a
    # spare prefix is fixed, found unambiguously; one not found at all — a refusal, not a
    # silent step that later pops up "dead" at show time.
    recipe, dead_steps, fixed_notes = _tool_recipe_verify_steps(recipe, roots)
    for note in fixed_notes:
        print(note, file=sys.stderr)
    if dead_steps:
        for problem in dead_steps:
            print(f'⚠ Step not found: {problem}', file=sys.stderr)
        return 2

    # Cross-check with the search BEFORE the write: if the current search already puts every
    # step function in the top-3 of its step — the recipe only repeats what the search does
    # itself.
    if not ns.force and _tool_recipe_search_finds(recipe['task'], recipe['steps'], roots):
        print('the search already finds this chain — not saving;'
              ' if the problem is the description, fix the docstring/the "Search:" line', file=sys.stderr)
        return 1

    try:
        path = tool_recipe_save(recipe)
    except ValueError as exc:
        print(f'⚠ Not written: {exc}', file=sys.stderr)
        return 1

    print(f'Saved: {path}')
    print(f'  where: the personal recipes folder of the project (never goes into git);'
          f' area "{tool_recipe_area(recipe["steps"])}" — the namespace of the first step;'
          f' the id is unique in the area file')
    return 0


# ── implementation details ──

def _tool_recipe_parse(argv) -> argparse.Namespace | None:
    """Parse the CLI arguments; unfit arguments — `None` (exit code 2).

    An empty task or an empty steps list is not a recipe: the reason is printed, `None` is
    returned, and the caller exits with code 2.
    """
    ap = argparse.ArgumentParser(
        description='Save a recipe: a task in words and a chain of functions that covers it.')
    ap.add_argument('--task', required=True, help='the task in human words')
    ap.add_argument('--phrase', action='append', default=[], metavar='TEXT',
                    help='another wording of the same task; repeatable, optional')
    ap.add_argument('--step', action='append', default=[], required=True,
                    metavar='TEXT=path.py:fn',
                    help='a chain step: the step text and the function reference joined by `=`; repeatable')
    ap.add_argument('--why', required=True, choices=sorted(TOOL_RECIPE_WHYS), metavar='CATEGORY',
                    help='storage reason: hidden_step, context_choice, order or split')
    ap.add_argument('--why-text', required=True, metavar='TEXT',
                    help='the reason in words: what the recipe adds beyond a search hit')
    ap.add_argument('--note', default=None, help='an optional note to the recipe')
    ap.add_argument('--id', default=None, help='the recipe slug; defaults to the task')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='roots for the cross-check with the search; defaults to the auto-search like tool_find')
    ap.add_argument('--force', action='store_true',
                    help='save even if the search already finds the chain; the record gets force: true')
    ns = ap.parse_args(argv)

    if not ns.task.strip():
        print('⚠ --task is empty: a recipe without a task is not saved', file=sys.stderr)
        return None

    steps = []
    for raw in ns.step:
        step = _tool_recipe_step(raw)
        if step is None:
            print(f'⚠ Broken --step "{raw}": the form "step text=path.py:fn" is needed',
                  file=sys.stderr)
            return None
        steps.append(step)
    ns.steps = steps
    return ns


def _tool_recipe_build(ns: argparse.Namespace) -> dict:
    """The recipe from the parsed arguments: the id from `--id` or a slug of the task, the date — today."""
    recipe = {
        'id': ns.id.strip() if ns.id and ns.id.strip() else _tool_recipe_slug(ns.task),
        'task': ns.task.strip(),
        'phrases': [phrase.strip() for phrase in ns.phrase if phrase.strip()],
        'steps': ns.steps,
        'why': ns.why,
        'why_text': ns.why_text.strip(),
        'added': date.today().isoformat(),
    }
    if ns.note and ns.note.strip():
        recipe['note'] = ns.note.strip()
    if ns.force:
        recipe['force'] = True  # the record is honest: saved despite the cross-check with the search
    return recipe


def _tool_recipe_step(raw: str) -> dict | None:
    """A step from the argument `text=path.py:fn`; the text and the reference split at the first `=`."""
    text, separator, fn = str(raw).partition('=')
    if not separator or not text.strip() or tool_recipe_split_fn(fn.strip()) is None:
        return None
    return {'text': text.strip(), 'fn': fn.strip()}


def _tool_recipe_search_finds(task: str, steps: list[dict], roots) -> bool:
    """Whether the current search finds this chain: every step function — in the top-3 of its step.

    The task is run through `tool_find_steps` with a probe (tool_find plus the reranker if
    it is on — a stricter order, an honest check): every recipe step is matched with the
    closest output step by word overlap, and the step function is looked for among the
    top-3 hits. All steps covered — the search does the recipe work itself, the write is
    only noise; any step outside the top-3 — the recipe carries something new and is saved.
    """
    try:
        from clacoto.tool_.tool_find_steps import tool_find_steps
        answer = tool_find_steps(task, roots=list(roots), search=_tool_recipe_probe_search(roots))
    except Exception:
        return False  # the search itself fell over — the save does not sink because of it: the recipe passes
    result_steps = answer.get('steps', []) if isinstance(answer, dict) else []
    if not result_steps:
        return False

    for step in steps:
        match = _tool_recipe_match_step(step.get('text', ''), result_steps)
        if match is None or step.get('fn', '') not in _tool_recipe_top3(match):
            return False
    return True


def _tool_recipe_probe_search(roots) -> callable:
    """The check probe: `tool_find` over the given roots and, if the reranker is on, its order."""
    from clacoto.tool_.tool_find import tool_find

    def search(text: str, limit: int = 8) -> list[dict]:
        found = tool_find(text, limit=limit, roots=list(roots))
        reranked = _tool_recipe_rerank_probe(text, found)
        return reranked if reranked is not None else found

    return search


def _tool_recipe_rerank_probe(query: str, found: list[dict]) -> list[dict] | None:
    """Reorder the probe hits with the reranker: on and available — a new order, otherwise `None`."""
    try:
        from clacoto.ai_.ai_llm_rerank import ai_llm_rerank, ai_llm_rerank_enabled
        if not ai_llm_rerank_enabled() or not found:
            return None
        texts = [f"{item.get('name', '')} ({item.get('where', '')}) — {item.get('summary', '')}"
                 for item in found]
        scored = ai_llm_rerank(query, texts)
    except Exception:
        return None  # the reranker broke the probe — the check works on the lexical order
    if scored is None:
        return None
    ordered = [found[index] for index, _ in sorted(scored, key=lambda pair: -pair[1])
               if isinstance(index, int) and 0 <= index < len(found)]
    seen = {id(item) for item in ordered}
    ordered += [item for item in found if id(item) not in seen]  # in case of an incomplete answer
    return ordered


def _tool_recipe_match_step(text: str, result_steps: list[dict]) -> dict | None:
    """The output step closest to the recipe step by word overlap; a tie — the earlier one."""
    wanted = _tokens(text)
    if not wanted:
        return result_steps[0]

    best, best_score = None, -1.0
    for candidate in result_steps:
        pool = _tokens(' '.join([candidate.get('text', ''), *(candidate.get('variants') or [])]))
        if not pool:
            continue
        score = sum(max(_kinship(word, token) for token in pool) for word in wanted) / len(wanted)
        if score > best_score:
            best, best_score = candidate, score
    return best


def _tool_recipe_top3(step_result: dict) -> set[str]:
    """The top-3 `where:name` references of the step hits — what the search shows on this step."""
    return {f"{item.get('where', '')}:{item.get('name', '')}"
            for item in (step_result.get('found') or [])[:3]}


def _tool_recipe_verify_steps(recipe: dict, roots) -> tuple[dict, list[str], list[str]]:
    """Check the step references against the roots: `(recipe, problems, fixed-notes)`.

    A live step goes as is; one dead from a spare path prefix (`.clacoto/`, `src/`, `./`) — the
    reference is fixed (the candidate liveness is decided by the same check as the steps),
    this is visible in the output; the file is nowhere — a problem: there is no point in
    writing a knowingly dead step that later pops up with a mark at show time.
    """
    bases = [Path(root) for root in roots] if roots else None
    live = tool_recipe_live(recipe, bases)
    steps, problems, notes = [], [], []
    for step, marked in zip(recipe['steps'], live['steps']):
        if not marked['dead']:
            steps.append(step)
            continue
        fixed = _tool_recipe_repoint(step['fn'])
        if fixed and not tool_recipe_live({**recipe, 'steps': [{**step, 'fn': fixed}]},
                                         bases)['steps'][0]['dead']:
            steps.append({**step, 'fn': fixed})
            notes.append(f'step path fixed: {step["fn"]} → {fixed}')
        else:
            where = step['fn']
            problems.append(f'"{step["text"]}" → {where}: the file is in no root; '
                            'check the path or add the project --root')
    return {**recipe, 'steps': steps}, problems, notes


def _tool_recipe_repoint(fn: str) -> str:
    """A candidate fix of the reference: drop the tools-folder prefix (or `./`); whether the path is alive — the check decides."""
    where, _, name = fn.rpartition(':')
    for cut in (f'{CLACOTO_DIR}/', f'{PROJECT_LEGACY_TOOLS_DIR}/', './'):
        if where.startswith(cut):
            return f'{where[len(cut):]}:{name}'
    return ''


def _tool_recipe_roots(given: list[str]) -> list[Path]:
    """The roots of the cross-check with the search: the given ones in argument order, duplicates removed.

    An empty list — `tool_find` takes the auto-roots and the shared layer itself: the check
    runs on exactly the output a person without `--root` would see.
    """
    roots: list[Path] = []
    seen: set[str] = set()
    for item in given:
        path = Path(item).resolve()
        if str(path) not in seen:
            seen.add(str(path))
            roots.append(path)
    return roots


def _tool_recipe_slug(text: str) -> str:
    """The id slug from the task: lowercase, `ё`→`е`, separators — a single `-`."""
    slug = TOOL_RECIPE_SAVE_SLUG_SPLIT.sub('-', text.lower().replace('ё', 'е'))
    return slug.strip('-') or 'recipe'


if __name__ == '__main__':
    raise SystemExit(tool_recipe_save_main())