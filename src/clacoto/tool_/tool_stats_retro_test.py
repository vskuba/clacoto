"""Checks for `tool_stats_retro`: the Retro input counters, card items and the embedded report.

The page has one feed for the loop: the core retro store (card records) and the session stream
(finds, misses, gate denies). The collector counts those streams per day×project and keeps the
full-text gate/sink/suggestion metadata for the drawers; the decisions themselves come from the
ONE engine, embedded by `tool_stats.py` (not re-derived here). No test reads the machine: the
inventory, live signals, settled state and shared ranker are stubbed.

Search: tool_stats_retro tests, retro input counters, card retro records per day, records per
hour, card items by kind, gate groups, time sinks, suggestions, retro decisions embedding.
"""
import time

import pytest

from clacoto_tools.config_.config_setting import config_setting_set
import clacoto.tool_.tool_stats_retro as rs

_ROOT = '/srv/work/proj-a'


# — the session stream --


def test_weak_find_counts_the_day_metric_and_no_second_candidate_list(monkeypatch):
    """A weak find counts the day metric and the session stream signal."""
    now = time.time()
    data, items = _collect(events=[_find(now - 100, 'find files by mtime',
                                         hits=['file_file_list'], best=0.42)])
    day = _day(now - 100)
    got = data[day][rs.TOOL_STATS_OTHER_BUCKET if 'proj-a' not in data[day] else 'proj-a']
    assert got['weak_searches'] == 1
    assert got['signals'] == 1 and got['sessions_signals'] == 1
    assert set(items) == {'gate_groups', 'sinks', 'suggestions', 'meta'}


def test_solved_without_a_tool_counts_own_code(monkeypatch):
    """A solved-without-a-tool outcome counts own code."""
    now = time.time()
    event = _find(now - 100, 'parse pdf tables to csv', hits=['pdf_read'], n=3, weak=False)
    data, _items = _collect(events=[event], outcome_map={id(event): {'kind': 'own_code'}})
    day = _day(now - 100)
    bucket = next(iter(data[day].values()))
    assert bucket['own_code'] == 1
    assert 'weak_searches' not in bucket


def test_confident_used_find_is_not_a_signal(monkeypatch):
    """A confident find that used a tool is not a retrospective signal."""
    now = time.time()
    event = _find(now - 100, 'list many files', hits=['file_file_list'], n=2, weak=False)
    data, _items = _collect(events=[event], outcome_map={id(event): {'kind': 'used'}})
    assert data == {}


def test_miss_registry_and_gate_denies_are_counted(monkeypatch):
    """Miss rows and gate denies land in their day buckets."""
    now = time.time()
    events = [_find(now - 100, 'convert svg to png batch', hits=(), n=0)]
    miss = [{'t': now - 90, 'step': 'convert svg to png batch', 'session': 's1',
             'project': 'proj-a'}]
    journal = [{'t': now - 80, 'kind': 'gate.decision',
                'payload': {'verdict': 'deny', 'gate': 'code_lint'}}]
    data, _items = _collect(events=events, miss_rows=miss, journal=journal)
    buckets = list(data[_day(now - 100)].values())
    assert sum(b.get('misses', 0) for b in buckets) == 1
    assert sum(b.get('denies', 0) for b in buckets) == 1
    assert sum(b.get('signals', 0) for b in buckets) == 2  # weak search + deny (miss is a metric)


# — card records --


def test_card_record_counts_items_and_hour():
    """A card record counts its items, cards, kinds and hour."""
    now = time.time()
    rec = _record(now - 100, card='c1', items={
        'searched_not_found': ['merge two jsonl files', 'flatten nested json payloads'],
        'hand_written': [{'what': 'helper one', 'where': 'a.py', 'reusable': True},
                         {'what': 'helper two', 'where': 'b.py'}],
        'gate_blocks': [{'gate': 'precheck:lint', 'why': 'ruff', 'resolved': False}],
        'time_sinks': [{'what': 'big search', 'minutes': 12.5}],
        'suggestions': ['try a tool'],
    })
    data, items = _collect(records=[rec])
    bucket = next(iter(data[_day(now - 100)].values()))
    assert bucket['records'] == 1
    assert bucket['cards'] == 1 and 'c1' in bucket['card_ids']
    assert bucket['card_items'] == 7
    assert bucket['snf'] == 2 and bucket['hand'] == 2 and bucket['hand_reusable'] == 1
    assert bucket['gate_blocks'] == 1 and bucket['sinks_n'] == 1
    assert bucket['suggestions_n'] == 1 and bucket['sink_minutes'] == 12.5
    assert bucket['signals'] == 7
    assert sum(bucket['records_h']) == 1
    assert items['meta']['last_record_t'] == rec['ts']
    assert any('precheck' in k for k in items['gate_groups'])
    assert items['sinks'] and items['suggestions']


def test_record_without_items_is_empty_and_only_merged_cards_count():
    """An empty block is counted empty and cards count distinct ids."""
    now = time.time()
    a = _record(now - 100, card='c1')
    b = _record(now - 90, card='c1', items={'suggestions': ['same card again']})
    c = _record(now - 80, card='c2')
    data, items = _collect(records=[a, b, c])
    bucket = next(iter(data[_day(now - 100)].values()))
    assert bucket['records'] == 3 and bucket['cards'] == 2
    assert bucket['records_empty'] == 2
    assert bucket['card_items'] == 1
    assert items['meta']['last_record_t'] == c['ts']


def test_records_filter_on_the_window():
    """Record metrics respect the since and until window."""
    now = time.time()
    old = _record(now - 5000, card='old', items={'searched_not_found': ['old']})
    new = _record(now - 100, card='new', items={'searched_not_found': ['new']})
    data, items = _collect(records=[old, new], since=now - 1000, until=now)
    rows = [b for day in data.values() for b in day.values()]
    assert sum(b.get('records', 0) for b in rows) == 1
    assert items['meta']['last_record_t'] == new['ts']


def test_show_queries_masks_the_sink_and_suggestion_texts():
    """The shareable pass masks sink and suggestion texts."""
    now = time.time()
    rec = _record(now - 100, items={'time_sinks': [{'what': 'rename the private widget alpha', 'minutes': 4}],
                                     'suggestions': ['rename the private widget alpha']})
    _data, public = _collect(records=[rec], show_queries=False)
    _data2, full = _collect(records=[rec], show_queries=True)
    pub = [row['text'] for row in public['sinks'].values()]
    ful = [row['text'] for row in full['sinks'].values()]
    assert pub and all(text != 'rename the private widget alpha' for text in pub)
    assert any('private' in text for text in ful)
    assert all(row['text'] != 'rename the private widget alpha'
               for row in public['suggestions'].values())


def test_dict_shaped_store_entries_read_their_fields():
    """Dict-shaped gate, sink and suggestion entries read their fields."""
    now = time.time()
    rec = _record(now - 100, items={
        'gate_blocks': [{'gate': 'precheck:lint', 'why': 'ruff'}],
        'time_sinks': [{'what': 'slow search', 'minutes': 7}],
        'suggestions': [{'text': 'add a helper'}],
    })
    data, items = _collect(records=[rec])
    bucket = next(iter(data[_day(now - 100)].values()))
    assert bucket['gate_blocks'] == 1 and bucket['sink_minutes'] == 7
    assert items['sinks'] and items['suggestions']
    assert list(items['gates'] if 'gates' in items else bucket['gates'])  # gate bucket exists


def test_hour_pass_keys_are_the_same_as_the_day_pass():
    """The hour bucket pass keys match the day pass keys."""
    now = time.time()
    records = [_record(now - 100, items={'searched_not_found': ['x']}),
               _record(now - 100, card='c2', items={'searched_not_found': ['y']})]
    day_data, day_items = _collect(records=records)
    hour_data, hour_items = _collect(records=records,
                                     bucket_key=lambda t: rs._retro_day(t) + 'T'
                                     + str(time.localtime(t).tm_hour).zfill(2))
    assert day_items == hour_items
    assert sum(b['records'] for d in day_data.values() for b in d.values()) == 2
    assert sum(b['records'] for d in hour_data.values() for b in d.values()) == 2


# — the embedded decisions report --


def test_decisions_report_carries_by_source_and_settle_log():
    """The embedded decisions report carries by_source, settle_log and counts."""
    now = time.time()
    records = [_record(now - 100, card='c1', items={
        'searched_not_found': ['merge two jsonl files'],
        'hand_written': [{'what': 'copy jsonl helper', 'where': 'a.py', 'reusable': True}],
        'suggestions': ['add a merger']}),
        _record(now - 200, card='c2', items={
            'searched_not_found': ['merge two jsonl files'],
            'hand_written': [{'what': 'copy jsonl helper', 'where': 'a.py', 'reusable': True}]})]
    report = rs.tool_stats_retro_decisions([], _ROOT, now, records)
    assert 'counts' in report and 'settle_log' in report
    assert report['counts']['by_source']['contributed'] >= 1
    assert 'new_remove_merge' in report['counts']
    assert report['counts']['new_remove_merge'] == 0
    assert 'later_days' in report and 'later_growth' in report
    # suggestions and non-reusable hand-written items do not create their own rows
    assert all(d.get('kind') == 'create' for d in report['decisions'])


def test_gate_blocks_and_non_reusable_hand_written_alone_create_no_decision():
    """Gate blocks and non-reusable hand-written rows only add to existing decisions."""
    now = time.time()
    records = [_record(now - 100, items={
        'gate_blocks': [{'gate': 'precheck:lint', 'why': 'ruff'}],
        'time_sinks': [{'what': 'slow search', 'minutes': 7}],
        'suggestions': ['try a tool'],
        'hand_written': [{'what': 'one-off note', 'where': 'a.py', 'reusable': False}]})]
    report = rs.tool_stats_retro_decisions([], _ROOT, now, records)
    assert report['decisions'] == []


def test_reusable_hand_written_signal_creates_a_decision():
    """Reusable hand-written evidence creates a create/improve decision."""
    now = time.time()
    records = [_record(now - 100, card='c1', items={
        'hand_written': [{'what': 'copy jsonl helper', 'where': 'a.py', 'reusable': True}]}),
        _record(now - 200, card='c2', items={
            'hand_written': [{'what': 'copy jsonl helper', 'where': 'a.py', 'reusable': True}]})]
    report = rs.tool_stats_retro_decisions([], _ROOT, now, records)
    assert any(d.get('kind') == 'create' for d in report['decisions'])


def test_universal_rows_are_dropped_for_a_public_user(monkeypatch):
    """Universal rows are dropped unless maintainer mode is on."""
    report = {'counts': {'active': 1, 'create': 1, 'new': 1, 'new_create': 1,
                         'by_source': {'contributed': 1}},
              'decisions': [{'id': 'u1', 'kind': 'create', 'status': 'new',
                             'suggest': {'scope': 'universal'}, 'evidence': {'contributed': 1}}],
              'ready_to_close': [], 'settled': [], 'archived': [],
              'settle_log': [{'id': 'u1', 'action': 'accept'}]}
    monkeypatch.setattr(rs, '_retro_universal_active', lambda: False)
    out = rs._retro_drop_universal(dict(report))
    assert out['decisions'] == [] and out['settle_log'] == []
    assert out['counts']['active'] == 0 and out['counts']['new_create'] == 0
    monkeypatch.setattr(rs, '_retro_universal_active', lambda: True)
    assert rs._retro_drop_universal(dict(report))['decisions'] == report['decisions']


# — maintainer mode: the universal scope --


def test_new_tool_spanning_projects_is_universal(tmp_path):
    """With maintainer mode on, a new tool spanning projects is a universal layer tool."""
    checkout = tmp_path / 'universal'
    (checkout / '.git').mkdir(parents=True)
    (checkout / 'universal_tools.json').write_text('{"marker": true}')
    assert config_setting_set({'loop.universal_checkout': str(checkout)})['ok']
    scope = rs._retro_scope('', 'rotate a scanned pdf page', ['alpha', 'beta'])
    assert scope == {'kind': 'layer', 'name': '', 'path': ''}


def test_public_user_collapses_a_spanning_tool_to_a_project(tmp_path):
    """Without maintainer mode a spanning new tool collapses to a project scope."""
    assert config_setting_set({'loop.universal_checkout': ''})['ok']
    scope = rs._retro_scope('', 'rotate a scanned pdf page', ['alpha', 'beta'])
    assert scope == {'kind': 'project', 'name': 'alpha', 'path': ''}


def _find(t, query, hits=(), n=1, weak=True, session='s1', project='proj-a', best=0.0):
    return {'kind': 'find', 't': t, 'query': query, 'hits': list(hits), 'n': n,
            'weak': weak, 'session': session, 'project': project, 'best': best}


def _record(t, project='proj-a', card='c1', session='s1', items=None, **over):
    out = {'ts': t, 'project': project, 'card': card, 'session': session,
           'source': 'card', 'items': items or {}}
    out.update(over)
    return out


def _collect(events=(), miss_rows=(), journal=(), outcome_map=None, records=(), **over):
    over.setdefault('root', _ROOT)
    return rs.tool_stats_retro_collect(list(events), list(miss_rows), list(journal),
                                       dict(outcome_map or {}), list(records), **over)


def _day(t):
    return rs._retro_day(t)


@pytest.fixture(autouse=True)
def _no_machine(monkeypatch):
    """No test reads the machine: no catalog inventory, no live signals, no settled state, and
    the shared ranker answers with nothing — until a test answers through its own stub."""
    from clacoto.tool_ import tool_usage_decisions as ud
    monkeypatch.setattr(ud, 'tool_usage_decisions_inventory', lambda root='': [])
    monkeypatch.setattr(ud, 'tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr(ud, 'tool_usage_decisions_state_load', lambda path=None: {})
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', lambda *args, **kw: [])
    monkeypatch.setattr(rs, '_retro_where', lambda tool, root='': ('', '', ''))
    monkeypatch.setattr(rs, '_retro_universal_active', lambda: False)
    rs._RETRO_DECISIONS_MEMO.clear()
