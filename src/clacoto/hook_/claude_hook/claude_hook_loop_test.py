"""Tests of the creation-hook Stop hook wrapper: it delegates the nudge and always answers an object.

Search: creation Stop gate tests, loop hook wrapper test, project tool ask hook test.
"""
from clacoto.hook_.claude_hook import claude_hook_loop as hook
from clacoto.tool_ import tool_loop_creation as L


def test_hook_card_shape():
    """The creation check is a Stop hook under its valve card."""
    assert hook.HOOK['event'] == 'Stop' and hook.HOOK['kind'] == 'gate'
    assert hook.HOOK['valve'] == 'CLAUDE_HOOK_LOOP_PASS'
    assert hook.HOOK['matcher'] == ''


def test_event_is_delegated(monkeypatch):
    """The hook returns exactly the nudge verdict."""
    monkeypatch.setattr(L, 'tool_loop_creation_nudge', lambda event, **kwargs: {'decision': 'block',
                                                                     'reason': 'ask'})
    assert hook.claude_hook_loop({'session_id': 's'}) == {'decision': 'block',
                                                               'reason': 'ask'}


def test_broken_event_returns_an_object(monkeypatch):
    """A missing or malformed event answers a dict, never raises."""
    assert isinstance(hook.claude_hook_loop({}), dict)
    assert isinstance(hook.claude_hook_loop(None), dict)
