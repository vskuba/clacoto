"""Tests of the core retro signal store: content-hash dedupe, rows and decisions ingestion.

Search: retro signal store tests, retro signals into decisions, retro block dedupe tests.
"""
import json

from clacoto.clacoto.clacoto_retro import CLACOTO_RETRO_KEYS, clacoto_retro_parse
from clacoto.tool_ import tool_retro_signal as S
from clacoto.tool_ import tool_usage_decisions as D






def test_add_stores_once_and_dedupes_by_content_hash():
    """The same normalized retro delivered twice lands once; the record keeps session and project."""
    retro = _full()
    assert S.tool_retro_signal_add(retro, session='s1', project='proj', ts=1000) is True
    assert S.tool_retro_signal_add(retro, session='s2', project='other', ts=2000) is False
    records = S.tool_retro_signal_records()
    assert len(records) == 1
    assert records[0]['schema'] == S.TOOL_RETRO_SIGNAL_SCHEMA
    assert records[0]['session'] == 's1' and records[0]['project'] == 'proj'
    assert records[0]['ts'] == 1000.0
    assert S.tool_retro_signal_hash(retro) == S.tool_retro_signal_hash(_full())


def test_rows_map_every_kind_and_keep_identity():
    """All five retro kinds become decision signals; suggestions are strings and never crash."""
    S.tool_retro_signal_add(_full(), session='s1', project='proj', ts=1000)
    rows = S.tool_retro_signal_rows()
    assert [row['kind'] for row in rows] == ['searched_not_found', 'hand_written', 'hook_block',
                                             'time_sink', 'suggestion']
    assert all(row['source'] == 'retro' and row['session'] == 's1'
               and row['project'] == 'proj' and row['card'] == 's1' for row in rows)
    miss = rows[0]
    assert miss['what'] == 'retry payment' and miss['note'] == 'hand wrote it'
    assert miss['proposed'] == {'name': 'payment_retry', 'namespace': 'pay_',
                                'scope': 'project'}
    assert rows[2]['what'] == 'find_first'
    assert rows[2]['note'] == 'no search; ran cct find'
    assert rows[3]['minutes'] == 25.0
    assert rows[4]['what'] == 'add a fleet tool'


def test_old_stored_row_with_gate_blocks_reads_as_hook_block():
    """A stored row written before the rename keeps `gate_blocks` / `gate` and reads as `hook_block`."""
    record = {'schema': S.TOOL_RETRO_SIGNAL_SCHEMA, 'key': 'old-row', 'ts': 1000.0,
              'session': 's1', 'project': 'proj',
              'items': {'searched_not_found': [], 'hand_written': [],
                        'gate_blocks': [{'gate': 'find_first', 'why': 'no search',
                                         'resolved': 'ran cct find'}],
                        'time_sinks': [], 'suggestions': []}}
    path = S.tool_retro_signal_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(record) + '\n')
    rows = S.tool_retro_signal_rows()
    assert len(rows) == 1
    assert rows[0]['kind'] == 'hook_block' and rows[0]['what'] == 'find_first'
    assert rows[0]['note'] == 'no search; ran cct find'


def test_empty_items_and_empty_intents_feed_nothing():
    """An empty retro or items with no intent add no signal rows."""
    S.tool_retro_signal_add(_block(), session='s', project='p', ts=1)
    assert S.tool_retro_signal_rows() == []
    S.tool_retro_signal_add(_block(searched_not_found=[{'query': '  '}],
                                   hand_written=[{'what': ''}], suggestions=['', '  ']),
                            session='s', project='p', ts=2)
    assert S.tool_retro_signal_rows() == []


def test_time_sink_with_no_what_is_kept():
    """The layer accepts a time sink with no intent text; its minutes still count."""
    S.tool_retro_signal_add(_block(time_sinks=[{'what': '', 'minutes': 10}]),
                            session='s', project='p', ts=1)
    row = S.tool_retro_signal_rows()[0]
    assert row['kind'] == 'time_sink' and row['what'] == '' and row['minutes'] == 10.0


def test_records_skip_a_broken_line_and_a_non_dict():
    """A broken JSONL line is skipped; a non-dict input adds nothing."""
    assert S.tool_retro_signal_add(_full(), session='s', project='p', ts=1) is True
    assert S.tool_retro_signal_add('not a dict') is False
    with open(S.tool_retro_signal_path(), 'a', encoding='utf-8') as handle:
        handle.write('{not json}\n')
    assert len(S.tool_retro_signal_records()) == 1


def test_decisions_gather_includes_the_core_store_once(monkeypatch):
    """The decisions gather always adds the core retro store beside extension providers."""
    S.tool_retro_signal_add(_full(), session='s1', project='proj', ts=1000)
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.'
                        'clacoto_extensions_usage_signal_providers', lambda: [])
    monkeypatch.setattr(D, '_gather_signals_harness', lambda seen: ([], []))
    rows, report = D._gather_signals()
    assert [row['kind'] for row in rows] == ['searched_not_found', 'hand_written', 'hook_block',
                                             'time_sink', 'suggestion']
    assert any(row['name'] == 'retro' and row['rows'] == 5 for row in report)


def test_decisions_dedupe_a_row_named_twice(monkeypatch):
    """The core store and an extension naming one identical row are counted once."""
    S.tool_retro_signal_add(_full(), session='s1', project='proj', ts=1000)
    rows = S.tool_retro_signal_rows()
    provider = {'name': 'fake', 'mode': 'entry point', 'ref': 'x:y',
                'call': lambda: [dict(row) for row in rows]}
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.'
                        'clacoto_extensions_usage_signal_providers', lambda: [provider])
    gathered, _report = D._gather_signals()
    assert len(gathered) == 5


def test_all_records_merges_core_and_extension_sources_once(monkeypatch):
    """The report feed is the core store plus `clacoto_retro_sources`, each exact row once."""
    S.tool_retro_signal_add(_full(), session='s1', project='proj', ts=1000)
    ext = {'ts': 2000.0, 'project': '/u/proj-b', 'card': 'c1', 'session': '',
           'source': 'card', 'items': {'searched_not_found': ['merge registers'], 'suggestions': []}}
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_retro_sources',
                        lambda window: [ext, dict(ext)])
    records = S.tool_retro_signal_all_records({'days': 30})
    assert len(records) == 2
    assert {str(one.get('source') or '') for one in records} >= {'card'}
    assert any(one.get('key') for one in records) and any(one.get('card') == 'c1' for one in records)


def test_all_records_failure_soft_source_keeps_core_store(monkeypatch):
    """A throwing extension seam never hides the core retro records."""
    S.tool_retro_signal_add(_full(), session='s1', project='proj', ts=1000)
    def _boom(window):
        raise RuntimeError('source down')
    monkeypatch.setattr('clacoto.clacoto.clacoto_stats_sections.clacoto_retro_sources', _boom)
    assert len(S.tool_retro_signal_all_records({})) == 1


def _block(**items):
    retro = {key: [] for key in CLACOTO_RETRO_KEYS}
    retro.update(items)
    return clacoto_retro_parse('```retro\n' + json.dumps(retro) + '\n```')


def _full():
    return _block(
        searched_not_found=[{'query': 'retry payment', 'what_i_did_instead': 'hand wrote it',
                             'proposed': {'name': 'Payment_Retry', 'namespace': 'pay_',
                                          'scope': 'project'}}],
        hand_written=[{'what': 'csv cleaner', 'where': 'scripts/x.py', 'reusable': True}],
        gate_blocks=[{'gate': 'find_first', 'why': 'no search', 'resolved': 'ran cct find'}],
        time_sinks=[{'what': 'manual deploy', 'minutes': 25}],
        suggestions=['add a fleet tool'])
