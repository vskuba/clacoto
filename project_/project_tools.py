"""
Диспетчер инструментов проекта: `project_ai/bin/project_ai` над своими `project_ai/<ns>_/`
и общим слоем py_modules.

Проект, подключивший py_modules подмодулем, получает вторую половину инструментов — свои
модули в `project_ai/`. Запускать их голым `python -m` значит каждый раз вспоминать
`PYTHONPATH`, а поиск без своих корней видит только слой. Здесь механика одной точки входа.
Имя входа общее во всех проектах — `project_ai/bin/project_ai`, файл байт в байт один и
тот же: инструкция, написанная для одного проекта, подходит любому, а имя проекта берётся
не из имени файла. У проектов, не перенёсших раскладку, инструменты ещё в унаследованном
`src/`, а вход — в `bin/`: корни и строки запуска включают их вторыми (напоминание о
переносе печатает `setup`).

* `list` — все инструменты `project_ai` с первой строкой докстринга и точной строкой запуска;
* `find "<что нужно>"` — поиск словами: класс из `project_ai/project_ai_/project_ai_find.py`,
  если он в проекте есть, иначе дефолтный — по корням `project_ai` (плюс унаследованный
  `src`) плюс общий слой;
* `usage` — сводка журнала `tool_usage` по этому проекту (что запускают, что не находится);
* запуск инструмента — коротким именем (`<файл>` → `project_ai/*/<файл>.py`, затем
  `<файл>_.py`, дефис равен подчёркиванию) или полным `ns_.module` (полное работает и для
  py_modules); у неизвестного имени сначала спрашивается хук `project_ai_resolve` из
  `project_ai/project_ai_/project_ai_resolve.py` (переименованные инструменты), и лишь
  потом — `did you mean` по близким именам вместо python-трейсбака;
* `init` — scaffold точки входа с нуля (шаблоны в `project_/template/`):
  `project_ai/bin/project_ai`,
  `project_ai/project_ai_/` с поисковым классом, пример инструмента с тестом, `.env.example`,
  секция `CLAUDE.md`, `conftest.py` для `pytest project_ai`. Имени `init` не нужно: всё в
  scaffold ищет читателя по общему имени. Идемпотентен: существующее не перезаписывает.
* `migrate` — перенос унаследованной раскладки `src/` в `project_ai/`: `git mv` плюс
  правки точки входа, `conftest.py` и корень поиска; по умолчанию только показывает план.

Имя проекта — в журнал (`project=`) и в подписи: `PROJECT_AI_NAME` из окружения, причём
после слоёв `config/config.py`, так что достаточно вписать его в `.env` проекта; по
умолчанию — имя каталога корня.

Каждый запуск пишется в журнал `tool_usage` (`run` с `rc`, секундами и номером сессии) —
точка входа не обязана быть python-скриптом ради статистики: журнал ведёт этот модуль, а
хук Bash (`claude_hook_tool_usage`) такие команды пропускает, чтобы не считать дважды.

    project_ai/bin/project_ai find "разовый запрос к базе"
    project_ai/bin/project_ai <короткое-имя> [args…]   # из точки входа проекта
    python3 -m project_.project_tools init [--root .]
    python3 -m project_.project_tools --root <корень> <команда|модуль> [args…]
"""
import argparse
import ast
import difflib
import importlib.util
import os
import re
import sys
import time
from functools import lru_cache
from pathlib import Path

# Файл запускают и путём (`python3 py_modules/project_/project_tools.py`). Тогда первым
# в путях лежит каталог файла, и `import project_` находит не пакет, а соседний модуль.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Имя каталога инструментов берётся единственно откуда — из константы слоя; здесь же
# список подпапок-артефактов и унаследованный корень.
from project_.project_ import (PROJECT_AI_ARTIFACT_DIRS, PROJECT_AI_DIR, PROJECT_AI_ENTRY,
                               PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_TOOLS_DIR,
                               project_ai_tool_dirs, project_layout_legacy_notice)

# Точка входа: одно имя во всех проектах — поэтому и в подсказках, и в bin-шаблоне,
# и в строках запуска одно и то же, без имени проекта. После переезда живёт внутри
# `project_ai/`; у немигрированных проектов ещё в `bin/` (см. `PROJECT_LEGACY_ENTRY`).
PROJECT_TOOLS_ENTRY = PROJECT_AI_ENTRY
# Инфраструктура проекта в общем именном пространстве: поисковый класс и хук переименований
# живут здесь и ищутся здесь — диспетчеру не нужно знать имя проекта.
PROJECT_TOOLS_NS = 'project_ai_'
PROJECT_TOOLS_FIND_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_find.py'
PROJECT_TOOLS_RESOLVE_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_resolve.py'
# Файлы объявлений doctor, logs, report и release: те же фиксированные пути, что у find/resolve.
PROJECT_TOOLS_DOCTOR_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_doctor.py'
PROJECT_TOOLS_LOGS_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_logs.py'
PROJECT_TOOLS_REPORT_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_report.py'
PROJECT_TOOLS_RELEASE_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_release.py'
PROJECT_TOOLS_ENV_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_env.py'
PROJECT_TOOLS_SERVICES_FILE = f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/project_ai_services.py'
# Имя проекта для журнала и подписей; `_PYTHON` — только в шаблоне bin и `.env.example`.
PROJECT_TOOLS_NAME_ENV = 'PROJECT_AI_NAME'
# Ширина колонки имён — та же таблица, что печатает база проектного поиска.
PROJECT_TOOLS_WIDTH = 20
# Обвязка пакета — не инструмент; тесты живут рядом с модулем и в список не просятся.
PROJECT_TOOLS_SKIP = ('__init__',)
PROJECT_TOOLS_SUFFIX_SKIP = ('_test',)
# Слово в имени модуля весит больше слова в описи; короче трёх букв — шум, не слово.
# Фраза «Ищут словами» весит выше заголовка — это намерение словами автора, — но одной
# её фразы мало: сильной находка становится от двух совпавших слов или заголовка впридачу.
PROJECT_TOOLS_FIND_WEIGHT = {'name': 3.0, 'summary': 1.0, 'search': 1.5}
PROJECT_TOOLS_FIND_SPLIT = re.compile(r'[^0-9a-zа-яё]+')
PROJECT_TOOLS_FIND_MIN = 3
PROJECT_TOOLS_FIND_STEM = 5      # общее начало-кусик, с которого слова считаются роднёй —
                                 # то же, что `TOOL_FIND_MIN_STEM` у слоя: при трёх «стр»
                                 # роднит стрелку со страницей, при четырёх «разо» —
                                 # разобраться с разовым
PROJECT_TOOLS_SUGGEST = 6        # потолок подсказок «did you mean»


def project_tools_declaration(root, rel: str) -> Path:
    """Файл объявления проекта по каноническому пути: `project_ai/...`, у немигрированных — `src/...`.

    Константы `PROJECT_TOOLS_*_FILE` задают новый путь; у проекта, который ещё не
    перенёс раскладку, тот же файл лежит под унаследованным корнем. Возвращается тот
    из двух, что есть на диске (новым — при обоих); отсутствующий файл опционален,
    грузчик на него не обижается.

    Args:
        root: корень проекта.
        rel: канонический путь объявления (`project_ai/project_ai_/project_ai_find.py`).

    Returns:
        Path: путь от корня — существующий, если хотя бы один вариант есть.
    """
    tail = rel.split('/', 1)[1] if rel.startswith(f'{PROJECT_AI_DIR}/') else rel
    for name in (PROJECT_AI_DIR, PROJECT_LEGACY_TOOLS_DIR):
        file = Path(root) / name / tail
        if file.is_file():
            return file
    return Path(root) / PROJECT_AI_DIR / tail


def project_tools_legacy_notice(root) -> str:
    """Строка напоминания об устаревшей раскладке; пусто — переносить нечего.

    Механика — в `project_.project_.project_layout_legacy_notice`, здесь только шаг
    короче для setup и доктора: проект живёт и по-старому, но строку он обязан
    увидеть ровно один раз на запуск.
    """
    return project_layout_legacy_notice(root)


def project_tools_index(root) -> list[dict]:
    """Записи про каждый `.py` в `project_ai/*/` — без импортов, одним `ast`; корень или сам каталог инструментов.

    Опись строится на лету, поэтому не устаревает: добавленный модуль появляется в `list`
    и в поиске в тот же день. Ни отсутствие ключа, ни несовместимая зависимость, ни
    синтаксическая ошибка соседа обход не ломают — прочесть модуль здесь значит прочесть
    файл. Кэшируется по корню на процесс: поиск дёргает индекс на каждый шаг цепочки.

    Args:
        root: корень проекта (обходятся его каталоги инструментов — `project_ai/` и,
            пока проект не мигрировал, унаследованный `src/`) или сам каталог
            инструментов — опись строится об один и тот же обход, проекту нечем
            перекрывать себе обход. Подпапки-артефакты (`PROJECT_AI_ARTIFACT_DIRS`)
            в обход не входят: это выход слоя, а не инструменты.

    Returns:
        list[dict]: `package`, `name`, `module` (`db_.db_query`), `path`, `summary`
        (первая строка докстринга модуля), `search` (фразы из строк «Ищут словами: ...»
        того же докстринга), `runnable` (верхнеуровневая стража
        `__main__` — без неё `python -m` модуль не исполнить), `broken` (файл не
        разобрался). Порядок — по `module`.

    ⚠ `broken` — не «модуль плохой», а «файл не разобран»: синтаксис или кодировка.
    Такой модуль помечается прямо в `list`, чтобы молча не исчезнуть из ответа.
    """
    root = Path(root)
    dirs = project_ai_tool_dirs(root) or [root]
    records: dict = {}
    for src in dirs:
        for record in _project_tools_scan(str(src.resolve()), src.name == PROJECT_AI_DIR):
            records.setdefault(record['module'], record)   # project_ai перекрывает унаследованный
    return list(records.values())


@lru_cache(maxsize=None)
def _project_tools_scan(src: str, skip_artifacts: bool) -> tuple:
    """Обход одного каталога инструментов один раз за процесс; наружу — список, кэш не пачкается правками."""
    from tool_.tool_catalog import TOOL_CATALOG_SEARCH_ROW

    records = []
    for file in sorted(Path(src).glob('*/*.py')):
        if skip_artifacts and file.parent.name in PROJECT_AI_ARTIFACT_DIRS:
            continue                                     # выход слоя, а не инструмент
        if file.stem in PROJECT_TOOLS_SKIP or file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
            continue
        record = {'package': file.parent.name, 'name': file.stem,
                  'module': f'{file.parent.name}.{file.stem}', 'path': str(file),
                  'summary': '', 'search': '', 'runnable': False, 'broken': False}
        try:
            tree = ast.parse(file.read_text(encoding='utf-8'))
        except (SyntaxError, ValueError, UnicodeDecodeError, OSError):
            record['broken'] = True
            records.append(record)
            continue
        doc = ast.get_docstring(tree) or ''
        for line in doc.splitlines():
            if line.strip():
                record['summary'] = line.strip()
                break
        # Фразы «Ищут словами:» — те же, что индексирует общий слой у функций; у модуля
        # их докстринг общего слоя не видит вовсе, и без них модуль ищется только
        # заголовком.
        rows = [m.group(1) for line in doc.splitlines() if (m := TOOL_CATALOG_SEARCH_ROW.match(line))]
        if rows:
            record['search'] = '; '.join(rows)
        record['runnable'] = _project_tools_main_guard(tree)
        records.append(record)
    return tuple(records)


def project_tools_project(root='.') -> str:
    """Имя проекта для журнала и подписей: `PROJECT_AI_NAME`, иначе — имя каталога корня.

    Порядок важен: имя читается из окружения **после** слоёв `config/config.py`, который
    при импорте грузит `.env` и `.env.local` проекта, — вписать имя в `.env` достаточно,
    задавать его в bin-скрипте негде и незачем. Тот же ярлык пишет `project=` в журнал
    запусков и поисков, по нему же `usage` фильтрует своё.
    """
    name = ''
    try:
        from config.config import config_get  # импорт и есть слой: .env + .env.local
        name = str(config_get(PROJECT_TOOLS_NAME_ENV) or '')
    except Exception:  # noqa: BLE001 — нет слоя config (или dotenv) — голое окружение
        name = os.environ.get(PROJECT_TOOLS_NAME_ENV, '')
    return name.strip() or Path(root).resolve().name


def project_tools_tools(root) -> list[dict]:
    """Запускаемые модули проекта — то, что показывает `list` и ищет `find`."""
    return [r for r in project_tools_index(root) if r['runnable'] and not r['broken']]


def project_tools_list_text(root) -> str:
    """Список инструментов проекта: по пакету — заголовок, по модулю — опись и строка запуска.

    Совпадающие стебли в двух пакетах редки, но строка запуска тогда берётся полная
    (`pkg.mod`) — чтобы напечатанное и запускаемое были одним и тем же. Пустой докстринг
    не скрывается: такой модуль помечен — его не найдёт `find`, и лечится одной строкой.

    Args:
        root: корень проекта.
    """
    records = [r for r in project_tools_index(root) if r['runnable'] or r['broken']]
    stems: dict = {}
    for record in records:
        stems[record['name']] = stems.get(record['name'], 0) + 1

    lines = [f'инструменты {PROJECT_AI_DIR} ({len(records)}); поиск словами — '
             f'{PROJECT_TOOLS_ENTRY} find "<что нужно>"', '']
    package = None
    for record in sorted(records, key=lambda r: (r['package'], r['name'])):
        if record['package'] != package:
            package = record['package']
            lines.append(f'{package}/')
        if record['broken']:
            lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} '
                         '⚠ файл не разбирается (синтаксис/кодировка) — запуска не будет')
            continue
        run = record['module'] if stems[record['name']] > 1 else record['name']
        summary = record['summary'] or '⚠ докстринг пуст — скажи в строку, о чём модуль'
        lines.append(f'  {record["name"]:<{PROJECT_TOOLS_WIDTH}} {summary}')
        lines.append(f'  {"":<{PROJECT_TOOLS_WIDTH}} запуск: {PROJECT_TOOLS_ENTRY} {run} [args…]')
    return '\n'.join(lines)


def project_tools_find_local(query: str, root=None, records=None, limit: int = 0) -> list[dict]:
    """Свои находки по докстрингам модулей — то, чего общий слой не индексирует.

    Общий слой ранжирует докстринги **функций**, а намерение модуля живёт в докстринге
    **модуля** (первая строка, та же, что в `list`, и строки «Ищут словами: ...» под
    ней). Чтобы такой модуль не терялся в
    удачной выдаче, его ранжируют здесь; база решает, какие находки сильны и сколько
    встанут первыми. Родство лексическое: то же слово, общее начало, вхождение —
    морфологию заменяет только основной путь, `tool_find`.

    Args:
        query: что нужно сделать, обычными словами.
        root: корень проекта; опись берётся из каталогов его инструментов.
        records: готовая опись (`project_tools_index`); пусто — опись `root`.
        limit: сколько кандидатов вернуть; 0 — потолок общего слоя.

    Returns:
        list[dict]: записи описи с полем `score`, лучшие первыми; без совпадений — пусто.
        Имена полей те, что ждёт база: `name`, `summary`, `module` — по нему база узнаёт
        модуль, уже показанный общим слоем.
    """
    from tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_STOP

    tokens = set(_project_tools_tokens(query, TOOL_FIND_STOP))
    records = project_tools_index(root) if records is None else records

    out = []
    for record in records:
        if record['broken'] or not record['runnable']:
            continue
        haystacks = {'name': record['name'].replace('_', ' ').lower(),
                     'summary': record['summary'].lower(),
                     'search': (record.get('search') or '').lower()}
        score = 0.0
        best = {}
        for token in tokens:
            for field, weight in PROJECT_TOOLS_FIND_WEIGHT.items():
                kin = max((_project_tools_kin(token, word)
                           for word in haystacks[field].split()), default=0.0)
                score += weight * kin
                best[token] = max(best.get(token, 0.0), kin)
        if score:
            item = dict(record)
            item['score'] = round(score, 2)
            # Покрытие — как у общего слоя: качеством слов, а не их числом. Без него
            # модуль, подобранный одним общим словом, выглядел бы закрытым целиком,
            # и цепочка на мягких разделителях склеивалась бы в один шаг.
            item['coverage'] = round(sum(best.values()) / len(tokens), 2) if tokens else 0.0
            out.append(item)

    out.sort(key=lambda item: (-item['score'], item['module']))
    return out[:(limit or TOOL_FIND_LIMIT)]


def project_tools_resolve(name: str, root='.', records=None) -> dict:
    """Что делает точка входа с именем запуска: короткое → `pkg.mod`, неизвестное → подсказки.

    Args:
        name: как позвали модуль — короткое (`db_query`), полное (`db_.db_query`) или
            через дефис (`db-query` — то же, что подчёркивание).
        root: корень проекта; короткое ищется файлом в каталогах его инструментов
            (`project_ai/*/` и унаследованный `src/*/`), полное — файлом там же или в
            `py_modules/` проекта, а не найдясь файлом — импортируемостью.
        records: готовая опись (`project_tools_index` любого корня); с ней файлов не
            трогается вовсе — короткое ищется по записям, полное дополняется проверкой
            импортируемости (слоевые модули в проектную опись не входят).

    Returns:
        dict: `module` — дот-имя (пусто, если такого нет), `known` — заведомо ли оно,
        `suggest` — близкие имена для неизвестного: короткие и полные имена своих
        инструментов плюс полные имена py_modules (опечатка в слоевом имени тоже
        подсказывается).

    Хук `project_ai_resolve` здесь ни при чём: он печатает сам и спрашивается диспетчером
    перед подсказкой, а не всяким, кто зовёт резолвер.
    """
    flat = name.replace('-', '_')

    if records is not None:
        if '.' in name:
            known = name in {r['module'] for r in records} or _project_tools_spec(name) is not None
            return {'module': name if known else '', 'known': known,
                    'suggest': [] if known else project_tools_suggest(name, records=records)}
        module = _project_tools_short_records(flat, records)
        return {'module': module, 'known': bool(module), 'suggest':
                [] if module else project_tools_suggest(name, records=records)}

    if '.' in name:
        known = bool(_project_tools_file(flat, root)) or _project_tools_spec(name) is not None
        return {'module': name if known else '', 'known': known,
                'suggest': [] if known else project_tools_suggest(name, root)}

    module = _project_tools_short(flat, root)
    if module:
        return {'module': module, 'known': True, 'suggest': []}
    return {'module': '', 'known': False, 'suggest': project_tools_suggest(name, root)}


def project_tools_suggest(name: str, root='.', n: int = PROJECT_TOOLS_SUGGEST,
                          records=None) -> list[str]:
    """Близкие имена: на что похожа опечатка в запуске (`difflib` по живой описи).

    Без `records` корпус — опись каталогов инструментов проекта плюс полные и короткие
    имена слоя (опечатка в слоевом имени, полном и коротком, тоже подсказывается); с
    `records` — только переданная опись, файлов не касается никто.
    """
    pool = set()
    for record in project_tools_index(root) if records is None else records:
        pool.add(record['name'])
        pool.add(record['module'])
    if records is None:
        for file in sorted(_project_tools_layer(root).glob('*/*.py')):
            if file.stem not in PROJECT_TOOLS_SKIP and not file.stem.endswith(PROJECT_TOOLS_SUFFIX_SKIP):
                pool.add(f'{file.parent.name}.{file.stem}')
                pool.add(file.stem)              # короткое имя слоя тоже подсказывается
    return difflib.get_close_matches(name.replace('-', '_'), sorted(pool), n=n, cutoff=0.6)


def project_tools_run(module: str, argv: list, project: str) -> int:
    """Выполнить модуль и записать запуск в журнал: `rc`, секунды, номер сессии — в `tool_usage`.

    Падение отличается от отказа (`tool_run`: необработанное исключение — 70), а в журнал
    идёт и то и другое; аргументы не пишутся никогда — в них бывают ключи. Запись молчит
    при сбое и при `TOOL_USAGE_OFF=1` — журнал не должен ломать запуск.

    Args:
        module: дот-имя (`hello_.hello_world`).
        argv: аргументы модуля.
        project: имя проекта (`project_tools_project`) — по нему `usage` фильтрует журнал.

    Returns:
        int: код возврата модуля; он же — код возврата точки входа.
    """
    from tool_.tool_run import tool_run
    from tool_.tool_usage import tool_usage_log

    started = time.monotonic()
    rc = tool_run(module, list(argv))
    tool_usage_log('run', project, name=module, rc=rc, sec=round(time.monotonic() - started, 2))
    return rc


def project_tools_usage(project: str, root, days: int = 0, probe: bool = False,
                        top: int = 10, path: str = '') -> str:
    """Сводка журнала по проекту: что запускают, что не находится и почему.

    Без `--probe` нетронутые инструменты делятся на «показывались» и «не показывались»;
    с `--probe` каждому ещё задаётся вопрос его собственным описанием — не найденный по
    нему помечается `unfindable`: дефект описи, а не редкость. Проба гоняет поиск по
    каждому инструменту, это секунды на каждый.

    Args:
        project: имя проекта (`project_tools_project`) — по нему фильтр журнала.
        root: корень проекта — из него опись инструментов для пробы и «нетронутых».
        days: окно в днях; 0 — всё время.
        probe: проверить находимость каждого инструмента по его описанию.
        top: сколько самых частых показать.
        path: свой файл журнала; пусто — общий (`TOOL_USAGE_FILE` или `~/.cache`).
    """
    from tool_.tool_usage import (tool_usage_format, tool_usage_load, tool_usage_probe,
                                  tool_usage_stats)

    inventory = [{'module': t['module'], 'summary': t['summary']} for t in project_tools_tools(root)]
    ranks = tool_usage_probe(inventory, project_tools_find_class(root).search) if probe else None
    events = tool_usage_load(path, days, project)
    if not events and not probe:
        return (f'журнал пуст: запусков и поисков ещё не было (пишется с вызова '
                f'{PROJECT_TOOLS_ENTRY}; искать — {PROJECT_TOOLS_ENTRY} find "<что нужно>")')
    return tool_usage_format(tool_usage_stats(events, inventory, ranks), top, len(inventory))


def project_tools_load(file, name: str):
    """Модуль проекта по пути: фиксированное имя не должно осесть в `sys.modules` из чужого корня.

    Файла нет — None без шума (файл опционален). Ошибка при исполнении — тоже None, но
    на stderr: сломанный хук, поисковый файл или реестр не должны выглядеть как «проект
    их не завёл».

    Args:
        file: путь к файлу (`project_ai/project_ai_/project_ai_find.py` — путь от корня проекта).
        name: дот-имя для spec (`project_ai_...`); под ним модуль осядет в системном
            кэше — поэтому грузящий обязан давать уникальное имя, а не полагаться на путь.
    """
    file = Path(file)
    if not file.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, file)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 — чужой код: ронять диспетчер нельзя
        print(f'⚠ {file.relative_to(file.parents[2]) if len(file.parents) > 2 else file}: {exc}',
              file=sys.stderr)
        return None
    return module


def project_tools_find_class(root='.'):
    """Класс поиска проекта: наследник `ToolFindProject` из `project_ai/project_ai_/project_ai_find.py` или дефолтный.

    Файл грузится по пути, а не импортируется по имени: имя фиксировано и одинаково во
    всех проектах, и кэш `sys.modules` не должен подставить класс из чужого корня (у
    немигрированных проектов файл ещё под `src/` — ищется оба корня). Классом
    считается заданный в самом файле (импортированные имена не в счёт) и строящийся без
    аргументов — так его собирает `tool_find_project_main`. Битый или отсутствующий файл —
    не ошибка: поиск идёт дефолтным классом по корням инструментов плюс общий слой,
    человек получает рабочий `find`, а не трейсбака.
    """
    from tool_.tool_find_project import ToolFindProject

    module = project_tools_load(project_tools_declaration(root, PROJECT_TOOLS_FIND_FILE),
                                f'{PROJECT_TOOLS_NS}project_ai_find')
    if module:
        for value in vars(module).values():
            if (isinstance(value, type) and issubclass(value, ToolFindProject)
                    and value.__module__ == module.__name__ and value is not ToolFindProject):
                return value()
    return _project_tools_default_find_cls()(root)


def _project_tools_default_find_cls() -> type:
    """Дефолтный класс поиска — `ToolFindProject` по корням инструментов плюс общий слой (раз за процесс).

    Держится отдельно от тела модуля затем, чтобы импорт базы (а с ней описи слоя) не
    случался при каждом `project_ai/bin/project_ai list` или запуске: `find` и `usage` —
    единственные команды, которым база нужна. Имя входа — общее, `project_ai/bin/project_ai find`,
    поэтому переопределять `entry()` нечем.
    """
    global _PROJECT_TOOLS_FIND_CLS
    if _PROJECT_TOOLS_FIND_CLS is None:
        from tool_.tool_find_project import ToolFindProject

        class ProjectToolsFind(ToolFindProject):
            """Поиск словами проекта без своего поискового файла: корни инструментов плюс общий слой."""

            def __init__(self, root='.'):
                self._root = Path(root)

            def roots(self) -> list:
                """Инструменты проекта — `project_ai/` и унаследованный `src/`; их подкаталоги и есть namespace-ы описи."""
                return project_ai_tool_dirs(self._root)

            def local(self, query: str, limit: int) -> list[dict]:
                """Находки по докстрингам модулей — то, чего общий слой не индексирует."""
                return project_tools_find_local(query, root=self._root, limit=limit)

        _PROJECT_TOOLS_FIND_CLS = ProjectToolsFind
    return _PROJECT_TOOLS_FIND_CLS


_PROJECT_TOOLS_FIND_CLS: type | None = None


# ---------------------------------------------------------------------- scaffold

# Файлы scaffold: путь относительно корня → шаблон из `project_/template/`; `None` — пустая
# обвязка пакета. Пути фиксированы: точка входа и инфраструктура одинаковы во всех проектах.
PROJECT_TOOLS_SCAFFOLD = {
    PROJECT_TOOLS_ENTRY: 'bin.sh.tmpl',
    PROJECT_TOOLS_FIND_FILE: 'find.py.tmpl',
    f'{PROJECT_AI_DIR}/{PROJECT_TOOLS_NS}/__init__.py': None,
    PROJECT_TOOLS_ENV_FILE: 'env.py.tmpl',
    PROJECT_TOOLS_SERVICES_FILE: 'services.py.tmpl',
    PROJECT_TOOLS_DOCTOR_FILE: 'doctor.py.tmpl',
    PROJECT_TOOLS_LOGS_FILE: 'logs.py.tmpl',
    PROJECT_TOOLS_REPORT_FILE: 'report.py.tmpl',
    PROJECT_TOOLS_RELEASE_FILE: 'release.py.tmpl',
    f'{PROJECT_AI_DIR}/hello_/hello_world.py': 'hello_world.py.tmpl',
    f'{PROJECT_AI_DIR}/hello_/hello_world_test.py': 'hello_world_test.py.tmpl',
    f'{PROJECT_AI_DIR}/hello_/__init__.py': None,
    '.env.example': 'env.example.tmpl',
    'conftest.py': 'conftest.py.tmpl',
}
# Что дописывается в `.gitignore`: локальные ключи, личные рецепты, своя venv, кэш pytest
# и локальные настройки Claude Code (в них абсолютные пути этой машины) в git не идут.
PROJECT_TOOLS_GITIGNORE = ('.env.local', '.recipe/', '.venv', '__pycache__/',
                           '.claude/settings.local.json')
# Маркер секции в `CLAUDE.md` — по нему сверяется идемпотентность правки, а не по имени файла.
PROJECT_TOOLS_CLAUDE_MARK = '## Инструменты: сначала поиск'
# Границы секции: между ними — текст слоя, вне их — текст проекта; по ним секция и
# заменяется целиком (старые секции без маркеров находятся по заголовку).
PROJECT_TOOLS_CLAUDE_BEGIN = '<!-- project_ai:begin -->'
PROJECT_TOOLS_CLAUDE_END = '<!-- project_ai:end -->'
# Строка glue: один namespace — два дома (`project_ai/<ns>/` и слой `py_modules/<ns>/`).
PROJECT_TOOLS_NS_GLUE = "__path__ = __import__('pkgutil').extend_path(__path__, __name__)"


def project_tools_init(root='.') -> list[tuple]:
    """Развернуть инструменты проекта: точка входа, поиск, пример, конфиги — не трогая своё.

    Имя не нужно: всё разложенное ищется по общим путям (`project_ai/bin/project_ai`,
    `project_ai/project_ai_/`), а имя проекта для журнала берётся из `PROJECT_AI_NAME`
    или из каталога корня. Идемпотентен: существующий файл остаётся как есть (`skipped`)
    — проект мог править его руками; так же ведёт себя и файл, который у немигрированного
    проекта лежит под унаследованным `src/` — новый шаблон на него не накладывается.
    Правятся только дописываемые: `.gitignore` получает недостающие строки, а секция
    `CLAUDE.md` — слой целиком: между маркерами `project_ai:begin`/`project_ai:end`
    живёт текст слоя, и устаревшая секция (в том числе старая, без маркеров)
    заменяется, вне маркеров файл остаётся байт в байт. Вход получает бит исполнения.

    Args:
        root: корень проекта; по умолчанию текущий каталог.

    Returns:
        list[tuple]: `(путь относительно корня, 'created' | 'appended' | 'skipped')`
        по каждому затронутому файлу, в порядке касания.
    """
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)     # корня мог ещё не быть — `init` с нуля
    report = []

    for rel, template in PROJECT_TOOLS_SCAFFOLD.items():
        file = root / rel
        if (file.exists() or rel == PROJECT_TOOLS_ENTRY and (root / PROJECT_LEGACY_ENTRY).is_file()
                or template and _project_tools_declaration_legacy(root, rel)):
            # своё (в том числе под src/ и старый вход) не трогаем: второй вход проекту не нужен
            report.append((rel, 'skipped'))
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        if template:
            file.write_text(_project_tools_template(template).read_text(encoding='utf-8'),
                            encoding='utf-8')
        else:
            file.write_text('', encoding='utf-8')
        if rel == PROJECT_TOOLS_ENTRY:
            file.chmod(file.stat().st_mode | 0o755)
        report.append((rel, 'created'))

    # `.env.example` уже принадлежит проекту (Laravel: он в .gitignore, там свои секреты) —
    # не правим и не конкурируем с ним: пример ключей слоя кладём в project_ai/.env.example.
    if (root / '.env.example').is_file():
        rel = f'{PROJECT_AI_DIR}/.env.example'
        report.append((rel, _project_tools_write_template(root, rel, 'env.example.tmpl')))

    for rel, marks in (('.gitignore', PROJECT_TOOLS_GITIGNORE),):
        file = root / rel
        have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
        missing = [mark for mark in marks if mark not in have]
        if not missing:
            report.append((rel, 'skipped'))
            continue
        chunk = '\n'.join(_project_tools_appended(rel, missing))
        file.write_text((have.rstrip('\n') + '\n\n' + chunk + '\n') if have else chunk + '\n',
                        encoding='utf-8')
        report.append((rel, 'appended' if have else 'created'))

    report.append(('CLAUDE.md', project_tools_claude_update(root)))

    # Совпавшие namespace-ы: один пакет в проекте и в слое — это glue, а не тихая война PYTHONPATH.
    for dir in sorted(d for src in project_ai_tool_dirs(root) for d in src.glob('*')
                      if d.is_dir() and d.name.endswith('_')):
        rel, action = project_tools_init_namespace(root, dir.name)
        if action != 'skipped':           # в отчёте — только реально тронутые файлы
            report.append((rel, action))

    return report


def project_tools_claude_update(root='.') -> str:
    """Секция инструментов в `CLAUDE.md`: дописать, заменить устаревшую или не трогать.

    Текст слоя живёт между маркерами `project_ai:begin`/`project_ai:end`; вне их —
    текст проекта, он остаётся байт в байт. Секция без маркеров (её писали до
    появления маркеров) находится по заголовку `## Инструменты: сначала поиск`
    и до следующего `## ` или конца файла — и тоже заменяется целиком.

    Args:
        root: корень проекта.

    Returns:
        str: 'created' | 'replaced' | 'appended' | 'skipped' — что сделано с файлом.
    """
    root = Path(root).resolve()
    file = root / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    body = _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8').rstrip('\n')

    if PROJECT_TOOLS_CLAUDE_BEGIN in have and PROJECT_TOOLS_CLAUDE_END in have:
        start, end = have.index(PROJECT_TOOLS_CLAUDE_BEGIN), have.index(PROJECT_TOOLS_CLAUDE_END)
        if end >= start and have[start:end + len(PROJECT_TOOLS_CLAUDE_END)] == body:
            return 'skipped'
        file.write_text(have[:start] + body + have[end + len(PROJECT_TOOLS_CLAUDE_END):],
                        encoding='utf-8')
        return 'replaced'

    if PROJECT_TOOLS_CLAUDE_MARK in have:                  # старый формат: от заголовка до `## `
        start = have.index(PROJECT_TOOLS_CLAUDE_MARK)
        nxt = have.find('\n## ', start)
        head = have[:start].rstrip('\n')
        tail = have[nxt + 1:] if nxt >= 0 else ''
        file.write_text((head + '\n\n' if head else '') + body
                        + ('\n\n' + tail if tail else '\n'), encoding='utf-8')
        return 'replaced'

    chunk = body + '\n'
    file.write_text((have.rstrip('\n') + '\n\n' + chunk) if have else chunk, encoding='utf-8')
    return 'created' if not have else 'appended'


def project_tools_claude_state(root='.') -> tuple:
    """Секция инструментов в `CLAUDE.md`: (есть ли, актуальна ли) — для доктора и setup-а.

    Args:
        root: корень проекта.

    Returns:
        tuple: (bool, bool) — (секция найдена, совпадает с шаблоном слоя).
    """
    file = Path(root).resolve() / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    body = _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8').rstrip('\n')
    if PROJECT_TOOLS_CLAUDE_BEGIN in have and PROJECT_TOOLS_CLAUDE_END in have:
        start, end = have.index(PROJECT_TOOLS_CLAUDE_BEGIN), have.index(PROJECT_TOOLS_CLAUDE_END)
        return True, end >= start and have[start:end + len(PROJECT_TOOLS_CLAUDE_END)] == body
    found = PROJECT_TOOLS_CLAUDE_MARK in have
    return found, found and body in have                   # старый текст не равен шаблону


def project_tools_init_namespace(root='.', ns: str = '') -> tuple:
    """Сшить один namespace проекта и слоя: `pkgutil.extend_path` в `<корень инструментов>/<ns>/__init__.py`.

    Когда в проекте есть `project_ai/<ns>/` (у немигрированных — `src/<ns>/`), а в
    py_modules — `<ns>/` с тем же именем, импорт `ns_.что_угодно` берёт пакет целиком у
    победителя `PYTHONPATH`: проект не видит модулей слоя, слой — проектных. Одна строка
    `extend_path` делает пакет двухдомным, и обе половины остаются импортными. Касается
    только коллизии: без одинакового имени в слое править нечего.

    Args:
        root: корень проекта.
        ns: имя пакета (`db_`); права — как у `init`: своё не перезаписывается.

    Returns:
        tuple: `(путь относительно корня, 'created' | 'appended' | 'skipped')`;
        `skipped` — ни коллизии, ни правки не нужно (glue уже в файле).
    """
    root = Path(root).resolve()
    layer = Path(__file__).resolve().parents[1]
    if not (layer / ns).is_dir():
        return (f'{PROJECT_AI_DIR}/{ns}/__init__.py', 'skipped')   # коллизии нет — править нечего
    for src in project_ai_tool_dirs(root):
        file = src / ns
        if not file.is_dir():
            continue
        rel = str(file.relative_to(root)) + '/__init__.py'   # правка-то в файле обвязки
        init = file / '__init__.py'
        have = init.read_text(encoding='utf-8', errors='replace') if init.is_file() else ''
        if PROJECT_TOOLS_NS_GLUE in have:
            return (rel, 'skipped')                       # glue уже на месте
        if have.strip():
            init.write_text(have.rstrip('\n') + f'\n\n{PROJECT_TOOLS_NS_GLUE}\n', encoding='utf-8')
            return (rel, 'appended')                      # чужой код не трогаем, только дописка
        init.write_text(f'# Тот же пакет, что в py_modules: модули живут в обоих каталогах.\n'
                        f'{PROJECT_TOOLS_NS_GLUE}\n', encoding='utf-8')
        return (rel, 'created')
    return (f'{PROJECT_AI_DIR}/{ns}/__init__.py', 'skipped')


# -------------------------------------------------------------------- internals

def _project_tools_declaration_legacy(root, rel: str):
    """Файл scaffold под унаследованным корнем: там же, где лежал бы до переезда; нет — None."""
    if not rel.startswith(f'{PROJECT_AI_DIR}/'):
        return None
    file = Path(root) / PROJECT_LEGACY_TOOLS_DIR / rel.split('/', 1)[1]
    return file if file.is_file() else None


def _project_tools_split(argv: list) -> tuple:
    """Начало командной строки: `--root` (оба вида, `--флаг значение` и `=`) до команды."""
    root, i = '.', 0
    while i < len(argv) and str(argv[i]).startswith('-') and argv[i] != '-':
        key, eq, value = str(argv[i]).partition('=')
        if key != '--root':
            break
        if not eq:
            if i + 1 >= len(argv):
                raise SystemExit(f'{key}: нужно значение')
            value = argv[i + 1]
            i += 1
        root = value
        i += 1
    command = str(argv[i]) if i < len(argv) else ''
    return root, command, argv[i + 1:]


def _project_tools_renamed(name: str, root) -> str:
    """Куда переехал инструмент по хуку `project_ai_resolve(name)` проекта; '' — хук молчит.

    Файл `project_ai/project_ai_/project_ai_resolve.py` опционален (scaffold его не создаёт).
    Хук спрашивается, только когда имя не разрешилось locally, — перед подсказкой
    «did you mean». Заметку о переименовании печатает сам хук: диспетчер не знает, что
    именно проект хочет сказать человеку.
    """
    module = project_tools_load(project_tools_declaration(root, PROJECT_TOOLS_RESOLVE_FILE),
                                f'{PROJECT_TOOLS_NS}project_ai_resolve')
    hook = getattr(module, 'project_ai_resolve', None) if module else None
    if not callable(hook):
        return ''
    try:
        return str(hook(name) or '')
    except Exception as exc:  # noqa: BLE001 — сломанный хук не отменяет подсказки
        print(f'⚠ project_ai_resolve: {exc}', file=sys.stderr)
        return ''


def project_tools_init_text(report: list) -> str:
    """Отчёт scaffold-а текстом: `+` создан, `~` дописан, `=` пропущен — по строке на файл."""
    marks = {'created': '+', 'appended': '~', 'replaced': '~', 'skipped': '='}
    return '\n'.join(f'{marks[action]} {rel}' for rel, action in report)


def _project_tools_init_cmd(root: Path, rest: list) -> int:
    """`init [--root .]`: свои флаги не спорят с флагами диспетчера; имени нет — оно общее."""
    ap = argparse.ArgumentParser(
        prog='project_tools init',
        description=f'Поднять инструменты проекта: точку входа {PROJECT_TOOLS_ENTRY}, поисковый '
                    'класс, пример, конфиги. Идемпотентно: существующее не перезаписывается.')
    ap.add_argument('--root', default=str(root))
    ns = ap.parse_args(rest)
    print(project_tools_init_text(project_tools_init(ns.root)))
    print(f'готово: {PROJECT_TOOLS_ENTRY} list; проверка — {PROJECT_TOOLS_ENTRY} hello_world '
          f'&& pytest {PROJECT_AI_DIR}',
          file=sys.stderr)
    return 0


def project_tools_migrate_plan(root) -> list[tuple]:
    """План переноса унаследованной раскладки: `(дело, показ, аргумент)` по каждому шагу.

    Пусто — переносить нечего: ни унаследованного `src/`, ни старого входа. Дела:
    `mv` — `git mv` (корень инструментов `src/` → `project_ai/`, вход `bin/project_ai`
    → `project_ai/bin/project_ai`), `rm` — старый вход при уже заведённом новом,
    `entry` — точка входа поверх шаблона слоя (путь к корню и PYTHONPATH по новой
    глубине), `edit` — путь к инструментам текстом в `conftest.py` и поисковом
    классе, `check` — то, что за человека не додумывается.
    """
    root = Path(root)
    legacy, fresh = root / PROJECT_LEGACY_TOOLS_DIR, root / PROJECT_AI_DIR
    old_entry, new_entry = root / PROJECT_LEGACY_ENTRY, root / PROJECT_AI_ENTRY
    if not legacy.is_dir() and not old_entry.is_file():
        return []
    plan = []
    if legacy.is_dir():
        if fresh.exists():
            plan.append(('check', f'{PROJECT_LEGACY_TOOLS_DIR}/ соседствует с {PROJECT_AI_DIR}/'
                                  f' — сольй остатки в {PROJECT_AI_DIR}/ и снеси '
                                  f'{PROJECT_LEGACY_TOOLS_DIR}/', ''))
        else:
            plan.append(('mv', f'git mv {PROJECT_LEGACY_TOOLS_DIR} {PROJECT_AI_DIR}',
                         (PROJECT_LEGACY_TOOLS_DIR, PROJECT_AI_DIR)))
    if old_entry.is_file():
        if new_entry.exists():
            plan.append(('rm', f'git rm {PROJECT_LEGACY_ENTRY} — дублирует новый вход',
                         PROJECT_LEGACY_ENTRY))
        else:
            plan.append(('mv', f'git mv {PROJECT_LEGACY_ENTRY} {PROJECT_AI_ENTRY}',
                         (PROJECT_LEGACY_ENTRY, PROJECT_AI_ENTRY)))
    if new_entry.is_file() or old_entry.is_file():
        plan.append(('entry', f'{PROJECT_AI_ENTRY} — поверх шаблона слоя'
                              ' (путь к корню и PYTHONPATH по новой глубине)', ''))
    for file, rel, old, _ in _project_tools_migrate_edits(root):
        if file.is_file() and old in file.read_text(encoding='utf-8', errors='replace'):
            plan.append(('edit', f'{rel}: путь к инструментам станет {PROJECT_AI_DIR}', rel))
        elif file.is_file():
            plan.append(('check', f'{rel}: путь к инструментам правится руками', rel))
    return plan


def project_tools_migrate(root, apply: bool = False) -> tuple[str, int]:
    """Выполнить перенос (или показать план — по умолчанию): `(текст, rc)`; 1 — есть что править руками.

    Args:
        root: корень проекта.
        apply: False — только план (dry-run по умолчанию: чужие файлы не двигаются),
            True — выполнить план: `git mv`, точку входа и правки текста.
    """
    root = Path(root)
    plan = project_tools_migrate_plan(root)
    if not plan:
        return (f'{PROJECT_AI_DIR}/ уже на месте, унаследованной раскладки нет'
                ' — переносить нечего', 0)
    if not apply:
        return ('\n'.join(['план (повтори с --apply):'] + [f'  {what}' for _, what, _ in plan]), 0)
    lines, rc = [], 0
    for kind, what, arg in plan:
        if kind == 'mv':
            move = _project_tools_migrate_move(root, *arg)
            lines.append(f'+ {what}' if move == 0 else
                         (f'+ {what} — перемещением без git' if move == -1
                          else f'✗ {what}: не вышло'))
            rc = rc or (0 if move >= 0 else 1)
        elif kind == 'rm':
            _project_tools_migrate_rm(root / arg, str(root))
            lines.append(f'- {what}')
        elif kind == 'entry':
            file = root / PROJECT_AI_ENTRY
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(_project_tools_template('bin.sh.tmpl').read_bytes())
            file.chmod(file.stat().st_mode | 0o755)
            lines.append(f'~ {what}')
        elif kind == 'edit':
            for file, rel, old, new in _project_tools_migrate_edits(root):
                if rel == arg and file.is_file():
                    file.write_text(file.read_text(encoding='utf-8').replace(old, new),
                                    encoding='utf-8')
                    if rel == PROJECT_TOOLS_FIND_FILE:
                        _project_tools_migrate_find_import(file)
                    lines.append(f'~ {what}')
        else:
            lines.append(f'⚠ {what}')
            rc = 1
    bin_dir = root / 'bin'        # опустевший от входа bin/ проекту не нужен
    if bin_dir.is_dir() and not any(bin_dir.iterdir()):
        bin_dir.rmdir()
    return ('\n'.join(lines), rc)


def _project_tools_migrate_cmd(root: Path, rest: list) -> int:
    """`migrate [--apply]`: перенос `src/` + `bin/project_ai` → `project_ai/` (по умолчанию — план)."""
    ap = argparse.ArgumentParser(
        prog='project_tools migrate',
        description='Перенести унаследованную раскладку: git mv src/ в project_ai/ и '
                    'bin/project_ai в project_ai/bin/project_ai, точка входа — поверх '
                    'шаблона слоя, пути текстом — правкой. Без --apply показывается '
                    'только план.')
    ap.add_argument('--apply', action='store_true', help='выполнить план, а не показать его')
    ns = ap.parse_args(rest)
    text, rc = project_tools_migrate(root, apply=ns.apply)
    print(text)
    return rc


def _project_tools_migrate_edits(root):
    """Файловые правки переноса: `(файл, путь для показ, что меняется, на что)` — в порядке плана."""
    conftest = root / 'conftest.py'
    find_file = project_tools_declaration(root, PROJECT_TOOLS_FIND_FILE)
    return [
        (conftest, 'conftest.py', f"ROOT / '{PROJECT_LEGACY_TOOLS_DIR}'",
         f"ROOT / '{PROJECT_AI_DIR}'"),
        (find_file, PROJECT_TOOLS_FIND_FILE, f"[ROOT / '{PROJECT_LEGACY_TOOLS_DIR}']",
         'project_ai_tool_dirs(ROOT)'),
    ]


def _project_tools_migrate_find_import(file) -> None:
    """Дописать в поисковый класс импорт корней, которые правкой получил `roots()`."""
    text = file.read_text(encoding='utf-8')
    if 'project_ai_tool_dirs' in text.split('def roots')[0]:
        return
    file.write_text(text.replace('from pathlib import Path',
                                 'from pathlib import Path\n\n'
                                 'from project_.project_ import project_ai_tool_dirs', 1),
                    encoding='utf-8')


def _project_tools_migrate_move(root, src_rel: str, dst_rel: str) -> int:
    """`git mv src_rel dst_rel`; не git-рабочее дерево — перенос без git. 0 — git, -1 — без git, 1 — отказ."""
    import subprocess

    src, dst = root / src_rel, root / dst_rel
    if dst.parent != src.parent:                     # вход: приёмник глубже — каталог нужен заранее
        dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(['git', '-C', str(root), 'mv', src_rel, dst_rel],
                              capture_output=True, text=True)
        if proc.returncode == 0:
            return 0
    except OSError:
        pass
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return -1
    except OSError:
        return 1


def _project_tools_migrate_rm(file, cwd: str) -> None:
    """Снести файл через git, а не git — просто снести; упорство — не повод ронять перенос."""
    import subprocess

    try:
        subprocess.run(['git', '-C', cwd, 'rm', '-q', str(file)], capture_output=True)
    except OSError:
        pass
    if file.exists():
        try:
            file.unlink()
        except OSError:
            pass


def _project_tools_setup_cmd(root: Path, rest: list) -> int:
    """`setup`: scaffold плюс чеклист готовности; механика — `project_.project_setup`."""
    try:
        from project_.project_setup import project_setup_main
    except ImportError as exc:  # без dotenv machinery доктора не поднимется — сказать, а не трусбак
        req = Path(__file__).resolve().parents[1] / 'requirements-tools.txt'
        print(f'для setup не хватает зависимости ({exc}): '
              f'{sys.executable} -m pip install -r {req}', file=sys.stderr)
        return 1
    return project_setup_main(root, rest)


def _project_tools_usage_cmd(project: str, root: Path, rest: list) -> int:
    """`usage [--days N] [--probe] [--top N] [--file ФАЙЛ]` — флаги поверх `project_tools_usage`."""
    ap = argparse.ArgumentParser(prog='project_tools usage',
                                 description='Статистика запусков и поисков этого проекта.')
    ap.add_argument('--days', type=int, default=0)
    ap.add_argument('--probe', action='store_true', help='проверить находимость по описанию')
    ap.add_argument('--top', type=int, default=10)
    ap.add_argument('--file', default='')
    ns = ap.parse_args(rest)
    print(project_tools_usage(project, root, ns.days, ns.probe, ns.top, ns.file))
    return 0


def _project_tools_template(name: str) -> Path:
    """Файл шаблона из `project_/template/`."""
    return Path(__file__).resolve().parent / 'template' / name


def _project_tools_write_template(root, rel: str, name: str) -> str:
    """Разложить один файл из шаблона, если его ещё нет; вернуть действие для отчёта init."""
    file = Path(root) / rel
    if file.exists():
        return 'skipped'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(_project_tools_template(name).read_text(encoding='utf-8'), encoding='utf-8')
    return 'created'


def _project_tools_appended(rel: str, missing: list) -> list:
    """Строки дописки: секция `CLAUDE.md` берётся из шаблона, `.gitignore` — просто имена."""
    if rel == 'CLAUDE.md':
        text = _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8')
        return [text.rstrip('\n')]
    return list(missing)


def _project_tools_main_guard(tree: ast.Module) -> bool:
    """Есть ли в модуле верхнеуровневая стража `if __name__ == '__main__':` (пуск через `runpy`)."""
    for node in tree.body:
        test = node.test if isinstance(node, ast.If) else None
        if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == '__name__'
                and any(isinstance(c, ast.Constant) and c.value == '__main__'
                        for c in test.comparators)):
            return True
    return False


def _project_tools_tokens(text: str, stop: frozenset) -> list[str]:
    """Слова запроса для местных находок: нижний регистр, не короче `PROJECT_TOOLS_FIND_MIN`.

    ⚠ Список связок взят у общего слоя: ранжировщик местный, а корпус тот же — слово,
    которым описывают намерение («что», «для»), не значит ни в докстринге модуля, ни в
    докстринге функции.
    """
    return [word for word in PROJECT_TOOLS_FIND_SPLIT.split(text.lower())
            if len(word) >= PROJECT_TOOLS_FIND_MIN and word not in stop]


def _project_tools_kin(want: str, token: str) -> float:
    """Родство слова запроса со словом индекса: то же — 1.0, общее начало — 0.9, вхождение — 0.5."""
    if want == token:
        return 1.0
    stem = min(len(want), len(token))
    common = 0
    while common < stem and want[common] == token[common]:
        common += 1
    if common >= PROJECT_TOOLS_FIND_STEM:
        return 0.9
    # вхождение ловит форму слова, а не предлог против слова: короткое слово внутри
    # длинного — совпадение по букве, а не по смыслу, потому и порог по длине
    if min(len(want), len(token)) >= PROJECT_TOOLS_FIND_MIN and (want in token or token in want):
        return 0.5
    return 0.0


def _project_tools_short(flat: str, root) -> str:
    """Короткое имя — `pkg.mod` по файлу `/*/flat.py` в каталогах инструментов, затем `flat_.py`; затем каталог слоя.

    Слой ищется последним: своё имя проекта всегда сильнее однофамильца в `py_modules`;
    внутри проекта порядок корней задаёт `project_ai_tool_dirs`.
    """
    for base in (*project_ai_tool_dirs(root), _project_tools_layer(root)):
        for suffix in ('.py', '_.py'):
            for file in sorted(base.glob(f'*/{flat}{suffix}')):
                if file.stem in PROJECT_TOOLS_SKIP:
                    continue
                if base.name == PROJECT_AI_DIR and file.parent.name in PROJECT_AI_ARTIFACT_DIRS:
                    continue                                   # выход слоя, а не инструмент
                return f'{file.parent.name}.{file.stem}'
    return ''


def _project_tools_layer(root) -> Path:
    """Каталог слоя для коротких имён: `py_modules` проекта, иначе слой, где живёт этот модуль."""
    local = Path(root) / 'py_modules'
    return local if local.is_dir() else Path(__file__).resolve().parents[1]


def _project_tools_short_records(flat: str, records) -> str:
    """То же по описи, что `_project_tools_short` по файлам: `flat`, затем `flat_`."""
    for wanted in (flat, f'{flat}_'):
        for record in records:
            if record['name'] == wanted and record['package'] not in PROJECT_TOOLS_SKIP:
                return record['module']
    return ''


def _project_tools_file(flat: str, root) -> str:
    """Файл полного имени `pkg.mod`: в каталогах инструментов или в `py_modules/` проекта; пусто — нет."""
    parts = flat.replace('.', '/')
    for base in (*project_ai_tool_dirs(root), Path(root) / 'py_modules'):
        if (base / f'{parts}.py').is_file() or (base / parts / '__init__.py').is_file():
            return str(base / parts)
    return ''


def _project_tools_spec(module: str):
    """Модуль по полному имени: spec или None (импортируемость из PYTHONPATH точки входа)."""
    try:
        return importlib.util.find_spec(module)
    except (ImportError, ValueError, ModuleNotFoundError):
        return None


def project_tools_main(argv=None) -> int:
    """CLI-диспетчер: `--root` (его кладёт bin-скрипт), затем команда или имя модуля.

    Имя проекта диспетчер вычисляет сам (`project_tools_project`) и кладёт в окружение:
    поисковый класс и запускаемые модулы видели ту же подпись журнала, что и диспетчер.

    Args:
        argv: аргументы после имени модуля; пусто — `sys.argv[1:]`.

    Returns:
        int: 0 — успех, 2 — имя не нашлось или команда без аргументов; коды запускаемого
        модуля проходят как есть (поиск отвечает своим `SystemExit` из разбора аргументов).
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    root, command, rest = _project_tools_split(argv)
    root = Path(root).resolve()
    project = project_tools_project(root)
    os.environ[PROJECT_TOOLS_NAME_ENV] = project

    if command in ('-h', '--help', 'help'):
        print(f'usage: {PROJECT_TOOLS_ENTRY} <модуль> [args…]  |  list  |  '
              f'find "<что нужно>"  |  usage  |  init  |  setup', file=sys.stderr)
        return 0
    if command == 'init':
        return _project_tools_init_cmd(root, rest)
    if command == 'setup':
        return _project_tools_setup_cmd(root, rest)
    if not command:
        print(f'usage: {PROJECT_TOOLS_ENTRY} <модуль> [args…]   (список — list, '
              'поиск — find "<что нужно>", статистика — usage)', file=sys.stderr)
        return 2
    if command == 'list':
        print(project_tools_list_text(root))
        return 0
    if command == 'find':
        code = project_tools_find_class(root).main(rest)
        return int(code or 0)
    if command == 'usage':
        return _project_tools_usage_cmd(project, root, rest)

    got = project_tools_resolve(command, root)
    if not got['module']:
        renamed = _project_tools_renamed(command, root)
        target = project_tools_resolve(renamed, root)['module'] if renamed else ''
        if target:
            return project_tools_run(target, rest, project)
        suggest = ', '.join(got['suggest']) or 'ничего близкого'
        print(f'unknown module {command}; did you mean: {suggest}?', file=sys.stderr)
        print(f'  поиск словами: {PROJECT_TOOLS_ENTRY} find "{command}"   '
              f'полный список: {PROJECT_TOOLS_ENTRY} list', file=sys.stderr)
        return 2
    return project_tools_run(got['module'], rest, project)


if __name__ == '__main__':
    sys.exit(project_tools_main())
