"""`function_pace` tests: rate-limit recognition, waits and the checkpoint — offline.

The clock and the jitter are fakes: the pauses are measured by a list, not by time, the exponent
and `Retry-After` are checked exactly to the second. No network, no files except tmp_path.
"""
import json

import pytest

import clacoto_tools.function_.function_pace as pace
from clacoto_tools.function_.function_pace import function_pace_rate, function_pace_run


@pytest.fixture
def clock(monkeypatch):
    """The pauses are collected into a list, the jitter is always zero — the pauses are exact."""
    sleeps = []

    class _T:
        @staticmethod
        def sleep(seconds):
            sleeps.append(seconds)

    class _R:
        @staticmethod
        def uniform(a, b):
            return 0.0

    monkeypatch.setattr(pace, 'time', _T)
    monkeypatch.setattr(pace, 'random', _R)
    return sleeps


# ————— rate-limit recognition —————

def test_rate_recognizes_429_under_any_status_key():
    """The code 429 in code/status/status_code — a limit, retry_after is passed through as is."""
    for key in ('code', 'status', 'status_code'):
        assert function_pace_rate({'ok': False, key: 429, 'retry_after': 30}) == (True, 30), key
    assert function_pace_rate({'status_code': '429'})[0] is True  # a string code


def test_rate_error_text_recognized_only_with_failure_flag():
    """A text mark is caught only when the call itself said it failed."""
    assert function_pace_rate({'ok': False, 'error': 'Too Many Requests'})[0] is True
    assert function_pace_rate({'success': False, 'error': 'rate_limit hit'})[0] is True
    assert function_pace_rate({'ok': False, 'message': 'превышен лимит запросов'})[0] is True
    assert function_pace_rate({'ok': False, 'error': 'not found'}) == (False, None)


def test_rate_dict_without_failure_flag_is_not_limited():
    """The mark is there, but the call did not declare a failure — we do not invent a limit."""
    assert function_pace_rate({'error': '429 rate limit'}) == (False, None)


def test_rate_non_dict_result_is_never_limited():
    """Non-dict answers the classifier does not parse."""
    for value in (None, 'HTTP 429', ['429'], 429):
        assert function_pace_rate(value) == (False, None)


def test_rate_exception_status_and_retry_after_from_headers():
    """status_code (requests) and status (aiohttp) plus Retry-After in seconds."""
    exc = Exception('quota'); exc.status_code = 429
    exc.response = _Resp({'Retry-After': '30'})
    assert function_pace_rate(exc=exc) == (True, 30.0)
    other = Exception('quota'); other.status = 429          # without status_code
    other.response = object()                              # and without headers
    assert function_pace_rate(exc=other) == (True, None)


def test_rate_exception_without_status_recognized_by_text():
    """An exception without a status is recognized by the text; an unrelated trouble — not a limit."""
    assert function_pace_rate(exc=Exception('Rate limit exceeded'))[0] is True
    assert function_pace_rate(exc=Exception('HTTP 429 Too Many Requests'))[0] is True
    assert function_pace_rate(exc=RuntimeError('disk full')) == (False, None)


def test_rate_exception_http_date_retry_after_is_graceful():
    """An HTTP-date in Retry-After is legal; the classifier must return None, not crumble."""
    exc = Exception('slow down'); exc.status_code = 429
    exc.response = _Resp({'Retry-After': 'Fri, 31 Dec 1999 23:59:59 GMT'})
    assert function_pace_rate(exc=exc) == (True, None)


# ————— the runner: the walk and the pauses —————

def test_run_happy_path_paces_between_items_not_after_last(clock):
    """All items pass in order, the pause — between, but not after the last."""
    seen = []

    def fn(item):
        seen.append(item)
        return {'ok': True, 'got': item}

    got = function_pace_run(['a', 'b', 'c'], fn, every=1.5, jitter=0.4)
    assert seen == ['a', 'b', 'c']
    assert got['ok'] is True and got['done'] == 3 and got['resumed'] == 0
    assert got['rows'][0] == {'index': 0, 'item': 'a', 'tries': 1,
                              'result': {'ok': True, 'got': 'a'}}
    assert [r['index'] for r in got['rows']] == [0, 1, 2]
    assert clock == [1.5, 1.5]  # two pauses for three items


def test_run_empty_items_is_clean_noop(clock):
    """An empty batch — empty rows, ok and not a single pause."""
    assert function_pace_run([], lambda i: None) == \
        {'ok': True, 'done': 0, 'resumed': 0, 'rows': []}
    assert clock == []


def test_run_failure_dict_lands_in_error_not_result(clock):
    """A failure without a limit mark: the dict goes into error, the batch ok — False."""
    def fn(item):
        return {'ok': False, 'error': 'bad item'} if item == 'b' else {'ok': True}

    got = function_pace_run(['a', 'b'], fn, every=0)
    assert got['ok'] is False
    assert 'result' in got['rows'][0]
    assert got['rows'][1]['error'] == {'ok': False, 'error': 'bad item'}
    assert 'result' not in got['rows'][1]


def test_run_records_plain_exception_in_row(clock):
    """An exception not looking like a limit must be visible in the row as an error."""
    def fn(item):
        if item == 'b':
            raise RuntimeError('disk full')
        return {'ok': True}

    got = function_pace_run(['a', 'b'], fn)
    assert got['ok'] is False
    assert 'error' in got['rows'][1] and 'disk full' in repr(got['rows'][1]['error'])


# ————— the runner: the waits —————

def test_run_rate_limited_element_is_retried_in_place(clock):
    """A 429 on an item — the same item again; Retry-After rules the pause."""
    seen, attempts = [], {}

    def fn(item):
        seen.append(item)
        attempts[item] = attempts.get(item, 0) + 1
        if item == 'b' and attempts[item] == 1:
            return {'ok': False, 'code': 429, 'retry_after': 7}
        return {'ok': True, 'got': item}

    got = function_pace_run(['a', 'b', 'c'], fn, every=2.0)
    assert seen == ['a', 'b', 'b', 'c']
    assert got['ok'] is True and got['done'] == 3
    assert got['rows'][1]['tries'] == 2
    # the pause a→b, the wait 7 (>= the floor 5), b→c; after c — nothing
    assert clock == [2.0, 7.0, 2.0]


def test_run_short_retry_after_uses_five_second_floor(clock):
    """The API named 2 seconds — not less than the floor of 5, otherwise the wait is wasted."""
    attempts = {}

    def fn(item):
        attempts[item] = attempts.get(item, 0) + 1
        if attempts[item] == 1:
            return {'ok': False, 'code': 429, 'retry_after': 2}
        return {'ok': True}

    assert function_pace_run(['a'], fn)['ok'] is True
    assert clock == [5.0]


def test_run_backoff_grows_exponentially_to_cap(clock):
    """Without Retry-After the pause doubles from retry_base and hits retry_cap."""
    attempts = {}

    def fn(item):
        attempts[item] = attempts.get(item, 0) + 1
        if attempts[item] <= 3:
            return {'ok': False, 'code': 429}
        return {'ok': True}

    got = function_pace_run(['x'], fn, retry_base=10, retry_cap=25)
    assert clock == [10, 20, 25]
    assert got['rows'][0]['tries'] == 4 and got['ok'] is True


def test_run_gives_up_after_retries_and_marks_row_error(clock):
    """After `retries` waits the item is broken: error in the row, the batch ok — False."""
    calls = []

    def fn(item):
        calls.append(item)
        return {'ok': False, 'code': 429}

    got = function_pace_run(['a'], fn, retries=2, retry_base=1)
    assert calls == ['a', 'a', 'a']                           # 2 waits + the check
    assert got['ok'] is False
    assert got['rows'][0]['tries'] == 3
    assert got['rows'][0]['error']['ok'] is False
    assert 'rate-limit' in got['rows'][0]['error']['error']


def test_run_retries_exception_with_429_status(clock):
    """An exception with status_code=429 — the same retry on the same item."""
    class Limited(Exception):
        status_code = 429

    attempts = {}

    def fn(item):
        attempts[item] = attempts.get(item, 0) + 1
        if attempts[item] == 1:
            raise Limited()
        return {'ok': True}

    got = function_pace_run(['a'], fn, retry_base=5)
    assert attempts['a'] == 2 and got['ok'] is True
    assert got['rows'][0]['tries'] == 2
    assert clock == [5.0]


def test_run_custom_rate_when_owns_the_decision(clock):
    """A custom classifier decides itself: its limit is waited out, the standard one — not."""
    class Throttled(Exception):
        pass

    def fn(item):
        fn.seen[item] = fn.seen.get(item, 0) + 1
        if item == 'b' and fn.seen[item] == 1:
            raise Throttled()
        return {'ok': True, 'code': 429}   # the standard classifier would count a limit — the custom one does not
    fn.seen = {}

    got = function_pace_run(['a', 'b'], fn, every=2.0, retry_base=60,
                            rate_when=lambda result, exc: (isinstance(exc, Throttled), None))
    assert fn.seen == {'a': 1, 'b': 2}
    assert got['ok'] is True
    assert clock == [2.0, 60.0]     # after b — the last item, no pause


# ————— the runner: the checkpoint —————

def test_run_resumes_from_checkpoint_and_rewrites_it(tmp_path, clock):
    """done=N present — start from the N-th, the file rewritten with the new counter."""
    cp = tmp_path / 'cp.json'
    cp.write_text(json.dumps({'done': 2}))
    seen = []

    got = function_pace_run(['a', 'b', 'c', 'd'], lambda i: seen.append(i) or {'ok': True},
                            checkpoint=str(cp))
    assert seen == ['c', 'd']
    assert got['resumed'] == 2 and got['done'] == 4
    assert [r['index'] for r in got['rows']] == [2, 3]        # the rows — only for the run
    assert json.loads(cp.read_text()) == {'done': 4}


def test_run_checkpoint_survives_interrupt(tmp_path, clock):
    """A break in the middle of the batch: the counter is already written, the continuation — from the broken one."""
    cp = tmp_path / 'cp.json'

    def fn(item):
        if item == 'c':
            raise KeyboardInterrupt('an interrupt in the middle of the batch')
        return {'ok': True}

    with pytest.raises(KeyboardInterrupt):
        function_pace_run(['a', 'b', 'c'], fn, checkpoint=str(cp))
    assert json.loads(cp.read_text()) == {'done': 2}


def test_run_resume_past_the_end_calls_nothing(tmp_path, clock):
    """done past the end of the batch — neither a call nor rows, the counter does not shrink."""
    cp = tmp_path / 'cp.json'
    cp.write_text(json.dumps({'done': 5}))
    calls = []
    got = function_pace_run(['a', 'b'], lambda i: calls.append(i), checkpoint=str(cp))
    assert calls == [] and got['rows'] == []
    assert got == {'ok': True, 'done': 5, 'resumed': 5, 'rows': []}


def test_run_broken_checkpoint_starts_from_scratch(tmp_path, clock):
    """Junk or a non-integer counter — no reason to fall: we go from zero."""
    cp = tmp_path / 'cp.json'
    for garbage in ('not json at all', json.dumps({'done': 'many'})):
        cp.write_text(garbage)
        got = function_pace_run(['a', 'b'], lambda i: {'ok': True}, checkpoint=str(cp))
        assert got['resumed'] == 0 and got['done'] == 2


def test_run_unwritable_checkpoint_does_not_break_the_run(tmp_path, clock):
    """The checkpoint — a directory: the write misses, but the batch passes whole."""
    cp = tmp_path / 'dir_cp'
    cp.mkdir()
    got = function_pace_run(['a', 'b'], lambda i: {'ok': True}, checkpoint=str(cp))
    assert got['done'] == 2 and got['ok'] is True


class _Resp:
    """A fake answer on the exception: only the Retry-After header."""

    def __init__(self, headers):
        self.headers = headers