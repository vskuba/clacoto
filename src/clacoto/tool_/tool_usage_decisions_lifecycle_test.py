"""Tests for the settle-time lifecycle of tool decisions on synthetic journals.

An accepted/done decision leaves the active list and re-opens only on evidence that arrived
AFTER its settle time; a quiet accepted improve/fix is "ready to close"; `done` is the terminal
settlement; a legacy state file is migrated with a backup, ids and actions kept. Generic phrases
and a fixed clock keep the recency deterministic; every state file lives in `tmp_path`.
"""
import json

from clacoto.tool_.tool_usage_decisions import (
    TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX, TOOL_USAGE_DECISION_IMPROVE,
    TOOL_USAGE_DECISIONS_STATE_SCHEMA, TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY,
    tool_usage_decisions, tool_usage_decisions_decide, tool_usage_decisions_format,
    tool_usage_decisions_state_load, tool_usage_decisions_migrate_state,
    tool_usage_decisions_state_save, tool_usage_decisions_top)

NOW = 1_900_000_000
DAY = 86400


def test_accepted_fix_leaves_active_and_is_ready_to_close(tmp_path):
    """An accepted fix leaves the active list and sits ready-to-close while no new crash appears."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    report = _report(events)
    fix = _by_kind(report, TOOL_USAGE_DECISION_FIX)[0]
    assert tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=report)['ok']
    state = tool_usage_decisions_state_load(state_file)
    after = _report(events, state=state)
    assert all(d['id'] != fix['id'] for d in after['decisions'])          # left the active list
    ready = after['ready_to_close']
    assert [d['id'] for d in ready] == [fix['id']]
    assert ready[0]['status'] == 'ready_to_close' and ready[0]['settled_t'] == NOW
    assert after['counts']['ready_to_close'] == 1 and after['counts']['active'] == 0


def test_accepted_fix_reopens_only_on_post_settle_crash(tmp_path):
    """An accepted fix reopens only when a new crash lands after the settlement, not before."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    state = tool_usage_decisions_state_load(state_file)
    fresh = events + [_run(NOW + DAY, 'pdf_.pdf_rotate', 70, session='s3')]
    reopened = _report(fresh, state=state, now=NOW + 2 * DAY)
    row = next(d for d in reopened['decisions'] if d['id'] == fix['id'])
    assert row['status'] == 'new' and row['reopened'] is True
    assert row['occurrences'] == 1 and row['sessions'] == 1               # only the post-settle crash
    assert row['first_t'] == NOW + DAY
    assert reopened['ready_to_close'] == []


def test_old_crashes_before_settle_do_not_reopen(tmp_path):
    """Crashes older than the settlement do not reopen an accepted fix."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair() + [_run(NOW - 3 * DAY, 'pdf_.pdf_rotate', 70, session='s0')]
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    state = tool_usage_decisions_state_load(state_file)
    after = _report(events, state=state)
    assert all(d['id'] != fix['id'] for d in after['decisions'])
    assert [d['id'] for d in after['ready_to_close']] == [fix['id']]


def test_done_is_terminal_until_post_settle_evidence(tmp_path):
    """A done decision stays terminal until fresh post-settle evidence reopens it."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    state = tool_usage_decisions_state_load(state_file)
    quiet = _report(events, state=state)
    result = tool_usage_decisions_decide(fix['id'], 'done', note='commit abc123',
                                         path=state_file, report=quiet)
    assert result['ok']
    state = tool_usage_decisions_state_load(state_file)
    assert state[fix['id']]['action'] == 'done' and state[fix['id']]['done'] is True
    assert state[fix['id']]['note'] == 'commit abc123'
    closed = _report(events, state=state)
    assert all(d['id'] != fix['id'] for d in closed['decisions'])
    assert closed['ready_to_close'] == []                                 # done is not "ready to close"
    row = next(d for d in closed['settled'] if d['id'] == fix['id'])
    assert row['status'] == 'done' and row['settle_note'] == 'commit abc123'
    assert closed['counts']['done'] == 1
    # A crash AFTER the done settlement re-opens it — a regression is new evidence.
    fresh = events + [_run(NOW + DAY, 'pdf_.pdf_rotate', 70, session='s3')]
    reopened = _report(fresh, state=state, now=NOW + 2 * DAY)
    assert any(d['id'] == fix['id'] and d['reopened'] for d in reopened['decisions'])


def test_done_works_from_state_when_the_window_aged_out(tmp_path):
    """done settles from the stored state even when the crashes have left the report window."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    empty = _report([])                                                   # the crashes left the window
    assert empty['decisions'] == [] and empty['ready_to_close'] == []
    result = tool_usage_decisions_decide(fix['id'], 'done', note='commit later',
                                         path=state_file, report=empty)
    assert result['ok']
    state = tool_usage_decisions_state_load(state_file)
    assert state[fix['id']]['action'] == 'done' and state[fix['id']]['note'] == 'commit later'


def test_accepted_improve_ready_to_close_then_reopens_on_new_weak_search(tmp_path):
    """An accepted improve is ready-to-close, then a new weak search of the same intent reopens it."""
    state_file = str(tmp_path / 'decisions.json')
    inventory = [{'module': 'web_.web_shot', 'summary': 'capture the page',
                  'same_project': True}]
    events = [_find(NOW - DAY, 'screenshot the page', hits=['web_.web_shot'], best=0.42)]
    improve = _by_kind(_report(events, inventory, search=lambda query, limit: []),
                       TOOL_USAGE_DECISION_IMPROVE)[0]
    tool_usage_decisions_decide(improve['id'], 'accept', path=state_file,
                                report=_report(events, inventory, search=lambda query, limit: []))
    state = tool_usage_decisions_state_load(state_file)
    quiet = _report(events, inventory, search=lambda query, limit: [], state=state)
    assert [d['id'] for d in quiet['ready_to_close']] == [improve['id']]
    # A new weak search of the same intent after the description change re-opens it.
    fresh = events + [_find(NOW + DAY, 'page screenshot', hits=['web_.web_shot'],
                            best=0.42, session='s3')]
    reopened = _report(fresh, inventory, search=lambda query, limit: [],
                       state=state, now=NOW + 2 * DAY)
    row = next(d for d in reopened['decisions'] if d['id'] == improve['id'])
    assert row['occurrences'] == 1 and row['reopened'] is True


def test_accepted_create_reopens_on_post_settle_weak_search(tmp_path):
    """An accepted create reopens when a weak search arrives after the settlement."""
    state_file = str(tmp_path / 'decisions.json')
    create = _by_kind(_report(_weak_pair(), light=False), TOOL_USAGE_DECISION_CREATE)[0]
    tool_usage_decisions_decide(create['id'], 'accept', path=state_file,
                                report=_report(_weak_pair(), light=False))
    state = tool_usage_decisions_state_load(state_file)
    quiet = _report(_weak_pair(), state=state)
    assert all(d['id'] != create['id'] for d in quiet['decisions'])
    assert any(d['id'] == create['id'] and d['status'] == 'accepted' for d in quiet['settled'])
    fresh = _weak_pair() + [_find(NOW + DAY, 'fax to email', session='s3')]
    reopened = _report(fresh, state=state, now=NOW + 2 * DAY)
    row = next(d for d in reopened['decisions'] if d['id'] == create['id'])
    assert row['occurrences'] == 1 and row['reopened'] is True


def test_shown_not_run_improve_closes_on_a_post_settle_run(tmp_path):
    """A shown-not-run improve closes once the tool is actually run after the settlement."""
    state_file = str(tmp_path / 'decisions.json')
    inventory = [{'module': 'demo_.demo_hello', 'summary': 'hello'}]
    shown = _find(NOW - DAY, 'hello', hits=['demo_.demo_hello'], best=1.0)
    shown['weak'] = False
    events = [shown,
              _find(NOW - 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s2'),
              _find(NOW - 3 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s3'),
              _run(NOW - 2 * DAY, 'demo_.demo_other', 0),
              _run(NOW - 3 * DAY, 'demo_.demo_other', 0)]                 # a mature window
    improve = _by_kind(_report(events, inventory), TOOL_USAGE_DECISION_IMPROVE)[0]
    assert improve['key'] == 'demo_.demo_hello'
    tool_usage_decisions_decide(improve['id'], 'accept', path=state_file,
                                report=_report(events, inventory))
    state = tool_usage_decisions_state_load(state_file)
    assert [d['id'] for d in _report(events, inventory, state=state)['ready_to_close']] == [improve['id']]
    # A post-settle run resolves the absence claim entirely: the row disappears (not active,
    # not ready) — the settlement stays in the state file and `done` still closes it by id.
    ran = events + [_run(NOW + DAY, 'demo_.demo_hello', 0)]
    resolved = _report(ran, inventory, state=state, now=NOW + 2 * DAY)
    assert all(d['id'] != improve['id'] for d in resolved['decisions'] + resolved['ready_to_close'])
    assert tool_usage_decisions_decide(improve['id'], 'done', path=state_file, report=resolved)['ok']
    # Fresh shows with no run since the settle re-open it once they reach the threshold; one or
    # two shows are still a note (the absence claim is rebuilt from post-settle evidence only).
    shown_again = events + [_find(NOW + 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0)]
    reopened = _report(shown_again, inventory, state=state, now=NOW + 3 * DAY)
    assert [d['id'] for d in reopened['ready_to_close']] == [improve['id']]
    shown_thrice = events + [
        _find(NOW + 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s4'),
        _find(NOW + 2 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s5'),
        _find(NOW + 3 * DAY, 'hello', hits=['demo_.demo_hello'], best=1.0, session='s6')]
    reopened = _report(shown_thrice, inventory, state=state, now=NOW + 4 * DAY)
    row = next(d for d in reopened['decisions'] if d['id'] == improve['id'])
    assert row['reopened'] is True and row['occurrences'] == 3


def test_settled_id_is_stable_across_settle_and_reopen(tmp_path):
    """The decision id stays the same across settle, reopen and done."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    state = tool_usage_decisions_state_load(state_file)
    fresh = events + [_run(NOW + DAY, 'pdf_.pdf_rotate', 70)]
    reopened = _report(fresh, state=state, now=NOW + 2 * DAY)
    assert reopened['decisions'][0]['id'] == fix['id']
    tool_usage_decisions_decide(fix['id'], 'done', path=state_file, report=reopened)
    closed = _report(fresh, state=tool_usage_decisions_state_load(state_file), now=NOW + 2 * DAY)
    assert any(d['id'] == fix['id'] and d['status'] == 'done' for d in closed['settled'])


def test_ready_to_close_format_and_top_suggest_done(tmp_path):
    """The format and top reports show ready-to-close rows and suggest done."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    tool_usage_decisions_decide(fix['id'], 'accept', path=state_file, report=_report(events))
    quiet = _report(events, state=tool_usage_decisions_state_load(state_file))
    full = tool_usage_decisions_format(quiet)
    assert 'Ready to close' in full and fix['id'] in full and '--decide' in full and 'done' in full
    assert '1 ready to close' in full
    top = tool_usage_decisions_top(quiet)
    assert 'ready to close' in top and fix['id'] not in top.split('ready to close')[0]


def test_decide_done_rejects_unknown_id(tmp_path):
    """An action on an unknown decision id is refused with an error."""
    result = tool_usage_decisions_decide('ffffffffffff', 'done', path=str(tmp_path / 's.json'),
                                         report=_report([]))
    assert not result['ok']
    bad = tool_usage_decisions_decide('ffffffffffff', 'maybe', report=_report([]))
    assert not bad['ok'] and 'done' in bad['error']


def test_legacy_state_migrates_with_backup_and_keeps_ids(tmp_path):
    """A legacy state file migrates on write, keeps its ids, and backs up the original once."""
    state_file = tmp_path / 'decisions.json'
    legacy = {'abc123abc123': {'action': 'accept', 'note': 'user accepted 2026-12-15',
                               'ts': NOW - DAY, 'weight': 75.15, 'name': '', 'done': False},
              'def456def456': {'action': 'reject', 'ts': NOW - DAY},
              'aaa111aaa111': {'action': 'later', 'note': 'wait', 'ts': NOW - DAY, 'weight': 3.0}}
    original = json.dumps(legacy, ensure_ascii=False, indent=1)
    state_file.write_text(original, encoding='utf-8')
    # A read never rewrites: the legacy file is returned as it is, no backup appears.
    loaded = tool_usage_decisions_state_load(str(state_file))
    assert loaded == legacy and not state_file.with_name('decisions.json.bak').exists()
    assert state_file.read_text(encoding='utf-8') == original
    # The next write migrates: backup first, ids and actions kept, accept stays accept.
    assert tool_usage_decisions_state_save(loaded, str(state_file))
    backup = state_file.with_name('decisions.json.bak')
    assert backup.read_text(encoding='utf-8') == original
    migrated = json.loads(state_file.read_text(encoding='utf-8'))
    assert migrated[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA
    assert set(migrated) - {TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY} == set(legacy)
    assert migrated['abc123abc123']['action'] == 'accept'
    assert migrated['abc123abc123']['note'] == 'user accepted 2026-12-15'
    assert migrated['abc123abc123']['ts'] == NOW - DAY
    assert migrated['def456def456']['action'] == 'reject'
    assert migrated['aaa111aaa111']['action'] == 'later'
    # A second write does not touch the backup: it keeps the pre-migration original.
    tool_usage_decisions_state_save(migrated, str(state_file))
    assert backup.read_text(encoding='utf-8') == original


def test_migration_normalizes_partial_entries_and_marks_done():
    """Migration fills the full field set, marks done entries, and keeps malformed entries untouched."""
    state = {'x1': {'action': 'done', 'ts': '17'}, 'x2': {'action': 'accept'},
             'x3': 'malformed-kept'}
    migrated = tool_usage_decisions_migrate_state(state)
    assert migrated['x1'] == {'action': 'done', 'note': '', 'ts': 17, 'weight': 0.0,
                              'name': '', 'done': True}
    assert migrated['x2']['done'] is False and migrated['x2']['ts'] == 0
    assert migrated['x3'] == 'malformed-kept'                     # nothing lost, even unparsable
    assert migrated[TOOL_USAGE_DECISIONS_STATE_SCHEMA_KEY] == TOOL_USAGE_DECISIONS_STATE_SCHEMA


def test_legacy_accept_settles_by_ts_without_migration_on_read(tmp_path):
    """A legacy accept entry works with the new lifecycle directly: ts is the settle time."""
    state_file = str(tmp_path / 'decisions.json')
    events = _crash_pair()
    fix = _by_kind(_report(events), TOOL_USAGE_DECISION_FIX)[0]
    legacy = {fix['id']: {'action': 'accept', 'note': 'old', 'ts': NOW, 'weight': 9.0,
                          'name': '', 'done': False}}
    (tmp_path / 'decisions.json').write_text(json.dumps(legacy), encoding='utf-8')
    after = _report(events, state=tool_usage_decisions_state_load(state_file))
    assert [d['id'] for d in after['ready_to_close']] == [fix['id']]
    fresh = events + [_run(NOW + DAY, 'pdf_.pdf_rotate', 70)]
    assert any(d['id'] == fix['id'] for d in _report(fresh, state=legacy, now=NOW + DAY)['decisions'])


def _find(t, query, project='alpha', session='s1', hits=(), best=0.0):
    return {'t': t, 'kind': 'find', 'project': project, 'session': session,
            'cwd': f'/tmp/{project}', 'query': query, 'hits': list(hits), 'n': len(hits),
            'best': best, 'weak': True}


def _run(t, name, rc, project='alpha', session='s1'):
    return {'t': t, 'kind': 'run', 'project': project, 'session': session,
            'cwd': f'/tmp/{project}', 'name': name, 'rc': rc, 'sec': 0.1}


def _crash_pair():
    return [_run(NOW - 2 * DAY, 'pdf_.pdf_rotate', 70, session='s1'),
            _run(NOW - DAY, 'pdf_.pdf_rotate', 70, session='s2')]


def _weak_pair():
    return [_find(NOW - 3 * DAY, 'send a fax to email', session='s1'),
            _find(NOW - 2 * DAY, 'fax to email', session='s2')]


def _report(events, inventory=None, signals=None, state=None, **kw):
    kw.setdefault('now', NOW)
    kw.setdefault('days', 0)
    return tool_usage_decisions(events, inventory, signals, state, **kw)


def _by_kind(report, kind):
    return [d for d in report['decisions'] if d['kind'] == kind]
