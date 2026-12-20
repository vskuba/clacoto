"""Tests of the run parser `browser_scenario_trace` — offline, no database.

The database is substituted in both places the module goes to it; what gets checked is the parsing
of the JSON columns and the trace's human-readable lines — the thing the module exists for:
to read a run by eye, without parsing `extract` with a manual urldecode.
"""
import asyncio
import json

import pytest

import clacoto_tools.browser.scenario.browser_scenario_trace as trace
import clacoto_tools.mysql_.mysql_ as mysql_mod


# ————— the pure parsers —————

def test_json_column_arrives_either_way():
    """A column is sometimes a string, a structure, or emptiness — the parsing falls on no kind."""
    assert trace._json_load('[1, 2]', []) == [1, 2]
    assert trace._json_load({'a': 1}, {}) == {'a': 1}
    assert trace._json_load(None, []) == []
    assert trace._json_load('', {}) == {}
    assert trace._json_load('not json', []) == []


def test_short_caps_with_the_ellipsis():
    assert trace._short('exactly_10', 10) == 'exactly_10'
    assert trace._short('abcdefghij', 4) == 'abcd…'


def test_oneline_keeps_only_the_first_line():
    """Playwright's Call log — dozens of lines: into the trace goes the first one, it is the essence."""
    assert trace._oneline('Timeout 30000ms exceeded\nCall log:\n  - navigating') == \
        'Timeout 30000ms exceeded'
    assert trace._oneline('   \n ') == ''
    assert trace._oneline('x' * 201) == 'x' * 200 + '…'


def test_body_fields_decode_the_shapes_a_form_can_send():
    """A POST payload — urlencoded, JSON, or junk: each kind reads by itself."""
    assert trace._body_fields('') == {}
    assert trace._body_fields('phone=%2B38097%20337&x=') == {
        'phone': '+38097 337', 'x': ''}
    assert trace._body_fields('{"id": 7, "ok": true}') == {'id': '7', 'ok': 'True'}
    assert trace._body_fields('{broken') == {'<json>': '{broken'}
    assert trace._body_fields('&') == {'<body>': '&'}


def test_trace_text_header_and_step_marks():
    """The heading answers "what, the outcome, where it stalled"; a step is marked ok or !! and lives by its own line."""
    got = {'run': _row(), 'trace': [
        {'index': 1, 'action': 'goto', 'target': 'https://x', 'ok': True, 'value': '', 'ms': 5},
        {'index': 2, 'action': 'click', 'target': '.go', 'ok': True, 'value': 'sent', 'ms': 40},
    ], 'extract': {}}
    lines = trace.browser_scenario_trace_text(got)

    assert lines[0] == 'run 7  "order"  ok  step 0  1234 ms  2025-06-12 10:47:56'
    assert lines[1] == 'ok   1  goto https://x  [5 ms]'
    assert lines[2] == 'ok   2  click .go  → sent  [40 ms]'


def test_trace_text_shows_the_failure_at_the_head_and_the_step():
    """A refusal is visible twice: as the outcome in the heading and at the step where all stalled."""
    got = {'run': _row(status='error', step_no=2, error='no x\nCall log:\n  ...'),
           'trace': [{'index': 1, 'action': 'fill', 'target': '.f', 'ok': True, 'ms': 1},
                     {'index': 2, 'action': 'click', 'target': '.go', 'ok': False,
                      'error': 'Timeout 30000ms exceeded\nCall log:', 'ms': 30000}],
           'extract': {}}
    lines = trace.browser_scenario_trace_text(got)

    assert lines[1] == 'ERROR: no x'
    assert lines[3] == '!!   2  click .go  [30000 ms] — Timeout 30000ms exceeded'


def test_trace_text_decodes_the_network_extract():
    """`net_dump` in the journal is percent mush; in the trace it reads as form fields."""
    got = {'run': _row(), 'trace': [], 'extract': {'net': [
        {'status': 200, 'method': 'POST', 'url': 'https://x/order?a=1',
         'body': 'phone=%2B38097&x='},
    ]}}
    lines = trace.browser_scenario_trace_text(got)

    assert lines[1] == 'NET "net":'
    assert lines[2] == '  200  POST https://x/order?a=1'
    assert lines[3] == '      phone = +38097'
    assert lines[4] == '      x = '


def test_trace_text_prints_collected_values_as_one_line():
    """The collected is usually one line per name; a list without urls — also one line."""
    got = {'run': _row(), 'trace': [],
           'extract': {'title': 'Hello', 'rows': [{'a': 1}]}}
    lines = trace.browser_scenario_trace_text(got)

    assert lines[1] == 'COLLECTED "title": Hello'
    assert lines[2] == "COLLECTED \"rows\": [{'a': 1}]"


# ————— sampling a run —————

def test_trace_takes_the_last_run_of_the_scenario(monkeypatch):
    """Without a number they take the scenario's last run — with a limit of one row."""
    seen = {}

    async def runs(scenario_id=0, limit=0, **kw):
        seen.update(scenario_id=scenario_id, limit=limit)

        return [{'id': 5, 'trace': '[{"index": 1}]', 'extract': None}]

    monkeypatch.setattr(trace, 'browser_scenario_runs', runs)
    got = asyncio.run(trace.browser_scenario_trace(scenario_id=3))

    assert seen == {'scenario_id': 3, 'limit': 1}
    assert got['run']['id'] == 5 and got['trace'] == [{'index': 1}]
    assert got['extract'] == {}, 'an empty column — an empty dict, not a fall'


def test_trace_by_number_asks_the_base_once(monkeypatch):
    """An old run — by number as a row: it could already fail to fit any limit."""
    db = _Db({'id': 42, 'trace': 'broken json', 'extract': '{"a": 1}'})
    monkeypatch.setattr(mysql_mod, 'mysql_get_db_async', lambda: db)
    got = asyncio.run(trace.browser_scenario_trace(run_id=42))

    assert 'WHERE r.id = %s' in db.queries[0][0] and db.queries[0][1] == (42,)
    assert got['trace'] == [] and got['extract'] == {'a': 1}


def test_trace_without_the_run_raises(monkeypatch):
    async def none(scenario_id=0, limit=0, **kw):
        return []

    monkeypatch.setattr(trace, 'browser_scenario_runs', none)
    with pytest.raises(KeyError, match='scenario 3'):
        asyncio.run(trace.browser_scenario_trace(scenario_id=3))

    monkeypatch.setattr(mysql_mod, 'mysql_get_db_async', lambda: _Db(None))
    with pytest.raises(KeyError, match='no run 9'):
        asyncio.run(trace.browser_scenario_trace(run_id=9))


class _Db:
    """A fictitious connection: it remembers the query, answers with one row."""

    def __init__(self, row=None):
        self.queries = []
        self.row = row

    async def execute(self, query, params=()):
        self.queries.append((query, tuple(params)))

    async def fetchone(self):
        return self.row

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


# ————— the trace's lines —————

def _row(**kw):
    row = {'id': 7, 'scenario_name': 'order', 'status': 'ok', 'step_no': 0,
           'duration_ms': 1234, 'created_at': '2025-06-12 10:47:56', 'error': ''}
    row.update(kw)

    return row
