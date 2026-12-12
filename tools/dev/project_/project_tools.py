"""
Диспетчер инструментов проекта: `cct` над своими `.clacoto/tools/<ns>_/`
и общим слоем Clacoto.

Проект, подключивший clacoto подмодулем, получает вторую половину инструментов — свои
модули в `.clacoto/tools/`. Запускать их голым `python -m` значит каждый раз вспоминать
`PYTHONPATH`, а поиск без своих корней видит только слой. Здесь механика одной точки
входа: `cct` кладёт в PATH плагин (вне плагина — ссылка `~/.local/bin/cct`), а этот
модуль зовётся с `--root` найденного проекта. Входа в самом проекте больше нет —
файл `.clacoto/bin/cct` остался лишь приметой немигрированной раскладки, его сносит
`migrate`. У проектов, не перенёсших раскладку, инструменты ещё в унаследованных
каталогах (`.clacoto/`, `project_ai/`, `src/`): корни и строки запуска
включают их вторыми (напоминание о переносе печатает `setup`).

* `list` — все инструменты `.clacoto/tools` с первой строкой докстринга и точной строкой
  запуска;
* `find "<что нужно>"` — поиск словами: класс из
  `.clacoto/tools/clacoto_/clacoto_find.py`, если он в проекте есть, иначе дефолтный — по
  корням `.clacoto/tools` (плюс унаследованные) плюс общий слой;
* `usage` — сводка журнала `tool_usage` по этому проекту (что запускают, что не находится);
* запуск инструмента — коротким именем (`<файл>` → `.clacoto/tools/*/<файл>.py`, затем
  `<файл>_.py`, дефис равен подчёркиванию) или полным `ns_.module` (полное работает и для
  Clacoto); у неизвестного имени сначала спрашивается хук `clacoto_resolve` из
  `.clacoto/tools/clacoto_/clacoto_resolve.py` (переименованные инструменты), и лишь
  потом — `did you mean` по близким именам вместо python-трейсбака;
* `init` — scaffold раскладки с нуля (шаблоны в `project_/template/`):
  `tools/clacoto_/` с поисковым классом, пример инструмента с тестом,
  `.env.example`, секция `CLAUDE.md`, `conftest.py` для `pytest`. Точку входа не
  создаёт — её даёт плагин. Идемпотентен: существующее не перезаписывает.
* `migrate` — перенос унаследованной раскладки в `.clacoto/tools/`: `git mv` плюс
  правки `conftest.py`, корня поиска и текстов, снос упразднённого входа, переезд
  тестов тем; по умолчанию только показывает план.

Имя проекта — в журнал (`project=`) и в подписи: `CLACOTO_NAME` из окружения, причём
после слоёв `config/config.py`, так что достаточно вписать его в `.env` проекта; по
умолчанию — имя каталога корня.

Каждый запуск пишется в журнал `tool_usage` (`run` с `rc`, секундами и номером сессии) —
точка входа не обязана быть python-скриптом ради статистики: журнал ведёт этот модуль, а
хук Bash (`claude_hook_tool_usage`) такие команды пропускает, чтобы не считать дважды.

    cct find "разовый запрос к базе"
    cct <короткое-имя> [args…]                # вход — `cct` плагина
    python3 -m project_.project_tools init [--root .]
    python3 -m project_.project_tools --root <корень> <команда|модуль> [args…]
"""
import argparse
import ast
import difflib
import importlib.util
import os
import re
import shlex
import sys
import time
from functools import lru_cache
from pathlib import Path

# Файл запускают и путём (`python3 .clacoto/core/tools/dev/project_/project_tools.py`).
# Тогда первым
# в путях лежит каталог файла, и `import project_` находит не пакет, а соседний модуль.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

# Имя каталога инструментов берётся единственно откуда — из константы слоя; здесь же
# список подпапок-артефактов, каталог своих инструментов и унаследованные корни.
from project_.project_ import (CLACOTO_ARTIFACT_DIRS, CLACOTO_CORE_NAME,
                               CLACOTO_DIR, CLACOTO_ENTRY,
                               CLACOTO_LEGACY_DIR, CLACOTO_LEGACY_ENTRY, CLACOTO_SRC_LEGACY_DIR,
                               CLACOTO_TOOLS_NAME,
                               CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR,
                               PROJECT_LEGACY_ENTRY, PROJECT_LEGACY_SUBMODULE_DIR,
                               PROJECT_LEGACY_TOOLS_DIR, clacoto_env_value, clacoto_src_leftovers,
                               clacoto_tool_dirs, project_entry_shown,
                               project_layout_legacy_notice)

# Упразднённый вход проекта — адрес приметы перехода: его снимают `init`-обход
# немигрированных проектов и `migrate` (`git rm`). Строки запуска так называют
# `cct` из плагина: одно имя во всех проектах (`project_entry_shown`).
PROJECT_TOOLS_ENTRY = CLACOTO_ENTRY
# Инфраструктура проекта в общем именном пространстве: поисковый класс и хук переименований
# живут в `src/clacoto_/` и ищутся там; у неперенёсших раскладку — тем же хвостом под
# прежними корнями (`.clacoto/`, `project_ai/`, `src/` — см. `project_tools_declaration`).
PROJECT_TOOLS_NS = 'clacoto_'
PROJECT_TOOLS_FIND_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_find.py'
PROJECT_TOOLS_RESOLVE_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_resolve.py'
# Файлы объявлений doctor, logs, report и release: те же фиксированные пути, что у find/resolve.
PROJECT_TOOLS_DOCTOR_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_doctor.py'
PROJECT_TOOLS_LOGS_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_logs.py'
PROJECT_TOOLS_REPORT_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_report.py'
PROJECT_TOOLS_RELEASE_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_release.py'
PROJECT_TOOLS_ENV_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_env.py'
PROJECT_TOOLS_SERVICES_FILE = f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/clacoto_services.py'
# Имя проекта для журнала и подписей; `_PYTHON` — только в шаблоне bin и `.env.example`.
PROJECT_TOOLS_NAME_ENV = 'CLACOTO_NAME'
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
    """Файл объявления проекта по каноническому пути: где он лежит на деле.

    Константы `PROJECT_TOOLS_*_FILE` задают свежий путь (`tools/clacoto_/` внутри
    `.clacoto/`); у проекта, который ещё не перенёс раскладку, тот же файл лежит
    прямо в `.clacoto/` или под унаследованным корнем — и под прежним именем
    namespace-а. Возвращается тот вариант, что есть на диске (при нескольких —
    свежайший); отсутствующий файл опционален, грузчик на него не обижается.

    Args:
        root: корень проекта; если он указывает внутрь `.clacoto/` — объявления
            ищутся и в корне проекта над ним (см. `_project_tools_roots`).
        rel: канонический путь объявления (`clacoto_/clacoto_find.py` в `.clacoto/tools/`).

    Returns:
        Path: путь от корня — существующий, если хотя бы один вариант есть.
    """
    for base in _project_tools_roots(root):
        for stem in _project_tools_stems(rel):
            for name in (CLACOTO_TOOLS_DIR, CLACOTO_DIR, CLACOTO_LEGACY_DIR,
                         PROJECT_LEGACY_TOOLS_DIR):
                for cand in _project_tools_tails(stem):
                    file = base / name / cand
                    if file.is_file():
                        return file
    return Path(root) / CLACOTO_TOOLS_DIR / _project_tools_stems(rel)[0]


def _project_tools_roots(root) -> list:
    """Корни, где искать объявления: данный плюс корень проекта над ним.

    Проекты выводят путь к себе из `__file__` инструментов (`Path(mod.__file__).parents[2]`);
    с переездом инструментов на этаж глубже такой корень указывает внутрь `.clacoto/tools/`.
    Объявления лежат и там, но грузчик ждёт корень проекта — выше последнего `.clacoto/`.
    """
    probe = Path(root)
    parts = probe.parts
    name = CLACOTO_DIR.strip('/')
    if name in parts:  # только внутрь `.clacoto/`: чужие деревья вверх по дереву не трогаем
        cut = len(parts) - 1 - parts[::-1].index(name)
        return [probe, Path(*parts[:cut])]
    return [probe]


def _project_tools_stems(rel: str) -> list:
    """Хвосты пути объявления без корневого имени: с чем перебирать корни-кандидаты."""
    for prefix in (f'{CLACOTO_TOOLS_DIR}/', f'{CLACOTO_DIR}/', f'{CLACOTO_LEGACY_DIR}/',
                   f'{PROJECT_LEGACY_TOOLS_DIR}/'):
        if rel.startswith(prefix):
            return [rel[len(prefix):]]
    return [rel]


def project_tools_legacy_notice(root) -> str:
    """Строка напоминания об устаревшей раскладке; пусто — переносить нечего.

    Механика — в `project_.project_.project_layout_legacy_notice`, здесь только шаг
    короче для setup и доктора: проект живёт и по-старому, но строку он обязан
    увидеть ровно один раз на запуск.
    """
    return project_layout_legacy_notice(root)


def project_tools_index(root) -> list[dict]:
    """Записи про каждый `.py` в `.clacoto/tools/*/` — без импортов, одним `ast`; корень или сам каталог.

    Опись строится на лету, поэтому не устаревает: добавленный модуль появляется в `list`
    и в поиске в тот же день. Ни отсутствие ключа, ни несовместимая зависимость, ни
    синтаксическая ошибка соседа обход не ломают — прочесть модуль здесь значит прочесть
    файл. Кэшируется по корню на процесс: поиск дёргает индекс на каждый шаг цепочки.

    Args:
        root: корень проекта (обходятся его каталоги инструментов — `.clacoto/tools/`
            и, пока проект не мигрировал, прежние) или сам каталог
            инструментов — опись строится об один и тот же обход, проекту нечем
            перекрывать себе обход. Подпапки-артефакты (`CLACOTO_ARTIFACT_DIRS`)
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
    dirs = clacoto_tool_dirs(root) or [root]
    records: dict = {}
    for src in dirs:
        for record in _project_tools_scan(
                str(src.resolve()), src.name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR)):
            records.setdefault(record['module'], record)   # .clacoto перекрывает унаследованный
    return list(records.values())


@lru_cache(maxsize=None)
def _project_tools_scan(src: str, skip_artifacts: bool) -> tuple:
    """Обход одного каталога инструментов один раз за процесс; наружу — список, кэш не пачкается правками."""
    from tool_.tool_catalog import TOOL_CATALOG_SEARCH_ROW

    from clacoto_path import clacoto_path_layer_dirs
    records = []
    for file in sorted(f for pkg in clacoto_path_layer_dirs(Path(src)) for f in pkg.glob('*.py')):
        if skip_artifacts and file.parent.name in CLACOTO_ARTIFACT_DIRS:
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
    """Имя проекта для журнала и подписей: `CLACOTO_NAME`, иначе — имя каталога корня.

    Порядок важен: имя читается из окружения **после** слоёв `config/config.py`, который
    при импорте грузит `.env` и `.env.local` проекта, — вписать имя в `.env` достаточно,
    задавать его в bin-скрипте негде и незачем. Тот же ярлык пишет `project=` в журнал
    запусков и поисков, по нему же `usage` фильтрует своё.
    """
    name = ''
    try:
        from config.config import config_get  # импорт и есть слой: .env + .env.local
        name = str(config_get(PROJECT_TOOLS_NAME_ENV) or config_get('PROJECT_AI_NAME')
                    or '')                          # прежняя подпись `.env` — тоже имя
    except Exception:  # noqa: BLE001 — нет слоя config (или dotenv) — голое окружение
        name = clacoto_env_value(PROJECT_TOOLS_NAME_ENV)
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

    lines = [f'инструменты проекта ({len(records)}); поиск словами — '
             f'{project_entry_shown()} find "<что нужно>"', '']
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
        lines.append(f'  {"":<{PROJECT_TOOLS_WIDTH}} запуск: {project_entry_shown()} {run} [args…]')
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
            (`.clacoto/*/` и унаследованный `src/*/`), полное — файлом там же или в
            `clacoto/` проекта, а не найдясь файлом — импортируемостью.
        records: готовая опись (`project_tools_index` любого корня); с ней файлов не
            трогается вовсе — короткое ищется по записям, полное дополняется проверкой
            импортируемости (слоевые модули в проектную опись не входят).

    Returns:
        dict: `module` — дот-имя (пусто, если такого нет), `known` — заведомо ли оно,
        `suggest` — близкие имена для неизвестного: короткие и полные имена своих
        инструментов плюс полные имена clacoto (опечатка в слоевом имени тоже
        подсказывается).

    Хук `clacoto_resolve` здесь ни при чём: он печатает сам и спрашивается диспетчером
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
        from clacoto_path import clacoto_path_layer_dirs
        layer_dirs = clacoto_path_layer_dirs(_project_tools_layer(root))
        for file in sorted(f for pkg in layer_dirs for f in pkg.glob('*.py')):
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
                f'{project_entry_shown()}; искать — {project_entry_shown()} find "<что нужно>")')
    return tool_usage_format(tool_usage_stats(events, inventory, ranks), top, len(inventory))


def project_tools_load(file, name: str):
    """Модуль проекта по пути: фиксированное имя не должно осесть в `sys.modules` из чужого корня.

    Файла нет — None без шума (файл опционален). Ошибка при исполнении — тоже None, но
    на stderr: сломанный хук, поисковый файл или реестр не должны выглядеть как «проект
    их не завёл».

    Args:
        file: путь к файлу (`.clacoto/clacoto_/clacoto_find.py` — путь от корня проекта).
        name: дот-имя для spec (`clacoto_...`); под ним модуль осядет в системном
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
        # Хвост пути: и `.clacoto/clacoto_/файл.py`, и `.clacoto/tools/clacoto_/файл.py`
        # видны целиком, а префикс машины — не подсказка.
        print(f'⚠ {"/".join(file.parts[-4:])}: {exc}', file=sys.stderr)
        return None
    return module


def project_tools_find_class(root='.'):
    """Класс поиска проекта: наследник `ToolFindProject` из `.clacoto/clacoto_/clacoto_find.py` или дефолтный.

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
                                f'{PROJECT_TOOLS_NS}clacoto_find')
    if module:
        for value in vars(module).values():
            if (isinstance(value, type) and issubclass(value, ToolFindProject)
                    and value.__module__ == module.__name__ and value is not ToolFindProject):
                return value()
    return _project_tools_default_find_cls()(root)


def _project_tools_default_find_cls() -> type:
    """Дефолтный класс поиска — `ToolFindProject` по корням инструментов плюс общий слой (раз за процесс).

    Держится отдельно от тела модуля затем, чтобы импорт базы (а с ней описи слоя) не
    случался при каждом `cct list` или запуске: `find` и `usage` —
    единственные команды, которым база нужна. Имя входа — общее, `cct find`,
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
                """Инструменты проекта — `.clacoto/` и унаследованный `src/`; их подкаталоги и есть namespace-ы описи."""
                return clacoto_tool_dirs(self._root)

            def local(self, query: str, limit: int) -> list[dict]:
                """Находки по докстрингам модулей — то, чего общий слой не индексирует."""
                return project_tools_find_local(query, root=self._root, limit=limit)

        _PROJECT_TOOLS_FIND_CLS = ProjectToolsFind
    return _PROJECT_TOOLS_FIND_CLS


_PROJECT_TOOLS_FIND_CLS: type | None = None


# ---------------------------------------------------------------------- scaffold

# Файлы scaffold: путь относительно корня → шаблон из `project_/template/`; `None` — пустая
# обвязка пакета. Пути фиксированы: инфраструктура одинакова во всех проектах. Точки
# входа в проекте нет — `cct` кладёт в PATH плагин (он сам находит проект по `core/`).
PROJECT_TOOLS_SCAFFOLD = {
    PROJECT_TOOLS_FIND_FILE: 'find.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/__init__.py': None,
    PROJECT_TOOLS_ENV_FILE: 'env.py.tmpl',
    PROJECT_TOOLS_SERVICES_FILE: 'services.py.tmpl',
    PROJECT_TOOLS_DOCTOR_FILE: 'doctor.py.tmpl',
    PROJECT_TOOLS_LOGS_FILE: 'logs.py.tmpl',
    PROJECT_TOOLS_REPORT_FILE: 'report.py.tmpl',
    PROJECT_TOOLS_RELEASE_FILE: 'release.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/hello_world.py': 'hello_world.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/hello_world_test.py': 'hello_world_test.py.tmpl',
    f'{CLACOTO_TOOLS_DIR}/hello_/__init__.py': None,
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
PROJECT_TOOLS_CLAUDE_BEGIN = '<!-- clacoto:begin -->'
PROJECT_TOOLS_CLAUDE_END = '<!-- clacoto:end -->'
# Строка glue: один namespace — два дома (`.clacoto/tools/<ns>/` и слой `<ns>/`).
PROJECT_TOOLS_NS_GLUE = "__path__ = __import__('pkgutil').extend_path(__path__, __name__)"


def _project_tools_core_ignore(root) -> str:
    """`.clacoto/.gitignore`: одноразовые отчёты `report/` — вне коммитов проекта; идемпотентно."""
    file = root / CLACOTO_DIR / '.gitignore'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    if 'report/' in have:
        return 'skipped'
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text((have.rstrip('\n') + '\n' if have else '') + 'report/\n', encoding='utf-8')
    return 'appended' if have else 'created'


def project_tools_init(root='.') -> list[tuple]:
    """Развернуть инструменты проекта: поиск, пример, конфиги — не трогая своё.

    Имя не нужно: всё разложенное ищется по общим путям (`.clacoto/tools/clacoto_/`),
    а имя проекта для журнала берётся из `CLACOTO_NAME`
    или из каталога корня. Идемпотентен: существующий файл остаётся как есть (`skipped`)
    — проект мог править его руками; так же ведёт себя и файл, который у немигрированного
    проекта лежит под унаследованным каталогом — новый шаблон на него не накладывается.
    Правятся только дописываемые: `.gitignore` получает недостающие строки, а секция
    `CLAUDE.md` — слой целиком: между маркерами `clacoto:begin`/`clacoto:end`
    живёт текст слоя, и устаревшая секция (в том числе старая, без маркеров)
    заменяется, вне маркеров файл остаётся байт в байт.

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
        if (file.exists() or (template or rel.startswith(f'{CLACOTO_TOOLS_DIR}/'))
                and _project_tools_declaration_legacy(root, rel)):
            # своё (в том числе под прежними каталогами) не трогаем: второй копии не нужно
            report.append((rel, 'skipped'))
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        if template:
            file.write_text(_project_tools_template(template).read_text(encoding='utf-8'),
                            encoding='utf-8')
        else:
            file.write_text('', encoding='utf-8')
        report.append((rel, 'created'))

    # `.env.example` уже принадлежит проекту (Laravel: он в .gitignore, там свои секреты) —
    # не правим и не конкурируем с ним: пример ключей слоя кладём в .clacoto/.env.example.
    if (root / '.env.example').is_file():
        rel = f'{CLACOTO_DIR}/.env.example'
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

    action = _project_tools_core_ignore(root)    # отчёты — вне коммитов, молча
    if action != 'skipped':
        report.append((f'{CLACOTO_DIR}/.gitignore', action))

    report.append(('CLAUDE.md', project_tools_claude_update(root)))

    # Совпавшие namespace-ы: один пакет в проекте и в слое — это glue, а не тихая война PYTHONPATH.
    for dir in sorted(d for src in clacoto_tool_dirs(root) for d in src.glob('*')
                      if d.is_dir() and d.name.endswith('_')):
        rel, action = project_tools_init_namespace(root, dir.name)
        if action != 'skipped':           # в отчёте — только реально тронутые файлы
            report.append((rel, action))

    return report


def project_tools_claude_update(root='.', append: bool = True) -> str:
    """Секция инструментов в `CLAUDE.md`: дописать, заменить устаревшую или не трогать.

    Текст слоя живёт между маркерами `clacoto:begin`/`clacoto:end`; вне их —
    текст проекта, он остаётся байт в байт. Секция без маркеров (её писали до
    появления маркеров) находится по заголовку `## Инструменты: сначала поиск`
    и до следующего `## ` или конца файла — и тоже заменяется целиком.

    Args:
        root: корень проекта.
        append: дописывать ли секцию туда, где её никогда не было (`init` — да;
            `migrate` — нет: вписать полстраницы в чужой `CLAUDE.md` без просьбы
            — тот самый сюрприз, которого владелец просил не повторять).

    Returns:
        str: 'created' | 'replaced' | 'appended' | 'skipped' — что сделано с файлом.
    """
    root = Path(root).resolve()
    file = root / 'CLAUDE.md'
    have = file.read_text(encoding='utf-8', errors='replace') if file.is_file() else ''
    body = _project_tools_claude_body()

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

    if not append and have:
        return 'skipped'       # секции не было — migrate в чужой текст её не впишет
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
    body = _project_tools_claude_body()
    if PROJECT_TOOLS_CLAUDE_BEGIN in have and PROJECT_TOOLS_CLAUDE_END in have:
        start, end = have.index(PROJECT_TOOLS_CLAUDE_BEGIN), have.index(PROJECT_TOOLS_CLAUDE_END)
        return True, end >= start and have[start:end + len(PROJECT_TOOLS_CLAUDE_END)] == body
    found = PROJECT_TOOLS_CLAUDE_MARK in have
    return found, found and body in have                   # старый текст не равен шаблону


def project_tools_init_namespace(root='.', ns: str = '') -> tuple:
    """Сшить один namespace проекта и слоя: `pkgutil.extend_path` в `<корень инструментов>/<ns>/__init__.py`.

    Когда в проекте есть `.clacoto/tools/<ns>/` (у немигрированных — `.clacoto/<ns>/` или
    `src/<ns>/`), а в clacoto — `<ns>/` с тем же именем, импорт `ns_.что_угодно` берёт пакет у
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
    from clacoto_path import clacoto_path_layer_dirs
    root = Path(root).resolve()
    layer = Path(__file__).resolve().parents[3]
    if not any(d.name == ns for d in clacoto_path_layer_dirs(layer)):
        return (f'{CLACOTO_DIR}/{ns}/__init__.py', 'skipped')   # коллизии нет — править нечего
    for src in clacoto_tool_dirs(root):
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
        init.write_text(f'# Тот же пакет, что в clacoto: модули живут в обоих каталогах.\n'
                        f'{PROJECT_TOOLS_NS_GLUE}\n', encoding='utf-8')
        return (rel, 'created')
    return (f'{CLACOTO_DIR}/{ns}/__init__.py', 'skipped')


# -------------------------------------------------------------------- internals

def _project_tools_declaration_legacy(root, rel: str):
    """Файл scaffold вне `src/`: там же, где лежал бы до переезда вглубь; нет — None.

    Прежних мест три — прямо в `.clacoto/`, папка-прежник `project_ai/` и вовсе старый
    корневой `src/`; везде файл мог лежать и под прежним именем namespace-а
    (`project_ai_`) — имена-прежники перебираются тем же списком, что и в
    `project_tools_declaration`.
    """
    for stem in _project_tools_stems(rel):
        for name in (CLACOTO_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR):
            for cand in _project_tools_tails(stem):
                file = Path(root) / name / cand
                if file.is_file():
                    return file
    return None


def _project_tools_tails(tail: str) -> tuple:
    """Имя файла объявления во всех раскладках: нынешнее, потом прежние (`project_ai_`)."""
    old = tail.replace(f'{PROJECT_TOOLS_NS}', 'project_ai_')
    mixed = old.replace('project_ai_/', f'{PROJECT_TOOLS_NS}/')
    return (tail, mixed, old) if old != tail else (tail,)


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
    """Куда переехал инструмент по хуку `clacoto_resolve(name)` проекта; '' — хук молчит.

    Файл `.clacoto/clacoto_/clacoto_resolve.py` опционален (scaffold его не создаёт).
    Хук спрашивается, только когда имя не разрешилось locally, — перед подсказкой
    «did you mean». Заметку о переименовании печатает сам хук: диспетчер не знает, что
    именно проект хочет сказать человеку.
    """
    module = project_tools_load(project_tools_declaration(root, PROJECT_TOOLS_RESOLVE_FILE),
                                f'{PROJECT_TOOLS_NS}clacoto_resolve')
    hook = next((getattr(module, n) for n in ('clacoto_resolve', 'project_ai_resolve')
                 if callable(getattr(module, n, None))), None) if module else None
    if not callable(hook):
        return ''
    try:
        return str(hook(name) or '')
    except Exception as exc:  # noqa: BLE001 — сломанный хук не отменяет подсказки
        print(f'⚠ clacoto_resolve: {exc}', file=sys.stderr)
        return ''


def project_tools_init_text(report: list) -> str:
    """Отчёт scaffold-а текстом: `+` создан, `~` дописан, `=` пропущен — по строке на файл."""
    marks = {'created': '+', 'appended': '~', 'replaced': '~', 'skipped': '='}
    return '\n'.join(f'{marks[action]} {rel}' for rel, action in report)


def _project_tools_init_cmd(root: Path, rest: list) -> int:
    """`init [--root .]`: свои флаги не спорят с флагами диспетчера; имени нет — оно общее."""
    ap = argparse.ArgumentParser(
        prog='project_tools init',
        description='Поднять инструменты проекта: поисковый класс, пример, конфиги. '
                    'Идемпотентно: существующее не перезаписывается.')
    ap.add_argument('--root', default=str(root))
    ns = ap.parse_args(rest)
    print(project_tools_init_text(project_tools_init(ns.root)))
    print('готово: cct list; проверка — cct hello_world && pytest .', file=sys.stderr)
    return 0


def project_tools_migrate_plan(root, submodule: bool = True, layout: bool = True,
                               from_src: bool = False, compat_link: bool = False) -> list[tuple]:
    """План переноса: `[(часть, дело, показ, аргумент)]`; пусто — переносить нечего.

    Части независимы и по умолчанию включены обе. `core` — переезд папки submodule
    (`py_modules/` или `clacoto/`) в `.clacoto/core/`: `git mv`, `.gitmodules`,
    ссылки на папку в текстах, пути хуков и контейнерные `/app/…`; compat-симлинк
    прежней папки снимается, с `compat_link` оставляют `clacoto` на новое место. `layout` — переезд раскладки проекта: папки инструментов (`project_ai/`, темы под
    `.clacoto/`, промежуточный `.clacoto/src/`) складываются в `.clacoto/tools/`,
    упразднённые входы (`bin/project_ai`, `.clacoto/bin/cct`) сносятся — работает
    `cct` из плагина, — имена namespace-ов, символов и ключей окружения правятся
    текстом, тесты тем переезжают из `tests/<тема>_/` рядом с модулями; `src/`
    переезжает только с `from_src` — у проектов, где `src/` это обычный код,
    а не инструменты. Дела `mv`, `rm`, `binrm`, `testmv`, `edit`, `rewrite`,
    `claude`, `link` выполняет перенос; `suggest` — предложение, которое перенос
    не делает; `check` — то, что за человека не додумывается.
    """
    root = Path(root)
    plan: list[tuple] = []
    if submodule:
        plan += _project_migrate_sub_plan(root, compat_link)
    if layout:
        plan += _project_migrate_layout_plan(root, from_src)
    return plan


def project_tools_migrate(root, apply: bool = False, submodule: bool | None = None,
                          layout: bool | None = None, from_src: bool = False,
                          compat_link: bool = False) -> tuple[str, int]:
    """Выполнить перенос (или показать план — по умолчанию): `(текст, rc)`; 1 — есть что править руками.

    Части независимы: `submodule=False` пропускает submodule-часть, `layout=False` —
    раскладочную; оба `None` — включены. `apply=False` — dry-run: чужие файлы не
    двигаются, но диффы правок печатаются и там, и там. Безопасность: ничего не
    стейджится из уже грязного, merge/rebase и стейдженный индекс — отказ, коммита
    перенос сам не делает и печатает готовую команду коммита по своим путям.
    """
    root = Path(root)
    # Снимок шаблонов до первого шага apply: в core-only проекте модуль исполняется
    # из переносимого `clacoto/`, и после `git mv` его `template/` уже не на месте.
    _MIGRATE_TEMPLATES.clear()
    for name in ('bin.sh.tmpl', 'find.py.tmpl', 'claude_section.md.tmpl'):
        file = _project_tools_template(name)
        if file.is_file():
            _MIGRATE_TEMPLATES[name] = file.read_bytes()
    if submodule is None and layout is None:
        submodule, layout = True, True
    elif submodule is None:
        submodule = False
    elif layout is None:
        layout = False
    plan = project_tools_migrate_plan(root, bool(submodule), bool(layout), from_src, compat_link)
    if not plan:
        return (f'{CLACOTO_DIR}/ и {CLACOTO_SUBMODULE_HOME}/ на месте, унаследованной раскладки нет'
                ' — переносить нечего', 0)
    docker = _project_migrate_docker_warning(root) if submodule else []
    if not apply:
        lines = ['план (повтори с --apply):']
        lines += [f'  [{part}] {what}' for part, _, what, _ in plan]
        lines += _project_migrate_rewrite_diffs(root, plan)
        lines += docker
        return '\n'.join(lines), 0

    refusals, warnings = _project_migrate_guard(root, plan)
    warnings += docker
    if refusals:
        return '\n'.join(['✗ перенос не начат:'] + [f'  {r}' for r in refusals]), 1
    state = _project_migrate_state(root)
    lines, rc, touched, untracked_edits, inits = [], 0, [], [], []

    for part, kind, what, arg in plan:
        if kind == 'mv':
            move = _project_tools_migrate_move(root, *arg)
            if move == 1:
                lines.append(f'✗ {what}: не вышло')
                rc = 1
            else:
                lines.append(f'+ {what}' + (' — перемещением без git' if move == -1 else ''))
                touched.append(arg[1])
                inits += [arg[1]] if part == 'core' and (root / '.gitmodules').is_file() else []
        elif kind == 'rm':
            _project_tools_migrate_rm(root / arg, str(root))
            lines.append(f'- {what}')
            touched.append(arg)
        elif kind == 'binrm':
            if any(rel.startswith(f'{CLACOTO_DIR}/bin/') for rel in state['dirty']):
                lines.append(f'✗ {arg}/ был изменён — перенос его не трогает, снеси сам')
                rc = 1
            else:
                _project_tools_migrate_bin_rm(root, str(root))
                lines.append(f'- {what}')
                touched.append(arg)
        elif kind == 'testmv':
            move = _project_tools_migrate_move(root, *arg)
            if move == 1:
                lines.append(f'✗ {what}: не вышло')
                rc = 1
            else:
                lines.append(f'+ {what}' + (' — перемещением без git' if move == -1 else ''))
                touched.append(arg[1])
        elif kind == 'suggest':
            lines.append(f'… {what}')
        elif kind == 'tools':
            created = _project_migrate_core_tools(root)
            lines.append('~ ' + (', '.join(created) if created else 'вход и поиск уже на месте'))
            for rel in created:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'rewrite':
            rules = _project_migrate_step_rules(root, arg)
            changed, diffs, skipped_dirty = [], [], []
            for rel in _project_migrate_texts(root):
                text, file_diffs = _project_migrate_rewritten(root / rel, rules, root)
                if text is None:
                    continue
                (root / rel).write_bytes(text.encode('utf-8'))
                diffs += file_diffs[:24] + ([f'      … и ещё в {rel}'] if len(file_diffs) > 24 else [])
                changed.append(rel)
                if rel in state['dirty']:
                    skipped_dirty.append(rel)
                else:
                    _project_migrate_stage(root, rel)
                if _project_migrate_untracked(rel):
                    untracked_edits.append(rel)
            lines.append(f'~ {what}: правок в файлах — {len(changed)}')
            lines += diffs
            for rel in skipped_dirty:
                lines.append(f'~ {rel}: файл был изменён — переписан, но НЕ стейджен')
            touched += [r for r in changed if r not in untracked_edits]
        elif kind == 'link':
            lines.append(f'+ {_project_migrate_compat_link(root)}')
        elif kind == 'unlink':
            for name in arg:
                if (root / name).is_symlink():
                    (root / name).unlink()
                    lines.append(f'- compat-симлинк {name} снят')
        elif kind == 'relink':
            for rel, target in arg:
                (root / rel).unlink()
                (root / rel).symlink_to(target)
                lines.append(f'~ {rel} -> {target}')
                if rel in _project_migrate_tracked(root, rel) and rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                    touched.append(rel)
        elif kind == 'linkhome':
            link = _project_migrate_compat_link(root, CLACOTO_SUBMODULE_DIR, CLACOTO_SUBMODULE_HOME)
            lines.append(f'+ {link}')
        elif kind == 'claude':
            action = project_tools_claude_update(root, append=False)
            lines.append(f'~ CLAUDE.md: секция инструментов — слой целиком ({action})')
            if action != 'skipped':
                if 'CLAUDE.md' not in state['dirty']:
                    _project_migrate_stage(root, 'CLAUDE.md')
                touched.append('CLAUDE.md')
        elif kind == 'conftestsrc':
            action = _project_migrate_conftest_src(root)
            lines.append(f'~ conftest.py: путь к {CLACOTO_TOOLS_DIR} — {action}')
            if action != 'skipped':
                if 'conftest.py' not in state['dirty']:
                    _project_migrate_stage(root, 'conftest.py')
                touched.append('conftest.py')
        elif kind == 'pytestpath':
            changed = _project_migrate_pytest_path(root)
            lines.append('~ pytest-ini: pythonpath — ' + (', '.join(changed) if changed
                                                          else 'трогать нечего'))
            for rel in changed:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'testpaths':
            changed = _project_migrate_pytest_testpaths(root)
            lines.append('~ pytest-ini: testpaths — ' + (', '.join(changed) if changed
                                                         else 'трогать нечего'))
            for rel in changed:
                if rel not in state['dirty']:
                    _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'rootsfix':
            fixed, warns = _project_migrate_roots_fix(root)
            lines.append(f'~ {CLACOTO_TOOLS_DIR}: корень проекта в перенесённых .py — '
                         f'правленых файлов {len(fixed)}')
            if fixed:
                for rel in fixed:
                    if rel not in state['dirty']:
                        _project_migrate_stage(root, rel)
                    touched.append(rel)
            for one in warns:
                lines.append(f'⚠ {one}')
            rc = rc or (1 if warns else 0)
        elif kind == 'edit':
            for file, rel, old, new in _project_tools_migrate_edits(root):
                if rel == arg and file.is_file() and old in file.read_text(encoding='utf-8',
                                                                           errors='replace'):
                    file.write_text(file.read_text(encoding='utf-8').replace(old, new),
                                    encoding='utf-8')
                    if rel == PROJECT_TOOLS_FIND_FILE:
                        _project_tools_migrate_find_import(file)
                    if rel not in state['dirty']:
                        _project_migrate_stage(root, rel)
                    lines.append(f'~ {what}')
                    touched.append(rel)
                    break
        elif kind == 'conftest':
            action = _project_tools_conftest_layer(root)
            lines.append(f'~ conftest.py: import clacoto_path ({action})')
            if 'conftest.py' not in state['dirty']:
                _project_migrate_stage(root, 'conftest.py')
            touched.append('conftest.py')
        elif kind == 'ignore':
            rel = f'{CLACOTO_DIR}/.gitignore'
            action = _project_tools_core_ignore(root)
            lines.append(f'+ {what}')
            if action != 'skipped' and rel not in state['dirty']:
                _project_migrate_stage(root, rel)
                touched.append(rel)
        elif kind == 'note':
            lines.append(f'⚠ {what}')
        else:
            lines.append(f'⚠ {what}')
            rc = 1

    if inits:
        import subprocess
    for rel in inits:            # имя в .gitmodules сменилось: без init submodule «не подключён»
        subprocess.run(['git', 'submodule', '--quiet', 'init', '--', rel], cwd=str(root),
                       capture_output=True)
    if untracked_edits:
        lines.append('~ правки вне git (коммиту не подлежат): '
                     + ', '.join(sorted(set(untracked_edits))))
    bin_dir = root / 'bin'        # опустевший от входа bin/ проекту не нужен
    if bin_dir.is_dir() and not any(bin_dir.iterdir()):
        bin_dir.rmdir()
    lines += warnings
    touched = [p for p in touched if p not in state['dirty']]   # чужие правки в коммит не уносим
    touched = _project_migrate_touched_real(root, touched)
    if touched:
        lines.append('коммит — только перенесённое (перенос сам не коммитит):')
        lines.append('  git commit -m "Clacoto: перенос раскладки" -- '
                     + ' '.join(shlex.quote(p) for p in dict.fromkeys(touched)))
    return '\n'.join(lines), rc


# Правила переписывания текста: применяются построчно — потому и в dry-run, и в
# применённом переносе печатаются ровно те строки, которые меняются.
_PROJECT_MIGRATE_SUB_RULES = [
    (re.compile(r'\bpy_modules(?=[./])'), 'clacoto'),               # py_modules/..., url .../py_modules.git
    (re.compile(r'(?<=PYTHONPATH=)py_modules\b'), 'clacoto'),
    (re.compile(r'(?<=/)py_modules(?=\.git)?$'), 'clacoto'),        # url-строки .gitmodules
    (re.compile(r'\bproject_ai_setup\b'), 'cct_setup'),
    (re.compile(r'(?<=["\'`(=:/ \t])py_modules(?=["\'`\s)/,;:]|$)'), 'clacoto'),
]
# Правила переезда папки слоя в контейнер раскладки: сама папка, `/app/` внутри
# контейнера, `PYTHONPATH`, `.gitmodules` и пути в текстах. Идемпотентны: `.clacoto`
# и `./.clacoto/core` ни под одно правило не попадают. ⚠ Голое `clacoto` — ещё и имя
# библиотеки, и метка секции CLAUDE.md (`clacoto:begin`): в обычном тексте его не трогаем,
# папкой оно считается только в пути, в кавычках кода и аргументом команды.
_PROJECT_MIGRATE_CORE_RULES = [
    (re.compile(r'(?m)(^[\t ]*path\s*=\s*)clacoto$'), r'\1.clacoto/core'),      # .gitmodules, path
    (re.compile(r'(?m)(\[submodule ")clacoto(")\]', re.M), r'\1.clacoto/core\2]'),  # .gitmodules, имя
    (re.compile(r'(?<=PYTHONPATH=)clacoto\b'), '.clacoto/core'),
    (re.compile(r'(?<=\./)clacoto(?=["\'`\s)/,;:]|$)'), '.clacoto/core'),        # ./clacoto в скриптах
    (re.compile(r'(?<![\w.-])clacoto/'), '.clacoto/core/'),                       # пути, включая /app/…
    (re.compile(r'(?<=/)clacoto(?=["\'`\s),;:]|$)'), '.clacoto/core'),              # хвост пути: /app/clacoto
    (re.compile(r'(?<=["\'])clacoto(?=["\'])'), '.clacoto/core'),                   # ROOT / 'clacoto' в коде
    (re.compile(r'((?:\s-C|\badd|\bcd|\bls|\bCOPY|\bADD|--init|--remote|\s--)\s+)clacoto(?=["\'`\s);&|]|$)'),
     r'\1.clacoto/core'),                                                           # аргумент команды
    (re.compile(r'(?<=\.:)clacoto(?=[\s"\':]|$)'), '.clacoto/core'),                   # PYTHONPATH=.:clacoto
    (re.compile(r'^(pythonpath\s*=(?:.*\s)?)clacoto(?=\s|$)'), r'\1.clacoto/core'),     # pytest.ini
    (re.compile(r'^([ \t]*)clacoto([ \t]*)$'), r'\1.clacoto/core\2'),              # строка .dockerignore
]

# Упразднённый вход, вызванный абсолютным путём: `…/.clacoto/bin/cct …` — путь с любым
# префиксом до `.clacoto`; скобки, кавычки, пробел, url-двоеточие и знак присваивания
# префиксом не считаются: url-и и `ИМЯ=путь` правка оставляет как есть.
_PROJECT_MIGRATE_CCT_ENTRY = re.compile(r'(?<![\w.:/=-])(?:[^\s"\'`()<>|;&=:]+/)\.clacoto/bin/cct\b')


def _project_migrate_layout_rules(root) -> list:
    """Правила раскладки под этот корень: общие плюс вызовы упразднённого входа путём."""
    return _project_migrate_cct_entry_rules(root) + _PROJECT_MIGRATE_LAYOUT_RULES


def _project_migrate_cct_entry_rules(root) -> list:
    """Абсолютные вызовы упразднённого входа, привязанные к переносимому корню.

    `<корень>/.clacoto/bin/cct …` → `cd <корень> && cct …` — строка остаётся исполнимой;
    любой другой `<путь>/.clacoto/bin/cct …` → просто `cct …` (вход кладёт в PATH плагин,
    путь в нём — шум), и такие строки видны в диффе dry-run. Относительную форму
    (`.clacoto/bin/cct` без пути перед точкой) правило не трогает — она ниже общим правилом.
    """
    base = str(Path(root)).rstrip('/')

    def sub(m):
        head = m.group(0)[: -len('.clacoto/bin/cct')].rstrip('/')
        return f'cd {base} && cct' if base and head == base else 'cct'

    return [(_PROJECT_MIGRATE_CCT_ENTRY, sub)]


_PROJECT_MIGRATE_LAYOUT_RULES = [
    (re.compile(r'(?<![\w./-])\.clacoto/bin/cct\b'), 'cct'),    # упразднённый вход: команды — просто `cct`
    (re.compile(r"(\.clacoto['\"]\s*/\s*)['\"]src['\"]"), r"\1'tools'"),
                                             # обвязка путей: ROOT / '.clacoto' / 'src' → 'tools'
    (re.compile(r'(?<![\w.-])' + re.escape(CLACOTO_SRC_LEGACY_DIR) + r'(?![\w-])'), CLACOTO_TOOLS_DIR),
    (re.compile(r'\bproject_ai/bin/project_ai\b'), 'cct'),
    (re.compile(r'\bproject_ai_setup\b'), 'cct_setup'),             # раньше правила project_ai_: иначе вышло бы clacoto_setup
    (re.compile(r'\bproject_ai:(begin|end)\b'), r'clacoto:\1'),
    (re.compile(r'\bproject_ai_'), 'clacoto_'),                     # namespace-ы и символы
    (re.compile(r'\bPROJECT_AI_(?=[A-Z])'), 'CLACOTO_'),            # ключи окружения и константы
    (re.compile(r'\bProjectAi'), 'Clacoto'),
    (re.compile(r'\bproject_ai(?=[./])'), '.clacoto'),
    (re.compile(r'(?<=["\'`(=:/ \t])project_ai(?=["\'`\s)/,;:]|$)'), '.clacoto'),
]


def _project_migrate_sub_plan(root, compat_link: bool = False) -> list[tuple]:
    """Переезд папки слоя в `.clacoto/core/` — из прежнего места: из `py_modules/`
    одним шагом (переписка прежних правил плюс новая), из `clacoto/` — только новой.
    Compat-симлинк прежней папки — след переноса: без `--compat-link` он снимается,
    с ним `clacoto` остаётся указывать на новое место.
    """
    plan: list[tuple] = []
    home = CLACOTO_SUBMODULE_HOME
    moved = (root / home).is_dir() and not (root / home).is_symlink()
    src = next((name for name in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
                if (root / name).is_dir() and not (root / name).is_symlink()), '')
    dead = {src} if src else set()              # после mv symlink на переехавшую папку мёртв
    links = [name for name in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
             if (root / name).is_symlink() and name not in dead]
    rules = (_PROJECT_MIGRATE_SUB_RULES + _PROJECT_MIGRATE_CORE_RULES
             if src == PROJECT_LEGACY_SUBMODULE_DIR else _PROJECT_MIGRATE_CORE_RULES)
    if not src and not links and not _project_migrate_inner_links(root) \
            and not _project_migrate_any_hit(root, rules):
        return []                             # и папок старых нет, и в текстах нечего править
    if src and moved:
        plan.append(('core', 'check', f'{home}/ соседствует с {src}/ — сними лишнее и повтори', ''))
        return plan
    if src:
        plan.append(('core', 'mv', f'git mv {src} {home}', (src, home)))
    if src and not any((root / one).is_file() for one in
                       (PROJECT_TOOLS_FIND_FILE, PROJECT_TOOLS_RESOLVE_FILE, CLACOTO_ENTRY,
                        PROJECT_LEGACY_ENTRY, f'{CLACOTO_LEGACY_DIR}/bin/project_ai')):
        plan.append(('core', 'tools', f'{PROJECT_TOOLS_FIND_FILE} — его у проекта ещё не было, '
                                      'заводится по шаблону; вход не нужен — `cct` даёт плагин', ''))
    if links and not compat_link:
        plan.append(('core', 'unlink', 'compat-симлинк прежней папки: ' + ', '.join(links), links))
    inner = _project_migrate_inner_links(root)
    if inner and not compat_link and (src or moved):
        plan.append(('core', 'relink', 'ссылки внутри проекта — на новое место слоя: '
                     + ', '.join(rel for rel, _ in inner), inner))
    if src or (moved and _project_migrate_any_hit(root, rules)):
        how = ('ссылки на папку слоя в текстах проекта: py_modules → .clacoto/core'
               if src == PROJECT_LEGACY_SUBMODULE_DIR else
               'ссылки на папку слоя в текстах проекта: clacoto → .clacoto/core')
        plan.append(('core', 'rewrite', how,
                     'subcore' if src == PROJECT_LEGACY_SUBMODULE_DIR else 'core'))
    if compat_link and (src or moved):
        plan.append(('core', 'linkhome', f'compat-симлинк {CLACOTO_SUBMODULE_DIR} -> {home} '
                                         '(не в git, в .git/info/exclude)', ''))
    if src and 'report/' not in ((root / CLACOTO_DIR / '.gitignore').read_text(
            encoding='utf-8', errors='replace')
            if (root / CLACOTO_DIR / '.gitignore').is_file() else ''):
        plan.append(('core', 'ignore', f'{CLACOTO_DIR}/.gitignore: report/ — отчёты не в git', ''))
    if src and (root / '.venv').is_dir():
        plan.append(('core', 'note', 'внутренности .venv (shebang-и, activate) могли хранить '
                                     'старый путь — если что-то в venv падает, пересоздай его', ''))
    return plan


def _project_migrate_inner_links(root) -> list[tuple]:
    """Симлинки проекта, идущие через прежнюю папку слоя: `[(путь, новая цель)]`.

    Например `.claude/docs-common -> ../py_modules/docs`: со снятой папкой он умирает.
    Корневые compat-симлинки — отдельный шаг, внутрь слоя и `.venv` не заходим.
    """
    old, out = (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR), []
    skip = {'.git', '.venv', 'node_modules', 'worktrees', '__pycache__', 'core', *old}
    for base, dirs, files in os.walk(root):
        for name in dirs + files:
            link = Path(base) / name
            if not link.is_symlink() or Path(base) == Path(root):
                continue
            target = link.readlink()
            if target.is_absolute():
                continue
            at = os.path.relpath(os.path.normpath(Path(base) / target), root)
            head, _, tail = at.partition('/')
            if head in old:
                new = os.path.relpath(Path(root) / CLACOTO_SUBMODULE_HOME / tail, base)
                out.append((os.path.relpath(link, root), new))
        dirs[:] = [d for d in dirs if d not in skip and not (Path(base) / d).is_symlink()]
    return sorted(out)


def _project_migrate_tracked(root, rel: str) -> list[str]:
    """Путь, если он в git (иначе пусто): неотслеживаемое в индекс не кладём."""
    import subprocess

    return subprocess.run(['git', '-C', str(root), 'ls-files', '--', rel],
                          capture_output=True, text=True).stdout.split('\n')[:-1]


def _project_migrate_touched_real(root, paths: list) -> list:
    """Из путей, тронутых переносом, — те, где git правда видит изменение.

    Шаг мог пройти впустую (правило сработало, а текст остался прежним) — в команду
    коммита такой файл идти не должен. Каталог считается изменённым, если git
    показывает что-то внутри него.
    """
    import subprocess

    names = list(dict.fromkeys(paths))
    git_status = ''
    for i in range(0, len(names), 40):          # pathspec'ами, порциями — не раздувать команду
        shown = subprocess.run(['git', '-C', str(root), 'status', '--porcelain', '--']
                               + names[i:i + 40], capture_output=True, text=True).stdout
        git_status += shown
    entries = [ln[3:].split(' -> ')[-1].strip('"')          # XY + пробел, дальше путь (`R old -> new`)
               for ln in git_status.splitlines() if ln.strip()]
    return [p for p in names
            if any(e == p or e.startswith(p + '/') or p.startswith(e + '/') for e in entries)]


def _project_migrate_any_hit(root, rules) -> bool:
    """Есть ли в текстах проекта строка, которую правила меняют: по ней решают,
    нужен ли rewrite-шаг уже переехавшему проекту (иначе план никогда не пустеет)."""
    for rel in _project_migrate_texts(root):
        _text, diffs = _project_migrate_rewritten(root / rel, rules, root)
        if diffs:
            return True
    return False


def _project_migrate_layout_plan(root, from_src: bool) -> list[tuple]:
    plan: list[tuple] = []
    fresh = root / CLACOTO_DIR
    old_dir, src_dir = root / CLACOTO_LEGACY_DIR, root / PROJECT_LEGACY_TOOLS_DIR
    if not old_dir.is_dir() and not (from_src and src_dir.is_dir()) \
            and not (root / PROJECT_LEGACY_ENTRY).is_file() \
            and not (root / CLACOTO_LEGACY_ENTRY).is_file() \
            and not clacoto_src_leftovers(root):
        # без переездов остаётся ревизия имён в текстах да этажно-конфтестные шаги:
        # проект уже на `.clacoto/core`, но адреса ещё плоские либо pytest ждёт обвязки
        floor = _project_migrate_floor_rules(root)
        if not any(_project_migrate_file_hits(root / r, _project_migrate_layout_rules(root))
                   for r in _project_migrate_texts(root)) \
                and not (floor and any(_project_migrate_file_hits(root / r, floor)
                                       for r in _project_migrate_texts(root))) \
                and not _project_migrate_any_hit(root, _project_migrate_src_topic_rules(())) \
                and not (_project_tools_pytest_needs_layer(root)
                         and not _project_tools_conftest_layer_has(root)):
            return []
    moved: list[tuple] = []          # куда переезжают папки: проекция путей для остальных шагов
    if old_dir.is_dir():
        if fresh.exists():
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/ соседствует с {CLACOTO_LEGACY_DIR}/ — '
                                            f'сольй {CLACOTO_LEGACY_DIR}/ в {CLACOTO_DIR}/ и снеси его',
                         ''))
        else:
            plan.append(('layout', 'mv', f'git mv {CLACOTO_LEGACY_DIR} {CLACOTO_DIR}',
                         (CLACOTO_LEGACY_DIR, CLACOTO_DIR)))
            moved.append((CLACOTO_LEGACY_DIR, CLACOTO_DIR))
    if from_src and src_dir.is_dir() and not old_dir.is_dir():
        if fresh.exists():
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/ соседствует с {PROJECT_LEGACY_TOOLS_DIR}/ — '
                                            'сольй руками и повтори', ''))
        else:
            plan.append(('layout', 'mv', f'git mv {PROJECT_LEGACY_TOOLS_DIR} {CLACOTO_DIR}',
                         (PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR)))
            moved.append((PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR))
    if from_src and src_dir.is_dir() and old_dir.is_dir() and not fresh.exists():
        for entry in sorted(src_dir.iterdir()):
            rel_src = f'{PROJECT_LEGACY_TOOLS_DIR}/{entry.name}'
            rel_dst = f'{CLACOTO_DIR}/{entry.name}'
            if (root / rel_dst).exists():
                plan.append(('layout', 'check', f'{rel_src}: во что складывать — {rel_dst} уже есть', ''))
            else:
                plan.append(('layout', 'mv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
                moved.append((rel_src, rel_dst))
    # Переезд тем внутрь `src/`: и то, что лежит в `.clacoto/` сверх раскладки, и то,
    # что принесут папочные переезды выше, — вторым шагом после `git mv` папок.
    src_moves = _project_migrate_src_moves(root, moved)
    for rel_src, rel_dst in src_moves:
        if (root / rel_dst).exists():
            plan.append(('layout', 'check', f'{rel_dst} уже есть, а {rel_src} — туда же: '
                                           'сольй вручную и повтори', ''))
            continue
        plan.append(('layout', 'mv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
        moved.append((rel_src, rel_dst))
    if moved:
        ignore = root / CLACOTO_DIR / '.gitignore'
        if 'report/' not in (ignore.read_text(encoding='utf-8', errors='replace')
                             if ignore.is_file() else ''):
            plan.append(('layout', 'ignore', f'{CLACOTO_DIR}/.gitignore: report/ — отчёты не в git', ''))
    for rel_now, rel_new in _project_migrate_renames(root, moved):
        plan.append(('layout', 'mv', f'git mv {rel_now} {rel_new}', (rel_now, rel_new)))
    bin_dir = root / CLACOTO_DIR / 'bin'          # упразднённый вход проекта — `git rm -r`
    bin_rm = False
    if bin_dir.is_dir():
        extra = sorted(n for n in os.listdir(bin_dir) if n not in ('cct', '__pycache__'))
        if extra or _project_migrate_entry_kind(root) == 'edited':
            plan.append(('layout', 'check', f'{CLACOTO_DIR}/bin/ — вход упразднён, но там '
                                 + ('`cct` правился руками' if not extra else
                                    'не только `cct`') + (f': {", ".join(extra)}' if extra else '')
                                 + ' — снеси сам: работает `cct` из плагина, а пути из его '
                                   'PYTHONPATH разложи по `.env` или обвязке', ''))
        else:
            plan.append(('layout', 'binrm', f'git rm -r {CLACOTO_DIR}/bin — вход упразднён, '
                                           'работает `cct` из плагина', f'{CLACOTO_DIR}/bin'))
            bin_rm = True
    for rel in (f'{CLACOTO_LEGACY_DIR}/bin/project_ai', PROJECT_LEGACY_ENTRY):
        if (root / rel).is_file():
            rel = _project_migrate_proj(rel, moved)
            if bin_rm and rel.startswith(f'{CLACOTO_DIR}/bin/'):
                break                             # его унесёт binrm тем же `git rm -r`
            if _project_migrate_entry_kind(root, rel) == 'edited':
                plan.append(('layout', 'check', f'{rel} правился руками — снеси сам: работает '
                                               '`cct` из плагина, а пути из его PYTHONPATH '
                                               'разложи по `.env` или обвязке', ''))
            else:
                plan.append(('layout', 'rm', f'git rm {rel} — вход упразднён, работает `cct` '
                                            'из плагина', rel))
            break
    if any(_project_migrate_file_hits(root / r, _project_migrate_layout_rules(root))
           for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', 'имена и пути прежней раскладки в текстах проекта', 'layout'))
    src_names = {rel_src.rsplit('/', 1)[-1] for rel_src, _ in src_moves}
    src_rules = _project_migrate_src_topic_rules(src_names)
    if src_rules and any(_project_migrate_file_hits(root / r, src_rules)
                         for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', f'пути к темам проекта: {CLACOTO_DIR}/<тема> → '
                                          f'{CLACOTO_TOOLS_DIR}/<тема>', ('src', src_names)))
    for file, rel, old, _ in _project_tools_migrate_edits(root):
        if file.is_file() and old in file.read_text(encoding='utf-8', errors='replace'):
            plan.append(('layout', 'edit', f'{rel}: путь к инструментам станет {CLACOTO_DIR}', rel))
    if src_moves and _project_migrate_conftest_src_pending(root):
        plan.append(('layout', 'conftestsrc',
                     f'conftest.py: {CLACOTO_TOOLS_DIR} — в список путей', ''))
    floor = _project_migrate_floor_rules(root)
    if floor and any(_project_migrate_file_hits(root / r, floor)
                     for r in _project_migrate_texts(root)):
        plan.append(('layout', 'rewrite', 'адреса этажей раскладки в текстах проекта', 'floor'))
    if _project_tools_pytest_needs_layer(root) and not _project_tools_conftest_layer_has(root):
        plan.append(('layout', 'conftest',
                     'conftest.py: import clacoto_path — pytest видит этажи слоя', ''))
    if src_moves and _project_migrate_pytest_path_pending(root):
        plan.append(('layout', 'pytestpath',
                     f'pytest-ini: {CLACOTO_DIR} в pythonpath станет {CLACOTO_TOOLS_DIR}', ''))
    if src_moves:
        plan.append(('layout', 'rootsfix',
                     f'{CLACOTO_TOOLS_DIR} глубже на уровень — вычисление корня в перенесённых .py',
                     ''))
    tests_moves, tests_notes = _project_migrate_test_moves(root, moved)
    tests_names = {rel_src.split('/')[1] for rel_src, _ in tests_moves}
    if tests_moves:
        moved += tests_moves
    for rel_src, rel_dst in tests_moves:
        plan.append(('layout', 'testmv', f'git mv {rel_src} {rel_dst}', (rel_src, rel_dst)))
    for note in tests_notes:
        plan.append(('layout', 'suggest', note, ''))
    if tests_names:
        rules = tests_rules(tests_names)
        if any(_project_migrate_file_hits(root / r, rules)
               for r in _project_migrate_texts(root)):
            plan.append(('layout', 'rewrite', 'пути к тестам тем: tests/<тема> → '
                                              f'{CLACOTO_TOOLS_DIR}/<тема>', ('tests', tests_names)))
    tools_tests = bool(tests_moves) or _project_migrate_tests_reach_tools(root, moved)
    if _project_migrate_pytest_testpaths_pending(root, tools_tests):
        plan.append(('layout', 'testpaths',
                     f'pytest-ini: testpaths — {CLACOTO_TOOLS_DIR} в список сбора тестов', ''))
    if not any(k == 'check' for _, k, _, _ in plan):
        have, fresh = project_tools_claude_state(root)
        if have and not fresh:                 # секция есть — освежить пути; не было — не вписывать
            plan.append(('layout', 'claude', 'CLAUDE.md: секция инструментов — по новому шаблону', ''))
    return plan


_PYTEST_INI_FILES = ('pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini')


def _project_migrate_src_kept(name: str) -> bool:
    """Имя из `.clacoto/`, которое в `tools/` не переезжает: папки раскладки и dot-файлы.

    `bin` здесь не держим нарочно: вход упразднён, его сносит `binrm`, а не переезд.
    """
    return name in {CLACOTO_CORE_NAME, CLACOTO_TOOLS_NAME,
                    *CLACOTO_ARTIFACT_DIRS} or name.startswith('.')


def _project_migrate_src_moves(root, moved: list[tuple]) -> list[tuple]:
    """Кто после папочных переездов встанет прямо в `.clacoto/` и обязан уехать в `src/`.

    Это дети `.clacoto/` сверх раскладки (темы, файлы) плюс дети папок, которые план
    уже переносит целиком (`project_ai/`, `src/`): для них переезд — второй шаг после
    папочного `git mv`. Имена, оставленные раскладкой (`bin`, `core`, `src`, отчёты,
    dot-файлы), не переезжают никогда.
    """
    names = set(clacoto_src_leftovers(root))
    for src, dst in moved:
        if dst == CLACOTO_DIR and (root / src).is_dir():
            try:
                names.update(n for n in os.listdir(root / src) if not _project_migrate_src_kept(n))
            except OSError:
                pass
    try:
        names.update(n for n in os.listdir(root / CLACOTO_DIR)
                     if not _project_migrate_src_kept(n))
    except OSError:
        pass
    names.discard('bin')                          # вход: его сносит binrm, не переезд
    moves = sorted((f'{CLACOTO_DIR}/{n}', f'{CLACOTO_TOOLS_DIR}/{n}')
                   for n in names if n != 'src')
    if 'src' in names:                            # промежуточная раскладка: дети src — в tools
        try:
            kids = [n for n in os.listdir(root / CLACOTO_SRC_LEGACY_DIR)
                    if not n.startswith('.')]
        except OSError:
            kids = []
        moves += sorted((f'{CLACOTO_SRC_LEGACY_DIR}/{n}', f'{CLACOTO_TOOLS_DIR}/{n}') for n in kids)
    return moves


def _project_migrate_src_topic_rules(names) -> list:
    """Правила путей к темам: `.clacoto/<тема>` → `.clacoto/tools/<тема>` — по именам переезда.

    `core`, `tools`, `report` и dot-файлы в списке не оказываются (имена берутся из
    переездов), а `.clacoto/tools/…` под правило не попадает: там после `.clacoto/`
    стоит `tools`, а не тема, — переписка идемпотентна сама по себе.

    Следом — ссылка на голый корень: `КОР / '.clacoto'` в конце выражения (тесты и
    обвязка, сверяющие список корней) после переезда тем смотрит в пустую папку;
    `Path('.clacoto')` и `os.path.join(…, '.clacoto')` под правило не попадают —
    там нет оператора склейки, а `'.clacoto',` в кортеже правит conftestsrc-шаг.
    """
    root_ref = (re.compile(r'([\w)\]])[ ]*/[ ]*([\'"])' + re.escape(CLACOTO_DIR)
                           + r'\2[ ]*([\]\)])'),
                r'\1 / \2' + CLACOTO_DIR + r'\2 / \2' + CLACOTO_TOOLS_NAME + r'\2\3')
    return [(re.compile(r'(?<![\w.-])' + re.escape(CLACOTO_DIR + '/') + re.escape(n)
                        + r'(?![\w-])'), f'{CLACOTO_TOOLS_DIR}/{n}') for n in sorted(names)] + [root_ref]


def tests_rules(names) -> list:
    """Правила путей к тестам тем: `tests/<тема>` → `.clacoto/tools/<тема>` — по именам переезда."""
    return [(re.compile(r'(?<![\w./-])' + re.escape(f'tests/{n}') + r'(?![\w-])'),
             f'{CLACOTO_TOOLS_DIR}/{n}') for n in sorted(names)]


def _project_migrate_test_moves(root, moved: list[tuple]) -> tuple[list, list]:
    """Переезд тестов тем: `tests/<тема>_/` → `.clacoto/tools/<тема>_/`, где это безопасно.

    Безопасно — это когда тема лежит (или переедет сюда же) в `tools/`, в папке тестов
    нет наполненного `conftest.py` — его фикстуры с переездом потерялись бы для чужих
    тестов, — и на месте нет коллизии имён. Переезжают только файлы тестов, переименованные
    под `<модуль>_test.py`; прочее (обвязку, фикстуры) перенос не трогает и перечисляет.
    Пустые и мёртвые папки — предложение (`suggest`): тесты перенос не сносит никогда.

    Returns:
        tuple: ([(откуда, куда)], [строк-предложений и перечислений]).
    """
    tests_dir = root / 'tests'
    if not tests_dir.is_dir():
        return [], []
    tools_dir = root / CLACOTO_TOOLS_DIR
    topics = {d.name for d in tools_dir.glob('*_') if d.is_dir()} if tools_dir.is_dir() else set()
    topics |= {rel_dst.split('/')[2] for _, rel_dst in moved
               if rel_dst.startswith(f'{CLACOTO_TOOLS_DIR}/') and rel_dst.count('/') == 2}
    moves, notes = [], []
    for topic_dir in sorted(tests_dir.glob('*_')):
        if not topic_dir.is_dir():
            continue
        ns = topic_dir.name
        tracked = [r for r in _project_migrate_tracked(root, f'tests/{ns}')
                   if r.endswith('.py') and '__pycache__' not in r]
        if not tracked:
            notes.append(f'tests/{ns}/ — под тестами ничего не числится (пусто или только кэш): '
                         'снеси, если не нужна')
            continue
        tests = [r for r in tracked if r.endswith('_test.py') or '/test_' in r]
        if not tests:
            notes.append(f'tests/{ns}/ — тестовых файлов нет, только {", ".join(tracked)}: '
                         'проверь, не мёртвая ли папка')
            continue
        if ns not in topics:
            notes.append(f'tests/{ns}/ — инструментов темы в {CLACOTO_TOOLS_DIR}/ нет, '
                         'тесты остаются: ' + ', '.join(tests))
            continue
        conftest = topic_dir / 'conftest.py'
        if conftest.is_file() and conftest.read_text(encoding='utf-8',
                                                     errors='replace').strip():
            notes.append(f'tests/{ns}/conftest.py с содержимым — тесты не переезжают '
                         f'(фикстуры потеряются): {", ".join(tests)}')
            continue
        blockers = [rel for rel in tracked if rel not in tests
                    and rel.split('/')[-1] not in ('conftest.py', '__init__.py')]
        for rel in tests:
            name = rel.split('/')[-1]
            dst_name = name if name.endswith('_test.py') else name[5:-3] + '_test.py'
            dst = f'{CLACOTO_TOOLS_DIR}/{ns}/{dst_name}'
            if (root / dst).exists():
                blockers.append(f'{rel} — на месте уже лежит {dst}')
                continue
            moves.append((rel, dst))
        if blockers:
            notes.append(f'tests/{ns}/ — не переезжает: ' + '; '.join(blockers))
            moves = [m for m in moves if m[0].rsplit('/', 1)[0] != f'tests/{ns}']
    return moves, notes


def _project_migrate_step_rules(root, arg) -> list:
    """Набор правил rewrite-шага: по метке набора, по этажности либо по именам перенесённых тем."""
    if arg == 'floor':
        return _project_migrate_floor_rules(root)
    if isinstance(arg, tuple) and arg and arg[0] == 'src':
        return _project_migrate_src_topic_rules(arg[1])
    if isinstance(arg, tuple) and arg and arg[0] == 'tests':
        return tests_rules(arg[1])
    return _project_migrate_rules(arg, root)


def _project_migrate_entry_kind(root, rel: str = CLACOTO_ENTRY) -> str:
    """Вход проекта — шаблонный или правленый руками: сносим только шаблонный молча.

    Отличить правку PYTHONPATH (её перенос обновит сам) от своей строки в остальном
    теле нельзя иначе как сравнением с шаблоном: совпадает весь код, кроме строк
    `PYTHONPATH`, — файл шаблонный (комментарии и пустые строки расходятся от версии
    к версии и в счёт не идут); иначе проект правил вход под себя, и молча затирать
    его перенос не будет.
    """
    file = root / rel
    if not file.is_file():
        return 'template'
    try:
        have = file.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError):
        return 'edited'

    def code(text):                       # исполняемые строки; PYTHONPATH и расчёт ROOT — версионные
        return [one for one in text.split('\n')
                if one.strip() and not one.lstrip().startswith('#')
                and 'PYTHONPATH' not in one and 'BASH_SOURCE' not in one]

    tmpl = _project_tools_template_bytes('bin.sh.tmpl').decode('utf-8')
    return 'template' if code(have) == code(tmpl) else 'edited'


def _project_migrate_core_tools(root) -> list:
    """core-only проект после переезда папки слоя: `tools/clacoto_/` с поиском.

    Того же требует владелец: перенос слоя в `.clacoto/core/` заводит в проекте
    declaration поиска — иначе перенесённый слой остаётся нечем искать. Точки входа
    не заводим: `cct` кладёт в PATH плагин. Заводим ровно declaration с обвязкой
    пакета — не трогая пример `hello_`, `.env` и секцию `CLAUDE.md`: их проекта нет,
    а навязывать их перенос не вправе. Существующий файл остаётся как есть.
    """
    created = []
    for rel, template in ((PROJECT_TOOLS_FIND_FILE, 'find.py.tmpl'),
                          (f'{CLACOTO_TOOLS_DIR}/{PROJECT_TOOLS_NS}/__init__.py', None)):
        file = root / rel
        if file.exists():
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('' if template is None
                        else _project_tools_template_bytes(template).decode('utf-8'),
                        encoding='utf-8')
        created.append(rel)
    return created


def _project_migrate_pytest_path_pending(root) -> bool:
    """В pytest-ini `pythonpath` голым токеном зовёт `.clacoto`: после переезда тем туда нечего.

    Голым — значит прежняя раскладка (темы лежали в `.clacoto/`); `.clacoto/core` и
    `.clacoto/tools` под вид не попадают: после них токену мешает `/`.
    """
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if file.is_file() and re.search(
                r'(?m)^\s*pythonpath\b[^\n]*(?<![\w./-])\.clacoto(?![\w./-])',
                file.read_text(encoding='utf-8', errors='replace')):
            return True
    return False


def _project_migrate_pytest_path(root) -> list:
    """Заменить в строке `pythonpath` голый `.clacoto` на каталог инструментов; правленые файлы.

    Правится только токен каталога инструментов: остальные адреса строки — чужие,
    их перенос не трогает. Идемпотентно: `.clacoto/tools` вида уже не даёт.
    """
    changed = []
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        text = file.read_text(encoding='utf-8', errors='replace')

        def fix(m):
            return m.group(1) + re.sub(r'(?<![\w./-])' + re.escape(CLACOTO_DIR) + r'(?![\w./-])',
                                       CLACOTO_TOOLS_DIR, m.group(2))

        new = re.sub(r'(?m)^(\s*pythonpath\b[ \t]*=[ \t]*)(.*)$', fix, text)
        if new != text:
            file.write_text(new, encoding='utf-8')
            changed.append(name)
    return changed


# Секция, где у каждого конфига живёт настройка pytest: в ini-файлах — `[pytest]`
# (`[tool:pytest]` в setup.cfg), в pyproject — `[tool.pytest.ini_options]`.
_PYTEST_INI_SECTIONS = {'pytest.ini': '[pytest]', 'tox.ini': '[pytest]',
                        'setup.cfg': '[tool:pytest]',
                        'pyproject.toml': '[tool.pytest.ini_options]'}


def _project_migrate_has_tests(path: Path) -> bool:
    """Есть ли в каталоге тестовый файл (эталон слою — `*_test.py` / `test_*.py`)."""
    if not path.is_dir():
        return False
    return any(f.suffix == '.py' and (f.stem.endswith('_test') or f.stem.startswith('test_'))
               for f in path.rglob('*.py') if '__pycache__' not in f.parts)


def _project_migrate_tests_reach_tools(root, moved: list[tuple]) -> bool:
    """Доедет ли тестовый файл до каталога инструментов: план ещё не выполнен, путь
    проецируем в координаты после переездов — тема в `src/` с тестом рядом это тест
    в `tools`, даже когда сама папка переезжает в два прыжка."""
    for src, _dst in moved:
        base = root / src
        if not base.is_dir() or src.startswith(f'{CLACOTO_TOOLS_DIR}/'):
            continue
        for file in base.rglob('*.py'):
            if '__pycache__' not in file.parts and (file.stem.endswith('_test')
                                                    or file.stem.startswith('test_')):
                if _project_migrate_proj(str(file.relative_to(root)),
                                         moved).startswith(f'{CLACOTO_TOOLS_DIR}/'):
                    return True
    return False


def _project_migrate_testpaths_span(text: str, section: str, toml: bool):
    """`(номера строк начала и конца, токены)` ключа `testpaths` в секции; None — ключа нет.

    Значение может занять несколько строк: в ini — отступ-продолжение, в toml —
    массив, закрытый не на первой строке. Токены — как их видит pytest.
    """
    lines = text.splitlines(keepends=True)
    in_section = False
    for i, line in enumerate(lines):
        head = line.strip()
        if head.startswith('['):
            in_section = head == section
            continue
        if not in_section:
            continue
        m = re.match(r'[ \t]*testpaths[ \t]*=', line)
        if not m:
            continue
        j, value = i, line[m.end():]
        if toml:
            while value.count('[') > value.count(']') and j + 1 < len(lines):
                j += 1
                value += lines[j]
            tokens = [a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', value)]
        else:
            while j + 1 < len(lines) and re.match(r'[ \t]+\S', lines[j + 1]):
                j += 1
                value += lines[j]
            tokens = [t for t in re.split(r'[,\s]+', value.strip()) if t]
        return i, j, tokens
    return None


def _project_migrate_testpaths_fix(root, tokens: list, tools_tests: bool | None = None) -> list:
    """Токены testpaths по-новому; пустой список — правки нет.

    `tools` дописываем, когда в нём есть тесты (`tools_tests` — ответ на тот же
    вопрос до переезда, когда тесты ещё лежат по прежним адресам); токены прежних
    раскладок (`.clacoto`, `.clacoto/src`, `project_ai`, `src`) меняем на каталог
    инструментов — темы оттуда переехали; `tests` держим, пока в нём ещё есть тесты.
    Прочие токены — чужие, их перенос не трогает. Идемпотентно: вида с `tools` не даёт.
    """
    if CLACOTO_TOOLS_DIR in [t.strip('/').replace('\\', '/') for t in tokens]:
        return []
    legacy = (CLACOTO_DIR, CLACOTO_SRC_LEGACY_DIR, CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR)
    out: list = []
    mapped = False
    for token in tokens:
        norm = token.strip('/').replace('\\', '/')
        if norm in legacy:
            mapped = True
            continue
        if norm == 'tests' and not _project_migrate_has_tests(Path(root) / norm):
            continue
        out.append(token)
    has = (_project_migrate_has_tests(Path(root) / CLACOTO_TOOLS_DIR)
           if tools_tests is None else tools_tests)
    if not mapped and not has:
        return []
    return out + [CLACOTO_TOOLS_DIR]


def _project_migrate_pytest_testpaths_pending(root, tools_tests: bool = False) -> bool:
    """Есть ли конфиг pytest с `testpaths`, куда после переезда стоит добавить каталог тем.

    `tools_tests` — будут ли после переезда тесты в каталоге инструментов: dry-run
    спрашивает план (темы с тестами ещё на прежних адресах), apply проверяет сам.
    """
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        span = _project_migrate_testpaths_span(
            file.read_text(encoding='utf-8', errors='replace'),
            _PYTEST_INI_SECTIONS[name], name == 'pyproject.toml')
        if span and _project_migrate_testpaths_fix(root, span[2], tools_tests):
            return True
    return False


def _project_migrate_pytest_testpaths(root) -> list:
    """Дописать `testpaths` конфигов pytest: темы с тестами переехали в каталог инструментов.

    Конфига нет или `testpaths` в нём нет — pytest и так ходит от корня, правки не нужно.
    Возвращает изменённые файлы.
    """
    changed = []
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if not file.is_file():
            continue
        toml = name == 'pyproject.toml'
        text = file.read_text(encoding='utf-8', errors='replace')
        span = _project_migrate_testpaths_span(text, _PYTEST_INI_SECTIONS[name], toml)
        if not span:
            continue
        start, end, tokens = span
        fixed = _project_migrate_testpaths_fix(root, tokens)
        if not fixed:
            continue
        lines = text.splitlines(keepends=True)
        indent = re.match(r'[ \t]*', lines[start])[0]
        value = ('[' + ', '.join(f'"{t}"' for t in fixed) + ']') if toml else ' '.join(fixed)
        lines[start:end + 1] = [f'{indent}testpaths = {value}\n']
        new = ''.join(lines)
        if not text.endswith('\n'):
            new = new.rstrip('\n')              # файл без перевода в конце — таким и остаётся
        if new != text:
            file.write_text(new, encoding='utf-8')
            changed.append(name)
    return changed


CONFTEST_SRC_RX = re.compile(r"(?<!str\()\b\w+\s*/\s*(['\"])" + re.escape(CLACOTO_DIR)
                             + r"\1(?=[ \t]*(?:[,\]\)]))")
# Элемент списка путей — то, за чем после кавычки идёт `,`, `]` или `)`. Присваивание
# (`TOOLS = ROOT / '.clacoto'`) под вид не подводят намеренно: дописка превратила бы
# его в кортеж; одинокий путь в конце строки — не список, его правка не касается.


def _project_migrate_conftest_src_pending(root) -> bool:
    """В conftest `.clacoto` стоит элементом списка путей, а `src` рядом нет: переезд требует добавить."""
    conftest = Path(root) / 'conftest.py'
    if not conftest.is_file():
        return False
    text = conftest.read_text(encoding='utf-8', errors='replace')
    if re.search(r"\.clacoto['\"]\s*/\s*['\"](?:tools|src)['\"]", text):
        return False                    # путь к инструментам уже есть (или его правит rewrite)
    return bool(CONFTEST_SRC_RX.search(text)
                or re.search(r"\b\w+\s*/\s*['\"]src['\"]", text))
                # from_src: `ROOT / 'src'` правит шаг edit, а tools доложим мы — ему вслед


def _project_migrate_conftest_src(root) -> str:
    """Доложить в conftest каталог `tools` сразу после `.clacoto`, сохранив порядок старшинства.

    Цикл вставляет через `insert(0)`: в начале `sys.path` окажется элемент, идущий в
    списке позже. `tools` встаёт после `.clacoto` — значит в пути он перед хвостов
    прежней раскладки, тот же порядок старшинства, что задаёт `clacoto_tool_dirs`.
    """
    conftest = Path(root) / 'conftest.py'
    text = conftest.read_text(encoding='utf-8', errors='replace')
    new = CONFTEST_SRC_RX.sub(lambda m: f"{m.group(0)}, {m.group(0)} / '"
                                        f"{CLACOTO_TOOLS_NAME}'", text)
    if new == text:
        return 'skipped'
    conftest.write_text(new, encoding='utf-8')
    return 'дописан'


# Простая форма вычисления корня: от `Path(__file__)` — цепочка `.resolve()`/`.parent`
# и (опционально) `.parents[N]`. `.parent`^p это parents[p-1], `.parent`^p `.parents[n]`
# — parents[p+n]; уровень, лежащий выше своего каталога, перенос добирает ссылкой.
ROOTS_SAFE_RX = re.compile(r'Path\(__file__\)((?:\.resolve\(\)|\.parent(?!s))*)'
                           r'(?:\.parents\[(\d+)\])?')


def _project_migrate_roots_fix(root) -> tuple:
    """Перенесённые .py стали глубже на уровень: правка вычисления корня проекта в них.

    `parents[N]` и цепочки `.parent`, которые до переезда дотягивались до `.clacoto/`
    или корня, теперь недобирают ссылку — добавляем её, сохраняя прежний референт.
    Формы посложнее (`os.path.dirname`, `parents` у вычисленного пути) правкой не
    трогаем: показываем их file:line — пусть человек проверит.

    Returns:
        tuple: (список правленых путей, предупреждения `файл:строка — …`).
    """
    changed, warns = [], []
    for rel in _project_migrate_texts(root):
        if not rel.startswith(f'{CLACOTO_TOOLS_DIR}/') or not rel.endswith('.py'):
            continue
        file = root / rel
        try:
            text = file.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        lines = text.split('\n')
        touched = False

        def bump(m):                       # уровень выше своего каталога — сдвинуть на ссылку
            chain, n = m.group(1), m.group(2)
            depth = chain.count('.parent') + int(n or 0)
            if n is not None:
                return m.group(0) if depth < 1 else (
                    f'Path(__file__){chain}.parents[{int(n) + 1}]')
            return m.group(0) if depth < 2 else f'Path(__file__){chain}.parent'

        for i, line in enumerate(lines):
            if '__file__' not in line or line.lstrip().startswith('#'):
                continue
            new = ROOTS_SAFE_RX.sub(bump, line)
            if new != line:
                lines[i] = new
                touched = True
            if ('os.path' in line or 'dirname' in line
                    or '.parents[' in line and not any(m.group(2)
                                                      for m in ROOTS_SAFE_RX.finditer(line))):
                warns.append(f'{rel}:{i + 1} — корень вычислен не простой формой, проверь')
        if touched:
            file.write_text('\n'.join(lines), encoding='utf-8')
            changed.append(rel)
    return changed, warns


def _project_tools_pytest_needs_layer(root) -> bool:
    """В pytest-ini проекта `pythonpath` упоминает `.clacoto/core`: тесты идут режимом c."""
    for name in _PYTEST_INI_FILES:
        file = Path(root) / name
        if file.is_file() and re.search(r'(?m)^\s*pythonpath\b[^\n]*\.clacoto/core',
                                        file.read_text(encoding='utf-8', errors='replace')):
            return True
    return False


def _project_tools_conftest_layer_has(root) -> bool:
    """В корневом conftest строка `import clacoto_path` уже есть — второй раз не надо."""
    conftest = Path(root) / 'conftest.py'
    if not conftest.is_file():
        return False
    return bool(re.search(r'(?m)^\s*import clacoto_path\b',
                          conftest.read_text(encoding='utf-8', errors='replace')))


def _project_tools_conftest_layer(root) -> str:
    """Поставить в корневой conftest `import clacoto_path`: нет файла — создать, нет строки — вписать.

    Строка встаёт после последней строки с `sys.path` (обвязка пути обязана случиться
    до раскладки: `clacoto_path` вставляет этажи за записью корня, а корень в пути уже
    лежит — его кладёт pytest `pythonpath`); когда `sys.path` в файле нет — после
    заголовочных импортов. Идемпотентна: готовый файл не меняется вовсе.
    """
    conftest = Path(root) / 'conftest.py'
    line = ('import clacoto_path  # noqa: E402,F401  '
            '— сам раскладывает этажи слоя по sys.path')
    if not conftest.is_file():
        conftest.write_text('"""Пути слоя для тестов: `pythonpath` в ini кладёт корень, '
                            'этажи раскладывает этот импорт."""\n' + line + '\n',
                            encoding='utf-8')
        return 'создан'
    text = conftest.read_text(encoding='utf-8', errors='replace')
    if _project_tools_conftest_layer_has(root):
        return 'skipped'
    lines = text.split('\n')
    index = max((i for i, one in enumerate(lines)
                 if 'sys.path' in one and not one.lstrip().startswith('#')), default=-1)
    if index < 0:                               # sys.path-строк нет — после заголовочных импортов
        block = -1
        in_doc = False
        for i, one in enumerate(lines):
            stripped = one.strip()
            if not stripped or stripped.startswith('#'):
                continue
            if stripped[:3] in ('"""', "'''"):
                quote = stripped[:3]
                one_line = stripped.endswith(quote) and stripped.count(quote) == 2
                if not one_line:
                    in_doc = not in_doc
                continue
            if in_doc:
                continue
            if stripped.startswith(('import ', 'from ')):
                block = i
                continue
            break
        index = block
    lines.insert(index + 1, '\n' + line)
    conftest.write_text('\n'.join(lines), encoding='utf-8')
    return 'дописан'


def _project_migrate_floor_map(root) -> dict:
    """Как адреса пакетов слоя меняются с плоской раскладки на этажную — по реальному layout.

    Ключ — имя пакета по-старому, значение — новый путь от корня слоя. Список строится
    списком каталогов `.clacoto/core/` (этажом плагинов и темами), а не списком из головы:
    новая тема — папка, а не правка этого файла. Пакета нет на новом месте, или старый
    плоский каталог ещё стоит в слое (submodule не обновлён) — имени в списке нет:
    переписывать на несуществующий адрес нельзя. `harness_skills` — исключение: отдельной
    папкой её в новом слое нет уже никогда, она переехала в `skills` на корень слоя.
    """
    core = Path(root) / CLACOTO_SUBMODULE_HOME
    if not core.is_dir():
        return {}
    mapping = {}
    # Пакеты новой раскладки: `claude_` переехал целиком — заставы в `hooks/claude_hook`,
    # запускатель в `scripts/claude_plugin`, сессии остались `claude_` (темы `tools/`).
    # Правила с `/` внутри имени конкретнее общих, потому идут первыми (см. сортировку
    # в `_project_migrate_floor_rules`).
    for old_name, new_path in (('claude_/hook', 'hooks/claude_hook'),
                               ('claude_/plugin', 'scripts/claude_plugin'),
                               ('claude_/claude_ext', 'scripts/claude_plugin/claude_plugin_ext')):
        # адрес на месте: каталог пакета либо хотя бы его этаж-родитель;
        # переписывать на несуществующий адрес нельзя
        if (core / new_path).is_dir() or (core / new_path).parent.is_dir():
            mapping.setdefault(old_name, new_path)
    for entry in _project_migrate_dirs(core / 'hooks'):
        mapping.setdefault(entry, 'hooks/' + entry)
    for entry in _project_migrate_dirs(core / 'scripts'):
        mapping.setdefault(entry, 'scripts/' + entry)
    for entry in _project_migrate_dirs(core / 'harness'):
        mapping.setdefault(entry, 'harness/' + entry)
    for topic in _project_migrate_dirs(core / 'tools'):
        for pkg in _project_migrate_dirs((core / 'tools') / topic):
            mapping.setdefault(pkg, f'tools/{topic}/{pkg}')
    if (core / 'skills').is_dir():
        mapping.setdefault('harness_skills', 'skills')
    # Этажи плагинов этого слоя: `plugins/<имя>/harness/<пакет>` — мигрируют вместе со слоем.
    for plugin in _project_migrate_dirs(core / 'plugins'):
        for pkg in _project_migrate_dirs((core / 'plugins') / plugin / 'harness'):
            mapping.setdefault(pkg, f'plugins/{plugin}/harness/{pkg}')
    return {name: target for name, target in mapping.items()
            if name not in ('harness', 'plugin', 'tools') and not (core / name).is_dir()}


def _project_migrate_dirs(base) -> list[str]:
    """Неслужебные подкаталоги каталога (имена): без скрытых и без `__pycache__`."""
    try:
        with os.scandir(base) as it:
            return sorted(e.name for e in it
                          if e.is_dir() and not e.name.startswith(('__', '.')))
    except OSError:
        return []


def _project_migrate_floor_rules(root) -> list:
    """Правила этажей для текстов проекта: `.clacoto/core/<пакет>` → `.clacoto/core/<этаж>/<пакет>`."""
    # Конкретные правила (с `/` в имени) — раньше общих: иначе короткое `claude_`
    # съест префикс у `claude_/hook` раньше, чем сработает длинное.
    # Правило с `/` внутри имени ловит и файл на новом месте (`claude_/claude_ext.py`),
    # поэтому перед ним допустима точка; общее имя с точкой не сливается.
    return [(re.compile(r'(?<=\.clacoto/core/)' + re.escape(name)
                        + (r'(?![\w-])' if '/' in name else r'(?![\w.-])')), target)
            for name, target in sorted(_project_migrate_floor_map(root).items(),
                                       key=lambda item: (-len(item[0]), item[0]))]


def _project_migrate_sub_paths(root) -> list[str]:
    """Пути submodule из `.gitmodules`: их внутренности перенос не трогает."""
    file = root / '.gitmodules'
    if not file.is_file():
        return []
    return re.findall(r'(?m)^\s*path\s*=\s*(.+?)\s*$',
                      file.read_text(encoding='utf-8', errors='replace'))


def _project_migrate_proj(rel: str, moved: list[tuple]) -> str:
    """Как будет называться путь после уже запланированных переездов папок.

    Переезды бывают в несколько прыжков (`project_ai/` → `.clacoto/` → `.clacoto/src/`
    → `.clacoto/tools/`),
    поэтому проекция применяется, пока путь меняется: каждый шаг уносит его глубже,
    цикла не выходит.
    """
    for _ in range(len(moved) + 1):
        for src, dst in sorted(moved, key=lambda p: -len(p[0])):
            if rel == src or rel.startswith(src + '/'):
                rel = dst + rel[len(src):]
                break
        else:
            break
    return rel


def _project_migrate_renames(root, moved: list[tuple]) -> list[tuple]:
    """Каталоги `project_ai_/` и файлы `project_ai_*.py` в папках инструментов: (станет откуда, станет куда).

    План строится до переездов папок, поэтому пути проекцируются в координаты
    после них: apply двигает папку первым, эти переезды идут по уже новым адресам.
    """
    dirs, files = [], []
    subs = _project_migrate_sub_paths(root)
    for base in (CLACOTO_LEGACY_DIR, PROJECT_LEGACY_TOOLS_DIR, CLACOTO_DIR):
        base_dir = root / base
        if not base_dir.is_dir():
            continue
        for dir in sorted(base_dir.rglob('project_ai_')):
            if dir.is_dir():
                rel = str(dir.relative_to(root))
                if any(rel == sp or rel.startswith(sp + '/') for sp in subs):
                    continue                      # внутренности submodule — не наши
                dirs.append((rel, rel[:len(rel) - len('project_ai_')] + PROJECT_TOOLS_NS))
        for file in sorted(base_dir.rglob('project_ai_*.py')):
            if file.is_dir():
                continue
            rel = str(file.relative_to(root))
            if any(rel.startswith(sp + '/') for sp in subs):
                continue
            for src, dst in dirs:                     # переезд каталога важнее правки имени файла
                if rel.startswith(src + '/'):
                    rel = dst + '/' + rel[len(src) + 1:]
            name = rel.rsplit('/', 1)[-1]
            if name.startswith('project_ai_'):
                files.append((rel, rel[:rel.rfind('project_ai_')] + PROJECT_TOOLS_NS
                              + name[len('project_ai_'):]))
    pairs = [(a, b) for a, b in dirs if a != b] + [(a, b) for a, b in files if a != b]
    return list(dict.fromkeys((_project_migrate_proj(a, moved), _project_migrate_proj(b, moved))
                              for a, b in pairs if _project_migrate_proj(a, moved)
                              != _project_migrate_proj(b, moved)))


def _project_migrate_guard(root, plan) -> tuple[list, list]:
    """Отказы и предупреждения перед применением: merge/rebase, стейдженный индекс, чистота submodule."""
    import subprocess

    refusals, warnings = [], []
    top = subprocess.run(['git', '-C', str(root), 'rev-parse', '--absolute-git-dir'],
                         capture_output=True, text=True)
    if top.returncode != 0:
        warnings.append('это не git-дерево: перенос пойдёт перемещением без git — коммить руками')
        return refusals, warnings
    gitdir = Path(top.stdout.strip())
    for marker, name in (('MERGE_HEAD', 'слияние'), ('rebase-merge', 'перебаза'),
                         ('rebase-apply', 'перебаза'), ('CHERRY_PICK_HEAD', 'cherry-pick')):
        if (gitdir / marker).exists():
            refusals.append(f'в репозитории идёт {name} ({marker}) — заверши или отмени её и повтори')
    staged = subprocess.run(['git', '-C', str(root), 'diff', '--cached', '--quiet'],
                            capture_output=True)
    if staged.returncode == 1:
        refusals.append('в индексе уже есть стейдженные правки — сделай коммит или '
                        '`git restore --staged` и повтори')
    worktrees = subprocess.run(['git', '-C', str(root), 'worktree', 'list', '--porcelain'],
                               capture_output=True, text=True).stdout.splitlines()
    paths = [line[len('worktree '):] for line in worktrees if line.startswith('worktree ')]
    if len(paths) > 1:
        warnings.append('у репозитория связанные worktree — в них папки переедут только после '
                        'обновления линии: ' + ', '.join(paths))
    for _, kind, _, arg in plan:
        if kind == 'mv' and isinstance(arg, tuple) and arg[0] in (PROJECT_LEGACY_SUBMODULE_DIR,
                                                                  CLACOTO_SUBMODULE_DIR):
            refusals += _project_migrate_submodule_guard(root / arg[0])   # перенос трогает gitlink
    return refusals, warnings


def _project_migrate_submodule_guard(sub) -> list[str]:
    """Внутренности submodule должны быть чистыми и отправленными: перенос трогает gitlink."""
    import subprocess

    refusals = []
    if not (sub / '.git').exists():
        return [f'{sub.name}/ не похож на git-checkout — переноси submodule руками']
    dirty = subprocess.run(['git', '-C', str(sub), 'status', '--porcelain'],
                           capture_output=True, text=True).stdout.strip()
    if dirty:
        refusals.append(f'в {sub.name}/ есть незакоммиченные правки — коммить их в слое '
                        'и обнови указатель, потом переноси')
    unpushed = subprocess.run(['git', '-C', str(sub), 'log', '--oneline', 'HEAD',
                               '--not', '--remotes'], capture_output=True, text=True)
    if unpushed.returncode == 0 and unpushed.stdout.strip():
        refusals.append(f'в {sub.name}/ есть коммиты, не отправленные в remote — сначала push слоя')
    return refusals


def _project_migrate_state(root) -> dict:
    """Что уже грязно до переноса: грязное не стейджится, но честно переписывается."""
    import subprocess

    proc = subprocess.run(['git', '-C', str(root), 'status', '--porcelain=v1', '-z'],
                          capture_output=True, text=True)
    dirty = set()
    if proc.returncode == 0:
        for record in proc.stdout.split('\0'):
            if len(record) > 3 and record[:2] != '??':
                dirty.add(record[3:].split(' -> ')[-1])
    return {'dirty': dirty}


def _project_migrate_stage(root, rel: str) -> None:
    """Стейдж своего файла переноса; файл был грязным — решение принимает вызывающий."""
    import subprocess

    subprocess.run(['git', '-C', str(root), 'add', '--', rel], capture_output=True)


def _project_migrate_texts(root) -> list[str]:
    """Тексты переноса: tracked минус папки слоя; + незатрекаемый settings.local. Ключи — никогда."""
    import subprocess

    proc = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'], capture_output=True, text=True)
    if proc.returncode == 0:
        rels = [r for r in proc.stdout.split('\0') if r]
    else:
        rels = [str(p.relative_to(root)) for p in root.rglob('*')
                if p.is_file()
                and not ({'.git', '.venv', 'node_modules', '__pycache__'} & set(p.parts))]
    keep = [r for r in rels
            if r.split('/', 1)[0] not in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)
            and not r.startswith(f'{CLACOTO_SUBMODULE_HOME}/')   # внутри слоя — его правки, не наши
            and not r.startswith(f'{CLACOTO_DIR}/bin/')   # вход: он на снос, fallback-и править нельзя
            and not r.startswith('bin/')                  # прежний вход — тем более
            and not re.search(r'(?:^|/)migrations?/.*\.sql$', r)]   # применённую миграцию не правят
    extra = '.claude/settings.local.json'
    if (root / extra).is_file() and extra not in keep:
        keep.append(extra)
    # ключи не трогаем и не печатаем; симлинк может вести за пределы проекта
    return [r for r in dict.fromkeys(keep)
            if not r.split('/')[-1].startswith('.env.local') and not (root / r).is_symlink()]


def _project_migrate_untracked(rel: str) -> bool:
    """Правки, которые в git не попадут в принципе: локальные настройки."""
    return rel == '.claude/settings.local.json'


def _project_migrate_foreign(line: str, at: int, root: str) -> bool:
    """Имя в позиции `at` — хвост чужого пути (`~/…`, `/srv/…` вне проекта): это другая папка.

    Две поправки: `/app/…` — путь слоя **внутри контейнера** этого же проекта, править
    надо; `clacoto` в github/gitlab-ссылке — имя репозитория, а не папка проекта: его
    правкой переписывался бы url чужого (и своего) git-бара.
    """
    head = re.search(r'[^\s"\'`()\[\]<>=:,;|]*$', line[:at]).group(0)
    if line[at:at + 7] == 'clacoto' and re.search(r'(?:github|gitlab|bitbucket)\.com[/:]', line[:at]):
        return True                             # имя репозитория в url — не папка раскладки
    if head == '/app' or head.startswith('/app/'):
        return False                            # внутренность контейнера этого проекта
    if not head.startswith(('~', '/', '$HOME')) or head in ('~', '/'):
        return False
    if line[:at - len(head)].endswith('>'):             # «<корень>/…» — место проекта
        return False
    return not head.startswith(root.rstrip('/') + '/') and not line[:at].endswith('://' + head.lstrip('/')) \
        and not re.search(r'https?:' + re.escape(head) + '$', line[:at])


def _project_migrate_rewritten(file, rules, root='') -> tuple[str | None, list[str]]:
    """Переписанный текст файла и дифф построчно; бинарь и чужая кодировка — (None, [])."""
    try:
        text = file.read_bytes().decode('utf-8')       # байтами: CRLF остаётся CRLF
    except (OSError, UnicodeDecodeError):
        return None, []
    if '\0' in text:
        return None, []
    lines, diffs = text.split('\n'), []
    for i, line in enumerate(lines, 1):
        new = line
        for rx, rep in rules:
            if callable(rep):
                # правило с корнем в замыкании: чужие пути оно разбирает само
                new = rx.sub(rep, new)
                continue
            new = rx.sub(lambda m, rep=rep: m.group(0)
                         if _project_migrate_foreign(m.string, m.start(), str(root))
                         else m.expand(rep), new)
        if new != line:
            lines[i - 1] = new
            diffs += [f'      {file.name}:{i}', f'        − {line.strip()[:160]}',
                      f'        + {new.strip()[:160]}']
    return ('\n'.join(lines) if diffs else None), diffs


def _project_migrate_file_hits(file, rules) -> list[str]:
    """Строки файла, которые правила переписали бы (для плана; сам файл не трогает)."""
    text, diffs = _project_migrate_rewritten(Path(file), rules)
    return diffs if text is not None else []


def _project_migrate_rules(arg: str, root=None) -> list:
    """Набор правил по метке шага: прежняя переписка, новая, обе подряд, раскладка.

    `root` — корень переноса: у раскладки правила с абсолютными вызовами упразднённого
    входа; без корня набор остаётся общим (тесты правил, план без проекта).
    """
    if arg == 'sub':
        return _PROJECT_MIGRATE_SUB_RULES
    if arg == 'core':
        return _PROJECT_MIGRATE_CORE_RULES
    if arg == 'subcore':
        return _PROJECT_MIGRATE_SUB_RULES + _PROJECT_MIGRATE_CORE_RULES
    if arg == 'floor':
        raise ValueError('правила этажей зависят от раскладки — их считает вызывающий')
    return _project_migrate_layout_rules(root) if root else _PROJECT_MIGRATE_LAYOUT_RULES


def _project_migrate_docker_warning(root) -> list[str]:
    """Запущенные контейнеры, у которых PYTHONPATH или монтирования смотрят на прежнюю
    папку слоя: после переноса они увидят пустоту — предупреждаем, если docker под рукой."""
    import shutil
    import subprocess

    if not shutil.which('docker'):
        return []
    try:
        run = subprocess.run(['docker', 'ps', '--format', '{{.ID}}'],
                             capture_output=True, text=True, timeout=20, check=False)
        ids = run.stdout.split()
        if not ids:
            return []
        insp = subprocess.run(['docker', 'inspect', '--format',
                               '{{.Name}}\t{{json .Config.Env}}\t{{json .HostConfig.Binds}}', *ids],
                              capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    marks = [f'/app/{n}' for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    marks += [f'PYTHONPATH={n}' for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    marks += [str(root / n) for n in (CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR)]
    names = sorted({line.split('\t', 1)[0].lstrip('/') for line in insp.stdout.splitlines()
                    if any(m in line for m in marks)})
    if not names:
        return []
    return ['⚠ запущенные контейнеры держат PYTHONPATH/монтирования на прежней папке слоя — '
            'перезапусти их после переноса: ' + ', '.join(names)]


def _project_migrate_rewrite_diffs(root, plan) -> list[str]:
    """Для dry-run: какие строки текстов поменяют rewrite-шаги плана."""
    out = []
    for part, kind, what, arg in plan:
        if kind != 'rewrite':
            continue
        rules = _project_migrate_step_rules(root, arg)
        out.append(f'    строки, которые поменяет «{what}»:')
        for rel in _project_migrate_texts(root):
            _text, diffs = _project_migrate_rewritten(root / rel, rules, root)
            if diffs:
                out += diffs[:16] + (['      … и ещё'] if len(diffs) > 16 else [])
    return out


def _project_migrate_compat_link(root, old: str = PROJECT_LEGACY_SUBMODULE_DIR,
                                 new: str = CLACOTO_SUBMODULE_DIR) -> str:
    """Симлинк прежней папки на новую, живущий вне git; в `.git/info/exclude` — чтобы не мозолил."""
    link = root / old
    if link.is_symlink():
        return f'{old} -> уже на месте' if link.readlink() == Path(new) \
            else f'{old} — симлинк не туда, поправь руками'
    if link.exists():
        return f'{old}/ занято — compat-симлинк не поставлен, снеси и повтори'
    link.symlink_to(new)
    exclude = root / '.git' / 'info' / 'exclude'
    gitdir = root / '.git'
    if gitdir.is_file():                       # linked worktree: .git — указатель
        raw = gitdir.read_text(encoding='utf-8').strip()
        if raw.startswith('gitdir:'):
            exclude = Path(raw[len('gitdir:'):].strip()) / 'info' / 'exclude'
    exclude.parent.mkdir(parents=True, exist_ok=True)
    have = exclude.read_text(encoding='utf-8', errors='replace') if exclude.is_file() else ''
    if old not in have.split('\n'):
        exclude.write_text((have.rstrip('\n') + '\n' if have else '') + f'{old}\n',
                           encoding='utf-8')
    return f'{old} -> {new} (вне git, в .git/info/exclude)'


def _project_tools_migrate_cmd(root: Path, rest: list) -> int:
    """`migrate [--apply] [--submodule] [--layout] [--from-src]` — план по умолчанию, части независимо."""
    ap = argparse.ArgumentParser(
        prog='project_tools migrate',
        description='Перенести унаследованную раскладку: папку submodule (py_modules/ или '
                    'clacoto/) в .clacoto/core/, папки инструментов (project_ai/, темы под '
                    '.clacoto/, с --from-src и src/, промежуточный .clacoto/src/) в '
                    '.clacoto/tools/, упразднённый вход (bin/project_ai, .clacoto/bin/) '
                    'снести, имена и пути текстом — правкой. Без --apply показывается '
                    'только план; без флагов частей — обе части.')
    ap.add_argument('--apply', action='store_true', help='выполнить план, а не показать его')
    ap.add_argument('--submodule', action='store_true', help='только переезд папки submodule')
    ap.add_argument('--layout', action='store_true', help='только переезд раскладки проекта')
    ap.add_argument('--from-src', action='store_true',
                    help='в раскладке трогать и src/ — только там, где инструменты жили до .clacoto/')
    ap.add_argument('--compat-link', action='store_true',
                    help='оставить compat-симлинк clacoto -> .clacoto/core (по умолчанию снимается)')
    ns = ap.parse_args(rest)
    submodule = True if not (ns.submodule or ns.layout) else ns.submodule
    layout = True if not (ns.submodule or ns.layout) else ns.layout
    text, rc = project_tools_migrate(root, apply=ns.apply, submodule=submodule, layout=layout,
                                     from_src=ns.from_src, compat_link=ns.compat_link)
    print(text)
    return rc


def _project_tools_migrate_edits(root):
    """Точечные правки путей к инструментам: conftest и `roots()` поискового класса."""
    conftest = root / 'conftest.py'
    find_file = project_tools_declaration(root, PROJECT_TOOLS_FIND_FILE)
    return [
        (conftest, 'conftest.py', f"ROOT / '{PROJECT_LEGACY_TOOLS_DIR}'",
         f"ROOT / '{CLACOTO_DIR}'"),
        (find_file, PROJECT_TOOLS_FIND_FILE, f"[ROOT / '{PROJECT_LEGACY_TOOLS_DIR}']",
         'clacoto_tool_dirs(ROOT)'),
    ]


def _project_tools_migrate_find_import(file) -> None:
    """Дописать в поисковый класс импорт корней, которые правкой получил `roots()`.

    Свой импорт (проект мог дописать его сам) правка не дублирует: имя функции
    ищется до `def roots`, а не по всему файлу.
    """
    text = file.read_text(encoding='utf-8')
    if 'clacoto_tool_dirs' in text.split('def roots')[0]:
        return
    file.write_text(text.replace('from pathlib import Path',
                                 'from pathlib import Path\n\n'
                                 'from project_.project_ import clacoto_tool_dirs', 1),
                    encoding='utf-8')


def _project_tools_migrate_move(root, src_rel: str, dst_rel: str) -> int:
    """`git mv src_rel dst_rel`; не git-рабочее дерево — перенос без git. 0 — git, -1 — без git, 1 — отказ.

    Исчезнувшего источника нет в плане только когда шаг уже сделан — возврат 0
    делает повтор переноса пустым (идемпотентность), а не ошибкой.
    """
    import subprocess

    src, dst = root / src_rel, root / dst_rel
    if not src.exists():
        return 0                                    # шаг уже сделан — перенос идемпотентен
    if dst.parent != src.parent:                    # вход: приёмник глубже — каталог нужен заранее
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


def _project_tools_migrate_bin_rm(root, cwd: str) -> None:
    """Снести упразднённый вход целиком: `git rm -r` по папке, не-отслеживаемые остатки — следом."""
    import shutil
    import subprocess

    bin_dir = root / CLACOTO_DIR / 'bin'
    try:
        subprocess.run(['git', '-C', cwd, 'rm', '-r', '-q', '--', f'{CLACOTO_DIR}/bin'],
                       capture_output=True)
    except OSError:
        pass
    if bin_dir.is_dir():
        shutil.rmtree(bin_dir, ignore_errors=True)
    entry_dir = root / 'bin'                       # опустевший от прежнего входа корень — вон
    if entry_dir.is_dir() and not any(entry_dir.iterdir()):
        entry_dir.rmdir()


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
        req = Path(__file__).resolve().parents[3] / 'requirements-tools.txt'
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


# Снимок шаблонов на старт migrate: в core-only проекте модуль исполняется из
# переносимого `clacoto/`, и после `git mv` путь `__file__`/template — уже пустой.
_MIGRATE_TEMPLATES: dict = {}


def _project_tools_template_bytes(name: str) -> bytes:
    """Содержимое шаблона: из снимка старта migrate, если дерево модуля уже перенесено."""
    if name in _MIGRATE_TEMPLATES:
        return _MIGRATE_TEMPLATES[name]
    return _project_tools_template(name).read_bytes()


def _project_tools_claude_body() -> str:
    """Секция инструментов для `CLAUDE.md`: шаблон, где адреса раскладки подставлены из конфига.

    Метки шаблона — `{tools}` и `{core}`: имена папок берутся из `layout.json`, и
    секция не стареет, когда раскладка настроена иначе эталонной.
    """
    return (_project_tools_template_bytes('claude_section.md.tmpl').decode('utf-8')
            .rstrip('\n')
            .replace('{tools}', CLACOTO_TOOLS_DIR).replace('{core}', CLACOTO_SUBMODULE_HOME))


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
        return [_project_tools_claude_body()]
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

    Слой ищется последним: своё имя проекта всегда сильнее однофамильца в `clacoto`;
    внутри проекта порядок корней задаёт `clacoto_tool_dirs`.
    """
    from clacoto_path import clacoto_path_layer_dirs
    for base in (*clacoto_tool_dirs(root), _project_tools_layer(root)):
        for pkg in clacoto_path_layer_dirs(base):
            for suffix in ('.py', '_.py'):
                for file in sorted(pkg.glob(f'{flat}{suffix}')):
                    if file.stem in PROJECT_TOOLS_SKIP:
                        continue
                    if base.name == CLACOTO_DIR and pkg.name in CLACOTO_ARTIFACT_DIRS:
                        continue                               # выход слоя, а не инструмент
                    return f'{file.parent.name}.{file.stem}'
    return ''


def _project_tools_layer(root) -> Path:
    """Каталог слоя для коротких имён: `clacoto` проекта, иначе слой, где живёт этот модуль."""
    local = Path(root) / 'clacoto'
    return local if local.is_dir() else Path(__file__).resolve().parents[3]


def _project_tools_short_records(flat: str, records) -> str:
    """То же по описи, что `_project_tools_short` по файлам: `flat`, затем `flat_`."""
    for wanted in (flat, f'{flat}_'):
        for record in records:
            if record['name'] == wanted and record['package'] not in PROJECT_TOOLS_SKIP:
                return record['module']
    return ''


def _project_tools_file(flat: str, root) -> str:
    """Файл полного имени `pkg.mod`: в каталогах инструментов или в `clacoto/` проекта; пусто — нет."""
    parts = flat.replace('.', '/')
    for base in (*clacoto_tool_dirs(root), Path(root) / 'clacoto'):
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
        print(f'usage: {project_entry_shown()} <модуль> [args…]  |  list  |  '
              f'find "<что нужно>"  |  usage  |  init  |  setup  |  migrate', file=sys.stderr)
        return 0
    if command == 'init':
        return _project_tools_init_cmd(root, rest)
    if command == 'setup':
        return _project_tools_setup_cmd(root, rest)
    if command == 'migrate':
        return _project_tools_migrate_cmd(root, rest)
    if not command:
        print(f'usage: {project_entry_shown()} <модуль> [args…]   (список — list, '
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
        print(f'  поиск словами: {project_entry_shown()} find "{command}"   '
              f'полный список: {project_entry_shown()} list', file=sys.stderr)
        return 2
    return project_tools_run(got['module'], rest, project)


if __name__ == '__main__':
    sys.exit(project_tools_main())
