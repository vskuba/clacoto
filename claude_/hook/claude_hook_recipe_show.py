"""
Хук `PostToolUse` на Bash: собранный рецепт поиска инструментов — показать человеку в терминал.

Человек видит замысел агента не всегда: `bin/cai find` и `tool_find_steps` запускаются в Bash,
а его stdout в терминал не попадает. Хук подхватывает вывод сам и, если в нём цепочка
(«Цепочка из N шагов») или блок сохранённых рецептов («рецепты (…)»), печатает короткий
пересказ через `systemMessage` — этот поле харнес показывает человеку. Так видно, что рецепт
собрался, чем оказался по факту и где реранкер спорит с лексикой.

Хук — показ, не застава:

* не блокирует и не меняет результат — код возврата всегда `0`, наружу одно `systemMessage`;
* не падает — любая своя ошибка кончается молчаливой нулевой строкой;
* быстрый — разбор текста регулярками, без сети, моделей и импорта самого поиска.

Смотрит на вывод, а не на команду: цепочка печатается и из `bin/cai find`, и из
`python -m tool_.tool_find_steps`, и из любого иного вызова — важна выдача.

Вид сообщения (до ~15 строк, списки «ещё:» и «по смыслу:» в него не входят):

    Рецепт: «проверить выкладку на проде, потом посмотреть ошибки в логах и написать комментарий в Jira»
    1. «проверить выкладку на проде» → logs_rollout ✓ (1.00)
    2. «посмотреть ошибки в логах» → logs_count ↺ ✓ → logs_errors ✓ (1.00)
    3. «написать комментарий в Jira» → jira_api_comment ✓ (1.00)
    📒 найден сохранённый рецепт: … (сходство 0.42)

Начало — с новой строки (после «PostToolUse:Bash says:»), без значка: эмодзи шрифт терминала не рисует. Знаки: `→` оранжевая; окончательный инструмент шага — зелёным, как его `✓`; инструменты сохранённого рецепта — оранжевым; `✓` зелёная — окончательный инструмент шага; реранкер сменил выбор — первый инструмент и его `✓` жёлтые, затем `→` и его выбор с зелёной; `(0.95)` — оценка реранкера; реранкер не поверил ни одному кандидату — после первого `✓` жёлтая, `→` и «нет подходящего инструмента» с лучшей оценкой; `↺` — шаг переставлен
по связи с соседними. Вывод обрезан — что разобралось, то и показано.

Показ одноразовый, а анализ нет: каждый показанный рецепт дописывается строкой JSON в
журнал `~/.cache/claude_recipe_show/recipes.jsonl` — для ретроспективы точности поиска,
когда контекст сессии давно сжат. Поля: `t` (unix-время), `session`, `cwd`, `command`
(команда Bash, до 300 знаков), `query`, `steps` (`text`, `lexical` — лексический выбор,
`reranker` и `reranker_score` — или `null`, `affinity_moved`) и `saved_recipe`
(`title` + `similarity`, или `null`). `TOOL_USAGE_OFF=1` — журнал не пишется; сбой записи
молчалив. Читать: `claude_hook_recipe_show_load(path=None, session='')`.

    echo '{"tool_name":"Bash","tool_input":{"command":"bin/cai find \\"…\\""},'
         '"tool_response":{"stdout":"Цепочка из 2 шагов:…"}}' \\
        | python3 claude_/hook/claude_hook_recipe_show.py
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from claude_.hook.claude_hook import claude_hook_input, claude_hook_wanted  # noqa: E402

MESSAGE_MAX_LINES = 15          # человек читает это глазами, не лентой

# Цвет показа: рецепт выделен синим среди серых строк хуков. `CLAUDE_RECIPE_SHOW_COLOR=0` —
# без ANSI (терминал, что печатает коды буквами); в журнал и в `_text` цвет не попадает.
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
TAIL_MAX_BYTES = 200_000        # вывод инструмента может быть огромным — разбор только его начала
COMMAND_MAX_CHARS = 300         # команда в журнале: длиннее — только хвост, смысл в начале

# Журнал показанных рецептов — одна строка JSON на показ, для ретроспективы точности.
JOURNAL_PATH = os.path.expanduser('~/.cache/claude_recipe_show/recipes.jsonl')

# Заголовки-приметы: цепочка `tool_find_steps`/`cai find` и блок сохранённых рецептов.
_CHAIN_HEADER = re.compile(r'^[ \t]*Цепочка из \d+ шаг', re.MULTILINE)
_RECIPE_HEADER = re.compile(r'^рецепты \((?:реранкер|без реранкера)\):', re.MULTILINE)

# Шаг цепочки: `  1. «текст» → tool  [CLI]  (вес …)  ↺ по связи…` или `  N. «текст» — не нашлось`.
_STEP_LINE = re.compile(r'^\s+(\d+)\.\s+«(.+?)»\s*(?:→\s*(\S+)|—\s*не нашлось)(.*)$')

# Строка реранкера под шагом: `  лучшее (реранкер): where:name  (оценка 0.93)[  = совпадает…]`.
_RERANK_LINE = re.compile(r'^\s*лучшее \(реранкер\):\s*(\S+)\s*\(оценка\s+([\d.,]+)\)(.*)$')
# Реранкер отработал, но ни одному кандидату не поверил: `… нет подходящего инструмента  (лучшая оценка 0.05)`.
_RERANK_NONE = re.compile(r'^\s*лучшее \(реранкер\):\s*нет подходящего инструмента\s*\(лучшая оценка\s+([\d.,]+)\)')
RERANK_NONE_TEXT = 'нет подходящего инструмента'

# Рецепт: `  ℞ id  (оценка 0.42) — задача` / `  ℞ id  (lex + sem) — задача`; шаг — `  1. текст → fn`.
_RECIPE_ENTRY = re.compile(r'^\s*℞\s+(\S+)(?:\s+\((.*?)\))?(?:\s+—\s+(.*))?$')
_RECIPE_STEP = re.compile(r'^\s+(\d+)\.\s+(.+?)\s+→\s+(\S+)(.*)$')

# Запрос — в кавычках команды: `bin/cai find "…"` / `python -m tool_.tool_find_steps "…"`.
_COMMAND_QUERY_ANY = re.compile(r'"([^"\n]{4,}?)"')
# Сначала — аргумент самого поиска: в составной команде первой может стоять чужая строка в кавычках
# (`python -c "…"; bin/cai find "…"`), и запросом в заголовок уходил код (2026-12-07).
_COMMAND_QUERY = re.compile(r'(?:\bfind|tool_find(?:_steps)?)\s+(?:--?\w+\s+)*"([^"\n]{4,}?)"')


def claude_hook_recipe_show_text(data: dict) -> str:
    """Пересказ рецепта из вывода Bash; пусто — показывать нечего (цепочки и рецептов нет).

    Args:
        data: разобранный ввод хука — `tool_input.command`, `tool_response`.

    Разбор постатейный: обрезанный посредине вывод даёт сообщение из разобранных шагов,
    а не молчание. Форма `tool_response` зависит от харнеса: Claude Code присылает словарь
    `{'stdout', 'stderr'}`, мост DSH — сплюснутый текст; обе читаются.
    """
    parsed = _parse(data)

    return _plain('\n'.join(_message(data, *parsed))) if parsed else ''


def claude_hook_recipe_show_say(data: dict) -> int:
    """Напечатать `systemMessage`, есть чему, и вписать показ в журнал; возврат всегда `0`.

    Сбои молчаливы: и разбор, и печать, и журнал — показ не имеет права держать ход.
    """
    try:
        parsed = _parse(data)
    except Exception:                                       # noqa: BLE001 — показ не держит ход
        return 0

    if parsed:
        try:
            print(json.dumps({'systemMessage': '\n' + _paint('\n'.join(_message(data, *parsed)))}))
        except Exception:                                   # noqa: BLE001 — локаль хука не наша
            pass
        _journal_record(data, *parsed)                      # внутри молчит о любых сбоях

    return 0


def claude_hook_recipe_show_load(path=None, session='') -> list:
    """Показанные рецепты из журнала (строки JSON); битые строки мимо, `session` — фильтр."""
    try:
        with open(str(path or JOURNAL_PATH), encoding='utf-8') as source:
            rows = source.read().splitlines()
    except OSError:
        return []

    records = []

    for row in rows:
        try:
            record = json.loads(row)
        except ValueError:
            continue
        if isinstance(record, dict) and (not session or record.get('session') == session):
            records.append(record)

    return records


# ── детали реализации: ниже публичных (code_rules.md, §3) ──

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
    прочее (шаги сохранённого рецепта) — оранжевым; `_plain` — как есть."""
    mark = _TOOL_REJECTED if rejected else _TOOL_FINAL if final else _TOOL_OPEN
    return f'{mark}{name}{_TOOL_CLOSE}'


def _parse(data) -> tuple:
    """Разбор вывода Bash → `(steps, recipes)`; нет ни цепочки, ни рецептов — None."""
    text = _output_text(data)

    if 'Цепочка из ' not in text and 'рецепты (' not in text:    # дешёвый фильтр: 99% вызовов
        return None

    chain_at = _CHAIN_HEADER.search(text)
    head_zone = text[:chain_at.start()] if chain_at else text
    recipes = _parse_recipes(head_zone) if 'рецепты (' in head_zone else []
    steps = _parse_chain(text[chain_at.start():]) if chain_at else []

    return (steps, recipes) if chain_at or recipes else None

def _output_text(data) -> str:
    """Вывод инструмента из ввода хука: словарь `{stdout, stderr}` или сплюснутый текст."""
    resp = (data or {}).get('tool_response')

    if isinstance(resp, str):
        return resp[:TAIL_MAX_BYTES]

    if isinstance(resp, dict):
        parts = [resp.get(key) for key in ('stdout', 'stderr', 'combined', 'output', 'text')]

        return '\n'.join(p for p in parts if isinstance(p, str) and p)[:TAIL_MAX_BYTES]

    return ''


def _parse_chain(text: str) -> list:
    """Шаги цепочки и их строки реранкера: строка реранкера принадлежит последнему шагу."""
    steps = []

    for line in text.splitlines():
        step = _STEP_LINE.match(line)
        if step:
            steps.append({'n': step.group(1), 'label': step.group(2).strip(),
                          'tool': step.group(3) or '', 'gone': step.group(3) is None,
                          'moved': '↺' in step.group(4), 'rerank': None})
            continue

        none = _RERANK_NONE.match(line)
        if none and steps and steps[-1]['rerank'] is None:
            steps[-1]['rerank'] = {'head': '', 'score': none.group(1).replace(',', '.'),
                                   'same': False, 'none': True}
            continue

        rr = _RERANK_LINE.match(line)
        if rr and steps and steps[-1]['rerank'] is None:
            steps[-1]['rerank'] = {'head': rr.group(1), 'score': rr.group(2).replace(',', '.'),
                                   'same': 'совпадает' in rr.group(3)}

    return steps


def _parse_recipes(zone: str) -> list:
    """Блок сохранённых рецептов до цепочки: заголовок `рецепты (…)`, entries `℞ …`, шаги под ними."""
    if not _RECIPE_HEADER.search(zone):
        return []

    recipes = []

    for line in zone.splitlines():
        entry = _RECIPE_ENTRY.match(line)
        if entry:
            score = str(entry.group(2) or '')
            recipes.append({'id': entry.group(1),
                            'score': score[len('оценка '):] if score.startswith('оценка ') else '',
                            'task': (entry.group(3) or '').strip(), 'steps': []})
            continue

        step = _RECIPE_STEP.match(line)
        if step and recipes:
            recipes[-1]['steps'].append({'n': step.group(1), 'text': step.group(2).strip(),
                                         'fn': step.group(3), 'dead': 'устарел' in step.group(4)})

    return recipes


def _message(data, steps, recipes) -> list:
    """Строки сообщения: заголовок, шаги цепочки, затем сохранённые рецепты; не больше 15."""
    lines = [f'Рецепт: «{_short(_headline(data, steps, recipes), HEADER_MAX_CHARS)}»']

    for step in steps:
        if step['gone']:
            lines.append(f"{step['n']}. «{_short(step['label'], LABEL_MAX_CHARS)}» — не нашлось")
            continue

        rerank = step['rerank']
        changed = bool(rerank) and (rerank.get('none') or not (
            rerank['same'] or rerank['head'].rsplit(':', 1)[-1] == step['tool']))
        line = (f"{step['n']}. «{_short(step['label'], LABEL_MAX_CHARS)}» {_ARROW} "
                f"{_tool(step['tool'], rejected=changed, final=not changed)}")
        if step['moved']:
            line += ' ↺'
        if rerank and rerank.get('none'):
            # Реранкер не поверил ни одному кандидату: первый выбор жёлтым, окончательного нет.
            lines.append(line + f" {_CHECK_FIRST} {_ARROW} {RERANK_NONE_TEXT} ({rerank['score']})")
            continue
        name = rerank['head'].rsplit(':', 1)[-1] if rerank else step['tool']
        if rerank and not (rerank['same'] or name == step['tool']):
            line += f" {_CHECK_FIRST} {_ARROW} {_tool(name, final=True)}"   # реранкер сменил: первый выбор жёлтым
        line += f" {_CHECK_FINAL}"
        if rerank:
            line += f" ({rerank['score']})"
        lines.append(line)

    for recipe in recipes:
        head = f"📒 найден сохранённый рецепт: {_short(recipe['task'] or recipe['id'], HEADER_MAX_CHARS)}"
        if recipe['score']:
            head += f" (сходство {recipe['score']})"
        lines.append(head)

        for step in recipe['steps']:
            lines.append(f"  {step['n']}. {_short(step['text'], LABEL_MAX_CHARS)} {_ARROW} {_tool(step['fn'])}"
                         + (' ⚠ устарел' if step['dead'] else ''))

    if len(lines) > MESSAGE_MAX_LINES:
        lines = lines[:MESSAGE_MAX_LINES - 1] + ['…']

    return lines


def _headline(data, steps, recipes) -> str:
    """Что под заголовком: запрос из команды, нет его — тексты шагов, нет их — задача рецепта."""
    command = str(((data or {}).get('tool_input') or {}).get('command') or '')
    query = _COMMAND_QUERY.search(command) or _COMMAND_QUERY_ANY.search(command)

    if query:
        return query.group(1).strip()

    if steps:
        return ' | '.join(step['label'] for step in steps)

    return ' | '.join(recipe['task'] or recipe['id'] for recipe in recipes)


def _short(text, limit) -> str:
    """В одну строку и в меру длины: переносы — пробел, хвост — многоточие."""
    text = ' '.join(str(text).split())

    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def _journal_record(data, steps, recipes) -> None:
    """Строка журнала показанного рецепта; `TOOL_USAGE_OFF=1` — не пишем, сбои — молчим."""
    if os.environ.get('TOOL_USAGE_OFF') == '1':
        return

    try:
        command = str(((data or {}).get('tool_input') or {}).get('command') or '')
        saved = _journal_saved(recipes)
        record = {
            't': round(time.time(), 3),
            'session': str((data or {}).get('session_id') or ''),
            'cwd': str((data or {}).get('cwd') or ''),
            'command': command[:COMMAND_MAX_CHARS],
            'query': _headline(data, steps, recipes),
            'steps': [_journal_step(step) for step in steps],
            'saved_recipe': saved,
        }
        os.makedirs(os.path.dirname(JOURNAL_PATH), exist_ok=True)
        with open(JOURNAL_PATH, 'a', encoding='utf-8') as sink:
            sink.write(json.dumps(record, ensure_ascii=False) + '\n')
    except Exception:                                       # noqa: BLE001 — журнал не держит ход
        pass


def _journal_step(step) -> dict:
    """Шаг в журнал: лексический выбор, реранкер (имя и оценка или null), сдвиг по связи."""
    reranker, score = None, None

    if step['rerank']:
        reranker = step['rerank']['head'].rsplit(':', 1)[-1] or None
        try:
            score = float(step['rerank']['score'])
        except ValueError:
            pass

    return {'text': step['label'], 'lexical': step['tool'] or None, 'reranker': reranker,
            'reranker_score': score, 'reranker_none': bool((step['rerank'] or {}).get('none')),
            'affinity_moved': step['moved']}


def _journal_saved(recipes) -> dict:
    """Верхний сохранённый рецепт в журнал: заголовок и сходство (RRF — без оценки), или None."""
    if not recipes:
        return None

    top, similarity = recipes[0], None

    try:
        similarity = float(top['score'])
    except ValueError:
        pass

    return {'title': top['task'] or top['id'], 'similarity': similarity}


if __name__ == '__main__':
    try:
        _data = claude_hook_input()
        if claude_hook_wanted(_data, ('Bash', 'bash')):
            sys.exit(claude_hook_recipe_show_say(_data))
    except Exception:                                       # noqa: BLE001 — хук-показ не роняет ход
        pass

    sys.exit(0)
