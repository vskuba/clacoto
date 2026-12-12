"""
Живость рецептов: каждая функция шагов всё ещё существует; мёртвый шаг помечен, а не скрыт.

Рецепт — сохранённый ответ на вопрос «чем закрывают такую задачу»; ответ устаревает:
функцию переименовали, модуль переехал. Молча выбрасывать мёртвый шаг нельзя — человек,
сохранивший рецепт, должен увидеть, что именно отвалилось. Рецепты живут в `.recipe/`
проекта, а функции — по всем корням поиска, поэтому каждый шаг сверяется по корням так
же, как их ищет `tool_find`: файл `where` на месте под каким-то из корней и в нём есть
функция с таким именем — шаг жив; файл на месте, но не разбирается — верим
существованию файла (синтаксическая ошибка не должна гасить живость всех шагов); файла
нигде нет — шаг мёртв.

Рецепт с одним мёртвым шагом остаётся в выдаче (остальные шаги ещё верны), но шаг
печатается с пометкой; рецепт, где мёртвы все шаги, всё равно показывается — решение
«показывать или нет» принимает читатель по пометке, а не поиск молча проглатывает.

Цена проверки — один AST-разбор файла на каждый показанный рецепт, разбор кэшируется на
процесс: полный каталог корня не строится — живость показана надстройкой над поиском, а не
индексом, и не обязана стоить обход всех модулей корня.

     live = tool_recipe_live(recipe, roots=корни_поиска)   # steps с полем dead у каждого шага
"""
import ast
import sys
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/recipe/tool_recipe_live.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from tool_.recipe.tool_recipe_store import tool_recipe_split_fn


def tool_recipe_live(recipe: dict, roots=None) -> dict:
    """Рецепт с пометкой живости: у каждого шага проставлено `dead` — существует ли его функция.

    Args:
        recipe: рецепт из хранилища (`tool_recipe_load`).
        roots: корни поиска, где искать файл шага; пусто — авто-корни и общий слой,
            те же, что видит `tool_find` без `--root`.

    Returns:
        dict: копия рецепта с шагами `{text, fn, dead}`; исходный рецепт не меняется.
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
    """Ссылки мёртвых шагов рецепта (`path.py:name`); пустой список — рецепт цел.

    Помощь для печати и тестов: одна строка про отвалившиеся шаги короче обхода
    `steps` у каждого читателя блока.
    """
    return [step['fn'] for step in recipe.get('steps', []) if step.get('dead')]


# ── детали реализации ──

# Имена, объявленные в файле (def/class/async def), кэшируются на процесс: рецепт
# сверяется со всеми своими шагами подряд, а один файл могут звать несколько шагов.
# `None` — файл не разобрался: живость тогда меряется существованием файла.
_LIVE_FILE_NAMES: dict[str, set[str] | None] = {}


def _tool_recipe_default_roots() -> list[dict]:
    """Корни поиска по умолчанию — те же `_roots`, что у `tool_find` без `--root`."""
    from tool_.tool_find import _roots
    return _roots()[0]


def _tool_recipe_alive(root: Path, where: str, name: str) -> bool:
    """Жива ли функция шага под корнем: файл на месте и имя объявлено в нём (разбор — с кэшем).

    Файла нет — под этим корнем функции точно нет, но она может лежать под другим.
    Файл есть, но не парсится (синтаксическая ошибка, не-python) — считаем шаг живым
    по существованию файла: битый файл не должен ронять живость всех рецептов сразу.
    """
    path = root / where
    if not path.is_file():
        return False

    key = str(path.resolve())
    if key not in _LIVE_FILE_NAMES:
        _LIVE_FILE_NAMES[key] = _tool_recipe_file_names(path)
    names = _LIVE_FILE_NAMES[key]
    if names is None:  # файл не разобрался — мера есть только существование файла
        return True
    return name in names


def _tool_recipe_file_names(path: Path) -> set[str] | None:
    """Имена, объявленные в файле: `def`, `async def` и `class`; `None` — файл не парсится."""
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError, OSError, ValueError):
        return None
    return {node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
