"""`claude_session_goal`: the goal of a session, a round (`round`), entries, an alert, `done`, `ask`, `seen`.

The files of goals, entries and window snapshots live in a temporary directory; the real `~/.cache` is untouched.
The subscription window is replaced by a snapshot (`_claude_session_goal_limits` or a file in the snapshots directory).
"""
import json
import sys
import time
from pathlib import Path

_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import clacoto_path  # noqa: F401,E402  — it lays hooks/, scripts/ and src/ out on the path itself

import pytest

import clacoto.claude_.session.claude_session_goal as goal

SID = 'sid-1'


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(goal, 'CLAUDE_SESSION_GOAL_FILE', str(tmp_path / 'goals.json'))
    monkeypatch.setattr(goal, 'CLAUDE_SESSION_GOAL_NOTES', str(tmp_path / 'notes'))
    monkeypatch.setattr(goal, 'CLAUDE_SESSION_RATE_DIR', str(tmp_path / 'rate'))
    return tmp_path


def _limits(monkeypatch, five=None, seven=None):
    now = time.time()
    data = {}
    if five is not None:
        data['five_hour'] = {'used_percentage': five, 'resets_at': now + 3600}
    if seven is not None:
        data['seven_day'] = {'used_percentage': seven, 'resets_at': now + 86400}
    monkeypatch.setattr(goal, '_claude_session_goal_limits', lambda session_id: data)


def _notes(session_id=SID):
    path = Path(goal.claude_session_goal_notes_path(session_id))
    return path.read_text(encoding='utf-8') if path.exists() else ''


# ---------- setting and removing ----------

def test_set_and_get_by_both_keys():
    goal.claude_session_goal_set('fix it', SID, pid=42, kind='goal')
    assert goal.claude_session_goal_get(SID)['goal'] == 'fix it'
    assert goal.claude_session_goal_get('pid:42')['kind'] == 'goal'
    assert goal.claude_session_goal_get('other') == {}
    assert goal.claude_session_goal_get('', None) == {}


def test_default_kind_is_loop():
    goal.claude_session_goal_set('watch', SID)
    assert goal.claude_session_goal_get(SID)['kind'] == 'loop'


def test_empty_goal_removes_both_keys():
    goal.claude_session_goal_set('x', SID, pid=7)
    goal.claude_session_goal_set('', SID, pid=7)
    assert goal.claude_session_goal_get(SID, 'pid:7') == {}


def test_remove_leaves_other_sessions():
    goal.claude_session_goal_set('a', 'one')
    goal.claude_session_goal_set('b', 'two')
    goal.claude_session_goal_set('', 'one')
    assert goal.claude_session_goal_get('two')['goal'] == 'b'


def test_corrupt_file_reads_as_empty(sandbox):
    (sandbox / 'goals.json').write_text('{oops', encoding='utf-8')
    assert goal.claude_session_goal_get(SID) == {}
    goal.claude_session_goal_set('x', SID)
    assert goal.claude_session_goal_get(SID)['goal'] == 'x'


def test_real_cache_untouched(sandbox):
    goal.claude_session_goal_set('x', SID)
    assert (sandbox / 'goals.json').exists()


# ---------- round ----------

def test_round_stop_without_goal():
    verdict = goal.claude_session_goal_round(SID)
    assert verdict['state'] == 'stop'


def test_round_go(monkeypatch):
    _limits(monkeypatch, five=10, seven=10)
    goal.claude_session_goal_set('x', SID)
    verdict = goal.claude_session_goal_round(SID)
    assert verdict == {'state': 'go', 'goal': 'x', 'sleep': 0, 'reason': ''}


def test_round_go_without_snapshot():
    goal.claude_session_goal_set('x', SID)
    assert goal.claude_session_goal_round(SID)['state'] == 'go'


@pytest.mark.parametrize('five,seven,state', [
    (goal.CLAUDE_SESSION_GOAL_PAUSE_5H - 1, 0, 'go'),
    (goal.CLAUDE_SESSION_GOAL_PAUSE_5H, 0, 'pause'),
    (0, goal.CLAUDE_SESSION_GOAL_PAUSE_7D - 1, 'go'),
    (0, goal.CLAUDE_SESSION_GOAL_PAUSE_7D, 'pause'),
])
def test_round_threshold(monkeypatch, five, seven, state):
    _limits(monkeypatch, five=five, seven=seven)
    goal.claude_session_goal_set('x', SID)
    assert goal.claude_session_goal_round(SID)['state'] == state


def test_round_pause_sleep_and_mark(monkeypatch):
    _limits(monkeypatch, five=95)
    goal.claude_session_goal_set('x', SID)
    verdict = goal.claude_session_goal_round(SID)
    assert verdict['state'] == 'pause'
    assert 3600 < verdict['sleep'] <= 3700
    assert '5 h' in verdict['reason'] and '95%' in verdict['reason']
    item = goal.claude_session_goal_get(SID)
    assert item['paused_until'] > time.time()
    assert item['paused_why'] == verdict['reason']
    # A Goal with a pause is not removed.
    assert item['goal'] == 'x'


def test_round_week_checked_before_five_hours(monkeypatch):
    _limits(monkeypatch, five=99, seven=99)
    goal.claude_session_goal_set('x', SID)
    assert 'week' in goal.claude_session_goal_round(SID)['reason']


def test_round_go_clears_pause_mark(monkeypatch):
    _limits(monkeypatch, five=95)
    goal.claude_session_goal_set('x', SID)
    goal.claude_session_goal_round(SID)
    _limits(monkeypatch, five=5)
    assert goal.claude_session_goal_round(SID)['state'] == 'go'
    item = goal.claude_session_goal_get(SID)
    assert 'paused_until' not in item and 'paused_why' not in item


def test_round_expired_window_is_ignored(monkeypatch):
    monkeypatch.setattr(goal, '_claude_session_goal_limits', lambda s: {
        'five_hour': {'used_percentage': 99, 'resets_at': time.time() - 10}})
    goal.claude_session_goal_set('x', SID)
    assert goal.claude_session_goal_round(SID)['state'] == 'go'


def test_round_wait_when_asking():
    goal.claude_session_goal_set('x', SID, kind='goal')
    goal.claude_session_goal_ask(SID, 'which option?')
    verdict = goal.claude_session_goal_round(SID)
    assert verdict['state'] == 'wait' and verdict['sleep'] == 3600


def test_round_stop_when_done():
    goal.claude_session_goal_set('x', SID, kind='goal')
    goal.claude_session_goal_done(SID, 'done')
    assert goal.claude_session_goal_round(SID)['state'] == 'stop'


def test_round_reads_snapshot_file(sandbox):
    now = time.time()
    rate = sandbox / 'rate'
    rate.mkdir()
    (rate / 'a.json').write_text(json.dumps({
        'session_id': SID, 'at': now,
        'rate_limits': {'five_hour': {'used_percentage': 80, 'resets_at': now + 1000},
                        'seven_day': {'used_percentage': 10, 'resets_at': now + 400000}}}))
    (rate / 'broken.json').write_text('not json')
    goal.claude_session_goal_set('x', SID)
    assert goal.claude_session_goal_round(SID)['state'] == 'pause'


def test_snapshot_latest_of_same_account(sandbox):
    now = time.time()
    rate = sandbox / 'rate'
    rate.mkdir()
    week = now + 400000

    def snap(name, sid, at, used):
        (rate / name).write_text(json.dumps({
            'session_id': sid, 'at': at,
            'rate_limits': {'five_hour': {'used_percentage': used, 'resets_at': now + 1000},
                            'seven_day': {'used_percentage': 1, 'resets_at': week}}}))

    snap('old.json', SID, now - 500, 10)
    snap('new.json', 'neighbour', now, 90)
    # A foreign account (its weekly reset days further) does not count.
    (rate / 'alien.json').write_text(json.dumps({
        'session_id': 'alien', 'at': now + 5,
        'rate_limits': {'five_hour': {'used_percentage': 1, 'resets_at': now + 1000},
                        'seven_day': {'used_percentage': 1, 'resets_at': week + 5 * 86400}}}))
    assert goal._claude_session_goal_limits(SID)['five_hour']['used_percentage'] == 90


def test_limits_empty_without_snapshots():
    assert goal._claude_session_goal_limits(SID) == {}


# ---------- note / alert ----------

def test_note_without_goal_is_false():
    assert goal.claude_session_goal_note(SID, 'the result') is False
    assert _notes() == ''


def test_note_records_last_and_file():
    goal.claude_session_goal_set('x', SID, pid=5)
    assert goal.claude_session_goal_note(SID, 'round 1') is True
    for key in (SID, 'pid:5'):
        item = goal.claude_session_goal_get(key)
        assert item['last'] == 'round 1' and item['last_at'] > 0
        assert 'alert' not in item
    assert 'round 1' in _notes() and '⚠' not in _notes()
    goal.claude_session_goal_note(SID, 'round 2')
    assert _notes().count('\n') == 2


def test_note_truncates_last_not_file():
    goal.claude_session_goal_set('x', SID)
    text = 'y' * (goal.CLAUDE_SESSION_GOAL_LAST + 50)
    goal.claude_session_goal_note(SID, text, alert=True)
    item = goal.claude_session_goal_get(SID)
    assert len(item['last']) == len(item['alert']) == goal.CLAUDE_SESSION_GOAL_LAST
    assert text in _notes()


def test_note_alert_marks():
    goal.claude_session_goal_set('x', SID)
    goal.claude_session_goal_note(SID, 'an error in the log', alert=True)
    item = goal.claude_session_goal_get(SID)
    assert item['alert'] == 'an error in the log' and item['alert_at'] > 0
    assert '⚠ an error in the log' in _notes()


def test_note_finds_goal_by_sid_field_after_resume():
    goal.claude_session_goal_set('x', 'old-sid', pid=9)
    # the key `pid:9` holds `sid: old-sid` — the entry is found by it too
    assert goal.claude_session_goal_note('old-sid', 'ok') is True


# ---------- done ----------

def test_done_without_goal():
    assert goal.claude_session_goal_done(SID, 'x') is False


def test_done_marks_and_notes():
    goal.claude_session_goal_set('x', SID, pid=3, kind='goal')
    assert goal.claude_session_goal_done(SID, 'the tests are green') is True
    for key in (SID, 'pid:3'):
        item = goal.claude_session_goal_get(key)
        assert item['done_at'] > 0
        assert item['last'] == 'Reached: the tests are green'
    assert 'Reached: the tests are green' in _notes()


# ---------- ask / seen ----------

def test_ask_without_goal():
    assert goal.claude_session_goal_ask(SID, 'q?') is False


def test_ask_marks_and_notes():
    goal.claude_session_goal_set('x', SID, kind='goal')
    assert goal.claude_session_goal_ask(SID, 'what to do?') is True
    item = goal.claude_session_goal_get(SID)
    assert item['asking'] == 'what to do?' and item['asking_at'] > 0
    assert '❓ what to do?' in _notes()


def test_seen_clears_alert_and_question():
    goal.claude_session_goal_set('x', SID, pid=8, kind='goal')
    goal.claude_session_goal_note(SID, 'an event', alert=True)
    goal.claude_session_goal_ask(SID, 'a question')
    goal.claude_session_goal_seen(SID)
    for key in (SID, 'pid:8'):
        item = goal.claude_session_goal_get(key)
        assert not {'alert', 'alert_at', 'asking', 'asking_at'} & item.keys()
        assert item['goal'] == 'x' and item['last']
    assert goal.claude_session_goal_round(SID)['state'] == 'go'


def test_seen_by_pid_only():
    goal.claude_session_goal_set('x', SID, pid=8)
    goal.claude_session_goal_note(SID, 'an event', alert=True)
    goal.claude_session_goal_seen('', 8)
    # The entry of the process key is lifted; the entry by sessionId is a separate one, seen(sessionId) lifts it.
    assert 'alert' not in goal.claude_session_goal_get('pid:8')
    assert 'alert' in goal.claude_session_goal_get(SID)


def test_seen_does_not_touch_file_when_nothing_to_clear(sandbox):
    goal.claude_session_goal_set('x', SID)
    path = sandbox / 'goals.json'
    before = path.stat().st_mtime_ns
    goal.claude_session_goal_seen(SID)
    goal.claude_session_goal_seen('nobody', 0)
    assert path.stat().st_mtime_ns == before


def test_seen_other_session_untouched():
    goal.claude_session_goal_set('a', 'one')
    goal.claude_session_goal_set('b', 'two')
    goal.claude_session_goal_note('one', 'e1', alert=True)
    goal.claude_session_goal_note('two', 'e2', alert=True)
    goal.claude_session_goal_seen('one')
    assert 'alert' not in goal.claude_session_goal_get('one')
    assert goal.claude_session_goal_get('two')['alert'] == 'e2'


# ---------- the text of a round ----------

def test_loop_text_kinds():
    text_goal = goal.claude_session_goal_loop('a goal', SID, 'goal')
    text_loop = goal.claude_session_goal_loop('a goal', SID)
    assert f'done {SID}' in text_goal and f'round {SID}' in text_goal
    assert 'done' not in text_loop.split('One round:')[0]
    assert 'never ends' in text_loop


# ---------- the command line ----------

def _cli(monkeypatch, capsys, *args):
    import runpy
    monkeypatch.setattr(sys, 'argv', ['goal', *args])
    monkeypatch.delitem(sys.modules, 'clacoto.claude_.session.claude_session_goal', raising=False)
    code = 0
    try:
        runpy.run_module('clacoto.claude_.session.claude_session_goal', run_name='__main__')
    except SystemExit as exit_:
        code = exit_.code
    sys.modules['clacoto.claude_.session.claude_session_goal'] = goal
    return code, capsys.readouterr().out.strip()


def test_cli_flow(monkeypatch, capsys, sandbox):
    # The CLI starts as a fresh module — the paths are substituted through the already edited constants file.
    import clacoto.claude_.session.claude_session_goal as fresh_src  # noqa: F401
    goal.claude_session_goal_set('a goal', SID, kind='goal')

    # A fresh __main__ re-reads the constants: point them at tmp through HOME (the snapshots directory too).
    monkeypatch.setenv('HOME', str(sandbox / 'home'))
    (sandbox / 'home' / '.cache').mkdir(parents=True)
    (sandbox / 'home' / '.cache' / 'claude-session-goals.json').write_text(
        (sandbox / 'goals.json').read_text(encoding='utf-8'), encoding='utf-8')

    assert _cli(monkeypatch, capsys, 'get', SID) == (0, 'a goal')
    # GO and after it the fresh rules of a round — /loop reads them at every round.
    code, out = _cli(monkeypatch, capsys, 'round', SID)
    assert out.splitlines()[0] == 'GO' and 'Each step' in out
    assert _cli(monkeypatch, capsys, 'note', SID, '--alert', 'heat')[0] == 0
    assert _cli(monkeypatch, capsys, 'ask', SID, 'how', 'to be')[0] == 0
    assert _cli(monkeypatch, capsys, 'round', SID)[1] == 'WAIT'
    assert _cli(monkeypatch, capsys, 'done', SID, 'all done')[0] == 0
    assert _cli(monkeypatch, capsys, 'round', SID)[1] == 'STOP'
    assert _cli(monkeypatch, capsys, 'note', 'nobody', 'x')[0] == 1
    assert _cli(monkeypatch, capsys, 'bogus', SID)[0] == 2


def test_hold_stops_rounds_until_released(monkeypatch):
    _limits(monkeypatch)
    goal.claude_session_goal_set('earn', SID, 4242, 'goal')
    assert goal.claude_session_goal_hold(SID, 4242) is True
    assert goal.claude_session_goal_get('pid:4242')['held_at'] > 0
    verdict = goal.claude_session_goal_round(SID)
    assert verdict['state'] == 'stop' and 'g +' in verdict['reason']
    goal.claude_session_goal_hold(SID, 4242, held=False)
    assert 'held_at' not in goal.claude_session_goal_get(SID)
    assert goal.claude_session_goal_round(SID)['state'] == 'go'


def test_hold_without_goal_is_false():
    assert goal.claude_session_goal_hold('nobody') is False
