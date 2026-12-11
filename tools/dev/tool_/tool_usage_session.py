"""
Сколько инструментов запустила сессия Claude Code и сколько рецептов ей показали — счёт журнала `tool_usage` по её номеру.

Номер сессии пишет сам `tool_usage_log`: консоль агента кладёт его в окружение команд
(Claude Code — `CLAUDE_CODE_SESSION_ID`, DeepSeek Harness — `DSH_SESSION_ID`), и сверок из сессии
уносит его в журнал без участия вызывающего. Записи без номера (до этой правки, запуск руками из
терминала) не считаются ничьими.

Служебные модули самого поиска и диагностики (`TOOL_USAGE_SERVICE_PREFIXES`) запусками не
считаются: диагностика и поиск — не работа инструментами, а находка уже учтена в `finds`.
Правка чистит и старые записи журнала — считается хвост, а не снимок на момент правки.

    python3 -m tool_.tool_usage_session <sessionId>    # сводка сессии и общая за 7 дней
"""
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

from tool_.tool_usage import TOOL_USAGE_FILE, TOOL_USAGE_SERVICE_PREFIXES

# Сколько байт хвоста журнала читать: таблица сессий зовёт счёт раз в ~2 с, журнал растёт
# без конца — старые записи живым сессиям не принадлежат.
TOOL_USAGE_SESSION_TAIL = 4 * 1024 * 1024
# За сколько дней общая статистика всех сессий (`tool_usage_session_overall`).
TOOL_USAGE_SESSION_DAYS = 7


def tool_usage_session_counts(path: str = '') -> dict:
    """
    Инструменты по сессиям Claude Code: сколько запусков и поисков сделала каждая и чего именно.

    Запуски пишут точка входа проекта (`.clacoto/bin/cct`, с кодом возврата) и хук Bash
    (`tool_usage_bash`: `python -m`, импорты в скриптах, консольные скрипты — без кода
    возврата); поиски — `ToolFindProject.search` и `tool_find`. Ошибка чтения — пустой
    словарь, не исключение: счёт — подсказка.

    Returns:
        `{sessionId: {'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {'pkg.mod': N},
        'projects': {'<имя-проекта>': {'pkg.mod': N}, …, 'clacoto': {…}}}}` — в `projects` общий
        слой последним; `recipes` — сколько рецептов показали сессии (записи `kind='recipe'`,
        по одной на рецепт в ответе поиска; в `runs`/`finds` они не входят).
    """
    out = {}
    for event in _tool_usage_session_tail(path):
        if event.get('session'):
            _tool_usage_session_add(out.setdefault(event['session'], _tool_usage_session_blank()), event)
    return {session: _tool_usage_session_sorted(item) for session, item in out.items()}


def tool_usage_session_overall(path: str = '', days: int = TOOL_USAGE_SESSION_DAYS) -> dict:
    """
    Общая статистика инструментов за последние дни — все запуски и поиски, с сессией и без.

    Тот же хвост журнала, что у `tool_usage_session_counts`: записи старше хвоста не считаются,
    даже если попадают в `days`. Ошибка чтения — нули, не исключение.

    Returns:
        `{'runs': N, 'finds': N, 'failed': N, 'recipes': N, 'tools': {'pkg.mod': N}, 'days': days}`.
    """
    since = time.time() - days * 86400
    item = _tool_usage_session_blank()
    for event in _tool_usage_session_tail(path):
        if float(event.get('t') or 0) >= since:
            _tool_usage_session_add(item, event)
    return dict(_tool_usage_session_sorted(item), days=days)


def _tool_usage_session_tail(path: str) -> list:
    # События хвоста журнала словарями; битые строки и обрывок в начале хвоста — мимо.
    target = Path(path or os.environ.get('TOOL_USAGE_FILE') or TOOL_USAGE_FILE)
    try:
        with open(target, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - TOOL_USAGE_SESSION_TAIL))
            raw = handle.read()
    except OSError:
        return []
    lines = raw.decode('utf-8', errors='replace').splitlines()
    if size > TOOL_USAGE_SESSION_TAIL and lines:
        lines = lines[1:]  # первая строка хвоста — обрывок
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _tool_usage_session_blank() -> dict:
    return {'runs': 0, 'finds': 0, 'failed': 0, 'recipes': 0, 'tools': Counter(), 'projects': {}}


def _tool_usage_session_add(item: dict, event: dict) -> None:
    if event.get('kind') == 'run':
        name = str(event.get('name') or '?')
        # Служебный модуль самого поиска и диагностики — не запуск: поиск уже учтён в `finds`.
        if name.startswith(TOOL_USAGE_SERVICE_PREFIXES):
            return
        item['runs'] += 1
        item['failed'] += 1 if event.get('rc') else 0
        item['tools'][name] += 1
        # Проект запуска: имя проекта (`.clacoto/bin/cct`) или `clacoto` (хук Bash) —
        # подсказка рисует инструменты проекта сверху, универсальные ниже.
        item['projects'].setdefault(str(event.get('project') or '?'), Counter())[name] += 1
    elif event.get('kind') == 'find':
        item['finds'] += 1
    elif event.get('kind') == 'recipe':
        # Рецепт, показанный сессии в ответе поиска: по записи на рецепт (показали два — +2).
        # В `runs`/`finds`/`tools` не входит: колонка «⚒» считает запуски, её счёт не плывёт.
        item['recipes'] += 1


def _tool_usage_session_sorted(item: dict) -> dict:
    # Инструменты — от самого частого: подсказка показывает верх. Проекты: общий слой
    # (`clacoto`) последним, остальные — по числу запусков.
    projects = sorted(item['projects'].items(),
                      key=lambda pair: (pair[0] in ('clacoto', 'py_modules'),
                                        -sum(pair[1].values())))
    return dict(item, tools=dict(item['tools'].most_common()),
                projects={name: dict(tools.most_common()) for name, tools in projects})


if __name__ == '__main__':
    counts = tool_usage_session_counts()
    wanted = sys.argv[1:] or list(counts)
    print(json.dumps({'overall': tool_usage_session_overall(),
                      **{sid: counts.get(sid, {}) for sid in wanted}}, ensure_ascii=False, indent=1))
