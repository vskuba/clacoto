"""Tests for the `Stop` checkpoint: a session Goal does not release the turn until it is achieved.

One decision is checked — under which circumstances the turn is released, and which ones hold it.
The neighbours (Goal, round, plan, harness extension, wakeup) are stand-ins: there is no live state,
the harness home directories and the board are not touched. The hook itself is a function of the
event; the pipe, the printed answer and the exit code are the plumbing's business.
"""
import time

from claude_hook import claude_hook_session_goal_stop as hook
from claude_hook import claude_hook as plumbing
from claude_hook.claude_hook import claude_hook_cli
from claude_plugin import claude_plugin_ext
from clacoto.claude_.session import claude_session_goal, claude_session_goal_plan, claude_session_tokens

GOAL = {'goal': 'Sort out the hook tests', 'kind': 'goal', 'sid': 's-1'}


def test_goalless_session_releases_the_turn(monkeypatch):
    """Goalless session releases the turn."""
    _wire(monkeypatch, goal={})
    assert _check() == ''


def test_loop_is_not_held_only_goal_is(monkeypatch):
    """Loop is not held only goal is."""
    _wire(monkeypatch, goal={'goal': 'loop', 'kind': 'loop'})
    assert _check() == ''
    _wire(monkeypatch, goal={'goal': 'loop'})                     # the default kind — loop
    assert _check() == ''


def test_round_not_go_releases(monkeypatch):
    """Round not go releases."""
    for state in ('pause', 'stop', 'wait'):                      # safety, release, question to a human
        _wire(monkeypatch, state=state)
        assert _check() == ''


def test_plan_with_every_open_step_asking_releases(monkeypatch):
    """Plan with every open step asking releases."""
    _wire(monkeypatch, plan='wait')
    assert _check() == ''


def test_background_work_under_live_waiters_releases(monkeypatch):
    """Background work under live waiters releases."""
    _wire(monkeypatch, pending=['continuous-aaaa1111'], gaps=[])
    assert _check() == ''


def test_background_without_a_live_waiter_holds_the_turn(monkeypatch):
    """The extension says "no": the waiter is dead, the answer of the background would go nowhere — do not release the turn."""
    _wire(monkeypatch, pending=['continuous-aaaa1111'], gaps=['continuous-aaaa1111'])
    assert 'GOAL is not achieved' in _check()


def test_session_without_extensions_holds_on_own_grounds(monkeypatch):
    """Bare Clacoto has no extension — the "background is awaited" ground never fires."""
    _wire(monkeypatch)
    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_call', lambda prefix, name, *a, **k: [])
    assert 'GOAL is not achieved' in _check()


def test_scheduled_wakeup_releases(monkeypatch):
    """Scheduled wakeup releases."""
    _wire(monkeypatch, wakeup={'at': time.time() + 300})         # the model took a pause itself
    assert _check() == ''


def test_wakeup_marked_stop_does_not_release(monkeypatch):
    """Wakeup marked stop does not release."""
    _wire(monkeypatch, wakeup={'at': time.time() + 300, 'stop': 1})
    assert _check() != ''


def test_wakeup_that_already_passed_holds(monkeypatch):
    """Wakeup that already passed holds."""
    _wire(monkeypatch, wakeup={'at': time.time() - 1})
    assert _check() != ''


def test_held_turn_names_goal_and_both_commands(monkeypatch):
    """Held turn names goal and both commands."""
    _wire(monkeypatch)
    text = _check()
    assert GOAL['goal'] in text
    assert 'claude_session_goal done s-1' in text                # what closes the turn
    assert 'claude_session_goal_plan ask s-1' in text            # what releases the turn by plan
    assert 'run_in_background: true' in text                     # subagents — in the background, not in the turn


def test_resumed_session_is_named_by_the_goal_sid(monkeypatch):
    """After `/resume` the conversation id is new, but Goal knows the old one — that is the one to name."""
    _wire(monkeypatch, goal={'goal': 'G', 'kind': 'goal', 'sid': 'old-9'})
    answer = hook.claude_hook_session_goal_stop({'session_id': 'new-1'})
    assert answer['decision'] == 'block'
    assert 'done old-9' in answer['reason']
    assert 'done new-1' not in answer['reason']


def test_goal_is_looked_up_by_session_and_by_pid(monkeypatch):
    """Goal is looked up by session and by pid."""
    seen = _wire(monkeypatch, goal={})
    _check({'session_id': 's-1'})
    assert seen['keys'][0] == ('s-1', 'pid:4242')                # the process key — insurance against /resume


def test_without_a_claude_pid_the_second_key_is_empty(monkeypatch):
    """Without a claude pid the second key is empty."""
    seen = _wire(monkeypatch, pid=0, goal={})
    _check({'session_id': 's-1'})
    assert seen['keys'][0] == ('s-1', '')


def test_empty_event_releases_the_turn():
    """The shape's contract: no event — no session — nothing to hold; never a traceback."""
    assert hook.claude_hook_session_goal_stop({}) == {}


def test_the_block_goes_out_as_stderr_and_code_two(monkeypatch, capsys):
    """The card's channel: the held turn — the instruction on stderr with code 2."""
    _wire(monkeypatch)

    assert claude_hook_cli(hook.claude_hook_session_goal_stop, hook.HOOK, {'session_id': 's-1'}) == 2
    assert 'GOAL is not achieved' in capsys.readouterr().err


def test_own_breakage_releases_the_turn(monkeypatch, capsys):
    """A broken checkpoint is not a checkpoint: the pass with a line in stderr."""
    _wire(monkeypatch)
    monkeypatch.setattr(claude_session_goal, 'claude_session_goal_get',
                        lambda *keys: (_ for _ in ()).throw(OSError('out of disk space')))

    assert claude_hook_cli(hook.claude_hook_session_goal_stop, hook.HOOK, {'session_id': 's-1'}) == 0
    assert 'hook failed, call allowed' in capsys.readouterr().err


def test_the_card_says_what_the_wiring_says():
    """The card says what the wiring says."""
    assert hook.HOOK['event'] == 'Stop'
    assert hook.HOOK['kind'] == 'show'


def _wire(monkeypatch, goal=None, state='go', plan='go', pending=(), gaps=(), wakeup=None, pid=4242):
    """Stand-in neighbours: goal, round, plan, harness extension, wakeup — whatever we want.

    `pending`/`gaps` — how the extension answers `awaiting`: there are labels and no gaps
    under live waiters. Bare Clacoto (without extensions) is always "no" — `pending=()`.
    """
    seen = {'keys': []}

    def get(*keys):
        seen['keys'].append(keys)
        return GOAL if goal is None else goal

    monkeypatch.setattr(plumbing, 'claude_hook_claude_pid', lambda: pid)
    monkeypatch.setattr(claude_session_goal, 'claude_session_goal_get', get)
    monkeypatch.setattr(claude_session_goal, 'claude_session_goal_round', lambda sid: {'state': state})
    monkeypatch.setattr(claude_session_goal_plan, 'claude_session_goal_plan_next', lambda sid: {'state': plan})
    monkeypatch.setattr(claude_plugin_ext, 'claude_plugin_ext_call',
                        lambda prefix, name, *a, **k: [bool(pending) and not gaps]
                        if name == 'awaiting' else [])
    monkeypatch.setattr(claude_session_tokens, 'claude_session_tokens',
                        lambda rows: {'s-1': {'wakeup': wakeup}} if wakeup is not None else {})
    return seen


def _check(data=None):
    return hook.claude_hook_session_goal_stop_check(data or {'session_id': 's-1'})

