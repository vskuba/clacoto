"""
Опись общего слоя: что здесь вообще есть — публичные функции и темы документации.

Реестра и точки входа у clacoto нет, соседний namespace не виден, пока в него не
заглянешь. Опись собирается обходом дерева; переименованная вчера функция видна сегодня
же. Обход долог — секунды на слой целиком, поэтому его результат кладётся в pickle-кеш
`~/.cache/clacoto/tool_catalog.pickle`, а перед повтором дерево сверяется не обходом, а
одним `stat` каждой записанной папки и файла — десятки миллисекунд. Любая пропавшая или
сдвинувшаяся метка, другой корень или другая версия формата — опись собирается заново:
**устаревший ответ кеш не отдаёт никогда**, сбой кеша (нет прав, битый файл) — молча
обход заново. Путь кеша задаёт `TOOL_CATALOG_CACHE` (пустое значение или `0` — кеш
выключен), каталог имени по умолчанию — `TOOL_CATALOG_CACHE_DIR`.

Две половины описи отвечают на разные вопросы. Функция говорит «чем это делают»
(`uvicorn_panel_request`), тема из `docs/readme.md` — «как это устроено и обо что уже
спотыкались». Ищут обычно второе, а зовут первое, поэтому в описи лежат обе.

Метка `[CLI]` считается по функции, а не по модулю: функция достижима из CLI модуля —
вызвана (прямо или через помощников) из блока `__main__`, либо названа так же, как одна
из объявленных подкоманд. Модуль с `__main__`, но без вызова функции эту метку не даёт.

Обрезается на корню и не индексируется: вложенные проекты, у которых своя раскладка `.clacoto/core` (у немигрированных — прежний
вход `project_ai/bin/project_ai` или `bin/project_ai`) или проектные объявления
`clacoto_*` в каталоге инструментов, — равно как и подпапки-артефакты (`report/`)
под каталогом инструментов
(§ `tool_find_project`): и те и другие живут своей точкой входа, а в описи слоя их
докстринги — только шум, поднимающийся в выдаче выше настоящих инструментов.
"""
import ast
import importlib.util
import json
import os
import pickle
import re
import sys

from pathlib import Path

# Файл запускают и путём (`python3 clacoto/tool_/tool_catalog.py`). Тогда первым в путях
# лежит каталог файла, и соседний namespace (`file_`) не находится вовсе.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

from file_.file_walk import FILE_WALK_DOT_KEEP, FILE_WALK_SKIP, file_walk
from project_.project_ import (CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_ENTRY,
                               CLACOTO_LEGACY_DIR, CLACOTO_LEGACY_ENTRY, CLACOTO_SRC_LEGACY_DIR,
                               CLACOTO_SRC_LEGACY_NAME, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_NAME,
                               CLACOTO_TOOLS_DIR, PROJECT_LEGACY_ENTRY,
                               PROJECT_LEGACY_TOOLS_DIR, project_is_layer_dir)

TOOL_CATALOG_ROOT = Path(__file__).resolve().parents[3]
TOOL_CATALOG_TOPICS = 'docs/readme.md'

# Строка таблицы «Состав» в индексе документации: | `имя.md` | описание |
TOOL_CATALOG_TOPIC_ROW = re.compile(r'^\|\s*`([\w./-]+\.md)`\s*\|\s*(.+?)\s*\|\s*$')

# Строка докстринга «Search: a, b, c» — как человек формулирует задачу; прежний
# русский маркер «Ищут словами: а; б; в» принят наравне на переходный период.
# В выдаче строка не показывается: она индексируется `tool_find` под большим весом.
TOOL_CATALOG_SEARCH_ROW = re.compile(
    r'^\s*(?:Ищут словами|Search):\s*(.+?)\s*\.?\s*$', re.IGNORECASE)

# Строка, **похожая** на поисковую, но поиск её не увидит: «Search words —»,
# «Searching a page:», «Ищут словам:», «Ищут словами -». Строгий шаблон выше ловит
# только верную строку; этот — «около»: по нему находки считает
# `tool_catalog_search_typos`. Чтобы проза («Search results: 404», «ищут дольше
# всего:») не стала находкой, после слова обязано стоять либо «слов»/«words»/
# «phrases»/«terms» (в любом падеже и регистре), либо знак препинания сразу.
TOOL_CATALOG_SEARCH_NEAR = re.compile(
    r'^[ \t]*(?:ищ[еуы][мт]?(?:ся)?'
    r'|search(?:es|ing)?(?:[ \t]+(?:words?|phrases?|term[s]?)?)?)'
    r'[ \t]*(?:[:;]|[-–—]|\bслов)', re.IGNORECASE)

# Подкоманд, показываемых у находки, чьё имя не совпало ни с одной: дальше — «+N».
TOOL_CATALOG_SUBS_SHOWN = 6

# Кеш описи на диске: pickle-файл с записями и метками дерева (папки — `mtime_ns`,
# файлы — `(mtime_ns, размер)`). Годность кеша — только `stat` записанного, без обхода:
# изменившийся файл ловит его метка, новая или удалённая под папкой — метка времени
# самой папки. Любой сбой кеша (нет прав, битый файл) — молча обход заново, ответ не меняется.
TOOL_CATALOG_CACHE_ENV = 'TOOL_CATALOG_CACHE'            # путь к файлу; '' или `0` — кеш выключен
TOOL_CATALOG_CACHE_DIR_ENV = 'TOOL_CATALOG_CACHE_DIR'    # каталог для имени по умолчанию (тесты)
TOOL_CATALOG_CACHE_FILENAME = 'tool_catalog.pickle'
TOOL_CATALOG_CACHE_FILE = Path.home() / '.cache' / 'clacoto' / TOOL_CATALOG_CACHE_FILENAME
TOOL_CATALOG_CACHE_VERSION = 2    # формат кеша; правка полей записи — +1
                                  # (2: этажи `hooks/` и `scripts/`, каталог показа ушёл из слоя)

# Ветки, которые опись не берёт, — правило в `file_walk`-обрезке (`_prune_branch`):
# вложенный проект (своя раскладка
# `.clacoto/core`, у немигрированных — прежний вход) ищется своей
# точкой входа, в описи слоя он — дубль; подпапки-артефакты (`report/`) под
# каталогом инструментов — выход слоя, а не инструменты.
# Вложенный проект — по любой из примет раскладки либо по проектным объявлениям
# (`clacoto_*`, у немигрированных — `project_ai_*`) в любом каталоге инструментов.
# В корнях обхода — корень самого слоя: его файлы запуска (обвязка путей) не инструменты.
TOOL_CATALOG_BOOTSTRAP = ('clacoto_path.py', 'clacoto_path_test.py', 'sitecustomize.py',
                          'conftest.py')

# Служебные этажи выкладки в путях: `tools/<тема>/`, этажи пакетов `hooks/` и `scripts/`
# и этаж плагина `plugins/<имя>/…`. Прежние `harness/` и `plugin/` остаются — строки
# старых лет. Порядок обхода и
# слова путей для поиска считаются без них — опись одного дерева не зависит от того,
# лежат пакеты плоско или по этажам (тот же порядок — те же совпадения при равных весах).
TOOL_CATALOG_FLOOR = re.compile(r'(?<![\w.-])(?:tools/[a-z0-9_]+|plugins/[^/]+/(?:harness|hooks|scripts)|hooks|scripts|harness|plugin)/')


def tool_catalog_namespace(where: str) -> str:
    """Namespace записи: пакет, а не этаж выкладки.

    `tools/<тема>/pkg/…`, `hooks/claude_hook/…`, `scripts/claude_plugin/…` и этаж
    плагина сворачиваются в `pkg` — карта, фильтры и связанность областей остаются
    прежними при переездах. Этажные слова `hooks`/`scripts` сворачиваются только за
    своим пакетом: `scripts/deploy.py` проекта — не этаж.
    """
    parts = str(where).split('/')
    if parts and parts[0] == 'plugins' and parts[2:3] == ['harness'] and len(parts) > 3:
        parts = parts[3:]                    # plugins/<плагин>/harness/<пакет>/… → пакет и файл
    if parts and parts[0] == 'plugins' and len(parts) > 4 and parts[2] in ('hooks', 'scripts'):
        parts = parts[3:]                 # plugins/<плагин>/<этаж>/… → пакет и файл
    if parts[0] == 'tools' and len(parts) > 2:
        return parts[2]
    if parts[0] in ('hooks', 'scripts') and tuple(parts[1:2]) == _NAMESPACE_FLOORS.get(parts[0]):
        return parts[1]                            # этаж новой раскладки: `hooks/claude_hook/…`
    if parts[0] in ('harness', 'plugin') and len(parts) > 1:
        return parts[1]                        # прежние этажи — ради старых записей
    return parts[0]
TOOL_CATALOG_NESTED = ((CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR),
                       (CLACOTO_SUBMODULE_HOME, CLACOTO_SRC_LEGACY_DIR),
                       (CLACOTO_ENTRY, CLACOTO_TOOLS_DIR),
                       (CLACOTO_ENTRY, CLACOTO_SRC_LEGACY_DIR),
                       (CLACOTO_ENTRY, CLACOTO_DIR),
                       (CLACOTO_LEGACY_ENTRY, CLACOTO_LEGACY_DIR),
                       (PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_TOOLS_DIR))
TOOL_CATALOG_NESTED_SRC = ('clacoto_', 'project_ai_')  # префиксы проектных объявлений
# Каталог плагинов раскладки — то же имя, что `CLACOTO_PATH_PLUGINS` в обвязке путей.
TOOL_CATALOG_PLUGINS = 'plugins'
# Пакеты, свёрнутые на этажах новой раскладки: сворачивание имени — по ним.
_NAMESPACE_FLOORS = {'hooks': ('claude_hook',), 'scripts': ('claude_plugin',)}


def _plugin_unindexed(path: Path) -> bool:
    """Каталог `plugins/<имя>` — плагин, которого настройки не включают.

    Правило то же, что у раскладки путей (`clacoto_path_plugin_enabled`): репозиторий
    приезжает целиком каждой установкой, и инструменты чужого плагина не должны
    попадать в выдачу там, где их не включали. Плагин узнаётся по этажам `hooks/`,
    `scripts/` (у прежних установок — `harness/`) либо по манифесту `.claude-plugin/` —
    случайная папка `plugins/` в глубине дерева
    под правило не попадает. Без обвязки путей (старый checkout) — не обрезаем:
    прежнее поведение лучше выдуманного.
    """
    if not any((path / floor).is_dir()
               for floor in ('hooks', 'scripts', 'harness', '.claude-plugin')):
        return False
    try:
        from clacoto_path import clacoto_path_plugin_enabled
    except ImportError:
        return False
    return not clacoto_path_plugin_enabled(path.name)


def _prune_branch(path: Path) -> bool:
    """Обрезать ветку: вложенный проект со своей раскладкой,
    артефакты (`report/`) под каталогом инструментов, не включённый плагин из `plugins/`.

    Предикат для `file_walk(prune=...)` — имена `FILE_WALK_SKIP` тут не при чём:
    демо и чужой проект отличаются не именем каталога, а признаком внутри него.
    Корень обхода предикату не показывается (`file_walk` не передаёт): своя раскладка
    у обходимого репозитория ветку не отменяет.
    """
    if path.parent.name == TOOL_CATALOG_PLUGINS and _plugin_unindexed(path):
        return True             # инструменты чужого плагина в выдачу не лезут
    if path.name in CLACOTO_ARTIFACT_DIRS and path.parent.name in (CLACOTO_DIR,
                                                                    CLACOTO_LEGACY_DIR):
        return True                                    # выход слоя, а не инструмент
    if path.name in (CLACOTO_TOOLS_NAME, CLACOTO_SRC_LEGACY_NAME) \
            and path.parent.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR):
        return True                          # `.clacoto/tools` обходится своим корнем, не дважды
    if project_is_layer_dir(path):
        return True                                    # submodule слоя: он индексируется сам
    try:
        for entry, tools in TOOL_CATALOG_NESTED:
            if path.joinpath(*entry.split('/')).exists():
                return True
            if (path / tools).is_dir() and any(
                    next((path / tools).glob(f'{src}*'), None) is not None
                    for src in TOOL_CATALOG_NESTED_SRC):
                return True
        return False
    except OSError:                                    # дерево недоступно — не обрезаем по нему ничего
        return False


def tool_catalog(root=None) -> list[dict]:
    """Опись библиотеки одним списком — публичные функции и темы документации.

    Args:
        root: корень clacoto; пусто — тот, в котором лежит этот файл.

    Returns:
        list[dict]: записи с полями `kind` (`func` или `topic`), `where` (путь от
        корня), `name`, `summary` (первая строка докстринга либо строка индекса),
        `text` (докстринг целиком — для поиска по мелочи), `search` (фразы из строки
        «Ищут словами: …» — как задачу формулируют живыми словами), `cli` (функцию
        исполняет CLI модуля: она вызвана из `__main__` или названа, как объявленная
        подкоманда), `subs` (объявленные подкоманды модуля), `imports` (библиотеки,
        которые модуль зовёт), `missing` (из них нет в этом окружении — по ним
        поиск ставит ⚠), `line`.

    ⚠ Обход разбирает синтаксическое дерево, а не импортирует модули: тяжёлые
    зависимости не поднимаются и код файлов не исполняется. Цена — видны только
    функции **уровня модуля**; методы классов в опись не попадают.

    ⚠ Файл с синтаксической ошибкой молча пропускается: опись — вспомогательная
    вещь и падать из-за чужой недописанной правки не должна.

    ⚠ Повтор того же дерева берётся из дискового кеша (`TOOL_CATALOG_CACHE_FILE`,
    путь задаёт `TOOL_CATALOG_CACHE_ENV`): перед ответом сверяются метки времени и
    размеры записанных папок и файлов — только `stat`, без обхода; правка любого
    файла меняет метку, и следующий вызов видит её — кеш устаревших записей не отдаёт.
    Кеш — только ускорение: его отсутствие, сбой или выключатель меняют скорость, но
    не ответ. Возвращённый список новый на каждый вызов; записи внутри менять на месте
    нельзя — кому нужна своя копия записи, делает `dict(record)` (так делает `tool_find`).

    ⚠ В опись попадают только **обычные** файлы: ссылку на устройство или fifo
    (`zero.py -> /dev/zero`) читали бы до конца памяти, а не до конца файла.
    """
    base = Path(root) if root else TOOL_CATALOG_ROOT
    return _catalog(base)


def tool_catalog_subcommand(where: str, name: str, subs) -> str:
    """Объявленная подкоманда с тем же именем, что у функции, или '' если такой нет.

    Функции в этом слое называют по модулю (`code_rules`, §7), поэтому и argparse
    зовёт их тем же именем, только с `-` вместо `_`: `jira_api_issue_text` →
    `issue-text`. Если команда названа иначе (`branches` для `jira_api_issue_branches`)
    — '': её ловит граф вызовов из блока `__main__`.

    Args:
        where: путь модуля от корня, `jira_/jira_api.py`.
        name: имя функции, `jira_api_issue_text`.
        subs: объявленные подкоманды модуля (поле `subs` записи).

    Returns:
        str: имя подкоманды из `subs` либо ''.
    """
    stem = Path(where).stem.rstrip('_')  # `font_/font_.py`: префикс — `font_`, не `font__`
    forms = {name.replace('-', '_')}
    if stem and name.startswith(stem + '_'):
        forms.add(name[len(stem) + 1:].replace('-', '_'))
    return next((sub for sub in subs if sub.replace('-', '_') in forms), '')


def tool_catalog_cli_mark(record: dict) -> str:
    """Метка `[CLI]` для печати: с точным именем команды либо со словарём модуля.

    `[CLI]` означает «запуск CLI модуля исполняет эту функцию». Когда функция названа
    как команда — показывают её имя (`[CLI: issue-text]`); когда до неё доезжают
    чужой командой (помощник, команда с другим именем) — подкоманды модуля, чтобы
    метка не выглядела приглашением угадывать имя.

    Args:
        record: запись описи (`func`; поля `cli` и `subs`).

    Returns:
        str: суффикс строки — `'  [CLI: issue-text]'`, `'  [CLI]'` либо ''.
    """
    if not record.get('cli'):
        return ''

    subs = record.get('subs') or ()
    if not subs:
        return '  [CLI]'

    own = tool_catalog_subcommand(record['where'], record['name'], subs)
    if own:
        return f'  [CLI: {own}]'

    extra = len(subs) - TOOL_CATALOG_SUBS_SHOWN
    return '  [CLI: ' + ', '.join(subs[:TOOL_CATALOG_SUBS_SHOWN]) + \
        (f' +{extra}' if extra > 0 else '') + ']'


def tool_catalog_search_typos(root=None) -> list[dict]:
    """Typos in the search lines: the line looks like a marker but is not indexed.

    Checks the docstrings under the root: a line starts like a marker — with the verb
    («ищут», «ищется» — any case) or «search» — and then either «слов…» in any case,
    «words»/«phrases»/«terms», or punctuation right away, — but does not match
    `TOOL_CATALOG_SEARCH_ROW`: typed «Ищут словом:», «Search words —» or with a stray
    word in between. The ranker indexes such a line as prose, and the tool stops being
    found by its own words — silently, without a single error in the code.

    Search: a typo in the «Search:» line; the search line does not find the tool; check
    the project docstrings for search lines

    Args:
        root: the repository root — clacoto or the project tool directory
            (`.clacoto`, for un-migrated ones — `src`); empty — the one
            where this file lives.

    Returns:
        list[dict]: findings with the fields `where` (path from the root), `line` (the
        line number in the file), `text` (the line itself) and `hint`.

    ⚠ Prose that starts with «search» as an ordinary word («search results: 404»,
    «ищут дольше всего:») is **not** a finding: after the word there must come the root
    «слов»/«words»/«phrases»/«terms» or punctuation right away. A marker line with the
    correct spelling is never flagged — `TOOL_CATALOG_SEARCH_ROW` guards the correctness.

    ⚠ Looks only at docstrings and only through the syntax tree: a file that
    `ast.parse` could not, passes by, and a line in a comment is not a marker.
    """
    base = Path(root) if root else TOOL_CATALOG_ROOT
    out = []

    for path in file_walk(base, ('.py',), prune=_prune_branch):
        if not path.is_file():  # symlink на /dev/zero или fifo: чтение не кончается
            continue
        try:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError, OSError, MemoryError):
            continue

        lines = source.splitlines()
        where = path.relative_to(base).as_posix()

        for node in ast.walk(tree):
            if not isinstance(node, (ast.Module, ast.FunctionDef,
                                     ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            # Докстринг — строковый литерал первым выражением тела; его `lineno`
            # указывает на открывающие кавычки, поэтому номер каждой строки
            # берётся из исходника, а не из значения литерала.
            if not (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(getattr(node.body[0], 'value', None), ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                continue
            doc = node.body[0].value
            for number in range(doc.lineno, (doc.end_lineno or doc.lineno) + 1):
                line = lines[number - 1] if 0 < number <= len(lines) else ''
                if (TOOL_CATALOG_SEARCH_NEAR.match(line)
                        and not TOOL_CATALOG_SEARCH_ROW.match(line)):
                    out.append({'where': where, 'line': number,
                                'text': line.strip()[:100],
                                'hint': 'fix to "Search: phrases, comma-separated" '
                                        '(the legacy "Ищут словами: фразы; через точку с запятой" also works)'})

    return out


def _catalog(base: Path) -> list[dict]:
    """Опись корня с переиспользованием прошлого обхода: дерево то же — записи из кеша.

    Годность кеша — по меткам записанного дерева (папки и файлы), только `stat`, без
    обхода: пропавшая или сдвинувшаяся метка, другой корень или версия — и опись
    собирается заново, поэтому ветка «кеш годен» не может устареть: сомнение — и есть
    повод собрать опись заново. Любой сбой кеша — путь, права, битый pickle — ответа
    не меняет: обход как при выключенном кеше.
    """
    path = _cache_path(base)
    if path is not None:
        saved = _cache_load(path)
        if saved is not None and _cache_fresh(saved, base):
            # метку зависимостей ставим заново и на попадании: дерево то же, а
            # окружение (venv, пути) могло смениться — кеш об этом не знает
            return _mark_missing(saved['entries'], base)

    records = _build(base)
    if path is not None:
        dirs, files = _stamps(base)
        _cache_store(path, base, records, dirs, files)   # в кеш — без меток: они от окружения

    return _mark_missing(records, base)


def _mark_missing(records: list[dict], base: Path) -> list[dict]:
    """Метка `missing`: каких библиотек записи нет в этом окружении — поиск честнее.

    Проверка — `find_spec`: модуль не импортируется, только ищется; всё дерево
    импортов — единицы миллисекунд. Сомнение (ошибка проверки) — «есть»: зря
    пугать находку нечем. Имена с нижним подчёркиванием на конце — местные
    пакеты-пространства (правило `clacoto`), их и искать чужими finder'ами
    незачем; как и всё, что лежит в самом корне (`acme_/` в проектном дереве).
    """
    verdicts: dict[str, bool] = {}

    for record in records:
        missing = []
        for name in record.get('imports') or ():
            if name not in verdicts:
                verdicts[name] = _import_present(name, base)
            if not verdicts[name]:
                missing.append(name)
        record['missing'] = tuple(missing)

    return records


def _import_present(name: str, base: Path) -> bool:
    """Импортируется ли имя в этом окружении (или оно своё, из корня обхода)."""
    if name.endswith('_'):
        return True
    try:
        if (base / name).is_dir() or (base / f'{name}.py').is_file():
            return True
        return importlib.util.find_spec(name) is not None
    except (ImportError, OSError, TypeError, ValueError):
        return True                             # проверка сбилась — не пугаем


def _build(base: Path) -> list[dict]:
    """Полный обход дерева: функции + темы, без всякого кеша."""
    return _functions(base) + _topics(base)


def _cache_path(base: Path) -> Path | None:
    """Файл кеша этого корня; None — кеш выключен или некуда писать.

    Пустой путь: `TOOL_CATALOG_CACHE` — готовый путь к файлу (пустое значение или `0`
    — кеш выключен), иначе каталог `TOOL_CATALOG_CACHE_DIR` с именем по умолчанию,
    иначе `TOOL_CATALOG_CACHE_FILE`. Один файл на все корни: чужой корень не проходит
    сверку `roots` и просто перезаписывается — два checkout одного слоя делят файл по
    очереди, каждый берёт из кеша только свой. Каталог читается в момент вызова —
    иначе тест не подменит его на свой. Под pytest без явного пути — None: тесты не
    пишут в домашний `~/.cache` (то же правило, что у `tool_find_journal`).
    """
    raw = os.environ.get(TOOL_CATALOG_CACHE_ENV)
    if raw is not None:
        raw = raw.strip()
        if raw in ('', '0'):
            return None                                # пустое значение — кеш выключен
        if raw:
            return Path(raw)
    directory = str(os.environ.get(TOOL_CATALOG_CACHE_DIR_ENV) or '').strip()
    if directory:
        return Path(directory) / TOOL_CATALOG_CACHE_FILENAME
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None                                    # тесты не пишут в домашний ~/.cache
    return TOOL_CATALOG_CACHE_FILE


def _cache_fresh(saved: dict, base: Path) -> bool:
    """Кеш годен: версия и корень те же, каждая записанная метка держится.

    Сверка — только `stat` записанных папок и файлов, без обхода и чтения байтов:
    изменившийся файл ловит его метка, новая или удалённая под папкой — метка времени
    самой папки (её каталог меняет mtime при любом добавлении и удалении внутри).
    Пропала метка, сдвинулась, другой корень или версия — кеш годен не будет:
    сомнение и есть повод собрать опись заново.
    """
    if not isinstance(saved, dict):
        return False
    if saved.get('version') != TOOL_CATALOG_CACHE_VERSION:
        return False
    if saved.get('roots') != [str(base.resolve())]:
        return False
    if not isinstance(saved.get('entries'), list):
        return False
    for rel, mtime in (saved.get('dirs') or {}).items():
        try:
            if (base / rel).stat().st_mtime_ns != mtime:
                return False
        except OSError:
            return False
    for rel, mark in (saved.get('files') or {}).items():
        try:
            stat = (base / rel).stat()
        except OSError:
            return False
        if (stat.st_mtime_ns, stat.st_size) != tuple(mark):
            return False
    return True


def _stamps(base: Path) -> tuple[dict, dict]:
    """Метки дерева для кеша: папки `{путь: mtime_ns}` и файлы `{путь: (mtime_ns, размер)}`.

    Один `os.walk` по тем же правилам, что и `file_walk` (служебные ветки и точки —
    мимо, `prune` — на месте), плюс файл тем `docs/readme.md`. Записываются все
    обходимые папки — в том числе обрезанные (`_prune_branch`): содержимое обрезанной
    ветки может сменить решение обрезки. Пути — от корня; переезд корня ловит сверка
    `roots`, а не эти пути. Недоступная метка не пишется: проверка её не найдёт и
    соберёт опись заново.
    """
    dirs: dict[str, int] = {}
    files: dict[str, tuple] = {}
    if base.is_file():
        mark = _file_mark(base)
        return dirs, ({base.name: mark} if mark else files)

    for folder, subdirs, names in os.walk(base):
        _stamp_dir(dirs, base, Path(folder))
        kept = []
        for name in subdirs:
            if (name in FILE_WALK_SKIP
                    or (name.startswith('.') and name not in FILE_WALK_DOT_KEEP)):
                continue                               # служебная ветка: на опись не влияет
            path = Path(folder) / name
            if _prune_branch(path):
                _stamp_dir(dirs, base, path)           # обрезанная ветка: решение может перевернуться
                continue
            kept.append(name)
        subdirs[:] = kept
        for name in names:
            if os.path.splitext(name)[1] == '.py':
                mark = _file_mark(Path(folder) / name)
                if mark:
                    files[(Path(folder) / name).relative_to(base).as_posix()] = mark

    mark = _file_mark(base / TOOL_CATALOG_TOPICS)      # `.md` обход за `.py` не берёт
    if mark:
        files[TOOL_CATALOG_TOPICS] = mark
    return dirs, files


def _stamp_dir(dirs: dict, base: Path, path: Path) -> None:
    """Метка времени папки в словарь кеша; путь — от корня, posix."""
    try:
        dirs[path.relative_to(base).as_posix()] = path.stat().st_mtime_ns
    except (OSError, ValueError):
        pass


def _file_mark(path: Path) -> tuple | None:
    """Метка файла для кеша: `(mtime_ns, размер)`; недоступный файл — None."""
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _cache_load(path: Path) -> dict | None:
    """Содержимое файла кеша; None — файла нет или он битый (чинить нечем, обойдём)."""
    try:
        with open(path, 'rb') as handle:
            data = pickle.load(handle)
    except (OSError, ValueError, EOFError, AttributeError, ImportError, IndexError,
            pickle.UnpicklingError, MemoryError, TypeError):
        return None

    return data if isinstance(data, dict) else None


def _cache_store(path: Path, base: Path, records: list[dict], dirs: dict, files: dict) -> None:
    """Записать кеш атомарно: временный файл и `os.replace` — читатель видит либо
    старый файл, либо новый, но не полосу из середины записи. Параллельные сборщики
    при этом не мешают друг другу: победитель последний, а содержимое у обоих одно.
    Любой сбой записи проглотён: кеш — ускорение, опись от него не зависит.
    """
    payload = {'version': TOOL_CATALOG_CACHE_VERSION,
               'roots': [str(base.resolve())],
               'dirs': dirs, 'files': files, 'entries': records}
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            pickle.dump(payload, handle)
        os.replace(tmp, path)
    except (OSError, TypeError, pickle.PicklingError):
        try:
            os.unlink(tmp)
        except OSError:
            pass                       # кеш — ускорение; не записался — не беда


def _functions(base: Path) -> list[dict]:
    """Публичные функции уровня модуля со всех `*.py` под корнем."""
    out = []

    for path in file_walk(base, ('.py',), prune=_prune_branch):
        if not path.is_file():  # symlink на /dev/zero или fifo: чтение не кончается
            continue
        try:
            source = path.read_text(encoding='utf-8')
            tree = ast.parse(source)
        except (SyntaxError, UnicodeDecodeError, OSError, MemoryError):
            continue

        where = path.relative_to(base).as_posix()
        if '/' not in where and where in TOOL_CATALOG_BOOTSTRAP:
            continue                               # обвязка путей слоя, не инструмент
        guard, subs, called, imports = _cli_map(tree)

        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith('_'):
                continue

            doc = (ast.get_docstring(node) or '').strip()
            # «Доступна из CLI» — не «у модуля есть __main__»: функция либо доезжается
            # из блока `__main__`, либо названа так же, как объявленная подкоманда.
            cli = guard and (node.name in called
                             or bool(tool_catalog_subcommand(where, node.name, subs)))
            out.append({
                'kind': 'func',
                'where': where,
                'name': node.name,
                'summary': _summary(doc),
                'text': doc,
                'search': _search(doc),
                'cli': cli,
                'subs': subs,
                'imports': imports,
                'line': node.lineno,
            })

    # порядок — по пути без этажей: переезд пакета на этаж не меняет очерёдность записей,
    # а с ней и разрешения равных весов в `tool_find` (сортировка устойчивая)
    out.sort(key=lambda record: (TOOL_CATALOG_FLOOR.sub('', record['where']), record['line']))
    return out


def _topics(base: Path) -> list[dict]:
    """Темы документации — строки таблицы «Состав» из индекса `docs/readme.md`."""
    index = base / TOOL_CATALOG_TOPICS
    try:
        lines = index.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []

    out = []
    for number, line in enumerate(lines, 1):
        found = TOOL_CATALOG_TOPIC_ROW.match(line)
        if not found:
            continue

        name, about = found.group(1), found.group(2)
        # Заголовок таблицы («| Файл | Содержимое |») под шаблон не подходит,
        # а разделительная строка — подходит только в виде пустого имени.
        if not name.endswith('.md'):
            continue

        out.append({
            'kind': 'topic',
            'where': f'docs/{name}',
            'name': name[:-3],
            'summary': about,
            'text': about,
            'search': '',
            'cli': False,
            'subs': (),
            'line': number,
        })

    return out


def _main() -> int:
    """CLI: `python3 -m tool_.tool_catalog [--kind func|topic] [--json] [--typos ROOT]`."""
    import argparse
    import json

    ap = argparse.ArgumentParser(
        description='Опись общего слоя: публичные функции и темы документации. '
                    'Собирается обходом дерева; повтор — из кеша по отпечатку файлов.')
    ap.add_argument('--kind', default='', choices=['', 'func', 'topic'],
                    help='только функции или только темы')
    ap.add_argument('--namespace', default='',
                    help='только этот namespace (`adb_`, `image_`)')
    ap.add_argument('--cli', action='store_true',
                    help='только то, что исполняет CLI модуля')
    ap.add_argument('--json', action='store_true', help='машинный вывод')
    ap.add_argument('--typos', nargs='?', const='', default=None, metavar='ROOT',
                    help='не опись, а проверка строк «Ищут словами:» в докстрингах; '
                         'корень — clacoto или .clacoto проекта, без довода — свой; '
                         'код возврата 1 — есть строки, которые поиск не увидит')
    ns = ap.parse_args()

    if ns.typos is not None:
        rows = tool_catalog_search_typos(ns.typos or None)
        for row in rows:
            print(f"  {row['where']}:{row['line']}  {row['text']}")
        print(f'\nстрок «Ищут словами», набранных с опечаткой: {len(rows)}' if rows
              else 'все строки «Ищут словами» набраны верно')
        return 1 if rows else 0

    rows = [r for r in tool_catalog()
            if (not ns.kind or r['kind'] == ns.kind)
            and (not ns.namespace or tool_catalog_namespace(r['where']) == ns.namespace)
            and (not ns.cli or r['cli'])]
    if ns.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    for r in rows:
        mark = '🔧' if r['kind'] == 'func' else '📄'
        print(f"{mark} {r['where']}:{r['name']}{tool_catalog_cli_mark(r)}")
        if r['summary']:
            print(f"      {r['summary']}")
    print(f'\nвсего: {len(rows)}')
    return 0


def _search(doc: str) -> str:
    """Phrases from the «Search: a, b, c» line (or the legacy «Ищут словами: а; б; в»).

    The line may stand anywhere in the docstring and continue on the following
    lines up to a blank one — so the phrases are not spread into `Args` and not broken
    by a line wrap. It does not land in `summary`, because `summary` takes the first
    line. Empty — the docstring has no such line.

    Commas and semicolons both separate the phrases; they are normalized to `; ` so
    the field reads the same whichever marker the docstring uses.
    """
    lines = doc.splitlines()
    for number, line in enumerate(lines):
        found = TOOL_CATALOG_SEARCH_ROW.match(line)
        if not found:
            continue

        phrases = [found.group(1).replace(',', ';')]
        for tail in lines[number + 1:]:
            if not tail.strip() or tail.rstrip().endswith(':'):
                break
            phrases.append(tail.strip().replace(',', ';'))

        return '; '.join(phrases).rstrip('.')

    return ''


def _summary(doc: str) -> str:
    """Первая строка докстринга — та, что отвечает «зачем звать» (code_rules, §7.1)."""
    if not doc:
        return ''

    first = doc.split('\n', 1)[0].strip()
    # Докстринг, начатый с новой строки после кавычек: первая строка пустая.
    if not first:
        rest = doc.strip().split('\n', 1)
        first = rest[0].strip() if rest else ''

    return first


def _cli_map(tree: ast.Module) -> tuple:
    """CLI модуля: сторож `__main__`, подкоманды, кто доезжается, какие библиотеки зовёт.

    Доезжается — значит вызывается из блока `if __name__ == '__main__'` прямо или через
    помощников (в т. ч. приватных), транзитивно по функциям уровня модуля. Имена,
    которые argparse собирает на лету (`getattr`), обходу не видны — их ловит
    `tool_catalog_subcommand` по имени.

    Имена библиотек — верхние части всех `import` файла, и в теле функций тоже
    (`from pypdf import PdfReader` внутри функции — та же зависимость модуля).
    Завёрнутые в `try:` или в `if TYPE_CHECKING:` не считаем: там зависимость
    заведомо запасная, без неё модуль живёт.
    """
    funcs = {node.name: node for node in tree.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    subs: list[str] = []
    guard = False
    seeds: set[str] = set()
    imports: set[str] = set()
    spare: set[int] = set()                       # узлы запасных импортов: id()

    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == 'add_parser' and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            subs.append(node.args[0].value)
        if isinstance(node, ast.If) and _main_guard(node.test):
            guard = True
            seeds |= _loads(node)
        if isinstance(node, ast.Try):
            spare |= {id(item) for stmt in node.body
                      for item in ast.walk(stmt)
                      if isinstance(item, (ast.Import, ast.ImportFrom))}
        if isinstance(node, ast.If) and _type_checking(node.test):
            spare |= {id(item) for item in ast.walk(node)
                      if isinstance(item, (ast.Import, ast.ImportFrom))}
        if isinstance(node, (ast.Import, ast.ImportFrom)) and id(node) not in spare \
                and getattr(node, 'level', 0) == 0:   # относительные — свои, соседние
            if isinstance(node, ast.Import):
                imports |= {item.name.split('.')[0] for item in node.names}
            elif node.module:
                imports.add(node.module.split('.')[0])

    called: set[str] = set()
    stack = [name for name in seeds if name in funcs]
    while stack:
        name = stack.pop()
        if name in called:
            continue
        called.add(name)
        stack += [item for item in _loads(funcs[name])
                  if item in funcs and item not in called]

    return guard, tuple(sorted(set(subs))), called, tuple(sorted(imports))


def _type_checking(test: ast.expr) -> bool:
    """Сторож `if TYPE_CHECKING:` — имена только для подсказок типов, в рантайме не нужны."""
    return isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING'


def _main_guard(test: ast.expr) -> bool:
    """Сторож `if __name__ == '__main__':` — в любом порядке операндов и кавычек."""
    return (isinstance(test, ast.Compare)
            and any(isinstance(c, ast.Constant) and c.value == '__main__'
                    for c in [test.left, *test.comparators]))


def _loads(node) -> set[str]:
    """Имена, которые поддерево использует: вызовы, `func=…` в add_parser, ссылки на функции."""
    return {item.id for item in ast.walk(node) if isinstance(item, ast.Name)
            and isinstance(item.ctx, ast.Load)}


if __name__ == '__main__':
    raise SystemExit(_main())
