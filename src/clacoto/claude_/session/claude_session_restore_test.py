"""Tests of raising sessions after a break: the snapshot of tabs, the window "was open", raising and giving tabs back.

tmux, the IDE, the living goals and the session list are replaced; the snapshot files and the marks live
in a temporary directory; time stands still. The decisions are checked (whom to count as open at the
moment of the break, whom to raise, where to hang a tab) and the command being assembled, not the work of tmux.
"""
import json
import os
import time
from pathlib import Path

import pytest

import clacoto.claude_.session.claude_session_restore as restore

# The clocks of the test: they stand still but stay within the real "now" — the marks of the tmux launch
# files are compared with them without a correction for how long the test has already been running.
NOW = time.time()


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The files live in a temporary directory, the environment (tmux, IDE, goals, names) is stubbed out."""
    # The wrapper is named outright: the machine's `~/.cache/<name>-backend` is not a fixture, and
    # every raising command of this file goes through the same known wrapper.
    monkeypatch.setenv('CLAUDE_SESSION_WRAPPER', 'wrap-shell')
    monkeypatch.setattr(restore, 'CLAUDE_SESSION_RESTORE_FILE', str(tmp_path / 'snapshot.json'))
    monkeypatch.setattr(restore, 'CLAUDE_SESSION_RESTORE_STAMP', str(tmp_path / 'restore.stamp'))
    monkeypatch.setattr(restore, 'time', _Clock())
    monkeypatch.setattr(restore, 'claude_session_live_list', lambda: [])
    monkeypatch.setattr(restore, 'claude_session_goal_get', lambda *keys: {})
    monkeypatch.setattr(restore, 'claude_session_name_get', lambda *keys: '')
    monkeypatch.setattr(restore, 'jetbrains_tab_attach', lambda cwd, session, strict_only=False: '')
    monkeypatch.setattr(restore, 'tmux_clients', lambda: [])
    monkeypatch.setattr(restore, 'tmux_session_new', lambda name, cwd, command: pytest.fail('calling tmux is not allowed'))
    return tmp_path


# ————— the snapshot of open tabs —————

def test_only_visible_human_sessions_are_snapshotted():
    """Hidden copies, background and nested launches are not brought back into tabs — they do not enter the snapshot."""
    restore.claude_session_restore_snapshot([
        _row(sessionId='sess-tab', pane='main:0.1'),
        _row(sessionId='sess-hidden', pane='main:0.2', visible=False),
        _row(sessionId='sess-bg', pane='main:0.3', kind='bg'),
        _row(sessionId='sess-no-place', pane='', visible=False),
        _row(sessionId='', pane='main:0.4'),
    ])
    assert set(_snapshot()) == {'sess-tab'}


def test_snapshot_remembers_where_the_session_lived():
    restore.claude_session_restore_snapshot([_row(sessionId='sess-a', cwd='/w/app/', host='PyCharm',
                                                  pane='main:0.1', title='Reading the report')])
    item = _snapshot()['sess-a']
    assert item['cwd'] == '/w/app/' and item['project'] == 'app'
    assert item['title'] == 'Reading the report' and item['host'] == 'PyCharm' and item['seen'] == NOW


def test_visible_without_pane_but_with_ide_host_is_snapshotted():
    """An IDE tab outside tmux: there is no pane, but `host` is there — there is something to return the session to."""
    restore.claude_session_restore_snapshot([_row(sessionId='sess-ide', pane='', host='PhpStorm')])
    assert _snapshot()['sess-ide']['host'] == 'PhpStorm'


def test_snapshot_refreshes_seen_and_keeps_the_rest():
    _write_snapshot({'sess-old': {'cwd': '/w/a', 'title': 'Old', 'project': 'a', 'host': '', 'seen': NOW - 60},
                     'sess-live': {'cwd': '/w/b', 'title': 'Living', 'project': 'b', 'host': '', 'seen': NOW - 60}})
    restore.claude_session_restore_snapshot([_row(sessionId='sess-live', pane='main:0.1')])
    snapshot = _snapshot()
    assert set(snapshot) == {'sess-old', 'sess-live'}
    assert snapshot['sess-live']['seen'] == NOW and snapshot['sess-old']['seen'] == NOW - 60


def test_never_opened_for_a_week_drops_out_of_snapshot():
    """An expired mark — the session is no longer "at the moment of the break": out of the snapshot."""
    _write_snapshot({'sess-dead': {'cwd': '/w/a', 'title': '', 'project': 'a', 'host': '',
                                   'seen': NOW - restore.CLAUDE_SESSION_RESTORE_KEEP - 1}})
    restore.claude_session_restore_snapshot([_row(sessionId='sess-live', pane='main:0.1')])
    assert set(_snapshot()) == {'sess-live'}


def test_snapshot_of_broken_file_starts_clean_and_still_saves():
    _write_snapshot('not json')
    restore.claude_session_restore_snapshot([_row(sessionId='sess-a', pane='main:0.1')])
    assert set(_snapshot()) == {'sess-a'}


# ————— the window "was open at the moment of the break" —————

def test_pending_skips_sessions_alive_now():
    _write_snapshot(_entries(['sess-alive', 'sess-dead']))
    pending = restore.claude_session_restore_pending([_row(sessionId='sess-alive', pane='main:0.1')])
    assert [item['sessionId'] for item in pending] == ['sess-dead']


def test_pending_needs_a_folder_that_exists(tmp_path):
    """Raising what is not on disk is not allowed: a deleted folder is skipped."""
    snapshot = _entries(['sess-here'])
    snapshot['sess-gone'] = {'cwd': str(tmp_path / 'deleted'), 'title': 'gone', 'project': 'gone',
                             'host': '', 'seen': NOW}
    _write_snapshot(snapshot)
    assert [item['sessionId'] for item in restore.claude_session_restore_pending([])] == ['sess-here']


def test_pending_skips_session_alive_in_a_hidden_window():
    """A living session that is simply not shown is not raised again — `attach` returns its tab."""
    _write_snapshot(_entries(['sess-up']))

    assert restore.claude_session_restore_pending(
        [_row(sessionId='sess-up', pane='cc-restore-1:0.1', visible=False, hidden=True)]) == []


def test_pending_sorted_by_project_then_title():
    _write_snapshot(_entries(['sess-be', 'sess-ae']))
    assert [item['sessionId'] for item in restore.claude_session_restore_pending([])] == ['sess-ae', 'sess-be']


def test_session_closed_long_before_crash_is_not_raised():
    """A session closed by hand (✖) drops out: its mark ages beyond the window."""
    snapshot = _entries(['sess-late'])
    snapshot['sess-closed'] = {'cwd': str(_mkproj('closed')), 'title': 'closed', 'project': 'closed',
                               'host': '', 'seen': NOW - restore.CLAUDE_SESSION_RESTORE_WINDOW - 60}
    _write_snapshot(snapshot)
    assert [item['sessionId'] for item in restore.claude_session_restore_pending([])] == ['sess-late']


def test_tab_opened_after_start_does_not_shift_the_window():
    """A tab opened after the IDE start is the freshest of all — the window must not count from it,
    otherwise the old set would drop out. The window counts from the freshest mark among those GONE."""
    snapshot = _entries(['sess-old'], offset_of=lambda sid: restore.CLAUDE_SESSION_RESTORE_WINDOW - 10)
    snapshot['sess-new'] = {'cwd': str(_mkproj('new')), 'title': 'new', 'project': 'new',
                            'host': '', 'seen': NOW + 3600}
    _write_snapshot(snapshot)
    rows = [_row(sessionId='sess-new', pane='main:0.1')]

    assert [item['sessionId'] for item in restore.claude_session_restore_pending(rows)] == ['sess-old']


def test_snapshot_with_only_visible_sessions_raises_nothing():
    """All the marked sessions are alive and in sight — there is nobody "at the moment of the break"."""
    _write_snapshot(_entries(['sess-a']))
    assert restore.claude_session_restore_pending([_row(sessionId='sess-a')]) == []


# ————— raising —————

def test_run_restores_each_pending_session_in_its_own_tmux(tmp_path, monkeypatch):
    """The first launch after a break: every session gets its own tmux session in its own folder."""
    calls = _tmux(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    restored = restore.claude_session_restore_run()

    assert calls[0][0] == 'cc-restore-1' and calls[0][1] == str(_mkproj('a'))
    assert restored == [{'sessionId': 'sess-a', 'project': 'a', 'title': 'a',
                         'host': '', 'cwd': str(_mkproj('a')), 'tmux': 'cc-restore-1', 'tab': ''}]


def test_run_resume_command_quotes_id_and_goes_after_double_dash(monkeypatch):
    """The flags of claude itself go after `--`: the wrapper parses its own and does not know `--resume`."""
    calls = _tmux(monkeypatch)
    _write_snapshot({'sess/odd id': {'cwd': str(_mkproj('a')), 'title': 'a', 'project': 'a',
                                     'host': '', 'seen': NOW}})

    restore.claude_session_restore_run()

    assert calls[0][2][:2] == ['bash', '-ic']
    shell = calls[0][2][2]
    assert shell.startswith('exec wrap-shell -- --resume ') and "'sess/odd id'" in shell


def test_run_numbering_follows_the_sorted_order(monkeypatch):
    calls = _tmux(monkeypatch)
    _write_snapshot(_entries(['sess-b', 'sess-a']))

    assert [item['tmux'] for item in restore.claude_session_restore_run()] == ['cc-restore-1', 'cc-restore-2']
    assert calls[0][1] == str(_mkproj('a'))


def test_run_wakes_running_goals_but_not_paused_ones(monkeypatch):
    """A goal of a human on a pause (`g =`) does not wake itself; a running one gets `g +` as its first message."""
    calls = _tmux(monkeypatch)
    monkeypatch.setattr(restore, 'claude_session_goal_get',
                        lambda *keys: {'held_at': NOW - 10} if keys and 'held' in str(keys[0]) else {'goal': 'finish it'})
    _write_snapshot(_entries(['sess-held', 'sess-run']))

    restore.claude_session_restore_run()

    commands = {cwd: command[2] for _name, cwd, command in calls}
    assert "'g +'" in commands[str(_mkproj('run'))] and "'g +'" not in commands[str(_mkproj('held'))]


def test_run_prefers_the_named_title_over_the_snapshot_one(monkeypatch):
    _tmux(monkeypatch)
    monkeypatch.setattr(restore, 'claude_session_name_get', lambda *keys: 'Own name')
    _write_snapshot(_entries(['sess-a'], title_of=lambda sid: 'Claude header'))

    assert restore.claude_session_restore_run()[0]['title'] == 'Own name'


def test_run_uses_the_ide_of_the_project_only_when_it_is_open(monkeypatch):
    _tmux(monkeypatch)
    monkeypatch.setattr(restore, 'jetbrains_tab_attach', lambda cwd, session, strict_only=False: 'PyCharm')
    _write_snapshot(_entries(['sess-a']))

    restored = restore.claude_session_restore_run()

    assert restored[0]['tab'] == 'PyCharm'


def test_run_skips_session_whose_tmux_refused_to_start(monkeypatch):
    monkeypatch.setattr(restore, 'tmux_session_new', lambda name, cwd, command: False)
    _write_snapshot(_entries(['sess-a']))
    assert restore.claude_session_restore_run() == []


def test_run_does_nothing_when_other_sessions_are_alive(monkeypatch):
    """Not the first launch — no raising, only giving the tabs back to the living."""
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-x', pane='main:0.1'), _row(sessionId='sess-y', pane='main:0.2')])
    calls = _tmux(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_run() == [] and calls == []


def test_run_happens_once_per_crash(monkeypatch):
    """A second terminal opened right after does not raise the same sessions again: the mark is held."""
    calls = _tmux(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    assert len(restore.claude_session_restore_run()) == 1
    assert restore.claude_session_restore_run() == [] and len(calls) == 1


def test_run_of_empty_snapshot_raises_nothing(monkeypatch):
    calls = _tmux(monkeypatch)
    assert restore.claude_session_restore_run() == [] and calls == []


def test_force_raises_sessions_past_the_cooldown(monkeypatch):
    monkeypatch.setattr(restore, 'tmux_session_new', lambda name, cwd, command: True)
    monkeypatch.setattr(restore, 'claude_session_live_list', lambda: [_row(sessionId='sess-x')])
    _write_snapshot(_entries(['sess-a']))
    restore._claude_session_restore_stamp()

    assert len(restore.claude_session_restore_run(force=True)) == 1


# ————— giving the tabs back to the living —————

def test_attach_opens_tab_for_hidden_session_of_the_crash_set(monkeypatch):
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-a', cwd=str(_mkproj('a')), pane='cc-restore-1:0.1',
                                      visible=False, hidden=True)])
    tabs = []
    monkeypatch.setattr(restore, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: tabs.append((cwd, session, strict_only)) or 'PyCharm')
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_attach() == [{'tmux': 'cc-restore-1', 'project': 'a', 'tab': 'PyCharm'}]
    assert tabs == [(str(_mkproj('a')), 'cc-restore-1', True)]      # its own IDE, not the first living one


def test_attach_skips_session_another_terminal_already_shows(monkeypatch):
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-a', pane='cc-restore-1:0.1', visible=False, hidden=True)])
    monkeypatch.setattr(restore, 'tmux_clients', lambda: [{'session': 'cc-restore-1'}])
    calls = _tabs(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_attach() == [] and calls == []


def test_attach_opens_one_tab_per_tmux_session(monkeypatch):
    """A tab covers a whole tmux session: several window-sessions inside it are shown by one tab."""
    monkeypatch.setattr(restore, 'claude_session_live_list', lambda: [
        _row(sessionId='sess-a', pane='cc-restore-1:0.1', visible=False, hidden=True),
        _row(sessionId='sess-b', pane='cc-restore-1:0.2', visible=False, hidden=True)])
    calls = []
    monkeypatch.setattr(restore, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: calls.append(session) or 'PyCharm')
    _write_snapshot(_entries(['sess-a', 'sess-b']))

    assert restore.claude_session_restore_attach() == [{'tmux': 'cc-restore-1', 'project': 'app', 'tab': 'PyCharm'}]
    assert calls == ['cc-restore-1']


def test_attach_leaves_session_without_ide_project_for_next_start(monkeypatch):
    """No IDE with this project is open yet (`strict_only`) — the session waits for the next start."""
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-a', pane='cc-restore-1:0.1', visible=False, hidden=True)])
    calls = []
    monkeypatch.setattr(restore, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: calls.append((session, strict_only)) or '')
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_attach() == [] and calls == [('cc-restore-1', True)]


def test_attach_ignores_sessions_outside_the_crash_set(monkeypatch):
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-new', pane='cc-x:0.1', visible=False, hidden=True)])
    calls = _tabs(monkeypatch)
    _write_snapshot(_entries(['sess-old']))

    assert restore.claude_session_restore_attach() == [] and calls == []


def test_attach_does_not_touch_session_already_on_screen(monkeypatch):
    """A session from a tab — the one already on screen — does not enter the set "at the moment of the break"."""
    monkeypatch.setattr(restore, 'claude_session_live_list', lambda: [
        _row(sessionId='sess-shown', pane='main:0.1'),
        _row(sessionId='sess-hidden', pane='cc-restore-1:0.1', visible=False, hidden=True)])
    calls = []
    monkeypatch.setattr(restore, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: calls.append(session) or 'PyCharm')
    _write_snapshot(_entries(['sess-shown', 'sess-hidden']))

    assert [item['tmux'] for item in restore.claude_session_restore_attach()] == ['cc-restore-1']
    assert calls == ['cc-restore-1']


def test_attach_ignores_nested_launch_of_a_snapshotted_session(monkeypatch):
    """A launch inside another session (`nested`) is not a hidden copy: it asks for no tab of its own."""
    monkeypatch.setattr(restore, 'claude_session_live_list',
                        lambda: [_row(sessionId='sess-a', pane='main:0.0', visible=False, hidden=False)])
    calls = _tabs(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_attach() == [] and calls == []


def test_attach_ignores_session_that_lives_without_tmux(monkeypatch):
    monkeypatch.setattr(restore, 'claude_session_live_list', lambda: [_row(sessionId='sess-a', pane='')])
    calls = _tabs(monkeypatch)
    _write_snapshot(_entries(['sess-a']))

    assert restore.claude_session_restore_attach() == [] and calls == []


# ————— the helpers —————

class _Clock:
    # Time of the test stands still: windows and marks compare without an error from the run speed.

    def time(self):
        return NOW


def _row(**over) -> dict:
    row = {'sessionId': 'sess-a', 'cwd': '/w/app', 'title': '', 'pane': '', 'host': '',
           'kind': '', 'visible': True, 'hidden': False}
    row.update(over)
    return row


def _mkproj(short: str) -> Path:
    """The project folder in a temporary directory: `pending` requires it to exist."""
    path = _root() / 'projects' / short
    path.mkdir(parents=True, exist_ok=True)
    return path


def _entries(session_ids, offset_of=lambda sid: 0, title_of=lambda sid: sid.replace('sess-', '')) -> dict:
    """A snapshot from a list of ids: every session gets its own existing folder and a fresh mark."""
    return {sid: {'cwd': str(_mkproj(sid.replace('sess-', ''))), 'title': title_of(sid),
                  'project': sid.replace('sess-', ''), 'host': '', 'seen': NOW - offset_of(sid)}
            for sid in session_ids}


def _tabs(monkeypatch) -> list:
    """An IDE stub: a tab opens, the calls (the tmux session, `strict_only`) are recorded."""
    calls = []

    def attach(cwd, session, strict_only=False):
        calls.append((session, strict_only))
        return 'PyCharm'

    monkeypatch.setattr(restore, 'jetbrains_tab_attach', attach)
    return calls


def _tmux(monkeypatch) -> list:
    """A tmux stub: a session may be raised, the calls are recorded."""
    calls = []
    monkeypatch.setattr(restore, 'tmux_session_new',
                        lambda name, cwd, command: calls.append((name, cwd, command)) or True)
    return calls


def _write_snapshot(value) -> None:
    _path().write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def _snapshot():
    return restore._claude_session_restore_read()


def _root() -> Path:
    return _path().parent


def _path() -> Path:
    return Path(os.path.expanduser(restore.CLAUDE_SESSION_RESTORE_FILE))
