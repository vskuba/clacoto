"""Checks for the real-recipes collector (item F): the Recipes section reads the `.recipe` stores
read-only, builds the KPIs and the console chain list, and shows an honest empty state at zero.

Search: tool_stats_recipes tests, real recipe stores empty populated, recipe KPIs and chains.
"""
import json
import os
import time
from datetime import datetime

from clacoto.tool_.tool_stats import tool_stats_model
from clacoto.tool_.tool_stats_recipes import tool_stats_recipes_collect

NOW = time.time()
TODAY = datetime.fromtimestamp(NOW).strftime('%Y-%m-%d')


def test_empty_state_when_no_recipes(tmp_path):
    """Zero recipes: a zero snapshot renders the KPIs and the recipelog honest empty state."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    data, items = tool_stats_recipes_collect([], [], str(proj), NOW)
    assert data[TODAY]['(unknown)']['total'] == 0
    assert items['recipes'] == {}
    model = _model(proj, tmp_path)
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    assert any(w['type'] == 'recipelog' for w in rec['widgets'])
    # the snapshot exists so the section renders (not a blank card)
    assert any(bucket.get('total') == 0 for day in rec['data'].values() for bucket in day.values())


def test_populated_recipes_kpis_and_chain(tmp_path):
    """A real store: total/steps snapshot, by-area/by-reason, the chain list with task and area."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _write_store(proj, [_recipe(), _recipe(rid='deploy-check', why='hidden_step')])
    data, items = tool_stats_recipes_collect([], [], str(proj), NOW)
    snap = data[TODAY]['proj']
    assert snap['total'] == 2
    assert snap['steps_sum'] == 4                       # two steps each
    assert snap['areas'] == {'web_': 2}
    assert snap['reasons'] == {'order': 1, 'hidden_step': 1}
    assert snap['new'] == 2                             # both added today
    chain = items['recipes']['proj|shot-check']
    assert chain['task'] == 'capture the page then check the console'
    assert chain['area'] == 'web_'
    assert chain['tools'] == ['web_shot_capture', 'web_console_read']
    assert chain['why'] == 'order'


def test_recipe_runs_bucketed_on_run_day(tmp_path):
    """A recipe run event (kind == 'recipe') lands on its own day, not the snapshot day."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _write_store(proj, [_recipe()])
    run_t = NOW - 2 * 86400
    run_day = datetime.fromtimestamp(run_t).strftime('%Y-%m-%d')
    events = [{'kind': 'recipe', 't': run_t, 'cwd': str(proj), 'recipe': 'shot-check', 'session': 's1'}]
    data, _items = tool_stats_recipes_collect(events, [], str(proj), NOW)
    assert data[run_day]['proj']['run'] == 1
    assert data[TODAY]['proj']['total'] == 1


def test_new_in_interval_by_added_date(tmp_path):
    """'new' is bucketed on the recipe's added date, so an old recipe is not new in a recent window."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    old = (datetime.fromtimestamp(NOW - 40 * 86400)).strftime('%Y-%m-%d')
    _write_store(proj, [_recipe(added=old), _recipe(rid='fresh', added=TODAY)])
    data, _items = tool_stats_recipes_collect([], [], str(proj), NOW)
    assert data[old]['proj']['new'] == 1
    assert data[TODAY]['proj']['new'] == 1
    assert data[TODAY]['proj']['total'] == 2            # the snapshot counts both regardless of age


def test_hide_queries_reduces_task_to_top_words(tmp_path):
    """--hide-queries reduces the recipe task phrase to top words (the shareable page)."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _write_store(proj, [_recipe()])
    _data, items = tool_stats_recipes_collect([], [], str(proj), NOW, show_queries=False)
    chain = items['recipes']['proj|shot-check']
    assert 'capture the page then check the console' not in chain['task']
    assert chain['task']                                 # still a non-empty top-words label


def test_store_is_read_only(tmp_path):
    """Collecting never writes into the project's .recipe store."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    _write_store(proj, [_recipe()])
    store = proj / '.recipe' / 'web_.jsonl'
    before = store.read_bytes()
    tool_stats_recipes_collect([], [], str(proj), NOW)
    _model(proj, tmp_path)
    assert store.read_bytes() == before


def _recipe(rid='shot-check', added=TODAY, why='order'):
    return {'id': rid, 'task': 'capture the page then check the console', 'phrases': ['capture page'],
            'steps': [{'text': 'capture', 'fn': 'web_/web_shot.py:web_shot_capture'},
                      {'text': 'check', 'fn': 'web_/web_console.py:web_console_read'}],
            'why': why, 'why_text': 'capture before reading', 'added': added}


def _write_store(proj, recipes):
    os.makedirs(os.path.join(proj, '.recipe'), exist_ok=True)
    with open(os.path.join(proj, '.recipe', 'web_.jsonl'), 'w', encoding='utf-8') as fh:
        for rec in recipes:
            fh.write(json.dumps(rec) + '\n')


def _model(proj, tmp_path, events=(), **kw):
    usage = tmp_path / 'u.jsonl'
    usage.write_text('\n'.join(json.dumps(e) for e in events) + ('\n' if events else ''),
                     encoding='utf-8')
    return tool_stats_model(days=7, root=str(proj), now=NOW, catalog=[],
                            usage_path=str(usage), recipes_path=str(tmp_path / 'r.jsonl'),
                            missing_path=str(tmp_path / 'm.jsonl'),
                            journal_path=str(tmp_path / 'j.jsonl'),
                            tokens_cache_path=str(tmp_path / 't.json'), **kw)