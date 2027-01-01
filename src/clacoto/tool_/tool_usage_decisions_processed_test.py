"""Answered candidates and proposals: the processed-days settings, the answer in the report.

An answered row carries `answer` (`done` or `rejected`), `settle_note` and `settled_t`;
a machine answer leaves its own note; `done` and `reject` need a `--note`, `later` does not.
Generic phrases and a fixed clock keep the recency deterministic.
"""
from clacoto.tool_.tool_usage_decisions import (
    TOOL_USAGE_DECISION_CREATE, TOOL_USAGE_DECISION_FIX, _machine_settle_note,
    tool_usage_decisions, tool_usage_decisions_candidate_processed_days,
    tool_usage_decisions_decide, tool_usage_decisions_proposal_processed_days,
    tool_usage_decisions_state_load)

NOW = 1_900_000_000
DAY = 86400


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


def _find(t, query, session='s1'):
    return {'t': t, 'kind': 'find', 'project': 'alpha', 'session': session,
            'cwd': '/tmp/alpha', 'query': query, 'hits': [], 'n': 0, 'best': 0.0, 'weak': True}


def _run(t, name, rc, session='s1'):
    return {'t': t, 'kind': 'run', 'project': 'alpha', 'session': session,
            'cwd': '/tmp/alpha', 'name': name, 'rc': rc, 'sec': 0.1}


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
