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

Line format:

    {"id": "page-screenshot-to-telegram", "task": "…", "phrases": ["…", …],
     "steps": [{"text": "…", "fn": "web_/web_shot.py:web_shot_capture"}, …],
     "why": "hidden_step", "why_text": "…", "note": "optional", "added": "2026-12-08"}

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
import fcntl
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
TOOL_RECIPE_FOLDER = '.recipe'               # recipes folder in the project root
TOOL_RECIPE_GITIGNORE = '*\n'                # the folder ignores itself in any repository
TOOL_RECIPE_FILE_EXT = '.jsonl'              # extension of the recipe area file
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


def tool_recipe_dir() -> Path:
    """The recipes folder of the current run: `TOOL_RECIPE_DIR` or `<project root>/.recipe/`.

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


def tool_recipe_load(warn: bool = True) -> list[dict]:
    """Read the project recipes: every `*.jsonl` from the `.recipe/` folder of the current run.

    Search: read the project recipes from jsonl, load all recipes of the run, read the recipe folder

    The store does not know foreign roots: only the recipes of the own project are read.
    A broken line or an unfit recipe is not a load error: the line goes to `stderr` (with
    `warn`) and is skipped, the rest are read. Every recipe gets `_root` (the project
    root — the owner of the folder) and `_area` (the file name without the extension).
    """
    folder = tool_recipe_dir()
    if not folder.is_dir():
        return []
    owner = str(tool_recipe_root()) if not os.environ.get(TOOL_RECIPE_DIR_ENV, '').strip() \
        else str(folder)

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


def tool_recipe_store_dir_load(folder, owner: str = '', warn: bool = False) -> list[dict]:
    """Read recipes from an explicit `.recipe` folder, read-only — the stats report scans many roots.

    Search: read recipes from a given folder, load recipes of a foreign project root, scan recipe stores read-only

    The store itself only knows the current run's root (`tool_recipe_load`); the stats report
    attributes recipes across every known project root, so it reads each root's `.recipe/*.jsonl`
    through this helper. Nothing is written. A broken line or an unfit recipe is skipped (to stderr
    with `warn`); every recipe gets `_root` (the owner root) and `_area` (the file name stem). A
    missing folder yields an empty list. The parsing and the check are the same as `tool_recipe_load`.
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


def tool_recipe_save(recipe: dict) -> Path:
    """Write a recipe as a new line into `<recipes folder>/<area>.jsonl`.

    Search: write a recipe as a new jsonl line, save a recipe into its area file, append a recipe to the store

    A duplicate `id` in the same file is a `ValueError`: a project recipe is known by
    name, and two records with one name read as two different recipes and confuse the
    search. The duplicate check and the append go under an exclusive `fcntl` lock of the
    area file: several sessions append to the area at once, and the race where "both did
    not see the other's line" is gone. The folder is created together with the
    self-ignoring `.gitignore`. The file is appended to, not rewritten. Returns the path
    of the written file.
    """
    problems = tool_recipe_check(recipe)
    if problems:
        raise ValueError('recipe is unfit: ' + '; '.join(problems))

    area = tool_recipe_area(recipe['steps']) or 'recipe'
    folder = tool_recipe_dir()
    _tool_recipe_ensure_folder(folder)
    path = folder / f'{area}{TOOL_RECIPE_FILE_EXT}'

    # 'a+' — create when missing and write at the end; the area-file lock is held through
    # the check and the append until another process releases it.
    with path.open('a+', encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        body = _stream_text(stream)
        for existing in _read_jsonl(body):
            if isinstance(existing, dict) and existing.get('id') == recipe['id']:
                raise ValueError(f'id "{recipe["id"]}" already exists in {path.name} — '
                                 'pick another one or edit the existing recipe')

        # ⚠ The file is also edited by hand: without a trailing newline the new record would
        # glue to the last one, and the line would stop reading as JSON.
        lead = '\n' if body and not body.endswith('\n') else ''
        stream.seek(0, 2)  # end of file: in 'a+' the read position was not where the write would go
        stream.write(lead + json.dumps(recipe, ensure_ascii=False) + '\n')
    return path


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


def _tool_recipe_ensure_folder(folder: Path) -> None:
    """Create the recipes folder and write a `.gitignore` with `'*'` into it if missing.

    The folder ignores itself — recipes never get into the git of any repository, and the
    project `.gitignore` never needs touching. A foreign `.gitignore` inside the folder
    is not edited: if the file exists — leave it as is.
    """
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / '.gitignore'
    if not ignore.exists():
        ignore.write_text(TOOL_RECIPE_GITIGNORE, encoding='utf-8')


def _stream_text(stream) -> str:
    """The file content from the current read position to the end (the position is rewound to the start)."""
    stream.seek(0)
    return stream.read()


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
