"""
Реестр промахов поиска: куда смотрели и не нашли — с проектом и контекстом человека.

Шаг поиска с `reranker_none` — «подходящего инструмента нет» — тонет в журнале показов
(`tool_find_journal`): там строка поиска, а промах — одно поле внутри. Без контекста
промах бесполезен: «отправить колбэк повторно» ничего не говорит о том, что делал
человек. Здесь каждый такой шаг получает свою строку в `~/.cache/tool_usage/missing.jsonl`
с проектом и последней репликой человека перед поиском; `tool_missing_report` сводит
строки к таблице повторов — то, что ищут снова и снова, и есть кандидат в инструмент
(`docs/retrospective.md`, §3.2–3.3).

    python3 -m tool_.tool_missing [--days N] [--project X] [--limit N] [--json] [--backfill]

Пишет сам журнал показов (`tool_find_journal_add` зовёт `tool_missing_add` только когда
в записи есть промах): без промаха транскрипт не читается вовсе. `--backfill` доносит
старые промахи из `recipes.jsonl`, которых ещё нет в реестре, — идемпотентно.

    from tool_.tool_missing import tool_missing_add, tool_missing_report
    n = tool_missing_add(record)                       # из журнала показов
    rows = tool_missing_report(days=7)                 # таблица повторов

⚠ Контекст — **последняя реплика человека**, а не намерение: между ней и запросом
мог лечь весь ход агента, и реплика могла устареть. Это якорь для памяти, а не цитата.

⚠ Группировка текстовая (регистр, пробелы, хвостовая пунктуация): «найти платёж» и
«платёж по uuid» — разные строки отчёта, даже про одно и то же. Синонимы сводит
человек глазами, не код.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from claude_.hook.claude_hook import claude_hook_transcript_rows
from claude_.session.claude_session_transcript import claude_session_transcript_path
from tool_.tool_find_journal import tool_find_journal_load
from tool_.tool_usage import tool_usage_session_id

# Реестр лежит рядом с журналом `tool_usage` — там же каталог, тот же выключатель.
TOOL_MISSING_DIR = Path.home() / '.cache' / 'tool_usage'
TOOL_MISSING_FILE = TOOL_MISSING_DIR / 'missing.jsonl'
TOOL_MISSING_FILE_ENV = 'TOOL_MISSING_FILE'          # путь из окружения: тесты и свои места
TOOL_MISSING_OFF_ENV = 'TOOL_USAGE_OFF'              # выключатель тот же, что у обеих записей
# Знаков контекста в реестре и в таблице: реплику обрезаем, таблицы не должны разъезжаться.
TOOL_MISSING_CONTEXT_CHARS = 400
TOOL_MISSING_TABLE_CONTEXT_CHARS = 120
# Записей хвоста транскрипта: реплика человека стоит до всех инструментов хода,
# 400 строк — с запасом на ход из десятков зовов; читается хвост, не файл.
TOOL_MISSING_ROWS = 400
# Секунд на вопрос git о корне: `rev-parse` отвечает мгновенно, зависнет — уходим на cwd.
TOOL_MISSING_GIT_TIMEOUT = 2
# Пометки «это сказал человек»: вставки харнеса (`system`, `task_notification`) — мимо.
TOOL_MISSING_HUMAN_MARKS = ('', 'human', 'user', 'typed')
# Знак хвоста при обрезке.
TOOL_MISSING_ELLIPSIS = '…'


def tool_missing_add(record, path=None) -> int:
    """Записать промахи поиска из одной записи журнала: по строке на шаг с `reranker_none`.

    Args:
        record: запись журнала показов (`tool_find_journal_add`) — `t`, `session`, `cwd`,
            `query`, `steps`.
        path: файл реестра; пусто — `TOOL_MISSING_FILE` из окружения или умолчание.

    Returns:
        int: сколько строк дописано; 0 — промахов нет, запись выключена или не записалась.

    ⚠ Не бросает и не держит поиск: транскрипт читается только когда промах есть, любой
    сбой чтения — строка без контекста, сбой записи — молчание.

    ⚠ `context` — последняя реплика человека перед поиском, не намерение запроса; между
    ней и шагом мог лечь весь ход агента.
    """
    if os.environ.get(TOOL_MISSING_OFF_ENV) == '1':
        return 0
    record = record if isinstance(record, dict) else {}
    steps = [s for s in (record.get('steps') or []) if isinstance(s, dict) and s.get('reranker_none')]
    if not steps:
        return 0                                     # промаха нет — транскрипт не трогаем
    target = _target(path)
    if target is None:
        return 0                                     # под pytest без явного пути не пишем
    session = str(record.get('session') or '') or tool_usage_session_id()
    cwd = str(record.get('cwd') or os.getcwd())
    project = _project_of(cwd)
    context = _context_of(session, cwd)
    written = 0
    for step in steps:
        if _write(target, _row_of(record, step, session, cwd, project, context)):
            written += 1
    return written


def tool_missing_backfill(journal=None, path=None) -> int:
    """Донести старые промахи из журнала показов, которых ещё нет в реестре; идемпотентно.

    Повтор реестра не плодит: связка `session` + время записи + текст шага, уже
    присутствующая в реестре, пропускается.

    Args:
        journal: файл `recipes.jsonl`; пусто — обычный путь `tool_find_journal`:
            окружение или умолчание.
        path: файл реестра; пусто — умолчание `tool_missing_add`.

    Returns:
        int: сколько строк дописано.

    ⚠ Контекст здесь — последняя реплика человека **до** времени записи: транскрипт
    читают хвостом и отсекают строки новее записи; далеко уехавшие сессии с контекстом
    разминулись бы (реплика уже другая).
    """
    if os.environ.get(TOOL_MISSING_OFF_ENV) == '1':
        return 0
    target = _target(path)
    if target is None:
        return 0
    records = tool_find_journal_load(path=journal)
    seen = {_key(r) for r in tool_missing_load(path=target)}
    added = 0
    for record in records:
        steps = [s for s in (record.get('steps') or []) if isinstance(s, dict) and s.get('reranker_none')]
        session = str(record.get('session') or '')
        cwd = str(record.get('cwd') or '')
        stamp = _num(record.get('t'))
        project = context = fetched = None
        for step in steps:
            row_key = _key({'session': session, 't': stamp, 'step': step.get('text')})
            if row_key in seen:
                continue
            if not fetched:
                project, context, fetched = _project_of(cwd), _context_of(session, cwd, before=stamp), True
            if _write(target, _row_of(record, step, session, cwd, project, context)):
                seen.add(row_key)
                added += 1
    return added


def tool_missing_load(days=None, project=None, path=None) -> list:
    """Строки реестра промахов по порядку дописывания; битые строки — мимо.

    Args:
        days: окно в днях от сейчас; пусто или 0 — весь реестр.
        project: имя проекта; пусто — все.
        path: файл реестра; пусто — окружение или умолчание.

    Returns:
        list: словари записей; нет файла — пустой список. Под pytest без явного пути —
        пустой список: домашний кэш тесты не читают.
    """
    target = _target(path)
    if target is None:
        return []
    try:
        rows = target.read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    since = time.time() - days * 86400 if days else None
    out = []
    for line in rows:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict):
            continue
        if since is not None and (_num(row.get('t')) or 0.0) < since:
            continue
        if project and row.get('project') != project:
            continue
        out.append(row)
    return out


def tool_missing_report(days=None, project=None) -> list:
    """Сводка промахов: строка на (проект, текст шага), повторы впереди.

    Группировка текстовая: нормализуются регистр, пробелы и хвостовая пунктуация,
    синонимы одного намера — разные строки (см. ⚠ в докстринге модуля).

    Args:
        days: окно в днях; 0 — весь реестр.
        project: имя проекта; пусто — все.

    Returns:
        list: строки `{'count', 'project', 'step', 'query', 'sessions', 'first_t',
        'last_t', 'context', 'lexical', 'reranker', 'reranker_score'}` — счёт повторов,
        число разных сессий, время первого и последнего промаха, контекст и что
        предлагали лексика и реранкер — из **последней** записи группы. Порядок:
        count по убыванию, затем последний раз.
    """
    groups: dict = {}
    for row in tool_missing_load(days=days, project=project):
        stamp = _num(row.get('t')) or 0.0
        key = (str(row.get('project') or ''), _norm(row.get('step')))
        group = groups.setdefault(key, {'count': 0, 'sessions': set(), 'first_t': stamp,
                                        'last_t': stamp, 'last': row})
        group['count'] += 1
        group['sessions'].add(str(row.get('session') or ''))
        group['first_t'] = min(group['first_t'], stamp)
        group['last_t'] = max(group['last_t'], stamp)
        if stamp >= group['last_t'] and stamp > 0:
            group['last'] = row
    out = []
    for (name, _norm_step), group in groups.items():
        last = group['last']
        out.append({'count': group['count'], 'project': name,
                    'step': str(last.get('step') or ''), 'query': str(last.get('query') or ''),
                    'sessions': len(group['sessions']), 'first_t': group['first_t'],
                    'last_t': group['last_t'], 'context': str(last.get('context') or ''),
                    'lexical': last.get('lexical'), 'lexical_score': last.get('lexical_score'),
                    'reranker': last.get('reranker'), 'reranker_score': last.get('reranker_score')})
    return sorted(out, key=lambda r: (-r['count'], -r['last_t']))


def tool_missing_text(rows: list, limit=None) -> str:
    """Таблица повторов для печати: `Раз | Проект | Запрос | Сессий | Последний раз | Контекст`.

    Args:
        rows: строки `tool_missing_report`.
        limit: максимум строк; пусто или 0 — все.

    Returns:
        str: готовый к печати текст с шапкой.
    """
    lines = ['Раз | Проект | Запрос | Сессий | Последний раз | Контекст']
    for row in (rows[:limit] if limit else rows):
        lines.append(' | '.join([str(row['count']), row['project'] or '—', row['step'],
                                 str(row['sessions']), _when(row['last_t']),
                                 _trim(row['context'], TOOL_MISSING_TABLE_CONTEXT_CHARS)]))
    return '\n'.join(lines)


# ── детали реализации ──

def _target(path):
    """Файл реестра: явный путь, иначе окружение, иначе умолчание; под pytest без пути — None."""
    if path:
        return Path(path)
    override = os.environ.get(TOOL_MISSING_FILE_ENV)
    if override:
        return Path(override)
    if 'PYTEST_CURRENT_TEST' in os.environ:
        return None                                  # домашний кэш тесты не пишут
    return TOOL_MISSING_FILE


def _write(target: Path, row: dict) -> bool:
    """Дописать строку реестра: каталог создаётся, файл 0600; сбой — False, без выброса."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as out:
            out.write(json.dumps(row, ensure_ascii=False) + '\n')
        return True
    except (OSError, TypeError, ValueError):
        return False


def _row_of(record, step, session, cwd, project, context) -> dict:
    """Строка реестра из записи журнала и её шага-промаха; оценки — какие есть."""
    row = {'t': _num(record.get('t')) or time.time(), 'session': session, 'project': project,
           'cwd': cwd, 'query': str(record.get('query') or ''), 'step': str(step.get('text') or ''),
           'lexical': step.get('lexical'), 'reranker': step.get('reranker'),
           'reranker_score': step.get('reranker_score'), 'context': context}
    if step.get('lexical_score') is not None:
        row['lexical_score'] = step['lexical_score']
    return row


def _key(row: dict) -> str:
    """Ключ повторного промаха: сессия + время записи + текст шага — по нему судит `--backfill`."""
    return f"{row.get('session') or ''}|{round(_num(row.get('t')) or 0.0, 3)}|{row.get('step') or ''}"


def _project_of(cwd: str) -> str:
    """Имя проекта: basename git toplevel-а от cwd, нет git — basename самого cwd."""
    root = ''
    if cwd:
        try:
            got = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'],
                                 capture_output=True, text=True, timeout=TOOL_MISSING_GIT_TIMEOUT)
            root = got.stdout.strip() if got.returncode == 0 else ''
        except Exception:                            # noqa: BLE001 — git не имеет права мешать
            root = ''
    return os.path.basename(root.rstrip('/')) or os.path.basename(str(cwd).rstrip('/')) or ''


def _context_of(session: str, cwd: str, before=None) -> str:
    """Последняя реплика человека перед поиском; нет транскрипта или сбой — пусто.

    `before` — unix-время: строки транскрипта новее его не считаются (нужно `--backfill`).
    """
    try:
        path = claude_session_transcript_path(session, cwd)
        if not path:
            return ''
        return _last_human_text(claude_hook_transcript_rows(path, TOOL_MISSING_ROWS), before)
    except Exception:                                # noqa: BLE001 — контекст не стоит поиска
        return ''


def _last_human_text(rows, before=None) -> str:
    """Текст последней человеческой реплики в хвосте: без выводов инструментов, в одну строку."""
    for row in reversed(rows or []):
        if not isinstance(row, dict) or not _row_is_human(row):
            continue
        if before is not None:
            stamp = _epoch_of(row.get('timestamp') or row.get('time'))
            if stamp is not None and stamp > before:
                continue
        text = _trim(_row_text(row), TOOL_MISSING_CONTEXT_CHARS)
        if text:
            return text
    return ''


def _row_is_human(row: dict) -> bool:
    """Реплика человека, а не вставка харнеса: формы Claude Code и журнала субагентного харнеса."""
    kind = str(row.get('type') or '')
    if kind == 'user/message':                       # форма журнала: реплика — в `data.message`
        return ((row.get('data') or {}).get('source') or {}).get('kind') == 'user'
    if kind != 'user' or row.get('isMeta'):
        return False
    for name in ('promptSource', 'turnOrigin'):
        value = str(row.get(name) or '').lower()
        if value and value not in TOOL_MISSING_HUMAN_MARKS:
            return False
    origin = row.get('origin')
    if isinstance(origin, dict) and str(origin.get('kind') or '').lower() not in TOOL_MISSING_HUMAN_MARKS:
        return False
    content = (row.get('message') or {}).get('content')
    if isinstance(content, list):                    # вывод инструментов приходит как type: user
        return not any(isinstance(part, dict) and part.get('type') == 'tool_result' for part in content)
    return bool(str(content or '').strip())


def _row_text(row: dict) -> str:
    """Текст реплики: строкой или кусками `text`; в аргументы зовов не заглядываем."""
    body = row.get('message')
    if not isinstance(body, dict):
        body = (row.get('data') or {}).get('message') if isinstance(row.get('data'), dict) else {}
    content = body.get('content') if isinstance(body, dict) else body
    if isinstance(content, list):
        return ' '.join(str(part.get('text') or '') for part in content
                        if isinstance(part, dict) and part.get('type') == 'text')
    return str(content or '') if isinstance(content, str) else ''


def _trim(text, chars) -> str:
    """Проза в одну строку и не длиннее chars: переводы строк и щели — в пробел, хвост — …"""
    text = ' '.join(str(text or '').split())
    return text if len(text) <= chars else text[:chars].rstrip() + TOOL_MISSING_ELLIPSIS


def _norm(text) -> str:
    """Текст шага для группировки: нижний регистр, пробелы в один, хвостовая пунктуация снята."""
    text = ' '.join(str(text or '').split()).casefold()
    return text.rstrip('.,;:!?-—«»"\'() ')


def _num(value):
    """Время записи числом; не число — None."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _epoch_of(stamp):
    """ISO-время строки транскрипта (`2026-09-25T11:49:26.264Z`) числом; нет — None."""
    text = str(stamp or '').strip()
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _when(stamp) -> str:
    """Время записи для таблицы: `дд.мм чч:мм` местного времени."""
    try:
        return time.strftime('%d.%m %H:%M', time.localtime(float(stamp)))
    except (TypeError, ValueError):
        return '—'


def _main(argv=None) -> int:
    """CLI: `python3 -m tool_.tool_missing [--days N] [--project X] [--limit N] [--json] [--backfill]`."""
    ap = argparse.ArgumentParser(
        prog='python3 -m tool_.tool_missing',
        description='Реестр промахов поиска: что искали и не нашли, по проекту и контексту.')
    ap.add_argument('--days', type=int, default=0, help='окно реестра в днях; 0 — весь реестр')
    ap.add_argument('--project', default='', help='только этот проект')
    ap.add_argument('--limit', type=int, default=0, help='максимум строк таблицы; 0 — все')
    ap.add_argument('--json', action='store_true', help='строки JSON вместо таблицы')
    ap.add_argument('--backfill', action='store_true',
                    help='дописать промахи из журнала показов, которых ещё нет в реестре')
    args = ap.parse_args(argv)

    if args.backfill:
        print(f'Журнал показов: дописано {tool_missing_backfill()} промахов.')

    rows = tool_missing_report(days=args.days or None, project=args.project or None)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif not rows:
        print('Промахов нет: либо реранкер всем верил, либо реестр пуст — был бы `--backfill`.')
    else:
        print(tool_missing_text(rows, limit=args.limit or None))
    return 0


if __name__ == '__main__':
    sys.exit(_main())
