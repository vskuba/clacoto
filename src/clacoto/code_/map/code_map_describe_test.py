"""Tests for `code_map_describe`: model answer assembly, cache and source — without live model.

The model is always a stub (`call=`): it is checked that only line-bound content survives from the answer,
that the cache saves calls, and a network failure does not poison the cache. No network, no file in the
home cache — the cache is always in `tmp_path`.
"""
import json

from clacoto.code_.map.code_map_describe import (code_map_describe, code_map_describe_check,
                                         code_map_describe_group, code_map_describe_source)


# ————— source —————

def test_source_numbers_lines_and_clamps_end(tmp_path):
    out = code_map_describe_source(_func(tmp_path, line=2, end=99))
    assert '2: b' in out and '5: e' in out and '6:' not in out      # end beyond the file end — by actual lines
    assert code_map_describe_source(_func(tmp_path, exists=False)) == ''


# ————— answer parsing —————

def test_check_needs_summary_and_a_surviving_step():
    assert code_map_describe_check('[1, 2]', 1, 5) == {}            # JSON present, no dict
    assert code_map_describe_check('{"summary": "has essence"}', 1, 5) == {}          # no steps
    assert code_map_describe_check('{"summary": "has essence", "steps": []}', 1, 5) == {}
    assert code_map_describe_check('{"summary": "  ", "steps": [{"do": "step", "kind": "read", "lines": [2]}]}',
                                   1, 5) == {}                      # empty essence — no description


def test_check_keeps_only_lines_inside_the_function_and_ints():
    raw = ('{"summary": "essence", "steps": [{"do": "step", "kind": "read", "lines": ["9", 10, "11", 12.5, 99]}]}')
    plain = code_map_describe_check(raw, 10, 14)
    assert plain['steps'][0]['lines'] == [10, 11]                   # line numbers, within the function bounds


def test_check_cleans_words_and_caps_step_count():
    steps = [{'do': f'  step {i}.  ', 'kind': 'call', 'lines': [2]} for i in range(9)]
    long = 'x' * 250
    plain = code_map_describe_check(json.dumps({'summary': long, 'steps': steps}), 1, 5)
    assert len(plain['steps']) == 7 and plain['summary'] == long[:200]
    [first] = code_map_describe_check(json.dumps({'summary': 's', 'steps': steps[:1]}), 1, 5)['steps']
    assert first['do'] == 'step 0'                                   # garbage at word edges trimmed


# ————— cache wrapper —————

def test_answer_is_asked_once_and_reused_from_cache(tmp_path):
    calls = []

    def fake(material, system):
        calls.append(material)
        return _answer()

    funcs = [_func(tmp_path)]
    cache = tmp_path / 'cache.json'
    out = code_map_describe(funcs, call=fake, cache_path=cache)
    assert out['pay']['steps'][0]['do'] == 'takes data'
    assert code_map_describe(funcs, call=fake, cache_path=cache) == out   # second time — from cache
    assert len(calls) == 1


def test_model_failure_is_not_cached_and_is_retried(tmp_path):
    calls = []

    def fake(material, system):
        calls.append(material)
        raise RuntimeError('network down')

    funcs = [_func(tmp_path)]
    cache = tmp_path / 'cache.json'
    assert code_map_describe(funcs, call=fake, cache_path=cache) == {}    # no description
    assert code_map_describe(funcs, call=fake, cache_path=cache) == {}
    assert len(calls) == 2                                                # a failure is no reason to stay silent forever


def test_junk_answer_is_cached_and_not_reasked(tmp_path):
    calls = []

    def fake(material, system):
        calls.append(material)
        return 'the model spoke in words, not json'

    funcs = [_func(tmp_path)]
    cache = tmp_path / 'cache.json'
    assert code_map_describe(funcs, call=fake, cache_path=cache) == {}
    assert code_map_describe(funcs, call=fake, cache_path=cache) == {}
    assert len(calls) == 1                                                # the cache recognizes and keeps garbage


def test_func_without_source_never_reaches_the_model(tmp_path):
    calls = []
    out = code_map_describe([_func(tmp_path, exists=False)], call=lambda *a: calls.append(1) or _answer(),
                            cache_path=tmp_path / 'cache.json')
    assert out == {} and calls == []


def test_folder_context_goes_before_the_code(tmp_path):
    calls = []
    func = _func(tmp_path)

    def fake(material, system):
        calls.append(material)
        return _answer()

    code_map_describe([func], call=fake, cache_path=tmp_path / 'c.json', contexts={func['id']: 'file X: pays'})
    assert calls[0].startswith('Context:\nfile X: pays\n\nFunction code:')


# ————— folders —————

def test_group_is_silent_without_parts():
    assert code_map_describe_group({'a': '', 'b': None}, 'file X', call=lambda *a: 'in vain') == ''


def test_group_answer_is_trimmed_and_cached(tmp_path):
    calls = []

    def fake(material, system):
        calls.append((material, system))
        return '  Essence — together because one stage.  '

    parts = {'request': 'sends', 'response': 'parses'}
    cache = tmp_path / 'folders.json'
    assert code_map_describe_group(parts, 'file X', call=fake, cache_path=cache) == 'Essence — together because one stage'
    assert code_map_describe_group(parts, 'file X', call=fake, cache_path=cache) == 'Essence — together because one stage'
    assert len(calls) == 1 and 'response: parses' in calls[0][0] and 'What it consists of' in calls[0][0]


def test_group_model_failure_gives_empty_text(tmp_path):
    def fake(material, system):
        raise RuntimeError('the model is silent')
    assert code_map_describe_group({'a': 'does'}, 'folder Y', call=fake, cache_path=tmp_path / 'c.json') == ''


def _answer(*, lines=(2, 3), do='takes data', kind='read', summary='does the job'):
    return json.dumps({'summary': summary, 'input': 'data', 'output': 'response',
                       'steps': [{'do': do, 'kind': kind, 'if': 'input present', 'lines': list(lines)}]},
                      ensure_ascii=False)


def _func(tmp_path, *, name='pay', line=1, end=5, exists=True):
    file = tmp_path / 'p.py' if exists else tmp_path / f'gone-{name}.py'
    if exists:
        file.write_text('a\nb\nc\nd\ne\n', encoding='utf-8')
    return {'id': name, 'name': name, 'cls': '', 'file': str(file), 'line': line, 'end': end}
