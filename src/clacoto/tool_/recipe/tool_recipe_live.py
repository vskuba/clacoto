"""
Recipe liveness: every step function still exists; a dead step is marked, not hidden.

A recipe is a saved answer to the question "what covers such a task"; the answer goes stale:
a function was renamed, a module moved. A dead step cannot be silently dropped — the person
who saved the recipe must see what exactly fell away. Recipes live in the project's `.recipe/`
folder, and the functions live across all search roots, so every step is checked against the
roots the same way `tool_find` searches them: the `where` file is in place under one of the
roots and it declares a function with that name — the step is alive; the file is in place but
does not parse — we trust the file's existence (a syntax error must not sink the liveness of
all steps); the file is nowhere — the step is dead.

A recipe with one dead step stays in the output (the other steps are still right), but the step
prints with a mark; a recipe where all steps are dead is still shown — the "show or not" decision
is made by the reader from the mark, not silently swallowed by the search.

The price of the check — one AST parse of the file per shown recipe, the parse is cached per
process: the full catalog of the root is not built — liveness is shown as an addition on top of
the search, not an index, and must not cost a walk over all modules of the root.

     live = tool_recipe_live(recipe, roots=search_roots)   # steps with a dead field on each step

Search: recipe liveness check; mark dead steps; step function still exists; recipe step alive.
"""
import ast
import sys
from pathlib import Path

# The file is also launched by path (`python3 clacoto/tool_/recipe/tool_recipe_live.py`):
# then the file's own folder is first on the path, and `import tool_` finds the sibling
# module instead of the package.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — lays out hooks/, scripts/ and src/ on the path

from clacoto.tool_.recipe.tool_recipe_store import tool_recipe_split_fn


def tool_recipe_live(recipe: dict, roots=None) -> dict:
    """The recipe with a liveness mark: every step gets `dead` — whether its function exists.

    Search: recipe with a liveness mark per step, are the recipe steps still alive, mark dead steps of a recipe

    Args:
        recipe: the recipe from the store (`tool_recipe_load`).
        roots: the search roots where the step file is looked for; empty — the auto-roots and
            the shared layer, the same ones `tool_find` sees without `--root`.

    Returns:
        dict: a copy of the recipe with `{text, fn, dead}` steps; the original recipe is unchanged.
    """
    bases = [Path(root) for root in roots] if roots else \
        [base['base'] for base in _tool_recipe_default_roots()]
    steps = []
    for step in recipe.get('steps', []):
        fn = tool_recipe_split_fn(step.get('fn', '')) if isinstance(step, dict) else None
        alive = fn is not None and any(_tool_recipe_alive(root, fn[0], fn[1]) for root in bases)
        steps.append({**step, 'dead': not alive})
    return {**recipe, 'steps': steps}


def tool_recipe_dead_steps(recipe: dict) -> list[str]:
    """The dead step references of the recipe (`path.py:name`); an empty list — the recipe is intact.

    Search: dead step references of a recipe, which recipe steps point at missing functions, broken steps of a recipe

    A help for printing and tests: one line about the fallen-away steps is shorter than an
    `steps` walk for every reader of the block.
    """
    return [step['fn'] for step in recipe.get('steps', []) if step.get('dead')]


# ── implementation details ──

# The names declared in the file (def/class/async def) are cached per process: the recipe is
# checked against all its steps in a row, and one file can be called by several steps.
# `None` — the file did not parse: liveness is then measured by the file's existence.
_LIVE_FILE_NAMES: dict[str, set[str] | None] = {}


def _tool_recipe_default_roots() -> list[dict]:
    """The default search roots — the same `_roots` that `tool_find` has without `--root`."""
    from clacoto.tool_.tool_find import _roots
    return _roots()[0]


def _tool_recipe_alive(root: Path, where: str, name: str) -> bool:
    """Is the step function alive under the root: the file is in place and the name is declared in it (parse — cached).

    The file is not there — the function is certainly not under this root, but it may lie under
    another one. The file is there but does not parse (syntax error, not python) — we count the
    step alive by the file's existence: a broken file must not sink the liveness of all recipes at once.
    """
    path = root / where
    if not path.is_file():
        return False

    key = str(path.resolve())
    if key not in _LIVE_FILE_NAMES:
        _LIVE_FILE_NAMES[key] = _tool_recipe_file_names(path)
    names = _LIVE_FILE_NAMES[key]
    if names is None:  # the file did not parse — the only measure is the file's existence
        return True
    return name in names


def _tool_recipe_file_names(path: Path) -> set[str] | None:
    """The names declared in the file: `def`, `async def` and `class`; `None` — the file does not parse."""
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError, OSError, ValueError):
        return None
    return {node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
