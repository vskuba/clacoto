"""
Хранилище рецептов: чтение, проверка и запись `tool_/recipe/data/<область>.jsonl` под каждый корень.

Рецепт — задача человеческими словами и упорядоченная цепочка функций, которые её
закрывают. Хранится он в JSONL рядом с тем корнем, чьи функции собирает: подкаталог
`tool_/recipe/data/` у каждого корня поиска (и у общего слоя `py_modules`, и у
проектного `src/`). Один файл — одна область: имя файла — namespace-каталог первого
шага (`web_.jsonl`, `jira_.jsonl`), строка файла — один рецепт.

Формат строки:

    {"id": "скриншот-страницы-в-телеграм", "task": "…", "phrases": ["…", …],
     "steps": [{"text": "…", "fn": "web_/web_shot.py:web_shot_capture"}, …],
     "why": "hidden_step", "why_text": "…", "note": "необязательно", "added": "2026-12-08"}

Поле `why` обязательно: рецепт хранит только то, чего поиск сам не даст — скрытый шаг
(`hidden_step`), выбор контекста (`context_choice`), порядок (`order`) или нетривиальную
нарезку (`split`) плюс строка `why_text` словами. Если поиск и так находит цепочку —
рецепт не сохраняется (проверка при сохранении, обход — `--force` с `force: true`).

Правило размещения (решение Хозяина 08.12.2026): рецепт хотя бы с одной проектной
функцией лежит только под проектным корнем; в `py_modules` — только цепочки целиком
из общих функций. Корень выбирается по местоположению функций шагов при сохранении
(`tool_recipe_place`); запись не под свой корень отклоняется (`tool_recipe_place_check`).

    python -m tool_.recipe.tool_recipe_save --task '…' --step 'текст=path.py:fn'
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

# Файл запускают и путём (`python3 py_modules/tool_/recipe/tool_recipe_store.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tool_.tool_catalog import TOOL_CATALOG_ROOT

TOOL_RECIPE_DATA_DIR = 'tool_/recipe/data'   # каталог рецептов внутри корня, относительный путь
TOOL_RECIPE_FILE_EXT = '.jsonl'              # расширение файла области рецептов
# Идентификатор рецепта — слаг: буквы (в том числе кириллица), цифры, `-` и `_`.
TOOL_RECIPE_ID_RE = re.compile(r'^[\w][\w-]*$', re.UNICODE)
# Ссылка шага — в том же виде `where:name`, что и у находок `tool_find`: путь от корня и имя.
TOOL_RECIPE_FN_RE = re.compile(r'^(?P<where>\S+\.py):(?P<name>[A-Za-z_]\w*)$')
TOOL_RECIPE_ADDED_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
# Чем рецепт отличается от того, что поиск и так найдёт: обязательная причина хранения.
# `hidden_step` — шаг, о котором задача не говорит; `context_choice` — выбор из похожих кандидатов;
# `order` — порядок шагов неочевиден; `split` — нарезка цепочки нетривиальна.
TOOL_RECIPE_WHYS = frozenset(('hidden_step', 'context_choice', 'order', 'split'))


def tool_recipe_split_fn(fn: str) -> tuple[str, str] | None:
    """Разобрать ссылку шага `path.py:name` на `(путь, имя)`; не та ссылка — `None`.

    Путь ищется по последнему `:`, чтобы путь с двоеточием (редкость, но бывает в
    Windows-путях) не ломал разбор; имя — идентификатор python без точек.
    """
    match = TOOL_RECIPE_FN_RE.match(str(fn))
    if match is None:
        return None
    return match['where'], match['name']


def tool_recipe_check(recipe) -> list[str]:
    """Проверка рецепта: список нарушений полей; пусто — рецепт годен к записи.

    Проверяются обязательные поля (`id`, `task`, `phrases`, `steps`, `why`, `why_text`)
    и форма необязательных (`note`, `added`, `force`). `why` — категория причины хранения
    из `TOOL_RECIPE_WHYS`: без неё рецепт не сохраняют — цепочку, которую поиск и так
    находит, хранить не стоит. Неизвестные ключи не ошибка — рецепт может
    дорасти полями без переписывания читателей. Пустой список — годен.
    """
    if not isinstance(recipe, dict):
        return ['рецепт не объект, а ' + type(recipe).__name__]

    problems = []
    recipe_id = recipe.get('id')
    if not isinstance(recipe_id, str) or not TOOL_RECIPE_ID_RE.match(recipe_id):
        problems.append(f'id: нужен слаг из букв, цифр, `-` и `_`, а не {recipe_id!r}')

    task = recipe.get('task')
    if not isinstance(task, str) or not task.strip():
        problems.append('task: непустая строка задачи')

    phrases = recipe.get('phrases')
    if not isinstance(phrases, list) or any(not isinstance(p, str) or not p.strip()
                                            for p in phrases):
        problems.append('phrases: список непустых строк-формулировок')

    steps = recipe.get('steps')
    if not isinstance(steps, list) or not steps:
        problems.append('steps: хотя бы один шаг — список {text, fn}')
    else:
        for number, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                problems.append(f'steps[{number}]: объект, а не {type(step).__name__}')
                continue
            text = step.get('text')
            if not isinstance(text, str) or not text.strip():
                problems.append(f'steps[{number}].text: непустая строка')
            if tool_recipe_split_fn(step.get('fn', '')) is None:
                problems.append(f'steps[{number}].fn: ссылка вида path.py:name, '
                                f'а не {step.get("fn")!r}')

    why = recipe.get('why')
    if why not in TOOL_RECIPE_WHYS:
        problems.append(f"why: одно из {', '.join(sorted(TOOL_RECIPE_WHYS))}, а не {why!r}")

    why_text = recipe.get('why_text')
    if not isinstance(why_text, str) or not why_text.strip():
        problems.append('why_text: непустая строка — чем рецепт отличается от находки поиска')

    note = recipe.get('note')
    if note is not None and not isinstance(note, str):
        problems.append('note: строка или отсутствие поля')

    force = recipe.get('force')
    if force is not None and not isinstance(force, bool):
        problems.append(f'force: true или отсутствие поля, а не {force!r}')

    added = recipe.get('added')
    if added is not None and (not isinstance(added, str)
                              or not TOOL_RECIPE_ADDED_RE.match(added)):
        problems.append('added: дата в виде ГГГГ-ММ-ДД или отсутствие поля')

    return problems


def tool_recipe_area(steps: list) -> str:
    """Область рецепта — namespace-каталог первого шага: `web_/web_shot.py` → `web_`.

    Область — первый каталог пути, как namespace у находок `tool_find`. У файла без
    каталога (`tool_find.py`) область — имя файла без расширения. Пустой список шагов
    даёт пустую строку — проверка рецепта отклонит такой рецепт раньше.
    """
    if not steps:
        return ''
    fn = tool_recipe_split_fn(steps[0].get('fn', ''))
    if fn is None:
        return ''
    return fn[0].split('/')[0].split('.')[0]


def tool_recipe_load(root, warn: bool = True) -> list[dict]:
    """Прочитать все рецепты корня: каждый `*.jsonl` из `<root>/tool_/recipe/data/`.

    Битая строка или негодный рецепт — не ошибка загрузки: строка уходит в `stderr`
    (при `warn`) и пропускается, остальные читаются. У каждого рецепта проставляются
    `_root` (путь корня) и `_area` (имя файла без расширения) — читатели знают,
    откуда рецепт и под какой корень он записан.
    """
    data_dir = Path(root) / TOOL_RECIPE_DATA_DIR
    if not data_dir.is_dir():
        return []

    recipes = []
    for path in sorted(data_dir.glob('*' + TOOL_RECIPE_FILE_EXT)):
        for number, line in enumerate(_read_jsonl(path), 1):
            recipe = line if isinstance(line, dict) else None
            problems = tool_recipe_check(recipe) if recipe is not None \
                else ['строка не объект JSON']
            if problems:
                if warn:
                    print(f'⚠ Рецепт пропущен ({path.name}:{number}): {problems[0]}',
                          file=sys.stderr)
                continue
            recipe = {**recipe, '_root': str(Path(root)), '_area': path.stem}
            recipes.append(recipe)
    return recipes


def tool_recipe_load_roots(roots) -> list[dict]:
    """Рецепты всех корней одним списком: проектные вперёд, дубликаты по `id` — первый.

    Порядок `roots` — порядок ранжирования (проектные корни раньше общего слоя): при
    одинаковых `id` рецептом корня выше в списке считается запись этого корня.
    """
    seen: set[str] = set()
    recipes = []
    for root in roots:
        for recipe in tool_recipe_load(root):
            if recipe['id'] in seen:
                continue
            seen.add(recipe['id'])
            recipes.append(recipe)
    return recipes


def tool_recipe_place(steps: list, roots, shared=None) -> Path | None:
    """Правило размещения: корень, покрывающий больше всего функций шагов; ничьи — по списку.

    Покрытие шага — файл `where` существует под корнем. При равном покрытии корень,
    не являющийся общим слоем, побеждает общий слой: рецепт с проектной функцией не
    оседает в `py_modules`; из двух непохожих корней берётся первый в списке. Ни один
    корень не покрыл ни одного шага — `None`: сохранять некуда, вызывающий скажет
    почему.
    """
    shared = Path(shared).resolve() if shared else Path(TOOL_CATALOG_ROOT).resolve()
    best: Path | None = None
    best_n = 0
    for root in roots:
        root = Path(root)
        covered = sum(1 for step in steps
                      if tool_recipe_split_fn(step.get('fn', ''))
                      and (root / tool_recipe_split_fn(step['fn'])[0]).is_file())
        if covered < best_n:
            continue  # меньше покрытия — корень не проходит
        if covered > best_n or (best is not None and best_n == covered
                                and best.resolve() == shared
                                and root.resolve() != shared):
            best, best_n = root, covered  # больше покрытие — или ничья в пользу не-общего
    return best


def tool_recipe_place_check(recipe: dict, root) -> list[str]:
    """Что помешало бы записать рецепт под `root`: функции шагов, не найденные там.

    Пустой список — рецепт уместен. Для общего слоя это и есть правило размещения:
    в `py_modules` попадёт только цепочка целиком из общих функций, каждая из
    которых лежит под этим корнем. Проектный корень может принять рецепт с
    ненайденной функцией (функция ещё не написана) — список нарушений для него
    это предупреждение, а не приговор.
    """
    problems = []
    for step in recipe.get('steps', []):
        fn = tool_recipe_split_fn(step.get('fn', '')) if isinstance(step, dict) else None
        if fn is None or not (Path(root) / fn[0]).is_file():
            problems.append(step.get('fn', '?') if isinstance(step, dict) else '?')
    return problems


def tool_recipe_save(recipe: dict, root) -> Path:
    """Записать рецепт в `<root>/tool_/recipe/data/<область>.jsonl` новой строкой.

    Дубликат `id` в том же файле — `ValueError`: рецепт корень знает по имени, а
    две записи с одним именем читаются как два разных рецепта и путают поиск.
    Каталог создаётся; файл дописывается, а не переписывается — история строк
    остаётся читаемой в git-diff. Возвращает путь записанного файла.
    """
    problems = tool_recipe_check(recipe)
    if problems:
        raise ValueError('рецепт не годен: ' + '; '.join(problems))

    root = Path(root)
    area = tool_recipe_area(recipe['steps']) or 'recipe'
    path = root / TOOL_RECIPE_DATA_DIR / f'{area}{TOOL_RECIPE_FILE_EXT}'
    path.parent.mkdir(parents=True, exist_ok=True)

    for existing in _read_jsonl(path):
        if isinstance(existing, dict) and existing.get('id') == recipe['id']:
            raise ValueError(f'id «{recipe["id"]}» уже есть в {path.name} — '
                             'выберите другой или правьте существующий рецепт')

    # ⚠ Файл правят и руками: без перевода строки в конце новая запись приклеилась бы
    # к последней, и строка перестала бы читаться как JSON.
    lead = '\n' if path.exists() and path.stat().st_size and not path.read_bytes().endswith(b'\n') else ''
    with path.open('a', encoding='utf-8') as stream:
        stream.write(lead + json.dumps(recipe, ensure_ascii=False) + '\n')
    return path


# ── детали реализации ──

def _read_jsonl(path: Path) -> list:
    """Строки JSONL файла: пустые и пробельные пропущены, битая JSON-строка — `None`."""
    if not path.is_file():
        return []
    lines = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        try:
            lines.append(json.loads(line))
        except json.JSONDecodeError:
            lines.append(None)
    return lines