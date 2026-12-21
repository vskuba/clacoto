"""Tests of the creation hook: project-only candidates, maturity, throttle, quiet hours, cap.

Search: creation hook tests, project tool candidate nudge tests, stop hook throttle tests.
"""
import time

from clacoto.clacoto.clacoto_retro import clacoto_retro_parse
from clacoto_tools.config_.config_setting import config_setting_get, config_setting_set
from clacoto.tool_ import tool_loop_creation as L
from clacoto.tool_ import tool_retro_signal as S








def test_disabled_or_active_or_synthetic_returns_silently(monkeypatch):
    """The hook respects loop.enabled, stop_hook_active and a synthetic card session."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.enabled': False})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    assert config_setting_set({'loop.enabled': True})['ok']
    assert L.tool_loop_creation_nudge(_event(stop_hook_active=True)) == {}
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: 'dsh-subagent')
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_quiet_hours_and_empty_candidates_return_silently(monkeypatch):
    """Quiet hours silence the ask; no candidates or none matured silence it too."""
    _wire(monkeypatch, [])
    assert config_setting_set({'loop.quiet_hours': '00:00-24:00'})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(suggest={'name': 'toy_tool', 'scope': 'universal'})])
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(occurrences=2, sessions=1, days=1)])
    assert L.tool_loop_creation_nudge(_event()) == {}
    _wire(monkeypatch, [_decision(weight=0.1)])
    assert config_setting_set({'loop.min_weight': 1.0})['ok']
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_project_candidate_blocks_once_with_question_task_and_skill(monkeypatch):
    """A matured PROJECT create blocks with the count, yes/later/never and the ready task."""
    _wire(monkeypatch, [_decision(), _decision(id='create-2')])
    answer = L.tool_loop_creation_nudge(_event())
    assert answer['decision'] == 'block'
    assert '2 project tool candidates ready' in answer['reason']
    assert 'create a project tool for toy_tool? yes / later / never' in answer['reason']
    assert 'tool-new skill' in answer['reason']
    assert 'TASK-TEXT' in answer['reason']


def test_creation_mode_setting_registration_declares_ask_and_auto():
    """The core entry point declares loop.create_mode with ask as the default."""
    registration = L.tool_loop_creation_settings_registration()
    assert registration['contract'] == 1
    row = registration['settings'][0]
    assert row['key'] == L.TOOL_LOOP_CREATE_MODE_SETTING == 'loop.create_mode'
    assert row['kind'] == 'enum'
    assert row['default'] == 'ask'
    assert row['choices'] == ['ask', 'auto']
    assert row['label'] == 'Create tools automatically, without asking'
    assert 'universal' in row['help'].lower()
    assert row['order'] < 70


def test_creation_mode_setting_round_trips_through_the_store():
    """The visible setting accepts auto and ask through the base's settings store."""
    assert config_setting_get('loop.create_mode') == 'ask'
    assert config_setting_set({'loop.create_mode': 'auto'})['ok']
    assert config_setting_get('loop.create_mode') == 'auto'
    assert config_setting_set({'loop.create_mode': 'ask'})['ok']
    assert config_setting_get('loop.create_mode') == 'ask'


def test_creation_mode_defaults_to_ask_and_reads_auto(monkeypatch):
    """The hook asks by default, accepts auto and falls back to ask on an unknown value."""
    _create_mode_setting(monkeypatch, 'ask')
    assert L._tool_loop_creation_mode() == 'ask'
    _create_mode_setting(monkeypatch, 'auto')
    assert L._tool_loop_creation_mode() == 'auto'
    _create_mode_setting(monkeypatch, 'unexpected')
    assert L._tool_loop_creation_mode() == 'ask'


def test_project_candidate_auto_creates_without_asking(monkeypatch):
    """In auto mode a matured PROJECT candidate becomes a direct create task, not a question."""
    _wire(monkeypatch, [_decision()])
    _create_mode_setting(monkeypatch, 'auto')
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a project tool for toy_tool directly, without asking' in reason
    assert 'Create the project tool directly' in reason
    assert 'do not ask the user first' in reason
    assert 'tool-new skill' in reason and 'probe' in reason and 'report after' in reason
    assert 'Universal (layer) tools are never created automatically' in reason
    assert 'yes / later / never' not in reason


def test_universal_candidate_always_asks_even_in_auto(monkeypatch):
    """Auto never creates a universal (layer) tool: its prompt still asks the user first."""
    _wire(monkeypatch, [_decision(suggest={'name': 'toy_universal', 'scope': 'universal'})])
    monkeypatch.setattr(L, 'tool_loop_universal_mode', lambda: {
        'enabled': True, 'valid': True, 'checkout': '/tmp/universal', 'warning': ''})
    _create_mode_setting(monkeypatch, 'auto')
    answer = L.tool_loop_creation_nudge(_event())
    reason = answer['reason']
    assert answer['decision'] == 'block'
    assert 'create a universal tool toy_universal in /tmp/universal? yes / later / never' in reason
    assert 'Universal (layer) tools are never created automatically' in reason
    assert 'ask the user first, even when loop.create_mode is auto' in reason
    assert 'Create the project tool directly' not in reason


def test_ask_throttle_and_daily_cap(monkeypatch):
    """The hook asks once per session interval and stops after loop.daily_max in a day."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.ask_every': 60, 'loop.daily_max': 2})['ok']
    now = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                       time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    monkeypatch.setattr(L.time, 'time', lambda: now)
    first = L.tool_loop_creation_nudge(_event())
    assert first['decision'] == 'block'
    assert L.tool_loop_creation_nudge(_event()) == {}
    monkeypatch.setattr(L.time, 'time', lambda: now + 61 * 60)
    second = L.tool_loop_creation_nudge(_event())
    assert second['decision'] == 'block'
    monkeypatch.setattr(L.time, 'time', lambda: now + 122 * 60)
    assert L.tool_loop_creation_nudge(_event()) == {}


def test_ask_state_keeps_history_and_limits_per_session(monkeypatch):
    """The stored state names the asked decision ids and a second session has its own row."""
    _wire(monkeypatch, [_decision()])
    assert config_setting_set({'loop.ask_every': 60, 'loop.daily_max': 2})['ok']
    now = time.mktime((time.localtime().tm_year, time.localtime().tm_mon,
                       time.localtime().tm_mday, 10, 0, 0, 0, 0, -1))
    monkeypatch.setattr(L.time, 'time', lambda: now)
    assert L.tool_loop_creation_nudge(_event(session_id='s1'))['decision'] == 'block'
    state = L._tool_loop_ask_state_load()
    assert 's1' in state and state['s1']['decisions'] == ['create-1']
    assert L.tool_loop_creation_nudge(_event(session_id='s1')) == {}




def test_retro_signals_mature_into_a_project_candidate(monkeypatch, tmp_path):
    """Three matching retro signals across two sessions mature and reach the Stop verdict."""
    root = tmp_path / 'proj'
    (root / '.clacoto').mkdir(parents=True)
    retro = clacoto_retro_parse('```retro\n'
                                '{"searched_not_found": [{"query": "export invoice pdf", '
                                '"what_i_did_instead": "wrote a script"}]}\n```')
    now = time.time()
    for index, session in enumerate(('s1', 's1', 's2')):
        signal = {**retro, 'suggestions': [f'idea {index}']}
        assert S.tool_retro_signal_add(signal, session=session, project='proj',
                                       ts=now - index * 86400) is True
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda cwd: str(root))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda path: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda path: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', S.tool_retro_signal_rows)
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions._memory_decisions',
                        lambda *a, **k: [])
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions._nearest_tools',
                        lambda *a, **k: [])
    assert config_setting_set({'loop.quiet_hours': ''})['ok']
    answer = L.tool_loop_creation_nudge(_event(cwd=str(root), session_id='s1'))
    assert answer['decision'] == 'block'
    assert 'export_invoice_pdf' in answer['reason']

def _decision(**overrides):
    row = {'id': 'create-1', 'kind': 'create', 'key': 'toy', 'title': 'toy',
           'weight': 9.0, 'occurrences': 3, 'sessions': 2, 'days': 2,
           'suggest': {'name': 'toy_tool', 'scope': 'project'}}
    row.update(overrides)
    return row


def _event(**overrides):
    row = {'session_id': 's1', 'cwd': '/tmp/proj', 'stop_hook_active': False}
    row.update(overrides)
    return row


def _wire(monkeypatch, report):
    """Stub the event/inventory/signal/state and report calls the hook reads."""
    monkeypatch.setattr(L, 'tool_find_roots_git_toplevel', lambda cwd: str(cwd))
    monkeypatch.setattr(L, 'tool_usage_bash_owner', lambda root: 'proj')
    monkeypatch.setattr(L, 'tool_usage_journal_load', lambda *a, **k: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_inventory', lambda root: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr(L, 'tool_usage_decisions_state_load', lambda: {})
    monkeypatch.setattr(L, 'tool_usage_decisions', lambda *a, **k: {'decisions': report})
    monkeypatch.setattr(L, 'tool_usage_decisions_task', lambda decision: 'TASK-TEXT')
    monkeypatch.setattr(L, 'tool_usage_synthetic_origin', lambda *a, **k: '')
    monkeypatch.setattr(L, '_synthetic_origin_env', lambda: '')


def _create_mode_setting(monkeypatch, value):
    """Point the hook's mode reader at one value for this test."""
    real = L.config_setting_get
    monkeypatch.setattr(L, 'config_setting_get',
                        lambda key, default=None, env=None: value
                        if key == L.TOOL_LOOP_CREATE_MODE_SETTING else real(key, default, env))
