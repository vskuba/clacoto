"""Tests for the session goal hook `l `/`g `: prefix parsing, setting, removal, pause and resume.

Home is `tmp_path` via `HOME` (the goals table and round records go to `~/.cache`), the `claude`
process is replaced, harness extensions are stubbed: the live host, the board, and the real cache
are not touched. The hook's decision is checked — what landed in the goals table and what the model
saw in `additionalContext` — not merely that the mocks were called.
"""
import io
import json
import sys

import pytest

from claude_hook import claude_hook_session_goal as hook
from clacoto.claude_.session import claude_session_goal as store

SID = 'sid-1'
PID = 4242
CARD_A = 'continuous-aaaa1111-2222-3333-4444-555566667777'
CARD_B = 'continuous-bbbb1111-2222-3333-4444-555566667777'


@pytest.fixture(autouse=True)
def stage(tmp_path, monkeypatch):
    """⚠ Autouse: without replacing `HOME` the tests write into the real `~/.cache` of the goals table.

    Harness extensions are stubbed: bare Clacoto has nothing to take off at pause, and taking
    cards off motors is the plugin's job — its tests live with the plugin.
    """
    monkeypatch.setenv('HOME', str(tmp_path))
    # A second layer of isolation: goal and round-record files go straight into tmp, not only through `HOME`.
    monkeypatch.setattr(store, 'CLAUDE_SESSION_GOAL_FILE', str(tmp_path / 'goals.json'))
    monkeypatch.setattr(store, 'CLAUDE_SESSION_GOAL_NOTES', str(tmp_path / 'notes'))
    monkeypatch.delenv('DSH_PERMISSION_MODE', raising=False)
    monkeypatch.setattr(hook, 'claude_hook_claude_pid', lambda: PID)
    monkeypatch.setattr(hook.claude_plugin_ext, 'claude_plugin_ext_modules', lambda prefix='': [])
    return {}


def _run(monkeypatch, capsys, **data):
    """One turn of the hook: code, stdout, and stderr."""
    monkeypatch.setattr(sys, 'stdin', io.StringIO(json.dumps(data, ensure_ascii=False)))
    code = hook.main()
    caught = capsys.readouterr()
    return {'code': code, 'out': caught.out, 'err': caught.err,
            'payload': json.loads(caught.out) if caught.out.strip() else {}}


def _say(monkeypatch, capsys, prompt, session_id=SID):
    return _run(monkeypatch, capsys, prompt=prompt, session_id=session_id)


def _record(session_id=SID):
    return store.claude_session_goal_get(session_id)


# ————— prefix parsing —————

@pytest.mark.parametrize('prompt, expected', [
    ('g Bring the tests to green', ('Bring the tests to green', 'goal')),
    ('l Watch the logs', ('Watch the logs', 'loop')),
    ('  l   x  ', ('x', 'loop')),
    ('g goal\nand a second line', ('goal\nand a second line', 'goal')),
    ('g -', ('', 'goal')), ('g стоп', ('', 'goal')), ('g STOP', ('', 'goal')),
    ('l -', ('', 'loop')),
    ('g =', ('=', 'goal')), ('l =', ('=', 'loop')), ('g +', ('+', 'goal')),
])
def test_prefixes_parsed(prompt, expected):
    assert hook.claude_hook_session_goal_match(prompt) == expected, prompt


@pytest.mark.parametrize('prompt', [
    '', None, 'g', 'g   ', 'g- x', 'gg x', 'l' , 'hello',
    'G find the cause', 'L watch',                   # a capital — an ordinary start of a phrase
    'first l goal', 'x g goal',
])
def test_not_a_goal_prompt(prompt):
    assert hook.claude_hook_session_goal_match(prompt) is None, prompt


def test_document_is_too_long_to_be_a_goal():
    """2000 characters — still a goal, 2001 — a document: it must go as an ordinary message."""
    assert hook.claude_hook_session_goal_match('g ' + 'x' * 2000) is not None
    assert hook.claude_hook_session_goal_match('g ' + 'x' * 2001) is None


# ————— setting the goal —————

def test_goal_message_saves_the_goal_under_both_keys(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'g Bring the tests to green')
    assert got['code'] == 0
    assert _record()['goal'] == 'Bring the tests to green' and _record()['kind'] == 'goal'
    assert store.claude_session_goal_get(f'pid:{PID}')['goal'] == 'Bring the tests to green'


def test_goal_message_orders_the_model_to_start_the_loop(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'g Bring the tests to green')
    context = got['payload']['hookSpecificOutput']['additionalContext']
    assert got['payload']['hookSpecificOutput']['hookEventName'] == 'UserPromptSubmit'
    assert 'GOAL' in context and 'Bring the tests to green' in context
    assert f'round {SID}' in context              # the round starts with checking the goal


def test_loop_letter_keeps_the_loop_kind(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'l Watch the logs')
    assert _record()['kind'] == 'loop'
    assert 'LOOP' in got['payload']['hookSpecificOutput']['additionalContext']


def test_oversized_document_is_not_stored(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'g ' + 'x' * 2001)
    assert (got['code'], got['out']) == (0, '') and _record() == {}


# ————— removing the goal —————

def test_minus_removes_the_goal_and_orders_the_loop_stopped(monkeypatch, capsys):
    _say(monkeypatch, capsys, 'g Fix the bug')
    got = _say(monkeypatch, capsys, 'g -')
    assert _record() == {} and store.claude_session_goal_get(f'pid:{PID}') == {}
    assert 'removed' in got['payload']['hookSpecificOutput']['additionalContext']


# ————— an ordinary message and the AskUserQuestion answer —————

def test_plain_message_carries_nothing_but_disarms_the_alarm(monkeypatch, capsys):
    _say(monkeypatch, capsys, 'l Watch the logs')
    store.claude_session_goal_note(SID, 'an exception fell', alert=True)
    got = _say(monkeypatch, capsys, 'and now write some tests')
    assert (got['code'], got['out']) == (0, '')
    assert _record()['goal'] == 'Watch the logs' and 'alert' not in _record()


def test_ask_answer_event_has_no_prompt_but_clears_the_question(monkeypatch, capsys):
    """`PostToolUse` on `AskUserQuestion`: no `prompt` — the hook only has to put out the alarm."""
    _say(monkeypatch, capsys, 'g Fix the bug')
    store.claude_session_goal_ask(SID, 'which branch to take?')
    got = _run(monkeypatch, capsys, session_id=SID)
    assert (got['code'], got['out']) == (0, '')
    assert 'asking' not in _record()


# ————— pause `g =` —————

def test_pause_without_a_goal_blocks_and_changes_nothing(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'g =')
    assert got['payload']['decision'] == 'block' and 'nothing to pause' in got['payload']['reason']
    assert _record() == {}


def test_pause_stops_rounds_and_names_detached_work(monkeypatch, capsys):
    # What is taken off the background — the extension answers; here it is replaced (the plugin's subagents — detached tasks).
    monkeypatch.setattr(hook, '_claude_hook_session_goal_detached', lambda session_id: [CARD_A, CARD_B])
    _say(monkeypatch, capsys, 'g Keep the release green')
    got = _say(monkeypatch, capsys, 'g =')
    assert 'held_at' in _record()
    assert store.claude_session_goal_round(SID)['state'] == 'stop'   # rounds really stand still
    context = got['payload']['hookSpecificOutput']['additionalContext']
    assert 'PAUSED' in context and CARD_A in context and CARD_B in context


def test_pause_detached_merges_extension_results(monkeypatch, capsys):
    seen = []

    def call(prefix, name, *args, **kwargs):
        seen.append((prefix, name, args))
        return [[CARD_A], [CARD_B]]

    monkeypatch.setattr(hook.claude_plugin_ext, 'claude_plugin_ext_call', call)
    _say(monkeypatch, capsys, 'g Keep the release green')
    got = _say(monkeypatch, capsys, 'g =')
    context = got['payload']['hookSpecificOutput']['additionalContext']
    assert seen == [(hook.claude_plugin_ext.CLAUDE_PLUGIN_EXT_HOOK, 'pause', (SID,))]
    assert CARD_A in context and CARD_B in context


def test_pause_without_extensions_says_none(monkeypatch, capsys):
    # There are no extensions (stubbed in `stage`) — bare Clacoto has nothing to take off, but the pause is set anyway.
    _say(monkeypatch, capsys, 'g Keep the release green')
    got = _say(monkeypatch, capsys, 'g =')
    assert 'none' in got['payload']['hookSpecificOutput']['additionalContext']
    assert 'held_at' in _record()


# ————— resume `g +` —————

def test_resume_without_a_goal_blocks(monkeypatch, capsys):
    got = _say(monkeypatch, capsys, 'g +')
    assert got['payload']['decision'] == 'block' and 'nothing to resume' in got['payload']['reason']


def test_resume_after_pause_keeps_goal_kind_and_restarts_rounds(stage, monkeypatch, capsys):
    _say(monkeypatch, capsys, 'l Watch the logs')
    _say(monkeypatch, capsys, 'g =')
    got = _say(monkeypatch, capsys, 'g +')
    assert _record()['goal'] == 'Watch the logs' and _record()['kind'] == 'loop'
    assert 'held_at' not in _record()
    assert store.claude_session_goal_round(SID)['state'] == 'go'
    assert 'LOOP' in got['payload']['hookSpecificOutput']['additionalContext']


def test_resume_after_restart_registers_the_new_conversation_id(stage, monkeypatch, capsys):
    """After `/resume` the conversation id is new: the goal is resumed by the process and rewritten under the new one."""
    store.claude_session_goal_set('Keep the release green', '', PID, 'goal')
    got = _say(monkeypatch, capsys, 'g +', session_id='fresh-sid')
    assert _record('fresh-sid')['goal'] == 'Keep the release green'
    assert _record('fresh-sid')['kind'] == 'goal'
    assert 'Keep the release green' in got['payload']['hookSpecificOutput']['additionalContext']


# ————— the hook does not hold the turn on its own breakage —————

def test_broken_storage_passes_the_message_through(monkeypatch, capsys):
    monkeypatch.setattr(hook, 'claude_session_goal_set',
                        lambda *args, **kw: (_ for _ in ()).throw(OSError('disk')),)
    got = _say(monkeypatch, capsys, 'g Fix the bug')
    assert (got['code'], got['out']) == (0, '') and _record() == {}
    assert 'disk' in got['err']


def test_alarm_failure_does_not_stop_the_goal(monkeypatch, capsys):
    monkeypatch.setattr(hook, 'claude_session_goal_seen',
                        lambda *args, **kw: (_ for _ in ()).throw(RuntimeError('no goals file')),)
    got = _say(monkeypatch, capsys, 'g Fix the bug')
    assert got['code'] == 0 and _record()['goal'] == 'Fix the bug'
    assert 'no goals file' in got['err']


def test_unparsable_input_is_quiet(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'stdin', io.StringIO('not json'))
    assert (hook.main(), capsys.readouterr().out) == (0, '')