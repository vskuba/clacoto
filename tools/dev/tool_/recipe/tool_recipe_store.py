"""
Хранилище рецептов: чтение и запись `<корень проекта>/.recipe/<область>.jsonl`.

Рецепт — задача человеческими словами и упорядоченная цепочка функций, которые её
закрывают. Хранится он в личной папке `.recipe/` в корню проекта, где идёт поиск или
сохранение: рецепты — личные (у каждого человека и агента свой стиль задач), в git не
попадают и в дерево самого `clacoto` не живут (решение Хозяина 12.12.2026). Один
файл — одна область: имя файла — namespace-каталог первого шага (`web_.jsonl`,
`jira_.jsonl`), строка файла — один рецепт. Создавая `.recipe/`, код пишет в неё
`.gitignore` с `'*'` — папка игнорирует сама себя в любом репозитории, чужой
`.gitignore` проекта не правится никогда.

Корень проекта — MAIN корень git-репозитория той директории, где запущен поиск или
сохранение: общие для всех сессий, включая агентские worktree-и
(`<repo>/.claude/worktrees/<имя>/`). `git-common-dir`, лежащий под `<корень>/.git/`
(обычный checkout, linked worktree, checkout сабмодаля), ведёт к одному корню; внутри
сабмодаля сначала зовётся `--show-superproject-working-tree` — для проекта с
`clacoto` сабмодолем корень проектовый (суперпроект), не сабмодоль. Вне git —
текущий каталог. Разбор кэшируется на процесс; обход — `TOOL_RECIPE_DIR` (абсолютный
путь самой папки рецептов) для тестов и особых случаев.

Формат строки:

    {"id": "скриншот-страницы-в-телеграм", "task": "…", "phrases": ["…", …],
     "steps": [{"text": "…", "fn": "web_/web_shot.py:web_shot_capture"}, …],
     "why": "hidden_step", "why_text": "…", "note": "необязательно", "added": "2026-12-08"}

Поле `why` обязательно: рецепт хранит только то, чего поиск сам не даст — скрытый шаг
(`hidden_step`), выбор контекста (`context_choice`), порядок (`order`) или нетривиальную
нарезку (`split`) плюс строка `why_text` словами. Если поиск и так находит цепочку —
рецепт не сохраняется (проверка при сохранении, обход — `--force` с `force: true`).

Правила размещения нет: рецепт проекта лежит в `.recipe/` своего проекта, из каких бы
функций он ни состоял. Живость функций шагов при выдаче проверяется по корням поиска
(`tool_recipe_live`). Запись под эксклюзивным `fcntl`-замком файла области: несколько
сессий дописывают один файл одновременно, дубликат `id` при этом невозможен.

     python3 -m tool_.recipe.tool_recipe_save --task '…' --step 'текст=path.py:fn'
"""
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/recipe/tool_recipe_store.py`): тогда
# первым в путях лежит каталог файла, и `import tool_` находит соседний модуль вместо пакета.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

TOOL_RECIPE_DIR_ENV = 'TOOL_RECIPE_DIR'      # обход: абсолютный путь самой папки рецептов
TOOL_RECIPE_FOLDER = '.recipe'               # папка рецептов в корню проекта
TOOL_RECIPE_GITIGNORE = '*\n'                # папка игнорирует сама себя в любом репозитории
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

# Разбор корня — один git-вызов на процесс: папка `.recipe/` за запуск не переезжает,
# а тесты чистят кэш вместе со сменой cwd. `None` — ещё не разбирали.
_ROOT_CACHE: Path | None = None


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


def tool_recipe_root() -> Path:
    """Корень проекта, в чьей папке `.recipe/` живут рецепты текущего запуска.

    Это MAIN корень репозитория текущей директории: у linked worktree-я (агентские
    `<repo>/.claude/worktrees/<имя>/` и прочие) и у checkout-а сабмодля общий с ним
    `git-common-dir`, и все они ведут к одному корню — сессии видят одни рецепты.
    Внутри сабмодля корень берётся у суперпроекта: проект с `clacoto` сабмодолем —
    это проект, не `clacoto`. Вне git — текущий каталог. Разбор кэшируется на
    процесс; обход — `TOOL_RECIPE_DIR`.
    """
    global _ROOT_CACHE
    if _ROOT_CACHE is None:
        _ROOT_CACHE = _tool_recipe_root_of(Path.cwd())
    return _ROOT_CACHE


def tool_recipe_dir() -> Path:
    """Папка рецептов текущего запуска: `TOOL_RECIPE_DIR` или `<корень проекта>/.recipe/`.

    Обход по переменной окружения — абсолютный путь самой папки (не корня): тесты и
    особые случаи указывают её прямо и не зависят от того, в каком git они очутились.
    """
    override = os.environ.get(TOOL_RECIPE_DIR_ENV, '').strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_absolute() else (Path.cwd() / path).resolve()
    return tool_recipe_root() / TOOL_RECIPE_FOLDER


def tool_recipe_load(warn: bool = True) -> list[dict]:
    """Прочитать рецепты проекта: каждый `*.jsonl` из папки `.recipe/` текущего запуска.

    Чужих корней хранилище не знает: читаются только рецепты своего проекта. Битая
    строка или негодный рецепт — не ошибка загрузки: строка уходит в `stderr` (при
    `warn`) и пропускается, остальные читаются. У каждого рецепта проставляются
    `_root` (корень проекта — владельца папки) и `_area` (имя файла без расширения).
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
                else ['строка не объект JSON']
            if problems:
                if warn:
                    print(f'⚠ Рецепт пропущен ({path.name}:{number}): {problems[0]}',
                          file=sys.stderr)
                continue
            recipes.append({**recipe, '_root': owner, '_area': path.stem})
    return recipes


def tool_recipe_save(recipe: dict) -> Path:
    """Записать рецепт в `<папка рецептов>/<область>.jsonl` новой строкой.

    Дубликат `id` в том же файле — `ValueError`: рецепт проекта известен по имени, а
    две записи с одним именем читаются как два разных рецепта и путают поиск. Проверка
    дубликата и допись идут под эксклюзивным `fcntl`-замком файла области: несколько
    сессий дописывают область одновременно, и гонки «оба не увидели чужую строку» нет.
    Каталог создаётся вместе с самоигнорирующим `.gitignore`. Файл дописывается, а не
    переписывается. Возвращает путь записанного файла.
    """
    problems = tool_recipe_check(recipe)
    if problems:
        raise ValueError('рецепт не годен: ' + '; '.join(problems))

    area = tool_recipe_area(recipe['steps']) or 'recipe'
    folder = tool_recipe_dir()
    _tool_recipe_ensure_folder(folder)
    path = folder / f'{area}{TOOL_RECIPE_FILE_EXT}'

    # 'a+' — создать при отсутствии и писать в конец; замок на файле области держится
    # всё время проверки и дописи, пока другой процесс не отпустит — не начнёт.
    with path.open('a+', encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        body = _stream_text(stream)
        for existing in _read_jsonl(body):
            if isinstance(existing, dict) and existing.get('id') == recipe['id']:
                raise ValueError(f'id «{recipe["id"]}» уже есть в {path.name} — '
                                 'выберите другой или правьте существующий рецепт')

        # ⚠ Файл правят и руками: без перевода строки в конце новая запись приклеилась бы
        # к последней, и строка перестала бы читаться как JSON.
        lead = '\n' if body and not body.endswith('\n') else ''
        stream.seek(0, 2)  # конец файла: в 'a+' позиция чтения была не там, где писали бы
        stream.write(lead + json.dumps(recipe, ensure_ascii=False) + '\n')
    return path


# ── детали реализации ──

def _tool_recipe_root_of(start: Path, depth: int = 0) -> Path:
    """Main-корень репозитория директории `start`: суперпроект → common-dir → toplevel → cwd.

    Порядок разбора — решение Хозяина: внутри сабмодля сначала `--show-superproject-working-tree`
    (и полученный путь разбирается так же — вдруг сам оказался worktree-ем), затем
    `--path-format=absolute --git-common-dir`: любой git-каталог репозитория лежит под
    `<корень>/.git/` (checkout — сам `.git`, linked worktree и checkout сабмодля —
    `.git/worktrees/…`, `.git/modules/…`), потому корень — предок последнего компонента
    `.git` в его пути. Нет common-dir (старый git) — `--show-toplevel`; вне git — сама
    директория. `depth` — стопка сабмодлей: глубже четырёх сабмодлей не копаем.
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
    """Корень репозитория по его git-каталогу: предок последнего компонента `.git` в пути.

    `<repo>/.git` и `<repo>/.git/worktrees/<имя>` (linked worktree) и checkout-у
    сабмодля `<супер>/.git/modules/<имя>` дают один корень — общий для всех рабочих
    деревьев этого репозитория. Git-каталог, не лежащий под `.git/` (GIT_DIR по пути),
    корня не даёт: разбор уходит на `--show-toplevel`.
    """
    if common_dir.name == '.git':
        return common_dir.parent
    for parent in common_dir.parents:
        if parent.name == '.git':
            return parent.parent
    return None


def _tool_recipe_git(args: list[str], start: Path) -> str:
    """Одна команда git в директории `start`: stdout одной строкой; ошибка — пустая строка."""
    try:
        done = subprocess.run(['git', *args], cwd=str(start),
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def _tool_recipe_ensure_folder(folder: Path) -> None:
    """Создать папку рецептов и написать в неё `.gitignore` с `'*'`, если его нет.

    Папка игнорирует сама себя — рецепты не попадают в git ни одного репозитория, и
    трогать `.gitignore` проекта не нужно никогда. Чужой `.gitignore` внутри папки не
    правится: есть файл — оставляем как есть.
    """
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / '.gitignore'
    if not ignore.exists():
        ignore.write_text(TOOL_RECIPE_GITIGNORE, encoding='utf-8')


def _stream_text(stream) -> str:
    """Содержимое файла с текущей позиции чтения до конца (позиция мотается к началу)."""
    stream.seek(0)
    return stream.read()


def _read_jsonl(body: str) -> list:
    """Строки JSONL из текста: пустые и пробельные пропущены, битая JSON-строка — `None`."""
    parsed = []
    for line in body.splitlines():
        if not line.strip():
            continue
        try:
            parsed.append(json.loads(line))
        except json.JSONDecodeError:
            parsed.append(None)
    return parsed
