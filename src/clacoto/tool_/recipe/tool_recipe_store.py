"""
Recipe store: reading and writing `<project root>/.recipe/<area>.jsonl`.

A recipe is a task in human words plus an ordered chain of functions that cover it.
It lives in a personal `.recipe/` folder in the project root where the search or the
save ran: recipes are personal (every human and agent has their own task style), they
never go into git and do not live in the `clacoto` tree itself (owner decision
12.12.2026). One file — one area: the file name is the namespace folder of the first
step (`web_.jsonl`, `jira_.jsonl`), one line of the file — one recipe. When creating
`.recipe/`, the code writes a `.gitignore` with `'*'` into it — the folder ignores
itself in any repository, and the project's own `.gitignore` is never touched.

The project root is the MAIN root of the git repository of the directory where the
search or the save ran: shared by all sessions, including agent worktrees
(`<repo>/.claude/worktrees/<name>/`). A `git-common-dir` lying under `<root>/.git/`
(plain checkout, linked worktree, submodule checkout) leads to one root; inside a
submodule `--show-superproject-working-tree` is called first — for a project with a
`clacoto` submodule the root is the project root (the superproject), not the
submodule. Outside git — the current directory. The resolution is cached per process;
the override is `TOOL_RECIPE_DIR` (the absolute path of the recipes folder itself)
for tests and special cases.

Stored format — a saved recipe IS a trusted OUTCOME record (`docs/rule/pattern_outcome.md`,
`docs/guide/search_memory.md`): the pattern `Outcome / Kind / Do / Look / Avoid / Guard` plus the query
match keys, with 2+ Do steps (a recipe is a chain of 2+ tools). It lives in the project's outcome
store, `<project root>/.clacoto/memory/<intent-id>.json`, written ONLY through `outcome_store`
(`outcome_store_trusted_save`) — there is no second recipe store and no adapter of our own. The
write goes through one small seam (`_tool_recipe_write_record`): the recipe→record translation is
`outcome_store_record_from_recipe` (shared with the migrate-read), the lint is `outcome_lint`, the
write is the store's own. The recipe's legacy view (`{id, task, phrases, steps, why, why_text}`) rides
as machine-local evidence in `.clacoto/memory/local/` (gitignored) so the readers present it exactly.

Reading — the search / report / liveness readers speak the legacy view; the loaders present it
sourced from the outcome store: the trusted records (reconstructed to the legacy view through the
catalog, enriched by the local evidence) plus the migrate-read of the old `.recipe/*.jsonl`
(`outcome_store_migrate`) — the old files are read, never rewritten. `tool_recipe_store_dir_load`
stays the raw read-only `.recipe/` loader the migrate-read itself uses.

The `why` field is required: a recipe stores only what the search cannot give by
itself — a hidden step (`hidden_step`), a context pick (`context_choice`), an order
(`order`) or a non-trivial split (`split`) plus a `why_text` line in words. If the
search finds the chain anyway, the recipe is not saved (checked at save time;
override — `--force` with `force: true`).

There are no placement rules: a project recipe lives in its own project's `.recipe/`
whatever functions it is made of. Step-function liveness at show time is checked by
the search roots (`tool_recipe_live`). Writes go under an exclusive `fcntl` file lock
of the area file: several sessions append to one file at once, and a duplicate `id`
is impossible.

     python3 -m tool_.recipe.tool_recipe_save --task '…' --step 'text=path.py:fn'

Search: recipe storage; save a tool chain; recipes folder; project recipes jsonl.
Documentation: tool_recipe
"""
# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_store.py`):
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

import os
import os
import sys
from pathlib import Path

# The file domain moved down to `tool_recipe_files` (the outcome store needs it and must not
# import this module back); every name is re-bound here so `tool_recipe_store.<name>` keeps
# answering for the readers, the stats report and the tests.
from clacoto.tool_.recipe.tool_recipe_files import (
    TOOL_RECIPE_ADDED_RE, TOOL_RECIPE_DIR_ENV, TOOL_RECIPE_FILE_EXT, TOOL_RECIPE_FOLDER,
    TOOL_RECIPE_ID_RE, TOOL_RECIPE_WHYS,
    tool_recipe_files_area as tool_recipe_area,
    tool_recipe_files_check as tool_recipe_check,
    tool_recipe_files_dir_load as tool_recipe_store_dir_load,
    tool_recipe_files_dir_of as tool_recipe_store_dir_of,
    tool_recipe_files_main_root_of as _tool_recipe_root_of,
    tool_recipe_files_root_of as tool_recipe_store_root_of,
    tool_recipe_files_split_fn as tool_recipe_split_fn)

# Root resolution — one git call per process: the `.recipe/` folder does not move during
# a run, and tests clear the cache together with the cwd change. `None` — not resolved yet.
_ROOT_CACHE: Path | None = None


def tool_recipe_root() -> Path:
    """The project root whose `.recipe/` folder holds the recipes of the current run.

    Search: project root holding the recipe folder, where the recipes of this run live, recipe root of the project

    This is the MAIN root of the repository of the current directory: a linked worktree
    (agent `<repo>/.claude/worktrees/<name>/` and others) and a submodule checkout share
    their `git-common-dir` with it, and all of them lead to one root — sessions see the
    same recipes. Inside a submodule the root comes from the superproject: a project with
    a `clacoto` submodule is the project, not `clacoto`. Outside git — the current
    directory. The resolution is cached per process; the override is `TOOL_RECIPE_DIR`.
    """
    global _ROOT_CACHE
    if _ROOT_CACHE is None:
        _ROOT_CACHE = _tool_recipe_root_of(Path.cwd())
    return _ROOT_CACHE


def tool_recipe_store_dir() -> Path:
    """The legacy recipes folder of the current run: `TOOL_RECIPE_DIR` or `<project root>/.recipe/`.

    Search: recipes folder of the current run, where recipe jsonl files are stored, recipe directory path

    The environment override is the absolute path of the folder itself (not of the root):
    tests and special cases point at it directly and do not depend on which git they
    happen to be in.
    """
    override = os.environ.get(TOOL_RECIPE_DIR_ENV, '').strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()
    return tool_recipe_root() / TOOL_RECIPE_FOLDER


def tool_recipe_store_load(warn: bool = True) -> list[dict]:
    """Read the project's saved recipes as the legacy view the search / report / liveness speak.

    Search: read the project recipes from the outcome store, load all recipes of the run, read saved recipes

    The source is the project's outcome store: the trusted records of `.clacoto/memory/`
    (reconstructed to the legacy view, enriched by the local recipe evidence) plus the migrate-read
    of the old `.recipe/*.jsonl` — the old files are read, never rewritten. Every recipe gets `_root`
    (the project root) and `_area` (the first step's namespace). The `TOOL_RECIPE_DIR` override reads
    that legacy folder directly (tests and special cases); a broken line is skipped with `warn`.
    """
    if os.environ.get(TOOL_RECIPE_DIR_ENV, '').strip():
        folder = tool_recipe_store_dir()
        return tool_recipe_store_dir_load(folder, owner=str(folder), warn=warn)
    return _tool_recipe_saved_view(tool_recipe_root(), warn=warn)


def tool_recipe_store_saved(root) -> list[dict]:
    """The saved recipes of an explicit project root as the legacy view — the report scans many roots.

    Search: saved recipes of a project root, read the outcome store of a foreign root, recipe store scan

    The trusted records of the root's outcome store plus the migrate-read of its old `.recipe/`,
    presented as the legacy view (`_root`/`_area` filled). Read-only; a root with no `.clacoto/`
    still yields its migrate-read recipes. Nothing is written.
    """
    return _tool_recipe_saved_view(Path(root), warn=False)


def tool_recipe_store_save(recipe: dict) -> Path:
    """Save a recipe as a TRUSTED outcome record in the project's outcome store.

    Search: save a recipe as a trusted outcome, write a recipe to the memory store, save a recipe chain

    A recipe is a chain of 2+ tool steps: it becomes a trusted OUTCOME record (2+ Do steps) written
    ONLY through `outcome_store` into `<project root>/.clacoto/memory/<intent-id>.json`. The intent
    id is the stable hash of the task (`outcome_intent_id`); a task already trusted is a `ValueError`
    (one recipe per intent). The record is linted first (`outcome_lint`) — a STOP writes nothing.
    The recipe's legacy view rides as machine-local evidence so the readers present it exactly.
    Returns the path of the written trusted record. No `.clacoto/` project — a `ValueError`.
    """
    problems = tool_recipe_check(recipe)
    if problems:
        raise ValueError('recipe is unfit: ' + '; '.join(problems))
    return _tool_recipe_write_record(recipe)


# Deprecated aliases of the renamed store functions (the file-prefix rule): the old names
# keep working for consumers that import them from here; new code uses the tool_recipe_store_* names.
tool_recipe_load = tool_recipe_store_load
tool_recipe_save = tool_recipe_store_save
tool_recipe_dir = tool_recipe_store_dir


# ── implementation details ──

def _tool_recipe_write_record(recipe: dict) -> Path:
    """The single writer seam: a checked recipe → a trusted outcome record in the outcome store.

    Search: recipe write format seam, recipe to trusted outcome write, the recipe writer through outcome store

    The format switch the owner held is now flipped: a saved recipe IS a trusted OUTCOME record
    (`docs/rule/pattern_outcome.md`), written ONLY through `outcome_store` — no adapter of our own, no
    second store. The recipe→record translation is `outcome_store_record_from_recipe` (shared with
    the migrate-read); a recipe needs 2+ Do steps (a chain of 2+ tools). The record is linted
    (`outcome_lint`, the chain project's root and catalog) — a STOP raises and writes nothing. The
    trusted record lands in `.clacoto/memory/<intent>.json`; the legacy view rides as machine-local
    evidence (gitignored) under the store's lock so the readers present the exact fn refs and reason.
    """
    from clacoto.tool_.outcome.outcome import outcome_intent_id, outcome_lint  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import (  # noqa: PLC0415
        outcome_store_dirs, outcome_store_local_save, outcome_store_lock,
        outcome_store_record_from_recipe, outcome_store_trusted_one,
        outcome_store_trusted_path, outcome_store_trusted_save)

    record = outcome_store_record_from_recipe(recipe)
    if record is None or len(record.do) < 2:
        raise ValueError('a recipe is a chain of 2+ tool steps — the outcome record needs 2+ Do steps')
    dirs = outcome_store_dirs()
    if dirs is None:
        raise ValueError('no .clacoto/ project here — the outcome memory is per project')
    root = dirs[0]
    intent = outcome_intent_id(str(recipe.get('task') or ''))
    if outcome_store_trusted_one(root, intent) is not None:
        raise ValueError(f'a recipe for this task already exists (intent {intent}) — '
                         'edit the trusted record or pick another task')
    stops = [f for f in outcome_lint(record, root=root) if f.get('level') == 'stop']
    if stops:
        raise ValueError('recipe outcome is unfit: ' + '; '.join(f['what'] for f in stops))
    if not outcome_store_trusted_save(root, intent, record):
        raise ValueError('the trusted record could not be written (the store is failure-soft)')
    try:
        with outcome_store_lock(root, intent):
            outcome_store_local_save(root, intent, {'recipe': recipe, 'source': 'recipe',
                                                    'intent': intent,
                                                    'query': str(recipe.get('task') or '')})
    except OSError:
        pass    # the trusted record is written; the local evidence is courtesy for the readers
    try:
        from clacoto.clacoto.clacoto_journal import clacoto_journal_append  # noqa: PLC0415
        clacoto_journal_append('recipe.saved',
                               {'intent': intent, 'task': str(recipe.get('task') or ''),
                                'why': str(recipe.get('why') or ''),
                                'steps': len(record.do)},
                               project=str(root.name or ''), cwd=str(root))
    except Exception:                                  # noqa: BLE001 — the save stands without its day mark
        pass
    return outcome_store_trusted_path(root, intent)


def _tool_recipe_saved_view(root, warn: bool = False) -> list[dict]:
    """The saved recipes of a root as the legacy view: trusted outcome records + migrate-read of `.recipe/`.

    A trusted record is reconstructed to the legacy view through the catalog (the Do `cct module name`
    line back to a `path.py:name` ref), enriched by the machine-local recipe evidence when present
    (the exact fn refs, id and storage reason the writer rode along). The migrate-read of the old
    `.recipe/` supplies the legacy recipes still living there — read, never rewritten. One intent —
    one recipe; a trusted record supersedes the migrate-read of the same task.
    """
    from clacoto.tool_.outcome.outcome import outcome_intent_id  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import (  # noqa: PLC0415
        outcome_store_local_load, outcome_store_trusted_load)
    root = Path(root)
    trusted = outcome_store_trusted_load(root)
    out = []
    # the migrate-read keeps every distinct legacy recipe (by id); a trusted record of the same
    # task intent supersedes the legacy one — one intent, one saved recipe
    for recipe in tool_recipe_store_dir_load(tool_recipe_store_dir_of(root), owner=str(root), warn=warn):
        if outcome_intent_id(str(recipe.get('task') or '')) not in trusted:
            out.append(recipe)
    for intent, data in trusted.items():
        evidence = (outcome_store_local_load(root, intent) or {}).get('recipe')
        out.append(_tool_recipe_view_from_outcome(data, intent, root, evidence))
    return out


def _tool_recipe_view_from_outcome(data: dict, intent: str, root, evidence=None) -> dict:
    """One trusted outcome record as the legacy recipe view the search / report / liveness speak.

    The task is the first query key (the wording that led to the intent), the phrases the rest; the
    steps reconstruct from the Do lines through the catalog. The local recipe evidence (when the
    writer rode it along) supplies the exact id, fn refs and storage reason; without it the view is
    the honest reconstruction (id = the intent, why = order). `_root`/`_area` are filled.
    """
    evidence = evidence if isinstance(evidence, dict) else {}
    queries = list(data.get('queries') or [])
    task = str(evidence.get('task') or (queries[0] if queries else data.get('outcome') or ''))
    phrases = evidence.get('phrases') if isinstance(evidence.get('phrases'), list) else queries[1:]
    ev_steps = evidence.get('steps') if isinstance(evidence.get('steps'), list) else []
    steps = []
    if any(isinstance(one, dict) and one.get('agent') for one in ev_steps):
        for one in ev_steps:
            if not isinstance(one, dict):
                continue
            if one.get('agent'):
                steps.append({'text': str(one.get('text') or ''), 'agent': True})
            else:
                steps.append({'text': str(one.get('text') or ''), 'fn': str(one.get('fn') or '')})
    else:
        for number, do in enumerate(data.get('do') or []):
            ref = _tool_recipe_ref_from_do(do, root)
            text = ''
            if number < len(ev_steps) and isinstance(ev_steps[number], dict) and ev_steps[number].get('fn'):
                ref = ev_steps[number]['fn']
                text = str(ev_steps[number].get('text') or '')
            name = ref.rpartition(':')[2] if ref else ''
            steps.append({'text': text or (name or do).replace('_', ' ').strip(), 'fn': ref or do})
    from clacoto.tool_.outcome.outcome_store import outcome_store_trusted_path  # noqa: PLC0415
    view = {'id': str(evidence.get('id') or intent), 'task': task, 'phrases': list(phrases),
            'steps': steps, 'why': str(evidence.get('why') or 'order'),
            'why_text': str(evidence.get('why_text') or data.get('outcome') or ''),
            '_root': str(root), '_area': tool_recipe_area(steps) or 'memory', 'outcome': data,
            '_path': str(outcome_store_trusted_path(root, intent))}
    if evidence.get('added'):
        view['added'] = str(evidence['added'])
    return view


def _tool_recipe_ref_from_do(do: str, root) -> str:
    """A Do command line `cct module name` back to a `path.py:name` ref through the catalog; '' if unknown.

    The migrate-read and the writer name a step `cct <module> <function>`; the catalog of the search
    roots maps the module back to its file. The function name is the Do line's third token (a recipe
    step names the function itself). A module the catalog does not know — '' (the Do line rides as the
    step ref, the liveness marks it dead).
    """
    from clacoto.tool_.outcome.outcome import OUTCOME_DO_MODULE  # noqa: PLC0415
    match = OUTCOME_DO_MODULE.search(str(do or ''))
    if not match:
        return ''
    tokens = str(do).split()
    name = tokens[2] if len(tokens) > 2 else ''
    if not name:
        return ''
    module = match.group(1)
    modmap = _tool_recipe_view_modmap()
    where = modmap.get(module) or modmap.get(module.removeprefix('clacoto.'))
    return f'{where}:{name}' if where else ''


_VIEW_MODMAP_CACHE: dict = {}


def _tool_recipe_view_modmap() -> dict:
    """The module→file map of the search roots' catalogs (cached per base set): `pkg.module` → `path.py`."""
    from clacoto.tool_.tool_find_roots import tool_find_roots_scan  # noqa: PLC0415
    from clacoto.tool_.tool_find_roots import tool_find_roots as _roots  # noqa: PLC0415
    try:
        bases = tuple(sorted(b['base'] for b in _roots()[0]))
    except Exception:  # noqa: BLE001 — an unresolvable root degrades to no map, never a crash
        bases = ()
    if bases in _VIEW_MODMAP_CACHE:
        return _VIEW_MODMAP_CACHE[bases]
    modmap: dict = {}
    for base in bases:
        # the roots' scan memo, not a fresh `tool_catalog`: the same `where` fields, without
        # re-loading (or re-walking) a tree the search has already inventoried in this command
        for record in tool_find_roots_scan(Path(base)):
            where = str(record.get('where') or '')
            if where.endswith('.py'):
                modmap.setdefault(where[:-3].replace('/', '.'), where)
    _VIEW_MODMAP_CACHE[bases] = modmap
    return modmap
