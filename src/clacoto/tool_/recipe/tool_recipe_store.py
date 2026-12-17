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

Stored format — a saved recipe IS a trusted OUTCOME record (`docs/outcome_pattern.md`,
`docs/search_memory.md`): the pattern `Outcome / Kind / Do / Look / Avoid / Guard` plus the query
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
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_store.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path

TOOL_RECIPE_DIR_ENV = 'TOOL_RECIPE_DIR'      # override: the absolute path of the recipes folder itself
TOOL_RECIPE_FOLDER = '.recipe'               # the old recipes folder — migrate-read only, never written
TOOL_RECIPE_FILE_EXT = '.jsonl'              # extension of the legacy recipe area file
# A recipe id is a slug: letters (Cyrillic included), digits, `-` and `_`.
TOOL_RECIPE_ID_RE = re.compile(r'^[\w][\w-]*$', re.UNICODE)
# A step reference has the same `where:name` shape as `tool_find` hits: a path from the root and a name.
TOOL_RECIPE_FN_RE = re.compile(r'^(?P<where>\S+\.py):(?P<name>[A-Za-z_]\w*)$')
TOOL_RECIPE_ADDED_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
# What the recipe adds beyond what the search finds anyway: the required storage reason.
# `hidden_step` — a step the task does not mention; `context_choice` — a pick among similar candidates;
# `order` — the step order is not obvious; `split` — the chain split is non-trivial.
TOOL_RECIPE_WHYS = frozenset(('hidden_step', 'context_choice', 'order', 'split'))

# Root resolution — one git call per process: the `.recipe/` folder does not move during
# a run, and tests clear the cache together with the cwd change. `None` — not resolved yet.
_ROOT_CACHE: Path | None = None


def tool_recipe_split_fn(fn: str) -> tuple[str, str] | None:
    """Split a step reference `path.py:name` into `(path, name)`; a bad reference is `None`.

    Search: split a step reference into path and name, parse path.py colon name, break a recipe step reference

    The path is matched up to the last `:`, so a path with a colon (rare, but it happens
    in Windows paths) does not break the split; the name is a python identifier without dots.
    """
    match = TOOL_RECIPE_FN_RE.match(str(fn))
    if match is None:
        return None
    return match['where'], match['name']


def tool_recipe_check(recipe) -> list[str]:
    """Check a recipe: a list of field violations; empty — the recipe is fit to save.

    Search: check a recipe for field violations, is the recipe fit to save, validate a recipe before writing

    Required fields are checked (`id`, `task`, `phrases`, `steps`, `why`, `why_text`) and
    the shape of the optional ones (`note`, `added`, `force`). `why` is a storage-reason
    category from `TOOL_RECIPE_WHYS`: without it the recipe is not saved — a chain the
    search finds anyway is not worth storing. Unknown keys are not an error — a recipe
    may grow fields without rewriting the readers. An empty list — it is fit.
    """
    if not isinstance(recipe, dict):
        return ['recipe is not an object but ' + type(recipe).__name__]

    problems = []
    recipe_id = recipe.get('id')
    if not isinstance(recipe_id, str) or not TOOL_RECIPE_ID_RE.match(recipe_id):
        problems.append(f'id: a slug of letters, digits, `-` and `_` is needed, not {recipe_id!r}')

    task = recipe.get('task')
    if not isinstance(task, str) or not task.strip():
        problems.append('task: a non-empty task string')

    phrases = recipe.get('phrases')
    if not isinstance(phrases, list) or any(not isinstance(p, str) or not p.strip()
                                            for p in phrases):
        problems.append('phrases: a list of non-empty phrase strings')

    steps = recipe.get('steps')
    if not isinstance(steps, list) or not steps:
        problems.append('steps: at least one step — a list of {text, fn}')
    else:
        for number, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                problems.append(f'steps[{number}]: an object, not {type(step).__name__}')
                continue
            text = step.get('text')
            if not isinstance(text, str) or not text.strip():
                problems.append(f'steps[{number}].text: a non-empty string')
            if tool_recipe_split_fn(step.get('fn', '')) is None:
                problems.append(f'steps[{number}].fn: a reference of the form path.py:name, '
                                f'not {step.get("fn")!r}')

    why = recipe.get('why')
    if why not in TOOL_RECIPE_WHYS:
        problems.append(f"why: one of {', '.join(sorted(TOOL_RECIPE_WHYS))}, not {why!r}")

    why_text = recipe.get('why_text')
    if not isinstance(why_text, str) or not why_text.strip():
        problems.append('why_text: a non-empty string — what the recipe adds beyond a search hit')

    note = recipe.get('note')
    if note is not None and not isinstance(note, str):
        problems.append('note: a string or the field missing')

    force = recipe.get('force')
    if force is not None and not isinstance(force, bool):
        problems.append(f'force: true or the field missing, not {force!r}')

    added = recipe.get('added')
    if added is not None and (not isinstance(added, str)
                              or not TOOL_RECIPE_ADDED_RE.match(added)):
        problems.append('added: a date as YYYY-MM-DD or the field missing')

    return problems


def tool_recipe_area(steps: list) -> str:
    """The recipe area — the namespace folder of the first step: `web_/web_shot.py` → `web_`.

    Search: namespace folder of the first recipe step, which area does a recipe belong to, recipe area from first step

    The area is the first folder of the path, like a namespace of `tool_find` hits. For a
    file without a folder (`tool_find.py`) the area is the file name without the
    extension. An empty steps list gives an empty string — the recipe check rejects such
    a recipe earlier.
    """
    if not steps:
        return ''
    fn = tool_recipe_split_fn(steps[0].get('fn', ''))
    if fn is None:
        return ''
    return fn[0].split('/')[0].split('.')[0]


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


def tool_recipe_store_root_of(start) -> Path:
    """The main recipe-owning root of an arbitrary directory (a worktree leads to its main root).

    Search: recipe root of a given directory, resolve a worktree to its recipe root, foreign project recipe root

    The public form of the resolver `tool_recipe_root` uses for the current directory: the stats
    report scans the `.recipe` stores of every known project root, and a session cwd may be a linked
    worktree whose recipes live in the main root. Read-only; outside git — the directory itself.
    """
    return _tool_recipe_root_of(Path(start))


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


def tool_recipe_store_dir_load(folder, owner: str = '', warn: bool = False) -> list[dict]:
    """Read recipes from an explicit `.recipe` folder, read-only — the stats report scans many roots.

    Search: read recipes from a given folder, load recipes of a foreign project root, scan recipe stores read-only

    The store itself only knows the current run's root (`tool_recipe_store_load`); the stats report
    attributes recipes across every known project root, so it reads each root's `.recipe/*.jsonl`
    through this helper. Nothing is written. A broken line or an unfit recipe is skipped (to stderr
    with `warn`); every recipe gets `_root` (the owner root) and `_area` (the file name stem). A
    missing folder yields an empty list. The parsing and the check are the same as `tool_recipe_store_load`.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []
    owner = owner or str(folder.parent)
    recipes = []
    for path in sorted(folder.glob('*' + TOOL_RECIPE_FILE_EXT)):
        for number, line in enumerate(_read_jsonl(path.read_text(encoding='utf-8')), 1):
            recipe = line if isinstance(line, dict) else None
            problems = tool_recipe_check(recipe) if recipe is not None \
                else ['line is not a JSON object']
            if problems:
                if warn:
                    print(f'⚠ Recipe skipped ({path.name}:{number}): {problems[0]}',
                          file=sys.stderr)
                continue
            recipes.append({**recipe, '_root': owner, '_area': path.stem})
    return recipes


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

def _tool_recipe_root_of(start: Path, depth: int = 0) -> Path:
    """Main root of the repository of directory `start`: superproject → common-dir → toplevel → cwd.

    The resolution order is the owner's decision: inside a submodule first
    `--show-superproject-working-tree` (and the obtained path is resolved the same way —
    it might turn out to be a worktree), then `--path-format=absolute --git-common-dir`:
    any git folder of a repository lies under `<root>/.git/` (a checkout — `.git` itself,
    a linked worktree and a submodule checkout — `.git/worktrees/…`, `.git/modules/…`),
    so the root is the ancestor of the last `.git` component in its path. No common-dir
    (old git) — `--show-toplevel`; outside git — the directory itself. `depth` is the
    submodule stack: no deeper than four submodules.
    """
    if depth >= 4:
        return start
    super_ = _tool_recipe_git(['rev-parse', '--show-superproject-working-tree'], start)
    if super_ and Path(super_).is_dir():
        return _tool_recipe_root_of(Path(super_), depth + 1)
    common = _tool_recipe_git(['rev-parse', '--path-format=absolute', '--git-common-dir'], start)
    if common:
        main = _tool_recipe_main_root(Path(common))
        if main is not None:
            return main
    top = _tool_recipe_git(['rev-parse', '--show-toplevel'], start)
    if top:
        return Path(top)
    return start


def _tool_recipe_main_root(common_dir: Path) -> Path | None:
    """The repository root from its git folder: the ancestor of the last `.git` component in the path.

    `<repo>/.git` and `<repo>/.git/worktrees/<name>` (linked worktree) and a submodule
    checkout `<super>/.git/modules/<name>` give one root — shared by all working trees of
    this repository. A git folder not lying under `.git/` (GIT_DIR by path) gives no root:
    the resolution falls back to `--show-toplevel`.
    """
    if common_dir.name == '.git':
        return common_dir.parent
    for parent in common_dir.parents:
        if parent.name == '.git':
            return parent.parent
    return None


def _tool_recipe_git(args: list[str], start: Path) -> str:
    """One git command in directory `start`: stdout as one line; an error is an empty string."""
    try:
        done = subprocess.run(['git', *args], cwd=str(start),
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def _tool_recipe_write_record(recipe: dict) -> Path:
    """The single writer seam: a checked recipe → a trusted outcome record in the outcome store.

    Search: recipe write format seam, recipe to trusted outcome write, the recipe writer through outcome store

    The format switch the owner held is now flipped: a saved recipe IS a trusted OUTCOME record
    (`docs/outcome_pattern.md`), written ONLY through `outcome_store` — no adapter of our own, no
    second store. The recipe→record translation is `outcome_store_record_from_recipe` (shared with
    the migrate-read); a recipe needs 2+ Do steps (a chain of 2+ tools). The record is linted
    (`outcome_lint`, the chain project's root and catalog) — a STOP raises and writes nothing. The
    trusted record lands in `.clacoto/memory/<intent>.json`; the legacy view rides as machine-local
    evidence (gitignored) under the store's lock so the readers present the exact fn refs and reason.
    """
    from clacoto.config_.config_root import CLACOTO_DIR  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome import outcome_intent_id, outcome_lint  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import (  # noqa: PLC0415
        OUTCOME_STORE_FOLDER, outcome_store_dirs, outcome_store_local_save, outcome_store_lock,
        outcome_store_record_from_recipe, outcome_store_trusted_one, outcome_store_trusted_save)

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
    return root / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json'


def _read_jsonl(body: str) -> list:
    """JSONL lines from the text: empty and whitespace lines are skipped, a broken JSON line is `None`."""
    parsed = []
    for line in body.splitlines():
        if not line.strip():
            continue
        try:
            parsed.append(json.loads(line))
        except json.JSONDecodeError:
            parsed.append(None)
    return parsed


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
    for recipe in tool_recipe_store_dir_load(root / TOOL_RECIPE_FOLDER, owner=str(root), warn=warn):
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
    for number, do in enumerate(data.get('do') or []):
        ref = _tool_recipe_ref_from_do(do, root)
        text = ''
        if number < len(ev_steps) and isinstance(ev_steps[number], dict) and ev_steps[number].get('fn'):
            ref = ev_steps[number]['fn']
            text = str(ev_steps[number].get('text') or '')
        name = ref.rpartition(':')[2] if ref else ''
        steps.append({'text': text or (name or do).replace('_', ' ').strip(), 'fn': ref or do})
    from clacoto.config_.config_root import CLACOTO_DIR  # noqa: PLC0415
    from clacoto.tool_.outcome.outcome_store import OUTCOME_STORE_FOLDER  # noqa: PLC0415
    view = {'id': str(evidence.get('id') or intent), 'task': task, 'phrases': list(phrases),
            'steps': steps, 'why': str(evidence.get('why') or 'order'),
            'why_text': str(evidence.get('why_text') or data.get('outcome') or ''),
            '_root': str(root), '_area': tool_recipe_area(steps) or 'memory', 'outcome': data,
            '_path': str(Path(root) / CLACOTO_DIR / OUTCOME_STORE_FOLDER / f'{intent}.json')}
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
    from clacoto.tool_.tool_catalog import tool_catalog  # noqa: PLC0415
    from clacoto.tool_.tool_find import _roots  # noqa: PLC0415
    try:
        bases = tuple(sorted(b['base'] for b in _roots()[0]))
    except Exception:  # noqa: BLE001 — an unresolvable root degrades to no map, never a crash
        bases = ()
    if bases in _VIEW_MODMAP_CACHE:
        return _VIEW_MODMAP_CACHE[bases]
    modmap: dict = {}
    for base in bases:
        for record in tool_catalog(base):
            where = str(record.get('where') or '')
            if where.endswith('.py'):
                modmap.setdefault(where[:-3].replace('/', '.'), where)
    _VIEW_MODMAP_CACHE[bases] = modmap
    return modmap
