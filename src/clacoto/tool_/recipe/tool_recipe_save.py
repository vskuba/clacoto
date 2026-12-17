"""
Recipe save CLI: `python3 -m tool_.recipe.tool_recipe_save --task … --step …`,
or by candidate id: `python3 -m tool_.recipe.tool_recipe_save --candidate <id>`.

The candidate modes are what the report's [Save]/[Not needed] buttons drive (through the
session switch server) — one click instead of a command line nobody runs:
`--candidate <id>` reads the cached report (`stats.json`), builds the task phrase, the
resolved steps and the `order` why-text with its evidence itself, runs the same checks the
manual save runs and writes a trusted outcome record into the chain project's outcome store
`.clacoto/memory/` (`--project <root>` overrides the project); `--dismiss <id>` records "not
needed" as a forget mark in the same store (the machine-local half), which the report and
`--auto` skip; `--auto` saves every candidate executed `TOOL_RECIPE_CANDIDATE_AUTO_MIN`+ times
that resolves and is not dismissed. These three print one JSON line `{"ok": …, "message": …,
"path": …}` for the server to forward, and kick off the detached report refresh so the
candidate leaves the list right away.

The command builds a recipe from the arguments, checks it (`tool_recipe_check`), cross-checks
it against the current search (if the search already finds the chain the save is noise: a
refusal, override — `--force`) and saves it as a TRUSTED outcome record (2+ Do steps) through
`outcome_store` into `<project root>/.clacoto/memory/<intent>.json` — the project's search
memory, one store for the saved recipe and its forget mark. It prints where the recipe was
written — the path is visible to the saver without reading the code.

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
without `--force`, a task already trusted, fewer than 2 tool steps, no `.clacoto/` project);
2 — the arguments did not parse (an empty task, a broken `--step`, no `--why`/`--why-text`) or a
step reference leads to no file in any root (a spare prefix like `.clacoto/`, `src/` is fixed by
itself, the rest goes here; the check — by `--root`).

Search: save a recipe; store a tool chain CLI; recipe save command; recipe from arguments.
"""
import argparse
import json
import os
import re
import sys
import time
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
from clacoto.tool_.recipe.tool_recipe_candidates import (
    TOOL_RECIPE_CANDIDATE_AUTO_MIN,
    tool_recipe_candidates_dismiss,
    tool_recipe_candidates_from_cache,
    tool_recipe_candidates_resolve_refs,
    tool_recipe_candidates_task,
    tool_recipe_candidates_why_text,
    tool_recipe_candidates_auto,
    tool_recipe_candidates_scan,
)
from clacoto.tool_.recipe.tool_recipe_live import tool_recipe_live
from clacoto.tool_.recipe import tool_recipe_store
from clacoto.tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_WHYS,
    tool_recipe_check,
    tool_recipe_split_fn,
    tool_recipe_store_save,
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
    if ns.candidate is not None:
        return _tool_recipe_candidates_cli(ns.candidate, ns.project)
    if ns.dismiss is not None:
        return _tool_recipe_dismiss_cli(ns.dismiss, ns.project)
    if ns.auto:
        return _tool_recipe_auto_cli(ns.project)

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
        path = tool_recipe_store_save(recipe)
    except ValueError as exc:
        print(f'⚠ Not written: {exc}', file=sys.stderr)
        return 1

    print(f'Saved: {path}')
    print('  where: the project outcome store (.clacoto/memory/) — a trusted outcome record,'
          ' one per task intent; the pattern is committed, the machine-local evidence is not')
    return 0


# ── implementation details ──

# A candidate id: 12 hex of `tool_recipe_candidates_id`; the tolerant range fits future lengths.
TOOL_RECIPE_CANDIDATE_CLI_ID = re.compile(r'[0-9a-f]{4,64}')


def _tool_recipe_candidates_cli(cid: str, project: str | None) -> int:
    """`--candidate <id>`: save the cached report candidate; one JSON line, the report refresh after.

    Search: save recipe candidate by id, one click save from report, candidate recipe save json

    Returns:
        int: 0 — saved; 1 — not savable (no such candidate, a dead cache, unresolvable refs,
        the search already finds the chain, a duplicate id) — the JSON line carries the reason.
    """
    if not TOOL_RECIPE_CANDIDATE_CLI_ID.fullmatch(str(cid or '').strip().lower()):
        _tool_recipe_json({'ok': False, 'message': f'not a candidate id: {cid!r}'})
        return 2
    row = _tool_recipe_candidates_row(cid)
    if row.get('error'):
        code, out = 1, {'ok': False, 'message': f'{row["error"]} — refresh with cct stats --refresh'}
    else:
        code, out = _tool_recipe_candidates_store(row, project or '')  # refreshes on success
    _tool_recipe_json(out)
    return code


def _tool_recipe_dismiss_cli(cid: str, project: str | None) -> int:
    """`--dismiss <id>`: record the candidate as not needed; the report and `--auto` skip it."""
    cid = str(cid or '').strip().lower()
    if not TOOL_RECIPE_CANDIDATE_CLI_ID.fullmatch(cid):
        _tool_recipe_json({'ok': False, 'message': f'not a candidate id: {cid!r}'})
        return 2
    row = _tool_recipe_candidates_row(cid)
    if row.get('error'):
        _tool_recipe_json({'ok': False, 'message': f'{row["error"]} — refresh with cct stats --refresh'})
        return 1
    path = tool_recipe_candidates_dismiss(
        cid, key=row.get('key', ''), task=row.get('task', ''),
        project=row.get('project') or _tool_recipe_project_label(project or ''),
        now=time.time(), root=row.get('root') or project or '')
    if not path:
        _tool_recipe_json({'ok': False, 'message': 'no .clacoto/ project to record the forget mark in'})
        return 1
    _tool_recipe_json({'ok': True, 'message': 'dismissed', 'path': str(path)})
    _tool_recipe_refresh()
    return 0


def _tool_recipe_auto_cli(project: str | None) -> int:
    """`--auto`: save every mature candidate; prints what it saved, then one JSON summary line."""
    scan = tool_recipe_candidates_scan()
    if scan.get('error'):
        _tool_recipe_json({'ok': False,
                           'message': f'the cached report is unusable: {scan["error"]}'
                                      ' — refresh it with cct stats --refresh'})
        return 1
    saved, skipped = [], []
    for row in tool_recipe_candidates_auto(scan):
        code, out = _tool_recipe_candidates_store(row, project or '', spawn=False)
        print(f'{"saved" if code == 0 else "skipped"} candidate {row["id"]}: '
              f'{(str(out.get("message") or "") + " " + str(out.get("path") or "")).rstrip()}')
        (saved if code == 0 else skipped).append(row['id'])
    if saved:
        _tool_recipe_refresh()
    _tool_recipe_json({'ok': True,
                       'message': f'saved {len(saved)}, skipped {len(skipped)}'
                       if (saved or skipped) else 'nothing to save — no candidate matured',
                       'saved': saved, 'skipped': skipped})
    return 0


def _tool_recipe_candidates_store(row: dict, project: str, spawn: bool = True) -> tuple:
    """Build the recipe of one candidate row and save it through the ordinary manual path.

    The recipe is the candidate itself: id `cand-<candidate id>` (greppable, one per chain),
    the task phrase of the cache, the steps resolved NOW (the cache may be older than the
    code), why `order` with the execution evidence as its text. The write lands in the
    chain's project: the process steps into it first, so the auto-roots and the outcome store
    are exactly the ones a manual save in that project would use. The store's one writer seam
    (`_tool_recipe_write_record`) turns the recipe into a trusted outcome record (2+ Do steps)
    and writes it ONLY through `outcome_store` into `.clacoto/memory/<intent>.json`.

    Returns:
        tuple: `(exit code, the JSON result dict)` — `spawn` False lets `--auto` refresh once.
    """
    tools = list(row.get('tools') or [])
    cid = str(row.get('id') or '')
    if not tools or not cid:
        return 1, {'ok': False, 'message': 'the cached candidate row is empty'}
    root = str(project or row.get('root') or '')
    if root and not os.path.isdir(root):
        return 1, {'ok': False, 'message': f'the chain project is gone: {root}'}
    refs, resolved = tool_recipe_candidates_resolve_refs(tools, root)
    if not resolved:
        return 1, {'ok': False, 'message': 'a step ref does not resolve to a real file:function —'
                                           ' save it by hand ("how to save by hand" in the report)'}
    recipe = {
        'id': f'cand-{cid}',
        'task': str(row.get('task') or '') or tool_recipe_candidates_task(tools),
        'phrases': [],
        'steps': [{'text': _tool_recipe_step_label(ref), 'fn': ref} for ref in refs],
        'why': 'order',
        'why_text': tool_recipe_candidates_why_text(row.get('count') or 0,
                                                   str(row.get('project') or '')),
        'added': date.today().isoformat(),
    }
    problems = tool_recipe_check(recipe)
    if problems:
        return 1, {'ok': False, 'message': '; '.join(problems)}
    home = os.getcwd()
    try:
        if root:
            os.chdir(root)
            # The project root is cached per process for the run's cwd; stepping into the
            # chain's project changes the run's context, and the cache contract says: on a
            # cwd change the cache is dropped. Without this, an `--auto` run that saves chains
            # of two projects writes the second chain into the first project's outcome store.
            tool_recipe_store._ROOT_CACHE = None
        # Auto-roots from the chain project's own cwd — exactly what a manual save run there
        # would use: the refs are relative to the project's tool dirs, not to the project root.
        roots = _tool_recipe_roots([])
        recipe, dead_steps, _fixed = _tool_recipe_verify_steps(recipe, roots)
        if dead_steps:
            return 1, {'ok': False, 'message': '; '.join(dead_steps)}
        if _tool_recipe_search_finds(recipe['task'], recipe['steps'], roots):
            return 1, {'ok': False,
                       'message': 'the search already finds this chain — no recipe needed'}
        try:
            path = tool_recipe_store_save(recipe)
        except ValueError as exc:
            return 1, {'ok': False, 'message': f'not written: {exc}'}
    finally:
        os.chdir(home)
        tool_recipe_store._ROOT_CACHE = None    # back home — the cache again knows nothing
    if spawn:
        _tool_recipe_refresh()
    return 0, {'ok': True, 'message': 'saved', 'path': str(path)}


def _tool_recipe_candidates_row(cid: str) -> dict:
    """The candidate row by id from the cached report; `{'error': …}` when the cache cannot answer.

    A row found without the id meta (an older cache) still works: the id is recomputed from
    the steps, so a stale cache maps — unless the id lands on another chain, which the
    recomputed id would not be; then the cache simply answers "not in it".
    """
    cid = str(cid or '').strip().lower()
    if not TOOL_RECIPE_CANDIDATE_CLI_ID.fullmatch(cid):
        return {'error': f'not a candidate id: {cid!r}'}
    found = tool_recipe_candidates_from_cache(cid)
    if found is None:
        return {'error': f'candidate {cid} is not in the cached report'}
    return found


def _tool_recipe_project_label(path: str) -> str:
    """The project label of a path for the dismissed store: the folder basename."""
    return os.path.basename(str(path or '').rstrip(os.sep))


def _tool_recipe_step_label(ref: str) -> str:
    """The step text of a resolved ref: the function name, readable."""
    return str(ref.rpartition(':')[2] or ref).replace('_', ' ').strip()


def _tool_recipe_json(out: dict) -> None:
    """The one JSON line the session server parses off stdout — last line, single object."""
    print(json.dumps(out, ensure_ascii=False))


def _tool_recipe_refresh() -> None:
    """Kick the detached report refresh so the acted-on candidate leaves the list at once.

    The courtesy refresh obeys the same spawn guards as the prompt tick
    (`clacoto_stats_cache_spawn_allowed`): under pytest or a probe run it does not fork — a test
    must not leave a detached refresher child behind (it outlives the run, keeps the scope alive
    and stays charged to the suite's memory cgroup).
    """
    try:
        from clacoto.clacoto.clacoto_stats_cache import (  # noqa: PLC0415
            clacoto_stats_cache_spawn, clacoto_stats_cache_spawn_allowed)
        if clacoto_stats_cache_spawn_allowed():
            clacoto_stats_cache_spawn()
    except Exception:  # noqa: BLE001 — the refresh is courtesy; the save itself already happened
        pass


def _tool_recipe_parse(argv) -> argparse.Namespace | None:
    """Parse the CLI arguments; unfit arguments — `None` (exit code 2).

    An empty task or an empty steps list is not a recipe: the reason is printed, `None` is
    returned, and the caller exits with code 2.
    """
    ap = argparse.ArgumentParser(
        description='Save a recipe: a task in words and a chain of functions that covers it,'
                    ' or a report candidate by its id.')
    ap.add_argument('--candidate', default=None, metavar='ID',
                    help='save the report candidate with this id, built from the cached report;'
                         ' prints one JSON line')
    ap.add_argument('--dismiss', default=None, metavar='ID',
                    help='record the candidate with this id as not needed; the report hides it')
    ap.add_argument('--auto', action='store_true',
                    help=f'save every candidate executed {TOOL_RECIPE_CANDIDATE_AUTO_MIN}+'
                         ' times that resolves and is not dismissed; prints what it saved')
    ap.add_argument('--project', default=None, metavar='DIR',
                    help='the chain project for --candidate/--auto (whose outcome store is written);'
                         ' defaults to the project the candidate was executed in')
    ap.add_argument('--task', help='the task in human words')
    ap.add_argument('--phrase', action='append', default=[], metavar='TEXT',
                    help='another wording of the same task; repeatable, optional')
    ap.add_argument('--step', action='append', default=[], metavar='TEXT=path.py:fn',
                    help='a chain step: the step text and the function reference joined by `=`; repeatable')
    ap.add_argument('--why', choices=sorted(TOOL_RECIPE_WHYS), metavar='CATEGORY',
                    help='storage reason: hidden_step, context_choice, order or split')
    ap.add_argument('--why-text', metavar='TEXT',
                    help='the reason in words: what the recipe adds beyond a search hit')
    ap.add_argument('--note', default=None, help='an optional note to the recipe')
    ap.add_argument('--id', default=None, help='the recipe slug; defaults to the task')
    ap.add_argument('--root', action='append', default=[], metavar='DIR',
                    help='roots for the cross-check with the search; defaults to the auto-search like tool_find')
    ap.add_argument('--force', action='store_true',
                    help='save even if the search already finds the chain; the record gets force: true')
    ns = ap.parse_args(argv)

    if ns.candidate is not None or ns.dismiss is not None or ns.auto:
        # A candidate mode builds the recipe from the cached report itself: the manual
        # authoring arguments do not belong next to it.
        if ns.task or ns.step or ns.why or ns.why_text:
            print('⚠ --candidate/--dismiss/--auto build the recipe from the cached report;'
                  ' --task/--step/--why do not go with them', file=sys.stderr)
            return None
        ns.steps = []
        return ns

    missing = [name for name, given in (('--task', ns.task), ('--step', ns.step),
                                        ('--why', ns.why), ('--why-text', ns.why_text))
               if not given]
    if missing:
        print(f'⚠ {", ".join(missing)} required for a manual save'
              ' (or address a report candidate by --candidate/--dismiss/--auto)', file=sys.stderr)
        return None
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