"""Tests of `claude_session_close`: closing a session from the table — in two clicks, with its own signal.

The state of the arming lives in a temporary file instead of `~/.cache/claude-session-close.json`; the
living sessions, `tmux` and `os.kill` are stubs. The module's own logic is checked: the window of the
second click, the own key of a hidden row, the closing of every hidden copy of a conversation and the reason for a refusal.
"""
import json
import signal
import time

import pytest

import clacoto.claude_.session.claude_session_close as close


@pytest.fixture(autouse=True)
def calls(tmp_path, monkeypatch):
    """The arming file lives in a temporary directory; the signals and `tmux` are collected into a list of calls."""
    armed = tmp_path / 'claude-session-close.json'
    monkeypatch.setattr(close, 'CLAUDE_SESSION_CLOSE_ARMED', str(armed))
    calls = {'kill': [], 'pane': [], 'armed': armed}
    monkeypatch.setattr(close.os, 'kill', lambda pid, sig: calls['kill'].append((pid, sig)))
    monkeypatch.setattr(close, 'tmux_pane_kill', lambda pane: calls['pane'].append(pane) or True)
    monkeypatch.setattr(close, 'claude_session_live_find', lambda session_id: {})
    monkeypatch.setattr(close, 'claude_session_live_list', lambda: [])
    return calls


def _find(monkeypatch, row):
    """A living session the search finds — a row of the `claude_session_live_list` table."""
    monkeypatch.setattr(close, 'claude_session_live_find', lambda session_id: dict(row or {}))


def _list(monkeypatch, rows):
    """The whole table — from it a click on a hidden row collects every hidden copy of the conversation."""
    monkeypatch.setattr(close, 'claude_session_live_list', lambda: [dict(row) for row in rows])


def _row(session_id='sess-a', pid=4242, pane='dev:0.1', **fields):
    row = {'sessionId': session_id, 'pid': pid, 'pane': pane, 'hidden': False, 'job': ''}
    row.update(fields)
    return row


def _write_armed(path, armed):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(armed), encoding='utf-8')


# ————— two clicks —————

def test_first_click_arms_and_second_closes_panel(monkeypatch, calls):
    """The first click only arms, the second one in the same window closes the tmux pane."""
    _find(monkeypatch, _row())
    assert close.claude_session_close_click('sess-a') == 'armed'
    assert calls['pane'] == [], 'so far only the arming'
    assert json.loads(calls['armed'].read_text(encoding='utf-8'))['sess-a']
    assert close.claude_session_close_click('sess-a') == 'closed'
    assert calls['pane'] == ['dev:0.1']


def test_second_click_after_window_arms_again_instead_of_closing(monkeypatch, calls):
    """A second click later than the window is a new first one: the cross goes out on its own, it is too early to close."""
    _find(monkeypatch, _row())
    assert close.claude_session_close_click('sess-a') == 'armed'
    _write_armed(calls['armed'], {'sess-a': time.time() - close.CLAUDE_SESSION_CLOSE_WINDOW - 1})
    assert close.claude_session_close_click('sess-a') == 'armed'
    assert calls['pane'] == []


def test_second_click_disarms_before_closing(monkeypatch, calls):
    """The arming is cleared before closing: a refusal does not leave the cross red forever."""
    _find(monkeypatch, _row())
    close.claude_session_close_click('sess-a')
    monkeypatch.setattr(close, 'tmux_pane_kill', lambda pane: False)
    assert close.claude_session_close_click('sess-a').startswith('tmux did not close')
    assert close.claude_session_close_armed() == {}


def test_unknown_session_is_not_armed(monkeypatch, calls):
    """There is no such session among the living — a refusal, and the arming file is not touched."""
    _find(monkeypatch, None)
    assert close.claude_session_close_click('sess-gone') == 'there is no session sess-gone among the living'
    assert not calls['armed'].exists()


def test_corrupt_arm_file_counts_as_disarmed(monkeypatch, calls):
    """The arming file is broken — nothing counts as armed, instead of crashing on the first click."""
    _find(monkeypatch, _row())
    calls['armed'].write_text('{not json', encoding='utf-8')
    assert close.claude_session_close_click('sess-a') == 'armed'


def test_arm_leaves_no_temp_file_behind(monkeypatch, calls, tmp_path):
    """The arming write is atomic: after a click the directory holds only the file itself, with no `.tmp` tails."""
    _find(monkeypatch, _row())
    close.claude_session_close_click('sess-a')
    assert [path.name for path in tmp_path.iterdir()] == ['claude-session-close.json']


def test_armed_reports_only_entries_within_window(calls):
    """The list of armed ones is fresh: the ones that went out drop out on their own, without a written cleanup."""
    window = close.CLAUDE_SESSION_CLOSE_WINDOW
    _write_armed(calls['armed'], {'live': time.time() - window + 1, 'dead': time.time() - window - 1})
    assert list(close.claude_session_close_armed()) == ['live']


# ————— a session without a pane —————

def test_session_without_pane_stops_by_signal(monkeypatch, calls):
    """A session in an IDE tab: there is no pane — the `claude` process gets a SIGTERM, the tab stays."""
    _find(monkeypatch, _row(pane=''))
    assert close.claude_session_close_click('sess-a') == 'armed'
    assert close.claude_session_close_click('sess-a') == 'closed'
    assert calls['kill'] == [(4242, signal.SIGTERM)]
    assert calls['pane'] == []


def test_session_that_refused_signal_reports_reason(monkeypatch, calls):
    """The process already died — not "closed" but a reason: otherwise the cross promised what it did not do."""
    def dead(pid, sig):
        raise ProcessLookupError(3, 'No such process')

    _find(monkeypatch, _row(pane=''))
    close.claude_session_close_click('sess-a')
    monkeypatch.setattr(close.os, 'kill', dead)
    assert close.claude_session_close_click('sess-a') == 'the process 4242 was not stopped: [Errno 3] No such process'


# ————— a hidden row —————

def test_hidden_click_closes_every_hidden_copy(monkeypatch, calls):
    """The cross of a hidden row closes every hidden copy of the conversation, leaving the visible one alone."""
    _list(monkeypatch, [_row('dup-1', 11, pane='dev:0.1', hidden=True),
                        _row('dup-1', 12, pane='dev:0.2', hidden=True),
                        _row('dup-1', 13, pane='dev:0.3', hidden=False)])
    assert close.claude_session_close_click('dup-1', hidden=True) == 'armed'
    assert close.claude_session_close_click('dup-1', hidden=True) == 'closed'
    assert calls['pane'] == ['dev:0.1', 'dev:0.2']


def test_hidden_click_lists_panes_tmux_refused(monkeypatch, calls):
    """`tmux` did not close everything — the refusal lists the panes that stayed alive."""
    _list(monkeypatch, [_row('dup-1', 11, pane='dev:0.1', hidden=True),
                        _row('dup-1', 12, pane='dev:0.2', hidden=True)])
    monkeypatch.setattr(close, 'tmux_pane_kill', lambda pane: pane == 'dev:0.1')
    assert close.claude_session_close_click('dup-1', hidden=True) == 'armed'
    assert close.claude_session_close_click('dup-1', hidden=True) == 'tmux did not close the panes dev:0.2'


def test_hidden_click_finds_copies_of_bg_session(monkeypatch, calls):
    """The windows looking into a background one are its hidden copies: a click on the background id closes their panes."""
    _list(monkeypatch, [_row('win-1', 21, pane='dev:0.1', hidden=True, job='bg-1'),
                        _row('bg-1', 22, pane='', hidden=False, kind='bg')])
    assert close.claude_session_close_click('bg-1', hidden=True) == 'armed'
    assert close.claude_session_close_click('bg-1', hidden=True) == 'closed'
    assert calls['pane'] == ['dev:0.1'] and calls['kill'] == []


def test_hidden_arm_does_not_close_visible_twin(monkeypatch, calls):
    """The arming of a hidden row goes by its own key: a click on the visible row of the same conversation only arms."""
    _list(monkeypatch, [_row('dup-1', 11, pane='dev:0.1', hidden=True)])
    _find(monkeypatch, _row('dup-1', 12, pane='dev:0.9'))
    assert close.claude_session_close_click('dup-1', hidden=True) == 'armed'
    assert close.claude_session_close_click('dup-1') == 'armed', 'the visible twin did not close'
    assert close.claude_session_close_click('dup-1') == 'closed'
    assert calls['pane'] == ['dev:0.9']


def test_hidden_click_without_hidden_row_refuses(monkeypatch, calls):
    """There is no hidden row — there is nothing to close: the conversation is visible in another window, it stays alone."""
    _list(monkeypatch, [_row('sess-a', 11, hidden=False)])
    assert close.claude_session_close_click('sess-a', hidden=True) == 'there is no session sess-a among the living'


def test_hidden_arm_is_not_read_by_a_plain_click(monkeypatch, calls):
    """The key `hidden:…` does not stand in for the arming of a plain row: one click will not close it."""
    _find(monkeypatch, _row('dup-1', 12, pane='dev:0.9'))
    _list(monkeypatch, [_row('dup-1', 11, pane='dev:0.1', hidden=True)])
    close.claude_session_close_click('dup-1', hidden=True)
    assert close.claude_session_close_click('dup-1') == 'armed'
    assert calls['pane'] == []
