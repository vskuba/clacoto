"""
Хук `PostToolUse` на Bash: новые рецепты поиска — показать человеку в терминал.

Человек видит замысел агента не всегда: `cct find` и `tool_find_steps` запускаются в Bash,
а их выдача в терминал не попадает. Хук не угадывает по выводу — поиск сам пишет журнал
(`tool_/tool_find_journal.py`): каждый показанный поиск есть строка JSON в
`~/.cache/claude_recipe_show/recipes.jsonl`. Хук читает журнал своей сессии и показывает то,
чего ещё не показывал, двигая после показа курсор `~/.cache/claude_recipe_show/cursor-<сессия>`
(время последнего показанного рецепта). Нет нового — ни одной строки: хук стоит на каждом
Bash-вызове и молчит, когда показывать нечего.

Хук — показ, не застава:

* не блокирует и не меняет результат — код возврата всегда `0`, наружу одно `systemMessage`;
* не падает — любая своя ошибка кончается молчаливой нулевой строкой;
* быстрый — несколько строк журнала, без сети, моделей и импорта самого поиска.

Вид сообщения (до `RECIPE_SHOW_MAX_RECIPES` рецептов, у каждого до `MESSAGE_MAX_LINES` строк):

    Рецепт: «проверить выкладку на проде, потом посмотреть ошибки в логах»
    1. «проверить выкладку на проде» → logs_rollout ✓ (0.95)
    2. «посмотреть ошибки в логах» → logs_count ↺ ✓ → logs_errors ✓ (0.88)
    📒 найден сохранённый рецепт: … (сходство 0.42)

Плоский поиск — один запрос без шагов, одна строка:

    Поиск: «снять скриншот страницы» → browser_capture_shot ✓ (0.95)

Начало — с новой строки (после «PostToolUse:Bash says:»), без значка: эмодзи шрифт терминала
не рисует. Знаки: `→` оранжевая; окончательный инструмент шага — зелёным, как его `✓`;
`✓` зелёная — окончательный инструмент шага; реранкер сменил выбор — первый инструмент и его
`✓` жёлтые, затем `→` и его выбор с зелёной; `(0.95)` — оценка реранкера; реранкер не поверил
ни одному кандидату — после первого `✓` жёлтая, `→` и «нет подходящего инструмента» с лучшей
оценкой; `↺` — шаг переставлен по связи с соседними; у сохранённого рецепта показан только
верхний (заголовок и сходство), его шаги — в самом журнале рецептов. Вывод обрезан — что
разобралось, то и показано. Цвет гасит `CLAUDE_RECIPE_SHOW_COLOR=0`.

    echo '{"session_id":"abc","tool_name":"Bash"}' \\
        | python3 hooks/claude_hook/claude_hook_recipe_show.py
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути
clacoto_path.clacoto_path_demote(__file__)  # noqa: E402 — свой каталог ниже этажей: claude_hook.py не затеняет пакет

from claude_hook.claude_hook import claude_hook_input, claude_hook_wanted  # noqa: E402
from tool_.tool_find_journal import (TOOL_FIND_JOURNAL_DIR, TOOL_FIND_JOURNAL_KIND_CHAIN,  # noqa: E402
                                     TOOL_FIND_JOURNAL_KIND_FLAT, tool_find_journal_load)
from tool_.tool_usage import tool_usage_session_id  # noqa: E402

MESSAGE_MAX_LINES = 15          # человек читает это глазами, не лентой
RECIPE_SHOW_MAX_RECIPES = 8     # рецепт за раз — строк сообщения много не бывает: дальше счётчик

# Цвет показа: рецепт выделен синим среди серых строк хуков. `CLAUDE_RECIPE_SHOW_COLOR=0` —
# без ANSI (терминал, что печатает коды буквами); в `_text` цвет не попадает.
RECIPE_SHOW_COLOR_ENV = 'CLAUDE_RECIPE_SHOW_COLOR'
RECIPE_SHOW_BLUE = '\x1b[38;5;75m'
RECIPE_SHOW_RESET = '\x1b[0m'
RECIPE_SHOW_ORANGE = '\x1b[38;5;208m'                   # стрелка «→»
RECIPE_SHOW_YELLOW = '\x1b[38;5;220m'                   # галочка первого выбора, сменённого реранкером
RECIPE_SHOW_GREEN = '\x1b[38;5;41m'                     # галочка окончательного инструмента шага

# Метки знаков в тексте сообщения: `_paint` красит их, `_plain` — обычные символы.
_ARROW, _CHECK_FIRST, _CHECK_FINAL = '\ue001', '\ue002', '\ue003'
_TOOL_OPEN, _TOOL_CLOSE = '\ue004', '\ue005'           # имя инструмента — оранжевым
_TOOL_REJECTED = '\ue006'                               # имя, отвергнутое реранкером, — жёлтым
_TOOL_FINAL = '\ue007'                                  # окончательный инструмент шага — зелёным
_MARKS = {_ARROW: ('→', RECIPE_SHOW_ORANGE), _CHECK_FIRST: ('✓', RECIPE_SHOW_YELLOW),
          _CHECK_FINAL: ('✓', RECIPE_SHOW_GREEN)}
HEADER_MAX_CHARS = 110          # заголовок — одна строка терминала
LABEL_MAX_CHARS = 70            # текст шага в строке сообщения
RERANK_NONE_TEXT = 'нет подходящего инструмента'       # реранкер не поверил ни одному кандидату


def claude_hook_recipe_show_text(data: dict) -> str:
    """Сообщение о новых записях журнала этой сессии; пусто — показывать нечего.

    Args:
        data: разобранный ввод хука — `session_id` (пусто — сессия из окружения, тот же закон,
            что у журнала записей).

    Returns:
        str: сообщение с раскрашенными знаками, ведущей пустой строки нет; `''` — новых
        записей нет. Курсор не двигает: `_text` — чистый разбор, за показ отвечает
        `claude_hook_recipe_show_say`.
    """
    shown, total = _new_records(data)

    return _paint(_message_text(shown, total)) if shown else ''


def claude_hook_recipe_show_say(data: dict) -> int:
    """Напечатать `systemMessage` о новых записях и двигать курсор; возврат всегда `0`.

    Сбои молчаливы: и чтение журнала, и печать, и курсор — показ не имеет права держать ход.
    Курсор двигается по показанным рецептам: сверх показа остальное ждут следующий вызов.
    """
    try:
        session = _session_of(data)
        shown, total = _new_records(data)

        if shown:
            try:
                print(json.dumps({'systemMessage': '\n' + _paint(_message_text(shown, total))}))
            except Exception:                               # noqa: BLE001 — локаль хука не наша
                pass
            _cursor_advance(session, shown)                 # внутри молчит о любых сбоях
    except Exception:                                       # noqa: BLE001 — показ не держит ход
        pass

    return 0


# ── детали реализации: ниже публичных (code_rules.md, §3) ──

def _session_of(data) -> str:
    """Сессия показа: из ввода хука, иначе из окружения — тот же закон, что у журнала записей."""
    return str((data or {}).get('session_id') or tool_usage_session_id())


def _new_records(data) -> tuple:
    """Новые записи этой сессии: что показываем (не больше `RECIPE_SHOW_MAX_RECIPES`) и сколько их всего."""
    session = _session_of(data)
    records = tool_find_journal_load(session=session, since=_cursor_read(session))

    return records[:RECIPE_SHOW_MAX_RECIPES], len(records)


def _cursor_read(session: str) -> float:
    """Время последнего показанного рецепта этой сессии; 0.0 — ещё ничего не показывали."""
    try:
        return float(_cursor_path(session).read_text(encoding='utf-8').strip() or 0)
    except (OSError, ValueError):
        return 0.0


def _cursor_advance(session: str, shown: list) -> None:
    """Курсор на время последнего показанного рецепта: следующий вызов показывает только более новое."""
    latest = max(float(record.get('t') or 0) for record in shown)

    try:
        path = _cursor_path(session)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{latest!r}\n', encoding='utf-8')
    except OSError:
        pass


def claude_hook_recipe_show_step_parts(step: dict) -> list:
    """
    Знаки выбора шага как структура «вид → текст»: стрелка, имя инструмента, галочки,
    оценка и «нет подходящего инструмента». Один источник правды о цепочке: хук красит
    её в ANSI (`_step_marks`), HTML-отчёт — в CSS-классы, чтобы расцветка не разъехалась.

    Args:
        step: шаг журнала показов (`lexical`, `reranker`, `reranker_none`, `reranker_score`,
            `affinity_moved`).

    Returns:
        list: пары `(вид, текст)`; виды: `arrow`, `tool_rejected`, `tool_final`,
        `check_first`, `check_final`, `plain` (пробелы, оценка, «↺», отказ).

    ⚠ Порядок и пробелы частей повторяют строку хука байт в байт после покраски:
    менять вид — только здесь, иначе терминал и отчёт покажут разное.
    """
    lexical = str(step.get('lexical') or '')
    chosen = str(step.get('reranker') or '')
    score = _score_of(step, 'reranker_score')
    tail = f' ({score:.2f})' if score is not None else ''
    if not lexical and not chosen:
        return [('plain', '— не нашлось')]
    changed = bool(lexical) and bool(chosen) and chosen != lexical
    parts = [('arrow', '→'), ('plain', ' '),
             ('tool_rejected' if changed else 'tool_final', lexical)]
    if step.get('affinity_moved'):
        parts.append(('plain', ' ↺'))
    if step.get('reranker_none'):
        return parts + [('plain', ' '), ('check_first', '✓'), ('plain', ' '),
                        ('arrow', '→'), ('plain', ' ' + RERANK_NONE_TEXT + tail)]
    if changed:
        parts += [('plain', ' '), ('check_first', '✓'), ('plain', ' '),
                  ('arrow', '→'), ('plain', ' '), ('tool_final', chosen)]
    return parts + [('plain', ' '), ('check_final', '✓'), ('plain', tail)]


def _cursor_path(session: str):
    """Файл курсора этой сессии: имя очищено под файловую систему, каталог — как у журнала."""
    name = re.sub(r'[^A-Za-z0-9_.-]', '_', session or '') or 'console'

    return TOOL_FIND_JOURNAL_DIR / f'cursor-{name}'


def _message_text(shown: list, total: int) -> str:
    """Сообщение: блоки рецептов через пустую строку, сверх показа — счётчик «… ещё N»."""
    blocks = [_recipe_lines(record) for record in shown]

    if total > len(shown):
        blocks.append([f'… ещё {total - len(shown)}'])

    return '\n\n'.join('\n'.join(_cut(block)) for block in blocks if block)


def _recipe_lines(record: dict) -> list:
    """Строки одного рецепта: заголовок и шаг на каждый; плоский поиск — одна строка целиком."""
    steps = record.get('steps') or []
    query = _short(record.get('query') or '', HEADER_MAX_CHARS)

    if str(record.get('kind') or TOOL_FIND_JOURNAL_KIND_CHAIN) == TOOL_FIND_JOURNAL_KIND_FLAT:
        return [f'Поиск: «{query}» {_step_marks(steps[0] if steps else {})}']

    lines = [f'Рецепт: «{query}»', *_step_lines(steps)]
    saved = _saved_line(record)

    return lines + ([saved] if saved else [])


def _step_lines(steps: list) -> list:
    """Строка на шаг: номер, текст шага и знаки выбора; шагов нет — строк нет."""
    lines = []

    for n, step in enumerate(steps, 1):
        label = _short(step.get('text') or '', LABEL_MAX_CHARS)
        lines.append(f'{n}. «{label}» {_step_marks(step)}')

    return lines


def _step_marks(step: dict) -> str:
    """Знаки выбора шага: что нашлась лексика, что выбрал реранкер и с какой оценкой.

    Лексический выбор — первый, окончательный инструмент зелёным, если реранкер его не сменил;
    сменил — первый и его `✓` жёлтые, затем `→` и выбор реранкера с зелёной `✓`. Реранкер не
    поверил ни одному кандидату — после первого `✓` жёлтая, `→` и «нет подходящего инструмента»
    с лучшей оценкой. `↺` — шаг переставлен по связи с соседними. Ни выбора, ни оценки —
    «— не нашлось».
    """
    out = []
    for kind, text in claude_hook_recipe_show_step_parts(step):
        if kind == 'arrow':
            out.append(_ARROW)
        elif kind == 'check_first':
            out.append(_CHECK_FIRST)
        elif kind == 'check_final':
            out.append(_CHECK_FINAL)
        elif kind == 'tool_rejected':
            out.append(_tool(text, rejected=True))
        elif kind == 'tool_final':
            out.append(_tool(text, final=True))
        else:
            out.append(text)
    return ''.join(out)


def _saved_line(record: dict) -> str:
    """Строка найденного сохранённого рецепта: заголовок и сходство; рецепта нет — строки нет."""
    saved = record.get('saved_recipe') or {}
    title = _short(saved.get('title') or '', HEADER_MAX_CHARS)

    if not title:
        return ''

    score = _score_of(saved, 'similarity')

    return (f'📒 найден сохранённый рецепт: {title}'
            + (f' (сходство {score:.2f})' if score is not None else ''))


def _score_of(record: dict, field: str):
    """Оценка из поля записи как число (`reranker_score` шага, `similarity` рецепта); нет — None."""
    try:
        return float((record or {}).get(field))
    except (TypeError, ValueError):
        return None


def _cut(lines: list) -> list:
    """Обрезка до `MESSAGE_MAX_LINES` строк: последнее место — «…», хвост уже никто не читает."""
    if len(lines) <= MESSAGE_MAX_LINES:
        return lines

    return lines[:MESSAGE_MAX_LINES - 1] + ['…']


def _paint(message: str) -> str:
    """Каждую строку — синим (ANSI сбрасывается в конце строки, чтобы цвет не тёк дальше)."""
    if os.environ.get(RECIPE_SHOW_COLOR_ENV, '1') == '0':
        return _plain(message)
    for mark, (sign, color) in _MARKS.items():
        message = message.replace(mark, f'{color}{sign}{RECIPE_SHOW_BLUE}')
    message = (message.replace(_TOOL_REJECTED, RECIPE_SHOW_YELLOW).replace(_TOOL_FINAL, RECIPE_SHOW_GREEN)
               .replace(_TOOL_OPEN, RECIPE_SHOW_ORANGE).replace(_TOOL_CLOSE, RECIPE_SHOW_BLUE))
    return '\n'.join(f'{RECIPE_SHOW_BLUE}{line}{RECIPE_SHOW_RESET}' for line in message.split('\n'))


def _plain(message: str) -> str:
    """Метки знаков — обычными символами, без цвета."""
    for mark, (sign, _color) in _MARKS.items():
        message = message.replace(mark, sign)
    for mark in (_TOOL_REJECTED, _TOOL_FINAL, _TOOL_OPEN, _TOOL_CLOSE):
        message = message.replace(mark, '')
    return message


def _tool(name: str, rejected: bool = False, final: bool = False) -> str:
    """Имя инструмента в метках цвета: окончательное — зелёным, отвергнутое реранкером — жёлтым,
    прочее — оранжевым; `_plain` — как есть."""
    mark = _TOOL_REJECTED if rejected else _TOOL_FINAL if final else _TOOL_OPEN
    return f'{mark}{name}{_TOOL_CLOSE}'


def _short(text, limit) -> str:
    """В одну строку и в меру длины: переносы — пробел, хвост — многоточие."""
    text = ' '.join(str(text).split())

    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


if __name__ == '__main__':
    try:
        _data = claude_hook_input()
        if claude_hook_wanted(_data, ('Bash', 'bash')):
            sys.exit(claude_hook_recipe_show_say(_data))
    except Exception:                                       # noqa: BLE001 — хук-показ не роняет ход
        pass

    sys.exit(0)