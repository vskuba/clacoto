"""Tests for the unified tool-decisions report (`tool_usage_decisions`) on synthetic data.

Generic phrases only; a fixed clock so the recency and the deferral aging are deterministic.
"""
import os
import subprocess
from datetime import datetime, timezone

import pytest

from clacoto_tools.config_.config_setting import config_setting_set
from clacoto.tool_.tool_usage_decisions import (
    TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX, TOOL_USAGE_DECISION_IMPROVE,
    TOOL_USAGE_DECISION_REMOVE, _decision_id, _machine_settle_note, tool_usage_decisions,
    tool_usage_decisions_decide, tool_usage_decisions_format, tool_usage_decisions_state_load,
    tool_usage_decisions_pending, tool_usage_decisions_state_save,
    tool_usage_decisions_candidate_processed_days, tool_usage_decisions_proposal_processed_days,
    tool_usage_decisions_task, tool_usage_decisions_top, tool_usage_decisions_signals,
    tool_usage_decisions_signals_check, tool_usage_decisions_signals_text)

NOW = 1_900_000_000
DAY = 86400


def test_an_answered_row_outlives_the_searches_behind_it(tmp_path):
    """Accepted and rejected rows are kept with their answer; without any event left they still stand in the report."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair())
    row = report['decisions'][0]
    for action, listed in (('reject', 'rejected'), ('done', 'settled')):
        assert tool_usage_decisions_decide(row['id'], action, path=state_file, report=report, now=NOW,
                                           note='why ' + action)['ok']
        state = tool_usage_decisions_state_load(state_file)
        assert [(d['id'], d['settle_note']) for d in _report(_weak_pair(), state=state)[listed]] == [
            (row['id'], 'why ' + action)]
        empty = _report([], state=state, now=NOW + 80 * DAY)
        kept = empty[listed]
        assert [(d['id'], d['title'], d['answer'], d['settled_t']) for d in kept] == [
            (row['id'], row['title'], {'reject': 'rejected', 'done': 'done'}[action],
             float(int(NOW)))]
        assert all(d['id'] != row['id'] for d in empty['decisions'])
        future = NOW + 91 * DAY
        fresh = [{**event, 't': event['t'] + 91 * DAY} for event in _weak_pair()]
        forgotten = _report(fresh, state=state, now=future)
        assert all(d['id'] != row['id'] for d in forgotten[listed])
        assert any(d['id'] == row['id'] and d['status'] == 'new'
                   for d in forgotten['decisions'])


def test_decision_carries_its_project_names_and_settled_day():
    """A decision names the projects its evidence came from (not just a count), and a settled
    decision carries the day it was settled."""
    from datetime import datetime
    events = [_find(NOW - 3 * DAY, 'send a fax to email', project='alpha', session='s1'),
              _find(NOW - 2 * DAY, 'fax to email', project='beta', session='s2')]
    report = _report(events)
    creates = _by_kind(report, 'create')
    assert creates, 'the weak pair must cluster into a create decision'
    assert creates[0]['project_names'] == ['alpha', 'beta']
    settle_t = NOW - DAY
    report2 = _report(events, state={creates[0]['id']: {'action': 'accept', 'ts': settle_t,
                                                        'note': '', 'weight': 0.0, 'name': '',
                                                        'done': False}})
    settled = [d for d in report2['settled'] if d['id'] == creates[0]['id']]
    assert settled and settled[0]['settled'] == datetime.fromtimestamp(settle_t).strftime('%Y-%m-%d')
    assert settled[0]['settled_t'] == settle_t


def test_weak_cluster_becomes_a_create_decision():
    report = _report(_weak_pair())
    creates = _by_kind(report, TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1
    decision = creates[0]
    assert decision['occurrences'] == 2 and decision['sessions'] == 2
    assert decision['status'] == 'new' and decision['weight'] > 0
    assert len(decision['id']) == 12
    assert decision['evidence']['search_journal'][0]['count'] == 2


def test_cluster_evidence_holds_every_distinct_query_newest_first():
    """The decision evidence carries every distinct query newest first with its own best hit."""
    events = [
        _find(NOW - 4 * DAY, 'send a fax to email', hits=['fax_send'], best=0.82, session='s1'),
        _find(NOW - 3 * DAY, 'send fax to email', hits=['fax_send'], best=0.7, session='s1'),
        _find(NOW - 2 * DAY, 'send fax to email', hits=['fax_send'], best=0.4, session='s2'),
        _find(NOW - DAY, 'send a fax to email', hits=['other'], best=0.5, session='s2'),
    ]
    report = _report(events)
    queries = report['decisions'][0]['evidence']['search_journal'][0]['search_queries']
    assert [row['query'] for row in queries] == ['send a fax to email', 'send fax to email']
    assert queries[0]['t'] == NOW - DAY
    assert queries[0]['best'] == {'score': 0.82, 'hit': 'fax_send'}
    assert queries[1]['t'] == NOW - 2 * DAY
    assert queries[1]['best'] == {'score': 0.7, 'hit': 'fax_send'}


def test_decision_id_is_stable_across_runs():
    first = _report(_weak_pair())['decisions'][0]['id']
    again = _report(_weak_pair() + [_find(NOW - DAY, 'fax to email', session='s3')])
    assert again['decisions'][0]['id'] == first             # same intent, same id


def test_reword_cluster_becomes_improve_description():
    events = [_find(NOW - DAY, 'screenshot the page', hits=['web_.web_shot'], best=0.42)]
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page',
                  'same_project': True}]
    report = _report(events, inventory, search=lambda query, limit: [])
    improves = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
    assert len(improves) == 1 and improves[0]['occurrences'] == 1
    assert improves[0]['improve_tool'] == 'web_.web_shot'


def test_shared_layer_weak_hit_does_not_turn_a_missing_need_into_improve():
    """A reword cluster whose best hit is the shared layer stays a CREATE of the need."""
    need = 'count markdown headings per level in a file'
    inventory = [{'module': 'clacoto.docs_.docs_blocks',
                  'summary': 'The table of docs: every markdown file, its first heading',
                  'same_project': False},
                 {'module': 'demo_.demo_notes', 'summary': 'notes', 'same_project': True}]
    events = [_find(NOW - 3 * DAY, need, hits=['clacoto.docs_.docs_blocks'], best=0.65,
                    session='s1'),
              _find(NOW - 2 * DAY, need, hits=['clacoto.docs_.docs_blocks'], best=0.65,
                    session='s2')]
    report = _report(events, inventory, search=lambda query, limit: [])
    creates = _by_kind(report, TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1
    assert creates[0]['title'] == need
    assert creates[0]['suggest']['scope'] == 'project'
    assert creates[0]['suggest']['name'] == 'markdown_heading_level'
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_same_project_unrelated_weak_hit_stays_create():
    """A high score alone does not make a same-project tool cover a different need."""
    inventory = [{'module': 'demo_.demo_invoice', 'summary': 'send an invoice pdf',
                  'same_project': True},
                 {'module': 'demo_.demo_notes', 'summary': 'markdown notes',
                  'same_project': True}]
    events = [_find(NOW - DAY, 'count markdown headings per level in a file',
                    hits=['demo_.demo_invoice'], best=0.86, session='s1'),
              _find(NOW - 2 * DAY, 'count markdown headings per level in a file',
                    hits=['demo_.demo_invoice'], best=0.86, session='s2')]
    report = _report(events, inventory, search=lambda query, limit: [])
    assert len(_by_kind(report, TOOL_USAGE_DECISION_CREATE)) == 1
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_same_project_topic_hit_improves_that_tool():
    """A same-project hit with topic affinity still becomes IMPROVE of that target."""
    inventory = [{'module': 'demo_.demo_headings', 'summary': 'count markdown headings by level',
                  'same_project': True}]
    events = [_find(NOW - DAY, 'count markdown headings per level in a file',
                    hits=['demo_.demo_headings'], best=0.65, session='s1')]
    improves = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                        TOOL_USAGE_DECISION_IMPROVE)
    assert len(improves) == 1
    assert improves[0]['improve_tool'] == 'demo_.demo_headings'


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
    events = [hello,
              _find(NOW - 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s2'),
              _find(NOW - 3 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s3'),
              _run(NOW - 2 * DAY, 'demo_.demo_other', 0),
              _run(NOW - 3 * DAY, 'demo_.demo_other', 0)]   # a mature window: three distinct days
    report = _report(events, inventory)
    improve = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
    remove = _by_kind(report, TOOL_USAGE_DECISION_REMOVE)
    assert [d['key'] for d in improve] == ['demo_.demo_hello']
    # the search that offered the tool is named, so a reader sees why it was out of place
    assert improve[0]['reason'] == 'misdescription'
    assert improve[0]['evidence']['search_journal'][0]['search_queries'] == [
        {'query': 'hello', 't': int(NOW - DAY), 'best': {'score': 1.0, 'hit': 'demo_.demo_hello'},
         'offered': [{'tool': 'demo_.demo_hello', 'name': 'demo_hello', 'percent': None}],
         'outcome': []}]
    assert [d['key'] for d in remove] == ['demo_.demo_idle']
    assert remove[0]['weight'] == 0.0                       # low priority, only listed


def test_a_tool_below_the_first_place_is_neither_improved_nor_removed():
    """Only the searches that offered the tool first speak of its description: company of a better
    answer gives no row, and being shown at all still keeps the tool from the retire list."""
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'}]
    runs = [_run(NOW - DAY, 'demo_.demo_other', 0), _run(NOW - 2 * DAY, 'demo_.demo_other', 0)]
    below = [_find(NOW - i * DAY, f'other {i}', hits=['demo_.demo_other', 'demo_.demo_hello'], best=1.0,
                   session=f'b{i}') for i in range(1, 6)]
    report = _report(below + runs, inventory)
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []
    assert _by_kind(report, TOOL_USAGE_DECISION_REMOVE) == []
    first = [_find(NOW - i * DAY, 'hello', hits=['demo_.demo_hello', 'demo_.demo_other'], best=1.0,
                   session=f'f{i}') for i in range(1, 4)]
    row, = _by_kind(_report(below + first + runs, inventory), TOOL_USAGE_DECISION_IMPROVE)
    assert (row['occurrences'], row['sessions'], len(row['marks'])) == (3, 3, 3)
    evidence = row['evidence']['search_journal'][0]
    assert evidence['shown'] == 3 and [q['query'] for q in evidence['search_queries']] == ['hello']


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


def test_remove_candidate_dated_when_it_became_one(tmp_path):
    """A never-shown tool is dated by the day it became a candidate (the file's age start
    plus remove_days), not by the build clock: two builds an hour apart agree."""
    old = _git_tool(tmp_path / 'old_repo', 'old_tool', NOW - 100 * DAY)
    inventory = [{'module': 'shop_.old_tool', 'summary': 'old', 'path': str(old)}]
    first = _by_kind(_report([], inventory), TOOL_USAGE_DECISION_REMOVE)
    later = _by_kind(_report([], inventory, now=NOW + 3600), TOOL_USAGE_DECISION_REMOVE)
    assert first and later
    candidate = NOW - 100 * DAY + 60 * DAY
    day = datetime.fromtimestamp(candidate).strftime('%Y-%m-%d')
    assert first[0]['first_t'] == later[0]['first_t'] == candidate
    assert first[0]['last_t'] == first[0]['first_t']
    assert first[0]['first'] == first[0]['last'] == day
    assert first[0]['weight'] == 0.0


def test_machine_inventory_walks_registered_projects_only(tmp_path, monkeypatch):
    """The machine-wide inventory (root = the home folder) indexes the registered projects'
    tool floors and never walks the home folder itself: old functions in an unregistered
    folder are not retire candidates, while the registered project's own old tool still is."""
    from clacoto.project import project_registry as reg
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_inventory
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv(reg.PROJECT_REGISTRY_FILE_ENV, str(tmp_path / 'projects.json'))
    project = _installed_project(home / 'shop')
    tool = project / '.clacoto' / 'tools' / 'x_' / 'x_do.py'
    tool.parent.mkdir(parents=True)
    tool.write_text('"""do x."""\n\ndef x_do():\n    """Do x."""\n', encoding='utf-8')
    os.utime(tool, (NOW - 100 * DAY, NOW - 100 * DAY))
    foreign = home / 'foreign' / 'old_do.py'
    foreign.parent.mkdir(parents=True)
    foreign.write_text('"""old foreign helper."""\n\ndef old_do():\n    """Old foreign helper."""\n',
                       encoding='utf-8')
    os.utime(foreign, (NOW - 100 * DAY, NOW - 100 * DAY))
    assert reg.project_registry_register(project)
    inventory = tool_usage_decisions_inventory(str(home))
    modules = [row['module'] for row in inventory]
    assert 'x_.x_do' in modules
    assert 'foreign.old_do' not in modules
    assert not any('foreign' in row['path'] for row in inventory)
    layer = [row for row in inventory if row['module'] != 'x_.x_do']
    assert layer and all(row['project_owned'] for row in layer)
    removes = _by_kind(_report([], inventory), TOOL_USAGE_DECISION_REMOVE)
    keys = [d['key'] for d in removes]
    assert 'x_.x_do' in keys
    assert all('old_do' not in key for key in keys)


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
    mature = _report([shown,
                      _find(NOW - DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s2'),
                      _find(NOW - 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s3'),
                      _run(NOW - DAY, 'demo_.demo_other', 0),
                      _run(NOW - 2 * DAY, 'demo_.demo_other', 0)], inventory)
    assert [d['key'] for d in _by_kind(mature, TOOL_USAGE_DECISION_IMPROVE)] == ['demo_.demo_hello']
    assert [d['key'] for d in _by_kind(mature, TOOL_USAGE_DECISION_REMOVE)] == ['demo_.demo_idle']


def test_shown_not_run_improve_needs_the_configured_occurrences():
    """Two shows are still a note; the third show makes the improve candidate."""
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'}]
    shows = [_find(NOW - DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session=f's{i}')
             for i in range(1, 5)]
    runs = [_run(NOW - 2 * DAY, 'demo_.demo_other', 0),
            _run(NOW - 3 * DAY, 'demo_.demo_other', 0)]          # a mature window
    assert _by_kind(_report(shows[:2] + runs, inventory), TOOL_USAGE_DECISION_IMPROVE) == []
    assert len(_by_kind(_report(shows[:3] + runs, inventory), TOOL_USAGE_DECISION_IMPROVE)) == 1
    from clacoto_tools.config_.config_setting import config_setting_set
    assert config_setting_set({'loop.improve_min_occurrences': 4})['ok']
    assert _by_kind(_report(shows[:3] + runs, inventory), TOOL_USAGE_DECISION_IMPROVE) == []
    assert len(_by_kind(_report(shows + runs, inventory), TOOL_USAGE_DECISION_IMPROVE)) == 1


def test_silent_decisions_are_archived_after_the_configured_days():
    """A create with no new signal for 30 days leaves the active list into archived."""
    report = _report(_weak_pair())
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    assert report['archive_days'] == 30 and report['archived'] == []
    fresh = _report(_weak_pair(), now=NOW + 27 * DAY)             # 29 days after the last signal
    assert [d['id'] for d in _by_kind(fresh, TOOL_USAGE_DECISION_CREATE)] == [create['id']]
    old = _report(_weak_pair(), now=NOW + 29 * DAY)               # 31 days after the last signal
    assert _by_kind(old, TOOL_USAGE_DECISION_CREATE) == []
    assert [d['id'] for d in old['archived']] == [create['id']]
    assert old['counts']['archived'] == 1 and old['counts']['active'] == 0
    assert old['archived'][0]['status'] == 'archived'
    from clacoto_tools.config_.config_setting import config_setting_set
    assert config_setting_set({'loop.archive_days': 60})['ok']
    kept = _report(_weak_pair(), now=NOW + 29 * DAY)
    assert [d['id'] for d in _by_kind(kept, TOOL_USAGE_DECISION_CREATE)] == [create['id']]
    assert kept['archived'] == []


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
    """A contributed intent stands when repeated, or when the project report owns it.

    The machine-wide store is a stream of one-off notes (§9.2): one card writing "searched X,
    found nothing" once is not a decision of every project; the same intent from two records is,
    and in a project-scoped report the project's own evidence stands alone.
    """
    one = {'source': 'retro', 'ts': NOW - DAY, 'kind': 'searched_not_found',
           'query': 'sign a pdf document', 'session': 's1', 'project': 'alpha'}
    assert _by_kind(_report([], signals=[one]), TOOL_USAGE_DECISION_CREATE) == []   # machine: a one-off stands aside
    again = dict(one, session='s2', ts=NOW - 2 * DAY)
    creates = _by_kind(_report([], signals=[one, again]), TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1 and creates[0]['occurrences'] == 2                      # repeated — a candidate
    own = _by_kind(_report([], signals=[one], projects={'alpha'}), TOOL_USAGE_DECISION_CREATE)
    assert len(own) == 1 and own[0]['marks'] == [[NOW - DAY, 'alpha', 1]]            # own evidence stands alone


def test_time_sink_signal_never_opens_a_row():
    """Lost minutes are weight for a matching decision, never a candidate of their own."""
    sink = {'source': 'retro', 'ts': NOW - DAY, 'kind': 'time_sink',
            'what': 'sign a pdf document', 'minutes': 90, 'session': 's1'}
    assert _by_kind(_report([], signals=[sink]), TOOL_USAGE_DECISION_CREATE) == []
    assert _by_kind(_report([], signals=[sink, dict(sink, session='s2')]),
                    TOOL_USAGE_DECISION_CREATE) == []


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


def test_suggested_name_and_place_project_vs_universal(tmp_path):
    """Maintainer mode on: a single-project need stays project, a cross-project need goes universal."""
    _universal_checkout_on(tmp_path)
    one = _by_kind(_report(_weak_pair(), light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert one['suggest']['scope'] == 'project'
    assert one['suggest']['place'].startswith('.clacoto/tools/')
    assert one['suggest']['name'] and '_' in one['suggest']['name']
    cross = [_find(NOW - DAY, 'send a fax to email', project='alpha', session='s1'),
             _find(NOW - DAY, 'fax to email', project='beta', session='s2')]
    two = _by_kind(_report(cross, light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert two['suggest']['scope'] == 'universal'
    assert two['suggest']['place'].startswith('src/clacoto/')


def test_bench_labels_do_not_make_a_need_universal():
    """The live symptom: a bench row (project 'tool_find_steps') faked a second project.

    One repo's need plus the writer-module label read `projects 2` — the suggest then promised a
    universal place for what belongs to the project (the Dec data: 'credential select' landed as
    `credential_select` under src/clacoto/). A machinery label names no project: the scope stays.
    """
    pair = [_find(NOW - DAY, 'select stored api credentials', project='alpha', session='s1'),
            {'t': NOW - DAY, 'kind': 'find', 'project': 'tool_find_steps', 'session': '',
             'query': 'select stored api credentials', 'hits': [], 'n': 0, 'weak': True}]
    row = _by_kind(_report(pair, light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert row['projects'] == 1                             # the bench label joined no count
    assert row['suggest']['scope'] == 'project'
    assert row['suggest']['place'].startswith('.clacoto/tools/')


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


def test_nearest_existing_tool_turns_create_into_improve(monkeypatch, tmp_path):
    """The live gap: `deploy_precheck has no --base` is IMPROVE of deploy_precheck, not a new tool.

    The original CREATE id survives so a recorded owner answer still reaches the converted row.
    """
    from clacoto.tool_.tool_loop_answer import tool_loop_answer
    events = [_find(NOW - 3 * DAY, 'deploy_precheck has no --base', session='s1'),
              _find(NOW - 2 * DAY, 'deploy_precheck has no --base', session='s2')]

    def weak(query, limit):
        return [{'module': 'clacoto.deploy_.deploy_precheck', 'name': 'deploy_precheck_main',
                 'summary': 'precheck deploy', 'weight': 10.0, 'confidence': 20.0}]

    def strong(query, limit):
        return [{'module': 'clacoto.deploy_.deploy_precheck', 'name': 'deploy_precheck_main',
                 'summary': 'precheck deploy', 'weight': 10.0, 'confidence': 100.0}]

    inventory = [{'module': 'clacoto.deploy_.deploy_precheck', 'summary': 'precheck deploy',
                  'same_project': True}]
    create = _by_kind(_report(events, inventory, search=weak, light=False),
                      TOOL_USAGE_DECISION_CREATE)[0]
    report = _report(events, inventory, search=strong, light=False)
    assert _by_kind(report, TOOL_USAGE_DECISION_CREATE) == []
    improve = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)[0]
    assert improve['id'] == create['id']
    assert improve['key'] == improve['improve_tool'] == 'clacoto.deploy_.deploy_precheck'
    assert improve['title'].startswith('clacoto.deploy_.deploy_precheck:')
    assert improve['missing'] == 'deploy_precheck has no --base'
    assert improve['nearest'][0]['confidence'] == 100.0
    assert 'do not create a separate tool' in tool_usage_decisions_task(improve)

    state_file = str(tmp_path / 'decisions.json')
    answer = tool_loop_answer(improve['id'], 'never', report=report, path=state_file, now=NOW)
    assert answer['ok'] and answer['action'] == 'reject'
    state = tool_usage_decisions_state_load(state_file)
    after = _report(events, inventory, search=strong, light=False, state=state, now=NOW + DAY)
    assert all(row['id'] != improve['id'] for row in after['decisions'])


def test_nearest_shared_layer_tool_named_in_query_is_not_improved_in_a_project_report():
    """Naming a shared-layer tool does not turn the project's need into its IMPROVE."""
    events = [_find(NOW - 3 * DAY, 'deploy_precheck has no --base', session='s1'),
              _find(NOW - 2 * DAY, 'deploy_precheck has no --base', session='s2')]
    inventory = [{'module': 'clacoto.deploy_.deploy_precheck', 'summary': 'precheck deploy',
                  'same_project': False}]

    def strong(query, limit):
        return [{'module': 'clacoto.deploy_.deploy_precheck', 'name': 'deploy_precheck_main',
                 'summary': 'precheck deploy', 'weight': 10.0, 'confidence': 100.0}]

    report = _report(events, inventory, search=strong, light=False)
    assert len(_by_kind(report, TOOL_USAGE_DECISION_CREATE)) == 1
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_nearest_match_without_the_tool_name_keeps_create():
    """A generic query does not become IMPROVE just because some tool scores high by tokens."""
    events = [_find(NOW - 3 * DAY, 'send a fax to email', session='s1'),
              _find(NOW - 2 * DAY, 'fax to email', session='s2')]

    def strong(query, limit):
        return [{'module': 'clacoto.deploy_.deploy_precheck', 'name': 'deploy_precheck_main',
                 'summary': 'precheck deploy', 'weight': 10.0, 'confidence': 100.0}]

    report = _report(events, search=strong, light=False)
    assert len(_by_kind(report, TOOL_USAGE_DECISION_CREATE)) == 1
    assert _by_kind(report, TOOL_USAGE_DECISION_IMPROVE) == []


def test_a_need_the_search_answers_today_leaves_the_list():
    """Confident and about the need: nothing is left to do. Confident about something else: still a create."""
    events = [_find(NOW - 3 * DAY, 'sign an url with an expiry', session='s1'),
              _find(NOW - 2 * DAY, 'sign an url with an expiry', session='s2')]
    report = _report(events, search=_offer(('acme.auth_.auth_signed', 'sign an url, expiry checked', 100.0)), light=False)
    assert report['decisions'] == [] and report['counts']['found'] == 1
    for offer in (('acme.fax_.fax_send', 'send a fax', 100.0), ('acme.auth_.auth_signed', 'sign an url', 60.0)):
        report = _report(events, search=_offer(offer), light=False)
        assert [row['kind'] for row in report['decisions']] == [TOOL_USAGE_DECISION_CREATE]
        assert report['counts']['found'] == 0


def test_the_tool_run_right_after_the_search_is_the_one_to_improve():
    """The offered tool the agent ran first is named, in any layer; a later, foreign or unrelated run is not."""
    query = 'sync documentation fingerprints'
    offer = _offer(('acme.text_.text_diff', 'compare documentation texts', 50.0),
                   ('acme.docs_.docs_lint', 'documentation lint and fingerprints', 47.0),
                   ('acme.board_.acme_board', 'cards of agents', 40.0))
    finds = [_find(NOW - 3 * DAY, query, session='s1'), _find(NOW - 2 * DAY, query, session='s2')]

    def rows(*runs):
        return [(row['kind'], row.get('improve_tool', '')) for row in _report([*finds, *runs], search=offer, light=False)['decisions']
                if row['kind'] != TOOL_USAGE_DECISION_FIX]

    create = [(TOOL_USAGE_DECISION_CREATE, '')]
    assert rows(_run(NOW - 3 * DAY + 60, 'acme.docs_.docs_lint', 0, session='s1')) == [
        (TOOL_USAGE_DECISION_IMPROVE, 'acme.docs_.docs_lint')]
    assert rows(_run(NOW - 3 * DAY + 3600, 'acme.docs_.docs_lint', 0, session='s1')) == create
    assert rows(_run(NOW - 3 * DAY + 60, 'acme.docs_.docs_lint', 0, session='other')) == create
    assert rows(_run(NOW - 3 * DAY + 60, 'acme-board', 0, session='s1')) == create
    assert rows(_run(NOW - 3 * DAY + 30, 'acme.git_.git_commit', 0, session='s1'),
                _run(NOW - 3 * DAY + 60, 'acme.docs_.docs_lint', 0, session='s1')) == create


def test_the_nearest_tools_are_searched_past_the_learned_answers():
    """Learned records take places of the answer, so more answers are asked for than are kept."""
    asked = []

    def search(query, limit):
        asked.append(limit)
        return _offer(*[(f'acme.fax_.fax_{number}', 'x', 1.0) for number in range(limit)])(query, limit)

    create = _by_kind(_report(_weak_pair(), search=search, light=False), TOOL_USAGE_DECISION_CREATE)[0]
    assert asked and min(asked) > 3 and len(create['nearest']) == 3


@pytest.mark.parametrize(('query', 'name'), [
    ('move files to the trash bin instead of deleting', 'file_trash_bin'),
    ('resolve merge conflict markers in git', 'git_conflict_marker'),
    ('copy tracked repositories', 'tracked_repository'),
    ('run the sandbox test', 'tests_sandbox'),
    ('kubernetes pod logs', 'kubernetes_pod_log'),
    ('grommet saddle tally test', 'grommet_saddle_tally'),
])
def test_a_suggested_name_keeps_whole_words_in_their_order(query, name):
    """Words are not cut to stems nor sorted; a word that is a folder of the tools comes first."""
    from clacoto.tool_ import tool_usage_decisions
    suggest = tool_usage_decisions._suggest_name_place(query, 1, frozenset({'git', 'tests'}))
    assert suggest['name'] == name
    assert suggest['place'] == f".clacoto/tools/{name.split('_')[0]}_/{name}.py"


def test_light_skips_nearest_and_suggest():
    report = _report(_weak_pair(), light=True)
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    assert create['nearest'] == [] and create['suggest'] == {}


def test_rejected_decision_stays_hidden_inside_the_keep_period(tmp_path):
    """A rejected decision does not return inside the keep period, even with new searches."""
    state_file = str(tmp_path / 'decisions.json')
    report = _report(_weak_pair())
    decision = report['decisions'][0]
    tool_usage_decisions_decide(decision['id'], 'reject', note='not needed',
                                path=state_file, report=report)
    state = tool_usage_decisions_state_load(state_file, now=NOW + 30 * DAY)
    later = _report(_weak_pair() + [_find(NOW, 'fax to email', session='s9')],
                    state=state, now=NOW + 30 * DAY)
    assert all(d['id'] != decision['id'] for d in later['decisions'])
    edge = _report(_weak_pair(), state=tool_usage_decisions_state_load(state_file,
                                                                       now=NOW + 90 * DAY),
                   now=NOW + 90 * DAY)
    assert all(d['id'] != decision['id'] for d in edge['decisions'])
    future = NOW + 90 * DAY + 1
    fresh = [{**event, 't': event['t'] + 90 * DAY + 1} for event in _weak_pair()]
    forgotten = _report(fresh, state=tool_usage_decisions_state_load(
        state_file, now=future), now=future)
    assert any(d['id'] == decision['id'] and d['status'] == 'new'
               for d in forgotten['decisions'])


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
    assert 'docs/rule/naming.md' in task and 'docs/rule/code.md' in task


def test_signal_normalization_drops_malformed_records():
    good = {'kind': 'searched_not_found', 'query': 'sign a pdf', 'ts': NOW, 'session': 's1'}
    signals = [good, dict(good, session='s2'),                                # the repeat that stands
               {'kind': 'nonsense', 'query': 'x'},                            # unknown kind
               {'kind': 'hand_written'},                                      # no intent text
               'not a dict']
    creates = _by_kind(_report([], signals=signals), TOOL_USAGE_DECISION_CREATE)
    assert len(creates) == 1


def test_signals_route_through_the_extension_resolver(monkeypatch):
    """The resolver's providers are the primary route (pip mode included, §9.1)."""
    batch = [{'source': 'retro', 'ts': NOW, 'kind': 'hand_written', 'what': 'rotate pdf',
              'session': 's1', 'project': 'alpha', 'card': 'card:9', 'minutes': '3'}]
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers',
                        lambda: [{'name': 'x', 'mode': 'entry point', 'ref': 'm:f',
                                  'call': lambda: [dict(one) for one in batch], 'error': ''}])
    signals = tool_usage_decisions_signals()
    assert len(signals) == 1 and signals[0]['kind'] == 'hand_written'
    assert signals[0]['minutes'] == 3.0 and signals[0]['card'] == 'card:9'
    assert signals[0]['version'] == 1


def test_signals_same_records_through_two_addresses_count_once(monkeypatch):
    """A plugin registered AND floored contributes its rows once (`--signals-check` names it)."""
    batch = [{'source': 'retro', 'ts': NOW, 'kind': 'hand_written', 'what': 'rotate pdf'}]
    call = lambda: [dict(one) for one in batch]
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers',
                        lambda: [{'name': 'a', 'mode': 'entry point', 'ref': 'm:f', 'call': call, 'error': ''},
                                 {'name': 'b', 'mode': 'plugin sidecar', 'ref': 'm:f', 'call': call,
                                  'error': ''}])
    check = tool_usage_decisions_signals_check()
    assert check['total'] == 1 and check['deduped'] == 1
    assert [one['rows'] for one in check['providers']] == [1, 1]


def test_signals_floors_walk_is_the_checkout_fallback(monkeypatch):
    """No provider discovered — the name-based floors walk still contributes (kept route)."""
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers',
                        lambda: [])
    from clacoto.claude_ import claude_plugin_ext

    class Ext:
        __name__ = 'claude_hook_ext_fake'

        @staticmethod
        def usage_signals():
            return [{'source': 'r', 'ts': NOW, 'kind': 'suggestion', 'what': 'add a fleet tool'}]

    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix: [Ext])
    rows = tool_usage_decisions_signals()
    assert len(rows) == 1 and rows[0]['kind'] == 'suggestion'
    assert tool_usage_decisions_signals_check()['harness'] is True


def test_signals_check_probe_names_the_failures(monkeypatch):
    """A provider that throws is skipped, and the probe says so (fix 5)."""
    def boom():
        raise RuntimeError('store unreadable')

    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers',
                        lambda: [{'name': 'x', 'mode': 'entry point', 'ref': 'm:f',
                                  'call': boom, 'error': ''}])
    check = tool_usage_decisions_signals_check()
    assert check['total'] == 0
    assert check['providers'][0]['call_ok'] is False
    assert 'RuntimeError' in check['providers'][0]['error']
    assert 'FAILED' in tool_usage_decisions_signals_text()


def test_signals_absent_everywhere_contributes_nothing(monkeypatch):
    """No provider on either route and no floors module — the feed is empty, the probe says why."""
    monkeypatch.setattr('clacoto.clacoto.clacoto_extensions.clacoto_extensions_usage_signal_providers',
                        lambda: [])
    from clacoto.claude_ import claude_plugin_ext
    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix: [])
    assert tool_usage_decisions_signals() == []
    assert 'no provider discovered' in tool_usage_decisions_signals_text()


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


def test_rows_carry_evidence_marks():
    """Every active row answers `marks`: [t, project, who] per piece of evidence (the Retro buckets)."""
    create = _by_kind(_report(_weak_pair()), TOOL_USAGE_DECISION_CREATE)[0]
    assert sorted(one[0] for one in create['marks']) == [NOW - 3 * DAY, NOW - 2 * DAY]
    assert {one[1] for one in create['marks']} == {'alpha'}
    assert {one[2] for one in create['marks']} == {0}         # both stamps are the journal's


def test_pending_key_follows_root_inventory_and_signals(monkeypatch, tmp_path):
    """The pending line is keyed per project, inventory and signals — no stale cross-project answer."""
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_pending_info
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_PENDING', str(tmp_path / 'pending.json'))
    monkeypatch.setenv('TOOL_USAGE_DECISIONS_STATE', str(tmp_path / 'decisions.json'))
    events = _weak_pair()
    first = tool_usage_decisions_pending_info(events, journal_mtime=100.0, root='/p/one')
    assert first['cached'] is False and first['key']['root'] == '/p/one'
    again = tool_usage_decisions_pending_info(events, journal_mtime=100.0, root='/p/one')
    assert again['cached'] is True and again['key'] == first['key']
    other = tool_usage_decisions_pending_info(events, journal_mtime=100.0, root='/p/two')
    assert other['cached'] is False and other['key'] != first['key']   # a second project, a new line
    inv = [{'module': 'demo_.demo_x', 'summary': 'x'}]
    grown = tool_usage_decisions_pending_info(events, inv, journal_mtime=100.0, root='/p/one')
    assert grown['key']['inventory'] != first['key']['inventory']      # the catalog moved — recompute
    sig = [{'source': 'r', 'ts': NOW - DAY, 'kind': 'hand_written', 'what': 'rotate pdf',
            'project': 'alpha'}]
    fresh = tool_usage_decisions_pending_info(events, inv, sig, journal_mtime=100.0, root='/p/one')
    assert fresh['cached'] is False                                    # a fresh retro record lands
    assert fresh['key']['signals'] == [1, int(NOW - DAY)]


def test_pending_excludes_remove_and_settled(tmp_path):
    """The pending count excludes remove and already-settled decisions."""
    state_file = str(tmp_path / 'decisions.json')
    inventory = [{'module': 'demo_.demo_idle', 'summary': 'idle'}]
    # The intent must be about this project's tools (the topic check): 'demo' is in the inventory.
    events = [_find(NOW - 3 * DAY, 'demo hello world', session='s1'),
              _find(NOW - 2 * DAY, 'demo hello', session='s2')]
    report = _report(events, inventory)
    create = _by_kind(report, TOOL_USAGE_DECISION_CREATE)[0]
    tool_usage_decisions_decide(create['id'], 'reject', note='not needed',
                                path=state_file, report=report)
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
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None, own={'alpha'})
    assert len(rows) == 2                                   # off: no fold happened
    rows = [_create_row('export the sales chart to png weekly')]
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0.6')
    dec._merge_signals(rows, {}, [_signal('export sales chart into png weekly report')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None, meaning=False,
                       own={'alpha'})
    assert len(rows) == 2                                   # light: the encoder is not asked


def test_unrelated_signal_still_needs_its_own_row(monkeypatch, fake_encoder):
    """The meaning fold joins, never invents: a distant signal still opens its own candidate."""
    from clacoto.tool_ import tool_usage_decisions as dec
    from clacoto.tool_.outcome import outcome_match as match
    monkeypatch.setattr(match, '_ENCODER', fake_encoder)
    monkeypatch.setenv('CLACOTO_MEMORY_SIMILARITY', '0.6')
    rows = [_create_row('export the sales chart to png weekly')]
    # `own={'alpha'}`: the signal names the project of the report, so its one-off note may stand —
    # the repetition law (project_usage_contract.md § 3) is what filters a FOREIGN one-off, not the fold path under test.
    dec._merge_signals(rows, {}, [_signal('rotate the api signing key quarterly')],
                       NOW, dec.TOOL_USAGE_DECISIONS_WEIGHTS, 0.6, None, own={'alpha'})
    assert len(rows) == 2 and rows[1]['occurrences'] == 1


def test_nearest_tools_memoizes_per_query_and_search():
    """The same intent through the same search answers from the cache: one lookup per pair."""
    from clacoto.tool_.tool_usage_decisions import _NEAREST_TOOLS_CACHE, _nearest_tools
    _NEAREST_TOOLS_CACHE.clear()
    calls = []

    def search(query, limit):
        calls.append(query)
        return [{'where': 'layer', 'name': 'email_make', 'summary': 'mail address',
                 'weight': 3.0, 'confidence': 50.0}]

    first = _nearest_tools('make an email address', search)
    second = _nearest_tools('make an email address', search)
    assert first == second and calls == ['make an email address']
    _nearest_tools('make an email address', lambda query, limit: calls.append('other') or [])
    assert calls[-1] == 'other'  # a different search is a different lookup


def test_two_phrases_of_one_tool_are_one_improve_row_with_both_searches():
    """Two weak phrasings of one tool join into one row with both searches and a reason."""
    events, inventory = _improve_tool_events()
    events.append(_run(NOW - 2 * DAY + 60, 'web_.web_shot', 0, session='s2'))
    report = _report(events, inventory, search=lambda query, limit: [])
    improves = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)
    assert len(improves) == 1
    row = improves[0]
    assert row['id'] == _decision_id(TOOL_USAGE_DECISION_IMPROVE, 'web_.web_shot')
    assert len(row['members']) == 2 and row['id'] not in row['members']
    assert row['occurrences'] == 2 and row['sessions'] == 2
    queries = row['evidence']['search_journal'][0]['search_queries']
    assert sorted(q['query'] for q in queries) == ['capture page pixels', 'screenshot page element']
    assert row['reason'] == 'misdescription'


def test_ranking_reason_and_instead_when_another_tool_ran_twice():
    """Another tool run twice after the searches makes the row a ranking one with instead."""
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page screenshot',
                  'same_project': True},
                 {'module': 'pdf_.pdf_rotate', 'summary': 'capture the pixels of a pdf page',
                  'same_project': True}]
    events = [
        _find(NOW - 3 * DAY, 'capture page pixels', hits=['web_.web_shot', 'pdf_.pdf_rotate'],
              best=0.42, session='s1'),
        _find(NOW - 2 * DAY, 'capture page pixels', hits=['web_.web_shot', 'pdf_.pdf_rotate'],
              best=0.40, session='s2'),
        _run(NOW - 3 * DAY + 60, 'pdf_.pdf_rotate', 0, session='s1'),
        _run(NOW - 2 * DAY + 60, 'pdf_.pdf_rotate', 0, session='s2'),
    ]
    report = _report(events, inventory, search=lambda query, limit: [])
    row = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)[0]
    assert row['reason'] == 'ranking' and row['instead'] == 'pdf_.pdf_rotate'


def test_a_tool_of_another_topic_run_after_the_searches_is_not_ranking():
    """A session opens its database after every search: that says nothing about the page tools."""
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page screenshot',
                  'same_project': True},
                 {'module': 'mysql_.mysql_remote', 'summary': 'run a query on a remote database',
                  'same_project': True}]
    hits = ['web_.web_shot', 'mysql_.mysql_remote']
    events = [_find(NOW - 3 * DAY, 'capture page pixels', hits=hits, best=0.42, session='s1'),
              _find(NOW - 2 * DAY, 'capture page pixels', hits=hits, best=0.40, session='s2'),
              _run(NOW - 3 * DAY + 60, 'mysql_.mysql_remote', 0, session='s1'),
              _run(NOW - 2 * DAY + 60, 'mysql_.mysql_remote', 0, session='s2')]
    row = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                   TOOL_USAGE_DECISION_IMPROVE)[0]
    assert row['reason'] == 'misdescription' and 'instead' not in row


def test_one_common_word_with_the_other_tool_is_not_ranking():
    """Both tools speak of production: the one run later fits the search worse."""
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture a production page',
                  'same_project': True},
                 {'module': 'mysql_.mysql_remote', 'summary': 'a query to the production database',
                  'same_project': True}]
    hits = ['web_.web_shot', 'mysql_.mysql_remote']
    events = [_find(NOW - 3 * DAY, 'capture production page pixels', hits=hits, best=0.42, session='s1'),
              _find(NOW - 2 * DAY, 'capture production page pixels', hits=hits, best=0.40, session='s2'),
              _run(NOW - 3 * DAY + 60, 'mysql_.mysql_remote', 0, session='s1'),
              _run(NOW - 2 * DAY + 60, 'mysql_.mysql_remote', 0, session='s2')]
    row = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                   TOOL_USAGE_DECISION_IMPROVE)[0]
    assert row['reason'] == 'misdescription' and 'instead' not in row


def test_one_search_is_not_ranking():
    """One search where another tool ran is not enough for ranking, whatever form the run name has."""
    events, inventory = _improve_tool_events()
    events = events[:1] + [_run(NOW - 3 * DAY + 60, 'web_shot', 0, session='s1')]
    row = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                   TOOL_USAGE_DECISION_IMPROVE)[0]
    assert row['reason'] == 'misdescription' and 'instead' not in row

    # One search where another tool ran (twice after it) is still not "more often than T":
    inventory.append({'module': 'pdf_.pdf_rotate', 'summary': 'rotate a pdf page',
                      'same_project': True})
    one = _find(NOW - 2 * DAY, 'capture page pixels', hits=['web_.web_shot', 'pdf_.pdf_rotate'],
                best=0.42, session='s2')
    events = [one, _run(NOW - 2 * DAY + 60, 'pdf_.pdf_rotate', 0, session='s2'),
              _run(NOW - 2 * DAY + 120, 'pdf_.pdf_rotate', 0, session='s2')]
    row = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                   TOOL_USAGE_DECISION_IMPROVE)[0]
    assert row['reason'] == 'misdescription' and 'instead' not in row


def test_accept_joined_row_settles_every_member_and_old_member_id_works(tmp_path):
    """Accepting an old member id settles the row id and every member; member id resolves it."""
    events, inventory = _improve_tool_events()
    report = _report(events, inventory, search=lambda query, limit: [])
    row = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)[0]
    state_file = str(tmp_path / 'decisions.json')
    result = tool_usage_decisions_decide(row['members'][0], 'accept', path=state_file,
                                         report=report)
    assert result['ok']
    state = tool_usage_decisions_state_load(state_file)
    assert all(state[one]['action'] == 'accept' for one in row['members'])
    assert state[row['id']]['action'] == 'accept'
    ready = _report(events, inventory, search=lambda query, limit: [], state=state)
    assert _by_kind(ready, TOOL_USAGE_DECISION_IMPROVE) == []
    assert [d['id'] for d in ready['ready_to_close']] == [row['id']]


def test_settled_member_does_not_come_back_inside_the_joined_row():
    """A settled member leaves the joined row; only the remaining member stays active."""
    events, inventory = _improve_tool_events()
    report = _report(events, inventory, search=lambda query, limit: [])
    row = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)[0]
    first, second = row['members']
    state = {first: {'action': 'reject', 'ts': int(NOW - DAY), 'note': '', 'weight': 1.0,
                     'name': '', 'done': False}}
    again = _report(events, inventory, search=lambda query, limit: [], state=state)
    active = _by_kind(again, TOOL_USAGE_DECISION_IMPROVE)
    assert len(active) == 1 and active[0]['members'] == [second]
    queries = active[0]['evidence']['search_journal'][0]['search_queries']
    assert len(queries) == 1 and len(active[0]['marks']) == 1


def test_search_looks_offer_percent_names_and_outcome_from_find_row():
    """Search rows carry offered names and percentages plus the outcome of the first run."""
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page screenshot',
                  'same_project': True},
                 {'module': 'pdf_.pdf_rotate', 'summary': 'rotate a pdf page',
                  'same_project': True}]
    events = [_find(NOW - 3 * DAY, 'capture page pixels', hits=['web_.web_shot', 'pdf_.pdf_rotate'],
                    best=0.42, session='s1'),
              _find(NOW - 2 * DAY, 'screenshot page element', hits=['web_.web_shot'],
                    best=0.40, session='s2')]
    events[0]['offered'] = [['web_.web_shot', 71.5], ['pdf_.pdf_rotate', 12.0],
                            ['web_.web_shot', 9.0]]
    events[1]['offered'] = [['web_.web_shot', 68.0]]
    events.append(_run(NOW - 3 * DAY + 60, 'web_.web_shot', 0, session='s1'))
    report = _report(events, inventory, search=lambda query, limit: [])
    row = _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)[0]
    queries = row['evidence']['search_journal'][0]['search_queries']
    newest = queries[0]
    assert newest['offered'] == [{'tool': 'web_.web_shot', 'name': 'web_shot', 'percent': 68.0}]
    assert newest['outcome'] == []
    older = queries[1]
    assert [one['tool'] for one in older['offered']] == ['web_.web_shot', 'pdf_.pdf_rotate']
    assert older['offered'][0]['percent'] == 71.5
    assert older['outcome'][0]['tool'] == 'web_shot'
    assert older['outcome'][0]['kind'] == 'used'


def test_a_search_that_found_nothing_shows_its_nearest_tools_with_percents():
    """Nothing was offered, so the nearest tools stand in the details, each with its own percent."""
    events = [_find(NOW - DAY, 'write css for a page table', hits=['docx_.docx_toc', 'web_.web_probe'],
                    best=0.2, session='s1')]
    events[0].update(verdict='none', offered=[], closest=[['docx_.docx_toc', 21.4], ['web_.web_probe', 9.0]])
    row = _by_kind(_report(events, [], search=lambda query, limit: []), TOOL_USAGE_DECISION_CREATE)[0]
    look = row['evidence']['search_journal'][0]['search_queries'][0]
    assert [(one['name'], one['percent']) for one in look['offered']] == [('docx_toc', 21.4), ('web_probe', 9.0)]
    del events[0]['offered'], events[0]['closest']
    events[0]['confidence'] = 21.4
    row = _by_kind(_report(events, [], search=lambda query, limit: []), TOOL_USAGE_DECISION_CREATE)[0]
    look = row['evidence']['search_journal'][0]['search_queries'][0]
    assert [one['percent'] for one in look['offered']] == [21.4, None]


def test_counts_and_terminal_report_carry_both_improve_reasons():
    """The report counts and prints both reasons, and the task names the right remedy."""
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the screenshot of a pdf page',
                  'same_project': True},
                 {'module': 'pdf_.pdf_rotate', 'summary': 'rotate a pdf page',
                  'same_project': True},
                 {'module': 'doc_.doc_outline', 'summary': 'document outline headings',
                  'same_project': True}]
    events = [
        # misdescription: the offered tool itself runs after the search
        _find(NOW - 3 * DAY, 'capture page pixels', hits=['web_.web_shot'], best=0.42, session='s1'),
        _run(NOW - 3 * DAY + 60, 'web_.web_shot', 0, session='s1'),
        # ranking: another tool runs more often than the offered one, twice
        _find(NOW - 3 * DAY, 'screenshot of pdf page', hits=['pdf_.pdf_rotate', 'web_.web_shot'],
              best=0.42, session='s2'),
        _find(NOW - 2 * DAY, 'screenshot of pdf page', hits=['pdf_.pdf_rotate', 'web_.web_shot'],
              best=0.42, session='s3'),
        _run(NOW - 3 * DAY + 60, 'web_.web_shot', 0, session='s2'),
        _run(NOW - 2 * DAY + 60, 'web_.web_shot', 0, session='s3'),
        # misdescription too: the offered tool has no run at all, and that changes nothing
        _find(NOW - 2 * DAY, 'document outline headings', hits=['doc_.doc_outline'], best=0.42,
              session='s4'),
    ]
    report = _report(events, inventory, search=lambda query, limit: [])
    assert report['counts']['improve_reasons'] == {'misdescription': 2, 'ranking': 1}
    rows = {d['improve_tool']: d for d in _by_kind(report, TOOL_USAGE_DECISION_IMPROVE)}
    assert rows['web_.web_shot']['reason'] == 'misdescription'
    assert rows['pdf_.pdf_rotate']['reason'] == 'ranking'
    assert rows['doc_.doc_outline']['reason'] == 'misdescription'
    text = tool_usage_decisions_format(report)
    assert 'reason: ranking, instead web_.web_shot' in text
    assert 'unused' not in text
    task = tool_usage_decisions_task(rows['pdf_.pdf_rotate'])
    assert 'instead tool' in task.lower() and 'cct find --probe' in task


def test_a_joined_row_answered_through_its_members_stays_answered():
    """An answer to another row does not bring back a joined row whose answers stand under its members."""
    row = {'id': 'joined', 'kind': 'improve_description', 'key': 'a_.a_b', 'title': 'one', 'weight': 1.0,
           'members': ['m1', 'm2'], 'status': 'done', 'settled_t': 200.0}
    half = {**row, 'id': 'half', 'members': ['m1', 'm3'], 'status': 'new', 'settled_t': 0}
    from clacoto.tool_.tool_usage_decisions import tool_usage_decisions_reconcile
    report = {'counts': {}, 'decisions': [half], 'settled': [row]}
    state = {one: {'action': 'done', 'note': '', 'ts': ts} for one, ts in (('m1', 100), ('m2', 200))}
    out = tool_usage_decisions_reconcile(report, state=state, now=300.0)
    assert [one['id'] for one in out['settled']] == ['joined']
    assert [one['id'] for one in out['decisions']] == ['half']


def test_processed_days_default_seven_and_clamp_to_bounds(monkeypatch):
    """Both processed settings default to 7 and clamp into 1..90."""
    assert tool_usage_decisions_candidate_processed_days() == 7
    assert tool_usage_decisions_proposal_processed_days() == 7
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        {'badges.candidate_processed_days': 3,
                         'badges.proposal_processed_days': 200}.get)
    assert tool_usage_decisions_candidate_processed_days() == 3
    assert tool_usage_decisions_proposal_processed_days() == 90
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        {'badges.candidate_processed_days': 0,
                         'badges.proposal_processed_days': 'nope'}.get)
    assert tool_usage_decisions_candidate_processed_days() == 1
    assert tool_usage_decisions_proposal_processed_days() == 7


def test_badge_days_carry_two_different_processed_numbers(monkeypatch):
    """`meta.badge_days` reads each processed setting on its own."""
    from clacoto.tool_ import tool_stats_changes as changes
    monkeypatch.setattr('clacoto_tools.config_.config_setting.config_setting_get',
                        {'badges.candidate_processed_days': 3,
                         'badges.proposal_processed_days': 11}.get)
    days = changes.tool_stats_changes_badge_days()
    assert days['candidate_processed'] == 3 and days['proposal_processed'] == 11


def test_done_and_reject_need_a_note_later_does_not(tmp_path):
    """`done` and `reject` without `--note` are refused; `later` needs none."""
    state_file = str(tmp_path / 'decisions.json')
    fix = _by_kind(_report(_crash_pair()), TOOL_USAGE_DECISION_FIX)[0]
    report = _report(_crash_pair())
    assert not tool_usage_decisions_decide(fix['id'], 'done', path=state_file,
                                           report=report)['ok']
    assert not tool_usage_decisions_decide(fix['id'], 'reject', path=state_file,
                                           report=report)['ok']
    assert tool_usage_decisions_decide(fix['id'], 'later', path=state_file,
                                       report=report)['ok']
    assert tool_usage_decisions_decide(fix['id'], 'done', note='commit abc123',
                                       path=state_file, report=report)['ok']


def test_rejected_row_carries_answer_note_and_moment(tmp_path):
    """A rejected row stands in `rejected` with answer, note and settled moment."""
    state_file = str(tmp_path / 'decisions.json')
    fix = _by_kind(_report(_crash_pair()), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'reject', note='not worth it',
                                path=state_file, report=_report(_crash_pair()))
    after = _report(_crash_pair(), state=tool_usage_decisions_state_load(state_file))
    (row,) = [d for d in after['rejected'] if d['id'] == fix['id']]
    assert row['answer'] == 'rejected' and row['status'] == 'rejected'
    assert row['settle_note'] == 'not worth it' and row['settled_t'] == NOW


def test_machine_note_names_the_tool_that_appeared():
    """An accepted create that closed by itself leaves a machine note naming the tool."""
    decision = {'kind': 'create', 'settle_note': '', 'suggest': {'name': 'demo_.demo_fax'}}
    assert _machine_settle_note(decision, {'name': 'demo_.demo_fax'}) == \
        'The tool demo_fax appeared'
    improved = {'kind': 'improve_description', 'settle_note': '',
                'improve_tool': 'demo_.demo_hello'}
    assert _machine_settle_note(improved, {}) == \
        'The description of demo_hello was changed'
    assert _machine_settle_note({**improved, 'settle_note': 'owner words'}, {}) == 'owner words'


def test_accepted_create_closes_done_with_machine_note_when_tool_appears(tmp_path):
    """Once the suggested tool is in the inventory, the accept reads `done` with a machine note."""
    state_file = str(tmp_path / 'decisions.json')
    first = _report(_weak_pair())
    (create,) = _by_kind(first, TOOL_USAGE_DECISION_CREATE)
    assert tool_usage_decisions_decide(create['id'], 'accept', path=state_file,
                                       report=first)['ok']
    name = (create.get('suggest') or {}).get('name') or ''
    if not name:
        return
    module = name if '.' in name else f'demo_.{name}'
    after = _report(_weak_pair(), inventory=[{'module': module, 'summary': 'fax'}],
                    state=tool_usage_decisions_state_load(state_file))
    (row,) = [d for d in after['settled'] if d['id'] == create['id']]
    assert row['status'] == 'done' and row['answer'] == 'done'
    assert row['settle_note'] == f'The tool {module.split(".")[-1]} appeared'
    assert row['settled_t'] == NOW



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


def _crash_pair():
    return [_run(NOW - 2 * DAY, 'pdf_.pdf_rotate', 70, session='s1'),
            _run(NOW - DAY, 'pdf_.pdf_rotate', 70, session='s2')]


def _run(t, name, rc, project='alpha', session='s1'):
    return {'t': t, 'kind': 'run', 'project': project, 'session': session,
            'cwd': f'/tmp/{project}', 'name': name, 'rc': rc, 'sec': 0.1}


def _improve_tool_events():
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page screenshot',
                  'same_project': True}]
    events = [
        _find(NOW - 3 * DAY, 'capture page pixels', hits=['web_.web_shot'], best=0.42,
              session='s1'),
        _find(NOW - 2 * DAY, 'screenshot page element', hits=['web_.web_shot'], best=0.40,
              session='s2'),
    ]
    return events, inventory


def _weak_pair():
    return [_find(NOW - 3 * DAY, 'send a fax to email', session='s1'),
            _find(NOW - 2 * DAY, 'fax to email', session='s2')]


def _report(events, inventory=None, signals=None, state=None, **kw):
    kw.setdefault('now', NOW)
    kw.setdefault('days', 0)
    return tool_usage_decisions(events, inventory, signals, state, **kw)


def _offer(*rows):
    """A search that answers with these (module, summary, confidence) rows."""
    return lambda query, limit: [{'module': module, 'name': module.rsplit('.', 1)[-1], 'summary': summary,
                                  'weight': 1.0, 'confidence': confidence} for module, summary, confidence in rows]


def _by_kind(report, kind):
    return [d for d in report['decisions'] if d['kind'] == kind]


def _universal_checkout_on(tmp_path):
    """Turn maintainer mode on: a minimal valid universal-tools checkout (git dir + marker)."""
    checkout = tmp_path / 'universal'
    (checkout / '.git').mkdir(parents=True)
    (checkout / 'universal_tools.json').write_text('{"marker": true}', encoding='utf-8')
    assert config_setting_set({'loop.universal_checkout': str(checkout)})['ok']


def _installed_project(path):
    """A git checkout with the files init lays out — an installed project root."""
    from clacoto.project.project_registry import PROJECT_REGISTRY_REQUIRED_FILES
    path.mkdir(parents=True)
    subprocess.run(['git', 'init', '-q', str(path)], check=True)
    for rel in PROJECT_REGISTRY_REQUIRED_FILES:
        file = path / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text('', encoding='utf-8')
    return path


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
