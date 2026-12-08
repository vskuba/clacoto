"""Тесты строки реранкера `tool_find`: формат, кандидаты, выключатели, сбои (без сети).

Сервис реранкера подменный: `ai_llm_rerank` и `ai_llm_rerank_enabled` модуля под теста
заменяются фикстурой — здесь проверяется, что строка делает с ответом сервиса и что
выдачу шагов она не переставляет, а не HTTP сервиса самого по себе. Порядок лексической
выдачи — контракт: строка реранкера всегда добавка под готовой выдачей.
"""
import pytest

import tool_.tool_find_rerank as rerank_module
from tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV
from tool_.tool_find_rerank import (TOOL_FIND_RERANK_ENV, TOOL_FIND_RERANK_LEX_TOP,
                                    tool_find_rerank_best, tool_find_rerank_candidates,
                                    tool_find_rerank_doc, tool_find_rerank_line,
                                    tool_find_rerank_lines)
import tool_.tool_find_project as base_module
from tool_.tool_find_project import ToolFindProject
from tool_.tool_find_steps import tool_find_steps_text


@pytest.fixture
def rerank(monkeypatch):
    """Подменный реранкер: убывающие оценки по порядку кандидатов, вызовы запоминаются."""
    calls = []

    def fake(query, texts, top_n=None):
        calls.append({'query': query, 'texts': list(texts), 'top_n': top_n})
        count = min(top_n or len(texts), len(texts))
        return [(index, 0.9 - 0.1 * index) for index in range(count)]

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', fake)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)
    monkeypatch.delenv(TOOL_FIND_RERANK_ENV, raising=False)
    return calls


def _rec(name, where='', kind='func', coverage=0.9, weight=7.0, summary='', search=''):
    """Запись вида записей `tool_find`: нужные поля, без остального описи."""
    return {'kind': kind, 'where': where or f'ns_/{name}.py', 'name': name,
            'summary': summary or f'О функции {name}', 'text': '', 'search': search,
            'cli': False, 'coverage': coverage, 'weight': weight}


# ————— формат документа и кандидаты —————


def test_doc_is_qualified_name_summary_and_phrases():
    """Документ кандидата — «адрес:имя. первая строка докстринга. Ищут словами: …» (формат бенчмарка)."""
    record = {'where': 'tool_/x.py', 'name': 'foo', 'summary': 'первая строка',
              'search': 'а, б'}
    assert tool_find_rerank_doc(record) == 'tool_/x.py:foo. первая строка. Ищут словами: а, б'


def test_doc_without_optional_fields_keeps_just_the_name():
    """У своей находки проекта нет `where` и опися — документ не роняется и не пустеет."""
    assert tool_find_rerank_doc({'name': 'acme_find'}) == 'acme_find'


def test_candidates_dedup_by_name_and_lexical_top_first():
    """Кандидаты: верхние десять лексики, смысловые дописываются, дубли по имени отбрасываются."""
    lexical = [_rec(f'lex_{index}') for index in range(TOOL_FIND_RERANK_LEX_TOP + 3)]
    semantic = [_rec('lex_2'), _rec('sem_1')]

    candidates = tool_find_rerank_candidates(lexical, semantic)

    names = [record['name'] for record in candidates]
    assert names[:TOOL_FIND_RERANK_LEX_TOP] == [f'lex_{index}' for index in range(TOOL_FIND_RERANK_LEX_TOP)]
    assert 'sem_1' in names and names.count('lex_2') == 1          # дубль отброшен
    assert names.index('sem_1') > names.index('lex_0')             # лексика первыми


# ————— выбор лучшего и печатная строка —————


def test_best_returns_scored_pairs_and_passes_step_query(rerank):
    """Лучший — первая пара (запись, оценка); сервису уходит текст шага и топ `limit`."""
    lexical = [_rec('first'), _rec('second')]

    best = tool_find_rerank_best('текст шага', lexical, limit=2)

    assert [record['name'] for record, _ in best] == ['first', 'second']
    assert all(isinstance(score, float) for _, score in best)
    assert rerank[0]['query'] == 'текст шага' and rerank[0]['top_n'] == 2


def test_line_shows_score_and_agreement_marker(rerank):
    """Строка — «лучшее (реранкер): адрес:имя (оценка X.XX)»; лучшее = первая строка — с пометкой."""
    lexical = [_rec('first', where='ns_/first.py')]

    line = tool_find_rerank_line('запрос', lexical, [])

    assert line == ('  лучшее (реранкер): ns_/first.py:first  (оценка 0.90)'
                    '  = совпадает с первой строкой')


def test_line_without_marker_when_best_differs(rerank, monkeypatch):
    """Лучшее не первой строкой — пометка «совпадает» не ставится; оценка ниже порога — строки нет."""
    lexical = [_rec('first'), _rec('second')]

    def fake(query, texts, top_n=None):
        return [(1, 0.55)]                                          # лучше — вторая находка

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', fake)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)

    line = tool_find_rerank_line('запрос', lexical, [])
    assert line == '  лучшее (реранкер): ns_/second.py:second  (оценка 0.55)'

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank',
                        lambda query, texts, top_n=None: [(0, 0.1)])  # шум ниже порога
    assert tool_find_rerank_line('запрос', lexical, []) == (
        '  лучшее (реранкер): нет подходящего инструмента  (лучшая оценка 0.10)')


def test_kill_switch_makes_no_calls(monkeypatch):
    """`TOOL_FIND_RERANK=0` — ни вызова сервиса, ни строки; выключенный сервис — то же молчание."""
    calls = []
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank',
                        lambda query, texts, top_n=None: calls.append(query) or [(0, 0.9)])
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)
    monkeypatch.setenv(TOOL_FIND_RERANK_ENV, '0')

    lexical = [_rec('first')]
    assert tool_find_rerank_best('запрос', lexical) == []
    assert tool_find_rerank_line('запрос', lexical, []) == ''
    assert tool_find_rerank_lines([('один', lexical, []), ('два', lexical, [])]) == ['', '']
    assert calls == []

    monkeypatch.delenv(TOOL_FIND_RERANK_ENV)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: False)
    assert tool_find_rerank_best('запрос', lexical) == []
    assert calls == []


def test_service_down_hides_line(rerank, monkeypatch):
    """Сервис ответил `None` (не задан адрес, сервис лежит) — строки нет, выдача не тронута."""
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', lambda query, texts, top_n=None: None)

    assert tool_find_rerank_best('запрос', [_rec('first')]) == []
    assert tool_find_rerank_line('запрос', [_rec('first')], []) == ''


def test_empty_candidates_make_no_calls(rerank):
    """Пустая выдача шага — реранкер не вызывается вовсе."""
    assert tool_find_rerank_best('запрос', [], []) == []
    assert tool_find_rerank_line('запрос', [], []) == ''
    assert rerank == []


def test_failure_hides_line_with_one_stderr(rerank, monkeypatch, capsys):
    """Любой сбой — строка молча пропускается, одна отладочная строка в stderr."""
    def boom(query, texts, top_n=None):
        raise RuntimeError('сервис упал')

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', boom)

    assert tool_find_rerank_line('запрос', [_rec('first')], []) == ''
    assert 'реранкер' in capsys.readouterr().err


# ————— строка под шагами цепочки —————


def _steps_result():
    """Два шага цепочки: находки есть у обоих, у второго — «ещё»."""
    return {'steps': [
        {'text': 'проверить поды | проверить поды после выкатки', 'seen': 2,
         'variants': ['проверить поды', 'проверить поды после выкатки'],
         'found': [_rec('pods_check'), _rec('pods_check', where='docs/pods_check.md',
                                            kind='topic')],
         'weak': False, 'moved': False},
        {'text': 'снова посчитать ошибки', 'seen': 1,
         'variants': ['снова посчитать ошибки'],
         'found': [_rec('errors_count')], 'weak': True, 'moved': False},
    ]}


def test_steps_text_prints_rerank_line_per_step(rerank, monkeypatch):
    """Под каждым шагом цепочки — своя строка реранкера; сервису уходит текст шага, не задача."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')

    text = tool_find_steps_text(_steps_result(), query='проверь поды, потом посчитай ошибки')

    assert text.count('лучшее (реранкер):') == 2
    assert [call['query'] for call in rerank] == ['проверить поды', 'снова посчитать ошибки']
    assert all('проверь поды, потом посчитай ошибки' != call['query'] for call in rerank)


def test_steps_text_without_rerank_is_the_old_output(rerank, monkeypatch):
    """Строка — добавка: выдача без неё байт в байт как без реранкера (порядок не переставлен)."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    with_rerank = tool_find_steps_text(_steps_result(), query='задача').splitlines()

    monkeypatch.setenv(TOOL_FIND_RERANK_ENV, '0')
    without = tool_find_steps_text(_steps_result(), query='задача').splitlines()

    assert [line for line in with_rerank if 'лучшее (реранкер)' not in line] == without


def test_lines_parallel_keeps_order_and_length(rerank):
    """Пул потоков по шагам: столько же строк, сколько элементов, порядок сохранён."""
    items = [(f'шаг {index}', [_rec(f'hit_{index}')], []) for index in range(3)]

    lines = tool_find_rerank_lines(items)

    assert len(lines) == 3
    assert all('лучшее (реранкер)' in line for line in lines)
    assert [call['query'] for call in sorted(rerank, key=lambda call: call['query'])] == \
           ['шаг 0', 'шаг 1', 'шаг 2']


# ————— строка под плоской выдачей проекта —————


class _Finder(ToolFindProject):
    """Поддельный проект: корни заданы, вход — строка, своих находок нет."""

    def __init__(self, roots):
        self._roots = list(roots)

    def roots(self):
        return self._roots

    def entry(self):
        return 'bin/proj find'


def test_project_flat_prints_rerank_line(rerank, monkeypatch, tmp_path, capsys):
    """Плоская выдача проекта — со строкой реранкера под смысловым блоком; порядок не тронут."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    monkeypatch.chdir(tmp_path)

    shared = [_shared_hit('db_query', 'db_/db_query.py'), _shared_hit('ns_thing', 'ns_/ns_thing.py')]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in shared]

    monkeypatch.setattr(base_module, 'tool_find', fake)

    _Finder([tmp_path]).main(['какой запрос'])

    out = capsys.readouterr().out
    assert 'лучшее (реранкер):' in out
    assert out.index('db_query') < out.index('лучшее (реранкер)')   # строка — под выдачей
    assert rerank[0]['query'] == 'какой запрос'


def _shared_hit(name, where, weight=3.0):
    """Находка общего слоя — полная запись, какую выдаёт `tool_find()` (`kind` обязателен)."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'О функции {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}

def test_imports_without_httpx_and_stays_off():
    """Системный python3 хуков без httpx: модуль импортируется, реранкер выключен."""
    import subprocess, sys, textwrap
    code = textwrap.dedent('''
        import builtins, sys
        real = builtins.__import__
        def no_httpx(name, *a, **k):
            if name == 'httpx' or name.startswith('httpx.'):
                raise ModuleNotFoundError("No module named 'httpx'")
            return real(name, *a, **k)
        builtins.__import__ = no_httpx
        import tool_.tool_find_rerank as m
        print(m.tool_find_rerank_enabled(), m.tool_find_rerank_line('q', [{'name': 'a'}]) == '')
    ''')
    got = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, cwd='.',
                         env={'PYTHONPATH': '.', 'PATH': '/usr/bin:/bin', 'HOME': '/tmp'})
    assert got.returncode == 0, got.stderr[-600:]
    assert got.stdout.split() == ['False', 'True']
