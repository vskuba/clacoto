"""Замер `tool_find` как регрессия: docs/tool_find.md §6.1, второй замер (06.12.2026).

25 проверок: 18 одиночных запросов с ожидаемым №1 и 3 цепочки с ожидаемым выбором на
каждый шаг (7 шагов). Шесть последних одиночных запросов — из held-out промера
(holdout-1.md: O06, W36, O01, O09, O11, W27), тексты дословно из журнала. Ожидаемые
ответы — настоящие инструменты, поэтому замер идёт по живому репозиторию, как живые
замеры в конце `tool_find_test.py`. Новый докстринг или строка синонимов обязан держать
строки зелёными; строка меняется только когда меняется сам ожидаемый инструмент —
никогда чтобы сделать верным неверный ответ.

С ленивым смысловым добором каждая строка несёт ещё и решение порога
(`tool_find_semantic_needed`, поле `weak_path`): где CLI позвал бы добор, а где бережёт
кодировщик. Оба порога — слабую ветку на эталоне `weak` и сильную на именах — тренирует
`tool_find_bench_test`.

Замер не привязан к `clacoto`: проекту достаточно назвать свои строки и свой поиск
(`ToolFindProject`, §6) — `tool_find_bench(flat=..., chains=..., find=FIND.search, ...)`,
и те же правила держат уже его выдачу. Ожидание шага — то, что находка носит в `name`:
имя функции общего слоя, а у своей находки местного индекса — имя файла модуля без `.py`.
"""
import argparse
import sys

from tool_.tool_find import (TOOL_FIND_WEAK, tool_find, tool_find_semantic_needed)
from tool_.tool_find_steps import TOOL_FIND_STEPS_PER_STEP, tool_find_steps

# Одиночные запросы: запрос и ожидаемый №1 — имя инструмента или кортеж допустимых имён
# (у намерения без единственного инструмента №1 верен любой из набора). `weak` — ответ
# допускается слабым: первой находке ниже порога уверенности `TOOL_FIND_WEAK`, конкретного
# инструмента нет.
BENCH_FLAT = (
    ('снять экран телефона', 'adb_capture'),
    # «залогиниться» уместно и проверкой входа, и чтением вкладки — №1 любой из них верен
    ('хочу залогиниться', ('browser_login_check', 'browser_tab_read')),
    ('сравнить два кадра', 'image_diff_zones'),
    ('снять скриншот телефона', 'adb_capture'),
    ('разницу между скриншотами', 'image_diff_zones'),
    # у разового запроса к базе нет единственного инструмента — №1 верен любой из набора
    ('разовый запрос к базе', ('mysql_remote', 'mysql_remote_sql', 'mysql_query_run', 'project_db_query')),
    ('обновить подмодуль Clacoto', 'project_submodule_bump'),
    ('закрыть зависшую вкладку браузера', 'browser_cdp_unstick'),
    ('запрос к базе mysql', 'mysql_remote_sql'),
    ('снимок страницы', 'browser_capture_shot'),
    ('ssh на прод', 'ssh_fleet_run'),
    ('включить экран устройства', 'adb_input_wake'),
    # held-out (holdout-1.md): промахи промера, закрытые формулировками докстрингов.
    ('сколько оперативки осталось', 'proc_mem_stat'),
    ('сколько ошибок за ночь', 'opensearch_logwatch'),
    ('какой репозиторий', 'circleci_api_slug'),
    ('проверить отчёт перед публикацией', 'pdf_report_check'),
    ('посмотреть выкладки', 'circleci_release_deploy_times'),
    ('завантажити сторінку http get', 'web_peek'),
)

# Цепочки: запрос и ожидаемый видимый выбор на каждый шаг; порядок шагов важен.
# Шаг верен, когда ожидаемый инструмент — pick шага ИЛИ стоит в его «ещё»: что агент
# видит (первый и ещё `TOOL_FIND_STEPS_PER_STEP`), то и считается; порядок внутри шага
# точности не добавляет — дорогая ошибка не «второй номер», а «не увидел вовсе».
BENCH_CHAINS = (
    ('отчёт простым языком, потом в PDF, потом отправить в WhatsApp',
     ('text_humanize', 'pdf_report_build', 'whatsapp_send')),
    ('разбудить экран телефона | включить экран устройства; снять скриншот | снимок экрана устройства',
     ('adb_input_wake', 'adb_capture')),
    ('подключиться к Chrome по CDP и прочитать страницу',
     ('browser_cdp_unstick', 'browser_read_page')),
)

TOOL_FIND_BENCH_TOP = 3     # сколько находок показать на одиночный запрос
TOOL_FIND_BENCH_WEAK = 'weak'   # эталон-метка: вместо инструмента допустим слабый ответ


def tool_find_bench(flat=None, chains=None, weak=None, *, find=None, find_steps=None,
                    top: int = TOOL_FIND_BENCH_TOP) -> list[dict]:
    """Прогнать все строки замера; строка на запрос: `query`, `expected`, `actual`, `ok`, `weak_path`.

    У одиночных строк `expected` — ожидаемый №1: имя, кортеж допустимых имён №1
    (у намерения без единственного инструмента) или `weak` — слабый ответ допустим,
    `actual` — топ-`top` имён; у цепочек `expected` — ожидаемый выбор по шагам, `actual`
    — пики шагов, а `ok` шага — видимость: ожидаемое имя равно пику шага или стоит среди
    видимых «ещё» шага (`TOOL_FIND_STEPS_PER_STEP` находок на шаг). Число шагов сверяется
    отдельно: пропавший шаг невидим и строку валит. Опись корня строится один раз за
    процесс (кэш `tool_find`), поэтому все строки после первой дешёвы.

    Аргументы — данные и поиск одного замера; пусто — строки и поиск `clacoto`:

        flat: строки одиночных запросов, (запрос, ожидаемое имя, кортеж допустимых имён №1
            или `weak`);
        chains: строки цепочек, (запрос, (ожидаемое имя на шаг по порядку));
        weak: предикат `hits -> bool` для строк со слабым эталоном — когда находки
            проекта не носят `coverage`, проект считает слабость сам;
        find: поиск одного запроса `query -> hits` — проекту достаточно `FIND.search`;
        find_steps: поиск цепочки `query -> {'steps': [...]}` (или None — шаг один);
            по умолчанию `tool_find_steps` поверх того же `find`.

    ⚠ Имя в эталоне — поле `name` находки: функция общего слоя называется своим
    именем, своя находка местного индекса — файлом модуля без `.py` (§6).
    """
    finder = find or tool_find
    stepper = find_steps or (lambda query: tool_find_steps(query, search=finder))
    is_weak = weak or _bench_weak_answer

    rows = [_bench_flat_row(query, want, finder, is_weak, top)
            for query, want in (BENCH_FLAT if flat is None else flat)]
    rows += [_bench_chain_row(query, wants, stepper)
             for query, wants in (BENCH_CHAINS if chains is None else chains)]
    return rows


def main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_find_bench [--top N]` — таблица замера и итог вида `19/19`.

    Код возврата 1, если хоть одна строка не верна: замер пригоден и как проверка перед
    коммитом правок докстрингов и синонимов; `--help` печатает справку.
    """
    ap = argparse.ArgumentParser(
        prog='tool_find_bench',
        description='Замер tool_find: одиночные запросы с ожидаемым №1 и цепочки с выбором шагов; '
                    'ожидания — настоящие инструменты живого репозитория.')
    ap.add_argument('--top', type=int, default=TOOL_FIND_BENCH_TOP,
                    help=f'сколько находок показывать на запрос (по умолчанию {TOOL_FIND_BENCH_TOP})')
    ns = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    rows = tool_find_bench(top=ns.top)
    for number, row in enumerate(rows, 1):
        mark = 'OK ' if row['ok'] else 'BAD'
        if isinstance(row['expected'], str):
            expected = row['expected']
        elif 'seen' in row:                     # цепочка: шаги по порядку
            expected = ' → '.join(row['expected'])
        else:                                   # одиночная с кортежем допустимых №1
            expected = ', '.join(row['expected'])
        print(f'{mark} {number:>2}. {row["query"]}')
        print(f'     эталон: {expected}')
        print(f'     факт:   {", ".join(row["actual"])}')
    good = sum(_bench_row_good(row) for row in rows)
    checks = sum(_bench_row_checks(row) for row in rows)
    print(f'ИТОГО {good}/{checks}')
    lazy = sum(bool(row.get('weak_path')) for row in rows)
    print(f'слабых путей (добор зван): {lazy} из {len(rows)} строк'
          + (' — ленивый порог на этих запросах тренирует только сильную ветку' if not lazy else ''))
    return 0 if good >= checks else 1


# ── детали реализации ──


def _bench_weak_answer(hits: list[dict]) -> bool:
    """Слабый ответ общего слоя: находок нет или первое покрытие ниже `TOOL_FIND_WEAK`."""
    return not hits or hits[0].get('coverage', 0.0) < TOOL_FIND_WEAK


def _bench_flat_row(query: str, want, finder, is_weak, top: int) -> dict:
    """Одна одиночная строка: №1 выдачи обязан совпасть с эталоном, либо ответ должен быть слабым.
    Эталон — имя, кортеж допустимых имён №1 или `weak`: у намерения без единственного
    инструмента №1 верен любой из набора. Поле `weak_path` — решение ленивого порога
    (`tool_find_semantic_needed`): позвал бы CLI на этом запросе смысловой добор или нет."""
    full = list(finder(query))
    hits = full[:top]
    names = [hit['name'] for hit in hits]
    if want == TOOL_FIND_BENCH_WEAK:
        ok = is_weak(hits)
    elif isinstance(want, str):
        ok = bool(names) and names[0] == want
    else:
        ok = bool(names) and names[0] in want
    return {'query': query, 'expected': want, 'actual': names, 'ok': ok,
            'weak_path': bool(tool_find_semantic_needed(full))}


def _bench_chain_row(query: str, wants: tuple[str, ...], stepper) -> dict:
    """Одна строка цепочки: шаг верен, когда эталон — пик шага или стоит в его видимых
    «ещё»; число шагов сверяется отдельно — пропавший шаг агент не увидит вовсе.
    `weak_path` — хоть на одном шаге добор позван бы был."""
    result = stepper(query)
    steps = [step for step in (result or {}).get('steps', []) if step['found']]
    picks = [step['found'][0]['name'] for step in steps]
    seen = [[hit['name'] for hit in step['found'][:TOOL_FIND_STEPS_PER_STEP]] for step in steps]
    ok = len(seen) == len(wants) and all(want in names for want, names in zip(wants, seen))
    return {'query': query, 'expected': list(wants), 'actual': picks, 'seen': seen, 'ok': ok,
            'weak_path': any(tool_find_semantic_needed(step['found']) for step in steps)}


def _bench_row_checks(row: dict) -> int:
    """Сколько проверок в строке: у одиночной одна (в том числе с кортежем допустимых №1),
    у цепочки — по шагу; строка цепочки узнаётся по полю `seen`."""
    expected = row['expected']
    return len(expected) if 'seen' in row else 1


def _bench_row_good(row: dict) -> int:
    """Сколько проверок строки пройдено: цепочка неверна целиком — шаг за шаг, по позициям,
    критерий шага тот же, что у `ok` (пик или видимое «ещё»)."""
    if row['ok']:
        return _bench_row_checks(row)
    if 'seen' not in row:   # провал одиночной строки — ноль проверок
        return 0
    return sum(want in names for want, names in zip(row['expected'], row['seen']))


if __name__ == '__main__':
    sys.exit(main())
