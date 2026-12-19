"""Checks for the console search log (item D) and the semantic palette kinds (item E).

Search: searchlog verdict tests, confident weak none unknown, semantic kind failure palette.
"""
import json
import subprocess
from datetime import datetime

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import (_tool_stats_aggregate, _tool_stats_search_verdict,
                                      _tool_stats_sections, tool_stats_kpi_value, tool_stats_model)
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


def test_verdict_old_event_by_score():
    """An old event without a verdict is classified by its stored top score (best coverage)."""
    assert _tool_stats_search_verdict({'hits': ['a'], 'best': 0.95}) == 'confident'
    assert _tool_stats_search_verdict({'hits': ['a'], 'best': 0.4}) == 'weak'
    assert _tool_stats_search_verdict({'hits': ['a'], 'top_score': 0.8}) == 'confident'


def test_verdict_old_scoreless_is_unknown_never_confident():
    """An old event with neither verdict nor score stays '?' (unknown) — never a confident ✓."""
    assert _tool_stats_search_verdict({'hits': ['a']}) == 'unknown'
    assert _tool_stats_search_verdict({'hits': ['a'], 'weak': True}) == 'unknown'


def test_searchlog_collapse_and_verdicts(tmp_path):
    """Identical queries collapse with a count; the verdict and tool ride in the item metadata."""
    events = [_find('capture a page', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 100),
              _find('capture a page', ['web_.shot.cap'], best=0.95, shown=['cap'], t=NOW - 50),
              _find('weak hit', ['x.y.z'], best=0.3, shown=['z'], t=NOW - 200),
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
    failures = next(s for s in runs_day['series'] if s['metric'] == 'failures')
    assert failures['kind'] == 'failure'
    top_fail = next(w for w in tools['widgets'] if w.get('id') == 'top_failures')
    assert top_fail['kind'] == 'failure'
    search = secs['search']
    finds_day = next(w for w in search['widgets'] if w.get('id') == 'finds_day')
    zero = next(s for s in finds_day['series'] if s['metric'] == 'zero')
    assert zero['kind'] == 'failure'
    hooks = secs['hooks']
    hooks_day = next(w for w in hooks['widgets'] if w.get('id') == 'hooks_day')
    denies = next(s for s in hooks_day['series'] if s['metric'] == 'denies')
    assert denies['kind'] == 'failure'
    deploy = secs['deploy']
    deploy_day = next(w for w in deploy['widgets'] if w.get('id') == 'deploy_day')
    failed = next(s for s in deploy_day['series'] if s['metric'] == 'fail_runs')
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
    assert miss['found'] == 'clacoto.tool_.tool_stats' and miss['used'] == 'tool_.tool_usage'
    assert any(w.get('id') == 'ranking_table' and w['type'] == 'table' for w in sea['widgets'])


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
    assert agg['outcome_used'] == 1 and agg['outcome_other'] == 1 and agg['outcome_unclear'] == 1
    assert agg['outcome_solved'] == 0 and agg['outcome_nothing'] == 1
    kpis = {w['id']: w for w in sea['widgets'] if w['type'] == 'kpi'}
    for kid in ('outcome_used_rate', 'outcome_other_rate', 'outcome_solved_rate',
                'outcome_unclear_count'):
        assert kid in kpis, kid
    # the count twin of the rate left the tile row: its numbers ride in the rate's tooltip now
    assert 'outcome_other_count' not in kpis
    assert kpis['outcome_other_rate']['label'] == 'Other tool used (inferred)'
    assert kpis['outcome_other_rate'].get('tip') == {'num': 'outcome_other', 'den': 'finds'}
    val = lambda kid: tool_stats_kpi_value(model, 'search', kpis[kid], days)
    assert abs(val('outcome_used_rate') - 25) < 1e-9
    assert abs(val('outcome_other_rate') - 25) < 1e-9
    assert val('outcome_solved_rate') == 0
    assert val('outcome_unclear_count') == 1
    assert kpis['outcome_other_rate'].get('invert') is True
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
        {'kind': 'find', 't': NOW - 120, 'cwd': '', 'session': 's1', 'project': 'cai',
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


def _model(tmp_path, events, **kw):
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
    return tool_stats_model(days=7, root=str(proj), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'),
                            outcome_cache_path=str(tmp_path / 'o.json'), **kw)


def _find(query, hits, best=None, verdict=None, t=None, shown=None):
    # a non-synthetic stand-in folder (basename 'proj'); /tmp cwds are dropped as synthetic
    e = {'kind': 'find', 't': t or NOW - 100, 'cwd': str('/home/x/proj'), 'query': query,
         'hits': hits, 'session': 's1'}
    if best is not None:
        e['best'] = best
    if verdict is not None:
        e['verdict'] = verdict
    if shown is not None:
        e['shown'] = shown
    return e