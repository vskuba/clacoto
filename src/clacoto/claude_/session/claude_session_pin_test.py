"""Tests of `claude_session_pin`: moving a session to another project — in two clicks, with its history.

The arming, the transcript root, the search for living sessions, stopping a process, tmux and the IDE are
stubs; the files live in a temporary directory. The module's own decisions are checked: whom we do not
move, what moves, that the raising goes with `--resume` in a new folder, and that irreversibility sits at the last step.
"""
import json
import time
from pathlib import Path

import pytest

import clacoto.claude_.session.claude_session_pin as pin
import clacoto.claude_.session.claude_session_transcript as transcript

_REAL_WAIT = pin._pid_wait  # the real one: the sandbox replaces it with its own stub


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """The files live in a temporary directory; the environment (the living ones, stopping, tmux, IDE) is stubbed out."""
    # The raising goes through a wrapper of the test's own: the machine keeps its wrapper in
    # `~/.cache/<name>-backend`, and a home of the test has no such folder — without a name the
    # command would be a bare `claude` and the `--` shape would go unchecked.
    monkeypatch.setenv('CLAUDE_SESSION_WRAPPER', 'wrap-shell')
    projects = tmp_path / 'projects'
    projects.mkdir()
    old, new = tmp_path / 'old', tmp_path / 'new'
    old.mkdir(), new.mkdir()
    monkeypatch.setattr(pin, 'CLAUDE_SESSION_PIN_ARMED', str(tmp_path / 'claude-session-pin.json'))
    monkeypatch.setattr(pin, 'CLAUDE_SESSION_TRANSCRIPT_ROOT', str(projects))
    monkeypatch.setattr(transcript, 'CLAUDE_SESSION_TRANSCRIPT_ROOT', str(projects))
    calls = {'stop': [], 'tmux': [], 'tab': [], 'projects': projects, 'old': old, 'new': new}
    monkeypatch.setattr(pin, 'claude_session_close_stop', lambda row: calls['stop'].append(row['sessionId']) or '')
    monkeypatch.setattr(pin, '_pid_wait', lambda pid, limit=pin.CLAUDE_SESSION_PIN_WAIT: True)
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {})
    monkeypatch.setattr(pin, 'tmux_session_new',
                        lambda name, cwd, command: calls['tmux'].append((name, cwd, command)) or True)
    monkeypatch.setattr(pin, 'jetbrains_tab_attach',
                        lambda cwd, session, strict_only=False: calls['tab'].append(cwd) or '')
    _find(monkeypatch, _row(old, new))
    return calls


# ————— two clicks —————

def test_first_click_arms_and_second_moves(monkeypatch, sandbox):
    """The first click only arms, the second one in the same window moves the file and the neighbouring folder."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'], sibling=True)
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    assert sandbox['stop'] == [], 'so far only the arming'
    assert json.loads(open(pin.CLAUDE_SESSION_PIN_ARMED, encoding='utf-8').read())['sess-a']
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'pinned'
    dst_folder = Path(pin._projects_dir(str(sandbox["new"])))
    assert (dst_folder / 'sess-a.jsonl').exists() and (dst_folder / 'sess-a' / 'agent.jsonl').exists()
    assert not src_file.exists() and not (src_folder / 'sess-a').exists()


def test_second_click_after_window_arms_again(monkeypatch, sandbox):
    """A second click later than the window is a new first one: the arming goes out on its own, it moves nothing."""
    _transcript(sandbox, sandbox['old'])
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    with open(pin.CLAUDE_SESSION_PIN_ARMED, 'w', encoding='utf-8') as handle:
        json.dump({'sess-a': time.time() - pin.CLAUDE_SESSION_PIN_WINDOW - 1}, handle)
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == 'armed'
    assert sandbox['stop'] == []


def test_armed_drops_expired_entries(sandbox):
    """`claude_session_pin_armed` returns only the ones that have not gone out — the table does not redden for nothing."""
    with open(pin.CLAUDE_SESSION_PIN_ARMED, 'w', encoding='utf-8') as handle:
        json.dump({'gone': time.time() - pin.CLAUDE_SESSION_PIN_WINDOW - 1,
                   'live': time.time()}, handle)
    assert set(pin.claude_session_pin_armed()) == {'live'}


# ————— refusals —————

def test_dead_session_is_not_armed(monkeypatch, sandbox):
    _find(monkeypatch, None)
    assert pin.claude_session_pin_click('sess-gone', str(sandbox['new'])) == 'there is no session sess-gone among the living'


def test_missing_target_folder_is_refused(monkeypatch, sandbox):
    """The folder of the window is not on disk — there is nowhere to move; the arming is not set."""
    gone = str(sandbox['new'] / '-deleted-')
    assert pin.claude_session_pin_click('sess-a', gone).startswith('the destination folder')
    assert pin.claude_session_pin_armed() == {}


def test_same_project_is_refused(monkeypatch, sandbox):
    """The same folder (with path normalization) — the session is already here, there is nothing to move."""
    assert pin.claude_session_pin_click('sess-a', str(sandbox['old']) + '/') == 'the session is already in this project'


def test_busy_session_is_refused(monkeypatch, sandbox):
    """The session is working — the process is still appending the transcript, the move goes after the turn ends."""
    _find(monkeypatch, _row(sandbox['old'], sandbox['new'], status='busy'))
    assert pin.claude_session_pin_click('sess-a', str(sandbox['new'])) == \
        'the session is working now — move it after the turn ends'


def test_process_that_survives_blocks_the_move(monkeypatch, sandbox):
    """The pid is still alive after the wait — the transcript is not touched: a living one would append to the old folder."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, '_pid_wait', lambda pid, limit=pin.CLAUDE_SESSION_PIN_WAIT: False)
    assert 'did not finish' in _pin_twice(sandbox, sandbox['new'])
    assert src_file.exists() and not (Path(pin._projects_dir(str(sandbox["new"]))) / 'sess-a.jsonl').exists()


def test_failed_stop_blocks_the_move(monkeypatch, sandbox):
    """tmux did not close the pane — the files and the rest are never reached."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_close_stop', lambda row: 'tmux did not close the pane cc:0.1')
    assert _pin_twice(sandbox, sandbox['new']) == 'tmux did not close the pane cc:0.1'
    assert sandbox['tmux'] == []


def test_existing_target_files_are_not_overwritten(monkeypatch, sandbox):
    """The destination project already holds the transcript of this id — nothing gets overwritten, a refusal."""
    _transcript(sandbox, sandbox['old'])
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    _, dst_file = _transcript(sandbox, sandbox['new'])
    assert 'already holds the files' in pin.claude_session_pin_click('sess-a', str(sandbox['new']))
    assert dst_file.read_text(encoding='utf-8') == '{}\n'
    assert src_file.exists() and sandbox['stop'] == [], 'a refusal before stopping the process'


def test_without_transcript_there_is_nothing_to_move(sandbox):
    assert 'was not found' in _pin_twice(sandbox, sandbox['new'])


# ————— raising in the new project —————

def test_reopen_resumes_in_the_new_folder(sandbox):
    """The raising follows the order of restore: a tmux session with `--resume <id>` in the new folder plus a tab of its IDE."""
    _transcript(sandbox, sandbox['old'])
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    name, cwd, command = sandbox['tmux'][0]
    assert name == 'cc-pin-4242' and cwd == str(sandbox['new'])
    joined = ' '.join(command)
    assert '-- --resume sess-a' in joined, 'the flags of claude go after `--`, as in raising'
    assert sandbox['tab'] == [str(sandbox['new'])]


def test_reopen_wakes_goal_rounds(monkeypatch, sandbox):
    """A living goal survives the move — the first line of the raised session is `g +` (as in restore)."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {'kind': 'goal'})
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    assert "'g +'" in ' '.join(sandbox['tmux'][0][2])


def test_paused_goal_is_not_woken(monkeypatch, sandbox):
    """A move does not wake a goal a human has paused."""
    _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'claude_session_goal_get', lambda *keys: {'kind': 'goal', 'held_at': 1})
    assert _pin_twice(sandbox, sandbox['new']) == 'pinned'
    assert "'g +'" not in ' '.join(sandbox['tmux'][0][2])


def test_failed_reopen_keeps_moved_files(monkeypatch, sandbox):
    """tmux did not raise it — there is a reason, but the files are already in the new project: a human raises it by hand."""
    src_folder, src_file = _transcript(sandbox, sandbox['old'])
    monkeypatch.setattr(pin, 'tmux_session_new', lambda name, cwd, command: False)
    reason = _pin_twice(sandbox, sandbox['new'])
    assert 'claude --resume sess-a' in reason
    assert not src_file.exists() and (Path(pin._projects_dir(str(sandbox["new"]))) / 'sess-a.jsonl').exists()


# ————— waiting for the process to die —————

def test_pid_wait_gives_up_when_process_survives(monkeypatch):
    """`/proc/<pid>` did not disappear within the limit — False; the time of the test moves in steps."""
    monkeypatch.setattr(pin.os.path, 'exists', lambda path: True)
    monkeypatch.setattr(pin.time, 'sleep', lambda seconds: None)
    clock = iter(range(1000))
    monkeypatch.setattr(pin.time, 'time', lambda: float(next(clock)))
    assert _REAL_WAIT(1, limit=3) is False


def test_pid_wait_sees_the_death(monkeypatch):
    monkeypatch.setattr(pin.os.path, 'exists', lambda path: False)
    assert _REAL_WAIT(1) is True


def _find(monkeypatch, row):
    """A living session the search finds — a row of the `claude_session_live_list` table."""
    monkeypatch.setattr(pin, 'claude_session_live_find', lambda session_id: dict(row or {}))


def _row(old, new, **fields):
    row = {'sessionId': 'sess-a', 'pid': 4242, 'pane': 'cc:0.1', 'cwd': str(old), 'status': 'idle'}
    row.update(fields)
    return row


def _transcript(calls, cwd, session_id='sess-a', sibling=False):
    """The transcript file (and, if wanted, the neighbouring subagent folder) in the project folder `cwd`."""
    folder = Path(pin._projects_dir(str(cwd)))
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f'{session_id}.jsonl'
    file.write_text('{}\n', encoding='utf-8')
    if sibling:
        (folder / session_id).mkdir()
        (folder / session_id / 'agent.jsonl').write_text('{}\n', encoding='utf-8')
    return folder, file


def _pin_twice(sandbox, new):
    """Two clicks in a row — the usual path: the arming and the move."""
    assert pin.claude_session_pin_click('sess-a', str(new)) == 'armed'
    return pin.claude_session_pin_click('sess-a', str(new))
