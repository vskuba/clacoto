"""Checks for the console search log (item D) and the semantic palette kinds (item E).

Search: searchlog verdict tests, confident weak none unknown, semantic kind failure palette.
"""
import json
import time
from datetime import datetime

from clacoto.tool_.tool_stats import (_tool_stats_search_verdict, _tool_stats_sections,
                                      tool_stats_model)

NOW = time.time()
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


def _model(tmp_path, events, **kw):
    usage = tmp_path / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(e) for e in events) + '\n', encoding='utf-8')
    return tool_stats_model(days=7, root=str(tmp_path / 'proj'), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'), **kw)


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