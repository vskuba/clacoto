"""Tests of Ready: a session worked without a human — the flag burns, they looked — it comes off.

The state file lives in a temporary directory; tmux and processes are not called, the screen is set by the
`shown` set directly, the way the table assembly passes it.
"""
import json
import os
from pathlib import Path

import pytest

import clacoto.claude_.session.claude_session_ready as ready


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The Ready state lives in a file of a temporary directory, not in `~/.cache`."""
    monkeypatch.setattr(ready, 'CLAUDE_SESSION_READY_FILE', str(tmp_path / 'ready.json'))
    return tmp_path


def test_worked_then_idle_without_look_is_ready():
    """The session was "working", became "waiting", a human did not come — the result waits for them."""
    ready.claude_session_ready_mark([_row(status='busy')], set())
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is True


def test_never_worked_session_is_not_ready():
    """A session that did nothing is a plain "waiting", not Ready."""
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is False


@pytest.mark.parametrize('status', ['busy', 'shell', 'waiting'])
def test_still_working_session_is_never_ready(status):
    ready.claude_session_ready_mark([_row(status=status)], set())
    rows = [_row(status=status)]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is False


def test_pane_on_screen_counts_as_a_look():
    """The pane of the session is visible on the active window — a human already sees the result, there is no flag."""
    ready.claude_session_ready_mark([_row(status='busy', pane='main:0.1')], set())
    rows = [_row(status='idle', pane='main:0.1')]
    ready.claude_session_ready_mark(rows, {'main:0.1'})
    assert rows[0]['ready'] is False


def test_pane_of_another_session_is_not_a_look():
    ready.claude_session_ready_mark([_row(status='busy')], set())
    rows = [_row(status='idle', pane='main:0.1')]
    ready.claude_session_ready_mark(rows, {'main:0.2'})
    assert rows[0]['ready'] is True


def test_click_clears_ready_and_new_work_brings_it_back():
    ready.claude_session_ready_mark([_row(status='busy')], set())
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is True

    ready.claude_session_ready_seen(session_id='sess-1')
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is False

    ready.claude_session_ready_mark([_row(status='busy')], set())      # it took up the work again
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is True


def test_click_by_process_key_clears_after_resume():
    """After `/resume` the `sessionId` is new — a look by the former process takes the flag off as well."""
    ready.claude_session_ready_mark([_row(status='busy')], set())
    ready.claude_session_ready_seen(session_id='', pid=4321)
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is False


def test_resume_under_new_id_keeps_the_work_mark():
    """A session after `/resume` — another `sessionId`, the same process: the work is recognized by the `pid:` key."""
    ready.claude_session_ready_mark([_row(status='busy', sessionId='sess-old')], set())
    rows = [_row(status='idle', sessionId='sess-new')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is True


def test_background_job_key_carries_the_mark_to_its_window():
    """A window into a background session — another `sessionId`, the same `job`: the flag arrives at the same place."""
    ready.claude_session_ready_mark([_row(status='busy', sessionId='job-1', pid=0, job='job-1')], set())
    rows = [_row(status='idle', sessionId='sess-window', pid=0, job='job-1')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is True


def test_marks_of_several_sessions_do_not_leak():
    ready.claude_session_ready_mark([_row(sessionId='sess-1', pid=1, status='busy')], set())
    rows = [_row(sessionId='sess-2', pid=2, status='idle'), _row(sessionId='sess-1', pid=1, status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert [row['ready'] for row in rows] == [False, True]


def test_state_survives_between_table_builds():
    """The table assembly is called once per couple of seconds — the marks live in a file between the assemblies."""
    ready.claude_session_ready_mark([_row(status='busy')], set())
    state = json.loads(_path().read_text(encoding='utf-8'))
    assert state['sess-1']['worked'] > 0 and 'seen' not in state['sess-1']


def test_broken_file_is_treated_as_empty():
    _path().write_text('{"sess-1": broken', encoding='utf-8')
    rows = [_row(status='idle')]
    ready.claude_session_ready_mark(rows, set())
    assert rows[0]['ready'] is False
    assert isinstance(json.loads(_path().read_text(encoding='utf-8')), dict)


def _row(**over) -> dict:
    """A row of the session table — only the fields that Ready reads."""
    row = {'sessionId': 'sess-1', 'pid': 4321, 'status': 'idle', 'pane': '', 'job': ''}
    row.update(over)
    return row


def _path() -> Path:
    return Path(os.path.expanduser(ready.CLAUDE_SESSION_READY_FILE))
