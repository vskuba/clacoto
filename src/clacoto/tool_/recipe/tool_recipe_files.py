"""
The recipe file domain: the `.recipe/` folder law, the step reference grammar, the main git root.

Search: recipe folder location, project main git root of a directory, split a step reference, read a recipe area jsonl.
Documentation: tool_recipe

The recipe store keeps and reads recipes; the recipe *files* are what other floors also need to
know. Four laws live here, none of them needing the store or the search:

* where the personal `.recipe/` folder is — the MAIN root of the git repository of a directory
  (a linked worktree, a submodule checkout and the plain copy all lead to one root: the
  superproject first, then the ancestor of the last `.git` in `--git-common-dir`, then
  `--show-toplevel`, outside git the directory itself), with `TOOL_RECIPE_DIR` as the override;
* the step reference grammar `path.py:name` (`tool_recipe_files_split_fn`, the same shape a
  `tool_find` hit carries) and the area it names (the first step's namespace folder);
* what a stored recipe line must carry (`tool_recipe_files_check`: id, task, phrases, 1+ steps,
  the storage reason `why` + `why_text`);
* the read-only walk of one `.recipe` folder (`tool_recipe_files_dir_load`) — the migrate-read
  of the legacy files, which never writes.

The outcome store (`outcome.outcome_base`) reads the last three from here rather than from
`tool_recipe_store`, because the recipe store sits ABOVE the outcome store: a saved recipe IS a
trusted outcome record, so the recipe half imports the outcome half and not the other way round.
`tool_recipe_store` imports every name back and keeps answering under its own names.
"""
import json
import re
import subprocess
from pathlib import Path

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


def tool_recipe_files_split_fn(fn: str) -> tuple[str, str] | None:
    """Split a step reference `path.py:name` into `(path, name)`; a bad reference is `None`.

    Search: split a step reference into path and name, parse path.py colon name, break a recipe step reference

    The path is matched up to the last `:`, so a path with a colon (rare, but it happens
    in Windows paths) does not break the split; the name is a python identifier without dots.
    """
    match = TOOL_RECIPE_FN_RE.match(str(fn))
    if match is None:
        return None
    return match['where'], match['name']


def tool_recipe_files_area(steps: list) -> str:
    """The recipe area — the namespace folder of the first step: `web_/web_shot.py` → `web_`.

    Search: namespace folder of the first recipe step, which area does a recipe belong to, recipe area from first step

    The area is the first folder of the path, like a namespace of `tool_find` hits. For a
    file without a folder (`tool_find.py`) the area is the file name without the
    extension. An empty steps list gives an empty string — the recipe check rejects such
    a recipe earlier.
    """
    for step in steps:
        if not isinstance(step, dict) or step.get('agent'):
            continue
        fn = tool_recipe_files_split_fn(step.get('fn', ''))
        if fn is None:
            return ''
        return fn[0].split('/')[0].split('.')[0]
    return ''


def tool_recipe_files_check(recipe) -> list[str]:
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
            if step.get('agent') is True:
                continue
            if tool_recipe_files_split_fn(step.get('fn', '')) is None:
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


def tool_recipe_files_jsonl_read(body: str) -> list:
    """JSONL lines from the text: empty and whitespace lines are skipped, a broken JSON line is `None`.

Search: parse recipe jsonl lines, skip empty jsonl lines, break a jsonl line."""
    parsed = []
    for line in body.splitlines():
        if not line.strip():
            continue
        try:
            parsed.append(json.loads(line))
        except json.JSONDecodeError:
            parsed.append(None)
    return parsed


def tool_recipe_files_dir_load(folder, owner: str = '', warn: bool = False) -> list[dict]:
    """Read recipes from an explicit `.recipe` folder, read-only — the stats report scans many roots.

    Search: read recipes from a given folder, load recipes of a foreign project root, scan recipe stores read-only

    The store itself only knows the current run's root (`tool_recipe_store_load`); the stats report
    attributes recipes across every known project root, so it reads each root's `.recipe/*.jsonl`
    through this helper. Nothing is written. A broken line or an unfit recipe is skipped (to stderr
    with `warn`); every recipe gets `_root` (the owner root) and `_area` (the file name stem). A
    missing folder yields an empty list. The parsing and the check are the same as `tool_recipe_store_load`.
    """
    import sys

    folder = Path(folder)
    if not folder.is_dir():
        return []
    owner = owner or str(folder.parent)
    recipes = []
    for path in sorted(folder.glob('*' + TOOL_RECIPE_FILE_EXT)):
        for number, line in enumerate(tool_recipe_files_jsonl_read(path.read_text(encoding='utf-8')), 1):
            recipe = line if isinstance(line, dict) else None
            problems = tool_recipe_files_check(recipe) if recipe is not None \
                else ['line is not a JSON object']
            if problems:
                if warn:
                    print(f'⚠ Recipe skipped ({path.name}:{number}): {problems[0]}',
                          file=sys.stderr)
                continue
            recipes.append({**recipe, '_root': owner, '_area': path.stem})
    return recipes


def tool_recipe_files_dir_of(root) -> Path:
    """The legacy `.recipe/` folder of an explicit project root — the one address for it.

    Search: recipe folder of a project root, where a foreign root's recipes live, recipe dir of a root.

    `tool_recipe_store_dir` answers for the current run's root only; a scan of many roots (the
    stats report) takes each root's folder from here instead of rebuilding `<root>/.recipe`.
    """
    return Path(root) / TOOL_RECIPE_FOLDER

def tool_recipe_files_root_of(start) -> Path:
    """The main recipe-owning root of an arbitrary directory (a worktree leads to its main root).

    Search: recipe root of a given directory, resolve a worktree to its recipe root, foreign project recipe root

    The public form of the resolver `tool_recipe_root` uses for the current directory: the stats
    report scans the `.recipe` stores of every known project root, and a session cwd may be a linked
    worktree whose recipes live in the main root. Read-only; outside git — the directory itself.
    """
    return tool_recipe_files_main_root_of(Path(start))


def tool_recipe_files_main_root_of(start: Path, depth: int = 0) -> Path:
    """Main root of the repository of directory `start`: superproject → common-dir → toplevel → cwd.

Search: main git root of a directory, superproject to root, git common dir ancestor root.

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
    super_ = tool_recipe_files_git(['rev-parse', '--show-superproject-working-tree'], start)
    if super_ and Path(super_).is_dir():
        return tool_recipe_files_main_root_of(Path(super_), depth + 1)
    common = tool_recipe_files_git(['rev-parse', '--path-format=absolute', '--git-common-dir'], start)
    if common:
        main = tool_recipe_files_main_root(Path(common))
        if main is not None:
            return main
    top = tool_recipe_files_git(['rev-parse', '--show-toplevel'], start)
    if top:
        return Path(top)
    return start


def tool_recipe_files_main_root(common_dir: Path) -> Path | None:
    """The repository root from its git folder: the ancestor of the last `.git` component in the path.

Search: repository root from the git folder, worktree common dir to repo root, submodule root.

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


def tool_recipe_files_git(args: list[str], start: Path) -> str:
    """One git command in directory `start`: stdout as one line; an error is an empty string.

Search: run one git command in a directory, git stdout one line, git failure empty string."""
    try:
        done = subprocess.run(['git', *args], cwd=str(start),
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''
