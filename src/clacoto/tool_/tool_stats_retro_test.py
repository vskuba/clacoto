"""Checks for `tool_stats_retro`: the merged Retro buckets.

The session stream (weak/empty finds, the miss registry, solved-without-a-tool outcomes, gate
denies) and the extension retro records merge into ONE ranked candidate list per intent, each row
reading "improve <tool>" (the find's own top hit, else the shared scorer) or "new tool"; the
secondary blocks carry gate friction, time sinks and suggestions. The scorer is stubbed — no
inventory scan in the suite.

Search: tool_stats_retro tests, retro candidates merge sources, improve nearest tool ranker,
miss dual-write dedup, gate friction time sinks suggestions buckets, show_queries masking.
"""
import time

import clacoto.tool_.tool_stats_retro as rs


def test_weak_find_with_hits_is_an_improve_row(monkeypatch):
    """A weak search whose top hit exists ranks the intent as "improve <that tool>"."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'find files by mtime', hits=['file_file_list'])]
    data, items = _collect(events=events)
    row = items['gaps']['1']
    assert row['text'] == 'find files by mtime'
    assert row['action'] == 'improve' and row['tool'] == 'file_file_list'
    day = rs._retro_day(now - 100)
    assert data[day]['proj-a']['weak_searches'] == 1
    assert data[day]['proj-a']['gaps']['1'][:3] == [1, 1, 0]     # total, session, subagent


def test_empty_find_without_hits_is_a_new_tool_row(monkeypatch):
    """A search that found nothing and has no near tool in the inventories reads "new tool"."""
    _nearest_stub(monkeypatch, '')
    now = time.time()
    events = [_find(now - 100, 'convert svg to png batch', hits=(), n=0)]
    _data, items = _collect(events=events)
    assert items['gaps']['1']['action'] == 'new'
    assert items['gaps']['1']['tool'] == ''


def test_nearest_tool_comes_from_the_shared_ranker(monkeypatch):
    """Without a top hit on the event, the shared scorer decides the nearest tool."""
    calls = []

    def _score(query, records, limit=0, root=None, roots=None, tests=False):
        calls.append(query)
        return [{'name': 'image_svg_render', 'weight': 12.0, 'coverage': 0.9}]
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _score)
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'convert svg to png batch', hits=(), n=0)])
    assert calls == ['convert svg to png batch']
    assert items['gaps']['1']['action'] == 'improve'
    assert items['gaps']['1']['tool'] == 'image_svg_render'


def test_weak_ranker_hit_stays_a_new_tool(monkeypatch):
    """A top hit below the search's own weak thresholds is not a near tool: the row says "new"."""
    def _score(query, records, limit=0, root=None, roots=None, tests=False):
        return [{'name': 'anything', 'weight': 1.0, 'coverage': 0.1}]
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _score)
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'quantum flux analysis', hits=(), n=0)])
    assert items['gaps']['1']['action'] == 'new'


def test_solved_without_a_tool_counts_even_when_confident(monkeypatch):
    """A confident find whose task was then solved by own code is a gap signal (own_code metric)."""
    _nearest_stub(monkeypatch)
    now = time.time()
    event = _find(now - 100, 'parse pdf tables to csv', hits=['pdf_read'], n=3, weak=False)
    data, items = _collect(events=[event], outcome_map={id(event): {'kind': 'own_code'}})
    assert any(r['text'] == 'parse pdf tables to csv' for r in items['gaps'].values())
    day = rs._retro_day(now - 100)
    assert data[day]['proj-a']['own_code'] == 1
    assert 'weak_searches' not in data[day]['proj-a']


def test_confident_used_find_is_not_a_signal(monkeypatch):
    """A confident search whose tool ran is the loop working — no candidate, no metric."""
    _nearest_stub(monkeypatch)
    now = time.time()
    event = _find(now - 100, 'list files', hits=['file_file_list'], n=2, weak=False)
    data, items = _collect(events=[event], outcome_map={id(event): {'kind': 'used'}})
    assert items['gaps'] == {}
    assert data == {}


def test_miss_row_dedups_with_its_find_twin(monkeypatch):
    """The same session+intent find event and miss row moments apart are ONE search (dual write)."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'convert svg to png batch', hits=(), n=0)]
    miss = [{'t': now - 90, 'step': 'convert svg to png batch', 'session': 's1',
             'project': 'proj-a'}]
    data, items = _collect(events=events, miss_rows=miss)
    row = items['gaps']['1']
    day = rs._retro_day(now - 100)
    assert row['action'] == 'new'
    assert data[day]['proj-a']['gaps']['1'][1] == 1               # session counted once
    assert data[day]['proj-a']['misses'] == 1                     # the miss metric still rides


def test_miss_row_far_from_the_find_counts_twice(monkeypatch):
    """The same intent searched an hour later is genuine repeat evidence: count 2."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 4000, 'convert svg to png batch', hits=(), n=0)]
    miss = [{'t': now - 100, 'step': 'convert svg to png batch', 'session': 's1',
             'project': 'proj-a'}]
    data, items = _collect(events=events, miss_rows=miss)
    session_total = sum(b['gaps']['1'][1] for d in data.values()
                        for b in d.values() if 'gaps' in b)
    assert session_total == 2
    assert items['gaps']['1']['last'] == rs._retro_day(now - 100)   # the newest stamp wins


def test_extension_records_merge_into_the_same_intent(monkeypatch):
    """A subagent record of the same intent joins the session row: one row, counts per source."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 5000, 'parse pdf tables to csv', hits=(), n=0)]
    records = [{'ts': now - 100, 'project': '/home/u/proj-b', 'card': 'c9', 'session': '',
                'source': 'card', 'items': {'searched_not_found': ['Parse PDF tables to CSV.']}}]
    _data, items = _collect(events=events, records=records)
    rows = [r for r in items['gaps'].values() if r['text'].lower().startswith('parse pdf')]
    assert len(rows) == 1
    merged = rows[0]
    marks = [m for d in _data.values() for b in d.values() if 'gaps' in b
             for m in b['gaps'].values()]
    assert any(m[1] == 1 for m in marks) and any(m[2] == 1 for m in marks)  # both sources marked
    assert merged['sessions'] == 2                        # the session + the card


def test_hand_written_helper_feeds_the_candidates(monkeypatch):
    """A helper written by hand is a tool that should exist — it rides the subagent count."""
    _nearest_stub(monkeypatch)
    now = time.time()
    records = [{'ts': now - 100, 'project': _ROOT, 'card': 'c1', 'session': '',
                'source': 'card', 'items': {'hand_written': ['a jsonl diff helper']}}]
    _data, items = _collect(records=records)
    assert items['gaps']['1']['text'] == 'a jsonl diff helper'


def test_gate_blocks_and_denies_merge_into_friction(monkeypatch):
    """Session denies and subagent gate blocks ride one friction block with source counts."""
    _nearest_stub(monkeypatch)
    now = time.time()
    journal = [{'kind': 'gate.decision', 't': now - 200, 'session': 's1', 'project': 'proj-a',
                'payload': {'gate': 'pretooluse.bash', 'verdict': 'deny', 'key': 'rm -rf build'}},
               {'kind': 'gate.decision', 't': now - 150, 'session': 's1', 'project': 'proj-a',
                'payload': {'gate': 'pretooluse.bash', 'verdict': 'allow', 'key': 'ls'}}]
    records = [{'ts': now - 100, 'project': '/u/proj-b', 'card': 'c1', 'session': '',
                'source': 'card', 'items': {'gate_blocks': ['precheck keys check blocked']}}]
    data, items = _collect(journal=journal, records=records)
    day = rs._retro_day(now - 200)
    assert data[day]['proj-a']['denies'] == 1                     # the allow is not a deny
    whats = {r['what'] for r in items['friction'].values()}
    assert 'pretooluse.bash: rm -rf build' in whats
    assert 'precheck keys check blocked' in whats
    sub = next(r for r in items['friction'].values()
               if r['what'] == 'precheck keys check blocked')
    assert sub['sources'] == 'subagent'


def test_time_sinks_and_suggestions_land_their_blocks(monkeypatch):
    """Time sinks sum minutes per intent; suggestions ride the newest-first static block."""
    _nearest_stub(monkeypatch)
    now = time.time()
    records = [{'ts': now - 100, 'project': _ROOT, 'card': 'c1', 'session': '',
                'source': 'card', 'items': {
                    'time_sinks': [{'what': 're-lint by hand', 'minutes': 12},
                                   {'what': 're-lint by hand', 'minutes': 3},
                                   'a plain string sink with no minutes'],
                    'suggestions': ['add a lint loop helper', '  ']}},
               {'ts': now - 50, 'project': _ROOT, 'card': 'c2', 'session': '',
                'source': 'card', 'items': {'suggestions': ['newer suggestion']}}]
    data, items = _collect(records=records)
    sink = next(r for r in items['sinks'].values() if r['what'] == 're-lint by hand')
    assert sink['minutes'] == 15.0
    assert items['sinks']['1']['minutes'] == 15.0                 # the biggest sink ranks first
    texts = [r['text'] for r in items['suggestions'].values()]
    assert texts[0] == 'newer suggestion'                         # newest first
    assert 'add a lint loop helper' in texts
    assert '  ' not in texts                                      # blanks drop
    day = rs._retro_day(now - 100)
    # The record names its project by PATH; the one rule resolves it to the project's bucket.
    assert data[day]['proj-a']['sink_minutes'] == 15.0
    assert data[day]['proj-a']['records'] == 2                    # both records of the day


def test_records_filter_on_the_window(monkeypatch):
    """Records outside since/until drop — a source may ignore the window, the base must not."""
    _nearest_stub(monkeypatch)
    now = time.time()
    records = [{'ts': now - 10, 'items': {'suggestions': ['in']}},
               {'ts': now - 999999, 'items': {'suggestions': ['out']}},
               {'ts': 0, 'items': {'suggestions': ['no stamp']}}]
    _data, items = _collect(records=records, since=now - 3600, until=now + 1)
    texts = [r['text'] for r in items['suggestions'].values()]
    assert texts == ['in']


def test_show_queries_masks_texts(monkeypatch):
    """The shareable page reduces every retro text to its top words."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'convert the biggest svg files to png without opening a browser')]
    records = [{'ts': now - 90, 'project': '/u/proj', 'items': {
        'time_sinks': [{'what': 're-linting every changed file by hand again', 'minutes': 5}]}}]
    _data, items = _collect(events=events, records=records, show_queries=False)
    masked = items['gaps']['1']['text']
    assert masked != 'convert the biggest svg files to png without opening a browser'
    assert len(masked.split()) <= 3                               # top words only


def test_ranking_prefers_count_then_recency(monkeypatch):
    """Two signals beat one; equal counts rank by the newest stamp."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'intent one', hits=(), n=0),
              _find(now - 90, 'intent two', hits=(), n=0),
              {'kind': 'find', 't': now - 80, 'query': 'intent two', 'hits': [], 'n': 0,
               'weak': True, 'session': 's2', 'project': 'proj-a'}]
    _data, items = _collect(events=events)
    assert items['gaps']['1']['text'] == 'intent two'             # count 2 first
    assert items['gaps']['2']['text'] == 'intent one'             # recency breaks the tie


def test_dict_shaped_store_entries_read_their_fields(monkeypatch):
    """The real retro.jsonl keeps dicts: query/what/gate+why name the intent, not the repr."""
    _nearest_stub(monkeypatch)
    now = time.time()
    records = [{'ts': now - 100, 'project': '/u/proj', 'card': 'c1', 'source': 'card', 'items': {
        'searched_not_found': [{'query': 'rename a git branch safely',
                                'what_i_did_instead': 'git branch -m by hand'}],
        'hand_written': [{'what': 'a bless script', 'where': 'tests/', 'reusable': True}],
        'gate_blocks': [{'gate': 'precheck', 'why': 'keys check', 'resolved': 'listed'}],
        'suggestions': [{'text': 'a branch rename helper'}]}}]
    _data, items = _collect(records=records)
    texts = {r['text'] for r in items['gaps'].values()}
    assert texts == {'rename a git branch safely', 'a bless script'}
    assert 'precheck: keys check' in {r['what'] for r in items['friction'].values()}
    assert items['suggestions']['1']['text'] == 'a branch rename helper'
    assert not any("{'" in t for t in texts)                # no raw dict reprs on the page


def test_candidates_cap_at_the_top(monkeypatch):
    """The page carries at most TOOL_STATS_RETRO_TOP ranked rows."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100 - i, f'intent number {i}', hits=(), n=0)
              for i in range(rs.TOOL_STATS_RETRO_TOP + 5)]
    _data, items = _collect(events=events)
    assert len(items['gaps']) == rs.TOOL_STATS_RETRO_TOP


def test_empty_inputs_build_empty_maps():
    """No signals — empty buckets and empty item maps, never a crash."""
    data, items = _collect()
    assert data == {}
    assert items == {'gaps': {}, 'friction': {}, 'sinks': {}, 'suggestions': {}}


def test_nearest_thresholds_use_the_shared_weak_bars(monkeypatch):
    """`_retro_nearest`: a top hit at/above the weak weight or coverage is near, below is not."""
    def _score(query, records, limit=0, root=None, roots=None, tests=False):
        return [{'name': 'tool_x', 'weight': weight, 'coverage': coverage}]
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _score)
    weight, coverage = 12.0, 0.5
    assert rs._retro_nearest('anything') == 'tool_x'              # weight >= weak bar
    weight, coverage = 1.0, 0.9
    assert rs._retro_nearest('anything') == 'tool_x'              # coverage >= weak bar
    weight, coverage = 1.0, 0.1
    assert rs._retro_nearest('anything') == ''                    # below both — not near
    def _raise(query, records, limit=0, root=None, roots=None, tests=False):
        raise RuntimeError('no inventory')
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _raise)
    assert rs._retro_nearest('anything') == ''                    # failure-soft


def _find(t, query, hits=(), n=1, weak=True, session='s1'):
    # No cwd: the project label fallback answers (a synthetic /tmp cwd would be dropped).
    return {'kind': 'find', 't': t, 'query': query, 'hits': list(hits), 'n': n,
            'weak': weak, 'session': session, 'project': 'proj-a'}


# The fixtures attribute their records by the label 'proj-a' and no folder: the one project rule
# resolves a label the collection is rooted in (the report's own subject is a project by definition),
# which is what a machine-wide run of that project looks like from the journal's side.
_ROOT = '/srv/work/proj-a'


def _collect(events=(), miss_rows=(), journal=(), outcome_map=None, records=(), **over):
    over.setdefault('root', _ROOT)
    return rs.tool_stats_retro_collect(list(events), list(miss_rows), list(journal),
                                       dict(outcome_map or {}), list(records), **over)


def _nearest_stub(monkeypatch, answer=''):
    monkeypatch.setattr(rs, '_retro_nearest', lambda query: answer)
