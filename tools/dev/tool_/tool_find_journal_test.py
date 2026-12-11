"""Тесты журнала поисков: запись одного поиска, чтение по сессии и времени, запись из входов.

Журнал — данные, а не текст: хук показывает сессии новые строки и двигает свой курсор, поэтому
здесь проверяется форма записи (вид, шаги выбора, реранкер, сохранённый рецепт), молчание
выключателя и сбоев записи, фильтры чтения — и то, что каждый текстовый вход поиска оставляет
запись сам, без зова хука.

Сеть, модели и живой реранкер не зовут: входы записей идут под `TOOL_FIND_RERANK=0`, журнал —
под `tmp_path`, домашний кэш тесты не трогают вовсе.
"""
import os
import stat
import time
from pathlib import Path

import pytest

import tool_.tool_find as tf_module
import tool_.tool_find_journal as journal
import tool_.tool_find_project as project_module

RECIPES = 'recipes.jsonl'  # имя журнала в тестах: путь к нему задаёт фикстура ниже


@pytest.fixture(autouse=True)
def _journal_to_tmp(tmp_path, monkeypatch):
    """Журнал — под tmp_path, в пустом каталоге и без реранкера: домашний кэш и сеть мимо."""
    path = tmp_path / RECIPES
    monkeypatch.setattr(journal, 'TOOL_FIND_JOURNAL_DIR', tmp_path)
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_FILE_ENV, str(path))
    monkeypatch.delenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, raising=False)
    monkeypatch.setenv('TOOL_FIND_RERANK', '0')            # записи входов — без похода к сервису
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 's-journal')
    monkeypatch.delenv(tf_module.TOOL_FIND_ROOTS_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    return path


def test_chain_record_holds_kind_query_steps_and_recipe():
    """Запись цепочки: вид, запрос, шаги выбора (первая находка, реранкер, сдвиг) и верх рецепта."""
    result = {
        'steps': [
            {'text': 'проверить выкладку на проде', 'found': [{'name': 'db_query', 'weight': 1.7}], 'moved': False,
             'rerank': {'head': 'logs_/logs_rollout.py:logs_rollout', 'score': 1.0, 'none': False, 'same': True}},
            {'text': 'посмотреть ошибки в логах', 'found': [{'name': 'logs_count'}], 'moved': True,
             'rerank': {'head': 'logs_/logs_errors.py:logs_errors', 'score': 0.88, 'none': False, 'same': False}},
            {'text': 'написать комментарий в Jira', 'found': [], 'moved': False, 'rerank': None},
        ],
        'saved_recipe': {'title': 'проверить выкладку и написать в Jira', 'similarity': 0.42}}
    query = 'проверить выкладку на проде, потом посмотреть ошибки в логах'

    assert journal.tool_find_journal_chain(query, result)

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_CHAIN
    assert record['query'] == query
    assert record['session'] == 's-journal' and record['cwd'] == os.getcwd()
    assert abs(record['t'] - time.time()) < 60          # время записи — не строка и не дата
    assert record['steps'][0] == {'text': 'проверить выкладку на проде', 'lexical': 'db_query',
                                  'lexical_score': 1.7, 'reranker': 'logs_rollout', 'reranker_score': 1.0,
                                  'reranker_none': False, 'affinity_moved': False}
    assert record['steps'][1]['reranker'] == 'logs_errors' and record['steps'][1]['affinity_moved'] is True
    assert record['steps'][2] == {'text': 'написать комментарий в Jira', 'lexical': None, 'lexical_score': None,
                                  'reranker': None, 'reranker_score': None,
                                  'reranker_none': False, 'affinity_moved': False}
    assert record['saved_recipe'] == {'title': 'проверить выкладку и написать в Jira', 'similarity': 0.42}


def test_flat_record_is_one_step_holding_the_query():
    """Плоский поиск: вид `flat`, один шаг — сам запрос, верх находок и выбор реранкера того же запроса."""
    hits = [{'name': 'browser_capture_shot'}, {'name': 'browser_open'}]
    rerank = {'head': 'browser_/browser_capture_shot.py:browser_capture_shot', 'score': 0.95,
              'none': False, 'same': True}

    assert journal.tool_find_journal_flat('снять скриншот страницы', hits, rerank=rerank)

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_FLAT
    assert record['query'] == 'снять скриншот страницы'
    assert record['steps'] == [{'text': 'снять скриншот страницы', 'lexical': 'browser_capture_shot',
                                'lexical_score': None, 'reranker': 'browser_capture_shot', 'reranker_score': 0.95,
                                'reranker_none': False, 'affinity_moved': False}]
    assert record['saved_recipe'] is None                 # рецепта не было — null, а не пустой словарь


def test_reranker_that_believed_no_one_is_remembered():
    """Реранкер не поверил ни одному кандидату: выбора нет (`null`), но признак и оценка на месте."""
    rerank = {'head': None, 'score': 0.05, 'none': True, 'same': False}

    journal.tool_find_journal_flat('что-нибудь новое', [{'name': 'db_query'}], rerank=rerank)

    step, = journal.tool_find_journal_load()[0]['steps']

    assert step == {'text': 'что-нибудь новое', 'lexical': 'db_query', 'lexical_score': None, 'reranker': None,
                    'reranker_score': 0.05, 'reranker_none': True, 'affinity_moved': False}


def test_empty_flat_search_still_writes_its_query():
    """Пустая выдача — запись есть: шаг с запросом и без выбора; человек видит «не нашлось»."""
    journal.tool_find_journal_flat('непонятный запрос', [])

    record, = journal.tool_find_journal_load()

    assert record['steps'] == [{'text': 'непонятный запрос', 'lexical': None, 'lexical_score': None,
                                'reranker': None, 'reranker_score': None,
                                'reranker_none': False, 'affinity_moved': False}]


def test_step_fields_survive_junk():
    """Шаг — не словарь и поля не те: запись держит форму, лишнее мимо, нет поля — пусто."""
    journal.tool_find_journal_add('запрос', journal.TOOL_FIND_JOURNAL_KIND_CHAIN,
                                  ['мусор', None, {'text': 42, 'lexical': 'a_:b_tool',
                                                   'reranker_score': 'не число', 'affinity_moved': 'да'}])

    steps = journal.tool_find_journal_load()[0]['steps']
    empty = {'text': '', 'lexical': None, 'lexical_score': None, 'reranker': None, 'reranker_score': None,
             'reranker_none': False, 'affinity_moved': False}

    assert steps[0] == empty and steps[1] == empty       # не словарь — шаг без формы, но строка есть
    assert steps[2] == {'text': '42', 'lexical': 'b_tool', 'lexical_score': None, 'reranker': None,
                        'reranker_score': None, 'reranker_none': False, 'affinity_moved': True}


def test_saved_recipe_without_title_is_dropped():
    """Сохранённый рецепт без заголовка в журнал не идёт; `id` годится вместо `title`."""
    journal.tool_find_journal_flat('первый запрос', [], saved_recipe={'similarity': 0.5})
    journal.tool_find_journal_flat('второй запрос', [], saved_recipe={'id': 'r-1', 'similarity': None})
    journal.tool_find_journal_flat('третий запрос', [], saved_recipe='мусор')

    saved = [record['saved_recipe'] for record in journal.tool_find_journal_load()]

    assert saved == [None, {'title': 'r-1', 'similarity': None}, None]


def test_tool_usage_off_writes_nothing(monkeypatch):
    """Замер (`TOOL_USAGE_OFF=1`): журнал не пишется вовсе — ни цепочка, ни плоский поиск."""
    monkeypatch.setenv(journal.TOOL_FIND_JOURNAL_OFF_ENV, '1')

    assert not journal.tool_find_journal_chain('запрос', {'steps': []})
    assert not journal.tool_find_journal_flat('запрос', [{'name': 'db_query'}])


def test_records_append_in_order_not_replace(tmp_path):
    """Два поиска — две строки в порядке дописывания: файл не перезаписывается."""
    journal.tool_find_journal_flat('первый', [])
    journal.tool_find_journal_flat('второй', [])

    queries = [record['query'] for record in journal.tool_find_journal_load()]

    assert queries == ['первый', 'второй']
    assert len((tmp_path / RECIPES).read_text(encoding='utf-8').splitlines()) == 2


def test_journal_file_is_private(tmp_path):
    """Файл журнала — 0600: в нём запросы и пути человека, чужому читать их не нужно."""
    journal.tool_find_journal_flat('приватный запрос', [])

    assert stat.S_IMODE((tmp_path / RECIPES).stat().st_mode) == 0o600


def test_write_failure_is_silent_not_fatal(tmp_path):
    """Путь занят каталогом: запись не случается, но и выброса нет — показ не держит ход."""
    assert not journal.tool_find_journal_flat('запрос', [], path=tmp_path)
    assert not journal.tool_find_journal_add('запрос', journal.TOOL_FIND_JOURNAL_KIND_FLAT, [], path=tmp_path)


def test_load_filters_by_session_and_time(monkeypatch):
    """Чтение: фильтр по сессии и по времени — своё и новое, остальное мимо."""
    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'a')
    journal.tool_find_journal_flat('запрос первой', [])
    first = journal.tool_find_journal_load()[0]['t']

    monkeypatch.setenv('CLAUDE_CODE_SESSION_ID', 'b')
    journal.tool_find_journal_flat('запрос второй', [])
    second = journal.tool_find_journal_load()[-1]['t']

    assert second > first                                # время записи растёт: фильтру есть что отсеять
    assert [record['query'] for record in journal.tool_find_journal_load(session='a')] == ['запрос первой']
    assert [record['query'] for record in journal.tool_find_journal_load(session='b')] == ['запрос второй']
    assert [record['query'] for record in journal.tool_find_journal_load(since=first)] == ['запрос второй']
    assert journal.tool_find_journal_load(since=second) == []
    assert len(journal.tool_find_journal_load()) == 2    # без фильтров — все и по порядку


def test_load_skips_garbage_lines_and_missing_file(tmp_path):
    """Журнал — чужой файл: мусор в строках мимо, битого пути — пустой список, а не выброс."""
    (tmp_path / RECIPES).write_text(
        '{"t": 1, "query": "живая"}\nне json\n[1, 2]\n\n{"query": "без времени"}\n', encoding='utf-8')

    assert journal.tool_find_journal_load() == [{'t': 1, 'query': 'живая'}]
    assert journal.tool_find_journal_load(path=tmp_path / 'нет-файла.jsonl') == []


def test_flat_cli_writes_a_flat_record(monkeypatch):
    """Плоский вход (`--flat`) оставляет запись сам: вид `flat`, запрос, верх находок, реранкер выключен."""
    monkeypatch.setenv(tf_module.TOOL_FIND_ROOTS_ENV, str(_project(Path.cwd())))

    tf_module.main(['разовый', 'запрос', 'к', 'базе', '--flat'])

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_FLAT
    assert record['query'] == 'разовый запрос к базе'
    step, = record['steps']

    assert step['text'] == 'разовый запрос к базе' and step['lexical'] == 'db_query'
    assert step['reranker'] is None and step['reranker_score'] is None   # реранкер выключен замером
    assert record['saved_recipe'] is None                                # рецепт в проекте не найден


def test_chain_cli_writes_a_chain_record(monkeypatch):
    """Многошаговый запрос — запись цепочки: по шагу на каждый шаг, порядок шагов как в выдаче."""
    monkeypatch.setenv(tf_module.TOOL_FIND_ROOTS_ENV, str(_project(Path.cwd())))

    tf_module.main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль'])

    record, = journal.tool_find_journal_load()

    assert record['kind'] == journal.TOOL_FIND_JOURNAL_KIND_CHAIN
    assert [step['text'] for step in record['steps']] == ['разовый запрос к базе', 'открыть консоль']
    assert record['steps'][0]['lexical'] == 'db_query'      # шаг взял верх своего проекта
    assert all(step['lexical'] for step in record['steps'])   # каждый шаг выбрал инструмент


def test_project_entry_writes_a_record_per_show(monkeypatch):
    """Проектный вход пишет журнал сам и на цепочку, и на `--flat`: по записи на показ."""
    _project(Path.cwd())

    class AcmeFind(project_module.ToolFindProject):
        """Проектный вход теста: корни — временный проект, запуск — как у `bin/cai find`."""

        def roots(self) -> list:
            return [str(Path.cwd() / 'proj' / 'src')]

        def entry(self) -> str:
            return 'bin/cai find'

    AcmeFind().main(['разовый', 'запрос', 'к', 'базе', 'потом', 'открыть', 'консоль'])
    AcmeFind().main(['разовый', 'запрос', 'к', 'базе', '--flat'])

    kinds = [record['kind'] for record in journal.tool_find_journal_load()]

    assert kinds == [journal.TOOL_FIND_JOURNAL_KIND_CHAIN, journal.TOOL_FIND_JOURNAL_KIND_FLAT]
    assert all(record['steps'] for record in journal.tool_find_journal_load())


# ── детали реализации: ниже публичных (code_rules.md, §3) ──

def _project(base: Path) -> Path:
    """Каталог проекта с `src/` и докстрингами под запросы тестов: опись мала, поиск быстр."""
    for where, text in (
            ('src/db_/db_query.py', 'def db_query(sql):\n    """Разовый запрос к базе."""\n'),
            ('src/ci_/acme_ci_which.py',
             'def acme_ci_which(repo):\n    """Показать, какой CI собирает этот репозиторий."""\n'),
            ('src/browser_/browser_open.py', 'def browser_open(url):\n    """Открыть страницу в браузере."""\n'),
            ('bin/cai', '#!/bin/sh\n')):
        path = base / 'proj' / where
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    (base / 'proj' / '.git').mkdir()

    return base / 'proj' / 'src'