"""
Застава «отдай разведку субагенту», которая встаёт на пути: серия чтений — и вызов отменён.

Работает хуком Claude Code на `PreToolUse` (`Read|Grep|Glob|Bash`), общим для всех
проектов. **Только в режиме HIGH** (`dsh_/dsh_mode.py`): там человек уже сказал «максимум
работы субагентам DeepSeek», и напоминание, которое можно прочитать мимо, — не инструмент.
На пятое чтение подряд без `dsh-board` застава **отменяет вызов** и отдаёт готовую команду;
в FREE молчит (там работает мягкое напоминание `claude_hook_dsh_nudge`), в OFF — тем более.

## ⚠⚠ Отменяет один раз на серию, а не держит

    1…4-е чтение    → пропуск
    5-е чтение      → отмена + готовая команда
    6-е чтение      → пропуск            ← повтор того же вызова проходит
    … следующие 5   → до новой отмены

Застава, отменяющая каждое чтение, — это застава, которую снимут в тот же день: чтение
нужно, чтобы работать. Её задача — не запретить чтение, а не дать разведке **незаметно
стать работой**. Классификация чтений и подсчёт серии — у `claude_hook_dsh_nudge`:
правило живёт в одном месте, иначе застава и напоминание начнут спорить.

## 🔍 Нить разведки счёт не двигает

**Нить** — одна метка, которая повторилась: `uuid` (8-4-4-4-12), 32-hex trace/sig id или
ключ задачи (`ABC-123`), — и она была в команде предыдущего чтения или в его выводе, и
снова стоит в команде текущего. Чтение, продолжающее нить, **счёта отмены не двигает**:
двигают только чтения, у которых нити нет. Нить рвётся, когда в команде не оказывается
ни одной метки предыдущего чтения, — с этого чтения счёт снова обычный; первое чтение
серии нитью не считается, продолжать нечего.

    grep "traceId=3f2a8c1d-…" logs → mysql_query … where merchant_uuid = … → git show <файл из ошибки>

Зачем (живая отладка 2026-12-09): агент шёл **одной** тропой — нашёл traceId в логах,
потом тем же merchant uuid поднял строку в базе, потом открыл файл, названный в ошибке.
Это не разведка, которую можно отдать на раскрой, а одна нить, которую уже держит агент:
субагент не помнит, что уже нашлось, и начнёт с того же места. Отдать такую нить дороже,
чем доработать её самому, — застава на ней молчит.

⚠ Метка ищется в **деле**, а не в тексте реплики: `Сам:` живёт в тексте, нить — в командах
и выводах. И служебные поля записи (`uuid` строки транскрипта) в метки не берут: это UUID
самого харнеса, и на нём каждая пара чтений подряд «продолжала бы нить» — застава молчала
бы всегда.

## Как пройти, не отдавая

Обоснование, а не обход: строка, начинающаяся с `Сам:`, в ответе агента после последнего
`dsh-board` переносит начало серии на это место — счётчик начинается с нуля, отмены нет,
пока с тех пор снова не набралось `CLAUDE_GATE_DSH_DELEGATE_READS` чтений. «Сам:» ищется на
начале любой строки текста, в том числе после markdown-обёртки (`**Сам:**`, `- Сам:`):
модель оформляет ответ как хочет. Строка читается из **текста реплики**, а не из аргументов
инструментов: иначе `Сам:` нашлось бы в тексте записываемого файла или в доводе `grep`.

## Чего застава не делает

- **не отменяет в FREE и в OFF** — режим решает человек, застава ему не перечит; в HIGH,
  наоборот, не ограничивается напоминанием;
- **не считает чтением `dsh-board`** — это делегирование, оно серию и обнуляет;
- **не смотрит на содержимое правок, ссылок и поиска** — судит только по имени инструмента
  и команде Bash;
- **не заводит память о «прощённом»**: отмена стоит в серии на своём месте, а не на сутки
  выключает сессию.

⚠ Память — **позиция в серии**, а не бюджет придирок, поэтому она не в `claude_gate`
(та память протухает сутки, а протухшая позиция отменила бы вызов заново на том же месте):
`~/.claude/state/dsh-delegate.json` по `session_id`, как у напоминания. Сменилась серия
(новый ход, `dsh-board` или `Сам:`) — позиция не действует.

⚠ При своей поломке — сломанный журнал, битая память, незнакомая форма записей — застава
**пропускает** вызов (`claude_hook.md`): отменить работу без объяснения дороже, чем
пропустить лишнее чтение.

    echo '{"tool_name":"Read","tool_input":{"file_path":"a.py"},"session_id":"s"}' \\
      | python3 plugins/clacoto-dsh/harness/claude_dsh/gate/claude_gate_dsh_delegate.py
"""
import json
import re
import sys
from pathlib import Path

# ⚠ Загрузка через `spec_from_file_location` (так делает сюита) не кладёт корень
# слоя в путь поиска сама, а запуск файла по пути — кладёт через sys.path[0].
_HERE = Path(__file__).resolve()
sys.path.insert(0, str(_HERE.parents[2]))          # harness этого плагина
try:
    import clacoto_path  # noqa: F401,E402  — сам раскладывает этажи родительского слоя
except ImportError:
    # рабочая копия: корень clacoto — на пять уровней выше файла (`harness/claude_dsh/<папка>/`).
    sys.path.insert(0, str(_HERE.parents[5]))
    import clacoto_path  # noqa: F401,E402

from claude_.hook.claude_hook import claude_hook_input, claude_hook_journal_path, \
    claude_hook_tool_calls, claude_hook_transcript_rows, claude_hook_wanted  # noqa: E402
from claude_dsh.hook.claude_hook_dsh_nudge import claude_hook_dsh_nudge_is_read, \
    claude_hook_dsh_nudge_read_series, CLAUDE_HOOK_DSH_NUDGE_ROWS  # noqa: E402
from claude_.hook.gate.claude_gate import claude_gate_off  # noqa: E402
from dsh_.dsh_mode import DSH_MODE_HIGH, dsh_mode_get  # noqa: E402

# Сколько чтений подряд — до отмены. Порог ниже четырёх означал бы заставу, встающую на
# пути у поиска одной строки: её бы снимали, а правило осталось бы невыполненным.
CLAUDE_GATE_DSH_DELEGATE_READS = 5

# Метки нити разведки: три формы одной и той же метки — в живой отладке одна тропа идёт то
# как uuid запроса, то как traceId в логе, то как ключ задачи, и все три должны считаться
# нитью. Границы допускают подчёркивание рядом: метка живёт и в `merchant_<32-hex>.log`.
CLAUDE_GATE_DSH_DELEGATE_TRAIL_MARKS = (
    re.compile(r'(?<![0-9a-zA-Z])[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}'
               r'-[0-9a-f]{12}(?![0-9a-zA-Z])', re.I),
    re.compile(r'(?<![0-9a-zA-Z])[0-9a-f]{32,}(?![0-9a-zA-Z])', re.I),
    re.compile(r'(?<![0-9a-zA-Z])[A-Z]{2,10}-\d{1,7}(?![0-9a-zA-Z])'),
)

# Где помнить, на каком чтении этой сессии уже отменяли. ⚠ Не в проекте: застава общая.
CLAUDE_GATE_DSH_DELEGATE_STATE = Path.home() / '.claude' / 'state' / 'dsh-delegate.json'

# Инструменты, на которые поставлена застава.
CLAUDE_GATE_DSH_DELEGATE_TOOLS = ('Read', 'Grep', 'Glob', 'Bash')

# Переменная окружения, снимающая заставу целиком. ⚠ Имя своё и длинное: клапан —
# договор с человеком (claude_gate.md, грабля 3).
CLAUDE_GATE_DSH_DELEGATE_PASS = 'CLAUDE_GATE_DSH_DELEGATE_PASS'

CLAUDE_GATE_DSH_DELEGATE_TEXT = (
    'Чтение отменено заставой — на один раз. Подряд {reads} чтений (Read/Grep/Glob, '
    'cat/grep/git log/jq, запросы в базу) и ни одного вызова dsh-board, а режим этой '
    'сессии HIGH: объёмную разведку ведёт субагент DeepSeek.\n'
    '  dsh-board new "<проект>" "<имя>" --ask "<что найти>" --wait --out <файл>\n'
    '  dsh-board fanout tasks.json --out-dir <каталог>   # независимые куски — разом\n'
    'Нить разведки счёт не двигает: одна метка (uuid, 32-hex trace id, ключ задачи '
    '`ABC-123`) в команде предыдущего чтения или его выводе и снова в текущем — такую нить '
    'дорабатывают сами.\n'
    'Следующий такой же вызов пройдёт: счётчик серии обнулён, до новой отмены ещё '
    '{quota} чтений.\n'
    'Делаешь сам — скажи человеку строку, начинающуюся с «Сам:», и объясни почему '
    '(«Сам: ищу одну строку, описать задачу дороже»); с этой строки серия начнётся заново.'
)


def claude_gate_dsh_delegate_check(data: dict, rows: list = None, mode: str = '',
                                   state_path=None) -> dict:
    """Отменять ли этот вызов и почему.

    Args:
        data: ввод хука `PreToolUse` (`tool_name`, `tool_input`, `session_id`, …).
        rows: записи транскрипта; нет их — читаются по `transcript_path` (в тесте — готовые).
        mode: режим сессии; пусто — берётся у `dsh_mode_get` (в тесте — явный).
        state_path: где память о состоявшейся отмене; пусто — `CLAUDE_GATE_DSH_DELEGATE_STATE`.

    Returns:
        dict: `{'block', 'reads', 'trail', 'why'}` — `block` true отменять, `reads` сколько
        их подряд вышло с этим вызовом, `trail` сколько из них идут по нити (счёт не двигают),
        `why` что заставило или почему молчит.

    ⚠ Текущий вызов в журнал ещё не попал — `PreToolUse` зовётся до него, — поэтому его
    плюсуют к счётчику, а не ищут в `rows`.
    """
    session = str((data or {}).get('session_id') or '')
    memory = Path(state_path or CLAUDE_GATE_DSH_DELEGATE_STATE)

    if claude_gate_off(CLAUDE_GATE_DSH_DELEGATE_PASS):
        return {'block': False, 'reads': 0, 'trail': 0,
                'why': f'снята через {CLAUDE_GATE_DSH_DELEGATE_PASS}'}

    gone = mode or dsh_mode_get(session)

    if gone != DSH_MODE_HIGH:
        return {'block': False, 'reads': 0, 'trail': 0, 'why': f'режим {gone}: заставы нет'}

    if not claude_hook_dsh_nudge_is_read(_call(data)):
        return {'block': False, 'reads': 0, 'trail': 0, 'why': 'это не чтение'}

    if rows is None:
        rows = claude_hook_transcript_rows(claude_hook_journal_path(data) or '', CLAUDE_HOOK_DSH_NUDGE_ROWS)

    series = claude_hook_dsh_nudge_read_series(rows)
    reads = int(series['reads']) + 1
    trail = _trail_count(rows, int(series['reads']), _call(data))
    counted = reads - trail                         # чтения, у которых нити нет
    noted = _state_read(memory).get(session)
    spent = 0

    if isinstance(noted, dict) and str(noted.get('series') or '') == str(series['start']):
        spent = _as_int(noted.get('spent'))         # позиция прошлой отмены — та же серия

    if counted - spent < CLAUDE_GATE_DSH_DELEGATE_READS:
        return {'block': False, 'reads': reads, 'trail': trail,
                'why': f'нить {trail} из {reads} чтений — счёт двигают только чтения без нити'}

    _state_write(memory, session, {'series': series['start'], 'spent': counted})

    return {'block': True, 'reads': reads, 'trail': trail,
            'why': f'чтений без нити {counted} — больше порога, dsh-board не звался'}


def claude_gate_dsh_delegate_format(verdict: dict) -> str:
    """Причина отмены для `permissionDecisionReason`; пусто — пропустить."""
    if not (verdict or {}).get('block'):
        return ''

    return CLAUDE_GATE_DSH_DELEGATE_TEXT.format(reads=verdict.get('reads'),
                                                quota=CLAUDE_GATE_DSH_DELEGATE_READS)


def main() -> int:
    """Хук `PreToolUse`: печатью `permissionDecision: deny` отменяет вызов; молчание пропускает.

    ⚠ Код возврата всегда 0: двойка показала бы текст как ошибку хука, а здесь отказ —
    решение заставы, оформленное по договору `PreToolUse`.
    """
    data = claude_hook_input()

    if not claude_hook_wanted(data, CLAUDE_GATE_DSH_DELEGATE_TOOLS):
        return 0

    try:
        said = claude_gate_dsh_delegate_format(claude_gate_dsh_delegate_check(data))
    except Exception as bad:                        # noqa: BLE001 — застава не держит чужую работу
        print(f'застава сорвалась, вызов пропущен: {bad}', file=sys.stderr)

        return 0

    if not said:
        return 0

    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse',
                                            'permissionDecision': 'deny',
                                            'permissionDecisionReason': said}}, ensure_ascii=False))

    return 0


# --- Приватные: ниже всех публичных (code_rules.md, §3) -----------------------

def _call(data: dict) -> dict:
    """Текущий вызов в форме, в которой `…_is_read` видит вызовы из транскрипта."""
    return {'name': (data or {}).get('tool_name'), 'input': (data or {}).get('tool_input') or {}}


def _as_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _state_read(path: Path) -> dict:
    """Память сессий; нет файла, битый файл, чужая форма — пусто, а не исключение."""
    try:
        got = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}

    return got if isinstance(got, dict) else {}


def _state_write(path: Path, session: str, note: dict) -> None:
    """Запомнить позицию отмены; не суметь — значит отменить лишний раз, а это удобнее падения."""
    try:
        state = _state_read(path)
        state[session] = note

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(dict(list(state.items())[-50:]), ensure_ascii=False),
                              encoding='utf-8')
    except (OSError, TypeError, ValueError):
        pass


def _trail_count(rows: list, reads: int, call: dict) -> int:
    """Сколько чтений этой серии продолжают нить предыдущего — их счёт отмены не двигает.

    Нить — метка (uuid, 32-hex trace/sig id, ключ задачи), которая была в команде
    предыдущего чтения или в его выводе и снова стоит в команде текущего. Первое чтение
    серии нитью не считается: продолжать нечего.

    ⚠ Границу серии даёт `reads`, а не маркер начала из `…_read_series`: маркер — подпись
    записи, а не её номер, и номером серия не берётся (хвост транскрипта сдвигается на
    каждую запись). Последние `reads` зовов-чтений хвоста — и есть серия.
    """
    steps = _read_steps(rows)[-reads:] if reads > 0 else []

    return _trail_chain(steps + [[_call_text(call), '']])


def _read_steps(rows: list) -> list:
    """Шаги хвоста — `[['команда чтения', 'вывод']]`: вывод это текст записей после зова.

    Не-чтение шага не даёт, но его текст уходит в вывод предыдущего чтения: ответ
    инструмента и реплика агента следом — часть той же нити.
    """
    steps = []

    for row in rows or []:
        calls = claude_hook_tool_calls([row]) if isinstance(row, dict) else []
        reads = [call for call in calls if claude_hook_dsh_nudge_is_read(call)]

        if not reads:
            if steps:
                steps[-1][1] += '\n' + _row_text(row)

            continue

        steps.extend([_call_text(call), ''] for call in reads)

    return steps


def _trail_chain(steps: list) -> int:
    """Сколько шагов из списка продолжают нить предыдущего."""
    marks = set()
    trail = 0

    for command, output in steps:
        got = _trail_marks(command)

        if marks & got:
            trail += 1

        marks = got | _trail_marks(output)

    return trail


def _trail_marks(text: str) -> set:
    """Метки нити из текста — все строчными: регистр метке значения не имеет."""
    return {one.lower() for pattern in CLAUDE_GATE_DSH_DELEGATE_TRAIL_MARKS
            for one in pattern.findall(text or '')}


def _call_text(call: dict) -> str:
    """Доводы вызова текстом: имя инструмента меток не даёт, метка живёт в команде и путях."""
    return '\n'.join(_texts((call or {}).get('input')))


def _row_text(row) -> str:
    """Текст записи — результат инструмента и реплика агента, без служебных полей записи."""
    body = (row or {}).get('message')

    if not isinstance(body, dict):
        body = ((row or {}).get('data') or {}).get('message')

    return '\n'.join(_texts(body if isinstance(body, dict) else {}))


def _texts(node) -> list:
    """Все строки разметки — из доводов вызова и из текста записи.

    ⚠ Служебные поля записи в метки не берут: `uuid` строки транскрипта — это UUID самого
    харнеса, и на нём каждая пара чтений подряд «продолжала бы нить».
    """
    if isinstance(node, str):
        return [node]

    if isinstance(node, (list, tuple)):
        return [one for part in node for one in _texts(part)]

    if isinstance(node, dict):
        return [one for value in node.values() for one in _texts(value)]

    return []


if __name__ == '__main__':
    sys.exit(main())
