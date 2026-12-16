"""Tests for the `UserPromptSubmit` hook: the `t ` prefix — a session name, not a task for the model.

The message parsing is real, the state stands in: live session tables and caches are not touched.
The hook itself is a function of the event; the pipe, the printed answer and the exit code are
the plumbing's business — `claude_hook_test.py`.
"""
import json

from claude_hook import claude_hook_session_name as hook
from claude_hook import claude_hook as plumbing
from claude_hook.claude_hook import claude_hook_cli
from clacoto.claude_.session import claude_session_name, claude_session_ready


def test_prefix_names_the_session():
    """Prefix names the session."""
    assert hook.claude_hook_session_name_match('t Links in the status line') == 'Links in the status line'
    assert hook.claude_hook_session_name_match('  t   Trimmed   ') == 'Trimmed'


def test_capital_t_and_plain_words_are_not_names():
    # A capital "T" — an ordinary start of a phrase; `task` — a word, not a prefix.
    """Capital t and plain words are not names."""
    for prompt in ('To the moon', 'T Name', 'task runner', 'this t test', 'test t'):
        assert hook.claude_hook_session_name_match(prompt) == ''


def test_name_must_be_a_single_non_empty_line():
    """Name must be a single non empty line."""
    assert hook.claude_hook_session_name_match('t Name\nsecond line') == ''
    assert hook.claude_hook_session_name_match('t') == ''
    assert hook.claude_hook_session_name_match('t ') == ''
    assert hook.claude_hook_session_name_match('') == ''
    assert hook.claude_hook_session_name_match(None) == ''


def test_name_longer_than_the_limit_is_not_a_name():
    """Name longer than the limit is not a name."""
    assert hook.claude_hook_session_name_match('t ' + 'a' * 120) == 'a' * 120
    assert hook.claude_hook_session_name_match('t ' + 'a' * 121) == ''


def test_name_command_blocks_the_prompt_and_is_remembered(monkeypatch):
    """Name command blocks the prompt and is remembered."""
    calls = _state(monkeypatch)

    answer = hook.claude_hook_session_name({'prompt': 't My project', 'session_id': 'x'})

    assert answer == {'decision': 'block', 'reason': 'Session name: "My project"'}
    assert calls == [('seen', 'x', 777), ('set', 'My project', 'x', 777)]


def test_plain_prompt_passes_to_the_model_and_marks_the_session_seen(monkeypatch):
    """Plain prompt passes to the model and marks the session seen."""
    calls = _state(monkeypatch)

    assert hook.claude_hook_session_name({'prompt': 'Gather the report', 'session_id': 'x'}) == {}
    assert calls == [('seen', 'x', 777)]                         # "Ready" cleared, no name


def test_too_long_name_goes_to_the_model_as_text(monkeypatch):
    """Too long name goes to the model as text."""
    calls = _state(monkeypatch)

    assert hook.claude_hook_session_name({'prompt': 't ' + 'a' * 121, 'session_id': 'x'}) == {}
    assert calls == [('seen', 'x', 777)]                         # set not called — it is text, not a name


def test_session_without_id_is_still_named(monkeypatch):
    """Session without id is still named."""
    calls = _state(monkeypatch)

    answer = hook.claude_hook_session_name({'prompt': 't Name'})

    assert answer['decision'] == 'block'
    assert ('set', 'Name', '', 777) in calls


def test_broken_event_answers_without_an_exception(monkeypatch):
    """The shape's contract: an event without the keys is an answer, never a traceback."""
    calls = _state(monkeypatch)

    assert hook.claude_hook_session_name({}) == {}
    assert hook.claude_hook_session_name({'prompt': None}) == {}
    assert calls == [('seen', '', 777)] * 2                     # watched both times, no name


def test_the_block_goes_out_through_the_pipe(monkeypatch, capsys):
    """The card's channel: the name command — stderr and code 2, the confirmation in the text."""
    _state(monkeypatch)

    assert claude_hook_cli(hook.claude_hook_session_name, hook.HOOK,
                           {'prompt': 't My project', 'session_id': 'x'}) == 2
    err = capsys.readouterr().err

    assert 'Session name: "My project"' in err


def test_hook_breaks_and_the_prompt_still_passes(monkeypatch, capsys):
    """Own breakage is not a checkpoint: the pass with a line in stderr, no block printed."""
    calls = _state(monkeypatch)
    monkeypatch.setattr(claude_session_ready, 'claude_session_ready_seen',
                        lambda session, pid: (_ for _ in ()).throw(OSError('out of disk space')))

    assert claude_hook_cli(hook.claude_hook_session_name, hook.HOOK,
                                {'prompt': 't Name', 'session_id': 'x'}) == 0
    assert 'hook failed, call allowed' in capsys.readouterr().err
    assert calls == []                                          # the name was not even set


def test_the_card_says_what_the_wiring_says():
    """The card says what the wiring says."""
    assert hook.HOOK['event'] == 'UserPromptSubmit'
    assert hook.HOOK['kind'] == 'show'


def _state(monkeypatch):
    """Stand-in neighbours; returns the call journal."""
    calls = []

    monkeypatch.setattr(plumbing, 'claude_hook_claude_pid', lambda: 777)
    monkeypatch.setattr(claude_session_ready, 'claude_session_ready_seen',
                        lambda session, pid: calls.append(('seen', session, pid)))
    monkeypatch.setattr(claude_session_name, 'claude_session_name_set',
                        lambda name, session, pid: calls.append(('set', name, session, pid)))
    return calls

