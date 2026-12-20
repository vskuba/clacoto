"""Checks for the rebuilt Recipes section: the chains that really happen — assembled by search,
actually executed (the SAME deduped run source the Tools section counts), and the save candidates
whose step refs resolve to an existing file:function — with privacy and the DOM/JSON KPI mirror.

Search: recipes chains tests, assembled executed candidates, chain gap collapse, recipe KPI mirror.
"""
import json
from datetime import datetime
from pathlib import Path

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import (_tool_stats_aggregate, _tool_stats_sections,
                                      tool_stats_kpi_value, tool_stats_model)
from clacoto.tool_.tool_stats_recipes import (TOOL_STATS_RECIPE_CANDIDATE_MIN,
                                              tool_stats_recipes_collect)

NOW = tool_stable_test_clock_now()
TODAY = datetime.fromtimestamp(NOW).strftime('%Y-%m-%d')
CWD = '/home/x/proj'                       # a non-synthetic stand-in folder (basename 'proj')


# ── Source 1: chains the search assembled ──

def test_assembled_chain_buckets_and_verdicts():
    """A 2+ step search row is an assembled chain: per-step verdicts, saved flag, ×N collapse."""
    steps = [_step('capture', 'web_.shot', score=0.9, verdict='confident'),
             _step('check', 'x.y', weak=True)]
    imp = [_chain('capture then check', steps, NOW - 100, saved={'title': 'r1'}),
           _chain('capture then check', steps, NOW - 50)]
    data, items = tool_stats_recipes_collect([], imp, CWD, NOW)
    bucket = data[TODAY]['proj']
    assert bucket['assembled'] == 2
    key = next(k for k in bucket['chains'] if k.endswith('capture then check'))
    assert bucket['chains'][key][0] == 2          # the two identical searches collapsed
    meta = items['chains'][key]
    assert meta['tools'] == ['web_.shot', 'x.y']
    assert meta['verdicts'] == ['confident', 'weak']
    assert meta['saved'] is True
    assert meta['query'] == 'capture then check'


def test_legacy_command_row_is_a_chain():
    """A legacy row carrying `command` instead of `kind` still counts as a chain by its 2+ steps."""
    row = _chain('legacy chain', [_step('a', 'a_.a', score=0.9), _step('b', 'b_.b', score=0.9)],
                 NOW - 100)
    del row['kind']
    row['command'] = 'bin/cai find "legacy chain"'
    data, items = tool_stats_recipes_collect([], [row], CWD, NOW)
    assert data[TODAY]['proj']['assembled'] == 1
    assert len(items['chains']) == 1


def test_flat_search_is_not_a_chain():
    """A one-step (flat) search row is not an assembled chain."""
    imp = [_chain('flat query', [_step('a', 'a_.a', score=0.9)], NOW - 100, kind='flat')]
    data, items = tool_stats_recipes_collect([], imp, CWD, NOW)
    assert items['chains'] == {}
    assert all(b.get('assembled', 0) == 0 for d in data.values() for b in d.values())


def test_step_verdict_explicit_and_weak_flag():
    """An explicit verdict wins; a low score is not a second verdict; an old `weak` flag is
    weak, a scoreless step without it stays 'unknown' (never ✓), and no tool is a miss."""
    steps = [_step('a', 'a_.a', verdict='confident'), _step('b', 'b_.b', verdict='weak'),
             _step('c', 'c_.c', score=0.9, weak=False), _step('d', 'd_.d', score=0.3, weak=True),
             _step('e', None)]
    imp = [_chain('q', steps, NOW - 100)]
    _data, items = tool_stats_recipes_collect([], imp, CWD, NOW)
    meta = next(iter(items['chains'].values()))
    assert meta['verdicts'] == ['confident', 'weak', 'unknown', 'weak', 'none']


# ── Source 2: chains actually executed (the usage run source, like Tools) ──

def test_executed_chain_collapses_repeats():
    """Consecutive repeats of one tool collapse: a→a→b is the chain a→b."""
    events = [_run('a_.a', NOW - 300), _run('a_.a', NOW - 290), _run('b_.b', NOW - 280)]
    data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    assert data[TODAY]['proj']['exec_total'] == 1
    meta = next(iter(items['executed'].values()))
    assert meta['tools'] == ['a_.a', 'b_.b']


def test_executed_chain_cut_at_gap():
    """Two runs farther apart than the gap are not one chain."""
    events = [_run('a_.a', NOW - 1000), _run('b_.b', NOW - 100)]
    data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    assert items['executed'] == {}
    assert all(b.get('exec_total', 0) == 0 for d in data.values() for b in d.values())


def test_executed_chain_cut_at_new_find():
    """A new usage find between two runs cuts the chain."""
    events = [_run('a_.a', NOW - 300), _find('flat', NOW - 200), _run('b_.b', NOW - 100)]
    data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    assert items['executed'] == {}


def test_executed_chain_followed_by_chain_search():
    """A chain search (a find show impression with 2+ steps) before the runs marks it followed."""
    steps = [_step('a', 'a_.a', score=0.9), _step('b', 'b_.b', score=0.9)]
    imp = [_chain('do a then b', steps, NOW - 300)]
    events = [_run('a_.a', NOW - 200), _run('b_.b', NOW - 100)]
    data, items = tool_stats_recipes_collect(events, imp, CWD, NOW)
    assert data[TODAY]['proj']['exec_total'] == 1
    assert data[TODAY]['proj']['exec_followed'] == 1
    meta = next(iter(items['executed'].values()))
    assert meta['task'] == 'do a then b'


def test_executed_single_tool_is_not_a_chain():
    """A lone tool (even repeated) is not a chain of 2+ different tools."""
    events = [_run('a_.a', NOW - 300), _run('a_.a', NOW - 200)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    assert items['executed'] == {}


def test_executed_reads_usage_runs_not_only_journal():
    """The executed chains read the usage run events (the Tools source), not just journal tool.run."""
    events = [_run('a_.a', NOW - 300), _run('b_.b', NOW - 200)]
    data, items = tool_stats_recipes_collect(events, [], CWD, NOW, journal=[])
    assert data[TODAY]['proj']['exec_total'] == 1   # journal empty, yet the usage runs build a chain


def test_extension_runs_dropped_before_chaining():
    """An extension-origin run (machinery, not a task step) is dropped before chaining:
    a → [extension] → b becomes a → b; an extension-only sequence builds no chain."""
    origin = lambda raw, key: 'extension' if key in ('ext.driver', 'board') else 'project'
    events = [_run('a_.a', NOW - 300), _run('ext.driver', NOW - 250), _run('b_.b', NOW - 200)]
    data, items = tool_stats_recipes_collect(events, [], CWD, NOW, origin=origin)
    assert data[TODAY]['proj']['exec_total'] == 1
    meta = next(iter(items['executed'].values()))
    assert meta['tools'] == ['a_.a', 'b_.b']        # the extension driver is gone, a→b chained
    # extension-only runs (with a dotless board name) build no chain at all
    events2 = [_run('ext.driver', NOW - 300), _run('board', NOW - 200)]
    _data2, items2 = tool_stats_recipes_collect(events2, [], CWD, NOW, origin=origin)
    assert items2['executed'] == {}


# ── Source 3: candidates ──

def test_candidate_command_resolves_and_passes_save_validator(tmp_path):
    """A non-assembled candidate's command resolves every step to an existing file:function and
    passes tool_recipe_save's own ref check on a temp project tree."""
    from clacoto.tool_.recipe.tool_recipe_save import (_tool_recipe_build, _tool_recipe_parse,
                                                       _tool_recipe_roots, _tool_recipe_verify_steps)
    proj = tmp_path / 'proj'
    tools_dir = proj / '.clacoto' / 'tools'
    (tools_dir / 'demo_').mkdir(parents=True)
    (tools_dir / 'demo_' / 'demo_alpha.py').write_text('def demo_alpha():\n    return 1\n', encoding='utf-8')
    (tools_dir / 'demo_' / 'demo_beta.py').write_text('def demo_beta():\n    return 2\n', encoding='utf-8')
    cwd = str(proj)
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('demo_.demo_alpha', NOW - 300, session=sess, cwd=cwd),
                   _run('demo_.demo_beta', NOW - 200, session=sess, cwd=cwd)]
    _data, items = tool_stats_recipes_collect(events, [], cwd, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['assembled'] is False
    assert meta['needs_manual'] is False
    cmd = meta['command']
    assert 'tool_recipe_save' in cmd
    assert 'demo_/demo_alpha.py:demo_alpha' in cmd
    assert 'demo_/demo_beta.py:demo_beta' in cmd
    # run the save tool's own parser + ref validator on the command (no write): no dead steps
    import shlex
    argv = shlex.split(cmd)[2:]                # drop 'cct tool_.recipe.tool_recipe_save'
    ns = _tool_recipe_parse(argv)
    assert ns is not None
    recipe = _tool_recipe_build(ns)
    roots = _tool_recipe_roots([str(tools_dir)])
    _fixed, problems, _notes = _tool_recipe_verify_steps(recipe, roots)
    assert problems == []


def test_candidate_unresolved_step_marks_needs_manual():
    """A step that resolves to no existing file:function marks the candidate 'needs manual refs';
    its command is the id-only one — the save builder re-resolves the refs from the cache itself."""
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW, catalog=[])
    meta = next(iter(items['executed'].values()))
    assert meta['assembled'] is False
    assert meta['needs_manual'] is True
    assert meta['command'] == 'cct tool_.recipe.tool_recipe_save --candidate ' + meta['id']


def test_no_candidate_when_search_assembles_the_chain():
    """A sequence the search assembles (a contiguous part of an assembled chain) is not a candidate."""
    steps = [_step('a', 'a_.a', score=0.9), _step('b', 'b_.b', score=0.9)]
    imp = [_chain('do a then b', steps, NOW - 400)]
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, imp, CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['assembled'] is True
    assert meta['command'] == ''
    assert meta['needs_manual'] is False


def test_candidate_threshold():
    """Below the threshold a non-assembled sequence is not counted as a candidate by the KPI."""
    events = [_run('a_.a', NOW - 300, session='s1'), _run('b_.b', NOW - 200, session='s1')]
    model = _model_from([], events)
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    cand = next(w for w in rec['widgets'] if w.get('id') == 'candidates')
    assert tool_stats_kpi_value(model, 'recipes', cand, model['days']) == 0


# ── privacy ──

def test_hide_queries_reduces_chain_query_and_candidate_task():
    """--hide-queries reduces the assembled chain query and the candidate task text."""
    steps = [_step('a', 'a_.a', score=0.9), _step('b', 'b_.b', score=0.9)]
    imp = [_chain('a very specific query', steps, NOW - 400),
           _chain('a very specific query', steps, NOW - 350)]
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, imp, CWD, NOW, show_queries=False)
    blob = json.dumps(items, ensure_ascii=False)
    assert 'a very specific query' not in blob
    assert all('very specific' not in k for k in items['chains'])


# ── the KPI mirror (DOM == --json) ──

def test_recipes_kpi_mirror():
    """Every Recipes KPI's Python value matches the bucket aggregation the page mirrors."""
    steps = [_step('a', 'a_.a', score=0.9), _step('b', 'b_.b', score=0.9)]
    imp = [_chain('do a then b', steps, NOW - 400), _chain('do a then b', steps, NOW - 300)]
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 250, session=sess), _run('b_.b', NOW - 200, session=sess)]
    events += [_run('c_.c', NOW - 150, session='s4'), _run('d_.d', NOW - 120, session='s4')]
    model = _model_from(imp, events)
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    days = model['days']
    agg = _tool_stats_aggregate(model, 'recipes', days)
    kpis = {w['id']: w for w in rec['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'recipes', kpis[kid], days)
    assert val('assembled') == agg['metrics']['assembled'] == 2
    assert val('exec_total') == agg['metrics']['exec_total'] == 4
    tile = kpis['exec_total']
    assert tile['state'] == 'flat' and tile['sub_agg'] == 'exec_distinct'
    assert len(agg['items']['executed']) == 2        # a\u2192b and c\u2192d (the tile's sub line)
    assert val('total') == agg['metrics'].get('total', 0)
    # a→b is assembled by the search → not a candidate; c→d (seen once) is below the threshold
    assert val('candidates') == 0


def test_candidate_kpi_mirror_counts_non_assembled_threshold():
    """The candidate KPI counts non-assembled sequences reaching the threshold, mirroring the page."""
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    model = _model_from([], events)
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    cand = next(w for w in rec['widgets'] if w.get('id') == 'candidates')
    assert TOOL_STATS_RECIPE_CANDIDATE_MIN == 3
    assert tool_stats_kpi_value(model, 'recipes', cand, model['days']) == 1


def test_overview_recipe_kpi_is_executed_chains():
    """The redesign (20.12): the Recipes number stays on the Recipes page — the Overview carries
    six health tiles and no per-section KPI, so `exec_total` reads from the Recipes buckets there."""
    events = [_run('a_.a', NOW - 300), _run('b_.b', NOW - 200)]
    model = _model_from([], events)
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    assert not [w for w in ov['widgets'] if w.get('id') in ('recipes_exec', 'recipes_run')]
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    kpi = next(w for w in rec['widgets'] if w.get('id') == 'exec_total')
    assert tool_stats_kpi_value(model, 'recipes', kpi, model['days']) == 1
    # Audit Recipes wording: 609 chain EXECUTIONS, not 609 distinct chains.
    assert kpi['label'] == 'Chain runs' and kpi['sub_word'] == 'distinct chains'


def test_recipes_section_vocab():
    """The Recipes section carries the three console widgets and the five card KPIs; candidates cap at 10."""
    rec = next(s for s in _tool_stats_sections(True) if s['id'] == 'recipes')
    types = {w['type'] for w in rec['widgets']}
    # model 30 (the Recipes redesign): pipeline + decide-now + assembled + drawer + knobs;
    # the raw chainlog/recipelog are gone (memory records were recipes — bug 6)
    assert {'pipeline', 'assembled', 'candidates', 'execlog', 'knobs'} <= types
    assert 'recipelog' not in types and 'chainlog' not in types
    kids = {w['id'] for w in rec['widgets'] if w['type'] == 'kpi'}
    assert {'assembled', 'exec_total', 'total', 'candidates',
                'exec_followed'} == kids
    cand = next(w for w in rec['widgets'] if w['type'] == 'candidates')
    assert cand.get('cap') == 10 and cand.get('decide') is True


# ── the search phrases behind a candidate ──

def test_candidate_searches_carry_the_originating_find():
    """A flat find before each occurrence feeds the phrase list: one distinct query, its count."""
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_find('deploy then smoke', NOW - 350, session=sess),
                   _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [{'query': 'deploy then smoke', 'count': 3}]
    assert meta['searches_more'] == 0


def test_candidate_searches_distinct_queries_most_frequent_first():
    """Different searches before different occurrences: distinct queries, most frequent first,
    each with its own count."""
    plan = [('alpha search', 3), ('beta search', 2), ('gamma search', 1)]
    events = []
    sess_n = 0
    for query, times in plan:
        for _ in range(times):
            sess_n += 1
            sess = f's{sess_n}'
            events += [_find(query, NOW - 350, session=sess),
                       _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [{'query': 'alpha search', 'count': 3},
                                {'query': 'beta search', 'count': 2},
                                {'query': 'gamma search', 'count': 1}]
    assert meta['searches_more'] == 0


def test_candidate_searches_cap_with_more_count():
    """More distinct phrases than the cap: the top 5 by count (ties by text), the rest as a count."""
    from clacoto.tool_.tool_stats_recipes import TOOL_STATS_RECIPE_SEARCHES_CAP
    assert TOOL_STATS_RECIPE_SEARCHES_CAP == 5
    plan = [('alpha search', 3), ('beta search', 2), ('gamma search', 1), ('delta search', 1),
            ('epsilon search', 1), ('zeta search', 1), ('eta search', 1)]
    events = []
    sess_n = 0
    for query, times in plan:
        for _ in range(times):
            sess_n += 1
            sess = f's{sess_n}'
            events += [_find(query, NOW - 350, session=sess),
                       _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert [s['query'] for s in meta['searches']] == ['alpha search', 'beta search', 'delta search',
                                                      'epsilon search', 'eta search']
    assert meta['searches'][0]['count'] == 3 and meta['searches'][1]['count'] == 2
    assert meta['searches_more'] == 2                 # gamma and zeta stay behind the cap


def test_candidate_without_search_has_empty_phrase_list():
    """A run chain with no find before it: an empty phrase list (the page says so plainly)."""
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [] and meta['searches_more'] == 0


def test_candidate_searches_include_a_chain_search():
    """A chain search (2+ step impression) before the runs is an originating search too; the
    task phrase keeps its own chain-search semantics."""
    steps = [_step('c', 'c_.c', score=0.9), _step('d', 'd_.d', score=0.9)]
    imp = [_chain('do c then d', steps, NOW - 400, session=sess) for sess in ('s1', 's2', 's3')]
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, imp, CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['assembled'] is False                 # c→d assembled, a→b still a candidate
    assert meta['searches'] == [{'query': 'do c then d', 'count': 3}]
    assert meta['task'] == 'do c then d'


def test_dual_written_search_counts_once_per_occurrence():
    """One search dual-written as a usage find and a show impression is two adjacent timeline
    rows — the occurrence attributes only the latest, so the phrase count stays honest."""
    events = []
    imp = []
    for sess in ('s1', 's2', 's3'):
        events += [_find('deploy then smoke', NOW - 350, session=sess),
                   _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
        imp.append(_chain('deploy then smoke', [_step('a', 'a_.a', score=0.9)],
                          NOW - 349.5, kind='flat', session=sess))
    _data, items = tool_stats_recipes_collect(events, imp, CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [{'query': 'deploy then smoke', 'count': 3}]


def test_find_outside_the_gap_is_not_an_originating_search():
    """A find older than the chain gap did not lead to the chain: no phrase attributed."""
    events = []
    for sess in ('s1', 's2', 's3'):
        events += [_find('an old search', NOW - 2000, session=sess),
                   _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [] and meta['searches_more'] == 0


def test_hide_queries_reduces_and_merges_search_phrases():
    """--hide-queries reduces the phrases to top words; phrases with the same reduced label
    merge their counts, and the full query text never reaches the items."""
    events = []
    for sess, query in (('s1', 'capture the page now'), ('s2', 'capture the page now'),
                        ('s3', 'capture the page')):
        events += [_find(query, NOW - 350, session=sess),
                   _run('a_.a', NOW - 300, session=sess), _run('b_.b', NOW - 200, session=sess)]
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW, show_queries=False)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [{'query': 'capture page', 'count': 3}]
    blob = json.dumps(items, ensure_ascii=False)
    assert 'capture the page' not in blob
    _data, items = tool_stats_recipes_collect(events, [], CWD, NOW)
    meta = next(iter(items['executed'].values()))
    assert meta['searches'] == [{'query': 'capture the page now', 'count': 2},
                                {'query': 'capture the page', 'count': 1}]


# ── fixtures ──

def _step(text, tool, score=None, verdict=None, weak=False):
    s = {'text': text, 'lexical': tool, 'reranker': tool, 'weak': weak}
    if score is not None:
        s['reranker_score'] = score
    if verdict is not None:
        s['verdict'] = verdict
    return s


def _chain(query, steps, t, saved=None, kind='chain', session='s1'):
    return {'t': t, 'session': session, 'cwd': CWD, 'kind': kind, 'query': query,
            'steps': steps, 'saved_recipe': saved}


def _run(name, t, session='s1', rc=0, cwd=CWD):
    """A usage journal run event — the same shape the Tools section counts."""
    return {'v': 1, 't': t, 'kind': 'run', 'session': session, 'project': 'proj',
            'cwd': cwd, 'name': name, 'rc': rc, 'sec': 0.1}


def _find(query, t, session='s1', cwd=CWD):
    """A usage journal find event — a new search cuts an executed chain."""
    return {'v': 1, 't': t, 'kind': 'find', 'session': session, 'project': 'proj',
            'cwd': cwd, 'query': query, 'hits': []}


def _model_from(chain_rows, events, **kw):
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    usage = tmp / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in events)
                     + ('\n' if events else ''), encoding='utf-8')
    recipes = tmp / 'r.jsonl'
    recipes.write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in chain_rows)
                       + ('\n' if chain_rows else ''), encoding='utf-8')
    jpath = tmp / 'j.jsonl'
    jpath.write_text('', encoding='utf-8')
    missing = tmp / 'm.jsonl'
    missing.write_text('', encoding='utf-8')
    return tool_stats_model(days=7, root=str(tmp / 'proj'), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(recipes),
                            missing_path=str(missing), journal_path=str(jpath),
                            tokens_cache_path=str(tmp / 't.json'), **kw)