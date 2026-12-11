"""Тесты реестра промахов: строка на шаг без подходящего инструмента, сводка повторов, backfill.

Реестр дописывается из журнала показов (`tool_find_journal_add`), поэтому здесь проверяются
форма строки (проект, запрос, шаг, контекст человека), молчание без промаха и без файла,
сборка контекста из fabricated-транскрипта (реплика человека, не вывод инструментов),
фильтры чтения, группировка сводки (регистр, пробелы, хвостовая точка — одна строка) и
идемпотентность `--backfill` с контекстом **до** времени записи.

Сети и живых транскриптов нет: журнал, реестр и транскрипт — под `tmp_path`, домашний
кэш тесты не трогают.
"""
import datetime
import json
import os
import time
from pathlib import Path

import pytest

import tool_.tool_find_journal as journal
import tool_.tool_missing as missing


def _iso(stamp: float) -> str:
    """ISO-время строки транскрипта по unix-времени — как пишет Claude Code."""
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


@pytest.fixture(autouse=True)
def _cache_to_tmp(tmp_path, monkeypatch):
    """Реестр, журнал и cwd — под tmp_path; выключатель снят, сессия фиксирована."""
    monkeypatch.setenv(missing.TOOL_MISSING_FILE_ENV, str(tmp_path / 'missing.jsonl'))
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(tmp_path / 'recipes.jsonl'))
    monkeypatch.delenv(missing.TOOL_MISSING_OFF_ENV, raising=False)
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-1')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _registry(path: Path) -> list:
    """Строки реестра как словари — то, что дописано на диске."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def _transcript(tmp_path, rows) -> Path:
    """Fabricated транскрипт: строки как в `~/.claude/projects/.../<session>.jsonl`."""
    path = tmp_path / 'session.jsonl'
    path.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows), encoding='utf-8')
    return path


def _transcript_at(tmp_path, monkeypatch, rows):
    """Транскрипт подменён: вместо поиска по `~/.claude` — fabricated файл."""
    path = _transcript(tmp_path, rows)
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': str(path))
    return path


def _record(steps, stamp=None, query='первый шаг, отправить колбэк повторно'):
    """Запись журнала показов с шагами — ровно то, что передаёт `tool_find_journal_add`."""
    return {'t': stamp if stamp is not None else time.time(), 'session': 's-1',
            'cwd': os.getcwd(), 'kind': 'chain', 'query': query, 'steps': steps}


def _miss(text, lexical='notify_send', score=0.04):
    return {'text': text, 'lexical': lexical, 'lexical_score': 3.2, 'reranker': None,
            'reranker_score': score, 'reranker_none': True, 'affinity_moved': False}


def test_add_writes_one_row_per_miss_step(tmp_path):
    """Каждый шаг с `reranker_none` — строка реестра; шаги, где реранкер поверил, мимо."""
    record = _record([{'text': 'найти платёж', 'lexical': 'db_query', 'reranker': 'db_query',
                       'reranker_score': 0.9, 'reranker_none': False}, _miss('отправить колбэк повторно')])

    assert missing.tool_missing_add(record) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['session'] == 's-1' and row['project'] == tmp_path.name     # git мимо — имя cwd
    assert row['query'] == record['query'] and row['step'] == 'отправить колбэк повторно'
    assert row['lexical'] == 'notify_send' and row['lexical_score'] == 3.2
    assert row['reranker'] is None and row['reranker_score'] == 0.04
    assert abs(row['t'] - record['t']) < 0.01


def test_add_without_miss_never_reads_transcript(tmp_path, monkeypatch):
    """Нет промаха — реестр молчит и транскрипт не открывается: запись не стоит поиска."""
    calls = []
    monkeypatch.setattr(missing, 'claude_session_transcript_path',
                        lambda session, cwd='': calls.append(session) or '')

    assert missing.tool_missing_add(_record([{'text': 'шаг', 'lexical': 'a', 'reranker': 'a',
                                              'reranker_score': 0.7, 'reranker_none': False}])) == 0
    assert not calls and not (tmp_path / 'missing.jsonl').exists()


def test_add_without_transcript_keeps_record_without_context(tmp_path, monkeypatch):
    """Транскрипта нет (сессия не от Claude Code) — строка реестра всё равно пишется, без контекста."""
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': '')

    assert missing.tool_missing_add(_record([_miss('отправить колбэк повторно')])) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['context'] == ''


def test_context_is_last_human_message_trimmed(tmp_path, monkeypatch):
    """Контекст — последняя реплика человека: выводы инструментов и вставки харнеса мимо, нововые строки — в пробелы."""
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'Нужно\n\nвручную отправить\nколбэк'},
         'timestamp': _iso(time.time() - 300)},
        {'type': 'assistant', 'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': 'ок'}]}},
        {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'вывод команды'}]}},
        {'type': 'user', 'isMeta': True, 'message': {'content': 'Stop hook feedback: доделай'}},
    ])

    assert missing.tool_missing_add(_record([_miss('отправить колбэк повторно')])) == 1

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['context'] == 'Нужно вручную отправить колбэк'


def test_context_of_endless_reply_trims_to_four_hundred(tmp_path, monkeypatch):
    """Реплика длиннее 400 знаков — обрезана с многоточием, таблица от неё не разъезжается."""
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'д' * 900}, 'timestamp': _iso(time.time())}])

    missing.tool_missing_add(_record([_miss('отправить колбэк повторно')]))

    row, = _registry(tmp_path / 'missing.jsonl')
    assert len(row['context']) == missing.TOOL_MISSING_CONTEXT_CHARS + 1
    assert row['context'].endswith(missing.TOOL_MISSING_ELLIPSIS)


def test_journal_miss_lands_in_registry(tmp_path, monkeypatch):
    """Промах плоского поиска: журнал записал строку и тем же местом дописал реестр."""
    monkeypatch.setattr(missing, 'claude_session_transcript_path', lambda session, cwd='': '')

    assert journal.tool_find_journal_flat('что-то редкое', [{'name': 'a_tool'}],
                                          rerank={'head': None, 'score': 0.02, 'none': True})

    row, = _registry(tmp_path / 'missing.jsonl')
    assert row['step'] == 'что-то редкое' and row['session'] == 's-1'


def test_off_switch_writes_nothing(tmp_path, monkeypatch):
    """`TOOL_USAGE_OFF=1` гасит и журнал, и реестр: обе записи на одном выключателе."""
    monkeypatch.setenv(missing.TOOL_MISSING_OFF_ENV, '1')

    assert missing.tool_missing_add(_record([_miss('отправить колбэк повторно')])) == 0
    assert not (tmp_path / 'missing.jsonl').exists()


def test_load_filters_days_and_project(tmp_path):
    """Чтение: окно в днях и имя проекта; битая строка — мимо, не ошибка."""
    path = tmp_path / 'missing.jsonl'
    now = time.time()
    path.write_text('\n'.join([
        json.dumps({'t': now - 8 * 86400, 'session': 's-1', 'project': 'alpha', 'step': 'старое'}),
        json.dumps({'t': now - 60, 'session': 's-1', 'project': 'alpha', 'step': 'свежее'}),
        json.dumps({'t': now - 60, 'session': 's-2', 'project': 'beta', 'step': 'чужой проект'}),
        'не json',
    ]), encoding='utf-8')

    assert [r['step'] for r in missing.tool_missing_load(path=path)] == ['старое', 'свежее', 'чужой проект']
    assert [r['step'] for r in missing.tool_missing_load(days=7, path=path)] == ['свежее', 'чужой проект']
    assert [r['step'] for r in missing.tool_missing_load(project='alpha', path=path)] == ['старое', 'свежее']


def test_report_groups_repeats_regardless_of_letters_and_dots(tmp_path):
    """Сводка: один намер в разном написании — одна строка; счёт, сессии, времена — свёрнуты."""
    path = tmp_path / 'missing.jsonl'
    now = time.time()
    rows = [{'t': now - 200, 'session': 's-1', 'project': 'alpha', 'step': 'отправить колбэк повторно',
             'context': 'ранний контекст', 'lexical': 'notify_send', 'reranker': None, 'reranker_score': 0.05},
            {'t': now - 100, 'session': 's-2', 'project': 'alpha', 'step': 'Отправить  колбэк   повторно.',
             'context': 'поздний контекст', 'lexical': 'callback_send', 'reranker': None, 'reranker_score': 0.01},
            {'t': now - 50, 'session': 's-1', 'project': 'alpha', 'step': 'прочее',
             'context': '', 'lexical': None, 'reranker': None, 'reranker_score': None}]
    path.write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf-8')

    report = missing.tool_missing_report()

    first, second = report                                   # повторы впереди, одиночка за ними
    assert first['count'] == 2 and first['sessions'] == 2 and first['project'] == 'alpha'
    assert first['first_t'] == pytest.approx(now - 200) and first['last_t'] == pytest.approx(now - 100)
    assert first['context'] == 'поздний контекст'            # контекст последней записи группы
    assert first['lexical'] == 'callback_send'
    assert second['count'] == 1


def test_report_table_shortens_context(tmp_path):
    """Таблица: шапка и колонки; контекст в таблице — не длиннее 120 знаков."""
    path = tmp_path / 'missing.jsonl'
    path.write_text(json.dumps({'t': time.time(), 'session': 's-1', 'project': 'alpha',
                                'step': 'отправить колбэк повторно', 'context': 'к' * 300}),
                    encoding='utf-8')

    table = missing.tool_missing_text(missing.tool_missing_report())

    assert table.splitlines()[0].startswith('Раз | Проект | Запрос | Сессий | Последний раз')
    assert len(table.splitlines()[1].split(' | ')[-1]) == missing.TOOL_MISSING_TABLE_CONTEXT_CHARS + 1


def test_backfill_imports_once_and_takes_context_before_record(tmp_path, monkeypatch):
    """`--backfill`: промахи журнала попадают в реестр один раз; контекст — реплика ДО времени записи."""
    stamp = time.time() - 3600
    journal.tool_find_journal_add('найти платёж, отправить колбэк', journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                  [{'text': 'отправить колбэк повторно', 'reranker_none': True,
                                    'lexical': 'notify_send', 'reranker_score': 0.03}], path=tmp_path / 'recipes.jsonl')
    record, = journal.tool_find_journal_load(path=tmp_path / 'recipes.jsonl')
    record['t'] = stamp                              # запись в прошлое: проверка отсечки по времени
    (tmp_path / 'recipes.jsonl').write_text(json.dumps(record), encoding='utf-8')
    _transcript_at(tmp_path, monkeypatch, [
        {'type': 'user', 'message': {'role': 'user', 'content': 'проверял платёж в stage'},
         'timestamp': _iso(stamp - 60)},
        {'type': 'user', 'message': {'role': 'user', 'content': 'реплика после записи'},
         'timestamp': _iso(stamp + 600)},
    ])
    registry = tmp_path / 'other.jsonl'         # не env-ный: живая допись журнала сюда не льётся
    assert missing.tool_missing_backfill(journal=tmp_path / 'recipes.jsonl', path=registry) == 1
    assert missing.tool_missing_backfill(journal=tmp_path / 'recipes.jsonl', path=registry) == 0

    row, = _registry(registry)
    assert row['step'] == 'отправить колбэк повторно' and row['session'] == 's-1'
    assert row['context'] == 'проверял платёж в stage'


def test_backfill_skips_rows_already_in_registry(tmp_path):
    """Дедупликация по (сессия, время, шаг): то же время и шаг во второй раз — ноль строк."""
    stamp = 1234567890.5
    registry = tmp_path / 'other.jsonl'
    journal_path = tmp_path / 'recipes.jsonl'
    journal.tool_find_journal_add('запрос', journal.TOOL_FIND_JOURNAL_KIND_FLAT,
                                  [{'text': 'редкий шаг', 'reranker_none': True}],
                                  path=journal_path)
    rows = journal.tool_find_journal_load(path=journal_path)
    rows[0]['t'] = stamp
    journal_path.write_text(json.dumps(rows[0]), encoding='utf-8')
    registry.write_text(json.dumps({'t': stamp, 'session': 's-1', 'project': 'x', 'step': 'редкий шаг'}),
                        encoding='utf-8')

    assert missing.tool_missing_backfill(journal=journal_path, path=registry) == 0
    assert len(_registry(registry)) == 1


def test_cli_table_and_json(tmp_path, capsys):
    """CLI: пустой реестр — честная строка; с данными — таблица или JSON по флагу."""
    assert missing._main([]) == 0
    assert 'Промахов нет' in capsys.readouterr().out

    (tmp_path / 'missing.jsonl').write_text(
        json.dumps({'t': time.time(), 'session': 's-1', 'project': 'alpha',
                    'step': 'отправить колбэк повторно', 'context': 'проверял платёж'}), encoding='utf-8')

    assert missing._main(['--json']) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]['project'] == 'alpha' and rows[0]['count'] == 1

    assert missing._main(['--project', 'alpha', '--limit', '1']) == 0
    assert 'отправить колбэк повторно' in capsys.readouterr().out


def test_project_of_falls_back_to_cwd(tmp_path, monkeypatch):
    """Имя проекта — basename git toplevel-а; git молчит или сломан — basename cwd."""
    def _broken(*args, **kwargs):
        raise OSError('git нет')

    monkeypatch.setattr(missing.subprocess, 'run', _broken)
    assert missing._project_of(str(tmp_path)) == tmp_path.name
