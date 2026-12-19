"""Tests for the unified tool-decisions report (`tool_usage_decisions`) on synthetic data.

Generic phrases only; a fixed clock so the recency and the deferral aging are deterministic.
"""
import os
import subprocess
from datetime import datetime, timezone

from clacoto.tool_.tool_usage_decisions import (
    TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX, TOOL_USAGE_DECISION_IMPROVE,
    TOOL_USAGE_DECISION_REMOVE, tool_usage_decisions, tool_usage_decisions_decide,
    tool_usage_decisions_format, tool_usage_decisions_state_load, tool_usage_decisions_pending,
    tool_usage_decisions_state_save, tool_usage_decisions_task, tool_usage_decisions_top,
    tool_usage_signals)

NOW = 1_900_000_000
DAY = 86400


def test_weak_cluster_becomes_a_create_decision():
    report = _report(_weak_pair())
    creates = _by_kind(report, TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1
    decision = creates[0]
    assert decision['occurrences'] == 2 and decision['sessions'] == 2
    assert decision['status'] == 'new' and decision['weight'] > 0
    assert len(decision['id']) == 12
    assert decision['evidence']['search_journal'][0]['count'] == 2


def test_decision_id_is_stable_across_runs():
    first = _report(_weak_pair())['decisions'][0]['id']
    again = _report(_weak_pair() + [_find(NOW - DAY, 'fax to email', session='s3')])
    assert again['decisions'][0]['id'] == first             # same intent, same id


def test_reword_cluster_becomes_improve_description():
    events = [_find(NOW - DAY, 'screenshot the page', hits=['web_.web_shot'], best=0.42)]
    report = _report(events)
    improves = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
    assert len(improves) == 1 and improves[0]['occurrences'] == 1


def test_crash_becomes_a_fix_decision():
    events = [_run(NOW - 2 * DAY, 'pdf_.pdf_rotate', 70, session='s1'),
              _run(NOW - DAY, 'pdf_.pdf_rotate', 70, session='s2'),
              _run(NOW - DAY, 'pdf_.pdf_rotate', 1)]        # rc 1 is a decline, not a crash
    report = _report(events)
    fixes = _by_kind(report, TOOL_USAGE_DECISION_FIX)
    assert len(fixes) == 1
    fix = fixes[0]
    assert fix['occurrences'] == 2 and fix['days'] == 2 and fix['sessions'] == 2
    assert fix['evidence']['run_journal'][0]['rc'] == [70]


def test_fix_last_error_line_from_contributed_signal():
    events = [_run(NOW - DAY, 'pdf_.pdf_rotate', 70)]
    signals = [{'source': 'retro', 'ts': NOW - DAY, 'kind': 'time_sink',
                'what': 'pdf_.pdf_rotate', 'note': 'Traceback: KeyError pages', 'minutes': 5}]
    fix = _by_kind(_report(events, signals=signals), TOOL_USAGE_DECISION_FIX)[0]
    assert 'KeyError pages' in fix['evidence']['run_journal'][0]['last_error']


def test_shown_not_run_becomes_improve_and_never_surfaced_becomes_remove():
    hello = _find(NOW - DAY, 'hello', hits=['demo_.demo_hello'], best=1.0)
    hello['weak'] = False                                   # a strong find that showed the tool
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'},
                 {'module': 'demo_.demo_idle', 'summary': 'idle'}]
    events = [hello, _run(NOW - 2 * DAY, 'demo_.demo_other', 0),
              _run(NOW - 3 * DAY, 'demo_.demo_other', 0)]   # a mature window: three distinct days
    report = _report(events, inventory)
    improve = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
    remove = _by_kind(report, TOOL_USAGE_DECISION_REMOVE)
    assert [d['key'] for d in improve] == ['demo_.demo_hello']
    assert [d['key'] for d in remove] == ['demo_.demo_idle']
    assert remove[0]['weight'] == 0.0                       # low priority, only listed


def test_remove_needs_a_long_window():
    inventory = [{'module': 'demo_.demo_idle', 'summary': 'idle'}]
    assert _by_kind(_report([], inventory, days=0), TOOL_USAGE_DECISION_REMOVE)
    assert _by_kind(_report([], inventory, days=60), TOOL_USAGE_DECISION_REMOVE)
    assert not _by_kind(_report([], inventory, days=7), TOOL_USAGE_DECISION_REMOVE)


def test_young_tool_is_not_a_remove_candidate(tmp_path):
    """A tool younger than the remove window is not a remove candidate: "never" needs a window
    longer than the tool's own life. The age is the first git commit date of the tool file."""
    young = _git_tool(tmp_path / 'young_repo', 'young_tool', NOW - 10 * DAY)
    old = _git_tool(tmp_path / 'old_repo', 'old_tool', NOW - 100 * DAY)
    inventory = [{'module': 'shop_.young_tool', 'summary': 'young', 'path': str(young)},
                 {'module': 'shop_.old_tool', 'summary': 'old', 'path': str(old)}]
    removes = _by_kind(_report([], inventory), TOOL_USAGE_DECISION_REMOVE)
    assert [d['key'] for d in removes] == ['shop_.old_tool']
    assert removes[0]['evidence']['inventory'][0]['age_days'] == 100


def test_untracked_tool_age_from_mtime(tmp_path):
    """An untracked tool file: the file mtime is its age (no git history to ask) — a young one
    is not a remove candidate either."""
    young = tmp_path / 'young_tool.py'
    young.write_text('"""young tool"""\n')
    os.utime(young, (NOW - 5 * DAY, NOW - 5 * DAY))
    old = tmp_path / 'old_tool.py'
    old.write_text('"""old tool"""\n')
    os.utime(old, (NOW - 100 * DAY, NOW - 100 * DAY))
    inventory = [{'module': 'shop_.young_tool', 'summary': 'young', 'path': str(young)},
                 {'module': 'shop_.old_tool', 'summary': 'old', 'path': str(old)}]
    removes = _by_kind(_report([], inventory), TOOL_USAGE_DECISION_REMOVE)
    assert [d['key'] for d in removes] == ['shop_.old_tool']


def test_idle_decisions_need_a_mature_window():
    """A journal of a single day proves nothing about absence: no shown-not-run, no remove rows.
    Over a mature window the same inventory gives both absence claims."""
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'},
                 {'module': 'demo_.demo_idle', 'summary': 'idle'}]
    shown = _find(NOW, 'hello', hits=['demo_.demo_hello'], best=1.0)
    shown['weak'] = False
    thin = _report([shown], inventory)                                    # one day — no idle rows
    assert _by_kind(thin, TOOL_USAGE_DECISION_IMPROVE) == []
    assert _by_kind(thin, TOOL_USAGE_DECISION_REMOVE) == []
    mature = _report([shown, _run(NOW - DAY, 'demo_.demo_other', 0),
                      _run(NOW - 2 * DAY, 'demo_.demo_other', 0)], inventory)
    assert [d['key'] for d in _by_kind(mature, TOOL_USAGE_DECISION_IMPROVE)] == ['demo_.demo_hello']
    assert [d['key'] for d in _by_kind(mature, TOOL_USAGE_DECISION_REMOVE)] == ['demo_.demo_idle']


def test_shown_and_run_join_by_normalized_name():
    """The shown-vs-run join sees one tool under every name form: a tool run in the pip form and
    the short stem is not "shown but never run" under the full form."""
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'}]
    shown = _find(NOW, 'hello', hits=['clacoto.demo_.demo_hello'], best=1.0)   # shown, pip form
    shown['weak'] = False
    events = [shown, _run(NOW - DAY, 'demo_hello', 0),                          # run, short stem
              _run(NOW - 2 * DAY, 'demo_.demo_hello', 0)]                       # run, full form
    assert _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE) == []


def test_crash_decisions_group_name_forms():
    """Crashes of one tool under different journal name forms are one fix decision."""
    events = [_run(NOW - DAY, 'clacoto.demo_.demo_broken', 70),
              _run(NOW - 2 * DAY, 'demo_broken', 70),
              _run(NOW - 3 * DAY, 'demo_.demo_broken', 0)]                      # a clean run, no crash
    inventory = [{'module': 'demo_.demo_broken', 'summary': 'broken'}]
    fixes = _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_FIX)
    assert len(fixes) == 1 and fixes[0]['key'] == 'demo_.demo_broken'
    assert fixes[0]['occurrences'] == 2


def test_all_time_report_reports_the_observed_span():
    """Without an asked window the report covers the journal: `days` is the span observed, not 0."""
    events = [_find(NOW, 'fax to email'), _run(NOW - DAY, 'pdf_.pdf_rotate', 70),
              _find(NOW - 2 * DAY, 'fax to email')]
    assert _report(events)['days'] == 3                      # days=0 — the span the journal covers
    assert _report(events, days=14)['days'] == 14            # an asked window stays as asked


def test_signal_merges_into_cluster_by_overlap_and_time_sink_adds_minutes():
    signals = [{'source': 'retro', 'ts': NOW - DAY, 'session': 's9', 'project': 'alpha',
                'kind': 'time_sink', 'what': 'fax to email', 'minutes': 12, 'card': 'card:1'}]
    report = _report(_weak_pair(), signals=signals)
    creates = _by_kind(report, TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1                                # folded, not a second candidate
    assert creates[0]['minutes'] == 12.0
    contributed = creates[0]['evidence']['contributed']
    assert contributed[0]['card'] == 'card:1' and contributed[0]['source'] == 'retro'


def test_searched_not_found_signal_creates_a_candidate():
    signals = [{'source': 'retro', 'ts': NOW - DAY, 'kind': 'searched_not_found',
                'query': 'sign a pdf document', 'session': 's1', 'project': 'alpha'}]
    creates = _by_kind(_report([], signals=signals), TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1 and creates[0]['occurrences'] == 1


def test_weight_formula_occurrences_sessions_projects_recency_minutes():
    events = [_find(NOW, 'send a fax to email', session='s1'),
              _find(NOW, 'fax to email', session='s2')]
    base = _by_kind(_report(events), TOOL_USAGE_DECISION_CREATE)[0]['weight']
    assert base == 4.0                                      # 2 occ × 2 sessions × recency 1
    older = [_find(NOW - 14 * DAY, 'send a fax to email', session='s1'),
             _find(NOW - 14 * DAY, 'fax to email', session='s2')]
    assert _by_kind(_report(older), TOOL_USAGE_DECISION_CREATE)[0]['weight'] == 2.0   # half-life
    cross = [_find(NOW, 'send a fax to email', project='alpha', session='s1'),
             _find(NOW, 'fax to email', project='beta', session='s2')]
    assert _by_kind(_report(cross), TOOL_USAGE_DECISION_CREATE)[0]['weight'] == 6.0   # project bonus
    signals = [{'source': 'r', 'ts': NOW, 'kind': 'time_sink', 'what': 'fax to email', 'minutes': 10}]
    assert _by_kind(_report(events, signals=signals), TOOL_USAGE_DECISION_CREATE)[0]['weight'] == 5.0


def test_weight_knobs_are_configurable():
    events = [_find(NOW, 'send a fax to email', session='s1'),
              _find(NOW, 'fax to email', session='s2')]
    signals = [{'source': 'r', 'ts': NOW, 'kind': 'time_sink', 'what': 'fax to email', 'minutes': 10}]
    report = _report(events, signals=signals, weights={'minutes_weight': 1.0})
    assert _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]['weight'] == 14.0          # 4 + 10


def test_suggested_name_and_place_project_vs_universal():
    one = _by_kind(_report(_weak_pair(), light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert one['suggest']['scope'] == 'project'
    assert one['suggest']['place'].startswith('.clacoto/tools/')
    assert one['suggest']['name'] and '_' in one['suggest']['name']
    cross = [_find(NOW - DAY, 'send a fax to email', project='alpha', session='s1'),
             _find(NOW - DAY, 'fax to email', project='beta', session='s2')]
    two = _by_kind(_report(cross, light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert two['suggest']['scope'] == 'universal'
    assert two['suggest']['place'].startswith('src/clacoto/')


def test_nearest_tools_use_the_search_and_restore_the_env(monkeypatch):
    import os
    calls = []

    def search(query, limit):
        calls.append((query, limit))
        return [{'where': 'layer', 'name': 'email_make', 'summary': 'mail address', 'weight': 3.0}]

    monkeypatch.setenv('TOOL_USAGE_OFF', '0')
    report = _report(_weak_pair(), search=search, light=False)
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    assert create['nearest'] and create['nearest'][0]['key']
    assert calls and os.environ['TOOL_USAGE_OFF'] == '0'    # the diagnostic lookup did not leak


def test_light_skips_nearest_and_suggest():
    report = _report(_weak_pair(), light=True)
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    assert create['nearest'] == [] and create['suggest'] == {}


def test_reject_never_returns(tmp_path):
    """A rejected decision never returns, even after a long time and new searches."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair())
    decision = report['decisions'][0]
    tool_usage_decisions_decide(decision['id'], 'reject', path=state_file, report=report)
    state = tool_usage_decisions_state_load(state_file)
    later = _report(_weak_pair() + [_find(NOW, 'fax to email', session='s9')],
                    state=state, now=NOW + 100 * DAY)
    assert all(d['id'] != decision['id'] for d in later['decisions'])


def test_later_hidden_then_resurfaces_after_seven_days(tmp_path):
    """A later decision hides, then resurfaces as new after seven days."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair())
    decision = report['decisions'][0]
    tool_usage_decisions_decide(decision['id'], 'later', path=state_file, report=report)
    state = tool_usage_decisions_state_load(state_file)
    assert all(d['id'] != decision['id'] for d in _report(_weak_pair(), state=state)['decisions'])
    aged = _report(_weak_pair(), state=state, now=NOW + 8 * DAY)
    assert any(d['id'] == decision['id'] and d['status'] == 'new' for d in aged['decisions'])


def test_later_resurfaces_on_weight_growth(tmp_path):
    """A later decision resurfaces early when its intent weight grows."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair())
    decision = report['decisions'][0]
    tool_usage_decisions_decide(decision['id'], 'later', path=state_file, report=report)
    state = tool_usage_decisions_state_load(state_file)
    grown = _weak_pair() + [_find(NOW - DAY, 'send a fax to email', session='s3'),
                            _find(NOW - DAY, 'fax to email', session='s4'),
                            _find(NOW - DAY, 'fax email', session='s5')]
    resurfaced = _report(grown, state=state)
    assert any(d['id'] == decision['id'] and d['status'] == 'new' for d in resurfaced['decisions'])


def test_accept_prints_task_and_marks_done_when_the_tool_appears(tmp_path):
    """accept returns the task text, and the decision marks done once the tool appears in the inventory."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair(), light=False)
    decision = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    result = tool_usage_decisions_decide(decision['id'], 'accept', path=state_file, report=report)
    assert result['ok'] and 'Task:' in result['task'] and decision['suggest']['name'] in result['task']
    state = tool_usage_decisions_state_load(state_file)
    accepted = _report(_weak_pair(), state=state)
    # An accepted decision leaves the active list: the old weak searches no longer feed it.
    assert all(d['id'] != decision['id'] for d in accepted['decisions'])
    assert any(d['id'] == decision['id'] and d['status'] == 'accepted' for d in accepted['settled'])
    name = decision['suggest']['name']
    inventory = [{'module': f'fax_.{name}', 'summary': 'now exists'}]
    done = _report(_weak_pair(), inventory, state=state)
    assert any(d['id'] == decision['id'] and d['status'] == 'done' for d in done['settled'])
    assert all(d['id'] != decision['id'] for d in done['decisions'])


def test_decide_rejects_unknown_action_and_id(tmp_path):
    report = _report(_weak_pair())
    bad_action = tool_usage_decisions_decide(report['decisions'][0]['id'], 'maybe', report=report)
    assert not bad_action['ok']
    bad_id = tool_usage_decisions_decide('ffffffffffff', 'accept', report=report)
    assert not bad_id['ok']


def test_task_text_carries_the_layer_rules():
    decision = _by_kind(_report(_weak_pair(), light=False), TOOL_USAGE_DECISION_CREATE)[0]
    task = tool_usage_decisions_task(decision)
    assert 'NAME_test.py' in task and 'Search:' in task and 'cct find' in task
    assert 'docs/naming_rules.md' in task and 'docs/code_rules.md' in task


def test_signal_normalization_drops_malformed_records():
    signals = [{'kind': 'searched_not_found', 'query': 'sign a pdf'},        # ok
               {'kind': 'nonsense', 'query': 'x'},                          # unknown kind
               {'kind': 'hand_written'},                                    # no intent text
               'not a dict']
    creates = _by_kind(_report([], signals=signals), TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1


def test_signals_hook_absent_extension_contributes_nothing(monkeypatch):
    from claude_plugin import claude_plugin_ext
    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_call', lambda *a, **k: [])
    assert tool_usage_signals() == []


def test_signals_hook_collects_and_normalizes(monkeypatch):
    from claude_plugin import claude_plugin_ext
    batch = [{'source': 'retro', 'ts': NOW, 'kind': 'hand_written', 'what': 'rotate pdf',
              'session': 's1', 'project': 'alpha', 'card': 'card:9', 'minutes': '3'}]
    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_call', lambda *a, **k: [batch])
    signals = tool_usage_signals()
    assert len(signals) == 1 and signals[0]['kind'] == 'hand_written'
    assert signals[0]['minutes'] == 3.0 and signals[0]['card'] == 'card:9'
    assert signals[0]['version'] == 1


def test_pending_one_line_and_cache(monkeypatch, tmp_path):
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_PENDING', str(tmp_path / 'pending.json'))
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    events = _weak_pair() + [_run(NOW - DAY, 'pdf_.pdf_rotate', 70)]
    line = tool_usage_decisions_pending(events, journal_mtime=100.0, cache=True)
    assert line == '2 new tool decisions (create 1, improve 0, fix 1)'
    cached = tool_usage_decisions_pending([], journal_mtime=100.0, cache=True)   # same key → cache
    assert cached == line
    fresh = tool_usage_decisions_pending([], journal_mtime=200.0, cache=True)    # new key → recompute
    assert fresh == '0 new tool decisions (create 0, improve 0, fix 0)'


def test_pending_excludes_remove_and_settled(tmp_path):
    """The pending count excludes remove and already-settled decisions."""
    state_file = str(tmp_path / 'decisions.json')
    inventory = [{'module': 'demo_.demo_idle', 'summary': 'idle'}]
    # The intent must be about this project's tools (the topic gate): 'demo' is in the inventory.
    events = [_find(NOW - 3 * DAY, 'demo hello world', session='s1'),
              _find(NOW - 2 * DAY, 'demo hello', session='s2')]
    report = _report(events, inventory)
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    tool_usage_decisions_decide(create['id'], 'reject', path=state_file, report=report)
    state = tool_usage_decisions_state_load(state_file)
    line = tool_usage_decisions_pending(events, inventory, state=state, cache=False)
    assert line == '0 new tool decisions (create 0, improve 0, fix 0)'   # remove never counts


def test_format_and_top_render():
    report = _report(_weak_pair() + [_run(NOW - DAY, 'pdf_.pdf_rotate', 70)], light=False)
    full = tool_usage_decisions_format(report)
    assert 'Tool decisions:' in full and 'create' in full and 'fix' in full
    assert 'evidence:' in full and 'suggest:' in full
    top = tool_usage_decisions_top(report)
    assert 'Tool decisions (top' in top and report['decisions'][0]['id'] in top


def test_empty_report_answers_cleanly():
    """An empty report answers cleanly: no decisions, and the format and top both say none."""
    report = _report([])
    assert report['decisions'] == [] and report['counts']['new'] == 0
    assert 'none' in tool_usage_decisions_format(report)
    assert tool_usage_decisions_top(report) == 'Tool decisions: none new'


def test_state_roundtrip(tmp_path):
    """The state loads empty, saves with a schema migration, and loads back with the full field set."""
    from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISIONS_STATE_SCHEMA,
                                                   TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY)
    state_file = str(tmp_path / 'decisions.json')
    assert tool_usage_decisions_state_load(state_file) == {}
    assert tool_usage_decisions_state_save({'x': {'action': 'reject'}}, state_file)
    state = tool_usage_decisions_state_load(state_file)
    # The write migrates to the current schema: the entry gains the full field set, nothing lost.
    assert state[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA
    assert state['x'] == {'action': 'reject', 'note': '', 'ts': 0, 'weight': 0.0,
                          'name': '', 'done': False}


def test_signal_folds_into_the_nearest_create_by_meaning(monkeypatch, fake_encoder):
    """Card 2: one need in different words with no token home folds through the shared matcher."""
    from clacoto.tool_ import tool_usage_decisions as dec
    from clacoto.tool_.outcome import outcome_match as match
    monkeypatch.setattr(match, '_ENCODER', fake_encoder)
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0.6')
    rows = [_create_row('export the sales chart to png weekly')]
    dec._merge_signals(rows, {}, [_signal('export sales chart into png weekly report')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None)
    assert len(rows) == 1                                   # folded, not a second candidate
    assert rows[0]['occurrences'] == 2


def test_signal_meaning_fold_respects_the_off_switch_and_light_mode(monkeypatch, fake_encoder):
    """`memory.similarity` 0 (and the light pending path) skip the meaning fold: the signal stands."""
    from clacoto.tool_ import tool_usage_decisions as dec
    from clacoto.tool_.outcome import outcome_match as match
    monkeypatch.setattr(match, '_ENCODER', fake_encoder)
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0')
    rows = [_create_row('export the sales chart to png weekly')]
    dec._merge_signals(rows, {}, [_signal('export sales chart into png weekly report')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None)
    assert len(rows) == 2                                   # off: no fold happened
    rows = [_create_row('export the sales chart to png weekly')]
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0.6')
    dec._merge_signals(rows, {}, [_signal('export sales chart into png weekly report')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None, meaning=False)
    assert len(rows) == 2                                   # light: the encoder is not asked


def test_unrelated_signal_still_needs_its_own_row(monkeypatch, fake_encoder):
    """The meaning fold joins, never invents: a distant signal still opens its own candidate."""
    from clacoto.tool_ import tool_usage_decisions as dec
    from clacoto.tool_.outcome import outcome_match as match
    monkeypatch.setattr(match, '_ENCODER', fake_encoder)
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0.6')
    rows = [_create_row('export the sales chart to png weekly')]
    dec._merge_signals(rows, {}, [_signal('rotate the api signing key quarterly')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None)
    assert len(rows) == 2 and rows[1]['occurrences'] == 1


def _create_row(title, key='fuzzle quokka wamble'):
    """One bare CREATE row for `_merge_signals` (the token key is unrelated to the title on purpose)."""
    return {'id': f'dec-{title[:8]}', 'kind': TOOL_USAGE_DECISION_CREATE, 'key': key,
            'title': title, 'query': title, 'status': 'new', 'occurrences': 1, 'sessions': 1,
            'projects': 1, 'days': 1, 'first_t': NOW - 2 * DAY, 'last_t': NOW - DAY,
            'first': '2026-06-20', 'last': '2026-06-21', 'minutes': 0.0, 'weight': 1.0,
            'evidence': {}, 'nearest': [], 'suggest': {}}


def _signal(what):
    return {'source': 'retro', 'ts': NOW - DAY, 'session': 's9', 'project': 'alpha',
            'kind': 'searched_not_found', 'what': what, 'note': '', 'minutes': 0.0, 'card': 'card:1'}

def _find(t, query, project='alpha', session='s1', hits=(), best=0.0):
    return {'t': t, 'kind': 'find', 'project': project, 'session': session,
            'cwd': f'/tmp/{project}', 'query': query, 'hits': list(hits), 'n': len(hits),
            'best': best, 'weak': True}


def _run(t, name, rc, project='alpha', session='s1'):
    return {'t': t, 'kind': 'run', 'project': project, 'session': session,
            'cwd': f'/tmp/{project}', 'name': name, 'rc': rc, 'sec': 0.1}


def _weak_pair():
    return [_find(NOW - 3 * DAY, 'send a fax to email', session='s1'),
            _find(NOW - 2 * DAY, 'fax to email', session='s2')]


def _report(events, inventory=None, signals=None, state=None, **kw):
    kw.setdefault('now', NOW)
    kw.setdefault('days', 0)
    return tool_usage_decisions(events, inventory, signals, state, **kw)


def _by_kind(report, kind):
    return [d for d in report['decisions'] if d['kind'] == kind]
def _git_tool(root, stem, born):
    """A tracked tool file in a fresh git repo, first committed at the fixed time `born`."""
    root.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
    file = root / f'{stem}.py'
    file.write_text(f'"""tool {stem}"""\n')
    when = datetime.fromtimestamp(born, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S +0000')
    env = {**os.environ, 'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when,
           'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
           'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'}
    subprocess.run(['git', 'add', file.name], cwd=root, check=True)
    subprocess.run(['git', 'commit', '-qm', 'add'], cwd=root, env=env, check=True)
    return file


