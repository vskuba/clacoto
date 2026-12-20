"""Checks for `tool_stats_retro`: the Retro buckets rendered from the ONE decisions engine.

The candidate list is the render of a light tool-decisions report — the same rows
`cct usage --decisions` and the pending line answer with — keyed by the decision id and bucketed
per day×project from the row's evidence `marks`. The section holds no second grouping and no
second ranking: what it still walks directly are the day COUNTERS (misses, weak_searches,
own_code, denies, records, sink_minutes) and the secondary blocks (friction, sinks, suggestions).
Each rendered row says WHERE the tool belongs — the floor an existing tool lives on, or the scope
a new tool earns from its evidence — and comes NAMED: the full identity and the cct call of an
existing tool, or for a new one the source card's validated proposal, else the base's
deterministic derivation. The scorer and the scope walk are stubbed — no inventory scan, no
live signal store, nothing of the machine reads into the suite.

Search: tool_stats_retro tests, retro candidates from decisions engine, decision id keys,
day×project marks buckets, gate friction time sinks suggestions buckets, show_queries masking,
candidate scope chip layer plugin project, new tool scope proposal rule, proposed tool name
validation derivation collision, cct call identity namespace.
"""
import time

import pytest

import clacoto.tool_.tool_stats_retro as rs
from clacoto.tool_.tool_usage_decisions import TOOL_USAGE_DECISION_IMPROVE

_WHERE = rs._retro_where    # the real floor walk, kept for the test that drives it directly



# — the candidates: the decisions report rendered, keyed by the decision id —


def test_weak_find_becomes_a_gap_row_marked_per_day(monkeypatch):
    """One weak search is a cluster the report lists; the marks bucket it under its day×project."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'find files by mtime', hits=['file_file_list'], best=0.42)]
    data, items = _collect(events=events)
    gid, row = _only_gap(items)
    assert row['text'] == 'find files by mtime'
    assert row['action'] == 'improve' and row['tool'] == 'file_file_list'   # the cluster's best hit
    assert row['kind'] == TOOL_USAGE_DECISION_IMPROVE and len(gid) == 12
    day = rs._retro_day(now - 100)
    assert data[day]['proj-a']['weak_searches'] == 1
    assert data[day]['proj-a']['gaps'][gid][:3] == [1, 1, 0]     # total, session, subagent


def test_empty_find_without_hits_is_a_new_tool_row(monkeypatch):
    """A search that found nothing and has no near tool in the inventories reads "new tool"."""
    _nearest_stub(monkeypatch, '')
    now = time.time()
    events = [_find(now - 100, 'convert svg to png batch', hits=(), n=0)]
    _data, items = _collect(events=events)
    assert _only_gap(items)[1]['action'] == 'new'
    assert _only_gap(items)[1]['tool'] == ''


def test_nearest_tool_comes_from_the_shared_ranker(monkeypatch):
    """Without a strong top hit on the row, the shared scorer decides the nearest tool."""
    calls = []

    def _score(query, records, limit=0, root=None, roots=None, tests=False):
        calls.append(query)
        return [{'name': 'image_svg_render', 'weight': 12.0, 'coverage': 0.9}]
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _score)
    monkeypatch.setattr(rs, '_retro_where', lambda tool, root='': ('', '', ''))
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'convert svg to png batch', hits=(), n=0)])
    assert calls == ['convert svg to png batch']
    row = _only_gap(items)[1]
    assert row['action'] == 'improve' and row['tool'] == 'image_svg_render'


def test_weak_ranker_hit_stays_a_new_tool(monkeypatch):
    """A top hit below the search's own weak thresholds is not a near tool: the row says "new"."""
    def _score(query, records, limit=0, root=None, roots=None, tests=False):
        return [{'name': 'anything', 'weight': 1.0, 'coverage': 0.1}]
    monkeypatch.setattr('clacoto.tool_.tool_find.tool_find_score', _score)
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'quantum flux analysis', hits=(), n=0)])
    assert _only_gap(items)[1]['action'] == 'new'


def test_solved_without_a_tool_is_a_metric_only(monkeypatch):
    """A confident find solved by own code counts the day metric; the candidate list is the
    report's, and a confident search forms no weak cluster — so it carries no row."""
    _nearest_stub(monkeypatch)
    now = time.time()
    event = _find(now - 100, 'parse pdf tables to csv', hits=['pdf_read'], n=3, weak=False)
    data, items = _collect(events=[event], outcome_map={id(event): {'kind': 'own_code'}})
    assert items['gaps'] == {}
    day = rs._retro_day(now - 100)
    assert data[day]['proj-a']['own_code'] == 1
    assert 'weak_searches' not in data[day]['proj-a']


def test_confident_used_find_is_not_a_signal(monkeypatch):
    """A confident search whose tool ran is the loop working — no candidate, no metric."""
    _nearest_stub(monkeypatch)
    now = time.time()
    event = _find(now - 100, 'list many files', hits=['file_file_list'], n=2, weak=False)
    data, items = _collect(events=[event], outcome_map={id(event): {'kind': 'used'}})
    assert items['gaps'] == {}
    assert data == {}


def test_miss_rows_carry_only_the_metric(monkeypatch):
    """The miss registry feeds the `misses` count; candidates come from the report's grouping
    alone — the row's marks count the FIND event once, the twin miss row adds no second stamp."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'convert svg to png batch', hits=(), n=0)]
    miss = [{'t': now - 90, 'step': 'convert svg to png batch', 'session': 's1',
             'project': 'proj-a'}]
    data, items = _collect(events=events, miss_rows=miss)
    gid, row = _only_gap(items)
    assert row['action'] == 'new'
    day = rs._retro_day(now - 100)
    assert data[day]['proj-a']['gaps'][gid][1] == 1               # the find event, marked once
    assert data[day]['proj-a']['misses'] == 1                     # the registry metric rides


def test_extension_record_merges_into_the_cluster_row(monkeypatch):
    """A subagent record of the session's intent joins the SAME decision: one row, marks from
    both streams (`who` 0 the journal, 1 the contributed signal)."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 5000, 'parse pdf tables to csv', hits=(), n=0)]
    records = [{'ts': now - 100, 'project': '/home/u/proj-b', 'card': 'c9', 'session': 'c9s',
                'source': 'card', 'items': {'searched_not_found': ['Parse PDF tables to CSV.']}}]
    _data, items = _collect(events=events, records=records)
    rows = [one for one in items['gaps'].values() if one['text'].lower().startswith('parse pdf')]
    assert len(rows) == 1
    marks = [m for b in _data.values() for one in b.values() if isinstance(one, dict)
             for m in (one.get('gaps') or {}).values()]
    assert any(m[1] == 1 for m in marks) and any(m[2] == 1 for m in marks)   # both streams marked
    assert rows[0]['sessions'] == 2                              # the session + the card


def test_repeated_record_intent_becomes_a_candidate(monkeypatch):
    """Two cards with the same need — the machine report lists it; a one-off note never stands."""
    _nearest_stub(monkeypatch)
    now = time.time()
    single = [{'ts': now - 100, 'project': _ROOT, 'card': 'c1', 'session': '',
               'source': 'card', 'items': {'hand_written': ['a jsonl diff helper']}}]
    _data, items = _collect(records=single)
    assert items['gaps'] == {}                                   # a one-off is a note, not a row
    records = single + [{'ts': now - 60, 'project': _ROOT, 'card': 'c2', 'session': '',
                         'source': 'card', 'items': {'hand_written': ['a jsonl diff helper']}}]
    _data, items = _collect(records=records)
    assert _only_gap(items)[1]['text'] == 'a jsonl diff helper'   # repeated — a decision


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
    _data, items = _collect(events=events, show_queries=False)
    masked = _only_gap(items)[1]['text']
    assert masked != 'convert the biggest svg files to png without opening a browser'
    assert len(masked.split()) <= 3                               # top words only


def test_ranking_is_the_report_order_weight_then_recency(monkeypatch):
    """The section keeps the engine's weight order — two sessions and a fresh stamp outvote one."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'intent number one', hits=(), n=0),
              _find(now - 90, 'intent number two', hits=(), n=0),
              _find(now - 80, 'intent number two', hits=(), n=0, session='s2')]
    _data, items = _collect(events=events)
    rows = list(items['gaps'].values())
    assert rows[0]['text'] == 'intent number two'                 # weight first, not raw count
    assert rows[0]['weight'] >= rows[1]['weight']


def test_dict_shaped_store_entries_read_their_fields(monkeypatch):
    """The real retro.jsonl keeps dicts: query/what/gate+why name the intent, not the repr."""
    _nearest_stub(monkeypatch)
    now = time.time()
    one = {'ts': now - 100, 'project': '/u/proj', 'card': 'c1', 'source': 'card', 'items': {
        'searched_not_found': [{'query': 'rename a git branch safely',
                                'what_i_did_instead': 'git branch -m by hand'}],
        'hand_written': [{'what': 'a bless script', 'where': 'tests/', 'reusable': True}],
        'gate_blocks': [{'gate': 'precheck', 'why': 'keys check', 'resolved': 'listed'}],
        'suggestions': [{'text': 'a branch rename helper'}]}}
    again = {'ts': now - 90, 'project': '/u/proj', 'card': 'c2', 'source': 'card', 'items': {
        'searched_not_found': [{'query': 'rename a git branch safely'}],
        'hand_written': [{'what': 'a bless script'}]}}
    _data, items = _collect(records=[one, again])
    texts = {r['text'] for r in items['gaps'].values()}
    assert texts == {'rename a git branch safely', 'a bless script'}
    assert 'precheck: keys check' in {r['what'] for r in items['friction'].values()}
    assert items['suggestions']['1']['text'] == 'a branch rename helper'
    assert not any("{'" in t for t in texts)                # no raw dict reprs on the page


def test_candidates_cap_at_the_top(monkeypatch):
    """The model carries at most TOOL_STATS_RETRO_TOP candidate rows (the engine ranked them)."""
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100 - i,
                     f'intent zq{chr(97 + i // 26)}{chr(97 + i % 26)} rotate '
                     f'wm{chr(122 - i // 26)}{chr(122 - i % 26)} flatten topic',
                     hits=(), n=0)
              for i in range(rs.TOOL_STATS_RETRO_TOP + 5)]   # pairwise Jaccard below the merge bar
    _data, items = _collect(events=events)
    assert len(items['gaps']) == rs.TOOL_STATS_RETRO_TOP


def test_empty_inputs_build_empty_maps():
    """No signals — empty buckets and empty item maps, never a crash."""
    data, items = _collect()
    assert data == {}
    assert items == {'gaps': {}, 'friction': {}, 'sinks': {}, 'suggestions': {}}


def test_hour_pass_reuses_the_report_and_keys_match(monkeypatch):
    """The rolling-hour pass shares the day pass's report: its hour marks point at rendered gids.

    §8-1's core: the same decision must be visible under both bucket families — one engine, one
    id per intent, the marks differing only by the bucket key the pass was asked to use.
    """
    _nearest_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'rotate a scanned pdf page', hits=(), n=0)]
    day_data, day_items = _collect(events=events, until=now)
    gid = _only_gap(day_items)[0]
    hour_data, _items = rs.tool_stats_retro_collect(
        events, [], [], {}, [], since=now - 24 * 3600, until=now, root=_ROOT,
        bucket_key=lambda t: 'HOURKEY')
    assert 'HOURKEY' in hour_data
    assert any(gid in (one.get('gaps') or {})
               for b in hour_data.values() for one in b.values() if isinstance(one, dict))


def test_marks_carry_the_signal_project(monkeypatch):
    """A contributed record stamps its own project label — the marks are the buckets' source."""
    _nearest_stub(monkeypatch)
    _projects_stub(monkeypatch)
    now = time.time()
    records = [{'ts': now - 100, 'project': '/u/proj-b', 'card': 'c1', 'session': 's1',
                'source': 'card', 'items': {'searched_not_found': ['flatten nested json payloads']}},
               {'ts': now - 60, 'project': '/u/proj-c', 'card': 'c2', 'session': 's2',
                'source': 'card', 'items': {'searched_not_found': ['flatten nested json payloads']}}]
    data, items = _collect(records=records)
    gid, row = _only_gap(items)
    assert sorted(row['projects']) == ['/u/proj-b', '/u/proj-c']
    stamped = {p: one['gaps'][gid] for b in data.values() for p, one in b.items()
               if isinstance(one, dict) and gid in (one.get('gaps') or {})}
    assert sum(v[2] for v in stamped.values()) == 2               # both marks are subagent-side


# — scope: every candidate says WHERE the tool belongs (owner card 19.12) —


def test_improve_row_names_the_floor_the_tool_lives_on(monkeypatch):
    """A named tool resolves through the search's own walk: the chip says plugin + name,
    the badge hover carries the module address."""
    _nearest_stub(monkeypatch, where=('plugin', 'ink-home', 'ink_home.sync.sync_ledger'))
    now = time.time()
    events = [_find(now - 100, 'sync cashier invoices', hits=['clacoto.sync.sync_cashier'],
                    best=0.42)]
    _data, items = _collect(events=events)
    row = _only_gap(items)[1]
    assert (row['scope']['kind'], row['scope']['name']) == ('plugin', 'ink-home')
    assert row['scope']['path'] == 'ink_home.sync.sync_ledger'
    assert rs._retro_chip(row) == 'plugin: ink-home'


def test_improve_row_of_a_tool_the_floors_carry_no_more_asks(monkeypatch):
    """A tool the inventories no longer carry is `scope?` — no guessed home."""
    _nearest_stub(monkeypatch)                                # `_retro_where` → nothing found
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'rename a git branch', hits=['gone_tool'],
                                          best=0.42)])
    row = _only_gap(items)[1]
    assert row['scope']['kind'] == '?'
    assert rs._retro_chip(row) == 'scope?'


def test_where_a_tool_lives_takes_the_first_floor_carrying_the_name(monkeypatch):
    """`_retro_where` walks the search's own floors (project, plugin, layer) — a name two floors
    carry belongs to the one the search would answer with; the module key finds the file too."""
    def _roots_stub(extra=None, root=None):
        return ([{'base': '/x/cashier/.clacoto/tools', 'tag': 'cashier/.clacoto/tools',
                  'default': False, 'records': [{'name': 'deploy_precheck_main'}]},
                 {'base': '/home/vasyl/PycharmProjects/clacoto', 'tag': 'layer',
                  'default': True,
                  'records': [{'name': 'main', 'where': 'src/clacoto/deploy_/deploy_precheck_main.py'}]}],
                [])
    monkeypatch.setattr('clacoto.tool_.tool_find._roots', _roots_stub)
    monkeypatch.setattr('clacoto.tool_.tool_find_roots.tool_find_roots_extension_rows', lambda: [])
    assert _WHERE('deploy_precheck_main')[:2] == ('project', 'cashier')
    found = _WHERE('clacoto.deploy_.deploy_precheck_main')
    assert found[0] == 'layer'                                                   # module key → layer
    assert found[2] == 'clacoto.deploy_.deploy_precheck_main'
    assert _WHERE('nothing_like_it') == ('', '', '')


def test_plugin_mode_floor_names_the_plugin(monkeypatch):
    """A tool on an installed plugin's sidecar floor answers `plugin: <name>` on the Retro chip.

    The floor is plugin mode (never pip-installed, no entry point), so its name comes from the
    one resolver's rows — the shared registry entry, not a base-held constant. The chip and the
    search agree because the resolver IS the search's extension floor.
    """
    from pathlib import Path
    floor = Path('/home/vasyl/.claude/plugins/cache/mp/fake-ext/0.1.9/scripts').resolve()

    def _roots_stub(extra=None, root=None):
        return ([{'base': floor, 'tag': '0.1.9/scripts', 'default': False,
                  'records': [{'name': 'dsh_board', 'where': 'dsh_/dsh_board.py'}]}], [])
    monkeypatch.setattr('clacoto.tool_.tool_find._roots', _roots_stub)
    monkeypatch.setattr('clacoto.tool_.tool_find_roots.tool_find_roots_extension_rows',
                        lambda: [(floor, 'fake-ext')])
    assert _WHERE('dsh_board')[:2] == ('plugin', 'fake-ext')


def test_new_tool_spanning_projects_is_universal(monkeypatch):
    """The same plain intent seen in two projects is a shared need — the chip says `layer`."""
    _nearest_stub(monkeypatch, '')
    _projects_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'flatten nested json payloads', hits=(), n=0, project='alpha'),
              _find(now - 50, 'flatten nested json payloads', hits=(), n=0, project='beta')]
    _data, items = _collect(events=events)
    row = _only_gap(items)[1]
    assert row['scope']['kind'] == 'layer'
    assert row['projects'] == ['alpha', 'beta']


def test_new_tool_naming_a_project_goes_to_that_project(monkeypatch):
    """Evidence spans two projects, but the intent names one by subject — the tie goes to it."""
    _nearest_stub(monkeypatch, '')
    _projects_stub(monkeypatch)
    now = time.time()
    events = [_find(now - 100, 'sync the cashier invoice ledger', hits=(), n=0,
                    project='cashier-service-ai'),
              _find(now - 50, 'sync the cashier invoice ledger', hits=(), n=0, project='acme')]
    _data, items = _collect(events=events)
    assert _only_gap(items)[1]['scope'] == {'kind': 'project', 'name': 'cashier-service-ai',
                                            'path': ''}


def test_new_tool_in_one_project_stays_that_project(monkeypatch):
    """All the evidence sits in one project — the knowledge came out of that repo: project."""
    _nearest_stub(monkeypatch, '')
    _projects_stub(monkeypatch)
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'debt marker scanner helper',
                                          hits=(), n=0, project='cashier-service-ai')])
    row = _only_gap(items)[1]
    assert row['scope'] == {'kind': 'project', 'name': 'cashier-service-ai', 'path': ''}
    assert rs._retro_chip(row) == 'project: cashier-service-ai'


def test_new_tool_without_any_project_evidence_asks(monkeypatch):
    """A row whose only project is the unknown label carries no honest scope — `scope?`."""
    _nearest_stub(monkeypatch, '')
    now = time.time()
    events = [_find(now - 100, 'flatten nested json payloads', hits=(), n=0)]
    for event in events:
        event['project'] = '(unknown)'
    _data, items = _collect(events=events)
    row = _only_gap(items)[1]
    assert row['scope']['kind'] == '?'
    assert row['projects'] == []


# — names: the floor's, the card's, the base's derivation, or the honest ask —


def test_propose_rule_shape():
    """`tool_stats_retro_propose`: the documented order, ties toward the project."""
    propose = rs.tool_stats_retro_propose
    assert propose([]) == ('?', '')                                   # no evidence — ask
    assert propose(['(unknown)']) == ('?', '')
    # The selector's buckets: 'Other' names no subject; the shared buckets are a layer clue.
    assert propose(['Other']) == ('?', '')
    assert propose(['Clacoto (layer & plugins)']) == ('layer', '')
    assert propose(['Legacy (old core)', 'Other']) == ('layer', '')
    assert propose(['cashier-service-ai', 'Other']) == ('project', 'cashier-service-ai')
    assert propose(['cashier-service-ai', 'Clacoto (layer & plugins)']) \
        == ('project', 'cashier-service-ai')          # one concrete project: the tie rule wins
    assert propose(['alpha', 'beta']) == ('layer', '')               # spans repos — universal
    assert propose(['alpha']) == ('project', 'alpha')                # one home — the tie rule
    assert propose(['alpha', 'beta'], 'the alpha needs a ledger lock') == ('project', 'alpha')
    assert propose(['alpha-ai', 'beta-app'], 'alpha and beta disagree') == ('?', '')
    # A generic word of a repo's NAME names no subject: 'service' alone does not tie the row.
    assert propose(['cashier-service', 'beta'], 'check the payment service timeout') == ('layer', '')


def test_a_shape_word_of_a_repo_name_names_no_subject():
    """`_retro_text_names`: distinctive words only — the slug whole, or a word that means it."""
    assert rs._retro_text_names('cashier-service-ai', 'the Cashier invoice ledger')
    assert rs._retro_text_names('cashier-service-ai', 'cashier-service-ai needs a retry tool')
    assert not rs._retro_text_names('cashier-service-ai', 'the service returns 500')
    assert not rs._retro_text_names('cashier-service-ai', 'flatten nested json payloads')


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


def test_source_proposed_name_survives_validation(monkeypatch):
    """A card's `proposed` entry, validated, rides as it is: the name, the folder, the cct call;
    the chip honours the proposed scope too."""
    _nearest_stub(monkeypatch)                                # no collisions, no near tool
    now = time.time()
    entry = {'query': 'scan the repo for debt markers', 'what_i_did_instead': 'grep',
             'proposed': {'name': 'code_debt_scan', 'namespace': 'code_',
                          'scope': {'kind': 'layer'}}}
    records = [{'ts': now - 120, 'project': 'acme', 'card': 'c1', 'source': 'ext',
                'items': {'searched_not_found': [entry]}},
               {'ts': now - 60, 'project': 'acme', 'card': 'c2', 'source': 'ext',
                'items': {'searched_not_found': [dict(entry)]}}]
    _data, items = _collect(records=records)
    row = _only_gap(items)[1]
    assert row['action'] == 'new'
    assert row['proposed'] == {'name': 'code_debt_scan', 'namespace': 'code_',
                               'cct': 'cct code_.code_debt_scan', 'by': 'source'}
    assert row['scope']['kind'] == 'layer'                    # the source scope beat the rule


def test_proposed_scope_naming_an_untouched_project_is_dropped(monkeypatch):
    """The card may name the tool but not claim a project the row never saw; the name rides on,
    the folder falls to the topic word."""
    _nearest_stub(monkeypatch)
    _projects_stub(monkeypatch)
    now = time.time()
    entry = {'what': 'a yaml anchor resolver', 'where': 'tmp.py', 'reusable': True,
             'proposed': {'name': 'yaml_anchor_resolve', 'scope': 'project: other-repo'}}
    records = [{'ts': now - 120, 'project': 'acme', 'card': 'c1', 'source': 'ext',
                'items': {'hand_written': [entry]}},
               {'ts': now - 60, 'project': 'acme', 'card': 'c2', 'source': 'ext',
                'items': {'hand_written': [dict(entry)]}}]
    _data, items = _collect(records=records)
    row = _only_gap(items)[1]
    assert row['proposed']['by'] == 'source'
    assert row['proposed']['namespace'] == 'yaml_'
    assert row['proposed']['cct'] == 'cct yaml_.yaml_anchor_resolve'
    assert (row['scope']['kind'], row['scope']['name']) == ('project', 'acme')


def test_a_bad_proposal_is_derived_away(monkeypatch):
    """A name that misses the canonical shape is not a name: the base derives its own — from
    the folder of the nearest tool and the intent words in the spelling the names use."""
    _nearest_stub(monkeypatch)

    def _weak(query, records, limit=0, root=None, roots=None, tests=False):
        return {'name': 'code_lint_debt_scan', 'weight': 1.0, 'coverage': 0.1,
                'where': '/x/src/clacoto/code_/code_lint.py'}
    monkeypatch.setattr(rs, '_retro_nearest_detail',
                        lambda query, limit=3: [_weak(query, [])][:limit])
    now = time.time()
    entry = {'query': 'debt marker scanner temporary TODO finder', 'what_i_did_instead': 'grep',
             'proposed': {'name': 'ScanAllDebts'}}
    records = [{'ts': now - 120, 'project': 'acme', 'card': 'c1', 'source': 'ext',
                'items': {'searched_not_found': [entry]}},
               {'ts': now - 60, 'project': 'acme', 'card': 'c2', 'source': 'ext',
                'items': {'searched_not_found': [dict(entry)]}}]
    _data, items = _collect(records=records)
    assert _only_gap(items)[1]['proposed'] == {
        'name': 'code_debt_scan', 'namespace': 'code_',
        'cct': 'cct code_.code_debt_scan', 'by': 'derived'}


def test_a_taken_name_falls_to_the_honest_ask(monkeypatch):
    """A proposal that names an existing tool is not a name for a NEW one; when the derivation
    lands on the same taken word too, the row says `name?` — no invented second home."""
    monkeypatch.setattr(rs, '_retro_nearest', lambda query: '')
    monkeypatch.setattr(rs, '_retro_where', lambda tool, root='':
                        ('layer', '', 'clacoto.code_.code_debt_scan')
                        if tool == 'code_debt_scan' else ('', '', ''))
    monkeypatch.setattr(rs, '_retro_nearest_detail', lambda query, limit=6: [
        {'name': 'code_lint_debt_scan', 'weight': 1.0, 'coverage': 0.1,
         'where': '/x/src/clacoto/code_/code_lint.py'}])
    now = time.time()
    entry = {'query': 'debt marker scanner temporary TODO finder', 'what_i_did_instead': 'grep',
             'proposed': {'name': 'code_debt_scan', 'namespace': 'code_'}}
    records = [{'ts': now - 120, 'project': 'acme', 'card': 'c1', 'source': 'ext',
                'items': {'searched_not_found': [entry]}},
               {'ts': now - 60, 'project': 'acme', 'card': 'c2', 'source': 'ext',
                'items': {'searched_not_found': [dict(entry)]}}]
    _data, items = _collect(records=records)
    assert _only_gap(items)[1]['proposed'] == {'name': '', 'namespace': '', 'cct': '',
                                               'by': 'ask'}


def test_the_namespace_whose_tools_speak_wins_over_the_top_folder(monkeypatch):
    """A folder counts only when its OWN tools share a content word with the intent: 'duplicate
    code across repos' belongs to `code_` (its twin tools speak code), not to `circleci_`."""
    monkeypatch.setattr(rs, '_retro_nearest', lambda query: '')
    monkeypatch.setattr(rs, '_retro_nearest_detail', lambda query, limit=6: [
        {'name': 'circleci_board_snapshot', 'weight': 6.2, 'coverage': 0.5,
         'where': '/x/src/clacoto/circleci_/circleci_board.py'},
        {'name': 'deploy_smoke_applies', 'weight': 6.0, 'coverage': 0.5,
         'where': '/x/src/clacoto/deploy_/deploy_smoke.py'},
        {'name': 'code_twin_format', 'weight': 4.0, 'coverage': 0.4,
         'where': '/x/src/clacoto/code_/code_twin.py'},
        {'name': 'code_twin', 'weight': 3.0, 'coverage': 0.3,
         'where': '/x/src/clacoto/code_/code_twin.py'}])
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'duplicate code across repos',
                                          hits=(), n=0)])
    prop = _only_gap(items)[1]['proposed']
    assert prop['namespace'] == 'code_'                     # circleci_ and deploy_ said nothing
    assert prop['name'].startswith('code_duplicate')
    assert prop['cct'].startswith('cct code_.code_duplicate')
    assert prop['by'] == 'derived'


def test_no_speaking_namespace_asks_instead_of_guessing(monkeypatch):
    """When no namespace's tools share a content word with the intent the row says `name?` —
    the honest sibling of `scope?`, not a wrong name (the 'debt marker scanner' lesson)."""
    monkeypatch.setattr(rs, '_retro_nearest', lambda query: '')
    monkeypatch.setattr(rs, '_retro_nearest_detail', lambda query, limit=6: [
        {'name': 'tests_isolation_configure', 'weight': 2.5, 'coverage': 0.33,
         'where': '/x/src/clacoto/tests_/tests_isolation.py'},
        {'name': 'deploy_proof_verify', 'weight': 2.1, 'coverage': 0.17,
         'where': '/x/src/clacoto/deploy_/deploy_proof.py'},
        {'name': 'docs_blocks_block', 'weight': 2.1, 'coverage': 0.17,
         'where': '/x/src/clacoto/docs_/docs_blocks.py'}])
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'debt marker scanner temporary TODO finder',
                                          hits=(), n=0)])
    assert _only_gap(items)[1]['proposed'] == {'name': '', 'namespace': '', 'cct': '',
                                               'by': 'ask'}


def test_improve_row_identity_is_the_namespaced_cct_call(monkeypatch):
    """A bare function name takes its namespace from the walked module; a dotted module key
    keeps the folder it shows — the row states the call the owner types."""
    _nearest_stub(monkeypatch, where=('layer', '', 'clacoto.deploy_.deploy_precheck'))
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'precheck the deploy',
                                          hits=['deploy_precheck_main'], best=0.42)])
    assert _only_gap(items)[1]['proposed'] == {
        'name': 'deploy_precheck_main', 'namespace': 'deploy_', 'by': 'floor',
        'cct': 'cct deploy_.deploy_precheck_main'}
    _data, items = _collect(events=[_find(now - 90, 'read the prod logs',
                                          hits=['clacoto.sync.sync_cashier'], best=0.42)])
    assert _only_gap(items)[1]['proposed'] == {
        'name': 'sync_cashier', 'namespace': 'sync', 'by': 'floor',
        'cct': 'cct sync.sync_cashier'}


def test_derivation_without_any_tool_asks(monkeypatch):
    """No ranker hit at all — no namespace to speak: `name?`, the first content word is not a
    home the base would promise."""
    _nearest_stub(monkeypatch)                                # the ranker answers with nothing
    now = time.time()
    _data, items = _collect(events=[_find(now - 100, 'flatten nested json payloads',
                                          hits=(), n=0)])
    assert _only_gap(items)[1]['proposed'] == {'name': '', 'namespace': '', 'cct': '',
                                               'by': 'ask'}


def test_lexicon_spelling_prefers_the_stem_the_names_use():
    """`_retro_matter`: intent words in the spelling the inventories carry, filler out, the
    topic never repeated; with an empty lexicon the raw order answers."""
    matter = rs._retro_matter
    assert matter('debt marker scanner temporary TODO finder', {'debt', 'scan'}, 'code') \
        == ['debt', 'scan']
    assert matter('flatten nested json payloads', set(), '') == ['flatten', 'nested']
    assert matter('the code must scan code files', {'scan'}, 'code') == ['scan', 'files']
    assert matter('make a report helper', set(), 'report') == []
    assert rs._retro_lex_form('scanner', {'scan'}) == 'scan'
    assert rs._retro_lex_form('scanner', set()) == 'scanner'


# — fixtures —


def _find(t, query, hits=(), n=1, weak=True, session='s1', project='proj-a', best=0.0):
    # No cwd: the project label fallback answers (a synthetic /tmp cwd would be dropped).
    return {'kind': 'find', 't': t, 'query': query, 'hits': list(hits), 'n': n,
            'weak': weak, 'session': session, 'project': project, 'best': best}


# The fixtures attribute their records by the label 'proj-a' and no folder: the one project rule
# resolves a label the collection is rooted in (the report's own subject is a project by definition),
# which is what a machine-wide run of that project looks like from the journal's side.
_ROOT = '/srv/work/proj-a'


def _collect(events=(), miss_rows=(), journal=(), outcome_map=None, records=(), **over):
    over.setdefault('root', _ROOT)
    return rs.tool_stats_retro_collect(list(events), list(miss_rows), list(journal),
                                       dict(outcome_map or {}), list(records), **over)


def _only_gap(items):
    """The one candidate row of a test fixture: (gid, meta) — the gid is a decision id now."""
    assert len(items['gaps']) == 1, items['gaps']
    return next(iter(items['gaps'].items()))


def _nearest_stub(monkeypatch, answer='', where=None):
    monkeypatch.setattr(rs, '_retro_nearest', lambda query: answer)
    # The scope walk of an "improve" row is stubbed too — the suite never touches the real
    # inventories; `where` is the (kind, name, path) a named tool resolves to, none by default.
    found = where or ('', '', '')
    monkeypatch.setattr(rs, '_retro_where', lambda tool, root='': found)


def _projects_stub(monkeypatch):
    """The selector resolves a label against the machine's registry; the scope tests name their
    projects outright — the rule under test begins where the one project rule ends."""
    monkeypatch.setattr(rs, '_tool_stats_event_project',
                        lambda event, recipes_path='', root='', aliases=None:
                        event.get('project') or rs.TOOL_STATS_OTHER_BUCKET)
    monkeypatch.setattr(rs, '_tool_stats_bucket_for_label',
                        lambda label, root='': label or rs.TOOL_STATS_OTHER_BUCKET)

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
    rs._RETRO_DECISIONS_MEMO.clear()
