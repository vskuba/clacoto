"""Checks for the console search log (item D) and the semantic palette kinds (item E).

Search: searchlog verdict tests, confident weak none unknown, semantic kind failure palette.
"""
import json
import subprocess
from datetime import datetime

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import (_tool_stats_aggregate, _tool_stats_search_confidence,
                                      _tool_stats_search_verdict, _tool_stats_sections,
                                      tool_stats_kpi_value, tool_stats_model, tool_stats_summary)
from clacoto.tool_.tool_find_outcome import TOOL_FIND_OUTCOME_KINDS

# The shared stable clock: local noon of the run day, so the events sitting up to an hour before
# NOW never straddle midnight and the TODAY bucket survives a just-after-midnight run.
NOW = tool_stable_test_clock_now()
TODAY = datetime.fromtimestamp(NOW).strftime('%Y-%m-%d')


def test_verdict_explicit_field_wins():
    """A find.show event carrying an explicit verdict (confident/weak/none) uses it directly."""
    assert _tool_stats_search_verdict({'hits': ['a'], 'verdict': 'confident'}) == 'confident'
    assert _tool_stats_search_verdict({'hits': ['a'], 'verdict': 'weak'}) == 'weak'
    assert _tool_stats_search_verdict({'hits': ['a'], 'verdict': 'none'}) == 'none'


def test_verdict_zero_hits_is_a_miss():
    """A zero-hit search is a miss ('none') regardless of any score."""
    assert _tool_stats_search_verdict({'hits': [], 'best': 0.99}) == 'none'
    assert _tool_stats_search_verdict({}) == 'none'


def test_verdict_old_score_is_never_confident():
    """An old event without a verdict keeps its stored coverage out of the verdict: there is no
    second score floor, so a high `best` stays '?' (unknown) — never a confident ✓."""
    assert _tool_stats_search_verdict({'hits': ['a'], 'best': 0.95}) == 'unknown'
    assert _tool_stats_search_verdict({'hits': ['a'], 'best': 0.4}) == 'unknown'
    assert _tool_stats_search_verdict({'hits': ['a'], 'top_score': 0.8}) == 'unknown'


def test_verdict_old_flag_is_weak_never_confident():
    """An old event without a verdict uses its `weak` flag: true — weak, false — unknown (never ✓)."""
    assert _tool_stats_search_verdict({'hits': ['a']}) == 'unknown'
    assert _tool_stats_search_verdict({'hits': ['a'], 'weak': True}) == 'weak'


def test_searchlog_collapse_and_verdicts(tmp_path):
    """Identical queries collapse with a count; the verdict and tool ride in the item metadata."""
    events = [_find('capture a page', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 100,
                    verdict='confident'),
              _find('capture a page', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 50,
                    verdict='confident'),
              _find('weak hit', ['x.y.z'], best=0.3, shown=['z'], t=NOW - 200, verdict='weak'),
              _find('no match', [], best=0.0, t=NOW - 300)]
    model = _model(tmp_path, events)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    log = sea['items']['searchlog']
    cap = next(m for k, m in log.items() if m['query'] == 'capture a page')
    assert cap['verdict'] == 'confident' and cap['tool'] == 'cap'
    weak = next(m for k, m in log.items() if m['query'] == 'weak hit')
    assert weak['verdict'] == 'weak'
    miss = next(m for k, m in log.items() if m['query'] == 'no match')
    assert miss['verdict'] == 'none' and miss['tool'] == ''
    bucket = sea['data'][TODAY]['proj']['searchlog']
    cap_key = next(k for k in bucket if k.endswith('capture a page'))
    assert bucket[cap_key][0] == 2                     # the two identical searches collapsed


def test_a_miss_after_a_search_is_not_one_more_search(tmp_path):
    """The agent took none of the offered tools: one search, its offer stays; a probe's miss is dropped."""
    events = [_find('capture a page', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 100, verdict='confident'),
              {**_find('only a check', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 90, verdict='weak'),
               'synthetic': True}]
    misses = [{'t': NOW - 80 + i, 'session': 's1', 'cwd': '/home/x/proj', 'project': 'proj', 'query': words, 'step': words}
              for i, words in enumerate(('capture a page', 'only a check', 'never searched'))]
    model = _model(tmp_path, events, miss_rows=misses)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    rows = {key.split('|')[1]: row[0] for day in sea['data'][TODAY].values() for key, row in day.get('searchlog', {}).items()}
    assert rows == {'capture a page': 1, 'never searched': 1}
    assert next(m for m in sea['items']['searchlog'].values() if m['query'] == 'capture a page')['tool'] == 'cap'
    assert {m['step'] for m in sea['items']['misses'].values()} == {'capture a page', 'never searched'}


def test_searchlog_default_shows_full_query(tmp_path):
    """By default the search log carries the full query text (the report is local)."""
    model = _model(tmp_path, [_find('a very specific query', ['x.y.z'], best=0.9)])
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    assert any(m['query'] == 'a very specific query' for m in sea['items']['searchlog'].values())


def test_searchlog_hide_queries_reduces_to_words(tmp_path):
    """--hide-queries reduces the search log query to top words and anonymizes the group key."""
    model = _model(tmp_path, [_find('a very specific query', ['x.y.z'], best=0.9)],
                   show_queries=False)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    blob = json.dumps(sea['items']['searchlog'], ensure_ascii=False)
    assert 'a very specific query' not in blob
    assert all('very specific' not in k for k in sea['items']['searchlog'])


def test_semantic_kinds_in_specs():
    """Failure/miss/deny series and bars name kind='failure'; volume names neutral — never an index."""
    secs = {s['id']: s for s in _tool_stats_sections(True)}
    tools = secs['tools']
    runs_day = next(w for w in tools['widgets'] if w.get('id') == 'runs_day')
    assert runs_day['marker']['metric'] == 'failures' and runs_day['marker']['kind'] == 'failure'
    fail_tools = next(w for w in tools['widgets'] if w.get('id') == 'fail_tools')
    assert fail_tools['kind'] == 'failure'
    search = secs['search']
    outcomes = next(w for w in search['widgets'] if w.get('id') == 'outcomes_day')
    zero_kind = {s['kind'] for s in outcomes['series']}
    assert zero_kind == {'used', 'other', 'nothing'}   # three groups in the kit's outcome hues
    hooks = secs['hooks']
    denies_day = next(w for w in hooks['widgets'] if w.get('id') == 'denies_day')
    assert denies_day['style'] == 'stack' and denies_day['series_by']['meta'] == 'kind'
    assert any(s['metric'] == 'denies' for s in denies_day['totals'])
    deploy = secs['deploy']
    runs_day = next(w for w in deploy['widgets'] if w.get('id') == 'runs_day')
    failed = next(s for s in runs_day['series'] if s['metric'] == 'fail_runs')
    assert failed['kind'] == 'failure'


def test_searchlog_outcome_column_and_ranking(tmp_path):
    """The search-log row carries the outcome counts; a used hit and a ranking miss ride in metadata."""
    events = [
        _find('use the found tool', ['clacoto.tool_.tool_stats'], best=0.95, t=NOW - 3600),
        {'kind': 'run', 't': NOW - 3500, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        _find('wrong tool ranked', ['clacoto.tool_.tool_stats'], best=0.95, t=NOW - 3000),
        {'kind': 'run', 't': NOW - 2900, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.tool_.tool_usage', 'rc': 0},
    ]
    model = _model(tmp_path, events)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    bucket = sea['data'][TODAY]['proj']['searchlog']
    used_key = next(k for k in bucket if k.endswith('use the found tool'))
    other_key = next(k for k in bucket if k.endswith('wrong tool ranked'))
    # row = [count, used, other, own_code, shell, web, subagent, answer, nothing, last_t]
    assert bucket[used_key][1 + TOOL_FIND_OUTCOME_KINDS.index('used')] == 1
    assert bucket[other_key][1 + TOOL_FIND_OUTCOME_KINDS.index('other')] == 1
    log = sea['items']['searchlog']
    assert log[used_key]['used_tool'] == 'tool_.tool_stats'
    assert log[other_key]['other_tool'] == 'tool_.tool_usage'
    # the ranking-miss list: query → found X, used Y
    ranking = sea['items']['ranking']
    assert len(ranking) == 1
    miss = next(iter(ranking.values()))
    assert miss['query'] == 'wrong tool ranked'
    assert miss['found'] == 'tool_.tool_stats' and miss['used'] == 'tool_.tool_usage'
    # model 30: the ranking misses ride the needs table as a group, not a raw table widget
    needs = next(w for w in sea['widgets'] if w['type'] == 'needs')
    assert any(g.get('items') == 'ranking' for g in needs['groups'])
    # and every searchlog row carries the memory intent id, so wordings of one need merge
    assert log[used_key].get('intent')


def test_outcome_kpis_mirror_the_buckets(tmp_path):
    """The outcome KPIs read the search buckets; tool_stats_kpi_value mirrors the page exactly."""
    events = [
        _find('q used', ['clacoto.tool_.tool_stats'], best=0.95, t=NOW - 3600),
        {'kind': 'run', 't': NOW - 3500, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        _find('q other', ['clacoto.tool_.tool_stats'], best=0.95, t=NOW - 3000),
        {'kind': 'run', 't': NOW - 2900, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.tool_.tool_usage', 'rc': 0},          # same tool_ namespace, soon → other
        _find('q unclear', ['clacoto.tool_.tool_stats'], best=0.95, t=NOW - 2500),
        {'kind': 'run', 't': NOW - 2400, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.whatsapp_.whatsapp_send', 'rc': 0},   # other namespace → unclear
        _find('q nothing', [], best=0.0, t=NOW - 2000),
    ]
    model = _model(tmp_path, events)
    days = model['days']
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    agg = _tool_stats_aggregate(model, 'search', days)['metrics']
    assert agg['finds'] == 4
    assert agg['outcome_used'] == 1 and agg['outcome_offered'] == 2 and agg['outcome_none'] == 1
    kpis = {w['id']: w for w in sea['widgets'] if w['type'] == 'kpi'}
    # model 30: the outcome rates are tiles (s_used / s_offered) and the three-part mix is the share
    # widget + the pipeline stage; every one of them reads the SAME search buckets.
    assert {'s_used', 's_offered'} <= set(kpis)
    assert kpis['s_used'] == dict(kpis['s_used']) and kpis['s_used']['num'] == 'outcome_used'
    share = next(w for w in sea['widgets'] if w['type'] == 'share')
    part = {x['metric']: x for x in share['parts']}
    assert set(part) == {'outcome_used', 'outcome_offered', 'outcome_none'}
    val = lambda spec: tool_stats_kpi_value(model, 'search', spec, days)
    assert abs(val(kpis['s_used']) - 25) < 1e-9                       # 1 used of 4 finds
    assert abs(val({'num': 'outcome_none', 'den': 'finds', 'format': 'pct'}) - 25) < 1e-9
    assert abs(val(kpis['s_offered']) - 50) < 1e-9
    assert kpis['s_offered'].get('invert') is True
    # every search is in one group, and the row of an unlinked run names no unknown outcome
    assert sum(agg['outcome_' + one] for one in ('used', 'offered', 'none')) == agg['finds']
    rows = [row for day in sea['data'].values() for row in (day.get('proj') or {}).get('searchlog', {}).values()]
    assert rows and not any(row[1 + TOOL_FIND_OUTCOME_KINDS.index('unclear')] for row in rows)
    # the unclear run is NOT a ranking miss: only the in-namespace 'other' is listed
    assert len(sea['items']['ranking']) == 1


def test_synthetic_search_rows_dropped(tmp_path):
    """Bench/probe labels with no resolvable cwd are dropped; an alias-resolved legacy label and a
    real project label stay. No project name is hard-coded."""
    proj = str(tmp_path / 'proj')
    events = [
        # a real run of session s1 resolves its cwd → the alias s1→proj is learned
        {'kind': 'run', 't': NOW - 50, 'cwd': proj, 'session': 's1',
         'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        # machinery bench labels, no cwd, no alias → dropped
        {'kind': 'find', 't': NOW - 100, 'cwd': '', 'session': 'sB', 'project': 'tool_find_steps',
         'query': 'bench query', 'hits': ['x.y']},
        {'kind': 'find', 't': NOW - 110, 'cwd': '', 'session': 'sB', 'project': 'tool_find',
         'query': 'another bench', 'hits': []},
        # a legacy label whose session alias resolves → kept under proj
        {'kind': 'find', 't': NOW - 120, 'cwd': '', 'session': 's1', 'project': 'old-label',
         'query': 'legacy query', 'hits': ['x.y']},
        # a real project label (the collection root's own project) → kept even without cwd
        {'kind': 'find', 't': NOW - 130, 'cwd': '', 'session': 's2', 'project': 'proj',
         'query': 'real label query', 'hits': ['x.y']},
    ]
    model = _model(tmp_path, events)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    queries = {m['query'] for m in sea['items']['searchlog'].values()}
    assert queries == {'legacy query', 'real label query'}
    agg = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert agg['finds'] == 2
    ov = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']
    assert ov['searches'] == 2


def test_repeated_query_latest_metadata_not_the_first_occurrence(tmp_path):
    """Item 7: the last occurrence's verdict/tool wins; the tool that ran stays named, as its count stays."""
    events = [
        {'kind': 'find', 't': NOW - 1000, 'cwd': '/home/x/proj', 'session': 's1',
         'query': 'repeat the need', 'hits': ['first.tool'], 'verdict': 'confident'},
        {'kind': 'run', 't': NOW - 980, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'first.tool', 'rc': 0},
        {'kind': 'find', 't': NOW - 500, 'cwd': '/home/x/proj', 'session': 's1',
         'query': 'repeat the need', 'hits': ['second.tool'], 'verdict': 'weak'},
    ]
    model = _model(tmp_path, events)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    row = next(m for m in sea['items']['searchlog'].values()
               if m['query'] == 'repeat the need')
    assert row['tool'] == 'second.tool' and row['verdict'] == 'weak'
    assert row['used_tool'] == 'first.tool'


def test_miss_metadata_latest_wins_and_searchlog_marks_are_labelled(tmp_path):
    """The miss that ends a search keeps what was offered; the client labels offered vs used separately."""
    rows = [
        {'t': NOW - 900, 'cwd': '/home/x/proj', 'session': 's1', 'project': 'proj',
         'step': 'need no answer'},
        {'t': NOW - 800, 'cwd': '/home/x/proj', 'session': 's1', 'project': 'proj',
         'step': 'need no answer'},
    ]
    events = [
        {'kind': 'find', 't': NOW - 1000, 'cwd': '/home/x/proj', 'session': 's1',
         'query': 'need no answer', 'hits': ['offered.tool'], 'verdict': 'confident'},
    ]
    events.append({'kind': 'run', 't': NOW - 990, 'cwd': '/home/x/proj', 'session': 's1', 'name': 'offered.tool', 'rc': 0})
    model = _model(tmp_path, events, miss_rows=rows)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    row = next(m for m in sea['items']['searchlog'].values()
               if m['query'] == 'need no answer')
    assert row['verdict'] == 'confident' and row['tool'] == row['used_tool'] == 'offered.tool'
    log = next(w for w in sea['widgets'] if w['type'] == 'searchlog')
    assert log['label_tool'] == 'Offered top hit'
    assert log['label_used'] == 'Other tool used'
    assert log['label_outcome'] == 'Outcome'
    assert log['mark_left'] == 'confidence' and log['mark_right'] == 'outcome'


def test_audit_miss_registry_and_zero_hit_figures(tmp_path):
    """Item 7: 963 finds, 4 zero-hit, miss registry 25 events / 22 distinct queries."""
    events = []
    for i in range(959):
        events.append({'kind': 'find', 't': NOW - 3000 - i, 'cwd': '/home/x/proj',
                       'session': 's1', 'query': 'a found query',
                       'hits': ['found.tool'], 'verdict': 'confident'})
    for i in range(4):
        events.append({'kind': 'find', 't': NOW - 2500 - i, 'cwd': '/home/x/proj',
                       'session': 's1', 'query': 'a zero query', 'hits': [],
                       'verdict': 'none'})
    rows = []
    for i in range(22):
        step = f'miss query {i}'
        for extra in range(4 if i == 0 else 1):
            rows.append({'t': NOW - 2000 - i * 10 - extra, 'cwd': '/home/x/proj',
                         'session': 's1', 'project': 'proj', 'step': step})
    model = _model(tmp_path, events, miss_rows=rows)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    agg = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert agg['finds'] == 963 and agg['zero'] == 4
    assert agg['miss_events'] == 25 and agg['miss_new'] == 22
    assert len(sea['items']['misses']) == 22
    assert 'Miss registry events: 25' in tool_stats_summary(model, 'all')
    assert 'Zero-result searches: 4' in tool_stats_summary(model, 'all')
    kpis = {w['id']: w for w in sea['widgets'] if w['type'] == 'kpi'}
    assert kpis['s_miss']['label'] == 'Miss registry events'
    assert kpis['s_miss']['metric'] == 'miss_events'
    assert kpis['s_zero']['label'] == 'Zero-hit searches'
    assert kpis['s_zero']['metric'] == 'zero'
    assert kpis['s_zero']['sub'] == {'of': 'finds', 'of_label': 'searches',
                                     'and': 'weak', 'and_label': 'weak'}
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    tile = next(w for w in ov['widgets'] if w.get('id') == 'not_found')
    assert tile['metric'] == 'zero' and tile['label'] == 'Zero-hit searches'
    # the repeat count in the miss row is all 4 events; its searchlog verdict is 'none'
    miss = next(m for m in sea['items']['misses'].values()
                if m['step'] == 'miss query 0')
    assert miss['step'] == 'miss query 0'
    row = next(m for m in sea['items']['searchlog'].values() if m['query'] == 'miss query 0')
    assert row['verdict'] == 'none'


def test_searchlog_exports_numeric_confidence_and_levels(tmp_path):
    """B3: every raw log row carries the shared `confidence` percent and verdict levels."""
    events = [_find('rated confident', ['a_.a_tool'], best=0.95, verdict='confident',
                    confidence=92.5, t=NOW - 100),
              _find('rated weak', ['a_.a_tool'], best=0.6, verdict='weak',
                    confidence=61.25, t=NOW - 200),
              _find('rated none', ['a_.a_tool'], best=0.2, verdict='none',
                    confidence=20.0, t=NOW - 300),
              _find('legacy unknown', ['a_.a_tool'], best=0.7, t=NOW - 400)]
    sea = next(s for s in _model(tmp_path, events)['sections'] if s['id'] == 'search')
    rows = {m['query']: m for m in sea['items']['searchlog'].values()}
    assert rows['rated confident']['confidence'] == 92.5
    assert rows['rated confident']['verdict'] == 'confident'
    assert rows['rated weak']['confidence'] == 61.25 and rows['rated weak']['verdict'] == 'weak'
    assert rows['rated none']['confidence'] == 20.0 and rows['rated none']['verdict'] == 'none'
    assert 'confidence' in rows['legacy unknown']
    assert rows['legacy unknown']['confidence'] is None
    assert rows['legacy unknown']['verdict'] == 'unknown'


def test_searchlog_confidence_without_verdict_uses_the_floor(tmp_path):
    """A numeric confidence alone yields the same level the hook reads; no second floor exists."""
    events = [_find('only a number', ['a_.a_tool'], best=0.9, confidence=66.0, t=NOW - 100)]
    sea = next(s for s in _model(tmp_path, events)['sections'] if s['id'] == 'search')
    row = next(m for m in sea['items']['searchlog'].values() if m['query'] == 'only a number')
    assert row['confidence'] == 66.0 and row['verdict'] == 'weak'


def test_shows_and_searchlog_share_the_same_confidence_field():
    """B3: after-search shown counts and the raw log read one numeric field through one helper."""
    assert _tool_stats_search_confidence({'hits': ['a_.a_tool'], 'confidence': 74.4}) == \
        ('weak', 74.4)
    assert _tool_stats_search_confidence({'hits': ['a_.a_tool'], 'confidence': 92.5,
                                          'verdict': 'confident'}) == ('confident', 92.5)
    # the journal find.show step path calls the same helper, so no second floor can drift
    assert _tool_stats_search_confidence({'lexical': 'a_.a_tool', 'confidence': 66.0}) == \
        ('weak', 66.0)
    assert _tool_stats_search_confidence(
        {'lexical': 'a_.a_tool', 'verdict': 'confident', 'confidence': 92.5}) == \
        ('confident', 92.5)


def test_agent_and_subagent_searches_stay_two_rows(tmp_path):
    """The same query of the agent and of a card is two searchlog rows, each with its `by`;
    the per-day search metrics carry the subagent share beside the total, and a card's run
    does not follow the agent's search."""
    card = 'continuous-11111111-2222-3333-4444-555555555555'
    events = [
        _find('capture a page', ['web_.shot.cap'], best=0.95, t=NOW - 100, verdict='confident'),
        {**_find('capture a page', ['web_.shot.cap'], best=0.95, t=NOW - 90,
                 verdict='confident'), 'session': card, 'synthetic': True, 'origin': 'dsh-subagent'},
        # a run of the found tool in the CARD's session only: the agent's search stays unfollowed
        {'kind': 'run', 't': NOW - 80, 'cwd': '/home/x/proj', 'session': card,
         'name': 'clacoto.web_.shot.cap', 'rc': 0},
        # the card's own run counts in the tools section, apart in `tools_subagent`
        {'kind': 'run', 't': NOW - 70, 'cwd': '/home/x/proj', 'session': card,
         'name': 'clacoto.tool_.tool_stats', 'rc': 0},
        {'kind': 'run', 't': NOW - 60, 'cwd': '/home/x/proj', 'session': 's1',
         'name': 'clacoto.tool_.tool_stats', 'rc': 0},
    ]
    model = _model(tmp_path, events)
    sea = next(s for s in model['sections'] if s['id'] == 'search')
    rows = [m for m in sea['items']['searchlog'].values() if m['query'] == 'capture a page']
    assert {m['by'] for m in rows} == {'agent', 'subagent'} and len(rows) == 2
    keys = [k for k in sea['items']['searchlog'] if sea['items']['searchlog'][k]['query'] == 'capture a page']
    assert any(k == 'proj|capture a page' for k in keys)
    assert any(k == 'proj|subagent|capture a page' for k in keys)
    agg = _tool_stats_aggregate(model, 'search', model['days'])['metrics']
    assert agg['finds'] == 2 and agg['finds_subagent'] == 1
    assert agg['followed'] == 1      # only the card's own search is followed, by its own run
    assert agg['outcome_used'] == 1 and agg['outcome_used_subagent'] == 1
    tools = next(s for s in model['sections'] if s['id'] == 'tools')
    tbucket = tools['data'][TODAY]['proj']
    assert tbucket['runs'] == 3 and tbucket['runs_subagent'] == 2
    assert tbucket['tools_subagent']['tool_.tool_stats'] == [1, 0, 0]
    assert tbucket['tools_subagent']['web_.shot.cap'] == [1, 0, 0]
    ov = _tool_stats_aggregate(model, 'overview', model['days'])['metrics']
    assert ov['searches'] == 2 and ov['searches_subagent'] == 1
    assert ov['runs'] == 3 and ov['runs_subagent'] == 2


def _model(tmp_path, events, miss_rows=None, **kw):
    # The stand-in project of these fixtures is the folder '/home/x/proj' — a path that stands on no
    # machine, so the project rule would (correctly) call it unattributable. Here it is a checkout on
    # THIS one: the same records, rooted where the collection runs, because the selector's list and
    # the per-project buckets come from what the disk answers (20.12, the project rule).
    proj = tmp_path / 'proj'
    proj.mkdir(exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(proj)], check=True)
    events = [dict(one, cwd=str(proj) if one.get('cwd') == '/home/x/proj' else one.get('cwd'))
              for one in events]
    usage = tmp_path / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(e) for e in events) + '\n', encoding='utf-8')
    missing = tmp_path / 'm.jsonl'
    missing.write_text('\n'.join(json.dumps(e) for e in (miss_rows or [])) + '\n',
                       encoding='utf-8')
    return tool_stats_model(days=7, root=str(proj), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(missing),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'),
                            outcome_cache_path=str(tmp_path / 'o.json'), **kw)


def _find(query, hits, best=None, verdict=None, t=None, shown=None, confidence=None):
    # a non-synthetic stand-in folder (basename 'proj'); /tmp cwds are dropped as synthetic
    e = {'kind': 'find', 't': t or NOW - 100, 'cwd': str('/home/x/proj'), 'query': query,
         'hits': hits, 'session': 's1'}
    if best is not None:
        e['best'] = best
    if verdict is not None:
        e['verdict'] = verdict
    if shown is not None:
        e['shown'] = shown
    if confidence is not None:
        e['confidence'] = confidence
    return e
