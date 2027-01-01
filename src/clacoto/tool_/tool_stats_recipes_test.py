"""Checks for the real-recipes collector (item F): the Recipes section reads the project outcome
stores (trusted records) plus the migrate-read of the old `.recipe` stores read-only, builds the
KPIs and the console chain list, and shows an honest empty state at zero.

Search: tool_stats_recipes tests, real recipe stores empty populated, recipe KPIs and chains.
"""
import json
import os
from datetime import datetime

from clacoto.tool_.tool_stable_test_clock import tool_stable_test_clock_now
from clacoto.tool_.tool_stats import tool_stats_model
from clacoto.tool_.tool_stats_recipes import TOOL_STATS_RECIPE_NESTED_PARENT_MIN_S, \
    _nested_run_ids, tool_stats_recipes_collect

NOW = tool_stable_test_clock_now()
TODAY = datetime.fromtimestamp(NOW).strftime('%Y-%m-%d')


def test_empty_state_when_no_recipes(tmp_path):
    """Zero recipes: a zero snapshot renders the KPIs and the recipelog honest empty state."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    data, items = tool_stats_recipes_collect([], [], str(proj), NOW)
    # An empty store at a folder that names no project still writes its zero snapshot — under the
    # leftover bucket, which is counted inside "All projects" and never offered as a project.
    assert data[TODAY]['Other']['total'] == 0
    assert items['recipes'] == {}
    model = _model(proj, tmp_path)
    rec = next(s for s in model['sections'] if s['id'] == 'recipes')
    # model 30: the saved-recipes raw log is gone (bug 6 — memory records are not recipes); the
    # honest empty answers the saved tile and the decide-now list state themselves
    assert not any(w['type'] == 'recipelog' for w in rec['widgets'])
    assert any(w['type'] == 'candidates' for w in rec['widgets'])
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


def test_nested_run_rules_the_window_is_the_only_evidence():
    """A child of another tool's own [t − sec, t] window in the same session drops; everything
    else stays: parallel starts, short parents, same-named pairs, runs after the parent, other
    or no sessions. The usage record carries no ppid, so the guards keep honest what time proves."""
    def run(name, t, sec=0.0, session='s'):
        return {'kind': 'run', 'name': name, 't': t, 'session': session,
                'cwd': '/p', **({'sec': sec} if sec else {})}
    parent = run('deploy_.deploy_integrate', NOW, 120)
    child = run('deploy_.deploy_precheck', NOW - 50, 2)                    # fits, inside
    later = run('deploy_.deploy_smoke', NOW + 10)                          # ends after the parent
    earlier_start = run('web_.web_shot', NOW - 5, 200)                     # started before it
    twin = run('deploy_.deploy_integrate', NOW - 4, 2)                     # same tool twice
    quick_parent = run('code_.code_map', NOW + 1000, 10)                   # below the min span
    inside_quick = run('code_.code_map_render_tree', NOW + 995, 2)         # inside it, too
    blind = run('jira_.jira_api', NOW - 5)                                 # no sec, earlier end
    blind_after = run('logs_.logs_', NOW)                                  # no sec, same end
    other_session = run('web_.web_console', NOW - 50, 2, session='other')
    no_session = run('web_.web_dom_count', NOW - 50, 2, session='')
    events = [parent, child, later, earlier_start, twin, quick_parent, inside_quick,
              blind, blind_after, other_session, no_session]
    dropped = _nested_run_ids(events)
    assert dropped >= {id(child), id(blind)}
    assert dropped & {id(parent), id(later), id(earlier_start), id(twin), id(quick_parent),
                      id(inside_quick), id(blind_after), id(other_session), id(no_session)} == set()
    assert id(parent) not in dropped and TOOL_STATS_RECIPE_NESTED_PARENT_MIN_S <= 120


def test_nested_runs_do_not_form_chains(tmp_path):
    """Through the collector: the integrate's own precheck run is not a step of anyone's chain —
    the candidate is `integrate → smoke`, the smoke that ran after the parent finished."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    cwd = str(proj)
    events = [
        {'kind': 'run', 'name': 'deploy_.deploy_integrate', 't': NOW - 100, 'sec': 200,
         'session': 's', 'cwd': cwd},
        {'kind': 'run', 'name': 'deploy_.deploy_precheck', 't': NOW - 150, 'sec': 3,
         'session': 's', 'cwd': cwd},                     # inside the integrate: its child
        {'kind': 'run', 'name': 'deploy_.deploy_smoke', 't': NOW - 50, 'session': 's',
         'cwd': cwd},                                     # after the integrate: the person's step
    ]
    _data, items = tool_stats_recipes_collect(events, [], str(proj), NOW)
    chains = items['executed']
    assert any(set(meta['tools']) == {'deploy_.deploy_integrate', 'deploy_.deploy_smoke'}
               for meta in chains.values())
    assert all('deploy_.deploy_precheck' not in meta['tools'] for meta in chains.values())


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


def test_store_backed_recipe_reads_from_outcome_store(tmp_path, monkeypatch):
    """A recipe saved as a trusted outcome record is read back by the Recipes section from the store."""
    import clacoto.tool_.recipe.tool_recipe_store as store_mod
    from clacoto.tool_.outcome.outcome import outcome_intent_id
    from clacoto.tool_.recipe.tool_recipe_store import tool_recipe_store_save
    proj = tmp_path / 'proj'
    (proj / '.clacoto').mkdir(parents=True)
    monkeypatch.chdir(proj)
    monkeypatch.setattr(store_mod, '_ROOT_CACHE', None)
    monkeypatch.setattr(store_mod, '_VIEW_MODMAP_CACHE', {})
    task = 'capture the page then send it to the bot'
    recipe = {'id': 'shot-send', 'task': task, 'phrases': [],
              'steps': [{'text': 'capture', 'fn': 'web_/web_shot.py:web_shot_capture'},
                        {'text': 'send', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}],
              'why': 'order', 'why_text': 'capture before sending', 'added': TODAY}
    path = tool_recipe_store_save(recipe)
    _data, items = tool_stats_recipes_collect([], [], str(proj), NOW)
    chain = items['recipes']['proj|shot-send']
    assert chain['tools'] == ['web_shot_capture', 'telegram_ask_send']
    assert chain['path'] == str(path)                 # the memory file, not a .recipe area file
    assert chain['path'].endswith(f'{outcome_intent_id(task)}.json')
    assert '.clacoto/memory/' in chain['path']


def test_a_saved_chain_names_its_recipe(tmp_path):
    """A candidate that was saved is no candidate after the next refresh: its row names the recipe."""
    from clacoto.tool_.recipe.tool_recipe_candidates import tool_recipe_candidates_id
    proj = tmp_path / 'proj'
    proj.mkdir()
    chain = ['deploy_.deploy_precheck', 'deploy_.deploy_smoke']
    _write_store(proj, [_recipe(rid='cand-' + tool_recipe_candidates_id(chain))])
    events = [{'kind': 'run', 'name': name, 't': NOW - 100 + 20 * number, 'session': 's',
               'cwd': str(proj)} for number, name in enumerate([*chain, 'web_.web_shot'])]
    _data, items = tool_stats_recipes_collect(events[:2], [], str(proj), NOW)
    (meta,) = items['executed'].values()
    assert meta['tools'] == chain and items['recipes'][meta['saved']]['added'] == TODAY
    _data, items = tool_stats_recipes_collect(events, [], str(proj), NOW)
    assert not any('saved' in one for one in items['executed'].values())


def test_recipe_saved_event_buckets_on_its_day(tmp_path):
    """A `recipe.saved` journal event counts `saved` on its own day, under the cwd's project,
    with its intent in the item meta — no store scan needed to date a save."""
    proj = tmp_path / 'proj'
    proj.mkdir()
    saved = {'v': 1, 't': NOW - 86400 * 2, 'kind': 'recipe.saved', 'session': 's1',
             'project': 'proj', 'cwd': str(proj),
             'payload': {'intent': 'abc123', 'task': 'capture then check', 'why': 'order',
                         'steps': 2}}
    data, items = tool_stats_recipes_collect([], [], str(proj), NOW, journal=[saved])
    day = datetime.fromtimestamp(NOW - 86400 * 2).strftime('%Y-%m-%d')
    assert any(b.get('saved') == 1 for b in data[day].values())
    assert items['saved']['abc123']['task'] == 'capture then check'
    assert items['saved']['abc123']['project'] in ('proj', 'Other')


def test_memory_record_is_not_a_saved_recipe(tmp_path):
    """Bug 6 (owner 20.12): a trusted OUTCOME record whose steps do not resolve to 2+ tools is
    outcome memory — it never counts as a saved recipe, never enters areas or the roster. The 25
    memory records that filled the page as 'saved recipes' are exactly this shape."""
    proj = tmp_path / 'proj'
    _write_store(proj, [_recipe(), {
        'id': 'mem-own-code', 'task': 'module level assignment check (tool_find)',
        'phrases': [], 'steps': [{'text': 'wrote a guard script',
                                  'fn': 'checked own code in /tmp, no tool'}],
        'why': 'order', 'why_text': 'the search answered with own code', 'added': TODAY}])
    data, items = tool_stats_recipes_collect([], [], str(proj), NOW)
    snap = data[TODAY]['proj']
    assert snap['total'] == 1                            # only the real 2-step chain is a recipe
    assert snap['areas'] == {'web_': 1}                  # the memory record's area is absent
    assert 'proj|mem-own-code' not in items['recipes']
    assert 'proj|shot-check' in items['recipes']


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