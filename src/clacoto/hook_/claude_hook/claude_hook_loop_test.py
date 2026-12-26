"""Tests of the creation-hook Stop gate wrapper: it delegates the nudge and always answers an object.

Search: creation Stop gate tests, loop hook wrapper test, project tool ask hook test.
"""
from clacoto.hook_.claude_hook.gate import claude_hook_gate_loop as gate
from clacoto.tool_ import tool_loop_creation as L


def test_hook_card_shape():
    """The creation check is a Stop gate under its valve card."""
    assert gate.HOOK['event'] == 'Stop' and gate.HOOK['kind'] == 'gate'
    assert gate.HOOK['valve'] == 'CLAUDE_GATE_LOOP_PASS'
    assert gate.HOOK['matcher'] == ''


def test_event_is_delegated(monkeypatch):
    """The hook returns exactly the nudge verdict."""
    monkeypatch.setattr(L, 'tool_loop_creation_nudge', lambda event, **kwargs: {'decision': 'block',
                                                                     'reason': 'ask'})
    assert gate.claude_hook_gate_loop({'session_id': 's'}) == {'decision': 'block',
                                                               'reason': 'ask'}


def test_broken_event_returns_an_object(monkeypatch):
    """A missing or malformed event answers a dict, never raises."""
    assert isinstance(gate.claude_hook_gate_loop({}), dict)
    assert isinstance(gate.claude_hook_gate_loop(None), dict)
