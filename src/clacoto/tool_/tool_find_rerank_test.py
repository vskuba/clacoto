"""Tests of the `tool_find` reranker line: format, candidates, switches, failures (no network).

The reranker service is a stand-in: the module's `ai_llm_rerank` and `ai_llm_rerank_enabled` are
replaced by the fixture — what is checked here is what the line does with the service answer and
that it does not reorder the step output, not the HTTP of the service itself. The order of the
lexical output is a contract: the reranker line is always an add-on under the finished output.
"""
import pytest

import clacoto.tool_.tool_find_rerank as rerank_module
from clacoto.tool_.tool_find import TOOL_FIND_LIMIT, TOOL_FIND_ROOTS_ENV
from clacoto.tool_.tool_find_rerank import (TOOL_FIND_RERANK_ENV, TOOL_FIND_RERANK_LEX_TOP,
                                    tool_find_rerank_best, tool_find_rerank_candidates,
                                    tool_find_rerank_doc, tool_find_rerank_line,
                                    tool_find_rerank_lines)
import clacoto.tool_.tool_find_project as base_module
from clacoto.tool_.tool_find_project import ToolFindProject
from clacoto.tool_.tool_find_steps import tool_find_steps_text


@pytest.fixture
def rerank(monkeypatch):
    """A stand-in reranker: descending scores by the candidate order, the calls are remembered."""
    calls = []

    def fake(query, texts, top_n=None):
        calls.append({'query': query, 'texts': list(texts), 'top_n': top_n})
        count = min(top_n or len(texts), len(texts))
        return [(index, 0.9 - 0.1 * index) for index in range(count)]

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', fake)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)
    monkeypatch.delenv(TOOL_FIND_RERANK_ENV, raising=False)
    return calls


# ————— document format and candidates —————


def test_doc_is_qualified_name_summary_and_phrases():
    """The candidate document — "address:name. the first docstring line. Search: …" (the benchmark format)."""
    record = {'where': 'tool_/x.py', 'name': 'foo', 'summary': 'first line',
              'search': 'a, b'}
    assert tool_find_rerank_doc(record) == 'tool_/x.py:foo. first line. Search: a, b'


def test_doc_without_optional_fields_keeps_just_the_name():
    """A project find without `where` and a description — the document does not fall and does not go empty."""
    assert tool_find_rerank_doc({'name': 'acme_find'}) == 'acme_find'


def test_candidates_dedup_by_name_and_lexical_top_first():
    """The candidates: the top ten lexical, the semantic ones appended, name duplicates thrown away."""
    lexical = [_rec(f'lex_{index}') for index in range(TOOL_FIND_RERANK_LEX_TOP + 3)]
    semantic = [_rec('lex_2'), _rec('sem_1')]

    candidates = tool_find_rerank_candidates(lexical, semantic)

    names = [record['name'] for record in candidates]
    assert names[:TOOL_FIND_RERANK_LEX_TOP] == [f'lex_{index}' for index in range(TOOL_FIND_RERANK_LEX_TOP)]
    assert 'sem_1' in names and names.count('lex_2') == 1          # duplicate thrown away
    assert names.index('sem_1') > names.index('lex_0')             # lexical first


# ————— best choice and the printed line —————


def test_best_returns_scored_pairs_and_passes_step_query(rerank):
    """The best is the first pair (record, score); the service gets the step text and the top `limit`."""
    lexical = [_rec('first'), _rec('second')]

    best = tool_find_rerank_best('step text', lexical, limit=2)

    assert [record['name'] for record, _ in best] == ['first', 'second']
    assert all(isinstance(score, float) for _, score in best)
    assert rerank[0]['query'] == 'step text' and rerank[0]['top_n'] == 2


def test_line_shows_score_and_agreement_marker(rerank):
    """The line — "best (reranker): address:name (score X.XX)"; the best = the first line — with the marker."""
    lexical = [_rec('first', where='ns_/first.py')]

    line = tool_find_rerank_line('query', lexical, [])

    assert line == ('  best (reranker): ns_/first.py:first  (score 0.90)'
                    '  = matches the first line')


def test_line_without_marker_when_best_differs(rerank, monkeypatch):
    """The best is not the first line — the "matches" marker is not set; a score below the threshold — the "none" line."""
    lexical = [_rec('first'), _rec('second')]

    def fake(query, texts, top_n=None):
        return [(1, 0.55)]                                          # better — the second find

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', fake)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)

    line = tool_find_rerank_line('query', lexical, [])
    assert line == '  best (reranker): ns_/second.py:second  (score 0.55)'

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank',
                        lambda query, texts, top_n=None: [(0, 0.1)])  # noise below the threshold
    assert tool_find_rerank_line('query', lexical, []) == (
        '  best (reranker): no suitable tool  (best score 0.10)')


def test_kill_switch_makes_no_calls(monkeypatch):
    """`TOOL_FIND_RERANK=0` — no service call, no line; a switched-off service — the same silence."""
    calls = []
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank',
                        lambda query, texts, top_n=None: calls.append(query) or [(0, 0.9)])
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: True)
    monkeypatch.setenv(TOOL_FIND_RERANK_ENV, '0')

    lexical = [_rec('first')]
    assert tool_find_rerank_best('query', lexical) == []
    assert tool_find_rerank_line('query', lexical, []) == ''
    assert tool_find_rerank_lines([('one', lexical, []), ('two', lexical, [])]) == ['', '']
    assert calls == []

    monkeypatch.delenv(TOOL_FIND_RERANK_ENV)
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank_enabled', lambda: False)
    assert tool_find_rerank_best('query', lexical) == []
    assert calls == []


def test_service_down_hides_line(rerank, monkeypatch):
    """The service answered `None` (no address set, the service is down) — no line, the output untouched."""
    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', lambda query, texts, top_n=None: None)

    assert tool_find_rerank_best('query', [_rec('first')]) == []
    assert tool_find_rerank_line('query', [_rec('first')], []) == ''


def test_empty_candidates_make_no_calls(rerank):
    """An empty step output — the reranker is not called at all."""
    assert tool_find_rerank_best('query', [], []) == []
    assert tool_find_rerank_line('query', [], []) == ''
    assert rerank == []


def test_failure_hides_line_with_one_stderr(rerank, monkeypatch, capsys):
    """Any failure — the line is silently skipped, one debug line in stderr."""
    def boom(query, texts, top_n=None):
        raise RuntimeError('service fell')

    monkeypatch.setattr(rerank_module, 'ai_llm_rerank', boom)

    assert tool_find_rerank_line('query', [_rec('first')], []) == ''
    assert 'reranker' in capsys.readouterr().err


def test_steps_text_prints_rerank_line_per_step(rerank, monkeypatch):
    """Under each chain step — its own reranker line; the service gets the step text, not the task."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')

    text = tool_find_steps_text(_steps_result(), query='check pods, then count errors')

    assert text.count('best (reranker):') == 2
    assert [call['query'] for call in rerank] == ['check pods', 'count errors again']
    assert all('check pods, then count errors' != call['query'] for call in rerank)


def test_steps_text_without_rerank_is_the_old_output(rerank, monkeypatch):
    """The line is an add-on: the output without it is byte for byte as without the reranker (the order is not reordered)."""
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    with_rerank = tool_find_steps_text(_steps_result(), query='task').splitlines()

    monkeypatch.setenv(TOOL_FIND_RERANK_ENV, '0')
    without = tool_find_steps_text(_steps_result(), query='task').splitlines()

    assert [line for line in with_rerank if 'best (reranker)' not in line] == without


def test_lines_parallel_keeps_order_and_length(rerank):
    """A thread pool over the steps: as many lines as items, the order kept."""
    items = [(f'step {index}', [_rec(f'hit_{index}')], []) for index in range(3)]

    lines = tool_find_rerank_lines(items)

    assert len(lines) == 3
    assert all('best (reranker)' in line for line in lines)
    assert [call['query'] for call in sorted(rerank, key=lambda call: call['query'])] == \
           ['step 0', 'step 1', 'step 2']


def test_project_flat_prints_rerank_line(rerank, monkeypatch, tmp_path, capsys):
    """The flat project output — with the reranker line under the semantic block; the order untouched."""
    monkeypatch.delenv(TOOL_FIND_ROOTS_ENV, raising=False)
    monkeypatch.setenv('TOOL_FIND_SEMANTIC', '0')
    monkeypatch.chdir(tmp_path)

    shared = [_shared_hit('db_query', 'db_/db_query.py'), _shared_hit('ns_thing', 'ns_/ns_thing.py')]

    def fake(query, limit=TOOL_FIND_LIMIT, roots=None, **fields):
        return [dict(hit) for hit in shared]

    monkeypatch.setattr(base_module, 'tool_find', fake)

    _Finder([tmp_path]).main(['which query'])

    out = capsys.readouterr().out
    assert 'best (reranker):' in out
    assert out.index('db_query') < out.index('best (reranker)')   # the line — under the output
    assert rerank[0]['query'] == 'which query'


def test_imports_without_httpx_and_stays_off():
    """The hooks' system python3 without httpx: the module imports, the reranker is off."""
    import subprocess, sys, textwrap
    from pathlib import Path
    floor = Path(__file__).resolve().parents[1]      # src/clacoto — the bare floor, by place not cwd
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
    got = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, cwd=floor,
                         env={'PYTHONPATH': str(floor), 'PATH': '/usr/bin:/bin', 'HOME': '/tmp'})
    assert got.returncode == 0, got.stderr[-600:]
    assert got.stdout.split() == ['False', 'True']


def _rec(name, where='', kind='func', coverage=0.9, weight=7.0, summary='', search=''):
    """A record in the `tool_find` record shape: the needed fields, without the rest of the catalog."""
    return {'kind': kind, 'where': where or f'ns_/{name}.py', 'name': name,
            'summary': summary or f'About function {name}', 'text': '', 'search': search,
            'cli': False, 'coverage': coverage, 'weight': weight}


# ————— the line under the chain steps —————


def _steps_result():
    """Two chain steps: both have finds, the second one — a "more" case."""
    return {'steps': [
        {'text': 'check pods | check pods after rollout', 'seen': 2,
         'variants': ['check pods', 'check pods after rollout'],
         'found': [_rec('pods_check'), _rec('pods_check', where='docs/pods_check.md',
                                            kind='topic')],
         'weak': False, 'moved': False},
        {'text': 'count errors again', 'seen': 1,
         'variants': ['count errors again'],
         'found': [_rec('errors_count')], 'weak': True, 'moved': False},
    ]}


# ————— the line under the flat project output —————


class _Finder(ToolFindProject):
    """A stand-in project: the roots are set, the entry — a string, its own finds are none."""

    def __init__(self, roots):
        self._roots = list(roots)

    def roots(self):
        return self._roots

    def entry(self):
        return 'bin/proj find'


def _shared_hit(name, where, weight=3.0):
    """A shared-layer find — the full record `tool_find()` hands out (`kind` is required)."""
    return {'kind': 'func', 'where': where, 'name': name, 'summary': f'About function {name}',
            'text': '', 'search': '', 'cli': False, 'line': 1,
            'score': weight, 'coverage': 1.0, 'weight': weight}
