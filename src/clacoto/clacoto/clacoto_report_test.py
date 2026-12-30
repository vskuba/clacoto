"""Tests for the report facade: model reads delegate, actions answer the fixed shape.

Search: report facade tests, public report model api test, report action table test.

The facade owns no logic of its own, so the tests check the two properties that matter:
the model reads reach exactly the base's core functions (a monkeypatched core proves the
delegation), and the action API answers the `{ok, message, path}` shape through the explicit
table — an unknown name never reaches `getattr` on a composed string.
"""
import json

import pytest

from clacoto.clacoto import clacoto_report


# ── model reads ───────────────────────────────────────────────────────────────────────────

def test_model_delegates_to_the_base_acquisition(monkeypatch):
    """The facade model call IS the base acquisition — same dict, same cache write."""
    import clacoto.tool_.tool_stats as core

    seen = {}

    def _acquire(*, refresh=False, interval='', since='', until='', project='', root='',
                 days=0, show_queries=True):
        seen.update(refresh=refresh, interval=interval, since=since, until=until,
                    project=project, root=root, days=days, show_queries=show_queries)
        return {'version': 6, 'sections': []}, True, '30d'

    monkeypatch.setattr(core, '_tool_stats_acquire', _acquire)
    model = clacoto_report.clacoto_report_model(refresh=True, interval='7d', project='p')
    assert model['version'] == 6
    assert seen['refresh'] is True and seen['interval'] == '7d' and seen['project'] == 'p'


def test_model_cached_and_refresh_delegate(monkeypatch):
    """The cache read and the refresh go to the base, no second copy of the logic."""
    import clacoto.tool_.tool_stats as core

    calls = []
    monkeypatch.setattr(core, 'tool_stats_cached_model', lambda: {'version': 6})
    monkeypatch.setattr(core, 'tool_stats_refresh',
                        lambda interval='', since='', until='', now=0.0:
                        calls.append(interval) or {'version': 6})
    assert clacoto_report.clacoto_report_model_cached() == {'version': 6}
    assert clacoto_report.clacoto_report_refresh(interval='7d') == {'version': 6}
    assert calls == ['7d']



def test_fresh_jobs_and_tokens_readers_delegate_without_the_model(monkeypatch):
    """The two cheap dashboard readers hit the store collectors directly, not the model."""
    import clacoto.job_.job_stats as job_stats
    import clacoto.token_.token_stats as token_stats
    monkeypatch.setattr(job_stats, 'job_stats_collect', lambda: {'a/j': {'name': 'j'}})
    monkeypatch.setattr(token_stats, 'token_stats_collect', lambda: [{'name': 'a'}])
    assert clacoto_report.clacoto_report_jobs() == {'a/j': {'name': 'j'}}
    assert clacoto_report.clacoto_report_tokens() == [{'name': 'a'}]

def test_schema_version_matches_the_model_shape():
    """The published schema version equals the version a built model carries."""
    import clacoto.tool_.tool_stats as core

    assert clacoto_report.clacoto_report_schema_version() == core.TOOL_STATS_MODEL_VERSION
    # The model the core builds stamps this same version — the facade reports what it emits.
    assert core.TOOL_STATS_MODEL_VERSION >= 1


def test_summary_reports_dir_and_defaults_delegate(monkeypatch):
    """Summary, reports folder and page defaults come from the base, not from copies."""
    import clacoto.tool_.tool_stats as core

    seen = {}

    def _summary(model, interval='', project='', since='', until=''):
        seen.update(interval=interval, project=project)
        return 'Runs: 1'

    monkeypatch.setattr(core, 'tool_stats_summary', _summary)
    assert clacoto_report.clacoto_report_summary({}, interval='7d', project='p') == 'Runs: 1'
    assert seen == {'interval': '7d', 'project': 'p'}
    assert clacoto_report.clacoto_report_reports_dir() == core.tool_stats_reports_dir()
    assert clacoto_report.clacoto_report_default_interval() == core.TOOL_STATS_DEFAULT_INTERVAL
    from clacoto.clacoto.clacoto_stats_cache import CLACOTO_STATS_PAGE_REFRESH_S
    assert clacoto_report.clacoto_report_page_refresh_s() == CLACOTO_STATS_PAGE_REFRESH_S


def test_step_chain_seams_delegate_to_the_base(monkeypatch):
    """The plain chain and the step parts come from the stats core, not from a facade copy.

    Search: facade step chain plain text delegate, step parts facade seam
    """
    import clacoto.tool_.tool_stats as core

    seen = []
    monkeypatch.setattr(core, '_tool_stats_chain_plain', lambda steps: seen.append(steps) or 'chain')
    assert clacoto_report.clacoto_report_chain_plain([{'text': 'go'}]) == 'chain'
    assert seen == [[{'text': 'go'}]]
    monkeypatch.setattr(core, '_tool_stats_step_parts', lambda step: [('plain', step['text'])])
    assert clacoto_report.clacoto_report_step_parts({'text': 'go'}) == [('plain', 'go')]


def test_sections_contract_delegates():
    """The section contract values come from the base section core, not from a second table."""
    from clacoto.clacoto import clacoto_stats_sections

    assert (clacoto_report.clacoto_report_sections_contract()
            == clacoto_stats_sections.CLACOTO_STATS_SECTIONS_CONTRACT)
    assert (clacoto_report.clacoto_report_sections_group_default()
            == clacoto_stats_sections.CLACOTO_STATS_SECTIONS_GROUP_DEFAULT)
    assert (clacoto_report.clacoto_report_sections_order_default()
            == clacoto_stats_sections.CLACOTO_STATS_SECTIONS_ORDER_DEFAULT)
    assert clacoto_report.clacoto_report_sections() == clacoto_stats_sections.clacoto_stats_sections()
    assert clacoto_report.clacoto_report_sections_collect({}) == \
        clacoto_stats_sections.clacoto_stats_sections_collect({})


# ── the fixed action API ──────────────────────────────────────────────────────────────────

def test_action_names_are_the_frozen_table():
    """The published action names are exactly the frozen action table."""
    assert clacoto_report.clacoto_report_actions() == clacoto_report.CLACOTO_REPORT_ACTIONS
    assert set(clacoto_report.CLACOTO_REPORT_ACTIONS) == set(clacoto_report._ACTIONS)


def test_unknown_action_is_a_structured_refusal():
    """A name off the table answers a structured refusal, never a crash."""
    out = clacoto_report.clacoto_report_action('nope', 'x')
    assert out['ok'] is False and 'unknown action' in out['message']


def test_recipe_save_answers_the_saver_json(monkeypatch):
    """The save action returns the base saver's own last JSON answer."""
    import clacoto.tool_.recipe.tool_recipe_save as saver

    seen = {}

    def _cli(cid, project):
        seen.update(cid=cid, project=project)
        print('human noise')
        print(json.dumps({'ok': True, 'message': 'saved', 'path': '/tmp/r.md'}))
        return 0

    monkeypatch.setattr(saver, '_tool_recipe_candidates_cli', _cli)
    out = clacoto_report.clacoto_report_recipe_save('AbC123')
    assert out == {'ok': True, 'message': 'saved', 'path': '/tmp/r.md'}
    assert seen['cid'] == 'abc123'  # the saver contract: ids are case-folded


def test_recipe_save_without_json_answers_a_refusal(monkeypatch):
    """A saver that prints no JSON is a refusal naming its last line."""
    import clacoto.tool_.recipe.tool_recipe_save as saver

    monkeypatch.setattr(saver, '_tool_recipe_dismiss_cli', lambda cid, project: 1)
    out = clacoto_report.clacoto_report_recipe_dismiss('abc123')
    assert out['ok'] is False and 'no JSON' in out['message']


def test_recipe_save_stumble_is_failure_soft(monkeypatch):
    """A saver that raises answers "the base saver did not run", never a crash."""
    import clacoto.tool_.recipe.tool_recipe_save as saver

    def _boom(cid, project):
        raise RuntimeError('catalog exploded')

    monkeypatch.setattr(saver, '_tool_recipe_candidates_cli', _boom)
    out = clacoto_report.clacoto_report_recipe_save('abc123')
    assert out['ok'] is False and 'did not run' in out['message']


def test_usage_apply_resolves_the_decision_and_applies(monkeypatch):
    """Usage apply resolves a decision id through the base and applies it."""
    import clacoto.tool_.tool_usage as usage
    import clacoto.tool_.tool_usage_decisions as decisions
    import clacoto.tool_.tool_usage_memory as memory

    monkeypatch.setattr(usage, 'tool_usage_load', lambda *a: [{'event': 'x'}, {'gone': 1}])
    monkeypatch.setattr(usage, 'tool_usage_event_live', lambda e: 'event' in e)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_signals', lambda *a, **k: {})
    monkeypatch.setattr(decisions, 'tool_usage_decisions_state_load', lambda *a, **k: {})
    applied = {}

    def _decide(events, inventory, signals, state, **kw):
        applied['events'] = events
        return {'decisions': [{'id': 'd1'}]}

    def _apply(decision, root=None):
        applied['decision'] = decision
        return {'ok': True, 'path': '/p', 'added': ['q'], 'confident': True,
                'redundant': False, 'text': 'applied', 'error': ''}

    monkeypatch.setattr(decisions, 'tool_usage_decisions', _decide)
    monkeypatch.setattr(memory, 'tool_usage_memory_apply', _apply)
    out = clacoto_report.clacoto_report_usage_apply('d1')
    assert out == {'ok': True, 'message': 'applied', 'path': '/p', 'added': ['q'],
                   'confident': True, 'redundant': False}
    assert applied['events'] == [{'event': 'x'}] and applied['decision'] == {'id': 'd1'}


def test_usage_apply_absent_decision_and_empty_id(monkeypatch):
    """An absent decision or an empty id is a refusal, not a crash."""
    import clacoto.tool_.tool_usage as usage
    import clacoto.tool_.tool_usage_decisions as decisions

    monkeypatch.setattr(usage, 'tool_usage_load', lambda *a: [])
    monkeypatch.setattr(usage, 'tool_usage_event_live', lambda e: True)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_signals', lambda *a, **k: {})
    monkeypatch.setattr(decisions, 'tool_usage_decisions_state_load', lambda *a, **k: {})
    monkeypatch.setattr(decisions, 'tool_usage_decisions',
                        lambda *a, **k: {'decisions': []})
    out = clacoto_report.clacoto_report_usage_apply('zz')
    assert out['ok'] is False and 'no active decision' in out['message']
    assert clacoto_report.clacoto_report_usage_apply('')['ok'] is False


def test_memory_actions_delegate_through_the_table(monkeypatch):
    """Forget and edit reach the base memory store and normalize its answer."""
    import clacoto.tool_.tool_usage_memory as memory

    seen = {}

    def _forget(intent, root=None):
        seen['forget'] = intent
        return {'ok': True, 'message': 'forgotten', 'path': '/p.json'}

    def _edit(intent, outcome='', root=None):
        seen['edit'] = (intent, outcome)
        return {'ok': False, 'message': 'lint STOP', 'path': ''}

    monkeypatch.setattr(memory, 'tool_usage_memory_forget', _forget)
    monkeypatch.setattr(memory, 'tool_usage_memory_edit', _edit)
    assert clacoto_report.clacoto_report_action('memory.forget', 'a' * 16) == \
        {'ok': True, 'message': 'forgotten', 'path': '/p.json'}
    out = clacoto_report.clacoto_report_action('memory.edit', 'b' * 16, text='Use rg.')
    assert out['ok'] is False and 'lint' in out['message']
    assert seen == {'forget': 'a' * 16, 'edit': ('b' * 16, 'Use rg.')}


def test_slots_set_delegates_and_keeps_the_cap_flags(monkeypatch, tmp_path):
    """`slots.set` reaches the budget setter through the table; the answer carries old/new/shadowed.

    Search: report slots set facade action, machine cap store through the table.
    """
    import clacoto_tools.tests_.tests_budget as tb

    seen = {}

    def _set(n, who='', journal_path=''):
        seen['call'] = (n, who)
        return {'ok': True, 'message': 'stored', 'path': '/slots.json', 'old': 2, 'new': 3,
                'stored': 3, 'shadowed': False}

    monkeypatch.setattr(tb, 'tests_budget_slots_set', _set)
    out = clacoto_report.clacoto_report_slots_set(3)
    assert out == {'ok': True, 'message': 'stored', 'path': '/slots.json', 'old': 2, 'new': 3,
                   'stored': 3, 'shadowed': False}
    assert seen['call'] == (3, 'dashboard')            # the page always says who it is
    via = clacoto_report.clacoto_report_action('slots.set', '4')
    assert via['ok'] is True and seen['call'] == ('4', 'dashboard')


def test_action_dispatch_reaches_the_named_functions(monkeypatch):
    """Dispatch by name hits the same named functions the table freezes."""
    calls = []
    monkeypatch.setattr(clacoto_report, 'clacoto_report_recipe_save',
                        lambda cid, project='': calls.append(('save', cid)) or {'ok': True})
    monkeypatch.setattr(clacoto_report, 'clacoto_report_usage_apply',
                        lambda cid: calls.append(('apply', cid)) or {'ok': True})
    clacoto_report.clacoto_report_action('recipe.save', 'c1')
    clacoto_report.clacoto_report_action('usage.apply', 'd1')
    assert calls == [('save', 'c1'), ('apply', 'd1')]


def test_decision_decide_delegates_through_the_table(monkeypatch):
    """`decision.decide` reaches the engine's settle path and returns the task text."""
    import clacoto.tool_.tool_usage as usage
    import clacoto.tool_.tool_usage_decisions as decisions

    saw = {}
    report = {'decisions': [{'id': 'abc123', 'kind': 'create', 'status': 'new'}]}

    def _decide(cid, op, report=None, now=None):
        saw['call'] = (cid, op, bool(report))
        assert now is not None
        return {'ok': True, 'task': 'do the thing'}

    import clacoto.tool_.tool_stats as stats
    monkeypatch.setattr(stats, 'tool_stats_model_stored', lambda: None)
    monkeypatch.setattr(usage, 'tool_usage_load', lambda *a, **k: [])
    monkeypatch.setattr(usage, 'tool_usage_event_live', lambda e: True)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_inventory', lambda *a, **k: [])
    monkeypatch.setattr(decisions, 'tool_usage_decisions_signals', lambda *a, **k: [])
    monkeypatch.setattr(decisions, 'tool_usage_decisions_state_load', lambda *a, **k: {})
    monkeypatch.setattr(decisions, 'tool_usage_decisions', lambda *a, **k: report)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_decide', _decide)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_state_path', lambda: '/state.json')
    out = clacoto_report.clacoto_report_action('decision.decide', 'abc123', text='accept')
    assert out['ok'] is True and out['task'] == 'do the thing'
    assert out['action'] == 'accept' and out['path'] == '/state.json'
    assert saw['call'] == ('abc123', 'accept', True)



# ── decision answer from the stored model ────────────────────────────────────────────────

_DECISION_NOW = 1_900_000_000
_DECISION_DAY = 86400


def test_decision_decide_uses_stored_model_without_rebuilding(monkeypatch, tmp_path):
    """Settling an id in the stored model answers at once: no report builder, state written,
    the task text equals the full build's and the stored model agrees with the state after."""
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions_state_load,
                                                    tool_usage_decisions_task)
    report_dir, state_file = _decision_env(monkeypatch, tmp_path)
    full = _stored_decision_report()
    row = full['decisions'][0]
    expected_task = tool_usage_decisions_task(row)
    (report_dir / 'stats.json').write_text(
        json.dumps(_stored_decision_model(full)), encoding='utf-8')
    import clacoto.tool_.tool_usage_decisions as decisions

    def _no_build(*args, **kwargs):
        raise AssertionError('the full report builder must not run for a stored row')

    monkeypatch.setattr(decisions, 'tool_usage_decisions', _no_build)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_inventory',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('inventory loaded')))
    out = clacoto_report.clacoto_report_decision_decide(row['id'], 'accept')
    assert out['ok'] is True, out
    assert out['message'] == 'accepted' and out['task'] == expected_task
    assert out['path'] == str(state_file)
    state = tool_usage_decisions_state_load()
    assert state[row['id']]['action'] == 'accept'
    stored = json.loads((report_dir / 'stats.json').read_text(encoding='utf-8'))
    retro = stored['sections'][0]['decisions']
    assert all(d['id'] != row['id'] for d in retro['decisions'])
    settled = [d for d in retro['settled'] if d['id'] == row['id']]
    assert len(settled) == 1 and settled[0]['status'] == 'accepted'
    assert retro['counts']['active'] == 0 and retro['counts']['accepted'] == 1
    assert retro['counts']['settled'] == 1 and retro['counts']['new'] == 0
    assert retro['settle_log'] and retro['settle_log'][0]['id'] == row['id']


def test_decision_decide_id_outside_stored_model_builds_the_old_way(monkeypatch, tmp_path):
    """An id absent from the stored model still goes through the full build and settles."""
    report_dir, state_file = _decision_env(monkeypatch, tmp_path)
    full = _stored_decision_report()
    row = full['decisions'][0]
    (report_dir / 'stats.json').write_text(
        json.dumps(_stored_decision_model({'version': 1, 'decisions': [], 'ready_to_close': [],
                                           'settled': [], 'counts': {}})), encoding='utf-8')
    import clacoto.tool_.tool_usage as usage
    import clacoto.tool_.tool_usage_decisions as decisions
    calls = []
    monkeypatch.setattr(usage, 'tool_usage_load', lambda *a, **k: [])
    monkeypatch.setattr(usage, 'tool_usage_event_live', lambda e: True)
    monkeypatch.setattr(decisions, 'tool_usage_decisions_inventory', lambda *a, **k: [])
    monkeypatch.setattr(decisions, 'tool_usage_decisions_signals', lambda *a, **k: [])
    monkeypatch.setattr(decisions, 'tool_usage_decisions_state_load', lambda *a, **k: {})
    monkeypatch.setattr(decisions, 'tool_usage_decisions',
                        lambda *a, **k: calls.append(1) or full)
    out = clacoto_report.clacoto_report_decision_decide(row['id'], 'later')
    assert out['ok'] is True, out
    assert calls == [1]
    assert json.loads(state_file.read_text(encoding='utf-8'))[row['id']]['action'] == 'later'


def test_reconcile_keeps_a_reopened_row_the_builder_saw():
    """A stored report built after a settlement may carry a re-opened row; the evidence-free
    state pass must not close it again (it already carries that settlement's stamp)."""
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_reconcile
    full = _stored_decision_report()
    row = full['decisions'][0]
    row.update({'status': 'new', 'settled_t': 123, 'settled': '1970-01-01', 'settle_note': '',
                'reopened': True})
    state = {row['id']: {'action': 'accept', 'ts': 123, 'weight': row['weight'],
                         'name': '', 'done': False}}
    out = tool_usage_decisions_reconcile(full, state=state, now=_DECISION_NOW)
    kept = [d for d in out['decisions'] if d['id'] == row['id']]
    assert len(kept) == 1 and kept[0].get('reopened') is True
    assert out['ready_to_close'] == [] and out['settled'] == []


def test_cache_write_reconciles_the_model_with_the_state_file(monkeypatch, tmp_path):
    """A build that started before the answer (old row in hand) cannot lose it: the write
    re-reads the state file and lands the settled row in the stored model."""
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_decide
    from clacoto.tool_.tool_stats import _tool_stats_cache_write
    report_dir, state_file = _decision_env(monkeypatch, tmp_path)
    full = _stored_decision_report()
    row = full['decisions'][0]
    assert tool_usage_decisions_decide(row['id'], 'accept', path=str(state_file),
                                       report=full, now=_DECISION_NOW)['ok']
    old_model = _stored_decision_model(full)       # the model built before the answer
    _tool_stats_cache_write(old_model)
    saved = json.loads((report_dir / 'stats.json').read_text(encoding='utf-8'))
    retro = saved['sections'][0]['decisions']
    assert all(d['id'] != row['id'] for d in retro['decisions'])
    assert any(d['id'] == row['id'] and d['status'] == 'accepted' for d in retro['settled'])
    assert retro['counts']['accepted'] == 1 and retro['counts']['active'] == 0


def _stored_decision_report():
    """A full (light=False) report with one create row, built on generic synthetic searches."""
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions
    events = [
        {'t': _DECISION_NOW - 3 * _DECISION_DAY, 'kind': 'find', 'project': 'alpha',
         'session': 's1', 'cwd': '/tmp/alpha', 'query': 'send a fax to email',
         'hits': [], 'n': 0, 'best': 0.0, 'weak': True},
        {'t': _DECISION_NOW - 2 * _DECISION_DAY, 'kind': 'find', 'project': 'alpha',
         'session': 's2', 'cwd': '/tmp/alpha', 'query': 'fax to email',
         'hits': [], 'n': 0, 'best': 0.0, 'weak': True},
    ]
    return tool_usage_decisions(events, [], [], {}, light=False, days=0, scope='all-projects',
                                now=_DECISION_NOW, search=lambda query, limit: [])


def _stored_decision_model(report, scoped=None):
    from clacoto.tool_.tool_stats import TOOL_STATS_MODEL_VERSION
    return {'version': TOOL_STATS_MODEL_VERSION, 'meta': {'generated': _DECISION_NOW},
            'days': [], 'sections': [{'id': 'retro', 'decisions': report,
                                      'decisions_by_scope': scoped or {}}]}


def _decision_env(monkeypatch, tmp_path):
    report_dir = tmp_path / 'report'
    report_dir.mkdir()
    state_file = tmp_path / 'decisions.json'
    monkeypatch.setenv('CLACOTO_STATS_CACHE_DIR', str(report_dir))
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(state_file))
    return report_dir, state_file


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '-q']))
